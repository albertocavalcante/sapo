"""Tests for the release-notes command."""

import pytest
from typer.testing import CliRunner

from sapo.cli.cli import app
from sapo.cli.release_notes import (
    ADVISORIES_URL,
    CHANGES_URL,
    RELEASE_NOTES_URL,
    release_notes_help,
)

runner = CliRunner()


def test_help_names_the_exact_version_and_the_login() -> None:
    """The message blames the login, not the version number."""
    message = release_notes_help("7.111.1")

    assert "Artifactory 7.111.1:" in message
    assert "requires a login" in message
    assert "No release notes found" not in message


@pytest.mark.parametrize("url", [RELEASE_NOTES_URL, ADVISORIES_URL, CHANGES_URL])
def test_command_prints_whole_links_and_fails(url: str) -> None:
    """Scripts see a failure, and links are not wrapped on narrow terminals."""
    result = runner.invoke(
        app, ["release-notes", "--version", "7.111.9"], env={"COLUMNS": "40"}
    )

    assert result.exit_code == 1
    assert url in result.output


@pytest.mark.parametrize("version", ["[/api/foo]", "[red]"])
def test_command_does_not_interpret_markup(version: str) -> None:
    """Square brackets are printed as given."""
    result = runner.invoke(app, ["release-notes", "--version", version])

    assert result.exit_code == 1
    assert f"Artifactory {version}:" in result.output
