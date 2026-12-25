from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)


class _ZoomPanPane(QScrollArea):
    """Scrollable image pane with click-at-point 1:1 zoom, wheel zoom, drag pan, and normalized sync."""

    zoomToggledAt = Signal(float, float)
    viewSynced = Signal(float, float, float)  # zoom_factor (0=fit), cx_ratio, cy_ratio

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.viewport().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.horizontalScrollBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.verticalScrollBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.img_lbl = QLabel(self)
        self.img_lbl.setObjectName("LightboxImage")
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_lbl.setMinimumSize(220, 220)
        self.img_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWidget(self.img_lbl)

        self._raw_bytes: bytes = b""
        self._pm = QPixmap()
        self._zoom_factor: float = 0.0  # 0.0 = fit window, >0 = pixel scale (1.0 = 1:1)
        self._anchor_ratio: tuple[float, float] = (0.5, 0.5)
        self._dragging = False
        self._drag_moved = False
        self._press_pos = QPoint()
        self._scroll_start = (0, 0)
        self._suppress_sync = False

        self.horizontalScrollBar().valueChanged.connect(self._emit_sync)
        self.verticalScrollBar().valueChanged.connect(self._emit_sync)

    def set_image_bytes(self, image_bytes: bytes) -> None:
        self._raw_bytes = image_bytes
        pm = QPixmap()
        if image_bytes and pm.loadFromData(image_bytes):
            self._pm = pm
        else:
            self._pm = QPixmap()
        self.render_view()

    def set_zoom_factor(self, zoom: float, anchor: tuple[float, float] | None = None, emit: bool = False) -> None:
        self._zoom_factor = max(0.0, min(4.0, float(zoom)))
        if anchor is not None:
            self._anchor_ratio = (max(0.0, min(1.0, anchor[0])), max(0.0, min(1.0, anchor[1])))
        self.render_view()
        if emit:
            self._emit_sync()

    def render_view(self) -> None:
        if self._pm.isNull():
            self.setWidgetResizable(True)
            self.img_lbl.setPixmap(QPixmap())
            self.img_lbl.setText("(Preview unavailable)")
            return
        self.img_lbl.setText("")
        if self._zoom_factor > 0.0:
            self._suppress_sync = True
            try:
                self.setWidgetResizable(False)
                tw = max(1, round(self._pm.width() * self._zoom_factor))
                th = max(1, round(self._pm.height() * self._zoom_factor))
                scaled = (
                    self._pm
                    if abs(self._zoom_factor - 1.0) < 0.01
                    else self._pm.scaled(tw, th, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                )
                self.img_lbl.setPixmap(scaled)
                self.img_lbl.resize(scaled.size())
                self._center_on_ratio(*self._anchor_ratio)
                self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            finally:
                self._suppress_sync = False
        else:
            self._suppress_sync = True
            try:
                self.setWidgetResizable(True)
                vp = self.viewport().size()
                tw = max(240, vp.width() - 12)
                th = max(220, vp.height() - 12)
                scaled = self._pm.scaled(tw, th, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                self.img_lbl.setPixmap(scaled)
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            finally:
                self._suppress_sync = False

    def _center_on_ratio(self, rx: float, ry: float) -> None:
        vp = self.viewport().size()
        lw = max(1, self.img_lbl.width())
        lh = max(1, self.img_lbl.height())
        hbar = self.horizontalScrollBar()
        vbar = self.verticalScrollBar()
        tx = int(round(rx * lw - vp.width() * 0.5))
        ty = int(round(ry * lh - vp.height() * 0.5))
        hbar.setValue(max(hbar.minimum(), min(hbar.maximum(), tx)))
        vbar.setValue(max(vbar.minimum(), min(vbar.maximum(), ty)))

    def current_center_ratio(self) -> tuple[float, float]:
        if self._zoom_factor <= 0.0:
            return (0.5, 0.5)
        vp = self.viewport().size()
        lw = max(1, self.img_lbl.width())
        lh = max(1, self.img_lbl.height())
        cx = (self.horizontalScrollBar().value() + vp.width() * 0.5) / lw
        cy = (self.verticalScrollBar().value() + vp.height() * 0.5) / lh
        return (max(0.0, min(1.0, cx)), max(0.0, min(1.0, cy)))

    def apply_external_sync(self, zoom_factor: float, cx_ratio: float, cy_ratio: float) -> None:
        self._suppress_sync = True
        try:
            self._anchor_ratio = (cx_ratio, cy_ratio)
            if abs(self._zoom_factor - zoom_factor) > 0.01:
                self._zoom_factor = zoom_factor
                self.render_view()
            elif self._zoom_factor > 0.0:
                self._center_on_ratio(cx_ratio, cy_ratio)
        finally:
            self._suppress_sync = False

    def _emit_sync(self, *_args) -> None:
        if self._suppress_sync:
            return
        cx, cy = self.current_center_ratio()
        self.viewSynced.emit(self._zoom_factor, cx, cy)

    def _pos_to_image_ratio(self, vp_pos: QPoint) -> tuple[float, float]:
        pm = self.img_lbl.pixmap()
        if pm.isNull() or pm.width() <= 0 or pm.height() <= 0:
            return (0.5, 0.5)
        lbl_pos = self.img_lbl.mapFrom(self.viewport(), vp_pos)
        if self._zoom_factor > 0.0:
            rx = lbl_pos.x() / max(1, self.img_lbl.width())
            ry = lbl_pos.y() / max(1, self.img_lbl.height())
        else:
            ox = (self.img_lbl.width() - pm.width()) * 0.5
            oy = (self.img_lbl.height() - pm.height()) * 0.5
            rx = (lbl_pos.x() - ox) / max(1, pm.width())
            ry = (lbl_pos.y() - oy) / max(1, pm.height())
        return (max(0.0, min(1.0, rx)), max(0.0, min(1.0, ry)))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._press_pos = event.position().toPoint()
            self._scroll_start = (self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            if self._zoom_factor > 0.0:
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragging and self._zoom_factor > 0.0:
            cur = event.position().toPoint()
            delta = cur - self._press_pos
            if delta.manhattanLength() > 4:
                self._drag_moved = True
                self.horizontalScrollBar().setValue(self._scroll_start[0] - delta.x())
                self.verticalScrollBar().setValue(self._scroll_start[1] - delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            moved = self._drag_moved
            self._dragging = False
            self._drag_moved = False
            self.viewport().setCursor(
                Qt.CursorShape.OpenHandCursor if self._zoom_factor > 0.0 else Qt.CursorShape.PointingHandCursor
            )
            if not moved:
                rx, ry = self._pos_to_image_ratio(event.position().toPoint())
                self.zoomToggledAt.emit(rx, ry)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802
        dy = event.angleDelta().y()
        if dy == 0:
            super().wheelEvent(event)
            return
        steps = (0.0, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0)
        cur_idx = 0
        best_dist = 99.0
        for i, s in enumerate(steps):
            if abs(self._zoom_factor - s) < best_dist:
                best_dist = abs(self._zoom_factor - s)
                cur_idx = i
        nxt_idx = max(0, min(len(steps) - 1, cur_idx + (1 if dy > 0 else -1)))
        if nxt_idx != cur_idx:
            rx, ry = self._pos_to_image_ratio(event.position().toPoint())
            self.set_zoom_factor(steps[nxt_idx], anchor=(rx, ry), emit=True)
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._zoom_factor <= 0.0:
            self.render_view()


class LightboxDialog(QDialog):
    """Interactive darkroom inspector: click-point 1:1 zoom, pan, EXIF bar, A/B compare, and 0-5 XMP rating."""

    _exifFetched = Signal(int, str)

    def __init__(
        self,
        title: str,
        meta_text: str,
        image_bytes: bytes,
        close_text: str = "OK",
        parent=None,
        *,
        items_count: int = 1,
        current_index: int = 0,
        checked: bool = False,
        checkable: bool = False,
        initial_rating: int = 0,
        load_at_index: Callable[[int, int], tuple[str, bytes, bool, bool]] | None = None,
        on_toggle_checked: Callable[[int, bool], None] | None = None,
        load_exif_at_index: Callable[[int], str] | None = None,
        rating_at_index: Callable[[int], int] | None = None,
        on_rate_star: Callable[[int, int], bool] | None = None,
        labels: dict[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.resize(min(940, max(640, avail.width() - 60)), min(720, max(480, avail.height() - 60)))
        else:
            self.resize(940, 720)
        if parent is not None and hasattr(parent, "styleSheet") and parent.styleSheet():
            self.setStyleSheet(parent.styleSheet())

        self._items_count = max(1, int(items_count))
        self._cur_index = max(0, min(self._items_count - 1, int(current_index)))
        self._compare_a_index = self._cur_index
        self._checked = bool(checked)
        self._checkable = bool(checkable)
        self._cur_rating = max(0, min(5, int(initial_rating)))
        self._load_at_index = load_at_index
        self._on_toggle_checked = on_toggle_checked
        self._load_exif_at_index = load_exif_at_index
        self._rating_at_index = rating_at_index
        self._on_rate_star = on_rate_star
        self._labels = labels or {}

        self._zoom_actual = False
        self._zoom_hd_loaded = False
        self._compare_mode = False
        self._exif_visible = True
        self._closed = False
        self._cur_bytes = image_bytes
        self._exif_cache: dict[int, str] = {}
        self._exif_lock = threading.Lock()
        self._exif_gen = 0

        self._exifFetched.connect(self._on_exif_fetched)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(8)

        # Top compact inspector toolbar: Compare / Pin | Star Rating (0-5) | EXIF & 1:1 Zoom
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)
        self.btn_compare = QPushButton(self._labels.get("compare", "A/B Compare (C)"), self)
        self.btn_compare.setCheckable(True)
        self.btn_pin_a = QPushButton(self._labels.get("pin_a", "Pin B→A (P)"), self)
        self.btn_pin_a.hide()

        self.star_buttons: list[QPushButton] = []
        star_host = QWidget(self)
        star_lay = QHBoxLayout(star_host)
        star_lay.setContentsMargins(0, 0, 0, 0)
        star_lay.setSpacing(3)
        star_tip = self._labels.get("star_tip", "Keys 0-5: Write .xmp rating (1-5★ auto-protects RAW)")
        for star_val in range(6):
            sb = QPushButton("0" if star_val == 0 else f"★{star_val}", star_host)
            sb.setObjectName("ChipBtn")
            sb.setCheckable(True)
            sb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            sb.setToolTip(star_tip)
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.clicked.connect(lambda _c=False, v=star_val: self.rate_star(v))
            star_lay.addWidget(sb)
            self.star_buttons.append(sb)
        star_host.setVisible(self._on_rate_star is not None)
        star_host.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.btn_exif = QPushButton(self._labels.get("exif", "EXIF (I)"), self)
        self.btn_exif.setCheckable(True)
        self.btn_exif.setChecked(True)
        self.btn_exif.setVisible(self._load_exif_at_index is not None)

        self.btn_zoom = QPushButton(self._labels.get("zoom_actual", "1:1 Zoom (Z)"), self)
        self.btn_zoom.setCheckable(True)

        multi = self._items_count > 1 and self._load_at_index is not None
        self.btn_compare.setVisible(multi)

        top_bar.addWidget(self.btn_compare)
        top_bar.addWidget(self.btn_pin_a)
        top_bar.addWidget(star_host)
        top_bar.addStretch(1)
        top_bar.addWidget(self.btn_exif)
        top_bar.addWidget(self.btn_zoom)
        lay.addLayout(top_bar)

        # Dual pane host: single mode uses _pane_b, A/B compare shows _col_a + _col_b
        self._splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self._col_a = QWidget(self._splitter)
        col_a_lay = QVBoxLayout(self._col_a)
        col_a_lay.setContentsMargins(0, 0, 0, 0)
        col_a_lay.setSpacing(4)
        self.lbl_pane_a = QLabel(self._col_a)
        self.lbl_pane_a.setObjectName("MutedLabel")
        self._pane_a = _ZoomPanPane(self._col_a)
        col_a_lay.addWidget(self.lbl_pane_a)
        col_a_lay.addWidget(self._pane_a, stretch=1)
        self._col_a.hide()

        self._col_b = QWidget(self._splitter)
        col_b_lay = QVBoxLayout(self._col_b)
        col_b_lay.setContentsMargins(0, 0, 0, 0)
        col_b_lay.setSpacing(4)
        self.lbl_pane_b = QLabel(self._col_b)
        self.lbl_pane_b.setObjectName("MutedLabel")
        self.lbl_pane_b.hide()
        self._pane_b = _ZoomPanPane(self._col_b)
        col_b_lay.addWidget(self.lbl_pane_b)
        col_b_lay.addWidget(self._pane_b, stretch=1)

        self._splitter.addWidget(self._col_a)
        self._splitter.addWidget(self._col_b)
        lay.addWidget(self._splitter, stretch=1)

        # Compatibility aliases
        self._scroll = self._pane_b
        self.img_lbl = self._pane_b.img_lbl

        self._pane_b.zoomToggledAt.connect(self._on_pane_click_zoom)
        self._pane_a.zoomToggledAt.connect(self._on_pane_click_zoom)
        self._pane_b.viewSynced.connect(self._on_b_synced)
        self._pane_a.viewSynced.connect(self._on_a_synced)

        self.exif_lbl = QLabel("", self)
        self.exif_lbl.setObjectName("MutedLabel")
        self.exif_lbl.setWordWrap(True)
        self.exif_lbl.hide()
        lay.addWidget(self.exif_lbl)

        self.meta_lbl = QLabel(meta_text, self)
        self.meta_lbl.setObjectName("LightboxMeta")
        self.meta_lbl.setWordWrap(True)
        self.meta_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.meta_lbl)

        # Bottom navigation & primary action bar
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_prev = QPushButton(self._labels.get("prev", "← Prev"), self)
        self.btn_next = QPushButton(self._labels.get("next", "Next →"), self)
        self.lbl_pos = QLabel(self._format_pos(), self)
        self.lbl_pos.setObjectName("MutedLabel")
        self.btn_toggle_check = QPushButton(self)
        self.btn_toggle_check.setCheckable(True)
        self.btn_close = QPushButton(self._labels.get("close", close_text), self)

        self.btn_prev.clicked.connect(lambda: self.step(-1))
        self.btn_next.clicked.connect(lambda: self.step(1))
        self.btn_compare.clicked.connect(self.toggle_compare)
        self.btn_pin_a.clicked.connect(self.pin_b_as_a)
        self.btn_exif.clicked.connect(self.toggle_exif_bar)
        self.btn_zoom.clicked.connect(self.toggle_zoom)
        self.btn_toggle_check.clicked.connect(self.toggle_checked)
        self.btn_close.clicked.connect(self.accept)

        self.btn_prev.setVisible(multi)
        self.btn_next.setVisible(multi)
        self.lbl_pos.setVisible(multi)
        self.btn_prev.setEnabled(self._cur_index > 0)
        self.btn_next.setEnabled(self._cur_index < self._items_count - 1)

        bar.addWidget(self.btn_prev)
        bar.addWidget(self.btn_next)
        bar.addWidget(self.lbl_pos)
        bar.addStretch(1)
        bar.addWidget(self.btn_toggle_check)
        bar.addWidget(self.btn_close)
        lay.addLayout(bar)

        for b in (self.btn_prev, self.btn_next, self.btn_compare, self.btn_pin_a, self.btn_exif, self.btn_zoom, self.btn_toggle_check, self.btn_close):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._splitter.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._pane_a.installEventFilter(self)
        self._pane_b.installEventFilter(self)
        self.meta_lbl.installEventFilter(self)

        self._sync_check_btn()
        self._sync_star_buttons()
        self._render_pixmap()
        self._request_exif_async(self._cur_index)
        self.setFocus()

    def _format_pos(self) -> str:
        tmpl = self._labels.get("pos", "{0} / {1}")
        try:
            return tmpl.format(self._cur_index + 1, self._items_count)
        except Exception:
            return f"{self._cur_index + 1} / {self._items_count}"

    def _sync_check_btn(self) -> None:
        self.btn_toggle_check.setVisible(self._checkable)
        if not self._checkable:
            return
        self.btn_toggle_check.blockSignals(True)
        self.btn_toggle_check.setChecked(self._checked)
        self.btn_toggle_check.setText(
            self._labels.get("checked", "✓ Selected (Space)")
            if self._checked
            else self._labels.get("unchecked", "○ Kept (Space)")
        )
        self.btn_toggle_check.blockSignals(False)

    def _sync_star_buttons(self) -> None:
        for val, btn in enumerate(self.star_buttons):
            btn.blockSignals(True)
            btn.setChecked(val == self._cur_rating)
            btn.blockSignals(False)

    def _sync_zoom_button(self) -> None:
        self.btn_zoom.blockSignals(True)
        self.btn_zoom.setChecked(self._zoom_actual)
        self.btn_zoom.setText(
            self._labels.get("zoom_fit", "Fit Window (Z)")
            if self._zoom_actual
            else self._labels.get("zoom_actual", "1:1 Zoom (Z)")
        )
        self.btn_zoom.blockSignals(False)

    def _render_pixmap(self) -> None:
        self._pane_b._zoom_factor = 1.0 if self._zoom_actual and self._pane_b._zoom_factor <= 0.0 else (self._pane_b._zoom_factor if self._zoom_actual else 0.0)
        self._pane_b.set_image_bytes(self._cur_bytes)
        if self._compare_mode:
            self._pane_a._zoom_factor = self._pane_b._zoom_factor
            self._pane_a.render_view()

    def _request_exif_async(self, idx: int) -> None:
        if self._load_exif_at_index is None or self._closed:
            return
        with self._exif_lock:
            cached = self._exif_cache.get(idx)
        if cached is not None:
            self._apply_exif_text(cached)
            return
        self._exif_gen += 1
        gen = self._exif_gen
        fn = self._load_exif_at_index

        def _bg() -> None:
            if self._closed:
                return
            try:
                txt = fn(idx) or ""
            except Exception:
                txt = ""
            with self._exif_lock:
                self._exif_cache[idx] = txt
            if self._closed:
                return
            try:
                import shiboken6

                if not shiboken6.isValid(self):
                    return
            except Exception:
                pass
            try:
                self._exifFetched.emit(gen, txt)
            except RuntimeError:
                pass

        threading.Thread(target=_bg, daemon=True).start()

    def _on_exif_fetched(self, gen: int, txt: str) -> None:
        if not self._closed and gen == self._exif_gen:
            self._apply_exif_text(txt)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._closed = True
        super().closeEvent(event)

    def reject(self) -> None:
        self._closed = True
        super().reject()

    def accept(self) -> None:
        self._closed = True
        super().accept()

    def _apply_exif_text(self, txt: str) -> None:
        self.exif_lbl.setText(txt)
        self.exif_lbl.setVisible(self._exif_visible and bool(txt))

    def _on_pane_click_zoom(self, rx: float, ry: float) -> None:
        new_actual = not self._zoom_actual
        self._zoom_actual = new_actual
        self._sync_zoom_button()
        if new_actual and self._load_at_index is not None:
            meta, img_bytes, checked, checkable = self._load_at_index(self._cur_index, 1800)
            self.meta_lbl.setText(meta)
            self._cur_bytes = img_bytes
            self._checked = checked
            self._checkable = checkable
            self._sync_check_btn()
            self._pane_b.set_image_bytes(img_bytes)
            if self._compare_mode:
                _ma, bytes_a, _ca, _cba = self._load_at_index(self._compare_a_index, 1800)
                self._pane_a.set_image_bytes(bytes_a)
        target_z = 1.0 if new_actual else 0.0
        self._pane_b.set_zoom_factor(target_z, anchor=(rx, ry), emit=False)
        if self._compare_mode:
            self._pane_a.set_zoom_factor(target_z, anchor=(rx, ry), emit=False)

    def _ensure_hd_loaded(self) -> None:
        if self._zoom_hd_loaded or self._load_at_index is None:
            return
        self._zoom_hd_loaded = True
        meta, img_bytes, checked, checkable = self._load_at_index(self._cur_index, 1800)
        self.meta_lbl.setText(meta)
        self._cur_bytes = img_bytes
        self._checked = checked
        self._checkable = checkable
        self._sync_check_btn()
        self._pane_b.set_image_bytes(img_bytes)
        if self._compare_mode:
            _ma, bytes_a, _ca, _cba = self._load_at_index(self._compare_a_index, 1800)
            self._pane_a.set_image_bytes(bytes_a)

    def _on_a_synced(self, zf: float, cx: float, cy: float) -> None:
        self._zoom_actual = zf > 0.0
        self._sync_zoom_button()
        if self._zoom_actual:
            self._ensure_hd_loaded()
        if self._compare_mode:
            self._pane_b.apply_external_sync(zf, cx, cy)

    def _on_b_synced(self, zf: float, cx: float, cy: float) -> None:
        self._zoom_actual = zf > 0.0
        self._sync_zoom_button()
        if self._zoom_actual:
            self._ensure_hd_loaded()
        if self._compare_mode:
            self._pane_a.apply_external_sync(zf, cx, cy)

    def _refresh_compare_labels(self) -> None:
        self.lbl_pane_a.setText(self._labels.get("pane_a", "A · #{0} (Pinned)").format(self._compare_a_index + 1))
        self.lbl_pane_b.setText(self._labels.get("pane_b", "B · #{0} (Active)").format(self._cur_index + 1))

    def toggle_compare(self) -> None:
        if self._load_at_index is None or self._items_count <= 1:
            self.btn_compare.setChecked(False)
            return
        self._compare_mode = not self._compare_mode
        self.btn_compare.blockSignals(True)
        self.btn_compare.setChecked(self._compare_mode)
        self.btn_compare.blockSignals(False)
        self._col_a.setVisible(self._compare_mode)
        self.lbl_pane_b.setVisible(self._compare_mode)
        self.btn_pin_a.setVisible(self._compare_mode)
        if self._compare_mode:
            self._compare_a_index = self._cur_index
            max_sz = 1800 if self._zoom_actual else 960
            _ma, bytes_a, _ca, _cba = self._load_at_index(self._compare_a_index, max_sz)
            self._pane_a.set_image_bytes(bytes_a)
            if self._cur_index + 1 < self._items_count:
                self.step(1)
            self._refresh_compare_labels()
            w = max(400, self._splitter.width() // 2)
            self._splitter.setSizes([w, w])
            self._pane_a.render_view()
        self._pane_b.render_view()

    def pin_b_as_a(self) -> None:
        if not self._compare_mode or self._load_at_index is None:
            return
        self._compare_a_index = self._cur_index
        max_sz = 1800 if self._zoom_actual else 960
        _ma, bytes_a, _ca, _cba = self._load_at_index(self._compare_a_index, max_sz)
        self._pane_a.set_image_bytes(bytes_a)
        self._refresh_compare_labels()

    def toggle_exif_bar(self) -> None:
        self._exif_visible = not self._exif_visible
        self.btn_exif.blockSignals(True)
        self.btn_exif.setChecked(self._exif_visible)
        self.btn_exif.blockSignals(False)
        self._apply_exif_text(self.exif_lbl.text())

    def rate_star(self, stars: int) -> None:
        if self._on_rate_star is None:
            return
        r = max(0, min(5, int(stars)))
        ok = self._on_rate_star(self._cur_index, r)
        if ok:
            self._cur_rating = r
            self._sync_star_buttons()
            if self._load_at_index is not None:
                max_sz = 1800 if self._zoom_actual else 720
                meta, img_bytes, checked, checkable = self._load_at_index(self._cur_index, max_sz)
                self.meta_lbl.setText(meta)
                self._checked = checked
                self._checkable = checkable
                self._sync_check_btn()

    def step(self, delta: int) -> None:
        if self._load_at_index is None or self._items_count <= 1:
            return
        nxt = max(0, min(self._items_count - 1, self._cur_index + delta))
        if nxt == self._cur_index:
            return
        self._cur_index = nxt
        self._zoom_hd_loaded = self._zoom_actual
        max_sz = 1800 if self._zoom_actual else 720
        meta, img_bytes, checked, checkable = self._load_at_index(self._cur_index, max_sz)
        self.meta_lbl.setText(meta)
        self._cur_bytes = img_bytes
        self._checked = checked
        self._checkable = checkable
        if self._rating_at_index is not None:
            self._cur_rating = max(0, min(5, int(self._rating_at_index(self._cur_index))))
            self._sync_star_buttons()
        self.lbl_pos.setText(self._format_pos())
        self.btn_prev.setEnabled(self._cur_index > 0)
        self.btn_next.setEnabled(self._cur_index < self._items_count - 1)
        self._sync_check_btn()
        self._render_pixmap()
        if self._compare_mode:
            self._refresh_compare_labels()
        self._request_exif_async(self._cur_index)

    def toggle_zoom(self) -> None:
        self._on_pane_click_zoom(0.5, 0.5)

    def toggle_checked(self) -> None:
        if not self._checkable:
            return
        self._checked = not self._checked
        self._sync_check_btn()
        if self._on_toggle_checked is not None:
            self._on_toggle_checked(self._cur_index, self._checked)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.setFocus(Qt.FocusReason.PopupFocusReason)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.KeyPress and self._handle_key_event(event):
            return True
        return super().eventFilter(obj, event)

    def _handle_key_event(self, event) -> bool:
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
            return False
        k = event.key()
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_A, Qt.Key.Key_W, Qt.Key.Key_PageUp):
            self.step(-1)
            return True
        if k in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_D, Qt.Key.Key_S, Qt.Key.Key_PageDown):
            self.step(1)
            return True
        if k in (Qt.Key.Key_Space, Qt.Key.Key_X):
            self.toggle_checked()
            return True
        if k == Qt.Key.Key_Z:
            self.toggle_zoom()
            return True
        if k == Qt.Key.Key_C:
            self.toggle_compare()
            return True
        if k == Qt.Key.Key_P:
            self.pin_b_as_a()
            return True
        if k == Qt.Key.Key_I:
            self.toggle_exif_bar()
            return True
        if self._on_rate_star is not None and Qt.Key.Key_0 <= k <= Qt.Key.Key_5:
            self.rate_star(k - Qt.Key.Key_0)
            return True
        return False

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self._handle_key_event(event):
            return
        super().keyPressEvent(event)
