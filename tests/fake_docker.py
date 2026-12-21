"""An in-process stand-in for Docker whose volumes are directories."""

import json
import os
import re
import subprocess
from collections.abc import Collection
from itertools import pairwise
from pathlib import Path
from typing import override

from sapo.cli.install_mode.docker.client import DockerClient, DockerError


def _for_shell(path: Path) -> str:
    """Spell a path the way the shell of Git for Windows does, such as `/c/x`."""
    if os.name != "nt":
        return str(path)
    return f"/{path.drive[0].lower()}{path.as_posix().removeprefix(path.drive)}"


class FakeDocker(DockerClient):
    """Runs volume commands on directories, so tests can check the data itself."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.labels: dict[str, dict[str, str] | None] = {}
        self.options: dict[str, dict[str, str]] = {}
        self.calls: list[tuple[str, ...]] = []
        self.skip_scripts = False
        self.hidden: set[str] = set()
        """Environment variables withheld from the last command."""
        self.project_dirs: dict[str, Path] = {}
        """Directory that each Compose project was started from."""
        self.images: set[str] = set()
        self.failures: dict[str, str] = {}
        """Error message by a string that the failing command contains."""

    def add_volume(self, name: str, **files: str) -> Path:
        """Create a volume holding the given files."""
        path = self.root / name
        path.mkdir(parents=True, exist_ok=True)
        self.labels.setdefault(name, None)
        for file, content in files.items():
            (path / file).write_text(content)
        return path

    def files(self, name: str) -> dict[str, str]:
        """Return the files in a volume with their content."""
        return {p.name: p.read_text() for p in (self.root / name).iterdir()}

    @override
    def run(
        self, *args: str, cwd: Path | None = None, hide_env: Collection[str] = ()
    ) -> str:
        """Run a Docker command against the directories."""
        self.calls.append(args)
        self.hidden = {*hide_env}
        for text, message in self.failures.items():
            if text in " ".join(args):
                raise DockerError(message)
        match args:
            case ["volume", action, *rest]:
                return self._run_volume(action, rest)
            case ["run", "--rm", *rest]:
                return self._run_container(rest)
            case ["compose" | "ps", *rest]:
                return self._run_compose(args[0], rest, cwd)
            case ["image" | "pull", *rest]:
                return self._run_image(args[0], rest[-1])
            case _:
                raise AssertionError(f"Unexpected docker command: {args}")

    def _run_compose(self, command: str, args: list[str], cwd: Path | None) -> str:
        match command, args:
            case "compose", ["version"]:
                return "Docker Compose version v5"
            case "compose", _:
                assert cwd is not None
                compose = (cwd / "docker-compose.yml").read_text()
                [project] = re.findall(r"^name: (.+)$", compose, re.MULTILINE)
                # Compose does not touch containers whose settings are the same
                if project not in self.project_dirs or "--force-recreate" in args:
                    self.project_dirs[project] = cwd
                return ""
            case _:
                return "".join(
                    f"{project}\t{directory}\n" * 2
                    for project, directory in self.project_dirs.items()
                )

    def _run_image(self, command: str, image: str) -> str:
        if command == "pull":
            self.images.add(image)
        elif image not in self.images:
            raise DockerError(f"no such image: {image}")
        return image

    def _run_volume(self, action: str, args: list[str]) -> str:
        match action, args:
            case "ls", _:
                prefix = args[-1].removeprefix("name=")
                return "\n".join(name for name in self.labels if prefix in name)
            case "inspect", names:
                return json.dumps([self._inspect(name) for name in names])
            case "create", [name, *options]:
                if name not in self.labels:
                    self.add_volume(name)
                    self.labels[name], self.options[name] = (
                        dict(v.split("=", 1) for f, v in pairwise(options) if f == flag)
                        for flag in ("--label", "--opt")
                    )
                return name
            case "rm", [*_, name]:
                self._inspect(name)
                (self.root / name).rename(self.root / f"deleted-{len(self.calls)}")
                del self.labels[name]
                return name
            case _:
                raise AssertionError(f"Unexpected volume command: {action} {args}")

    def _inspect(self, name: str) -> dict[str, object]:
        if name not in self.labels:
            raise DockerError(f"no such volume: {name}")
        return {
            "Name": name,
            "Driver": "local",
            "Mountpoint": f"/var/lib/docker/volumes/{name}/_data",
            "Labels": self.labels[name],
            "Options": self.options.get(name),
            "Scope": "local",
        }

    def _run_container(self, args: list[str]) -> str:
        assert args[0] in {"-v", "--user"}
        if args[0] == "--user":
            args = args[2:]
        mounts: dict[str, Path] = {}
        while args[0] == "-v":
            source, target = args[1].rsplit(":", 1)
            # Like Docker, treat anything but an absolute path as a volume name
            path = Path(source) if Path(source).is_absolute() else None
            mounts[target] = path or self.add_volume(source)
            args = args[2:]
        assert args[0] == "alpine"
        if self.skip_scripts:
            return ""
        if args[1] == "du":
            [host] = mounts.values()
            total = sum(p.stat().st_size for p in host.rglob("*") if p.is_file())
            return f"{total}\t/volume\n"
        command = [
            re.sub("|".join(mounts), lambda m: _for_shell(mounts[m.group()]), arg)
            for arg in args[1:]
        ]
        result = subprocess.run(  # noqa: S603 - fixed scripts on temporary directories
            command, capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            raise DockerError(result.stderr.strip())
        return result.stdout
