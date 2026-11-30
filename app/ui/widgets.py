from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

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


class SwitchRow(QWidget):
    """Clickable option row pairing concise title/subtitle on left with ToggleSwitch on right."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(10)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(1)
        self.lbl_title = QLabel(self)
        self.lbl_title.setWordWrap(True)
        self.lbl_sub = QLabel(self)
        self.lbl_sub.setObjectName("SwitchSub")
        self.lbl_sub.setWordWrap(True)
        txt_col.addWidget(self.lbl_title)
        txt_col.addWidget(self.lbl_sub)

        self.switch = ToggleSwitch(self)
        lay.addLayout(txt_col, stretch=1)
        lay.addWidget(self.switch, alignment=Qt.AlignmentFlag.AlignVCenter)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.switch.toggle()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def apply_theme(self, spec: ThemeSpec) -> None:
        self.switch.apply_theme(spec)


class LightboxDialog(QDialog):
    """Darkroom-styled modal photo inspector displaying large preview and metadata."""

    def __init__(
        self,
        title: str,
        meta_text: str,
        image_bytes: bytes,
        close_text: str = "OK",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(780, 640)
        if parent is not None and hasattr(parent, "styleSheet") and parent.styleSheet():
            self.setStyleSheet(parent.styleSheet())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        img_lbl = QLabel(self)
        img_lbl.setObjectName("LightboxImage")
        img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img_lbl.setMinimumSize(320, 320)
        if image_bytes:
            pm = QPixmap()
            if pm.loadFromData(image_bytes):
                scaled = pm.scaled(
                    740,
                    460,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                img_lbl.setPixmap(scaled)
            else:
                img_lbl.setText("(Preview unavailable)")
        else:
            img_lbl.setText("(Preview unavailable)")
        lay.addWidget(img_lbl, stretch=1)

        meta_lbl = QLabel(meta_text, self)
        meta_lbl.setObjectName("LightboxMeta")
        meta_lbl.setWordWrap(True)
        meta_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(meta_lbl)

        btn = QPushButton(close_text, self)
        btn.clicked.connect(self.accept)
        lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignRight)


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


class ScrollableSidebarArea(QScrollArea):
    """Transparent vertical scroll container protecting compact laptop displays from sidebar clipping."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SidebarScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.viewport().setAutoFillBackground(False)
        self.host = QWidget(self)
        self.host.setObjectName("SidebarScrollHost")
        self.host.setAutoFillBackground(False)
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
