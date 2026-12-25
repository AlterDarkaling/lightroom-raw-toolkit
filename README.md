# RAW & JPG Photo Toolkit (`lightroom-raw-toolkit`)

[English](README.md) | [简体中文](README.zh-CN.md)

A safe, **Recycle-Bin / Trash-first** cross-platform **Windows & macOS** toolkit for photographers who shoot **RAW + JPG/HEIF** — clean unrated old RAWs safely (OS Trash or `_ToDelete_Staging` quarantine), preview & rate shots directly in-app, and sync star ratings across **Lightroom Classic**, **Capture One**, **Luminar Neo**, **Adobe Bridge / Camera Raw**, **Sony Imaging Edge Desktop**, **PixCake**, and **PixPretty**, with explicit compatibility boundaries for cloud/encrypted editors.

## Features

- **`[1]` Clean unrated old RAW files** — Moves old, unstarred RAW files (and safe companion `.acr` caches) to the **OS Recycle Bin / Trash** or a reversible **`_ToDelete_Staging` quarantine**, while keeping every starred, color-labeled (`.lrcat` / XMP `Label` / PM `ColorClass`), edited-XMP (`crs:HasSettings`/`HasCrop`), and companion JPG/HEIF file. Supports sibling `RAW/` + `JPG/` folder pairing and opt-in orphan RAW cleanup.
- **`[2]` Sync star ratings to JPG** — Writes ratings from software databases or companion RAW / `.xmp` files back into matching JPG/HEIF files (visible in Explorer/Finder & albums), or into `.xmp` sidecars without touching JPG bytes.
- **`[3]` One-click Restore & Rollback** — Restores exact original JPG files and timestamps from `backups\`, restores individual or full batches of quarantined RAWs from `_ToDelete_Staging` (safely skipping overwrite collisions), or moves reviewed staging batches to Trash.
- **Fast Native RAW Preview & Interactive Lightbox** — Zero-subprocess embedded JPEG preview extraction (`.ARW`/`.CR2`/`.NEF`/`.DNG`/`.CR3`) with bounded LRU disk cache, justified gallery, folder chips, filename search, star/orphan filters, **A/B split compare** (`C` / Pin `P`), click/wheel 1:1 zoom (`Z`), async EXIF bar (`I`), and direct **`0–5` `.xmp` star rating** (auto-protecting `★1+` RAWs from cleanup).

## Supported Software & Boundaries

| Software / Workflow | Cleanup `[1]` | Sync to JPG `[2]` | Usage Notes &amp; Boundaries |
|---|---|---|---|
| **Adobe Lightroom Classic** | Supported | Supported | Reads `.lrcat` directly (even without `Ctrl+S`) plus `.xmp` sidecars. |
| **Capture One** | Supported | Supported | Reads `.cocatalogdb` / `.cosessiondb` plus synced `.xmp`. Close Capture One first for latest edits (`.cos` stores adjustments, not stars). |
| **PixCake (像素蛋糕)** | Supported (Local DB) | Supported (Local DB) | Reads local `project.db` stars &amp; pick flags across standard client install paths (skipping recycled shots). Cloud-only projects without local paths/exports are not visible. |
| **PixPretty (影像之匠)** | Supported (Local DB) | Supported (Local DB) | Reads local `projects_v4.db` stars (`1–5`) and pick flags (`flag_mark`), excluding deleted shots/projects. Cloud-only selections are not visible. |
| **Luminar Neo** | Supported | Supported | Reads `.luminarneo` catalog ratings &amp; favorite (`marker`) flags (excluding Trash). Close Luminar Neo before running so changes flush to disk. |
| **Adobe Bridge / Camera Raw / FastRawViewer / Photo Mechanic** | Supported | Supported | Reads standard `<name>.xmp` and embedded metadata automatically. |
| **digiKam / darktable / XnView MP / ACDSee** | Supported via `.xmp` / written metadata | Supported via `.xmp` / written metadata | Works when XMP sidecar writing / embedded metadata sync is enabled (including `PickLabel=3` accepted flags in digiKam/darktable); update files from catalog first if ratings stay cache-only. |
| **Sony Imaging Edge Desktop (IED) / Camera stars** | Supported (with export step) | Supported (with export step) | Reads camera-embedded Sony ratings in `.ARW`; if you rated inside IED on PC, run **File → Export Rating/Color Label to XMP** first. |
| **Magic Mirror 5 / 魔镜修图 5 (Haicaoyun)** | Not directly readable | Not directly readable | Uses an encrypted local database (`magic_mirror.realm`) for client jobs. Export culled outputs first or do initial star culling in LR / Bridge / PixCake / PixPretty before cleanup. |
| **Meitu Yunxiu (美图云修) / nEO iMAGING (光影魔术手)** | Only after standard metadata export | Only after standard metadata export | Keeps picks/edits in proprietary project or cloud storage without standard `.xmp`; export finished JPGs or use an XMP-capable culler before deleting RAWs. |
| **PixCheese (像素芝士) / Xiangxiangpai / OOTU** | Not cloud-readable | Not cloud-readable | Desktop tools handle upload/download/print queues while selections live in the cloud. Download or sync client selections before cleaning RAWs. |
| **Eagle / Billfish** | Only when linked in-place | — | If assets are copied into a separate library vault, ratings do not write back to your original shoot folder. |

## Safety First

- **Recycle Bin only**: Never permanently deletes files — everything goes to the Windows Recycle Bin.
- **Never deletes RAW-only or unreadable shots**: Photos without a companion JPG/HEIF and corrupted/locked files are protected automatically.
- **Preview before every change**: Shows per-folder counts, RAW formats, and the first 10 files (type `V` to view all), waiting for `Y` + Enter before making any change.
- **Cloud-sync friendly**: Automatically skips JPGs that already carry the same rating, preserves original file dates, stores backups in `backups\` (no `.jpg_original` clutter in photo folders), and offers `.xmp`-only mode so JPG files are never touched.
- **Smart filename matching**: Matches strictly by folder path + filename so duplicate camera names (`DSC00001.JPG`) across shoot dates never mix up.

## Quick Start

### Option A: Minimalist Desktop GUI (Cross-platform Windows / macOS)

Features 7 unified themes (`Auto`, `Minimal Daylight`, `Night Darkroom`, `Pure Mono Light`, `Pure Mono Dark`, `Fuji Classic`, `Warm Film`), drag-and-drop folders, justified native RAW thumbnail previews, live search & star/orphan filters, A/B compare Lightbox, direct `0–5` `.xmp` star rating, per-folder/per-file checks, quarantine staging & restore, and built-in ExifTool support.

**Keyboard shortcuts (Gallery & Lightbox):**
- `←/→/↑/↓` or `WASD` / `PageUp` / `PageDown`: Navigate photos
- `Space` / `X`: Toggle check state (selected for cleanup/sync)
- `Enter`: Open Lightbox inspector
- `0–5`: Write `.xmp` star rating (`1–5★` auto-protects RAW from cleanup)
- `Z`: Toggle 1:1 zoom (wheel zooms & pans) · `C`: A/B compare · `P`: Pin `B→A` · `I`: Toggle EXIF bar

1. **Download & Run (Zero setup)**:
   - Grab the latest build from [GitHub Releases](https://github.com/AlterDarkaling/lightroom-raw-toolkit/releases):
     - **Windows**: `LightroomRawToolkit-win-x64.zip` — extract and double-click **`LightroomRawToolkit.exe`** (ExifTool bundled!)
     - **macOS (Apple Silicon `arm64`)**: `LightroomRawToolkit-macos-arm64.dmg` — drag **`LightroomRawToolkit.app`** to Applications (ExifTool bundled). Because builds are currently unsigned/unnotarized, run once if Gatekeeper blocks launch:
       ```bash
       xattr -dr com.apple.quarantine /Applications/LightroomRawToolkit.app
       ```
2. **Or run from source (requires Python `3.10+`)**:
   ```bash
   pip install -r requirements-gui.txt
   ```
   - **Windows**: Double-click **`Start-GUI.bat`** (or drop a photo folder onto it)
   - **macOS**: Double-click **`Start-GUI.command`** (or run `python3 -m app.main`; `brew install exiftool` optional if not bundled)
   - Local packaging (requires `pip install pyinstaller`): `scripts\Build-WindowsGui.ps1` (Windows) / `bash scripts/build_macos_gui.sh` (macOS)
3. Click **Scan & Preview (Read-Only)**, review folder totals & thumbnails (double-click or press `Enter` for Lightbox), then confirm execution.

> **macOS note**: Lightroom, Capture One, camera/XMP metadata, and macOS Trash are first-class; PixCake, PixPretty, and Luminar Neo macOS local DB paths are marked experimental until verified on live macOS installs.
> **CLI parity note**: The Windows PowerShell CLI covers core cleanup/sync/JPG rollback workflows; GUI-only features (staging quarantine restore/purge, edited-XMP guard, color-label guard, sibling `RAW/`+`JPG/` pairing, and `0–5` rating) live in the Desktop GUI.

### Option B: Windows CLI Menu

**Requirements**: Windows 10 / 11 (ExifTool can be **auto-installed** on first launch; Python 3 or `sqlite3.exe` is used when reading desktop software databases).

1. Double-click **`Start-Toolkit.bat`** (or drag and drop any photo folder onto it).
2. If ExifTool is not installed yet, press Enter or `Y` when asked — it downloads and configures ExifTool into `tools\` automatically (or install via `winget install OliverBetz.ExifTool`).
3. Follow the menu (`[1]` Clean RAW, `[2]` Sync JPG stars, `[3]` Rollback backup, `[4]` Switch folder, `[L]` Switch English / 中文). Your last folder and language are remembered automatically.

## Supported RAW Formats

Sony (`.ARW`), Canon (`.CR2`, `.CR3`), Nikon (`.NEF`, `.NRW`), Fujifilm (`.RAF`), Olympus (`.ORF`), Panasonic (`.RW2`), Pentax (`.PEF`), Samsung (`.SRW`), DJI / Adobe (`.DNG`).

---

<details>
<summary>Advanced: CLI Usage &amp; Tests</summary>

```powershell
# Preview cleaning RAWs older than a date (dry-run, touches nothing)
.\scripts\Clean-RawToRecycleBin.ps1 -RootPath "D:\Photos\2026" -BeforeDate 2026-10-26 -DryRun

# Preview cleaning non-date folders by file modified date
.\scripts\Clean-RawToRecycleBin.ps1 -RootPath "D:\Photos\Misc" -UseFileDate -KeepRecentDays 60 -DryRun

# Sync star ratings from companion RAW/.xmp files only (works with no catalog DB)
.\scripts\Restore-RatingToJpg.ps1 -JpgRoot "D:\Photos\2026" -RatingSource files -DryRun

# Preview restoring JPG stars for the last 30 days or a single subfolder
.\scripts\Restore-RatingToJpg.ps1 -JpgRoot "D:\Photos\2026" -RecentDays 30 -DryRun
.\scripts\Restore-RatingToJpg.ps1 -JpgRoot "D:\Photos\2026" -SubFolder "2026-11-22"

# Write .xmp sidecars only without modifying JPG files
.\scripts\Restore-RatingToJpg.ps1 -JpgRoot "D:\Photos\2026" -SidecarOnly

# Roll back from a centralized backup folder
.\scripts\Rollback-JpgBackup.ps1

# Run Python GUI unit & smoke tests (headless)
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests_py -v

# Run isolated PowerShell self-tests (creates temporary files only in %TEMP%)
powershell -NoProfile -ExecutionPolicy Bypass -File .\tests\Run-Tests.ps1
```

</details>

## License

[MIT](LICENSE) · See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for bundled component notices (Qt6 LGPLv3, ExifTool, Strawberry Perl GPLv3, Pillow, Send2Trash).
