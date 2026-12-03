from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QDate, QPoint, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QDragEnterEvent, QDropEvent, QGuiApplication, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from app.ui import icons
from app.ui.theme import ThemeSpec, build_theme, build_theme_spec


class FolderDropEdit(QLineEdit):
    """QLineEdit accepting folder drag-and-drop directly from OS file managers."""

    folderDropped = Signal(Path)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        mime = event.mimeData()
        if mime and mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile() and Path(url.toLocalFile()).is_dir():
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        mime = event.mimeData()
        if mime and mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile():
                    p = Path(url.toLocalFile())
                    if p.is_dir():
                        self.setText(str(p))
                        self.folderDropped.emit(p)
                        event.acceptProposedAction()
                        return
        super().dropEvent(event)


class ToggleSwitch(QAbstractButton):
    """macOS/iOS-style pill sliding switch drop-in replacement for QCheckBox."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(34, 18)
        self._accent = QColor("#2563EB")
        self._off_bg = QColor("#E4E4EA")
        self._off_border = QColor("#C4C4CF")
        self._knob = QColor("#FFFFFF")

    def apply_theme(self, spec: ThemeSpec) -> None:
        self._accent = QColor(spec.accent)
        self._off_bg = QColor(spec.bg_elevated)
        self._off_border = QColor(spec.hairline_strong)
        self._knob = QColor(spec.accent_fg if (spec.polarity == "dark" and spec.accent == "#F4F4F5") else "#FFFFFF")
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(34, 18)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        on = self.isChecked()
        if on:
            p.setPen(QPen(self._accent, 1.0))
            p.setBrush(self._accent)
        else:
            p.setPen(QPen(self._off_border, 1.0))
            p.setBrush(self._off_bg)
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)

        knob_d = self.height() - 4.0
        kx = self.width() - knob_d - 2.0 if on else 2.0
        knob_rect = QRectF(kx, 2.0, knob_d, knob_d)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._knob if on else QColor("#FFFFFF"))
        p.drawEllipse(knob_rect)
        p.end()


class InfoTipBadge(QToolButton):
    """Compact circular 'i' info button displaying detailed explanation on hover or click."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("InfoTipBadge")
        self.setText("i")
        self.setFixedSize(16, 16)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clicked.connect(self._show_popup)

    def set_info_text(self, text: str) -> None:
        clean = (text or "").strip()
        if clean:
            self.setToolTip(f"<p style='max-width:280px; margin:0;'>{clean}</p>")
        else:
            self.setToolTip("")

    def _show_popup(self) -> None:
        tip = self.toolTip()
        if tip:
            QToolTip.showText(self.mapToGlobal(QPoint(0, self.height() + 4)), tip, self)


class SwitchRow(QWidget):
    """Clickable option row pairing title + optional 'i' badge and subtitle with ToggleSwitch."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 6, 4, 6)
        lay.setSpacing(10)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(3)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(5)
        self.lbl_title = QLabel(self)
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.info_badge = InfoTipBadge(self)
        self.info_badge.hide()
        title_row.addWidget(self.lbl_title, stretch=1)
        title_row.addWidget(self.info_badge, alignment=Qt.AlignmentFlag.AlignVCenter)

        self.lbl_sub = QLabel(self)
        self.lbl_sub.setObjectName("SwitchSub")
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        txt_col.addLayout(title_row)
        txt_col.addWidget(self.lbl_sub)

        self.switch = ToggleSwitch(self)
        lay.addLayout(txt_col, stretch=1)
        lay.addWidget(self.switch, alignment=Qt.AlignmentFlag.AlignVCenter)

    def set_info_tip(self, text: str) -> None:
        self.info_badge.set_info_text(text)
        self.info_badge.setVisible(bool((text or "").strip()))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            if self.info_badge.isVisible() and self.info_badge.geometry().contains(event.position().toPoint()):
                event.accept()
                return
            self.switch.toggle()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def apply_theme(self, spec: ThemeSpec) -> None:
        self.switch.apply_theme(spec)


class LightboxDialog(QDialog):
    """Interactive darkroom photo inspector with ←/→ navigation, Space check toggle, and Z 1:1 zoom."""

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
        load_at_index: Callable[[int, int], tuple[str, bytes, bool, bool]] | None = None,
        on_toggle_checked: Callable[[int, bool], None] | None = None,
        labels: dict[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(860, 680)
        if parent is not None and hasattr(parent, "styleSheet") and parent.styleSheet():
            self.setStyleSheet(parent.styleSheet())

        self._items_count = max(1, int(items_count))
        self._cur_index = max(0, min(self._items_count - 1, int(current_index)))
        self._checked = bool(checked)
        self._checkable = bool(checkable)
        self._load_at_index = load_at_index
        self._on_toggle_checked = on_toggle_checked
        self._labels = labels or {}
        self._zoom_actual = False
        self._cur_bytes = image_bytes

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(10)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.img_lbl = QLabel(self._scroll)
        self.img_lbl.setObjectName("LightboxImage")
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_lbl.setMinimumSize(320, 320)
        self._scroll.setWidget(self.img_lbl)
        lay.addWidget(self._scroll, stretch=1)

        self.meta_lbl = QLabel(meta_text, self)
        self.meta_lbl.setObjectName("LightboxMeta")
        self.meta_lbl.setWordWrap(True)
        self.meta_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.meta_lbl)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_prev = QPushButton(self._labels.get("prev", "← Prev"), self)
        self.btn_next = QPushButton(self._labels.get("next", "Next →"), self)
        self.lbl_pos = QLabel(self._format_pos(), self)
        self.lbl_pos.setObjectName("MutedLabel")
        self.btn_zoom = QPushButton(self._labels.get("zoom_actual", "1:1 Zoom (Z)"), self)
        self.btn_zoom.setCheckable(True)
        self.btn_toggle_check = QPushButton(self)
        self.btn_toggle_check.setCheckable(True)
        self.btn_close = QPushButton(self._labels.get("close", close_text), self)

        self.btn_prev.clicked.connect(lambda: self.step(-1))
        self.btn_next.clicked.connect(lambda: self.step(1))
        self.btn_zoom.clicked.connect(self.toggle_zoom)
        self.btn_toggle_check.clicked.connect(self.toggle_checked)
        self.btn_close.clicked.connect(self.accept)

        multi = self._items_count > 1 and self._load_at_index is not None
        self.btn_prev.setVisible(multi)
        self.btn_next.setVisible(multi)
        self.lbl_pos.setVisible(multi)

        bar.addWidget(self.btn_prev)
        bar.addWidget(self.btn_next)
        bar.addWidget(self.lbl_pos)
        bar.addStretch(1)
        bar.addWidget(self.btn_zoom)
        bar.addWidget(self.btn_toggle_check)
        bar.addWidget(self.btn_close)
        lay.addLayout(bar)

        self._sync_check_btn()
        self._render_pixmap()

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

    def _render_pixmap(self) -> None:
        pm = QPixmap()
        if not self._cur_bytes or not pm.loadFromData(self._cur_bytes):
            self.img_lbl.setPixmap(QPixmap())
            self.img_lbl.setText("(Preview unavailable)")
            return
        self.img_lbl.setText("")
        if self._zoom_actual:
            self._scroll.setWidgetResizable(False)
            self.img_lbl.setPixmap(pm)
            self.img_lbl.resize(pm.size())
        else:
            self._scroll.setWidgetResizable(True)
            vp = self._scroll.viewport().size()
            tw = max(480, vp.width() - 12)
            th = max(360, vp.height() - 12)
            scaled = pm.scaled(tw, th, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self.img_lbl.setPixmap(scaled)

    def step(self, delta: int) -> None:
        if self._load_at_index is None or self._items_count <= 1:
            return
        nxt = max(0, min(self._items_count - 1, self._cur_index + delta))
        if nxt == self._cur_index:
            return
        self._cur_index = nxt
        max_sz = 1800 if self._zoom_actual else 720
        meta, img_bytes, checked, checkable = self._load_at_index(self._cur_index, max_sz)
        self.meta_lbl.setText(meta)
        self._cur_bytes = img_bytes
        self._checked = checked
        self._checkable = checkable
        self.lbl_pos.setText(self._format_pos())
        self.btn_prev.setEnabled(self._cur_index > 0)
        self.btn_next.setEnabled(self._cur_index < self._items_count - 1)
        self._sync_check_btn()
        self._render_pixmap()

    def toggle_zoom(self) -> None:
        self._zoom_actual = not self._zoom_actual
        self.btn_zoom.setChecked(self._zoom_actual)
        self.btn_zoom.setText(
            self._labels.get("zoom_fit", "Fit Window (Z)")
            if self._zoom_actual
            else self._labels.get("zoom_actual", "1:1 Zoom (Z)")
        )
        if self._zoom_actual and self._load_at_index is not None:
            meta, img_bytes, checked, checkable = self._load_at_index(self._cur_index, 1800)
            self.meta_lbl.setText(meta)
            self._cur_bytes = img_bytes
            self._checked = checked
            self._checkable = checkable
            self._sync_check_btn()
        self._render_pixmap()

    def toggle_checked(self) -> None:
        if not self._checkable:
            return
        self._checked = not self._checked
        self._sync_check_btn()
        if self._on_toggle_checked is not None:
            self._on_toggle_checked(self._cur_index, self._checked)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not self._zoom_actual:
            self._render_pixmap()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        k = event.key()
        if k in (Qt.Key.Key_Left, Qt.Key.Key_A):
            self.step(-1)
            return
        if k in (Qt.Key.Key_Right, Qt.Key.Key_D):
            self.step(1)
            return
        if k in (Qt.Key.Key_Space, Qt.Key.Key_X):
            self.toggle_checked()
            return
        if k == Qt.Key.Key_Z:
            self.toggle_zoom()
            return
        super().keyPressEvent(event)


class SegmentedTabHost(QWidget):
    """Apple-style pill segmented switcher paired with a borderless stacked page container."""

    currentChanged = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._buttons: list[QPushButton] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        self._track = QFrame(self)
        self._track.setObjectName("ModeTrack")
        self._track_lay = QHBoxLayout(self._track)
        self._track_lay.setContentsMargins(3, 3, 3, 3)
        self._track_lay.setSpacing(3)
        lay.addWidget(self._track)

        self._stack = QStackedWidget(self)
        lay.addWidget(self._stack, stretch=1)

    def addTab(self, widget: QWidget, label: str) -> int:
        idx = self._stack.addWidget(widget)
        btn = QPushButton(label, self._track)
        btn.setObjectName("ModeTabBtn")
        btn.setCheckable(True)
        btn.setChecked(idx == 0)
        btn.setIconSize(QSize(13, 13))
        btn.clicked.connect(lambda _c=False, i=idx: self.setCurrentIndex(i))
        self._track_lay.addWidget(btn, stretch=1)
        self._buttons.append(btn)
        return idx

    def currentIndex(self) -> int:
        return self._stack.currentIndex()

    def setCurrentIndex(self, idx: int) -> None:
        if idx < 0 or idx >= len(self._buttons):
            return
        changed = self._stack.currentIndex() != idx
        for i, b in enumerate(self._buttons):
            b.setChecked(i == idx)
        self._stack.setCurrentIndex(idx)
        if changed:
            self.currentChanged.emit(idx)

    def setTabText(self, idx: int, text: str) -> None:
        if 0 <= idx < len(self._buttons):
            self._buttons[idx].setText(text)

    def setTabIcon(self, idx: int, icon: QIcon) -> None:
        if 0 <= idx < len(self._buttons):
            self._buttons[idx].setIcon(icon)

    def tabText(self, idx: int) -> str:
        return self._buttons[idx].text() if 0 <= idx < len(self._buttons) else ""


class LogsDialog(QDialog):
    """Modal viewer for recent operation logs under <project_root>/logs/."""

    def __init__(self, project_root: Path, tr: Callable[..., str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("LogsDialogTitle"))
        self.resize(820, 540)
        if parent is not None and hasattr(parent, "styleSheet") and parent.styleSheet():
            self.setStyleSheet(parent.styleSheet())

        self._log_dir = Path(project_root) / "logs"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(10)

        split = QHBoxLayout()
        split.setSpacing(10)
        self.list_logs = QListWidget(self)
        self.list_logs.setFixedWidth(240)
        self.txt_content = QPlainTextEdit(self)
        self.txt_content.setReadOnly(True)
        split.addWidget(self.list_logs)
        split.addWidget(self.txt_content, stretch=1)
        lay.addLayout(split, stretch=1)

        bar = QHBoxLayout()
        btn_open = QPushButton(tr("LogsOpenFolder"), self)
        btn_open.clicked.connect(self._open_dir)
        btn_close = QPushButton(tr("LightboxClose"), self)
        btn_close.clicked.connect(self.accept)
        bar.addWidget(btn_open)
        bar.addStretch(1)
        bar.addWidget(btn_close)
        lay.addLayout(bar)

        self.list_logs.currentItemChanged.connect(self._on_selected)
        self._load_logs(tr)

    def _load_logs(self, tr: Callable[..., str]) -> None:
        files = sorted(self._log_dir.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True) if self._log_dir.is_dir() else []
        if not files:
            self.txt_content.setPlainText(tr("LogsDialogEmpty"))
            return
        for p in files[:50]:
            it = QListWidgetItem(p.name)
            it.setData(Qt.ItemDataRole.UserRole, p)
            self.list_logs.addItem(it)
        self.list_logs.setCurrentRow(0)

    def _on_selected(self, cur: QListWidgetItem | None, _prev=None) -> None:
        if cur is None:
            return
        p = cur.data(Qt.ItemDataRole.UserRole)
        if isinstance(p, Path) and p.is_file():
            self.txt_content.setPlainText(p.read_text(encoding="utf-8", errors="replace"))

    def _open_dir(self) -> None:
        self._log_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log_dir)))


class ModernCalendarPopup(QFrame):
    """Bespoke Apple/Raycast-style frameless calendar popup with clean 6x7 day grid."""

    dateSelected = Signal(QDate)

    _EN_MONTHS = ("", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("CalendarPopup")
        self.setAutoFillBackground(True)
        self.setFixedWidth(286)

        self._is_zh = True
        self._today_label = "今天"
        self._selected = QDate.currentDate()
        self._view_year = self._selected.year()
        self._view_month = self._selected.month()
        self._cell_dates: list[QDate] = [QDate()] * 42

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        # Header row: << <  2026年 11月  > >>
        hdr = QHBoxLayout()
        hdr.setSpacing(2)
        self.btn_prev_year = QToolButton(self)
        self.btn_prev_month = QToolButton(self)
        self.btn_next_month = QToolButton(self)
        self.btn_next_year = QToolButton(self)
        for btn, sym in (
            (self.btn_prev_year, "«"),
            (self.btn_prev_month, "‹"),
            (self.btn_next_month, "›"),
            (self.btn_next_year, "»"),
        ):
            btn.setObjectName("CalendarNavBtn")
            btn.setText(sym)
            btn.setFixedSize(26, 26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.lbl_month = QLabel(self)
        self.lbl_month.setObjectName("CalendarMonthTitle")
        self.lbl_month.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.btn_prev_year.clicked.connect(lambda: self._shift_month(-12))
        self.btn_prev_month.clicked.connect(lambda: self._shift_month(-1))
        self.btn_next_month.clicked.connect(lambda: self._shift_month(1))
        self.btn_next_year.clicked.connect(lambda: self._shift_month(12))

        hdr.addWidget(self.btn_prev_year)
        hdr.addWidget(self.btn_prev_month)
        hdr.addWidget(self.lbl_month, stretch=1)
        hdr.addWidget(self.btn_next_month)
        hdr.addWidget(self.btn_next_year)
        lay.addLayout(hdr)

        # Weekday row (Mon .. Sun)
        wk_row = QHBoxLayout()
        wk_row.setContentsMargins(0, 0, 0, 0)
        wk_row.setSpacing(4)
        self._wk_labels: list[QLabel] = []
        for _ in range(7):
            wl = QLabel(self)
            wl.setObjectName("CalendarWeekday")
            wl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            wl.setFixedSize(34, 20)
            wk_row.addWidget(wl)
            self._wk_labels.append(wl)
        lay.addLayout(wk_row)

        # 6x7 day grid
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        self._day_buttons: list[QPushButton] = []
        for idx in range(42):
            db = QPushButton(self)
            db.setObjectName("CalendarDayBtn")
            db.setFixedSize(34, 30)
            db.setCursor(Qt.CursorShape.PointingHandCursor)
            db.clicked.connect(lambda _c=False, i=idx: self._on_day_clicked(i))
            grid.addWidget(db, idx // 7, idx % 7)
            self._day_buttons.append(db)
        lay.addLayout(grid)

        # Footer: quick ISO date input + Today button
        ftr = QHBoxLayout()
        ftr.setSpacing(6)
        self.txt_quick_date = QLineEdit(self)
        self.txt_quick_date.setPlaceholderText("yyyy-MM-dd")
        self.txt_quick_date.returnPressed.connect(self._on_quick_enter)
        self.btn_today = QPushButton(self._today_label, self)
        self.btn_today.setObjectName("GhostBtn")
        self.btn_today.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_today.clicked.connect(self._on_today_clicked)
        ftr.addWidget(self.txt_quick_date, stretch=1)
        ftr.addWidget(self.btn_today)
        lay.addLayout(ftr)

        self._render_calendar()

    def set_locale(self, is_zh: bool, today_label: str) -> None:
        self._is_zh = is_zh
        self._today_label = today_label or ("今天" if is_zh else "Today")
        self.btn_today.setText(self._today_label)
        names = ("一", "二", "三", "四", "五", "六", "日") if is_zh else ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
        for lbl, txt in zip(self._wk_labels, names):
            lbl.setText(txt)
        self._render_calendar()

    def set_selected_date(self, qd: QDate) -> None:
        if qd.isValid():
            self._selected = QDate(qd)
            self._view_year = qd.year()
            self._view_month = qd.month()
            self.txt_quick_date.setText(qd.toString("yyyy-MM-dd"))
            self._render_calendar()

    def _shift_month(self, delta_months: int) -> None:
        base = QDate(self._view_year, self._view_month, 1).addMonths(delta_months)
        self._view_year = base.year()
        self._view_month = base.month()
        self._render_calendar()

    def _render_calendar(self) -> None:
        if self._is_zh:
            self.lbl_month.setText(f"{self._view_year}年 {self._view_month}月")
        else:
            self.lbl_month.setText(f"{self._EN_MONTHS[self._view_month]} {self._view_year}")

        first = QDate(self._view_year, self._view_month, 1)
        offset = first.dayOfWeek() - 1  # Monday = 0 .. Sunday = 6
        start = first.addDays(-offset)
        today = QDate.currentDate()

        for i, btn in enumerate(self._day_buttons):
            d = start.addDays(i)
            self._cell_dates[i] = d
            btn.setText(str(d.day()))
            is_other = d.month() != self._view_month
            is_sel = d == self._selected
            is_today = d == today
            btn.setProperty("other_month", "true" if is_other else "false")
            btn.setProperty("selected", "true" if is_sel else "false")
            btn.setProperty("today", "true" if is_today else "false")
            st = btn.style()
            if st is not None:
                st.unpolish(btn)
                st.polish(btn)

    def _on_day_clicked(self, idx: int) -> None:
        d = self._cell_dates[idx]
        if d.isValid():
            self._selected = d
            self.dateSelected.emit(d)
            self.hide()

    def _on_today_clicked(self) -> None:
        today = QDate.currentDate()
        self._selected = today
        self.dateSelected.emit(today)
        self.hide()

    def _on_quick_enter(self) -> None:
        parsed = QDate.fromString(self.txt_quick_date.text().strip(), "yyyy-MM-dd")
        if parsed.isValid():
            self._selected = parsed
            self.dateSelected.emit(parsed)
            self.hide()


class ModernDatePicker(QFrame):
    """Minimalist DPI-safe date picker pill hosting ModernCalendarPopup."""

    dateChanged = Signal(QDate)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("DatePickerBtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._date = QDate.currentDate()
        self._is_zh = True
        self._today_label = "今天"
        self._popup: ModernCalendarPopup | None = None

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 8, 4)
        lay.setSpacing(6)
        self._lbl_date = QLabel(self._date.toString("yyyy-MM-dd"), self)
        self._lbl_date.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._lbl_arrow = QLabel(self)
        self._lbl_arrow.setFixedSize(11, 11)
        self._lbl_arrow.setScaledContents(True)
        lay.addWidget(self._lbl_date, stretch=1)
        lay.addWidget(self._lbl_arrow)

        self._update_min_width()

    def _update_min_width(self) -> None:
        text_w = self._lbl_date.fontMetrics().horizontalAdvance("2026-12-31")
        self.setMinimumWidth(max(132, text_w + 38))

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        self._update_min_width()

    def date(self) -> QDate:
        return QDate(self._date)

    def setDate(self, qd: QDate) -> None:  # noqa: N802
        if not qd.isValid() or qd == self._date:
            return
        self._date = QDate(qd)
        self._lbl_date.setText(self._date.toString("yyyy-MM-dd"))
        self._update_min_width()
        self.dateChanged.emit(QDate(self._date))

    def apply_theme(self, spec: ThemeSpec) -> None:
        tone = "light" if spec.polarity == "dark" else "dark"
        pm = icons.load_ui_icon("chevron_down", tone).pixmap(22, 22)
        if not pm.isNull():
            self._lbl_arrow.setPixmap(pm)

    def retranslate(self, is_zh: bool, today_label: str) -> None:
        self._is_zh = is_zh
        self._today_label = today_label or ("今天" if is_zh else "Today")
        if self._popup is not None:
            self._popup.set_locale(self._is_zh, self._today_label)

    def _ensure_popup(self) -> ModernCalendarPopup:
        if self._popup is None:
            self._popup = ModernCalendarPopup(self)
            self._popup.dateSelected.connect(self.setDate)
        win = self.window()
        if win is not None and win.styleSheet():
            self._popup.setStyleSheet(win.styleSheet())
        self._popup.set_locale(self._is_zh, self._today_label)
        self._popup.set_selected_date(self._date)
        return self._popup

    def open_popup(self) -> None:
        pop = self._ensure_popup()
        pop.adjustSize()
        pos = self.mapToGlobal(QPoint(0, self.height() + 4))
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if pos.x() + pop.width() > avail.right():
                pos.setX(max(avail.left(), avail.right() - pop.width()))
            if pos.y() + pop.height() > avail.bottom():
                pos.setY(max(avail.top(), self.mapToGlobal(QPoint(0, 0)).y() - pop.height() - 4))
        pop.move(pos)
        pop.show()
        pop.raise_()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.open_popup()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ScrollableSidebarArea(QScrollArea):
    """Transparent vertical scroll container protecting compact laptop displays from sidebar clipping."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SidebarScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.viewport().setAutoFillBackground(True)
        self.host = QWidget(self)
        self.host.setObjectName("SidebarScrollHost")
        self.host.setAutoFillBackground(True)
        self.content_layout = QVBoxLayout(self.host)
        self.content_layout.setContentsMargins(0, 0, 2, 0)
        self.content_layout.setSpacing(10)
        self.setWidget(self.host)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        vw = self.viewport().width()
        if vw > 40:
            self.host.setMaximumWidth(vw)


_, MINIMAL_STYLESHEET = build_theme("daylight", system_polarity="light")
