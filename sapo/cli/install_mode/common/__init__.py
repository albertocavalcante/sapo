"""Common functionality for installation modes."""

from enum import Enum, auto
from pathlib import Path
from typing import Any

from sapo.cli.platform import Platform as Platform

# Custom types
PathLike = str | Path
ConfigDict = dict[str, Any]


class OperationStatus(Enum):
    """Operation result status codes."""

    SUCCESS = auto()
    ERROR = auto()
    WARNING = auto()
    SKIPPED = auto()  # Added for user-skipped operations


"""Note: Platform enum is defined in sapo.cli.platform. Use that instead."""

# Backward compatibility re-export for external users importing from
# sapo.cli.install_mode.common
