from __future__ import annotations

from collections import OrderedDict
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
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListView,
    QMenu,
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

from app.core import logger, raw_preview
from app.core.models import ThumbnailResult
from app.core.thumbnails import ThumbnailLoader
from app.ui import icons
from app.ui.theme import ThemeSpec, build_theme_spec
from app.ui.widgets import LightboxDialog
from app.ui.workflows import LightboxInfo, PreviewItemRow, PreviewSnapshot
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
    group_key: str = ""
    size_bytes: int = 0
    badge_text: str = ""
    badge_kind: str = ""
    is_orphan: bool = False
    star_rating: int = 0
    orig_index: int = 0
    time_text: str = ""
    short_time_text: str = ""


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
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        base_font = painter.font()
        base_pt = base_font.pointSize()
        title_font = QFont(base_font)
        if base_pt > 8:
            title_font.setPointSize(max(8, base_pt - 1))
        sub_font = QFont(base_font)
        if base_pt > 8:
            sub_font.setPointSize(max(7, base_pt - 2))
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

            if self._view.hasFocus() and ent.index == self._view._focused_idx:
                focus_pen = QPen(QColor(spec.text_primary), 1.4, Qt.PenStyle.DotLine)
                painter.setPen(focus_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                f_rect = QRectF(img_rect).adjusted(2.5, 2.5, -2.5, -2.5)
                fpath = QPainterPath()
                fpath.addRoundedRect(f_rect, 6.5, 6.5)
                painter.drawPath(fpath)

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
                        QColor(spec.accent_fg),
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

            # Embedded top-left status/star/orphan badge pill inside image corner
            if ent.badge_text and img_rect.width() >= 58 and img_rect.height() >= 48:
                bf = QFont(base_font)
                if base_pt > 8:
                    bf.setPointSize(max(7, base_pt - 2))
                bf.setWeight(QFont.Weight.DemiBold)
                bfm = QFontMetrics(bf)
                bw = min(img_rect.width() - 38, bfm.horizontalAdvance(ent.badge_text) + 12)
                if bw >= 24:
                    brect = QRect(img_rect.left() + 7, img_rect.top() + 7, bw, 18)
                    bpath = QPainterPath()
                    bpath.addRoundedRect(QRectF(brect), 9.0, 9.0)
                    if ent.badge_kind == "warn":
                        painter.fillPath(bpath, QColor(217, 119, 6, 222))
                        painter.setPen(QColor("#FFFFFF"))
                    elif ent.badge_kind == "star":
                        painter.fillPath(bpath, QColor(20, 20, 24, 196))
                        painter.setPen(QColor("#FBBF24"))
                    else:
                        painter.fillPath(bpath, QColor(24, 24, 28, 175))
                        painter.setPen(QColor("#F5F5F7"))
                    painter.setFont(bf)
                    btxt = bfm.elidedText(ent.badge_text, Qt.TextElideMode.ElideRight, brect.width() - 8)
                    painter.drawText(brect, Qt.AlignmentFlag.AlignCenter, btxt)

            # Single-line compact footer: Filename + Time side-by-side, compact Size on right
            fw = footer_rect.width()
            size_label = ""
            if fw >= 134 and ent.size_text:
                size_label = ent.size_text
            elif fw >= 92 and ent.size_text:
                size_label = _compact_size_text(ent.size_text)

            time_label = ""
            if ent.time_text:
                if fw >= 245:
                    time_label = ent.time_text
                elif fw >= 160:
                    time_label = ent.short_time_text
                elif fw >= 106 and len(ent.short_time_text) >= 5:
                    time_label = ent.short_time_text[-5:]

            sub_w = (sub_fm.horizontalAdvance(size_label) + 5) if size_label else 0
            time_w = (sub_fm.horizontalAdvance(time_label) + 6) if time_label else 0
            name_max_w = max(32, fw - sub_w - time_w - 3)
            title_rect = QRect(footer_rect.left() + 1, footer_rect.top(), name_max_w, footer_rect.height())

            title_font.setWeight(QFont.Weight.DemiBold if (is_checked or not ent.checkable) else QFont.Weight.Normal)
            title_fm = QFontMetrics(title_font)
            painter.setFont(title_font)
            painter.setPen(QColor(spec.text_primary if (is_checked or not ent.checkable) else spec.text_muted))
            elided = title_fm.elidedText(ent.display_name, Qt.TextElideMode.ElideMiddle, title_rect.width())
            painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)

            if time_label:
                drawn_w = min(name_max_w, title_fm.horizontalAdvance(elided))
                time_rect = QRect(
                    footer_rect.left() + 1 + drawn_w + 5,
                    footer_rect.top(),
                    max(0, fw - sub_w - drawn_w - 8),
                    footer_rect.height(),
                )
                if time_rect.width() >= 24:
                    painter.setFont(sub_font)
                    painter.setPen(QColor(spec.text_disabled if (ent.checkable and not is_checked) else spec.text_muted))
                    t_elided = sub_fm.elidedText(time_label, Qt.TextElideMode.ElideLeft, time_rect.width())
                    painter.drawText(time_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t_elided)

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
    entryInspectRequested = Signal(int)
    entryRated = Signal(int, int)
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
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.verticalScrollBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._entries: list[_ThumbEntry] = []
        self._entry_by_key: dict[str, _ThumbEntry] = {}
        self._target_row_h: int = 156
        self._hover_key: str | None = None
        self._pressed_idx: int | None = None
        self._focused_idx: int = -1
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
        self._focused_idx = 0 if entries else -1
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
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if event.button() == Qt.MouseButton.LeftButton:
            ent = self._entry_at_pos(event.position().toPoint())
            self._pressed_idx = ent.index if ent is not None else None
            if ent is not None:
                self._set_focused_idx(ent.index)
        super().mousePressEvent(event)

    def _set_focused_idx(self, new_idx: int) -> None:
        if not self._entries:
            self._focused_idx = -1
            return
        clamped = max(0, min(len(self._entries) - 1, int(new_idx)))
        old_idx = self._focused_idx
        self._focused_idx = clamped
        if 0 <= old_idx < len(self._entries):
            self.repaint_entry(old_idx)
        self.repaint_entry(clamped)
        r_idx = self._entries[clamped].row_index
        if 0 <= r_idx < self._model.rowCount():
            self.scrollTo(self._model.index(r_idx, 0), QAbstractItemView.ScrollHint.EnsureVisible)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if not self._entries:
            super().keyPressEvent(event)
            return
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
            super().keyPressEvent(event)
            return
        k = event.key()
        cur = self._focused_idx if 0 <= self._focused_idx < len(self._entries) else 0
        if k in (Qt.Key.Key_Left, Qt.Key.Key_A):
            self._set_focused_idx(cur - 1)
            return
        if k in (Qt.Key.Key_Right, Qt.Key.Key_D):
            self._set_focused_idx(cur + 1)
            return
        if k in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_W, Qt.Key.Key_S):
            cur_ent = self._entries[cur]
            cur_row = self._model.row_at(cur_ent.row_index)
            step_dir = -1 if k in (Qt.Key.Key_Up, Qt.Key.Key_W) else 1
            target_row_idx = cur_ent.row_index + step_dir
            nxt_row = self._model.row_at(target_row_idx)
            if cur_row is not None and nxt_row is not None and nxt_row.tiles:
                cur_cx = next((t.img_rect.center().x() for t in cur_row.tiles if t.entry_index == cur), 0)
                best_tile = min(nxt_row.tiles, key=lambda t: abs(t.img_rect.center().x() - cur_cx))
                self._set_focused_idx(best_tile.entry_index)
            return
        if k == Qt.Key.Key_PageUp:
            self._set_focused_idx(cur - 4)
            return
        if k == Qt.Key.Key_PageDown:
            self._set_focused_idx(cur + 4)
            return
        if k == Qt.Key.Key_Space:
            self._set_focused_idx(cur)
            self.entryClicked.emit(cur)
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._set_focused_idx(cur)
            self.entryInspectRequested.emit(cur)
            return
        if Qt.Key.Key_0 <= k <= Qt.Key.Key_5:
            self._set_focused_idx(cur)
            self.entryRated.emit(cur, k - Qt.Key.Key_0)
            return
        super().keyPressEvent(event)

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
    itemRated = Signal(str, int)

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
        self._pixmap_lru: OrderedDict[str, _ThumbEntry] = OrderedDict()
        self._all_entries: list[_ThumbEntry] = []
        self._all_rows_by_key: dict[str, PreviewItemRow] = {}
        self._thumb_specs: list[tuple[Path, tuple[Path, ...]]] = []
        self._thumb_requested_rows: set[int] = set()
        self._last_thumb_click: tuple[str, bool, float] | None = None
        self._folder_chips: list[QPushButton] = []
        self._all_folder_chip: QPushButton | None = None
        self._active_folder_filter: str | None = None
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
        ctrl_col = QVBoxLayout(controls_bar)
        ctrl_col.setContentsMargins(0, 0, 0, 0)
        ctrl_col.setSpacing(6)
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(6)

        self.cmb_filter = QComboBox(controls_bar)
        self.cmb_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_filter.setMinimumContentsLength(10)
        for fk in ("all", "checked", "unchecked", "orphan", "rated", "unrated"):
            self.cmb_filter.addItem("", fk)
        self.cmb_filter.currentIndexChanged.connect(lambda _i: self._apply_filters_and_sort())

        self.cmb_sort = QComboBox(controls_bar)
        self.cmb_sort.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_sort.setMinimumContentsLength(9)
        for sk in ("default", "name", "size_desc"):
            self.cmb_sort.addItem("", sk)
        self.cmb_sort.currentIndexChanged.connect(lambda _i: self._apply_filters_and_sort())

        self.zoom_slider = QSlider(Qt.Orientation.Horizontal, controls_bar)
        self.zoom_slider.setRange(118, 224)
        self.zoom_slider.setValue(156)
        self.zoom_slider.setFixedWidth(58)
        self.zoom_slider.valueChanged.connect(self._on_zoom_changed)

        self.btn_view_grid = QPushButton(controls_bar)
        self.btn_view_grid.setObjectName("ViewGridBtn")
        self.btn_view_grid.setIconSize(QSize(13, 13))
        self.btn_view_grid.setCheckable(True)
        self.btn_view_grid.setChecked(True)
        self.btn_view_grid.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_view_list = QPushButton(controls_bar)
        self.btn_view_list.setObjectName("ViewListBtn")
        self.btn_view_list.setIconSize(QSize(13, 13))
        self.btn_view_list.setCheckable(True)
        self.btn_view_list.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_view_grid.clicked.connect(lambda: self._switch_preview_mode(0))
        self.btn_view_list.clicked.connect(lambda: self._switch_preview_mode(1))

        view_toggle = QHBoxLayout()
        view_toggle.setSpacing(0)
        view_toggle.addWidget(self.btn_view_grid)
        view_toggle.addWidget(self.btn_view_list)

        self.btn_select_all = QPushButton(controls_bar)
        self.btn_select_all.setObjectName("GhostBtn")
        self.btn_select_all.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_unselect_all = QPushButton(controls_bar)
        self.btn_unselect_all.setObjectName("GhostBtn")
        self.btn_unselect_all.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_select_all.clicked.connect(lambda: self._emit_select_scope(True))
        self.btn_unselect_all.clicked.connect(lambda: self._emit_select_scope(False))

        # Split into balanced flex layout so buttons never crush at 840px / 150% DPI.
        head_row.addWidget(self.cmb_filter, stretch=1)
        head_row.addWidget(self.cmb_sort, stretch=1)
        head_row.addStretch(0)
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(6)
        row2.addWidget(self.zoom_slider)
        row2.addStretch(1)
        row2.addLayout(view_toggle)
        row2.addWidget(self.btn_select_all)
        row2.addWidget(self.btn_unselect_all)
        ctrl_col.addLayout(head_row)
        ctrl_col.addLayout(row2)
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
        self.folder_scroll.viewport().setAutoFillBackground(True)
        self.folder_strip_host = QWidget(self.folder_scroll)
        self.folder_strip_host.setObjectName("FolderStripHost")
        self.folder_strip_host.setAutoFillBackground(True)
        self.folder_strip_lay = QHBoxLayout(self.folder_strip_host)
        self.folder_strip_lay.setContentsMargins(2, 2, 2, 8)
        self.folder_strip_lay.setSpacing(7)
        self.folder_strip_lay.addStretch(1)
        self.folder_scroll.setWidget(self.folder_strip_host)

        self.txt_search = QLineEdit(self.folder_bar)
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setFixedWidth(138)
        self.txt_search.textChanged.connect(lambda _t: self._apply_filters_and_sort())

        self.btn_toggle_folder_table = QPushButton(self.folder_bar)
        self.btn_toggle_folder_table.setObjectName("GhostBtn")
        self.btn_toggle_folder_table.setCheckable(True)
        self.btn_toggle_folder_table.toggled.connect(self._on_toggle_folder_table)
        self.btn_toggle_folder_table.hide()

        fb_lay.addWidget(self.folder_scroll, stretch=1)
        fb_lay.addWidget(self.txt_search)
        fb_lay.addWidget(self.btn_toggle_folder_table)
        self.folder_bar.hide()
        lay.addWidget(self.folder_bar)

        self.folder_table = QTableWidget(0, 5, self)
        self.folder_table.setAlternatingRowColors(True)
        self.folder_table.setShowGrid(False)
        self.folder_table.verticalHeader().setVisible(False)
        self.folder_table.verticalHeader().setDefaultSectionSize(
            max(26, self.folder_table.fontMetrics().height() + 10)
        )
        self.folder_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.folder_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        fhdr = self.folder_table.horizontalHeader()
        fhdr.setMinimumSectionSize(56)
        fhdr.setStretchLastSection(False)
        fhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.folder_table.setColumnWidth(0, 170)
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
        self.thumb_list.entryInspectRequested.connect(self._on_thumb_entry_inspect)
        self.thumb_list.entryRated.connect(self._on_thumb_entry_rated)
        self.thumb_list.visibleRangeInvalidated.connect(self._enqueue_visible_thumbs)
        self.thumb_list.verticalScrollBar().valueChanged.connect(lambda _v: self._enqueue_visible_thumbs())
        self.thumb_list.verticalScrollBar().rangeChanged.connect(lambda _a, _b: self._enqueue_visible_thumbs())

        self.item_table = QTableWidget(0, 5, self)
        self.item_table.setAlternatingRowColors(True)
        self.item_table.setShowGrid(False)
        self.item_table.verticalHeader().setVisible(False)
        self.item_table.verticalHeader().setDefaultSectionSize(
            max(26, self.item_table.fontMetrics().height() + 10)
        )
        self.item_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.item_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        ihdr = self.item_table.horizontalHeader()
        ihdr.setMinimumSectionSize(56)
        ihdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.item_table.setColumnWidth(0, 210)
        for col in (1, 2, 3, 4):
            ihdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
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
        filter_keys = ("FilterAll", "FilterChecked", "FilterUnchecked", "FilterOrphan", "FilterRated", "FilterUnrated")
        for idx, k in enumerate(filter_keys):
            self.cmb_filter.setItemText(idx, tr(k))
        self.txt_search.setPlaceholderText(tr("SearchPlaceholder"))
        sort_keys = ("SortDefault", "SortName", "SortSizeDesc")
        for idx, k in enumerate(sort_keys):
            self.cmb_sort.setItemText(idx, tr(k))
        if self._all_folder_chip is not None:
            self._all_folder_chip.setText(tr("FolderAllChip", len(self._all_entries)))
            self._all_folder_chip.setMinimumWidth(
                self._all_folder_chip.fontMetrics().horizontalAdvance(self._all_folder_chip.text()) + 34
            )
        self.folder_table.setHorizontalHeaderLabels(
            [tr("ColFolder"), tr("ColCheckedDel"), tr("ColKeep"), tr("ColSize"), tr("ColNotes")]
        )
        self.item_table.setHorizontalHeaderLabels(
            [tr("ColFile"), tr("ColTime"), tr("ColSize"), tr("ColRating"), tr("ColAction")]
        )

    def _switch_preview_mode(self, idx: int) -> None:
        self.preview_stack.setCurrentIndex(idx)
        self.btn_view_grid.setChecked(idx == 0)
        self.btn_view_list.setChecked(idx == 1)
        self._refresh_view_icons()
        if idx == 0:
            self._enqueue_visible_thumbs()

    def reset_filters(self) -> None:
        self._active_folder_filter = None
        self.cmb_filter.blockSignals(True)
        self.cmb_filter.setCurrentIndex(0)
        self.cmb_filter.blockSignals(False)
        self.txt_search.blockSignals(True)
        self.txt_search.clear()
        self.txt_search.blockSignals(False)

    def _emit_select_scope(self, checked: bool) -> None:
        fmode = str(self.cmb_filter.currentData() or "all")
        q_txt = self.txt_search.text().strip()
        if fmode != "all" or q_txt:
            for ent in list(self.thumb_list._entries):
                if ent.checkable and ent.key:
                    self.itemToggled.emit(ent.key, checked)
            return
        if self._active_folder_filter is not None:
            self.groupToggled.emit(self._active_folder_filter, checked)
        else:
            self.allToggled.emit(checked)

    def _clear_folder_chips(self) -> None:
        if self._all_folder_chip is not None:
            self.folder_strip_lay.removeWidget(self._all_folder_chip)
            self._all_folder_chip.hide()
            self._all_folder_chip.setParent(None)
            self._all_folder_chip.deleteLater()
            self._all_folder_chip = None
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
        self._active_folder_filter = None
        self._populating = True
        try:
            self._thumb_items_by_path.clear()
            self._pixmap_lru.clear()
            self._all_entries.clear()
            self._all_rows_by_key.clear()
            self._thumb_specs.clear()
            self._thumb_requested_rows.clear()
            self._clear_folder_chips()
            self.folder_bar.hide()
            self.folder_scroll.hide()
            self.btn_toggle_folder_table.hide()
            self.folder_table.setRowCount(0)
            self.folder_table.hide()
            self.txt_search.clear()
            self.item_table.setRowCount(0)
            self.thumb_list.set_entries([])
            self.summary_label.setText(summary_text)
            self.warnings_label.hide()
        finally:
            self._populating = False

    def _fit_folder_table_height(self, group_count: int, item_count: int = 0) -> None:
        self.folder_bar.setVisible(group_count > 0 or item_count > 0)
        self.folder_scroll.setVisible(group_count > 0)
        if group_count <= 0:
            self.btn_toggle_folder_table.hide()
            self.folder_table.hide()
            return
        self.btn_toggle_folder_table.show()
        row_h = max(26, self.folder_table.fontMetrics().height() + 10)
        self.folder_table.verticalHeader().setDefaultSectionSize(row_h)
        exact_h = min(180, 32 + group_count * row_h + 10)
        self.folder_table.setMinimumHeight(min(76, exact_h))
        self.folder_table.setMaximumHeight(exact_h)
        self.folder_table.setVisible(self.btn_toggle_folder_table.isChecked())

    def _on_folder_chip_filter(self, group_key: str | None) -> None:
        self._active_folder_filter = group_key
        if self._all_folder_chip is not None:
            self._all_folder_chip.setChecked(group_key is None)
        for chip in self._folder_chips:
            chip.setChecked(str(chip.property("group_key") or "") == group_key)
        self._apply_filters_and_sort()

    def _on_folder_chip_context_menu(self, chip: QPushButton, pos: QPoint) -> None:
        gkey = str(chip.property("group_key") or "")
        if not gkey:
            return
        menu = QMenu(chip)
        act_chk = menu.addAction(self._tr("MenuCheckFolder"))
        act_unchk = menu.addAction(self._tr("MenuUncheckFolder"))
        chosen = menu.exec(chip.mapToGlobal(pos))
        if chosen is act_chk:
            self.groupToggled.emit(gkey, True)
        elif chosen is act_unchk:
            self.groupToggled.emit(gkey, False)

    def _populate_item_table(self, entries: list[_ThumbEntry]) -> None:
        prev = self._populating
        self._populating = True
        try:
            self.item_table.setRowCount(0)
            for row, ent in enumerate(entries):
                it = self._all_rows_by_key.get(ent.key)
                if it is None:
                    continue
                self.item_table.insertRow(row)
                c0 = QTableWidgetItem(it.display_name)
                if it.checkable:
                    c0.setFlags(c0.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    c0.setCheckState(Qt.CheckState.Checked if ent.checked else Qt.CheckState.Unchecked)
                c0.setData(Qt.ItemDataRole.UserRole, it.key)
                c0.setToolTip(it.tooltip)
                self.item_table.setItem(row, 0, c0)
                self.item_table.setItem(row, 1, QTableWidgetItem(ent.time_text or "-"))
                self.item_table.setItem(row, 2, QTableWidgetItem(it.size_text))
                self.item_table.setItem(row, 3, QTableWidgetItem(it.rating_text))
                self.item_table.setItem(row, 4, QTableWidgetItem(it.status_text))
        finally:
            self._populating = prev

    def _apply_filters_and_sort(self) -> None:
        if not self._all_entries:
            self.thumb_list.set_entries([])
            self._populate_item_table([])
            return
        fmode = str(self.cmb_filter.currentData() or "all")
        smode = str(self.cmb_sort.currentData() or "default")
        gfilter = self._active_folder_filter
        q_txt = self.txt_search.text().strip().lower()

        visible: list[_ThumbEntry] = []
        for ent in self._all_entries:
            if gfilter is not None and ent.group_key != gfilter:
                continue
            if q_txt and q_txt not in ent.display_name.lower() and q_txt not in ent.tooltip.lower():
                continue
            if fmode == "checked" and not ent.checked:
                continue
            if fmode == "unchecked" and ent.checked:
                continue
            if fmode == "orphan" and not ent.is_orphan:
                continue
            if fmode == "rated" and ent.star_rating < 1:
                continue
            if fmode == "unrated" and ent.star_rating >= 1:
                continue
            visible.append(ent)

        if smode == "name":
            visible.sort(key=lambda e: e.display_name.lower())
        elif smode == "size_desc":
            visible.sort(key=lambda e: (-e.size_bytes, e.orig_index))
        else:
            visible.sort(key=lambda e: e.orig_index)

        for ent in self._all_entries:
            ent.index = -1
            ent.row_index = -1
        for idx, ent in enumerate(visible):
            ent.index = idx

        self.thumb_list.set_entries(visible)
        self._populate_item_table(visible)
        self._enqueue_visible_thumbs()

    def render(self, snapshot: PreviewSnapshot) -> None:
        self._reflow_timer.stop()
        self._preview_gen += 1
        self.thumb_pool.clear()
        self._last_thumb_click = None
        self._active_folder_filter = None
        self._populating = True
        try:
            self._thumb_items_by_path.clear()
            self._pixmap_lru.clear()
            self._all_entries.clear()
            self._all_rows_by_key.clear()
            self._thumb_specs.clear()
            self._thumb_requested_rows.clear()
            self._clear_folder_chips()
            self.folder_table.setRowCount(0)
            self.item_table.setRowCount(0)

            if snapshot.groups:
                all_chip = QPushButton(self._tr("FolderAllChip", len(snapshot.items)), self.folder_strip_host)
                all_chip.setObjectName("FolderChip")
                all_chip.setCheckable(True)
                all_chip.setChecked(True)
                all_chip.setCursor(Qt.CursorShape.PointingHandCursor)
                all_chip.setMinimumWidth(all_chip.fontMetrics().horizontalAdvance(all_chip.text()) + 34)
                all_chip.clicked.connect(lambda _c=False: self._on_folder_chip_filter(None))
                self.folder_strip_lay.insertWidget(self.folder_strip_lay.count() - 1, all_chip)
                self._all_folder_chip = all_chip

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
                    chip.setChecked(False)
                    chip.setProperty("group_key", grp.key)
                    chip.setCursor(Qt.CursorShape.PointingHandCursor)
                    chip.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                    chip.setMinimumWidth(chip.fontMetrics().horizontalAdvance(chip.text()) + 34)
                    chip.clicked.connect(lambda _c=False, k=grp.key: self._on_folder_chip_filter(k))
                    chip.customContextMenuRequested.connect(
                        lambda pos, b=chip: self._on_folder_chip_context_menu(b, pos)
                    )
                    self.folder_strip_lay.insertWidget(self.folder_strip_lay.count() - 1, chip)
                    self._folder_chips.append(chip)

            self._fit_folder_table_height(len(snapshot.groups), len(snapshot.items))

            for row, it in enumerate(snapshot.items):
                title = next((ln.strip() for ln in it.display_name.splitlines() if ln.strip()), it.display_name)
                t_full, t_short = "", ""
                try:
                    dt_mod = datetime.fromtimestamp(it.primary_path.stat().st_mtime)
                    t_full = dt_mod.strftime("%Y-%m-%d %H:%M")
                    t_short = dt_mod.strftime("%m-%d %H:%M")
                except OSError:
                    pass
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
                    group_key=it.group_key,
                    size_bytes=it.size_bytes,
                    badge_text=it.badge_text,
                    badge_kind=it.badge_kind,
                    is_orphan=it.is_orphan,
                    star_rating=it.star_rating,
                    orig_index=row,
                    time_text=t_full,
                    short_time_text=t_short,
                )
                self._all_entries.append(ent)
                self._all_rows_by_key[it.key] = it
                self._thumb_items_by_path[it.key] = ent
                self._thumb_specs.append((it.primary_path, it.companion_images))

            self._apply_filters_and_sort()
            self.apply_summary(snapshot)
        finally:
            self._populating = False
        if snapshot.items and not self.txt_search.hasFocus() and self.preview_stack.currentIndex() == 0:
            self.thumb_list.setFocus()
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
                    self.folder_table.item(row, 2).setText(g.col_keep)
                    self.folder_table.item(row, 3).setText(g.col_size)
                    self.folder_table.item(row, 4).setText(g.col_notes)
            for chip in self._folder_chips:
                g = grp_by_key.get(str(chip.property("group_key") or ""))
                if g:
                    chip.setText(f"{g.name} ({g.col_target})")
                    chip.setMinimumWidth(chip.fontMetrics().horizontalAdvance(chip.text()) + 34)

            by_key = {it.key: it for it in snapshot.items}
            for k, it in by_key.items():
                self._all_rows_by_key[k] = it
                ent = self._thumb_items_by_path.get(k)
                if ent is not None:
                    ent.checkable = bool(it.checkable)
                    ent.checked = bool(it.checked)
                    ent.star_rating = it.star_rating
                    ent.badge_text = it.badge_text
                    ent.badge_kind = it.badge_kind

            for row in range(self.item_table.rowCount()):
                c0 = self.item_table.item(row, 0)
                if not c0:
                    continue
                k = str(c0.data(Qt.ItemDataRole.UserRole))
                it = by_key.get(k)
                if it:
                    flags = c0.flags()
                    if it.checkable:
                        c0.setFlags(flags | Qt.ItemFlag.ItemIsUserCheckable)
                        c0.setCheckState(Qt.CheckState.Checked if it.checked else Qt.CheckState.Unchecked)
                    else:
                        c0.setFlags(flags & ~Qt.ItemFlag.ItemIsUserCheckable)
                        c0.setCheckState(Qt.CheckState.Unchecked)
                    r_cell = self.item_table.item(row, 3)
                    if r_cell is not None:
                        r_cell.setText(it.rating_text)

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

    def _build_lightbox_payload(
        self, info: LightboxInfo, max_size: int = 720
    ) -> tuple[str, bytes]:
        try:
            st = info.path.stat()
            sz = logger.format_size(st.st_size)
            mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        except OSError:
            sz, mtime = "-", "-"
        thumb = self.thumb_loader.load_thumbnail(info.path, companion_paths=info.companions, max_size=max_size)
        meta = self._tr("LightboxMeta", str(info.path), sz, mtime, info.source_text or thumb.source, info.companions_text)
        return meta, thumb.image_bytes

    def open_lightbox(
        self,
        info: LightboxInfo,
        tr: Callable[..., str],
        parent_styled: QWidget,
        inspect_resolver: Callable[[str], LightboxInfo] | None = None,
        rate_handler: Callable[[str, int], int | None] | None = None,
    ) -> None:
        meta, img_bytes = self._build_lightbox_payload(info, max_size=720)
        visible = list(self.thumb_list._entries)
        cur_idx = 0
        cur_checked = False
        cur_checkable = False
        cur_rating = 0
        target_key = str(info.path)
        for i, ent in enumerate(visible):
            if ent.key == target_key:
                cur_idx = i
                cur_checked = ent.checked
                cur_checkable = ent.checkable
                cur_rating = ent.star_rating
                break

        def _load_idx(idx: int, max_sz: int) -> tuple[str, bytes, bool, bool]:
            ent = visible[idx]
            resolved = inspect_resolver(ent.key) if inspect_resolver is not None else LightboxInfo(
                ent.primary_path, ent.companion_images, "", "-"
            )
            m, b = self._build_lightbox_payload(resolved, max_size=max_sz)
            return m, b, ent.checked, ent.checkable

        def _toggle_idx(idx: int, new_state: bool) -> None:
            ent = visible[idx]
            if not ent.checkable:
                return
            ent.checked = new_state
            self.thumb_list.repaint_entry(ent.index)
            self.itemToggled.emit(ent.key, new_state)

        def _exif_idx(idx: int) -> str:
            ent = visible[idx]
            return raw_preview.read_exif_summary(
                ent.primary_path,
                self.thumb_loader.exiftool_path,
                ent.companion_images,
            )

        def _rate_idx(idx: int, stars: int) -> bool:
            if rate_handler is None:
                return False
            ent = visible[idx]
            res = rate_handler(ent.key, stars)
            if res is None:
                return False
            self.thumb_list.repaint_entry(ent.index)
            return True

        dlg = LightboxDialog(
            tr("LightboxTitle"),
            meta,
            img_bytes,
            parent=parent_styled,
            items_count=max(1, len(visible)),
            current_index=cur_idx,
            checked=cur_checked,
            checkable=cur_checkable,
            initial_rating=cur_rating,
            load_at_index=_load_idx if visible else None,
            on_toggle_checked=_toggle_idx if visible else None,
            load_exif_at_index=_exif_idx if visible else None,
            rating_at_index=(lambda idx: visible[idx].star_rating) if visible else None,
            on_rate_star=_rate_idx if (visible and rate_handler is not None) else None,
            labels={
                "prev": tr("LightboxPrev"),
                "next": tr("LightboxNext"),
                "compare": tr("LightboxCompare"),
                "pin_a": tr("LightboxPinA"),
                "exif": tr("LightboxExif"),
                "pane_a": tr("LightboxPaneA"),
                "pane_b": tr("LightboxPaneB"),
                "zoom_actual": tr("LightboxZoomActual"),
                "zoom_fit": tr("LightboxZoomFit"),
                "checked": tr("LightboxChecked"),
                "unchecked": tr("LightboxUnchecked"),
                "close": tr("LightboxClose"),
                "pos": tr("LightboxPos"),
                "star_tip": tr("LightboxStarTip"),
            },
        )
        dlg.exec()
        if visible and 0 <= dlg._cur_index < len(visible):
            target_ent = visible[dlg._cur_index]
            self.thumb_list._set_focused_idx(target_ent.index)
            if 0 <= target_ent.index < self.item_table.rowCount():
                self.item_table.selectRow(target_ent.index)

    def _enqueue_visible_thumbs(self) -> None:
        if not self._all_entries or self.preview_stack.currentIndex() != 0:
            return
        start, end = self.thumb_list.visible_entry_range()
        for vis_idx in range(start, end):
            ent = self.thumb_list.entry(vis_idx)
            if ent is None:
                continue
            orig_idx = ent.orig_index
            if orig_idx not in self._thumb_requested_rows:
                self._thumb_requested_rows.add(orig_idx)
                task = ThumbTask(
                    self._preview_gen, self.thumb_loader, ent.primary_path, ent.companion_images, 360, self.thumb_signals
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
            self._pixmap_lru.pop(path_str, None)
            self._pixmap_lru[path_str] = ent
            while len(self._pixmap_lru) > 400:
                _old_k, old_ent = self._pixmap_lru.popitem(last=False)
                if old_ent is not ent:
                    old_ent.pixmap = None
                    self._thumb_requested_rows.discard(old_ent.orig_index)
            new_aspect = _clamp_aspect(pm.width() / pm.height())
            if abs(new_aspect - ent.aspect) > 0.03:
                ent.aspect = new_aspect
                if not self._reflow_timer.isActive():
                    self._reflow_timer.start()
            elif ent.index >= 0:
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

    def _on_thumb_entry_rated(self, entry_idx: int, stars: int) -> None:
        ent = self.thumb_list.entry(entry_idx)
        if ent is not None and ent.key:
            self.itemRated.emit(ent.key, stars)

    def _on_thumb_entry_inspect(self, entry_idx: int) -> None:
        ent = self.thumb_list.entry(entry_idx)
        if ent is not None and ent.key:
            self.inspectRequested.emit(ent.key)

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
