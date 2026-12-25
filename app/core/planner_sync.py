from __future__ import annotations

import json
import os
import shutil
import unicodedata
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

from app.core import exif_bridge, logger, platform_paths, ratings_db
from app.core.models import SyncFolderStat, SyncItem, SyncPlan
from app.core.planner_clean import STAGING_DIR_NAME, try_parse_date_prefix


def _norm_key(folder: Path, base_lower: str) -> tuple[str, str]:
    try:
        resolved = str(folder.resolve())
    except OSError:
        resolved = str(folder)
    return (
        unicodedata.normalize("NFC", os.path.normpath(resolved).rstrip("\\/").lower()),
        unicodedata.normalize("NFC", base_lower),
    )


def _folder_rel_key(folder: Path, jpg_root: Path) -> str:
    try:
        rel = folder.resolve().relative_to(jpg_root.resolve())
        s = str(rel).replace("\\", "/")
        return "." if s == "." else s
    except Exception:
        return folder.name


def recalculate_sync_plan(plan: SyncPlan) -> SyncPlan:
    """Update checked write/new/update totals and per-folder counts live."""
    checked_total = 0
    checked_new = 0
    checked_upd = 0

    for fs in plan.folder_stats.values():
        fs.new_count = 0
        fs.update_count = 0

    for it in plan.items:
        if not it.checked:
            continue
        checked_total += 1
        fs = plan.folder_stats.get(it.folder_key)
        if it.action == "new":
            checked_new += 1
            if fs:
                fs.new_count += 1
        else:
            checked_upd += 1
            if fs:
                fs.update_count += 1

    plan.checked_write_count = checked_total
    plan.checked_new_count = checked_new
    plan.checked_update_count = checked_upd
    return plan


def set_sync_item_checked(plan: SyncPlan, jpg_path: Path, checked: bool) -> SyncPlan:
    for it in plan.items:
        if it.jpg_path == jpg_path or os.path.realpath(it.jpg_path) == os.path.realpath(jpg_path):
            it.checked = checked
            break
    return recalculate_sync_plan(plan)


def set_sync_folder_checked(plan: SyncPlan, folder_key: str, checked: bool) -> SyncPlan:
    for it in plan.items:
        if it.folder_key == folder_key:
            it.checked = checked
    return recalculate_sync_plan(plan)


def scan_sync_plan(
    jpg_root: Path,
    exiftool_path: Path,
    recent_days: int | None = None,
    subfolder: str | None = None,
    sidecar_only: bool = False,
    rating_source: str = "auto",
    explicit_catalog: Path | None = None,
    no_catalog: bool = False,
    pair_sibling_dirs: bool = False,
    pixcake_db_root: str | None = None,
    pixpretty_db_root: str | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_flag: Callable[[], bool] | None = None,
) -> SyncPlan:
    """Scan JPG/HEIF files under jpg_root read-only and build a mutable SyncPlan."""
    root = Path(jpg_root).resolve()
    scan_root = root
    scope_desc = "all folders"

    if subfolder:
        cand = Path(subfolder) if Path(subfolder).is_absolute() else (root / subfolder)
        if not cand.is_dir():
            raise FileNotFoundError(f"Subfolder not found: {cand}")
        scan_root = cand.resolve()
        try:
            sub_lbl = str(scan_root.relative_to(root))
        except ValueError:
            sub_lbl = str(scan_root)
        scope_desc = f"subfolder {sub_lbl}"

    cutoff: date | None = None
    if recent_days is not None and recent_days >= 1:
        cutoff = date.today() - timedelta(days=recent_days - 1)
        rec_desc = f"recent {recent_days}d (>= {cutoff.isoformat()})"
        scope_desc = f"{scope_desc}, {rec_desc}" if subfolder else rec_desc

    all_jpgs: list[Path] = []
    comp_target_exts = set(platform_paths.COMPANION_IMAGE_EXTENSIONS)
    for cur_dir_str, dir_names, file_names in os.walk(scan_root):
        dir_names[:] = [d for d in dir_names if d != STAGING_DIR_NAME]
        if cancel_flag and cancel_flag():
            break
        cur_dir = Path(cur_dir_str)
        for fn in sorted(file_names):
            p = cur_dir / fn
            if p.suffix.lower() not in comp_target_exts:
                continue
            if cutoff is not None:
                dt = try_parse_date_prefix(cur_dir.name)
                if dt is None:
                    try:
                        rel_parts = cur_dir.resolve().relative_to(root).parts
                        if rel_parts:
                            dt = try_parse_date_prefix(rel_parts[0])
                    except Exception:
                        pass
                if dt is not None:
                    if dt < cutoff:
                        continue
                else:
                    try:
                        if datetime.fromtimestamp(p.stat().st_mtime).date() < cutoff:
                            continue
                    except (OSError, OverflowError, ValueError):
                        continue
            all_jpgs.append(p)

    db_ratings: dict[tuple[str, str], int] = {}
    db_labels: list[str] = []
    lock_warnings: list[str] = []
    ext_filter = {"jpg", "jpeg", "hif", "heic"} | {e.lstrip(".") for e in platform_paths.DEFAULT_RAW_EXTENSIONS}

    if not no_catalog and rating_source != "files" and all_jpgs:
        db_res = ratings_db.read_all_software_ratings(
            photo_root=scan_root if not scan_root.is_relative_to(root) else root,
            explicit_catalog=explicit_catalog,
            pixcake_db_root=pixcake_db_root,
            pixpretty_db_root=pixpretty_db_root,
            extension_filter=ext_filter,
        )
        db_ratings = db_res.ratings
        db_labels = db_res.labels
        lock_warnings = db_res.lock_warnings

    # Fill missing ratings from companion RAW / .hif / .xmp files
    if rating_source != "db" and all_jpgs and not (cancel_flag and cancel_flag()):
        comp_exts = set(platform_paths.DEFAULT_RAW_EXTENSIONS) | {".hif", ".heic"}
        dir_files_cache: dict[Path, dict[str, Path]] = {}
        comp_scan: list[Path] = []
        seen_comp: set[Path] = set()

        sib_dirs_cache: dict[Path, list[Path]] = {}

        def _get_sib_raw_dirs(pdir: Path) -> list[Path]:
            if not pair_sibling_dirs:
                return []
            cached = sib_dirs_cache.get(pdir)
            if cached is None:
                cached = platform_paths.find_sibling_dirs(pdir, "raw")
                sib_dirs_cache[pdir] = cached
            return cached

        for jpg in all_jpgs:
            key = _norm_key(jpg.parent, jpg.stem.lower())
            base_l = jpg.stem.lower()
            if db_ratings.get(key, 0) >= 1:
                continue
            sib_raw_dirs = _get_sib_raw_dirs(jpg.parent)
            if sib_raw_dirs:
                sib_best = max((db_ratings.get(_norm_key(sd, base_l), 0) for sd in sib_raw_dirs), default=0)
                if sib_best >= 1:
                    db_ratings[key] = exif_bridge.merge_rating(db_ratings.get(key), sib_best)
                    continue

            scan_dirs = [jpg.parent, *sib_raw_dirs]
            for sdir in scan_dirs:
                if sdir not in dir_files_cache:
                    try:
                        dir_files_cache[sdir] = {
                            p.name.lower(): p for p in sdir.iterdir() if p.is_file()
                        }
                    except OSError:
                        dir_files_cache[sdir] = {}
                dmap = dir_files_cache[sdir]

                for ce in comp_exts:
                    ck = base_l + ce
                    if ck in dmap:
                        cp = dmap[ck]
                        if cp not in seen_comp:
                            seen_comp.add(cp)
                            comp_scan.append(cp)
                        rx = ck + ".xmp"
                        if rx in dmap and dmap[rx] not in seen_comp:
                            seen_comp.add(dmap[rx])
                            comp_scan.append(dmap[rx])

                bx = base_l + ".xmp"
                if bx in dmap:
                    xp = dmap[bx]
                    allow_xmp = True
                    if sidecar_only and sdir == jpg.parent:
                        if exif_bridge.sidecar_belongs_to_companion(xp, jpg, dmap) is True:
                            allow_xmp = False
                    if allow_xmp and xp not in seen_comp:
                        seen_comp.add(xp)
                        comp_scan.append(xp)

        if comp_scan:
            comp_map = exif_bridge.get_file_rating_map(
                comp_scan, exiftool_path=exiftool_path, progress_cb=progress_cb, cancel_flag=cancel_flag
            )
            sib_parent_targets: dict[Path, set[Path]] = {}
            if pair_sibling_dirs:
                for jpg in all_jpgs:
                    for sd in _get_sib_raw_dirs(jpg.parent):
                        sib_parent_targets.setdefault(sd, set()).add(jpg.parent)
            for fp, r in comp_map.items():
                if r < 1:
                    continue
                stem = fp.stem
                if fp.suffix.lower() == ".xmp":
                    stem_ext = os.path.splitext(stem)[1].lower()
                    if stem_ext in comp_exts:
                        stem = os.path.splitext(stem)[0]
                b_low = stem.lower()
                ckey = _norm_key(fp.parent, b_low)
                db_ratings[ckey] = exif_bridge.merge_rating(db_ratings.get(ckey), r)
                for target_img_dir in sib_parent_targets.get(fp.parent, ()):
                    tkey = _norm_key(target_img_dir, b_low)
                    db_ratings[tkey] = exif_bridge.merge_rating(db_ratings.get(tkey), r)

    # Match JPGs against resolved ratings and collect inspection targets
    dir_files_cache2: dict[Path, dict[str, Path]] = {}
    folder_stats: dict[str, SyncFolderStat] = {}
    no_rating = 0
    safety_conflict = 0
    safety_unreadable = 0
    skipped_same = 0

    candidates: list[tuple[Path, str, str, Path, bool, bool, int]] = []
    inspect_targets: list[Path] = []

    for jpg in all_jpgs:
        key = _norm_key(jpg.parent, jpg.stem.lower())
        if key not in db_ratings:
            no_rating += 1
            continue
        target_rating = db_ratings[key]
        if target_rating < 1:
            no_rating += 1
            continue

        fkey = _folder_rel_key(jpg.parent, root)
        if fkey not in folder_stats:
            folder_stats[fkey] = SyncFolderStat(folder_key=fkey)

        if jpg.parent not in dir_files_cache2:
            try:
                dir_files_cache2[jpg.parent] = {
                    p.name.lower(): p for p in jpg.parent.iterdir() if p.is_file()
                }
            except OSError:
                dir_files_cache2[jpg.parent] = {}
        dmap = dir_files_cache2[jpg.parent]

        rel_base = root if jpg.resolve().is_relative_to(root) else scan_root
        rel_str = str(jpg.resolve().relative_to(rel_base))
        if sidecar_only:
            xmp_path = dmap.get(jpg.stem.lower() + ".xmp") or jpg.with_suffix(".xmp")
            exists_xmp = xmp_path.is_file()
            if exists_xmp:
                belongs = exif_bridge.sidecar_belongs_to_companion(xmp_path, jpg, dmap)
                if belongs is None:
                    safety_unreadable += 1
                    folder_stats[fkey].unreadable_skip_count += 1
                    continue
                if belongs is False:
                    safety_conflict += 1
                    folder_stats[fkey].conflict_skip_count += 1
                    continue
                inspect_targets.append(xmp_path)
            candidates.append((jpg, fkey, rel_str, xmp_path, True, exists_xmp, target_rating))
        else:
            inspect_targets.append(jpg)
            candidates.append((jpg, fkey, rel_str, jpg, False, False, target_rating))

    existing_map: dict[Path, int] = {}
    if inspect_targets and not (cancel_flag and cancel_flag()):
        existing_map = exif_bridge.get_file_rating_map(
            inspect_targets, exiftool_path=exiftool_path, progress_cb=progress_cb, cancel_flag=cancel_flag
        )

    items: list[SyncItem] = []
    for jpg, fkey, rel_str, target_p, is_sc, is_ex_sc, target_rt in candidates:
        if is_sc and not is_ex_sc:
            cur_rt = 0
        else:
            cur_rt = existing_map.get(target_p, -1)

        if cur_rt < 0:
            safety_unreadable += 1
            folder_stats[fkey].unreadable_skip_count += 1
            continue
        if cur_rt == target_rt:
            skipped_same += 1
            folder_stats[fkey].skip_same_count += 1
            continue

        try:
            sz = jpg.stat().st_size
        except OSError:
            sz = 0
        items.append(
            SyncItem(
                jpg_path=jpg,
                relative_path=rel_str.replace("\\", "/"),
                folder_key=fkey,
                target_path=target_p,
                is_sidecar=is_sc,
                is_existing_sidecar=is_ex_sc,
                target_rating=target_rt,
                existing_rating=cur_rt,
                action="new" if cur_rt == 0 else "update",
                size_bytes=sz,
                checked=True,
            )
        )

    plan = SyncPlan(
        jpg_root=root,
        scope_desc=scope_desc,
        sidecar_only=sidecar_only,
        rating_source=rating_source,
        db_labels=db_labels,
        lock_warnings=lock_warnings,
        has_active_lr_lock=(len(lock_warnings) > 0 and not no_catalog),
        no_catalog=no_catalog,
        total_jpgs=len(all_jpgs),
        items=items,
        folder_stats=folder_stats,
        skipped_same_count=skipped_same,
        safety_conflict_count=safety_conflict,
        safety_unreadable_count=safety_unreadable,
        no_rating_count=no_rating,
    )
    return recalculate_sync_plan(plan)


def execute_sync_plan(
    plan: SyncPlan,
    project_root: Path,
    exiftool_path: Path | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_flag: Callable[[], bool] | None = None,
) -> tuple[int, int, Path | None, Path | None]:
    """Execute checked JPG writes (with centralized backups) or .xmp sidecar writes."""
    if plan.has_active_lr_lock and not plan.no_catalog:
        raise RuntimeError("Active Lightroom lock (.lrcat.lock); close Lightroom or enable NoCatalog first.")

    et = exiftool_path or exif_bridge.resolve_exiftool_path(project_root)
    if et is None:
        raise RuntimeError("ExifTool not found")

    checked = [it for it in plan.items if it.checked]
    if not checked:
        return 0, 0, None, None

    log_lines = [
        f"JPG Root: {plan.jpg_root}",
        f"Scope: {plan.scope_desc}",
        f"Mode: {'sidecar' if plan.sidecar_only else 'jpg'}",
    ]

    if plan.sidecar_only:
        written = 0
        failed = 0
        total = len(checked)
        for idx, it in enumerate(checked, 1):
            if cancel_flag and cancel_flag():
                break
            try:
                exif_bridge.write_xmp_sidecar(
                    it.target_path, it.target_rating, it.jpg_path.name, it.is_existing_sidecar, et
                )
                written += 1
                log_lines.append(f"[OK] {it.target_path} -> {it.target_rating}*")
            except Exception as exc:
                failed += 1
                log_lines.append(f"[FAIL] {it.target_path} :: {exc}")
            if progress_cb:
                progress_cb(idx, total)
        log_path = logger.create_operation_log(project_root, "jpg_restore", log_lines)
        return written, failed, None, log_path

    # Direct JPG write with centralized backup before mutation
    backup_dir = logger.unique_timestamp_dir(Path(project_root) / "backups", "jpg_restore_")
    manifest = {
        "JpgRoot": str(plan.jpg_root),
        "CreatedAt": datetime.now().isoformat(),
        "Count": len(checked),
    }
    (backup_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    by_rating: dict[int, list[Path]] = {}
    failed_count = 0
    for it in checked:
        if cancel_flag and cancel_flag():
            log_lines.append("CANCELLED BY USER DURING BACKUP")
            break
        dest = backup_dir / Path(it.relative_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(it.jpg_path, dest)
            if dest.stat().st_size != it.jpg_path.stat().st_size:
                raise OSError("Backup size mismatch")
            by_rating.setdefault(it.target_rating, []).append(it.jpg_path)
        except Exception as exc:
            failed_count += 1
            log_lines.append(f"[BACKUP FAIL] {it.jpg_path} :: {exc}")

    written_holder = [0]

    def _on_wr_prog(done: int, tot: int) -> None:
        written_holder[0] = done
        if progress_cb:
            progress_cb(done, tot)

    fails: list[tuple[Path, str]] = []
    if not (cancel_flag and cancel_flag()) and by_rating:
        fails = exif_bridge.write_ratings_to_jpgs(
            by_rating, exiftool_path=et, progress_cb=_on_wr_prog, cancel_flag=cancel_flag
        )
    failed_paths = {p for p, _ in fails}
    for p, msg in fails:
        failed_count += 1
        log_lines.append(f"[WRITE FAIL] {p} :: {msg}")

    attempted = written_holder[0] if (cancel_flag and cancel_flag()) else sum(len(v) for v in by_rating.values())
    written_count = max(0, attempted - len(failed_paths))
    log_lines.append(f"Summary: written={written_count}, failed={failed_count}, backup={backup_dir}")
    log_path = logger.create_operation_log(project_root, "jpg_restore", log_lines)
    return written_count, failed_count, backup_dir, log_path
