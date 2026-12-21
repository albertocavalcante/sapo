"""Tests for the Docker installation, from the command line to Docker."""

import platform
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from sapo.cli.cli import app
from sapo.cli.install_mode.common import OperationStatus
from sapo.cli.install_mode.common.file_utils import FileOperationResult
from sapo.cli.install_mode.common.system_utils import set_directory_permissions
from sapo.cli.install_mode.docker import DockerFileManager, install_docker
from tests.fake_docker import FakeDocker

COMPOSE_UP = ("compose", "up", "--detach", "--wait", "--wait-timeout", "360")


@pytest.fixture
def system_yaml(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip system.yaml, whose template is missing (#132)."""

    def generate(manager: DockerFileManager, _: bool) -> FileOperationResult:
        path = manager.config.data_dir / "etc" / "system.yaml"
        return FileOperationResult(OperationStatus.SUCCESS, path)

    monkeypatch.setattr(DockerFileManager, "_generate_system_yaml", generate)


def install(path: Path, *args: str, answers: str | None = None) -> tuple[int, str]:
    """Run a Docker installation and return its exit code and output."""
    command = ["install", "--mode", "docker", "--dest", str(path), *args]
    if answers is None:
        command.append("--yes")
    result = CliRunner().invoke(app, command, input=answers)
    return result.exit_code, " ".join(result.output.split())


def read_compose(path: Path) -> dict[str, Any]:
    """Return the generated Compose file."""
    compose: dict[str, Any] = yaml.safe_load(
        (path / "docker" / "docker-compose.yml").read_text()
    )
    return compose


@pytest.mark.usefixtures("system_yaml")
class TestInstall:
    """Installations whose files can be generated."""

    def test_success(self, docker: FakeDocker, tmp_path: Path) -> None:
        """Containers are replaced, started and waited for."""
        code, output = install(tmp_path)

        assert code == 0
        assert docker.calls == [
            ("compose", "down", "--remove-orphans"),
            ("rm", "-f", "artifactory"),
            ("rm", "-f", "artifactory-postgres"),
            COMPOSE_UP,
        ]
        assert "Artifactory is now running!" in output

    def test_start_failure(self, docker: FakeDocker, tmp_path: Path) -> None:
        """The cause is shown and the command fails."""
        progress = "".join(f"Pulling layer {i}\n" for i in range(50))
        docker.failures["compose up"] = f"{progress}port is already allocated"

        code, output = install(tmp_path)

        assert code == 1
        assert "port is already allocated" in output
        assert "Pulling layer 1 " not in output
        assert "now running" not in output

    def test_failed_containers_are_cleaned_up_on_request(
        self, docker: FakeDocker, tmp_path: Path
    ) -> None:
        """Cleanup after a failure does not hide the failure."""
        docker.failures["compose up"] = "boom"

        code, _ = install(tmp_path, answers="y\nn\ny\n")

        assert code == 1
        assert [call[:2] for call in docker.calls[:2]] == [
            ("compose", "up"),
            ("compose", "down"),
        ]

    def test_network_is_removed_when_compose_cannot(
        self, docker: FakeDocker, tmp_path: Path
    ) -> None:
        """Cleanup continues after a failed step."""
        docker.failures["compose down"] = "invalid file"

        assert install(tmp_path)[0] == 0
        assert ("network", "rm", "artifactory_network") in docker.calls

    def test_cleanup_never_removes_volumes(
        self, docker: FakeDocker, tmp_path: Path
    ) -> None:
        """The database lives in a volume."""
        install(tmp_path)

        assert not [c for c in docker.calls if "--volumes" in c or "-v" in c]

    def test_named_volumes(self, docker: FakeDocker, tmp_path: Path) -> None:
        """One volume per type is created, and backup only when asked for."""
        assert install(tmp_path, "--use-volumes", "--version", "7.1.2")[0] == 0

        assert sorted(docker.labels) == [
            "artifactory_data_v7_1_2",
            "artifactory_etc_v7_1_2",
            "artifactory_logs_v7_1_2",
            "artifactory_postgresql_v7_1_2",
        ]
        compose = read_compose(tmp_path)
        assert compose["volumes"] == {
            name: {"external": True} for name in docker.labels
        }
        mounts = [
            mount.split(":")[0]
            for service in compose["services"].values()
            for mount in service["volumes"]
        ]
        assert sorted(mounts) == sorted(docker.labels)

    def test_start_waits_for_a_slow_first_start(
        self, docker: FakeDocker, tmp_path: Path
    ) -> None:
        """Compose stops waiting at `unhealthy`, so that must not come early."""
        assert install(tmp_path)[0] == 0

        check = read_compose(tmp_path)["services"]["artifactory"]["healthcheck"]
        start, interval = (
            int(check[key].removesuffix("s")) for key in ("start_period", "interval")
        )
        assert start >= 300
        assert int(docker.calls[-1][-1]) > start + interval * check["retries"]

    def test_bad_host_path_leaves_no_volumes(
        self, docker: FakeDocker, tmp_path: Path
    ) -> None:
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

    @pytest.mark.usefixtures("docker")
    def test_brackets_in_the_path(self, tmp_path: Path) -> None:
        """Paths are not read as text styles."""
        code, output = install(tmp_path / "x[old][", "--no-start")

        assert code == 0
        assert "x[old][/docker" in output.replace(" ", "")

    @pytest.mark.usefixtures("docker")
    @pytest.mark.skipif(platform.system() == "Windows", reason="No chown")
    def test_sudo_commands_name_the_right_directory(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """People run these as root, so the path must be exact and quoted."""
        path = tmp_path / ("long" * 30) / "x[old] y[/z]"

        path.mkdir(parents=True)
        set_directory_permissions(path, "1:1")

        lines = capsys.readouterr().out.splitlines()
        assert f"sudo chown -R 1:1 '{path}'" in lines

    def test_volume_options(self, docker: FakeDocker, tmp_path: Path) -> None:
        """Sizes and host paths reach Docker."""
        data = tmp_path / "data"
        code, _ = install(
            tmp_path / "install",
            "--use-volumes",
            "--volume-driver=nfs",
            "--backup-size=7G",
            f"--data-path={data}",
        )

        assert code == 0
        commands = [" ".join(call) for call in docker.calls if "create" in call]
        assert any("backup" in c and "size=7G" in c for c in commands)
        assert any(f"device={data}" in c for c in commands)

    @pytest.mark.parametrize(("answers", "code"), [("y\nn\n", 1), ("y\ny\ny\n", 0)])
    def test_volume_failure(
        self, docker: FakeDocker, tmp_path: Path, answers: str, code: int
    ) -> None:
        """The user can fall back to bind mounts."""
        docker.failures["volume create"] = "boom"

        result, output = install(tmp_path, "--use-volumes", answers=answers)

        assert result == code
        assert "boom" in output
        assert (COMPOSE_UP in docker.calls) is (code == 0)

    def test_without_starting(self, docker: FakeDocker, tmp_path: Path) -> None:
        """Files can be generated for review without running Docker."""
        code, output = install(tmp_path, "--no-start")

        assert code == 0
        assert docker.calls == []
        assert "docker compose up -d" in output
        assert (tmp_path / "docker" / "docker-compose.yml").exists()

    def test_derby(self, docker: FakeDocker, tmp_path: Path) -> None:
        """Python callers can install without a PostgreSQL container."""
        install_docker(
            "7.1.2",
            destination=tmp_path,
            non_interactive=True,
            use_derby=True,
            docker=docker,
        )

        compose = (tmp_path / "docker" / "docker-compose.yml").read_text()
        assert "postgres" not in compose
        assert COMPOSE_UP in docker.calls


def test_missing_template_fails(docker: FakeDocker, tmp_path: Path) -> None:
    """A file that cannot be generated stops the installation (#132)."""
    code, output = install(tmp_path)

    assert code == 1
    assert "Installation failed" in output
    assert docker.calls == []


def test_unwritable_file_fails(docker: FakeDocker, tmp_path: Path) -> None:
    """A file that cannot be written stops the installation."""
    (tmp_path / "docker" / ".env").mkdir(parents=True)

    assert install(tmp_path)[0] == 1
    assert docker.calls == []


def test_cancelling_is_clean(docker: FakeDocker, tmp_path: Path) -> None:
    """Answering no exits with 0, without an error or any change."""
    code, output = install(tmp_path / "new", answers="n\n")

    assert code == 0
    assert "cancelled" in output
    assert "rror" not in output
    assert docker.calls == []
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize(
    "option", ["--data-path=/tmp/x", "--data-size=1G", "--volume-driver=nfs"]
)
def test_volume_options_need_volumes(
    docker: FakeDocker, tmp_path: Path, option: str
) -> None:
    """Options that would be ignored are rejected."""
    assert install(tmp_path, option)[0] != 0
    assert docker.calls == []
