from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
)

from app.core import logger, planner_clean
from app.core.models import CleanupPlan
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


class CleanTab(WorkflowTab):
    """Workflow panel for previewing and recycling unrated RAW files."""

    tab_title_key = "TabClean"
    requires_exiftool = True
    supports_catalog_lock = True

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 8, 6, 6)
        lay.setSpacing(10)

        # Card 1: Time Window + Quick Date Presets
        card_when = QFrame(self)
        card_when.setObjectName("SectionCard")
        when_lay = QVBoxLayout(card_when)
        when_lay.setContentsMargins(12, 10, 12, 10)
        when_lay.setSpacing(8)

        self.lbl_when_title = QLabel(card_when)
        self.lbl_when_title.setObjectName("SectionTitle")
        when_lay.addWidget(self.lbl_when_title)

        self.clean_mode_group = QButtonGroup(self)
        self.rad_clean_date = QRadioButton(card_when)
        self.rad_clean_recent = QRadioButton(card_when)
        self.rad_clean_date.setChecked(True)
        self.clean_mode_group.addButton(self.rad_clean_date)
        self.clean_mode_group.addButton(self.rad_clean_recent)

        date_row = QHBoxLayout()
        date_row.setSpacing(8)
        self.date_clean_cutoff = QDateEdit(card_when)
        self.date_clean_cutoff.setCalendarPopup(True)
        self.date_clean_cutoff.setDisplayFormat("yyyy-MM-dd")
        self.date_clean_cutoff.setMinimumWidth(142)
        self.date_clean_cutoff.setDate(QDate.currentDate().addDays(-30))
        date_row.addWidget(self.rad_clean_date, stretch=1)
        date_row.addWidget(self.date_clean_cutoff)
        when_lay.addLayout(date_row)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        self.date_preset_buttons: dict[int, QPushButton] = {}
        for days in (30, 90, 180, 365):
            btn = QPushButton(card_when)
            btn.setObjectName("ChipBtn")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c=False, d=days: self._apply_date_preset(d))
            preset_row.addWidget(btn)
            self.date_preset_buttons[days] = btn
        preset_row.addStretch(1)
        when_lay.addLayout(preset_row)

        rec_row = QHBoxLayout()
        rec_row.setSpacing(8)
        self.spin_clean_days = QSpinBox(card_when)
        self.spin_clean_days.setRange(1, 3650)
        self.spin_clean_days.setValue(90)
        self.spin_clean_days.setMinimumWidth(96)
        rec_row.addWidget(self.rad_clean_recent, stretch=1)
        rec_row.addWidget(self.spin_clean_days)
        when_lay.addLayout(rec_row)

        recent_preset_row = QHBoxLayout()
        recent_preset_row.setSpacing(6)
        self.recent_preset_buttons: dict[int, QPushButton] = {}
        for days in (7, 30, 90, 180):
            btn = QPushButton(card_when)
            btn.setObjectName("ChipBtn")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c=False, d=days: self._apply_recent_preset(d))
            recent_preset_row.addWidget(btn)
            self.recent_preset_buttons[days] = btn
        recent_preset_row.addStretch(1)
        when_lay.addLayout(recent_preset_row)
        lay.addWidget(card_when)

        # Card 2: Scope & Safety Flags
        card_safety = QFrame(self)
        card_safety.setObjectName("SectionCard")
        safe_lay = QVBoxLayout(card_safety)
        safe_lay.setContentsMargins(12, 10, 12, 10)
        safe_lay.setSpacing(6)

        self.lbl_safety_title = QLabel(card_safety)
        self.lbl_safety_title.setObjectName("SectionTitle")
        safe_lay.addWidget(self.lbl_safety_title)

        self.chk_clean_use_file_date = QCheckBox(card_safety)
        self.chk_clean_raw_only = QCheckBox(card_safety)
        safe_lay.addWidget(self.chk_clean_use_file_date)
        safe_lay.addWidget(self.chk_clean_raw_only)
        lay.addWidget(card_safety)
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
            self.chk_clean_raw_only.toggled,
            self.date_clean_cutoff.dateChanged,
            self.spin_clean_days.valueChanged,
        ):
            sig.connect(lambda *_a: self.optionsChanged.emit())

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
        for days, btn in self.date_preset_buttons.items():
            btn.setChecked(is_date_mode and cur == today.addDays(-days))
        is_recent_mode = self.rad_clean_recent.isChecked()
        cur_days = self.spin_clean_days.value()
        for days, btn in self.recent_preset_buttons.items():
            btn.setChecked(is_recent_mode and cur_days == days)

    def retranslate(self, tr: Callable[..., str]) -> None:
        self.lbl_when_title.setText(tr("SectionTimeRange"))
        self.lbl_safety_title.setText(tr("SectionSafety"))
        self.rad_clean_date.setText(tr("CleanModeBeforeDate"))
        self.rad_clean_recent.setText(tr("CleanModeRecentDays"))
        self.spin_clean_days.setSuffix(tr("DaysUnit"))
        self.chk_clean_use_file_date.setText(tr("CleanUseFileDate"))
        self.chk_clean_raw_only.setText(tr("CleanDeleteRawOnly"))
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
        del_ro = self.chk_clean_raw_only.isChecked()
        et = ctx.exiftool_path

        def _job(prog, cancel):
            return planner_clean.scan_cleanup_plan(
                root_path=ctx.photo_root,
                exiftool_path=et,
                before_date=before_dt,
                keep_recent_days=keep_days,
                use_file_date=use_fd,
                delete_raw_only=del_ro,
                raw_extensions=ctx.extra_raw_extensions,
                explicit_catalog=ctx.explicit_catalog,
                no_catalog=ctx.no_catalog,
                progress_cb=prog,
                cancel_flag=cancel,
            )

        return _job

    def build_idle_snapshot(self, tr: Callable[..., str]) -> PreviewSnapshot:
        return PreviewSnapshot(
            groups=[],
            items=[],
            summary_text=tr("StatusIdle"),
            warnings=[],
            exec_button_text=tr("BtnExecClean", 0, "0 B"),
            exec_count=0,
        )

    def build_preview_snapshot(self, tr: Callable[..., str]) -> PreviewSnapshot:
        plan: CleanupPlan | None = self.plan
        if plan is None:
            return self.build_idle_snapshot(tr)

        groups = [
            PreviewGroupRow(
                key=grp.group_key,
                name=grp.group_name,
                col_target=str(grp.checked_target_count),
                col_keep=str(grp.kept_rated + grp.kept_raw_only + grp.kept_unknown),
                col_size=logger.format_size(grp.checked_target_bytes),
                col_notes="NO-XMP/0-RATED" if grp.has_no_xmp_zero_rated else "",
                checkable=True,
                checked=grp.checked,
            )
            for grp in plan.groups
        ]

        items: list[PreviewItemRow] = []
        for it in plan.items:
            extras = []
            if it.delete_sidecars:
                extras.append("+xmp")
            if it.acr_path:
                extras.append("+acr")
            if it.is_raw_only:
                extras.append("RAW-only")
            sz = logger.format_size(it.size_bytes)
            items.append(
                PreviewItemRow(
                    key=str(it.raw_path),
                    display_name=it.raw_path.name,
                    thumb_title=f"{it.raw_path.name}\n{sz}",
                    size_text=sz,
                    rating_text="0*",
                    status_text=" ".join(extras),
                    tooltip=str(it.raw_path),
                    primary_path=it.raw_path,
                    companion_images=it.companion_images,
                    checkable=True,
                    checked=it.checked,
                )
            )

        sz_total = logger.format_size(plan.checked_target_bytes)
        warns: list[str] = []
        if plan.no_xmp_zero_group_count > 0:
            warns.append(tr("WarnNoXmpFolders", plan.no_xmp_zero_group_count))
        if plan.checked_target_bytes >= 20 * (1024 ** 3):
            warns.append(tr("WarnLargeTrash", sz_total))

        return PreviewSnapshot(
            groups=groups,
            items=items,
            summary_text=tr(
                "CleanTargetCount",
                plan.checked_target_count,
                sz_total,
                plan.kept_rated,
                plan.kept_raw_only,
                plan.kept_unknown,
            ),
            warnings=warns,
            exec_button_text=tr("BtnExecClean", plan.checked_target_count, sz_total),
            exec_count=plan.checked_target_count,
        )

    def toggle_group_check(self, group_key: str, checked: bool) -> bool:
        if self.plan is None:
            return False
        planner_clean.set_group_checked(self.plan, group_key, checked)
        return True

    def toggle_item_check(self, item_key: str, checked: bool) -> bool:
        if self.plan is None:
            return False
        planner_clean.set_item_checked(self.plan, Path(item_key), checked)
        return True

    def set_all_checked(self, checked: bool) -> bool:
        if self.plan is None:
            return False
        for it in self.plan.items:
            it.checked = checked
        planner_clean.recalculate_cleanup_plan(self.plan)
        return True

    def inspect_item(self, item_key: str) -> LightboxInfo:
        path = Path(item_key)
        if self.plan is not None:
            match = next((it for it in self.plan.items if it.raw_path == path), None)
            if match:
                parts = []
                if match.companion_images:
                    parts.append(", ".join(p.name for p in match.companion_images))
                if match.delete_sidecars:
                    parts.append(", ".join(p.name for p in match.delete_sidecars))
                if match.acr_path:
                    parts.append(match.acr_path.name)
                return LightboxInfo(path, match.companion_images, "0-rated", "; ".join(parts) or "(RAW-only)")
        return LightboxInfo(path, (), "", "-")

    def build_execute_request(
        self, ctx: ExecContext, tr: Callable[..., str]
    ) -> ExecuteRequest | None:
        plan: CleanupPlan | None = self.plan
        if plan is None or plan.checked_target_count <= 0:
            return None
        confirm = tr(
            "ConfirmCleanBody",
            plan.checked_target_count,
            logger.format_size(plan.checked_target_bytes),
            plan.checked_sidecar_count,
            plan.checked_acr_count,
        )

        def _job(prog, cancel):
            return planner_clean.execute_cleanup_plan(
                plan, ctx.project_root, progress_cb=prog, cancel_flag=cancel
            )

        def _done_status(res, tr_fn: Callable[..., str]) -> str:
            ok_cnt, fails, logp = res
            return tr_fn("StatusCleanDone", ok_cnt, len(fails), str(logp or "-"))

        return ExecuteRequest(confirm, _job, _done_status, refresh_backups_after=False)
