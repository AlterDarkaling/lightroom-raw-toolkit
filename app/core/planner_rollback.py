from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path

from app.core import trash
from app.core.models import RollbackEntry, RollbackPlan


def discover_backups(project_root: Path) -> list[dict]:
    """List centralized backups/jpg_restore_* folders newest-first with counts & JpgRoot."""
    backup_root = Path(project_root) / "backups"
    if not backup_root.is_dir():
        return []

    dirs = sorted(
        (d for d in backup_root.glob("jpg_restore_*") if d.is_dir()),
        key=lambda p: p.name,
        reverse=True,
    )
    out: list[dict] = []
    for d in dirs:
        mf_path = d / "manifest.json"
        jpg_root = ""
        if mf_path.is_file():
            try:
                data = json.loads(mf_path.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict) and isinstance(data.get("JpgRoot"), str):
                    jpg_root = data["JpgRoot"]
            except Exception:
                pass
        files = [f for f in d.rglob("*") if f.is_file() and f.name.lower() != "manifest.json"]
        total_bytes = sum(f.stat().st_size for f in files)
        out.append({
            "backup_dir": d,
            "name": d.name,
            "jpg_root": jpg_root,
            "file_count": len(files),
            "total_bytes": total_bytes,
        })
    return out


def plan_rollback(backup_dir: Path, target_root_override: Path | None = None) -> RollbackPlan:
    """Inspect a centralized backup directory and construct a RollbackPlan."""
    bdir = Path(backup_dir).resolve()
    if not bdir.is_dir():
        raise FileNotFoundError(f"Backup directory not found: {bdir}")

    target_root: Path | None = Path(target_root_override).resolve() if target_root_override else None
    if target_root is None:
        mf_path = bdir / "manifest.json"
        if mf_path.is_file():
            data = json.loads(mf_path.read_text(encoding="utf-8-sig"))
            raw_root = data.get("JpgRoot") if isinstance(data, dict) else None
            if isinstance(raw_root, str) and raw_root.strip():
                target_root = Path(raw_root.strip())

    if target_root is None or not target_root.is_dir():
        raise FileNotFoundError("Target JPG root not found; specify a target root folder override.")

    entries: list[RollbackEntry] = []
    total_bytes = 0
    for f in sorted(bdir.rglob("*")):
        if not f.is_file() or f.name.lower() == "manifest.json":
            continue
        sz = f.stat().st_size
        if sz <= 0:
            continue
        rel = f.relative_to(bdir)
        entries.append(
            RollbackEntry(
                backup_file=f,
                relative_path=str(rel).replace("\\", "/"),
                target_path=target_root / rel,
                size_bytes=sz,
            )
        )
        total_bytes += sz

    return RollbackPlan(
        backup_dir=bdir,
        target_root=target_root,
        entries=entries,
        total_bytes=total_bytes,
    )


def execute_rollback(
    plan: RollbackPlan,
    remove_backup_after: bool = False,
    trash_backup_fn: Callable[[str], None] | None = None,
) -> tuple[int, list[tuple[Path, str]]]:
    """Restore original backup bytes and mtimes over target JPGs cleanly."""
    restored = 0
    failures: list[tuple[Path, str]] = []

    for ent in plan.entries:
        try:
            ent.target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ent.backup_file, ent.target_path)
            restored += 1
        except Exception as exc:
            failures.append((ent.target_path, str(exc)))

    if remove_backup_after and not failures and plan.backup_dir.is_dir():
        if trash_backup_fn is not None:
            trash_backup_fn(str(plan.backup_dir))
        else:
            trash.move_to_trash([plan.backup_dir])

    return restored, failures
