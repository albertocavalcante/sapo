"""Tests for download utilities."""

import errno
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest import mock
from unittest.mock import MagicMock, patch

import pytest
import requests

from sapo.cli.download import ProgressTracker, download_file


def test_progress_tracker() -> None:
    """Test progress tracking functionality."""
    with ProgressTracker("Test", 100) as tracker:
        tracker.update(50)
        assert tracker.progress.tasks[0].completed == 50


def test_progress_tracker_zero_total() -> None:
    """Test progress tracking with zero total."""
    with ProgressTracker("Test", 0) as tracker:
        tracker.update(0)
        assert tracker.progress.tasks[0].completed == 0


@patch("requests.get")
def test_download_file_success(mock_get: mock.MagicMock, tmp_path: Path) -> None:
    """Test successful file download."""
    # Mock response
    mock_response = MagicMock()
    mock_response.headers = {"content-length": "1000"}
    mock_response.iter_content.return_value = [b"x" * 1000]
    mock_get.return_value.__enter__.return_value = mock_response

    # Test download
    dest_path = tmp_path / "test.txt"
    assert download_file("http://example.com/test.txt", dest_path)
    assert dest_path.exists()
    assert dest_path.stat().st_size == 1000


@patch("requests.get")
def test_download_file_no_content_length(
    mock_get: mock.MagicMock, tmp_path: Path
) -> None:
    """Test download without content length header."""
    # Mock response
    mock_response = MagicMock()
    mock_response.headers = {}
    mock_response.iter_content.return_value = [b"x" * 1000]
    mock_get.return_value.__enter__.return_value = mock_response

    # Test download
    dest_path = tmp_path / "test.txt"
    assert download_file("http://example.com/test.txt", dest_path)
    assert dest_path.exists()


@patch("requests.get")
def test_download_file_network_error(mock_get: mock.MagicMock, tmp_path: Path) -> None:
    """Test download with network error."""
    mock_get.side_effect = requests.ConnectionError()

    dest_path = tmp_path / "test.txt"
    assert not download_file("http://example.com/test.txt", dest_path)
    assert not dest_path.exists()


@patch("requests.get")
def test_download_file_timeout(mock_get: mock.MagicMock, tmp_path: Path) -> None:
    """Test download timeout."""
    mock_get.side_effect = requests.Timeout()

    dest_path = tmp_path / "test.txt"
    assert not download_file("http://example.com/test.txt", dest_path)
    assert not dest_path.exists()


@patch("requests.get")
def test_download_file_ssl_error(mock_get: mock.MagicMock, tmp_path: Path) -> None:
    """Test download with SSL error."""
    mock_get.side_effect = requests.exceptions.SSLError()

    dest_path = tmp_path / "test.txt"
    assert not download_file("http://example.com/test.txt", dest_path)
    assert not dest_path.exists()


def test_download_file_dest_permission_error(tmp_path: Path) -> None:
    """Test download with destination permission error."""
    # Create a read-only directory
    dest_dir = tmp_path / "readonly"
    dest_dir.mkdir()
    dest_dir.chmod(0o444)  # Read-only

    dest_path = dest_dir / "test.txt"
    assert not download_file("http://example.com/test.txt", dest_path)

    # Change permissions to check existence
    dest_dir.chmod(0o700)
    try:
        assert not dest_path.exists()
    finally:
        dest_dir.chmod(0o444)  # Set back to read-only


@patch("requests.get")
def test_download_across_filesystems_and_over_existing_file(
    mock_get: mock.MagicMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The temporary file is beside the destination, so nothing crosses devices."""
    mock_response = MagicMock()
    mock_response.headers = {"content-length": "3"}
    mock_response.iter_content.return_value = [b"new"]
    mock_get.return_value.__enter__.return_value = mock_response

    def refuse_cross_device(move: Callable[[Path, Path], Path]) -> Callable[..., Path]:
        def checked(self: Path, target: Path) -> Path:
            if self.parent != Path(target).parent:
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            return move(self, target)

        return checked

    monkeypatch.setattr(Path, "replace", refuse_cross_device(Path.replace))
    monkeypatch.setattr(Path, "rename", refuse_cross_device(Path.rename))

    dest = tmp_path / "out" / "a.tar.gz"
    dest.parent.mkdir()
    dest.write_bytes(b"old")
    assert download_file("http://example.com/a", dest)
    assert dest.read_bytes() == b"new"
    assert list(dest.parent.iterdir()) == [dest]


@patch("requests.get")
def test_interrupted_download_leaves_nothing_behind(
    mock_get: mock.MagicMock, tmp_path: Path
) -> None:
    def chunks() -> Iterator[bytes]:
        yield b"half"
        raise KeyboardInterrupt

    mock_response = MagicMock()
    mock_response.headers = {"content-length": "8"}
    mock_response.iter_content.return_value = chunks()
    mock_get.return_value.__enter__.return_value = mock_response

    with pytest.raises(KeyboardInterrupt):
        download_file("http://example.com/a", tmp_path / "a")
    assert list(tmp_path.iterdir()) == []
