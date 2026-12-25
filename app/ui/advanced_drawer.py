from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.ui import icons
from app.ui.theme import ThemeSpec
from app.ui.widgets import SwitchRow


class AdvancedDrawer(QWidget):
    """Collapsible safe compatibility drawer (CatalogPath, NoCatalog, ExtraExts)."""

    catalogChanged = Signal()
    optionsChanged = Signal()
    noCatalogToggled = Signal(bool)

    def __init__(self, get_browse_dir: Callable[[], Path], parent=None) -> None:
        super().__init__(parent)
        self._get_browse_dir = get_browse_dir
        self._tr: Callable[..., str] = lambda k, *_a: k

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.btn_toggle = QPushButton(self)
        self.btn_toggle.setObjectName("AdvToggleBtn")
        self.btn_toggle.setIconSize(QSize(13, 13))
        self.btn_toggle.setCheckable(True)
        self.btn_toggle.toggled.connect(self._on_toggled)
        lay.addWidget(self.btn_toggle)

        self.content = QWidget(self)
        form = QVBoxLayout(self.content)
        form.setContentsMargins(6, 4, 6, 4)
        form.setSpacing(6)

        self.lbl_adv_catalog = QLabel(self.content)
        form.addWidget(self.lbl_adv_catalog)
        cat_row = QHBoxLayout()
        cat_row.setSpacing(5)
        self.txt_catalog_path = QLineEdit(self.content)
        self.btn_catalog_browse = QPushButton("...", self.content)
        self.btn_catalog_browse.setFixedWidth(32)
        self.btn_catalog_browse.clicked.connect(self._browse_catalog)
        self.btn_catalog_clear = QPushButton(self.content)
        self.btn_catalog_clear.clicked.connect(lambda: self.txt_catalog_path.setText(""))
        cat_row.addWidget(self.txt_catalog_path, stretch=1)
        cat_row.addWidget(self.btn_catalog_browse)
        cat_row.addWidget(self.btn_catalog_clear)
        form.addLayout(cat_row)

        self._sw_no_catalog = SwitchRow(self.content)
        self._sw_no_catalog.lbl_sub.hide()
        self.chk_no_catalog = self._sw_no_catalog.switch
        form.addWidget(self._sw_no_catalog)

        self.lbl_adv_exts = QLabel(self.content)
        form.addWidget(self.lbl_adv_exts)
        self.txt_extra_exts = QLineEdit(self.content)
        form.addWidget(self.txt_extra_exts)

        self._sw_pair_siblings = SwitchRow(self.content)
        self.chk_pair_siblings = self._sw_pair_siblings.switch
        form.addWidget(self._sw_pair_siblings)

        self.content.hide()
        lay.addWidget(self.content)

        self.txt_catalog_path.textChanged.connect(lambda *_a: self.catalogChanged.emit())
        self.chk_no_catalog.toggled.connect(self.noCatalogToggled.emit)
        self.chk_no_catalog.toggled.connect(lambda *_a: self.optionsChanged.emit())
        self.txt_extra_exts.textChanged.connect(lambda *_a: self.optionsChanged.emit())
        self.chk_pair_siblings.toggled.connect(lambda *_a: self.optionsChanged.emit())

    def apply_theme(self, spec: ThemeSpec) -> None:
        tone = "light" if spec.polarity == "dark" else "dark"
        self.btn_toggle.setIcon(icons.load_ui_icon("sliders", tone))
        self._sw_no_catalog.apply_theme(spec)
        self._sw_pair_siblings.apply_theme(spec)

    def _on_toggled(self, checked: bool) -> None:
        self.content.setVisible(checked)
        self.btn_toggle.setText(self._tr("AdvToggleHide") if checked else self._tr("AdvToggleShow"))

    def _browse_catalog(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            self._tr("AdvCatalogPath"),
            str(self._get_browse_dir()),
            "Catalogs (*.lrcat *.cocatalogdb *.cosessiondb *.luminarneo);;All (*)",
        )
        if chosen:
            self.txt_catalog_path.setText(chosen)

    def explicit_catalog(self) -> Path | None:
        txt = self.txt_catalog_path.text().strip()
        return Path(txt) if txt else None

    def retranslate(self, tr: Callable[..., str]) -> None:
        self._tr = tr
        self.btn_toggle.setText(tr("AdvToggleHide") if self.btn_toggle.isChecked() else tr("AdvToggleShow"))
        self.lbl_adv_catalog.setText(tr("AdvCatalogPath"))
        self.txt_catalog_path.setPlaceholderText(tr("AdvCatalogPlaceholder"))
        self.btn_catalog_clear.setText(tr("AdvClearCatalog"))
        self._sw_no_catalog.lbl_title.setText(tr("AdvNoCatalog"))
        self._sw_no_catalog.set_info_tip(tr("InfoTipNoCatalog"))
        self.lbl_adv_exts.setText(tr("AdvExtraExts"))
        self.txt_extra_exts.setPlaceholderText(tr("AdvExtraExtsPlaceholder"))
        self._sw_pair_siblings.lbl_title.setText(tr("AdvPairSiblings"))
        self._sw_pair_siblings.lbl_sub.setText(tr("AdvPairSiblingsSub"))
        self._sw_pair_siblings.set_info_tip(tr("InfoTipPairSiblings"))
