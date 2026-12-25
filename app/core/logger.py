from __future__ import annotations

from datetime import datetime
from pathlib import Path


def format_size(num_bytes: int) -> str:
    """Human-readable byte formatter matching CLI conventions."""
    val = float(max(0, int(num_bytes)))
    if val >= 1024 ** 3:
        return f"{val / (1024 ** 3):.2f} GB"
    if val >= 1024 ** 2:
        return f"{val / (1024 ** 2):.2f} MB"
    if val >= 1024:
        return f"{val / 1024:.1f} KB"
    return f"{int(val)} B"


def unique_timestamp_dir(parent: Path, prefix: str = "") -> Path:
    """Create a collision-free timestamped subdirectory (handles same-second runs)."""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = parent / f"{prefix}{ts}"
    cand = base
    idx = 1
    while cand.exists():
        cand = parent / f"{prefix}{ts}_{idx}"
        idx += 1
    cand.mkdir(parents=True, exist_ok=True)
    return cand


def create_operation_log(project_root: Path, prefix: str, lines: list[str]) -> Path:
    """Write timestamped UTF-8 operation log inside <project_root>/logs/."""
    log_dir = Path(project_root) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = log_dir / f"{prefix}_{ts}.log"
    idx = 1
    while log_path.exists():
        log_path = log_dir / f"{prefix}_{ts}_{idx}.log"
        idx += 1
    content = "\n".join(lines) + ("\n" if lines else "")
    log_path.write_text(content, encoding="utf-8")
    return log_path
