"""Tests for archive extraction utilities."""

import io
import platform
import stat
import tarfile
import zipfile
from pathlib import Path

import pytest

from sapo.cli.archive import ArchiveError, extract_archive


def create_test_tar(tmp_path: Path) -> Path:
    """Create a test tar.gz archive."""
    archive_path = tmp_path / "test.tar.gz"
    with tarfile.open(archive_path, "w:gz") as tar:
        # Add a file
        file_path = tmp_path / "test.txt"
        file_path.write_text("test content")
        tar.add(file_path, arcname="test.txt")
        # Add a directory
        dir_path = tmp_path / "test_dir"
        dir_path.mkdir()
        (dir_path / "subfile.txt").write_text("sub content")
        tar.add(dir_path, arcname="test_dir")
    return archive_path


def create_test_zip(tmp_path: Path) -> Path:
    """Create a test zip archive."""
    archive_path = tmp_path / "test.zip"
    with zipfile.ZipFile(archive_path, "w") as zip_ref:
        # Add a file
        file_path = tmp_path / "test.txt"
        file_path.write_text("test content")
        zip_ref.write(file_path, "test.txt")
        # Add a directory
        dir_path = tmp_path / "test_dir"
        dir_path.mkdir()
        (dir_path / "subfile.txt").write_text("sub content")
        zip_ref.write(dir_path / "subfile.txt", "test_dir/subfile.txt")
    return archive_path


def create_test_tar_with_prefix(tmp_path: Path) -> Path:
    """Create a test tar.gz archive with a top-level directory."""
    archive_path = tmp_path / "test.tar.gz"
    with tarfile.open(archive_path, "w:gz") as tar:
        # Add a file
        file_path = tmp_path / "test.txt"
        file_path.write_text("test content")
        tar.add(file_path, arcname="test_prefix/test.txt")
        # Add a directory
        dir_path = tmp_path / "test_dir"
        dir_path.mkdir()
        (dir_path / "subfile.txt").write_text("sub content")
        tar.add(dir_path, arcname="test_prefix/test_dir")
    return archive_path


def test_extract_tar(tmp_path: Path) -> None:
    """Test extracting a tar.gz archive."""
    archive_path = create_test_tar(tmp_path)
    extract_to = tmp_path / "extract"

    extract_archive(archive_path, extract_to)
    assert (extract_to / "test.txt").exists()
    assert (extract_to / "test.txt").read_text() == "test content"
    assert (extract_to / "test_dir" / "subfile.txt").exists()
    assert (extract_to / "test_dir" / "subfile.txt").read_text() == "sub content"


def test_extract_tar_verbose(tmp_path: Path) -> None:
    """Test extracting a tar.gz archive with verbose output."""
    archive_path = create_test_tar(tmp_path)
    extract_to = tmp_path / "extract"

    extract_archive(archive_path, extract_to, verbose=True)
    assert (extract_to / "test.txt").exists()
    assert (extract_to / "test.txt").read_text() == "test content"
    assert (extract_to / "test_dir" / "subfile.txt").exists()
    assert (extract_to / "test_dir" / "subfile.txt").read_text() == "sub content"


def test_extract_zip(tmp_path: Path) -> None:
    """Test extracting a zip archive."""
    archive_path = create_test_zip(tmp_path)
    extract_to = tmp_path / "extract"

    extract_archive(archive_path, extract_to)
    assert (extract_to / "test.txt").exists()
    assert (extract_to / "test.txt").read_text() == "test content"
    assert (extract_to / "test_dir" / "subfile.txt").exists()
    assert (extract_to / "test_dir" / "subfile.txt").read_text() == "sub content"


def test_extract_zip_verbose(tmp_path: Path) -> None:
    """Test extracting a zip archive with verbose output."""
    archive_path = create_test_zip(tmp_path)
    extract_to = tmp_path / "extract"

    extract_archive(archive_path, extract_to, verbose=True)
    assert (extract_to / "test.txt").exists()
    assert (extract_to / "test.txt").read_text() == "test content"
    assert (extract_to / "test_dir" / "subfile.txt").exists()
    assert (extract_to / "test_dir" / "subfile.txt").read_text() == "sub content"


def test_extract_nonexistent_archive(tmp_path: Path) -> None:
    """Test extracting a nonexistent archive."""
    archive_path = tmp_path / "nonexistent.tar.gz"
    extract_to = tmp_path / "extract"

    with pytest.raises(ArchiveError):
        extract_archive(archive_path, extract_to)


def test_extract_corrupted_archive(tmp_path: Path) -> None:
    """Test extracting a corrupted archive."""
    archive_path = tmp_path / "corrupted.tar.gz"
    archive_path.write_bytes(b"corrupted content")
    extract_to = tmp_path / "extract"

    with pytest.raises(ArchiveError):
        extract_archive(archive_path, extract_to)


@pytest.mark.skipif(
    platform.system() == "Windows", reason="Permission test not reliable on Windows"
)
def test_extract_permission_error(tmp_path: Path) -> None:
    """Test extracting with permission error."""
    archive_path = create_test_tar(tmp_path)
    extract_to = tmp_path / "extract"

    # Create a read-only directory
    extract_to.mkdir()
    extract_to.chmod(0o444)  # Read-only

    with pytest.raises(ArchiveError):
        extract_archive(archive_path, extract_to)


def test_extract_existing_directory(tmp_path: Path) -> None:
    """Test extracting to an existing directory with files."""
    archive_path = create_test_tar(tmp_path)
    extract_to = tmp_path / "extract"
    extract_to.mkdir()
    (extract_to / "existing.txt").write_text("existing content")

    extract_archive(archive_path, extract_to)
    assert (extract_to / "existing.txt").exists()
    assert (extract_to / "test.txt").exists()
    assert (extract_to / "test_dir" / "subfile.txt").exists()


def test_extract_tar_strip_prefix(tmp_path: Path) -> None:
    """Test extracting a tar.gz archive with a top-level directory."""
    archive_path = create_test_tar_with_prefix(tmp_path)
    extract_to = tmp_path / "extract"

    extract_archive(archive_path, extract_to)
    assert (extract_to / "test.txt").exists()
    assert (extract_to / "test.txt").read_text() == "test content"
    assert (extract_to / "test_dir" / "subfile.txt").exists()
    assert (extract_to / "test_dir" / "subfile.txt").read_text() == "sub content"


Entry = tuple[str, bytes, str, int]
"""Name, content or link target, kind (file, dir, symlink, hardlink) and mode."""

TAR_KINDS = {
    "file": tarfile.REGTYPE,
    "dir": tarfile.DIRTYPE,
    "symlink": tarfile.SYMTYPE,
    "hardlink": tarfile.LNKTYPE,
}
ZIP_KINDS = {"file": stat.S_IFREG, "dir": stat.S_IFDIR, "symlink": stat.S_IFLNK}

needs_symlinks = pytest.mark.skipif(
    platform.system() == "Windows", reason="Creating symlinks needs privileges"
)


def make_archive(path: Path, entries: list[Entry]) -> Path:
    """Write a tar.gz or zip archive containing the given entries."""
    if path.suffix == ".zip":
        with zipfile.ZipFile(path, "w") as archive:
            for name, content, kind, mode in entries:
                info = zipfile.ZipInfo(name + "/" * (kind == "dir"))
                info.external_attr = (ZIP_KINDS[kind] | mode) << 16
                archive.writestr(info, content)
        return path
    with tarfile.open(path, "w:gz") as tar:
        for name, content, kind, mode in entries:
            member = tarfile.TarInfo(name)
            member.type = TAR_KINDS[kind]
            member.mode = mode
            if kind == "file":
                member.size = len(content)
                tar.addfile(member, io.BytesIO(content))
            else:
                member.linkname = content.decode()
                tar.addfile(member)
    return path


@pytest.mark.parametrize("suffix", [".tar.gz", ".zip"])
@pytest.mark.parametrize(
    "entries",
    [
        pytest.param(
            [
                ("a", b"x", "file", 0o644),
                ("link", b"../../outside", "symlink", 0o777),
                ("link/evil", b"x", "file", 0o644),
            ],
            id="symlink-no-root",
            marks=needs_symlinks,
        ),
        pytest.param([("root/sub/../../../evil", b"x", "file", 0o644)], id="dotdot"),
        pytest.param(
            [("a", b"x", "file", 0o644), ("b/../../evil", b"x", "file", 0o644)],
            id="dotdot-no-root",
        ),
        pytest.param(
            [
                ("root/link", b"../../outside", "symlink", 0o777),
                ("root/link/evil", b"x", "file", 0o644),
            ],
            id="relative-symlink",
            marks=needs_symlinks,
        ),
        pytest.param(
            [("root/link", b"/etc", "symlink", 0o777), ("root/a", b"x", "file", 0o644)],
            id="absolute-symlink",
            marks=needs_symlinks,
        ),
    ],
)
def test_escaping_members_are_rejected(
    tmp_path: Path, suffix: str, entries: list[Entry]
) -> None:
    """No member may be written outside the destination."""
    outside = tmp_path / "outside"
    outside.mkdir()
    archive = make_archive(tmp_path / f"bad{suffix}", entries)

    with pytest.raises(ArchiveError):
        extract_archive(archive, tmp_path / "nested" / "dest")

    assert not list(outside.iterdir())
    assert not list(tmp_path.rglob("evil"))


def test_hard_link_to_outside_file_is_rejected(tmp_path: Path) -> None:
    """A hard link must not let the archive overwrite other files."""
    victim = tmp_path / "victim"
    victim.write_text("precious")
    archive = make_archive(
        tmp_path / "bad.tar.gz",
        [
            ("root/a", b"../../victim", "hardlink", 0o644),
            ("root/a", b"overwritten", "file", 0o644),
        ],
    )

    with pytest.raises(ArchiveError):
        extract_archive(archive, tmp_path / "nested" / "dest")

    assert victim.read_text() == "precious"


@needs_symlinks
def test_zip_does_not_write_through_existing_links(tmp_path: Path) -> None:
    """A link already in the destination is replaced, not followed."""
    victim = tmp_path / "victim"
    victim.write_text("precious")
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "a").symlink_to(victim)
    archive = make_archive(
        tmp_path / "a.zip",
        [("root/a", b"new", "file", 0o644), ("root/b", b"", "file", 0o644)],
    )

    extract_archive(archive, dest)

    assert victim.read_text() == "precious"
    assert (dest / "a").read_text() == "new"


def test_hard_links_keep_their_content(tmp_path: Path) -> None:
    """Hard link targets are resolved from the archive root."""
    archive = make_archive(
        tmp_path / "a.tar.gz",
        [
            ("root/lib/a.jar", b"JAR", "file", 0o644),
            ("root/lib/b.jar", b"root/lib/a.jar", "hardlink", 0o644),
        ],
    )

    for _ in range(2):
        extract_archive(archive, tmp_path / "dest")

    assert (tmp_path / "dest/lib/b.jar").read_bytes() == b"JAR"


@pytest.mark.parametrize("suffix", [".tar.gz", ".zip"])
def test_layout_matches_archive_without_its_root(tmp_path: Path, suffix: str) -> None:
    """Root is stripped; empty directories and names with dots are kept."""
    archive = make_archive(
        tmp_path / f"a{suffix}",
        [
            ("root", b"", "dir", 0o755),
            ("root/temp", b"", "dir", 0o755),
            ("root/a..b.txt", b"1", "file", 0o644),
            ("root/..data", b"2", "file", 0o644),
        ],
    )
    dest = tmp_path / "dest"

    extract_archive(archive, dest)

    assert sorted(p.name for p in dest.iterdir()) == ["..data", "a..b.txt", "temp"]


@needs_symlinks
@pytest.mark.parametrize("suffix", [".tar.gz", ".zip"])
def test_extracting_twice_replaces_dangling_symlink(
    tmp_path: Path, suffix: str
) -> None:
    """A second extraction to the same place succeeds."""
    archive = make_archive(
        tmp_path / f"a{suffix}",
        [
            ("root/link", b"missing", "symlink", 0o777),
            ("root/file", b"1", "file", 0o644),
        ],
    )

    for _ in range(2):
        extract_archive(archive, tmp_path / "dest")

    assert (tmp_path / "dest/link").is_symlink()


def test_read_only_directory_in_tar(tmp_path: Path) -> None:
    """A read-only directory can still receive its own files."""
    archive = make_archive(
        tmp_path / "a.tar.gz",
        [("root/ro", b"", "dir", 0o555), ("root/ro/f", b"1", "file", 0o644)],
    )

    extract_archive(archive, tmp_path / "dest")

    assert (tmp_path / "dest/ro/f").read_text() == "1"


def test_zip_without_unix_permissions_is_readable(tmp_path: Path) -> None:
    """DOS attributes are not mistaken for mode 000."""
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as archive:
        info = zipfile.ZipInfo("a.txt")
        info.external_attr = 0x20
        archive.writestr(info, "1")

    extract_archive(path, tmp_path / "dest")

    assert (tmp_path / "dest/a.txt").read_text() == "1"


@pytest.mark.parametrize("name", ["a.zip", "a.rar"])
def test_unreadable_archives_raise(tmp_path: Path, name: str) -> None:
    """Corrupt and unsupported archives give one error type."""
    path = tmp_path / name
    path.write_bytes(b"junk")

    with pytest.raises(ArchiveError):
        extract_archive(path, tmp_path / "dest")


def test_truncated_tar_raises(tmp_path: Path) -> None:
    """A partial download is reported as an archive error."""
    archive = make_archive(
        tmp_path / "a.tar.gz", [("root/a", bytes(range(256)) * 50, "file", 0o644)]
    )
    data = archive.read_bytes()
    archive.write_bytes(data[: len(data) // 2])

    with pytest.raises(ArchiveError):
        extract_archive(archive, tmp_path / "dest")


def test_hard_link_to_missing_member_raises(tmp_path: Path) -> None:
    """A hard link whose target is not in the archive is an archive error."""
    archive = make_archive(
        tmp_path / "a.tar.gz",
        [("root/a", b"root/gone", "hardlink", 0o644)],
    )

    with pytest.raises(ArchiveError):
        extract_archive(archive, tmp_path / "dest")


@needs_symlinks
@pytest.mark.parametrize("suffix", [".tar.gz", ".zip"])
def test_later_members_cannot_redirect_a_link(tmp_path: Path, suffix: str) -> None:
    """A link that is safe when created stays inside the destination."""
    archive = make_archive(
        tmp_path / f"a{suffix}",
        [
            ("root/a", b"p/q/../..", "symlink", 0o777),
            ("root/p", b"", "dir", 0o755),
            ("root/p/q", b"..", "symlink", 0o777),
        ],
    )
    dest = tmp_path / "dest"

    extract_archive(archive, dest)

    assert (dest / "a").resolve() == dest.resolve()


@needs_symlinks
def test_hard_link_to_dangling_symlink(tmp_path: Path) -> None:
    """The system tar stores two names of one symlink this way."""
    archive = make_archive(
        tmp_path / "a.tar.gz",
        [
            ("root/l", b"missing", "symlink", 0o777),
            ("root/m", b"root/l", "hardlink", 0o777),
        ],
    )

    extract_archive(archive, tmp_path / "dest")

    assert (tmp_path / "dest/m").is_symlink()


@pytest.mark.parametrize("suffix", [".tar.gz", ".zip"])
def test_extracting_twice_replaces_read_only_files(tmp_path: Path, suffix: str) -> None:
    """Read-only files do not block a second extraction."""
    archive = make_archive(
        tmp_path / f"a{suffix}",
        [("root/a", b"1", "file", 0o444), ("root/b", b"2", "file", 0o444)],
    )

    for _ in range(2):
        extract_archive(archive, tmp_path / "dest")

    assert (tmp_path / "dest/a").read_bytes() == b"1"


def test_impossible_timestamp_raises(tmp_path: Path) -> None:
    """Out-of-range metadata is an archive error."""
    path = tmp_path / "a.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        member = tarfile.TarInfo("a")
        member.pax_headers = {"mtime": "1e30"}
        tar.addfile(member)

    with pytest.raises(ArchiveError):
        extract_archive(path, tmp_path / "dest")


def test_corrupt_lzma_zip_raises(tmp_path: Path) -> None:
    """Compressed data errors are archive errors for every method."""
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_LZMA) as archive:
        archive.writestr("a", bytes(range(256)) * 50)
    data = bytearray(path.read_bytes())
    data[31 + 4 : 31 + 9] = b"\xff" * 5  # LZMA properties, after name and header
    path.write_bytes(data)

    with pytest.raises(ArchiveError):
        extract_archive(path, tmp_path / "dest")
