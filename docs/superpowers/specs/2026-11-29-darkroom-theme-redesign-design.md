# Modern Darkroom UI & Theme System Design

**Goal:** Upgrade the PySide6 desktop interface to a cohesive Modern Darkroom Studio aesthetic with built-in monochrome (`mono`: Light/Dark) plus 5 photography-friendly accent colors (`cobalt`, `emerald`, `amber`, `violet`, `coral`), and automatic OS light/dark theme switching (`auto`).

## 1. Visual System & Tokens (`app/ui/theme.py`)
- **Polarities:**
  - `light`: Studio matboard canvas (`#F2F2F4`), pure surface (`#FFFFFF`), elevated neutral (`#E8E8EE`), ink (`#141417`), muted ink (`#5E5E68`), hairline border (`#D8D8DF`).
  - `dark`: Neutral chroma-free darkroom charcoal (`#121215`) so color judgment on thumbnails stays accurate, elevated cards (`#1B1B1F`), control wells (`#232329`), ink (`#F1F1F3`), muted ink (`#94949F`), border (`#2C2C34`).
- **6 Built-in Accents:**
  - `mono` (Pure Monochrome: `#18181B` on white in Light; `#ECECEF` with `#121215` dark ink in Dark)
  - `cobalt` (`#2563EB` Light / `#4F86F7` Dark)
  - `emerald` (`#059669` Light / `#34D399` Dark)
  - `amber` (`#B45309` Light / `#F59E0B` Dark)
  - `violet` (`#6D28D9` Light / `#A78BFA` Dark)
  - `coral` (`#E11D48` Light / `#FB7185` Dark)

## 2. Auto OS Theme Detection & Live Switching
- `detect_system_polarity()`: uses Qt `QGuiApplication.styleHints().colorScheme()` (`Qt.ColorScheme.Dark` / `Light`) and falls back on Windows to `HKCU\...\Personalize\AppsUseLightTheme` when Qt reports `Unknown`.
- `MainWindow` connects `QGuiApplication.styleHints().colorSchemeChanged` to re-apply QSS immediately whenever Windows or macOS switches between Light and Dark while `theme_mode == 'auto'`.

## 3. UI Polish (`app/ui/main_window.py` & `app/ui/widgets.py`)
- Segmented pill tabs and attached View Grid / Detail List toggle pair.
- Color-dot swatches in Accent selector, Mode selector (`Auto` / `Light` / `Dark`) in header.
- Photo card grid spacing, rounded cards with accent selection ring, clean `QTableWidget` headers, dynamic `QSS` status/warning styling (zero hardcoded light-only inline colors), and themed `LightboxDialog`.
- Preference persistence in `config.local.json`: `ThemeMode` (`auto` default) and `ThemeAccent` (`mono` default) alongside `LastRoot` and `Lang`.
