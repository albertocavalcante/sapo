"""Settings for a Docker installation."""

import hashlib
from pathlib import Path

from pydantic import BaseModel, Field

from .volume import VolumeType

# Where the Artifactory image keeps each kind of data. PostgreSQL has its own image.
CONTAINER_PATHS = {
    VolumeType.DATA: "/var/opt/jfrog/artifactory/data",
    VolumeType.LOGS: "/var/opt/jfrog/artifactory/log",
    VolumeType.BACKUP: "/var/opt/jfrog/artifactory/backup",
    VolumeType.ETC: "/var/opt/jfrog/artifactory/etc",
}


class DockerConfig(BaseModel):
    """What to install, and where."""

    version: str
    port: int = Field(default=8082, ge=1, le=65535)
    data_dir: Path = Field(default=Path.home() / ".jfrog" / "artifactory")
    use_named_volumes: bool = False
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
    def install_id(self) -> str:
        """Identifies the installation in this directory, whatever its version."""
        path = str(self.data_dir.resolve())
        return hashlib.sha256(path.encode()).hexdigest()[:8]

    @property
    def project(self) -> str:
        """Compose project, which separates installations from each other."""
        return f"artifactory-{self.install_id}"

    @property
    def volumes(self) -> dict[VolumeType, str]:
        """Docker volumes by type. PostgreSQL always uses one."""
        types = {VolumeType.POSTGRESQL}
        if self.use_named_volumes:
            # The backup volume is optional
            wanted = {*self.volume_sizes, *self.host_paths}
            types = set(VolumeType) - ({VolumeType.BACKUP} - wanted)
        return {t: f"artifactory_{t.value}_{self.install_id}" for t in sorted(types)}

    @property
    def directories(self) -> dict[VolumeType, Path]:
        """Host directories to mount by type, when not using named volumes."""
        if self.use_named_volumes:
            return {}
        return {t: self.data_dir.resolve() / t.value for t in CONTAINER_PATHS}
