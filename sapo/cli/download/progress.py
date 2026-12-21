"""Progress tracking utilities."""

from typing import Self

from rich.console import Console
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

console = Console()


class ProgressTracker:
    """A context manager for tracking download progress."""

    def __init__(self, description: str, total: int) -> None:
        """
        Initialize the progress tracker.

        Args:
            description: Description of the download
            total: Total size in bytes
        """
        self.progress = Progress(
            TextColumn("[bold blue]{task.description}"),
            BarColumn(),
            DownloadColumn(),
            TransferSpeedColumn(),
            TimeRemainingColumn(),
            console=console,
        )
        self.task = self.progress.add_task(description, total=total)

    def __enter__(self) -> Self:
        """Start the progress tracking."""
        self.progress.start()
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        """Stop the progress tracking."""
        self.progress.stop()

    def update(self, advance: int) -> None:
        """Update the progress."""
        self.progress.update(self.task, advance=advance)
