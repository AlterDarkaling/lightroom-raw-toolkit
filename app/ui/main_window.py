from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QDate, QPoint, QSize, Qt, QThreadPool, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.core import (
    config,
    exif_bridge,
    i18n,
    logger,
    platform_paths,
    planner_clean,
    planner_rollback,
    planner_sync,
    ratings_db,
)
from app.core.models import (
    CleanupPlan,
    DbSourceStatus,
    RollbackPlan,
    SyncPlan,
    ThumbnailResult,
)
from app.core.thumbnails import ThumbnailLoader
from app.ui import theme
from app.ui.widgets import FolderDropEdit, LightboxDialog
from app.workers import TaskWorker, ThumbSignals, ThumbTask


class MainWindow(QMainWindow):
    """Minimalist cross-platform RAW & JPG preview, culling, sync, and rollback window."""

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
            self.photo_root = platform_paths.get_special_dirs()["pictures"]
            if not self.photo_root.is_dir():
                self.photo_root = self.project_root

        self.exiftool_path: Path | None = exif_bridge.resolve_exiftool_path(self.project_root)
        self.thumb_loader = ThumbnailLoader(self.exiftool_path)
        self.thumb_pool = QThreadPool(self)
        self.thumb_pool.setMaxThreadCount(4)
        self.thumb_signals = ThumbSignals(self)
        self.thumb_signals.ready.connect(self._on_thumb_ready)

        self._worker: TaskWorker | None = None
        self._preview_gen = 0
        self._populating = False
        self._tab_stale: dict[int, bool] = {0: False, 1: False, 2: False}
        self._discovered_sources: list[DbSourceStatus] = []
        self._clean_plan: CleanupPlan | None = None
        self._sync_plan: SyncPlan | None = None
        self._rollback_plan: RollbackPlan | None = None
        self._thumb_items_by_path: dict[str, QListWidgetItem] = {}
        self._thumb_specs: list[tuple[Path, tuple[Path, ...]]] = []
        self._thumb_requested_rows: set[int] = set()

        self._closing = False
        self.resize(1160, 760)
        self._build_ui()
        self._apply_theme()
        self._apply_translations()
        self._render_env_labels()
        gui_app = QGuiApplication.instance()
        if isinstance(gui_app, QGuiApplication):
            hints = gui_app.styleHints()
            if hints is not None and hasattr(hints, "colorSchemeChanged"):
                hints.colorSchemeChanged.connect(self._on_system_color_scheme_changed)
        QTimer.singleShot(0, self._initial_async_refresh)

    @property
    def _stale(self) -> bool:
        return self._tab_stale.get(self.tab_widget.currentIndex(), False)

    def _tr(self, key: str, *args: object) -> str:
        return i18n.t(key, self.lang, *args)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root_lay = QVBoxLayout(central)
        root_lay.setContentsMargins(16, 14, 16, 12)
        root_lay.setSpacing(10)

        # Top folder, theme & utility bar
        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.lbl_folder = QLabel(self)
        self.txt_root = FolderDropEdit(self)
        self.txt_root.setText(str(self.photo_root))
        self.txt_root.folderDropped.connect(self._on_folder_changed)
        self.txt_root.editingFinished.connect(self._on_folder_text_edited)
        self.btn_browse = QPushButton(self)
        self.btn_browse.clicked.connect(self._browse_root)
        self.btn_refresh_db = QPushButton(self)
        self.btn_refresh_db.clicked.connect(self._refresh_env_and_dbs)
        self.btn_install_et = QPushButton(self)
        self.btn_install_et.clicked.connect(self._install_exiftool)

        self.cmb_theme_mode = QComboBox(self)
        self.cmb_theme_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_theme_mode.setMinimumContentsLength(8)
        self.cmb_theme_mode.setMinimumWidth(118)
        self.cmb_theme_mode.setMaximumWidth(148)
        for m_key in theme.THEME_MODES:
            self.cmb_theme_mode.addItem("", m_key)
        idx_mode = max(0, self.cmb_theme_mode.findData(self.theme_mode))
        self.cmb_theme_mode.setCurrentIndex(idx_mode)
        self.cmb_theme_mode.currentIndexChanged.connect(self._on_theme_changed)

        self.cmb_theme_accent = QComboBox(self)
        self.cmb_theme_accent.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_theme_accent.setMinimumContentsLength(8)
        self.cmb_theme_accent.setMinimumWidth(122)
        self.cmb_theme_accent.setMaximumWidth(152)
        for a_key in theme.ACCENT_PRESETS:
            self.cmb_theme_accent.addItem("", a_key)
        idx_acc = max(0, self.cmb_theme_accent.findData(self.theme_accent))
        self.cmb_theme_accent.setCurrentIndex(idx_acc)
        self.cmb_theme_accent.currentIndexChanged.connect(self._on_theme_changed)

        self.btn_lang = QPushButton(self)
        self.btn_lang.clicked.connect(self.toggle_language)

        top_row.addWidget(self.lbl_folder)
        top_row.addWidget(self.txt_root, stretch=1)
        top_row.addWidget(self.btn_browse)
        top_row.addWidget(self.btn_refresh_db)
        top_row.addWidget(self.btn_install_et)
        top_row.addWidget(self.cmb_theme_mode)
        top_row.addWidget(self.cmb_theme_accent)
        top_row.addWidget(self.btn_lang)
        root_lay.addLayout(top_row)

        info_row = QHBoxLayout()
        info_row.setSpacing(10)
        self.lbl_db_chips = QLabel(self)
        self.lbl_db_chips.setObjectName("DbChips")
        self.lbl_db_chips.setWordWrap(True)
        self.lbl_exif_status = QLabel(self)
        self.lbl_exif_status.setObjectName("ExifStatus")
        info_row.addWidget(self.lbl_db_chips, stretch=1)
        info_row.addWidget(self.lbl_exif_status)
        root_lay.addLayout(info_row)

        # Alert banners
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

        # Main workspace split (left controls | right preview)
        main_split = QSplitter(Qt.Orientation.Horizontal, self)
        root_lay.addWidget(main_split, stretch=1)

        left_pane = QWidget(self)
        left_pane.setMinimumWidth(310)
        left_pane.setMaximumWidth(390)
        left_lay = QVBoxLayout(left_pane)
        left_lay.setContentsMargins(0, 0, 6, 0)
        left_lay.setSpacing(8)

        self.tab_widget = QTabWidget(self)
        left_lay.addWidget(self.tab_widget)

        # Tab 1: Clean RAW
        clean_tab = QWidget()
        clean_lay = QVBoxLayout(clean_tab)
        self.grp_clean = QGroupBox(clean_tab)
        clean_grp_lay = QVBoxLayout(self.grp_clean)

        self.clean_mode_group = QButtonGroup(self)
        self.rad_clean_date = QRadioButton(self.grp_clean)
        self.rad_clean_recent = QRadioButton(self.grp_clean)
        self.rad_clean_date.setChecked(True)
        self.clean_mode_group.addButton(self.rad_clean_date)
        self.clean_mode_group.addButton(self.rad_clean_recent)

        date_row = QHBoxLayout()
        self.date_clean_cutoff = QDateEdit(self.grp_clean)
        self.date_clean_cutoff.setCalendarPopup(True)
        self.date_clean_cutoff.setDisplayFormat("yyyy-MM-dd")
        self.date_clean_cutoff.setDate(QDate.currentDate().addDays(-30))
        date_row.addWidget(self.rad_clean_date)
        date_row.addWidget(self.date_clean_cutoff)
        clean_grp_lay.addLayout(date_row)

        rec_row = QHBoxLayout()
        self.spin_clean_days = QSpinBox(self.grp_clean)
        self.spin_clean_days.setRange(1, 3650)
        self.spin_clean_days.setValue(90)
        rec_row.addWidget(self.rad_clean_recent)
        rec_row.addWidget(self.spin_clean_days)
        clean_grp_lay.addLayout(rec_row)

        self.chk_clean_use_file_date = QCheckBox(self.grp_clean)
        self.chk_clean_raw_only = QCheckBox(self.grp_clean)
        clean_grp_lay.addWidget(self.chk_clean_use_file_date)
        clean_grp_lay.addWidget(self.chk_clean_raw_only)
        clean_lay.addWidget(self.grp_clean)
        clean_lay.addStretch(1)
        self.tab_widget.addTab(clean_tab, "")

        # Tab 2: Sync Ratings to JPG
        sync_tab = QWidget()
        sync_lay = QVBoxLayout(sync_tab)
        self.grp_sync = QGroupBox(sync_tab)
        sync_grp_lay = QVBoxLayout(self.grp_sync)

        self.sync_mode_group = QButtonGroup(self)
        self.rad_sync_jpg = QRadioButton(self.grp_sync)
        self.rad_sync_sidecar = QRadioButton(self.grp_sync)
        self.rad_sync_jpg.setChecked(True)
        self.sync_mode_group.addButton(self.rad_sync_jpg)
        self.sync_mode_group.addButton(self.rad_sync_sidecar)
        sync_grp_lay.addWidget(self.rad_sync_jpg)
        sync_grp_lay.addWidget(self.rad_sync_sidecar)

        self.sync_scope_group = QButtonGroup(self)
        self.rad_sync_all = QRadioButton(self.grp_sync)
        self.rad_sync_recent = QRadioButton(self.grp_sync)
        self.rad_sync_sub = QRadioButton(self.grp_sync)
        self.rad_sync_all.setChecked(True)
        self.sync_scope_group.addButton(self.rad_sync_all)
        self.sync_scope_group.addButton(self.rad_sync_recent)
        self.sync_scope_group.addButton(self.rad_sync_sub)
        sync_grp_lay.addWidget(self.rad_sync_all)

        srec_row = QHBoxLayout()
        self.spin_sync_days = QSpinBox(self.grp_sync)
        self.spin_sync_days.setRange(1, 3650)
        self.spin_sync_days.setValue(30)
        srec_row.addWidget(self.rad_sync_recent)
        srec_row.addWidget(self.spin_sync_days)
        sync_grp_lay.addLayout(srec_row)

        ssub_row = QHBoxLayout()
        self.txt_sync_sub = QLineEdit(self.grp_sync)
        self.txt_sync_sub.setPlaceholderText("2026-11-22")
        ssub_row.addWidget(self.rad_sync_sub)
        ssub_row.addWidget(self.txt_sync_sub)
        sync_grp_lay.addLayout(ssub_row)

        self.cmb_sync_source = QComboBox(self.grp_sync)
        self.cmb_sync_source.addItem("", "auto")
        self.cmb_sync_source.addItem("", "db")
        self.cmb_sync_source.addItem("", "files")
        sync_grp_lay.addWidget(self.cmb_sync_source)

        sync_lay.addWidget(self.grp_sync)
        sync_lay.addStretch(1)
        self.tab_widget.addTab(sync_tab, "")

        # Tab 3: Rollback Backups
        rb_tab = QWidget()
        rb_lay = QVBoxLayout(rb_tab)
        self.lbl_rb_list = QLabel(rb_tab)
        self.list_backups = QListWidget(rb_tab)
        self.list_backups.currentRowChanged.connect(self._mark_stale)
        rb_lay.addWidget(self.lbl_rb_list)
        rb_lay.addWidget(self.list_backups, stretch=1)

        rb_tgt_row = QHBoxLayout()
        self.lbl_rb_target = QLabel(rb_tab)
        self.txt_rb_target = QLineEdit(rb_tab)
        self.btn_rb_target = QPushButton("...", rb_tab)
        self.btn_rb_target.setFixedWidth(36)
        self.btn_rb_target.clicked.connect(self._browse_rb_target)
        rb_tgt_row.addWidget(self.lbl_rb_target)
        rb_tgt_row.addWidget(self.txt_rb_target, stretch=1)
        rb_tgt_row.addWidget(self.btn_rb_target)
        rb_lay.addLayout(rb_tgt_row)

        self.chk_rb_remove_after = QCheckBox(rb_tab)
        rb_lay.addWidget(self.chk_rb_remove_after)
        self.tab_widget.addTab(rb_tab, "")

        # Safe Compatibility / Advanced Drawer (collapsed by default)
        self.btn_adv_toggle = QPushButton(self)
        self.btn_adv_toggle.setObjectName("AdvToggleBtn")
        self.btn_adv_toggle.setCheckable(True)
        self.btn_adv_toggle.toggled.connect(self._on_adv_toggled)
        left_lay.addWidget(self.btn_adv_toggle)

        self.adv_box = QWidget(self)
        adv_form = QFormLayout(self.adv_box)
        adv_form.setContentsMargins(6, 4, 6, 4)

        cat_row = QHBoxLayout()
        self.txt_catalog_path = QLineEdit(self.adv_box)
        self.btn_catalog_browse = QPushButton("...", self.adv_box)
        self.btn_catalog_browse.setFixedWidth(32)
        self.btn_catalog_browse.clicked.connect(self._browse_catalog)
        self.btn_catalog_clear = QPushButton(self.adv_box)
        self.btn_catalog_clear.clicked.connect(lambda: self.txt_catalog_path.setText(""))
        cat_row.addWidget(self.txt_catalog_path, stretch=1)
        cat_row.addWidget(self.btn_catalog_browse)
        cat_row.addWidget(self.btn_catalog_clear)
        self.lbl_adv_catalog = QLabel(self.adv_box)
        adv_form.addRow(self.lbl_adv_catalog, cat_row)

        self.chk_no_catalog = QCheckBox(self.adv_box)
        adv_form.addRow("", self.chk_no_catalog)

        self.lbl_adv_exts = QLabel(self.adv_box)
        self.txt_extra_exts = QLineEdit(self.adv_box)
        adv_form.addRow(self.lbl_adv_exts, self.txt_extra_exts)
        self.adv_box.hide()
        left_lay.addWidget(self.adv_box)

        # Scan & Cancel buttons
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

        # Right Preview Panel
        right_pane = QWidget(self)
        right_lay = QVBoxLayout(right_pane)
        right_lay.setContentsMargins(6, 0, 0, 0)
        right_lay.setSpacing(6)

        self.summary_label = QLabel(self)
        self.summary_label.setObjectName("SummaryCard")
        self.summary_label.setWordWrap(True)
        right_lay.addWidget(self.summary_label)

        self.warnings_label = QLabel(self)
        self.warnings_label.setObjectName("WarningsBanner")
        self.warnings_label.setWordWrap(True)
        self.warnings_label.hide()
        right_lay.addWidget(self.warnings_label)

        preview_split = QSplitter(Qt.Orientation.Vertical, right_pane)
        right_lay.addWidget(preview_split, stretch=1)

        self.folder_table = QTableWidget(0, 5, self)
        self.folder_table.setAlternatingRowColors(True)
        self.folder_table.verticalHeader().setVisible(False)
        self.folder_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.folder_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.folder_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.folder_table.itemChanged.connect(self._on_folder_item_changed)
        preview_split.addWidget(self.folder_table)

        bottom_wrap = QWidget(self)
        bottom_lay = QVBoxLayout(bottom_wrap)
        bottom_lay.setContentsMargins(0, 4, 0, 0)
        bottom_lay.setSpacing(6)

        view_bar = QHBoxLayout()
        view_bar.setSpacing(0)
        self.btn_view_grid = QPushButton(self)
        self.btn_view_grid.setObjectName("ViewGridBtn")
        self.btn_view_grid.setCheckable(True)
        self.btn_view_grid.setChecked(True)
        self.btn_view_list = QPushButton(self)
        self.btn_view_list.setObjectName("ViewListBtn")
        self.btn_view_list.setCheckable(True)
        self.btn_view_grid.clicked.connect(lambda: self._switch_preview_mode(0))
        self.btn_view_list.clicked.connect(lambda: self._switch_preview_mode(1))

        self.btn_select_all = QPushButton(self)
        self.btn_unselect_all = QPushButton(self)
        self.btn_select_all.clicked.connect(lambda: self._set_all_checked(True))
        self.btn_unselect_all.clicked.connect(lambda: self._set_all_checked(False))

        view_bar.addWidget(self.btn_view_grid)
        view_bar.addWidget(self.btn_view_list)
        view_bar.addStretch(1)
        view_bar.addWidget(self.btn_select_all)
        view_bar.addSpacing(6)
        view_bar.addWidget(self.btn_unselect_all)
        bottom_lay.addLayout(view_bar)

        self.preview_stack = QStackedWidget(self)
        self.thumb_list = QListWidget(self)
        self.thumb_list.setObjectName("ThumbGrid")
        self.thumb_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumb_list.setIconSize(QSize(164, 164))
        self.thumb_list.setGridSize(QSize(196, 214))
        self.thumb_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.thumb_list.setWordWrap(True)
        self.thumb_list.itemChanged.connect(self._on_thumb_item_changed)
        self.thumb_list.itemDoubleClicked.connect(self._on_thumb_double_clicked)
        self.thumb_list.verticalScrollBar().valueChanged.connect(lambda _v: self._enqueue_visible_thumbs())
        self.thumb_list.verticalScrollBar().rangeChanged.connect(lambda _a, _b: self._enqueue_visible_thumbs())

        self.item_table = QTableWidget(0, 4, self)
        self.item_table.setAlternatingRowColors(True)
        self.item_table.verticalHeader().setVisible(False)
        self.item_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.item_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.item_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.item_table.itemChanged.connect(self._on_table_item_changed)
        self.item_table.cellDoubleClicked.connect(self._on_table_double_clicked)

        self.preview_stack.addWidget(self.thumb_list)
        self.preview_stack.addWidget(self.item_table)
        bottom_lay.addWidget(self.preview_stack, stretch=1)
        preview_split.addWidget(bottom_wrap)
        preview_split.setSizes([190, 380])

        main_split.addWidget(right_pane)
        main_split.setSizes([340, 760])

        # Bottom execution & progress footer
        foot_row = QHBoxLayout()
        self.status_label = QLabel(self)
        self.status_label.setObjectName("MutedLabel")
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setFixedWidth(180)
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

        # Wire option changes to per-tab stale marker
        for sig in (
            self.rad_clean_date.toggled,
            self.rad_clean_recent.toggled,
            self.chk_clean_use_file_date.toggled,
            self.chk_clean_raw_only.toggled,
        ):
            sig.connect(lambda _v=None: self._mark_stale((0,)))
        self.date_clean_cutoff.dateChanged.connect(lambda _v: self._mark_stale((0,)))
        self.spin_clean_days.valueChanged.connect(lambda _v: self._mark_stale((0,)))

        for sig in (
            self.rad_sync_jpg.toggled,
            self.rad_sync_sidecar.toggled,
            self.rad_sync_all.toggled,
            self.rad_sync_recent.toggled,
            self.rad_sync_sub.toggled,
        ):
            sig.connect(lambda _v=None: self._mark_stale((1,)))
        self.spin_sync_days.valueChanged.connect(lambda _v: self._mark_stale((1,)))
        self.txt_sync_sub.textChanged.connect(lambda _v: self._mark_stale((1,)))
        self.cmb_sync_source.currentIndexChanged.connect(lambda _v: self._mark_stale((1,)))

        self.txt_rb_target.textChanged.connect(lambda _v: self._mark_stale((2,)))

        self.chk_no_catalog.toggled.connect(lambda _v: self._mark_stale((0, 1)))
        self.txt_catalog_path.textChanged.connect(lambda _v: self._mark_stale((0, 1)))
        self.txt_extra_exts.textChanged.connect(lambda _v: self._mark_stale((0,)))
        self.chk_no_catalog.toggled.connect(lambda _v: self._update_lock_and_exec_state())
        self.tab_widget.currentChanged.connect(self._on_tab_changed)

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
        self._preview_gen += 1
        self.thumb_pool.clear()
        self.thumb_pool.waitForDone(2000)
        self.thumb_loader.cleanup()
        super().closeEvent(event)

    def _apply_theme(self, system_polarity: str | None = None) -> None:
        spec, qss = theme.build_theme(
            self.theme_mode, self.theme_accent, system_polarity=system_polarity
        )
        self.effective_polarity = spec.polarity
        self.setStyleSheet(qss)
        self._refresh_accent_icons()
        st = self.lbl_exif_status.style()
        if st is not None:
            st.unpolish(self.lbl_exif_status)
            st.polish(self.lbl_exif_status)

    def _refresh_accent_icons(self) -> None:
        for i in range(self.cmb_theme_accent.count()):
            a_key = str(self.cmb_theme_accent.itemData(i))
            self.cmb_theme_accent.setItemIcon(
                i, theme.make_accent_swatch_icon(a_key, self.effective_polarity)
            )

    def _on_theme_changed(self, *_args) -> None:
        self.theme_mode = str(self.cmb_theme_mode.currentData() or "auto")
        self.theme_accent = str(self.cmb_theme_accent.currentData() or "mono")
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
        sys_pol = theme.polarity_from_qt_scheme(scheme)
        self._apply_theme(system_polarity=sys_pol)

    def _apply_translations(self) -> None:
        self.setWindowTitle(self._tr("AppTitle"))
        self.lbl_folder.setText(self._tr("FolderLabel"))
        self.txt_root.setPlaceholderText(self._tr("FolderPlaceholder"))
        self.btn_browse.setText(self._tr("BtnBrowse"))
        self.btn_refresh_db.setText(self._tr("BtnRefreshDb"))
        self.btn_install_et.setText(self._tr("BtnInstallExif"))
        self.btn_lang.setText(self._tr("BtnSwitchLang"))

        mode_labels = {"auto": "ThemeAuto", "light": "ThemeLight", "dark": "ThemeDark"}
        for i in range(self.cmb_theme_mode.count()):
            mk = str(self.cmb_theme_mode.itemData(i))
            self.cmb_theme_mode.setItemText(i, self._tr(mode_labels.get(mk, "ThemeAuto")))
        for i in range(self.cmb_theme_accent.count()):
            ak = str(self.cmb_theme_accent.itemData(i))
            i18n_key = theme.ACCENT_PRESETS.get(ak, {}).get("i18n", "AccentMono")
            self.cmb_theme_accent.setItemText(i, self._tr(i18n_key))
        self._refresh_accent_icons()

        self.lr_lock_banner.setText(self._tr("LrLockBanner"))
        self.stale_banner.setText(self._tr("StaleBanner"))

        self.tab_widget.setTabText(0, self._tr("TabClean"))
        self.tab_widget.setTabText(1, self._tr("TabSync"))
        self.tab_widget.setTabText(2, self._tr("TabRollback"))

        self.grp_clean.setTitle(self._tr("CleanRuleGroup"))
        self.rad_clean_date.setText(self._tr("CleanModeBeforeDate"))
        self.rad_clean_recent.setText(self._tr("CleanModeRecentDays"))
        self.chk_clean_use_file_date.setText(self._tr("CleanUseFileDate"))
        self.chk_clean_raw_only.setText(self._tr("CleanDeleteRawOnly"))

        self.grp_sync.setTitle(self._tr("SyncModeGroup"))
        self.rad_sync_jpg.setText(self._tr("SyncWriteJpg"))
        self.rad_sync_sidecar.setText(self._tr("SyncWriteSidecar"))
        self.rad_sync_all.setText(self._tr("SyncScopeAll"))
        self.rad_sync_recent.setText(self._tr("SyncScopeRecent"))
        self.rad_sync_sub.setText(self._tr("SyncScopeSubfolder"))
        self.cmb_sync_source.setItemText(0, self._tr("SyncSourceAuto"))
        self.cmb_sync_source.setItemText(1, self._tr("SyncSourceDb"))
        self.cmb_sync_source.setItemText(2, self._tr("SyncSourceFiles"))

        self.lbl_rb_list.setText(self._tr("RbListLabel"))
        self.lbl_rb_target.setText(self._tr("RbTargetOverride"))
        self.txt_rb_target.setPlaceholderText(self._tr("RbTargetPlaceholder"))
        self.chk_rb_remove_after.setText(self._tr("RbRemoveAfter"))

        self.btn_adv_toggle.setText(
            self._tr("AdvToggleHide") if self.btn_adv_toggle.isChecked() else self._tr("AdvToggleShow")
        )
        self.lbl_adv_catalog.setText(self._tr("AdvCatalogPath"))
        self.txt_catalog_path.setPlaceholderText(self._tr("AdvCatalogPlaceholder"))
        self.btn_catalog_clear.setText(self._tr("AdvClearCatalog"))
        self.chk_no_catalog.setText(self._tr("AdvNoCatalog"))
        self.lbl_adv_exts.setText(self._tr("AdvExtraExts"))
        self.txt_extra_exts.setPlaceholderText(self._tr("AdvExtraExtsPlaceholder"))

        self.scan_btn.setText(self._tr("BtnScanPreview"))
        self.cancel_btn.setText(self._tr("BtnCancelOp"))
        self.btn_view_grid.setText(self._tr("ViewGrid"))
        self.btn_view_list.setText(self._tr("ViewList"))
        self.btn_select_all.setText(self._tr("BtnSelectAll"))
        self.btn_unselect_all.setText(self._tr("BtnUnselectAll"))

        self.folder_table.setHorizontalHeaderLabels([
            self._tr("ColFolder"),
            self._tr("ColCheckedDel"),
            self._tr("ColKeep"),
            self._tr("ColSize"),
            self._tr("ColNotes"),
        ])
        self.item_table.setHorizontalHeaderLabels([
            self._tr("ColFile"),
            self._tr("ColSize"),
            self._tr("ColRating"),
            self._tr("ColAction"),
        ])

        self._render_env_labels()
        self._refresh_summary_and_exec_button()
        if not self._worker or not self._worker.isRunning():
            self.status_label.setText(self._tr("StatusIdle"))

    def toggle_language(self) -> None:
        self.lang = "en" if self.lang == "zh" else "zh"
        if not self.no_config:
            config.save_local_config(self.project_root, str(self.photo_root), self.lang)
        self._apply_translations()

    def _on_adv_toggled(self, checked: bool) -> None:
        self.adv_box.setVisible(checked)
        self.btn_adv_toggle.setText(self._tr("AdvToggleHide") if checked else self._tr("AdvToggleShow"))

    def _switch_preview_mode(self, idx: int) -> None:
        self.preview_stack.setCurrentIndex(idx)
        self.btn_view_grid.setChecked(idx == 0)
        self.btn_view_list.setChecked(idx == 1)
        if idx == 0:
            self._enqueue_visible_thumbs()

    def _browse_root(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, self._tr("FolderLabel"), str(self.photo_root))
        if chosen:
            p = Path(chosen)
            self.txt_root.setText(str(p))
            self._on_folder_changed(p)

    def _browse_catalog(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            self._tr("AdvCatalogPath"),
            str(self.photo_root),
            "Catalogs (*.lrcat *.cocatalogdb *.cosessiondb *.luminarneo);;All (*)",
        )
        if chosen:
            self.txt_catalog_path.setText(chosen)
            self._refresh_env_and_dbs()

    def _browse_rb_target(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, self._tr("RbTargetOverride"), str(self.photo_root))
        if chosen:
            self.txt_rb_target.setText(chosen)

    def _on_folder_text_edited(self) -> None:
        raw = self.txt_root.text().strip().strip('"')
        if raw and Path(raw).is_dir() and Path(raw).resolve() != self.photo_root:
            self._on_folder_changed(Path(raw))

    def _on_folder_changed(self, new_root: Path) -> None:
        if not new_root.is_dir():
            return
        self.photo_root = new_root.resolve()
        if not self.no_config:
            config.save_local_config(self.project_root, str(self.photo_root), self.lang)
        self._mark_stale((0, 1, 2))
        self._refresh_env_and_dbs()

    def _on_tab_changed(self, idx: int) -> None:
        self._preview_gen += 1
        self.thumb_pool.clear()
        if idx == 0:
            if self._clean_plan is not None:
                self._populate_clean_views(self._clean_plan)
            else:
                self._clear_preview_views()
        elif idx == 1:
            if self._sync_plan is not None:
                self._populate_sync_views(self._sync_plan)
            else:
                self._clear_preview_views()
        else:
            self._refresh_backup_list()
            if self._rollback_plan is not None:
                self._populate_rollback_views(self._rollback_plan)
            else:
                self._clear_preview_views()

    def _initial_async_refresh(self) -> None:
        if self._closing:
            return
        self._refresh_env_and_dbs()
        self._refresh_backup_list()

    def _refresh_env_and_dbs(self) -> None:
        self.exiftool_path = exif_bridge.resolve_exiftool_path(self.project_root)
        self.thumb_loader.exiftool_path = self.exiftool_path
        cat_txt = self.txt_catalog_path.text().strip()
        exp_cat = Path(cat_txt) if cat_txt else None
        self._discovered_sources = ratings_db.discover_software_sources(
            self.photo_root, explicit_catalog=exp_cat
        )
        disk_locked = any(s.locked for s in self._discovered_sources)
        if not disk_locked:
            if self._clean_plan is not None and self._clean_plan.has_active_lr_lock:
                self._clean_plan.has_active_lr_lock = False
                self._tab_stale[0] = True
            if self._sync_plan is not None and self._sync_plan.has_active_lr_lock:
                self._sync_plan.has_active_lr_lock = False
                self._tab_stale[1] = True
        self._render_env_labels()
        self._update_lock_and_exec_state()

    def _render_env_labels(self) -> None:
        if self.exiftool_path:
            self.lbl_exif_status.setText(self._tr("ExifStatusOk", self.exiftool_path.name))
            self.lbl_exif_status.setToolTip(str(self.exiftool_path))
            self.lbl_exif_status.setProperty("ok", "true")
            self.btn_install_et.hide()
        else:
            self.lbl_exif_status.setText(self._tr("ExifStatusMissing"))
            self.lbl_exif_status.setToolTip("")
            self.lbl_exif_status.setProperty("ok", "false")
            self.btn_install_et.show()
        st = self.lbl_exif_status.style()
        if st is not None:
            st.unpolish(self.lbl_exif_status)
            st.polish(self.lbl_exif_status)

        if not self._discovered_sources:
            self.lbl_db_chips.setText(self._tr("DbChipNone"))
        else:
            chips = []
            for s in self._discovered_sources:
                tag = f"[{s.name}"
                if s.locked:
                    tag += " LOCKED"
                if s.experimental:
                    tag += self._tr("DbChipExperimental")
                tag += "]"
                chips.append(tag)
            self.lbl_db_chips.setText("  ".join(chips))

    def _install_exiftool(self) -> None:
        if sys.platform != "win32":
            QMessageBox.information(self, self._tr("ErrNoExifToolTitle"), self._tr("ErrMacInstallHint"))
            return

        def _job(prog, cancel):
            return exif_bridge.install_exiftool_windows(self.project_root / "tools")

        self._run_worker(_job, self._on_exif_installed)

    def _on_exif_installed(self, res) -> None:
        self._refresh_env_and_dbs()

    def _refresh_backup_list(self) -> None:
        self.list_backups.clear()
        bks = planner_rollback.discover_backups(self.project_root)
        if not bks:
            it = QListWidgetItem(self._tr("RbNoBackups"))
            it.setData(Qt.ItemDataRole.UserRole, None)
            self.list_backups.addItem(it)
            return
        for bk in bks:
            lbl = f"{bk['name']}  ({bk['file_count']} files, {logger.format_size(bk['total_bytes'])})"
            it = QListWidgetItem(lbl)
            it.setData(Qt.ItemDataRole.UserRole, bk["backup_dir"])
            self.list_backups.addItem(it)
        self.list_backups.setCurrentRow(0)

    def _mark_stale(self, tabs: tuple[int, ...] | None = None, *_args) -> None:
        if self._populating:
            return
        target_tabs = tabs if tabs is not None else (self.tab_widget.currentIndex(),)
        for tab in target_tabs:
            has_active = (
                (tab == 0 and self._clean_plan is not None)
                or (tab == 1 and self._sync_plan is not None)
                or (tab == 2 and self._rollback_plan is not None)
            )
            if has_active:
                self._tab_stale[tab] = True
        self._update_lock_and_exec_state()

    def _active_lock_blocked(self) -> bool:
        if self.chk_no_catalog.isChecked():
            return False
        tab = self.tab_widget.currentIndex()
        if tab == 0 and self._clean_plan is not None and self._clean_plan.has_active_lr_lock:
            return True
        if tab == 1 and self._sync_plan is not None and self._sync_plan.has_active_lr_lock:
            return True
        return any(s.locked for s in self._discovered_sources)

    def _update_lock_and_exec_state(self) -> None:
        locked = self._active_lock_blocked()
        self.lr_lock_banner.setVisible(locked)
        self.stale_banner.setVisible(self._stale)

        busy = bool(self._worker and self._worker.isRunning())
        tab = self.tab_widget.currentIndex()
        can_exec = False
        if not busy and not self._stale and not locked:
            if tab == 0 and self._clean_plan is not None and self._clean_plan.checked_target_count > 0:
                can_exec = True
            elif tab == 1 and self._sync_plan is not None and self._sync_plan.checked_write_count > 0:
                can_exec = True
            elif tab == 2 and self._rollback_plan is not None and len(self._rollback_plan.entries) > 0:
                can_exec = True
        self.exec_btn.setEnabled(can_exec)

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

    def _on_scan_clicked(self) -> None:
        tab = self.tab_widget.currentIndex()
        if tab in (0, 1) and not self.exiftool_path:
            QMessageBox.warning(self, self._tr("ErrNoExifToolTitle"), self._tr("ErrNoExifToolBody"))
            return

        cat_txt = self.txt_catalog_path.text().strip()
        exp_cat = Path(cat_txt) if cat_txt else None
        no_cat = self.chk_no_catalog.isChecked()

        if tab == 0:
            raw_exts = None
            extra = self.txt_extra_exts.text().strip()
            if extra:
                raw_exts = platform_paths.normalize_extension_list(
                    list(platform_paths.DEFAULT_RAW_EXTENSIONS) + [extra]
                )
            qd = self.date_clean_cutoff.date()
            before_dt = date(qd.year(), qd.month(), qd.day()) if self.rad_clean_date.isChecked() else None
            keep_days = self.spin_clean_days.value() if self.rad_clean_recent.isChecked() else None
            use_fd = self.chk_clean_use_file_date.isChecked()
            del_ro = self.chk_clean_raw_only.isChecked()
            et = self.exiftool_path
            assert et is not None

            def _scan_clean(prog, cancel):
                return planner_clean.scan_cleanup_plan(
                    root_path=self.photo_root,
                    exiftool_path=et,
                    before_date=before_dt,
                    keep_recent_days=keep_days,
                    use_file_date=use_fd,
                    delete_raw_only=del_ro,
                    raw_extensions=raw_exts,
                    explicit_catalog=exp_cat,
                    no_catalog=no_cat,
                    progress_cb=prog,
                    cancel_flag=cancel,
                )

            self._run_worker(_scan_clean, self.set_clean_plan)

        elif tab == 1:
            sidecar = self.rad_sync_sidecar.isChecked()
            rec_days = self.spin_sync_days.value() if self.rad_sync_recent.isChecked() else None
            sub = self.txt_sync_sub.text().strip() if self.rad_sync_sub.isChecked() else None
            rsrc = str(self.cmb_sync_source.currentData() or "auto")
            et = self.exiftool_path
            assert et is not None

            def _scan_sync(prog, cancel):
                return planner_sync.scan_sync_plan(
                    jpg_root=self.photo_root,
                    exiftool_path=et,
                    recent_days=rec_days,
                    subfolder=sub or None,
                    sidecar_only=sidecar,
                    rating_source=rsrc,
                    explicit_catalog=exp_cat,
                    no_catalog=no_cat,
                    progress_cb=prog,
                    cancel_flag=cancel,
                )

            self._run_worker(_scan_sync, self.set_sync_plan)

        else:
            cur = self.list_backups.currentItem()
            bdir = cur.data(Qt.ItemDataRole.UserRole) if cur else None
            if not bdir:
                return
            tgt_ovr_txt = self.txt_rb_target.text().strip().strip('"')
            tgt_ovr = Path(tgt_ovr_txt) if tgt_ovr_txt else None

            def _scan_rb(prog, cancel):
                return planner_rollback.plan_rollback(Path(bdir), target_root_override=tgt_ovr)

            self._run_worker(_scan_rb, self.set_rollback_plan)

    def set_clean_plan(self, plan: CleanupPlan) -> None:
        self._clean_plan = plan
        self._tab_stale[0] = False
        self._preview_gen += 1
        self.thumb_pool.clear()
        if self.tab_widget.currentIndex() == 0:
            self._populate_clean_views(plan)
        else:
            self._refresh_summary_and_exec_button()
        self.status_label.setText(self._tr("StatusScanDone"))
        self._update_lock_and_exec_state()

    def set_sync_plan(self, plan: SyncPlan) -> None:
        self._sync_plan = plan
        self._tab_stale[1] = False
        self._preview_gen += 1
        self.thumb_pool.clear()
        if self.tab_widget.currentIndex() == 1:
            self._populate_sync_views(plan)
        else:
            self._refresh_summary_and_exec_button()
        self.status_label.setText(self._tr("StatusScanDone"))
        self._update_lock_and_exec_state()

    def set_rollback_plan(self, plan: RollbackPlan) -> None:
        self._rollback_plan = plan
        self._tab_stale[2] = False
        self._preview_gen += 1
        self.thumb_pool.clear()
        if self.tab_widget.currentIndex() == 2:
            self._populate_rollback_views(plan)
        else:
            self._refresh_summary_and_exec_button()
        self.status_label.setText(self._tr("StatusScanDone"))
        self._update_lock_and_exec_state()

    def _clear_preview_views(self) -> None:
        self._populating = True
        self._thumb_items_by_path.clear()
        self._thumb_specs.clear()
        self._thumb_requested_rows.clear()
        self.folder_table.setRowCount(0)
        self.item_table.setRowCount(0)
        self.thumb_list.clear()
        self._populating = False
        self._refresh_summary_and_exec_button()

    def _enqueue_thumb(self, path: Path, companions: tuple[Path, ...]) -> None:
        task = ThumbTask(
            self._preview_gen, self.thumb_loader, path, companions, 160, self.thumb_signals
        )
        self.thumb_pool.start(task)

    def _enqueue_visible_thumbs(self) -> None:
        total = len(self._thumb_specs)
        if total == 0 or self.preview_stack.currentIndex() != 0:
            return
        vp = self.thumb_list.viewport().rect()
        if not self.thumb_list.isVisible() or vp.width() <= 0 or vp.height() <= 0:
            start, end = 0, min(total, 60)
        else:
            sb = self.thumb_list.verticalScrollBar()
            if sb.maximum() > 0 and sb.value() >= max(0, sb.maximum() - 16):
                end = total
                start = max(0, total - 80)
            else:
                top_idx = self.thumb_list.indexAt(vp.topLeft()).row()
                bot_idx = max(
                    self.thumb_list.indexAt(vp.bottomRight()).row(),
                    self.thumb_list.indexAt(QPoint(vp.left() + 20, max(vp.top(), vp.bottom() - 20))).row(),
                )
                if top_idx < 0 and bot_idx < 0:
                    start, end = 0, min(total, 60)
                else:
                    lo = top_idx if top_idx >= 0 else 0
                    hi = bot_idx if bot_idx >= lo else min(total - 1, lo + 48)
                    start = max(0, lo - 12)
                    end = min(total, hi + 24)
        for idx in range(start, end):
            if idx not in self._thumb_requested_rows:
                self._thumb_requested_rows.add(idx)
                path, companions = self._thumb_specs[idx]
                self._enqueue_thumb(path, companions)

    def _on_thumb_ready(self, gen: int, path_str: str, res: ThumbnailResult) -> None:
        if gen != self._preview_gen or not res.ok:
            return
        it = self._thumb_items_by_path.get(path_str)
        if it is None:
            return
        pm = QPixmap()
        if pm.loadFromData(res.image_bytes):
            it.setIcon(QIcon(pm))

    def _populate_clean_views(self, plan: CleanupPlan) -> None:
        self._populating = True
        self._thumb_items_by_path.clear()
        self._thumb_specs.clear()
        self._thumb_requested_rows.clear()
        self.folder_table.setRowCount(0)
        self.item_table.setRowCount(0)
        self.thumb_list.clear()

        try:
            for row, grp in enumerate(plan.groups):
                self.folder_table.insertRow(row)
                c0 = QTableWidgetItem(grp.group_name)
                c0.setFlags(c0.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                c0.setCheckState(Qt.CheckState.Checked if grp.checked else Qt.CheckState.Unchecked)
                c0.setData(Qt.ItemDataRole.UserRole, grp.group_key)
                self.folder_table.setItem(row, 0, c0)
                self.folder_table.setItem(row, 1, QTableWidgetItem(str(grp.checked_target_count)))
                self.folder_table.setItem(
                    row, 2, QTableWidgetItem(str(grp.kept_rated + grp.kept_raw_only + grp.kept_unknown))
                )
                self.folder_table.setItem(row, 3, QTableWidgetItem(logger.format_size(grp.checked_target_bytes)))
                note = "NO-XMP/0-RATED" if grp.has_no_xmp_zero_rated else ""
                self.folder_table.setItem(row, 4, QTableWidgetItem(note))

            for row, it in enumerate(plan.items):
                self.item_table.insertRow(row)
                c0 = QTableWidgetItem(it.raw_path.name)
                c0.setFlags(c0.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                c0.setCheckState(Qt.CheckState.Checked if it.checked else Qt.CheckState.Unchecked)
                c0.setData(Qt.ItemDataRole.UserRole, str(it.raw_path))
                c0.setToolTip(str(it.raw_path))
                self.item_table.setItem(row, 0, c0)
                self.item_table.setItem(row, 1, QTableWidgetItem(logger.format_size(it.size_bytes)))
                self.item_table.setItem(row, 2, QTableWidgetItem("0*"))
                extras = []
                if it.delete_sidecars:
                    extras.append("+xmp")
                if it.acr_path:
                    extras.append("+acr")
                if it.is_raw_only:
                    extras.append("RAW-only")
                self.item_table.setItem(row, 3, QTableWidgetItem(" ".join(extras)))

                li = QListWidgetItem(f"{it.raw_path.name}\n{logger.format_size(it.size_bytes)}")
                li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                li.setCheckState(Qt.CheckState.Checked if it.checked else Qt.CheckState.Unchecked)
                li.setData(Qt.ItemDataRole.UserRole, str(it.raw_path))
                self.thumb_list.addItem(li)
                self._thumb_items_by_path[str(it.raw_path)] = li
                self._thumb_specs.append((it.raw_path, it.companion_images))
        finally:
            self._populating = False
        self._enqueue_visible_thumbs()
        self._refresh_summary_and_exec_button()

    def _populate_sync_views(self, plan: SyncPlan) -> None:
        self._populating = True
        self._thumb_items_by_path.clear()
        self._thumb_specs.clear()
        self._thumb_requested_rows.clear()
        self.folder_table.setRowCount(0)
        self.item_table.setRowCount(0)
        self.thumb_list.clear()

        try:
            for row, (fkey, fs) in enumerate(sorted(plan.folder_stats.items())):
                self.folder_table.insertRow(row)
                c0 = QTableWidgetItem(fkey)
                c0.setFlags(c0.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                folder_items = [it for it in plan.items if it.folder_key == fkey]
                all_chk = bool(folder_items) and all(it.checked for it in folder_items)
                c0.setCheckState(Qt.CheckState.Checked if all_chk else Qt.CheckState.Unchecked)
                c0.setData(Qt.ItemDataRole.UserRole, fkey)
                self.folder_table.setItem(row, 0, c0)
                self.folder_table.setItem(row, 1, QTableWidgetItem(str(fs.new_count + fs.update_count)))
                self.folder_table.setItem(row, 2, QTableWidgetItem(str(fs.skip_same_count)))
                self.folder_table.setItem(row, 3, QTableWidgetItem("-"))
                notes = []
                if fs.conflict_skip_count:
                    notes.append(f"XMP-CONFLICT:{fs.conflict_skip_count}")
                if fs.unreadable_skip_count:
                    notes.append(f"UNREAD:{fs.unreadable_skip_count}")
                self.folder_table.setItem(row, 4, QTableWidgetItem(" ".join(notes)))

            for row, it in enumerate(plan.items):
                self.item_table.insertRow(row)
                c0 = QTableWidgetItem(it.relative_path)
                c0.setFlags(c0.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                c0.setCheckState(Qt.CheckState.Checked if it.checked else Qt.CheckState.Unchecked)
                c0.setData(Qt.ItemDataRole.UserRole, str(it.jpg_path))
                self.item_table.setItem(row, 0, c0)
                self.item_table.setItem(row, 1, QTableWidgetItem(logger.format_size(it.size_bytes)))
                self.item_table.setItem(row, 2, QTableWidgetItem(f"{it.target_rating}*"))
                self.item_table.setItem(row, 3, QTableWidgetItem(it.action))

                li = QListWidgetItem(f"{it.jpg_path.name} ({it.target_rating}*)")
                li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                li.setCheckState(Qt.CheckState.Checked if it.checked else Qt.CheckState.Unchecked)
                li.setData(Qt.ItemDataRole.UserRole, str(it.jpg_path))
                self.thumb_list.addItem(li)
                self._thumb_items_by_path[str(it.jpg_path)] = li
                self._thumb_specs.append((it.jpg_path, ()))
        finally:
            self._populating = False
        self._enqueue_visible_thumbs()
        self._refresh_summary_and_exec_button()

    def _populate_rollback_views(self, plan: RollbackPlan) -> None:
        self._populating = True
        self._thumb_items_by_path.clear()
        self._thumb_specs.clear()
        self._thumb_requested_rows.clear()
        self.folder_table.setRowCount(0)
        self.item_table.setRowCount(0)
        self.thumb_list.clear()

        try:
            for row, ent in enumerate(plan.entries):
                self.item_table.insertRow(row)
                c0 = QTableWidgetItem(ent.relative_path)
                c0.setData(Qt.ItemDataRole.UserRole, str(ent.backup_file))
                self.item_table.setItem(row, 0, c0)
                self.item_table.setItem(row, 1, QTableWidgetItem(logger.format_size(ent.size_bytes)))
                self.item_table.setItem(row, 2, QTableWidgetItem("-"))
                self.item_table.setItem(row, 3, QTableWidgetItem("restore"))

                li = QListWidgetItem(ent.backup_file.name)
                li.setData(Qt.ItemDataRole.UserRole, str(ent.backup_file))
                self.thumb_list.addItem(li)
                self._thumb_items_by_path[str(ent.backup_file)] = li
                self._thumb_specs.append((ent.backup_file, ()))
        finally:
            self._populating = False
        self._enqueue_visible_thumbs()
        self._refresh_summary_and_exec_button()

    def _on_folder_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating or item.column() != 0:
            return
        gkey = item.data(Qt.ItemDataRole.UserRole)
        chk = item.checkState() == Qt.CheckState.Checked
        tab = self.tab_widget.currentIndex()
        if tab == 0 and self._clean_plan is not None:
            planner_clean.set_group_checked(self._clean_plan, str(gkey), chk)
            self._sync_clean_checkbox_views()
        elif tab == 1 and self._sync_plan is not None:
            planner_sync.set_sync_folder_checked(self._sync_plan, str(gkey), chk)
            self._sync_sync_checkbox_views()

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating or item.column() != 0:
            return
        p_str = str(item.data(Qt.ItemDataRole.UserRole) or "")
        chk = item.checkState() == Qt.CheckState.Checked
        self._apply_single_item_check(Path(p_str), chk)

    def _on_thumb_item_changed(self, item: QListWidgetItem) -> None:
        if self._populating:
            return
        p_str = str(item.data(Qt.ItemDataRole.UserRole) or "")
        chk = item.checkState() == Qt.CheckState.Checked
        self._apply_single_item_check(Path(p_str), chk)

    def _apply_single_item_check(self, path: Path, chk: bool) -> None:
        tab = self.tab_widget.currentIndex()
        if tab == 0 and self._clean_plan is not None:
            planner_clean.set_item_checked(self._clean_plan, path, chk)
            self._sync_clean_checkbox_views()
        elif tab == 1 and self._sync_plan is not None:
            planner_sync.set_sync_item_checked(self._sync_plan, path, chk)
            self._sync_sync_checkbox_views()

    def _set_all_checked(self, checked: bool) -> None:
        tab = self.tab_widget.currentIndex()
        if tab == 0 and self._clean_plan is not None:
            for it in self._clean_plan.items:
                it.checked = checked
            planner_clean.recalculate_cleanup_plan(self._clean_plan)
            self._sync_clean_checkbox_views()
        elif tab == 1 and self._sync_plan is not None:
            for it in self._sync_plan.items:
                it.checked = checked
            planner_sync.recalculate_sync_plan(self._sync_plan)
            self._sync_sync_checkbox_views()

    def _sync_clean_checkbox_views(self) -> None:
        plan = self._clean_plan
        if plan is None:
            return
        self._populating = True
        try:
            grp_by_key = {g.group_key: g for g in plan.groups}
            for row in range(self.folder_table.rowCount()):
                c0 = self.folder_table.item(row, 0)
                if not c0:
                    continue
                g = grp_by_key.get(str(c0.data(Qt.ItemDataRole.UserRole)))
                if g:
                    c0.setCheckState(Qt.CheckState.Checked if g.checked else Qt.CheckState.Unchecked)
                    self.folder_table.item(row, 1).setText(str(g.checked_target_count))
                    self.folder_table.item(row, 3).setText(logger.format_size(g.checked_target_bytes))
            by_path = {str(it.raw_path): it for it in plan.items}
            for row in range(self.item_table.rowCount()):
                c0 = self.item_table.item(row, 0)
                if not c0:
                    continue
                p_str = str(c0.data(Qt.ItemDataRole.UserRole))
                it = by_path.get(p_str)
                if it:
                    state = Qt.CheckState.Checked if it.checked else Qt.CheckState.Unchecked
                    c0.setCheckState(state)
                    li = self._thumb_items_by_path.get(p_str)
                    if li:
                        li.setCheckState(state)
        finally:
            self._populating = False
        self._refresh_summary_and_exec_button()

    def _sync_sync_checkbox_views(self) -> None:
        plan = self._sync_plan
        if plan is None:
            return
        self._populating = True
        try:
            for row in range(self.folder_table.rowCount()):
                c0 = self.folder_table.item(row, 0)
                if not c0:
                    continue
                fk = str(c0.data(Qt.ItemDataRole.UserRole))
                fs = plan.folder_stats.get(fk)
                if fs:
                    self.folder_table.item(row, 1).setText(str(fs.new_count + fs.update_count))
                fitems = [it for it in plan.items if it.folder_key == fk]
                c0.setCheckState(
                    Qt.CheckState.Checked if (fitems and all(it.checked for it in fitems)) else Qt.CheckState.Unchecked
                )
            by_path = {str(it.jpg_path): it for it in plan.items}
            for row in range(self.item_table.rowCount()):
                c0 = self.item_table.item(row, 0)
                if not c0:
                    continue
                p_str = str(c0.data(Qt.ItemDataRole.UserRole))
                it = by_path.get(p_str)
                if it:
                    state = Qt.CheckState.Checked if it.checked else Qt.CheckState.Unchecked
                    c0.setCheckState(state)
                    li = self._thumb_items_by_path.get(p_str)
                    if li:
                        li.setCheckState(state)
        finally:
            self._populating = False
        self._refresh_summary_and_exec_button()

    def _refresh_summary_and_exec_button(self) -> None:
        tab = self.tab_widget.currentIndex()
        warns: list[str] = []
        if tab == 0:
            if self._clean_plan is None:
                self.summary_label.setText(self._tr("StatusIdle"))
                self.exec_btn.setText(self._tr("BtnExecClean", 0, "0 B"))
            else:
                p = self._clean_plan
                sz = logger.format_size(p.checked_target_bytes)
                self.summary_label.setText(
                    self._tr(
                        "CleanTargetCount",
                        p.checked_target_count,
                        sz,
                        p.kept_rated,
                        p.kept_raw_only,
                        p.kept_unknown,
                    )
                )
                self.exec_btn.setText(self._tr("BtnExecClean", p.checked_target_count, sz))
                if p.no_xmp_zero_group_count > 0:
                    warns.append(self._tr("WarnNoXmpFolders", p.no_xmp_zero_group_count))
                if p.checked_target_bytes >= 20 * (1024 ** 3):
                    warns.append(self._tr("WarnLargeTrash", sz))
        elif tab == 1:
            if self._sync_plan is None:
                self.summary_label.setText(self._tr("StatusIdle"))
                self.exec_btn.setText(self._tr("BtnExecSync", 0))
            else:
                p = self._sync_plan
                self.summary_label.setText(
                    self._tr(
                        "SyncTargetCount",
                        p.checked_write_count,
                        p.checked_new_count,
                        p.checked_update_count,
                        p.skipped_same_count,
                        p.safety_conflict_count + p.safety_unreadable_count,
                        p.no_rating_count,
                    )
                )
                self.exec_btn.setText(self._tr("BtnExecSync", p.checked_write_count))
                warns.append(self._tr("WarnSidecarNotice") if p.sidecar_only else self._tr("WarnCloudNotice"))
        else:
            if self._rollback_plan is None:
                self.summary_label.setText(self._tr("StatusIdle"))
                self.exec_btn.setText(self._tr("BtnExecRollback", 0))
            else:
                p = self._rollback_plan
                self.summary_label.setText(
                    self._tr(
                        "RbSummaryText",
                        p.backup_dir.name,
                        str(p.target_root),
                        len(p.entries),
                        logger.format_size(p.total_bytes),
                    )
                )
                self.exec_btn.setText(self._tr("BtnExecRollback", len(p.entries)))

        if warns:
            self.warnings_label.setText("\n".join(warns))
            self.warnings_label.show()
        else:
            self.warnings_label.hide()
        self._update_lock_and_exec_state()

    def _on_thumb_double_clicked(self, item: QListWidgetItem) -> None:
        self._open_lightbox(Path(str(item.data(Qt.ItemDataRole.UserRole))))

    def _on_table_double_clicked(self, row: int, _col: int) -> None:
        c0 = self.item_table.item(row, 0)
        if c0:
            self._open_lightbox(Path(str(c0.data(Qt.ItemDataRole.UserRole))))

    def _open_lightbox(self, path: Path) -> None:
        companions: tuple[Path, ...] = ()
        source_txt = ""
        comp_txt = "-"
        if self.tab_widget.currentIndex() == 0 and self._clean_plan:
            match = next((it for it in self._clean_plan.items if it.raw_path == path), None)
            if match:
                companions = match.companion_images
                parts = []
                if match.companion_images:
                    parts.append(", ".join(p.name for p in match.companion_images))
                if match.delete_sidecars:
                    parts.append(", ".join(p.name for p in match.delete_sidecars))
                if match.acr_path:
                    parts.append(match.acr_path.name)
                comp_txt = "; ".join(parts) or "(RAW-only)"
                source_txt = "0-rated"
        elif self.tab_widget.currentIndex() == 1 and self._sync_plan:
            match_s = next((it for it in self._sync_plan.items if it.jpg_path == path), None)
            if match_s:
                source_txt = f"{match_s.target_rating}* ({match_s.action})"

        try:
            st = path.stat()
            sz = logger.format_size(st.st_size)
            mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        except OSError:
            sz, mtime = "-", "-"

        thumb = self.thumb_loader.load_thumbnail(path, companion_paths=companions, max_size=720)
        meta = self._tr("LightboxMeta", str(path), sz, mtime, source_txt or thumb.source, comp_txt)
        dlg = LightboxDialog(self._tr("LightboxTitle"), meta, thumb.image_bytes, parent=self)
        dlg.exec()

    def _on_exec_clicked(self) -> None:
        tab = self.tab_widget.currentIndex()
        if self._stale or self._active_lock_blocked():
            return

        if tab == 0 and self._clean_plan:
            p = self._clean_plan
            sc_cnt = p.checked_sidecar_count
            acr_cnt = p.checked_acr_count
            ans = QMessageBox.question(
                self,
                self._tr("ConfirmTitle"),
                self._tr("ConfirmCleanBody", p.checked_target_count, logger.format_size(p.checked_target_bytes), sc_cnt, acr_cnt),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

            def _exec_clean(prog, cancel):
                return planner_clean.execute_cleanup_plan(p, self.project_root, progress_cb=prog, cancel_flag=cancel)

            def _done_clean(res):
                ok_cnt, fails, logp = res
                self.status_label.setText(self._tr("StatusCleanDone", ok_cnt, len(fails), str(logp or "-")))
                self._tab_stale[0] = True
                self._update_lock_and_exec_state()

            self._run_worker(_exec_clean, _done_clean)

        elif tab == 1 and self._sync_plan:
            p = self._sync_plan
            mode_lbl = self._tr("SyncWriteSidecar") if p.sidecar_only else self._tr("SyncWriteJpg")
            ans = QMessageBox.question(
                self,
                self._tr("ConfirmTitle"),
                self._tr("ConfirmSyncBody", p.checked_write_count, mode_lbl),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            et = self.exiftool_path

            def _exec_sync(prog, cancel):
                return planner_sync.execute_sync_plan(
                    p, self.project_root, exiftool_path=et, progress_cb=prog, cancel_flag=cancel
                )

            def _done_sync(res):
                written, failed, bdir, _ = res
                self.status_label.setText(self._tr("StatusSyncDone", written, failed, str(bdir or "-")))
                self._tab_stale[1] = True
                self._refresh_backup_list()
                self._update_lock_and_exec_state()

            self._run_worker(_exec_sync, _done_sync)

        elif tab == 2 and self._rollback_plan:
            p = self._rollback_plan
            ans = QMessageBox.question(
                self,
                self._tr("ConfirmTitle"),
                self._tr("ConfirmRollbackBody", len(p.entries), logger.format_size(p.total_bytes)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            rm_after = self.chk_rb_remove_after.isChecked()

            def _exec_rb(prog, cancel):
                return planner_rollback.execute_rollback(p, remove_backup_after=rm_after)

            def _done_rb(res):
                restored, fails = res
                self.status_label.setText(self._tr("StatusRollbackDone", restored, len(fails)))
                self._tab_stale[2] = True
                self._refresh_backup_list()
                self._update_lock_and_exec_state()

            self._run_worker(_exec_rb, _done_rb)
