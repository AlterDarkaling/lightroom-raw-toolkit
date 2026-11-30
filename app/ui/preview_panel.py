from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import time
from typing import Callable

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListView,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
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


@dataclass
class _ThumbEntry:
    index: int
    key: str
    display_name: str
    size_text: str
    tooltip: str
    primary_path: Path
    companion_images: tuple[Path, ...]
    checked: bool
    checkable: bool
    aspect: float = 1.5
    pixmap: QPixmap | None = None
    row_index: int = -1


@dataclass(frozen=True)
class _PlacedTile:
    entry_index: int
    img_rect: QRect
    footer_rect: QRect
    hit_rect: QRect


@dataclass(frozen=True)
class _JustifiedRow:
    row_index: int
    row_height: int
    photo_height: int
    tiles: tuple[_PlacedTile, ...]


def _clamp_aspect(aspect: float) -> float:
    return max(0.46, min(2.35, float(aspect)))


def _compact_size_text(size_text: str) -> str:
    return (
        size_text.replace(" MB", "M")
        .replace(" GB", "G")
        .replace(" KB", "K")
        .replace(" B", "B")
    )


def pack_justified_rows(
    entries: list[_ThumbEntry],
    avail_w: int,
    target_h: int,
    *,
    gap_x: int = 10,
    footer_h: int = 22,
    row_gap_y: int = 12,
    left_pad: int = 6,
) -> list[_JustifiedRow]:
    """Pack mixed-aspect photos into edge-to-edge justified horizontal rows."""
    if not entries:
        return []

    usable_w = max(220, int(avail_w) - left_pad * 2)
    eff_target_h = min(int(target_h), max(96, int(usable_w * 0.44)))

    rows: list[_JustifiedRow] = []
    current_indices: list[int] = []
    ratio_sum = 0.0

    def _finalize_row(indices: list[int], photo_h: int, full_row: bool) -> None:
        r_idx = len(rows)
        x = left_pad
        top = 4
        placed: list[_PlacedTile] = []
        n = len(indices)
        for pos, e_idx in enumerate(indices):
            ent = entries[e_idx]
            ent.row_index = r_idx
            if full_row and pos == n - 1:
                w = max(56, (left_pad + usable_w) - x)
            else:
                w = max(56, int(round(photo_h * ent.aspect)))
            img_rect = QRect(x, top, w, photo_h)
            footer_rect = QRect(x, top + photo_h + 4, w, footer_h - 4)
            hit_rect = QRect(x, top, w, photo_h + footer_h)
            placed.append(_PlacedTile(e_idx, img_rect, footer_rect, hit_rect))
            x += w + gap_x
        total_h = top + photo_h + footer_h + row_gap_y
        rows.append(_JustifiedRow(r_idx, total_h, photo_h, tuple(placed)))

    for idx, ent in enumerate(entries):
        aspect = _clamp_aspect(ent.aspect)
        if not current_indices:
            current_indices = [idx]
            ratio_sum = aspect
            # Handle extreme single-item wide pano on ultra-narrow viewports
            if ratio_sum * eff_target_h >= usable_w:
                h_single = max(72, int(round(usable_w / ratio_sum)))
                _finalize_row(current_indices, h_single, full_row=True)
                current_indices = []
                ratio_sum = 0.0
            continue

        new_sum = ratio_sum + aspect
        gaps_with = gap_x * len(current_indices)
        est_w_with = new_sum * eff_target_h + gaps_with

        if est_w_with >= usable_w:
            gaps_without = gap_x * max(0, len(current_indices) - 1)
            h_without = (usable_w - gaps_without) / max(0.2, ratio_sum)
            h_with = (usable_w - gaps_with) / max(0.2, new_sum)
            if h_without <= eff_target_h * 1.38 and abs(h_without - eff_target_h) < abs(h_with - eff_target_h):
                _finalize_row(current_indices, max(72, int(round(h_without))), full_row=True)
                current_indices = [idx]
                ratio_sum = aspect
            else:
                current_indices.append(idx)
                _finalize_row(current_indices, max(72, int(round(h_with))), full_row=True)
                current_indices = []
                ratio_sum = 0.0
        else:
            current_indices.append(idx)
            ratio_sum = new_sum

    if current_indices:
        gaps_rem = gap_x * max(0, len(current_indices) - 1)
        fit_h = (usable_w - gaps_rem) / max(0.2, ratio_sum)
        if fit_h <= eff_target_h * 1.15:
            _finalize_row(current_indices, max(72, int(round(fit_h))), full_row=True)
        else:
            _finalize_row(current_indices, max(72, int(round(eff_target_h))), full_row=False)

    return rows


class JustifiedRowModel(QAbstractListModel):
    """Virtual row model backing JustifiedGalleryView for thousands of thumbnails at 60fps."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._entries: list[_ThumbEntry] = []
        self._rows: list[_JustifiedRow] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        if role == Qt.ItemDataRole.UserRole:
            return self._rows[index.row()]
        return None

    def set_entries_and_rows(self, entries: list[_ThumbEntry], rows: list[_JustifiedRow]) -> None:
        self.beginResetModel()
        self._entries = entries
        self._rows = rows
        self.endResetModel()

    def set_rows(self, rows: list[_JustifiedRow]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def emit_row_changed(self, row_idx: int) -> None:
        if 0 <= row_idx < len(self._rows):
            idx = self.index(row_idx, 0)
            self.dataChanged.emit(idx, idx)

    def row_at(self, row_idx: int) -> _JustifiedRow | None:
        if 0 <= row_idx < len(self._rows):
            return self._rows[row_idx]
        return None


class JustifiedRowDelegate(QStyledItemDelegate):
    """macOS Photos style frameless rounded photo tiles with embedded corner checkmarks."""

    def __init__(self, view: JustifiedGalleryView, parent=None) -> None:
        super().__init__(parent)
        self._view = view
        self._spec: ThemeSpec = build_theme_spec("auto")

    def set_theme(self, spec: ThemeSpec) -> None:
        self._spec = spec

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        jrow = index.data(Qt.ItemDataRole.UserRole)
        vp_w = max(240, self._view.viewport().width())
        if isinstance(jrow, _JustifiedRow):
            return QSize(vp_w, jrow.row_height)
        return QSize(vp_w, 160)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        jrow = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(jrow, _JustifiedRow):
            return

        entries = self._view._entries
        hover_key = self._view._hover_key
        spec = self._spec
        origin = option.rect.topLeft()

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        base_font = painter.font()
        title_font = QFont(base_font)
        if title_font.pointSizeF() > 8.5:
            title_font.setPointSizeF(title_font.pointSizeF() - 0.6)
        sub_font = QFont(base_font)
        if sub_font.pointSizeF() > 8.5:
            sub_font.setPointSizeF(sub_font.pointSizeF() - 1.3)
        sub_fm = QFontMetrics(sub_font)

        for tile in jrow.tiles:
            if not (0 <= tile.entry_index < len(entries)):
                continue
            ent = entries[tile.entry_index]
            is_checked = ent.checked
            is_hover = ent.key == hover_key
            img_rect = tile.img_rect.translated(origin)
            footer_rect = tile.footer_rect.translated(origin)

            clip_path = QPainterPath()
            clip_path.addRoundedRect(QRectF(img_rect), 8.5, 8.5)

            # Photo surface (zero outer frame gap, DPI-exact drawPixmap mapping full source rect)
            if ent.pixmap is not None and not ent.pixmap.isNull():
                pm = ent.pixmap
                painter.save()
                painter.setClipPath(clip_path)
                if ent.checkable and not is_checked:
                    painter.setOpacity(0.95 if is_hover else 0.74)
                painter.drawPixmap(QRectF(img_rect), pm, QRectF(0.0, 0.0, float(pm.width()), float(pm.height())))
                painter.restore()
            else:
                painter.fillPath(clip_path, QColor(spec.thumb_card_bg))

            # Tight border hugging image perimeter directly
            ring_rect = QRectF(img_rect).adjusted(0.8, 0.8, -0.8, -0.8)
            ring_path = QPainterPath()
            ring_path.addRoundedRect(ring_rect, 8.0, 8.0)
            if ent.checkable and is_checked:
                painter.setPen(QPen(QColor(spec.accent), 2.3))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(ring_path)
            elif is_hover:
                painter.setPen(QPen(QColor(spec.hairline_strong), 1.4))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(ring_path)
            else:
                painter.setPen(QPen(QColor(spec.hairline), 0.9))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(ring_path)

            # Embedded top-right macOS circular checkmark badge inside image corner
            if ent.checkable and img_rect.width() >= 48 and img_rect.height() >= 48:
                badge = QRect(img_rect.right() - 27, img_rect.top() + 7, 20, 20)
                if is_checked:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(0, 0, 0, 72))
                    painter.drawEllipse(badge.translated(0, 1))
                    painter.setPen(QPen(QColor(255, 255, 255, 240), 1.6))
                    painter.setBrush(QColor(spec.accent))
                    painter.drawEllipse(badge)
                    chk_pen = QPen(
                        QColor("#FFFFFF"),
                        1.85,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                    painter.setPen(chk_pen)
                    cx, cy = badge.left(), badge.top()
                    painter.drawLine(QPoint(cx + 5, cy + 10), QPoint(cx + 8, cy + 14))
                    painter.drawLine(QPoint(cx + 8, cy + 14), QPoint(cx + 15, cy + 6))
                else:
                    painter.setPen(QPen(QColor(255, 255, 255, 215), 1.5))
                    painter.setBrush(QColor(18, 18, 22, 92))
                    painter.drawEllipse(badge)

            # Hover bottom-right quick zoom pill inside image corner
            if is_hover and img_rect.width() >= 54 and img_rect.height() >= 54:
                zb = QRect(img_rect.right() - 28, img_rect.bottom() - 28, 21, 21)
                zpath = QPainterPath()
                zpath.addRoundedRect(QRectF(zb), 5.5, 5.5)
                painter.fillPath(zpath, QColor(16, 16, 20, 148))
                painter.setPen(QPen(QColor("#FFFFFF"), 1.45))
                painter.drawLine(QPoint(zb.left() + 6, zb.bottom() - 6), QPoint(zb.right() - 6, zb.top() + 6))
                painter.drawLine(QPoint(zb.right() - 10, zb.top() + 6), QPoint(zb.right() - 6, zb.top() + 6))
                painter.drawLine(QPoint(zb.right() - 6, zb.top() + 6), QPoint(zb.right() - 6, zb.top() + 10))

            # Single-line compact footer (responsive to narrow portrait tiles)
            fw = footer_rect.width()
            size_label = ""
            if fw >= 134 and ent.size_text:
                size_label = ent.size_text
            elif fw >= 92 and ent.size_text:
                size_label = _compact_size_text(ent.size_text)

            sub_w = (sub_fm.horizontalAdvance(size_label) + 5) if size_label else 0
            title_rect = QRect(footer_rect.left() + 1, footer_rect.top(), max(32, fw - sub_w - 2), footer_rect.height())

            title_font.setWeight(QFont.Weight.DemiBold if (is_checked or not ent.checkable) else QFont.Weight.Normal)
            painter.setFont(title_font)
            painter.setPen(QColor(spec.text_primary if (is_checked or not ent.checkable) else spec.text_muted))
            elided = QFontMetrics(title_font).elidedText(ent.display_name, Qt.TextElideMode.ElideMiddle, title_rect.width())
            painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)

            if size_label:
                sub_rect = QRect(footer_rect.right() - sub_w, footer_rect.top(), sub_w, footer_rect.height())
                painter.setFont(sub_font)
                painter.setPen(QColor(spec.text_disabled if (ent.checkable and not is_checked) else spec.text_muted))
                painter.drawText(sub_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, size_label)

        painter.restore()


class JustifiedGalleryView(QListView):
    """Virtualized row-justified gallery supporting mixed portrait/landscape & HiDPI clarity."""

    entryClicked = Signal(int)
    entryDoubleClicked = Signal(int)
    visibleRangeInvalidated = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ThumbGrid")
        self.setViewMode(QListView.ViewMode.ListMode)
        self.setUniformItemSizes(False)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)

        self._entries: list[_ThumbEntry] = []
        self._entry_by_key: dict[str, _ThumbEntry] = {}
        self._target_row_h: int = 156
        self._hover_key: str | None = None
        self._pressed_idx: int | None = None
        self._last_avail_w: int = -1

        self._model = JustifiedRowModel(self)
        self.setModel(self._model)
        self._delegate = JustifiedRowDelegate(self, self)
        self.setItemDelegate(self._delegate)

    def set_theme(self, spec: ThemeSpec) -> None:
        self._delegate.set_theme(spec)
        self.viewport().update()

    def set_target_row_height(self, row_h: int) -> None:
        clamped = max(108, min(230, int(row_h)))
        if clamped != self._target_row_h:
            self._target_row_h = clamped
            self.reflow(preserve_anchor=True)

    def target_row_height(self) -> int:
        return self._target_row_h

    def count(self) -> int:
        return len(self._entries)

    def entry_count(self) -> int:
        return len(self._entries)

    def row_count(self) -> int:
        return self._model.rowCount()

    def entry(self, idx: int) -> _ThumbEntry | None:
        return self._entries[idx] if 0 <= idx < len(self._entries) else None

    def entry_by_key(self, key: str) -> _ThumbEntry | None:
        return self._entry_by_key.get(key)

    def placed_tile_rect(self, entry_idx: int) -> QRect | None:
        """Return viewport-space image rect for test inspection or hit verification."""
        if not (0 <= entry_idx < len(self._entries)):
            return None
        r_idx = self._entries[entry_idx].row_index
        jrow = self._model.row_at(r_idx)
        if jrow is None:
            return None
        row_rect = self.visualRect(self._model.index(r_idx, 0))
        for tile in jrow.tiles:
            if tile.entry_index == entry_idx:
                return tile.img_rect.translated(row_rect.topLeft())
        return None

    def set_entries(self, entries: list[_ThumbEntry]) -> None:
        self._entries = entries
        self._entry_by_key = {e.key: e for e in entries}
        self._hover_key = None
        self._pressed_idx = None
        avail_w = self._effective_viewport_width()
        self._last_avail_w = avail_w
        rows = pack_justified_rows(self._entries, avail_w, self._target_row_h)
        self._model.set_entries_and_rows(self._entries, rows)
        self.verticalScrollBar().setValue(0)
        self.visibleRangeInvalidated.emit()

    def _effective_viewport_width(self) -> int:
        vw = self.viewport().width()
        if vw <= 40:
            vw = self.width()
        return max(360, vw)

    def _top_anchor(self) -> tuple[str | None, int]:
        if not self._entries or self._model.rowCount() == 0:
            return (None, 0)
        top_idx = self.indexAt(QPoint(12, 8))
        if not top_idx.isValid():
            return (None, 0)
        jrow = self._model.row_at(top_idx.row())
        if jrow is None or not jrow.tiles:
            return (None, 0)
        first_entry = self._entries[jrow.tiles[0].entry_index]
        row_rect = self.visualRect(top_idx)
        return (first_entry.key, -row_rect.top())

    def reflow(self, *, preserve_anchor: bool = True) -> None:
        if not self._entries:
            self._model.set_rows([])
            return
        anchor_key, anchor_offset = self._top_anchor() if preserve_anchor else (None, 0)
        avail_w = self._effective_viewport_width()
        self._last_avail_w = avail_w
        rows = pack_justified_rows(self._entries, avail_w, self._target_row_h)
        self._model.set_rows(rows)

        if anchor_key and anchor_key in self._entry_by_key:
            r_idx = self._entry_by_key[anchor_key].row_index
            if 0 <= r_idx < self._model.rowCount():
                row_y = sum(r.row_height for r in rows[:r_idx]) + anchor_offset
                self.verticalScrollBar().setValue(max(0, row_y))
        self.visibleRangeInvalidated.emit()

    def repaint_entry(self, entry_idx: int) -> None:
        if 0 <= entry_idx < len(self._entries):
            self._model.emit_row_changed(self._entries[entry_idx].row_index)

    def _entry_at_pos(self, pos: QPoint) -> _ThumbEntry | None:
        idx = self.indexAt(pos)
        if not idx.isValid():
            return None
        jrow = self._model.row_at(idx.row())
        if jrow is None:
            return None
        row_rect = self.visualRect(idx)
        local_pt = QPoint(pos.x() - row_rect.left(), pos.y() - row_rect.top())
        for tile in jrow.tiles:
            if tile.hit_rect.contains(local_pt) and 0 <= tile.entry_index < len(self._entries):
                return self._entries[tile.entry_index]
        return None

    def visible_entry_range(self) -> tuple[int, int]:
        total = len(self._entries)
        if total == 0:
            return (0, 0)
        vp = self.viewport().rect()
        if not self.isVisible() or vp.width() <= 0 or vp.height() <= 0:
            return (0, min(total, 60))
        top_idx = self.indexAt(QPoint(12, 4)).row()
        bot_idx = self.indexAt(QPoint(12, max(4, vp.bottom() - 8))).row()
        r_lo = top_idx if top_idx >= 0 else 0
        r_hi = bot_idx if bot_idx >= r_lo else self._model.rowCount() - 1
        r_lo = max(0, min(r_lo, max(0, self._model.rowCount() - 1)))
        r_hi = max(r_lo, min(r_hi, max(0, self._model.rowCount() - 1)))
        j_lo = self._model.row_at(r_lo)
        j_hi = self._model.row_at(r_hi)
        if not j_lo or not j_hi or not j_lo.tiles or not j_hi.tiles:
            return (0, min(total, 60))
        lo = max(0, j_lo.tiles[0].entry_index - 12)
        hi = min(total, j_hi.tiles[-1].entry_index + 25)
        return (lo, hi)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        new_w = self._effective_viewport_width()
        if abs(new_w - self._last_avail_w) >= 2:
            self.reflow(preserve_anchor=True)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        ent = self._entry_at_pos(event.position().toPoint())
        new_hover = ent.key if ent is not None else None
        if new_hover != self._hover_key:
            old_key = self._hover_key
            self._hover_key = new_hover
            if old_key and old_key in self._entry_by_key:
                self.repaint_entry(self._entry_by_key[old_key].index)
            if new_hover and new_hover in self._entry_by_key:
                self.repaint_entry(self._entry_by_key[new_hover].index)
            self.setCursor(Qt.CursorShape.PointingHandCursor if ent is not None else Qt.CursorShape.ArrowCursor)
            self.setToolTip(ent.tooltip if ent is not None else "")
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        old_key = self._hover_key
        self._hover_key = None
        if old_key and old_key in self._entry_by_key:
            self.repaint_entry(self._entry_by_key[old_key].index)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            ent = self._entry_at_pos(event.position().toPoint())
            self._pressed_idx = ent.index if ent is not None else None
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._pressed_idx is not None:
            ent = self._entry_at_pos(event.position().toPoint())
            pressed = self._pressed_idx
            self._pressed_idx = None
            if ent is not None and ent.index == pressed:
                self.entryClicked.emit(ent.index)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            ent = self._entry_at_pos(event.position().toPoint())
            if ent is not None:
                self.entryDoubleClicked.emit(ent.index)
        super().mouseDoubleClickEvent(event)

    def click_entry(self, entry_idx: int) -> None:
        if 0 <= entry_idx < len(self._entries):
            self.entryClicked.emit(entry_idx)

    def double_click_entry(self, entry_idx: int) -> None:
        if 0 <= entry_idx < len(self._entries):
            self.entryDoubleClicked.emit(entry_idx)


class PreviewPanel(QWidget):
    """Minimalist Apple Photos right-hand gallery canvas (stats, folder chips/table, justified grid, list)."""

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
        self._thumb_items_by_path: dict[str, _ThumbEntry] = {}
        self._thumb_specs: list[tuple[Path, tuple[Path, ...]]] = []
        self._thumb_requested_rows: set[int] = set()
        self._last_thumb_click: tuple[str, bool, float] | None = None
        self._folder_chips: list[QPushButton] = []
        self._tr: Callable[..., str] = lambda k, *_a: k
        self._polarity = "light"

        self._reflow_timer = QTimer(self)
        self._reflow_timer.setSingleShot(True)
        self._reflow_timer.setInterval(32)
        self._reflow_timer.timeout.connect(self._on_debounced_reflow)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # Row 1: Clean summary line + view actions bar separated vertically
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
        self.zoom_slider.setRange(118, 224)
        self.zoom_slider.setValue(156)
        self.zoom_slider.setFixedWidth(84)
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

        # Horizontal Folder Chip Strip with slim 5px scrollbar cleanly below pills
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
        self.thumb_list = JustifiedGalleryView(self)
        self.thumb_list.set_target_row_height(156)
        self.thumb_list.entryClicked.connect(self._on_thumb_entry_clicked)
        self.thumb_list.entryDoubleClicked.connect(self._on_thumb_entry_double_clicked)
        self.thumb_list.visibleRangeInvalidated.connect(self._enqueue_visible_thumbs)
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

    def _on_zoom_changed(self, val: int) -> None:
        self.thumb_list.set_target_row_height(val)

    def _on_debounced_reflow(self) -> None:
        self.thumb_list.reflow(preserve_anchor=True)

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
        self.thumb_list.set_theme(spec)
        self._refresh_view_icons()

    def _refresh_view_icons(self) -> None:
        active_grid = self.btn_view_grid.isChecked()
        inactive_tone = "light" if self._polarity == "dark" else "dark"
        active_tone = "dark" if (self._polarity == "dark") else "white"
        self.btn_view_grid.setIcon(icons.load_ui_icon("grid", active_tone if active_grid else inactive_tone))
        self.btn_view_list.setIcon(icons.load_ui_icon("list", inactive_tone if active_grid else active_tone))

    def shutdown(self) -> None:
        self._reflow_timer.stop()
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
        self._reflow_timer.stop()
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
            self.thumb_list.set_entries([])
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
        self._reflow_timer.stop()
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

            entries: list[_ThumbEntry] = []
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

                title = next((ln.strip() for ln in it.display_name.splitlines() if ln.strip()), it.display_name)
                ent = _ThumbEntry(
                    index=row,
                    key=it.key,
                    display_name=title,
                    size_text=it.size_text,
                    tooltip=it.tooltip,
                    primary_path=it.primary_path,
                    companion_images=it.companion_images,
                    checked=bool(it.checked),
                    checkable=bool(it.checkable),
                )
                entries.append(ent)
                self._thumb_items_by_path[it.key] = ent
                self._thumb_specs.append((it.primary_path, it.companion_images))

            self.thumb_list.set_entries(entries)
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
                    ent = self._thumb_items_by_path.get(k)
                    if ent is not None:
                        ent.checked = bool(it.checked)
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
        start, end = self.thumb_list.visible_entry_range()
        for idx in range(start, end):
            if idx not in self._thumb_requested_rows:
                self._thumb_requested_rows.add(idx)
                path, companions = self._thumb_specs[idx]
                task = ThumbTask(
                    self._preview_gen, self.thumb_loader, path, companions, 360, self.thumb_signals
                )
                self.thumb_pool.start(task)

    def _on_thumb_ready(self, gen: int, path_str: str, res: ThumbnailResult) -> None:
        if gen != self._preview_gen or not res.ok:
            return
        ent = self._thumb_items_by_path.get(path_str)
        if ent is None:
            return
        pm = QPixmap()
        if pm.loadFromData(res.image_bytes) and pm.width() > 0 and pm.height() > 0:
            ent.pixmap = pm
            new_aspect = _clamp_aspect(pm.width() / pm.height())
            if abs(new_aspect - ent.aspect) > 0.03:
                ent.aspect = new_aspect
                if not self._reflow_timer.isActive():
                    self._reflow_timer.start()
            else:
                self.thumb_list.repaint_entry(ent.index)

    def _on_folder_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating or item.column() != 0:
            return
        self.groupToggled.emit(str(item.data(Qt.ItemDataRole.UserRole) or ""), item.checkState() == Qt.CheckState.Checked)

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating or item.column() != 0:
            return
        self.itemToggled.emit(str(item.data(Qt.ItemDataRole.UserRole) or ""), item.checkState() == Qt.CheckState.Checked)

    def _on_thumb_entry_clicked(self, entry_idx: int) -> None:
        if self._populating:
            return
        ent = self.thumb_list.entry(entry_idx)
        if ent is None or not ent.checkable or not ent.key:
            return
        pre = ent.checked
        new_state = not pre
        self._last_thumb_click = (ent.key, pre, time.monotonic())
        ent.checked = new_state
        self.thumb_list.repaint_entry(entry_idx)
        self.itemToggled.emit(ent.key, new_state)

    def _on_thumb_entry_double_clicked(self, entry_idx: int) -> None:
        ent = self.thumb_list.entry(entry_idx)
        if ent is None or not ent.key:
            return
        last = self._last_thumb_click
        self._last_thumb_click = None
        if last is not None and last[0] == ent.key and (time.monotonic() - last[2]) <= 0.65:
            pre = last[1]
            if ent.checked != pre:
                ent.checked = pre
                self.thumb_list.repaint_entry(entry_idx)
                self.itemToggled.emit(ent.key, pre)
        self.inspectRequested.emit(ent.key)

    def _on_table_double_clicked(self, row: int, _col: int) -> None:
        c0 = self.item_table.item(row, 0)
        if c0:
            self.inspectRequested.emit(str(c0.data(Qt.ItemDataRole.UserRole) or ""))
