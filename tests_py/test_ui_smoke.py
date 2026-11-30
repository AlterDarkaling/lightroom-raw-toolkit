import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app import main as app_main
from app.core.models import (
    CleanupGroup,
    CleanupItem,
    CleanupPlan,
    SyncFolderStat,
    SyncItem,
    SyncPlan,
)
from app.ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    inst = QApplication.instance()
    if isinstance(inst, QApplication):
        return inst
    return QApplication([])


class TestUiSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.qapp = _ensure_qapp()

    def test_mainwindow_instantiation_lang_toggle_and_tabs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            win = MainWindow(initial_root=Path(tmp), initial_lang="zh", no_config=True)
            try:
                self.assertIn("工具箱", win.windowTitle())
                self.assertNotIn("{0}", win.status_label.text())
                win.tab_widget.setCurrentIndex(1)
                self.assertEqual(win.tab_widget.currentIndex(), 1)
                win.tab_widget.setCurrentIndex(2)
                self.assertEqual(win.tab_widget.currentIndex(), 2)
                win.tab_widget.setCurrentIndex(0)

                win.toggle_language()
                self.assertIn("Photo Toolkit", win.windowTitle())
                self.assertNotIn("{0}", win.status_label.text())
            finally:
                win.close()

    def test_lock_banner_and_stale_plan_disable_execute(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / "2026-01-01" / "A.ARW"
            p1.parent.mkdir(parents=True)
            p1.write_bytes(b"a" * 1024)

            item = CleanupItem(
                raw_path=p1,
                group_key=str(p1.parent),
                folder_path=p1.parent,
                base_lower="a",
                size_bytes=1024,
                extension=".arw",
                delete_sidecars=(),
                companion_images=(),
                is_raw_only=False,
                acr_path=None,
                checked=True,
            )
            grp = CleanupGroup(
                group_key=str(p1.parent),
                group_name="2026-01-01",
                folder_path=p1.parent,
                total_raw=1,
                xmp_count=0,
                kept_rated=0,
                kept_unknown=0,
                kept_raw_only=0,
                items=[item],
                checked_target_count=1,
                checked_target_bytes=1024,
            )
            locked_plan = CleanupPlan(
                root_path=root,
                rule_desc="< 2026-02-01",
                use_file_date=False,
                delete_raw_only=False,
                db_labels=["Lightroom (Cat.lrcat)"],
                lock_warnings=["Cat.lrcat"],
                has_active_lr_lock=True,
                no_catalog=False,
                groups=[grp],
                items=[item],
                kept_rated=0,
                kept_unknown=0,
                kept_raw_only=0,
                kept_by_db_hit=0,
                checked_target_count=1,
                checked_target_bytes=1024,
                checked_format_counts={".arw": 1},
            )

            win = MainWindow(initial_root=root, initial_lang="en", no_config=True)
            try:
                win.set_clean_plan(locked_plan)
                self.assertFalse(win.lr_lock_banner.isHidden())
                self.assertFalse(win.exec_btn.isEnabled())

                # Unlocked plan allows execution, then modifying option marks stale and disables execute
                unlocked = CleanupPlan(**{**locked_plan.__dict__, "lock_warnings": [], "has_active_lr_lock": False})
                win.set_clean_plan(unlocked)
                self.assertTrue(win.lr_lock_banner.isHidden())
                self.assertTrue(win.exec_btn.isEnabled())

                win.chk_clean_raw_only.setChecked(True)
                self.assertFalse(win.stale_banner.isHidden())
                self.assertFalse(win.exec_btn.isEnabled())
            finally:
                win.close()

    def test_item_uncheck_updates_summary_totals_live(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "2026-01-01"
            folder.mkdir()
            p1, p2 = folder / "A.ARW", folder / "B.ARW"
            p1.write_bytes(b"a" * 1000)
            p2.write_bytes(b"b" * 2000)

            it1 = CleanupItem(p1, str(folder), folder, "a", 1000, ".arw", (), (), False, None, True)
            it2 = CleanupItem(p2, str(folder), folder, "b", 2000, ".arw", (), (), False, None, True)
            grp = CleanupGroup(str(folder), "2026-01-01", folder, 2, 1, 0, 0, 0, [it1, it2], 2, 3000)
            plan = CleanupPlan(
                root_path=root,
                rule_desc="< 2026-02-01",
                use_file_date=False,
                delete_raw_only=False,
                db_labels=[],
                lock_warnings=[],
                has_active_lr_lock=False,
                no_catalog=True,
                groups=[grp],
                items=[it1, it2],
                kept_rated=0,
                kept_unknown=0,
                kept_raw_only=0,
                kept_by_db_hit=0,
                checked_target_count=2,
                checked_target_bytes=3000,
                checked_format_counts={".arw": 2},
            )

            win = MainWindow(initial_root=root, initial_lang="en", no_config=True)
            try:
                win.set_clean_plan(plan)
                self.assertIn("2", win.exec_btn.text())
                self.assertIn("2", win.summary_label.text())

                # Uncheck first item directly in the detail/preview table
                chk_item = win.item_table.item(0, 0)
                assert chk_item is not None
                chk_item.setCheckState(Qt.CheckState.Unchecked)
                self.assertEqual(plan.checked_target_count, 1)
                self.assertIn("1", win.exec_btn.text())
                self.assertTrue(win.exec_btn.isEnabled())

                # Uncheck second item -> 0 checked -> Execute disabled
                chk_item2 = win.item_table.item(1, 0)
                assert chk_item2 is not None
                chk_item2.setCheckState(Qt.CheckState.Unchecked)
                self.assertEqual(plan.checked_target_count, 0)
                self.assertFalse(win.exec_btn.isEnabled())
            finally:
                win.close()

    def test_tab_switch_repopulates_and_clears_views_per_tab(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "2026-01-01"
            folder.mkdir()
            raw_p, jpg_p = folder / "CLEAN_ONLY.ARW", folder / "SYNC_ONLY.JPG"
            raw_p.write_bytes(b"a" * 512)
            jpg_p.write_bytes(b"b" * 512)

            c_item = CleanupItem(raw_p, str(folder), folder, "clean_only", 512, ".arw", (), (), False, None, True)
            c_grp = CleanupGroup(str(folder), "2026-01-01", folder, 1, 1, 0, 0, 0, [c_item], 1, 512)
            c_plan = CleanupPlan(
                root_path=root, rule_desc="< 2026-02-01", use_file_date=False, delete_raw_only=False,
                db_labels=[], lock_warnings=[], has_active_lr_lock=False, no_catalog=True,
                groups=[c_grp], items=[c_item], kept_rated=0, kept_unknown=0, kept_raw_only=0,
                kept_by_db_hit=0, checked_target_count=1, checked_target_bytes=512,
                checked_format_counts={".arw": 1},
            )
            s_item = SyncItem(
                jpg_path=jpg_p, relative_path="2026-01-01/SYNC_ONLY.JPG", folder_key="2026-01-01",
                target_path=jpg_p, is_sidecar=False, is_existing_sidecar=False,
                target_rating=4, existing_rating=0, action="new", size_bytes=512, checked=True,
            )
            s_plan = SyncPlan(
                jpg_root=root, scope_desc="recent", sidecar_only=False, rating_source="Auto",
                db_labels=[], lock_warnings=[], has_active_lr_lock=False, no_catalog=True,
                total_jpgs=1, items=[s_item],
                folder_stats={"2026-01-01": SyncFolderStat("2026-01-01", new_count=1)},
                skipped_same_count=0, safety_conflict_count=0, safety_unreadable_count=0,
                no_rating_count=0, checked_write_count=1, checked_new_count=1, checked_update_count=0,
            )

            win = MainWindow(initial_root=root, initial_lang="en", no_config=True)
            try:
                win.set_clean_plan(c_plan)
                win.tab_widget.setCurrentIndex(1)
                self.assertEqual(win.item_table.rowCount(), 0)
                self.assertEqual(win.thumb_list.count(), 0)

                win.set_sync_plan(s_plan)
                self.assertEqual(win.item_table.item(0, 0).text(), "2026-01-01/SYNC_ONLY.JPG")

                # Switching back to Tab 0 must restore Clean preview items, not leave Sync JPGs on screen
                win.tab_widget.setCurrentIndex(0)
                self.assertEqual(win.item_table.rowCount(), 1)
                self.assertEqual(win.item_table.item(0, 0).text(), "CLEAN_ONLY.ARW")
                self.assertIn("CLEAN_ONLY.ARW", win.thumb_list.entry(0).display_name)

                # Per-tab stale isolation: modifying Sync option marks only Tab 1 stale
                win.tab_widget.setCurrentIndex(1)
                win.rad_sync_sidecar.setChecked(True)
                self.assertFalse(win.stale_banner.isHidden())
                win.tab_widget.setCurrentIndex(0)
                self.assertTrue(win.stale_banner.isHidden())
                self.assertTrue(win.exec_btn.isEnabled())

                # Switching to empty Tab 2 clears tables
                win.tab_widget.setCurrentIndex(2)
                self.assertEqual(win.item_table.rowCount(), 0)
                self.assertEqual(win.thumb_list.count(), 0)
            finally:
                win.close()

    def test_refresh_dbs_clears_lr_lock_banner_and_marks_plan_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cat = root / "TestCat.lrcat"
            cat.write_bytes(b"")
            lock = root / "TestCat.lrcat.lock"
            lock.write_text("", encoding="utf-8")

            p1 = root / "2026-01-01" / "A.ARW"
            p1.parent.mkdir(parents=True)
            p1.write_bytes(b"a" * 512)
            c_item = CleanupItem(p1, str(p1.parent), p1.parent, "a", 512, ".arw", (), (), False, None, True)
            c_grp = CleanupGroup(str(p1.parent), "2026-01-01", p1.parent, 1, 1, 0, 0, 0, [c_item], 1, 512)
            locked_plan = CleanupPlan(
                root_path=root, rule_desc="< 2026-02-01", use_file_date=False, delete_raw_only=False,
                db_labels=["Lightroom (TestCat.lrcat)"], lock_warnings=[str(cat)], has_active_lr_lock=True,
                no_catalog=False, groups=[c_grp], items=[c_item], kept_rated=0, kept_unknown=0,
                kept_raw_only=0, kept_by_db_hit=0, checked_target_count=1, checked_target_bytes=512,
                checked_format_counts={".arw": 1},
            )

            win = MainWindow(initial_root=root, initial_lang="en", no_config=True)
            try:
                win.txt_catalog_path.setText(str(cat))
                win.set_clean_plan(locked_plan)
                self.assertFalse(win.lr_lock_banner.isHidden())
                self.assertFalse(win.exec_btn.isEnabled())

                # Lightroom exits -> .lrcat.lock disappears -> user clicks Refresh DBs
                lock.unlink()
                win._refresh_env_and_dbs()
                self.assertTrue(win.lr_lock_banner.isHidden())
                self.assertFalse(win.stale_banner.isHidden())
                self.assertFalse(win.exec_btn.isEnabled())
            finally:
                win.close()

    def test_large_list_viewport_lazy_loads_past_240(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "2026-01-01"
            folder.mkdir()
            items: list[CleanupItem] = []
            for idx in range(300):
                p = folder / f"IMG_{idx:04d}.ARW"
                p.write_bytes(b"")
                items.append(
                    CleanupItem(p, str(folder), folder, f"img_{idx:04d}", 100, ".arw", (), (), False, None, True)
                )
            grp = CleanupGroup(str(folder), "2026-01-01", folder, 300, 300, 0, 0, 0, items, 300, 30000)
            plan = CleanupPlan(
                root_path=root, rule_desc="< 2026-02-01", use_file_date=False, delete_raw_only=False,
                db_labels=[], lock_warnings=[], has_active_lr_lock=False, no_catalog=True,
                groups=[grp], items=items, kept_rated=0, kept_unknown=0, kept_raw_only=0,
                kept_by_db_hit=0, checked_target_count=300, checked_target_bytes=30000,
                checked_format_counts={".arw": 300},
            )

            win = MainWindow(initial_root=root, initial_lang="en", no_config=True)
            win.show()
            try:
                win.set_clean_plan(plan)
                QApplication.processEvents()
                self.assertIn(0, win._thumb_requested_rows)
                self.assertNotIn(299, win._thumb_requested_rows)

                sb = win.thumb_list.verticalScrollBar()
                if sb.maximum() == 0:
                    win.thumb_list.scrollToBottom()
                    QApplication.processEvents()
                sb.setValue(sb.maximum())
                QApplication.processEvents()
                self.assertIn(299, win._thumb_requested_rows)
            finally:
                win.close()

    def test_unified_theme_presets_and_auto_switch_live(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            win = MainWindow(initial_root=root, initial_lang="zh", no_config=True)
            try:
                idx_dark = win.cmb_theme.findData("darkroom")
                idx_day = win.cmb_theme.findData("daylight")
                idx_fuji = win.cmb_theme.findData("fuji")
                idx_auto = win.cmb_theme.findData("auto")
                self.assertGreaterEqual(idx_dark, 0)
                self.assertGreaterEqual(idx_day, 0)
                self.assertGreaterEqual(idx_fuji, 0)
                self.assertGreaterEqual(idx_auto, 0)

                win.cmb_theme.setCurrentIndex(idx_dark)
                self.assertEqual(win.effective_polarity, "dark")
                self.assertIn("#101012", win.styleSheet())

                win.cmb_theme.setCurrentIndex(idx_fuji)
                self.assertEqual(win.effective_polarity, "light")
                self.assertIn("#1F7A5C", win.styleSheet())

                # Pinned daylight stays light even when OS reports dark
                win.cmb_theme.setCurrentIndex(idx_day)
                self.assertEqual(win.effective_polarity, "light")
                win._on_system_color_scheme_changed(Qt.ColorScheme.Dark)
                self.assertEqual(win.effective_polarity, "light")

                # Auto mode tracks OS Dark / Light signals live
                win.cmb_theme.setCurrentIndex(idx_auto)
                win._on_system_color_scheme_changed(Qt.ColorScheme.Dark)
                self.assertEqual(win.effective_polarity, "dark")
                win._on_system_color_scheme_changed(Qt.ColorScheme.Light)
                self.assertEqual(win.effective_polarity, "light")
            finally:
                win.close()

    def test_offline_self_test_exits_zero(self) -> None:
        code = app_main.main(["--offline-self-test", "--no-config"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
