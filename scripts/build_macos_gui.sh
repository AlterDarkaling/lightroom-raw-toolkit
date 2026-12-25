#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON_BIN:-python3}"
ARCH="$(uname -m)"
if [[ "$ARCH" == "arm64" ]]; then
  ARCH_LABEL="arm64"
else
  ARCH_LABEL="x64"
fi

if ! "$PYTHON_BIN" -m PyInstaller --version >/dev/null 2>&1; then
  echo "ERROR: PyInstaller not installed for $PYTHON_BIN. Run: $PYTHON_BIN -m pip install pyinstaller" >&2
  exit 1
fi

echo "=== 1. Verifying Icon Assets ==="
if [[ ! -f "$ROOT_DIR/app/assets/app_icon.icns" || ! -f "$ROOT_DIR/app/assets/app_icon.png" ]]; then
  "$PYTHON_BIN" -m app.ui.icons
fi

ET_STAGE_DIR=""
CREATED_ET_FILE=""
CREATED_LIB_DIR=""
cleanup_tools() {
  if [[ -n "$CREATED_ET_FILE" && -f "$CREATED_ET_FILE" ]]; then
    rm -f "$CREATED_ET_FILE"
  fi
  if [[ -n "$CREATED_LIB_DIR" && -d "$CREATED_LIB_DIR" ]]; then
    rm -rf "$CREATED_LIB_DIR"
  fi
  if [[ -n "$ET_STAGE_DIR" && -d "$ET_STAGE_DIR" ]]; then
    rm -rf "$ET_STAGE_DIR"
  fi
}
trap cleanup_tools EXIT

if [[ ! -f "$ROOT_DIR/tools/exiftool" ]]; then
  if command -v exiftool >/dev/null 2>&1; then
    REAL_ET="$("$PYTHON_BIN" -c 'import os, shutil; print(os.path.realpath(shutil.which("exiftool")))')"
    ET_BIN_DIR="$(dirname "$REAL_ET")"
    mkdir -p "$ROOT_DIR/tools"
    # Prefer standalone tarball copy when caller stages one; otherwise copy Perl script + lib
    # and rely on PERL5LIB injection in app/core/exif_bridge.py for non-Homebrew Macs.
    cp "$REAL_ET" "$ROOT_DIR/tools/exiftool"
    chmod +x "$ROOT_DIR/tools/exiftool"
    CREATED_ET_FILE="$ROOT_DIR/tools/exiftool"
    if [[ -d "$ET_BIN_DIR/../libexec/lib" ]]; then
      cp -R "$ET_BIN_DIR/../libexec/lib" "$ROOT_DIR/tools/lib"
      CREATED_LIB_DIR="$ROOT_DIR/tools/lib"
    elif [[ -d "$ET_BIN_DIR/lib" ]]; then
      cp -R "$ET_BIN_DIR/lib" "$ROOT_DIR/tools/lib"
      CREATED_LIB_DIR="$ROOT_DIR/tools/lib"
    fi
    # Rewrite Homebrew Cellar lib path if present so bundled exiftool is relocatable.
    "$PYTHON_BIN" -c '
import pathlib, re
p = pathlib.Path("tools/exiftool")
txt = p.read_text(encoding="utf-8", errors="ignore")
new = re.sub(r"use lib [^\n;]+;", "use FindBin; use lib \"$FindBin::RealBin/lib\";", txt, count=1)
if new != txt:
    p.write_text(new, encoding="utf-8")
'
    echo "Bundled macOS ExifTool from: $REAL_ET"
  else
    echo "ERROR: exiftool not found in tools/exiftool or PATH; refusing to build bundle without ExifTool." >&2
    exit 1
  fi
fi

# Verify bundled exiftool runs with minimal PATH and isolated PERL5LIB.
env -i PATH="/usr/bin:/bin" PERL5LIB="$ROOT_DIR/tools/lib" "$ROOT_DIR/tools/exiftool" -ver >/dev/null

echo "=== 2. Building LightroomRawToolkit.app via PyInstaller ==="
rm -rf build dist
"$PYTHON_BIN" -m PyInstaller --clean --noconfirm packaging/LightroomRawToolkit.spec

APP_BIN="dist/LightroomRawToolkit.app/Contents/MacOS/LightroomRawToolkit"
if [[ ! -x "$APP_BIN" ]]; then
  echo "ERROR: Expected built binary at $APP_BIN" >&2
  exit 1
fi

echo "=== 3. Running Headless Binary Smoke Test ==="
QT_QPA_PLATFORM=offscreen "$APP_BIN" --offline-self-test

echo "=== 4. Creating Distributable DMG ==="
STAGE_DIR="dist/dmg_stage"
DMG_PATH="dist/LightroomRawToolkit-macos-${ARCH_LABEL}.dmg"
rm -rf "$STAGE_DIR" "$DMG_PATH"
mkdir -p "$STAGE_DIR"
cp -R "dist/LightroomRawToolkit.app" "$STAGE_DIR/"
ln -s /Applications "$STAGE_DIR/Applications"

hdiutil create \
  -volname "Lightroom RAW Toolkit" \
  -srcfolder "$STAGE_DIR" \
  -ov \
  -format UDZO \
  "$DMG_PATH"

rm -rf "$STAGE_DIR"
echo "Built DMG: $DMG_PATH"
