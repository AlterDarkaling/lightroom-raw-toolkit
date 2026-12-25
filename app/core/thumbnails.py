from __future__ import annotations

import hashlib
import io
import os
import shutil
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageOps

from app.core import raw_preview
from app.core.exif_bridge import run_exiftool_stdin
from app.core.models import ThumbnailResult
from app.core.platform_paths import COMPANION_IMAGE_EXTENSIONS


def default_persistent_cache_dir() -> tuple[Path, bool]:
    """Return (cache_dir, owns_dir) bounded persistent disk cache directory across platforms."""
    candidates: list[Path] = []
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.append(Path(local_app) / "LightroomRawToolkit" / "thumb_cache")
    elif sys.platform == "darwin":
        candidates.append(Path.home() / "Library" / "Caches" / "LightroomRawToolkit" / "thumb_cache")
    else:
        xdg = os.environ.get("XDG_CACHE_HOME")
        base = Path(xdg) if xdg else (Path.home() / ".cache")
        candidates.append(base / "LightroomRawToolkit" / "thumb_cache")
    candidates.append(Path(tempfile.gettempdir()) / "LightroomRawToolkit" / "thumb_cache")
    for c in candidates:
        try:
            c.mkdir(parents=True, exist_ok=True)
            return c, False
        except OSError:
            continue
    return Path(tempfile.mkdtemp(prefix="lrt_thumbs_")), True


class ThumbnailLoader:
    """Thread-safe bounded LRU + persistent disk thumbnail decoder with native RAW + ExifTool fallback."""

    def __init__(
        self,
        exiftool_path: Path | None,
        cache_dir: Path | None = None,
        max_memory_items: int = 400,
        max_disk_bytes: int = 512 * 1024 * 1024,
    ) -> None:
        self.exiftool_path = exiftool_path
        self._is_persistent = cache_dir is None
        if cache_dir is not None:
            self.cache_dir = Path(cache_dir)
            self._owns_cache_dir = False
        else:
            self.cache_dir, self._owns_cache_dir = default_persistent_cache_dir()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_memory_items = max(16, int(max_memory_items))
        self.max_disk_bytes = max(1024, int(max_disk_bytes))
        self._write_count = 0
        self._lock = threading.Lock()
        self._prune_lock = threading.Lock()
        self._mem: OrderedDict[str, ThumbnailResult] = OrderedDict()

    def _cache_key(self, path: Path, max_size: int) -> str | None:
        try:
            st = path.stat()
        except OSError:
            return None
        if st.st_size <= 0:
            return None
        raw = f"{str(path).lower()}|{st.st_mtime_ns}|{st.st_size}|{max_size}"
        return hashlib.sha1(raw.encode("utf-8", errors="replace")).hexdigest()

    def get_cached(self, path: Path, max_size: int = 240) -> ThumbnailResult | None:
        key = self._cache_key(path, max_size)
        if key is None:
            return None
        with self._lock:
            hit = self._mem.get(key)
            if hit is not None:
                self._mem.move_to_end(key)
                return hit

        disk_file = self.cache_dir / f"{key}.jpg"
        if disk_file.is_file():
            try:
                data = disk_file.read_bytes()
                with Image.open(io.BytesIO(data)) as im:
                    w, h = im.size
                try:
                    now = time.time()
                    os.utime(disk_file, (now, now))
                except OSError:
                    pass
                res = ThumbnailResult(
                    ok=True, path=path, source="cache", image_bytes=data, width=w, height=h
                )
                with self._lock:
                    self._mem[key] = res
                    self._mem.move_to_end(key)
                    while len(self._mem) > self.max_memory_items:
                        self._mem.popitem(last=False)
                return res
            except Exception:
                pass
        return None

    def _encode_scaled_jpeg(
        self,
        source_bytes_or_path: bytes | Path,
        max_size: int,
        fallback_orientation: int = 1,
    ) -> tuple[bytes, int, int] | None:
        try:
            if isinstance(source_bytes_or_path, (bytes, bytearray)):
                im_ctx = Image.open(io.BytesIO(source_bytes_or_path))
            else:
                im_ctx = Image.open(source_bytes_or_path)
            with im_ctx as img:
                ex = img.getexif()
                cur_orient = ex.get(0x0112) if ex else None
                if cur_orient in (2, 3, 4, 5, 6, 7, 8):
                    img = ImageOps.exif_transpose(img)
                elif fallback_orientation in (2, 3, 4, 5, 6, 7, 8):
                    trans_map = {
                        2: Image.Transpose.FLIP_LEFT_RIGHT,
                        3: Image.Transpose.ROTATE_180,
                        4: Image.Transpose.FLIP_TOP_BOTTOM,
                        5: Image.Transpose.TRANSPOSE,
                        6: Image.Transpose.ROTATE_270,
                        7: Image.Transpose.TRANSVERSE,
                        8: Image.Transpose.ROTATE_90,
                    }
                    op = trans_map.get(fallback_orientation)
                    if op is not None:
                        img = img.transpose(op)
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                elif img.mode == "L":
                    img = img.convert("RGB")
                img.thumbnail((max_size, max_size), Image.Resampling.BILINEAR)
                w, h = img.size
                out = io.BytesIO()
                img.save(out, format="JPEG", quality=85)
                return out.getvalue(), w, h
        except Exception:
            return None

    def _extract_raw_preview_bytes(self, raw_path: Path) -> bytes | None:
        if self.exiftool_path is None:
            return None
        for tag in ("-PreviewImage", "-JpgFromRaw", "-ThumbnailImage"):
            try:
                proc = run_exiftool_stdin(
                    self.exiftool_path,
                    ["-b", tag],
                    [raw_path],
                    timeout=20,
                    binary_stdout=True,
                )
                if proc.returncode == 0 and proc.stdout and len(proc.stdout) > 128:
                    return proc.stdout
            except Exception:
                continue
        return None

    def load_thumbnail(
        self,
        path: Path,
        companion_paths: tuple[Path, ...] = (),
        max_size: int = 240,
    ) -> ThumbnailResult:
        """Load scaled thumbnail bytes from cache, companion JPG, direct image, or ExifTool preview."""
        cached = self.get_cached(path, max_size=max_size)
        if cached is not None:
            return cached

        key = self._cache_key(path, max_size)
        if key is None:
            return ThumbnailResult(ok=False, path=path, source="none", error="missing or empty file")

        encoded: tuple[bytes, int, int] | None = None
        source = "none"

        # 1. Companion JPG/JPEG/HIF/HEIC (for RAW cleanup previews)
        for comp in companion_paths:
            if comp.is_file() and comp.suffix.lower() in (".jpg", ".jpeg", ".hif", ".heic"):
                encoded = self._encode_scaled_jpeg(comp, max_size)
                if encoded is not None:
                    source = "companion"
                    break

        # 2. Direct decode if the file itself is a standard image
        if encoded is None and path.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"):
            encoded = self._encode_scaled_jpeg(path, max_size)
            if encoded is not None:
                source = "direct"

        # 3. Zero-subprocess native RAW embedded JPEG preview extraction (ARW/CR2/NEF/DNG/CR3)
        if encoded is None and path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
            native = raw_preview.extract_embedded_jpeg_with_orientation(path)
            if native is not None:
                emb_bytes, raw_orient = native
                encoded = self._encode_scaled_jpeg(emb_bytes, max_size, fallback_orientation=raw_orient)
                if encoded is not None:
                    source = "raw_native"

        # 4. ExifTool embedded JPEG preview fallback for RAW-only / HEIF / proprietary formats
        if encoded is None and path.suffix.lower() not in (".jpg", ".jpeg"):
            raw_bytes = self._extract_raw_preview_bytes(path)
            if raw_bytes is not None:
                encoded = self._encode_scaled_jpeg(raw_bytes, max_size)
                if encoded is not None:
                    source = "exiftool"

        if encoded is None:
            return ThumbnailResult(ok=False, path=path, source="none", error="unreadable or no preview")

        data, w, h = encoded
        res = ThumbnailResult(ok=True, path=path, source=source, image_bytes=data, width=w, height=h)
        try:
            final_path = self.cache_dir / f"{key}.jpg"
            tmp_path = self.cache_dir / f".{key}.{os.getpid()}.{threading.get_ident()}.tmp"
            tmp_path.write_bytes(data)
            os.replace(tmp_path, final_path)
            with self._lock:
                self._write_count += 1
                should_prune = self._is_persistent and (self._write_count % 40 == 0)
            if should_prune:
                self.prune_disk_cache()
        except OSError:
            pass
        with self._lock:
            self._mem[key] = res
            self._mem.move_to_end(key)
            while len(self._mem) > self.max_memory_items:
                self._mem.popitem(last=False)
        return res

    def prune_disk_cache(self) -> None:
        """Keep persistent disk cache bounded under max_disk_bytes by evicting oldest .jpg files."""
        if not self._prune_lock.acquire(blocking=False):
            return
        try:
            entries: list[tuple[float, int, Path]] = []
            total = 0
            for p in self.cache_dir.glob("*.jpg"):
                try:
                    st = p.stat()
                    total += st.st_size
                    entries.append((st.st_mtime, st.st_size, p))
                except OSError:
                    continue
            if total <= self.max_disk_bytes:
                return
            entries.sort(key=lambda item: item[0])  # oldest mtime first
            target_bytes = int(self.max_disk_bytes * 0.85)
            for _mt, sz, p in entries:
                if total <= target_bytes:
                    break
                try:
                    p.unlink()
                    total -= sz
                except OSError:
                    continue
        except OSError:
            pass
        finally:
            self._prune_lock.release()

    def cleanup(self) -> None:
        with self._lock:
            self._mem.clear()
        if self._owns_cache_dir and self.cache_dir.exists():
            shutil.rmtree(self.cache_dir, ignore_errors=True)
