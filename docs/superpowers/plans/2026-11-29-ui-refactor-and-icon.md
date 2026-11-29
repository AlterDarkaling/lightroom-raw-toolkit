# UI Modular Refactor & App Icon Plan

1. **Task 1 (Icons & Assets + Tests)**:
   - Add icon & UI module tests in `tests_py/test_icons_and_ui_modules.py`.
   - Create `app/ui/icons.py` generator + loader and emit `app/assets/app_icon.svg`, `app/assets/app_icon.png`, `app/assets/app_icon.ico` cleanly (16..256px layers).
   - Verify multi-size `.ico` integrity via Pillow and `QIcon` non-null checks in Qt offscreen mode.

2. **Task 2 (Workflow Protocol & Isolated Tab Modules)**:
   - Create `app/ui/workflows.py` (shared `PreviewGroupRow`, `PreviewItemRow`, `PreviewSnapshot`, `LightboxInfo`, `ExecuteRequest`, `WorkflowTab` base/protocol).
   - Create `app/ui/tab_clean.py`, `app/ui/tab_sync.py`, `app/ui/tab_rollback.py`, `app/ui/advanced_drawer.py`.

3. **Task 3 (HeaderBar & Unified PreviewPanel)**:
   - Create `app/ui/header_bar.py` (two-tier Brand + Workspace header with app icon badge, theme/accent/lang controls, folder drop input, DB chips, ExifTool capsule).
   - Create `app/ui/preview_panel.py` (snapshot-driven folder table, segmented Grid/List toggle, viewport-lazy `ThumbGrid`, detail table, in-place check-state refresh, `LightboxDialog`).

4. **Task 4 (Thin `MainWindow`, `app/main.py` Icon Wiring & Full Verification)**:
   - Refactor `app/ui/main_window.py` to ~300 lines coordinating Header, Tabs, AdvancedDrawer, PreviewPanel, TaskWorker, Lock/Stale guards, and OS Theme tracking.
   - Wire `app.setWindowIcon(load_app_icon())` in `app/main.py`.
   - Verify header width geometry fits cleanly within `1160px` in BOTH `zh` and `en`, run full `tests_py` + `--offline-self-test` + `Run-Tests.ps1` + BOM/Privacy scans.
