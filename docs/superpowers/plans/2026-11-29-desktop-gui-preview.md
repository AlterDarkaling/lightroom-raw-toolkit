# Cross-Platform Minimalist Desktop GUI (Stage 1: Preview & Core Engine) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a cross-platform (Windows + macOS) Python 3.10+ core engine and minimalist PySide6 desktop GUI (`app/`) featuring live photo thumbnail previews, per-item/folder selection checkboxes, and safe preview-before-execute workflows for RAW cleanup, JPG star syncing, and backup rollback.

**Architecture:** A modular pure-Python core (`app/core/`) implements cross-platform Trash, Windows/macOS path discovery, read-only SQLite rating readers (Lightroom, Capture One, PixCake, PixPretty, Luminar Neo), ExifTool batch metadata/write bridges, and bounded lazy thumbnail caching. A thin PySide6 desktop UI (`app/ui/` + `app/workers.py`) runs scans, thumbnails, and file mutations asynchronously off the UI thread while preserving existing PowerShell CLI scripts (`scripts/*.ps1`) untouched.

**Architecture Diagram:**

```mermaid
graph TD
    subgraph "UI Layer (PySide6)"
        MW[MainWindow] --> W[Widgets: DropBar / DbChips / PreviewGrid / Lightbox]
        MW --> WK[Background Workers & Cancel Token]
    end
    subgraph "Core Planners (app/core)"
        WK --> PC[planner_clean.py]
        WK --> PS[planner_sync.py]
        WK --> PR[planner_rollback.py]
        WK --> TH[thumbnails.py]
    end
    subgraph "Data & OS Bridges"
        PC --> DB[ratings_db.py]
        PS --> DB
        PC --> EX[exif_bridge.py]
        PS --> EX
        TH --> EX
        PC --> TR[trash.py / send2trash]
        DB --> PP[platform_paths.py]
    end
```

**Tech Stack:** Python 3.10+, `PySide6-Essentials`, `Pillow`, `send2trash`, `sqlite3` (stdlib), `ExifTool`, `unittest` (stdlib).

**Spec:** [2026-11-29-desktop-gui-preview-design.md](file:///E:/Code/lightroom-raw-toolkit/docs/superpowers/specs/2026-11-29-desktop-gui-preview-design.md)

---

## Global Constraints

- **Safe deletion only**: Never unlink/permanently delete user RAW/JPG/sidecar files; cleanup MUST route exclusively through `trash.move_to_trash()` (`send2trash`).
- **Python 3.10+ & minimal dependencies**: Only `PySide6-Essentials`, `Pillow`, and `send2trash` in `requirements-gui.txt` (Stage 2 packaging out of scope).
- **Encoding invariants**: All `.py` and `.md` files use UTF-8 without BOM; all existing `.ps1` files retain UTF-8 BOM and `Start-Toolkit.bat` retains NO BOM; `tests/Run-Tests.ps1` (89 checks) must remain passing.
- **Privacy**: Zero personal usernames or private folder paths anywhere in tracked repo files.
- **Honest macOS boundaries**: Lightroom (`.lrcat`), Capture One (`ZMACROOT` / relative), ExifTool (`.xmp`/EXIF/MakerNotes), and macOS Trash are first-class; macOS PixCake / PixPretty / Luminar Neo paths use best-effort discovery labeled experimental when not matched.
- **Foolproof minimalist UI**: Do NOT expose `DeleteRated`, `NoBackup`, or `Force` in the GUI; only expose safe compatibility overrides (`CatalogPath`, `NoCatalog`, extra `RawExtensions`, rollback `JpgRoot`).

## Review Focus

1. **`.lrcat.lock` active lock & SQLite read error handling**: Active `.lrcat.lock` warns prominently and disables Execute (unless `NoCatalog=True` or lock clears), while corrupted/unreadable SQLite catalogs abort scan explicitly instead of silently returning `0` ratings (pinned in Task 3 & Task 7).
2. **Stale plan invalidation & mutable checked-state recalculation**: Unchecking items or folders updates target count, freed bytes, format counts, and warnings live (`recalculate_*`), while changing scan options invalidates the prior plan and disables Execute (pinned in Task 4 & Task 7).
3. **Network-drive stall avoidance & volume resolution on Windows**: Win32 fixed/removable drive filtering (`GetDriveTypeW in (2, 3)`) skips offline network drives (`DRIVE_REMOTE=4`), and PixPretty/Luminar fall back cleanly to drive letters or POSIX paths (pinned in Task 1 & Task 3).
4. **RAW `.xmp` sidecar ownership protection & cross-folder isolation**: RAW-owned `.xmp` sidecars are never overwritten by JPG `SidecarOnly`, ambiguous `.xmp` files alongside RAW stay protected, and identical basenames across shoot folders never cross-contaminate (pinned in Task 2 & Task 5).
5. **Corrupt image & ExifTool preview failure graceful fallback**: Zero-byte or corrupted JPG/RAW files never raise unhandled exceptions in `thumbnails.py`; `load_thumbnail()` returns `ThumbnailResult(ok=False)` cleanly (pinned in Task 6).

---

### Task 1: Project Setup, Config, i18n, Logger & Cross-Platform Paths

**Files:**
- Create: `app/__init__.py`, `app/core/__init__.py`, `app/core/config.py`, `app/core/i18n.py`, `app/core/logger.py`, `app/core/platform_paths.py`, `app/core/trash.py`, `requirements-gui.txt`
- Modify: `.gitignore`
- Test: `tests_py/test_platform_and_config.py`

**Interfaces:**
- Produces:
  - `config.resolve_project_root(start_dir: Path | None = None) -> Path`
  - `config.load_local_config(project_root: Path) -> dict[str, str]`
  - `config.save_local_config(project_root: Path, last_root: str | None, lang: str | None) -> Path`
  - `i18n.t(key: str, lang: str = 'en', *args: object) -> str`, `i18n.resolve_lang(lang: str) -> str`
  - `logger.create_operation_log(project_root: Path, prefix: str, lines: list[str]) -> Path`
  - `platform_paths.get_windows_drive_maps() -> tuple[dict[str, str], dict[str, str]]` (`guid_to_drive`, `serial_to_drive`)
  - `platform_paths.get_special_dirs() -> dict[str, Path]` (`home`, `documents`, `pictures`, `app_data`, `local_app_data`)
  - `platform_paths.normalize_extension_list(exts: list[str]) -> list[str]`, `DEFAULT_RAW_EXTENSIONS`, `RAW_MIME_TYPES`, `COMPANION_IMAGE_EXTENSIONS`
  - `trash.move_to_trash(paths: list[Path], trash_fn=None) -> tuple[list[Path], list[tuple[Path, str]]]`

- [ ] **Step 1: Add `requirements-gui.txt`, update `.gitignore`, and install missing GUI dependencies**

Write `requirements-gui.txt`:
```text
PySide6-Essentials>=6.7,<6.11
Pillow>=10.0
send2trash>=1.8
```
Append `__pycache__/`, `*.pyc`, `.pytest_cache/`, `dist/`, `build/` to `.gitignore`. Run `python -m pip install -r requirements-gui.txt` using `Resolve-PythonCliPath` Python (`3.11`).

- [ ] **Step 2: Write the failing test `tests_py/test_platform_and_config.py`**

Include assertions verifying:
- `test_config_roundtrip`: `save_local_config` and `load_local_config` preserve `LastRoot` (with Unicode paths) and `Lang` matching existing PowerShell JSON schema (`{"LastRoot": ..., "Lang": ...}`).
- `test_i18n_key_parity`: `i18n.MESSAGES['en'].keys() == i18n.MESSAGES['zh'].keys()` and `t('CleanTargetCount', 'zh', 5)` formats `{0}` cleanly.
- `test_windows_drive_maps_fast_no_stall`: On `win32`, `get_windows_drive_maps()` returns non-empty fixed drive maps (`C:\` etc.) in `< 1.0s` without stalling on remote drives (`GetDriveTypeW in (2, 3)`).
- `test_move_to_trash_uses_injected_or_send2trash_never_unlink`: Calls custom/mock trash function cleanly, catches failure per path without aborting remaining valid paths, and never calls `os.unlink`.

- [ ] **Step 3: Run test to verify it fails**

Run: `python -m unittest discover -s tests_py -p "test_platform_*.py" -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app'`

- [ ] **Step 4: Implement `app/core/config.py`, `app/core/i18n.py`, `app/core/logger.py`, `app/core/platform_paths.py`, `app/core/trash.py`**

Implement each focused module cleanly:
- `platform_paths.py`: Use `ctypes.windll.kernel32` (`GetLogicalDrives`, `GetDriveTypeW in (2, 3)`, `GetVolumeNameForVolumeMountPointW`, `GetVolumeInformationW`) on Windows (`os.name == 'nt'`) and return empty dicts cleanly on POSIX/macOS; read `Documents`/`Pictures` and `%APPDATA%`/`%LOCALAPPDATA%` on Windows vs `~/Library/Application Support` on `sys.platform == 'darwin'`.
- `trash.py`: Default backend uses `send2trash.send2trash(str(p))` with injectable `trash_fn` for unit tests.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m unittest discover -s tests_py -p "test_platform_*.py" -v`
Expected: PASS (`Ran 4 tests ... OK`)

- [ ] **Step 6: Commit Task 1**

```bash
git add .gitignore requirements-gui.txt app/__init__.py app/core/__init__.py app/core/config.py app/core/i18n.py app/core/logger.py app/core/platform_paths.py app/core/trash.py tests_py/test_platform_and_config.py
git commit -m "feat(gui): add cross-platform config, i18n, paths, logger, and trash core"
```

---

### Task 2: Core Models & Cross-Platform ExifTool Bridge

**Files:**
- Create: `app/core/models.py`, `app/core/exif_bridge.py`
- Test: `tests_py/test_exif_bridge.py`

**Interfaces:**
- Consumes: `platform_paths.RAW_MIME_TYPES`, `platform_paths.DEFAULT_RAW_EXTENSIONS`, `platform_paths.normalize_extension_list`
- Produces:
  - Dataclasses in `models.py`: `DbSourceStatus`, `DbLoadResult`, `CleanupItem`, `CleanupGroup`, `CleanupPlan`, `SyncItem`, `SyncFolderStat`, `SyncPlan`, `RollbackPlan`, `ThumbnailResult`
  - `exif_bridge.resolve_exiftool_path(project_root: Path, explicit_path: str | None = None) -> Path | None`
  - `exif_bridge.install_exiftool_windows(target_dir: Path, zip_path: Path | None = None, progress_cb=None) -> tuple[Path, str]`
  - `exif_bridge.merge_rating(current: int | None, new_val: int) -> int` (`rated >= 1 > unreadable -1 > unrated 0`)
  - `exif_bridge.parse_exiftool_rating_obj(obj: dict) -> int` (supports `Rating`, `StarRating`, `RatingPercent`, `Pick==1`, `PickLabel==3`)
  - `exif_bridge.get_file_rating_map(file_paths: list[Path], exiftool_path: Path, batch_size: int = 1000) -> dict[Path, int]`
  - `exif_bridge.sidecar_belongs_to_raw(xmp_path: Path, raw_path: Path, folder_files_lower: dict[str, Path]) -> bool | None`
  - `exif_bridge.sidecar_belongs_to_jpg(xmp_path: Path, jpg_path: Path, dir_files_lower: dict[str, Path]) -> bool | None`
  - `exif_bridge.write_ratings_to_jpgs(items_by_rating: dict[int, list[Path]], exiftool_path: Path) -> list[tuple[Path, str]]`
  - `exif_bridge.write_xmp_sidecar(xmp_path: Path, rating: int, jpg_name: str, is_existing: bool, exiftool_path: Path) -> None`

- [ ] **Step 1: Write the failing test `tests_py/test_exif_bridge.py`**

Test cases:
- `test_merge_rating_fail_safe_precedence`: exact parity with PowerShell `Merge-Rating` (`(None,0)->0`, `(0,-1)->-1`, `(-1,0)->-1`, `(-1,2)->2`, `(1,-1)->1`).
- `test_parse_exiftool_rating_obj_tags`: `Pick=1`->1, `RatingPercent=50`->3, `digiKam:PickLabel=3`->1, `PickLabel=1`->0, missing `FileType` or `Error`->-1.
- `test_sidecar_ownership_guards`: `sidecar_belongs_to_raw` rejects `HIF` XMP for `ARW` and accepts `CR3`; `sidecar_belongs_to_jpg` returns `False` on `ARW`-owned XMP and ambiguous undeclared `.xmp` with companion RAW; returns `None` on unreadable file.
- `test_get_file_rating_map_and_write_preserves_mtime`: Using repo `tools/exiftool.exe` + `%TEMP%` sample JPGs + `.xmp` (`PickLabel=3`), verifies read, `-P` write, and unchanged `LastWriteTime` within 2s.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests_py.test_exif_bridge -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `app/core/models.py` and `app/core/exif_bridge.py`**

Implement clean dataclasses in `models.py` (including `checked: bool = True` fields on `CleanupItem`, `CleanupGroup`, `SyncItem` for Task 4/5/7 mutable selection), and ExifTool UTF-8 `-@ argfile` batch subprocess invocation (`CREATE_NO_WINDOW` flag on Windows so zero console flashes appear in GUI).

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests_py.test_exif_bridge -v`
Expected: PASS

- [ ] **Step 5: Commit Task 2**

```bash
git add app/core/models.py app/core/exif_bridge.py tests_py/test_exif_bridge.py
git commit -m "feat(gui): add core models and cross-platform ExifTool bridge"
```

---

### Task 3: Multi-Software Read-Only SQLite Rating Readers

**Files:**
- Create: `app/core/ratings_db.py`
- Test: `tests_py/test_ratings_db.py`

**Interfaces:**
- Consumes: `platform_paths.get_special_dirs`, `platform_paths.get_windows_drive_maps`, `exif_bridge.merge_rating`, `models.DbSourceStatus`, `models.DbLoadResult`
- Produces:
  - `CatalogReadError(RuntimeError)`
  - `ratings_db.discover_software_sources(photo_root: Path | None, explicit_catalog: Path | None = None, pixcake_db_root: str | None = None, pixpretty_db_root: str | None = None) -> list[DbSourceStatus]`
  - `ratings_db.read_all_software_ratings(photo_root: Path, explicit_catalog: Path | None = None, pixcake_db_root: str | None = None, pixpretty_db_root: str | None = None, extension_filter: set[str] | None = None) -> DbLoadResult`

- [ ] **Step 1: Write the failing test `tests_py/test_ratings_db.py`**

Test cases (all creating isolated SQLite DBs in `tempfile.TemporaryDirectory`):
- `test_lightroom_catalog_and_lock_detection`: Detects `.lrcat.lock`, sets `lock_warnings`, reads ratings & `pick=1` (`1*`) correctly.
- `test_corrupt_explicit_catalog_raises_catalog_read_error`: Invalid SQLite file raises `CatalogReadError` instead of silently returning `0` ratings (Review Focus #1).
- `test_capture_one_catalog_reader`: Reads `ZBASIC_RATING` excluding `ZISTRASHED=1`, handling both `ZWINROOT` and `ZMACROOT`/relative fallback.
- `test_pixcake_reader_filters_recycle_bin`: Reads `starLevel`, `selectFlag`, `isFavourite`, excluding `inRecycleBin=1`.
- `test_pixpretty_reader_volume_guid_and_deleted_project_filter`: Maps real drive Volume GUID + plain drive root fallback; protects active `level` & `flag_mark=1`; excludes `is_del=1` and `projects.del_states=2` (Review Focus #3).
- `test_luminar_neo_reader_volume_serial_and_trash_filter`: Maps real `VolumeSerialNumber` JSON; reads `rating` & `marker`; excludes `trash_bool=1`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests_py.test_ratings_db -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `app/core/ratings_db.py`**

Port the verified read-only SQLite URI queries (`file:<uri>?mode=ro`, `timeout=5.0`) cleanly:
- Raise `CatalogReadError` on any SQLite failure for selected/discovered LR/C1/Luminar catalogs (Review Focus #1).
- Tag macOS third-party DB probes (`PixCake`, `PixPretty`, `Luminar Neo` when on `darwin`) with `experimental=True` in `DbSourceStatus`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests_py.test_ratings_db -v`
Expected: PASS

- [ ] **Step 5: Commit Task 3**

```bash
git add app/core/ratings_db.py tests_py/test_ratings_db.py
git commit -m "feat(gui): add read-only multi-software SQLite rating readers"
```

---

### Task 4: RAW Cleanup Planner, Live Selection Recalculation & Safe Trash Execution

**Files:**
- Create: `app/core/planner_clean.py`
- Test: `tests_py/test_planner_clean.py`

**Interfaces:**
- Consumes: `ratings_db.read_all_software_ratings`, `exif_bridge.get_file_rating_map`, `exif_bridge.sidecar_belongs_to_raw`, `trash.move_to_trash`, `logger.create_operation_log`, `models.CleanupItem`, `models.CleanupGroup`, `models.CleanupPlan`
- Produces:
  - `planner_clean.try_parse_date_prefix(name: str) -> date | None`
  - `planner_clean.scan_cleanup_plan(root_path: Path, exiftool_path: Path, before_date: date | None = None, keep_recent_days: int | None = None, use_file_date: bool = False, delete_raw_only: bool = False, raw_extensions: list[str] | None = None, explicit_catalog: Path | None = None, no_catalog: bool = False, pixcake_db_root: str | None = None, pixpretty_db_root: str | None = None, progress_cb=None, cancel_flag=None) -> CleanupPlan`
  - `planner_clean.recalculate_cleanup_plan(plan: CleanupPlan) -> CleanupPlan`
  - `planner_clean.set_group_checked(plan: CleanupPlan, group_key: str, checked: bool) -> CleanupPlan`
  - `planner_clean.set_item_checked(plan: CleanupPlan, raw_path: Path, checked: bool) -> CleanupPlan`
  - `planner_clean.execute_cleanup_plan(plan: CleanupPlan, project_root: Path, trash_fn=None, progress_cb=None, cancel_flag=None) -> tuple[int, list[tuple[Path, str]], Path | None]`

- [ ] **Step 1: Write the failing test `tests_py/test_planner_clean.py`**

Test cases:
- `test_scan_cleanup_protects_rated_raw_only_and_unreadable`: Verifies rated RAW (EXIF/XMP/Companion/DB), RAW-only (`delete_raw_only=False`), and unreadable (`-1`) files never enter targets, while `.acr` and RAW-owned `.xmp` pair for recycling, and ambiguous `.xmp` with companion JPG is NOT queued for recycling.
- `test_mutable_checkbox_recalculation_and_partial_execution`: Unchecking one item or whole folder updates `checked_target_count`, `checked_target_bytes`, `checked_format_counts`, and `execute_cleanup_plan` moves ONLY checked targets (+ their `.acr` & owned `.xmp`) via mock `trash_fn`, leaving unchecked targets intact on disk and writing log to `logs/` (Review Focus #2).
- `test_lock_blocks_execution_unless_no_catalog`: When `plan.has_active_lr_lock` is `True`, `execute_cleanup_plan` raises `RuntimeError` unless lock cleared/re-scanned with `no_catalog=True` (Review Focus #1).
- `test_use_file_date_and_no_xmp_warning`: Verifies `use_file_date` flattens into single bucket and flags `has_no_xmp_zero_rated`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests_py.test_planner_clean -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `app/core/planner_clean.py`**

Implement candidate scanning (both `yyyy-MM-dd*` date folders and `-UseFileDate` recursive mode), ExifTool skipping for already DB-protected RAWs and RAW-only shots, live total recalculation, lock guard inside `execute_cleanup_plan`, and operation logging.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests_py.test_planner_clean -v`
Expected: PASS

- [ ] **Step 5: Commit Task 4**

```bash
git add app/core/planner_clean.py tests_py/test_planner_clean.py
git commit -m "feat(gui): add RAW cleanup scanner, live selection recalc, and Trash executor"
```

---

### Task 5: JPG Star Sync & Lossless Rollback Planners

**Files:**
- Create: `app/core/planner_sync.py`, `app/core/planner_rollback.py`
- Test: `tests_py/test_sync_and_rollback.py`

**Interfaces:**
- Consumes: `ratings_db.read_all_software_ratings`, `exif_bridge.*`, `logger.create_operation_log`, `models.SyncItem`, `models.SyncPlan`, `models.RollbackPlan`
- Produces:
  - `planner_sync.scan_sync_plan(jpg_root: Path, exiftool_path: Path, recent_days: int | None = None, subfolder: str | None = None, sidecar_only: bool = False, rating_source: str = 'auto', explicit_catalog: Path | None = None, no_catalog: bool = False, pixcake_db_root: str | None = None, pixpretty_db_root: str | None = None, progress_cb=None, cancel_flag=None) -> SyncPlan`
  - `planner_sync.recalculate_sync_plan(plan: SyncPlan) -> SyncPlan`
  - `planner_sync.execute_sync_plan(plan: SyncPlan, project_root: Path, progress_cb=None, cancel_flag=None) -> tuple[int, int, Path | None, Path | None]` (`written_count`, `failed_count`, `backup_dir`, `log_path`)
  - `planner_rollback.discover_backups(project_root: Path) -> list[dict]`
  - `planner_rollback.plan_rollback(backup_dir: Path, target_root_override: Path | None = None) -> RollbackPlan`
  - `planner_rollback.execute_rollback(plan: RollbackPlan, remove_backup_after: bool = False, trash_backup_fn=None) -> tuple[int, list[tuple[Path, str]]]`

- [ ] **Step 1: Write the failing test `tests_py/test_sync_and_rollback.py`**

Test cases:
- `test_sync_no_catalog_idempotent_backup_and_rollback_parity`: Same-name JPGs in `2026-01-01` vs `2026-01-02` never cross-contaminate (Review Focus #4); already-matching JPG skipped without touching hash/mtime/backup; modified JPG gets rating + `-P` mtime preserved + centralized `backups\jpg_restore_*\` + `manifest.json` (`JpgRoot` schema matching PS1); `execute_rollback` restores exact SHA256 bytes and mtime (`<= 2s`), including with `target_root_override` for moved folders.
- `test_sidecar_only_refuses_raw_xmp_conflict`: Leaves JPG bytes untouched, writes `SidecarForExtension="JPG"` `.xmp`, skips RAW-owned `.xmp` conflict safely (Review Focus #4).
- `test_sync_uncheck_subset_writes_and_backs_up_only_checked`: Unchecking an item excludes it from backup & ExifTool write (Review Focus #2).

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests_py.test_sync_and_rollback -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `app/core/planner_sync.py` and `app/core/planner_rollback.py`**

Ensure centralized backup copies preserve `shutil.copy2` mtime before modifying JPGs, skip backing up anything if copy verification fails, and write `manifest.json` compatible with `Rollback-JpgBackup.ps1`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests_py.test_sync_and_rollback -v`
Expected: PASS

- [ ] **Step 5: Commit Task 5**

```bash
git add app/core/planner_sync.py app/core/planner_rollback.py tests_py/test_sync_and_rollback.py
git commit -m "feat(gui): add JPG star sync, XMP sidecar, and backup rollback planners"
```

---

### Task 6: Fast Bounded Thumbnail Preview Pipeline

**Files:**
- Create: `app/core/thumbnails.py`
- Test: `tests_py/test_thumbnails.py`

**Interfaces:**
- Consumes: `models.ThumbnailResult`, `exif_bridge.resolve_exiftool_path`, `platform_paths.COMPANION_IMAGE_EXTENSIONS`
- Produces:
  - `thumbnails.ThumbnailLoader(exiftool_path: Path | None, cache_dir: Path | None = None, max_memory_items: int = 400)`
  - `ThumbnailLoader.get_cached(path: Path, max_size: int = 240) -> ThumbnailResult | None`
  - `ThumbnailLoader.load_thumbnail(path: Path, companion_paths: tuple[Path, ...] = (), max_size: int = 240) -> ThumbnailResult` (returns cached/decoded image bytes `PNG` or cached file path + `(width, height)`, `source` `'companion'|'direct'|'exiftool'|'none'`, `ok: bool`)
  - `ThumbnailLoader.cleanup() -> None`

- [ ] **Step 1: Write the failing test `tests_py/test_thumbnails.py`**

Test cases:
- `test_direct_jpg_exif_orientation_and_scaling`: Loads rotated EXIF JPG scaled within `max_size`, auto-transposes via `ImageOps.exif_transpose`, caches in memory LRU + disk cache.
- `test_raw_uses_companion_jpg_first`: Given dummy/unreadable `.ARW` + valid companion `.JPG`, decodes companion without invoking ExifTool (`source == 'companion'`).
- `test_raw_only_extracts_embedded_preview_via_exiftool`: Given real/synthetic RAW holding embedded JPEG preview (or ExifTool mock/fixture), extracts preview cleanly and hits cache on second call.
- `test_corrupt_or_empty_file_returns_graceful_failure`: 0-byte or corrupt bytes `.ARW`/`.JPG` returns `ThumbnailResult(ok=False, source='none')` without raising (Review Focus #5).

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests_py.test_thumbnails -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `app/core/thumbnails.py`**

Use `Pillow` (`ImageOps.exif_transpose`, `Image.Resampling.BILINEAR`, `thumbnail((max_size, max_size))`) for JPG/HEIF/extracted JPEG previews, keyed in `OrderedDict` LRU and per-session temp cache by `(sha1(path), st_mtime_ns, st_size, max_size)`, with subprocess `exiftool -b -PreviewImage` -> `-JpgFromRaw` -> `-ThumbnailImage` fallback using `CREATE_NO_WINDOW`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests_py.test_thumbnails -v`
Expected: PASS

- [ ] **Step 5: Commit Task 6**

```bash
git add app/core/thumbnails.py tests_py/test_thumbnails.py
git commit -m "feat(gui): add fast cached companion & ExifTool thumbnail loader"
```

---

### Task 7: Minimalist PySide6 Desktop UI, Background Workers & Launchers

**Files:**
- Create: `app/workers.py`, `app/ui/__init__.py`, `app/ui/widgets.py`, `app/ui/main_window.py`, `app/main.py`, `Start-GUI.bat`, `Start-GUI.command`
- Test: `tests_py/test_ui_smoke.py`

**Interfaces:**
- Consumes: `core.config`, `core.i18n`, `core.ratings_db`, `core.exif_bridge`, `core.planner_clean`, `core.planner_sync`, `core.planner_rollback`, `core.thumbnails`
- Produces:
  - `app/main.py: main(argv: list[str] | None = None) -> int` (CLI args: `--lang auto|zh|en`, `--root <path>`, `--offline-self-test`, `--no-config`)
  - `MainWindow` in `app/ui/main_window.py` with drag-and-drop root, detected DB status chips, LR lock alert bar, ExifTool inline install action, live `zh`/`en` toggle, 3 tabs (`Clean RAW`, `Sync JPG`, `Rollback`), collapsed `Compatibility / Advanced` drawer (`CatalogPath`, `NoCatalog`, extra `RawExtensions`, rollback `JpgRoot`), live folder table + thumbnail preview grid/list + `LightboxDialog`, stale-plan & `.lrcat.lock` Execute lockouts, cooperative Cancel.
  - `Start-GUI.bat` (Windows zero-BOM batch launcher accepting optional dropped folder path, using `Resolve-PythonCliPath`-style Python lookup -> `pythonw -m app.main`, printing clean guidance if `PySide6` not installed yet).
  - `Start-GUI.command` (macOS Finder double-clickable launcher).

- [ ] **Step 1: Write the failing test `tests_py/test_ui_smoke.py`**

Run under `QT_QPA_PLATFORM=offscreen`:
- `test_mainwindow_instantiation_lang_toggle_and_tabs`: Creates `MainWindow(no_config=True)`, checks zero unformatted `{0}` tokens in zh & en UI texts, toggles language live, switches all 3 tabs.
- `test_lock_banner_and_stale_plan_disable_execute`: Populates a `CleanupPlan` with `has_active_lr_lock=True`, verifies Execute button stays disabled; toggles `no_catalog` or clears lock, verifies stale/execute guards behave accurately (Review Focus #1 & #2).
- `test_item_uncheck_updates_summary_totals_live`: Unchecking an item in the preview view invokes recalculation and updates the summary label and Execute button count immediately (Review Focus #2).
- `test_offline_self_test_exits_zero`: Calling `app.main.main(['--offline-self-test'])` returns `0` cleanly.

- [ ] **Step 2: Run test to verify it fails**

Run: `set QT_QPA_PLATFORM=offscreen && python -m unittest tests_py.test_ui_smoke -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `app/workers.py`, `app/ui/widgets.py`, `app/ui/main_window.py`, `app/main.py`, `Start-GUI.bat`, `Start-GUI.command`**

Keep UI visually calm and uncluttered:
- Left pane (~320px): Action controls + safe collapsed `Compatibility / Advanced` section (`CatalogPath` browse, `NoCatalog` checkbox, custom `RawExtensions`, rollback target folder override) + primary **Scan & Preview** button.
- Right pane: Summary KPI card (`Space Freed`, `Protected Starred`, `RAW-only`, active safety/lock/cloud notices) + Folder summary table with folder checkboxes + View toggle (`Thumbnail Grid` / `Detail List`) showing lazy-loaded thumbnails + click-to-enlarge `LightboxDialog` + bottom-right secondary **Confirm Execute** button (with explicit confirmation dialog).

- [ ] **Step 4: Run test to verify it passes**

Run with your Python 3.11+ interpreter (e.g., resolved via `Resolve-PythonCliPath`):
`powershell -Command "$env:QT_QPA_PLATFORM='offscreen'; python -m unittest discover -s tests_py -v"`
Expected: PASS (all unit + UI smoke tests pass)

- [ ] **Step 5: Commit Task 7**

```bash
git add app/workers.py app/ui/__init__.py app/ui/widgets.py app/ui/main_window.py app/main.py Start-GUI.bat Start-GUI.command tests_py/test_ui_smoke.py
git commit -m "feat(gui): implement minimalist PySide6 desktop preview app and launchers"
```

---

### Task 8: Full Regression Verification, Real Read-Only Smoke & Documentation Sync

**Files:**
- Modify: `README.md`, `README.zh-CN.md` (add concise Stage 1 GUI launch instructions & Stage 2 coming-soon note without breaking existing structure)

- [ ] **Step 1: Update `README.md` & `README.zh-CN.md` with concise Desktop GUI preview quick-start**

Document `pip install -r requirements-gui.txt` and `Start-GUI.bat` / `python -m app.main` cleanly alongside existing CLI `Start-Toolkit.bat`.

- [ ] **Step 2: Run full Python test suite + headless GUI self-test**

Run: `powershell -Command "$env:QT_QPA_PLATFORM='offscreen'; python -m unittest discover -s tests_py -v; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; python -m app.main --offline-self-test"`
Expected: All Python tests PASS (`0` failures), `--offline-self-test` exits `0`.

- [ ] **Step 3: Run existing PowerShell 89-test regression, BOM check, and privacy scan**

Verify:
- Every `.ps1` still has UTF-8 BOM (`0xEF 0xBB 0xBF`), `Start-Toolkit.bat` and `Start-GUI.bat` have NO BOM.
- Privacy scan for personal user directory / local folder patterns across all repo files returns `0` hits.
- `powershell -NoProfile -ExecutionPolicy Bypass -File tests\Run-Tests.ps1` prints `Test summary: 89 passed, 0 failed`.

- [ ] **Step 4: Run read-only Python planner + thumbnail smoke against local photo folder (NO mutations)**

Run a short read-only verification script (not modifying any files, writing zero Execute calls) verifying `scan_cleanup_plan`, `scan_sync_plan`, and `ThumbnailLoader.load_thumbnail` succeed cleanly against `<local-photo-root>` (and clean up any temporary preview logs).

- [ ] **Step 5: Commit final docs/polish**

```bash
git add README.md README.zh-CN.md docs/
git commit -m "docs(gui): add Stage 1 desktop GUI preview quick-start and verification"
```
