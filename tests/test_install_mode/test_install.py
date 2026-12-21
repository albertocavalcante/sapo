"""Tests for the Docker installation, from the command line to Docker."""

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sapo.cli.cli import app
from sapo.cli.install_mode.docker import DockerConfig, install_docker
from sapo.cli.install_mode.docker.files import read_env
from sapo.cli.install_mode.docker.volume import VolumeType
from tests.fake_docker import FakeDocker

COMPOSE_UP = (
    *("compose", "up", "--detach", "--remove-orphans"),
    *("--wait", "--wait-timeout", "360"),
)


def install(path: Path, *args: str, answers: str | None = None) -> tuple[int, str]:
    """Run a Docker installation and return its exit code and output."""
    command = ["install", "--mode", "docker", "--dest", str(path), *args]
    if answers is None:
        command.append("--yes")
    result = CliRunner().invoke(app, command, input=answers)
    return result.exit_code, " ".join(result.output.split())


def config_for(path: Path) -> DockerConfig:
    """Return the settings that identify an installation."""
    return DockerConfig(version="7.1.2", data_dir=path, use_named_volumes=True)


def test_success(docker: FakeDocker, tmp_path: Path) -> None:
    """Artifactory gets its directories and database, and is started."""
    code, output = install(tmp_path)

    assert code == 0
    assert docker.calls[-1] == COMPOSE_UP
    assert [*docker.labels] == [config_for(tmp_path).volumes[VolumeType.POSTGRESQL]]
    assert {p.name for p in tmp_path.iterdir()} >= {
        *("data", "logs", "backup", "etc", "docker")
    }
    assert "Artifactory is now running!" in output


def test_passwords_are_not_printed(docker: FakeDocker, tmp_path: Path) -> None:
    """Terminal output ends up in logs."""
    _, output = install(tmp_path)

    settings = read_env(config_for(tmp_path).env_file)
    assert settings["POSTGRES_PASSWORD"] not in output
    assert settings["JF_SHARED_SECURITY_JOINKEY"] not in output
    assert docker.labels


def test_nothing_else_is_removed(docker: FakeDocker, tmp_path: Path) -> None:
    """Containers and volumes of other installations are left alone."""
    install(tmp_path / "a")
    install(tmp_path / "b", "--port=8083")
    install(tmp_path / "a")

    assert len(docker.labels) == 2
    words = {word for call in docker.calls for word in call[:2]}
    assert not words & {"rm", "down", "stop", "network"}


def test_start_failure(docker: FakeDocker, tmp_path: Path) -> None:
    """The cause is shown and the command fails."""
    progress = "".join(f"Pulling layer {i}\n" for i in range(50))
    docker.failures["compose up"] = f"{progress}port is already allocated"

    code, output = install(tmp_path)

    assert code == 1
    assert "port is already allocated" in output
    assert "docker compose logs" in output
    assert "Pulling layer 1 " not in output
    assert "now running" not in output


def test_named_volumes(docker: FakeDocker, tmp_path: Path) -> None:
    """A newer version uses the volumes of the one it replaces."""
    assert install(tmp_path, "--use-volumes", "--version", "7.1.2")[0] == 0
    volumes = config_for(tmp_path).volumes
    assert {*docker.labels} == {*volumes.values()}
    docker.add_volume(volumes[VolumeType.DATA], artifact="1")

    assert install(tmp_path, "--use-volumes", "--version", "7.2.0")[0] == 0

    assert {*docker.labels} == {*volumes.values()}
    assert docker.files(volumes[VolumeType.DATA]) == {"artifact": "1"}


def test_start_waits_for_a_slow_first_start(docker: FakeDocker, tmp_path: Path) -> None:
    """Compose stops waiting at `unhealthy`, so that must not come early."""
    assert install(tmp_path)[0] == 0

    text = (tmp_path / "docker" / "docker-compose.yml").read_text()
    assert "start_period: 300s" in text
    assert int(docker.calls[-1][-1]) > 300 + 3 * 10


def test_bad_host_path_leaves_no_volumes(docker: FakeDocker, tmp_path: Path) -> None:
    """Volumes made before the failure are removed."""
    (tmp_path / "file").touch()

    code, _ = install(
        tmp_path / "x",
        "--use-volumes",
        f"--data-path={tmp_path / 'ok'}",
        f"--logs-path={tmp_path / 'file' / 'x'}",
    )

    assert code == 1
    assert docker.labels == {}


def test_host_path_cannot_change(docker: FakeDocker, tmp_path: Path) -> None:
    """An existing volume would silently ignore another path."""
    old = f"--db-path={tmp_path / 'old'}"
    new = f"--db-path={tmp_path / 'new'}"
    assert install(tmp_path, "--use-volumes", old)[0] == 0
    assert install(tmp_path, "--use-volumes", old)[0] == 0
    docker.calls.clear()

    code, output = install(tmp_path, "--use-volumes", new)

    assert code == 1
    assert "already exists and does not use" in output
    assert COMPOSE_UP not in docker.calls


def test_volume_options(docker: FakeDocker, tmp_path: Path) -> None:
    """Sizes and host paths reach Docker."""
    data = tmp_path / "data"
    code, _ = install(
        tmp_path / "install",
        "--use-volumes",
        "--volume-driver=nfs",
        "--backup-size=7G",
        "--etc-size=2G",
        f"--data-path={data}",
    )

    assert code == 0
    options = {name.split("_")[1]: value for name, value in docker.options.items()}
    assert options["backup"] == {"size": "7G"}
    assert options["etc"] == {"size": "2G"}
    assert options["data"]["device"] == str(data)


@pytest.mark.usefixtures("docker")
def test_brackets_in_the_path(tmp_path: Path) -> None:
    """Paths are not read as text styles."""
    code, output = install(tmp_path / "x[old][", "--no-start")

    assert code == 0
    assert "x[old][/docker" in output.replace(" ", "")


def test_volume_failure(docker: FakeDocker, tmp_path: Path) -> None:
    """Artifactory does not start without its storage."""
    docker.failures["volume create"] = "boom"

    code, output = install(tmp_path, "--use-volumes")

    assert code == 1
    assert "boom" in output
    assert COMPOSE_UP not in docker.calls


def test_without_starting(docker: FakeDocker, tmp_path: Path) -> None:
    """Files can be written for review without running Docker."""
    docker.failures[""] = "Docker is not installed"

    code, output = install(tmp_path, "--no-start")

    assert code == 0
    assert "without --no-start" in output
    assert (tmp_path / "docker" / "docker-compose.yml").exists()
    settings = read_env(config_for(tmp_path).env_file)

    docker.failures.clear()
    assert install(tmp_path)[0] == 0
    assert read_env(config_for(tmp_path).env_file) == settings


@pytest.mark.parametrize("options", [[], ["--use-volumes"], ["--no-start"]])
def test_database_without_its_password(
    docker: FakeDocker, tmp_path: Path, options: list[str]
) -> None:
    """A new password would not open the old database."""
    install(tmp_path)
    config = config_for(tmp_path)
    config.env_file.unlink()

    code, output = install(tmp_path, *options)

    assert code == 1
    assert f"docker volume rm {config.volumes[VolumeType.POSTGRESQL]}" in output
    assert not config.env_file.exists()
    assert docker.labels


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="Needs modes")
def test_storage_must_be_writable(docker: FakeDocker, tmp_path: Path) -> None:
    """Ownership is corrected, and nothing starts when that does not help."""
    (tmp_path / "data").mkdir(mode=0o500)
    docker.failures["chown"] = "chown failed"

    code, output = install(tmp_path)

    assert code == 1
    assert "chown failed" in output
    assert COMPOSE_UP not in docker.calls


def test_ownership_is_corrected(docker: FakeDocker, tmp_path: Path) -> None:
    """Docker creates volumes for root, who is not the user in the container."""
    checks: list[str] = []
    run = docker.run

    def run_as(*args: str, cwd: Path | None = None) -> str:
        if args[0] != "run":
            return run(*args, cwd=cwd)
        user, script = args[args.index("--user") + 1], args[args.index("-c") + 1]
        checks.append(f"{user} {script.split()[0]}")
        if len(checks) == 1:
            docker.failures["for dir"] = "cannot write"
        else:
            docker.failures.clear()
        return "" if "chown" in script else run(*args, cwd=cwd)

    docker.run = run_as
    install_docker(config_for(tmp_path), non_interactive=True, docker=docker)

    assert checks == ["1030:1030 for", "0 chown", "1030:1030 for"]
    assert docker.calls[-1] == COMPOSE_UP


def test_unwritable_file_fails(docker: FakeDocker, tmp_path: Path) -> None:
    """A file that cannot be written stops the installation."""
    (tmp_path / "docker" / "docker-compose.yml").mkdir(parents=True)

    assert install(tmp_path)[0] == 1
    assert COMPOSE_UP not in docker.calls


def test_cancelling_is_clean(docker: FakeDocker, tmp_path: Path) -> None:
    """Answering no exits with 0, without an error or any change."""
    code, output = install(tmp_path / "new", answers="n\n")

    assert code == 0
    assert "cancelled" in output
    assert "rror" not in output
    assert docker.calls == []
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize(
    "options",
    [
        ["--data-path=/tmp/x"],
        ["--data-size=1G", "--volume-driver=nfs"],
        ["--volume-driver=nfs"],
        ["--use-volumes", "--data-size=1G"],
        ["--use-volumes", "--etc-size=1G", "--volume-driver=local"],
        ["--port=0"],
        ["--port=65536"],
    ],
)
def test_impossible_options_are_rejected(
    docker: FakeDocker, tmp_path: Path, options: list[str]
) -> None:
    """Options that would be ignored or fail later are rejected first."""
    assert install(tmp_path / "x", *options)[0] == 2
    assert docker.calls == []
    assert not (tmp_path / "x").exists()


def test_debug_shows_a_stack_trace(docker: FakeDocker, tmp_path: Path) -> None:
    """Debug mode adds a stack trace to the error message."""
    docker.failures["compose up"] = "daemon down"

    plain = install(tmp_path)
    debug = install(tmp_path, "--debug")

    assert plain[0] == debug[0] == 1
    assert "daemon down" in plain[1]
    assert "Traceback" not in plain[1]
    assert "Traceback" in debug[1]
