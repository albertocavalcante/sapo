"""Tests for volume management, run against directories instead of Docker."""

import json
import os
import tarfile
from pathlib import Path

import pytest
from rich.console import Console

from sapo.cli.install_mode.docker.client import DockerError
from sapo.cli.install_mode.docker.volume import (
    VolumeManager,
    VolumeType,
    _human_size,
)
from tests.fake_docker import FakeDocker

LABEL = "com.jfrog.artifactory"

needs_modes = pytest.mark.skipif(os.name == "nt", reason="Windows has no file modes")


@pytest.fixture
def manager(docker: FakeDocker) -> VolumeManager:
    """Create a VolumeManager that uses the fake Docker."""
    return VolumeManager(Console(quiet=True), docker=docker)


def options(docker: FakeDocker, flag: str) -> list[str]:
    """Return the values given for a flag in the last command."""
    call = docker.calls[-1]
    return [call[i + 1] for i, arg in enumerate(call) if arg == flag]


class TestCreate:
    """Creating single volumes."""

    def test_name_and_labels(self, docker: FakeDocker, manager: VolumeManager) -> None:
        """Standard labels are set, and custom ones are added."""
        name = manager.create_volume(
            VolumeType.BACKUP, "x", labels={"env": "dev"}, display_name="My backup"
        )

        assert name == "artifactory_backup_x"
        labels = docker.labels[name]
        assert labels is not None
        assert labels.pop(f"{LABEL}.created-at")
        assert labels == {
            f"{LABEL}.managed-by": "sapo",
            f"{LABEL}.volume-type": "backup",
            f"{LABEL}.purpose": "Artifactory backup storage",
            f"{LABEL}.display-name": "My backup",
            "env": "dev",
        }

    def test_default_suffix_is_a_timestamp(self, manager: VolumeManager) -> None:
        """Names are unique by default."""
        name = manager.create_volume(VolumeType.LOGS)

        assert name.removeprefix("artifactory_logs_").isdigit()

    def test_driver_options(self, docker: FakeDocker, manager: VolumeManager) -> None:
        """Driver and options are passed on."""
        manager.create_volume(
            VolumeType.DATA, "x", driver="nfs", driver_opts={"size": "1G", "a": "b"}
        )

        assert options(docker, "--driver") == ["nfs"]
        assert options(docker, "--opt") == ["size=1G", "a=b"]

    def test_host_path(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """A host path is created and bound with the local driver."""
        host_path = tmp_path / "a" / "b"

        manager.create_volume(VolumeType.DATA, "x", host_path=host_path)

        assert host_path.is_dir()
        assert options(docker, "--driver") == ["local"]
        assert options(docker, "--opt") == [
            "type=none",
            "o=bind",
            f"device={host_path}",
        ]


class TestCreateSet:
    """Creating all volumes at once."""

    def test_creates_every_type(self, manager: VolumeManager) -> None:
        """One volume of each type is created, ready for a Compose file."""
        volumes = manager.create_volume_set("prod")

        assert volumes == {t: f"artifactory_{t.value}_prod" for t in VolumeType}
        assert manager.generate_compose_volumes(volumes) == {
            name: {"external": True} for name in volumes.values()
        }

    @pytest.mark.parametrize(
        ("driver", "expected"), [("nfs", ["size=9G"]), ("local", []), (None, [])]
    )
    def test_size_only_for_other_drivers(
        self,
        docker: FakeDocker,
        manager: VolumeManager,
        driver: str | None,
        expected: list[str],
    ) -> None:
        """The local driver does not support sizes."""
        manager.create_volume_set("x", driver, sizes={VolumeType.ETC: "9G"})

        assert options(docker, "--opt") == expected

    def test_failure_removes_only_new_volumes(
        self, docker: FakeDocker, manager: VolumeManager
    ) -> None:
        """Rollback never deletes data that was there before."""
        docker.add_volume("artifactory_data_prod", db="precious")
        docker.failures["artifactory_backup_prod"] = "boom"

        with pytest.raises(DockerError, match="boom"):
            manager.create_volume_set("prod")

        assert list(docker.labels) == ["artifactory_data_prod"]
        assert docker.files("artifactory_data_prod") == {"db": "precious"}

    def test_failed_rollback_keeps_the_first_error(
        self, docker: FakeDocker, manager: VolumeManager
    ) -> None:
        """The cause is reported, not the cleanup problem."""
        docker.failures = {"artifactory_logs": "first", "volume rm": "second"}

        with pytest.raises(DockerError, match="first"):
            manager.create_volume_set("x")


class TestList:
    """Listing volumes."""

    def test_empty(self, manager: VolumeManager) -> None:
        """No volumes is not an error."""
        assert manager.list_volumes() == []

    def test_reads_docker_details(
        self, docker: FakeDocker, manager: VolumeManager
    ) -> None:
        """Volumes made without labels are supported."""
        docker.add_volume("artifactory_data")
        docker.add_volume("unrelated")

        [volume] = manager.list_volumes()

        assert (volume.name, volume.driver) == ("artifactory_data", "local")
        assert volume.labels == {}

    def test_unexpected_output(
        self, manager: VolumeManager, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Output that cannot be read is an error, not an empty list."""
        monkeypatch.setattr(manager.docker, "run", lambda *_: "not json")

        with pytest.raises(DockerError, match="Unexpected output"):
            manager.list_volumes()


class TestBackupAndRestore:
    """Moving data in and out of volumes."""

    @pytest.mark.parametrize("compress", [False, True])
    def test_round_trip(
        self,
        docker: FakeDocker,
        manager: VolumeManager,
        tmp_path: Path,
        compress: bool,
    ) -> None:
        """Restoring replaces the target with exactly what was backed up."""
        docker.add_volume("source", a="1", **{".hidden": "2"})
        docker.add_volume("target", old="x", **{".old": "x"})

        backup = manager.backup_volume("source", tmp_path / "out", compress=compress)
        manager.restore_volume(backup, "target")

        assert backup.name.endswith(".tar.gz" if compress else ".tar")
        assert docker.files("target") == {"a": "1", ".hidden": "2"}
        [metadata] = (tmp_path / "out").glob("*_metadata.json")
        assert json.loads(metadata.read_text())["Scope"] == "local"

    def test_relative_paths(
        self,
        docker: FakeDocker,
        manager: VolumeManager,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Docker would read a relative path as a volume name."""
        monkeypatch.chdir(tmp_path)
        docker.add_volume("v", a="1")

        backup = manager.backup_volume("v", Path("backups"))
        manager.restore_volume(backup.relative_to(tmp_path), "v")

        assert backup.parent == tmp_path / "backups"
        assert docker.files("v") == {"a": "1"}
        assert "backups" not in docker.labels

    @pytest.mark.parametrize("name", ["my backup.tar", "$(touch pwned).tar", "a;b.tar"])
    def test_file_name_is_not_shell_code(
        self,
        docker: FakeDocker,
        manager: VolumeManager,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        name: str,
    ) -> None:
        """Spaces and shell characters in the file name are harmless."""
        monkeypatch.chdir(tmp_path)
        docker.add_volume("v", a="1")
        backup = manager.backup_volume("v", tmp_path).rename(tmp_path / name)

        manager.restore_volume(backup, "v")

        assert docker.files("v") == {"a": "1"}
        assert not (tmp_path / "pwned").exists()

    def test_unreadable_backup_leaves_target_alone(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """The backup is read before anything is deleted."""
        docker.add_volume("prod", db="precious")
        backup = tmp_path / "bad.tar"
        backup.write_text("junk" * 500)

        with pytest.raises(DockerError):
            manager.restore_volume(backup, "prod")

        assert docker.files("prod") == {"db": "precious"}

    def test_truncated_backup_leaves_target_alone(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """A partly readable backup is not enough to replace the data."""
        docker.add_volume("source", a="1" * 5000, b="2" * 5000)
        docker.add_volume("prod", db="precious")
        backup = manager.backup_volume("source", tmp_path)
        backup.write_bytes(backup.read_bytes()[:9000])

        with pytest.raises(DockerError):
            manager.restore_volume(backup, "prod")

        assert docker.files("prod") == {"db": "precious"}

    @needs_modes
    def test_restore_keeps_the_mode_of_the_volume(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """PostgreSQL refuses a data directory that others can read."""
        docker.add_volume("source", a="1").chmod(0o700)
        target = docker.add_volume("target")

        manager.restore_volume(manager.backup_volume("source", tmp_path), "target")

        assert target.stat().st_mode & 0o777 == 0o700

    @needs_modes
    def test_restore_of_a_handmade_archive_keeps_the_mode(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """An archive without an entry for the volume itself changes only files."""
        target = docker.add_volume("target", old="x")
        target.chmod(0o700)
        (tmp_path / "a").write_text("1")
        with tarfile.open(tmp_path / "hand.tar", "w") as tar:
            tar.add(tmp_path / "a", "a")

        manager.restore_volume(tmp_path / "hand.tar", "target")

        assert docker.files("target") == {"a": "1"}
        assert target.stat().st_mode & 0o777 == 0o700

    def test_leftovers_of_a_restore_are_not_backed_up(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """An interrupted restore does not affect later ones."""
        (docker.add_volume("v", a="1") / ".sapo-restore").mkdir()

        manager.restore_volume(manager.backup_volume("v", tmp_path), "v")

        assert docker.files("v") == {"a": "1"}

    @pytest.mark.parametrize("absolute", [True, False])
    def test_restore_needs_an_existing_volume(
        self,
        docker: FakeDocker,
        manager: VolumeManager,
        tmp_path: Path,
        absolute: bool,
    ) -> None:
        """A mistyped name or a host directory is not a target."""
        host = tmp_path / "host"
        host.mkdir()
        (host / "file").touch()
        docker.add_volume("source", a="1")
        backup = manager.backup_volume("source", tmp_path)

        with pytest.raises(DockerError, match="no such volume"):
            manager.restore_volume(backup, str(host) if absolute else "typo")

        assert (host / "file").exists()
        assert list(docker.labels) == ["source"]

    def test_backup_that_never_arrives_is_an_error(
        self, manager: VolumeManager, tmp_path: Path, docker: FakeDocker
    ) -> None:
        """Docker may run on a machine that does not share this directory."""
        docker.add_volume("v")
        docker.skip_scripts = True

        with pytest.raises(DockerError, match="cannot write"):
            manager.backup_volume("v", tmp_path)

    def test_migrate_survives_a_stuck_temporary_file(
        self,
        docker: FakeDocker,
        manager: VolumeManager,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The data has moved, so failing to clean up is only a warning."""
        docker.add_volume("a", x="1")
        docker.add_volume("b")

        def refuse(*_: object, **__: object) -> None:
            raise PermissionError("not yours")

        monkeypatch.setattr(os, "unlink", refuse)
        monkeypatch.setattr(os, "rmdir", refuse)
        manager.migrate_data("a", "b", tmp_path / "temp")

        assert docker.files("b") == {"x": "1"}

    def test_restore_to_new_volume(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """The new volume records where its data came from."""
        docker.add_volume("source", a="1")
        backup = manager.backup_volume("source", tmp_path)

        name = manager.restore_to_new_volume(backup, VolumeType.DATA)

        assert docker.files(name) == {"a": "1"}
        labels = docker.labels[name]
        assert labels is not None
        assert labels[f"{LABEL}.restored-from"] == "source"
        assert labels[f"{LABEL}.backup-file"] == backup.name

    @pytest.mark.parametrize(
        ("source", "renamed"),
        [
            ("artifactory_data_20260101", "artifactory_data_20260101"),
            ("artifactory_data_20260101", "mine"),
            ("artifactory_data_20260101", "my.vol"),
        ],
    )
    def test_restored_from_names_the_original_volume(
        self,
        docker: FakeDocker,
        manager: VolumeManager,
        tmp_path: Path,
        source: str,
        renamed: str,
    ) -> None:
        """The label holds the whole volume name, or the file name if renamed."""
        docker.add_volume(source, a="1")
        backup = manager.backup_volume(source, tmp_path, compress=True)
        if renamed != source:
            backup = backup.rename(tmp_path / f"{renamed}.tar.gz")

        name = manager.restore_to_new_volume(backup, VolumeType.DATA)

        labels = docker.labels[name]
        assert labels is not None
        assert labels[f"{LABEL}.restored-from"] == renamed

    def test_tgz_backup_name(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """A .tgz file made by sapo's naming scheme gives its volume name."""
        docker.add_volume("a.b", x="1")
        backup = manager.backup_volume("a.b", tmp_path, compress=True)
        backup = backup.rename(tmp_path / "a.b_20260101000000.tgz")

        name = manager.restore_to_new_volume(backup, VolumeType.DATA)

        labels = docker.labels[name]
        assert labels is not None
        assert labels[f"{LABEL}.restored-from"] == "a.b"

    def test_migrate_to_the_same_directory_is_refused(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """Two volumes can be two names for one directory."""
        path = tmp_path / "shared"
        source = manager.create_volume(VolumeType.DATA, "x", host_path=path)
        target = manager.create_volume(VolumeType.BACKUP, "x", host_path=path)
        docker.calls.clear()

        with pytest.raises(DockerError, match="both use"):
            manager.migrate_data(source, target, tmp_path / "temp")

        assert not [call for call in docker.calls if call[0] == "run"]

    def test_migrate_to_symlink_same_directory_is_refused(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """Symlinks pointing to the same host directory are refused before running."""
        real_dir = tmp_path / "real"
        real_dir.mkdir()
        link_dir = tmp_path / "link"
        link_dir.symlink_to(real_dir)
        source = manager.create_volume(VolumeType.DATA, "sym1", host_path=real_dir)
        target = manager.create_volume(VolumeType.BACKUP, "sym1", host_path=link_dir)
        docker.calls.clear()

        with pytest.raises(DockerError, match="both use"):
            manager.migrate_data(source, target, tmp_path / "temp")

        assert not [call for call in docker.calls if call[0] == "run"]

    def test_migrate_between_contained_directories_is_refused(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """Nested directories (directly or via symlink) are refused before running."""
        parent = tmp_path / "parent"
        child = parent / "nested"
        child.mkdir(parents=True)
        link_child = tmp_path / "child-link"
        link_child.symlink_to(child)

        v_parent = manager.create_volume(VolumeType.DATA, "p", host_path=parent)
        v_child = manager.create_volume(VolumeType.BACKUP, "c", host_path=child)
        v_link = manager.create_volume(VolumeType.LOGS, "l", host_path=link_child)
        docker.calls.clear()

        for src, dst in (
            (v_parent, v_child),
            (v_child, v_parent),
            (v_parent, v_link),
            (v_link, v_parent),
        ):
            with pytest.raises(DockerError, match="must not contain each other"):
                manager.migrate_data(src, dst, tmp_path / "temp")

        assert not [call for call in docker.calls if call[0] == "run"]

    def test_migrate_between_disjoint_directories_succeeds(
        self, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """Separate host directories remain allowed."""
        src_dir = tmp_path / "src"
        dst_dir = tmp_path / "dst"
        src_dir.mkdir()
        dst_dir.mkdir()
        source = manager.create_volume(VolumeType.DATA, "d1", host_path=src_dir)
        target = manager.create_volume(VolumeType.BACKUP, "d2", host_path=dst_dir)

        manager.migrate_data(source, target, tmp_path / "temp")

    def test_migrate_to_itself_is_refused(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """The only copy of the data is never replaced by its own archive."""
        docker.add_volume("a", x="1")
        calls = len(docker.calls)

        with pytest.raises(DockerError, match="both a"):
            manager.migrate_data("a", "a", tmp_path / "temp")

        assert len(docker.calls) == calls
        assert docker.files("a") == {"x": "1"}

    def test_migrate_does_not_report_the_scratch_backup(
        self, docker: FakeDocker, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """Only the restore is reported, as the backup is deleted at once."""
        docker.add_volume("a", x="1")
        docker.add_volume("b")
        loud = VolumeManager(Console(), docker=docker)

        loud.migrate_data("a", "b", tmp_path / "temp")

        out = capsys.readouterr().out
        assert "restore completed" in out
        assert "backup completed" not in out

    def test_stuck_scratch_directory_is_reported(
        self,
        docker: FakeDocker,
        capsys: pytest.CaptureFixture[str],
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A failed cleanup is a warning that names the directory."""
        docker.add_volume("a", x="1")
        docker.add_volume("b")

        def refuse(*_: object, **__: object) -> None:
            raise PermissionError("not yours")

        monkeypatch.setattr(os, "unlink", refuse)
        monkeypatch.setattr(os, "rmdir", refuse)
        VolumeManager(Console(), docker=docker).migrate_data(
            "a", "b", tmp_path / "temp"
        )

        assert "Could not remove temporary backup" in capsys.readouterr().out

    def test_failed_restore_removes_the_new_volume(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """No empty volume is left behind."""
        with pytest.raises(DockerError, match="not found"):
            manager.restore_to_new_volume(tmp_path / "gone.tar", VolumeType.DATA)

        assert docker.labels == {}

    def test_migrate(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """Data is copied and the temporary archive is removed."""
        docker.add_volume("a", x="1")
        docker.add_volume("b", old="2")

        manager.migrate_data("a", "b", tmp_path / "temp")

        assert docker.files("b") == docker.files("a") == {"x": "1"}
        assert list((tmp_path / "temp").iterdir()) == []

    def test_failed_migration_leaves_nothing_and_keeps_the_source(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """The temporary copy goes, the source volume is untouched."""
        docker.add_volume("a", x="1")
        docker.add_volume("b")
        docker.failures["/target"] = "disk full"

        with pytest.raises(DockerError, match="disk full"):
            manager.migrate_data("a", "b", tmp_path / "temp")

        assert docker.files("a") == {"x": "1"}
        assert list((tmp_path / "temp").iterdir()) == []


class TestUnknownVolume:
    """A mistyped name must not create or change anything."""

    def test_migrate(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """The target keeps its data."""
        docker.add_volume("prod", db="precious")

        with pytest.raises(DockerError, match="no such volume: typo"):
            manager.migrate_data("typo", "prod", tmp_path / "temp")

        assert list(docker.labels) == ["prod"]
        assert docker.files("prod") == {"db": "precious"}

    def test_backup_and_analyze(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """Nothing is written and no volume appears."""
        with pytest.raises(DockerError):
            manager.backup_volume("typo", tmp_path / "out")
        with pytest.raises(DockerError):
            manager.analyze_data_usage("typo")

        assert docker.labels == {}
        assert not (tmp_path / "out").exists()


class TestImport:
    """Importing a host directory."""

    def test_copies_and_labels(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """Files are copied and the origin is recorded."""
        source = tmp_path / "source"
        source.mkdir()
        (source / "a").write_text("1")

        name = manager.import_directory(source, VolumeType.DATA)

        assert docker.files(name) == {"a": "1"}
        labels = docker.labels[name]
        assert labels is not None
        assert labels[f"{LABEL}.migrated-from"] == str(source)

    def test_failure_removes_the_volume(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """A half-imported volume is not left behind."""
        docker.failures["cp -a"] = "disk full"

        with pytest.raises(DockerError, match="disk full"):
            manager.import_directory(tmp_path, VolumeType.DATA, "x")

        assert docker.labels == {}

    def test_existing_volume_is_refused(
        self, docker: FakeDocker, manager: VolumeManager, tmp_path: Path
    ) -> None:
        """Importing never overwrites files in another volume."""
        docker.add_volume("artifactory_data_x", db="precious")

        with pytest.raises(DockerError, match="exists"):
            manager.import_directory(tmp_path, VolumeType.DATA, "x")

        assert docker.files("artifactory_data_x") == {"db": "precious"}


class TestUsage:
    """Measuring volumes."""

    def test_analyze(self, docker: FakeDocker, manager: VolumeManager) -> None:
        """Every top-level entry is measured, including names with spaces."""
        docker.add_volume("v", **{"my file": "1", ".hidden": "2"})

        assert set(manager.analyze_data_usage("v")) == {"my file", ".hidden"}

    def test_unknown_size(self, docker: FakeDocker, manager: VolumeManager) -> None:
        """Size is optional information."""
        docker.failures["du -sb"] = "boom"

        assert manager.get_volume_size("v") is None

    @pytest.mark.parametrize(
        ("size", "text"),
        [
            (0, "0.00 B"),
            (1023, "1023.00 B"),
            (1024, "1.00 KB"),
            (1536 * 1024, "1.50 MB"),
            (5 * 1024**5, "5120.00 TB"),
        ],
    )
    def test_human_size(self, size: int, text: str) -> None:
        """Sizes use the largest fitting unit."""
        assert _human_size(size) == text


def test_backup_is_a_plain_tar(
    docker: FakeDocker, manager: VolumeManager, tmp_path: Path
) -> None:
    """Backups can be read without sapo."""
    docker.add_volume("v", a="1")

    with tarfile.open(manager.backup_volume("v", tmp_path)) as tar:
        assert "./a" in tar.getnames()
