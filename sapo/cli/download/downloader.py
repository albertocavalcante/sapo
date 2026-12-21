"""File download utilities."""

import contextlib
import tempfile
from pathlib import Path

import requests
from rich.console import Console
from rich.markup import escape

from sapo.cli.download.progress import ProgressTracker

console = Console()


def download_file(url: str, local_path: Path, timeout: int = 30) -> bool:
    """
    Download a file from a URL with progress bar using Rich.

    Args:
        url: The URL to download from
        local_path: The local path to save the file to
        timeout: Timeout in seconds for the download

    Returns:
        bool: True if download was successful, False otherwise
    """
    try:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        # Beside the destination, so that the final replace never crosses filesystems.
        with tempfile.NamedTemporaryFile(
            dir=local_path.parent, prefix=f".{local_path.name}.", delete=False
        ) as temp_file:
            temp_path = Path(temp_file.name)
    except OSError as e:
        console.print(
            f"[bold red]Error creating {escape(str(local_path.parent))}: {escape(str(e))}[/]"
        )
        return False

    try:
        console.print(f"[dim]URL: {escape(url)}[/dim]")
        with requests.get(url, stream=True, timeout=timeout) as response:
            response.raise_for_status()
            total_size = int(response.headers.get("content-length", 0))

            if total_size == 0:
                console.print(
                    "[yellow]Warning: Content length not provided by server, progress may be inaccurate[/]"
                )

            with (
                ProgressTracker(
                    f"Downloading {escape(local_path.name)}", total_size
                ) as progress,
                temp_path.open("wb") as f,
            ):
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:  # filter out keep-alive new chunks
                        f.write(chunk)
                        progress.update(len(chunk))

        temp_path.replace(local_path)
    except requests.RequestException as e:
        error_type = type(e).__name__.replace("Exception", "")
        console.print(f"[bold red]Error: {error_type} failed: {escape(str(e))}[/]")
        return False
    except OSError as e:
        console.print(
            f"[bold red]Error writing {escape(str(local_path))}: {escape(str(e))}[/]"
        )
        return False
    finally:
        # Also runs on Ctrl+C: a partial download never stays behind.
        with contextlib.suppress(OSError):
            temp_path.unlink(missing_ok=True)

    return True
