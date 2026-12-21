"""Archive extraction that never writes outside the destination."""

import lzma
import os
import shutil
import stat
import tarfile
import zipfile
import zlib
from collections.abc import Iterable
from pathlib import Path, PurePosixPath, PureWindowsPath

from rich.console import Console
from rich.markup import escape

console = Console()


# What tarfile and zipfile raise for unsafe, corrupt, encrypted or unsupported
# archives, besides plain I/O errors
_EXTRACTION_ERRORS = (
    OSError,
    tarfile.TarError,
    zipfile.BadZipFile,
    zlib.error,
    lzma.LZMAError,
    ArithmeticError,
    EOFError,
    KeyError,
    RuntimeError,
    ValueError,
)


class ArchiveError(Exception):
    """An archive could not be extracted."""


def extract_archive(
    archive_path: Path, extract_to: Path, *, verbose: bool = False
) -> None:
    """Extract a tar.gz or zip archive, dropping its top-level directory.

    Args:
        archive_path: Path to the archive file
        extract_to: Directory to extract to
        verbose: Whether to print each member

    Raises:
        ArchiveError: If the archive is unreadable, unsafe or unsupported
    """
    if archive_path.name.endswith((".tar.gz", ".tgz")):
        extract = _extract_tar
    elif archive_path.suffix == ".zip":
        extract = _extract_zip
    else:
        raise ArchiveError(f"Unsupported archive format: {archive_path.suffix}")

    try:
        extract_to.mkdir(parents=True, exist_ok=True)
        extract(archive_path, extract_to, verbose=verbose)
    except _EXTRACTION_ERRORS as e:
        raise ArchiveError(str(e)) from e


def _common_root(names: Iterable[str]) -> str | None:
    """Return the directory that contains every member, if there is one."""
    paths = [PurePosixPath(name) for name in names]
    roots = {path.parts[0] for path in paths if path.parts}
    if len(roots) == 1 and any(len(path.parts) > 1 for path in paths):
        return roots.pop()
    return None


def _strip_root(name: str, root: str | None) -> str:
    """Remove the common root from a member name; the root itself becomes ''."""
    path = PurePosixPath(name)
    if root is None or path.parts[:1] != (root,):
        return name
    return "/".join(path.parts[1:])


def _extract_tar(archive_path: Path, extract_to: Path, *, verbose: bool) -> None:
    with tarfile.open(archive_path, "r:gz") as tar:
        members = tar.getmembers()
        if not members:
            raise ArchiveError("Archive is empty")
        root = _common_root(member.name for member in members)
        for member in members:
            member.name = _strip_root(member.name, root)
            if member.islnk():
                # Hard link targets are relative to the archive root, like names
                member.linkname = _strip_root(member.linkname, root)
            if verbose:
                console.print(f"Extracting: {escape(member.name)}")
        # The standard filter rejects anything that escapes the destination
        tar.extractall(
            extract_to, [member for member in members if member.name], filter="data"
        )


def _extract_zip(archive_path: Path, extract_to: Path, *, verbose: bool) -> None:
    with zipfile.ZipFile(archive_path) as archive:
        members = archive.infolist()
        root = _common_root(member.filename for member in members)
        for member in members:
            name = _strip_root(member.filename, root)
            if not name:
                continue
            if verbose:
                console.print(f"Extracting: {escape(name)}")
            _extract_zip_member(archive, member, extract_to, name)


def _extract_zip_member(
    archive: zipfile.ZipFile, member: zipfile.ZipInfo, dest: Path, name: str
) -> None:
    windows = PureWindowsPath(name)  # also splits on backslashes
    if windows.drive or windows.root or ".." in windows.parts:
        raise ArchiveError(f"Archive member has an unsafe path: {name}")
    target = dest / name
    _require_inside(dest, target if member.is_dir() else target.parent, name)

    if member.is_dir():
        target.mkdir(parents=True, exist_ok=True)
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    # Replace links and read-only files instead of writing through them
    _remove(target)

    mode = member.external_attr >> 16  # zero when the zip has no Unix attributes
    if stat.S_ISLNK(mode):
        # Normalize, so that later members cannot change where the link leads
        link = os.path.normpath(archive.read(member).decode())
        _require_inside(dest, target.parent / link, name)
        target.symlink_to(link)
        return

    with archive.open(member) as source, target.open("wb") as output:
        shutil.copyfileobj(source, output)
    if permissions := mode & 0o777:
        target.chmod(permissions)


def _remove(path: Path) -> None:
    """Remove a file that may be read-only, or a link."""
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        # Only Windows refuses because of the file itself, not its directory
        if os.name != "nt" or path.is_symlink():
            raise
        path.chmod(stat.S_IWRITE)
        path.unlink()


def _require_inside(dest: Path, path: Path, name: str) -> None:
    """Reject a path that resolves outside `dest`, following existing links."""
    if not path.resolve().is_relative_to(dest.resolve()):
        raise ArchiveError(f"Archive member is outside the destination: {name}")
