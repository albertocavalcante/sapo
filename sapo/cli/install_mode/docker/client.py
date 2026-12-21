"""The only place that runs the `docker` executable."""

import shutil
import subprocess  # nosec B404
from collections.abc import Mapping
from pathlib import Path

HELPER_IMAGE = "alpine"


class DockerError(Exception):
    """A Docker command failed. The message is Docker's own explanation."""


class DockerClient:
    """Runs Docker commands. Tests replace `run` to work without Docker."""

    def run(self, *args: str, cwd: Path | None = None) -> str:
        """Run `docker` with the given arguments.

        Args:
            args: Arguments for `docker`
            cwd: Directory to run in

        Returns:
            str: Standard output of the command

        Raises:
            DockerError: If Docker is missing or the command fails
        """
        docker = shutil.which("docker")
        if docker is None:
            raise DockerError("Docker is not installed or not on PATH")
        result = subprocess.run(  # noqa: S603  # nosec B603
            [docker, *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            cwd=cwd,
        )
        if result.returncode != 0:
            raise DockerError(
                result.stderr.strip()
                or f"docker {args[0]} exited with status {result.returncode}"
            )
        return result.stdout

    def run_script(
        self, script: str, *args: str, mounts: Mapping[str, str], user: str = "0"
    ) -> str:
        """Run a shell script in a helper container.

        Args:
            script: Script to run
            args: Values available to the script as "$1", "$2" and so on
            mounts: Container path for each volume name or absolute host path
            user: User to run as, root by default
        """
        volumes = [arg for item in mounts.items() for arg in ("-v", ":".join(item))]
        container = ("run", "--rm", "--user", user, *volumes, HELPER_IMAGE)
        return self.run(*container, "sh", "-c", script, "sh", *args)
