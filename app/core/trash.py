from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


def move_to_trash(
    paths: list[Path],
    trash_fn: Callable[[str], None] | None = None,
) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Safely send files to the OS Recycle Bin / macOS Trash; never calls unlink."""
    if trash_fn is None:
        from send2trash import send2trash
        trash_fn = send2trash

    moved: list[Path] = []
    failed: list[tuple[Path, str]] = []
    for p in paths:
        target = Path(p)
        try:
            trash_fn(str(target))
            moved.append(target)
        except Exception as exc:
            failed.append((target, str(exc)))
    return moved, failed
