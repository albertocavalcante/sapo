"""Docker-based installation mode for Artifactory.

This module handles Docker-based installation of Artifactory OSS,
generating the necessary docker-compose.yml and system.yaml files.
"""

import shlex
from collections.abc import Mapping
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape

from .client import DockerClient, DockerError
from .config import DatabaseType, DockerConfig
from .container import DockerContainerManager
from .files import DockerFileManager
from .volume import DEFAULT_SIZES, VolumeManager, VolumeType

__all__ = [
    "DatabaseType",
    "DockerClient",
    "DockerConfig",
    "DockerContainerManager",
    "DockerError",
    "DockerFileManager",
    "VolumeManager",
    "VolumeType",
    "install_docker",
]


def install_docker(
    version: str,
    port: int = 8082,
    destination: Path | None = None,
    start: bool = True,
    non_interactive: bool = False,
    use_named_volumes: bool = False,
    volume_driver: str | None = None,
    volume_sizes: Mapping[str, str] | None = None,
    host_paths: Mapping[str, Path] | None = None,
    use_derby: bool = False,
    joinkey: str | None = None,
    docker: DockerClient | None = None,
) -> None:
    """Install Artifactory using Docker.

    Args:
        version: Artifactory version to install
        port: External port for Artifactory
        destination: Custom data directory
        start: Start Artifactory after installation
        non_interactive: Skip confirmation prompts
        use_named_volumes: Whether to use Docker named volumes
        volume_driver: Docker volume driver to use
        volume_sizes: Volume size by volume type
        host_paths: Host directory to bind by volume type
        use_derby: Whether to use Derby instead of PostgreSQL (not recommended)
        joinkey: Security join key (generated if not provided)
        docker: Client used to run Docker commands

    Raises:
        DockerError: If a Docker command fails
        OSError: If the configuration cannot be written
        typer.Exit: If the user cancels
    """
    console = Console()
    docker = docker or DockerClient()
    config = DockerConfig(
        version=version,
        port=port,
        data_dir=destination or Path.home() / ".jfrog" / "artifactory",
        database_type=DatabaseType.DERBY if use_derby else DatabaseType.POSTGRESQL,
        joinkey=joinkey,
    )
    _show_plan(console, config, use_named_volumes, volume_driver)
    if not non_interactive and not typer.confirm(
        "Do you want to proceed with the installation?", default=True
    ):
        console.print("[yellow]Installation cancelled by user.[/]")
        raise typer.Exit()

    volume_names: dict[str, str] = {}
    if use_named_volumes:
        try:
            volume_names = _create_volumes(
                VolumeManager(console, docker=docker),
                version,
                volume_driver,
                volume_sizes or {},
                host_paths or {},
            )
        except (DockerError, OSError) as e:
            console.print(f"[bold red]Error creating volumes:[/] {escape(str(e))}")
            if non_interactive or not typer.confirm(
                "Continue without using named volumes?", default=False
            ):
                raise
            use_named_volumes = False

    compose_dir = _write_files(
        DockerFileManager(config, console, use_named_volumes, volume_names),
        non_interactive,
    )
    _show_credentials(console, config)

    if start:
        manager = DockerContainerManager(compose_dir, console, docker)
        _start(console, manager, non_interactive)
        console.print("[bold green]Artifactory is now running![/]")
    else:
        console.print("\n[bold]To start Artifactory, run:[/]")
        console.print(
            f"cd {escape(shlex.quote(str(compose_dir)))} && docker compose up -d",
            soft_wrap=True,
        )
    _show_access(console, config, use_named_volumes)


def _show_plan(
    console: Console,
    config: DockerConfig,
    use_named_volumes: bool,
    volume_driver: str | None,
) -> None:
    """Show what is about to be installed."""
    data_dir = escape(str(config.data_dir.absolute()))
    console.print("[bold]JFrog Artifactory OSS Docker Installation[/]")
    console.print(f"Version: {escape(config.version)}")
    console.print(f"Port: {config.port}")
    console.print(f"Data directory: {data_dir}")
    if use_named_volumes:
        console.print("Storage: Docker named volumes")
        if volume_driver:
            console.print(f"Volume driver: {escape(volume_driver)}")
    else:
        console.print(f"Storage: Bind mounts to {data_dir}")
    if config.use_derby:
        console.print("Database: Derby (Not Recommended)")
        console.print(
            "[bold yellow]Warning:[/] Derby database is not recommended for Docker installations and may cause stability issues."
        )
    else:
        console.print("Database: PostgreSQL (Recommended)")


def _create_volumes(
    manager: VolumeManager,
    version: str,
    driver: str | None,
    sizes: Mapping[str, str],
    host_paths: Mapping[str, Path],
) -> dict[str, str]:
    """Create the volumes for one version and return their names by type."""
    # The backup volume is optional
    wants_backup = VolumeType.BACKUP in sizes or VolumeType.BACKUP in host_paths
    volumes = manager.create_volume_set(
        f"v{version.replace('.', '_')}",
        driver=driver,
        size_opts={
            **DEFAULT_SIZES,
            **{volume_type: {"size": size} for volume_type, size in sizes.items()},
        },
        host_paths=host_paths,
        volume_types=[t for t in VolumeType if t != VolumeType.BACKUP or wants_backup],
    )
    return {volume_type.value: name for volume_type, name in volumes.items()}


def _write_files(files: DockerFileManager, non_interactive: bool) -> Path:
    """Generate the configuration and return the Compose directory."""
    results = files.generate_all_files(non_interactive)
    # Files the user chose to keep are not errors
    failed = [str(result.path) for result in results.values() if result.error]
    if failed:
        raise OSError(f"Could not write {', '.join(failed)}")
    if files.config.output_dir is None:
        raise ValueError("DockerConfig always sets output_dir")
    files.console.print(
        f"\n[green]Docker files are in:[/] {escape(str(files.config.output_dir))}"
    )
    return files.config.output_dir


def _show_credentials(console: Console, config: DockerConfig) -> None:
    """Show the generated secrets."""
    console.print("\n[yellow]Security Information:[/]")
    console.print(f"Join Key: {escape(config.joinkey or '')}")
    if config.use_postgres:
        console.print(f"PostgreSQL username: {config.postgres_user}")
        console.print(f"PostgreSQL password: {escape(config.get_password('postgres'))}")
        console.print(f"PostgreSQL database: {config.postgres_db}")
    console.print("[bold yellow]Keep this information secure![/]")


def _start(
    console: Console, manager: DockerContainerManager, non_interactive: bool
) -> None:
    """Replace existing containers and wait until the new ones are healthy."""
    if non_interactive or typer.confirm(
        "Clean up any existing Docker containers before starting?", default=True
    ):
        manager.clean_environment()
    try:
        manager.start_containers()
    except DockerError:
        console.print("[red]Failed to start Artifactory.[/]")
        console.print("\n[bold]Troubleshooting:[/]")
        console.print("1. Check if another program uses the port")
        console.print("2. Ensure sufficient disk space and permissions")
        console.print("3. Examine the logs: docker logs artifactory")
        console.print("\n[bold]To see the full output, run:[/]")
        console.print(
            f"cd {escape(shlex.quote(str(manager.compose_dir)))} && docker compose up",
            soft_wrap=True,
        )
        if not non_interactive and typer.confirm(
            "Would you like to clean up the failed containers?", default=True
        ):
            manager.clean_environment()
        raise


def _show_access(
    console: Console, config: DockerConfig, use_named_volumes: bool
) -> None:
    """Show how to reach Artifactory and manage its data."""
    console.print("\n[bold]To access Artifactory:[/]")
    console.print(f"http://localhost:{config.port}/ui/")
    console.print("\nDefault admin credentials: admin/password")
    console.print(
        "[bold red]Important:[/] Change the default password immediately after first login!"
    )
    if use_named_volumes:
        console.print("\n[bold]To manage or back up its data:[/]")
        console.print("sapo volume list")
        console.print("sapo volume backup --name <volume-name>")
