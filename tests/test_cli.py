"""Tests for the CLI commands."""

from typing import Any
from unittest import mock
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from sapo.cli.artifactory import ArtifactoryConfig
from sapo.cli.cli import DEFAULT_VERSION, app
from sapo.cli.platform import Platform

runner = CliRunner()


@patch("sapo.cli.cli.install_artifactory")
def test_install_command(mock_install: mock.MagicMock) -> None:
    """Test the install command."""
    result = runner.invoke(app, ["install", "--version", "7.99.0"])
    assert result.exit_code == 0
    mock_install.assert_called_once()
    # Check that the version was passed correctly
    assert mock_install.call_args[1]["version"] == "7.99.0"


def test_install_defaults_to_local_mode_and_current_platform(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "sapo.cli.cli.install_artifactory", lambda **kw: calls.append(kw)
    )
    assert runner.invoke(app, ["install"]).exit_code == 0
    assert calls[0]["platform"] is None  # resolved to this machine's platform

    assert runner.invoke(app, ["install", "--platform", "windows"]).exit_code == 0
    assert calls[1]["platform"] == Platform.WINDOWS


def test_default_platform_is_the_current_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("platform.system", lambda: "Linux")
    assert ArtifactoryConfig(version="1.0.0").platform == Platform.LINUX


def test_helm_mode_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []
    monkeypatch.setattr("sapo.cli.cli.install_artifactory", calls.append)
    result = runner.invoke(app, ["install", "--mode", "helm", "-y"])
    assert result.exit_code == 2
    assert "helm" in result.output
    assert calls == []


@patch("sapo.cli.cli.list_versions")
def test_releases_command(mock_list_versions: mock.MagicMock) -> None:
    """Test the releases command."""
    result = runner.invoke(app, ["releases", "--limit", "5"])
    assert result.exit_code == 0
    mock_list_versions.assert_called_once_with(limit=5)


@patch("sapo.cli.cli.show_info")
def test_info_command(mock_show_info: mock.MagicMock) -> None:
    """Test the info command."""
    result = runner.invoke(app, ["info"])
    assert result.exit_code == 0
    mock_show_info.assert_called_once()

    # Verify the config passed to show_info
    config_arg = mock_show_info.call_args[0][0]
    assert isinstance(config_arg, ArtifactoryConfig)
    assert config_arg.version == DEFAULT_VERSION


@pytest.mark.parametrize(
    "command", [["install", "-y"], ["install", "-y", "--mode", "docker"], ["info"]]
)
def test_bad_version_is_a_clean_error(command: list[str]) -> None:
    result = runner.invoke(app, [*command, "--version", "1.0"])
    assert result.exit_code == 2
    assert "Version must be in format X.Y.Z" in result.output
    assert "Traceback" not in result.output


def test_local_install_reports_disk_errors() -> None:
    """A full disk gives one message instead of a stack trace."""
    with patch(
        "sapo.cli.cli.install_artifactory", side_effect=OSError("No space left")
    ):
        result = CliRunner().invoke(app, ["install", "--yes"])

    assert result.exit_code == 1
    assert "Installation failed: No space left" in result.output
