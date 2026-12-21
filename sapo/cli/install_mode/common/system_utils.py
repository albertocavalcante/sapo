"""System utilities for handling platform-specific operations."""

import platform
import shlex
import shutil
from enum import StrEnum
from pathlib import Path

from rich.console import Console
from rich.markup import escape

from . import OperationStatus

console = Console()


class Platform(StrEnum):
    """Platform types."""

    LINUX = "Linux"
    DARWIN = "Darwin"  # macOS
    WINDOWS = "Windows"
    UNKNOWN = "Unknown"


def get_platform() -> Platform:
    """Get the current platform as an enum."""
    system = platform.system()
    try:
        return Platform(system)
    except ValueError:
        return Platform.UNKNOWN


def check_disk_space(path: Path) -> tuple[float, float, float]:
    """Check available disk space at the specified path.

    Args:
        path: Path to check disk space for

    Returns:
        Tuple[float, float, float]: (free space in GB, total space in GB, percentage free)
    """
    try:
        # Use shutil.disk_usage for cross-platform compatibility
        total_bytes, _used_bytes, free_bytes = shutil.disk_usage(path)
        free_gb = free_bytes / (1024**3)
        total_gb = total_bytes / (1024**3)
        percentage_free = (free_bytes / total_bytes) * 100 if total_bytes > 0 else 0

        return (free_gb, total_gb, percentage_free)
    except Exception as e:
        console.print(f"[yellow]Error getting disk space: {escape(str(e))}[/]")
        return (0.0, 0.0, 0.0)


def set_directory_permissions(
    directory: Path, owner: str, _non_interactive: bool = False
) -> tuple[OperationStatus, str | None]:
    """Set permissions on a directory based on platform.

    Args:
        directory: Path to set permissions on
        owner: Owner string (e.g., "1030:1030")
        _non_interactive: Skip confirmation prompts (unused)

    Returns:
        Tuple[OperationStatus, Optional[str]]: Status and message
    """
    if not directory.exists():
        return OperationStatus.ERROR, f"Directory {directory} does not exist"

    platform_type = get_platform()

    if platform_type == Platform.WINDOWS:
        # Windows doesn't use the same permission model
        return (
            OperationStatus.WARNING,
            "Permission setting not needed for Windows with Docker bind mounts",
        )

    # For Unix-like systems (Linux and macOS), we'll provide instructions instead of running sudo
    try:
        # Generate instructions for manual permission setting
        instructions: list[str] = []
        instructions.append(f"chown -R {owner} {shlex.quote(str(directory))}")

        if platform_type == Platform.DARWIN:
            instructions.append(f"chmod -R 777 {shlex.quote(str(directory))}")

        # Print instructions
        console.print(
            "[yellow]Please run the following commands with sudo to set proper permissions:[/]"
        )
        for cmd in instructions:
            console.print(f"[yellow]sudo {escape(cmd)}[/]", soft_wrap=True)

        return (
            OperationStatus.SKIPPED,
            "Permissions must be set manually with admin/sudo privileges",
        )

    except Exception as e:
        return (
            OperationStatus.ERROR,
            f"Error preparing permission instructions: {e!s}",
        )
