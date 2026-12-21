"""Installation mode module for Artifactory.

This module handles different installation methods for Artifactory.
"""

from enum import StrEnum


class InstallMode(StrEnum):
    """Installation mode enum."""

    LOCAL = "local"
    DOCKER = "docker"


__all__ = ["InstallMode"]
