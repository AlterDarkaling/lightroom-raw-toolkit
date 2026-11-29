from __future__ import annotations

import sys
from dataclasses import dataclass
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPen, QPixmap

from app.ui import icons

THEME_MODES = ("auto", "light", "dark")

# Polarity-aware accent presets: (light_accent, light_hover, light_fg, light_soft,
#                                  dark_accent,  dark_hover,  dark_fg,  dark_soft,
#                                  light_disabled_bg, dark_disabled_bg)
ACCENT_PRESETS: dict[str, dict[str, str]] = {
    "mono": {
        "i18n": "AccentMono",
        "l_acc": "#18181B",
        "l_hov": "#27272A",
        "l_fg": "#FFFFFF",
        "l_soft": "rgba(24, 24, 27, 0.08)",
        "l_dis": "#D4D4D8",
        "d_acc": "#ECECEF",
        "d_hov": "#FFFFFF",
        "d_fg": "#121215",
        "d_soft": "rgba(236, 236, 239, 0.14)",
        "d_dis": "#3F3F46",
    },
    "cobalt": {
        "i18n": "AccentCobalt",
        "l_acc": "#2563EB",
        "l_hov": "#1D4ED8",
        "l_fg": "#FFFFFF",
        "l_soft": "rgba(37, 99, 235, 0.11)",
        "l_dis": "#BFDBFE",
        "d_acc": "#4F86F7",
        "d_hov": "#6B9BFF",
        "d_fg": "#FFFFFF",
        "d_soft": "rgba(79, 134, 247, 0.18)",
        "d_dis": "#1E3A5F",
    },
    "emerald": {
        "i18n": "AccentEmerald",
        "l_acc": "#059669",
        "l_hov": "#047857",
        "l_fg": "#FFFFFF",
        "l_soft": "rgba(5, 150, 105, 0.11)",
        "l_dis": "#A7F3D0",
        "d_acc": "#34D399",
        "d_hov": "#6EE7B7",
        "d_fg": "#072116",
        "d_soft": "rgba(52, 211, 153, 0.16)",
        "d_dis": "#134E3A",
    },
    "amber": {
        "i18n": "AccentAmber",
        "l_acc": "#B45309",
        "l_hov": "#92400E",
        "l_fg": "#FFFFFF",
        "l_soft": "rgba(180, 83, 9, 0.11)",
        "l_dis": "#FDE68A",
        "d_acc": "#F59E0B",
        "d_hov": "#FBBF24",
        "d_fg": "#1C1202",
        "d_soft": "rgba(245, 158, 11, 0.17)",
        "d_dis": "#5C3D0E",
    },
    "violet": {
        "i18n": "AccentViolet",
        "l_acc": "#6D28D9",
        "l_hov": "#5B21B6",
        "l_fg": "#FFFFFF",
        "l_soft": "rgba(109, 40, 217, 0.11)",
        "l_dis": "#DDD6FE",
        "d_acc": "#A78BFA",
        "d_hov": "#C4B5FD",
        "d_fg": "#160D2B",
        "d_soft": "rgba(167, 139, 250, 0.18)",
        "d_dis": "#3B2866",
    },
    "coral": {
        "i18n": "AccentCoral",
        "l_acc": "#E11D48",
        "l_hov": "#BE123C",
        "l_fg": "#FFFFFF",
        "l_soft": "rgba(225, 29, 72, 0.10)",
        "l_dis": "#FECDD3",
        "d_acc": "#FB7185",
        "d_hov": "#FDA4AF",
        "d_fg": "#24070D",
        "d_soft": "rgba(251, 113, 133, 0.17)",
        "d_dis": "#6B1D2F",
    },
}


@dataclass(frozen=True)
class ThemeSpec:
    polarity: str  # 'light' or 'dark'
    accent_key: str
    bg_app: str
    bg_surface: str
    bg_elevated: str
    bg_input: str
    bg_tab_bar: str
    thumb_card_bg: str
    border: str
    border_strong: str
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


def resolve_polarity(theme_mode: str, system_polarity: str | None = None) -> str:
    mode = (theme_mode or "auto").lower()
    if mode in ("light", "dark"):
        return mode
    if system_polarity in ("light", "dark"):
        return system_polarity
    return detect_system_polarity()


def build_theme_spec(
    theme_mode: str = "auto",
    accent_key: str = "mono",
    system_polarity: str | None = None,
) -> ThemeSpec:
    pol = resolve_polarity(theme_mode, system_polarity=system_polarity)
    acc_key = accent_key if accent_key in ACCENT_PRESETS else "mono"
    pal = ACCENT_PRESETS[acc_key]

    if pol == "dark":
        check_asset = "ui_check_white.png" if pal["d_fg"].upper() == "#FFFFFF" else "ui_check_dark.png"
        return ThemeSpec(
            polarity="dark",
            accent_key=acc_key,
            bg_app="#121215",
            bg_surface="#1B1B1F",
            bg_elevated="#242429",
            bg_input="#16161A",
            bg_tab_bar="#18181C",
            thumb_card_bg="#18181C",
            border="#2B2B33",
            border_strong="#3E3E48",
            text_primary="#F1F1F3",
            text_muted="#94949F",
            text_disabled="#7B7B8A",
            accent=pal["d_acc"],
            accent_hover=pal["d_hov"],
            accent_fg=pal["d_fg"],
            accent_soft_bg=pal["d_soft"],
            accent_disabled_bg=pal["d_dis"],
            danger="#EF4444",
            danger_hover="#F87171",
            danger_fg="#FFFFFF",
            danger_disabled_bg="#3A1D21",
            danger_disabled_fg="#8C5960",
            ok_fg="#4ADE80",
            err_fg="#F87171",
            lock_bg="#2B1417",
            lock_fg="#FCA5A5",
            lock_border="#7F1D1D",
            stale_bg="#292110",
            stale_fg="#FCD34D",
            stale_border="#78350F",
            warn_bg="#201E17",
            warn_fg="#E5C07B",
            warn_border="#4A3B1E",
            lightbox_frame_bg="#0B0B0D",
            arrow_down_url=icons.resolve_ui_asset_url("ui_chevron_down_light.png"),
            arrow_up_url=icons.resolve_ui_asset_url("ui_chevron_up_light.png"),
            check_url=icons.resolve_ui_asset_url(check_asset),
        )

    check_asset = "ui_check_white.png" if pal["l_fg"].upper() == "#FFFFFF" else "ui_check_dark.png"
    return ThemeSpec(
        polarity="light",
        accent_key=acc_key,
        bg_app="#F2F2F4",
        bg_surface="#FFFFFF",
        bg_elevated="#E7E7EC",
        bg_input="#FAFAFB",
        bg_tab_bar="#E6E6EB",
        thumb_card_bg="#FFFFFF",
        border="#D8D8E0",
        border_strong="#B8B8C4",
        text_primary="#141417",
        text_muted="#5C5C66",
        text_disabled="#A1A1AA",
        accent=pal["l_acc"],
        accent_hover=pal["l_hov"],
        accent_fg=pal["l_fg"],
        accent_soft_bg=pal["l_soft"],
        accent_disabled_bg=pal["l_dis"],
        danger="#DC2626",
        danger_hover="#B91C1C",
        danger_fg="#FFFFFF",
        danger_disabled_bg="#FCA5A5",
        danger_disabled_fg="#FFFFFF",
        ok_fg="#15803D",
        err_fg="#B91C1C",
        lock_bg="#FEF2F2",
        lock_fg="#991B1B",
        lock_border="#FECACA",
        stale_bg="#FFFBEB",
        stale_fg="#92400E",
        stale_border="#FDE68A",
        warn_bg="#FFFBEB",
        warn_fg="#854D0E",
        warn_border="#FDE68A",
        lightbox_frame_bg="#18181B",
        arrow_down_url=icons.resolve_ui_asset_url("ui_chevron_down_dark.png"),
        arrow_up_url=icons.resolve_ui_asset_url("ui_chevron_up_dark.png"),
        check_url=icons.resolve_ui_asset_url(check_asset),
    )


_QSS_TEMPLATE = Template("""
* {
    font-family: "Segoe UI Variable Text", "Segoe UI", "PingFang SC", "Microsoft YaHei UI", sans-serif;
}
QMainWindow, QDialog {
    background-color: $bg_app;
    color: $text_primary;
}
QWidget {
    color: $text_primary;
}
QLabel {
    background-color: transparent;
    color: $text_primary;
}
QLabel#BrandTitle {
    font-size: 15px;
    font-weight: 700;
    color: $text_primary;
    letter-spacing: -0.2px;
}
QLabel#MutedLabel, QLabel#DbChips {
    color: $text_muted;
    font-size: 12px;
}
QLabel#ExifStatus {
    font-size: 12px;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 10px;
    background-color: $bg_surface;
    border: 1px solid $border;
}
QLabel#ExifStatus[ok="true"] {
    color: $ok_fg;
}
QLabel#ExifStatus[ok="false"] {
    color: $err_fg;
}
QLineEdit, QSpinBox, QDateEdit, QComboBox {
    background-color: $bg_input;
    color: $text_primary;
    border: 1px solid $border;
    border-radius: 7px;
    padding: 5px 9px;
    min-height: 22px;
    selection-background-color: $accent;
    selection-color: $accent_fg;
}
QComboBox {
    padding: 5px 28px 5px 10px;
}
QSpinBox, QDateEdit {
    padding: 5px 26px 5px 9px;
}
QLineEdit:focus, QSpinBox:focus, QDateEdit:focus, QComboBox:focus {
    border: 1px solid $accent;
}
QDateEdit::drop-down {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 24px;
    border-left: 1px solid $border;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
    background-color: $bg_elevated;
}
QDateEdit::drop-down:hover {
    background-color: $accent_soft_bg;
}
QDateEdit::down-arrow {
    image: url($arrow_down_url);
    width: 11px;
    height: 11px;
}
QSpinBox::up-button {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 20px;
    border-left: 1px solid $border;
    border-top-right-radius: 6px;
    background-color: $bg_elevated;
}
QSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 20px;
    border-left: 1px solid $border;
    border-top: 1px solid $border;
    border-bottom-right-radius: 6px;
    background-color: $bg_elevated;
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
QCalendarWidget QWidget {
    background-color: $bg_surface;
    color: $text_primary;
    alternate-background-color: $bg_elevated;
}
QCalendarWidget QWidget#qt_calendar_navigationbar {
    background-color: $bg_elevated;
    border-bottom: 1px solid $border;
    padding: 4px;
}
QCalendarWidget QToolButton {
    color: $text_primary;
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 3px 6px;
    font-weight: 600;
}
QCalendarWidget QToolButton:hover {
    background-color: $accent_soft_bg;
    border-color: $border;
}
QCalendarWidget QMenu {
    background-color: $bg_surface;
    color: $text_primary;
    border: 1px solid $border_strong;
}
QCalendarWidget QAbstractItemView {
    background-color: $bg_surface;
    color: $text_primary;
    selection-background-color: $accent;
    selection-color: $accent_fg;
    outline: none;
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
    border: 1px solid $border_strong;
    border-radius: 6px;
    padding: 4px;
    selection-background-color: $accent_soft_bg;
    selection-color: $text_primary;
    outline: none;
}
QPushButton {
    background-color: $bg_surface;
    color: $text_primary;
    border: 1px solid $border;
    border-radius: 7px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: $bg_elevated;
    border-color: $border_strong;
}
QPushButton:pressed {
    background-color: $bg_tab_bar;
}
QPushButton:disabled {
    color: $text_disabled;
    background-color: $bg_app;
    border-color: $border;
}
QFrame#SectionCard {
    background-color: $bg_input;
    border: 1px solid $border;
    border-radius: 9px;
}
QLabel#SectionTitle {
    font-size: 11px;
    font-weight: 700;
    color: $text_muted;
    padding-bottom: 2px;
}
QPushButton#ChipBtn {
    background-color: $bg_surface;
    color: $text_muted;
    border: 1px solid $border;
    border-radius: 11px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 500;
}
QPushButton#ChipBtn:hover {
    color: $text_primary;
    border-color: $border_strong;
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
    border: 1px dashed $border_strong;
    color: $text_muted;
    padding: 6px 10px;
}
QPushButton#AdvToggleBtn:hover {
    color: $text_primary;
    background-color: $bg_surface;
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
    font-weight: 600;
    padding: 7px 14px;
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
    font-weight: 600;
    padding: 7px 16px;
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
QTabWidget::pane {
    border: 1px solid $border;
    border-radius: 10px;
    background-color: $bg_surface;
    padding: 6px;
    top: -1px;
}
QTabBar {
    background-color: $bg_tab_bar;
    border-radius: 8px;
}
QTabBar::tab {
    background-color: transparent;
    color: $text_muted;
    padding: 7px 11px;
    margin: 3px;
    border-radius: 6px;
    font-weight: 500;
}
QTabBar::tab:hover {
    color: $text_primary;
    background-color: $accent_soft_bg;
}
QTabBar::tab:selected {
    background-color: $bg_surface;
    color: $text_primary;
    font-weight: 600;
    border-bottom: 2px solid $accent;
}
QGroupBox {
    font-weight: 600;
    border: 1px solid $border;
    border-radius: 8px;
    margin-top: 10px;
    padding: 14px 10px 10px 10px;
    background-color: $bg_surface;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: $text_muted;
    font-size: 12px;
}
QCheckBox, QRadioButton {
    spacing: 8px;
    color: $text_primary;
    padding: 3px 0;
}
QCheckBox::indicator, QTableWidget::indicator {
    width: 15px;
    height: 15px;
    border: 1.5px solid $border_strong;
    border-radius: 4px;
    background-color: $bg_surface;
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
    border-color: $border;
}
QRadioButton::indicator {
    width: 14px;
    height: 14px;
    border: 1.5px solid $border_strong;
    border-radius: 8px;
    background-color: $bg_surface;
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
        stop: 0.56 $bg_surface,
        stop: 1.0 $bg_surface
    );
}
QTableWidget {
    background-color: $bg_surface;
    alternate-background-color: $bg_app;
    color: $text_primary;
    border: 1px solid $border;
    border-radius: 9px;
    gridline-color: $border;
    outline: none;
}
QTableWidget::item {
    padding: 4px 8px;
}
QTableWidget::item:selected {
    background-color: $accent_soft_bg;
    color: $text_primary;
}
QHeaderView::section {
    background-color: $bg_elevated;
    color: $text_muted;
    font-weight: 600;
    font-size: 12px;
    border: none;
    border-bottom: 1px solid $border;
    border-right: 1px solid $border;
    padding: 6px 8px;
}
QListWidget {
    background-color: $bg_surface;
    color: $text_primary;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 4px;
    outline: none;
}
QListWidget#ThumbGrid {
    background-color: $bg_input;
    padding: 4px;
}
QLabel#SummaryCard {
    background-color: $bg_surface;
    color: $text_primary;
    border: 1px solid $border_strong;
    border-radius: 8px;
    padding: 9px 13px;
    font-weight: 600;
}
QLabel#WarningsBanner {
    background-color: $warn_bg;
    color: $warn_fg;
    border: 1px solid $warn_border;
    border-radius: 7px;
    padding: 6px 10px;
    font-size: 12px;
}
QLabel#LockBanner {
    background-color: $lock_bg;
    color: $lock_fg;
    border: 1px solid $lock_border;
    border-radius: 7px;
    padding: 7px 11px;
    font-weight: 600;
}
QLabel#StaleBanner {
    background-color: $stale_bg;
    color: $stale_fg;
    border: 1px solid $stale_border;
    border-radius: 7px;
    padding: 7px 11px;
}
QLabel#LightboxImage {
    background-color: $lightbox_frame_bg;
    border-radius: 8px;
    border: 1px solid $border;
    color: $text_muted;
}
QLabel#LightboxMeta {
    background-color: $bg_surface;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 10px 12px;
    color: $text_primary;
}
QProgressBar {
    background-color: $bg_elevated;
    border: none;
    border-radius: 4px;
    min-height: 7px;
    max-height: 7px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    background-color: $accent;
    border-radius: 4px;
}
QSplitter::handle {
    background-color: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 9px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: $border_strong;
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
""")


def build_theme(
    theme_mode: str = "auto",
    accent_key: str = "mono",
    system_polarity: str | None = None,
) -> tuple[ThemeSpec, str]:
    spec = build_theme_spec(theme_mode, accent_key, system_polarity=system_polarity)
    qss = _QSS_TEMPLATE.substitute(spec.__dict__)
    return spec, qss


def make_accent_swatch_icon(accent_key: str, polarity: str = "light", size: int = 12) -> QIcon:
    """Create a crisp circular swatch dot (split black/white circle for mono)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    rect = pm.rect().adjusted(1, 1, -1, -1)

    if accent_key == "mono":
        painter.setPen(QPen(QColor("#71717A"), 1.0))
        painter.setBrush(QColor("#18181B"))
        painter.drawPie(rect, 90 * 16, 180 * 16)
        painter.setBrush(QColor("#F4F4F5"))
        painter.drawPie(rect, -90 * 16, 180 * 16)
    else:
        pal = ACCENT_PRESETS.get(accent_key, ACCENT_PRESETS["cobalt"])
        color_hex = pal["d_acc"] if polarity == "dark" else pal["l_acc"]
        painter.setPen(QPen(QColor(color_hex).darker(125), 1.0))
        painter.setBrush(QColor(color_hex))
        painter.drawEllipse(rect)
    painter.end()
    return QIcon(pm)
