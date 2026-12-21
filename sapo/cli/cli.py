"""Command definitions for the Sapo CLI.

This module contains all command definitions for the Sapo CLI application,
using the Typer framework to define the command structure and options.
"""

# Typer types `click_type` loosely, which makes every `typer.Option` partly unknown.
# pyright: reportUnknownMemberType=false

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import typer
import yaml
from rich.console import Console
from rich.markup import escape

from .artifactory import (
    ArtifactoryConfig,
    Platform,
    install_artifactory,
    list_versions,
    show_info,
    validate_version,
)
from .console import SapoConsole
from .install_mode import DEFAULT_VERSION, InstallMode
from .install_mode.docker import DockerConfig, DockerError, install_docker
from .install_mode.docker.config import DEFAULT_PORT
from .install_mode.docker.volume import VolumeManager, VolumeType
from .release_notes import release_notes_help

console = Console()
sapo_console = SapoConsole()

app = typer.Typer(
    help="Download and install JFrog Artifactory OSS",
    invoke_without_command=True,
    no_args_is_help=True,
)

# Create a volume subcommand group
volume_app = typer.Typer(help="Manage Docker volumes for Artifactory")
app.add_typer(volume_app, name="volume")


@contextmanager
def _exit_on_error(message: str, debug: bool = False) -> Generator[None]:
    """Turn an expected failure into one error message and exit code 1."""
    try:
        yield
    except (DockerError, OSError) as e:
        if debug:
            console.print_exception()
        # Do not wrap lines: the message may contain a command to copy
        console.print(f"[bold red]{message}:[/] {escape(str(e))}", soft_wrap=True)
        raise typer.Exit(1) from e


def _given[T](options: dict[VolumeType, T | None]) -> dict[VolumeType, T]:
    """Keep only the options that were given."""
    return {name: value for name, value in options.items() if value is not None}


def _check_version(version: str) -> None:
    try:
        validate_version(version)
    except ValueError as e:
        raise typer.BadParameter(str(e), param_hint="--version") from e


def _check_sizes(sizes: dict[VolumeType, str], driver: str | None) -> None:
    """Reject sizes that Docker would ignore."""
    if sizes and driver in {None, "local"}:
        raise typer.BadParameter(
            "Docker's local driver does not limit the size of volumes. "
            "Leave the sizes out, or choose a driver that supports them"
        )


@app.command()
def install(
    version: str | None = typer.Option(
        None,
        "--version",
        "-v",
        help="Artifactory version to install. An existing Docker installation keeps its version",
        show_default=DEFAULT_VERSION,
    ),
    mode: InstallMode = typer.Option(
        InstallMode.LOCAL, "--mode", "-m", help="Installation mode"
    ),
    platform: Platform | None = typer.Option(
        None,
        "--platform",
        "-p",
        help="Platform to download (local mode only, default: this machine's)",
    ),
    destination: Path | None = typer.Option(
        None,
        "--destination",
        "--dest",
        "-d",
        help="Destination directory (defaults to $HOME/dev/tools for local, $HOME/.jfrog/artifactory for docker)",
    ),
    port: int | None = typer.Option(
        None,
        "--port",
        min=1,
        max=65535,
        help="External port (Docker mode only). An existing installation keeps its port",
        show_default=str(DEFAULT_PORT),
    ),
    keep_archive: bool = typer.Option(
        False,
        "--keep",
        "-k",
        help="Keep the downloaded archive after extraction (local mode only)",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Non-interactive mode, skip confirmation prompts"
    ),
    start: bool = typer.Option(
        True,
        "--start/--no-start",
        help="Start Artifactory, or only write its files (Docker mode only)",
    ),
    verbose: bool = typer.Option(False, "--verbose", help="Show verbose logs"),
    debug: bool = typer.Option(
        False, "--debug", help="Show a stack trace when the installation fails"
    ),
    # Volume management options for Docker mode
    use_named_volumes: bool = typer.Option(
        False,
        "--use-volumes",
        help="Use named Docker volumes instead of bind mounts (Docker mode only)",
    ),
    volume_driver: str | None = typer.Option(
        None,
        "--volume-driver",
        help="Docker volume driver to use for volumes (Docker mode only)",
    ),
    data_volume_size: str | None = typer.Option(
        None,
        "--data-size",
        help="Size for data volume, e.g. '10G'. Needs a --volume-driver with size support",
    ),
    logs_volume_size: str | None = typer.Option(
        None,
        "--logs-size",
        help="Size for logs volume, e.g. '3G'. Needs a --volume-driver with size support",
    ),
    backup_volume_size: str | None = typer.Option(
        None,
        "--backup-size",
        help="Size for backup volume, e.g. '20G'. Needs a --volume-driver with size support",
    ),
    db_volume_size: str | None = typer.Option(
        None,
        "--db-size",
        help="Size for database volume, e.g. '15G'. Needs a --volume-driver with size support",
    ),
    etc_volume_size: str | None = typer.Option(
        None,
        "--etc-size",
        help="Size for etc volume, e.g. '1G'. Needs a --volume-driver with size support",
    ),
    data_host_path: Path | None = typer.Option(
        None,
        "--data-path",
        help="Host path to bind for data volume (Docker mode only)",
    ),
    logs_host_path: Path | None = typer.Option(
        None,
        "--logs-path",
        help="Host path to bind for logs volume (Docker mode only)",
    ),
    backup_host_path: Path | None = typer.Option(
        None,
        "--backup-path",
        help="Host path to bind for backup volume (Docker mode only)",
    ),
    db_host_path: Path | None = typer.Option(
        None,
        "--db-path",
        help="Host path to bind for database volume (Docker mode only)",
    ),
    etc_host_path: Path | None = typer.Option(
        None,
        "--etc-path",
        help="Host path to bind for etc volume (Docker mode only)",
    ),
) -> None:
    """Download and install JFrog Artifactory OSS.

    Installs Artifactory using the specified installation mode (local or docker).
    For local installation, it downloads the specified version, verifies its checksum,
    and extracts it to the destination directory.
    For Docker installation, it generates docker-compose files and configuration.
    """
    if version is not None:
        _check_version(version)
    if mode == InstallMode.LOCAL:
        with _exit_on_error("Installation failed", debug=debug):
            install_artifactory(
                version=version or DEFAULT_VERSION,
                platform=platform,
                destination=destination,
                keep_archive=keep_archive,
                non_interactive=yes,
                verbose=verbose,
            )
        return

    volume_sizes = _given(
        {
            VolumeType.DATA: data_volume_size,
            VolumeType.LOGS: logs_volume_size,
            VolumeType.BACKUP: backup_volume_size,
            VolumeType.POSTGRESQL: db_volume_size,
            VolumeType.ETC: etc_volume_size,
        }
    )
    host_paths = _given(
        {
            VolumeType.DATA: data_host_path,
            VolumeType.LOGS: logs_host_path,
            VolumeType.BACKUP: backup_host_path,
            VolumeType.POSTGRESQL: db_host_path,
            VolumeType.ETC: etc_host_path,
        }
    )
    if not use_named_volumes and (volume_sizes or host_paths or volume_driver):
        raise typer.BadParameter("Volume options require --use-volumes")
    _check_sizes(volume_sizes, volume_driver)

    # An earlier installation provides what is not given
    given = {"version": version, "port": port, "data_dir": destination}
    config = DockerConfig(
        use_named_volumes=use_named_volumes,
        volume_driver=volume_driver,
        volume_sizes=volume_sizes,
        host_paths=host_paths,
    ).model_copy(update={k: v for k, v in given.items() if v is not None})
    with _exit_on_error("Installation failed", debug=debug):
        install_docker(
            config,
            start=start,
            non_interactive=yes,
        )


@app.command()
def releases(
    limit: int = typer.Option(
        10, "--limit", "-l", help="Number of versions to show (default: 10)"
    ),
) -> None:
    """List available Artifactory releases with size and timestamp information.

    Fetches and displays a list of available Artifactory versions,
    including file sizes and release dates.
    """
    list_versions(limit=limit)


@app.command()
def info(
    version: str = typer.Option(
        DEFAULT_VERSION, "--version", "-v", help="Artifactory version to check"
    ),
) -> None:
    """Show information about the script and available URLs.

    Displays configuration information, download URLs, and other details
    about the specified Artifactory version.
    """
    _check_version(version)
    show_info(ArtifactoryConfig(version=version))


@app.command(name="release-notes")
def release_notes(
    version: str = typer.Option(
        ..., "--version", "-v", help="Artifactory version to get release notes for"
    ),
) -> None:
    """Show where to read the release notes for an Artifactory version.

    JFrog requires a login to read them, so sapo cannot display them and this
    command always exits with an error.
    """
    console.print(
        release_notes_help(version), markup=False, highlight=False, soft_wrap=True
    )
    raise typer.Exit(1)


# Volume management commands


def _confirm_or_exit(question: str) -> None:
    """Exit cleanly unless the user agrees."""
    if not typer.confirm(question, default=False):
        console.print("[yellow]Operation cancelled.[/]")
        raise typer.Exit()


@volume_app.command(name="list")
def volume_list() -> None:
    """List all Docker volumes used by Artifactory."""
    with _exit_on_error("Failed to list volumes"):
        VolumeManager(console=console).display_volumes()


@volume_app.command(name="create")
def volume_create(
    name: str = typer.Option(..., "--name", "-n", help="Base name for the volume set"),
    driver: str | None = typer.Option(
        None, "--driver", "-d", help="Docker volume driver to use"
    ),
    data_size: str | None = typer.Option(
        None, "--data-size", help="Size for data volume, e.g. '10G'"
    ),
    logs_size: str | None = typer.Option(
        None, "--logs-size", help="Size for logs volume, e.g. '3G'"
    ),
    backup_size: str | None = typer.Option(
        None, "--backup-size", help="Size for backup volume, e.g. '20G'"
    ),
    db_size: str | None = typer.Option(
        None, "--db-size", help="Size for database volume, e.g. '15G'"
    ),
    etc_size: str | None = typer.Option(
        None, "--etc-size", help="Size for etc volume, e.g. '1G'"
    ),
) -> None:
    """Create a new set of Docker volumes for Artifactory.

    Creates a complete set of volumes (data, logs, backup, postgresql, etc).
    Sizes need a volume driver that supports them.
    """
    sizes = _given(
        {
            VolumeType.DATA: data_size,
            VolumeType.LOGS: logs_size,
            VolumeType.BACKUP: backup_size,
            VolumeType.POSTGRESQL: db_size,
            VolumeType.ETC: etc_size,
        }
    )
    _check_sizes(sizes, driver)
    volume_manager = VolumeManager(console=console)
    with _exit_on_error("Error creating volumes"):
        volumes = volume_manager.create_volume_set(name, driver=driver, sizes=sizes)
    console.print("[green]Successfully created Docker volumes[/]")
    console.print("\n[bold]Add this to your docker-compose.yml under 'volumes:'[/]")
    compose_volumes = volume_manager.generate_compose_volumes(volumes)
    console.print(yaml.dump(compose_volumes, default_flow_style=False))

    with _exit_on_error("Volumes were created, but could not be listed"):
        volume_manager.display_volumes()


@volume_app.command(name="delete")
def volume_delete(
    name: str = typer.Option(..., "--name", "-n", help="Name of volume to delete"),
    force: bool = typer.Option(
        False, "--force", "-f", help="Force deletion (dangerous)"
    ),
) -> None:
    """Delete a Docker volume used by Artifactory.

    Warning: This will permanently delete all data in the volume.
    """
    if not force:
        _confirm_or_exit(
            f"Are you sure you want to delete volume {name}? This action cannot be undone."
        )
    with _exit_on_error(f"Failed to delete volume {name}"):
        VolumeManager(console=console).delete_volume(name, force=force)


@volume_app.command(name="backup")
def volume_backup(
    volume_name: str = typer.Option(
        ..., "--name", "-n", help="Name of volume to backup"
    ),
    output_dir: Path = typer.Option(
        Path.home() / ".jfrog" / "backups",
        "--output",
        "-o",
        help="Directory to save backup",
    ),
) -> None:
    """Backup an Artifactory Docker volume to a tar file."""
    with _exit_on_error(f"Failed to backup volume {volume_name}"):
        VolumeManager(console=console).backup_volume(volume_name, output_dir)


@volume_app.command(name="restore")
def volume_restore(
    backup_file: Path = typer.Option(
        ..., "--file", "-f", help="Backup file to restore from"
    ),
    volume_name: str | None = typer.Option(
        None,
        "--name",
        "-n",
        help="Name of volume to restore to (will create new if not provided)",
    ),
    volume_type: VolumeType | None = typer.Option(
        None,
        "--type",
        "-t",
        help="Type of volume (required if volume_name not provided)",
    ),
) -> None:
    """Restore an Artifactory Docker volume from a backup file."""
    if not backup_file.exists():
        console.print(f"[bold red]Error:[/] Backup file not found: {backup_file}")
        raise typer.Exit(1)

    volume_manager = VolumeManager(console=console)
    with _exit_on_error("Failed to restore volume"):
        if volume_name:
            _confirm_or_exit(
                f"Restoring to volume {volume_name} will overwrite all existing data. Continue?"
            )
            volume_manager.restore_volume(backup_file, volume_name)
        elif volume_type:
            volume_manager.restore_to_new_volume(backup_file, volume_type)
        else:
            console.print("[bold red]Error:[/] Either --name or --type is required")
            raise typer.Exit(1)


@volume_app.command(name="migrate")
def volume_migrate(
    source: str = typer.Option(..., "--source", "-s", help="Source volume name"),
    target: str = typer.Option(..., "--target", "-t", help="Target volume name"),
    temp_dir: Path = typer.Option(
        Path.home() / ".jfrog" / "temp",
        "--temp",
        help="Temporary directory for migration",
    ),
) -> None:
    """Migrate data from one Artifactory volume to another."""
    _confirm_or_exit(
        f"Migrating to volume {target} will overwrite all existing data. Continue?"
    )
    with _exit_on_error("Failed to migrate data"):
        VolumeManager(console=console).migrate_data(source, target, temp_dir)
    console.print(f"[green]Successfully migrated data from {source} to {target}[/]")


@volume_app.command()
def import_path(
    source_path: Path = typer.Option(
        ...,
        "--source",
        "-s",
        help="Source directory path",
        exists=True,
        file_okay=False,
    ),
    volume_type: VolumeType = typer.Option(
        ..., "--type", "-t", help="Type of volume to create"
    ),
    name_suffix: str | None = typer.Option(
        None, "--suffix", help="Suffix for volume name"
    ),
    driver: str = typer.Option("local", "--driver", "-d", help="Docker volume driver"),
) -> None:
    """Import data from a host path into a Docker volume."""
    with _exit_on_error("Failed to import data"):
        VolumeManager(console=console).import_directory(
            source_path, volume_type, name_suffix, driver
        )


@volume_app.command()
def analyze(
    name: str = typer.Option(..., "--name", "-n", help="Name of the volume to analyze"),
) -> None:
    """Analyze data usage in a Docker volume."""
    with _exit_on_error("Analysis failed"):
        VolumeManager(console=console).analyze_data_usage(name)
