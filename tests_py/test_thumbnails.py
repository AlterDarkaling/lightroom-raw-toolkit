import io
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from app.core import config, exif_bridge, raw_preview, thumbnails


def _make_rotated_jpg(path: Path, width: int = 400, height: int = 200) -> None:
    img = Image.new("RGB", (width, height), color=(20, 140, 220))
    exif = Image.Exif()
    exif[0x0112] = 6  # Rotate 90 CW -> transposed becomes portrait (200x400 before resize)
    img.save(path, format="JPEG", exif=exif.tobytes())


class TestThumbnails(unittest.TestCase):
    def setUp(self) -> None:
        self.proj_root = config.resolve_project_root()
        self.et = exif_bridge.resolve_exiftool_path(self.proj_root)

    def test_direct_jpg_exif_orientation_and_scaling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jpg = root / "rot.jpg"
            cache_dir = root / "cache"
            _make_rotated_jpg(jpg, 400, 200)

            loader = thumbnails.ThumbnailLoader(self.et, cache_dir=cache_dir)
            try:
                res1 = loader.load_thumbnail(jpg, max_size=120)
                self.assertTrue(res1.ok)
                self.assertEqual(res1.source, "direct")
                self.assertLess(res1.width, res1.height)
                self.assertLessEqual(res1.height, 120)

                res_cached = loader.get_cached(jpg, max_size=120)
                self.assertIsNotNone(res_cached)
                assert res_cached is not None
                self.assertTrue(res_cached.ok)
            finally:
                loader.cleanup()

    def test_raw_uses_companion_jpg_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "DSC00001.ARW"
            comp = root / "DSC00001.JPG"
            raw.write_bytes(b"NOT A REAL RAW")
            Image.new("RGB", (300, 300), color=(90, 90, 90)).save(comp, format="JPEG")

            loader = thumbnails.ThumbnailLoader(self.et, cache_dir=root / "cache")
            try:
                res = loader.load_thumbnail(raw, companion_paths=(comp,), max_size=100)
                self.assertTrue(res.ok)
                self.assertEqual(res.source, "companion")
                self.assertEqual((res.width, res.height), (100, 100))
            finally:
                loader.cleanup()

    def test_raw_only_extracts_embedded_preview_via_exiftool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "ONLY.ARW"
            raw.write_bytes(b"RAWBYTES")
            buf = io.BytesIO()
            Image.new("RGB", (320, 240), color=(200, 50, 50)).save(buf, format="JPEG")
            fake_jpeg = buf.getvalue()

            loader = thumbnails.ThumbnailLoader(Path("exiftool.exe"), cache_dir=root / "cache")
            try:
                with mock.patch("app.core.thumbnails.run_exiftool_stdin") as m_run:
                    m_run.return_value = subprocess.CompletedProcess(
                        args=[], returncode=0, stdout=fake_jpeg, stderr=b""
                    )
                    res1 = loader.load_thumbnail(raw, max_size=160)
                    self.assertTrue(res1.ok)
                    self.assertEqual(res1.source, "exiftool")
                    self.assertEqual((res1.width, res1.height), (160, 120))
                    self.assertEqual(m_run.call_count, 1)

                    # Second call hits memory/disk cache without spawning ExifTool
                    res2 = loader.load_thumbnail(raw, max_size=160)
                    self.assertTrue(res2.ok)
                    self.assertEqual(m_run.call_count, 1)
            finally:
                loader.cleanup()

    def test_corrupt_or_empty_file_returns_graceful_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_jpg = root / "empty.jpg"
            bad_raw = root / "bad.arw"
            empty_jpg.write_bytes(b"")
            bad_raw.write_bytes(b"corrupt data")

            loader = thumbnails.ThumbnailLoader(self.et, cache_dir=root / "cache")
            try:
                r1 = loader.load_thumbnail(empty_jpg)
                r2 = loader.load_thumbnail(bad_raw)
                self.assertFalse(r1.ok)
                self.assertEqual(r1.source, "none")
                self.assertFalse(r2.ok)
                self.assertEqual(r2.source, "none")
            finally:
                loader.cleanup()

    def test_native_tiff_raw_preview_exif_and_bounded_lru_prune(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Build a realistic >16 KB JPEG payload with EXIF tags, wrapped inside a minimal TIFF/ARW IFD0 container
            jbuf = io.BytesIO()
            ex = Image.Exif()
            ex[0x0110] = "ILCE-TEST"
            ex[0x0112] = 6  # Rotate 90 CW -> portrait after transpose
            img = Image.new("RGB", (640, 400), color=(45, 110, 190))
            # Add gentle noise variation so JPEG payload exceeds 4 KB reliably
            px = img.load()
            for y in range(0, 400, 4):
                for x in range(0, 640, 4):
                    px[x, y] = ((x * 7) % 255, (y * 5) % 255, ((x + y) * 3) % 255)
            img.save(jbuf, format="JPEG", quality=92, exif=ex.tobytes())
            jpeg_bytes = jbuf.getvalue()

            ifd_offset = 8
            # 3 entries: Orientation (0x0112), JPEGInterchangeFormat (0x0201), JPEGInterchangeFormatLength (0x0202)
            jpeg_offset = ifd_offset + 2 + 3 * 12 + 4
            tiff_hdr = struct.pack("<2sHI", b"II", 42, ifd_offset)
            ifd = (
                struct.pack("<H", 3)
                + struct.pack("<HHII", 0x0112, 3, 1, 6)
                + struct.pack("<HHII", 0x0201, 4, 1, jpeg_offset)
                + struct.pack("<HHII", 0x0202, 4, 1, len(jpeg_bytes))
                + struct.pack("<I", 0)
            )
            synth_raw = root / "NATIVE.ARW"
            synth_raw.write_bytes(tiff_hdr + ifd + jpeg_bytes + b"\x00" * 512)

            loader = thumbnails.ThumbnailLoader(Path("missing_et.exe"), cache_dir=root / "cache", max_disk_bytes=12000)
            try:
                with mock.patch("subprocess.run") as m_run:
                    res = loader.load_thumbnail(synth_raw, max_size=200)
                    self.assertTrue(res.ok)
                    self.assertEqual(res.source, "raw_native")
                    self.assertLess(res.width, res.height)  # rotated portrait
                    exif_txt = raw_preview.read_exif_summary(synth_raw, exiftool_path=None)
                    self.assertIn("ILCE-TEST", exif_txt)
                    m_run.assert_not_called()

                # Test bounded disk pruning evicts older cache entries cleanly
                cdir = root / "cache"
                old_f = cdir / "oldest.jpg"
                mid_f = cdir / "mid.jpg"
                new_f = cdir / "newest.jpg"
                old_f.write_bytes(b"a" * 6000)
                mid_f.write_bytes(b"b" * 6000)
                new_f.write_bytes(b"c" * 6000)
                os.utime(old_f, (1000.0, 1000.0))
                os.utime(mid_f, (2000.0, 2000.0))
                os.utime(new_f, (3000.0, 3000.0))
                loader.prune_disk_cache()
                self.assertFalse(old_f.exists())
                self.assertTrue(new_f.exists())
            finally:
                loader.cleanup()


if __name__ == "__main__":
    unittest.main()
