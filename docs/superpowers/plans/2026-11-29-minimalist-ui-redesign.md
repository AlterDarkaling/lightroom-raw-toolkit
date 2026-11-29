# Minimalist Raycast / Apple Photos UI Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Redesign the entire PySide6 desktop GUI into a cohesive, border-free minimalist photography tool (Raycast / Apple Photos aesthetic) with ONE unified theme selector replacing the split mode+accent modules.

**Architecture:** Unify `ThemeMode` + `ThemeAccent` into a single curated `THEME_PRESETS` registry persisted under `Theme` (with automatic migration for legacy `config.local.json`), eliminate nested `1px` box borders via tonal canvas/sidebar layering (`#F5F5F7`/`#FFFFFF` daylight, `#17171A`/`#101012` darkroom) + `1px` hairlines, replace `QTabWidget` frames with a pill segmented switcher + `QStackedWidget`, convert bracketed DB tags into rounded status capsules, and clip thumbnail images to smooth rounded photo tiles with click-to-toggle + double-click Lightbox. **Do not build or push until the user reviews rendered screenshots and approves.**

**Tech Stack:** Python 3.11, PySide6, Pillow, PyInstaller (deferred until approved)

**Spec:** `ui_redesign_spec.md` (conversation artifact)

---

### Task 1: Unified Theme System & Config Migration
- **Files:** `app/core/config.py`, `app/core/i18n.py`, `app/ui/theme.py`, `tests_py/test_theme.py`, `tests_py/test_platform_and_config.py`
- Update tests to verify `VALID_THEMES = ("auto", "daylight", "darkroom", "mono_light", "mono_dark", "fuji", "kodak")`, legacy `ThemeMode`/`ThemeAccent` migration, and unified `build_theme(theme_id, system_polarity)`.
- Implement tonal minimalist QSS without heavy nested card/tab borders, hairline dividers, and `make_theme_swatch_icon`.

### Task 2: Single-Control Header & Pill DB Badges
- **Files:** `app/ui/header_bar.py`, `app/ui/main_window.py`, `tests_py/test_icons_and_ui_modules.py`, `tests_py/test_ui_smoke.py`
- Replace `cmb_theme_mode` + `cmb_theme_accent` with one unified `cmb_theme` selector displaying dual-tone theme swatch icons.
- Render detected catalog statuses as clean rounded status capsules (deduplicating identical labels and removing `[Bracket]` debug syntax).

### Task 3: Borderless Sidebar, Segmented Mode Switcher & Workflow Tabs
- **Files:** `app/ui/main_window.py`, `app/ui/tab_clean.py`, `app/ui/tab_sync.py`, `app/ui/tab_rollback.py`, `app/ui/advanced_drawer.py`
- Replace `QTabWidget` box frame with a pill segmented bar (`SegmentedModeBar` + stacked pages) and remove boxed `SectionCard` borders in favor of open whitespace + subtle `1px` hairline separators.

### Task 4: Rounded Photo-Tile Contact Sheet & Canvas Polish
- **Files:** `app/ui/preview_panel.py`, `app/ui/widgets.py`
- Clip rendered photo thumbnails to smooth rounded rects (`QPainterPath`), highlight selected tiles with focal ring + corner badge dot, dim unselected tiles to `0.42`, and refine `SummaryPill` + `folder_table` spacing.

### Task 5: Test Suites, Light/Dark Audit Screenshots & Visual Approval Gate
- Run `py -3.11 -m unittest discover -s tests_py -v`, `--offline-self-test`, `tests\Run-Tests.ps1`, render fresh `Daylight`, `Darkroom`, `银盐暗夜`, and `富士胶片` PNGs for visual subagent verification and user preview **before** any build or push.
