import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from PIL import Image

from app.core import config, exif_bridge, planner_clean


def _make_jpg(path: Path, exiftool_path: Path | None = None, rating: int = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), color=(30, 80, 120)).save(path, format="JPEG")
    if rating >= 1 and exiftool_path is not None:
        fails = exif_bridge.write_ratings_to_jpgs({rating: [path]}, exiftool_path)
        assert not fails, f"Failed writing rating: {fails}"


class TestPlannerClean(unittest.TestCase):
    def setUp(self) -> None:
        self.proj_root = config.resolve_project_root()
        et = exif_bridge.resolve_exiftool_path(self.proj_root)
        assert et is not None
        self.et = et

    def test_scan_cleanup_protects_rated_raw_only_and_unreadable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "Photos"
            d_del = photos / "2026-10-18_Trip"
            d_amb = photos / "2026-10-19"
            d_keep = photos / "2026-10-20"
            d_rawonly = photos / "2026-10-21"
            d_bad = photos / "2026-10-22"
            lr_dir = root / "Lightroom"
            for d in (d_del, d_amb, d_keep, d_rawonly, d_bad, lr_dir):
                d.mkdir(parents=True)

            # Unrated targets in 2026-10-18_Trip (+ .acr & owned .xmp)
            t1_arw = d_del / "S01.ARW"
            t1_jpg = d_del / "S01.JPG"
            t1_acr = d_del / "S01.acr"
            t1_xmp = d_del / "S01.xmp"
            _make_jpg(t1_arw)
            _make_jpg(t1_jpg)
            t1_acr.write_text("acr", encoding="utf-8")
            t1_xmp.write_text('<xmp SidecarForExtension="ARW" RawFileName="S01.ARW" Rating="0"/>', encoding="utf-8")

            # Ambiguous undeclared XMP next to companion JPG -> RAW deleted, XMP KEPT
            t2_arw = d_amb / "S02.ARW"
            t2_jpg = d_amb / "S02.JPG"
            t2_xmp = d_amb / "S02.xmp"
            _make_jpg(t2_arw)
            _make_jpg(t2_jpg)
            t2_xmp.write_text("<xmp Rating='0'/>", encoding="utf-8")

            # Protected by companion JPG rating
            k_arw = d_keep / "K01.ARW"
            k_jpg = d_keep / "K01.JPG"
            _make_jpg(k_arw)
            _make_jpg(k_jpg, self.et, rating=4)

            # Protected RAW-only (no companion JPG/HIF)
            r_arw = d_rawonly / "RAWONLY.ARW"
            _make_jpg(r_arw)

            # Protected unreadable 0-byte file
            bad_arw = d_bad / "CORRUPT.ARW"
            bad_jpg = d_bad / "CORRUPT.JPG"
            bad_arw.write_bytes(b"")
            _make_jpg(bad_jpg)

            plan = planner_clean.scan_cleanup_plan(
                root_path=photos,
                exiftool_path=self.et,
                before_date=date(2026, 11, 1),
                no_catalog=True,
            )

            target_paths = {it.raw_path for it in plan.items}
            self.assertEqual(target_paths, {t1_arw.resolve(), t2_arw.resolve()})
            self.assertEqual(plan.kept_rated, 1)
            self.assertEqual(plan.kept_raw_only, 1)
            self.assertEqual(plan.kept_unknown, 1)
            self.assertEqual(plan.checked_sidecar_count, 1)
            self.assertEqual(plan.checked_acr_count, 1)

            item1 = next(it for it in plan.items if it.raw_path == t1_arw.resolve())
            item2 = next(it for it in plan.items if it.raw_path == t2_arw.resolve())
            self.assertEqual(item1.delete_sidecars, (t1_xmp.resolve(),))
            self.assertEqual(item1.acr_path, t1_acr.resolve())
            self.assertEqual(item2.delete_sidecars, ())

    def test_mutable_checkbox_recalculation_and_partial_execution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "repo"
            photos = root / "Photos"
            d1 = photos / "2026-10-01"
            d2 = photos / "2026-10-02"
            d1.mkdir(parents=True)
            d2.mkdir(parents=True)
            proj.mkdir()

            a1, j1, x1 = d1 / "A1.ARW", d1 / "A1.JPG", d1 / "A1.xmp"
            a2, j2 = d2 / "A2.CR3", d2 / "A2.JPG"
            for p in (a1, j1, a2, j2):
                _make_jpg(p)
            x1.write_text('<xmp SidecarForExtension="ARW"/>', encoding="utf-8")

            plan = planner_clean.scan_cleanup_plan(
                root_path=photos,
                exiftool_path=self.et,
                before_date=date(2026, 11, 1),
                no_catalog=True,
            )
            self.assertEqual(plan.checked_target_count, 2)
            self.assertEqual(plan.checked_format_counts, {".arw": 1, ".cr3": 1})

            # Uncheck A1 item -> totals update live
            planner_clean.set_item_checked(plan, a1, False)
            self.assertEqual(plan.checked_target_count, 1)
            self.assertEqual(plan.checked_sidecar_count, 0)
            self.assertEqual(plan.checked_format_counts, {".cr3": 1})

            # Re-check via folder group toggle -> uncheck folder 2 instead
            planner_clean.set_group_checked(plan, str(d1), True)
            planner_clean.set_group_checked(plan, str(d2), False)
            self.assertEqual(plan.checked_target_count, 1)
            self.assertEqual(plan.checked_format_counts, {".arw": 1})

            trashed: list[Path] = []

            def fake_trash(p_str: str) -> None:
                p = Path(p_str)
                trashed.append(p)

            ok_cnt, fails, log_path = planner_clean.execute_cleanup_plan(
                plan, project_root=proj, trash_fn=fake_trash
            )
            self.assertEqual(fails, [])
            self.assertEqual(ok_cnt, 1)
            self.assertEqual(set(trashed), {a1.resolve(), x1.resolve()})
            self.assertIsNotNone(log_path)
            assert log_path is not None
            self.assertTrue(log_path.is_file())

    def test_lock_blocks_execution_unless_no_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "Photos"
            d1 = photos / "2026-10-01"
            lr_dir = root / "Lightroom"
            d1.mkdir(parents=True)
            lr_dir.mkdir(parents=True)

            _make_jpg(d1 / "A1.ARW")
            _make_jpg(d1 / "A1.JPG")
            cat = lr_dir / "Cat.lrcat"
            con = sqlite3.connect(cat)
            cur = con.cursor()
            cur.execute("CREATE TABLE AgLibraryRootFolder (id_local INTEGER PRIMARY KEY, absolutePath TEXT, name TEXT)")
            cur.execute("CREATE TABLE AgLibraryFolder (id_local INTEGER PRIMARY KEY, rootFolder INTEGER, pathFromRoot TEXT)")
            cur.execute("CREATE TABLE AgLibraryFile (id_local INTEGER PRIMARY KEY, folder INTEGER, baseName TEXT, extension TEXT)")
            cur.execute("CREATE TABLE Adobe_images (id_local INTEGER PRIMARY KEY, rootFile INTEGER, rating REAL, pick REAL)")
            con.commit()
            con.close()
            Path(str(cat) + ".lock").write_text("", encoding="utf-8")

            plan = planner_clean.scan_cleanup_plan(
                root_path=photos,
                exiftool_path=self.et,
                before_date=date(2026, 11, 1),
                explicit_catalog=cat,
                pixcake_db_root="NONE",
                pixpretty_db_root="NONE",
            )
            self.assertTrue(plan.has_active_lr_lock)
            with self.assertRaises(RuntimeError):
                planner_clean.execute_cleanup_plan(plan, project_root=root, trash_fn=lambda _: None)

            plan_nc = planner_clean.scan_cleanup_plan(
                root_path=photos,
                exiftool_path=self.et,
                before_date=date(2026, 11, 1),
                explicit_catalog=cat,
                no_catalog=True,
            )
            self.assertFalse(plan_nc.has_active_lr_lock)
            ok_cnt, fails, _ = planner_clean.execute_cleanup_plan(
                plan_nc, project_root=root, trash_fn=lambda _: None
            )
            self.assertEqual((ok_cnt, fails), (1, []))

    def test_use_file_date_and_no_xmp_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Misc"
            root.mkdir()
            old_raw = root / "OLD.ARW"
            old_jpg = root / "OLD.JPG"
            new_raw = root / "NEW.ARW"
            new_jpg = root / "NEW.JPG"
            for p in (old_raw, old_jpg, new_raw, new_jpg):
                _make_jpg(p)
            old_ts = datetime(2026, 1, 10).timestamp()
            new_ts = datetime(2026, 11, 10).timestamp()
            os.utime(old_raw, (old_ts, old_ts))
            os.utime(new_raw, (new_ts, new_ts))

            plan = planner_clean.scan_cleanup_plan(
                root_path=root,
                exiftool_path=self.et,
                before_date=date(2026, 6, 1),
                use_file_date=True,
                no_catalog=True,
            )
            self.assertEqual([it.raw_path for it in plan.items], [old_raw.resolve()])
            self.assertEqual(len(plan.groups), 1)
            self.assertTrue(plan.groups[0].has_no_xmp_zero_rated)
            self.assertEqual(plan.no_xmp_zero_group_count, 1)

    def test_orphan_raw_distinguished_from_pure_raw_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            mixed = root / "2026-02-01"
            pure = root / "2026-02-02"
            mixed.mkdir()
            pure.mkdir()
            # Mixed folder: A has companion JPG, B lost its JPG (orphan)
            _make_jpg(mixed / "A.ARW")
            _make_jpg(mixed / "A.JPG")
            _make_jpg(mixed / "B.ARW")
            # Pure RAW folder: C has no JPGs at all in folder
            _make_jpg(pure / "C.ARW")

            p_default = planner_clean.scan_cleanup_plan(
                root_path=root, exiftool_path=self.et, before_date=date(2026, 3, 1), no_catalog=True
            )
            self.assertEqual({it.raw_path.name for it in p_default.items}, {"A.ARW"})
            self.assertEqual(p_default.kept_orphan_raw, 1)
            self.assertEqual(p_default.kept_raw_only, 2)

            p_orphan = planner_clean.scan_cleanup_plan(
                root_path=root,
                exiftool_path=self.et,
                before_date=date(2026, 3, 1),
                include_orphan_raw=True,
                no_catalog=True,
            )
            self.assertEqual({it.raw_path.name for it in p_orphan.items}, {"A.ARW", "B.ARW"})
            self.assertEqual(p_orphan.checked_orphan_count, 1)
            self.assertEqual(p_orphan.kept_raw_only, 1)

            p_all = planner_clean.scan_cleanup_plan(
                root_path=root,
                exiftool_path=self.et,
                before_date=date(2026, 3, 1),
                delete_raw_only=True,
                no_catalog=True,
            )
            self.assertEqual({it.raw_path.name for it in p_all.items}, {"A.ARW", "B.ARW", "C.ARW"})

    def test_staging_quarantine_and_sibling_dir_pairing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            proj = root / "repo"
            photos = root / "Photos"
            day = photos / "2026-03-01"
            raw_dir = day / "RAW"
            jpg_dir = day / "JPG"
            raw_dir.mkdir(parents=True)
            jpg_dir.mkdir(parents=True)
            proj.mkdir()

            _make_jpg(raw_dir / "S01.ARW")
            _make_jpg(jpg_dir / "S01.JPG")
            _make_jpg(raw_dir / "S02.ARW")
            _make_jpg(jpg_dir / "S02.JPG", self.et, rating=3)

            # Without sibling pairing, both are protected as RAW-only
            p_no_sib = planner_clean.scan_cleanup_plan(
                root_path=photos, exiftool_path=self.et, before_date=date(2026, 4, 1), no_catalog=True
            )
            self.assertEqual(len(p_no_sib.items), 0)

            # With sibling pairing, S01 is targeted while rated S02 is protected
            p_sib = planner_clean.scan_cleanup_plan(
                root_path=photos,
                exiftool_path=self.et,
                before_date=date(2026, 4, 1),
                pair_sibling_dirs=True,
                cleanup_mode="staging",
                no_catalog=True,
            )
            self.assertEqual([it.raw_path.name for it in p_sib.items], ["S01.ARW"])
            self.assertEqual(p_sib.kept_rated, 1)

            ok_cnt, fails, _ = planner_clean.execute_cleanup_plan(p_sib, project_root=proj)
            self.assertEqual((ok_cnt, fails), (1, []))
            self.assertFalse((raw_dir / "S01.ARW").exists())
            staging_root = photos / planner_clean.STAGING_DIR_NAME
            self.assertTrue(staging_root.is_dir())
            self.assertEqual(len(list(staging_root.rglob("S01.ARW"))), 1)
            self.assertEqual(len(list(staging_root.rglob("staging_manifest.json"))), 1)

            # Subsequent scan skips _ToDelete_Staging
            p_rescan = planner_clean.scan_cleanup_plan(
                root_path=photos,
                exiftool_path=self.et,
                before_date=date(2026, 4, 1),
                use_file_date=True,
                delete_raw_only=True,
                pair_sibling_dirs=True,
                no_catalog=True,
            )
            self.assertEqual(p_rescan.items, [])

    def test_protect_edited_xmp_and_apply_star_rating(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            day = root / "2026-03-10"
            day.mkdir()
            r_edit = day / "EDITED.ARW"
            r_plain = day / "PLAIN.ARW"
            for stem in ("EDITED", "PLAIN"):
                _make_jpg(day / f"{stem}.ARW")
                _make_jpg(day / f"{stem}.JPG")
            (day / "EDITED.xmp").write_text(
                '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
                'xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" crs:RawFileName="EDITED.ARW" '
                'crs:HasSettings="True" xmp:Rating="0"/></rdf:RDF></x:xmpmeta>\n',
                encoding="utf-8",
            )

            p_off = planner_clean.scan_cleanup_plan(
                root_path=root, exiftool_path=self.et, before_date=date(2026, 4, 1),
                protect_edited_xmp=False, no_catalog=True,
            )
            self.assertEqual({it.raw_path.name for it in p_off.items}, {"EDITED.ARW", "PLAIN.ARW"})

            p_on = planner_clean.scan_cleanup_plan(
                root_path=root, exiftool_path=self.et, before_date=date(2026, 4, 1),
                protect_edited_xmp=True, no_catalog=True,
            )
            self.assertEqual([it.raw_path for it in p_on.items], [r_plain.resolve()])
            self.assertEqual(p_on.kept_rated, 1)

            planner_clean.apply_item_star_rating(p_on, r_plain, 4)
            self.assertEqual(p_on.items[0].star_rating, 4)
            self.assertFalse(p_on.items[0].checked)
            self.assertEqual(p_on.checked_target_count, 0)


if __name__ == "__main__":
    unittest.main()
