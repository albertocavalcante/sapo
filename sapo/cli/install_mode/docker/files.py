"""Generates the files that Docker Compose reads."""

import re
import secrets
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .config import CONTAINER_PATHS, DockerConfig, read_env
from .volume import VolumeType

ENV_HEADER = """\
# Settings and passwords of this Artifactory installation. Keep this file: without
# it, the database cannot be opened. To apply a change, run `sapo install` again.
"""
ENV_NOTE = """
# These belong to the data. Changing them here does not change them there.
"""

_templates = Environment(  # noqa: S701  # nosec B701 - this is YAML, not HTML
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


def render_env(config: DockerConfig) -> str:
    """Render the settings, or update the version and port in existing ones."""
    if config.env_file.exists():
        text = config.env_file.read_text(encoding="utf-8")
        changes = {
            "ARTIFACTORY_VERSION": config.version,
            "ARTIFACTORY_PORT": config.port,
        }
        for name, value in changes.items():
            text = re.sub(rf"^{name}=.*$", f"{name}={value}", text, flags=re.MULTILINE)
        return text
    settings = {
        "ARTIFACTORY_VERSION": config.version,
        "ARTIFACTORY_PORT": config.port,
        "JF_SHARED_EXTRAJAVAOPTS": "-Xms512m -Xmx2g",
        "POSTGRES_MAX_CONNECTIONS": 300,
    }
    identity = {
        "SAPO_INSTALL_ID": config.install_id,
        "SAPO_STORAGE": config.storage,
        "JF_SHARED_SECURITY_JOINKEY": secrets.token_hex(16),
        "POSTGRES_USER": "artifactory",
        "POSTGRES_PASSWORD": secrets.token_urlsafe(24),
        "POSTGRES_DB": "artifactory",
    }
    lines = [f"{name}={value}\n" for name, value in settings.items()]
    kept = [f"{name}={value}\n" for name, value in identity.items()]
    return "".join([ENV_HEADER, *lines, ENV_NOTE, *kept])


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


def write_files(config: DockerConfig) -> dict[str, str]:
    """Write the settings and the Compose file, and return the settings.

    Raises:
        OSError: If a file cannot be written
    """
    config.compose_dir.mkdir(parents=True, exist_ok=True)
    _write_private(config.env_file, render_env(config))
    (config.compose_dir / "docker-compose.yml").write_text(
        render_compose(config), encoding="utf-8"
    )
    return read_env(config.env_file)
