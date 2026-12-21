"""Docker container management for Artifactory."""

from pathlib import Path

from rich.console import Console

from .client import DockerClient, DockerError

CONTAINERS = ("artifactory", "artifactory-postgres")
NETWORK = "artifactory_network"
# Longer than the health check's start_period plus its retries, see the template
START_TIMEOUT_SECONDS = 360
ERROR_LINES = 10


class DockerContainerManager:
    """Manages Docker containers for Artifactory."""

    def __init__(
        self,
        compose_dir: Path,
        console: Console | None = None,
        docker: DockerClient | None = None,
    ) -> None:
        self.compose_dir = compose_dir
        self.console = console or Console()
        self.docker = docker or DockerClient()

    def clean_environment(self) -> None:
        """Remove existing containers, but never the volumes that hold data."""
        self.console.print("[yellow]Cleaning up existing containers...[/]")
        composed = (self.compose_dir / "docker-compose.yml").exists() and self._try(
            "compose", "down", "--remove-orphans"
        )
        for container in CONTAINERS:
            self._try("rm", "-f", container)
        if not composed:
            self._try("network", "rm", NETWORK)

    def _try(self, *args: str) -> bool:
        """Run a cleanup command that fails when there is nothing to clean up."""
        try:
            self.docker.run(*args, cwd=self.compose_dir)
        except DockerError:
            return False
        return True

    def start_containers(self) -> None:
        """Start the containers and wait until all of them are healthy.

        Raises:
            DockerError: If they do not become healthy in time
        """
        with self.console.status("Starting Artifactory. This can take minutes..."):
            try:
                self.docker.run(
                    "compose",
                    "up",
                    "--detach",
                    "--wait",
                    "--wait-timeout",
                    str(START_TIMEOUT_SECONDS),
                    cwd=self.compose_dir,
                )
            except DockerError as e:
                # Compose reports progress first and the cause last
                cause = "\n".join(str(e).splitlines()[-ERROR_LINES:])
                raise DockerError(cause) from e
