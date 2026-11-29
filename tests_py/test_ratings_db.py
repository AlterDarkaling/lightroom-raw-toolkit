import ctypes
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.core import ratings_db


def _norm_key(folder: Path, stem: str) -> tuple[str, str]:
    return (str(folder.resolve()).rstrip("\\/").lower(), stem.lower())


class TestRatingsDb(unittest.TestCase):
    def test_lightroom_catalog_and_lock_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "Photos"
            d1 = photos / "2026-01-01"
            lr_dir = root / "Lightroom"
            d1.mkdir(parents=True)
            lr_dir.mkdir(parents=True)

            cat = lr_dir / "TestLR.lrcat"
            con = sqlite3.connect(cat)
            cur = con.cursor()
            cur.execute("CREATE TABLE AgLibraryRootFolder (id_local INTEGER PRIMARY KEY, absolutePath TEXT, name TEXT)")
            cur.execute("CREATE TABLE AgLibraryFolder (id_local INTEGER PRIMARY KEY, rootFolder INTEGER, pathFromRoot TEXT)")
            cur.execute("CREATE TABLE AgLibraryFile (id_local INTEGER PRIMARY KEY, folder INTEGER, baseName TEXT, extension TEXT)")
            cur.execute("CREATE TABLE Adobe_images (id_local INTEGER PRIMARY KEY, rootFile INTEGER, rating REAL, pick REAL)")
            cur.execute("INSERT INTO AgLibraryRootFolder VALUES (1, ?, 'Photos')", (photos.as_posix() + "/",))
            cur.execute("INSERT INTO AgLibraryFolder VALUES (1, 1, '2026-01-01/')")
            cur.execute("INSERT INTO AgLibraryFile VALUES (1, 1, 'IMG_STAR', 'ARW')")
            cur.execute("INSERT INTO AgLibraryFile VALUES (2, 1, 'IMG_PICK', 'ARW')")
            cur.execute("INSERT INTO Adobe_images VALUES (1, 1, 3.0, 0.0)")
            cur.execute("INSERT INTO Adobe_images VALUES (2, 2, 0.0, 1.0)")
            con.commit()
            con.close()

            lock_file = Path(str(cat) + ".lock")
            lock_file.write_text("", encoding="utf-8")

            res = ratings_db.read_all_software_ratings(
                photos, explicit_catalog=cat, pixcake_db_root="NONE", pixpretty_db_root="NONE"
            )
            self.assertEqual(res.lock_warnings, [str(cat)])
            self.assertEqual(res.ratings.get(_norm_key(d1, "IMG_STAR")), 3)
            self.assertEqual(res.ratings.get(_norm_key(d1, "IMG_PICK")), 1)

    def test_corrupt_explicit_catalog_raises_catalog_read_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "Photos"
            photos.mkdir()
            bad_cat = root / "Broken.lrcat"
            bad_cat.write_bytes(b"not a sqlite db")
            with self.assertRaises(ratings_db.CatalogReadError):
                ratings_db.read_all_software_ratings(
                    photos, explicit_catalog=bad_cat, pixcake_db_root="NONE", pixpretty_db_root="NONE"
                )

    def test_capture_one_catalog_reader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "Photos"
            d1 = photos / "2026-03-02"
            c1_dir = root / "Capture One Catalog"
            d1.mkdir(parents=True)
            c1_dir.mkdir(parents=True)
            cat = c1_dir / "Test.cocatalogdb"
            con = sqlite3.connect(cat)
            cur = con.cursor()
            cur.execute("CREATE TABLE ZPATHLOCATION (Z_PK INTEGER PRIMARY KEY, ZWINROOT TEXT, ZMACROOT TEXT, ZRELATIVEPATH TEXT)")
            cur.execute("CREATE TABLE ZIMAGE (Z_PK INTEGER PRIMARY KEY, ZIMAGELOCATION INTEGER, ZIMAGEFILENAME TEXT, ZISTRASHED INTEGER)")
            cur.execute("CREATE TABLE ZVARIANT (Z_PK INTEGER PRIMARY KEY, ZIMAGE INTEGER)")
            cur.execute("CREATE TABLE ZVARIANTLAYER (Z_PK INTEGER PRIMARY KEY, ZVARIANT INTEGER)")
            cur.execute("CREATE TABLE ZVARIANTMETADATA (Z_PK INTEGER PRIMARY KEY, ZLAYER INTEGER, ZBASIC_RATING INTEGER)")
            cur.execute("INSERT INTO ZPATHLOCATION VALUES (1, ?, ?, '2026-03-02')", (str(photos), str(photos)))
            cur.execute("INSERT INTO ZIMAGE VALUES (1, 1, 'C1_OK.ARW', 0)")
            cur.execute("INSERT INTO ZIMAGE VALUES (2, 1, 'C1_TRASH.ARW', 1)")
            cur.execute("INSERT INTO ZVARIANT VALUES (1, 1)")
            cur.execute("INSERT INTO ZVARIANT VALUES (2, 2)")
            cur.execute("INSERT INTO ZVARIANTLAYER VALUES (1, 1)")
            cur.execute("INSERT INTO ZVARIANTLAYER VALUES (2, 2)")
            cur.execute("INSERT INTO ZVARIANTMETADATA VALUES (1, 1, 5)")
            cur.execute("INSERT INTO ZVARIANTMETADATA VALUES (2, 2, 4)")
            con.commit()
            con.close()

            res = ratings_db.read_all_software_ratings(
                photos, explicit_catalog=cat, pixcake_db_root="NONE", pixpretty_db_root="NONE"
            )
            self.assertEqual(res.ratings.get(_norm_key(d1, "C1_OK")), 5)
            self.assertNotIn(_norm_key(d1, "C1_TRASH"), res.ratings)

    def test_pixcake_reader_filters_recycle_bin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "Photos"
            d1 = photos / "2026-03-03"
            px_root = root / "px_db"
            proj_dir = px_root / "user_1" / "project_1"
            d1.mkdir(parents=True)
            proj_dir.mkdir(parents=True)

            ok_img = d1 / "PX_STAR.ARW"
            pick_img = d1 / "PX_PICK.ARW"
            del_img = d1 / "PX_DEL.ARW"
            for p in (ok_img, pick_img, del_img):
                p.write_bytes(b"a")

            dbp = proj_dir / "project.db"
            con = sqlite3.connect(dbp)
            cur = con.cursor()
            cur.execute(
                "CREATE TABLE thumbnail (id INTEGER PRIMARY KEY, originalImagePath TEXT, starLevel INTEGER, selectFlag INTEGER, isFavourite INTEGER, inRecycleBin INTEGER)"
            )
            cur.execute("INSERT INTO thumbnail VALUES (1, ?, 4, 0, 0, 0)", (str(ok_img),))
            cur.execute("INSERT INTO thumbnail VALUES (2, ?, 0, 1, 0, 0)", (str(pick_img),))
            cur.execute("INSERT INTO thumbnail VALUES (3, ?, 5, 1, 1, 1)", (str(del_img),))
            con.commit()
            con.close()

            res = ratings_db.read_all_software_ratings(
                photos, pixcake_db_root=str(px_root), pixpretty_db_root="NONE"
            )
            self.assertEqual(res.ratings.get(_norm_key(d1, "PX_STAR")), 4)
            self.assertEqual(res.ratings.get(_norm_key(d1, "PX_PICK")), 1)
            self.assertNotIn(_norm_key(d1, "PX_DEL"), res.ratings)

    def test_pixpretty_reader_volume_guid_and_deleted_project_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "Photos"
            d1 = photos / "2026-03-04"
            pp_root = root / "pp_cfg"
            proj_dir = pp_root / "user_1" / "project"
            d1.mkdir(parents=True)
            proj_dir.mkdir(parents=True)

            p_jpg = (d1 / "PP_RAW.JPG").resolve()
            p_flg = (d1 / "PP_FLAG.ARW").resolve()
            p_del = (d1 / "PP_DEL.ARW").resolve()
            p_dp = (d1 / "PP_DP.ARW").resolve()

            vol_id = str(p_jpg.anchor)
            if os.name == "nt":
                k32 = ctypes.windll.kernel32
                vbuf = ctypes.create_unicode_buffer(128)
                if k32.GetVolumeNameForVolumeMountPointW(str(p_jpg.anchor), vbuf, 128) and vbuf.value:
                    vol_id = vbuf.value

            def rel(p: Path) -> str:
                return str(p.relative_to(p.anchor)).replace("\\", "/")

            dbp = proj_dir / "projects_v4.db"
            con = sqlite3.connect(dbp)
            cur = con.cursor()
            cur.execute("CREATE TABLE projects (project_id TEXT PRIMARY KEY, name TEXT, del_states INTEGER)")
            cur.execute(
                "CREATE TABLE images (img_no TEXT PRIMARY KEY, project_id TEXT, name TEXT, relative_path TEXT, root_path_id TEXT, level INTEGER, flag_mark INTEGER, is_del INTEGER)"
            )
            cur.execute("INSERT INTO projects VALUES ('p1', 'active', 0)")
            cur.execute("INSERT INTO projects VALUES ('p2', 'deleted', 2)")
            cur.execute("INSERT INTO images VALUES ('1', 'p1', 'PP_RAW.JPG', ?, ?, 2, 0, 0)", (rel(p_jpg), vol_id))
            cur.execute("INSERT INTO images VALUES ('2', 'p1', 'PP_FLAG.ARW', ?, ?, 0, 1, 0)", (rel(p_flg), vol_id))
            cur.execute("INSERT INTO images VALUES ('3', 'p1', 'PP_DEL.ARW', ?, ?, 5, 0, 1)", (rel(p_del), vol_id))
            cur.execute("INSERT INTO images VALUES ('4', 'p2', 'PP_DP.ARW', ?, ?, 5, 0, 0)", (rel(p_dp), vol_id))
            con.commit()
            con.close()

            res = ratings_db.read_all_software_ratings(
                photos, pixcake_db_root="NONE", pixpretty_db_root=str(pp_root)
            )
            self.assertEqual(res.ratings.get(_norm_key(d1, "PP_RAW")), 2)
            self.assertEqual(res.ratings.get(_norm_key(d1, "PP_FLAG")), 1)
            self.assertNotIn(_norm_key(d1, "PP_DEL"), res.ratings)
            self.assertNotIn(_norm_key(d1, "PP_DP"), res.ratings)

    def test_luminar_neo_reader_volume_serial_and_trash_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "Photos"
            d1 = photos / "2026-03-05"
            lum_dir = root / "Luminar Neo Catalog"
            d1.mkdir(parents=True)
            lum_dir.mkdir(parents=True)

            d1_abs = d1.resolve()
            info_str = str(d1_abs.anchor)
            if os.name == "nt":
                k32 = ctypes.windll.kernel32
                ser = ctypes.c_ulong(0)
                if k32.GetVolumeInformationW(str(d1_abs.anchor), None, 0, ctypes.byref(ser), None, None, None, 0):
                    info_str = json.dumps({"VolumeSerialNumber": f"{ser.value:08X}"})
            rel_dir = str(d1_abs.relative_to(d1_abs.anchor)).replace("\\", "/")

            cat = lum_dir / "TestLum.luminarneo"
            con = sqlite3.connect(cat)
            cur = con.cursor()
            cur.execute("CREATE TABLE volumes (_id_int_64 INTEGER PRIMARY KEY, marked_to_delete_bool INTEGER, guid_wide_ch TEXT, info_wide_ch TEXT)")
            cur.execute("CREATE TABLE paths (_id_int_64 INTEGER PRIMARY KEY, marked_to_delete_bool INTEGER, volume_id_int_64 INTEGER, path_wide_ch TEXT)")
            cur.execute("CREATE TABLE paths_images (_key_id_int_64 INTEGER, _val_id_int_64 INTEGER)")
            cur.execute("CREATE TABLE images (_id_int_64 INTEGER PRIMARY KEY, marked_to_delete_bool INTEGER, path_wide_ch TEXT)")
            cur.execute(
                "CREATE TABLE image_user_attributes (_id_int_64 INTEGER PRIMARY KEY, marked_to_delete_bool INTEGER, _out_id_int_64 INTEGER, trash_bool INTEGER, marker INTEGER, color INTEGER, rating INTEGER)"
            )
            cur.execute("INSERT INTO volumes VALUES (1, 0, 'g1', ?)", (info_str,))
            cur.execute("INSERT INTO paths VALUES (1, 0, 1, ?)", (rel_dir,))
            cur.execute("INSERT INTO images VALUES (1, 0, 'LUM_OK.ARW')")
            cur.execute("INSERT INTO images VALUES (2, 0, 'LUM_FAV.ARW')")
            cur.execute("INSERT INTO images VALUES (3, 0, 'LUM_TRASH.ARW')")
            cur.execute("INSERT INTO paths_images VALUES (1, 1)")
            cur.execute("INSERT INTO paths_images VALUES (1, 2)")
            cur.execute("INSERT INTO paths_images VALUES (1, 3)")
            cur.execute("INSERT INTO image_user_attributes VALUES (1, 0, 1, 0, 0, 0, 4)")
            cur.execute("INSERT INTO image_user_attributes VALUES (2, 0, 2, 0, 1, 0, 0)")
            cur.execute("INSERT INTO image_user_attributes VALUES (3, 0, 3, 1, 0, 0, 5)")
            con.commit()
            con.close()

            res = ratings_db.read_all_software_ratings(
                photos, explicit_catalog=cat, pixcake_db_root="NONE", pixpretty_db_root="NONE"
            )
            self.assertEqual(res.ratings.get(_norm_key(d1, "LUM_OK")), 4)
            self.assertEqual(res.ratings.get(_norm_key(d1, "LUM_FAV")), 1)
            self.assertNotIn(_norm_key(d1, "LUM_TRASH"), res.ratings)

    def test_corrupt_pixcake_or_pixpretty_db_raises_catalog_read_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "Photos"
            photos.mkdir()

            px_sub = root / "pixcake" / "proj1"
            px_sub.mkdir(parents=True)
            (px_sub / "project.db").write_bytes(b"corrupt sqlite")
            with self.assertRaises(ratings_db.CatalogReadError):
                ratings_db.read_all_software_ratings(
                    photos, pixcake_db_root=str(root / "pixcake"), pixpretty_db_root="NONE"
                )

            pp_sub = root / "pixpretty" / "u1" / "Db"
            pp_sub.mkdir(parents=True)
            (pp_sub / "projects.db").write_bytes(b"corrupt sqlite")
            with self.assertRaises(ratings_db.CatalogReadError):
                ratings_db.read_all_software_ratings(
                    photos, pixcake_db_root="NONE", pixpretty_db_root=str(root / "pixpretty")
                )

    def test_discovery_skips_cache_and_previews_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "2026"
            photos.mkdir()
            (photos / "Cache" / "sub").mkdir(parents=True)
            (photos / "Cache" / "sub" / "ignored.luminarneo").write_bytes(b"")
            (photos / "Lightroom Catalog Previews.lrdata" / "sub").mkdir(parents=True)
            (photos / "Lightroom Catalog Previews.lrdata" / "sub" / "ignored.cocatalogdb").write_bytes(b"")

            c1_cat = root / "Capture One Catalog" / "Real.cocatalogdb"
            c1_cat.parent.mkdir(parents=True)
            c1_cat.write_bytes(b"")
            lum_cat = root / "Luminar Neo Catalog" / "Real.luminarneo"
            lum_cat.parent.mkdir(parents=True)
            lum_cat.write_bytes(b"")

            c1_found = ratings_db.resolve_capture_one_paths(photos)
            lum_found = ratings_db.resolve_luminar_paths(photos)
            self.assertIn(c1_cat, c1_found)
            self.assertIn(lum_cat, lum_found)
            self.assertFalse(any("Previews.lrdata" in str(p) or "Cache" in str(p) for p in c1_found))
            self.assertFalse(any("Previews.lrdata" in str(p) or "Cache" in str(p) for p in lum_found))


if __name__ == "__main__":
    unittest.main()
