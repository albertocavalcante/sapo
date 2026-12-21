"""Tests for the Docker client, using a real executable named `docker`."""

import os
from pathlib import Path

import pytest

from sapo.cli.install_mode.docker.client import DockerClient, DockerError


def install_docker(path: Path, script: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Put a shell script called `docker` first on PATH."""
    if os.name == "nt":
        pytest.skip("Windows cannot run a shell script as a program")
    executable = path / "docker"
    executable.write_text(f"#!/bin/sh\n{script}\n")
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", str(path), prepend=":")


def test_returns_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Arguments are passed unchanged and standard output is returned."""
    install_docker(tmp_path, 'printf "%s|" "$@"', monkeypatch)

    assert DockerClient().run("volume", "a b; c") == "volume|a b; c|"


@pytest.mark.parametrize(
    ("script", "message"),
    [
        ("echo Cannot connect to the Docker daemon >&2; exit 1", "Cannot connect"),
        ("exit 7", "docker volume exited with status 7"),
    ],
)
def test_failure_explains_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str, message: str
) -> None:
    """The error carries Docker's own message when there is one."""
    install_docker(tmp_path, script, monkeypatch)

    with pytest.raises(DockerError, match=message):
        DockerClient().run("volume", "ls")


def test_undecodable_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """File names in another encoding do not crash the command."""
    install_docker(tmp_path, r"printf 'caf\351'", monkeypatch)

    assert DockerClient().run("run") == "caf\ufffd"


def test_missing_docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing executable is the same kind of error."""
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(DockerError, match="not installed"):
        DockerClient().run("version")


def test_compose_ignores_the_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Compose would prefer these to the files, and use another password."""
    names = ("COMPOSE_FILE", "POSTGRES_PASSWORD", "DOCKER_HOST")
    for name in names:
        monkeypatch.setenv(name, "set")
    install_docker(
        tmp_path,
        'echo "$* ${COMPOSE_FILE-} ${POSTGRES_PASSWORD-} ${DOCKER_HOST-}"; pwd',
        monkeypatch,
    )

    output = DockerClient().compose(
        "up", directory=tmp_path, settings=["POSTGRES_PASSWORD"]
    )

    assert output.split() == ["compose", "up", "set", str(tmp_path.resolve())]
