from __future__ import annotations

import json
import sys
from pathlib import Path

VALID_THEMES = ("auto", "daylight", "darkroom", "mono_light", "mono_dark", "fuji", "kodak")


def _migrate_legacy_theme(mode: str | None, accent: str | None) -> str:
    m = (mode or "").lower()
    a = (accent or "").lower()
    if m == "auto" or not m:
        return "auto"
    if m == "light":
        if a == "mono":
            return "mono_light"
        if a == "emerald":
            return "fuji"
        return "daylight"
    if m == "dark":
        if a == "mono":
            return "mono_dark"
        if a == "amber":
            return "kodak"
        return "darkroom"
    return "auto"


def resolve_project_root(start_dir: Path | None = None) -> Path:
    """Resolve toolkit root directory for config/logs/backups (frozen-safe)."""
    if start_dir is None and getattr(sys, "frozen", False):
        exe_path = Path(sys.executable).resolve()
        if sys.platform == "darwin" and ".app/Contents/MacOS" in exe_path.as_posix():
            app_support = Path.home() / "Library" / "Application Support" / "LightroomRawToolkit"
            app_support.mkdir(parents=True, exist_ok=True)
            return app_support
        return exe_path.parent

    cur = Path(start_dir).resolve() if start_dir else Path(__file__).resolve().parents[2]
    for candidate in (cur, cur.parent, cur.parent.parent):
        if (candidate / "app" / "core").is_dir() or (candidate / "lib" / "PhotoMetaCommon.ps1").is_file():
            return candidate
    return cur


def load_local_config(project_root: Path) -> dict[str, str]:
    """Read config.local.json safely; returns normalized dict with LastRoot, Lang, and Theme."""
    cfg_path = Path(project_root) / "config.local.json"
    result: dict[str, str] = {
        "LastRoot": "",
        "Lang": "auto",
        "Theme": "auto",
    }
    if not cfg_path.is_file():
        return result
    try:
        raw = cfg_path.read_text(encoding="utf-8-sig")
        data = json.loads(raw)
        if isinstance(data, dict):
            if isinstance(data.get("LastRoot"), str):
                result["LastRoot"] = data["LastRoot"]
            if isinstance(data.get("Lang"), str) and data["Lang"] in ("auto", "zh", "en"):
                result["Lang"] = data["Lang"]
            raw_theme = data.get("Theme")
            if isinstance(raw_theme, str) and raw_theme in VALID_THEMES:
                result["Theme"] = raw_theme
            elif isinstance(data.get("ThemeMode"), str):
                result["Theme"] = _migrate_legacy_theme(data.get("ThemeMode"), data.get("ThemeAccent"))
    except (OSError, ValueError):
        pass
    return result


def save_local_config(
    project_root: Path,
    last_root: str | None = None,
    lang: str | None = None,
    theme: str | None = None,
) -> Path:
    """Persist LastRoot, Lang, and unified Theme into config.local.json cleanly."""
    root = Path(project_root)
    existing = load_local_config(root)
    payload = {
        "LastRoot": last_root if last_root else existing.get("LastRoot", ""),
        "Lang": lang if lang in ("zh", "en", "auto") else existing.get("Lang", "auto"),
        "Theme": theme if theme in VALID_THEMES else existing.get("Theme", "auto"),
    }
    cfg_path = root / "config.local.json"
    cfg_path.write_text(json.dumps(payload, ensure_ascii=False, indent=4), encoding="utf-8")
    return cfg_path
