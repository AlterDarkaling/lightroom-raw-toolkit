from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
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
from app.ui.workflows import ExecContext, ScanContext, WorkflowTab
from app.workers import TaskWorker


class MainWindow(QMainWindow):
    """Thin coordinator uniting HeaderBar, WorkflowTabs, PreviewPanel, and background workers."""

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
        self.theme_mode = local_cfg.get("ThemeMode", "auto")
        self.theme_accent = local_cfg.get("ThemeAccent", "mono")
        self.effective_polarity = theme.resolve_polarity(self.theme_mode)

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
        self.resize(1160, 760)
        self._build_ui()
        self._apply_theme()
        self._apply_translations()
        self.header_bar.set_env_status(self.exiftool_path, self._discovered_sources)

        gui_app = QGuiApplication.instance()
        if isinstance(gui_app, QGuiApplication):
            hints = gui_app.styleHints()
            if hints is not None and hasattr(hints, "colorSchemeChanged"):
                hints.colorSchemeChanged.connect(self._on_system_color_scheme_changed)
        QTimer.singleShot(0, self._initial_async_refresh)

    def _tr(self, key: str, *args: object) -> str:
        return i18n.t(key, self.lang, *args)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root_lay = QVBoxLayout(central)
        root_lay.setContentsMargins(16, 14, 16, 12)
        root_lay.setSpacing(10)

        self.header_bar = HeaderBar(
            self.photo_root, theme_mode=self.theme_mode, theme_accent=self.theme_accent, parent=self
        )
        self.header_bar.folderChanged.connect(self._on_folder_changed)
        self.header_bar.refreshRequested.connect(self._refresh_env_and_dbs)
        self.header_bar.installExifRequested.connect(self._install_exiftool)
        self.header_bar.themeChanged.connect(self._on_theme_changed)
        self.header_bar.languageToggleRequested.connect(self.toggle_language)
        root_lay.addWidget(self.header_bar)

        self.lr_lock_banner = QLabel(self)
        self.lr_lock_banner.setObjectName("LockBanner")
        self.lr_lock_banner.setWordWrap(True)
        self.lr_lock_banner.hide()
        root_lay.addWidget(self.lr_lock_banner)

        self.stale_banner = QLabel(self)
        self.stale_banner.setObjectName("StaleBanner")
        self.stale_banner.setWordWrap(True)
        self.stale_banner.hide()
        root_lay.addWidget(self.stale_banner)

        main_split = QSplitter(Qt.Orientation.Horizontal, self)
        root_lay.addWidget(main_split, stretch=1)

        # Left control rail
        left_pane = QWidget(self)
        left_pane.setMinimumWidth(374)
        left_pane.setMaximumWidth(430)
        left_lay = QVBoxLayout(left_pane)
        left_lay.setContentsMargins(0, 0, 6, 0)
        left_lay.setSpacing(8)

        self.tab_widget = QTabWidget(self)
        self.tab_widget.setUsesScrollButtons(True)
        self.clean_tab = CleanTab(self)
        self.sync_tab = SyncTab(self)
        self.rollback_tab = RollbackTab(self)
        self._tabs: list[WorkflowTab] = [self.clean_tab, self.sync_tab, self.rollback_tab]
        for tab in self._tabs:
            self.tab_widget.addTab(tab, "")
            tab.optionsChanged.connect(lambda t=tab: self._on_tab_options_changed(t))
        self.tab_widget.currentChanged.connect(self._on_tab_changed)
        left_lay.addWidget(self.tab_widget, stretch=1)

        self.advanced_drawer = AdvancedDrawer(lambda: self.photo_root, parent=self)
        self.advanced_drawer.catalogChanged.connect(self._mark_catalog_tabs_stale)
        self.advanced_drawer.optionsChanged.connect(self._mark_catalog_tabs_stale)
        self.advanced_drawer.noCatalogToggled.connect(lambda _v: self._update_lock_and_exec_state())
        left_lay.addWidget(self.advanced_drawer)

        scan_row = QHBoxLayout()
        self.scan_btn = QPushButton(self)
        self.scan_btn.setObjectName("PrimaryBtn")
        self.scan_btn.clicked.connect(self._on_scan_clicked)
        self.cancel_btn = QPushButton(self)
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        scan_row.addWidget(self.scan_btn, stretch=1)
        scan_row.addWidget(self.cancel_btn)
        left_lay.addLayout(scan_row)
        main_split.addWidget(left_pane)

        # Right preview workbench
        self.preview_panel = PreviewPanel(self.exiftool_path, parent=self)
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
        main_split.addWidget(self.preview_panel)
        main_split.setSizes([378, 762])

        # Bottom status & execute footer
        foot_row = QHBoxLayout()
        self.status_label = QLabel(self)
        self.status_label.setObjectName("MutedLabel")
        self.status_label.setMinimumWidth(160)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setFixedWidth(150)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.exec_btn = QPushButton(self)
        self.exec_btn.setObjectName("DangerBtn")
        self.exec_btn.setEnabled(False)
        self.exec_btn.clicked.connect(self._on_exec_clicked)
        foot_row.addWidget(self.status_label, stretch=1)
        foot_row.addWidget(self.progress_bar)
        foot_row.addWidget(self.exec_btn)
        root_lay.addLayout(foot_row)

    # Concise accessors for callers & UI tests
    @property
    def cmb_theme_mode(self):
        return self.header_bar.cmb_theme_mode

    @property
    def cmb_theme_accent(self):
        return self.header_bar.cmb_theme_accent

    @property
    def item_table(self):
        return self.preview_panel.item_table

    @property
    def thumb_list(self):
        return self.preview_panel.thumb_list

    @property
    def summary_label(self):
        return self.preview_panel.summary_label

    @property
    def chk_clean_raw_only(self):
        return self.clean_tab.chk_clean_raw_only

    @property
    def rad_sync_sidecar(self):
        return self.sync_tab.rad_sync_sidecar

    @property
    def txt_catalog_path(self):
        return self.advanced_drawer.txt_catalog_path

    @property
    def chk_no_catalog(self):
        return self.advanced_drawer.chk_no_catalog

    @property
    def _thumb_requested_rows(self) -> set[int]:
        return self.preview_panel._thumb_requested_rows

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
        spec, qss = theme.build_theme(
            self.theme_mode, self.theme_accent, system_polarity=system_polarity
        )
        self.effective_polarity = spec.polarity
        self.setStyleSheet(qss)
        self.header_bar.refresh_accent_icons(spec.polarity)
        self.preview_panel.apply_theme(spec)
        self.header_bar.set_env_status(self.exiftool_path, self._discovered_sources)

    def _on_theme_changed(self, mode: str, accent: str) -> None:
        self.theme_mode = mode
        self.theme_accent = accent
        if not self.no_config:
            config.save_local_config(
                self.project_root,
                str(self.photo_root),
                self.lang,
                theme_mode=self.theme_mode,
                theme_accent=self.theme_accent,
            )
        self._apply_theme()

    def _on_system_color_scheme_changed(self, scheme: Qt.ColorScheme) -> None:
        if self._closing or self.theme_mode != "auto":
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
        self.rollback_tab.refresh_backup_list(self.project_root)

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
        tab.on_activated(self.project_root)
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

    def _set_tab_plan(self, tab: WorkflowTab, plan) -> None:
        tab.set_plan(plan)
        if self._current_tab() is tab:
            self._render_tab_preview(tab)
        else:
            self._update_lock_and_exec_state()
        self.status_label.setText(self._tr("StatusScanDone"))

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

    def _on_inspect_requested(self, key: str) -> None:
        if not key:
            return
        info = self._current_tab().inspect_item(key)
        self.preview_panel.open_lightbox(info, self._tr, self)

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
        )
        job = tab.build_scan_job(ctx)
        if job is not None:
            self._run_worker(job, lambda plan, t=tab: self._set_tab_plan(t, plan))

    def _on_exec_clicked(self) -> None:
        tab = self._current_tab()
        if tab.stale or self._active_lock_blocked():
            return
        req = tab.build_execute_request(
            ExecContext(self.project_root, self.exiftool_path), self._tr
        )
        if req is None:
            return
        ans = QMessageBox.question(
            self,
            self._tr("ConfirmTitle"),
            req.confirm_body,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        def _done(res) -> None:
            self.status_label.setText(req.format_done_status(res, self._tr))
            tab.stale = True
            if req.refresh_backups_after:
                self.rollback_tab.refresh_backup_list(self.project_root)
            self._update_lock_and_exec_state()

        self._run_worker(req.job_fn, _done)

    def _run_worker(self, job_fn, on_done) -> None:
        if self._worker and self._worker.isRunning():
            return
        self.scan_btn.setEnabled(False)
        self.exec_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress_bar.setRange(0, 0)
        self.status_label.setText(self._tr("StatusScanning"))
        w = TaskWorker(job_fn, self)
        self._worker = w
        w.progress.connect(self._on_worker_progress)
        w.succeeded.connect(lambda res: self._on_worker_success(res, on_done))
        w.failed.connect(self._on_worker_failed)
        w.cancelled.connect(self._on_worker_cancelled)
        w.start()

    def _on_worker_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(done)

    def _finish_worker_ui(self) -> None:
        self.scan_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._update_lock_and_exec_state()

    def _on_worker_success(self, res, on_done) -> None:
        self._finish_worker_ui()
        on_done(res)

    def _on_worker_failed(self, msg: str) -> None:
        self._finish_worker_ui()
        self.status_label.setText(msg)
        QMessageBox.critical(self, self._tr("ErrOpTitle"), msg)

    def _on_worker_cancelled(self) -> None:
        self._finish_worker_ui()
        self.status_label.setText(self._tr("StatusCancelled"))

    def _on_cancel_clicked(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
