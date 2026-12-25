from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core import exif_bridge, logger, planner_clean, platform_paths
from app.core.models import CleanupPlan
from app.ui.theme import ThemeSpec
from app.ui.widgets import InfoTipBadge, ModernDatePicker, SwitchRow
from app.ui.workflows import (
    ExecContext,
    ExecuteRequest,
    LightboxInfo,
    PreviewGroupRow,
    PreviewItemRow,
    PreviewSnapshot,
    ScanContext,
    WorkflowTab,
)


def _repolish(widget: QWidget) -> None:
    st = widget.style()
    if st is not None:
        st.unpolish(widget)
        st.polish(widget)


class _OptBlock(QFrame):
    """Clickable option card highlighting subtly when its radio mode is active."""

    def __init__(self, on_activate: Callable[[], None], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("OptBlock")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._on_activate = on_activate

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_activate()
        super().mousePressEvent(event)


class CleanTab(WorkflowTab):
    """Workflow panel for previewing and recycling unrated RAW files."""

    tab_title_key = "TabCleanShort"
    requires_exiftool = True
    supports_catalog_lock = True

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(12)

        # Section 1: Time Window with active Option Cards + 4-column preset chip grids
        sec_when = QWidget(self)
        when_lay = QVBoxLayout(sec_when)
        when_lay.setContentsMargins(0, 0, 0, 0)
        when_lay.setSpacing(7)

        self.lbl_when_title = QLabel(sec_when)
        self.lbl_when_title.setObjectName("SectionTitle")
        when_lay.addWidget(self.lbl_when_title)

        self.clean_mode_group = QButtonGroup(self)
        self.rad_clean_date = QRadioButton(self)
        self.rad_clean_recent = QRadioButton(self)
        self.rad_clean_date.setChecked(True)
        self.clean_mode_group.addButton(self.rad_clean_date)
        self.clean_mode_group.addButton(self.rad_clean_recent)

        # OptBlock 1: Cutoff date + 4 presets
        self._block_date = _OptBlock(lambda: self.rad_clean_date.setChecked(True), sec_when)
        b1_lay = QVBoxLayout(self._block_date)
        b1_lay.setContentsMargins(10, 8, 10, 9)
        b1_lay.setSpacing(7)

        b1_lay.addWidget(self.rad_clean_date)
        self.date_clean_cutoff = ModernDatePicker(self._block_date)
        self.date_clean_cutoff.setDate(QDate.currentDate().addDays(-30))
        b1_lay.addWidget(self.date_clean_cutoff)

        preset_grid = QGridLayout()
        preset_grid.setContentsMargins(0, 0, 0, 0)
        preset_grid.setSpacing(5)
        self.date_preset_buttons: dict[int, QPushButton] = {}
        for col, days in enumerate((30, 90, 180, 365)):
            btn = QPushButton(self._block_date)
            btn.setObjectName("ChipBtn")
            btn.setMinimumWidth(0)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, d=days: self._apply_date_preset(d))
            preset_grid.addWidget(btn, 0, col)
            self.date_preset_buttons[days] = btn
        b1_lay.addLayout(preset_grid)
        when_lay.addWidget(self._block_date)

        # OptBlock 2: Keep recent N days + 4 presets
        self._block_recent = _OptBlock(lambda: self.rad_clean_recent.setChecked(True), sec_when)
        b2_lay = QVBoxLayout(self._block_recent)
        b2_lay.setContentsMargins(10, 8, 10, 9)
        b2_lay.setSpacing(7)

        b2_lay.addWidget(self.rad_clean_recent)
        self.spin_clean_days = QSpinBox(self._block_recent)
        self.spin_clean_days.setRange(1, 3650)
        self.spin_clean_days.setValue(90)
        self.spin_clean_days.setMinimumWidth(max(112, self.spin_clean_days.fontMetrics().horizontalAdvance("3650 days") + 42))
        b2_lay.addWidget(self.spin_clean_days)

        recent_grid = QGridLayout()
        recent_grid.setContentsMargins(0, 0, 0, 0)
        recent_grid.setSpacing(5)
        self.recent_preset_buttons: dict[int, QPushButton] = {}
        for col, days in enumerate((7, 30, 90, 180)):
            btn = QPushButton(self._block_recent)
            btn.setObjectName("ChipBtn")
            btn.setMinimumWidth(0)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, d=days: self._apply_recent_preset(d))
            recent_grid.addWidget(btn, 0, col)
            self.recent_preset_buttons[days] = btn
        b2_lay.addLayout(recent_grid)
        when_lay.addWidget(self._block_recent)
        lay.addWidget(sec_when)

        sep = QFrame(self)
        sep.setObjectName("Hairline")
        lay.addWidget(sep)

        # Section 2: Modern macOS/iOS Sliding Switch Rows
        sec_safety = QWidget(self)
        safe_lay = QVBoxLayout(sec_safety)
        safe_lay.setContentsMargins(0, 0, 0, 0)
        safe_lay.setSpacing(6)

        self.lbl_safety_title = QLabel(sec_safety)
        self.lbl_safety_title.setObjectName("SectionTitle")
        safe_lay.addWidget(self.lbl_safety_title)

        self._sw_use_file_date = SwitchRow(sec_safety)
        self._sw_color_labels = SwitchRow(sec_safety)
        self._sw_edited_xmp = SwitchRow(sec_safety)
        self._sw_include_orphan = SwitchRow(sec_safety)
        self._sw_raw_only = SwitchRow(sec_safety)
        self.chk_clean_use_file_date = self._sw_use_file_date.switch
        self.chk_clean_color_labels = self._sw_color_labels.switch
        self.chk_clean_color_labels.setChecked(True)
        self.chk_clean_edited_xmp = self._sw_edited_xmp.switch
        self.chk_clean_edited_xmp.setChecked(True)
        self.chk_clean_include_orphan = self._sw_include_orphan.switch
        self.chk_clean_raw_only = self._sw_raw_only.switch
        safe_lay.addWidget(self._sw_use_file_date)
        safe_lay.addWidget(self._sw_color_labels)
        safe_lay.addWidget(self._sw_edited_xmp)
        safe_lay.addWidget(self._sw_include_orphan)
        safe_lay.addWidget(self._sw_raw_only)

        dest_row = QVBoxLayout()
        dest_row.setContentsMargins(4, 4, 4, 0)
        dest_row.setSpacing(4)
        dest_hdr = QHBoxLayout()
        dest_hdr.setContentsMargins(0, 0, 0, 0)
        dest_hdr.setSpacing(5)
        self.lbl_clean_dest = QLabel(sec_safety)
        self.lbl_clean_dest.setObjectName("MutedLabel")
        self.info_clean_dest = InfoTipBadge(sec_safety)
        dest_hdr.addWidget(self.lbl_clean_dest)
        dest_hdr.addWidget(self.info_clean_dest)
        dest_hdr.addStretch(1)
        self.cmb_clean_dest = QComboBox(sec_safety)
        self.cmb_clean_dest.addItem("", "trash")
        self.cmb_clean_dest.addItem("", "staging")
        dest_row.addLayout(dest_hdr)
        dest_row.addWidget(self.cmb_clean_dest)
        safe_lay.addLayout(dest_row)

        lay.addWidget(sec_safety)
        lay.addStretch(1)

        self._sync_preset_highlights()

        self.date_clean_cutoff.dateChanged.connect(lambda _d: self._on_cutoff_edited())
        self.spin_clean_days.valueChanged.connect(lambda _v: self._on_recent_edited())
        self.rad_clean_date.toggled.connect(lambda _v: self._sync_preset_highlights())
        self.rad_clean_recent.toggled.connect(lambda _v: self._sync_preset_highlights())
        for sig in (
            self.rad_clean_date.toggled,
            self.rad_clean_recent.toggled,
            self.chk_clean_use_file_date.toggled,
            self.chk_clean_color_labels.toggled,
            self.chk_clean_edited_xmp.toggled,
            self.chk_clean_include_orphan.toggled,
            self.chk_clean_raw_only.toggled,
            self.cmb_clean_dest.currentIndexChanged,
            self.date_clean_cutoff.dateChanged,
            self.spin_clean_days.valueChanged,
        ):
            sig.connect(lambda *_a: self.optionsChanged.emit())

    def apply_theme(self, spec: ThemeSpec) -> None:
        self.date_clean_cutoff.apply_theme(spec)
        self._sw_use_file_date.apply_theme(spec)
        self._sw_color_labels.apply_theme(spec)
        self._sw_edited_xmp.apply_theme(spec)
        self._sw_include_orphan.apply_theme(spec)
        self._sw_raw_only.apply_theme(spec)

    def _apply_date_preset(self, days: int) -> None:
        self.rad_clean_date.setChecked(True)
        self.date_clean_cutoff.setDate(QDate.currentDate().addDays(-days))
        self._sync_preset_highlights()

    def _apply_recent_preset(self, days: int) -> None:
        self.rad_clean_recent.setChecked(True)
        self.spin_clean_days.setValue(days)
        self._sync_preset_highlights()

    def _on_cutoff_edited(self) -> None:
        self.rad_clean_date.setChecked(True)
        self._sync_preset_highlights()

    def _on_recent_edited(self) -> None:
        self.rad_clean_recent.setChecked(True)
        self._sync_preset_highlights()

    def _sync_preset_highlights(self) -> None:
        today = QDate.currentDate()
        cur = self.date_clean_cutoff.date()
        is_date_mode = self.rad_clean_date.isChecked()
        is_recent_mode = self.rad_clean_recent.isChecked()

        self._block_date.setProperty("active", "true" if is_date_mode else "false")
        self._block_recent.setProperty("active", "true" if is_recent_mode else "false")
        _repolish(self._block_date)
        _repolish(self._block_recent)

        for days, btn in self.date_preset_buttons.items():
            btn.setChecked(is_date_mode and cur == today.addDays(-days))
        cur_days = self.spin_clean_days.value()
        for days, btn in self.recent_preset_buttons.items():
            btn.setChecked(is_recent_mode and cur_days == days)

    def retranslate(self, tr: Callable[..., str]) -> None:
        self.lbl_when_title.setText(tr("SectionTimeRange"))
        self.lbl_safety_title.setText(tr("SectionSafety"))
        self.rad_clean_date.setText(tr("CleanModeBeforeDate"))
        self.rad_clean_recent.setText(tr("CleanModeRecentDays"))
        sfx = tr("DaysUnit")
        self.spin_clean_days.setSuffix(sfx)
        self.spin_clean_days.setMinimumWidth(
            max(112, self.spin_clean_days.fontMetrics().horizontalAdvance(f"3650{sfx}") + 44)
        )
        self.date_clean_cutoff.retranslate(tr("CalendarToday") == "今天", tr("CalendarToday"))
        self._sw_use_file_date.lbl_title.setText(tr("CleanUseFileDate"))
        self._sw_use_file_date.lbl_sub.setText(tr("CleanUseFileDateSub"))
        self._sw_use_file_date.set_info_tip(tr("InfoTipUseFileDate"))
        self._sw_color_labels.lbl_title.setText(tr("CleanProtectColorLabels"))
        self._sw_color_labels.lbl_sub.setText(tr("CleanProtectColorLabelsSub"))
        self._sw_color_labels.set_info_tip(tr("InfoTipColorLabels"))
        self._sw_edited_xmp.lbl_title.setText(tr("CleanProtectEditedXmp"))
        self._sw_edited_xmp.lbl_sub.setText(tr("CleanProtectEditedXmpSub"))
        self._sw_edited_xmp.set_info_tip(tr("InfoTipEditedXmp"))
        self._sw_include_orphan.lbl_title.setText(tr("CleanIncludeOrphan"))
        self._sw_include_orphan.lbl_sub.setText(tr("CleanIncludeOrphanSub"))
        self._sw_include_orphan.set_info_tip(tr("InfoTipIncludeOrphan"))
        self._sw_raw_only.lbl_title.setText(tr("CleanDeleteRawOnly"))
        self._sw_raw_only.lbl_sub.setText(tr("CleanDeleteRawOnlySub"))
        self._sw_raw_only.set_info_tip(tr("InfoTipDeleteRawOnly"))
        self.lbl_clean_dest.setText(tr("CleanDestLabel"))
        self.info_clean_dest.set_info_text(tr("InfoTipCleanDest"))
        self.cmb_clean_dest.setItemText(0, tr("CleanDestTrash"))
        self.cmb_clean_dest.setItemText(1, tr("CleanDestStaging"))
        preset_keys = {30: "DatePreset30", 90: "DatePreset90", 180: "DatePreset180", 365: "DatePreset365"}
        for days, btn in self.date_preset_buttons.items():
            btn.setText(tr(preset_keys[days]))
        recent_keys = {7: "RecentPreset7", 30: "RecentPreset30", 90: "RecentPreset90", 180: "RecentPreset180"}
        for days, btn in self.recent_preset_buttons.items():
            btn.setText(tr(recent_keys[days]))

    def build_scan_job(self, ctx: ScanContext):
        assert ctx.exiftool_path is not None
        qd = self.date_clean_cutoff.date()
        before_dt = date(qd.year(), qd.month(), qd.day()) if self.rad_clean_date.isChecked() else None
        keep_days = self.spin_clean_days.value() if self.rad_clean_recent.isChecked() else None
        use_fd = self.chk_clean_use_file_date.isChecked()
        prot_lbl = self.chk_clean_color_labels.isChecked()
        prot_edit = self.chk_clean_edited_xmp.isChecked()
        inc_orphan = self.chk_clean_include_orphan.isChecked()
        del_ro = self.chk_clean_raw_only.isChecked()
        dest_mode = str(self.cmb_clean_dest.currentData() or "trash")
        pair_sib = ctx.pair_sibling_dirs
        et = ctx.exiftool_path

        def _job(prog, cancel):
            return planner_clean.scan_cleanup_plan(
                root_path=ctx.photo_root,
                exiftool_path=et,
                before_date=before_dt,
                keep_recent_days=keep_days,
                use_file_date=use_fd,
                delete_raw_only=del_ro,
                include_orphan_raw=inc_orphan,
                protect_color_labels=prot_lbl,
                protect_edited_xmp=prot_edit,
                pair_sibling_dirs=pair_sib,
                cleanup_mode=dest_mode,
                raw_extensions=ctx.extra_raw_extensions,
                explicit_catalog=ctx.explicit_catalog,
                no_catalog=ctx.no_catalog,
                progress_cb=prog,
                cancel_flag=cancel,
            )

        return _job

    def set_plan(self, plan: CleanupPlan | None, start_epoch: int | None = None) -> None:
        super().set_plan(plan, start_epoch=start_epoch)

    def has_plan_lock(self) -> bool:
        return bool(self.plan and self.plan.has_active_lr_lock)

    def clear_plan_lock_if_stale(self) -> None:
        if self.plan and self.plan.has_active_lr_lock:
            self.plan.has_active_lr_lock = False
            self.stale = True

    def toggle_group_check(self, group_key: str, checked: bool) -> bool:
        if not self.plan:
            return False
        planner_clean.set_group_checked(self.plan, group_key, checked)
        return True

    def toggle_item_check(self, raw_path_str: str, checked: bool) -> bool:
        if not self.plan:
            return False
        planner_clean.set_item_checked(self.plan, Path(raw_path_str), checked)
        return True

    def set_all_checked(self, checked: bool) -> bool:
        if not self.plan:
            return False
        for it in self.plan.items:
            if checked and it.star_rating >= 1:
                it.checked = False
            else:
                it.checked = checked
        planner_clean.recalculate_cleanup_plan(self.plan)
        return True

    def item_rating(self, item_key: str) -> int:
        if self.plan:
            for it in self.plan.items:
                if str(it.raw_path) == item_key:
                    return int(it.star_rating)
        return 0

    def rate_item(self, item_key: str, stars: int, exiftool_path: Path | None) -> int | None:
        if not self.plan:
            return None
        p = Path(item_key)
        try:
            exif_bridge.write_raw_xmp_rating(p, stars, exiftool_path=exiftool_path)
        except Exception:
            return None
        planner_clean.apply_item_star_rating(self.plan, p, stars)
        return max(0, min(5, int(stars)))

    def inspect_item(self, raw_path_str: str) -> LightboxInfo:
        if self.plan:
            for it in self.plan.items:
                if str(it.raw_path) == raw_path_str:
                    comp_names = [p.name for p in it.companion_images] + [p.name for p in it.delete_sidecars]
                    return LightboxInfo(
                        path=it.raw_path,
                        companions=it.companion_images,
                        source_text=it.extension,
                        companions_text=", ".join(comp_names) if comp_names else "-",
                    )
        p = Path(raw_path_str)
        return LightboxInfo(path=p, companions=(), source_text="", companions_text="-")

    def build_preview_snapshot(self, tr: Callable[..., str]) -> PreviewSnapshot:
        plan: CleanupPlan | None = self.plan
        if plan is None:
            return PreviewSnapshot(
                groups=[],
                items=[],
                summary_text=tr("StatusIdle"),
                warnings=[],
                exec_button_text=tr("BtnExecClean", 0, "0 B"),
                exec_count=0,
            )

        sum_key = "CleanTargetCountStaging" if plan.cleanup_mode == "staging" else "CleanTargetCount"
        summary = tr(
            sum_key,
            plan.checked_target_count,
            logger.format_size(plan.checked_target_bytes),
            plan.kept_rated,
            plan.kept_raw_only,
            plan.kept_unknown,
        )
        warnings: list[str] = []
        no_xmp_cnt = sum(1 for g in plan.groups if g.checked_target_count > 0 and g.xmp_count == 0 and g.kept_rated == 0)
        if no_xmp_cnt:
            warnings.append(tr("WarnNoXmpFolders", no_xmp_cnt))
        if plan.kept_orphan_raw > 0 and not plan.include_orphan_raw and not plan.delete_raw_only:
            warnings.append(tr("WarnOrphanHint", plan.kept_orphan_raw))
        if plan.cleanup_mode == "trash" and platform_paths.is_network_or_unc_path(plan.root_path):
            warnings.append(tr("WarnNetworkTrash"))
        if plan.cleanup_mode == "trash" and plan.checked_target_bytes >= 20 * 1024 ** 3:
            warnings.append(tr("WarnLargeTrash", logger.format_size(plan.checked_target_bytes)))

        groups = [
            PreviewGroupRow(
                key=g.group_key,
                name=g.group_name,
                checked=g.checked_target_count > 0,
                checkable=True,
                col_target=str(g.checked_target_count),
                col_keep=str(g.kept_rated + g.kept_raw_only + g.kept_unknown),
                col_size=logger.format_size(g.checked_target_bytes),
                col_notes="NO-XMP" if (g.xmp_count == 0 and g.kept_rated == 0) else "",
            )
            for g in plan.groups
            if g.items
        ]

        items = [
            PreviewItemRow(
                key=str(it.raw_path),
                display_name=it.raw_path.name,
                thumb_title=f"{it.raw_path.name}\n{logger.format_size(it.size_bytes)}",
                primary_path=it.raw_path,
                companion_images=it.companion_images,
                checked=it.checked,
                checkable=(it.star_rating < 1),
                size_text=logger.format_size(it.size_bytes),
                rating_text=f"★{it.star_rating}" if it.star_rating >= 1 else "0*",
                status_text=tr("BadgeOrphan") if it.is_orphan_raw else ("RAW-only" if it.is_raw_only else ("+xmp" if it.delete_sidecars else "")),
                tooltip=str(it.raw_path),
                group_key=it.group_key,
                size_bytes=it.size_bytes,
                badge_text=(f"★{it.star_rating}" if it.star_rating >= 1 else (tr("BadgeOrphan") if it.is_orphan_raw else "")),
                badge_kind=("star" if it.star_rating >= 1 else ("warn" if it.is_orphan_raw else "")),
                is_orphan=it.is_orphan_raw,
                star_rating=it.star_rating,
            )
            for it in plan.items
        ]
        btn_key = "BtnExecCleanStaging" if plan.cleanup_mode == "staging" else "BtnExecClean"
        return PreviewSnapshot(
            groups=groups,
            items=items,
            summary_text=summary,
            exec_button_text=tr(btn_key, plan.checked_target_count, logger.format_size(plan.checked_target_bytes)),
            exec_count=plan.checked_target_count,
            warnings=warnings,
        )

    def build_execute_request(self, ctx: ExecContext, tr: Callable[..., str]) -> ExecuteRequest | None:
        plan: CleanupPlan | None = self.plan
        if plan is None or plan.checked_target_count <= 0:
            return None
        targets = [it for it in plan.items if it.checked]
        xmp_c = sum(len(it.delete_sidecars) for it in targets)
        acr_c = sum(1 for it in targets if it.acr_path is not None)
        is_staging = plan.cleanup_mode == "staging"
        confirm_key = "ConfirmCleanStagingBody" if is_staging else "ConfirmCleanBody"
        status_key = "StatusCleanStagingDone" if is_staging else "StatusCleanDone"
        body = tr(confirm_key, len(targets), logger.format_size(plan.checked_target_bytes), xmp_c, acr_c)

        def _done_status(res, t: Callable[..., str]) -> str:
            ok_raws, fails, log_p = res
            return t(status_key, ok_raws, len(fails), str(log_p or ""))

        return ExecuteRequest(
            confirm_body=body,
            job_fn=lambda prog, cancel: planner_clean.execute_cleanup_plan(
                plan, project_root=ctx.project_root, progress_cb=prog, cancel_flag=cancel
            ),
            format_done_status=_done_status,
            refresh_backups_after=is_staging,
        )
