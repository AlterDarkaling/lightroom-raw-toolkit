from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path

from app.core import trash
from app.core.models import RollbackEntry, RollbackPlan
from app.core.planner_clean import STAGING_DIR_NAME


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
            "kind": "jpg_backup",
            "backup_dir": d,
            "name": d.name,
            "jpg_root": jpg_root,
            "file_count": len(files),
            "total_bytes": total_bytes,
        })
    return out


def discover_staging_batches(photo_root: Path | None) -> list[dict]:
    """List _ToDelete_Staging/<timestamp> quarantine batches newest-first."""
    if not photo_root:
        return []
    staging_root = Path(photo_root) / STAGING_DIR_NAME
    if not staging_root.is_dir():
        return []

    dirs = sorted(
        (d for d in staging_root.iterdir() if d.is_dir()),
        key=lambda p: p.name,
        reverse=True,
    )
    out: list[dict] = []
    for d in dirs:
        mf_path = d / "staging_manifest.json"
        root_str = str(photo_root)
        existing_bytes = 0
        existing_count = 0
        bdir_res = d.resolve()
        if mf_path.is_file():
            try:
                data = json.loads(mf_path.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict):
                    if isinstance(data.get("RootPath"), str) and data["RootPath"].strip():
                        root_str = data["RootPath"]
                    for ent in data.get("Files") or []:
                        if not isinstance(ent, dict):
                            continue
                        dst_rel = ent.get("dst_rel")
                        dst_s = ent.get("dst")
                        dp: Path | None = None
                        if isinstance(dst_rel, str) and dst_rel.strip():
                            cand = (bdir_res / dst_rel).resolve()
                            if cand.is_relative_to(bdir_res) and cand.is_file() and not cand.is_symlink():
                                dp = cand
                        elif dst_s:
                            cand = Path(dst_s).resolve()
                            if cand.is_relative_to(bdir_res) and cand.is_file() and not cand.is_symlink():
                                dp = cand
                            else:
                                # Moved-drive fallback: match relative suffix under current staging batch dir.
                                parts = Path(dst_s).parts
                                for idx in range(len(parts) - 1, -1, -1):
                                    if parts[idx] == d.name and idx + 1 < len(parts):
                                        alt = (bdir_res / Path(*parts[idx + 1 :])).resolve()
                                        if alt.is_relative_to(bdir_res) and alt.is_file() and not alt.is_symlink():
                                            dp = alt
                                        break
                        if dp is None:
                            continue
                        try:
                            existing_bytes += dp.stat().st_size
                            existing_count += 1
                        except OSError:
                            continue
            except Exception:
                pass
        if existing_count == 0:
            files = [
                f
                for f in d.rglob("*")
                if f.is_file() and not f.is_symlink() and f.name.lower() != "staging_manifest.json"
            ]
            if not files:
                continue
            existing_count = len(files)
            existing_bytes = sum(f.stat().st_size for f in files)
        out.append({
            "kind": "staging",
            "backup_dir": d,
            "name": d.name,
            "jpg_root": root_str,
            "file_count": existing_count,
            "total_bytes": existing_bytes,
        })
    return out


def discover_all_batches(project_root: Path, photo_root: Path | None = None) -> list[dict]:
    """Return both staging quarantine batches (newest-first) and JPG backups."""
    return discover_staging_batches(photo_root) + discover_backups(project_root)


def _cleanup_empty_staging_tree(staging_dir: Path) -> None:
    """Remove empty subdirs and orphaned manifest/parent _ToDelete_Staging after full restore."""
    for sub in sorted((p for p in staging_dir.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            sub.rmdir()
        except OSError:
            pass
    rem = [f for f in staging_dir.rglob("*") if f.is_file() and f.name.lower() != "staging_manifest.json"]
    if not rem:
        mf = staging_dir / "staging_manifest.json"
        if mf.is_file():
            try:
                mf.unlink()
            except OSError:
                pass
        try:
            staging_dir.rmdir()
        except OSError:
            pass
        parent_staging = staging_dir.parent
        if parent_staging.name == STAGING_DIR_NAME:
            try:
                parent_staging.rmdir()
            except OSError:
                pass


def _resolve_staging_entry_paths(
    bdir: Path,
    orig_root: Path,
    target_root: Path,
    target_root_override: Path | None,
    ent: dict,
) -> tuple[Path, Path, str] | None:
    """Safely resolve a staging manifest entry within bdir and target_root (blocks traversal & symlinks)."""
    orig_root_res = orig_root.resolve()
    target_root_res = target_root.resolve()

    dst_rel = ent.get("dst_rel")
    dst_s = ent.get("dst")
    dst_p: Path | None = None
    if isinstance(dst_rel, str) and dst_rel.strip():
        cand = (bdir / dst_rel)
        if not cand.is_symlink() and cand.resolve().is_relative_to(bdir) and cand.resolve().is_file():
            dst_p = cand.resolve()
    elif isinstance(dst_s, str) and dst_s.strip():
        raw_dst = Path(dst_s)
        if not raw_dst.is_symlink() and raw_dst.resolve().is_relative_to(bdir) and raw_dst.resolve().is_file():
            dst_p = raw_dst.resolve()
        else:
            # Handle moved drive / renamed parent folder when batch dir name matches.
            parts = raw_dst.parts
            for idx in range(len(parts) - 1, -1, -1):
                if parts[idx] == bdir.name and idx + 1 < len(parts):
                    alt = bdir / Path(*parts[idx + 1 :])
                    if not alt.is_symlink() and alt.resolve().is_relative_to(bdir) and alt.resolve().is_file():
                        dst_p = alt.resolve()
                    break
    if dst_p is None:
        return None

    rel_disp = str(dst_p.relative_to(bdir)).replace("\\", "/")

    src_rel = ent.get("src_rel")
    src_s = ent.get("src")
    rel_src: Path | None = None
    if isinstance(src_rel, str) and src_rel.strip():
        rel_src = Path(src_rel)
    elif isinstance(src_s, str) and src_s.strip():
        raw_src = Path(src_s)
        try:
            rel_src = raw_src.resolve().relative_to(orig_root_res)
        except ValueError:
            # If the drive letter changed (no override), reconstruct from manifest RootPath parts.
            try:
                rel_src = raw_src.relative_to(orig_root)
            except ValueError:
                return None
    if rel_src is None or rel_src.is_absolute():
        return None

    cand_src = (target_root_res / rel_src).resolve()
    if not cand_src.is_relative_to(target_root_res):
        return None
    if target_root_override is None and isinstance(src_s, str) and src_s.strip():
        orig_cand = (orig_root_res / rel_src).resolve()
        if orig_cand.is_relative_to(orig_root_res):
            cand_src = orig_cand
    return dst_p, cand_src, rel_disp


def plan_rollback(
    backup_dir: Path,
    target_root_override: Path | None = None,
    action_mode: str = "restore",
) -> RollbackPlan:
    """Inspect a JPG backup or _ToDelete_Staging quarantine directory and construct a RollbackPlan."""
    bdir = Path(backup_dir).resolve()
    if not bdir.is_dir():
        raise FileNotFoundError(f"Backup directory not found: {bdir}")

    staging_mf = bdir / "staging_manifest.json"
    is_staging_dir = staging_mf.is_file() or bdir.parent.name == STAGING_DIR_NAME
    if is_staging_dir:
        orig_root = bdir.parent.parent
        raw_entries: list[dict] = []
        if staging_mf.is_file():
            data = json.loads(staging_mf.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                raw_root = data.get("RootPath")
                if isinstance(raw_root, str) and raw_root.strip():
                    orig_root = Path(raw_root.strip())
                raw_entries = [e for e in (data.get("Files") or []) if isinstance(e, dict)]
        target_root = Path(target_root_override).resolve() if target_root_override else orig_root.resolve()
        entries: list[RollbackEntry] = []
        total_bytes = 0
        seen_dst: set[Path] = set()
        for ent in raw_entries:
            resolved = _resolve_staging_entry_paths(bdir, orig_root, target_root, target_root_override, ent)
            if resolved is None:
                continue
            dst_p, src_p, rel_disp = resolved
            if dst_p in seen_dst:
                continue
            try:
                sz = dst_p.stat().st_size
            except OSError:
                continue
            seen_dst.add(dst_p)
            entries.append(
                RollbackEntry(
                    backup_file=dst_p,
                    relative_path=rel_disp,
                    target_path=src_p,
                    size_bytes=sz,
                    checked=True,
                )
            )
            total_bytes += sz
        # Fallback for interrupted staging batches before manifest existed: list safe files inside bdir.
        if not staging_mf.is_file() and not entries:
            for f in sorted(bdir.rglob("*")):
                if not f.is_file() or f.is_symlink() or f.name.lower() == "staging_manifest.json":
                    continue
                rf = f.resolve()
                if not rf.is_relative_to(bdir):
                    continue
                rel = rf.relative_to(bdir)
                tgt = (target_root / rel).resolve()
                if not tgt.is_relative_to(target_root):
                    continue
                try:
                    sz = rf.stat().st_size
                except OSError:
                    continue
                entries.append(
                    RollbackEntry(
                        backup_file=rf,
                        relative_path=str(rel).replace("\\", "/"),
                        target_path=tgt,
                        size_bytes=sz,
                        checked=True,
                    )
                )
                total_bytes += sz
        return RollbackPlan(
            backup_dir=bdir,
            target_root=target_root,
            entries=entries,
            total_bytes=total_bytes,
            kind="staging",
            action_mode=action_mode if action_mode in ("restore", "purge") else "restore",
        )

    target_root_jpg: Path | None = Path(target_root_override).resolve() if target_root_override else None
    if target_root_jpg is None:
        mf_path = bdir / "manifest.json"
        if mf_path.is_file():
            data = json.loads(mf_path.read_text(encoding="utf-8-sig"))
            raw_root = data.get("JpgRoot") if isinstance(data, dict) else None
            if isinstance(raw_root, str) and raw_root.strip():
                target_root_jpg = Path(raw_root.strip()).resolve()

    if target_root_jpg is None or not target_root_jpg.is_dir():
        raise FileNotFoundError("Target JPG root not found; specify a target root folder override.")

    target_root_jpg = target_root_jpg.resolve()
    entries = []
    total_bytes = 0
    for f in sorted(bdir.rglob("*")):
        if not f.is_file() or f.is_symlink() or f.name.lower() == "manifest.json":
            continue
        rf = f.resolve()
        if not rf.is_relative_to(bdir):
            continue
        sz = rf.stat().st_size
        if sz <= 0:
            continue
        rel = rf.relative_to(bdir)
        tgt = (target_root_jpg / rel).resolve()
        if not tgt.is_relative_to(target_root_jpg):
            continue
        entries.append(
            RollbackEntry(
                backup_file=rf,
                relative_path=str(rel).replace("\\", "/"),
                target_path=tgt,
                size_bytes=sz,
                checked=True,
            )
        )
        total_bytes += sz

    return RollbackPlan(
        backup_dir=bdir,
        target_root=target_root_jpg,
        entries=entries,
        total_bytes=total_bytes,
        kind="jpg_backup",
        action_mode="restore",
    )


def execute_rollback(
    plan: RollbackPlan,
    remove_backup_after: bool = False,
    trash_backup_fn: Callable[[str], None] | None = None,
) -> tuple[int, list[tuple[Path, str]]]:
    """Restore original backup JPGs or staged RAWs, or safely trash a reviewed staging batch."""
    if plan.kind == "staging" and plan.action_mode == "purge":
        target_list = [plan.backup_dir]
        moved, failed = trash.move_to_trash(target_list, trash_fn=trash_backup_fn)
        if plan.backup_dir in moved:
            parent_staging = plan.backup_dir.parent
            if parent_staging.name == STAGING_DIR_NAME:
                try:
                    parent_staging.rmdir()
                except OSError:
                    pass
            return len(plan.entries), failed
        return 0, failed

    restored = 0
    failures: list[tuple[Path, str]] = []
    active_entries = [ent for ent in plan.entries if getattr(ent, "checked", True)]

    for ent in active_entries:
        try:
            ent.target_path.parent.mkdir(parents=True, exist_ok=True)
            if plan.kind == "staging":
                if ent.target_path.exists():
                    failures.append((ent.target_path, "Target file already exists (skipped overwrite)"))
                    continue
                shutil.move(str(ent.backup_file), str(ent.target_path))
            else:
                shutil.copy2(ent.backup_file, ent.target_path)
            restored += 1
        except Exception as exc:
            failures.append((ent.target_path, str(exc)))

    if plan.kind == "staging":
        _cleanup_empty_staging_tree(plan.backup_dir)
    elif (
        remove_backup_after
        and not failures
        and len(active_entries) == len(plan.entries)
        and plan.backup_dir.is_dir()
    ):
        try:
            if trash_backup_fn is not None:
                trash_backup_fn(str(plan.backup_dir))
            else:
                _moved, trash_fails = trash.move_to_trash([plan.backup_dir])
                failures.extend(trash_fails)
        except Exception as exc:
            failures.append((plan.backup_dir, str(exc)))

    return restored, failures
