import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QApplication

from app import main as app_main
from app.core import i18n
from app.core.models import CleanupGroup, CleanupItem, CleanupPlan
from app.ui import icons
from app.ui.advanced_drawer import AdvancedDrawer
from app.ui.header_bar import HeaderBar
from app.ui.main_window import MainWindow
from app.ui.preview_panel import PreviewPanel, _ROLE_CHECKED
from app.ui.tab_clean import CleanTab
from app.ui.tab_rollback import RollbackTab
from app.ui.tab_sync import SyncTab
from app.ui.workflows import ExecContext, ScanContext, WorkflowTab


def _ensure_qapp() -> QApplication:
    inst = QApplication.instance()
    if isinstance(inst, QApplication):
        return inst
    return QApplication([])


class TestIconsAndUiModules(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.qapp = _ensure_qapp()

    def test_icon_assets_and_loader_non_null(self) -> None:
        assets_dir = Path(__file__).resolve().parents[1] / "app" / "assets"
        svg_p = assets_dir / "app_icon.svg"
        png_p = assets_dir / "app_icon.png"
        ico_p = assets_dir / "app_icon.ico"
        icns_p = assets_dir / "app_icon.icns"

        self.assertTrue(svg_p.is_file())
        self.assertIn("<svg", svg_p.read_text(encoding="utf-8"))
        self.assertTrue(png_p.is_file())
        self.assertTrue(ico_p.is_file())
        self.assertTrue(icns_p.is_file())
        for ui_png in (
            "ui_chevron_down_dark.png",
            "ui_chevron_down_light.png",
            "ui_chevron_up_dark.png",
            "ui_chevron_up_light.png",
            "ui_check_white.png",
            "ui_check_dark.png",
            "ui_folder_dark.png",
            "ui_refresh_dark.png",
            "ui_search_white.png",
            "ui_trash_white.png",
        ):
            p_ui = assets_dir / ui_png
            self.assertTrue(p_ui.is_file(), f"Missing {ui_png}")
            with Image.open(p_ui) as uim:
                self.assertEqual(uim.size, (24, 24))

        with Image.open(ico_p) as im:
            sizes = im.info.get("sizes") or set()
            self.assertIn((16, 16), sizes)
            self.assertIn((32, 32), sizes)
            self.assertIn((256, 256), sizes)

        qicon = icons.load_app_icon()
        self.assertFalse(qicon.isNull())
        self.assertFalse(qicon.pixmap(32, 32).isNull())

        with tempfile.TemporaryDirectory() as tmp:
            import sys
            meipass = Path(tmp) / "_internal"
            custom_assets = meipass / "app" / "assets"
            custom_assets.mkdir(parents=True)
            (custom_assets / "app_icon.ico").write_bytes(ico_p.read_bytes())
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "_MEIPASS", str(meipass), create=True):
                self.assertEqual(icons.resolve_app_icon_path(), custom_assets / "app_icon.ico")

    def test_modular_ui_boundaries_and_compact_two_tier_header(self) -> None:
        mw_lines = len(
            (Path(__file__).resolve().parents[1] / "app" / "ui" / "main_window.py")
            .read_text(encoding="utf-8")
            .splitlines()
        )
        self.assertLess(mw_lines, 520)

        with tempfile.TemporaryDirectory() as tmp:
            for lang in ("zh", "en"):
                win = MainWindow(initial_root=Path(tmp), initial_lang=lang, no_config=True)
                win.show()
                QApplication.processEvents()
                try:
                    self.assertFalse(win.windowIcon().isNull())
                    self.assertIsInstance(win.header_bar, HeaderBar)
                    self.assertIsInstance(win.preview_panel, PreviewPanel)
                    self.assertIsInstance(win.advanced_drawer, AdvancedDrawer)
                    self.assertIsInstance(win.clean_tab, CleanTab)
                    self.assertIsInstance(win.sync_tab, SyncTab)
                    self.assertIsInstance(win.rollback_tab, RollbackTab)
                    self.assertIsInstance(win.clean_tab, WorkflowTab)
                    self.assertEqual(win.width(), 1180)
                    self.assertGreaterEqual(win.header_bar.folder_pill.width(), 190)
                finally:
                    win.close()

    def test_darkroom_workbench_date_presets_folder_fit_and_tight_grid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "2026-01-01"
            folder.mkdir()
            p1 = folder / "DSC0001.ARW"
            p1.write_bytes(b"a" * 512)
            item = CleanupItem(p1, str(folder), folder, "dsc0001", 512, ".arw", (), (), False, None, True)
            grp = CleanupGroup(str(folder), "2026-01-01", folder, 1, 1, 0, 0, 0, [item], 1, 512)
            empty_dir = root / "2026-01-02"
            empty_dir.mkdir()
            empty_grp = CleanupGroup(str(empty_dir), "2026-01-02", empty_dir, 5, 0, 5, 0, 0, [], 0, 0)
            plan = CleanupPlan(
                root_path=root, rule_desc="< cutoff", use_file_date=False, delete_raw_only=False,
                db_labels=[], lock_warnings=[], has_active_lr_lock=False, no_catalog=True,
                groups=[grp, empty_grp], items=[item], kept_rated=5, kept_unknown=0, kept_raw_only=0,
                kept_by_db_hit=0, checked_target_count=1, checked_target_bytes=512,
                checked_format_counts={".arw": 1},
            )

            win = MainWindow(initial_root=root, initial_lang="zh", no_config=True)
            win.show()
            QApplication.processEvents()
            try:
                # Idle state: 0 folder rows -> folder_table auto-hides (zero giant blank void)
                self.assertTrue(win.preview_panel.folder_table.isHidden())

                # Tight 3:2 thumbnail contact-sheet sizing
                gs = win.preview_panel.thumb_list.gridSize()
                self.assertLessEqual(gs.width(), 186)
                self.assertLessEqual(gs.height(), 160)

                # Quick date preset chip sets date_clean_cutoff cleanly
                win.clean_tab.rad_clean_recent.setChecked(True)
                self.assertIn(90, win.clean_tab.date_preset_buttons)
                win.clean_tab.date_preset_buttons[90].click()
                self.assertTrue(win.clean_tab.rad_clean_date.isChecked())
                self.assertEqual(win.clean_tab.date_clean_cutoff.date(), QDate.currentDate().addDays(-90))

                # Keep-recent 4 quick preset pills (7, 30, 90, 180)
                self.assertEqual(tuple(sorted(win.clean_tab.recent_preset_buttons.keys())), (7, 30, 90, 180))
                win.clean_tab.recent_preset_buttons[7].click()
                self.assertTrue(win.clean_tab.rad_clean_recent.isChecked())
                self.assertEqual(win.clean_tab.spin_clean_days.value(), 7)
                self.assertTrue(win.clean_tab.recent_preset_buttons[7].isChecked())
                self.assertFalse(win.clean_tab.date_preset_buttons[90].isChecked())

                # Single unified theme selector should never cap width tightly
                self.assertGreaterEqual(win.header_bar.cmb_theme.maximumWidth(), 1000)
                self.assertEqual(win.header_bar.cmb_theme.count(), 7)

                # Empty 0-item folders must NOT appear in folder bar or folder table; non-empty shows cleanly
                win.set_clean_plan(plan)
                QApplication.processEvents()
                self.assertEqual(len(win.preview_panel._folder_chips), 1)
                self.assertEqual(win.preview_panel.folder_table.rowCount(), 1)
                self.assertFalse(win.preview_panel.folder_bar.isHidden())
                self.assertTrue(win.preview_panel.folder_table.isHidden())
                win.preview_panel.btn_toggle_folder_table.click()
                self.assertFalse(win.preview_panel.folder_table.isHidden())
                self.assertLessEqual(win.preview_panel.folder_table.maximumHeight(), 110)

                # Zoom slider dynamically scales thumbnail grid size
                win.preview_panel.zoom_slider.setValue(210)
                self.assertGreaterEqual(win.preview_panel.thumb_list.gridSize().width(), 210)

                # Thumbnail items have NO native checkbox flag; single click toggles & double click restores+inspects
                li = win.preview_panel.thumb_list.item(0)
                self.assertIsNotNone(li)
                self.assertFalse(bool(li.flags() & Qt.ItemFlag.ItemIsUserCheckable))
                self.assertTrue(bool(li.data(_ROLE_CHECKED)))

                win.preview_panel.thumb_list.itemClicked.emit(li)
                self.assertEqual(plan.checked_target_count, 0)
                self.assertFalse(bool(li.data(_ROLE_CHECKED)))

                inspected: list[str] = []
                win.preview_panel.inspectRequested.connect(inspected.append)
                # Simulate click-1 then click-2 (double click) -> leaves item unchecked (pre-double-click)
                with mock.patch.object(win.preview_panel, "open_lightbox") as mock_lb:
                    win.preview_panel.thumb_list.itemClicked.emit(li)
                    self.assertEqual(plan.checked_target_count, 1)
                    win.preview_panel.thumb_list.itemDoubleClicked.emit(li)
                    self.assertEqual(plan.checked_target_count, 0)
                    self.assertFalse(bool(li.data(_ROLE_CHECKED)))
                    self.assertEqual(len(inspected), 1)
                    self.assertEqual(mock_lb.call_count, 1)

                self.assertTrue(callable(getattr(app_main, "_set_windows_app_id", None)))
            finally:
                win.close()

    def test_clean_and_sync_scan_and_execute_wiring_contracts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day_dir = root / "2020-01-01"
            day_dir.mkdir()
            raw_p = day_dir / "IMG_001.ARW"
            jpg_p = day_dir / "IMG_001.JPG"
            raw_p.write_bytes(b"rawbytes")
            jpg_p.write_bytes(b"jpgbytes")

            win = MainWindow(initial_root=root, initial_lang="zh", no_config=True)
            try:
                fake_et = root / "exiftool.exe"
                fake_et.write_bytes(b"")
                ctx = ScanContext(
                    photo_root=root,
                    project_root=root,
                    exiftool_path=fake_et,
                    explicit_catalog=None,
                    no_catalog=True,
                    extra_raw_extensions=[".arw", ".sr2"],
                )
                with mock.patch("app.core.exif_bridge.get_file_rating_map", return_value={raw_p: 0, jpg_p: 0}):
                    job = win.clean_tab.build_scan_job(ctx)
                    assert job is not None
                    plan = job(lambda _a, _b: None, lambda: False)
                self.assertEqual(plan.checked_target_count, 1)

                win.set_clean_plan(plan)
                req = win.clean_tab.build_execute_request(ExecContext(root, fake_et), lambda k, *a: i18n.t(k, "zh", *a))
                assert req is not None
                with mock.patch("app.core.trash.move_to_trash", return_value=([raw_p], [])):
                    res = req.job_fn(lambda _a, _b: None, lambda: False)
                done_txt = req.format_done_status(res, lambda k, *a: i18n.t(k, "zh", *a))
                self.assertIn("1", done_txt)

                with mock.patch("app.core.exif_bridge.get_file_rating_map", return_value={raw_p: 4, jpg_p: 0}):
                    sjob = win.sync_tab.build_scan_job(ctx)
                    assert sjob is not None
                    splan = sjob(lambda _a, _b: None, lambda: False)
                self.assertEqual(splan.checked_write_count, 1)
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
