from __future__ import annotations

import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.core import exif_bridge, planner_clean, planner_rollback, ratings_db, raw_preview
from app.core.models import CleanupGroup, CleanupItem, CleanupPlan
from app.ui.main_window import MainWindow


class TestAuditRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls._app = QApplication.instance() or QApplication([])

    def test_fmt_exposure_no_double_s_suffix(self) -> None:
        self.assertEqual(raw_preview._fmt_exposure(2.0), "2s")
        self.assertEqual(raw_preview._fmt_exposure((3, 2)), "1.5s")
        self.assertEqual(raw_preview._fmt_exposure((1, 250)), "1/250s")

    def test_star_rated_raw_cannot_be_rechecked_and_kept_rated_updates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "2026-01-01"
            folder.mkdir()
            p1 = folder / "DSC0001.ARW"
            p2 = folder / "DSC0002.ARW"
            p1.write_bytes(b"a" * 100)
            p2.write_bytes(b"b" * 100)
            it1 = CleanupItem(p1, str(folder), folder, "dsc0001", 100, ".arw", (), (), False, None, True)
            it2 = CleanupItem(p2, str(folder), folder, "dsc0002", 100, ".arw", (), (), False, None, True)
            grp = CleanupGroup(str(folder), "2026-01-01", folder, 2, 0, 1, 0, 0, [it1, it2], 2, 200)
            plan = CleanupPlan(
                root_path=root, rule_desc="< cutoff", use_file_date=False, delete_raw_only=False,
                db_labels=[], lock_warnings=[], has_active_lr_lock=False, no_catalog=True,
                groups=[grp], items=[it1, it2], kept_rated=1, kept_unknown=0, kept_raw_only=0, kept_by_db_hit=0,
            )
            planner_clean.apply_item_star_rating(plan, p1, 5)
            self.assertFalse(it1.checked)
            self.assertEqual(plan.kept_rated, 2)
            self.assertEqual(grp.kept_rated, 2)
            # Re-checking group or item must NOT re-check ★5 RAW
            planner_clean.set_group_checked(plan, str(folder), True)
            self.assertFalse(it1.checked)
            self.assertTrue(it2.checked)
            planner_clean.set_item_checked(plan, p1, True)
            self.assertFalse(it1.checked)
            # Clearing rating back to 0 updates kept_rated cleanly without drift
            planner_clean.apply_item_star_rating(plan, p1, 0)
            self.assertEqual(plan.kept_rated, 1)
            self.assertEqual(grp.kept_rated, 1)

    def test_rollback_rejects_staging_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photos = root / "photos"
            photos.mkdir()
            batch = photos / planner_clean.STAGING_DIR_NAME / "20261225_120000"
            batch.mkdir(parents=True)
            outside = root / "outside.txt"
            outside.write_text("secret", encoding="utf-8")
            mf = batch / "staging_manifest.json"
            mf.write_text(
                json.dumps(
                    {
                        "RootPath": str(photos),
                        "Files": [
                            {"src": str(photos / ".." / "evil.txt"), "dst": str(outside)},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            plan = planner_rollback.plan_rollback(batch)
            self.assertEqual(len(plan.entries), 0)

    def test_exiftool_installer_url_and_zip_slip_guards(self) -> None:
        with self.assertRaises(RuntimeError):
            exif_bridge._validate_et_download_url("http://exiftool.org/exiftool-13.59_64.zip")
        with self.assertRaises(RuntimeError):
            exif_bridge._validate_et_download_url("https://evil.example.com/exiftool-13.59_64.zip")
        self.assertTrue(
            exif_bridge._validate_et_download_url("https://sourceforge.net/projects/exiftool/files/exiftool-13.59_64.zip/download")
        )
        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "slip.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("../escape.txt", "bad")
            with self.assertRaises(RuntimeError):
                exif_bridge._safe_extract_zip(zpath, Path(tmp) / "out")

    def test_write_raw_xmp_rating_fallback_preserves_mtime_and_xmlns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "IMG.ARW"
            raw.write_bytes(b"raw")
            xmp = root / "IMG.xmp"
            xmp.write_text(
                '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about=""/></rdf:RDF></x:xmpmeta>',
                encoding="utf-8",
            )
            os.utime(xmp, (1700000000.0, 1700000000.0))
            exif_bridge.write_raw_xmp_rating(raw, 4, exiftool_path=None)
            txt = xmp.read_text(encoding="utf-8")
            self.assertIn('xmlns:xmp="http://ns.adobe.com/xap/1.0/"', txt)
            self.assertIn('xmp:Rating="4"', txt)
            self.assertAlmostEqual(xmp.stat().st_mtime, 1700000000.0, delta=2.0)

    def test_exiftool_stdin_handles_non_ascii_windows_path(self) -> None:
        et = exif_bridge.resolve_exiftool_path(Path(__file__).resolve().parents[1])
        if et is None:
            self.skipTest("ExifTool not present")
        with tempfile.TemporaryDirectory(prefix="lrt_中文_") as tmp:
            p = Path(tmp) / "测试_照片.txt"
            p.write_text("hello", encoding="utf-8")
            proc = exif_bridge.run_exiftool_stdin(et, ["-fast", "-q", "-json", "-FileType"], [p], timeout=15)
            self.assertEqual(proc.returncode, 0)
            self.assertIn("TXT", proc.stdout)

    def test_ratings_db_drive_root_join(self) -> None:
        if os.name == "nt":
            self.assertEqual(ratings_db._join_root_rel("E:", "Photos\\2025"), "E:\\Photos\\2025")
        else:
            self.assertEqual(ratings_db._join_root_rel("", "/Volumes/Disk/Photos"), "/Volumes/Disk/Photos")

    def test_rollback_tab_switch_preserves_batch_selection_and_filters_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            photos = proj / "photos"
            photos.mkdir()
            b1 = proj / "backups" / "jpg_restore_20260101_000001"
            b2 = proj / "backups" / "jpg_restore_20260102_000002"
            for b in (b1, b2):
                b.mkdir(parents=True)
                (b / "A.JPG").write_bytes(b"jpg")
                (b / "manifest.json").write_text(json.dumps({"JpgRoot": str(photos)}), encoding="utf-8")

            win = MainWindow(initial_root=photos, initial_lang="en", no_config=True)
            try:
                win.project_root = proj
                win.rollback_tab.refresh_backup_list(proj, photos)
                win.rollback_tab.list_backups.setCurrentRow(1)
                plan_b1 = planner_rollback.plan_rollback(b1)
                win.set_rollback_plan(plan_b1)
                win.tab_widget.setCurrentIndex(2)
                win.tab_widget.setCurrentIndex(0)
                win.tab_widget.setCurrentIndex(2)
                self.assertEqual(win.rollback_tab.list_backups.currentRow(), 1)
                self.assertFalse(win.rollback_tab.stale)
            finally:
                win.close()

    def test_preview_panel_filter_resets_on_tab_switch_and_exec_btn_style(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            win = MainWindow(initial_root=Path(tmp), initial_lang="zh", no_config=True)
            try:
                win.preview_panel.cmb_filter.setCurrentIndex(3)
                win.preview_panel.txt_search.setText("DSC")
                win.tab_widget.setCurrentIndex(1)
                self.assertEqual(win.preview_panel.cmb_filter.currentIndex(), 0)
                self.assertEqual(win.preview_panel.txt_search.text(), "")
                self.assertEqual(win.exec_btn.objectName(), "PrimaryBtn")
                win.tab_widget.setCurrentIndex(0)
                self.assertEqual(win.exec_btn.objectName(), "DangerBtn")
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
