from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThread, Signal

from app.core.models import ThumbnailResult
from app.core.thumbnails import ThumbnailLoader


class CancelToken:
    """Thread-safe cooperative cancellation token for background workers."""

    def __init__(self) -> None:
        self._ev = threading.Event()

    def cancel(self) -> None:
        self._ev.set()

    def is_cancelled(self) -> bool:
        return self._ev.is_set()


class TaskWorker(QThread):
    """Run blocking scan/execute functions off the Qt main thread cleanly."""

    progress = Signal(int, int)
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, fn: Callable[[Callable[[int, int], None], Callable[[], bool]], object], parent=None) -> None:
        super().__init__(parent)
        self._fn = fn
        self.token = CancelToken()

    def cancel(self) -> None:
        self.token.cancel()

    def run(self) -> None:
        try:
            res = self._fn(
                lambda d, tot: self.progress.emit(int(d), int(tot)),
                self.token.is_cancelled,
            )
            if self.token.is_cancelled():
                self.cancelled.emit()
            else:
                self.succeeded.emit(res)
        except Exception as exc:
            if self.token.is_cancelled():
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))


class ThumbSignals(QObject):
    ready = Signal(int, str, object)  # generation, file_path_str, ThumbnailResult


class ThumbTask(QRunnable):
    """Bounded QThreadPool task for lazy visible-item thumbnail decoding."""

    def __init__(
        self,
        generation: int,
        loader: ThumbnailLoader,
        path: Path,
        companions: tuple[Path, ...],
        max_size: int,
        signals: ThumbSignals,
    ) -> None:
        super().__init__()
        self.generation = generation
        self.loader = loader
        self.path = path
        self.companions = companions
        self.max_size = max_size
        self.signals = signals

    def run(self) -> None:
        try:
            res: ThumbnailResult = self.loader.load_thumbnail(
                self.path, companion_paths=self.companions, max_size=self.max_size
            )
        except Exception:
            return
        try:
            import shiboken6

            if not shiboken6.isValid(self.signals):
                return
        except Exception:
            pass
        try:
            self.signals.ready.emit(self.generation, str(self.path), res)
        except RuntimeError:
            pass
