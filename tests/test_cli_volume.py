"""Tests for the `sapo volume` commands."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from sapo.cli.cli import app
from tests.fake_docker import FakeDocker

DAEMON_DOWN = "Cannot connect to the Docker daemon"


def volume(*args: str, answer: str = "y\n") -> tuple[int, str]:
    """Run a volume command and return its exit code and output."""
    result = CliRunner().invoke(app, ["volume", *args], input=answer)
    return result.exit_code, " ".join(result.output.split())


def test_commands_succeed(docker: FakeDocker, tmp_path: Path) -> None:
    """Each command does its job and exits with 0."""
    (tmp_path / "source").mkdir()
    (tmp_path / "source" / "a").write_text("1")
    data = "artifactory_data_y"
    docker.add_volume("other")

    assert volume("list") == (0, "No Artifactory volumes found.")
    assert volume("create", "-n", "x")[0] == 0
    assert "Artifactory Docker Volumes" in volume("list")[1]
    source = str(tmp_path / "source")
    assert volume("import-path", "-s", source, "-t", "data", "--suffix", "y")[0] == 0
    assert volume("analyze", "-n", data)[0] == 0
    assert volume("backup", "-n", data, "-o", str(tmp_path))[0] == 0
    [backup] = tmp_path.glob("*.tar")
    assert volume("restore", "-f", str(backup), "-n", "artifactory_etc_x")[0] == 0
    assert docker.files("artifactory_etc_x") == {"a": "1"}
    assert volume("restore", "-f", str(backup), "-t", "logs")[0] == 0
    temp = str(tmp_path / "temp")
    assert volume("migrate", "-s", data, "-t", "other", "--temp", temp)[0] == 0
    assert docker.files("other") == {"a": "1"}
    assert volume("delete", "-n", data)[0] == 0
    assert data not in docker.labels


@pytest.mark.parametrize(
    "args",
    [
        ("list",),
        ("create", "-n", "x"),
        ("delete", "-n", "x"),
        ("backup", "-n", "x"),
        ("restore", "-f", __file__, "-n", "x"),
        ("migrate", "-s", "x", "-t", "y"),
        ("import-path", "-s", ".", "-t", "data"),
        ("analyze", "-n", "x"),
    ],
    ids=lambda args: args[0],
)
def test_docker_errors_are_shown(docker: FakeDocker, args: tuple[str, ...]) -> None:
    """Every command exits with 1 and shows Docker's own message once."""
    docker.failures[""] = DAEMON_DOWN

    code, output = volume(*args)

    assert code == 1
    assert output.count(DAEMON_DOWN) == 1


@pytest.mark.parametrize(
    "args",
    [
        ("delete", "-n", "prod"),
        ("restore", "-f", __file__, "-n", "prod"),
        ("migrate", "-s", "a", "-t", "prod"),
    ],
    ids=lambda args: args[0],
)
def test_declining_changes_nothing(docker: FakeDocker, args: tuple[str, ...]) -> None:
    """Answering no is a clean exit without any Docker command."""
    code, output = volume(*args, answer="n\n")

    assert code == 0
    assert "cancelled" in output
    assert docker.calls == []


@pytest.mark.parametrize(
    "args",
    [
        ("import-path", "-s", "/does/not/exist", "-t", "data"),
        ("import-path", "-s", ".", "-t", "all"),
        ("restore", "-f", "/does/not/exist"),
        ("restore", "-f", __file__),
    ],
)
def test_bad_arguments(docker: FakeDocker, args: tuple[str, ...]) -> None:
    """Arguments are checked before Docker is used."""
    assert volume(*args)[0] != 0
    assert docker.calls == []
