# -*- mode: python ; coding: utf-8 -*-

import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).resolve().parent

datas = [(str(ROOT / "app" / "assets"), "app/assets")]
if sys.platform == "win32" and (ROOT / "tools" / "exiftool.exe").is_file():
    datas.append((str(ROOT / "tools"), "tools"))
elif sys.platform == "darwin" and (ROOT / "tools" / "exiftool").is_file():
    datas.append((str(ROOT / "tools"), "tools"))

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
            "CFBundleShortVersionString": os.environ.get("LRT_VERSION", "1.3.1").lstrip("vV"),
            "CFBundleVersion": os.environ.get("LRT_VERSION", "1.3.1").lstrip("vV"),
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
