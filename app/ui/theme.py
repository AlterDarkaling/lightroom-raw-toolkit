from __future__ import annotations

import sys
from dataclasses import dataclass
from string import Template

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPen, QPixmap


def compute_initial_window_size(avail: QRect | None, platform_name: str) -> tuple[int, int]:
    """Compute screen-safe initial window dimensions across DPI scales and displays."""
    if platform_name == "offscreen" or avail is None or avail.width() <= 0 or avail.height() <= 0:
        return (1180, 760)
    if avail.width() >= 1260 and avail.height() >= 820:
        w = min(1320, max(1180, int(avail.width() * 0.78)))
        h = min(840, max(760, int(avail.height() * 0.84)))
        return (w, h)
    w = min(1180, max(760, int(avail.width() * 0.94)))
    h = min(760, max(540, int(avail.height() * 0.90)))
    return (w, h)


def apply_responsive_window_geometry(window, gui_app) -> None:
    """Apply cross-screen initial size and safe minimum bounds on any display/DPI."""
    screen = gui_app.primaryScreen() if isinstance(gui_app, QGuiApplication) else None
    avail = screen.availableGeometry() if screen is not None else None
    plat = gui_app.platformName() if isinstance(gui_app, QGuiApplication) else ""
    init_w, init_h = compute_initial_window_size(avail, plat)
    window.resize(init_w, init_h)
    if avail is not None and avail.width() > 0 and avail.height() > 0 and plat != "offscreen":
        window.setMinimumSize(min(840, max(680, avail.width() - 60)), min(560, max(480, avail.height() - 60)))
    else:
        window.setMinimumSize(840, 560)

from app.ui import icons

THEME_IDS = ("auto", "daylight", "darkroom", "mono_light", "mono_dark", "fuji", "kodak")

THEME_LABELS: dict[str, str] = {
    "auto": "ThemeAuto",
    "daylight": "ThemeDaylight",
    "darkroom": "ThemeDarkroom",
    "mono_light": "ThemeMonoLight",
    "mono_dark": "ThemeMonoDark",
    "fuji": "ThemeFuji",
    "kodak": "ThemeKodak",
}

_CONCRETE_THEMES: dict[str, dict[str, str]] = {
    "daylight": {
        "polarity": "light",
        "bg_canvas": "#FFFFFF",
        "bg_sidebar": "#F5F5F7",
        "bg_surface": "#FFFFFF",
        "bg_elevated": "#E9E9EE",
        "bg_input": "#FFFFFF",
        "bg_table_alt": "#F9F9FB",
        "thumb_card_bg": "#F7F7FA",
        "hairline": "#E5E5EA",
        "hairline_strong": "#C7C7D1",
        "text_primary": "#141416",
        "text_muted": "#6E6E76",
        "text_disabled": "#9D9DA6",
        "accent": "#2563EB",
        "accent_hover": "#1D4ED8",
        "accent_fg": "#FFFFFF",
        "accent_soft_bg": "rgba(37, 99, 235, 0.10)",
        "accent_disabled_bg": "#BFDBFE",
        "danger": "#DC2626",
        "danger_hover": "#B91C1C",
        "danger_fg": "#FFFFFF",
        "danger_disabled_bg": "#F3E8E8",
        "danger_disabled_fg": "#B88B8B",
        "ok_fg": "#15803D",
        "ok_bg": "#EAF7EF",
        "err_fg": "#B91C1C",
        "lock_bg": "#FEF2F2",
        "lock_fg": "#991B1B",
        "lock_border": "#FECACA",
        "stale_bg": "#FFFBEB",
        "stale_fg": "#92400E",
        "stale_border": "#FDE68A",
        "warn_bg": "#FFFBEB",
        "warn_fg": "#854D0E",
        "warn_border": "#FDE68A",
        "lightbox_frame_bg": "#18181B",
    },
    "darkroom": {
        "polarity": "dark",
        "bg_canvas": "#101012",
        "bg_sidebar": "#17171A",
        "bg_surface": "#1F1F24",
        "bg_elevated": "#27272D",
        "bg_input": "#151518",
        "bg_table_alt": "#141418",
        "thumb_card_bg": "#18181C",
        "hairline": "#26262C",
        "hairline_strong": "#3E3E47",
        "text_primary": "#F4F4F6",
        "text_muted": "#9898A2",
        "text_disabled": "#767684",
        "accent": "#5E9BFF",
        "accent_hover": "#7BADFF",
        "accent_fg": "#0C1526",
        "accent_soft_bg": "rgba(94, 155, 255, 0.16)",
        "accent_disabled_bg": "#1F3557",
        "danger": "#EF4444",
        "danger_hover": "#F87171",
        "danger_fg": "#FFFFFF",
        "danger_disabled_bg": "#2E1A1D",
        "danger_disabled_fg": "#916268",
        "ok_fg": "#4ADE80",
        "ok_bg": "#14291D",
        "err_fg": "#F87171",
        "lock_bg": "#2B1417",
        "lock_fg": "#FCA5A5",
        "lock_border": "#7F1D1D",
        "stale_bg": "#282010",
        "stale_fg": "#FCD34D",
        "stale_border": "#78350F",
        "warn_bg": "#211E16",
        "warn_fg": "#E5C07B",
        "warn_border": "#4A3B1E",
        "lightbox_frame_bg": "#0A0A0C",
    },
    "mono_light": {
        "polarity": "light",
        "bg_canvas": "#FFFFFF",
        "bg_sidebar": "#F4F4F5",
        "bg_surface": "#FFFFFF",
        "bg_elevated": "#E4E4E7",
        "bg_input": "#FFFFFF",
        "bg_table_alt": "#FAFAFA",
        "thumb_card_bg": "#F4F4F5",
        "hairline": "#E4E4E7",
        "hairline_strong": "#C4C4CC",
        "text_primary": "#111113",
        "text_muted": "#66666E",
        "text_disabled": "#9D9DA6",
        "accent": "#18181B",
        "accent_hover": "#27272A",
        "accent_fg": "#FFFFFF",
        "accent_soft_bg": "rgba(24, 24, 27, 0.08)",
        "accent_disabled_bg": "#D4D4D8",
        "danger": "#DC2626",
        "danger_hover": "#B91C1C",
        "danger_fg": "#FFFFFF",
        "danger_disabled_bg": "#ECECEE",
        "danger_disabled_fg": "#A1A1AA",
        "ok_fg": "#15803D",
        "ok_bg": "#EAF7EF",
        "err_fg": "#B91C1C",
        "lock_bg": "#FEF2F2",
        "lock_fg": "#991B1B",
        "lock_border": "#FECACA",
        "stale_bg": "#FFFBEB",
        "stale_fg": "#92400E",
        "stale_border": "#FDE68A",
        "warn_bg": "#FFFBEB",
        "warn_fg": "#854D0E",
        "warn_border": "#FDE68A",
        "lightbox_frame_bg": "#18181B",
    },
    "mono_dark": {
        "polarity": "dark",
        "bg_canvas": "#0E0E10",
        "bg_sidebar": "#161619",
        "bg_surface": "#1F1F23",
        "bg_elevated": "#27272C",
        "bg_input": "#141417",
        "bg_table_alt": "#131316",
        "thumb_card_bg": "#17171B",
        "hairline": "#25252B",
        "hairline_strong": "#3F3F47",
        "text_primary": "#FAFAFA",
        "text_muted": "#9A9AA4",
        "text_disabled": "#777784",
        "accent": "#F4F4F5",
        "accent_hover": "#FFFFFF",
        "accent_fg": "#111113",
        "accent_soft_bg": "rgba(244, 244, 245, 0.14)",
        "accent_disabled_bg": "#3A3A42",
        "danger": "#EF4444",
        "danger_hover": "#F87171",
        "danger_fg": "#FFFFFF",
        "danger_disabled_bg": "#2B191C",
        "danger_disabled_fg": "#8F5E64",
        "ok_fg": "#4ADE80",
        "ok_bg": "#14291D",
        "err_fg": "#F87171",
        "lock_bg": "#2B1417",
        "lock_fg": "#FCA5A5",
        "lock_border": "#7F1D1D",
        "stale_bg": "#282010",
        "stale_fg": "#FCD34D",
        "stale_border": "#78350F",
        "warn_bg": "#201E17",
        "warn_fg": "#E5C07B",
        "warn_border": "#4A3B1E",
        "lightbox_frame_bg": "#08080A",
    },
    "fuji": {
        "polarity": "light",
        "bg_canvas": "#F7F8F7",
        "bg_sidebar": "#ECEFED",
        "bg_surface": "#FFFFFF",
        "bg_elevated": "#DFE4E0",
        "bg_input": "#FFFFFF",
        "bg_table_alt": "#F1F3F1",
        "thumb_card_bg": "#EFF2F0",
        "hairline": "#DCE1DD",
        "hairline_strong": "#BBC4BD",
        "text_primary": "#161B18",
        "text_muted": "#5C6860",
        "text_disabled": "#8F9C93",
        "accent": "#1F7A5C",
        "accent_hover": "#176148",
        "accent_fg": "#FFFFFF",
        "accent_soft_bg": "rgba(31, 122, 92, 0.11)",
        "accent_disabled_bg": "#C2DCD2",
        "danger": "#C83232",
        "danger_hover": "#A82424",
        "danger_fg": "#FFFFFF",
        "danger_disabled_bg": "#E6E8E6",
        "danger_disabled_fg": "#9CA69E",
        "ok_fg": "#1B6E4B",
        "ok_bg": "#E1EFE8",
        "err_fg": "#B91C1C",
        "lock_bg": "#FEF2F2",
        "lock_fg": "#991B1B",
        "lock_border": "#FECACA",
        "stale_bg": "#FFFBEB",
        "stale_fg": "#92400E",
        "stale_border": "#FDE68A",
        "warn_bg": "#FFFBEB",
        "warn_fg": "#854D0E",
        "warn_border": "#FDE68A",
        "lightbox_frame_bg": "#151917",
    },
    "kodak": {
        "polarity": "dark",
        "bg_canvas": "#141210",
        "bg_sidebar": "#1B1815",
        "bg_surface": "#24201C",
        "bg_elevated": "#2D2823",
        "bg_input": "#181512",
        "bg_table_alt": "#181512",
        "thumb_card_bg": "#1C1915",
        "hairline": "#2D2823",
        "hairline_strong": "#473F37",
        "text_primary": "#F5EFE6",
        "text_muted": "#A69B8D",
        "text_disabled": "#7C7368",
        "accent": "#E59A3C",
        "accent_hover": "#F2AE57",
        "accent_fg": "#1C1306",
        "accent_soft_bg": "rgba(229, 154, 60, 0.17)",
        "accent_disabled_bg": "#4F3819",
        "danger": "#E05252",
        "danger_hover": "#F06B6B",
        "danger_fg": "#FFFFFF",
        "danger_disabled_bg": "#311E1D",
        "danger_disabled_fg": "#946A68",
        "ok_fg": "#6EE7B7",
        "ok_bg": "#192B21",
        "err_fg": "#FCA5A5",
        "lock_bg": "#2B1417",
        "lock_fg": "#FCA5A5",
        "lock_border": "#7F1D1D",
        "stale_bg": "#2B2212",
        "stale_fg": "#FCD34D",
        "stale_border": "#78350F",
        "warn_bg": "#241E14",
        "warn_fg": "#E5C07B",
        "warn_border": "#524020",
        "lightbox_frame_bg": "#0C0B0A",
    },
}


@dataclass(frozen=True)
class ThemeSpec:
    theme_id: str      # selected preset id (may be 'auto')
    resolved_id: str   # concrete palette id ('daylight', 'darkroom', ...)
    polarity: str      # 'light' or 'dark'
    bg_canvas: str
    bg_sidebar: str
    bg_surface: str
    bg_elevated: str
    bg_input: str
    bg_table_alt: str
    thumb_card_bg: str
    hairline: str
    hairline_strong: str
    text_primary: str
    text_muted: str
    text_disabled: str
    accent: str
    accent_hover: str
    accent_fg: str
    accent_soft_bg: str
    accent_disabled_bg: str
    danger: str
    danger_hover: str
    danger_fg: str
    danger_disabled_bg: str
    danger_disabled_fg: str
    ok_fg: str
    ok_bg: str
    err_fg: str
    lock_bg: str
    lock_fg: str
    lock_border: str
    stale_bg: str
    stale_fg: str
    stale_border: str
    warn_bg: str
    warn_fg: str
    warn_border: str
    lightbox_frame_bg: str
    arrow_down_url: str
    arrow_up_url: str
    check_url: str


def polarity_from_qt_scheme(scheme: Qt.ColorScheme) -> str | None:
    if scheme == Qt.ColorScheme.Dark:
        return "dark"
    if scheme == Qt.ColorScheme.Light:
        return "light"
    return None


def detect_system_polarity() -> str:
    """Detect OS light/dark polarity across Windows and macOS cleanly."""
    app = QGuiApplication.instance()
    if isinstance(app, QGuiApplication):
        try:
            mapped = polarity_from_qt_scheme(app.styleHints().colorScheme())
            if mapped:
                return mapped
        except Exception:
            pass
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return "light" if int(val) == 1 else "dark"
        except Exception:
            pass
    return "light"


def resolve_theme_id(theme_id: str, system_polarity: str | None = None) -> str:
    tid = (theme_id or "auto").lower()
    if tid in _CONCRETE_THEMES:
        return tid
    pol = system_polarity if system_polarity in ("light", "dark") else detect_system_polarity()
    return "darkroom" if pol == "dark" else "daylight"


def build_theme_spec(theme_id: str = "auto", system_polarity: str | None = None) -> ThemeSpec:
    raw_id = theme_id if theme_id in THEME_IDS else "auto"
    resolved_id = resolve_theme_id(raw_id, system_polarity=system_polarity)
    pal = _CONCRETE_THEMES[resolved_id]
    pol = pal["polarity"]

    arrow_down = icons.resolve_ui_asset_url(
        "ui_chevron_down_light.png" if pol == "dark" else "ui_chevron_down_dark.png"
    )
    arrow_up = icons.resolve_ui_asset_url(
        "ui_chevron_up_light.png" if pol == "dark" else "ui_chevron_up_dark.png"
    )
    check_file = "ui_check_white.png" if pal["accent_fg"].upper() == "#FFFFFF" else "ui_check_dark.png"

    return ThemeSpec(
        theme_id=raw_id,
        resolved_id=resolved_id,
        polarity=pol,
        bg_canvas=pal["bg_canvas"],
        bg_sidebar=pal["bg_sidebar"],
        bg_surface=pal["bg_surface"],
        bg_elevated=pal["bg_elevated"],
        bg_input=pal["bg_input"],
        bg_table_alt=pal["bg_table_alt"],
        thumb_card_bg=pal["thumb_card_bg"],
        hairline=pal["hairline"],
        hairline_strong=pal["hairline_strong"],
        text_primary=pal["text_primary"],
        text_muted=pal["text_muted"],
        text_disabled=pal["text_disabled"],
        accent=pal["accent"],
        accent_hover=pal["accent_hover"],
        accent_fg=pal["accent_fg"],
        accent_soft_bg=pal["accent_soft_bg"],
        accent_disabled_bg=pal["accent_disabled_bg"],
        danger=pal["danger"],
        danger_hover=pal["danger_hover"],
        danger_fg=pal["danger_fg"],
        danger_disabled_bg=pal["danger_disabled_bg"],
        danger_disabled_fg=pal["danger_disabled_fg"],
        ok_fg=pal["ok_fg"],
        ok_bg=pal["ok_bg"],
        err_fg=pal["err_fg"],
        lock_bg=pal["lock_bg"],
        lock_fg=pal["lock_fg"],
        lock_border=pal["lock_border"],
        stale_bg=pal["stale_bg"],
        stale_fg=pal["stale_fg"],
        stale_border=pal["stale_border"],
        warn_bg=pal["warn_bg"],
        warn_fg=pal["warn_fg"],
        warn_border=pal["warn_border"],
        lightbox_frame_bg=pal["lightbox_frame_bg"],
        arrow_down_url=arrow_down,
        arrow_up_url=arrow_up,
        check_url=icons.resolve_ui_asset_url(check_file),
    )


_QSS_TEMPLATE = Template("""
* {
    font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
}
QMainWindow, QDialog {
    background-color: $bg_canvas;
    color: $text_primary;
}
QWidget {
    color: $text_primary;
}
QWidget#CentralRoot {
    background-color: $bg_canvas;
}
QFrame#TopBar {
    background-color: $bg_sidebar;
    border: none;
    border-bottom: 1px solid $hairline;
}
QFrame#SidebarRail {
    background-color: $bg_sidebar;
    border: none;
    border-right: 1px solid $hairline;
}
QWidget#PhotoCanvas {
    background-color: $bg_canvas;
}
QFrame#CanvasFooter {
    background-color: $bg_canvas;
    border: none;
    border-top: 1px solid $hairline;
}
QFrame#Hairline {
    background-color: $hairline;
    border: none;
    min-height: 1px;
    max-height: 1px;
}
QLabel {
    background-color: transparent;
    color: $text_primary;
}
QLabel#BrandTitle {
    font-size: 14px;
    font-weight: 700;
    color: $text_primary;
    letter-spacing: -0.2px;
}
QLabel#MutedLabel {
    color: $text_muted;
    font-size: 12px;
}
QLabel#SwitchSub {
    color: $text_muted;
    font-size: 11px;
}
QLabel#StatBig {
    color: $text_primary;
    font-size: 14px;
    font-weight: 700;
}
QScrollArea#FolderScroll, QWidget#FolderStripHost {
    background-color: $bg_canvas;
    border: none;
}
QScrollArea#SidebarScroll, QWidget#SidebarScrollHost {
    background-color: $bg_sidebar;
    border: none;
}
QToolTip {
    background-color: $bg_surface;
    color: $text_primary;
    border: 1px solid $hairline_strong;
    border-radius: 6px;
    padding: 6px 9px;
    font-size: 12px;
}
QToolButton#InfoTipBadge {
    border-radius: 8px;
    border: 1px solid $hairline_strong;
    background-color: $bg_elevated;
    color: $text_muted;
    font-size: 10px;
    font-weight: 700;
    padding: 0px;
}
QToolButton#InfoTipBadge:hover {
    border-color: $accent;
    color: $accent;
}
QFrame#FolderPill {
    background-color: $bg_surface;
    border: 1px solid $hairline;
    border-radius: 8px;
}
QFrame#FolderPill:hover {
    border-color: $hairline_strong;
}
QLineEdit#PillInput {
    background-color: transparent;
    border: none;
    padding: 3px 4px;
    min-height: 20px;
    color: $text_primary;
    font-weight: 500;
}
QPushButton#PillMiniBtn {
    background-color: $bg_elevated;
    color: $text_muted;
    border: none;
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 500;
}
QPushButton#PillMiniBtn:hover {
    color: $text_primary;
}
QToolButton#StatusCapsule {
    border-radius: 13px;
    padding: 4px 12px;
    font-size: 12px;
    font-weight: 600;
    border: 1px solid transparent;
    background-color: $bg_elevated;
    color: $text_muted;
}
QToolButton#StatusCapsule[state="ok"] {
    background-color: $ok_bg;
    color: $ok_fg;
}
QToolButton#StatusCapsule[state="locked"] {
    background-color: $lock_bg;
    color: $lock_fg;
    border-color: $lock_border;
}
QToolButton#StatusCapsule[state="err"] {
    background-color: $lock_bg;
    color: $err_fg;
    border-color: $lock_border;
}
QToolButton#StatusCapsule::menu-indicator {
    image: none;
    width: 0px;
}
QMenu {
    background-color: $bg_surface;
    color: $text_primary;
    border: 1px solid $hairline_strong;
    border-radius: 10px;
    padding: 5px;
}
QMenu::item {
    padding: 6px 12px;
    border-radius: 6px;
}
QMenu::item:selected {
    background-color: $accent_soft_bg;
}
QFrame#OptBlock {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
}
QFrame#OptBlock[active="true"] {
    background-color: $bg_surface;
    border: 1px solid $hairline;
}
QPushButton#FolderChip {
    background-color: $bg_sidebar;
    color: $text_primary;
    border: 1px solid $hairline_strong;
    border-radius: 8px;
    padding: 5px 14px;
    min-height: 18px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#FolderChip:hover {
    border-color: $hairline_strong;
}
QPushButton#FolderChip:checked {
    background-color: $accent_soft_bg;
    border-color: $accent;
    color: $text_primary;
    font-weight: 600;
}
QFrame#FloatingDock {
    background-color: $bg_surface;
    border: 1px solid $hairline_strong;
    border-radius: 13px;
}
QSlider::groove:horizontal {
    height: 4px;
    background: $bg_elevated;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
    background: $accent;
}
QLabel#SectionTitle {
    font-size: 12px;
    font-weight: 700;
    color: $text_muted;
    padding-bottom: 2px;
}
QLabel#DbPill {
    font-size: 11px;
    font-weight: 600;
    padding: 3px 9px;
    border-radius: 10px;
    background-color: $bg_elevated;
    color: $text_muted;
}
QLabel#DbPill[state="ok"] {
    background-color: $ok_bg;
    color: $ok_fg;
}
QLabel#DbPill[state="locked"] {
    background-color: $lock_bg;
    color: $lock_fg;
}
QLabel#DbPill[state="warn"] {
    background-color: $warn_bg;
    color: $warn_fg;
}
QLabel#ExifStatus {
    font-size: 11px;
    font-weight: 600;
    padding: 3px 10px;
    border-radius: 10px;
    background-color: $bg_elevated;
    color: $text_muted;
}
QLabel#ExifStatus[ok="true"] {
    background-color: $ok_bg;
    color: $ok_fg;
}
QLabel#ExifStatus[ok="false"] {
    background-color: $lock_bg;
    color: $err_fg;
}
QLineEdit, QSpinBox, QDateEdit, QComboBox {
    background-color: $bg_input;
    color: $text_primary;
    border: 1px solid $hairline;
    border-radius: 8px;
    padding: 4px 10px;
    min-height: 20px;
    selection-background-color: $accent;
    selection-color: $accent_fg;
}
QComboBox {
    background-color: $bg_surface;
    border: 1px solid $hairline;
    padding: 5px 28px 5px 10px;
    font-weight: 500;
}
QComboBox:hover, QSpinBox:hover, QDateEdit:hover {
    border-color: $hairline_strong;
}
QComboBox:hover {
    background-color: $bg_elevated;
}
QSpinBox, QDateEdit {
    background-color: $bg_canvas;
    padding: 3px 24px 3px 10px;
    font-weight: 500;
    border-radius: 7px;
}
QLineEdit:focus, QSpinBox:focus, QDateEdit:focus, QComboBox:focus {
    border: 1px solid $accent;
}
QDateEdit::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 22px;
    border: none;
    background: transparent;
}
QDateEdit::drop-down:hover {
    background-color: $accent_soft_bg;
    border-radius: 5px;
}
QDateEdit::down-arrow {
    image: url($arrow_down_url);
    width: 11px;
    height: 11px;
}
QSpinBox::up-button {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 18px;
    height: 12px;
    border: none;
    background: transparent;
    border-radius: 4px;
}
QSpinBox::down-button {
    subcontrol-origin: padding;
    subcontrol-position: bottom right;
    width: 18px;
    height: 12px;
    border: none;
    background: transparent;
    border-radius: 4px;
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {
    background-color: $accent_soft_bg;
}
QSpinBox::up-arrow {
    image: url($arrow_up_url);
    width: 9px;
    height: 9px;
}
QSpinBox::down-arrow {
    image: url($arrow_down_url);
    width: 9px;
    height: 9px;
}
QFrame#DatePickerBtn {
    background-color: $bg_canvas;
    border: 1px solid $hairline;
    border-radius: 7px;
    min-height: 26px;
}
QFrame#DatePickerBtn:hover {
    border-color: $hairline_strong;
    background-color: $bg_elevated;
}
QFrame#CalendarPopup {
    background-color: $bg_surface;
    border: 1px solid $hairline_strong;
    border-radius: 12px;
}
QLabel#CalendarMonthTitle {
    font-size: 13px;
    font-weight: 700;
    color: $text_primary;
}
QLabel#CalendarWeekday {
    font-size: 11px;
    font-weight: 600;
    color: $text_muted;
}
QToolButton#CalendarNavBtn {
    background-color: transparent;
    border: none;
    border-radius: 7px;
    color: $text_muted;
    font-size: 13px;
    font-weight: 600;
}
QToolButton#CalendarNavBtn:hover {
    background-color: $bg_elevated;
    color: $text_primary;
}
QPushButton#CalendarDayBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    color: $text_primary;
    font-size: 12px;
    font-weight: 500;
    padding: 0px;
}
QPushButton#CalendarDayBtn:hover {
    background-color: $bg_elevated;
}
QPushButton#CalendarDayBtn[other_month="true"] {
    color: $text_disabled;
}
QPushButton#CalendarDayBtn[today="true"] {
    border: 1px solid $accent;
    font-weight: 700;
}
QPushButton#CalendarDayBtn[selected="true"] {
    background-color: $accent;
    color: $accent_fg;
    border-color: $accent;
    font-weight: 700;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    border: none;
    width: 24px;
    background: transparent;
}
QComboBox::down-arrow {
    image: url($arrow_down_url);
    width: 11px;
    height: 11px;
}
QComboBox QAbstractItemView {
    background-color: $bg_surface;
    color: $text_primary;
    border: 1px solid $hairline_strong;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: $accent_soft_bg;
    selection-color: $text_primary;
    outline: none;
}
QPushButton {
    background-color: $bg_surface;
    color: $text_primary;
    border: 1px solid $hairline;
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: $bg_elevated;
    border-color: $hairline_strong;
}
QPushButton:pressed {
    background-color: $bg_elevated;
}
QPushButton:disabled {
    color: $text_disabled;
    background-color: transparent;
    border-color: $hairline;
}
QPushButton#GhostBtn {
    background-color: transparent;
    border: 1px solid transparent;
    color: $text_muted;
    padding: 5px 10px;
    border-radius: 7px;
}
QPushButton#GhostBtn:hover {
    background-color: $bg_elevated;
    color: $text_primary;
}
QFrame#ModeTrack {
    background-color: $bg_elevated;
    border-radius: 9px;
}
QPushButton#ModeTabBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 6px 8px;
    color: $text_muted;
    font-weight: 500;
}
QPushButton#ModeTabBtn:hover {
    color: $text_primary;
}
QPushButton#ModeTabBtn:checked {
    background-color: $bg_surface;
    color: $text_primary;
    border: 1px solid $hairline;
    font-weight: 600;
}
QPushButton#ChipBtn {
    background-color: $bg_surface;
    color: $text_muted;
    border: 1px solid $hairline;
    border-radius: 11px;
    padding: 3px 6px;
    font-size: 11px;
    font-weight: 500;
}
QPushButton#ChipBtn:hover {
    color: $text_primary;
    border-color: $hairline_strong;
    background-color: $bg_elevated;
}
QPushButton#ChipBtn:checked {
    background-color: $accent;
    color: $accent_fg;
    border-color: $accent;
    font-weight: 600;
}
QPushButton#AdvToggleBtn {
    text-align: left;
    background-color: transparent;
    border: none;
    border-radius: 7px;
    color: $text_muted;
    padding: 5px 6px;
    font-weight: 500;
}
QPushButton#AdvToggleBtn:hover {
    color: $text_primary;
    background-color: $bg_elevated;
}
QPushButton#ViewGridBtn {
    border-top-right-radius: 0px;
    border-bottom-right-radius: 0px;
    border-right: none;
    padding: 5px 12px;
}
QPushButton#ViewListBtn {
    border-top-left-radius: 0px;
    border-bottom-left-radius: 0px;
    padding: 5px 12px;
}
QPushButton#ViewGridBtn:checked, QPushButton#ViewListBtn:checked {
    background-color: $accent;
    color: $accent_fg;
    border-color: $accent;
    font-weight: 600;
}
QPushButton#PrimaryBtn {
    background-color: $accent;
    color: $accent_fg;
    border: 1px solid $accent;
    border-radius: 9px;
    font-weight: 600;
    padding: 8px 16px;
}
QPushButton#PrimaryBtn:hover {
    background-color: $accent_hover;
    border-color: $accent_hover;
}
QPushButton#PrimaryBtn:disabled {
    background-color: $accent_disabled_bg;
    border-color: $accent_disabled_bg;
    color: $text_disabled;
}
QPushButton#DangerBtn {
    background-color: $danger;
    color: $danger_fg;
    border: 1px solid $danger;
    border-radius: 9px;
    font-weight: 600;
    padding: 8px 18px;
}
QPushButton#DangerBtn:hover {
    background-color: $danger_hover;
    border-color: $danger_hover;
}
QPushButton#DangerBtn:disabled {
    background-color: $danger_disabled_bg;
    border-color: $danger_disabled_bg;
    color: $danger_disabled_fg;
}
QCheckBox, QRadioButton {
    spacing: 8px;
    color: $text_primary;
    padding: 3px 0;
}
QCheckBox::indicator, QTableWidget::indicator {
    width: 15px;
    height: 15px;
    border: 1.5px solid $hairline_strong;
    border-radius: 4px;
    background-color: $bg_input;
}
QCheckBox::indicator:hover, QTableWidget::indicator:hover {
    border-color: $accent;
}
QCheckBox::indicator:checked, QTableWidget::indicator:checked {
    background-color: $accent;
    border-color: $accent;
    image: url($check_url);
}
QCheckBox::indicator:disabled, QTableWidget::indicator:disabled {
    background-color: $bg_elevated;
    border-color: $hairline;
}
QRadioButton::indicator {
    width: 14px;
    height: 14px;
    border: 1.5px solid $hairline_strong;
    border-radius: 8px;
    background-color: $bg_input;
}
QRadioButton::indicator:hover {
    border-color: $accent;
}
QRadioButton::indicator:checked {
    border: 1.5px solid $accent;
    border-radius: 8px;
    background-color: qradialgradient(
        cx: 0.5, cy: 0.5, radius: 0.5,
        fx: 0.5, fy: 0.5,
        stop: 0 $accent,
        stop: 0.46 $accent,
        stop: 0.56 $bg_input,
        stop: 1.0 $bg_input
    );
}
QTableWidget {
    background-color: $bg_canvas;
    alternate-background-color: $bg_table_alt;
    color: $text_primary;
    border: none;
    gridline-color: transparent;
    outline: none;
}
QTableWidget::item {
    padding: 4px 8px;
    border: none;
}
QTableWidget::item:selected {
    background-color: $accent_soft_bg;
    color: $text_primary;
}
QHeaderView::section {
    background-color: $bg_canvas;
    color: $text_muted;
    font-weight: 600;
    font-size: 12px;
    border: none;
    border-bottom: 1px solid $hairline;
    padding: 6px 8px;
}
QListWidget {
    background-color: $bg_canvas;
    color: $text_primary;
    border: 1px solid $hairline;
    border-radius: 8px;
    padding: 4px;
    outline: none;
}
QListView#ThumbGrid, QListWidget#ThumbGrid {
    background-color: $bg_canvas;
    border: none;
    padding: 2px;
    outline: none;
}
QLabel#SummaryCard {
    background-color: $bg_sidebar;
    color: $text_primary;
    border: none;
    border-radius: 9px;
    padding: 9px 14px;
    font-weight: 600;
}
QLabel#WarningsBanner {
    background-color: $warn_bg;
    color: $warn_fg;
    border: 1px solid $warn_border;
    border-radius: 8px;
    padding: 7px 11px;
    font-size: 12px;
}
QLabel#LockBanner {
    background-color: $lock_bg;
    color: $lock_fg;
    border: 1px solid $lock_border;
    border-radius: 8px;
    padding: 7px 12px;
    font-weight: 600;
}
QLabel#StaleBanner {
    background-color: $stale_bg;
    color: $stale_fg;
    border: 1px solid $stale_border;
    border-radius: 8px;
    padding: 7px 12px;
}
QLabel#LightboxImage {
    background-color: $lightbox_frame_bg;
    border-radius: 10px;
    border: none;
    color: $text_muted;
}
QLabel#LightboxMeta {
    background-color: $bg_sidebar;
    border: none;
    border-radius: 8px;
    padding: 10px 12px;
    color: $text_primary;
}
QProgressBar {
    background-color: $bg_elevated;
    border: none;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    background-color: $accent;
    border-radius: 3px;
}
QSplitter::handle {
    background-color: $hairline;
    height: 1px;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: $hairline_strong;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: $text_muted;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    height: 0px;
    background: none;
}
QScrollBar:horizontal {
    background: transparent;
    height: 5px;
    margin: 1px 2px 0px 2px;
}
QScrollBar::handle:horizontal {
    background: $hairline_strong;
    border-radius: 2px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover {
    background: $text_muted;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    width: 0px;
    background: none;
}
""")


def build_theme(theme_id: str = "auto", system_polarity: str | None = None) -> tuple[ThemeSpec, str]:
    spec = build_theme_spec(theme_id, system_polarity=system_polarity)
    qss = _QSS_TEMPLATE.substitute(spec.__dict__)
    return spec, qss


def make_theme_swatch_icon(
    theme_id: str,
    system_polarity: str | None = None,
    size: int = 13,
) -> QIcon:
    """Create a crisp 2x HiDPI dual-tone circular swatch representing the complete theme."""
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    rect = QRect(1, 1, size - 2, size - 2)

    if theme_id == "auto":
        painter.setPen(QPen(QColor("#8E8E98"), 1.0))
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawPie(rect, 90 * 16, 180 * 16)
        painter.setBrush(QColor("#17171A"))
        painter.drawPie(rect, -90 * 16, 180 * 16)
    else:
        pal = _CONCRETE_THEMES.get(theme_id, _CONCRETE_THEMES["daylight"])
        painter.setPen(QPen(QColor(pal["hairline_strong"]), 1.0))
        painter.setBrush(QColor(pal["bg_canvas"]))
        painter.drawPie(rect, 90 * 16, 180 * 16)
        painter.setBrush(QColor(pal["accent"]))
        painter.drawPie(rect, -90 * 16, 180 * 16)
    painter.end()
    return QIcon(pm)
