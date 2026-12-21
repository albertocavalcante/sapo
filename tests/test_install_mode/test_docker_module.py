"""Tests for the docker module."""

import tempfile
from pathlib import Path
from unittest import mock

from sapo.cli.install_mode.common.file_utils import safe_write_file
from sapo.cli.install_mode.common.system_utils import check_disk_space


class TestDockerUtils:
    """Test utility functions from the Docker module."""

    def test_check_disk_space(self) -> None:
        """Test the check_disk_space function."""
        # Create a temporary directory for testing
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir)

            # Test with real directory - should return valid disk space info
            free_gb, total_gb, percent_free = check_disk_space(path)

            # Check that the values are reasonable (not mocked)
            assert free_gb >= 0.0
            assert total_gb > 0.0
            assert 0.0 <= percent_free <= 100.0
            assert free_gb <= total_gb  # Free space can't exceed total

    def test_check_disk_space_error(self) -> None:
        """Test check_disk_space when an error occurs."""
        # Test with a non-existent path that should cause an error
        nonexistent_path = Path("/this/path/should/not/exist/anywhere")

        free_gb, total_gb, percent_free = check_disk_space(nonexistent_path)

        # Should return default/fallback values on error
        assert free_gb == 0.0
        assert total_gb == 0.0
        assert percent_free == 0.0

    def test_safe_write_file_new_file(self) -> None:
        """Test safe_write_file with a new file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "test_file.txt"
            content = "Test content"

            # Write a new file
            result = safe_write_file(path, content)

            # Check result
            assert result.success is True
            assert path.exists()
            assert path.read_text() == content

    def test_safe_write_file_existing_file_non_interactive(self) -> None:
        """Test safe_write_file with an existing file in non-interactive mode."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "test_file.txt"

            # Create an existing file
            path.write_text("Original content")

            # Write over it in non-interactive mode
            result = safe_write_file(path, "New content", non_interactive=True)

            # Check result
            assert result.success is True
            assert path.read_text() == "New content"

    @mock.patch("sapo.cli.install_mode.common.file_utils.typer.confirm")
    def test_safe_write_file_existing_file_interactive_confirm(
        self, mock_confirm: mock.MagicMock
    ) -> None:
        """Test safe_write_file with an existing file, user confirms overwrite."""
        mock_confirm.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "test_file.txt"

            # Create an existing file
            path.write_text("Original content")

            # Write over it with confirmation
            result = safe_write_file(path, "New content")

            # Check result
            assert result.success is True
            assert path.read_text() == "New content"

            # Check that confirm was called
            mock_confirm.assert_called_once()
            args = mock_confirm.call_args[0][0]
            assert "already exists" in args
