from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageOps

from app.core.exif_bridge import subprocess_no_window_kwargs
from app.core.models import ThumbnailResult
from app.core.platform_paths import COMPANION_IMAGE_EXTENSIONS


class ThumbnailLoader:
    """Thread-safe bounded LRU + session-disk thumbnail decoder with ExifTool RAW fallback."""

    def __init__(
        self,
        exiftool_path: Path | None,
        cache_dir: Path | None = None,
        max_memory_items: int = 400,
    ) -> None:
        self.exiftool_path = exiftool_path
        self._owns_cache_dir = cache_dir is None
        self.cache_dir = (
            Path(cache_dir)
            if cache_dir is not None
            else Path(tempfile.mkdtemp(prefix="lrt_thumbs_"))
        )
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_memory_items = max(16, int(max_memory_items))
        self._lock = threading.Lock()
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

    def _encode_scaled_jpeg(self, source_bytes_or_path: bytes | Path, max_size: int) -> tuple[bytes, int, int] | None:
        try:
            if isinstance(source_bytes_or_path, (bytes, bytearray)):
                im_ctx = Image.open(io.BytesIO(source_bytes_or_path))
            else:
                im_ctx = Image.open(source_bytes_or_path)
            with im_ctx as img:
                img = ImageOps.exif_transpose(img)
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
                proc = subprocess.run(
                    [str(self.exiftool_path), "-b", tag, str(raw_path)],
                    capture_output=True,
                    timeout=20,
                    **subprocess_no_window_kwargs(),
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

        # 3. ExifTool embedded JPEG preview fallback for RAW-only / HEIF / DNG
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
            (self.cache_dir / f"{key}.jpg").write_bytes(data)
        except OSError:
            pass
        with self._lock:
            self._mem[key] = res
            self._mem.move_to_end(key)
            while len(self._mem) > self.max_memory_items:
                self._mem.popitem(last=False)
        return res

    def cleanup(self) -> None:
        with self._lock:
            self._mem.clear()
        if self._owns_cache_dir and self.cache_dir.exists():
            shutil.rmtree(self.cache_dir, ignore_errors=True)
