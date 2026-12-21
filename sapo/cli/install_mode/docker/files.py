"""Generates the files that Docker Compose reads."""

import secrets
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .config import CONTAINER_PATHS, DockerConfig
from .volume import VolumeType

ENV_HEADER = """\
# Settings and passwords for this Artifactory installation. Keep this file: the
# database only accepts the password it was created with.
# `sapo install` keeps the values, except for the version and the port.
"""

_templates = Environment(  # noqa: S701  # nosec B701 - this is YAML, not HTML
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


def read_env(path: Path) -> dict[str, str]:
    """Read the settings in a `.env` file, or none if it does not exist."""
    if not path.exists():
        return {}
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    settings = [line.split("=", 1) for line in lines if not line.startswith("#")]
    return {item[0]: item[1] for item in settings if len(item) > 1}


def _env_settings(config: DockerConfig) -> dict[str, str]:
    """Combine new settings with those of an earlier installation."""
    return {
        "JF_SHARED_EXTRAJAVAOPTS": "-Xms512m -Xmx2g",
        "JF_SHARED_SECURITY_JOINKEY": secrets.token_hex(16),
        "POSTGRES_USER": "artifactory",
        "POSTGRES_PASSWORD": secrets.token_urlsafe(24),
        "POSTGRES_DB": "artifactory",
        "POSTGRES_MAX_CONNECTIONS": "300",
        **read_env(config.env_file),
        "ARTIFACTORY_VERSION": config.version,
        "ARTIFACTORY_PORT": str(config.port),
    }


def _write_private(path: Path, text: str) -> None:
    """Replace a file at once, so that nobody else can read it at any moment."""
    new = path.with_name(f"{path.name}.new")
    new.unlink(missing_ok=True)
    new.touch(mode=0o600)
    new.write_text(text, encoding="utf-8")
    new.replace(path)


def render_compose(config: DockerConfig) -> str:
    """Render the Compose file."""
    mounts = {
        config.volumes.get(volume_type, f"../{volume_type.value}"): target
        for volume_type, target in CONTAINER_PATHS.items()
        if volume_type in {**config.volumes, **config.directories}
    }
    return _templates.get_template("docker-compose.yml.j2").render(
        project=config.project,
        mounts=mounts,
        database=config.volumes[VolumeType.POSTGRESQL],
        volumes=config.volumes.values(),
    )


def write_files(config: DockerConfig) -> None:
    """Write the settings and the Compose file.

    Raises:
        OSError: If a file cannot be written
    """
    config.compose_dir.mkdir(parents=True, exist_ok=True)
    settings = "".join(f"{k}={v}\n" for k, v in _env_settings(config).items())
    _write_private(config.env_file, ENV_HEADER + settings)
    (config.compose_dir / "docker-compose.yml").write_text(
        render_compose(config), encoding="utf-8"
    )
