from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPoint, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core import logger
from app.core.models import ThumbnailResult
from app.core.thumbnails import ThumbnailLoader
from app.ui.widgets import LightboxDialog
from app.ui.workflows import LightboxInfo, PreviewSnapshot
from app.workers import ThumbSignals, ThumbTask


class PreviewPanel(QWidget):
    """Unified right-hand preview workbench (summary, folder table, lazy thumb grid, detail list)."""

    groupToggled = Signal(str, bool)
    itemToggled = Signal(str, bool)
    allToggled = Signal(bool)
    inspectRequested = Signal(str)

    def __init__(self, exiftool_path: Path | None, parent=None) -> None:
        super().__init__(parent)
        self.thumb_loader = ThumbnailLoader(exiftool_path)
        self.thumb_pool = QThreadPool(self)
        self.thumb_pool.setMaxThreadCount(4)
        self.thumb_signals = ThumbSignals(self)
        self.thumb_signals.ready.connect(self._on_thumb_ready)

        self._preview_gen = 0
        self._populating = False
        self._thumb_items_by_path: dict[str, QListWidgetItem] = {}
        self._thumb_specs: list[tuple[Path, tuple[Path, ...]]] = []
        self._thumb_requested_rows: set[int] = set()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 0, 0)
        lay.setSpacing(6)

        self.summary_label = QLabel(self)
        self.summary_label.setObjectName("SummaryCard")
        self.summary_label.setWordWrap(True)
        lay.addWidget(self.summary_label)

        self.warnings_label = QLabel(self)
        self.warnings_label.setObjectName("WarningsBanner")
        self.warnings_label.setWordWrap(True)
        self.warnings_label.hide()
        lay.addWidget(self.warnings_label)

        split = QSplitter(Qt.Orientation.Vertical, self)
        self._split = split
        lay.addWidget(split, stretch=1)

        self.folder_table = QTableWidget(0, 5, self)
        self.folder_table.setAlternatingRowColors(True)
        self.folder_table.setShowGrid(False)
        self.folder_table.verticalHeader().setVisible(False)
        self.folder_table.verticalHeader().setDefaultSectionSize(26)
        self.folder_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.folder_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        fhdr = self.folder_table.horizontalHeader()
        fhdr.setMinimumSectionSize(56)
        fhdr.setStretchLastSection(False)
        fhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4):
            fhdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.folder_table.itemChanged.connect(self._on_folder_item_changed)
        self.folder_table.hide()
        split.addWidget(self.folder_table)

        bottom_wrap = QWidget(self)
        bottom_lay = QVBoxLayout(bottom_wrap)
        bottom_lay.setContentsMargins(0, 4, 0, 0)
        bottom_lay.setSpacing(6)

        view_bar = QHBoxLayout()
        view_bar.setSpacing(0)
        self.btn_view_grid = QPushButton(self)
        self.btn_view_grid.setObjectName("ViewGridBtn")
        self.btn_view_grid.setCheckable(True)
        self.btn_view_grid.setChecked(True)
        self.btn_view_list = QPushButton(self)
        self.btn_view_list.setObjectName("ViewListBtn")
        self.btn_view_list.setCheckable(True)
        self.btn_view_grid.clicked.connect(lambda: self._switch_preview_mode(0))
        self.btn_view_list.clicked.connect(lambda: self._switch_preview_mode(1))

        self.btn_select_all = QPushButton(self)
        self.btn_unselect_all = QPushButton(self)
        self.btn_select_all.clicked.connect(lambda: self.allToggled.emit(True))
        self.btn_unselect_all.clicked.connect(lambda: self.allToggled.emit(False))

        view_bar.addWidget(self.btn_view_grid)
        view_bar.addWidget(self.btn_view_list)
        view_bar.addStretch(1)
        view_bar.addWidget(self.btn_select_all)
        view_bar.addSpacing(6)
        view_bar.addWidget(self.btn_unselect_all)
        bottom_lay.addLayout(view_bar)

        self.preview_stack = QStackedWidget(self)
        self.thumb_list = QListWidget(self)
        self.thumb_list.setObjectName("ThumbGrid")
        self.thumb_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumb_list.setIconSize(QSize(164, 112))
        self.thumb_list.setGridSize(QSize(180, 152))
        self.thumb_list.setUniformItemSizes(True)
        self.thumb_list.setMovement(QListWidget.Movement.Static)
        self.thumb_list.setSpacing(2)
        self.thumb_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.thumb_list.setWordWrap(True)
        self.thumb_list.itemChanged.connect(self._on_thumb_item_changed)
        self.thumb_list.itemDoubleClicked.connect(
            lambda it: self.inspectRequested.emit(str(it.data(Qt.ItemDataRole.UserRole) or ""))
        )
        self.thumb_list.verticalScrollBar().valueChanged.connect(lambda _v: self._enqueue_visible_thumbs())
        self.thumb_list.verticalScrollBar().rangeChanged.connect(lambda _a, _b: self._enqueue_visible_thumbs())

        self.item_table = QTableWidget(0, 4, self)
        self.item_table.setAlternatingRowColors(True)
        self.item_table.verticalHeader().setVisible(False)
        self.item_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.item_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.item_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.item_table.itemChanged.connect(self._on_table_item_changed)
        self.item_table.cellDoubleClicked.connect(self._on_table_double_clicked)

        self.preview_stack.addWidget(self.thumb_list)
        self.preview_stack.addWidget(self.item_table)
        bottom_lay.addWidget(self.preview_stack, stretch=1)
        split.addWidget(bottom_wrap)
        split.setSizes([190, 390])

    def set_exiftool_path(self, exiftool_path: Path | None) -> None:
        self.thumb_loader.exiftool_path = exiftool_path

    def shutdown(self) -> None:
        self._preview_gen += 1
        self.thumb_pool.clear()
        self.thumb_pool.waitForDone(2000)
        self.thumb_loader.cleanup()

    def retranslate(self, tr: Callable[..., str]) -> None:
        self.btn_view_grid.setText(tr("ViewGrid"))
        self.btn_view_list.setText(tr("ViewList"))
        self.btn_select_all.setText(tr("BtnSelectAll"))
        self.btn_unselect_all.setText(tr("BtnUnselectAll"))
        self.folder_table.setHorizontalHeaderLabels(
            [tr("ColFolder"), tr("ColCheckedDel"), tr("ColKeep"), tr("ColSize"), tr("ColNotes")]
        )
        self.item_table.setHorizontalHeaderLabels(
            [tr("ColFile"), tr("ColSize"), tr("ColRating"), tr("ColAction")]
        )

    def _switch_preview_mode(self, idx: int) -> None:
        self.preview_stack.setCurrentIndex(idx)
        self.btn_view_grid.setChecked(idx == 0)
        self.btn_view_list.setChecked(idx == 1)
        if idx == 0:
            self._enqueue_visible_thumbs()

    def clear(self, summary_text: str) -> None:
        self._preview_gen += 1
        self.thumb_pool.clear()
        self._populating = True
        try:
            self._thumb_items_by_path.clear()
            self._thumb_specs.clear()
            self._thumb_requested_rows.clear()
            self.folder_table.setRowCount(0)
            self.folder_table.hide()
            self.item_table.setRowCount(0)
            self.thumb_list.clear()
            self.summary_label.setText(summary_text)
            self.warnings_label.hide()
        finally:
            self._populating = False

    def _fit_folder_table_height(self, group_count: int) -> None:
        if group_count <= 0:
            self.folder_table.hide()
            return
        self.folder_table.show()
        exact_h = min(168, 30 + group_count * 26 + 4)
        self.folder_table.setMinimumHeight(min(72, exact_h))
        self.folder_table.setMaximumHeight(exact_h)
        rem_h = max(360, self.height() - exact_h - 90)
        self._split.setSizes([exact_h, rem_h])

    def render(self, snapshot: PreviewSnapshot) -> None:
        self._preview_gen += 1
        self.thumb_pool.clear()
        self._populating = True
        try:
            self._thumb_items_by_path.clear()
            self._thumb_specs.clear()
            self._thumb_requested_rows.clear()
            self.folder_table.setRowCount(0)
            self.item_table.setRowCount(0)
            self.thumb_list.clear()

            for row, grp in enumerate(snapshot.groups):
                self.folder_table.insertRow(row)
                c0 = QTableWidgetItem(grp.name)
                if grp.checkable:
                    c0.setFlags(c0.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    c0.setCheckState(Qt.CheckState.Checked if grp.checked else Qt.CheckState.Unchecked)
                c0.setData(Qt.ItemDataRole.UserRole, grp.key)
                self.folder_table.setItem(row, 0, c0)
                self.folder_table.setItem(row, 1, QTableWidgetItem(grp.col_target))
                self.folder_table.setItem(row, 2, QTableWidgetItem(grp.col_keep))
                self.folder_table.setItem(row, 3, QTableWidgetItem(grp.col_size))
                self.folder_table.setItem(row, 4, QTableWidgetItem(grp.col_notes))
            self._fit_folder_table_height(len(snapshot.groups))

            for row, it in enumerate(snapshot.items):
                self.item_table.insertRow(row)
                c0 = QTableWidgetItem(it.display_name)
                if it.checkable:
                    c0.setFlags(c0.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    c0.setCheckState(Qt.CheckState.Checked if it.checked else Qt.CheckState.Unchecked)
                c0.setData(Qt.ItemDataRole.UserRole, it.key)
                c0.setToolTip(it.tooltip)
                self.item_table.setItem(row, 0, c0)
                self.item_table.setItem(row, 1, QTableWidgetItem(it.size_text))
                self.item_table.setItem(row, 2, QTableWidgetItem(it.rating_text))
                self.item_table.setItem(row, 3, QTableWidgetItem(it.status_text))

                li = QListWidgetItem(it.thumb_title)
                if it.checkable:
                    li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    li.setCheckState(Qt.CheckState.Checked if it.checked else Qt.CheckState.Unchecked)
                li.setData(Qt.ItemDataRole.UserRole, it.key)
                self.thumb_list.addItem(li)
                self._thumb_items_by_path[it.key] = li
                self._thumb_specs.append((it.primary_path, it.companion_images))

            self.apply_summary(snapshot)
        finally:
            self._populating = False
        self._enqueue_visible_thumbs()

    def refresh_check_states(self, snapshot: PreviewSnapshot) -> None:
        self._populating = True
        try:
            grp_by_key = {g.key: g for g in snapshot.groups}
            for row in range(self.folder_table.rowCount()):
                c0 = self.folder_table.item(row, 0)
                if not c0:
                    continue
                g = grp_by_key.get(str(c0.data(Qt.ItemDataRole.UserRole)))
                if g and g.checkable:
                    c0.setCheckState(Qt.CheckState.Checked if g.checked else Qt.CheckState.Unchecked)
                    self.folder_table.item(row, 1).setText(g.col_target)
                    self.folder_table.item(row, 3).setText(g.col_size)

            by_key = {it.key: it for it in snapshot.items}
            for row in range(self.item_table.rowCount()):
                c0 = self.item_table.item(row, 0)
                if not c0:
                    continue
                k = str(c0.data(Qt.ItemDataRole.UserRole))
                it = by_key.get(k)
                if it and it.checkable:
                    state = Qt.CheckState.Checked if it.checked else Qt.CheckState.Unchecked
                    c0.setCheckState(state)
                    li = self._thumb_items_by_path.get(k)
                    if li is not None:
                        li.setCheckState(state)
            self.apply_summary(snapshot)
        finally:
            self._populating = False

    def apply_summary(self, snapshot: PreviewSnapshot) -> None:
        self.summary_label.setText(snapshot.summary_text)
        if snapshot.warnings:
            self.warnings_label.setText("\n".join(snapshot.warnings))
            self.warnings_label.show()
        else:
            self.warnings_label.hide()

    def open_lightbox(self, info: LightboxInfo, tr: Callable[..., str], parent_styled: QWidget) -> None:
        try:
            st = info.path.stat()
            sz = logger.format_size(st.st_size)
            mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        except OSError:
            sz, mtime = "-", "-"
        thumb = self.thumb_loader.load_thumbnail(info.path, companion_paths=info.companions, max_size=720)
        meta = tr("LightboxMeta", str(info.path), sz, mtime, info.source_text or thumb.source, info.companions_text)
        dlg = LightboxDialog(tr("LightboxTitle"), meta, thumb.image_bytes, parent=parent_styled)
        dlg.exec()

    def _enqueue_visible_thumbs(self) -> None:
        total = len(self._thumb_specs)
        if total == 0 or self.preview_stack.currentIndex() != 0:
            return
        vp = self.thumb_list.viewport().rect()
        if not self.thumb_list.isVisible() or vp.width() <= 0 or vp.height() <= 0:
            start, end = 0, min(total, 60)
        else:
            sb = self.thumb_list.verticalScrollBar()
            if sb.maximum() > 0 and sb.value() >= max(0, sb.maximum() - 16):
                end = total
                start = max(0, total - 80)
            else:
                top_idx = self.thumb_list.indexAt(vp.topLeft()).row()
                bot_idx = max(
                    self.thumb_list.indexAt(vp.bottomRight()).row(),
                    self.thumb_list.indexAt(QPoint(vp.left() + 20, max(vp.top(), vp.bottom() - 20))).row(),
                )
                if top_idx < 0 and bot_idx < 0:
                    start, end = 0, min(total, 60)
                else:
                    lo = top_idx if top_idx >= 0 else 0
                    hi = bot_idx if bot_idx >= lo else min(total - 1, lo + 48)
                    start = max(0, lo - 12)
                    end = min(total, hi + 24)
        for idx in range(start, end):
            if idx not in self._thumb_requested_rows:
                self._thumb_requested_rows.add(idx)
                path, companions = self._thumb_specs[idx]
                task = ThumbTask(
                    self._preview_gen, self.thumb_loader, path, companions, 180, self.thumb_signals
                )
                self.thumb_pool.start(task)

    def _on_thumb_ready(self, gen: int, path_str: str, res: ThumbnailResult) -> None:
        if gen != self._preview_gen or not res.ok:
            return
        it = self._thumb_items_by_path.get(path_str)
        if it is None:
            return
        pm = QPixmap()
        if pm.loadFromData(res.image_bytes):
            it.setIcon(QIcon(pm))

    def _on_folder_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating or item.column() != 0:
            return
        self.groupToggled.emit(str(item.data(Qt.ItemDataRole.UserRole) or ""), item.checkState() == Qt.CheckState.Checked)

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating or item.column() != 0:
            return
        self.itemToggled.emit(str(item.data(Qt.ItemDataRole.UserRole) or ""), item.checkState() == Qt.CheckState.Checked)

    def _on_thumb_item_changed(self, item: QListWidgetItem) -> None:
        if self._populating:
            return
        self.itemToggled.emit(str(item.data(Qt.ItemDataRole.UserRole) or ""), item.checkState() == Qt.CheckState.Checked)

    def _on_table_double_clicked(self, row: int, _col: int) -> None:
        c0 = self.item_table.item(row, 0)
        if c0:
            self.inspectRequested.emit(str(c0.data(Qt.ItemDataRole.UserRole) or ""))
