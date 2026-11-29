import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app import main as app_main
from app.core.models import CleanupGroup, CleanupItem, CleanupPlan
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

    def test_offline_self_test_exits_zero(self) -> None:
        code = app_main.main(["--offline-self-test", "--no-config"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
