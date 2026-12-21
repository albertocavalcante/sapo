"""The commands in the documentation must exist."""

import re
import shlex
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sapo.cli.cli import app

ROOT = Path(__file__).parent.parent
GUIDES = [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]


def documented_commands() -> list[str]:
    """Return every `sapo` command in a code block."""
    commands: set[str] = set()
    for guide in GUIDES:
        text = guide.read_text(encoding="utf-8")
        for block in re.findall(r"^```bash\n(.*?)^```", text, re.DOTALL | re.MULTILINE):
            lines = block.replace("\\\n", " ").splitlines()
            commands |= {line for line in lines if line.startswith("sapo ")}
    return sorted(commands)


@pytest.mark.parametrize("command", documented_commands())
def test_command_exists(command: str) -> None:
    """Unknown commands and options are an error, even with `--help`."""
    args = shlex.split(command, comments=True)[1:]

    result = CliRunner().invoke(app, [*args, "--help"])

    assert result.exit_code == 0, result.output
