"""The only place that runs the `docker` executable for volume commands."""

import shutil
import subprocess  # nosec B404


class DockerError(Exception):
    """A Docker command failed. The message is Docker's own explanation."""


class DockerClient:
    """Runs Docker commands. Tests replace `run` to work without Docker."""

    def run(self, *args: str) -> str:
        """Run `docker` with the given arguments.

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
        )
        if result.returncode != 0:
            raise DockerError(
                result.stderr.strip()
                or f"docker {args[0]} exited with status {result.returncode}"
            )
        return result.stdout
