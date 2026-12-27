"""Docker volume management for Artifactory installations.

This module provides functionality to create, manage, backup, and migrate
Artifactory data between Docker volumes. Every operation raises `DockerError`
when it cannot complete.
"""

import datetime
import re
import tempfile
from collections.abc import Iterable, Mapping
from enum import StrEnum
from pathlib import Path
from typing import Annotated

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
)
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from .client import HELPER_IMAGE, DockerClient, DockerError

BYTES_PER_UNIT = 1024
LABEL_PREFIX = "com.jfrog.artifactory"

# Helper container scripts. File names arrive as "$1", never as script text.
BACKUP_SCRIPT = 'tar {flags} "/backup/$1" --exclude ./.sapo-restore -C /source .'
# Extract next to the old data and replace it only when that worked. The first and
# last copies are only about the owner and mode of the volume itself, which some
# archives do not contain.
RESTORE_SCRIPT = """
set -e
new=/target/.sapo-restore
rm -rf "$new"
mkdir "$new"
tar -cf - --no-recursion -C /target . | tar -xpf - -C "$new"
tar {flags} "/backup/$1" -C "$new" || {{ rm -rf "$new"; exit 1; }}
rm -rf "$new/.sapo-restore"
trap 'echo "Stopped while replacing the data. Run this command again." >&2' EXIT
find /target -mindepth 1 -maxdepth 1 ! -name .sapo-restore -exec rm -rf {{}} +
find "$new" -mindepth 1 -maxdepth 1 -exec mv {{}} /target/ \\;
cp -a "$new/." /target/
rmdir "$new"
trap - EXIT
"""
USAGE_SCRIPT = "du -sh /volume/* /volume/.[!.]* 2>/dev/null || true"


class VolumeType(StrEnum):
    """Types of volumes used by Artifactory."""

    DATA = "data"
    LOGS = "logs"
    BACKUP = "backup"
    POSTGRESQL = "postgresql"
    ETC = "etc"


VOLUME_PURPOSES = {
    VolumeType.DATA: "Artifactory data storage",
    VolumeType.LOGS: "Artifactory logs",
    VolumeType.BACKUP: "Artifactory backup storage",
    VolumeType.POSTGRESQL: "PostgreSQL database storage",
    VolumeType.ETC: "Artifactory configuration",
}

DEFAULT_SIZES: Mapping[VolumeType, str] = {
    VolumeType.DATA: "10G",
    VolumeType.LOGS: "3G",
    VolumeType.BACKUP: "20G",
    VolumeType.POSTGRESQL: "15G",
    VolumeType.ETC: "1G",
}


def _none_to_empty(value: object) -> object:
    """Docker reports a volume without labels or options as `null`."""
    return {} if value is None else value


type _Settings = Annotated[dict[str, str], BeforeValidator(_none_to_empty)]


class Volume(BaseModel):
    """A volume as described by `docker volume inspect`."""

    model_config = ConfigDict(extra="allow")

    name: str = Field(alias="Name")
    driver: str = Field(alias="Driver")
    mountpoint: str = Field(alias="Mountpoint")
    labels: _Settings = Field(alias="Labels", default_factory=dict)
    options: _Settings = Field(alias="Options", default_factory=dict)

    @property
    def directory(self) -> Path | None:
        """The host directory that holds the data, if the user chose one."""
        device = self.options.get("device")
        return Path(device) if device and self.options.get("o") == "bind" else None


_VOLUMES = TypeAdapter(list[Volume])


def _now() -> datetime.datetime:
    return datetime.datetime.now().astimezone()


def _timestamp() -> str:
    return _now().strftime("%Y%m%d%H%M%S")


_BACKUP_NAME = re.compile(r"(?P<volume>.+)_\d{14}\.(tar(\.gz)?|tgz)")


def _source_volume(backup_file: Path) -> str:
    """Name the volume a backup file was made from.

    Backup files are called `<volume>_<timestamp>.tar[.gz]`. A renamed file
    gives its name without extensions.
    """
    match = _BACKUP_NAME.fullmatch(backup_file.name)
    if match:
        return match["volume"]
    name = backup_file.name
    for suffix in (".tar.gz", ".tgz", ".tar"):
        name = name.removesuffix(suffix)
    return name


def _human_size(size: float) -> str:
    """Format a number of bytes, such as `1.50 MB`."""
    for unit in ("B", "KB", "MB", "GB"):
        if size < BYTES_PER_UNIT:
            return f"{size:.2f} {unit}"
        size /= BYTES_PER_UNIT
    return f"{size:.2f} TB"


class VolumeManager:
    """Manages Docker volumes for Artifactory."""

    def __init__(
        self,
        console: Console | None = None,
        volume_prefix: str = "artifactory",
        docker: DockerClient | None = None,
    ) -> None:
        """Initialize volume manager.

        Args:
            console: Console for output
            volume_prefix: Prefix for volume names
            docker: Client used to run Docker commands
        """
        self.console = console or Console()
        self.volume_prefix = volume_prefix
        self.docker = docker or DockerClient()

    def _volume_name(self, volume_type: VolumeType, suffix: str) -> str:
        return f"{self.volume_prefix}_{volume_type.value}_{suffix}"

    def names(self) -> list[str]:
        """List the names of all Artifactory volumes."""
        return self.docker.run(
            "volume", "ls", "--quiet", "--filter", f"name={self.volume_prefix}"
        ).split()

    def _inspect(self, *names: str) -> list[Volume]:
        output = self.docker.run("volume", "inspect", *names)
        try:
            return _VOLUMES.validate_json(output)
        except ValidationError as e:
            raise DockerError(
                f"Unexpected output from docker volume inspect: {e}"
            ) from e

    def list_volumes(self) -> list[Volume]:
        """List all Artifactory volumes."""
        names = self.names()
        return self._inspect(*names) if names else []

    def create_volume(
        self,
        volume_type: VolumeType,
        name_suffix: str | None = None,
        driver: str | None = None,
        driver_opts: Mapping[str, str] | None = None,
        labels: Mapping[str, str] | None = None,
        host_path: Path | None = None,
        display_name: str | None = None,
    ) -> str:
        """Create a new volume for Artifactory.

        Args:
            volume_type: Type of volume to create
            name_suffix: Optional suffix for volume name
            driver: Docker volume driver
            driver_opts: Driver options
            labels: Custom labels for the volume
            host_path: Optional explicit host path to bind to
            display_name: Optional human-readable name for the volume

        Returns:
            str: Name of created volume
        """
        name = self._volume_name(volume_type, name_suffix or _timestamp())
        options = dict(driver_opts or {})

        if host_path:
            host_path.mkdir(parents=True, exist_ok=True)
            options |= {
                "type": "none",
                "o": "bind",
                "device": str(host_path.absolute()),
            }
            driver = driver or "local"
            if driver != "local":
                self.console.print(
                    "[yellow]Warning: Using non-local driver with host path may not work as expected"
                )

        all_labels = {
            f"{LABEL_PREFIX}.managed-by": "sapo",
            f"{LABEL_PREFIX}.created-at": _now().isoformat(),
            f"{LABEL_PREFIX}.volume-type": volume_type.value,
            f"{LABEL_PREFIX}.purpose": VOLUME_PURPOSES[volume_type],
        }
        if display_name:
            all_labels[f"{LABEL_PREFIX}.display-name"] = display_name
        all_labels.update(labels or {})

        args = ["volume", "create", name]
        if driver:
            args += ["--driver", driver]
        for key, value in options.items():
            args += ["--opt", f"{key}={value}"]
        for key, value in all_labels.items():
            args += ["--label", f"{key}={value}"]

        self.docker.run(*args)
        self.console.print(f"[green]Created volume:[/] {name}")
        return name

    def delete_volume(self, volume_name: str, force: bool = False) -> None:
        """Delete a volume.

        Args:
            volume_name: Name of volume to delete
            force: Whether to force deletion
        """
        self.docker.run("volume", "rm", *(["--force"] if force else []), volume_name)
        self.console.print(f"[green]Deleted volume:[/] {volume_name}")

    def _discard(self, volume_name: str) -> None:
        """Remove a half-made volume without hiding the error that caused it."""
        try:
            self.delete_volume(volume_name, force=True)
        except DockerError as e:
            self.console.print(
                f"[yellow]Could not remove volume {volume_name}: {escape(str(e))}[/]"
            )

    def backup_volume(
        self, volume_name: str, backup_path: Path, compress: bool = False
    ) -> Path:
        """Backup a volume to a tar file.

        Args:
            volume_name: Name of volume to backup
            backup_path: Directory to save backup
            compress: Whether to compress the backup with gzip

        Returns:
            Path: The backup file
        """
        backup_file = self._backup(volume_name, backup_path, compress)
        self.console.print(
            "[green]Volume metadata saved to:[/] "
            f"{escape(str(self._metadata_file(backup_file)))}"
        )
        self.console.print(
            f"[green]Volume backup completed:[/] {escape(str(backup_file))}"
        )
        return backup_file

    @staticmethod
    def _metadata_file(backup_file: Path) -> Path:
        stem = backup_file.name.removesuffix(".gz").removesuffix(".tar")
        return backup_file.with_name(f"{stem}_metadata.json")

    def _backup(self, volume_name: str, backup_path: Path, compress: bool) -> Path:
        """Write a backup and its metadata file without reporting on them."""
        # `docker run -v` would silently create a missing volume
        [volume] = self._inspect(volume_name)

        backup_path = backup_path.absolute()
        backup_path.mkdir(parents=True, exist_ok=True)
        stem = f"{volume_name}_{_timestamp()}"
        backup_file = backup_path / f"{stem}.tar{'.gz' if compress else ''}"

        with self.console.status(f"Backing up {volume_name}..."):
            self.docker.run_script(
                BACKUP_SCRIPT.format(flags="-czf" if compress else "-cf"),
                backup_file.name,
                mounts={volume_name: "/source", str(backup_path): "/backup"},
            )

        if not backup_file.is_file():
            raise DockerError(f"Docker cannot write to {backup_path} on this computer")

        self._metadata_file(backup_file).write_text(
            volume.model_dump_json(by_alias=True, indent=2)
        )
        return backup_file

    def restore_volume(self, backup_file: Path, volume_name: str) -> None:
        """Replace everything in a volume with the contents of a backup.

        Args:
            backup_file: Path to backup file
            volume_name: Name of the volume to overwrite
        """
        backup_file = backup_file.absolute()
        if not backup_file.is_file():
            raise DockerError(f"Backup file not found: {backup_file}")
        # `docker run -v` would silently create a missing volume, or accept a path
        self._inspect(volume_name)

        gzip = "z" if backup_file.suffix in {".gz", ".tgz"} else ""
        with self.console.status(f"Restoring to {volume_name}..."):
            self.docker.run_script(
                RESTORE_SCRIPT.format(flags=f"-x{gzip}pf"),
                backup_file.name,
                mounts={volume_name: "/target", str(backup_file.parent): "/backup"},
            )
        self.console.print(f"[green]Volume restore completed to:[/] {volume_name}")

    def restore_to_new_volume(self, backup_file: Path, volume_type: VolumeType) -> str:
        """Create a volume and restore a backup into it.

        Args:
            backup_file: Path to backup file
            volume_type: Type of volume to create

        Returns:
            str: Name of the new volume
        """
        timestamp = _timestamp()
        name = self.create_volume(
            volume_type,
            f"restored_{timestamp}",
            labels={
                # Original volume name, taken from the backup file name
                f"{LABEL_PREFIX}.restored-from": _source_volume(backup_file),
                f"{LABEL_PREFIX}.restored-at": _now().isoformat(),
                f"{LABEL_PREFIX}.backup-file": backup_file.name,
            },
            display_name=f"Restored {volume_type.value} ({timestamp})",
        )
        try:
            self.restore_volume(backup_file, name)
        except DockerError:
            self._discard(name)
            raise
        return name

    def get_volume_size(self, volume_name: str) -> str | None:
        """Get the size of a volume, or None if it cannot be measured."""
        try:
            output = self.docker.run(
                "run",
                "--rm",
                "-v",
                f"{volume_name}:/volume",
                HELPER_IMAGE,
                "du",
                "-sb",
                "/volume",
            )
            # Output is like "12345 /volume"
            return _human_size(int(output.split()[0]))
        except (DockerError, ValueError, IndexError) as e:
            self.console.print(
                f"[yellow]Could not determine volume size: {escape(str(e))}[/]"
            )
            return None

    def display_volumes(self) -> None:
        """Display information about all Artifactory volumes."""
        volumes = self.list_volumes()
        if not volumes:
            self.console.print("[yellow]No Artifactory volumes found.[/]")
            return

        table = Table(title="Artifactory Docker Volumes")
        table.add_column("Name", style="cyan")
        table.add_column("Driver", style="green")
        table.add_column("Size", style="magenta")
        table.add_column("Type", style="yellow")
        table.add_column("Mountpoint", style="blue")
        for volume in volumes:
            table.add_row(
                volume.name,
                volume.driver,
                self.get_volume_size(volume.name) or "Unknown",
                volume.labels.get(f"{LABEL_PREFIX}.volume-type", "Unknown"),
                volume.mountpoint,
            )
        self.console.print(table)

    def _check_unchanged(
        self, volume: Volume, driver: str | None, size: str | None, path: Path | None
    ) -> None:
        """Refuse options that an existing volume would silently ignore."""
        requested = {
            "driver": (driver, volume.driver),
            "size": (size, volume.options.get("size")),
            "directory": (path and path.absolute(), volume.directory),
        }
        for name, (new, old) in requested.items():
            if new and new != old:
                raise DockerError(
                    f"Volume {volume.name} already exists with {name} {old or 'unset'}, "
                    f"so it cannot get {new}"
                )

    def create_volume_set(
        self,
        name_suffix: str | None = None,
        driver: str | None = None,
        sizes: Mapping[VolumeType, str] | None = None,
        host_paths: Mapping[VolumeType, Path] | None = None,
        volume_types: Iterable[VolumeType] = VolumeType,
    ) -> dict[VolumeType, str]:
        """Create the volumes for Artifactory that do not exist yet.

        If one cannot be created, the new ones are removed again. Volumes that
        existed before are never removed.

        Args:
            name_suffix: Optional suffix for volume names
            driver: Docker volume driver
            sizes: Size by volume type, for drivers other than `local`
            host_paths: Optional host path by volume type
            volume_types: Types of volume to create

        Returns:
            Dict[VolumeType, str]: Map of volume types to volume names
        """
        name_suffix = name_suffix or _timestamp()
        host_paths = host_paths or {}
        sizes = sizes or {}
        volumes = {t: self._volume_name(t, name_suffix) for t in volume_types}
        existing = {v.name: v for v in self.list_volumes()}
        for volume_type, name in volumes.items():
            if volume := existing.get(name):
                self._check_unchanged(
                    volume, driver, sizes.get(volume_type), host_paths.get(volume_type)
                )

        # The local driver does not support sizes
        all_sizes = {} if driver in {None, "local"} else {**DEFAULT_SIZES, **sizes}
        created: list[str] = []
        try:
            for volume_type, name in volumes.items():
                if name in existing:
                    self.console.print(f"Using existing volume: {name}")
                    continue
                size = all_sizes.get(volume_type)
                self.create_volume(
                    volume_type,
                    name_suffix,
                    driver=driver,
                    driver_opts={"size": size} if size else None,
                    host_path=host_paths.get(volume_type),
                    display_name=f"Artifactory {volume_type.value}",
                )
                created.append(name)
        except BaseException:  # also Ctrl+C
            for name in created:
                self._discard(name)
            raise
        return volumes

    def generate_compose_volumes(
        self, volumes: Mapping[VolumeType, str]
    ) -> dict[str, dict[str, bool]]:
        """Generate the `volumes` section of docker-compose.yml."""
        return {name: {"external": True} for name in volumes.values()}

    def migrate_data(
        self, source_volume: str, target_volume: str, temp_dir: Path
    ) -> None:
        """Replace the contents of one volume with those of another.

        Args:
            source_volume: Source volume name
            target_volume: Target volume name
            temp_dir: Temporary directory for backup
        """
        if source_volume == target_volume:
            raise DockerError(
                f"Source and target are both {source_volume}; "
                "replacing a volume with itself could destroy its data"
            )
        source, target = self._inspect(source_volume, target_volume)
        if source.directory and target.directory:
            source_dir = source.directory.resolve()
            target_dir = target.directory.resolve()
            if source_dir == target_dir:
                raise DockerError(
                    f"{source_volume} and {target_volume} both use {source_dir}, "
                    "so replacing one could destroy the data of both"
                )
            if source_dir.is_relative_to(target_dir) or target_dir.is_relative_to(
                source_dir
            ):
                raise DockerError(
                    f"{source_dir} and {target_dir} must not contain each other; "
                    f"replacing {target_volume} from {source_volume} could destroy data"
                )
        temp_dir.mkdir(parents=True, exist_ok=True)
        # Under temp_dir so that Docker can mount it. If the restore fails, the
        # source is untouched, so nothing is lost by deleting the copy.
        with tempfile.TemporaryDirectory(
            dir=temp_dir, ignore_cleanup_errors=True
        ) as scratch:
            backup_file = self._backup(source_volume, Path(scratch), compress=True)
            self.restore_volume(backup_file, target_volume)
        if Path(scratch).exists():
            self.console.print(
                f"[yellow]Could not remove temporary backup:[/] {escape(scratch)}"
            )

    def import_directory(
        self,
        source_path: Path,
        volume_type: VolumeType,
        name_suffix: str | None = None,
        driver: str | None = None,
    ) -> str:
        """Copy a host directory into a volume.

        Args:
            source_path: Directory to copy
            volume_type: Type of volume to create
            name_suffix: Optional suffix for volume name
            driver: Docker volume driver

        Returns:
            str: Name of the volume
        """
        source_path = source_path.absolute()
        name_suffix = name_suffix or f"imported_{_timestamp()}"
        if self._volume_name(volume_type, name_suffix) in self.names():
            raise DockerError(f"A {volume_type} volume named {name_suffix} exists")
        name = self.create_volume(
            volume_type,
            name_suffix,
            driver=driver,
            labels={
                f"{LABEL_PREFIX}.migrated-from": str(source_path),
                f"{LABEL_PREFIX}.migrated-at": _now().isoformat(),
            },
            display_name=f"Imported {volume_type.value} from {source_path.name}",
        )
        try:
            with self.console.status(f"Importing {escape(str(source_path))}..."):
                self.docker.run_script(
                    "cp -a /source/. /target/",
                    mounts={name: "/target", str(source_path): "/source"},
                )
        except DockerError:
            self._discard(name)
            raise
        self.console.print(f"[green]Imported {escape(str(source_path))} to:[/] {name}")
        return name

    def analyze_data_usage(self, volume_name: str) -> dict[str, str]:
        """Display and return the size of each top-level entry in a volume."""
        # `docker run -v` would silently create a missing volume
        self._inspect(volume_name)

        output = self.docker.run_script(USAGE_SCRIPT, mounts={volume_name: "/volume"})
        usage: dict[str, str] = {}
        for line in output.splitlines():
            match line.split(maxsplit=1):
                case [size, path]:
                    usage[Path(path).name] = size
                case _:  # not a usage line
                    continue

        table = Table(title=f"Data Usage Analysis for {volume_name}")
        table.add_column("Directory/File", style="cyan")
        table.add_column("Size", style="magenta")
        for name, size in usage.items():
            table.add_row(escape(name), size)
        self.console.print(table)
        total = self.get_volume_size(volume_name) or "Unknown"
        self.console.print(f"[bold]Total volume size:[/] {total}")
        return usage
