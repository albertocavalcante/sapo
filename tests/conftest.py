"""Shared fixtures."""

from pathlib import Path

import pytest

from sapo.cli.install_mode.docker.client import DockerClient

from .fake_docker import FakeDocker


@pytest.fixture
def docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeDocker:
    """Replace Docker for every client, including those the CLI creates."""
    fake = FakeDocker(tmp_path / "docker-volumes")
    monkeypatch.setattr(
        DockerClient, "run", lambda _, *args, **options: fake.run(*args, **options)
    )
    return fake
