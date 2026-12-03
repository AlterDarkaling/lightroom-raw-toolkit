from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QApplication

from app.ui.icons import load_app_icon
from app.ui.main_window import MainWindow


def _set_windows_app_id() -> None:
    """Assign dedicated Windows AppUserModelID so taskbar displays app_icon instead of pythonw."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "com.lightroomrawtoolkit.app.1.3"
        )
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RAW & JPG Photo Toolkit Desktop GUI")
    parser.add_argument("--lang", choices=["auto", "zh", "en"], default="auto")
    parser.add_argument("--root", type=str, default=None)
    parser.add_argument("--no-config", action="store_true")
    parser.add_argument("--offline-self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.offline_self_test:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    _set_windows_app_id()
    app = QApplication.instance()
    if app is None:
        if hasattr(QGuiApplication, "setHighDpiScaleFactorRoundingPolicy"):
            QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
                Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
            )
        app = QApplication(sys.argv[:1])
        if sys.platform == "win32":
            f = app.font()
            f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
            app.setFont(f)
    app.setWindowIcon(load_app_icon())

    init_root = Path(args.root) if args.root else None
    win = MainWindow(
        initial_root=init_root,
        initial_lang=args.lang,
        no_config=args.no_config or args.offline_self_test,
    )

    if args.offline_self_test:
        win.toggle_language()
        win.tab_widget.setCurrentIndex(1)
        win.tab_widget.setCurrentIndex(2)
        win.tab_widget.setCurrentIndex(0)
        win.close()
        return 0

    win.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
