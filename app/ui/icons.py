from __future__ import annotations

import math
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"

DARKROOM_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <defs>
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#25252B"/>
      <stop offset="100%" stop-color="#131316"/>
    </linearGradient>
    <linearGradient id="starGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="100%" stop-color="#E4E4E7"/>
    </linearGradient>
  </defs>
  <rect x="24" y="24" width="464" height="464" rx="112" fill="url(#bgGrad)" stroke="#3F3F46" stroke-width="10"/>
  <circle cx="256" cy="256" r="154" fill="#18181D" stroke="#464652" stroke-width="12"/>
  <circle cx="256" cy="256" r="102" fill="none" stroke="#303039" stroke-width="6"/>
  <g stroke="#52525E" stroke-width="10" stroke-linecap="round">
    <line x1="256" y1="104" x2="338" y2="206"/>
    <line x1="388" y1="180" x2="306" y2="282"/>
    <line x1="388" y1="332" x2="256" y2="352"/>
    <line x1="256" y1="408" x2="174" y2="306"/>
    <line x1="124" y1="332" x2="206" y2="230"/>
    <line x1="124" y1="180" x2="256" y2="160"/>
  </g>
  <path d="M256 154 L282 230 L358 256 L282 282 L256 358 L230 282 L154 256 L230 230 Z" fill="url(#starGrad)"/>
</svg>
"""


def _resolve_assets_dir(assets_dir: Path | None = None) -> Path:
    if assets_dir is not None:
        return Path(assets_dir)
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            cand = Path(meipass) / "app" / "assets"
            if cand.is_dir():
                return cand
        exe_assets = Path(sys.executable).resolve().parent / "app" / "assets"
        if exe_assets.is_dir():
            return exe_assets
    return ASSETS_DIR


def resolve_app_icon_path(assets_dir: Path | None = None) -> Path | None:
    d = _resolve_assets_dir(assets_dir)
    for name in ("app_icon.ico", "app_icon.png", "app_icon.icns", "app_icon.svg"):
        p = d / name
        if p.is_file():
            return p
    return None


def render_darkroom_icon_pixmap(size: int = 256) -> QPixmap:
    """Render crisp Darkroom Shutter Star icon with QPainter at requested pixel size."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = size / 512.0

    grad = QLinearGradient(0, 24 * s, 0, 488 * s)
    grad.setColorAt(0.0, QColor("#25252B"))
    grad.setColorAt(1.0, QColor("#131316"))
    p.setPen(QPen(QColor("#3F3F46"), max(1.0, 10.0 * s)))
    p.setBrush(grad)
    p.drawRoundedRect(int(round(24 * s)), int(round(24 * s)), int(round(464 * s)), int(round(464 * s)), 112 * s, 112 * s)

    p.setPen(QPen(QColor("#464652"), max(1.0, 12.0 * s)))
    p.setBrush(QColor("#18181D"))
    p.drawEllipse(QPointF(256 * s, 256 * s), 154 * s, 154 * s)

    # 6 geometric shutter blades rotated smoothly around core
    p.setPen(QPen(QColor("#52525E"), max(1.0, 10.0 * s), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for k in range(6):
        ang = math.radians(k * 60.0 - 90.0)
        ang2 = ang + math.radians(48.0)
        x1 = (256.0 + 150.0 * math.cos(ang)) * s
        y1 = (256.0 + 150.0 * math.sin(ang)) * s
        x2 = (256.0 + 82.0 * math.cos(ang2)) * s
        y2 = (256.0 + 82.0 * math.sin(ang2)) * s
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    # Crisp 4-point star center
    star = QPainterPath()
    pts = [
        (256, 154),
        (282, 230),
        (358, 256),
        (282, 282),
        (256, 358),
        (230, 282),
        (154, 256),
        (230, 230),
    ]
    star.moveTo(pts[0][0] * s, pts[0][1] * s)
    for x, y in pts[1:]:
        star.lineTo(x * s, y * s)
    star.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#FAFAFA"))
    p.drawPath(star)
    p.end()
    return pm


def load_app_icon(assets_dir: Path | None = None) -> QIcon:
    """Load pre-rendered multi-resolution app icon, falling back cleanly to QPainter."""
    d = _resolve_assets_dir(assets_dir)
    icon = QIcon()
    ico_p = d / "app_icon.ico"
    png_p = d / "app_icon.png"
    if ico_p.is_file():
        icon.addFile(str(ico_p))
    if png_p.is_file():
        icon.addFile(str(png_p))
    if not icon.isNull():
        return icon
    for sz in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(render_darkroom_icon_pixmap(sz))
    return icon


def generate_icon_assets(assets_dir: Path | None = None) -> tuple[Path, Path, Path, Path]:
    """Generate canonical SVG, 512px PNG, Windows ICO, and macOS ICNS assets via Pillow supersampling."""
    from PIL import Image, ImageDraw

    d = Path(assets_dir) if assets_dir else ASSETS_DIR
    d.mkdir(parents=True, exist_ok=True)
    svg_path = d / "app_icon.svg"
    png_path = d / "app_icon.png"
    ico_path = d / "app_icon.ico"
    icns_path = d / "app_icon.icns"
    svg_path.write_text(DARKROOM_ICON_SVG, encoding="utf-8")

    # Supersample at 1024x1024 then downsample with LANCZOS for crisp anti-aliased edges
    dim = 1024
    img = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Outer squircle with subtle rim
    draw.rounded_rectangle([48, 48, 976, 976], radius=224, fill=(24, 24, 29, 255), outline=(63, 63, 70, 255), width=20)
    # Shutter iris ring
    draw.ellipse([204, 204, 820, 820], fill=(28, 28, 34, 255), outline=(74, 74, 86, 255), width=22)

    # 6 geometric aperture blades
    cx, cy = 512.0, 512.0
    for k in range(6):
        ang = math.radians(k * 60.0 - 90.0)
        ang2 = ang + math.radians(48.0)
        x1, y1 = cx + 298.0 * math.cos(ang), cy + 298.0 * math.sin(ang)
        x2, y2 = cx + 166.0 * math.cos(ang2), cy + 166.0 * math.sin(ang2)
        draw.line([(x1, y1), (x2, y2)], fill=(92, 92, 106, 255), width=20)

    # Studio 4-point star center
    star_pts = [
        (512, 308),
        (564, 460),
        (716, 512),
        (564, 564),
        (512, 716),
        (460, 564),
        (308, 512),
        (460, 460),
    ]
    draw.polygon(star_pts, fill=(250, 250, 252, 255))

    master = img.resize((512, 512), Image.Resampling.LANCZOS)
    master.save(png_path, format="PNG")
    master.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    master.save(icns_path, format="ICNS")
    return svg_path, png_path, ico_path, icns_path


if __name__ == "__main__":
    s, p, i, ic = generate_icon_assets()
    print(f"Generated: {s}, {p}, {i}, {ic}")
