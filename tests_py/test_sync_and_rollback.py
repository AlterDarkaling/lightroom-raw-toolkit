import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from app.core import config, exif_bridge, planner_rollback, planner_sync


def _make_jpg(path: Path, exiftool_path: Path | None = None, rating: int = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), color=(60, 120, 180)).save(path, format="JPEG")
    if rating >= 1 and exiftool_path is not None:
        fails = exif_bridge.write_ratings_to_jpgs({rating: [path]}, exiftool_path)
        assert not fails


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_test_xmp(path: Path, rating: int, for_ext: str = "ARW", raw_name: str = "") -> None:
    path.write_text(
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
        'xmlns:aux="http://ns.adobe.com/exif/1.0/aux/" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" '
        f'aux:SidecarForExtension="{for_ext}" crs:RawFileName="{raw_name}" xmp:Rating="{rating}"/>'
        '</rdf:RDF></x:xmpmeta>\n',
        encoding="utf-8",
    )


class TestSyncAndRollback(unittest.TestCase):
    def setUp(self) -> None:
        self.proj_root = config.resolve_project_root()
        et = exif_bridge.resolve_exiftool_path(self.proj_root)
        assert et is not None
        self.et = et

    def test_sync_no_catalog_idempotent_backup_and_rollback_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "repo"
            photos = root / "Photos"
            d1 = photos / "2026-01-01"
            d2 = photos / "2026-01-02"
            d1.mkdir(parents=True)
            d2.mkdir(parents=True)
            proj.mkdir()

            # 2026-01-01 has IMG_0001 (unrated JPG + 3* companion XMP) & IMG_0002 (already 3*)
            jpg1 = d1 / "IMG_0001.JPG"
            jpg_same = d1 / "IMG_0002.JPG"
            jpg_other = d2 / "IMG_0001.JPG"  # same basename, different folder -> no rating!

            _make_jpg(jpg1)
            _make_jpg(d1 / "IMG_0001.ARW")
            _write_test_xmp(d1 / "IMG_0001.xmp", 3, "ARW", "IMG_0001.ARW")
            _make_jpg(jpg_same, self.et, rating=3)
            _write_test_xmp(d1 / "IMG_0002.xmp", 3, "ARW", "IMG_0002.ARW")
            _make_jpg(jpg_other)

            ts1 = 1767258000.0
            os.utime(jpg1, (ts1, ts1))
            pre_hash1 = _sha256(jpg1)
            pre_hash_same = _sha256(jpg_same)

            plan = planner_sync.scan_sync_plan(
                jpg_root=photos,
                exiftool_path=self.et,
                no_catalog=True,
                rating_source="files",
            )
            self.assertEqual([it.jpg_path for it in plan.items], [jpg1.resolve()])
            self.assertEqual(plan.skipped_same_count, 1)
            self.assertEqual(plan.no_rating_count, 1)

            written, failed, bdir, log_path = planner_sync.execute_sync_plan(plan, project_root=proj, exiftool_path=self.et)
            self.assertEqual((written, failed), (1, 0))
            self.assertIsNotNone(bdir)
            self.assertIsNotNone(log_path)
            assert bdir is not None and log_path is not None
            self.assertTrue((bdir / "manifest.json").is_file())
            self.assertTrue((bdir / "2026-01-01" / "IMG_0001.JPG").is_file())
            self.assertFalse((bdir / "2026-01-01" / "IMG_0002.JPG").exists())
            self.assertEqual(_sha256(jpg_same), pre_hash_same)
            self.assertLessEqual(abs(jpg1.stat().st_mtime - ts1), 2.0)

            rmap = exif_bridge.get_file_rating_map([jpg1, jpg_other], self.et)
            self.assertEqual(rmap[jpg1], 3)
            self.assertEqual(rmap[jpg_other], 0)

            # Discover and rollback to original bytes + mtime
            bks = planner_rollback.discover_backups(proj)
            self.assertEqual(len(bks), 1)
            rb_plan = planner_rollback.plan_rollback(bdir)
            restored, rb_fails = planner_rollback.execute_rollback(rb_plan)
            self.assertEqual((restored, rb_fails), (1, []))
            self.assertEqual(_sha256(jpg1), pre_hash1)
            self.assertLessEqual(abs(jpg1.stat().st_mtime - ts1), 2.0)

            # Test moved target_root_override rollback
            moved_photos = root / "MovedPhotos"
            shutil.copytree(photos, moved_photos)
            (moved_photos / "2026-01-01" / "IMG_0001.JPG").write_bytes(b"modified")
            rb_moved = planner_rollback.plan_rollback(bdir, target_root_override=moved_photos)
            restored2, rb_fails2 = planner_rollback.execute_rollback(rb_moved, remove_backup_after=True, trash_backup_fn=lambda p: shutil.rmtree(p))
            self.assertEqual((restored2, rb_fails2), (1, []))
            self.assertEqual(_sha256(moved_photos / "2026-01-01" / "IMG_0001.JPG"), pre_hash1)
            self.assertFalse(bdir.exists())

    def test_sidecar_only_refuses_raw_xmp_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "repo"
            photos = root / "Photos"
            d1 = photos / "2026-01-03"
            d1.mkdir(parents=True)
            proj.mkdir()

            ok_jpg = d1 / "SC_OK.JPG"
            con_jpg = d1 / "SC_CON.JPG"
            con_xmp = d1 / "SC_CON.xmp"
            _make_jpg(ok_jpg)
            _make_jpg(con_jpg)
            _make_jpg(d1 / "SC_OK.ARW")
            _write_test_xmp(d1 / "SC_OK.ARW.xmp", 4, "ARW", "SC_OK.ARW")
            _make_jpg(d1 / "SC_CON.ARW")
            _write_test_xmp(con_xmp, 2, "ARW", "SC_CON.ARW")
            ok_hash = _sha256(ok_jpg)

            plan = planner_sync.scan_sync_plan(
                jpg_root=photos,
                exiftool_path=self.et,
                sidecar_only=True,
                no_catalog=True,
                rating_source="files",
            )
            self.assertEqual(plan.safety_conflict_count, 1)
            self.assertEqual([it.jpg_path for it in plan.items], [ok_jpg.resolve()])

            written, failed, bdir, _ = planner_sync.execute_sync_plan(plan, project_root=proj, exiftool_path=self.et)
            self.assertEqual((written, failed, bdir), (1, 0, None))
            self.assertEqual(_sha256(ok_jpg), ok_hash)
            ok_xmp = d1 / "SC_OK.xmp"
            self.assertTrue(ok_xmp.is_file())
            self.assertIn('xmp:Rating="4"', ok_xmp.read_text(encoding="utf-8"))
            self.assertIn('SidecarForExtension="JPG"', ok_xmp.read_text(encoding="utf-8"))
            self.assertIn('Rating="2"', con_xmp.read_text(encoding="utf-8"))

    def test_sync_uncheck_subset_writes_and_backs_up_only_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "repo"
            photos = root / "Photos"
            d1 = photos / "2026-01-04"
            d1.mkdir(parents=True)
            proj.mkdir()

            j1 = d1 / "A.JPG"
            j2 = d1 / "B.JPG"
            _make_jpg(j1)
            _make_jpg(j2)
            _make_jpg(d1 / "A.ARW")
            _make_jpg(d1 / "B.ARW")
            _write_test_xmp(d1 / "A.ARW.xmp", 2, "ARW", "A.ARW")
            _write_test_xmp(d1 / "B.ARW.xmp", 5, "ARW", "B.ARW")

            plan = planner_sync.scan_sync_plan(
                jpg_root=photos, exiftool_path=self.et, no_catalog=True, rating_source="files"
            )
            self.assertEqual(plan.checked_write_count, 2)
            planner_sync.set_sync_item_checked(plan, j1, False)
            self.assertEqual(plan.checked_write_count, 1)

            written, failed, bdir, _ = planner_sync.execute_sync_plan(plan, project_root=proj, exiftool_path=self.et)
            self.assertEqual((written, failed), (1, 0))
            assert bdir is not None
            self.assertFalse((bdir / "2026-01-04" / "A.JPG").exists())
            self.assertTrue((bdir / "2026-01-04" / "B.JPG").is_file())
            rmap = exif_bridge.get_file_rating_map([j1, j2], self.et)
            self.assertEqual(rmap[j1], 0)
            self.assertEqual(rmap[j2], 5)

    def test_sync_heif_sidecar_and_sibling_dir_pairing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            proj = root / "repo"
            photos = root / "Photos"
            day = photos / "2026-04-01"
            raw_dir = day / "RAW"
            jpg_dir = day / "JPG"
            raw_dir.mkdir(parents=True)
            jpg_dir.mkdir(parents=True)
            proj.mkdir()

            _make_jpg(raw_dir / "P01.ARW")
            _write_test_xmp(raw_dir / "P01.ARW.xmp", 4, "ARW", "P01.ARW")
            hif_p = jpg_dir / "P01.HIF"
            _make_jpg(hif_p)

            plan = planner_sync.scan_sync_plan(
                jpg_root=photos,
                exiftool_path=self.et,
                sidecar_only=True,
                no_catalog=True,
                rating_source="files",
                pair_sibling_dirs=True,
            )
            self.assertEqual([it.jpg_path for it in plan.items], [hif_p])
            self.assertEqual(plan.items[0].target_rating, 4)

            written, failed, _bdir, _ = planner_sync.execute_sync_plan(plan, project_root=proj, exiftool_path=self.et)
            self.assertEqual((written, failed), (1, 0))
            xmp_txt = (jpg_dir / "P01.xmp").read_text(encoding="utf-8")
            self.assertIn('dc:format="image/heif"', xmp_txt)
            self.assertIn('SidecarForExtension="HIF"', xmp_txt)
            self.assertIn('xmp:Rating="4"', xmp_txt)

    def test_staging_batch_restore_collision_and_purge(self) -> None:
        from datetime import date
        from app.core import planner_clean

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            proj = root / "repo"
            photos = root / "Photos"
            day = photos / "2026-02-10"
            day.mkdir(parents=True)
            proj.mkdir()

            r1, r2 = day / "K1.ARW", day / "K2.ARW"
            j1, j2 = day / "K1.JPG", day / "K2.JPG"
            for p in (r1, r2, j1, j2):
                _make_jpg(p)
            r1_hash = _sha256(r1)

            cplan = planner_clean.scan_cleanup_plan(
                root_path=photos, exiftool_path=self.et, before_date=date(2026, 3, 1),
                cleanup_mode="staging", no_catalog=True,
            )
            ok_cnt, fails, _ = planner_clean.execute_cleanup_plan(cplan, project_root=proj)
            self.assertEqual((ok_cnt, fails), (2, []))
            self.assertFalse(r1.exists())
            self.assertFalse(r2.exists())

            batches = planner_rollback.discover_all_batches(proj, photos)
            self.assertEqual(len(batches), 1)
            self.assertEqual(batches[0]["kind"], "staging")
            bdir = Path(batches[0]["backup_dir"])

            # Restore only K1 via item checkbox; leave K2 in staging
            rb_plan = planner_rollback.plan_rollback(bdir)
            self.assertEqual(rb_plan.kind, "staging")
            for ent in rb_plan.entries:
                if ent.target_path.name == "K2.ARW":
                    ent.checked = False
            restored, rb_fails = planner_rollback.execute_rollback(rb_plan)
            self.assertEqual((restored, rb_fails), (1, []))
            self.assertTrue(r1.is_file())
            self.assertEqual(_sha256(r1), r1_hash)
            self.assertFalse(r2.exists())

            # Re-plan remaining staging batch -> verify collision skip then purge batch safely
            r2.write_bytes(b"newer-do-not-clobber")
            rb_rem = planner_rollback.plan_rollback(bdir)
            self.assertEqual(len(rb_rem.entries), 1)
            restored2, rb_fails2 = planner_rollback.execute_rollback(rb_rem)
            self.assertEqual(restored2, 0)
            self.assertEqual(len(rb_fails2), 1)
            self.assertEqual(r2.read_bytes(), b"newer-do-not-clobber")

            rb_purge = planner_rollback.plan_rollback(bdir, action_mode="purge")
            trashed: list[str] = []
            purged_cnt, p_fails = planner_rollback.execute_rollback(
                rb_purge,
                trash_backup_fn=lambda p: (trashed.append(p), shutil.rmtree(p)) and None,
            )
            self.assertEqual((purged_cnt, p_fails), (1, []))
            self.assertFalse(bdir.exists())


if __name__ == "__main__":
    unittest.main()
