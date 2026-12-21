"""Tests for checksum verification."""

from pathlib import Path
from unittest.mock import patch

import pytest
import requests

from sapo.cli.checksum import calculate_sha256, fetch_checksum, verify_checksum


@pytest.fixture
def test_file(tmp_path: Path) -> Path:
    """Create a test file with known content."""
    file_path = tmp_path / "test.txt"
    file_path.write_text("test content")
    return file_path


def test_calculate_sha256(test_file: Path) -> None:
    """Test SHA256 calculation."""
    # Known SHA256 hash for "test content"
    expected_hash = "6ae8a75555209fd6c44157c0aed8016e763ff435a19cf186f76863140143ff72"
    assert calculate_sha256(test_file) == expected_hash


def test_fetch_checksum() -> None:
    with patch("requests.get") as mock_get:
        mock_get.return_value.ok = True
        mock_get.return_value.text = f" {'AB' * 32}\n"
        assert fetch_checksum("http://example.com/c.sha256") == "ab" * 32
        mock_get.assert_called_once_with("http://example.com/c.sha256", timeout=30)


def test_fetch_checksum_rejects_a_login_page() -> None:
    with patch("requests.get") as mock_get:
        mock_get.return_value.ok = True
        mock_get.return_value.text = "<html>Sign in</html>"
        assert fetch_checksum("http://example.com/c.sha256") is None


def test_fetch_checksum_http_error() -> None:
    with patch("requests.get") as mock_get:
        mock_get.return_value.ok = False
        mock_get.return_value.status_code = 503
        assert fetch_checksum("http://example.com/c.sha256") is None


def test_fetch_checksum_request_error() -> None:
    with patch("requests.get", side_effect=requests.RequestException("Network [x]")):
        assert fetch_checksum("http://example.com/c.sha256") is None


def test_verify_checksum_success(test_file: Path) -> None:
    assert verify_checksum(test_file, calculate_sha256(test_file))


def test_verify_checksum_mismatch(test_file: Path) -> None:
    assert not verify_checksum(test_file, "different_checksum")


def test_verify_checksum_unreadable_file(tmp_path: Path) -> None:
    assert not verify_checksum(tmp_path / "missing", "abc")
