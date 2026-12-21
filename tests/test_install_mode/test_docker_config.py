"""Tests for the settings and files of a Docker installation."""

import os
import stat
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from sapo.cli.install_mode.docker.config import DockerConfig
from sapo.cli.install_mode.docker.files import read_env, render_compose, write_files
from sapo.cli.install_mode.docker.volume import VolumeType


def compose(config: DockerConfig) -> dict[str, Any]:
    """Render and parse the Compose file."""
    parsed: dict[str, Any] = yaml.safe_load(render_compose(config))
    return parsed


def mounts(config: DockerConfig, service: str = "artifactory") -> dict[str, str]:
    """Return what a service mounts, by source."""
    volumes: list[str] = compose(config)["services"][service]["volumes"]
    return {source: target for source, _, target in (v.partition(":") for v in volumes)}


@pytest.mark.parametrize("port", [0, -1, 65536, 99999])
def test_port_range(port: int) -> None:
    """A port that cannot exist is rejected."""
    with pytest.raises(ValidationError):
        DockerConfig(version="7.1.2", port=port)


def test_project_identifies_the_directory(tmp_path: Path) -> None:
    """The version does not matter, but the directory does, however it is written."""
    config = DockerConfig(version="7.1.2", data_dir=tmp_path / "a")
    newer = DockerConfig(version="7.2.0", data_dir=tmp_path / "b" / ".." / "a")
    other = DockerConfig(version="7.1.2", data_dir=tmp_path / "b")

    assert config.project == newer.project != other.project
    assert config.volumes == newer.volumes
    assert not {*config.volumes.values()} & {*other.volumes.values()}
    assert compose(config)["name"] == config.project


def test_nothing_has_a_global_name(tmp_path: Path) -> None:
    """Fixed names would collide with other installations."""
    parsed = compose(DockerConfig(version="7.1.2", data_dir=tmp_path))

    assert "networks" not in parsed
    assert not [s for s in parsed["services"].values() if "container_name" in s]


def test_directories(tmp_path: Path) -> None:
    """Artifactory uses directories, and PostgreSQL a volume."""
    config = DockerConfig(version="7.1.2", data_dir=tmp_path)

    home = "/var/opt/jfrog/artifactory"
    assert mounts(config) == {
        "../data": f"{home}/data",
        "../logs": f"{home}/log",
        "../backup": f"{home}/backup",
        "../etc": f"{home}/etc",
    }
    assert {(config.compose_dir / m).resolve() for m in mounts(config)} == {
        *config.directories.values()
    }
    assert mounts(config, "postgres") == {
        config.volumes[VolumeType.POSTGRESQL]: "/var/lib/postgresql/data"
    }


def test_named_volumes(tmp_path: Path) -> None:
    """Every volume that is created is used, and backup only when asked for."""
    config = DockerConfig(version="7.1.2", data_dir=tmp_path, use_named_volumes=True)
    paths = {VolumeType.BACKUP: tmp_path}
    with_backup = config.model_copy(update={"host_paths": paths})

    assert VolumeType.BACKUP not in config.volumes
    assert VolumeType.BACKUP in with_backup.volumes
    for each in (config, with_backup):
        assert not each.directories
        names = {*mounts(each), *mounts(each, "postgres")}
        assert names == {*each.volumes.values()} == {*compose(each)["volumes"]}


def test_every_setting_is_used(tmp_path: Path) -> None:
    """Changing a value in .env must have an effect."""
    config = DockerConfig(version="7.1.2", port=8099, data_dir=tmp_path)
    write_files(config)
    settings = read_env(config.env_file)

    text = render_compose(config)
    assert {name for name in settings if f"${{{name}" not in text} == set()
    assert settings["ARTIFACTORY_VERSION"] == "7.1.2"
    assert settings["ARTIFACTORY_PORT"] == "8099"


def test_secrets_stay_in_one_private_file(tmp_path: Path) -> None:
    """Other users of the computer cannot read the passwords."""
    config = DockerConfig(version="7.1.2", data_dir=tmp_path)
    config.compose_dir.mkdir()
    config.env_file.write_text("POSTGRES_USER=me\n")
    config.env_file.chmod(0o644)

    write_files(config)

    if os.name == "posix":
        assert stat.S_IMODE(config.env_file.stat().st_mode) == 0o600
    settings = read_env(config.env_file)
    others = [p for p in tmp_path.rglob("*") if p.is_file() and p != config.env_file]
    assert others == [config.compose_dir / "docker-compose.yml"]
    for name in ("POSTGRES_PASSWORD", "JF_SHARED_SECURITY_JOINKEY"):
        assert len(settings[name]) >= 32
        assert settings[name] not in others[0].read_text()


def test_generated_values_need_no_quoting(tmp_path: Path) -> None:
    """Compose would interpret characters such as `$`, `#` and quotes."""
    for i in range(200):
        config = DockerConfig(version="7.1.2", data_dir=tmp_path / str(i))
        write_files(config)
        password = read_env(config.env_file)["POSTGRES_PASSWORD"]
        assert password.replace("-", "").replace("_", "").isalnum()


def test_reinstall_keeps_settings(tmp_path: Path) -> None:
    """The database only accepts the password it was created with."""
    config = DockerConfig(version="7.1.2", data_dir=tmp_path)
    write_files(config)
    first = read_env(config.env_file)
    text = config.env_file.read_text().replace("-Xmx2g", "-Xmx8g -Da=b # c")
    config.env_file.write_text(f"{text}\n# note\nMINE=1\n")

    write_files(config.model_copy(update={"version": "7.2.0", "port": 9000}))

    assert read_env(config.env_file) == {
        **first,
        "JF_SHARED_EXTRAJAVAOPTS": "-Xms512m -Xmx8g -Da=b # c",
        "MINE": "1",
        "ARTIFACTORY_VERSION": "7.2.0",
        "ARTIFACTORY_PORT": "9000",
    }


def test_failed_write_keeps_the_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk must not leave an empty file behind."""
    config = DockerConfig(version="7.1.2", data_dir=tmp_path)
    write_files(config)
    before = config.env_file.read_text()

    def fail(*_: object, **__: object) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(Path, "write_text", fail)
    with pytest.raises(OSError, match="No space"):
        write_files(config)

    assert config.env_file.read_text() == before
