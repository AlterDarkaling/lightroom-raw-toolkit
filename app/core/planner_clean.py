from __future__ import annotations

import json
import os
import re
import shutil
import unicodedata
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

from app.core import exif_bridge, logger, platform_paths, ratings_db, trash
from app.core.models import CleanupGroup, CleanupItem, CleanupPlan

STAGING_DIR_NAME = "_ToDelete_Staging"


def _has_sibling_raw(raw_path: Path, folder_files_lower: dict[str, Path]) -> bool:
    base_lower = raw_path.stem.lower()
    raw_ext = raw_path.suffix.lower()
    for ext in platform_paths.DEFAULT_RAW_EXTENSIONS:
        if ext != raw_ext and (base_lower + ext) in folder_files_lower:
            return True
    return False


def try_parse_date_prefix(name: str) -> date | None:
    """Parse leading yyyy-MM-dd prefix cleanly; returns None on invalid calendar dates."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:$|[^0-9].*)", name)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _norm_folder_key(folder: Path, base_lower: str) -> tuple[str, str]:
    try:
        resolved = str(folder.resolve())
    except OSError:
        resolved = str(folder)
    return (
        unicodedata.normalize("NFC", os.path.normpath(resolved).rstrip("\\/").lower()),
        unicodedata.normalize("NFC", base_lower),
    )


def _find_raw_sidecars(
    raw_path: Path, folder_files_lower: dict[str, Path]
) -> tuple[tuple[Path, ...], tuple[Path, ...], bool]:
    base_lower = raw_path.stem.lower()
    name_lower = raw_path.name.lower()
    cand_keys = [base_lower + ".xmp", name_lower + ".xmp"]

    delete_list: list[Path] = []
    read_list: list[Path] = []
    has_err = False
    for ck in cand_keys:
        if ck in folder_files_lower:
            xp = folder_files_lower[ck]
            read_list.append(xp)
            belongs = exif_bridge.sidecar_belongs_to_raw(xp, raw_path, folder_files_lower)
            if belongs is None:
                has_err = True
            elif belongs:
                delete_list.append(xp)
    return tuple(delete_list), tuple(read_list), has_err


def recalculate_cleanup_plan(plan: CleanupPlan) -> CleanupPlan:
    """Recalculate checked target counts, sizes, formats, and folder warnings live."""
    total_count = 0
    total_bytes = 0
    total_sidecars = 0
    total_acr = 0
    total_raw_only = 0
    total_orphan = 0
    fmt_counts: dict[str, int] = {}
    no_xmp_groups = 0

    total_rated_delta = 0
    for grp in plan.groups:
        base_kept = getattr(grp, "_base_kept_rated", None)
        if base_kept is None:
            base_kept = grp.kept_rated - sum(1 for it in grp.items if it.star_rating >= 1)
            setattr(grp, "_base_kept_rated", base_kept)
        grp_rated_now = sum(1 for it in grp.items if it.star_rating >= 1)
        grp.kept_rated = base_kept + grp_rated_now
        total_rated_delta += grp_rated_now

        grp_cnt = 0
        grp_bytes = 0
        grp_ro = 0
        grp_orphan = 0
        unrated_items = 0
        unrated_checked = 0
        for it in grp.items:
            if it.star_rating >= 1:
                it.checked = False
                continue
            unrated_items += 1
            if not it.checked:
                continue
            unrated_checked += 1
            grp_cnt += 1
            grp_bytes += it.size_bytes
            if it.is_raw_only:
                grp_ro += 1
            if it.is_orphan_raw:
                grp_orphan += 1
            total_count += 1
            total_bytes += it.size_bytes
            total_sidecars += len(it.delete_sidecars)
            if it.acr_path is not None:
                total_acr += 1
            if it.is_raw_only:
                total_raw_only += 1
            if it.is_orphan_raw:
                total_orphan += 1
            fmt_counts[it.extension] = fmt_counts.get(it.extension, 0) + 1

        grp.checked_target_count = grp_cnt
        grp.checked_target_bytes = grp_bytes
        grp.checked_raw_only_count = grp_ro
        grp.checked_orphan_count = grp_orphan
        grp.checked = unrated_items > 0 and unrated_checked == unrated_items
        grp.has_no_xmp_zero_rated = (grp.xmp_count == 0 and grp.kept_rated == 0 and grp_cnt > 0)
        if grp.has_no_xmp_zero_rated:
            no_xmp_groups += 1

    base_plan_kept = getattr(plan, "_base_kept_rated", None)
    if base_plan_kept is None:
        base_plan_kept = plan.kept_rated - sum(1 for it in plan.items if it.star_rating >= 1)
        setattr(plan, "_base_kept_rated", base_plan_kept)
    plan.kept_rated = base_plan_kept + total_rated_delta
    plan.checked_target_count = total_count
    plan.checked_target_bytes = total_bytes
    plan.checked_sidecar_count = total_sidecars
    plan.checked_acr_count = total_acr
    plan.checked_raw_only_count = total_raw_only
    plan.checked_orphan_count = total_orphan
    plan.checked_format_counts = dict(sorted(fmt_counts.items()))
    plan.no_xmp_zero_group_count = no_xmp_groups
    return plan


def _same_path(a: Path, b: Path) -> bool:
    if a == b:
        return True
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except OSError:
        return False


def _same_group_key(a: str, b: str) -> bool:
    if a == b:
        return True
    if not a or not b or a.startswith("__") or b.startswith("__"):
        return False
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except OSError:
        return False


def set_group_checked(plan: CleanupPlan, group_key: str, checked: bool) -> CleanupPlan:
    for grp in plan.groups:
        if _same_group_key(grp.group_key, group_key):
            for it in grp.items:
                if checked and it.star_rating >= 1:
                    it.checked = False
                else:
                    it.checked = checked
            break
    return recalculate_cleanup_plan(plan)


def set_item_checked(plan: CleanupPlan, raw_path: Path, checked: bool) -> CleanupPlan:
    for it in plan.items:
        if _same_path(it.raw_path, raw_path):
            it.checked = False if (checked and it.star_rating >= 1) else checked
            break
    return recalculate_cleanup_plan(plan)


def apply_item_star_rating(plan: CleanupPlan, raw_path: Path, rating: int) -> CleanupPlan:
    """Update live item star rating after user grades it and protect >=1-star items from cleanup."""
    if getattr(plan, "_base_kept_rated", None) is None:
        setattr(plan, "_base_kept_rated", plan.kept_rated - sum(1 for it in plan.items if it.star_rating >= 1))
    for grp in plan.groups:
        if getattr(grp, "_base_kept_rated", None) is None:
            setattr(grp, "_base_kept_rated", grp.kept_rated - sum(1 for it in grp.items if it.star_rating >= 1))
    r = max(0, min(5, int(rating)))
    for it in plan.items:
        if _same_path(it.raw_path, raw_path):
            it.star_rating = r
            if r >= 1:
                it.checked = False
            break
    return recalculate_cleanup_plan(plan)


def scan_cleanup_plan(
    root_path: Path,
    exiftool_path: Path,
    before_date: date | None = None,
    keep_recent_days: int | None = None,
    use_file_date: bool = False,
    delete_raw_only: bool = False,
    include_orphan_raw: bool = False,
    protect_color_labels: bool = False,
    protect_edited_xmp: bool = False,
    pair_sibling_dirs: bool = False,
    cleanup_mode: str = "trash",
    raw_extensions: list[str] | None = None,
    explicit_catalog: Path | None = None,
    no_catalog: bool = False,
    pixcake_db_root: str | None = None,
    pixpretty_db_root: str | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_flag: Callable[[], bool] | None = None,
) -> CleanupPlan:
    """Scan root_path read-only and build a mutable, previewable CleanupPlan."""
    root = Path(root_path).resolve()
    raw_exts = (
        platform_paths.normalize_extension_list(raw_extensions)
        if raw_extensions
        else list(platform_paths.DEFAULT_RAW_EXTENSIONS)
    )
    raw_ext_set = set(raw_exts)

    if before_date is not None:
        cutoff = before_date
        rule_desc = f"< {cutoff.isoformat()}"
    elif keep_recent_days is not None and keep_recent_days >= 1:
        cutoff = date.today() - timedelta(days=keep_recent_days - 1)
        rule_desc = f"keep {keep_recent_days}d (>= {cutoff.isoformat()})"
    else:
        raise ValueError("Either before_date or keep_recent_days >= 1 must be provided")

    db_ratings: dict[tuple[str, str], int] = {}
    db_labels: list[str] = []
    lock_warnings: list[str] = []
    if not no_catalog:
        db_res = ratings_db.read_all_software_ratings(
            photo_root=root,
            explicit_catalog=explicit_catalog,
            pixcake_db_root=pixcake_db_root,
            pixpretty_db_root=pixpretty_db_root,
            protect_color_labels=protect_color_labels,
        )
        db_ratings = db_res.ratings
        db_labels = db_res.labels
        lock_warnings = db_res.lock_warnings

    groups_by_key: dict[str, CleanupGroup] = {}
    raw_candidates: list[tuple[str, Path, Path, str, tuple[Path, ...], tuple[Path, ...], bool, tuple[Path, ...], Path | None, bool, tuple[Path, ...]]] = []
    comp_ext_set = set(platform_paths.COMPANION_IMAGE_EXTENSIONS)
    sibling_cache: dict[Path, tuple[list[Path], dict[str, Path], bool]] = {}

    def _get_sibling_info(cur_dir: Path) -> tuple[list[Path], dict[str, Path], bool]:
        if not pair_sibling_dirs:
            return [], {}, False
        cached = sibling_cache.get(cur_dir)
        if cached is not None:
            return cached
        sib_dirs = platform_paths.find_sibling_dirs(cur_dir, "img")
        sib_map: dict[str, Path] = {}
        sib_has_comp = False
        for sd in sib_dirs:
            try:
                for p in sd.iterdir():
                    if not p.is_file():
                        continue
                    suf_l = p.suffix.lower()
                    if suf_l in comp_ext_set:
                        sib_has_comp = True
                        sib_map.setdefault(p.name.lower(), p)
                    elif suf_l == ".xmp":
                        sib_map.setdefault(p.name.lower(), p)
            except OSError:
                continue
        res = (sib_dirs, sib_map, sib_has_comp)
        sibling_cache[cur_dir] = res
        return res

    def _find_companions(cur_dir: Path, lower_map: dict[str, Path], base_lower: str) -> tuple[tuple[Path, ...], bool, tuple[Path, ...]]:
        sib_dirs, sib_map, sib_has_comp = _get_sibling_info(cur_dir)
        comps: list[Path] = []
        seen_c: set[Path] = set()
        for ce in platform_paths.COMPANION_IMAGE_EXTENSIONS:
            ck = base_lower + ce
            for mp in (lower_map, sib_map):
                cp = mp.get(ck)
                if cp is not None and cp not in seen_c:
                    seen_c.add(cp)
                    comps.append(cp)
        return tuple(comps), sib_has_comp, tuple(sib_dirs)

    def _collect_dir_files(dir_path: Path) -> list[Path]:
        try:
            return [p for p in dir_path.iterdir() if p.is_file()]
        except OSError:
            return []

    if use_file_date:
        flat_key = "__FLAT__"
        groups_by_key[flat_key] = CleanupGroup(
            group_key=flat_key,
            group_name="(All folders / file-date)",
            folder_path=root,
            total_raw=0,
            xmp_count=0,
            kept_rated=0,
            kept_unknown=0,
            kept_raw_only=0,
        )
        for cur_dir_str, dir_names, file_names in os.walk(root):
            dir_names[:] = [d for d in dir_names if d != STAGING_DIR_NAME]
            if cancel_flag and cancel_flag():
                break
            cur_dir = Path(cur_dir_str)
            files = [cur_dir / fn for fn in file_names]
            lower_map = {f.name.lower(): f for f in files}
            dir_has_comp = any(f.suffix.lower() in comp_ext_set for f in files)
            xmp_cnt = sum(1 for f in files if f.suffix.lower() == ".xmp")
            raws: list[Path] = []
            for f in files:
                if f.suffix.lower() in raw_ext_set:
                    try:
                        if datetime.fromtimestamp(f.stat().st_mtime).date() < cutoff:
                            raws.append(f)
                    except (OSError, OverflowError, ValueError):
                        pass
            if not raws:
                continue
            grp = groups_by_key[flat_key]
            grp.total_raw += len(raws)
            grp.xmp_count += xmp_cnt
            for rf in sorted(raws):
                base_lower = rf.stem.lower()
                comps, sib_has_comp, sib_dirs = _find_companions(cur_dir, lower_map, base_lower)
                acr_path = None if _has_sibling_raw(rf, lower_map) else lower_map.get(base_lower + ".acr")
                del_sc, read_sc, sc_err = _find_raw_sidecars(rf, lower_map)
                if sib_dirs:
                    _sd_l, sib_map, _shc = _get_sibling_info(cur_dir)
                    extra_read = list(read_sc)
                    for ck in (base_lower + ".xmp", *(c.name.lower() + ".xmp" for c in comps)):
                        xp = sib_map.get(ck)
                        if xp is not None and xp not in extra_read:
                            extra_read.append(xp)
                    read_sc = tuple(extra_read)
                raw_candidates.append(
                    (flat_key, cur_dir, rf, base_lower, del_sc, read_sc, sc_err, comps, acr_path, dir_has_comp or sib_has_comp, sib_dirs)
                )
    else:
        cand_folders = sorted(
            (d for d in root.iterdir() if d.is_dir() and not d.is_symlink() and d.name != STAGING_DIR_NAME),
            key=lambda p: p.name,
        )
        total_f = len(cand_folders)
        for f_idx, folder in enumerate(cand_folders, 1):
            if cancel_flag and cancel_flag():
                break
            if progress_cb and total_f > 0:
                progress_cb(f_idx, total_f)
            fd = try_parse_date_prefix(folder.name)
            if fd is None or fd >= cutoff:
                continue

            gkey = str(folder)
            folder_raw_cnt = 0
            folder_xmp_cnt = 0
            folder_has_comp = False
            folder_cands = []
            for cur_dir_str, dir_names, file_names in os.walk(folder):
                dir_names[:] = [d for d in dir_names if d != STAGING_DIR_NAME]
                cur_dir = Path(cur_dir_str)
                files = [cur_dir / fn for fn in file_names]
                lower_map = {f.name.lower(): f for f in files}
                dir_has_comp = any(f.suffix.lower() in comp_ext_set for f in files)
                if dir_has_comp:
                    folder_has_comp = True
                raws = [f for f in files if f.suffix.lower() in raw_ext_set]
                if not raws:
                    continue
                folder_raw_cnt += len(raws)
                folder_xmp_cnt += sum(1 for f in files if f.suffix.lower() == ".xmp")
                for rf in sorted(raws):
                    base_lower = rf.stem.lower()
                    comps, sib_has_comp, sib_dirs = _find_companions(cur_dir, lower_map, base_lower)
                    if sib_has_comp:
                        folder_has_comp = True
                    acr_path = None if _has_sibling_raw(rf, lower_map) else lower_map.get(base_lower + ".acr")
                    del_sc, read_sc, sc_err = _find_raw_sidecars(rf, lower_map)
                    if sib_dirs:
                        _sd_l, sib_map, _shc = _get_sibling_info(cur_dir)
                        extra_read = list(read_sc)
                        for ck in (base_lower + ".xmp", *(c.name.lower() + ".xmp" for c in comps)):
                            xp = sib_map.get(ck)
                            if xp is not None and xp not in extra_read:
                                extra_read.append(xp)
                        read_sc = tuple(extra_read)
                    folder_cands.append(
                        (gkey, cur_dir, rf, base_lower, del_sc, read_sc, sc_err, comps, acr_path, dir_has_comp or sib_has_comp, sib_dirs)
                    )
            if folder_raw_cnt == 0:
                continue
            groups_by_key[gkey] = CleanupGroup(
                group_key=gkey,
                group_name=folder.name,
                folder_path=folder,
                total_raw=folder_raw_cnt,
                xmp_count=folder_xmp_cnt,
                kept_rated=0,
                kept_unknown=0,
                kept_raw_only=0,
                is_pure_raw_folder=not folder_has_comp,
            )
            raw_candidates.extend(folder_cands)

    # Filter DB-protected and RAW-only before invoking ExifTool
    need_exif_cands = []
    files_to_scan: list[Path] = []
    owners: list[Path] = []

    kept_rated = 0
    kept_unknown = 0
    kept_raw_only = 0
    kept_orphan_raw = 0
    kept_by_db_hit = 0
    raw_ratings: dict[Path, int] = {}

    for cand in raw_candidates:
        gkey, cur_dir, rf, base_lower, del_sc, read_sc, sc_err, comps, acr_path, dir_has_comp, sib_dirs = cand
        grp = groups_by_key[gkey]
        db_rt = db_ratings.get(_norm_folder_key(cur_dir, base_lower), 0)
        if db_rt < 1 and sib_dirs:
            for sd in sib_dirs:
                db_rt = max(db_rt, db_ratings.get(_norm_folder_key(sd, base_lower), 0))
        if db_rt >= 1:
            kept_rated += 1
            kept_by_db_hit += 1
            grp.kept_rated += 1
            continue
        is_raw_only = len(comps) == 0
        is_orphan = is_raw_only and dir_has_comp
        if is_raw_only and not delete_raw_only and not (include_orphan_raw and is_orphan):
            kept_raw_only += 1
            grp.kept_raw_only += 1
            if is_orphan:
                kept_orphan_raw += 1
            continue
        need_exif_cands.append(cand)
        if sc_err:
            raw_ratings[rf] = -1
        files_to_scan.append(rf)
        owners.append(rf)
        for sc in read_sc:
            files_to_scan.append(sc)
            owners.append(rf)
        for comp in comps:
            files_to_scan.append(comp)
            owners.append(rf)

    if files_to_scan and not (cancel_flag and cancel_flag()):
        et_map = exif_bridge.get_file_rating_map(
            files_to_scan,
            exiftool_path=exiftool_path,
            progress_cb=progress_cb,
            cancel_flag=cancel_flag,
            protect_color_labels=protect_color_labels,
            protect_edited_xmp=protect_edited_xmp,
        )
        for fp, owner_raw in zip(files_to_scan, owners):
            r = et_map.get(fp, -1)
            raw_ratings[owner_raw] = exif_bridge.merge_rating(raw_ratings.get(owner_raw), r)

    all_items: list[CleanupItem] = []
    for gkey, cur_dir, rf, base_lower, del_sc, _, _, comps, acr_path, dir_has_comp, _sib in need_exif_cands:
        grp = groups_by_key[gkey]
        rt = raw_ratings.get(rf, -1)
        if rt >= 1:
            kept_rated += 1
            grp.kept_rated += 1
            continue
        if rt < 0:
            kept_unknown += 1
            grp.kept_unknown += 1
            continue
        try:
            sz = rf.stat().st_size
        except OSError:
            kept_unknown += 1
            grp.kept_unknown += 1
            continue
        is_raw_only = len(comps) == 0
        is_orphan = is_raw_only and dir_has_comp
        item = CleanupItem(
            raw_path=rf,
            group_key=gkey,
            folder_path=cur_dir,
            base_lower=base_lower,
            size_bytes=sz,
            extension=rf.suffix.lower(),
            delete_sidecars=del_sc,
            companion_images=comps,
            is_raw_only=is_raw_only,
            acr_path=acr_path,
            checked=True,
            is_orphan_raw=is_orphan,
        )
        grp.items.append(item)
        all_items.append(item)

    plan = CleanupPlan(
        root_path=root,
        rule_desc=rule_desc,
        use_file_date=use_file_date,
        delete_raw_only=delete_raw_only,
        db_labels=db_labels,
        lock_warnings=lock_warnings,
        has_active_lr_lock=(len(lock_warnings) > 0 and not no_catalog),
        no_catalog=no_catalog,
        groups=list(groups_by_key.values()),
        items=all_items,
        kept_rated=kept_rated,
        kept_unknown=kept_unknown,
        kept_raw_only=kept_raw_only,
        kept_by_db_hit=kept_by_db_hit,
        include_orphan_raw=include_orphan_raw,
        kept_orphan_raw=kept_orphan_raw,
        cleanup_mode=cleanup_mode,
    )
    return recalculate_cleanup_plan(plan)


def _unique_staging_dest(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    idx = 1
    while True:
        cand = dest.with_name(f"{stem}_{idx}{suffix}")
        if not cand.exists():
            return cand
        idx += 1


def _write_staging_manifest_atomic(staging_batch_dir: Path, root_path: Path, entries: list[dict[str, str]]) -> None:
    manifest_path = staging_batch_dir / "staging_manifest.json"
    tmp_path = staging_batch_dir / ".staging_manifest.json.tmp"
    payload = json.dumps(
        {
            "RootPath": str(root_path),
            "CreatedAt": datetime.now().isoformat(),
            "Files": entries,
        },
        ensure_ascii=False,
        indent=2,
    )
    tmp_path.write_text(payload, encoding="utf-8")
    os.replace(tmp_path, manifest_path)


def execute_cleanup_plan(
    plan: CleanupPlan,
    project_root: Path,
    trash_fn: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_flag: Callable[[], bool] | None = None,
    cleanup_mode: str | None = None,
) -> tuple[int, list[tuple[Path, str]], Path | None]:
    """Send all checked RAW items safely to OS Recycle Bin or _ToDelete_Staging quarantine."""
    if plan.has_active_lr_lock and not plan.no_catalog:
        raise RuntimeError("Active Lightroom lock (.lrcat.lock); close Lightroom or enable NoCatalog first.")

    checked_items = [it for it in plan.items if it.checked and it.star_rating < 1]
    if not checked_items:
        return 0, [], None

    mode = cleanup_mode or plan.cleanup_mode or "trash"
    ok_raws = 0
    all_fails: list[tuple[Path, str]] = []
    handled_sidecars: set[Path] = set()
    log_lines = [
        f"Cleanup Root: {plan.root_path}",
        f"Rule: {plan.rule_desc}",
        f"Mode: {mode}",
        f"Checked RAW count: {len(checked_items)}",
    ]

    staging_batch_dir: Path | None = None
    manifest_entries: list[dict[str, str]] = []
    root_res = plan.root_path.resolve()
    if mode == "staging":
        staging_batch_dir = logger.unique_timestamp_dir(plan.root_path / STAGING_DIR_NAME)
        _write_staging_manifest_atomic(staging_batch_dir, plan.root_path, manifest_entries)

    total = len(checked_items)
    for idx, it in enumerate(checked_items, 1):
        if cancel_flag and cancel_flag():
            log_lines.append("CANCELLED BY USER")
            break
        extras: list[Path] = []
        for sc in it.delete_sidecars:
            if sc not in handled_sidecars:
                extras.append(sc)
        if it.acr_path is not None and it.acr_path not in handled_sidecars:
            extras.append(it.acr_path)

        if mode == "staging" and staging_batch_dir is not None:
            try:
                rel_dir = it.folder_path.resolve().relative_to(root_res)
            except Exception:
                rel_dir = Path(it.folder_path.name)
            dest_dir = staging_batch_dir / rel_dir
            dest_dir.mkdir(parents=True, exist_ok=True)
            batch_res = staging_batch_dir.resolve()
            raw_ok = False
            try:
                dst = _unique_staging_dest(dest_dir / it.raw_path.name)
                shutil.move(str(it.raw_path), str(dst))
                src_rel = str(it.raw_path.resolve().relative_to(root_res)).replace("\\", "/") if it.raw_path.resolve().is_relative_to(root_res) else ""
                dst_rel = str(dst.resolve().relative_to(batch_res)).replace("\\", "/")
                manifest_entries.append({"src": str(it.raw_path), "dst": str(dst), "src_rel": src_rel, "dst_rel": dst_rel})
                raw_ok = True
                log_lines.append(f"[STAGED] {it.raw_path} -> {dst}")
            except Exception as exc:
                all_fails.append((it.raw_path, str(exc)))
                log_lines.append(f"[FAILED] {it.raw_path} :: {exc}")
            if raw_ok:
                ok_raws += 1
                for src in extras:
                    try:
                        dst = _unique_staging_dest(dest_dir / src.name)
                        shutil.move(str(src), str(dst))
                        handled_sidecars.add(src)
                        src_rel = str(src.resolve().relative_to(root_res)).replace("\\", "/") if src.resolve().is_relative_to(root_res) else ""
                        dst_rel = str(dst.resolve().relative_to(batch_res)).replace("\\", "/")
                        manifest_entries.append({"src": str(src), "dst": str(dst), "src_rel": src_rel, "dst_rel": dst_rel})
                        log_lines.append(f"[STAGED] {src} -> {dst}")
                    except Exception as exc:
                        all_fails.append((src, str(exc)))
                        log_lines.append(f"[FAILED] {src} :: {exc}")
                _write_staging_manifest_atomic(staging_batch_dir, plan.root_path, manifest_entries)
        else:
            moved_raw, failed_raw = trash.move_to_trash([it.raw_path], trash_fn=trash_fn)
            if it.raw_path in moved_raw:
                ok_raws += 1
                log_lines.append(f"[TRASHED] {it.raw_path}")
                if extras:
                    moved_ext, failed_ext = trash.move_to_trash(extras, trash_fn=trash_fn)
                    handled_sidecars.update(moved_ext)
                    for fp, msg in failed_ext:
                        all_fails.append((fp, msg))
                        log_lines.append(f"[FAILED] {fp} :: {msg}")
            else:
                for fp, msg in failed_raw:
                    all_fails.append((fp, msg))
                    log_lines.append(f"[FAILED] {fp} :: {msg}")
        if progress_cb:
            progress_cb(idx, total)

    if mode == "staging" and staging_batch_dir is not None:
        _write_staging_manifest_atomic(staging_batch_dir, plan.root_path, manifest_entries)

    log_path = logger.create_operation_log(project_root, "raw_cleanup", log_lines)
    return ok_raws, all_fails, log_path
