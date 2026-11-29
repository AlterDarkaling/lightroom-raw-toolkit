# Cross-Platform Minimalist Desktop GUI (Stage 1: Preview & Core Engine) Design

**Date**: 2026-11-29
**Status**: Ready for User Approval (Updated after Builder Review)
**Repository**: `E:\Code\lightroom-raw-toolkit` (`lightroom-raw-toolkit`)

---

## 1. Intent & Context

The existing `lightroom-raw-toolkit` CLI (Windows PowerShell + ExifTool + Python SQLite snippets) supports safe Recycle-Bin RAW cleanup, multi-software star rating discovery (`Lightroom Classic`, `Capture One`, `PixCake`, `PixPretty`, `Luminar Neo`, `Sony IED / MakerNotes`, `Adobe Bridge / ACR / digiKam / darktable`), JPG star syncing with centralized `backups\` + `manifest.json`, and lossless rollback (verified by 89 isolated tests).

The user wants to evolve the toolkit in two distinct stages:
- **Stage 1 (This Design)**: Build a **cross-platform (Windows + macOS) minimalist desktop GUI with photo thumbnail & summary preview** and safe preview-before-execute workflows, while keeping existing `.ps1` scripts and tests intact.
- **Stage 2 (Separate Follow-up Project)**: Package Stage 1 into **download-and-run standalone installers / portable bundles** (Windows `.exe` installer/zip + macOS `.dmg`/`.app` via PyInstaller & GitHub Actions) with bundled ExifTool so end users need zero setup.

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
1. **Cross-platform Python core (`app/core/`)**: Port the safety-critical scan, DB rating, ExifTool metadata, Recycle-Bin/Trash cleanup, JPG/XMP sync, and centralized backup/rollback logic into a clean, testable Python 3.10+ package that runs on both Windows 10/11 and macOS.
2. **Minimalist Qt Desktop UI (`app/ui/`)**: Build a clean, single-window **PySide6 (Qt 6)** interface supporting:
   - Drag-and-drop folder input + folder browser + remembered `LastRoot` / `Lang` (`zh` / `en` live toggle) synced with existing `config.local.json`.
   - Top status bar showing detected photo software databases (color-coded chips), catalog lock warnings (e.g., Lightroom `.lrcat.lock`), and ExifTool status (with one-click auto-download/setup).
   - Three tabs matching the core toolkit:
     1. **Clean Unrated RAW** (cutoff date / keep-last-N-days / file-date mode + optional `DeleteRawOnly` safety guard).
     2. **Sync Ratings to JPG** (all / recent N days / subfolder scope + Direct JPG `-P` backup mode vs `.xmp` Sidecar-only mode + Rating source `auto`/`db`/`files`).
     3. **Rollback Backups** (list `backups\jpg_restore_*` via `manifest.json`, preview files, restore exact bytes + mtimes, optional folder override if moved, optional backup folder cleanup).
     4. **Safe Advanced / Compatibility Drawer** (collapsed by default): manual `CatalogPath` picker, `NoCatalog / Skip Software Databases` toggle, custom `RawExtensions` input. High-risk CLI override flags (`DeleteRated`, `NoBackup`, `Force`) are intentionally **not exposed** in the desktop GUI to keep the UI foolproof.
3. **Preview-First Visual UX with Interactive Checkboxes**:
   - Every destructive or mutating action requires running **Scan & Preview** (strictly read-only) first.
   - Preview displays: live-recalculated freed space / files affected, per-folder grouped breakdown with folder-level checkboxes, safety warnings (no-XMP folder warnings, >20 GB Trash quota tip, Lightroom lock warning, cloud-sync upload notice), **thumbnail grid + detail list** with per-item checkboxes, click-to-enlarge quick lightbox preview (inspecting full path, file size, format, companion/sidecar indicators), and `Confirm` dialog (`Y`-equivalent explicit confirmation) before executing.
   - Users can uncheck individual thumbnails/rows or entire folder groups after reviewing thumbnails; summary totals, safety badges, and the final execution batch update immediately to operate only on checked items.
4. **Non-blocking responsiveness**: Heavy ExifTool batches, DB scans, and thumbnail decoding run in background workers (`QThread` / thread pool) with live progress and cooperative **Cancel**.
5. **Coexistence**: Existing `Start-Toolkit.bat` and `scripts/*.ps1` stay untouched and continue passing all 89 checks in `tests/Run-Tests.ps1`. Stage 2 packaging readiness (clean `pyproject.toml` / pinned dependencies, no PowerShell dependency inside the GUI core) is preserved.

### Non-Goals (Deferred to Stage 2 or Future)
- Building PyInstaller `.exe`, Inno Setup installer, macOS `.dmg`, or GitHub Actions release workflows (Stage 2).
- Bundling/signing certificates for Windows SmartScreen or Apple Notarization (Stage 2).
- Photo editing, RAW demosaicing color grading, or writing back into proprietary Capture One / PixCake / PixPretty / Magic Mirror databases.
- Decrypting proprietary encrypted databases (e.g., Magic Mirror 5 `magic_mirror.realm`) or cloud API polling (PixCheese / Xiangxiangpai / OOTU).

### Anti-Goals
- Permanently deleting any file (`os.remove` / `unlink` on user RAWs or JPGs) — cleanup MUST use OS Recycle Bin / Trash (`send2trash` or native OS bridge), failing safely if Trash fails.
- Silently overwriting JPGs with RAW `.xmp` sidecar ownership conflicts or cross-folder basename collisions (`folder + basename` exact matching invariant MUST hold).
- Blocking the Qt UI thread during ExifTool scans or RAW preview extraction.

---

## 3. Approaches Considered & Chosen Design

### Alternatives Evaluated
1. **Chosen — Unified Python Core + PySide6 (Qt 6) Cross-Platform Desktop UI**:
   - Shares the same single codebase across Windows and macOS (`sqlite3` stdlib, cross-platform `send2trash`, `ExifTool`, `Pillow`, `PySide6`), directly inheriting our tested SQLite schemas (`lrcat`, `cocatalogdb`/`cosessiondb`, `project.db`, `projects*.db`, `.luminarneo`).
   - Allows immediate local preview testing in Stage 1 and clean PyInstaller directory bundling + macOS/Windows GitHub Actions CI in Stage 2 (inspired by `xyzhangxin/sony-a6700-powerful`, except maintaining a single Qt UI instead of diverging into SwiftUI on macOS).
   - Trade-offs: Requires `PySide6` (Stage 1 dev install on PC; end users get bundled binaries in Stage 2). Packaged bundle is ~50–80 MB.
2. **Rejected — C# WPF + PowerShell `.ps1` Backend**:
   - Windows-only; incompatible with the user's explicit **cross-platform** requirement.
3. **Rejected — C# Avalonia UI (.NET)**:
   - Cross-platform and compact (~25–40 MB), but requires rewriting and re-verifying all 5 SQLite database readers and ExifTool/Trash layers in C#, plus working around the host's `.NET 11 RC2` preview SDK rather than leveraging our existing Python SQLite logic.
4. **Rejected — Electron / Tauri**:
   - Electron ships >100 MB Chromium shells; Tauri requires a Rust toolchain (not installed) and rewriting core logic in Rust or juggling an awkward Node/Python sidecar IPC.

---

## 4. Architecture & Component Design

### Directory Layout (inside `E:\Code\lightroom-raw-toolkit`)
```text
app/
  __init__.py
  main.py                  # Desktop GUI entry point (supports --lang, --root, --offline-self-test)
  core/
    __init__.py
    i18n.py                # Bilingual en/zh dictionary (matching existing toolkit phrasing)
    config.py              # config.local.json read/write (LastRoot, Lang), project_root discovery
    models.py              # Dataclasses: CleanupPlan, CleanupGroup, SyncPlan, RollbackPlan, ThumbnailInfo
    platform_paths.py      # Win (%APPDATA%/%LOCALAPPDATA%, Win32 GUID/Serial) & macOS (~/Library/Application Support)
    trash.py               # Safe Recycle Bin / macOS Trash helper (send2trash wrapper, never unlink)
    ratings_db.py          # Unified read-only SQLite readers: LR, C1, PixCake, PixPretty, Luminar Neo + locks
    exif_bridge.py         # ExifTool discovery/auto-install, batch -json reader (incl. PickLabel=3), -P writer, .xmp sidecar rules
    planner_clean.py       # Scan + rating protection + RAW-only protection + ACR/XMP pairing + CleanupPlan
    planner_sync.py        # Scan + companion RAW/XMP merge + idempotent skip + SyncPlan + centralized backup + execute
    planner_rollback.py    # Backup discovery (backups\jpg_restore_*), manifest.json parse, lossless restore
    thumbnails.py          # Fast thumbnail loader: companion JPG/HEIF -> QImage/Pillow -> ExifTool -PreviewImage fallback
    logger.py              # Operation logs in logs\ matching existing raw_cleanup_*.log / jpg_restore_*.log convention
  ui/
    __init__.py
    main_window.py         # Single-window layout: header bar + 3-mode switcher + split panel + preview pane
    widgets.py             # FolderDropBar, DbStatusBar, PreviewTableAndGrid, LightboxDialog, ProgressOverlay
    workers.py             # QThread/QRunnable workers with cooperative cancel flag and Qt signals
requirements-gui.txt       # Stage 1 pinned Python deps (PySide6-Essentials, Pillow, send2trash)
Start-GUI.bat              # Convenience Windows launcher (finds Python or venv and launches pythonw -m app.main)
tests_py/
  test_core.py             # Isolated %TEMP% unit & E2E parity tests (all 5 DBs, No-Catalog, SidecarOnly, Rollback, Thumbnails)
  test_ui_smoke.py         # QT_QPA_PLATFORM=offscreen GUI smoke tests (init, lang switch, preview population, cancel safety)
```

### Cross-Platform Path & Database Mapping (`platform_paths.py` + `ratings_db.py`)
Database discovery supports **Windows** and **macOS** with explicit verification boundaries:
1. **Lightroom Classic (`.lrcat`)** *(Verified parity)*: `<PhotoRoot>/../Lightroom`, `~/Documents/Lightroom`, `~/Pictures/Lightroom` (`*.lrcat`, newest non-backup, `.lrcat.lock` detection). Handles both Windows drive paths and macOS POSIX `/Users/...` roots.
2. **Capture One (`.cocatalogdb` / `.cosessiondb`)** *(Verified Windows; POSIX `ZMACROOT`/relative fallback on macOS)*: `<PhotoRoot>`, `<PhotoRoot>/../Capture One*`, `~/Documents/Capture One*`, `~/Pictures/Capture One*`.
3. **PixCake (`像素蛋糕` `project.db`)** *(Verified Windows; macOS best-effort/experimental)*: Windows `%APPDATA%\PixCake-qt_pro\db`, `PixCake-qt\db`, `PixCake\db`, `%LOCALAPPDATA%\PixCake-qt_pro\db`; macOS `~/Library/Application Support/PixCake-qt_pro/db` (and `PixCake-qt/db`, `PixCake/db`).
4. **PixPretty (`影像之匠` `projects*.db`)** *(Verified Windows; macOS best-effort/experimental)*: Windows `%LOCALAPPDATA%\YanYu Software\PixPretty\config`, `%APPDATA%\YanYu Software\PixPretty\config` (maps Volume GUID `\\?\Volume{...}\` via fast `GetDriveTypeW in (2, 3)` drive scan so remote/offline network drives never stall); macOS `~/Library/Application Support/YanYu Software/PixPretty/config` (POSIX `relative_path` fallback).
5. **Luminar Neo (`.luminarneo`)** *(Verified Windows; macOS best-effort/experimental)*: `<PhotoRoot>`, `<PhotoRoot>/..`, `~/Documents/Luminar Neo*`, `~/Pictures/Luminar Neo*`. Resolves `VolumeSerialNumber` via Windows fixed/removable drive scan (`GetVolumeInformationW`), or POSIX path on macOS.
6. **Direct ExifTool Tags** *(Verified cross-platform)*: `Rating`, `RatingPercent`, `StarRating`, `Pick`, and `PickLabel=3` (digiKam/darktable Accepted), preserving fail-safe merge precedence: `confirmed rated (>=1) > unreadable (-1) > unrated (0)`.

> **Database Read Errors & macOS Honesty Rule**: Any SQLite open/query error on a selected/discovered catalog (`.lrcat`, `.cocatalogdb`, `.luminarneo`) surfaces explicitly to the user and aborts the unsafe operation unless `NoCatalog` is checked (never silently falling back to 0 ratings). Experimental macOS third-party DB probes log clearly when skipped/unmatched and are clearly marked in docs as needing live macOS verification.

### Thumbnail Preview Pipeline (`thumbnails.py`)
Designed to stay instant even when previewing 1,000+ target files:
1. **On-demand / Visible-first Loading**: The preview panel renders a summary header + folder table + **virtualized thumbnail grid / list** (only visible + buffered viewport items request thumbnails through a bounded `QThreadPool` worker, e.g., 4 workers, cancellable on re-scan).
2. **Fast Source Priority per Item**:
   - For **JPG Sync / Rollback**: load the JPG directly with `QImageReader` (auto-transform EXIF orientation, scaled to `240px` bounding box — sub-millisecond per image).
   - For **RAW Cleanup**:
     1. If a companion `.jpg` / `.jpeg` / `.hif` / `.heic` exists in the same folder with the same stem, decode that companion image directly (instant, zero subprocess needed, and represents exact visual content!).
     2. If RAW-only (or when user opens full preview / no JPG companion), invoke a lightweight cached ExifTool extraction (`exiftool -b -PreviewImage` or fallback `-JpgFromRaw` / `-ThumbnailImage`) written into a per-session `%TEMP%` thumbnail cache keyed by `(sha1(path), mtime, size)`.
3. **Click-to-Enlarge Inspector**: Clicking any thumbnail or row opens an inline preview pane / modal showing larger preview image, full file path, size, creation/modified time, star source (DB name / XMP / MakerNote), and companion files (`+xmp`, `+acr`).

### Preview -> Execute & Lock-Safety Flow
1. User drops/selects folder -> top bar immediately auto-detects ExifTool & local software DBs (non-blocking).
2. User adjusts options and clicks **Scan & Preview** -> background worker builds a `CleanupPlan` / `SyncPlan` / `RollbackPlan` with interactive per-folder / per-item `checked` selection state **without touching any files**.
3. **Lightroom Lock Guard (`.lrcat.lock`)**: If `.lrcat.lock` is present (and `NoCatalog` is unchecked), the UI displays a prominent warning banner, still allows **Scan & Preview** (read-only), and **disables the Execute button** until Lightroom is closed (re-checked dynamically or via Refresh) OR the user explicitly checks **Skip Software Databases (RAW/XMP only)** in the Advanced drawer.
4. **Stale-Plan Guard & Re-calc**: Changing scan parameters invalidates the current preview (`Execute` disabled until re-scan); toggling item/folder checkboxes updates target counts, freed size, and safety counts live without re-scanning.
5. Clicking **Move N Checked Files to Trash** / **Write Ratings to N Checked JPGs** / **Restore Backup** shows a concise modal confirmation summarizing exact checked count, size/cloud notice, and backup destination, then runs execution in the background worker, writes logs to `logs/`, and refreshes preview state.

### ExifTool Availability in Stage 1
- Searches `tools/exiftool.exe` (Windows) or `tools/exiftool` (macOS), system `PATH`, and Homebrew `/opt/homebrew/bin/exiftool` / `/usr/local/bin/exiftool`.
- If missing on startup/action, top bar prompts an inline **"Install ExifTool"** button (reusing the official Windows archive auto-downloader on Windows, or clear Homebrew/official install guidance on macOS).

### Verification Plan
1. **`tests_py/test_core.py`**: Complete offline parity test suite in temporary directories covering:
   - Rating merge precedence, date parsing, XMP sidecar ownership (`Test-SidecarBelongsToRaw` / `Test-SidecarBelongsToJpg` parity).
   - Multi-software DB readers (LR, C1, PixCake, PixPretty with Volume GUID or root fallback, Luminar Neo with VolumeSerialNumber or root fallback, `PickLabel=3`).
   - End-to-end cleanup using mocked/isolated trash handler (plus optional real temp-file trash smoke), preserving RAW-only & unreadable files, recycling `.acr`/RAW-owned `.xmp` cleanly.
   - End-to-end JPG sync (`-P` mtime preservation, same-rating skip, centralized `backups\` + `manifest.json`, `-SidecarOnly` XMP conflict skip, Rollback restore exact SHA256 + mtime).
   - Thumbnail extractor tests (companion JPG decode + ExifTool embedded preview fallback + cache hit).
2. **`tests_py/test_ui_smoke.py`**: Headless Qt smoke test (`QT_QPA_PLATFORM=offscreen`) instantiating `MainWindow`, verifying i18n zh/en toggle with zero unformatted `{0}` placeholders, switching all 3 tabs, populating preview models, and clean `--offline-self-test` exit.
3. **Existing PowerShell tests**: Re-run `tests\Run-Tests.ps1` (89 passed, 0 failed) + encoding/BOM/privacy scans (`0` hits).
4. **Live Read-Only Dry-Run Check**: Launch GUI and/or headless scan preview against `<LOCAL_PHOTO_LIBRARY>` to verify real multi-DB detection + thumbnail preview without modifying any user photos.

---

## 5. Open Questions / Left to Builder
- Exact spacing, light/dark neutral color palette, font sizes, and splitter ratios in `app/ui/` are left to the builder (clean minimalist native look, dark/light system friendly).
- Exact ExifTool thumbnail batch size / worker count (default 4 threads for QImage decode, 1–2 worker processes for ExifTool `-PreviewImage` extraction) may be tuned during implementation for smooth UI scrolling.
