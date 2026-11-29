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
    """Minimalist modal photo inspector displaying larger preview and exact file details."""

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
        self.resize(760, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        img_lbl = QLabel(self)
        img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img_lbl.setMinimumSize(320, 320)
        img_lbl.setStyleSheet("background: #161b22; border-radius: 6px; color: #8b949e;")
        if image_bytes:
            pm = QPixmap()
            if pm.loadFromData(image_bytes):
                scaled = pm.scaled(720, 460, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                img_lbl.setPixmap(scaled)
            else:
                img_lbl.setText("(Preview unavailable)")
        else:
            img_lbl.setText("(Preview unavailable)")
        lay.addWidget(img_lbl, stretch=1)

        meta_lbl = QLabel(meta_text, self)
        meta_lbl.setWordWrap(True)
        meta_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(meta_lbl)

        btn = QPushButton(close_text, self)
        btn.clicked.connect(self.accept)
        lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignRight)


MINIMAL_STYLESHEET = """
QMainWindow {
    background-color: #f6f8fa;
}
QGroupBox {
    font-weight: 600;
    border: 1px solid #d0d7de;
    border-radius: 6px;
    margin-top: 8px;
    padding-top: 12px;
    background-color: #ffffff;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QPushButton {
    padding: 6px 12px;
    border: 1px solid #d0d7de;
    border-radius: 5px;
    background-color: #ffffff;
}
QPushButton:hover {
    background-color: #f3f4f6;
}
QPushButton:disabled {
    color: #9ca3af;
    background-color: #f9fafb;
}
QPushButton#PrimaryBtn {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #1d4ed8;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: #1d4ed8;
}
QPushButton#PrimaryBtn:disabled {
    background-color: #93c5fd;
    border-color: #93c5fd;
}
QPushButton#DangerBtn {
    background-color: #dc2626;
    color: #ffffff;
    border: 1px solid #b91c1c;
    font-weight: 600;
}
QPushButton#DangerBtn:hover {
    background-color: #b91c1c;
}
QPushButton#DangerBtn:disabled {
    background-color: #fca5a5;
    border-color: #fca5a5;
}
QLabel#LockBanner {
    background-color: #fef2f2;
    color: #991b1b;
    border: 1px solid #fecaca;
    border-radius: 5px;
    padding: 6px 10px;
    font-weight: 600;
}
QLabel#StaleBanner {
    background-color: #fffbeb;
    color: #92400e;
    border: 1px solid #fde68a;
    border-radius: 5px;
    padding: 6px 10px;
}
QLabel#SummaryCard {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 6px;
    padding: 8px 12px;
    font-weight: 600;
}
"""
