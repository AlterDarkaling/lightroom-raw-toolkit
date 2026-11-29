from __future__ import annotations

import json
from pathlib import Path


def resolve_project_root(start_dir: Path | None = None) -> Path:
    """Resolve toolkit root directory containing lib/, scripts/, or app/."""
    cur = Path(start_dir).resolve() if start_dir else Path(__file__).resolve().parents[2]
    for candidate in (cur, cur.parent, cur.parent.parent):
        if (candidate / "app" / "core").is_dir() or (candidate / "lib" / "PhotoMetaCommon.ps1").is_file():
            return candidate
    return cur


def load_local_config(project_root: Path) -> dict[str, str]:
    """Read config.local.json safely; returns normalized dict with LastRoot and Lang."""
    cfg_path = Path(project_root) / "config.local.json"
    result: dict[str, str] = {"LastRoot": "", "Lang": "auto"}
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
    except (OSError, ValueError):
        pass
    return result


def save_local_config(project_root: Path, last_root: str | None, lang: str | None) -> Path:
    """Persist LastRoot and Lang into config.local.json atomically."""
    root = Path(project_root)
    existing = load_local_config(root)
    payload = {
        "LastRoot": last_root if last_root else existing.get("LastRoot", ""),
        "Lang": lang if lang in ("zh", "en", "auto") else existing.get("Lang", "auto"),
    }
    cfg_path = root / "config.local.json"
    cfg_path.write_text(json.dumps(payload, ensure_ascii=False, indent=4), encoding="utf-8")
    return cfg_path
