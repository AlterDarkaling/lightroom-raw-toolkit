from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from app.ui.theme import build_theme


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


_, MINIMAL_STYLESHEET = build_theme("light", "mono", system_polarity="light")
