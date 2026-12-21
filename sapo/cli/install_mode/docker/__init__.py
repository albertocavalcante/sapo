"""Installs Artifactory with Docker Compose."""

import shlex

import typer
from rich.console import Console
from rich.markup import escape

from .client import DockerClient, DockerError
from .config import CONTAINER_PATHS, DockerConfig
from .files import write_files
from .volume import VolumeManager, VolumeType

__all__ = ["DockerClient", "DockerConfig", "DockerError", "install_docker"]

# Longer than the health check's start_period plus its retries, see the template
START_TIMEOUT_SECONDS = 360
ERROR_LINES = 10

ARTIFACTORY_USER = "1030:1030"
CHECK_WRITABLE = """
for dir; do
  [ -w "$dir" ] || { echo "Artifactory cannot write to $dir" >&2; exit 1; }
done
"""


def install_docker(
    config: DockerConfig,
    start: bool = True,
    non_interactive: bool = False,
    docker: DockerClient | None = None,
) -> None:
    """Install Artifactory using Docker, or update an earlier installation.

    Args:
        config: What to install, and where
        start: Start Artifactory. Otherwise only write the files
        non_interactive: Skip confirmation prompts
        docker: Client used to run Docker commands

    Raises:
        DockerError: If a Docker command fails
        OSError: If the configuration cannot be written
        typer.Exit: If the user cancels
    """
    console = Console()
    docker = docker or DockerClient()
    _show_plan(console, config)
    if not non_interactive and not typer.confirm(
        "Do you want to proceed with the installation?", default=True
    ):
        console.print("[yellow]Installation cancelled by user.[/]")
        raise typer.Exit()

    _check_password_exists(config, docker)
    write_files(config)
    compose_dir = escape(str(config.compose_dir))
    console.print(f"[green]Docker files are in:[/] {compose_dir}", soft_wrap=True)
    console.print("Settings and passwords are in the file .env there.")
    if not start:
        console.print(
            "[bold]To start Artifactory, run this command without --no-start.[/]"
        )
        return

    VolumeManager(console, docker=docker).create_volume_set(
        config.install_id,
        driver=config.volume_driver,
        sizes=config.volume_sizes,
        host_paths=config.host_paths,
        volume_types=config.volumes,
    )
    for directory in config.directories.values():
        directory.mkdir(parents=True, exist_ok=True)
    _make_writable(config, docker)
    _start(console, config, docker)
    _show_access(console, config)


def _show_plan(console: Console, config: DockerConfig) -> None:
    """Show what is about to be installed."""
    data_dir = escape(str(config.data_dir.absolute()))
    storage = "Docker named volumes" if config.use_named_volumes else data_dir
    console.print("[bold]JFrog Artifactory OSS Docker Installation[/]")
    console.print(f"Version: {escape(config.version)}")
    console.print(f"Port: {config.port}")
    console.print(f"Directory: {data_dir}", soft_wrap=True)
    console.print(f"Storage: {storage}", soft_wrap=True)
    console.print(f"Database: volume {config.volumes[VolumeType.POSTGRESQL]}")
    if config.env_file.exists():
        console.print("This updates the existing installation and keeps its data.")


def _check_password_exists(config: DockerConfig, docker: DockerClient) -> None:
    """Refuse to invent a password for a database that already has one."""
    database = config.volumes[VolumeType.POSTGRESQL]
    if config.env_file.exists():
        return
    try:
        docker.run("volume", "inspect", database)
    except DockerError:  # there is no database yet
        return
    raise DockerError(
        f"The database in volume {database} exists, but {config.env_file}, which "
        "holds its password, does not. Restore that file, or start again without "
        f"the old data: docker volume rm {database}"
    )


def _make_writable(config: DockerConfig, docker: DockerClient) -> None:
    """Let the user in the Artifactory container write to its storage.

    Docker creates volumes for root, and directories on Linux belong to the
    person who runs sapo.
    """
    sources = {**config.volumes, **config.directories}
    mounts = {str(sources[t]): p for t, p in CONTAINER_PATHS.items() if t in sources}
    paths = mounts.values()
    try:
        docker.run_script(CHECK_WRITABLE, *paths, mounts=mounts, user=ARTIFACTORY_USER)
    except DockerError:
        docker.run_script(f'chown -R {ARTIFACTORY_USER} "$@"', *paths, mounts=mounts)
        docker.run_script(CHECK_WRITABLE, *paths, mounts=mounts, user=ARTIFACTORY_USER)


def _start(console: Console, config: DockerConfig, docker: DockerClient) -> None:
    """Start the containers and wait until all of them are healthy."""
    up = ("compose", "up", "--detach", "--remove-orphans", "--wait")
    timeout = ("--wait-timeout", str(START_TIMEOUT_SECONDS))
    try:
        with console.status("Starting Artifactory. This can take minutes..."):
            docker.run(*up, *timeout, cwd=config.compose_dir)
    except DockerError as e:
        directory = escape(shlex.quote(str(config.compose_dir)))
        console.print("[red]Artifactory did not start.[/] To see its logs, run:")
        console.print(f"cd {directory} && docker compose logs", soft_wrap=True)
        # Compose reports progress first and the cause last
        raise DockerError("\n".join(str(e).splitlines()[-ERROR_LINES:])) from e


def _show_access(console: Console, config: DockerConfig) -> None:
    """Show how to reach Artifactory and manage its data."""
    console.print("[bold green]Artifactory is now running![/]")
    console.print(f"\nOpen http://localhost:{config.port}/ui/")
    console.print("Sign in as admin with the password: password")
    console.print("[bold red]Change that password right away.[/]")
    console.print("\nTo back up a volume, run:")
    console.print("sapo volume list")
    console.print("sapo volume backup --name <volume-name>")
