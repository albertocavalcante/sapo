"""Installation mode module for Artifactory.

This module handles different installation methods for Artifactory.
"""

from enum import StrEnum


class InstallMode(StrEnum):
    """Installation mode enum."""

    LOCAL = "local"
    DOCKER = "docker"


# The newest patch of its branch. Keep it free of known critical vulnerabilities:
# https://docs.jfrog.com/release-info/docs/jfrog-security-advisories
DEFAULT_VERSION = "7.111.22"

__all__ = ["DEFAULT_VERSION", "InstallMode"]
