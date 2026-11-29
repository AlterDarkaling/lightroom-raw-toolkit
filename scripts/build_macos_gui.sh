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

echo "=== 1. Verifying Icon Assets ==="
"$PYTHON_BIN" -m app.ui.icons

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
