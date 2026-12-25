from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from app.core.models import DbSourceStatus
from app.ui import icons, theme
from app.ui.widgets import FolderDropEdit


def _repolish(widget: QWidget) -> None:
    st = widget.style()
    if st is not None:
        st.unpolish(widget)
        st.polish(widget)


class HeaderBar(QFrame):
    """Single-row 54px minimalist toolbar: Brand, FolderPill, Refresh, StatusCapsule, Unified Theme, Lang."""

    folderChanged = Signal(Path)
    refreshRequested = Signal()
    installExifRequested = Signal()
    themeChanged = Signal(str)
    languageToggleRequested = Signal()
    logsRequested = Signal()

    def __init__(
        self,
        initial_root: Path,
        theme_id: str = "auto",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setMinimumHeight(54)
        self._photo_root = initial_root
        self._effective_polarity = theme.build_theme_spec(theme_id).polarity
        self._tr: Callable[..., str] = lambda k, *_a: k
        self._last_exiftool: Path | None = None
        self._last_sources: list[DbSourceStatus] = []

        row = QHBoxLayout(self)
        row.setContentsMargins(16, 8, 16, 8)
        row.setSpacing(10)

        self.lbl_app_icon = QLabel(self)
        self.lbl_app_icon.setFixedSize(24, 24)
        self.lbl_app_icon.setScaledContents(True)
        pm = icons.load_app_icon().pixmap(48, 48)
        if not pm.isNull():
            self.lbl_app_icon.setPixmap(pm)

        self.lbl_app_title = QLabel(self)
        self.lbl_app_title.setObjectName("BrandTitle")

        vsep = QFrame(self)
        vsep.setFrameShape(QFrame.Shape.VLine)
        vsep.setFixedSize(1, 18)
        vsep.setObjectName("Hairline")

        # Unified FolderPill (icon + inline editable FolderDropEdit + Browse chip)
        self.folder_pill = QFrame(self)
        self.folder_pill.setObjectName("FolderPill")
        self.folder_pill.setMinimumWidth(190)
        self.folder_pill.setMaximumWidth(440)
        fp_lay = QHBoxLayout(self.folder_pill)
        fp_lay.setContentsMargins(9, 3, 5, 3)
        fp_lay.setSpacing(6)

        self.lbl_folder_icon = QLabel(self.folder_pill)
        self.lbl_folder_icon.setFixedSize(14, 14)
        self.txt_root = FolderDropEdit(self.folder_pill)
        self.txt_root.setObjectName("PillInput")
        self.txt_root.setMinimumWidth(100)
        self.txt_root.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.txt_root.setText(str(initial_root))
        self.txt_root.folderDropped.connect(self._on_root_selected)
        self.txt_root.editingFinished.connect(self._on_root_text_edited)
        self.btn_browse = QPushButton(self.folder_pill)
        self.btn_browse.setObjectName("PillMiniBtn")
        self.btn_browse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_browse.clicked.connect(self._browse_root)

        fp_lay.addWidget(self.lbl_folder_icon)
        fp_lay.addWidget(self.txt_root, stretch=1)
        fp_lay.addWidget(self.btn_browse)

        self.btn_refresh_db = QPushButton(self)
        self.btn_refresh_db.setObjectName("GhostBtn")
        self.btn_refresh_db.setFixedSize(30, 30)
        self.btn_refresh_db.setIconSize(QSize(15, 15))
        self.btn_refresh_db.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh_db.clicked.connect(self.refreshRequested.emit)

        self.btn_install_et = QPushButton(self)
        self.btn_install_et.clicked.connect(self.installExifRequested.emit)
        self.btn_install_et.hide()

        # Single Compact Status Capsule with dropdown breakdown menu
        self.btn_env_capsule = QToolButton(self)
        self.btn_env_capsule.setObjectName("StatusCapsule")
        self.btn_env_capsule.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_env_capsule.setCursor(Qt.CursorShape.PointingHandCursor)
        self._env_menu = QMenu(self)
        self.btn_env_capsule.setMenu(self._env_menu)

        # Single Unified Theme Selector
        self.cmb_theme = QComboBox(self)
        self.cmb_theme.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.cmb_theme.setMinimumWidth(122)
        for tid in theme.THEME_IDS:
            self.cmb_theme.addItem("", tid)
        self.cmb_theme.setCurrentIndex(max(0, self.cmb_theme.findData(theme_id)))
        self.cmb_theme.currentIndexChanged.connect(self._emit_theme_changed)

        self.btn_lang = QPushButton(self)
        self.btn_lang.setObjectName("GhostBtn")
        self.btn_lang.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_lang.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_lang.clicked.connect(self.languageToggleRequested.emit)

        row.addWidget(self.lbl_app_icon)
        row.addWidget(self.lbl_app_title)
        row.addWidget(vsep)
        row.addWidget(self.folder_pill, stretch=1)
        row.addWidget(self.btn_refresh_db)
        row.addWidget(self.btn_install_et)
        row.addWidget(self.btn_env_capsule)
        row.addWidget(self.cmb_theme)
        row.addWidget(self.btn_lang)

        self.refresh_theme_icons()

    def _emit_theme_changed(self, *_args) -> None:
        tid = str(self.cmb_theme.currentData() or "auto")
        self.themeChanged.emit(tid)

    def _browse_root(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, self._tr("FolderLabel"), str(self._photo_root))
        if chosen:
            p = Path(chosen)
            self.txt_root.setText(str(p))
            self._on_root_selected(p)

    def _on_root_text_edited(self) -> None:
        raw = self.txt_root.text().strip().strip('"')
        if raw and Path(raw).is_dir():
            if Path(raw).resolve() != self._photo_root:
                self._on_root_selected(Path(raw))
        else:
            self.txt_root.setText(str(self._photo_root))

    def _on_root_selected(self, new_root: Path) -> None:
        if not new_root.is_dir():
            return
        self._photo_root = new_root.resolve()
        self.folderChanged.emit(self._photo_root)

    def refresh_theme_icons(
        self,
        system_polarity: str | None = None,
        effective_polarity: str | None = None,
    ) -> None:
        pol = effective_polarity or self._effective_polarity
        self._effective_polarity = pol
        tone = "light" if pol == "dark" else "dark"

        folder_pm = icons.load_ui_icon("folder", tone).pixmap(14, 14)
        if not folder_pm.isNull():
            self.lbl_folder_icon.setPixmap(folder_pm)
        self.btn_refresh_db.setIcon(icons.load_ui_icon("refresh", tone))

        for i in range(self.cmb_theme.count()):
            tid = str(self.cmb_theme.itemData(i) or "auto")
            self.cmb_theme.setItemIcon(i, theme.make_theme_swatch_icon(tid, system_polarity=system_polarity))

    def set_env_status(self, exiftool_path: Path | None, sources: list[DbSourceStatus]) -> None:
        self._last_exiftool = exiftool_path
        self._last_sources = list(sources)

        grouped: dict[str, list[DbSourceStatus]] = {}
        for s in sources:
            grouped.setdefault(s.name, []).append(s)

        locked_any = any(s.locked for s in sources)
        if not exiftool_path:
            label = f"● {self._tr('EnvCapsuleNoExif')}"
            state = "err"
            self.btn_install_et.show()
        elif locked_any:
            label = f"● {self._tr('EnvCapsuleLocked')}"
            state = "locked"
            self.btn_install_et.hide()
        elif grouped:
            label = f"● {self._tr('EnvCapsuleReady', len(grouped))}"
            state = "ok"
            self.btn_install_et.hide()
        else:
            label = f"● {self._tr('EnvCapsuleNoDb')}"
            state = "ok"
            self.btn_install_et.hide()

        self.btn_env_capsule.setText(f"{label} ▾")
        self.btn_env_capsule.setProperty("state", state)
        _repolish(self.btn_env_capsule)

        # Populate rich breakdown menu on click
        self._env_menu.clear()
        if not grouped:
            act = self._env_menu.addAction(self._tr("DbChipNone"))
            act.setEnabled(False)
        else:
            for name, grp in grouped.items():
                suffix = f" ×{len(grp)}" if len(grp) > 1 else ""
                if any(x.locked for x in grp):
                    item_txt = f"● {name}{suffix} [LOCKED]"
                elif all(x.experimental for x in grp):
                    item_txt = f"● {name}{suffix}{self._tr('DbChipExperimental')}"
                else:
                    item_txt = f"● {name}{suffix}"
                act = self._env_menu.addAction(item_txt)
                act.setToolTip("\n".join(str(x.path) for x in grp))
        self._env_menu.addSeparator()
        if exiftool_path:
            act_et = self._env_menu.addAction(f"● {self._tr('ExifStatusOk', exiftool_path.name)}")
            act_et.setToolTip(str(exiftool_path))
        else:
            act_et = self._env_menu.addAction(f"● {self._tr('BtnInstallExif')}")
            act_et.triggered.connect(self.installExifRequested.emit)
        self._env_menu.addSeparator()
        act_logs = self._env_menu.addAction(self._tr("MenuViewLogs"))
        act_logs.triggered.connect(self.logsRequested.emit)

        tip_lines = [a.text() for a in self._env_menu.actions() if not a.isSeparator()]
        self.btn_env_capsule.setToolTip("\n".join(tip_lines))

    def retranslate(self, tr: Callable[..., str]) -> None:
        self._tr = tr
        self.lbl_app_title.setText(tr("BrandShortTitle"))
        self.txt_root.setPlaceholderText(tr("FolderPlaceholder"))
        self.btn_browse.setText(tr("BtnBrowseShort"))
        self.btn_refresh_db.setToolTip(tr("BtnRefreshDb"))
        self.btn_install_et.setText(tr("BtnInstallExif"))
        self.btn_lang.setText("中 / EN")

        for i in range(self.cmb_theme.count()):
            tid = str(self.cmb_theme.itemData(i) or "auto")
            self.cmb_theme.setItemText(i, tr(theme.THEME_LABELS.get(tid, "ThemeAuto")))
        self.refresh_theme_icons(effective_polarity=self._effective_polarity)
        self.cmb_theme.adjustSize()
        self.cmb_theme.updateGeometry()
        self.set_env_status(self._last_exiftool, self._last_sources)
