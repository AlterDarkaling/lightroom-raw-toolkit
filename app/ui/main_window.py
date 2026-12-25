from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from app.core import config, exif_bridge, i18n, platform_paths, ratings_db
from app.core.models import CleanupPlan, DbSourceStatus, RollbackPlan, SyncPlan
from app.ui import icons, theme
from app.ui.advanced_drawer import AdvancedDrawer
from app.ui.header_bar import HeaderBar
from app.ui.preview_panel import PreviewPanel
from app.ui.tab_clean import CleanTab
from app.ui.tab_rollback import RollbackTab
from app.ui.tab_sync import SyncTab
from app.ui.widgets import LogsDialog, ScrollableSidebarArea, SegmentedTabHost
from app.ui.workflows import ExecContext, ScanContext, WorkflowTab
from app.workers import TaskWorker


class MainWindow(QMainWindow):
    """Modern minimalist coordinator uniting TopBar, Slim Sidebar, Gallery Canvas, and FloatingDock."""

    def __init__(
        self,
        initial_root: Path | None = None,
        initial_lang: str = "auto",
        no_config: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.project_root = config.resolve_project_root()
        self.no_config = no_config
        local_cfg = {} if no_config else config.load_local_config(self.project_root)

        chosen_lang = initial_lang
        if chosen_lang == "auto" and local_cfg.get("Lang") in ("zh", "en"):
            chosen_lang = local_cfg["Lang"]
        self.lang = i18n.resolve_lang(chosen_lang)
        self.theme_id = local_cfg.get("Theme", "auto")
        self.effective_polarity = theme.build_theme_spec(self.theme_id).polarity

        if initial_root and Path(initial_root).is_dir():
            self.photo_root = Path(initial_root).resolve()
        elif local_cfg.get("LastRoot") and Path(local_cfg["LastRoot"]).is_dir():
            self.photo_root = Path(local_cfg["LastRoot"]).resolve()
        else:
            pics = platform_paths.get_special_dirs()["pictures"]
            self.photo_root = pics if pics.is_dir() else self.project_root

        self.exiftool_path: Path | None = exif_bridge.resolve_exiftool_path(self.project_root)
        self._discovered_sources: list[DbSourceStatus] = []
        self._worker: TaskWorker | None = None
        self._closing = False

        self.setWindowIcon(icons.load_app_icon())
        gui_app = QGuiApplication.instance()
        theme.apply_responsive_window_geometry(self, gui_app)
        self._build_ui()
        self._apply_theme()
        self._apply_translations()
        self.header_bar.set_env_status(self.exiftool_path, self._discovered_sources)

        if isinstance(gui_app, QGuiApplication):
            hints = gui_app.styleHints()
            if hints is not None and hasattr(hints, "colorSchemeChanged"):
                hints.colorSchemeChanged.connect(self._on_system_color_scheme_changed)
        QTimer.singleShot(0, self._initial_async_refresh)

    def _tr(self, key: str, *args: object) -> str:
        return i18n.t(key, self.lang, *args)

    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)
        root_lay = QVBoxLayout(central)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        self.header_bar = HeaderBar(self.photo_root, theme_id=self.theme_id, parent=self)
        self.header_bar.folderChanged.connect(self._on_folder_changed)
        self.header_bar.refreshRequested.connect(self._refresh_env_and_dbs)
        self.header_bar.installExifRequested.connect(self._install_exiftool)
        self.header_bar.themeChanged.connect(self._on_theme_changed)
        self.header_bar.languageToggleRequested.connect(self.toggle_language)
        self.header_bar.logsRequested.connect(lambda: LogsDialog(self.project_root, self._tr, parent=self).exec())
        root_lay.addWidget(self.header_bar)

        body = QWidget(self)
        body_lay = QHBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)
        root_lay.addWidget(body, stretch=1)

        sidebar = QFrame(body)
        sidebar.setObjectName("SidebarRail")
        sidebar.setFixedWidth(324)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(12, 12, 12, 12)
        side_lay.setSpacing(10)

        sidebar_scroll = ScrollableSidebarArea(sidebar)
        side_host = sidebar_scroll.host
        side_host_lay = sidebar_scroll.content_layout

        self.tab_widget = SegmentedTabHost(side_host)
        self.clean_tab = CleanTab(self)
        self.sync_tab = SyncTab(self)
        self.rollback_tab = RollbackTab(self)
        self._tabs: list[WorkflowTab] = [self.clean_tab, self.sync_tab, self.rollback_tab]
        for tab in self._tabs:
            self.tab_widget.addTab(tab, "")
            tab.optionsChanged.connect(lambda t=tab: self._on_tab_options_changed(t))
        self.tab_widget.currentChanged.connect(self._on_tab_changed)
        side_host_lay.addWidget(self.tab_widget)

        adv_sep = QFrame(side_host)
        adv_sep.setObjectName("Hairline")
        side_host_lay.addWidget(adv_sep)

        self.advanced_drawer = AdvancedDrawer(lambda: self.photo_root, parent=side_host)
        self.advanced_drawer.catalogChanged.connect(self._on_catalog_changed)
        self.advanced_drawer.optionsChanged.connect(self._mark_catalog_tabs_stale)
        self.advanced_drawer.noCatalogToggled.connect(lambda _v: self._update_lock_and_exec_state())
        side_host_lay.addWidget(self.advanced_drawer)
        side_host_lay.addStretch(1)

        side_lay.addWidget(sidebar_scroll, stretch=1)

        scan_row = QHBoxLayout()
        scan_row.setSpacing(8)
        self.scan_btn = QPushButton(sidebar)
        self.scan_btn.setObjectName("PrimaryBtn")
        self.scan_btn.setIconSize(QSize(14, 14))
        self.scan_btn.clicked.connect(self._on_scan_clicked)
        self.cancel_btn = QPushButton(sidebar)
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.hide()
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        scan_row.addWidget(self.scan_btn, stretch=1)
        scan_row.addWidget(self.cancel_btn)
        side_lay.addLayout(scan_row)
        body_lay.addWidget(sidebar)

        # Right Pure Gallery Canvas + Raycast-style Floating Dock
        canvas = QWidget(body)
        canvas.setObjectName("PhotoCanvas")
        canvas_lay = QVBoxLayout(canvas)
        canvas_lay.setContentsMargins(18, 12, 18, 14)
        canvas_lay.setSpacing(10)

        self.lr_lock_banner = QLabel(canvas)
        self.lr_lock_banner.setObjectName("LockBanner")
        self.lr_lock_banner.setWordWrap(True)
        self.lr_lock_banner.hide()
        canvas_lay.addWidget(self.lr_lock_banner)

        self.stale_banner = QLabel(canvas)
        self.stale_banner.setObjectName("StaleBanner")
        self.stale_banner.setWordWrap(True)
        self.stale_banner.hide()
        canvas_lay.addWidget(self.stale_banner)

        self.preview_panel = PreviewPanel(self.exiftool_path, parent=canvas)
        self.preview_panel.groupToggled.connect(
            lambda k, c: self._apply_check_change(self._current_tab().toggle_group_check(k, c))
        )
        self.preview_panel.itemToggled.connect(
            lambda k, c: self._apply_check_change(self._current_tab().toggle_item_check(k, c))
        )
        self.preview_panel.allToggled.connect(
            lambda c: self._apply_check_change(self._current_tab().set_all_checked(c))
        )
        self.preview_panel.inspectRequested.connect(self._on_inspect_requested)
        self.preview_panel.itemRated.connect(self._apply_star_rating)
        canvas_lay.addWidget(self.preview_panel, stretch=1)

        dock = QFrame(canvas)
        dock.setObjectName("FloatingDock")
        self.dock = dock

        dock_row = QHBoxLayout(dock)
        dock_row.setContentsMargins(14, 8, 10, 8)
        dock_row.setSpacing(10)
        self.status_label = QLabel(dock)
        self.status_label.setObjectName("MutedLabel")
        self.status_label.setMinimumWidth(120)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.progress_bar = QProgressBar(dock)
        self.progress_bar.setFixedWidth(120)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.hide()
        self.exec_btn = QPushButton(dock)
        self.exec_btn.setObjectName("DangerBtn")
        self.exec_btn.setIconSize(QSize(14, 14))
        self.exec_btn.setEnabled(False)
        self.exec_btn.clicked.connect(self._on_exec_clicked)
        dock_row.addWidget(self.status_label, stretch=1)
        dock_row.addWidget(self.progress_bar)
        dock_row.addWidget(self.exec_btn)
        canvas_lay.addWidget(dock)
        body_lay.addWidget(canvas, stretch=1)

    @property
    def cmb_theme(self): return self.header_bar.cmb_theme
    @property
    def item_table(self): return self.preview_panel.item_table
    @property
    def thumb_list(self): return self.preview_panel.thumb_list
    @property
    def summary_label(self): return self.preview_panel.summary_label
    @property
    def chk_clean_raw_only(self): return self.clean_tab.chk_clean_raw_only
    @property
    def rad_sync_sidecar(self): return self.sync_tab.rad_sync_sidecar
    @property
    def txt_catalog_path(self): return self.advanced_drawer.txt_catalog_path
    @property
    def chk_no_catalog(self): return self.advanced_drawer.chk_no_catalog
    @property
    def _thumb_requested_rows(self) -> set[int]: return self.preview_panel._thumb_requested_rows

    def _current_tab(self) -> WorkflowTab:
        return self._tabs[self.tab_widget.currentIndex()]

    def closeEvent(self, event) -> None:  # noqa: N802
        self._closing = True
        gui_app = QGuiApplication.instance()
        if isinstance(gui_app, QGuiApplication):
            hints = gui_app.styleHints()
            if hints is not None and hasattr(hints, "colorSchemeChanged"):
                try:
                    hints.colorSchemeChanged.disconnect(self._on_system_color_scheme_changed)
                except (RuntimeError, TypeError):
                    pass
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(2000)
        self.preview_panel.shutdown()
        super().closeEvent(event)

    def _apply_theme(self, system_polarity: str | None = None) -> None:
        spec, qss = theme.build_theme(self.theme_id, system_polarity=system_polarity)
        self.effective_polarity = spec.polarity
        self.setStyleSheet(qss)
        self.header_bar.refresh_theme_icons(system_polarity=system_polarity, effective_polarity=spec.polarity)
        self.preview_panel.apply_theme(spec)
        self.clean_tab.apply_theme(spec)
        self.rollback_tab.apply_theme(spec)
        self.advanced_drawer.apply_theme(spec)

        # Crisp icons on segmented tabs and action CTAs
        tab_tone = "light" if spec.polarity == "dark" else "dark"
        for i, name in enumerate(("trash", "star", "undo")):
            self.tab_widget.setTabIcon(i, icons.load_ui_icon(name, tab_tone))
        scan_tone = "dark" if spec.accent_fg.upper() != "#FFFFFF" else "white"
        self.scan_btn.setIcon(icons.load_ui_icon("search", scan_tone))
        self._sync_exec_btn_style()
        self.header_bar.set_env_status(self.exiftool_path, self._discovered_sources)

    def _sync_exec_btn_style(self) -> None:
        tab = self._current_tab()
        if tab is self.clean_tab:
            self.exec_btn.setObjectName("DangerBtn")
            self.exec_btn.setIcon(icons.load_ui_icon("trash", "white"))
        elif tab is self.sync_tab:
            self.exec_btn.setObjectName("PrimaryBtn")
            self.exec_btn.setIcon(icons.load_ui_icon("star", "white"))
        else:
            self.exec_btn.setObjectName("PrimaryBtn")
            self.exec_btn.setIcon(icons.load_ui_icon("undo", "white"))
        self.exec_btn.style().unpolish(self.exec_btn)
        self.exec_btn.style().polish(self.exec_btn)

    def _on_theme_changed(self, theme_id: str) -> None:
        self.theme_id = theme_id
        if not self.no_config:
            config.save_local_config(self.project_root, str(self.photo_root), self.lang, theme=self.theme_id)
        self._apply_theme()

    def _on_system_color_scheme_changed(self, scheme: Qt.ColorScheme) -> None:
        if self._closing or self.theme_id != "auto":
            return
        self._apply_theme(system_polarity=theme.polarity_from_qt_scheme(scheme))

    def _apply_translations(self) -> None:
        self.setWindowTitle(self._tr("AppTitle"))
        self.header_bar.retranslate(self._tr)
        self.lr_lock_banner.setText(self._tr("LrLockBanner"))
        self.stale_banner.setText(self._tr("StaleBanner"))
        for idx, tab in enumerate(self._tabs):
            self.tab_widget.setTabText(idx, self._tr(tab.tab_title_key))
            tab.retranslate(self._tr)
        self.advanced_drawer.retranslate(self._tr)
        self.preview_panel.retranslate(self._tr)
        self.scan_btn.setText(self._tr("BtnScanPreview"))
        self.cancel_btn.setText(self._tr("BtnCancelOp"))
        self.header_bar.set_env_status(self.exiftool_path, self._discovered_sources)
        self.rollback_tab.refresh_backup_list(self.project_root, self.photo_root)
        cur = self._current_tab()
        if cur.plan is not None:
            self._render_tab_preview(cur)
        else:
            self._refresh_summary_and_exec_button()
            if not self._worker or not self._worker.isRunning():
                self.status_label.setText(self._tr("StatusIdle"))

    def toggle_language(self) -> None:
        self.lang = "en" if self.lang == "zh" else "zh"
        if not self.no_config:
            config.save_local_config(self.project_root, str(self.photo_root), self.lang)
        self._apply_translations()

    def _initial_async_refresh(self) -> None:
        if self._closing:
            return
        self._refresh_env_and_dbs()
        self.rollback_tab.refresh_backup_list(self.project_root, self.photo_root)

    def _refresh_env_and_dbs(self) -> None:
        self.exiftool_path = exif_bridge.resolve_exiftool_path(self.project_root)
        self.preview_panel.set_exiftool_path(self.exiftool_path)
        self._discovered_sources = ratings_db.discover_software_sources(
            self.photo_root, explicit_catalog=self.advanced_drawer.explicit_catalog()
        )
        if not any(s.locked for s in self._discovered_sources):
            for tab in self._tabs:
                tab.clear_plan_lock_if_stale()
        self.header_bar.set_env_status(self.exiftool_path, self._discovered_sources)
        self._update_lock_and_exec_state()

    def _on_folder_changed(self, new_root: Path) -> None:
        self.photo_root = new_root
        if not self.no_config:
            config.save_local_config(self.project_root, str(self.photo_root), self.lang)
        for tab in self._tabs:
            tab.mark_stale()
        self.rollback_tab.refresh_backup_list(self.project_root, new_root)
        self._refresh_env_and_dbs()

    def _on_catalog_changed(self) -> None:
        self._mark_catalog_tabs_stale()
        self._refresh_env_and_dbs()

    def _mark_catalog_tabs_stale(self) -> None:
        for tab in self._tabs:
            if tab.supports_catalog_lock:
                tab.mark_stale()
        self._update_lock_and_exec_state()

    def _on_tab_options_changed(self, tab: WorkflowTab) -> None:
        tab.mark_stale()
        self._update_lock_and_exec_state()

    def _on_tab_changed(self, _idx: int) -> None:
        tab = self._current_tab()
        self.preview_panel.reset_filters()
        self._sync_exec_btn_style()
        tab.on_activated(self.project_root, self.photo_root)
        self._render_tab_preview(tab)

    def _install_exiftool(self) -> None:
        if sys.platform != "win32":
            QMessageBox.information(self, self._tr("ErrNoExifToolTitle"), self._tr("ErrMacInstallHint"))
            return
        self._run_worker(
            lambda _prog, _cancel: exif_bridge.install_exiftool_windows(self.project_root / "tools"),
            lambda _res: self._refresh_env_and_dbs(),
        )

    def _active_lock_blocked(self) -> bool:
        if self.advanced_drawer.chk_no_catalog.isChecked():
            return False
        cur = self._current_tab()
        return cur.has_plan_lock() or any(s.locked for s in self._discovered_sources)

    def _update_lock_and_exec_state(self) -> None:
        cur = self._current_tab()
        locked = self._active_lock_blocked()
        self.lr_lock_banner.setVisible(locked)
        self.stale_banner.setVisible(cur.stale)
        busy = bool(self._worker and self._worker.isRunning())
        snap = cur.build_preview_snapshot(self._tr)
        can_exec = not busy and not cur.stale and not locked and snap.exec_count > 0
        self.exec_btn.setEnabled(can_exec)

    def _refresh_summary_and_exec_button(self) -> None:
        snap = self._current_tab().build_preview_snapshot(self._tr)
        self.preview_panel.apply_summary(snap)
        self.exec_btn.setText(snap.exec_button_text)
        self._update_lock_and_exec_state()

    def _render_tab_preview(self, tab: WorkflowTab) -> None:
        snap = tab.build_preview_snapshot(self._tr)
        if tab.plan is None:
            self.preview_panel.clear(snap.summary_text)
        else:
            self.preview_panel.render(snap)
        self.exec_btn.setText(snap.exec_button_text)
        self._update_lock_and_exec_state()

    def _set_tab_plan(self, tab: WorkflowTab, plan, start_epoch: int | None = None) -> None:
        tab.set_plan(plan, start_epoch=start_epoch)
        if self._current_tab() is tab:
            self._render_tab_preview(tab)
        else:
            self._update_lock_and_exec_state()
        self.status_label.setText(self._tr("DockPreviewHint"))

    def set_clean_plan(self, plan: CleanupPlan) -> None:
        self._set_tab_plan(self.clean_tab, plan)

    def set_sync_plan(self, plan: SyncPlan) -> None:
        self._set_tab_plan(self.sync_tab, plan)

    def set_rollback_plan(self, plan: RollbackPlan) -> None:
        self._set_tab_plan(self.rollback_tab, plan)

    def _apply_check_change(self, changed: bool) -> None:
        if not changed:
            return
        snap = self._current_tab().build_preview_snapshot(self._tr)
        self.preview_panel.refresh_check_states(snap)
        self.exec_btn.setText(snap.exec_button_text)
        self._update_lock_and_exec_state()

    def _apply_star_rating(self, key: str, stars: int) -> int | None:
        res = self._current_tab().rate_item(key, stars, self.exiftool_path)
        if res is not None:
            self._apply_check_change(True)
            self.status_label.setText(self._tr("StatusRatedItem", Path(key).name, res))
        return res

    def _on_inspect_requested(self, key: str) -> None:
        if not key:
            return
        tab = self._current_tab()
        info = tab.inspect_item(key)
        rate_fn = self._apply_star_rating if tab is self.clean_tab else None
        self.preview_panel.open_lightbox(info, self._tr, self, inspect_resolver=tab.inspect_item, rate_handler=rate_fn)

    def _on_scan_clicked(self) -> None:
        tab = self._current_tab()
        if tab.requires_exiftool and not self.exiftool_path:
            QMessageBox.warning(self, self._tr("ErrNoExifToolTitle"), self._tr("ErrNoExifToolBody"))
            return
        raw_exts = None
        extra = self.advanced_drawer.txt_extra_exts.text().strip()
        if extra:
            raw_exts = platform_paths.normalize_extension_list(
                list(platform_paths.DEFAULT_RAW_EXTENSIONS) + [extra]
            )
        ctx = ScanContext(
            photo_root=self.photo_root,
            project_root=self.project_root,
            exiftool_path=self.exiftool_path,
            explicit_catalog=self.advanced_drawer.explicit_catalog(),
            no_catalog=self.advanced_drawer.chk_no_catalog.isChecked(),
            extra_raw_extensions=raw_exts,
            pair_sibling_dirs=self.advanced_drawer.chk_pair_siblings.isChecked(),
        )
        job = tab.build_scan_job(ctx)
        if job is not None:
            start_epoch = tab.options_epoch
            self._run_worker(job, lambda plan, t=tab, ep=start_epoch: self._set_tab_plan(t, plan, ep), status_key="StatusScanning")

    def _on_exec_clicked(self) -> None:
        tab = self._current_tab()
        if tab.stale or self._active_lock_blocked():
            return
        req = tab.build_execute_request(ExecContext(self.project_root, self.exiftool_path), self._tr)
        if req is None:
            return
        btns = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
        if QMessageBox.question(self, self._tr("ConfirmTitle"), req.confirm_body, btns, QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return

        def _done(res) -> None:
            self.status_label.setText(req.format_done_status(res, self._tr))
            tab.stale = True
            if req.refresh_backups_after:
                self.rollback_tab.refresh_backup_list(self.project_root, self.photo_root)
            self._update_lock_and_exec_state()

        self._run_worker(req.job_fn, _done, status_key="StatusRunning")

    def _run_worker(self, job_fn, on_done, status_key: str = "StatusScanning") -> None:
        if self._worker and self._worker.isRunning():
            return
        self.scan_btn.setEnabled(False)
        self.exec_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.show()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self.status_label.setText(self._tr(status_key))
        w = TaskWorker(job_fn, self)
        self._worker = w
        w.progress.connect(self._on_worker_progress)
        w.succeeded.connect(lambda res: self._on_worker_success(res, on_done))
        w.failed.connect(self._on_worker_failed)
        w.cancelled.connect(self._on_worker_cancelled)
        w.finished.connect(w.deleteLater)
        w.start()

    def _on_worker_progress(self, done: int, total: int) -> None:
        if self._closing:
            return
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(done)
            self.status_label.setText(self._tr("StatusProgressCount", done, total))

    def _finish_worker_ui(self) -> None:
        self._worker = None
        if self._closing:
            return
        self.scan_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.hide()
        self.progress_bar.hide()
        self.progress_bar.setRange(0, 100); self.progress_bar.setValue(0)
        self._update_lock_and_exec_state()

    def _on_worker_success(self, res, on_done) -> None:
        self._finish_worker_ui()
        if not self._closing:
            on_done(res)

    def _on_worker_failed(self, msg: str) -> None:
        self._finish_worker_ui()
        if not self._closing:
            self.status_label.setText(msg)
            QMessageBox.critical(self, self._tr("ErrOpTitle"), msg)

    def _on_worker_cancelled(self) -> None:
        self._finish_worker_ui()
        if not self._closing:
            self.status_label.setText(self._tr("StatusCancelled"))

    def _on_cancel_clicked(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
