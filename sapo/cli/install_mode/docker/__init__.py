"""Installs Artifactory with Docker Compose."""

import shlex
from collections.abc import Mapping
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape

from .client import DockerClient, DockerError
from .config import CONTAINER_PATHS, DockerConfig, read_env, resolve
from .files import write_files
from .volume import VolumeManager, VolumeType

__all__ = ["DockerClient", "DockerConfig", "DockerError", "install_docker"]

# Longer than the health check's start_period plus its retries, see the template
START_TIMEOUT_SECONDS = 360
ERROR_LINES = 10

ARTIFACTORY_USER = "1030:1030"
LIST_UNWRITABLE = 'for dir; do [ -w "$dir" ] || echo "$dir"; done'


def install_docker(
    config: DockerConfig,
    start: bool = True,
    non_interactive: bool = False,
    docker: DockerClient | None = None,
) -> None:
    """Install Artifactory using Docker, or update an earlier installation.

    Args:
        config: What to install, and where. An update keeps the version and port
            that it has, unless they are set here
        start: Start Artifactory. Otherwise only write the files
        non_interactive: Skip confirmation prompts
        docker: Client used to run Docker commands

    Raises:
        DockerError: If a Docker command fails, or the request does not fit an
            earlier installation
        OSError: If the configuration cannot be written
        typer.Exit: If the user cancels
    """
    console = Console()
    docker = docker or DockerClient()
    volumes = VolumeManager(console, docker=docker)

    # Find every reason to stop before changing anything
    docker.run("compose", "version")
    existing = {volume.name: volume for volume in volumes.list_volumes()}
    config = resolve(config, existing)
    bound = {
        volume_type: directory
        for volume_type, name in config.volumes.items()
        if name in existing and (directory := existing[name].directory)
    }
    config = config.model_copy(update={"host_paths": bound | config.host_paths})
    _check_paths(config)
    was_moved = _check_containers(config, docker)
    _show_plan(console, config, config.volumes[VolumeType.POSTGRESQL] in existing)
    if not non_interactive and not typer.confirm(
        "Do you want to proceed with the installation?", default=True
    ):
        console.print("[yellow]Installation cancelled by user.[/]")
        raise typer.Exit()
    if start:
        _pull(console, config, docker)

    settings = write_files(config)
    compose_dir = escape(str(config.compose_dir))
    console.print(f"[green]Docker files are in:[/] {compose_dir}", soft_wrap=True)
    console.print("Settings and passwords are in the file .env there.")
    if not start:
        console.print(
            "[bold]To start Artifactory, run this command without --no-start.[/]"
        )
        return

    # First, because a database without them looks like an installation that lost data
    for directory in config.directories.values():
        directory.mkdir(parents=True, exist_ok=True)
    volumes.create_volume_set(
        config.install_id,
        driver=config.volume_driver,
        sizes=config.volume_sizes,
        host_paths=config.host_paths,
        volume_types=config.volumes,
    )
    _make_writable(config, docker)
    _start(console, config, docker, settings, recreate=was_moved)
    _show_access(console, config)


def _check_paths(config: DockerConfig) -> None:
    """Refuse directories that Docker cannot mount."""
    for path in (*config.directories.values(), *config.host_paths.values()):
        if ":" in str(path.absolute()).removeprefix(path.absolute().drive):
            raise DockerError(f"Docker cannot use a path with a colon: {path}")
    used = [config.compose_dir.resolve()]
    for path in (p.resolve() for p in config.host_paths.values()):
        for other in used:
            if path.is_relative_to(other) or other.is_relative_to(path):
                raise DockerError(f"{path} and {other} must not contain each other")
        used.append(path)


def _is_same(one: Path, other: Path) -> bool:
    """Compare directories that may not exist or be spelled differently."""
    if one.exists() and other.exists():
        return one.samefile(other)
    return one.resolve() == other.resolve()


def _check_containers(config: DockerConfig, docker: DockerClient) -> bool:
    """Refuse to share a directory or a database with other containers.

    Returns:
        bool: Whether this installation was started from another directory before
    """
    label = "com.docker.compose.project"
    output = docker.run(
        *("ps", "--all", "--filter", f"label={label}.working_dir"),
        *(
            "--format",
            f'{{{{.Label "{label}"}}}}\t{{{{.Label "{label}.working_dir"}}}}',
        ),
    )
    was_moved = False
    for project, _, name in {line.partition("\t") for line in output.splitlines()}:
        directory = Path(name)
        is_here = _is_same(directory, config.compose_dir)
        if is_here and project != config.project:
            # Docker looks up directories by path again when it restarts them
            raise DockerError(
                f"Containers of another installation, {project}, use {directory}. If "
                "you moved that installation, first run sapo install for its new "
                "place. Otherwise remove them, which keeps their volumes: docker "
                f"compose --project-name {project} down"
            )
        if project == config.project and not is_here:
            was_moved = True
            # Without the original, this is the same installation in another place
            original = read_env(directory / ".env").get("SAPO_INSTALL_ID")
            if original == config.install_id:
                raise DockerError(
                    f"{config.data_dir} is a copy of the installation in "
                    f"{directory.parent}, and they would share one database"
                )
    return was_moved


def _show_plan(console: Console, config: DockerConfig, is_update: bool) -> None:
    """Show what is about to be installed."""
    data_dir = escape(str(config.data_dir.absolute()))
    storage = "Docker named volumes" if config.use_named_volumes else data_dir
    console.print("[bold]JFrog Artifactory OSS Docker Installation[/]")
    console.print(f"Version: {escape(config.version)}")
    console.print(f"Port: {config.port}")
    console.print(f"Directory: {data_dir}", soft_wrap=True)
    console.print(f"Storage: {storage}", soft_wrap=True)
    console.print(f"Database: volume {config.volumes[VolumeType.POSTGRESQL]}")
    if is_update:
        console.print("This updates the existing installation and keeps its data.")


def _pull(console: Console, config: DockerConfig, docker: DockerClient) -> None:
    """Get the image first, so that a wrong version changes nothing."""
    try:
        docker.run("image", "inspect", config.image)
    except DockerError:
        with console.status("Downloading Artifactory. This can take minutes..."):
            docker.run("pull", "--quiet", config.image)


def _make_writable(config: DockerConfig, docker: DockerClient) -> None:
    """Let the user in the Artifactory container write to its storage.

    Docker creates volumes for root, and directories on Linux belong to the
    person who runs sapo. The owner of existing files is never changed.
    """
    sources = {**config.volumes, **config.directories}
    mounts = {str(sources[t]): p for t, p in CONTAINER_PATHS.items() if t in sources}
    directories: Mapping[str, Path] = {
        CONTAINER_PATHS[t]: path
        for t, path in {**config.directories, **config.host_paths}.items()
        if t in CONTAINER_PATHS
    }

    def unwritable() -> list[str]:
        return docker.run_script(
            LIST_UNWRITABLE, *mounts.values(), mounts=mounts, user=ARTIFACTORY_USER
        ).splitlines()

    if not (paths := unwritable()):
        return
    used = [
        directories[path]
        for path in paths
        if path in directories and any(directories[path].iterdir())
    ]
    if not used:
        docker.run_script(f'chown {ARTIFACTORY_USER} "$@"', *paths, mounts=mounts)
        paths = unwritable()
        if volumes := [source for source, path in mounts.items() if path in paths]:
            raise DockerError(f"Artifactory cannot write to {', '.join(volumes)}")
    if used:
        names = " ".join(shlex.quote(str(path)) for path in used)
        raise DockerError(
            f"Artifactory cannot write to {names}. If nothing else uses the files "
            f"there, run: sudo chown -R {ARTIFACTORY_USER} {names}"
        )


def _start(
    console: Console,
    config: DockerConfig,
    docker: DockerClient,
    settings: Mapping[str, str],
    recreate: bool,
) -> None:
    """Start the containers and wait until all of them are healthy."""
    up = ["up", "--detach", "--remove-orphans", "--wait"]
    if recreate:  # unchanged ones would keep the label with the old directory
        up.append("--force-recreate")
    timeout = ("--wait-timeout", str(START_TIMEOUT_SECONDS))
    try:
        with console.status("Starting Artifactory. This can take minutes..."):
            docker.compose(
                *up, *timeout, directory=config.compose_dir, settings=settings
            )
    except DockerError as e:
        directory = escape(shlex.quote(str(config.compose_dir)))
        console.print("[red]Artifactory did not start.[/] To see its logs, run:")
        console.print(f"cd {directory} && docker compose logs", soft_wrap=True)
        # Compose reports progress first and the cause last
        raise DockerError("\n".join(str(e).splitlines()[-ERROR_LINES:])) from e


def _show_access(console: Console, config: DockerConfig) -> None:
    """Show how to reach Artifactory and back it up."""
    console.print("[bold green]Artifactory is now running![/]")
    console.print(f"\nOpen http://localhost:{config.port}/ui/")
    console.print("The first time, sign in as admin with the password: password")
    console.print("[bold red]Change that password right away.[/]")
    console.print("\nStop Artifactory before you back up its volumes:")
    directory = escape(shlex.quote(str(config.compose_dir)))
    console.print(f"cd {directory} && docker compose stop", soft_wrap=True)
    console.print("sapo volume backup --name <volume-name>")
