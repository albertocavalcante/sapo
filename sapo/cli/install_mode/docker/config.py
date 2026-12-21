"""What to install, and how that relates to an earlier installation."""

import secrets
from collections.abc import Collection
from pathlib import Path

import semver
from pydantic import BaseModel, Field, ValidationError

from sapo.cli.install_mode import DEFAULT_VERSION

from .client import DockerError
from .volume import VolumeType

# Where the Artifactory image keeps each kind of data. PostgreSQL has its own image.
CONTAINER_PATHS = {
    VolumeType.DATA: "/var/opt/jfrog/artifactory/data",
    VolumeType.LOGS: "/var/opt/jfrog/artifactory/log",
    VolumeType.BACKUP: "/var/opt/jfrog/artifactory/backup",
    VolumeType.ETC: "/var/opt/jfrog/artifactory/etc",
}
DEFAULT_PORT = 8082

# Settings that belong to the data. Another value would lock Artifactory out.
KEPT_SETTINGS = (
    "SAPO_INSTALL_ID",
    "SAPO_STORAGE",
    "ARTIFACTORY_VERSION",
    "ARTIFACTORY_PORT",
    "JF_SHARED_SECURITY_JOINKEY",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
)


class DockerConfig(BaseModel):
    """What to install, and where."""

    version: str = DEFAULT_VERSION
    port: int = Field(default=DEFAULT_PORT, ge=1, le=65535)
    data_dir: Path = Field(default=Path.home() / ".jfrog" / "artifactory")
    install_id: str = Field(default="", description="Set by `resolve`")
    use_named_volumes: bool = False
    has_backup_volume: bool = False
    volume_driver: str | None = None
    volume_sizes: dict[VolumeType, str] = {}
    host_paths: dict[VolumeType, Path] = {}

    @property
    def compose_dir(self) -> Path:
        """Directory of the generated files."""
        return self.data_dir / "docker"

    @property
    def env_file(self) -> Path:
        """File with the settings and passwords."""
        return self.compose_dir / ".env"

    @property
    def image(self) -> str:
        """Artifactory image to run."""
        return f"releases-docker.jfrog.io/jfrog/artifactory-oss:{self.version}"

    @property
    def project(self) -> str:
        """Compose project, which separates installations from each other."""
        return f"artifactory-{self.install_id}"

    @property
    def storage(self) -> str:
        """How the data is stored. This cannot change later."""
        return "volumes" if self.use_named_volumes else "directories"

    @property
    def volumes(self) -> dict[VolumeType, str]:
        """Docker volumes by type. PostgreSQL always uses one."""
        types = {VolumeType.POSTGRESQL}
        if self.use_named_volumes:
            # The backup volume is optional
            types = set(VolumeType)
            wanted = {*self.volume_sizes, *self.host_paths}
            if not self.has_backup_volume and VolumeType.BACKUP not in wanted:
                types.remove(VolumeType.BACKUP)
        return {t: f"artifactory_{t.value}_{self.install_id}" for t in sorted(types)}

    @property
    def directories(self) -> dict[VolumeType, Path]:
        """Host directories to mount by type, when not using named volumes."""
        if self.use_named_volumes:
            return {}
        return {t: self.data_dir.resolve() / t.value for t in CONTAINER_PATHS}


def read_env(path: Path) -> dict[str, str]:
    """Read the `NAME=value` lines of a `.env` file, if it exists."""
    if not path.exists():
        return {}
    lines = path.read_text(encoding="utf-8").splitlines()
    pairs = [line.partition("=") for line in lines]
    return {name: value for name, sep, value in pairs if sep and name.isidentifier()}


def _check_not_older(version: str, installed: str) -> None:
    """Refuse a version that may not be able to read the database."""
    if version == installed:
        return
    try:
        older = semver.Version.parse(version) < semver.Version.parse(installed)
    except ValueError as e:  # a tag such as `latest`
        raise DockerError(
            f"Artifactory {installed} is installed, and it is not clear whether "
            f"{version} is newer. Use versions such as {DEFAULT_VERSION}"
        ) from e
    if older:
        raise DockerError(
            f"Artifactory {installed} is installed, and its database does not work "
            f"with the older version {version}. If {installed} never started, set "
            "ARTIFACTORY_VERSION in .env back to the version that did"
        )


def _check_unused(config: DockerConfig, volumes: Collection[str]) -> None:
    """Refuse new storage that already has files in it.

    The containers take over the directories that they get, so those must not
    contain anything. Old Artifactory data does not fit a new database either.
    """
    database = config.volumes[VolumeType.POSTGRESQL]
    names = config.volumes
    new = [path for t, path in config.host_paths.items() if names[t] not in volumes]
    if database not in volumes:
        if left := sorted({*names.values()} & {*volumes}):
            raise DockerError(
                f"The database volume {database} is missing, but other volumes of "
                f"this installation exist: {', '.join(left)}. Restore the database, "
                "or use another --destination"
            )
        new += config.directories.values()
    for path in new:
        files = {p.name for p in path.iterdir()} if path.exists() else set[str]()
        if path != config.host_paths.get(VolumeType.POSTGRESQL):
            files.discard(".DS_Store")  # PostgreSQL does not accept it
        if files:
            raise DockerError(
                f"{path} is not empty, and its files do not belong to the database of "
                "this installation. Use an empty directory, such as a new one in it"
            )


def _check_complete(config: DockerConfig, volumes: Collection[str]) -> None:
    """Refuse to put empty storage next to a database that refers to files."""
    for volume_type in (VolumeType.DATA, VolumeType.ETC):
        directory = config.directories.get(volume_type)
        is_there = (
            directory.exists() if directory else config.volumes[volume_type] in volumes
        )
        if not is_there:
            raise DockerError(
                f"{directory or config.volumes[volume_type]} is missing, but the "
                "database of this installation exists. Restore it from a backup, or "
                "use another --destination"
            )


def resolve(config: DockerConfig, volumes: Collection[str]) -> DockerConfig:
    """Continue the installation in this directory, or start a new one.

    Args:
        config: The requested installation
        volumes: Names of the volumes that exist

    Raises:
        DockerError: If the request does not fit the existing data
        OSError: If a directory cannot be read
    """
    path = config.env_file
    if not path.exists():
        if any(config.compose_dir.glob("docker-compose.y*ml")):
            raise DockerError(
                f"{path}, which holds the password of the database, is missing. "
                "Restore that file, or use another --destination"
            )
        # Not derived from the directory, which may be moved and then used again
        config = config.model_copy(update={"install_id": secrets.token_hex(4)})
        _check_unused(config, volumes)
        return config

    env = read_env(path)
    if missing := [name for name in KEPT_SETTINGS if not env.get(name)]:
        raise DockerError(
            f"{path} does not set {', '.join(missing)}. It was changed, or written by "
            "an older version of sapo, whose installations cannot be updated. Use "
            f"another --destination, or delete {config.compose_dir} if Artifactory "
            "never ran from it"
        )
    installed = {
        "install_id": env["SAPO_INSTALL_ID"],
        "version": env["ARTIFACTORY_VERSION"],
        "port": env["ARTIFACTORY_PORT"],
    }
    asked = config.model_dump(include=config.model_fields_set & {"version", "port"})
    try:
        config = DockerConfig.model_validate(config.model_dump() | installed | asked)
    except ValidationError as e:
        raise DockerError(f"{path} has a value that cannot be used: {e}") from e
    if env["SAPO_STORAGE"] != config.storage:
        change = "without" if config.use_named_volumes else "with"
        raise DockerError(
            f"The installation in {config.data_dir} keeps its data in "
            f"{env['SAPO_STORAGE']}. Run this command {change} --use-volumes"
        )
    backup = f"artifactory_{VolumeType.BACKUP}_{config.install_id}"
    config = config.model_copy(update={"has_backup_volume": backup in volumes})
    if config.volumes[VolumeType.POSTGRESQL] in volumes:
        _check_not_older(config.version, env["ARTIFACTORY_VERSION"])
        _check_complete(config, volumes)
    _check_unused(config, volumes)
    return config
