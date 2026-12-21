"""Tests for the Docker installation, from the command line to Docker."""

import os
import shlex
import shutil
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sapo.cli.cli import app
from sapo.cli.install_mode.docker import DockerClient, DockerConfig
from sapo.cli.install_mode.docker.config import read_env, resolve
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
    """Return the configuration of an installation with named volumes."""
    return resolve(DockerConfig(data_dir=path, use_named_volumes=True), [])


def database(path: Path) -> str:
    """Return the volume with the database of an installation."""
    env = read_env(path / "docker" / ".env")
    return f"artifactory_postgresql_{env['SAPO_INSTALL_ID']}"


def test_success(docker: FakeDocker, tmp_path: Path) -> None:
    """Artifactory gets its directories and database, and is started."""
    code, output = install(tmp_path)

    assert code == 0
    assert docker.calls[-1] == COMPOSE_UP
    assert [*docker.labels] == [database(tmp_path)]
    assert {p.name for p in tmp_path.iterdir()} >= {
        *("data", "logs", "backup", "etc", "docker")
    }
    assert "Artifactory is now running!" in output


def test_passwords_are_not_printed(docker: FakeDocker, tmp_path: Path) -> None:
    """Terminal output ends up in logs."""
    _, output = install(tmp_path)

    settings = read_env(tmp_path / "docker" / ".env")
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
    assert not words & {"rm", "down", "stop", "network", "kill"}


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
    assert "already exists with directory" in output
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
    assert f"x[old][{os.sep}docker" in output.replace(" ", "")


def test_volume_failure(docker: FakeDocker, tmp_path: Path) -> None:
    """Artifactory does not start without its storage."""
    docker.failures["volume create"] = "boom"

    code, output = install(tmp_path, "--use-volumes")

    assert code == 1
    assert "boom" in output
    assert COMPOSE_UP not in docker.calls


def test_without_starting(docker: FakeDocker, tmp_path: Path) -> None:
    """The files can be read before Artifactory runs, and are then used."""
    code, output = install(tmp_path, "--no-start")

    assert code == 0
    assert "without --no-start" in output
    assert docker.labels == {}
    assert COMPOSE_UP not in docker.calls
    settings = read_env(tmp_path / "docker" / ".env")

    assert install(tmp_path)[0] == 0
    assert read_env(tmp_path / "docker" / ".env") == settings


@pytest.mark.parametrize("command", ["compose version", "volume ls", "ps", "pull"])
@pytest.mark.parametrize("options", [[], ["--no-start"]])
def test_docker_problems_change_nothing(
    docker: FakeDocker, tmp_path: Path, command: str, options: list[str]
) -> None:
    """A new password must not be written while the database is unknown."""
    if command == "pull" and options:
        pytest.skip("Nothing is downloaded")
    docker.failures[command] = "Cannot connect to the Docker daemon"

    code, output = install(tmp_path / "x", *options)

    assert code == 1
    assert "Cannot connect" in output
    assert not (tmp_path / "x").exists()
    assert docker.labels == {}


@pytest.mark.parametrize("options", [[], ["--use-volumes"], ["--no-start"]])
def test_database_without_its_password(
    docker: FakeDocker, tmp_path: Path, options: list[str]
) -> None:
    """A new password would not open the old database."""
    install(tmp_path)
    volume, env_file = database(tmp_path), tmp_path / "docker" / ".env"
    env_file.unlink()

    code, output = install(tmp_path, *options)

    assert code == 1
    assert "Restore that file" in output
    assert "volume rm" not in output
    assert not env_file.exists()
    assert volume in docker.labels


def test_copied_directory(docker: FakeDocker, tmp_path: Path) -> None:
    """A copy must not take over the database, but a moved directory may."""
    install(tmp_path / "a")
    shutil.copytree(tmp_path / "a", tmp_path / "b")
    docker.calls.clear()

    code, output = install(tmp_path / "b")

    assert code == 1
    assert "is a copy of" in output
    assert COMPOSE_UP not in docker.calls
    shutil.rmtree(tmp_path / "a")
    assert install(tmp_path / "b")[0] == 0


def test_directory_is_used_again_after_a_move(
    docker: FakeDocker, tmp_path: Path
) -> None:
    """The new installation must not touch the one that was there before."""
    old, new = tmp_path / "old", tmp_path / "artifactory"
    install(new)
    first = database(new)
    new.rename(old)

    code, output = install(new, "--port=8083")
    assert code == 1
    assert "for its new place" in output
    assert {*docker.labels} == {first}

    assert install(old)[0] == 0
    assert install(new, "--port=8083")[0] == 0

    assert database(old) != database(new)
    assert {*docker.labels} == {database(old), database(new)}


def test_deleted_directory(docker: FakeDocker, tmp_path: Path) -> None:
    """The old containers would restart with the new data and the old database."""
    install(tmp_path / "x")
    [project] = docker.project_dirs
    shutil.rmtree(tmp_path / "x")

    code, output = install(tmp_path / "x")

    assert code == 1
    assert f"docker compose --project-name {project} down" in output
    assert not (tmp_path / "x").exists()


@pytest.mark.parametrize("options", [[], ["--use-volumes"]])
def test_deleted_database(
    docker: FakeDocker, tmp_path: Path, options: list[str]
) -> None:
    """An empty database next to the old artifacts is not an update."""
    install(tmp_path, *options)
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / "artifact").touch()
    docker.run("volume", "rm", database(tmp_path))
    docker.calls.clear()

    code, output = install(tmp_path, *options)

    assert code == 1
    assert "database" in output
    assert COMPOSE_UP not in docker.calls
    assert database(tmp_path) not in docker.labels


@pytest.mark.parametrize("options", [[], ["--use-volumes"]])
def test_deleted_data(docker: FakeDocker, tmp_path: Path, options: list[str]) -> None:
    """The database would refer to artifacts that are gone."""
    install(tmp_path, *options)
    if options:
        docker.run("volume", "rm", database(tmp_path).replace("postgresql", "data"))
    else:
        (tmp_path / "data").rmdir()
    docker.calls.clear()

    code, output = install(tmp_path, *options)

    assert code == 1
    assert "is missing, but the database" in output
    assert COMPOSE_UP not in docker.calls


def test_hidden_macos_files(docker: FakeDocker, tmp_path: Path) -> None:
    """Finder creates them, and only PostgreSQL refuses to start with them."""
    data, db = tmp_path / "data", tmp_path / "db"
    for path in (data, db):
        path.mkdir()
        (path / ".DS_Store").touch()

    refused = install(tmp_path / "x", "--use-volumes", f"--db-path={db}")

    assert refused[0] == 1
    assert "is not empty" in refused[1]
    assert install(tmp_path / "x", "--use-volumes", f"--data-path={data}")[0] == 0
    assert docker.labels


def test_retry_after_a_full_disk(
    docker: FakeDocker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Directories that were never made are not lost data."""
    mkdir = Path.mkdir

    def fail(
        self: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False
    ) -> None:
        if self.name == "etc":
            raise OSError("No space left on device")
        mkdir(self, mode, parents, exist_ok)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "mkdir", fail)
        assert "No space left" in install(tmp_path)[1]

    assert docker.labels == {}
    assert install(tmp_path)[0] == 0


def test_same_directory_spelled_differently(docker: FakeDocker, tmp_path: Path) -> None:
    """People who restore a volume by hand may add a slash."""
    path, option = tmp_path / "x", f"--data-path={tmp_path / 'data'}"
    install(path, "--use-volumes", option)
    for options in docker.options.values():
        if "device" in options:
            options["device"] += os.sep

    assert install(path, "--use-volumes", option)[0] == 0


def test_shell_cannot_override_the_settings(
    docker: FakeDocker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Compose prefers the user's environment, which would change the password."""
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "mine")

    install(tmp_path)

    settings = read_env(tmp_path / "docker" / ".env")
    assert docker.hidden >= {"COMPOSE_PROJECT_NAME", *settings}
    assert "PATH" not in docker.hidden


def test_sign_in_hint_after_a_failed_start(docker: FakeDocker, tmp_path: Path) -> None:
    """The first run that works may not be the first run."""
    docker.failures["compose up"] = "port is already allocated"
    assert "Change that password" not in install(tmp_path)[1]
    docker.failures.clear()

    assert "Change that password" in install(tmp_path)[1]


@pytest.mark.parametrize(
    "option", ["--dest={}/a:b", "--use-volumes --data-path={}/a:b"]
)
def test_colon_in_a_path(docker: FakeDocker, tmp_path: Path, option: str) -> None:
    """Docker would read the part after the colon as something else."""
    code, output = install(tmp_path / "x", *option.format(tmp_path).split())

    assert code == 1
    assert "colon" in output
    assert not (tmp_path / "x").exists()
    assert docker.labels == {}


@pytest.fixture
def owned_by_someone_else(docker: FakeDocker) -> Iterator[list[str]]:
    """Make storage read-only for the container until `chown` runs."""
    scripts: list[str] = []
    run = docker.run_script

    def run_script(
        script: str, *args: str, mounts: Mapping[str, str], user: str = "0"
    ) -> str:
        scripts.append(f"{user} {script}")
        if any("chown" in s for s in scripts):
            return "" if "chown" in script else run(script, *args, mounts=mounts)
        return f"{args[0]}\n"

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(DockerClient, "run_script", staticmethod(run_script))
        yield scripts


@pytest.mark.parametrize("options", [[], ["--use-volumes"]])
def test_ownership_is_corrected(
    docker: FakeDocker,
    owned_by_someone_else: list[str],
    tmp_path: Path,
    options: list[str],
) -> None:
    """Docker creates volumes for root, who is not the user in the container."""
    assert install(tmp_path, *options)[0] == 0

    assert [script[:12] for script in owned_by_someone_else] == [
        "1030:1030 fo",
        "0 chown 1030",
        "1030:1030 fo",
    ]
    assert "-R" not in owned_by_someone_else[1]
    assert docker.calls[-1] == COMPOSE_UP


@pytest.mark.parametrize(
    "option",
    [
        "--dest={}",
        "--use-volumes --data-path={}/data",
        "--use-volumes --db-path={}/data",
    ],
)
def test_files_of_the_user_are_not_given_away(
    docker: FakeDocker, owned_by_someone_else: list[str], tmp_path: Path, option: str
) -> None:
    """The directory may be the home directory, with a `data` directory in it."""
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "thesis").touch()

    code, output = install(tmp_path / "x", *option.format(tmp_path).split())

    assert code == 1
    assert "is not empty" in output
    assert not owned_by_someone_else
    assert docker.labels == {}
    assert not (tmp_path / "x").exists()


def test_refused_directory_is_forgotten(docker: FakeDocker, tmp_path: Path) -> None:
    """Without the option, the next run must not use that directory."""
    (tmp_path / "thesis").touch()
    path = tmp_path / "x"
    assert install(path, "--use-volumes", f"--data-path={tmp_path}")[0] == 1

    assert install(path, "--use-volumes")[0] == 0

    assert not any(docker.options.values())


def test_backup_path_added_later(docker: FakeDocker, tmp_path: Path) -> None:
    """Storage that an update adds must be empty as well."""
    path, backups = tmp_path / "x", tmp_path / "backups"
    backups.mkdir()
    (backups / "thesis").touch()
    assert install(path, "--use-volumes")[0] == 0
    before = {*docker.labels}

    code, output = install(path, "--use-volumes", f"--backup-path={backups}")

    assert code == 1
    assert "is not empty" in output
    assert {*docker.labels} == before
    (backups / "thesis").unlink()
    assert install(path, "--use-volumes", f"--backup-path={backups}")[0] == 0


def test_new_path_does_not_overlap_an_earlier_one(
    docker: FakeDocker, tmp_path: Path
) -> None:
    """The earlier directory is only known to Docker."""
    path, data = tmp_path / "x", tmp_path / "data"
    assert install(path, "--use-volumes", f"--data-path={data}")[0] == 0
    before = {*docker.labels}

    code, output = install(path, "--use-volumes", f"--backup-path={data}/backup")

    assert code == 1
    assert "must not contain each other" in output
    assert {*docker.labels} == before


def test_ctrl_c_leaves_no_volumes(
    docker: FakeDocker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part of the volumes would look like a deleted database."""
    run = docker.run

    def interrupted(
        *args: str, cwd: Path | None = None, hide_env: Collection[str] = ()
    ) -> str:
        if args[:2] == ("volume", "create") and "postgresql" in args[2]:
            raise KeyboardInterrupt
        return run(*args, cwd=cwd, hide_env=hide_env)

    with monkeypatch.context() as patch:
        patch.setattr(docker, "run", interrupted)
        assert install(tmp_path, "--use-volumes")[0] != 0

    assert docker.labels == {}
    assert install(tmp_path, "--use-volumes")[0] == 0


@pytest.mark.parametrize(
    "options",
    [
        ["--data-path={}/x"],
        ["--db-path={}/x/docker/db"],
        ["--data-path={}/a", "--db-path={}/a/b"],
        ["--data-path={}/a", "--logs-path={}/a"],
    ],
)
def test_directories_do_not_overlap(
    docker: FakeDocker, tmp_path: Path, options: list[str]
) -> None:
    """PostgreSQL would take over the files of the others."""
    paths = [option.format(tmp_path) for option in options]

    code, output = install(tmp_path / "x", "--use-volumes", *paths)

    assert code == 1
    assert "must not contain each other" in output
    assert docker.labels == {}


def test_unwritable_files_of_an_installation(
    docker: FakeDocker, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Files restored by the user may belong to the user."""
    install(tmp_path)
    (tmp_path / "data" / "artifact").touch()
    docker.calls.clear()
    scripts: list[str] = request.getfixturevalue("owned_by_someone_else")

    code, output = install(tmp_path)

    assert code == 1
    assert not [script for script in scripts if "chown" in script]
    data = shlex.quote(str((tmp_path / "data").resolve()))
    assert f"sudo chown -R 1030:1030 {data}" in output
    assert COMPOSE_UP not in docker.calls


def test_unwritable_file_fails(docker: FakeDocker, tmp_path: Path) -> None:
    """A file that cannot be written stops the installation."""
    assert install(tmp_path, "--no-start")[0] == 0
    (tmp_path / "docker" / "docker-compose.yml").unlink()
    (tmp_path / "docker" / "docker-compose.yml").mkdir()

    assert install(tmp_path)[0] == 1
    assert COMPOSE_UP not in docker.calls


def test_cancelling_is_clean(docker: FakeDocker, tmp_path: Path) -> None:
    """Answering no exits with 0, without an error or any change."""
    code, output = install(tmp_path / "new", answers="n\n")

    assert code == 0
    assert "cancelled" in output
    assert "rror" not in output
    assert docker.labels == {}
    assert COMPOSE_UP not in docker.calls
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
