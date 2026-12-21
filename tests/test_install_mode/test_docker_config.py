"""Tests for the settings and files of a Docker installation."""

import os
import stat
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from sapo.cli.install_mode.docker.client import DockerError
from sapo.cli.install_mode.docker.config import DockerConfig, read_env, resolve
from sapo.cli.install_mode.docker.files import render_compose, write_files
from sapo.cli.install_mode.docker.volume import VolumeType


def new(path: Path, *existing: str, **options: object) -> DockerConfig:
    """Resolve a request against a directory and the volumes that exist."""
    request = DockerConfig.model_validate({"data_dir": path, **options})
    return resolve(request, existing)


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


def test_directories_are_separate(tmp_path: Path) -> None:
    """Two installations share nothing."""
    one, other = new(tmp_path / "a"), new(tmp_path / "b")

    assert one.project != other.project
    assert not {*one.volumes.values()} & {*other.volumes.values()}
    assert compose(one)["name"] == one.project


def test_nothing_has_a_global_name(tmp_path: Path) -> None:
    """Fixed names would collide with other installations."""
    parsed = compose(new(tmp_path))

    assert "networks" not in parsed
    assert not [s for s in parsed["services"].values() if "container_name" in s]


def test_directories(tmp_path: Path) -> None:
    """Artifactory uses directories, and PostgreSQL a volume."""
    config = new(tmp_path)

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
    config = new(tmp_path, use_named_volumes=True)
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
    config = new(tmp_path, version="7.1.2", port=8099)
    write_files(config)
    settings = read_env(config.env_file)

    text = render_compose(config)
    unused = {name for name in settings if f"${{{name}" not in text}
    assert unused == {"SAPO_INSTALL_ID", "SAPO_STORAGE"}
    assert settings["ARTIFACTORY_VERSION"] == "7.1.2"
    assert settings["ARTIFACTORY_PORT"] == "8099"


def test_secrets_stay_in_one_private_file(tmp_path: Path) -> None:
    """Other users of the computer cannot read the passwords."""
    config = new(tmp_path)
    write_files(config)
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
        config = new(tmp_path / str(i))
        write_files(config)
        password = read_env(config.env_file)["POSTGRES_PASSWORD"]
        assert password.replace("-", "").replace("_", "").isalnum()


def test_update_changes_only_version_and_port(tmp_path: Path) -> None:
    """Everything else in the file belongs to the user or to the data."""
    config = new(tmp_path, version="7.1.2")
    write_files(config)
    text = config.env_file.read_text().replace("-Xmx2g", "-Xmx8g -Da=b # c")
    config.env_file.write_text(f"{text}\n# note\nMINE='1\n2'\n")
    before = config.env_file.read_text()

    write_files(new(tmp_path, version="7.2.0", port=9000))

    assert config.env_file.read_text() == before.replace("7.1.2", "7.2.0").replace(
        "8082", "9000"
    )


def test_update_keeps_version_and_port(tmp_path: Path) -> None:
    """Applying a changed setting must not downgrade Artifactory."""
    write_files(new(tmp_path, version="99.1.2", port=9000))

    config = new(tmp_path)

    assert (config.version, config.port) == ("99.1.2", 9000)


def test_downgrade_is_refused(tmp_path: Path) -> None:
    """An older version cannot use a newer database."""
    config = new(tmp_path, version="7.10.0")
    write_files(config)
    volumes = config.volumes.values()
    for directory in config.directories.values():
        directory.mkdir()

    with pytest.raises(DockerError, match=r"older version 7\.9\.9"):
        new(tmp_path, *volumes, version="7.9.9")
    with pytest.raises(DockerError, match="not clear"):
        new(tmp_path, *volumes, version="latest")
    assert new(tmp_path, *volumes, version="7.10.0").version == "7.10.0"
    # Nothing has been stored yet
    assert new(tmp_path, version="7.9.9").version == "7.9.9"


@pytest.mark.parametrize("named", [True, False])
def test_storage_cannot_change(tmp_path: Path, named: bool) -> None:
    """The database would refer to files that are not there."""
    write_files(new(tmp_path, use_named_volumes=named))

    with pytest.raises(DockerError, match="without" if not named else "with --use"):
        new(tmp_path, use_named_volumes=not named)


def test_moved_directory_keeps_its_database(tmp_path: Path) -> None:
    """The identity is in the file, not in the path."""
    config = new(tmp_path / "a")
    write_files(config)
    (tmp_path / "a").rename(tmp_path / "b")

    assert new(tmp_path / "b").volumes == config.volumes


def test_backup_volume_stays(tmp_path: Path) -> None:
    """Leaving the option out later must not detach the volume."""
    paths = {VolumeType.BACKUP: tmp_path / "backups"}
    config = new(tmp_path, use_named_volumes=True, host_paths=paths)
    write_files(config)

    update = new(tmp_path, *config.volumes.values(), use_named_volumes=True)

    assert update.volumes == config.volumes


@pytest.mark.parametrize(
    ("old", "text"),
    [
        ("POSTGRES_PASSWORD=", "export POSTGRES_PASSWORD="),
        ("POSTGRES_PASSWORD=", "POSTGRES_PASSWORD ="),
        ("SAPO_INSTALL_ID=", "# SAPO_INSTALL_ID="),
        ("ARTIFACTORY_PORT=", "ARTIFACTORY_PORT=x"),
    ],
)
def test_unclear_settings_are_refused(tmp_path: Path, old: str, text: str) -> None:
    """A guess would replace the only copy of the password."""
    config = new(tmp_path)
    write_files(config)
    changed = config.env_file.read_text().replace(old, text)
    config.env_file.write_text(changed)

    with pytest.raises(DockerError, match=old.strip("=") + "|port"):
        new(tmp_path)
    assert config.env_file.read_text() == changed


def test_failed_write_keeps_the_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk must not leave an empty file behind."""
    config = new(tmp_path)
    write_files(config)
    before = config.env_file.read_text()

    def fail(*_: object, **__: object) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(Path, "write_text", fail)
    with pytest.raises(OSError, match="No space"):
        write_files(config)

    assert config.env_file.read_text() == before
