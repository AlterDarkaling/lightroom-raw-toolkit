import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from app.core import config, exif_bridge


def _make_valid_jpg(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), color=(40, 90, 140)).save(path, format="JPEG")


class TestExifBridge(unittest.TestCase):
    def test_merge_rating_fail_safe_precedence(self) -> None:
        self.assertEqual(exif_bridge.merge_rating(None, 0), 0)
        self.assertEqual(exif_bridge.merge_rating(0, -1), -1)
        self.assertEqual(exif_bridge.merge_rating(-1, 0), -1)
        self.assertEqual(exif_bridge.merge_rating(-1, 2), 2)
        self.assertEqual(exif_bridge.merge_rating(1, -1), 1)

    def test_parse_exiftool_rating_obj_tags(self) -> None:
        self.assertEqual(exif_bridge.parse_exiftool_rating_obj({"FileType": "ARW", "XMP:Pick": 1}), 1)
        self.assertEqual(exif_bridge.parse_exiftool_rating_obj({"FileType": "JPEG", "EXIF:RatingPercent": 50}), 3)
        self.assertEqual(exif_bridge.parse_exiftool_rating_obj({"FileType": "XMP", "XMP:PickLabel": 3}), 1)
        self.assertEqual(exif_bridge.parse_exiftool_rating_obj({"FileType": "XMP", "XMP:PickLabel": 1}), 0)
        self.assertEqual(exif_bridge.parse_exiftool_rating_obj({"XMP:Rating": 5}), -1)
        self.assertEqual(exif_bridge.parse_exiftool_rating_obj({"FileType": "JPEG", "Error": "Bad"}), -1)
        self.assertEqual(exif_bridge.parse_exiftool_rating_obj({"FileType": "ARW", "XMP:Label": "Red"}, protect_color_labels=False), 0)
        self.assertEqual(exif_bridge.parse_exiftool_rating_obj({"FileType": "ARW", "XMP:Label": "Red"}, protect_color_labels=True), 1)
        self.assertEqual(exif_bridge.parse_exiftool_rating_obj({"FileType": "ARW", "XMP:Label": "None"}, protect_color_labels=True), 0)

    def test_sidecar_ownership_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_arw = root / "A.ARW"
            raw_cr3 = root / "B.CR3"
            jpg_a = root / "A.JPG"
            xmp_hif = root / "A.xmp"
            xmp_cr3 = root / "B.xmp"
            xmp_amb = root / "C.xmp"
            raw_c = root / "C.ARW"
            jpg_c = root / "C.JPG"

            for p in (raw_arw, raw_cr3, jpg_a, raw_c, jpg_c):
                p.write_bytes(b"x")
            xmp_hif.write_text('<xmp SidecarForExtension="HIF" RawFileName="A.HIF"/>', encoding="utf-8")
            xmp_cr3.write_text('<xmp SidecarForExtension="CR3" RawFileName="B.CR3"/>', encoding="utf-8")
            xmp_amb.write_text("<xmp Rating='3'/>", encoding="utf-8")

            folder_map = {p.name.lower(): p for p in root.iterdir()}
            self.assertFalse(exif_bridge.sidecar_belongs_to_raw(xmp_hif, raw_arw, folder_map))
            self.assertTrue(exif_bridge.sidecar_belongs_to_raw(xmp_cr3, raw_cr3, folder_map))
            self.assertFalse(exif_bridge.sidecar_belongs_to_jpg(xmp_cr3, root / "B.JPG", folder_map))
            self.assertFalse(exif_bridge.sidecar_belongs_to_jpg(xmp_amb, jpg_c, folder_map))
            self.assertIsNone(exif_bridge.sidecar_belongs_to_raw(root / "MISSING.xmp", raw_arw, folder_map))

    def test_get_file_rating_map_and_write_preserves_mtime(self) -> None:
        proj_root = config.resolve_project_root()
        et = exif_bridge.resolve_exiftool_path(proj_root)
        self.assertIsNotNone(et, "exiftool must be resolved for live ExifTool test")
        assert et is not None

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jpg = root / "IMG_0001.JPG"
            dk_xmp = root / "DIGI_ACC.xmp"
            dk_rej = root / "DIGI_REJ.xmp"
            _make_valid_jpg(jpg)
            orig_ts = 1767225600.0
            os.utime(jpg, (orig_ts, orig_ts))

            dk_xmp.write_text(
                '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                '<rdf:Description xmlns:digiKam="http://www.digikam.org/ns/1.0/" digiKam:PickLabel="3"/></rdf:RDF></x:xmpmeta>',
                encoding="utf-8",
            )
            dk_rej.write_text(
                '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                '<rdf:Description xmlns:digiKam="http://www.digikam.org/ns/1.0/" digiKam:PickLabel="1"/></rdf:RDF></x:xmpmeta>',
                encoding="utf-8",
            )

            fails = exif_bridge.write_ratings_to_jpgs({3: [jpg]}, et)
            self.assertEqual(fails, [])
            self.assertLessEqual(abs(jpg.stat().st_mtime - orig_ts), 2.0)

            rmap = exif_bridge.get_file_rating_map([jpg, dk_xmp, dk_rej], et)
            self.assertEqual(rmap[jpg], 3)
            self.assertEqual(rmap[dk_xmp], 1)
            self.assertEqual(rmap[dk_rej], 0)

    def test_resolve_exiftool_path_in_frozen_meipass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            meipass = root / "_internal"
            exe_name = "exiftool.exe" if os.name == "nt" else "exiftool"
            bundled_et = meipass / "tools" / exe_name
            bundled_et.parent.mkdir(parents=True)
            bundled_et.write_bytes(b"et")
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "_MEIPASS", str(meipass), create=True), \
                 mock.patch.object(sys, "executable", str(root / "App.exe")):
                self.assertEqual(exif_bridge.resolve_exiftool_path(root / "app_data"), bundled_et)

    def test_protect_edited_xmp_and_write_raw_xmp_rating(self) -> None:
        self.assertEqual(
            exif_bridge.parse_exiftool_rating_obj(
                {"File:FileType": "XMP", "XMP-crs:HasSettings": True},
                protect_edited_xmp=False,
            ),
            0,
        )
        self.assertEqual(
            exif_bridge.parse_exiftool_rating_obj(
                {"File:FileType": "XMP", "XMP-crs:HasCrop": "True"},
                protect_edited_xmp=True,
            ),
            1,
        )

        proj_root = config.resolve_project_root()
        et = exif_bridge.resolve_exiftool_path(proj_root)
        assert et is not None
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw1 = root / "SHOT_01.ARW"
            raw1.write_bytes(b"raw")
            written_xmp = exif_bridge.write_raw_xmp_rating(raw1, 4, exiftool_path=et)
            self.assertEqual(written_xmp.name, "SHOT_01.xmp")
            self.assertEqual(exif_bridge.get_file_rating_map([written_xmp], et)[written_xmp], 4)

            # Update existing RAW XMP back to 2 stars
            exif_bridge.write_raw_xmp_rating(raw1, 2, exiftool_path=et)
            self.assertEqual(exif_bridge.get_file_rating_map([written_xmp], et)[written_xmp], 2)

            # If <stem>.xmp already belongs to JPG, write <raw>.xmp instead of clobbering JPG's XMP
            raw2 = root / "SHOT_02.ARW"
            jpg2 = root / "SHOT_02.JPG"
            raw2.write_bytes(b"raw")
            _make_valid_jpg(jpg2)
            jpg_xmp = root / "SHOT_02.xmp"
            exif_bridge.write_xmp_sidecar(jpg_xmp, 5, jpg2.name, False, et)
            safe_raw_xmp = exif_bridge.write_raw_xmp_rating(raw2, 3, exiftool_path=et)
            self.assertEqual(safe_raw_xmp.name, "SHOT_02.ARW.xmp")
            self.assertEqual(exif_bridge.get_file_rating_map([jpg_xmp], et)[jpg_xmp], 5)
            self.assertEqual(exif_bridge.get_file_rating_map([safe_raw_xmp], et)[safe_raw_xmp], 3)


if __name__ == "__main__":
    unittest.main()
