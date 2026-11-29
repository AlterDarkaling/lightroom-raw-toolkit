from __future__ import annotations

from datetime import datetime
from pathlib import Path
import time
from typing import Callable

from PySide6.QtCore import QModelIndex, QPoint, QRect, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core import logger
from app.core.models import ThumbnailResult
from app.core.thumbnails import ThumbnailLoader
from app.ui import icons
from app.ui.theme import ThemeSpec, build_theme_spec
from app.ui.widgets import LightboxDialog
from app.ui.workflows import LightboxInfo, PreviewSnapshot
from app.workers import ThumbSignals, ThumbTask

_ROLE_CHECKED = Qt.ItemDataRole.UserRole + 1
_ROLE_CHECKABLE = Qt.ItemDataRole.UserRole + 2
_ROLE_SUBTITLE = Qt.ItemDataRole.UserRole + 3


class ThumbCardDelegate(QStyledItemDelegate):
    """Minimalist Apple Photos photo tile with rounded clipping, corner badge, and single-line footer."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._spec: ThemeSpec = build_theme_spec("auto")
        self._tile_w: int = 170

    def set_theme(self, spec: ThemeSpec) -> None:
        self._spec = spec

    def set_tile_width(self, w: int) -> None:
        self._tile_w = max(130, min(250, int(w)))

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        img_h = int(round(self._tile_w * 0.66))
        return QSize(self._tile_w + 10, img_h + 34)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        spec = self._spec
        tile = option.rect.adjusted(5, 4, -5, -4)
        raw_checked = index.data(_ROLE_CHECKED)
        is_checked = True if raw_checked is None else bool(raw_checked)
        raw_checkable = index.data(_ROLE_CHECKABLE)
        is_checkable = True if raw_checkable is None else bool(raw_checkable)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        img_box = QRect(tile.left(), tile.top(), tile.width(), max(60, tile.height() - 26))
        frame_path = QPainterPath()
        frame_path.addRoundedRect(img_box.x(), img_box.y(), img_box.width(), img_box.height(), 10.0, 10.0)

        painter.fillPath(frame_path, QColor(spec.thumb_card_bg))
        if is_checked:
            soft = _parse_rgba(spec.accent_soft_bg, fallback=QColor(spec.accent))
            if soft.alpha() == 255:
                soft.setAlpha(20)
            painter.fillPath(frame_path, soft)

        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            pm = icon.pixmap(img_box.size())
            if not pm.isNull():
                inner = img_box.adjusted(2, 2, -2, -2)
                scaled = pm.scaled(
                    inner.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                sx = max(0, (scaled.width() - inner.width()) // 2)
                sy = max(0, (scaled.height() - inner.height()) // 2)
                cropped = scaled.copy(sx, sy, min(inner.width(), scaled.width()), min(inner.height(), scaled.height()))
                painter.save()
                clip_path = QPainterPath()
                clip_path.addRoundedRect(inner.x(), inner.y(), inner.width(), inner.height(), 8.0, 8.0)
                painter.setClipPath(clip_path)
                if not is_checked:
                    painter.setOpacity(0.55)
                painter.drawPixmap(inner.left(), inner.top(), cropped)
                painter.restore()
                painter.setOpacity(1.0)

        if is_checked:
            painter.setPen(QPen(QColor(spec.accent), 2.0))
            painter.drawPath(frame_path)
        elif is_hover:
            painter.setPen(QPen(QColor(spec.hairline_strong), 1.3))
            painter.drawPath(frame_path)
        else:
            painter.setPen(QPen(QColor(spec.hairline), 1.0))
            painter.drawPath(frame_path)

        # Top-right circular status badge dot
        if is_checkable:
            dot = QRect(img_box.right() - 24, img_box.top() + 8, 17, 17)
            if is_checked:
                painter.setPen(QPen(QColor(spec.bg_canvas), 1.6))
                painter.setBrush(QColor(spec.accent))
                painter.drawEllipse(dot)
                chk_pen = QPen(
                    QColor(spec.accent_fg),
                    1.8,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
                painter.setPen(chk_pen)
                cx, cy = dot.left(), dot.top()
                painter.drawLine(QPoint(cx + 4, cy + 8), QPoint(cx + 7, cy + 12))
                painter.drawLine(QPoint(cx + 7, cy + 12), QPoint(cx + 13, cy + 5))
            else:
                hollow_fill = QColor(12, 12, 16, 130) if spec.polarity == "dark" else QColor(255, 255, 255, 215)
                painter.setPen(QPen(QColor(spec.hairline_strong), 1.4))
                painter.setBrush(hollow_fill)
                painter.drawEllipse(dot)

        # Hover quick-zoom hint badge in bottom-right corner
        if is_hover:
            zb = QRect(img_box.right() - 26, img_box.bottom() - 26, 20, 20)
            zpath = QPainterPath()
            zpath.addRoundedRect(zb.x(), zb.y(), zb.width(), zb.height(), 5.0, 5.0)
            painter.fillPath(zpath, QColor(0, 0, 0, 140))
            painter.setPen(QPen(QColor("#FFFFFF"), 1.4))
            painter.drawLine(QPoint(zb.left() + 6, zb.bottom() - 6), QPoint(zb.right() - 6, zb.top() + 6))
            painter.drawLine(QPoint(zb.right() - 10, zb.top() + 6), QPoint(zb.right() - 6, zb.top() + 6))
            painter.drawLine(QPoint(zb.right() - 6, zb.top() + 6), QPoint(zb.right() - 6, zb.top() + 10))

        # Single-line metadata footer: Filename (left, bold) + Size (right, muted)
        raw_text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        title = lines[0] if lines else raw_text
        subtitle = str(index.data(_ROLE_SUBTITLE) or (lines[1] if len(lines) > 1 else ""))

        meta_y = img_box.bottom() + 4
        sub_font = QFont(painter.font())
        if sub_font.pointSizeF() > 8.5:
            sub_font.setPointSizeF(sub_font.pointSizeF() - 1.2)
        sub_fm = QFontMetrics(sub_font)
        sub_w = sub_fm.horizontalAdvance(subtitle) + 6 if subtitle else 0

        title_rect = QRect(tile.left() + 2, meta_y, max(40, tile.width() - sub_w - 6), 19)
        title_font = QFont(painter.font())
        if title_font.pointSizeF() > 8.5:
            title_font.setPointSizeF(title_font.pointSizeF() - 0.6)
        title_font.setWeight(QFont.Weight.DemiBold if is_checked else QFont.Weight.Normal)
        painter.setFont(title_font)
        painter.setPen(QColor(spec.text_primary if is_checked else spec.text_muted))
        elided_title = QFontMetrics(title_font).elidedText(title, Qt.TextElideMode.ElideMiddle, title_rect.width())
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_title)

        if subtitle:
            sub_rect = QRect(tile.right() - sub_w, meta_y, sub_w, 19)
            painter.setFont(sub_font)
            painter.setPen(QColor(spec.text_disabled if not is_checked else spec.text_muted))
            painter.drawText(sub_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, subtitle)
        painter.restore()


def _parse_rgba(val: str, fallback: QColor) -> QColor:
    s = (val or "").strip()
    if s.startswith("rgba(") and s.endswith(")"):
        parts = [p.strip() for p in s[5:-1].split(",")]
        if len(parts) == 4:
            try:
                r, g, b = int(parts[0]), int(parts[1]), int(parts[2])
                a_f = float(parts[3])
                a = int(round(a_f * 255)) if a_f <= 1.0 else int(round(a_f))
                return QColor(r, g, b, max(0, min(255, a)))
            except ValueError:
                pass
    c = QColor(s)
    return c if c.isValid() else fallback


class PreviewPanel(QWidget):
    """Minimalist Apple Photos right-hand gallery canvas (stats, folder chips/table, zoomable grid, list)."""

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
        self._last_thumb_click: tuple[str, bool, float] | None = None
        self._folder_chips: list[QPushButton] = []
        self._tr: Callable[..., str] = lambda k, *_a: k
        self._polarity = "light"

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # Row 1: Clean single/wrapped summary line + view actions bar separated vertically
        self.summary_label = QLabel(self)
        self.summary_label.setObjectName("StatBig")
        self.summary_label.setWordWrap(True)
        self.summary_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay.addWidget(self.summary_label)

        controls_bar = QWidget(self)
        controls_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        head_row = QHBoxLayout(controls_bar)
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(8)

        self.btn_toggle_folder_table = QPushButton(controls_bar)
        self.btn_toggle_folder_table.setObjectName("GhostBtn")
        self.btn_toggle_folder_table.setCheckable(True)
        self.btn_toggle_folder_table.toggled.connect(self._on_toggle_folder_table)
        self.btn_toggle_folder_table.hide()

        self.zoom_slider = QSlider(Qt.Orientation.Horizontal, controls_bar)
        self.zoom_slider.setRange(136, 232)
        self.zoom_slider.setValue(170)
        self.zoom_slider.setFixedWidth(78)
        self.zoom_slider.valueChanged.connect(self._on_zoom_changed)

        self.btn_view_grid = QPushButton(controls_bar)
        self.btn_view_grid.setObjectName("ViewGridBtn")
        self.btn_view_grid.setIconSize(QSize(13, 13))
        self.btn_view_grid.setCheckable(True)
        self.btn_view_grid.setChecked(True)
        self.btn_view_list = QPushButton(controls_bar)
        self.btn_view_list.setObjectName("ViewListBtn")
        self.btn_view_list.setIconSize(QSize(13, 13))
        self.btn_view_list.setCheckable(True)
        self.btn_view_grid.clicked.connect(lambda: self._switch_preview_mode(0))
        self.btn_view_list.clicked.connect(lambda: self._switch_preview_mode(1))

        view_toggle = QHBoxLayout()
        view_toggle.setSpacing(0)
        view_toggle.addWidget(self.btn_view_grid)
        view_toggle.addWidget(self.btn_view_list)

        self.btn_select_all = QPushButton(controls_bar)
        self.btn_select_all.setObjectName("GhostBtn")
        self.btn_unselect_all = QPushButton(controls_bar)
        self.btn_unselect_all.setObjectName("GhostBtn")
        self.btn_select_all.clicked.connect(lambda: self.allToggled.emit(True))
        self.btn_unselect_all.clicked.connect(lambda: self.allToggled.emit(False))

        head_row.addWidget(self.btn_toggle_folder_table)
        head_row.addStretch(1)
        head_row.addWidget(self.zoom_slider)
        head_row.addLayout(view_toggle)
        head_row.addWidget(self.btn_select_all)
        head_row.addWidget(self.btn_unselect_all)
        lay.addWidget(controls_bar)

        self.warnings_label = QLabel(self)
        self.warnings_label.setObjectName("WarningsBanner")
        self.warnings_label.setWordWrap(True)
        self.warnings_label.hide()
        lay.addWidget(self.warnings_label)

        # Horizontal Folder Chip Strip with slim 5px scrollbar cleanly below pills (never collides)
        self.folder_bar = QWidget(self)
        self.folder_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.folder_bar.setFixedHeight(44)
        fb_lay = QHBoxLayout(self.folder_bar)
        fb_lay.setContentsMargins(0, 0, 0, 0)
        fb_lay.setSpacing(6)

        self.folder_scroll = QScrollArea(self.folder_bar)
        self.folder_scroll.setObjectName("FolderScroll")
        self.folder_scroll.setWidgetResizable(True)
        self.folder_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.folder_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.folder_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.folder_scroll.setFixedHeight(44)
        self.folder_scroll.viewport().setAutoFillBackground(False)
        self.folder_strip_host = QWidget(self.folder_scroll)
        self.folder_strip_host.setObjectName("FolderStripHost")
        self.folder_strip_host.setAutoFillBackground(False)
        self.folder_strip_lay = QHBoxLayout(self.folder_strip_host)
        self.folder_strip_lay.setContentsMargins(2, 2, 2, 8)
        self.folder_strip_lay.setSpacing(7)
        self.folder_strip_lay.addStretch(1)
        self.folder_scroll.setWidget(self.folder_strip_host)

        fb_lay.addWidget(self.folder_scroll, stretch=1)
        self.folder_bar.hide()
        lay.addWidget(self.folder_bar)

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
        lay.addWidget(self.folder_table)

        self.preview_stack = QStackedWidget(self)
        self.thumb_list = QListWidget(self)
        self.thumb_list.setObjectName("ThumbGrid")
        self.thumb_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumb_list.setUniformItemSizes(True)
        self.thumb_list.setMovement(QListWidget.Movement.Static)
        self.thumb_list.setSpacing(4)
        self.thumb_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.thumb_list.setWordWrap(False)
        self.thumb_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.thumb_list.setMouseTracking(True)
        self.thumb_list.setCursor(Qt.CursorShape.PointingHandCursor)
        self._thumb_delegate = ThumbCardDelegate(self.thumb_list)
        self.thumb_list.setItemDelegate(self._thumb_delegate)
        self._apply_thumb_tile_width(170)
        self.thumb_list.itemClicked.connect(self._on_thumb_clicked)
        self.thumb_list.itemDoubleClicked.connect(self._on_thumb_double_clicked)
        self.thumb_list.verticalScrollBar().valueChanged.connect(lambda _v: self._enqueue_visible_thumbs())
        self.thumb_list.verticalScrollBar().rangeChanged.connect(lambda _a, _b: self._enqueue_visible_thumbs())

        self.item_table = QTableWidget(0, 4, self)
        self.item_table.setAlternatingRowColors(True)
        self.item_table.setShowGrid(False)
        self.item_table.verticalHeader().setVisible(False)
        self.item_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.item_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.item_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.item_table.itemChanged.connect(self._on_table_item_changed)
        self.item_table.cellDoubleClicked.connect(self._on_table_double_clicked)

        self.preview_stack.addWidget(self.thumb_list)
        self.preview_stack.addWidget(self.item_table)
        lay.addWidget(self.preview_stack, stretch=1)

    def _apply_thumb_tile_width(self, w: int) -> None:
        self._thumb_delegate.set_tile_width(w)
        img_h = int(round(w * 0.66))
        self.thumb_list.setIconSize(QSize(w - 4, img_h))
        self.thumb_list.setGridSize(QSize(w + 10, img_h + 34))

    def _on_zoom_changed(self, val: int) -> None:
        self._apply_thumb_tile_width(val)
        self.thumb_list.doItemsLayout()
        self.thumb_list.viewport().update()

    def _on_toggle_folder_table(self, checked: bool) -> None:
        has_rows = self.folder_table.rowCount() > 0
        self.folder_table.setVisible(checked and has_rows)
        self.btn_toggle_folder_table.setText(
            self._tr("FolderTableToggleHide") if checked else self._tr("FolderTableToggleShow")
        )

    def set_exiftool_path(self, exiftool_path: Path | None) -> None:
        self.thumb_loader.exiftool_path = exiftool_path

    def apply_theme(self, spec: ThemeSpec) -> None:
        self._polarity = spec.polarity
        self._thumb_delegate.set_theme(spec)
        self._refresh_view_icons()
        self.thumb_list.viewport().update()

    def _refresh_view_icons(self) -> None:
        active_grid = self.btn_view_grid.isChecked()
        inactive_tone = "light" if self._polarity == "dark" else "dark"
        active_tone = "dark" if (self._polarity == "dark") else "white"
        self.btn_view_grid.setIcon(icons.load_ui_icon("grid", active_tone if active_grid else inactive_tone))
        self.btn_view_list.setIcon(icons.load_ui_icon("list", inactive_tone if active_grid else active_tone))

    def shutdown(self) -> None:
        self._preview_gen += 1
        self.thumb_pool.clear()
        self.thumb_pool.waitForDone(2000)
        self.thumb_loader.cleanup()

    def retranslate(self, tr: Callable[..., str]) -> None:
        self._tr = tr
        self.btn_view_grid.setText(tr("ViewGridShort"))
        self.btn_view_list.setText(tr("ViewListShort"))
        self.btn_select_all.setText(tr("BtnSelectAll"))
        self.btn_unselect_all.setText(tr("BtnUnselectAll"))
        self.btn_toggle_folder_table.setText(
            tr("FolderTableToggleHide") if self.btn_toggle_folder_table.isChecked() else tr("FolderTableToggleShow")
        )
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
        self._refresh_view_icons()
        if idx == 0:
            self._enqueue_visible_thumbs()

    def _clear_folder_chips(self) -> None:
        for b in self._folder_chips:
            self.folder_strip_lay.removeWidget(b)
            b.hide()
            b.setParent(None)
            b.deleteLater()
        self._folder_chips.clear()

    def clear(self, summary_text: str) -> None:
        self._preview_gen += 1
        self.thumb_pool.clear()
        self._last_thumb_click = None
        self._populating = True
        try:
            self._thumb_items_by_path.clear()
            self._thumb_specs.clear()
            self._thumb_requested_rows.clear()
            self._clear_folder_chips()
            self.folder_bar.hide()
            self.btn_toggle_folder_table.hide()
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
            self.folder_bar.hide()
            self.btn_toggle_folder_table.hide()
            self.folder_table.hide()
            return
        self.folder_bar.show()
        self.btn_toggle_folder_table.show()
        exact_h = min(156, 32 + group_count * 26 + 8)
        self.folder_table.setMinimumHeight(min(76, exact_h))
        self.folder_table.setMaximumHeight(exact_h)
        self.folder_table.setVisible(self.btn_toggle_folder_table.isChecked())

    def render(self, snapshot: PreviewSnapshot) -> None:
        self._preview_gen += 1
        self.thumb_pool.clear()
        self._last_thumb_click = None
        self._populating = True
        try:
            self._thumb_items_by_path.clear()
            self._thumb_specs.clear()
            self._thumb_requested_rows.clear()
            self._clear_folder_chips()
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

                if grp.checkable:
                    chip = QPushButton(f"{grp.name} ({grp.col_target})", self.folder_strip_host)
                    chip.setObjectName("FolderChip")
                    chip.setCheckable(True)
                    chip.setChecked(grp.checked)
                    chip.setProperty("group_key", grp.key)
                    chip.setCursor(Qt.CursorShape.PointingHandCursor)
                    chip.setMinimumWidth(chip.fontMetrics().horizontalAdvance(chip.text()) + 34)
                    chip.clicked.connect(lambda c=False, k=grp.key: self.groupToggled.emit(k, c))
                    self.folder_strip_lay.insertWidget(self.folder_strip_lay.count() - 1, chip)
                    self._folder_chips.append(chip)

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

                li = QListWidgetItem(it.display_name)
                li.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                li.setData(Qt.ItemDataRole.UserRole, it.key)
                li.setData(_ROLE_CHECKED, bool(it.checked))
                li.setData(_ROLE_CHECKABLE, bool(it.checkable))
                li.setData(_ROLE_SUBTITLE, it.size_text)
                li.setToolTip(it.tooltip)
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
            for chip in self._folder_chips:
                g = grp_by_key.get(str(chip.property("group_key") or ""))
                if g:
                    chip.setChecked(g.checked)
                    chip.setText(f"{g.name} ({g.col_target})")
                    chip.setMinimumWidth(chip.fontMetrics().horizontalAdvance(chip.text()) + 34)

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
                        li.setData(_ROLE_CHECKED, bool(it.checked))
            self.thumb_list.viewport().update()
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
                    self._preview_gen, self.thumb_loader, path, companions, 220, self.thumb_signals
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

    def _on_thumb_clicked(self, item: QListWidgetItem) -> None:
        if self._populating:
            return
        raw_checkable = item.data(_ROLE_CHECKABLE)
        if raw_checkable is False:
            return
        key = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not key:
            return
        pre = bool(item.data(_ROLE_CHECKED))
        new_state = not pre
        self._last_thumb_click = (key, pre, time.monotonic())
        item.setData(_ROLE_CHECKED, new_state)
        self.thumb_list.viewport().update()
        self.itemToggled.emit(key, new_state)

    def _on_thumb_double_clicked(self, item: QListWidgetItem) -> None:
        key = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not key:
            return
        last = self._last_thumb_click
        self._last_thumb_click = None
        if last is not None and last[0] == key and (time.monotonic() - last[2]) <= 0.65:
            pre = last[1]
            if bool(item.data(_ROLE_CHECKED)) != pre:
                item.setData(_ROLE_CHECKED, pre)
                self.thumb_list.viewport().update()
                self.itemToggled.emit(key, pre)
        self.inspectRequested.emit(key)

    def _on_table_double_clicked(self, row: int, _col: int) -> None:
        c0 = self.item_table.item(row, 0)
        if c0:
            self.inspectRequested.emit(str(c0.data(Qt.ItemDataRole.UserRole) or ""))
