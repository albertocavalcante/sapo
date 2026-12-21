"""Tests for Artifactory installation."""

import hashlib
import os
import signal
import stat
import tarfile
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING
from unittest import mock
from unittest.mock import MagicMock, patch

import pytest
import requests
import typer

if TYPE_CHECKING:
    from collections.abc import Callable

from sapo.cli.artifactory import (
    ArtifactoryConfig,
    ArtifactoryPackage,
    get_default_dest_dir,
    install_artifactory,
    list_versions,
    show_info,
)
from sapo.cli.platform import Platform


def test_artifactory_package() -> None:
    """Test ArtifactoryPackage model."""
    pkg = ArtifactoryPackage(version="1.0.0", platform=Platform.DARWIN)
    assert pkg.version == "1.0.0"
    assert pkg.platform == Platform.DARWIN
    assert pkg.filename == "jfrog-artifactory-oss-1.0.0-darwin.tar.gz"

    # Test Windows package
    pkg = ArtifactoryPackage(version="1.0.0", platform=Platform.WINDOWS)
    assert pkg.filename == "jfrog-artifactory-oss-1.0.0-windows.zip"


def test_artifactory_config() -> None:
    """Test ArtifactoryConfig initialization and properties."""
    config = ArtifactoryConfig(
        version="1.0.0",
        platform=Platform.DARWIN,
        dest_dir=Path("/tmp"),
        keep_archive=True,
        verify_checksum=False,
        verbose=True,
    )

    assert config.version == "1.0.0"
    assert config.platform == Platform.DARWIN
    assert config.dest_dir == Path("/tmp")
    assert config.keep_archive is True
    assert config.verify_checksum is False
    assert config.verbose is True
    assert (
        config.base_url
        == "https://releases.jfrog.io/artifactory/bintray-artifactory/org/artifactory/oss"
    )

    # Test properties
    assert isinstance(config.package, ArtifactoryPackage)
    assert (
        config.download_url
        == f"{config.base_url}/jfrog-artifactory-oss/1.0.0/jfrog-artifactory-oss-1.0.0-darwin.tar.gz"
    )
    assert config.extract_path == Path("/tmp/artifactory-oss-1.0.0")
    assert config.download_path == Path(
        "/tmp/jfrog-artifactory-oss-1.0.0-darwin.tar.gz"
    )


def test_artifactory_config_validation() -> None:
    """Test ArtifactoryConfig validation."""
    # Test empty version
    with pytest.raises(ValueError, match="Version must be a non-empty string"):
        ArtifactoryConfig(version="")

    # Test invalid version format
    with pytest.raises(
        ValueError,
        match=r"Version must be in format X\.Y\.Z where X, Y, and Z are numbers",
    ):
        ArtifactoryConfig(version="1.0")

    # Test non-string version
    with pytest.raises(ValueError, match="Version must be a non-empty string"):
        ArtifactoryConfig(version=None)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]

    # Test invalid version formats
    invalid_versions = [
        "1",  # Missing minor and patch
        "1.0",  # Missing patch
        "1.0.0.0",  # Too many components
        "1.0.a",  # Non-numeric patch
        "a.b.c",  # Non-numeric components
        "v1.0.0",  # Leading 'v'
        "-1.0.0",  # Negative version
    ]
    for version in invalid_versions:
        with pytest.raises(
            ValueError,
            match=r"Version must be in format X\.Y\.Z where X, Y, and Z are numbers",
        ):
            ArtifactoryConfig(version=version)

    # Test valid version formats
    valid_versions = [
        "0.0.0",
        "1.0.0",
        "0.1.0",
        "0.0.1",
        "999.999.999",
    ]
    for version in valid_versions:
        config = ArtifactoryConfig(version=version)
        assert config.version == version


class FakeServer:
    """Stands in for `requests.get`: serves one archive and its checksum."""

    def __init__(self, archive: bytes, checksum: str | None = None) -> None:
        self.archive = archive
        self.checksum = checksum or hashlib.sha256(archive).hexdigest()
        self.checksum_status = 200
        self.on_archive: Callable[[], None] = lambda: None

    def get(self, url: str, **_options: object) -> MagicMock:
        response = MagicMock()
        response.__enter__.return_value = response
        response.ok = True
        if url.endswith(".sha256"):
            response.ok = self.checksum_status == 200
            response.status_code = self.checksum_status
            response.text = self.checksum
        else:
            self.on_archive()
            response.headers = {"content-length": str(len(self.archive))}
            response.iter_content.return_value = [self.archive]
        return response


def make_archive(directory: Path) -> bytes:
    """A real, tiny tar.gz in the layout the installer extracts."""
    source = directory / "src"
    (source / "artifactory-oss-7.98.17").mkdir(parents=True)
    (source / "artifactory-oss-7.98.17" / "README").write_text("hello")
    archive = directory / "made.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(source / "artifactory-oss-7.98.17", arcname="artifactory-oss-7.98.17")
    return archive.read_bytes()


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeServer:
    fake = FakeServer(make_archive(tmp_path))
    monkeypatch.setattr("requests.get", fake.get)
    monkeypatch.setattr("requests.head", lambda *_a, **_k: MagicMock(status_code=200))
    return fake


def install(
    dest: Path, keep_archive: bool = False, verify_checksum_enabled: bool = True
) -> None:
    install_artifactory(
        version="7.98.17",
        platform=Platform.LINUX,
        destination=dest,
        keep_archive=keep_archive,
        verify_checksum_enabled=verify_checksum_enabled,
        non_interactive=True,
    )


def archive_in(dest: Path) -> Path:
    return dest / "jfrog-artifactory-oss-7.98.17-linux.tar.gz"


def leftovers(dest: Path) -> list[str]:
    return sorted(p.name for p in dest.iterdir() if p.name != "artifactory-oss-7.98.17")


@pytest.mark.usefixtures("server")
def test_install_extracts_and_removes_archive(tmp_path: Path) -> None:
    dest = tmp_path / "dest"
    install(dest)
    assert (dest / "artifactory-oss-7.98.17" / "README").read_text() == "hello"
    assert leftovers(dest) == []


@pytest.mark.usefixtures("server")
def test_install_keep_archive(tmp_path: Path) -> None:
    dest = tmp_path / "dest"
    install(dest, keep_archive=True)
    assert leftovers(dest) == [archive_in(dest).name]


@pytest.mark.usefixtures("server")
def test_install_asks_before_downloading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("typer.confirm", lambda *_a, **_k: False)
    with pytest.raises(typer.Exit):
        install_artifactory(
            version="7.98.17", platform=Platform.LINUX, destination=tmp_path / "dest"
        )
    assert not (tmp_path / "dest").exists()


def test_install_download_failure(tmp_path: Path, server: FakeServer) -> None:
    def refuse() -> None:
        raise requests.ConnectionError("refused")

    server.on_archive = refuse
    with pytest.raises(typer.Exit):
        install(tmp_path / "dest")
    assert list((tmp_path / "dest").iterdir()) == []


def kept_earlier(dest: Path) -> Path:
    """An archive left behind by an earlier `--keep` run."""
    dest.mkdir()
    archive_in(dest).write_bytes(b"old")
    return archive_in(dest)


@pytest.mark.parametrize("keep_archive", [False, True])
def test_unavailable_checksum_downloads_and_deletes_nothing(
    tmp_path: Path, server: FakeServer, keep_archive: bool
) -> None:
    server.checksum_status = 503
    dest = tmp_path / "dest"
    old = kept_earlier(dest)
    with pytest.raises(typer.Exit):
        install(dest, keep_archive=keep_archive)
    assert old.read_bytes() == b"old"
    assert leftovers(dest) == [old.name]


@pytest.mark.parametrize("keep_archive", [False, True])
def test_failed_checksum_discards_download_but_not_older_archive(
    tmp_path: Path, server: FakeServer, keep_archive: bool
) -> None:
    server.checksum = "0" * 64
    dest = tmp_path / "dest"
    old = kept_earlier(dest)
    with pytest.raises(typer.Exit):
        install(dest, keep_archive=keep_archive)
    assert old.read_bytes() == b"old"
    assert leftovers(dest) == [old.name]


@pytest.mark.usefixtures("server")
def test_install_without_keep_leaves_earlier_kept_archive(tmp_path: Path) -> None:
    dest = tmp_path / "dest"
    old = kept_earlier(dest)
    install(dest)
    assert old.read_bytes() == b"old"
    assert (dest / "artifactory-oss-7.98.17" / "README").exists()


@pytest.mark.skipif(os.name == "nt", reason="Windows has no file modes")
@pytest.mark.usefixtures("server")
def test_kept_archive_has_normal_permissions(tmp_path: Path) -> None:
    dest = tmp_path / "dest"
    previous = os.umask(0o022)
    try:
        install(dest, keep_archive=True)
    finally:
        os.umask(previous)
    assert stat.S_IMODE(archive_in(dest).stat().st_mode) == 0o644


def test_checksum_can_be_skipped(tmp_path: Path, server: FakeServer) -> None:
    server.checksum_status = 503
    install(tmp_path / "dest", verify_checksum_enabled=False)
    assert (tmp_path / "dest" / "artifactory-oss-7.98.17").is_dir()


def test_failed_extraction_leaves_no_partial_install(
    tmp_path: Path, server: FakeServer
) -> None:
    server.archive = b"not an archive"
    server.checksum = hashlib.sha256(server.archive).hexdigest()
    with pytest.raises(typer.Exit):
        install(tmp_path / "dest")
    assert list((tmp_path / "dest").iterdir()) == []


def test_failed_extraction_into_existing_directory_says_it_may_be_incomplete(
    tmp_path: Path, server: FakeServer, capsys: pytest.CaptureFixture[str]
) -> None:
    server.archive = b"not an archive"
    server.checksum = hashlib.sha256(server.archive).hexdigest()
    existing = tmp_path / "dest" / "artifactory-oss-7.98.17"
    existing.mkdir(parents=True)
    with pytest.raises(typer.Exit):
        install(tmp_path / "dest")
    assert "may be incomplete" in capsys.readouterr().out.replace("\n", "")


@pytest.mark.parametrize(("keep_archive", "expected"), [(True, True), (False, False)])
def test_interrupted_extraction_respects_keep(
    tmp_path: Path,
    server: FakeServer,  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
    keep_archive: bool,
    expected: bool,
) -> None:
    def interrupt(*_a: object, **_k: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("sapo.cli.artifactory.extract_archive", interrupt)
    dest = tmp_path / "dest"
    with pytest.raises(KeyboardInterrupt):
        install(dest, keep_archive=keep_archive)
    assert leftovers(dest) == ([archive_in(dest).name] if expected else [])


@pytest.mark.parametrize(
    "name", [n for n in ("SIGTERM", "SIGHUP") if hasattr(signal, n)]
)
def test_termination_signals_clean_up_like_ctrl_c(
    tmp_path: Path, server: FakeServer, name: str
) -> None:
    sig = getattr(signal, name)
    server.on_archive = lambda: signal.raise_signal(sig)
    before = signal.getsignal(sig)
    with pytest.raises(KeyboardInterrupt):
        install(tmp_path / "dest")
    assert list((tmp_path / "dest").iterdir()) == []
    assert signal.getsignal(sig) == before


@pytest.fixture
def ignored_hangup() -> Iterator[None]:
    """Start like `nohup` does."""
    previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    yield
    signal.signal(signal.SIGHUP, previous)


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="Windows has no SIGHUP")
@pytest.mark.usefixtures("ignored_hangup")
def test_nohup_survives_a_closed_terminal(tmp_path: Path, server: FakeServer) -> None:
    server.on_archive = lambda: signal.raise_signal(signal.SIGHUP)
    install(tmp_path / "dest")
    assert (tmp_path / "dest" / "artifactory-oss-7.98.17").is_dir()


def test_second_signal_does_not_stop_the_cleanup(
    tmp_path: Path, server: FakeServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    server.on_archive = lambda: signal.raise_signal(signal.SIGTERM)
    cleanup = tempfile.TemporaryDirectory.cleanup
    finished: list[str] = []

    def interrupted_cleanup(self: tempfile.TemporaryDirectory[str]) -> None:
        signal.raise_signal(signal.SIGTERM)
        cleanup(self)
        finished.append(self.name)

    monkeypatch.setattr(tempfile.TemporaryDirectory, "cleanup", interrupted_cleanup)
    with pytest.raises(KeyboardInterrupt):
        install(tmp_path / "dest")
    assert len(finished) == 1
    assert list((tmp_path / "dest").iterdir()) == []


@pytest.mark.usefixtures("server")
def test_interrupted_update_says_it_may_be_incomplete(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "dest" / "artifactory-oss-7.98.17").mkdir(parents=True)
    with (
        patch("sapo.cli.artifactory.extract_archive", side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        install(tmp_path / "dest")
    assert "may be incomplete" in capsys.readouterr().out.replace("\n", "")


@patch("requests.head")
def test_show_info_success(mock_head: mock.MagicMock, tmp_path: Path) -> None:
    """Test showing installation info with successful URL check."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_head.return_value = mock_response

    config = ArtifactoryConfig(
        version="1.0.0", platform=Platform.DARWIN, dest_dir=tmp_path
    )

    show_info(config)
    mock_head.assert_called_once()


@patch("requests.head")
def test_show_info_failure(mock_head: mock.MagicMock, tmp_path: Path) -> None:
    """Test showing installation info with failed URL check."""
    mock_head.side_effect = requests.RequestException("Network [error]")

    config = ArtifactoryConfig(
        version="1.0.0", platform=Platform.DARWIN, dest_dir=tmp_path
    )

    show_info(config)
    mock_head.assert_called_once()


@patch("sapo.cli.artifactory.get_available_versions")
@patch("sapo.cli.artifactory.display_versions_table")
def test_list_versions_success(
    mock_display: mock.MagicMock, mock_get_versions: mock.MagicMock
) -> None:
    """Test successful version listing."""
    mock_get_versions.return_value = ["7.98.17", "7.98.16", "7.98.15"]
    list_versions()

    mock_get_versions.assert_called_once()
    mock_display.assert_called_once()


@patch("sapo.cli.artifactory.get_available_versions")
def test_list_versions_error(mock_get_versions: mock.MagicMock) -> None:
    """Test version listing with error."""
    mock_get_versions.side_effect = requests.RequestException("Network error")

    with pytest.raises(typer.Exit):
        list_versions()


def test_get_default_dest_dir_windows() -> None:
    """Test default destination directory for Windows."""
    with patch("pathlib.Path.home", return_value=Path("/home/user")):
        path = get_default_dest_dir(Platform.WINDOWS)
        assert path == Path("/home/user/AppData/Local/Programs/Artifactory")


def test_get_default_dest_dir_darwin() -> None:
    """Test default destination directory for macOS."""
    with patch("pathlib.Path.home", return_value=Path("/home/user")):
        path = get_default_dest_dir(Platform.DARWIN)
        assert path == Path("/home/user/dev/tools")


def test_get_default_dest_dir_linux() -> None:
    """Test default destination directory for Linux."""
    with patch("pathlib.Path.home", return_value=Path("/home/user")):
        path = get_default_dest_dir(Platform.LINUX)
        assert path == Path("/home/user/dev/tools")
