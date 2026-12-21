"""JFrog Artifactory OSS installer module."""

import os
import signal
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus
from pathlib import Path
from types import FrameType

import requests
import semver
import typer
from pydantic import BaseModel, ConfigDict
from rich.console import Console
from rich.markup import escape

from .archive import ArchiveError, extract_archive
from .checksum import fetch_checksum, verify_checksum
from .download import download_file
from .platform import Platform, get_current_platform
from .version import display_versions_table, get_available_versions

console = Console()

BASE_URL = (
    "https://releases.jfrog.io/artifactory/bintray-artifactory/org/artifactory/oss"
)


class ArtifactoryPackage(BaseModel):
    """Model representing an Artifactory package."""

    model_config = ConfigDict(frozen=True)

    version: str
    platform: Platform
    size: str | None = None

    @property
    def filename(self) -> str:
        """Get the filename for the package."""
        extension = "zip" if self.platform == Platform.WINDOWS else "tar.gz"
        return f"jfrog-artifactory-oss-{self.version}-{self.platform.value}.{extension}"


def validate_version(version: str) -> None:
    """Raise ValueError unless `version` is a plain X.Y.Z version."""
    if not version:
        raise ValueError("Version must be a non-empty string")
    try:
        semver.Version.parse(version)
    except ValueError:
        raise ValueError(
            "Version must be in format X.Y.Z where X, Y, and Z are numbers"
        ) from None


def get_default_dest_dir(platform: Platform) -> Path:
    """
    Get the default destination directory based on the platform.

    Args:
        platform: The target platform

    Returns:
        Path: The default destination directory
    """
    # Check for environment variable first
    if "SAPO_INSTALL_DIR" in os.environ:
        return Path(os.environ["SAPO_INSTALL_DIR"])

    # Fall back to platform-specific defaults
    home = Path.home()
    if platform == Platform.WINDOWS:
        return home / "AppData" / "Local" / "Programs" / "Artifactory"
    return home / "dev" / "tools"


class ArtifactoryConfig:
    """Configuration for Artifactory installation."""

    def __init__(
        self,
        version: str,
        platform: Platform | None = None,
        dest_dir: Path | None = None,
        keep_archive: bool = False,
        verify_checksum: bool = True,
        verbose: bool = False,
    ) -> None:
        """
        Initialize Artifactory configuration.

        Args:
            version: Artifactory version to install
            platform: Platform to download for
            dest_dir: Destination directory
            keep_archive: Whether to keep the downloaded archive
            verify_checksum: Whether to verify the downloaded file's checksum
            verbose: Whether to show verbose output

        Raises:
            ValueError: If version is invalid or empty
        """
        validate_version(version)

        self.version = version
        self.platform = platform or get_current_platform()
        self.dest_dir = dest_dir or get_default_dest_dir(self.platform)
        self.keep_archive = keep_archive
        self.verify_checksum = verify_checksum
        self.verbose = verbose
        self.base_url = BASE_URL

    @property
    def package(self) -> ArtifactoryPackage:
        """Get the package configuration."""
        return ArtifactoryPackage(version=self.version, platform=self.platform)

    @property
    def download_url(self) -> str:
        """Get the download URL for the package."""
        return f"{self.base_url}/jfrog-artifactory-oss/{self.version}/{self.package.filename}"

    @property
    def extract_path(self) -> Path:
        """Get the path where the package will be extracted."""
        return self.dest_dir / f"artifactory-oss-{self.version}"

    @property
    def download_path(self) -> Path:
        """Get the path where the package will be downloaded."""
        return self.dest_dir / self.package.filename


_INTERRUPT_SIGNALS = [
    getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)
]


@contextmanager
def _signals_as_interrupt() -> Generator[None]:
    """Make SIGTERM and SIGHUP behave like Ctrl+C so that `finally` blocks run.

    Signals that are ignored stay ignored: `nohup` relies on that.
    """
    previous = {
        sig: handler
        for sig in _INTERRUPT_SIGNALS
        if (handler := signal.getsignal(sig)) != signal.SIG_IGN
    }

    def raise_interrupt(_signum: int, _frame: FrameType | None) -> None:
        # A closing terminal can send more than one, which would stop the cleanup
        for sig in previous:
            signal.signal(sig, signal.SIG_IGN)
        raise KeyboardInterrupt

    for sig in previous:
        signal.signal(sig, raise_interrupt)
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _download(url: str, archive: Path) -> None:
    console.print("\nDownloading package...")
    if not download_file(url, archive):
        console.print("[red]Failed to download package[/red]")
        raise typer.Exit(1)


def _keep(archive: Path, target: Path) -> Path:
    """Move a verified archive to its final name, with normal permissions."""
    umask = os.umask(0)
    os.umask(umask)
    archive.chmod(0o666 & ~umask)
    return archive.replace(target)


def _extract(config: ArtifactoryConfig, archive: Path, staging: Path) -> None:
    """Extract beside the target and rename, so that no partial install appears."""
    console.print("\nExtracting archive...")
    target = config.extract_path
    fresh = not target.exists()
    destination = staging / "extract" if fresh else target
    try:
        extract_archive(archive, destination, verbose=config.verbose)
    except (ArchiveError, KeyboardInterrupt) as e:
        if not fresh:
            console.print(f"[red]{escape(str(target))} may be incomplete[/red]")
        if isinstance(e, KeyboardInterrupt):
            raise
        console.print(f"[red]Failed to extract archive: {escape(str(e))}[/red]")
        raise typer.Exit(1) from e
    if fresh:
        destination.rename(target)
    console.print(f"Extracted to {escape(str(target))}")


def install_artifactory(
    version: str,
    platform: Platform | None = None,
    destination: Path | None = None,
    keep_archive: bool = False,
    verify_checksum_enabled: bool = True,
    non_interactive: bool = False,
    verbose: bool = False,
) -> None:
    """Install Artifactory OSS.

    The expected checksum is fetched first. The archive is downloaded to a private
    staging directory and only gets its final name, replacing any earlier archive,
    once verified and only with `keep_archive`. Staging is always removed, also
    when the installation fails or is interrupted.

    Args:
        version: Package version
        platform: Target platform (default: the current one)
        destination: Installation directory
        keep_archive: Whether to keep downloaded archive
        verify_checksum_enabled: Whether to verify package checksum
        non_interactive: Skip confirmation prompts if True
        verbose: Whether to show verbose extraction logs
    """
    config = ArtifactoryConfig(
        version=version,
        platform=platform,
        dest_dir=destination,
        keep_archive=keep_archive,
        verify_checksum=verify_checksum_enabled,
        verbose=verbose,
    )
    show_info(config)

    with _signals_as_interrupt():
        if not non_interactive and not typer.confirm(
            "Do you want to proceed with the installation?"
        ):
            raise typer.Exit()

        expected = None
        if config.verify_checksum:
            expected = fetch_checksum(f"{config.download_url}.sha256")
            if expected is None:
                raise typer.Exit(1)

        try:
            config.dest_dir.mkdir(parents=True, exist_ok=True)
            staging_dir = tempfile.TemporaryDirectory(
                dir=config.dest_dir, prefix=".sapo-"
            )
        except OSError as e:
            console.print(
                f"[red]Cannot write to {escape(str(config.dest_dir))}: {escape(str(e))}[/red]"
            )
            raise typer.Exit(1) from e

        with staging_dir:
            staging = Path(staging_dir.name)
            archive = staging / config.package.filename
            _download(config.download_url, archive)
            if expected is not None:
                console.print("\nVerifying checksum...")
                if not verify_checksum(archive, expected):
                    raise typer.Exit(1)
            if config.keep_archive:
                archive = _keep(archive, config.download_path)
            _extract(config, archive, staging)

    console.print("\n[green]Installation completed successfully![/green]")


def list_versions(limit: int = 10) -> None:
    """List available Artifactory versions with size and timestamp information."""
    current_platform = get_current_platform()
    try:
        versions = get_available_versions(BASE_URL)
    except requests.RequestException as e:
        console.print(f"[bold red]Error fetching versions: {escape(str(e))}[/]")
        raise typer.Exit(code=1) from e

    extension = "zip" if current_platform == Platform.WINDOWS else "tar.gz"
    display_versions_table(
        BASE_URL,
        versions,
        current_platform,
        f"jfrog-artifactory-oss-{{version}}-{current_platform.value}.{extension}",
        limit,
    )


def show_info(config: ArtifactoryConfig) -> None:
    """Show information about the script and available URLs."""
    console.print("[bold]JFrog Artifactory OSS Installer[/]")
    console.print()

    # Check URL format
    console.print(f"Base URL: [cyan]{escape(config.base_url)}[/]")

    pkg = config.package
    download_url = config.download_url

    # Check if URL is valid
    try:
        response = requests.head(download_url, timeout=5)
        status = (
            f"[green]Available ({response.status_code})[/]"
            if response.status_code == HTTPStatus.OK
            else f"[red]Not Available ({response.status_code})[/]"
        )
    except requests.RequestException as e:
        status = f"[red]Error: {escape(str(e))}[/]"

    console.print(f"Platform: [blue]{config.platform.value}[/]")
    console.print(f"  Filename: {escape(pkg.filename)}")
    console.print(f"  URL: {escape(download_url)}")
    console.print(f"  Status: {status}")
    console.print(f"  Destination: {escape(str(config.dest_dir))}")
    console.print(f"  Extract Path: {escape(str(config.extract_path))}")
    console.print(f"  Keep Archive: {'Yes' if config.keep_archive else 'No'}")
    console.print(f"  Verify Checksum: {'Yes' if config.verify_checksum else 'No'}")
