# -*- mode: python ; coding: utf-8 -*-

import os
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).resolve().parent

def _resolve_app_version() -> str:
    default_ver = "1.6.0"
    init_py = ROOT / "app" / "__init__.py"
    if init_py.is_file():
        m = re.search(r'__version__\s*=\s*"([^"]+)"', init_py.read_text(encoding="utf-8"))
        if m:
            default_ver = m.group(1)
    env_ver = os.environ.get("LRT_VERSION", "").lstrip("vV").strip()
    return env_ver if re.match(r"^\d+(\.\d+){1,2}$", env_ver) else default_ver

APP_VERSION = _resolve_app_version()

datas = [(str(ROOT / "app" / "assets"), "app/assets")]
for doc_name in ("LICENSE", "THIRD_PARTY_LICENSES.md"):
    doc_p = ROOT / doc_name
    if doc_p.is_file():
        datas.append((str(doc_p), "."))

if sys.platform == "win32" and (ROOT / "tools" / "exiftool.exe").is_file():
    datas.append((str(ROOT / "tools" / "exiftool.exe"), "tools"))
    if (ROOT / "tools" / "exiftool_files").is_dir():
        datas.append((str(ROOT / "tools" / "exiftool_files"), "tools/exiftool_files"))
elif sys.platform == "darwin" and (ROOT / "tools" / "exiftool").is_file():
    datas.append((str(ROOT / "tools" / "exiftool"), "tools"))
    if (ROOT / "tools" / "lib").is_dir():
        datas.append((str(ROOT / "tools" / "lib"), "tools/lib"))

# Ensure send2trash / PIL don't miss runtime resources if any
datas += collect_data_files("send2trash")

hiddenimports = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PIL.Image",
    "PIL.ImageOps",
    "PIL.ImageDraw",
    "send2trash",
]

excludes = [
    "tkinter",
    "unittest",
    "pytest",
    "matplotlib",
    "numpy",
    "scipy",
    "pandas",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtPdf",
    "PySide6.QtNetwork",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtSvg",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtXml",
    "PySide6.QtVirtualKeyboard",
]

icon_path = None
if sys.platform == "win32":
    icon_path = str(ROOT / "app" / "assets" / "app_icon.ico")
elif sys.platform == "darwin":
    icon_path = str(ROOT / "app" / "assets" / "app_icon.icns")

a = Analysis(
    [str(ROOT / "app" / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LightroomRawToolkit",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_path,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LightroomRawToolkit",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="LightroomRawToolkit.app",
        icon=icon_path,
        bundle_identifier="com.lightroomrawtoolkit.app",
        info_plist={
            "CFBundleDisplayName": "RAW & JPG Photo Toolkit",
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
