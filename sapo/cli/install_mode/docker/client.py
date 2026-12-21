"""The only place that runs the `docker` executable."""

import shutil
import subprocess  # nosec B404
from pathlib import Path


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
