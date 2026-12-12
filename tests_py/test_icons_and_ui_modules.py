import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image
from PySide6.QtCore import QDate, QRect, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from app import main as app_main
from app.core import i18n
from app.core.models import CleanupGroup, CleanupItem, CleanupPlan
from app.ui import icons, theme
from app.ui.advanced_drawer import AdvancedDrawer
from app.ui.header_bar import HeaderBar
from app.ui.main_window import MainWindow
from app.ui.preview_panel import JustifiedGalleryView, PreviewPanel, _ThumbEntry, pack_justified_rows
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

                # Justified Gallery View: adaptive target row height instead of rigid uniform grid boxes
                self.assertIsInstance(win.preview_panel.thumb_list, JustifiedGalleryView)
                self.assertEqual(win.preview_panel.thumb_list.target_row_height(), 156)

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

                # Zoom slider dynamically scales target row height
                win.preview_panel.zoom_slider.setValue(210)
                self.assertEqual(win.preview_panel.thumb_list.target_row_height(), 210)

                # Thumbnail items use frameless justified tiles; single click toggles & double click restores+inspects
                ent = win.preview_panel.thumb_list.entry(0)
                self.assertIsNotNone(ent)
                self.assertTrue(ent.checked)

                win.preview_panel.thumb_list.click_entry(0)
                self.assertEqual(plan.checked_target_count, 0)
                self.assertFalse(ent.checked)

                inspected: list[str] = []
                win.preview_panel.inspectRequested.connect(inspected.append)
                # Simulate click-1 then click-2 (double click) -> leaves item unchecked (pre-double-click)
                with mock.patch.object(win.preview_panel, "open_lightbox") as mock_lb:
                    win.preview_panel.thumb_list.click_entry(0)
                    self.assertEqual(plan.checked_target_count, 1)
                    win.preview_panel.thumb_list.double_click_entry(0)
                    self.assertEqual(plan.checked_target_count, 0)
                    self.assertFalse(ent.checked)
                    self.assertEqual(len(inspected), 1)
                    self.assertEqual(mock_lb.call_count, 1)

                self.assertTrue(callable(getattr(app_main, "_set_windows_app_id", None)))
            finally:
                win.close()

    def test_justified_row_packing_cross_screen_and_portrait_aspect_preservation(self) -> None:
        # Cross-screen initial window sizing adapts from compact laptops to wide monitors
        self.assertEqual(theme.compute_initial_window_size(QRect(0, 0, 800, 800), "offscreen"), (1180, 760))
        compact_w, compact_h = theme.compute_initial_window_size(QRect(0, 0, 1097, 617), "windows")
        self.assertLessEqual(compact_w, 1097)
        self.assertLessEqual(compact_h, 617)
        wide_w, wide_h = theme.compute_initial_window_size(QRect(0, 0, 2560, 1400), "windows")
        self.assertGreaterEqual(wide_w, 1180)
        self.assertGreaterEqual(wide_h, 760)

        # Mix landscape 3:2 (1.5) and portrait 2:3 (0.67) photos across narrow & wide canvases
        mixed = [
            _ThumbEntry(i, f"k{i}", f"DSC{i:04d}.ARW", "31.5 MB", "", Path(f"k{i}"), (), True, True, aspect=(1.5 if i % 3 else 0.67))
            for i in range(14)
        ]
        for avail_w in (540, 860, 1380):
            rows = pack_justified_rows(mixed, avail_w, target_h=160, gap_x=10, left_pad=6)
            self.assertGreaterEqual(len(rows), 2)
            usable_w = max(220, avail_w - 12)
            # Every full row flushes exactly to right edge (6 + usable_w) with zero portrait clipping
            for r in rows[:-1]:
                last_tile = r.tiles[-1]
                self.assertEqual(last_tile.img_rect.right() + 1, 6 + usable_w)
                for tile in r.tiles:
                    ent = mixed[tile.entry_index]
                    actual_ratio = tile.img_rect.width() / max(1, tile.img_rect.height())
                    self.assertAlmostEqual(actual_ratio, ent.aspect, delta=0.12)

        # Render full justified row onto HiDPI-scaled QImage buffer without error
        pm = QPixmap(300, 200)
        pm.fill(Qt.GlobalColor.darkBlue)
        mixed[0].pixmap = pm
        buf = QImage(900, 260, QImage.Format.Format_ARGB32_Premultiplied)
        buf.setDevicePixelRatio(1.5)
        painter = QPainter(buf)
        try:
            view = JustifiedGalleryView()
            view.resize(600, 260)
            view.set_entries(mixed[:4])
            idx = view._model.index(0, 0)
            opt = view.viewOptions() if hasattr(view, "viewOptions") else None
            from PySide6.QtWidgets import QStyleOptionViewItem
            if opt is None:
                opt = QStyleOptionViewItem()
            opt.rect = QRect(0, 0, 600, view._model.row_at(0).row_height)
            view._delegate.paint(painter, opt, idx)
        finally:
            painter.end()

    def test_clean_and_sync_scan_and_execute_wiring_contracts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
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

    def test_folder_chip_filter_sort_and_interactive_lightbox(self) -> None:
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent
        from app.ui.widgets import LightboxDialog

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            d1 = root / "2026-01-01"
            d2 = root / "2026-01-02"
            d1.mkdir()
            d2.mkdir()
            p1, p2, p3 = d1 / "B.ARW", d1 / "A.ARW", d2 / "C.ARW"
            p1.write_bytes(b"1" * 100)
            p2.write_bytes(b"2" * 500)
            p3.write_bytes(b"3" * 300)

            it1 = CleanupItem(p1, str(d1), d1, "b", 100, ".arw", (), (), False, None, checked=True)
            it2 = CleanupItem(p2, str(d1), d1, "a", 500, ".arw", (), (), True, None, checked=True, is_orphan_raw=True)
            it3 = CleanupItem(p3, str(d2), d2, "c", 300, ".arw", (), (), False, None, checked=True)
            g1 = CleanupGroup(str(d1), "2026-01-01", d1, 2, 1, 0, 0, 0, [it1, it2], 2, 600)
            g2 = CleanupGroup(str(d2), "2026-01-02", d2, 1, 1, 0, 0, 0, [it3], 1, 300)
            plan = CleanupPlan(
                root, "< cutoff", False, False, [], [], False, True, [g1, g2], [it1, it2, it3],
                0, 0, 0, 0, 3, 900, 0, 0, 1, {".arw": 3}, 0, include_orphan_raw=True, checked_orphan_count=1,
            )

            win = MainWindow(initial_root=root, initial_lang="en", no_config=True)
            try:
                win.set_clean_plan(plan)
                self.assertEqual(win.preview_panel.thumb_list.count(), 3)
                # Left-clicking folder chip filters view ONLY without changing checked_target_count
                win.preview_panel._folder_chips[0].click()
                self.assertEqual(win.preview_panel.thumb_list.count(), 2)
                self.assertEqual(plan.checked_target_count, 3)

                # Sort by size descending -> A.ARW (500B) first
                idx_size = win.preview_panel.cmb_sort.findData("size_desc")
                win.preview_panel.cmb_sort.setCurrentIndex(idx_size)
                self.assertEqual(win.preview_panel.thumb_list.entry(0).display_name, "A.ARW")

                # Filter orphan -> only A.ARW
                idx_orph = win.preview_panel.cmb_filter.findData("orphan")
                win.preview_panel.cmb_filter.setCurrentIndex(idx_orph)
                self.assertEqual(win.preview_panel.thumb_list.count(), 1)

                # Reset to All folders + All filter
                win.preview_panel.cmb_filter.setCurrentIndex(0)
                win.preview_panel._all_folder_chip.click()
                self.assertEqual(win.preview_panel.thumb_list.count(), 3)

                # Interactive LightboxDialog navigation + Space toggle + Z zoom
                toggled: list[tuple[int, bool]] = []
                dlg = LightboxDialog(
                    "Inspect", "meta0", b"", parent=win,
                    items_count=3, current_index=0, checked=True, checkable=True,
                    load_at_index=lambda i, _m: (f"meta{i}", b"", True, True),
                    on_toggle_checked=lambda i, c: toggled.append((i, c)),
                )
                dlg.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
                self.assertEqual(dlg._cur_index, 1)
                dlg.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
                self.assertEqual(toggled, [(1, False)])
                dlg.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, Qt.KeyboardModifier.NoModifier))
                self.assertTrue(dlg._zoom_actual)
                dlg.close()

                # Gallery keyboard navigation (Right + Space toggles focused entry) & LogsDialog
                from app.ui.widgets import LogsDialog
                (root / "logs").mkdir(exist_ok=True)
                (root / "logs" / "raw_cleanup_test.log").write_text("line1\nline2", encoding="utf-8")
                ldlg = LogsDialog(root, lambda k, *a: i18n.t(k, "en", *a), parent=win)
                self.assertEqual(ldlg.list_logs.count(), 1)
                self.assertIn("line1", ldlg.txt_content.toPlainText())
                ldlg.close()

                win.preview_panel.thumb_list.keyPressEvent(
                    QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
                )
                self.assertEqual(win.preview_panel.thumb_list._focused_idx, 1)
                win.preview_panel.thumb_list.keyPressEvent(
                    QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
                )
                self.assertEqual(plan.checked_target_count, 2)

                # InfoTipBadge & HiDPI anti-ghosting guards
                self.assertIsNone(win.dock.graphicsEffect())
                self.assertFalse(win.clean_tab._sw_include_orphan.info_badge.isHidden())
                self.assertTrue(bool(win.clean_tab._sw_include_orphan.info_badge.toolTip()))
                self.assertTrue(bool(win.sync_tab.info_sync_sidecar.toolTip()))
                self.assertTrue(bool(win.advanced_drawer._sw_pair_siblings.info_badge.toolTip()))

                # Clicking info badge must NOT toggle its parent SwitchRow's switch
                sw_before = win.clean_tab.chk_clean_include_orphan.isChecked()
                win.clean_tab._sw_include_orphan.info_badge.click()
                self.assertEqual(win.clean_tab.chk_clean_include_orphan.isChecked(), sw_before)

                # Live scan progress updates status_label cleanly
                win._on_worker_progress(12, 100)
                self.assertIn("12", win.status_label.text())
                self.assertIn("100", win.status_label.text())

                # ModernDatePicker + ModernCalendarPopup replace legacy QDateEdit cleanly
                from app.ui.widgets import ModernDatePicker
                picker = win.clean_tab.date_clean_cutoff
                self.assertIsInstance(picker, ModernDatePicker)
                self.assertEqual(picker._lbl_date.text(), picker.date().toString("yyyy-MM-dd"))
                picker.setDate(QDate(2026, 11, 3))
                pop = picker._ensure_popup()
                self.assertEqual(len(pop._day_buttons), 42)
                self.assertEqual(pop._wk_labels[0].text(), "Mo")
                pop._shift_month(-1)
                self.assertIn("Oct 2026", pop.lbl_month.text())
                pop.txt_quick_date.setText("2025-08-15")
                pop._on_quick_enter()
                self.assertEqual(picker.date(), QDate(2025, 8, 15))
                pop.close()

                # v1.6.0 Search filter, star filter, gallery 0-5 XMP rating hotkey, and Lightbox Compare/EXIF
                win.preview_panel.txt_search.setText("B.ARW")
                self.assertEqual(win.preview_panel.thumb_list.count(), 1)
                self.assertEqual(win.preview_panel.thumb_list.entry(0).display_name, "B.ARW")
                win.preview_panel.txt_search.clear()
                self.assertEqual(win.preview_panel.thumb_list.count(), 3)

                win.preview_panel.cmb_sort.setCurrentIndex(0)
                with mock.patch("app.core.exif_bridge.write_raw_xmp_rating", return_value=d1 / "B.xmp") as m_wr:
                    win.preview_panel.thumb_list._set_focused_idx(0)
                    win.preview_panel.thumb_list.keyPressEvent(
                        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_5, Qt.KeyboardModifier.NoModifier)
                    )
                    m_wr.assert_called_once()
                self.assertEqual(it1.star_rating, 5)
                self.assertFalse(it1.checked)
                self.assertEqual(win.preview_panel.thumb_list.entry(0).badge_text, "★5")

                idx_rated = win.preview_panel.cmb_filter.findData("rated")
                win.preview_panel.cmb_filter.setCurrentIndex(idx_rated)
                self.assertEqual(win.preview_panel.thumb_list.count(), 1)
                win.preview_panel.cmb_filter.setCurrentIndex(0)

                # Lightbox A/B compare (C), pin (P), EXIF bar (I), and star rating buttons
                dlg2 = LightboxDialog(
                    "Inspect", "meta0", b"", parent=win,
                    items_count=2, current_index=0, checked=True, checkable=True, initial_rating=0,
                    load_at_index=lambda i, _m: (f"meta{i}", b"", True, True),
                    load_exif_at_index=lambda i: f"1/500s · f/2 · ISO 100 · #{i}",
                    on_rate_star=lambda _i, _r: True,
                )
                dlg2.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_C, Qt.KeyboardModifier.NoModifier))
                self.assertTrue(dlg2._compare_mode)
                self.assertEqual(dlg2._cur_index, 1)
                dlg2.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_P, Qt.KeyboardModifier.NoModifier))
                self.assertEqual(dlg2._compare_a_index, 1)
                dlg2.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_4, Qt.KeyboardModifier.NoModifier))
                self.assertEqual(dlg2._cur_rating, 4)
                dlg2.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_I, Qt.KeyboardModifier.NoModifier))
                self.assertFalse(dlg2._exif_visible)
                # Key_Up / Key_Down & pane eventFilter navigate reliably without focus theft
                self.assertEqual(dlg2.btn_zoom.focusPolicy(), Qt.FocusPolicy.NoFocus)
                self.assertTrue(dlg2.eventFilter(dlg2._pane_b, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier)))
                self.assertEqual(dlg2._cur_index, 0)
                self.assertTrue(dlg2.eventFilter(dlg2._pane_b, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier)))
                self.assertEqual(dlg2._cur_index, 1)
                dlg2.close()

                # Filename timestamps populated beside filename in entries and detail list column 1
                self.assertTrue(bool(win.preview_panel.thumb_list.entry(0).time_text))
                self.assertEqual(win.preview_panel.item_table.item(0, 1).text(), win.preview_panel.thumb_list.entry(0).time_text)

                # Edited-XMP protection toggle in CleanTab
                self.assertFalse(win.clean_tab._sw_edited_xmp.info_badge.isHidden())
                self.assertTrue(win.clean_tab.chk_clean_edited_xmp.isChecked())
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
