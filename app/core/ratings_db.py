from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path

from app.core.exif_bridge import merge_rating
from app.core.models import DbLoadResult, DbSourceStatus
from app.core.platform_paths import get_special_dirs, get_windows_drive_maps


class CatalogReadError(RuntimeError):
    """Raised when a selected or discovered catalog DB fails to open or query safely."""


def _open_sqlite_ro(db_path: Path, timeout: float = 5.0) -> sqlite3.Connection:
    clean = str(db_path).replace("\\", "/")
    clean = clean.replace("%", "%25").replace("?", "%3F").replace("#", "%23")
    if clean.startswith("//"):
        uri = f"file:////{clean.lstrip('/')}?mode=ro"
    else:
        uri = f"file:{clean}?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=timeout)


def _norm_dir_lower(path_str: str) -> str:
    try:
        resolved = os.path.realpath(path_str)
    except OSError:
        resolved = path_str
    norm = os.path.normpath(resolved).rstrip("\\/").lower()
    return unicodedata.normalize("NFC", norm)


def _safe_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _join_root_rel(base_root: str, rel_part: str) -> str:
    b = str(base_root or "").strip()
    r = str(rel_part or "").strip()
    if os.name == "nt" and re.match(r"^[a-zA-Z]:$", b):
        b = b + "\\"
    if not b and r:
        return os.path.normpath(r)
    rel_clean = r.lstrip("\\/")
    return os.path.normpath(os.path.join(b, rel_clean)) if rel_clean else os.path.normpath(b)


def _in_scope(dir_lower: str, scope_lower: str) -> bool:
    if not scope_lower:
        return True
    sep = "\\" if os.name == "nt" else "/"
    return dir_lower == scope_lower or dir_lower.startswith(scope_lower + sep)


def _merge_tuple(
    target: dict[tuple[str, str], int],
    key: tuple[str, str],
    rating: int,
) -> None:
    target[key] = merge_rating(target.get(key), rating)


def resolve_lr_catalog_path(photo_root: Path | None) -> Path | None:
    dirs: list[Path] = []
    if photo_root:
        dirs.append(photo_root.parent / "Lightroom")
    sp = get_special_dirs()
    dirs.append(sp["documents"] / "Lightroom")
    dirs.append(sp["pictures"] / "Lightroom")

    seen: set[str] = set()
    all_cands: list[Path] = []
    for d in dirs:
        if not d.is_dir():
            continue
        for f in _scan_ext_depth(d, (".lrcat",), max_depth=2):
            if re.search(r"(Backup|Previews|Sync|Helper|Temporary)", f.name, re.I):
                continue
            k = str(f).lower()
            if k not in seen:
                seen.add(k)
                all_cands.append(f)
    if all_cands:
        all_cands.sort(key=_safe_mtime, reverse=True)
        return all_cands[0]
    return None


_SKIP_SCAN_TOKENS = (
    "backup",
    "backups",
    "cache",
    "caches",
    "previews",
    "preview",
    "thumbnail",
    ".lrdata",
    ".git",
    "__pycache__",
    "node_modules",
)


def _should_skip_scan_dir(dir_name_lower: str) -> bool:
    return any(tok in dir_name_lower for tok in _SKIP_SCAN_TOKENS)


def _scan_ext_depth(
    root: Path, suffixes: tuple[str, ...], max_depth: int = 2
) -> list[Path]:
    hits: list[Path] = []
    if not root.is_dir():
        return hits

    def _walk(cur: str, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    nl = entry.name.lower()
                    if entry.is_file(follow_symlinks=False):
                        if nl.endswith(suffixes):
                            hits.append(Path(entry.path))
                    elif depth < max_depth and entry.is_dir(follow_symlinks=False):
                        if _should_skip_scan_dir(nl):
                            continue
                        _walk(entry.path, depth + 1)
        except OSError:
            return

    _walk(str(root), 0)
    return hits


def _scan_named_dbs(root: Path, matcher, max_depth: int = 4) -> list[Path]:
    hits: list[Path] = []
    if not root.is_dir():
        return hits

    def _walk(cur: str, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    nl = entry.name.lower()
                    if entry.is_file(follow_symlinks=False):
                        if matcher(nl, entry.path):
                            hits.append(Path(entry.path))
                    elif depth < max_depth and entry.is_dir(follow_symlinks=False):
                        if _should_skip_scan_dir(nl):
                            continue
                        _walk(entry.path, depth + 1)
        except OSError:
            return

    _walk(str(root), 0)
    return hits


def _add_unique_scan_dir(
    targets: list[tuple[Path, int]], seen_dirs: set[str], directory: Path, depth: int
) -> None:
    if not directory.is_dir():
        return
    key = os.path.normpath(str(directory)).lower()
    if key not in seen_dirs:
        seen_dirs.add(key)
        targets.append((directory, depth))


def resolve_capture_one_paths(photo_root: Path | None) -> list[Path]:
    targets: list[tuple[Path, int]] = []
    seen_dirs: set[str] = set()
    if photo_root and photo_root.is_dir():
        _add_unique_scan_dir(targets, seen_dirs, photo_root, 2)
        parent = photo_root.parent
        if parent.is_dir():
            for d in parent.glob("Capture One*"):
                _add_unique_scan_dir(targets, seen_dirs, d, 2)
    sp = get_special_dirs()
    for base in (sp["documents"], sp["pictures"]):
        if base.is_dir():
            for d in base.glob("Capture One*"):
                _add_unique_scan_dir(targets, seen_dirs, d, 2)

    seen: set[str] = set()
    found: list[Path] = []
    for sd, depth in targets:
        for f in _scan_ext_depth(sd, (".cocatalogdb", ".cosessiondb"), max_depth=depth):
            if re.search(r"(Backup|Previews|Cache)", f.name, re.I) or re.search(
                r"(Backup|Previews|Cache)", str(f.parent), re.I
            ):
                continue
            k = str(f).lower()
            if k not in seen:
                seen.add(k)
                found.append(f)
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found[:5]


def resolve_luminar_paths(photo_root: Path | None) -> list[Path]:
    targets: list[tuple[Path, int]] = []
    seen_dirs: set[str] = set()
    if photo_root and photo_root.is_dir():
        _add_unique_scan_dir(targets, seen_dirs, photo_root, 2)
        parent = photo_root.parent
        if parent.is_dir():
            for d in parent.glob("Luminar Neo*"):
                _add_unique_scan_dir(targets, seen_dirs, d, 2)
            _add_unique_scan_dir(targets, seen_dirs, parent, 1)
    sp = get_special_dirs()
    for base in (sp["documents"], sp["pictures"]):
        if base.is_dir():
            for d in base.glob("Luminar Neo*"):
                _add_unique_scan_dir(targets, seen_dirs, d, 2)

    seen: set[str] = set()
    found: list[Path] = []
    for sd, depth in targets:
        for f in _scan_ext_depth(sd, (".luminarneo",), max_depth=depth):
            if re.search(r"(Backup|Cache|Previews)", f.name, re.I) or re.search(
                r"(Backup|Cache|Previews)", str(f.parent), re.I
            ):
                continue
            k = str(f).lower()
            if k not in seen:
                seen.add(k)
                found.append(f)
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found[:5]


def resolve_pixcake_db_paths(pixcake_db_root: str | None = None) -> list[Path]:
    if pixcake_db_root and pixcake_db_root.upper() == "NONE":
        return []
    roots: list[Path] = []
    if pixcake_db_root:
        roots.append(Path(pixcake_db_root))
    else:
        sp = get_special_dirs()
        for sub in ("PixCake-qt_pro/db", "PixCake-qt/db", "PixCake/db"):
            roots.append(sp["app_data"] / sub)
        if sp["local_app_data"] != sp["app_data"]:
            roots.append(sp["local_app_data"] / "PixCake-qt_pro" / "db")

    seen: set[str] = set()
    found: list[Path] = []
    for r in roots:
        for f in _scan_named_dbs(r, lambda nl, _p: nl == "project.db", max_depth=4):
            k = str(f).lower()
            if k not in seen:
                seen.add(k)
                found.append(f)
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found


def resolve_pixpretty_db_paths(pixpretty_db_root: str | None = None) -> list[Path]:
    if pixpretty_db_root and pixpretty_db_root.upper() == "NONE":
        return []
    roots: list[Path] = []
    if pixpretty_db_root:
        roots.append(Path(pixpretty_db_root))
    else:
        sp = get_special_dirs()
        roots.append(sp["local_app_data"] / "YanYu Software" / "PixPretty" / "config")
        if sp["app_data"] != sp["local_app_data"]:
            roots.append(sp["app_data"] / "YanYu Software" / "PixPretty" / "config")

    seen: set[str] = set()
    found: list[Path] = []
    for r in roots:
        for f in _scan_named_dbs(
            r,
            lambda nl, _p: nl.startswith("projects") and nl.endswith(".db") and "-wal" not in nl and "-shm" not in nl,
            max_depth=4,
        ):
            k = str(f).lower()
            if k not in seen:
                seen.add(k)
                found.append(f)
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found


def _read_lightroom_catalog(
    cat_path: Path,
    extension_filter: set[str] | None = None,
    protect_color_labels: bool = False,
) -> dict[tuple[str, str], int]:
    ext_where = ""
    if extension_filter:
        cleaned = ",".join("'" + e.lstrip(".").lower().replace("'", "''") + "'" for e in sorted(extension_filter))
        ext_where = f" AND LOWER(f.extension) IN ({cleaned})"

    ratings: dict[tuple[str, str], int] = {}
    try:
        con = _open_sqlite_ro(cat_path)
        try:
            cols = {row[1].lower() for row in con.execute("PRAGMA table_info('Adobe_images')")}
            has_color_col = "colorlabels" in cols
            color_expr = (
                "OR TRIM(COALESCE(img.colorLabels, '')) <> ''"
                if (protect_color_labels and has_color_col)
                else ""
            )
            color_sel = (
                "MAX(CASE WHEN TRIM(COALESCE(img.colorLabels, '')) <> '' THEN 1 ELSE 0 END)"
                if (protect_color_labels and has_color_col)
                else "0"
            )
            sql = (
                "SELECT rf.absolutePath, fld.pathFromRoot, f.baseName, "
                "MAX(CAST(COALESCE(img.rating, 0) AS INTEGER)), "
                "MAX(CASE WHEN CAST(COALESCE(img.pick, 0) AS INTEGER) = 1 THEN 1 ELSE 0 END), "
                f"{color_sel} "
                "FROM Adobe_images img "
                "JOIN AgLibraryFile f ON img.rootFile = f.id_local "
                "JOIN AgLibraryFolder fld ON f.folder = fld.id_local "
                "JOIN AgLibraryRootFolder rf ON fld.rootFolder = rf.id_local "
                f"WHERE (COALESCE(img.rating, 0) >= 1 OR COALESCE(img.pick, 0) = 1 {color_expr}){ext_where} "
                "GROUP BY rf.absolutePath, fld.pathFromRoot, LOWER(f.baseName)"
            )
            for abs_p, pfr, bn, rt, pk, clr in con.execute(sql):
                folder_dir = _join_root_rel(str(abs_p or ""), str(pfr or ""))
                eff = rt if rt >= 1 else (1 if (pk == 1 or clr == 1) else 0)
                if eff >= 1 and bn:
                    stem = unicodedata.normalize("NFC", str(bn).strip().lower())
                    _merge_tuple(ratings, (_norm_dir_lower(folder_dir), stem), eff)
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise CatalogReadError(f"Lightroom catalog read failed ({cat_path}): {exc}") from exc
    return ratings


def _read_capture_one_catalog(
    cat_path: Path, extension_filter: set[str] | None = None
) -> dict[tuple[str, str], int]:
    ratings: dict[tuple[str, str], int] = {}
    cat_dir = str(cat_path.parent)
    try:
        con = _open_sqlite_ro(cat_path)
        try:
            cols = {row[1].upper() for row in con.execute("PRAGMA table_info('ZPATHLOCATION')")}
            mac_col = "COALESCE(p.ZMACROOT, '')" if "ZMACROOT" in cols else "''"
            win_col = "COALESCE(p.ZWINROOT, '')" if "ZWINROOT" in cols else "''"
            sql = (
                f"SELECT {win_col}, {mac_col}, COALESCE(p.ZRELATIVEPATH, ''), i.ZIMAGEFILENAME, "
                "MAX(CAST(COALESCE(m.ZBASIC_RATING, 0) AS INTEGER)) "
                "FROM ZVARIANTMETADATA m "
                "JOIN ZVARIANTLAYER l ON m.ZLAYER = l.Z_PK "
                "JOIN ZVARIANT v ON l.ZVARIANT = v.Z_PK "
                "JOIN ZIMAGE i ON v.ZIMAGE = i.Z_PK "
                "JOIN ZPATHLOCATION p ON i.ZIMAGELOCATION = p.Z_PK "
                "WHERE COALESCE(m.ZBASIC_RATING, 0) >= 1 AND COALESCE(i.ZISTRASHED, 0) = 0 "
                "GROUP BY p.Z_PK, LOWER(i.ZIMAGEFILENAME)"
            )
            for win_root, mac_root, relp, fn, rt in con.execute(sql):
                if not fn:
                    continue
                ext_bare = os.path.splitext(fn)[1].lstrip(".").lower()
                if extension_filter and ext_bare not in extension_filter:
                    continue
                if os.name == "nt":
                    base_root = win_root.strip() or cat_dir
                else:
                    base_root = mac_root.strip() or win_root.strip() or cat_dir
                if not mac_root.strip() and not win_root.strip() and str(relp or "").strip().startswith("/"):
                    dir_part = os.path.normpath(str(relp).strip())
                else:
                    dir_part = _join_root_rel(base_root, str(relp or ""))
                stem = unicodedata.normalize("NFC", os.path.splitext(fn.strip())[0].lower())
                if rt >= 1 and stem:
                    _merge_tuple(ratings, (_norm_dir_lower(dir_part), stem), int(rt))
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise CatalogReadError(f"Capture One catalog read failed ({cat_path}): {exc}") from exc
    return ratings


def _read_pixcake_dbs(
    db_paths: list[Path], scope_root: Path | None, extension_filter: set[str] | None = None
) -> dict[tuple[str, str], int]:
    ratings: dict[tuple[str, str], int] = {}
    scope_lower = _norm_dir_lower(str(scope_root)) if scope_root else ""
    sql = (
        "SELECT originalImagePath, MAX(CAST(COALESCE(starLevel,0) AS INTEGER)), "
        "MAX(CASE WHEN COALESCE(selectFlag,0)=1 OR COALESCE(isFavourite,0)=1 THEN 1 ELSE 0 END) "
        "FROM thumbnail "
        "WHERE COALESCE(inRecycleBin,0)=0 AND originalImagePath IS NOT NULL AND originalImagePath<>'' "
        "  AND (COALESCE(starLevel,0)>=1 OR COALESCE(selectFlag,0)=1 OR COALESCE(isFavourite,0)=1) "
        "GROUP BY originalImagePath"
    )
    for dbp in db_paths:
        try:
            con = _open_sqlite_ro(dbp, timeout=3.0)
            try:
                for imgp, st, fl in con.execute(sql):
                    p = os.path.normpath(str(imgp).strip())
                    dir_lower = _norm_dir_lower(os.path.dirname(p))
                    if not _in_scope(dir_lower, scope_lower):
                        continue
                    ext_bare = os.path.splitext(p)[1].lstrip(".").lower()
                    if extension_filter and ext_bare not in extension_filter:
                        continue
                    stem = os.path.splitext(os.path.basename(p))[0].lower()
                    eff = int(st) if int(st) >= 1 else (1 if int(fl) == 1 else 0)
                    if eff >= 1 and stem:
                        _merge_tuple(ratings, (dir_lower, stem), eff)
            finally:
                con.close()
        except (sqlite3.Error, OSError) as exc:
            raise CatalogReadError(f"Failed reading PixCake DB {dbp}: {exc}") from exc
    return ratings


def _read_pixpretty_dbs(
    db_paths: list[Path], scope_root: Path | None, extension_filter: set[str] | None = None
) -> dict[tuple[str, str], int]:
    ratings: dict[tuple[str, str], int] = {}
    scope_lower = _norm_dir_lower(str(scope_root)) if scope_root else ""
    guid_to_drive, _ = get_windows_drive_maps()
    sql = (
        "SELECT COALESCE(i.root_path_id,''), COALESCE(i.relative_path,''), COALESCE(i.name,''), "
        "MAX(CAST(COALESCE(i.level,0) AS INTEGER)), "
        "MAX(CASE WHEN CAST(COALESCE(i.flag_mark,0) AS INTEGER)=1 THEN 1 ELSE 0 END) "
        "FROM images i "
        "LEFT JOIN projects p ON i.project_id = p.project_id "
        "WHERE COALESCE(i.is_del,0)=0 AND COALESCE(p.del_states,0)=0 "
        "  AND (COALESCE(i.level,0)>=1 OR COALESCE(i.flag_mark,0)=1) "
        "GROUP BY i.root_path_id, i.relative_path, i.name"
    )
    for dbp in db_paths:
        try:
            con = _open_sqlite_ro(dbp, timeout=3.0)
            try:
                for rid, relp, fn, lv, fl in con.execute(sql):
                    rid_s = str(rid).strip()
                    rkey = rid_s.rstrip("\\/").lower()
                    rel_clean = str(relp).strip().replace("/", os.sep)
                    fullp = ""
                    if rkey in guid_to_drive:
                        fullp = os.path.normpath(os.path.join(guid_to_drive[rkey], rel_clean.lstrip("\\/")))
                    elif re.match(r"^[a-zA-Z]:([\\/]|$)", rid_s):
                        drv = rid_s[:2] + "\\"
                        fullp = os.path.normpath(os.path.join(drv, rel_clean.lstrip("\\/")))
                    elif os.path.isabs(rel_clean):
                        fullp = os.path.normpath(rel_clean)
                    elif rid_s.startswith("/"):
                        fullp = os.path.normpath(os.path.join(rid_s, rel_clean.lstrip("/")))
                    if not fullp:
                        continue
                    fn_s = str(fn).strip()
                    if fn_s and os.path.basename(fullp).lower() != fn_s.lower():
                        fullp = os.path.join(fullp, fn_s)
                    dir_lower = _norm_dir_lower(os.path.dirname(fullp))
                    if not _in_scope(dir_lower, scope_lower):
                        continue
                    ext_bare = os.path.splitext(fullp)[1].lstrip(".").lower()
                    if extension_filter and ext_bare not in extension_filter:
                        continue
                    stem = os.path.splitext(os.path.basename(fullp))[0].lower()
                    eff = int(lv) if int(lv) >= 1 else (1 if int(fl) == 1 else 0)
                    if eff >= 1 and stem:
                        _merge_tuple(ratings, (dir_lower, stem), eff)
            finally:
                con.close()
        except (sqlite3.Error, OSError) as exc:
            raise CatalogReadError(f"Failed reading PixPretty DB {dbp}: {exc}") from exc
    return ratings


def _read_luminar_neo_catalog(
    cat_path: Path, scope_root: Path | None, extension_filter: set[str] | None = None
) -> dict[tuple[str, str], int]:
    ratings: dict[tuple[str, str], int] = {}
    scope_lower = _norm_dir_lower(str(scope_root)) if scope_root else ""
    _, serial_to_drive = get_windows_drive_maps()
    sql = (
        "SELECT COALESCE(v.info_wide_ch,''), COALESCE(v.guid_wide_ch,''), "
        "COALESCE(p.path_wide_ch,''), i.path_wide_ch, "
        "MAX(CAST(COALESCE(u.rating,0) AS INTEGER)), "
        "MAX(CASE WHEN CAST(COALESCE(u.marker,0) AS INTEGER)=1 THEN 1 ELSE 0 END) "
        "FROM image_user_attributes u "
        "JOIN images i ON u._out_id_int_64 = i._id_int_64 "
        "JOIN paths_images pi ON pi._val_id_int_64 = i._id_int_64 "
        "JOIN paths p ON pi._key_id_int_64 = p._id_int_64 "
        "LEFT JOIN volumes v ON p.volume_id_int_64 = v._id_int_64 "
        "WHERE COALESCE(u.marked_to_delete_bool,0)=0 AND COALESCE(u.trash_bool,0)=0 "
        "  AND COALESCE(i.marked_to_delete_bool,0)=0 "
        "  AND (COALESCE(u.rating,0)>=1 OR COALESCE(u.marker,0)=1) "
        "GROUP BY v._id_int_64, p._id_int_64, LOWER(i.path_wide_ch)"
    )
    try:
        con = _open_sqlite_ro(cat_path, timeout=3.0)
        try:
            for vinfo, vguid, ppath, fn, rt, mk in con.execute(sql):
                if not fn:
                    continue
                drv = ""
                s_up = str(vinfo or "").strip()
                if s_up.startswith("{"):
                    try:
                        vsn = str(json.loads(s_up).get("VolumeSerialNumber", "")).strip().upper()
                        if vsn in serial_to_drive:
                            drv = serial_to_drive[vsn]
                    except Exception:
                        pass
                elif re.match(r"^[a-zA-Z]:([\\/]|$)", s_up):
                    drv = s_up[:2] + "\\"
                elif s_up.startswith("/"):
                    drv = s_up

                if not drv and vguid:
                    vg = str(vguid).strip()
                    if re.match(r"^[a-zA-Z]:([\\/]|$)", vg):
                        drv = vg[:2] + "\\"

                pclean = str(ppath or "").strip().replace("/", os.sep)
                if drv:
                    full_dir = os.path.normpath(os.path.join(drv, pclean.lstrip("\\/")))
                elif os.path.isabs(pclean):
                    full_dir = os.path.normpath(pclean)
                else:
                    continue

                dir_lower = _norm_dir_lower(full_dir)
                if not _in_scope(dir_lower, scope_lower):
                    continue
                fn_s = str(fn).strip()
                ext_bare = os.path.splitext(fn_s)[1].lstrip(".").lower()
                if extension_filter and ext_bare not in extension_filter:
                    continue
                stem = os.path.splitext(fn_s)[0].lower()
                eff = int(rt) if int(rt) >= 1 else (1 if int(mk) == 1 else 0)
                if eff >= 1 and stem:
                    _merge_tuple(ratings, (dir_lower, stem), eff)
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise CatalogReadError(f"Luminar Neo catalog read failed ({cat_path}): {exc}") from exc
    return ratings


def discover_software_sources(
    photo_root: Path | None,
    explicit_catalog: Path | None = None,
    pixcake_db_root: str | None = None,
    pixpretty_db_root: str | None = None,
) -> list[DbSourceStatus]:
    """Detect available photo catalogs and software databases without reading tables."""
    sources: list[DbSourceStatus] = []
    is_mac = sys.platform == "darwin"

    if explicit_catalog:
        if explicit_catalog.is_file():
            suf = explicit_catalog.suffix.lower()
            if suf in (".cocatalogdb", ".cosessiondb"):
                sources.append(DbSourceStatus("Capture One", str(explicit_catalog)))
            elif suf == ".luminarneo":
                sources.append(DbSourceStatus("Luminar Neo", str(explicit_catalog), experimental=is_mac))
            else:
                locked = Path(str(explicit_catalog) + ".lock").exists()
                sources.append(DbSourceStatus("Lightroom", str(explicit_catalog), locked=locked))
        return sources

    lr = resolve_lr_catalog_path(photo_root)
    if lr and lr.is_file():
        sources.append(DbSourceStatus("Lightroom", str(lr), locked=Path(str(lr) + ".lock").exists()))

    for c1 in resolve_capture_one_paths(photo_root):
        if c1.is_file():
            sources.append(DbSourceStatus("Capture One", str(c1)))

    px = resolve_pixcake_db_paths(pixcake_db_root)
    if px:
        sources.append(DbSourceStatus("PixCake", f"{len(px)} project DBs", experimental=is_mac))

    pp = resolve_pixpretty_db_paths(pixpretty_db_root)
    if pp:
        sources.append(DbSourceStatus("PixPretty", f"{len(pp)} DB", experimental=is_mac))

    for lum in resolve_luminar_paths(photo_root):
        if lum.is_file():
            sources.append(DbSourceStatus("Luminar Neo", str(lum), experimental=is_mac))

    return sources


def read_all_software_ratings(
    photo_root: Path,
    explicit_catalog: Path | None = None,
    pixcake_db_root: str | None = None,
    pixpretty_db_root: str | None = None,
    extension_filter: set[str] | None = None,
    protect_color_labels: bool = False,
) -> DbLoadResult:
    """Load and merge read-only ratings across discovered/selected software databases."""
    merged: dict[tuple[str, str], int] = {}
    labels: list[str] = []
    lock_warnings: list[str] = []
    sources: list[DbSourceStatus] = []
    is_mac = sys.platform == "darwin"

    ext_set = {e.lstrip(".").lower() for e in extension_filter} if extension_filter else None

    if explicit_catalog:
        if not explicit_catalog.is_file():
            raise CatalogReadError(f"Catalog file not found: {explicit_catalog}")
        suf = explicit_catalog.suffix.lower()
        if suf in (".cocatalogdb", ".cosessiondb"):
            m = _read_capture_one_catalog(explicit_catalog, ext_set)
            for k, v in m.items():
                _merge_tuple(merged, k, v)
            lbl = f"Capture One ({explicit_catalog.name})"
            labels.append(lbl)
            sources.append(DbSourceStatus("Capture One", str(explicit_catalog), count=len(m)))
        elif suf == ".luminarneo":
            m = _read_luminar_neo_catalog(explicit_catalog, photo_root, ext_set)
            for k, v in m.items():
                _merge_tuple(merged, k, v)
            lbl = f"Luminar Neo ({explicit_catalog.name})"
            labels.append(lbl)
            sources.append(DbSourceStatus("Luminar Neo", str(explicit_catalog), count=len(m), experimental=is_mac))
        else:
            locked = Path(str(explicit_catalog) + ".lock").exists()
            if locked:
                lock_warnings.append(str(explicit_catalog))
            m = _read_lightroom_catalog(explicit_catalog, ext_set, protect_color_labels=protect_color_labels)
            for k, v in m.items():
                _merge_tuple(merged, k, v)
            lbl = f"Lightroom ({explicit_catalog.name})"
            labels.append(lbl)
            sources.append(DbSourceStatus("Lightroom", str(explicit_catalog), count=len(m), locked=locked))
        return DbLoadResult(merged, labels, lock_warnings, sources)

    lr = resolve_lr_catalog_path(photo_root)
    if lr and lr.is_file():
        locked = Path(str(lr) + ".lock").exists()
        if locked:
            lock_warnings.append(str(lr))
        m = _read_lightroom_catalog(lr, ext_set, protect_color_labels=protect_color_labels)
        for k, v in m.items():
            _merge_tuple(merged, k, v)
        labels.append(f"Lightroom ({lr.name})")
        sources.append(DbSourceStatus("Lightroom", str(lr), count=len(m), locked=locked))

    for c1 in resolve_capture_one_paths(photo_root):
        if c1.is_file():
            m = _read_capture_one_catalog(c1, ext_set)
            for k, v in m.items():
                _merge_tuple(merged, k, v)
            labels.append(f"Capture One ({c1.name})")
            sources.append(DbSourceStatus("Capture One", str(c1), count=len(m)))

    px_dbs = resolve_pixcake_db_paths(pixcake_db_root)
    if px_dbs:
        m = _read_pixcake_dbs(px_dbs, photo_root, ext_set)
        if m:
            for k, v in m.items():
                _merge_tuple(merged, k, v)
            labels.append(f"PixCake ({len(px_dbs)} project DBs)")
            sources.append(DbSourceStatus("PixCake", f"{len(px_dbs)} DBs", count=len(m), experimental=is_mac))

    pp_dbs = resolve_pixpretty_db_paths(pixpretty_db_root)
    if pp_dbs:
        m = _read_pixpretty_dbs(pp_dbs, photo_root, ext_set)
        if m:
            for k, v in m.items():
                _merge_tuple(merged, k, v)
            labels.append(f"PixPretty ({len(pp_dbs)} DB)")
            sources.append(DbSourceStatus("PixPretty", f"{len(pp_dbs)} DB", count=len(m), experimental=is_mac))

    for lum in resolve_luminar_paths(photo_root):
        if lum.is_file():
            m = _read_luminar_neo_catalog(lum, photo_root, ext_set)
            if m:
                for k, v in m.items():
                    _merge_tuple(merged, k, v)
                labels.append(f"Luminar Neo ({lum.name})")
                sources.append(DbSourceStatus("Luminar Neo", str(lum), count=len(m), experimental=is_mac))

    return DbLoadResult(merged, labels, lock_warnings, sources)
