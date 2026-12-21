"""Checksum verification module."""

import hashlib
import re
from pathlib import Path

import requests
from rich.console import Console
from rich.markup import escape

console = Console()


def calculate_sha256(file_path: Path) -> str:
    """
    Calculate SHA256 hash of a file.

    Args:
        file_path: Path to the file

    Returns:
        str: The SHA256 hash of the file
    """
    sha256_hash = hashlib.sha256()
    with file_path.open("rb") as f:
        for byte_block in iter(lambda: f.read(4096), b""):
            sha256_hash.update(byte_block)
    return sha256_hash.hexdigest()


def fetch_checksum(url: str) -> str | None:
    """
    Download the expected SHA256 checksum.

    Returns:
        The checksum, or None (after printing why) if it could not be fetched
    """
    try:
        response = requests.get(url, timeout=30)
    except requests.RequestException as e:
        console.print(f"[red]Could not fetch the checksum: {escape(str(e))}[/]")
        return None
    if not response.ok:
        console.print(
            f"[red]Could not fetch the checksum: HTTP {response.status_code}[/]"
        )
        return None
    checksum = response.text.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", checksum):  # such as a proxy's login page
        console.print(f"[red]The answer from {escape(url)} is not a checksum[/]")
        return None
    return checksum


def verify_checksum(file_path: Path, expected_checksum: str) -> bool:
    """
    Compare the SHA256 of a file with the expected checksum.

    Returns:
        True if they match; False (after printing why) otherwise
    """
    try:
        calculated_checksum = calculate_sha256(file_path)
    except OSError as e:
        console.print(f"[red]Could not read the file to verify it: {escape(str(e))}[/]")
        return False

    if calculated_checksum != expected_checksum:
        console.print("[red]Checksum mismatch![/]")
        console.print(f"Expected: {escape(expected_checksum)}")
        console.print(f"Got:      {calculated_checksum}")
        return False

    console.print("[green]Checksum verification passed[/]")
    return True
