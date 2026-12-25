from __future__ import annotations

import ctypes
import os
import string
import sys
from pathlib import Path

DEFAULT_RAW_EXTENSIONS: list[str] = [
    ".arw", ".cr2", ".cr3", ".nef", ".nrw", ".raf", ".orf", ".rw2", ".dng", ".pef", ".srw"
]

COMPANION_IMAGE_EXTENSIONS: tuple[str, ...] = (".jpg", ".jpeg", ".hif", ".heic")

RAW_MIME_TYPES: dict[str, tuple[str, ...]] = {
    ".arw": ("image/x-sony-arw",),
    ".cr2": ("image/x-canon-cr2",),
    ".cr3": ("image/x-canon-cr3", "image/cr3"),
    ".nef": ("image/x-nikon-nef",),
    ".nrw": ("image/x-nikon-nrw",),
    ".raf": ("image/x-fuji-raf", "image/x-fujifilm-raf"),
    ".orf": ("image/x-olympus-orf",),
    ".rw2": ("image/x-panasonic-rw2",),
    ".dng": ("image/x-adobe-dng", "image/dng"),
    ".pef": ("image/x-pentax-pef",),
    ".srw": ("image/x-samsung-srw",),
}


def normalize_extension_list(exts: list[str]) -> list[str]:
    """Normalize extensions to unique lowercase '.ext' strings."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in exts:
        for token in str(raw).replace(";", ",").split(","):
            e = token.strip().lower()
            if not e:
                continue
            if not e.startswith("."):
                e = "." + e
            if e not in seen:
                seen.add(e)
                out.append(e)
    return out


def get_special_dirs() -> dict[str, Path]:
    """Return cross-platform user special folders (Documents, Pictures, AppData/AppSupport)."""
    home = Path.home()
    docs = home / "Documents"
    pics = home / "Pictures"
    app_data = home
    local_app_data = home

    if os.name == "nt":
        # Windows may redirect Documents/Pictures (e.g. OneDrive or custom drive)
        try:
            buf = ctypes.create_unicode_buffer(260)
            shell32 = ctypes.windll.shell32
            if shell32.SHGetFolderPathW(None, 0x0005, None, 0, buf) == 0 and buf.value:
                docs = Path(buf.value)
            if shell32.SHGetFolderPathW(None, 0x0027, None, 0, buf) == 0 and buf.value:
                pics = Path(buf.value)
        except Exception:
            pass
        app_data = Path(os.environ.get("APPDATA") or (home / "AppData" / "Roaming"))
        local_app_data = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
    elif sys.platform == "darwin":
        app_support = home / "Library" / "Application Support"
        app_data = app_support
        local_app_data = app_support
    else:
        xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (home / ".local" / "share"))
        app_data = xdg_data
        local_app_data = xdg_data

    return {
        "home": home,
        "documents": docs,
        "pictures": pics,
        "app_data": app_data,
        "local_app_data": local_app_data,
    }


def get_windows_drive_maps() -> tuple[dict[str, str], dict[str, str]]:
    """Map fixed/removable Windows drives to Volume GUID and 8-hex VolumeSerialNumber cleanly.

    Filters strictly to DRIVE_REMOVABLE (2) and DRIVE_FIXED (3) via single-backslash
    root paths so offline/remote network shares (Z:\\) never cause multi-second SMB stalls.
    """
    guid_to_drive: dict[str, str] = {}
    serial_to_drive: dict[str, str] = {}
    if sys.platform != "win32":
        return guid_to_drive, serial_to_drive

    try:
        k32 = ctypes.windll.kernel32
        mask = k32.GetLogicalDrives()
        vbuf = ctypes.create_unicode_buffer(128)
        for idx, ch in enumerate(string.ascii_uppercase):
            if not (mask & (1 << idx)):
                continue
            root = f"{ch}:\\"
            if k32.GetDriveTypeW(root) not in (2, 3):
                continue
            if k32.GetVolumeNameForVolumeMountPointW(root, vbuf, 128) and vbuf.value:
                guid_to_drive[vbuf.value.rstrip("\\/").lower()] = root
            ser = ctypes.c_ulong(0)
            if k32.GetVolumeInformationW(root, None, 0, ctypes.byref(ser), None, None, None, 0):
                serial_to_drive[f"{ser.value:08X}"] = root
    except Exception:
        pass
    return guid_to_drive, serial_to_drive


RAW_SUBDIR_NAMES: frozenset[str] = frozenset({
    "raw", "raws", "arw", "cr2", "cr3", "nef", "nrw", "raf", "dng", "orf", "rw2", "pef", "srw"
})
IMG_SUBDIR_NAMES: frozenset[str] = frozenset({
    "jpg", "jpeg", "jpgs", "jpegs", "heif", "hif", "heic", "export", "exports", "out", "selects"
})


def find_sibling_dirs(cur_dir: Path, target_kind: str) -> list[Path]:
    """Locate sibling RAW/ or JPG/ folders under the same parent directory."""
    parent = cur_dir.parent
    if not parent.is_dir():
        return []
    cur_l = cur_dir.name.lower()
    if target_kind == "img":
        if cur_l not in RAW_SUBDIR_NAMES:
            return []
        wanted = IMG_SUBDIR_NAMES
    elif target_kind == "raw":
        if cur_l not in IMG_SUBDIR_NAMES:
            return []
        wanted = RAW_SUBDIR_NAMES
    else:
        return []
    try:
        return sorted(
            (d for d in parent.iterdir() if d.is_dir() and d.name.lower() in wanted),
            key=lambda p: p.name.lower(),
        )
    except OSError:
        return []


def is_network_or_unc_path(path: Path) -> bool:
    """Return True if path resides on a UNC share or network drive where Recycle Bin is unreliable."""
    raw = str(path)
    try:
        resolved = str(path.resolve())
    except OSError:
        resolved = raw
    for s in (raw, resolved):
        if s.startswith("\\\\") or s.startswith("//"):
            return True
    if sys.platform == "win32":
        drive, _ = os.path.splitdrive(resolved)
        if drive and len(drive) == 2 and drive[1] == ":":
            try:
                return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 4  # DRIVE_REMOTE
            except Exception:
                return False
    elif sys.platform == "darwin" and resolved.startswith("/Volumes/"):
        try:
            import subprocess

            vol_parts = Path(resolved).parts
            if len(vol_parts) >= 3:
                mount_pt = f"/Volumes/{vol_parts[2]}"
                out = subprocess.run(["mount"], capture_output=True, text=True, timeout=2).stdout
                for line in out.splitlines():
                    if f" on {mount_pt} (" in line and any(t in line.lower() for t in ("smbfs", "afpfs", "nfs", "webdav")):
                        return True
        except Exception:
            pass
    return False
