from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.core.models import DbSourceStatus
from app.ui import icons, theme
from app.ui.widgets import FolderDropEdit


class HeaderBar(QWidget):
    """Two-tier Darkroom header: brand + studio theme controls above workspace folder bar."""

    folderChanged = Signal(Path)
    refreshRequested = Signal()
    installExifRequested = Signal()
    themeChanged = Signal(str, str)
    languageToggleRequested = Signal()

    def __init__(
        self,
        initial_root: Path,
        theme_mode: str = "auto",
        theme_accent: str = "mono",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._photo_root = initial_root
        self._effective_polarity = theme.resolve_polarity(theme_mode)
        self._tr: Callable[..., str] = lambda k, *_a: k

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # Tier 1: Brand badge + App title | Theme Mode + Accent Swatch + Language
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)

        self.lbl_app_icon = QLabel(self)
        self.lbl_app_icon.setFixedSize(24, 24)
        pm = icons.load_app_icon().pixmap(24, 24)
        if not pm.isNull():
            self.lbl_app_icon.setPixmap(pm)

        self.lbl_app_title = QLabel(self)
        self.lbl_app_title.setObjectName("BrandTitle")

        self.cmb_theme_mode = QComboBox(self)
        self.cmb_theme_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_theme_mode.setMinimumContentsLength(8)
        self.cmb_theme_mode.setMinimumWidth(116)
        self.cmb_theme_mode.setMaximumWidth(148)
        for m_key in theme.THEME_MODES:
            self.cmb_theme_mode.addItem("", m_key)
        self.cmb_theme_mode.setCurrentIndex(max(0, self.cmb_theme_mode.findData(theme_mode)))
        self.cmb_theme_mode.currentIndexChanged.connect(self._emit_theme_changed)

        self.cmb_theme_accent = QComboBox(self)
        self.cmb_theme_accent.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_theme_accent.setMinimumContentsLength(8)
        self.cmb_theme_accent.setMinimumWidth(120)
        self.cmb_theme_accent.setMaximumWidth(152)
        for a_key in theme.ACCENT_PRESETS:
            self.cmb_theme_accent.addItem("", a_key)
        self.cmb_theme_accent.setCurrentIndex(max(0, self.cmb_theme_accent.findData(theme_accent)))
        self.cmb_theme_accent.currentIndexChanged.connect(self._emit_theme_changed)

        self.btn_lang = QPushButton(self)
        self.btn_lang.clicked.connect(self.languageToggleRequested.emit)

        brand_row.addWidget(self.lbl_app_icon)
        brand_row.addWidget(self.lbl_app_title)
        brand_row.addStretch(1)
        brand_row.addWidget(self.cmb_theme_mode)
        brand_row.addWidget(self.cmb_theme_accent)
        brand_row.addWidget(self.btn_lang)
        lay.addLayout(brand_row)

        # Tier 2: Photo folder drop input + workspace actions
        ws_row = QHBoxLayout()
        ws_row.setSpacing(8)
        self.lbl_folder = QLabel(self)
        self.txt_root = FolderDropEdit(self)
        self.txt_root.setText(str(initial_root))
        self.txt_root.folderDropped.connect(self._on_root_selected)
        self.txt_root.editingFinished.connect(self._on_root_text_edited)
        self.btn_browse = QPushButton(self)
        self.btn_browse.clicked.connect(self._browse_root)
        self.btn_refresh_db = QPushButton(self)
        self.btn_refresh_db.clicked.connect(self.refreshRequested.emit)
        self.btn_install_et = QPushButton(self)
        self.btn_install_et.clicked.connect(self.installExifRequested.emit)

        ws_row.addWidget(self.lbl_folder)
        ws_row.addWidget(self.txt_root, stretch=1)
        ws_row.addWidget(self.btn_browse)
        ws_row.addWidget(self.btn_refresh_db)
        ws_row.addWidget(self.btn_install_et)
        lay.addLayout(ws_row)

        # Tier 3: Detected DB chips + ExifTool status capsule
        info_row = QHBoxLayout()
        info_row.setSpacing(10)
        self.lbl_db_chips = QLabel(self)
        self.lbl_db_chips.setObjectName("DbChips")
        self.lbl_db_chips.setWordWrap(True)
        self.lbl_exif_status = QLabel(self)
        self.lbl_exif_status.setObjectName("ExifStatus")
        info_row.addWidget(self.lbl_db_chips, stretch=1)
        info_row.addWidget(self.lbl_exif_status, alignment=Qt.AlignmentFlag.AlignRight)
        lay.addLayout(info_row)

    def _emit_theme_changed(self, *_args) -> None:
        mode = str(self.cmb_theme_mode.currentData() or "auto")
        acc = str(self.cmb_theme_accent.currentData() or "mono")
        self.themeChanged.emit(mode, acc)

    def _browse_root(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, self._tr("FolderLabel"), str(self._photo_root))
        if chosen:
            p = Path(chosen)
            self.txt_root.setText(str(p))
            self._on_root_selected(p)

    def _on_root_text_edited(self) -> None:
        raw = self.txt_root.text().strip().strip('"')
        if raw and Path(raw).is_dir() and Path(raw).resolve() != self._photo_root:
            self._on_root_selected(Path(raw))

    def _on_root_selected(self, new_root: Path) -> None:
        if not new_root.is_dir():
            return
        self._photo_root = new_root.resolve()
        self.folderChanged.emit(self._photo_root)

    def refresh_accent_icons(self, polarity: str) -> None:
        self._effective_polarity = polarity
        for i in range(self.cmb_theme_accent.count()):
            a_key = str(self.cmb_theme_accent.itemData(i))
            self.cmb_theme_accent.setItemIcon(i, theme.make_accent_swatch_icon(a_key, polarity))

    def set_env_status(self, exiftool_path: Path | None, sources: list[DbSourceStatus]) -> None:
        if exiftool_path:
            self.lbl_exif_status.setText(self._tr("ExifStatusOk", exiftool_path.name))
            self.lbl_exif_status.setToolTip(str(exiftool_path))
            self.lbl_exif_status.setProperty("ok", "true")
            self.btn_install_et.hide()
        else:
            self.lbl_exif_status.setText(self._tr("ExifStatusMissing"))
            self.lbl_exif_status.setToolTip("")
            self.lbl_exif_status.setProperty("ok", "false")
            self.btn_install_et.show()
        st = self.lbl_exif_status.style()
        if st is not None:
            st.unpolish(self.lbl_exif_status)
            st.polish(self.lbl_exif_status)

        if not sources:
            self.lbl_db_chips.setText(self._tr("DbChipNone"))
        else:
            chips = []
            for s in sources:
                tag = f"[{s.name}"
                if s.locked:
                    tag += " LOCKED"
                if s.experimental:
                    tag += self._tr("DbChipExperimental")
                tag += "]"
                chips.append(tag)
            self.lbl_db_chips.setText("  ".join(chips))

    def retranslate(self, tr: Callable[..., str]) -> None:
        self._tr = tr
        self.lbl_app_title.setText(tr("AppTitle"))
        self.lbl_folder.setText(tr("FolderLabel"))
        self.txt_root.setPlaceholderText(tr("FolderPlaceholder"))
        self.btn_browse.setText(tr("BtnBrowse"))
        self.btn_refresh_db.setText(tr("BtnRefreshDb"))
        self.btn_install_et.setText(tr("BtnInstallExif"))
        self.btn_lang.setText(tr("BtnSwitchLang"))

        mode_labels = {"auto": "ThemeAuto", "light": "ThemeLight", "dark": "ThemeDark"}
        for i in range(self.cmb_theme_mode.count()):
            mk = str(self.cmb_theme_mode.itemData(i))
            self.cmb_theme_mode.setItemText(i, tr(mode_labels.get(mk, "ThemeAuto")))
        for i in range(self.cmb_theme_accent.count()):
            ak = str(self.cmb_theme_accent.itemData(i))
            i18n_key = theme.ACCENT_PRESETS.get(ak, {}).get("i18n", "AccentMono")
            self.cmb_theme_accent.setItemText(i, tr(i18n_key))
        self.refresh_accent_icons(self._effective_polarity)
