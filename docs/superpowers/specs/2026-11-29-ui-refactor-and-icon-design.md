# UI Modular Refactor & Darkroom Shutter Star Icon Design

**Goal:** Refactor the 1,530-line `MainWindow` monolith into cohesive deep UI modules with a two-tier studio header, eliminate duplicated 3-tab branching, and craft a sharp multi-resolution Darkroom Shutter Star application icon (`SVG` + `PNG` + `ICO`).

## 1. Two-Tier Header & Module Decomposition (`app/ui/`)

```
MainWindow (~300 lines, thin coordinator)
├── HeaderBar (app/ui/header_bar.py)
│   ├── Row 1 (Brand & Studio Controls): Icon + App Title | Theme Mode + Accent Swatch + Language
│   ├── Row 2 (Workspace Bar): Photo Folder DropInput + Browse + Refresh DBs + Install ExifTool
│   └── Row 3 (Environment Strip): DB Status Chips + ExifTool Capsule Badge
├── Workflow Tabs (clean WorkflowTab interface in app/ui/workflows.py)
│   ├── CleanTab (app/ui/tab_clean.py)
│   ├── SyncTab (app/ui/tab_sync.py)
│   └── RollbackTab (app/ui/tab_rollback.py)
├── AdvancedDrawer (app/ui/advanced_drawer.py)
└── PreviewPanel (app/ui/preview_panel.py)
    ├── SummaryCard + WarningsBanner
    ├── Folder Summary Table (group checkmarks)
    └── View Segmented Bar + Viewport-Lazy ThumbGrid + Detail Table + LightboxDialog
```

## 2. Clean Workflow Seam (`WorkflowTab`)
Each tab implements one protocol (`build_scan_job`, `apply_scan_result`, `build_preview_snapshot`, `toggle_group_check`, `toggle_item_check`, `set_all_checked`, `inspect_item`, `build_execute_request`, `retranslate`, `stale`), removing all `if tab == 0 / elif tab == 1 / else` duplication from `MainWindow` and `PreviewPanel`.

## 3. Darkroom Shutter Star Icon (`app/ui/icons.py` + `app/assets/`)
- Vector geometry: Charcoal rounded squircle (`#18181B`, subtle inner rim `#3F3F46`), 6-blade geometric shutter iris ring, crisp studio-white 4-point star center (`#F8FAFC`).
- Assets committed under `app/assets/`:
  - `app_icon.svg` (canonical scalable vector)
  - `app_icon.png` (512x512 master raster)
  - `app_icon.ico` (Windows multi-size 16/24/32/48/64/128/256px)
- Loaded onto `QApplication` (`app/main.py`), `MainWindow`, and `HeaderBar` brand badge cleanly via `app/ui/icons.py`.
