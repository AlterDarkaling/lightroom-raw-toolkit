from __future__ import annotations

import json
import sys
from pathlib import Path

VALID_THEME_MODES = ("auto", "light", "dark")
VALID_THEME_ACCENTS = ("mono", "cobalt", "emerald", "amber", "violet", "coral")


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
    """Read config.local.json safely; returns normalized dict with LastRoot, Lang, ThemeMode, ThemeAccent."""
    cfg_path = Path(project_root) / "config.local.json"
    result: dict[str, str] = {
        "LastRoot": "",
        "Lang": "auto",
        "ThemeMode": "auto",
        "ThemeAccent": "mono",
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
            if isinstance(data.get("ThemeMode"), str) and data["ThemeMode"] in VALID_THEME_MODES:
                result["ThemeMode"] = data["ThemeMode"]
            if isinstance(data.get("ThemeAccent"), str) and data["ThemeAccent"] in VALID_THEME_ACCENTS:
                result["ThemeAccent"] = data["ThemeAccent"]
    except (OSError, ValueError):
        pass
    return result


def save_local_config(
    project_root: Path,
    last_root: str | None = None,
    lang: str | None = None,
    theme_mode: str | None = None,
    theme_accent: str | None = None,
) -> Path:
    """Persist LastRoot, Lang, ThemeMode, and ThemeAccent into config.local.json cleanly."""
    root = Path(project_root)
    existing = load_local_config(root)
    payload = {
        "LastRoot": last_root if last_root else existing.get("LastRoot", ""),
        "Lang": lang if lang in ("zh", "en", "auto") else existing.get("Lang", "auto"),
        "ThemeMode": theme_mode if theme_mode in VALID_THEME_MODES else existing.get("ThemeMode", "auto"),
        "ThemeAccent": (
            theme_accent if theme_accent in VALID_THEME_ACCENTS else existing.get("ThemeAccent", "mono")
        ),
    }
    cfg_path = root / "config.local.json"
    cfg_path.write_text(json.dumps(payload, ensure_ascii=False, indent=4), encoding="utf-8")
    return cfg_path
