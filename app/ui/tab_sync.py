from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
)

from app.core import logger, planner_sync
from app.core.models import SyncPlan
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


class SyncTab(WorkflowTab):
    """Workflow panel for syncing star ratings into JPGs or XMP sidecars."""

    tab_title_key = "TabSync"
    requires_exiftool = True
    supports_catalog_lock = True

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 8, 6, 6)
        lay.setSpacing(10)

        # Card 1: Write target mode
        card_mode = QFrame(self)
        card_mode.setObjectName("SectionCard")
        mode_lay = QVBoxLayout(card_mode)
        mode_lay.setContentsMargins(12, 10, 12, 10)
        mode_lay.setSpacing(6)

        self.lbl_mode_title = QLabel(card_mode)
        self.lbl_mode_title.setObjectName("SectionTitle")
        mode_lay.addWidget(self.lbl_mode_title)

        self.sync_mode_group = QButtonGroup(self)
        self.rad_sync_jpg = QRadioButton(card_mode)
        self.rad_sync_sidecar = QRadioButton(card_mode)
        self.rad_sync_jpg.setChecked(True)
        self.sync_mode_group.addButton(self.rad_sync_jpg)
        self.sync_mode_group.addButton(self.rad_sync_sidecar)
        mode_lay.addWidget(self.rad_sync_jpg)
        mode_lay.addWidget(self.rad_sync_sidecar)
        lay.addWidget(card_mode)

        # Card 2: Folder scope
        card_scope = QFrame(self)
        card_scope.setObjectName("SectionCard")
        scope_lay = QVBoxLayout(card_scope)
        scope_lay.setContentsMargins(12, 10, 12, 10)
        scope_lay.setSpacing(7)

        self.lbl_scope_title = QLabel(card_scope)
        self.lbl_scope_title.setObjectName("SectionTitle")
        scope_lay.addWidget(self.lbl_scope_title)

        self.sync_scope_group = QButtonGroup(self)
        self.rad_sync_all = QRadioButton(card_scope)
        self.rad_sync_recent = QRadioButton(card_scope)
        self.rad_sync_sub = QRadioButton(card_scope)
        self.rad_sync_all.setChecked(True)
        self.sync_scope_group.addButton(self.rad_sync_all)
        self.sync_scope_group.addButton(self.rad_sync_recent)
        self.sync_scope_group.addButton(self.rad_sync_sub)
        scope_lay.addWidget(self.rad_sync_all)

        srec_row = QHBoxLayout()
        srec_row.setSpacing(8)
        self.spin_sync_days = QSpinBox(card_scope)
        self.spin_sync_days.setRange(1, 3650)
        self.spin_sync_days.setValue(30)
        self.spin_sync_days.setMinimumWidth(92)
        srec_row.addWidget(self.rad_sync_recent, stretch=1)
        srec_row.addWidget(self.spin_sync_days)
        scope_lay.addLayout(srec_row)

        ssub_row = QHBoxLayout()
        ssub_row.setSpacing(8)
        self.txt_sync_sub = QLineEdit(card_scope)
        self.txt_sync_sub.setPlaceholderText("2026-11-22")
        ssub_row.addWidget(self.rad_sync_sub)
        ssub_row.addWidget(self.txt_sync_sub, stretch=1)
        scope_lay.addLayout(ssub_row)
        lay.addWidget(card_scope)

        # Card 3: Rating source
        card_src = QFrame(self)
        card_src.setObjectName("SectionCard")
        src_lay = QVBoxLayout(card_src)
        src_lay.setContentsMargins(12, 10, 12, 10)
        src_lay.setSpacing(6)

        self.lbl_source_title = QLabel(card_src)
        self.lbl_source_title.setObjectName("SectionTitle")
        src_lay.addWidget(self.lbl_source_title)

        self.cmb_sync_source = QComboBox(card_src)
        self.cmb_sync_source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_sync_source.setMinimumContentsLength(12)
        self.cmb_sync_source.addItem("", "auto")
        self.cmb_sync_source.addItem("", "db")
        self.cmb_sync_source.addItem("", "files")
        src_lay.addWidget(self.cmb_sync_source)
        lay.addWidget(card_src)
        lay.addStretch(1)

        for sig in (
            self.rad_sync_jpg.toggled,
            self.rad_sync_sidecar.toggled,
            self.rad_sync_all.toggled,
            self.rad_sync_recent.toggled,
            self.rad_sync_sub.toggled,
            self.spin_sync_days.valueChanged,
            self.txt_sync_sub.textChanged,
            self.cmb_sync_source.currentIndexChanged,
        ):
            sig.connect(lambda *_a: self.optionsChanged.emit())

    def retranslate(self, tr: Callable[..., str]) -> None:
        self.lbl_mode_title.setText(tr("SectionSyncMode"))
        self.lbl_scope_title.setText(tr("SectionSyncScope"))
        self.lbl_source_title.setText(tr("SectionSyncSource"))
        self.rad_sync_jpg.setText(tr("SyncWriteJpg"))
        self.rad_sync_sidecar.setText(tr("SyncWriteSidecar"))
        self.rad_sync_all.setText(tr("SyncScopeAll"))
        self.rad_sync_recent.setText(tr("SyncScopeRecent"))
        self.spin_sync_days.setSuffix(tr("DaysUnit"))
        self.rad_sync_sub.setText(tr("SyncScopeSubfolder"))
        self.cmb_sync_source.setItemText(0, tr("SyncSourceAuto"))
        self.cmb_sync_source.setItemText(1, tr("SyncSourceDb"))
        self.cmb_sync_source.setItemText(2, tr("SyncSourceFiles"))

    def build_scan_job(self, ctx: ScanContext):
        assert ctx.exiftool_path is not None
        sidecar = self.rad_sync_sidecar.isChecked()
        rec_days = self.spin_sync_days.value() if self.rad_sync_recent.isChecked() else None
        sub = self.txt_sync_sub.text().strip() if self.rad_sync_sub.isChecked() else None
        rsrc = str(self.cmb_sync_source.currentData() or "auto")
        et = ctx.exiftool_path

        def _job(prog, cancel):
            return planner_sync.scan_sync_plan(
                jpg_root=ctx.photo_root,
                exiftool_path=et,
                recent_days=rec_days,
                subfolder=sub or None,
                sidecar_only=sidecar,
                rating_source=rsrc,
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
            exec_button_text=tr("BtnExecSync", 0),
            exec_count=0,
        )

    def build_preview_snapshot(self, tr: Callable[..., str]) -> PreviewSnapshot:
        plan: SyncPlan | None = self.plan
        if plan is None:
            return self.build_idle_snapshot(tr)

        groups: list[PreviewGroupRow] = []
        for fkey, fs in sorted(plan.folder_stats.items()):
            folder_items = [it for it in plan.items if it.folder_key == fkey]
            all_chk = bool(folder_items) and all(it.checked for it in folder_items)
            notes = []
            if fs.conflict_skip_count:
                notes.append(f"XMP-CONFLICT:{fs.conflict_skip_count}")
            if fs.unreadable_skip_count:
                notes.append(f"UNREAD:{fs.unreadable_skip_count}")
            groups.append(
                PreviewGroupRow(
                    key=fkey,
                    name=fkey,
                    col_target=str(fs.new_count + fs.update_count),
                    col_keep=str(fs.skip_same_count),
                    col_size="-",
                    col_notes=" ".join(notes),
                    checkable=True,
                    checked=all_chk,
                )
            )

        items = [
            PreviewItemRow(
                key=str(it.jpg_path),
                display_name=it.relative_path,
                thumb_title=f"{it.jpg_path.name} ({it.target_rating}*)",
                size_text=logger.format_size(it.size_bytes),
                rating_text=f"{it.target_rating}*",
                status_text=it.action,
                tooltip=str(it.jpg_path),
                primary_path=it.jpg_path,
                companion_images=(),
                checkable=True,
                checked=it.checked,
            )
            for it in plan.items
        ]

        warns = [tr("WarnSidecarNotice") if plan.sidecar_only else tr("WarnCloudNotice")]
        return PreviewSnapshot(
            groups=groups,
            items=items,
            summary_text=tr(
                "SyncTargetCount",
                plan.checked_write_count,
                plan.checked_new_count,
                plan.checked_update_count,
                plan.skipped_same_count,
                plan.safety_conflict_count + plan.safety_unreadable_count,
                plan.no_rating_count,
            ),
            warnings=warns,
            exec_button_text=tr("BtnExecSync", plan.checked_write_count),
            exec_count=plan.checked_write_count,
        )

    def toggle_group_check(self, group_key: str, checked: bool) -> bool:
        if self.plan is None:
            return False
        planner_sync.set_sync_folder_checked(self.plan, group_key, checked)
        return True

    def toggle_item_check(self, item_key: str, checked: bool) -> bool:
        if self.plan is None:
            return False
        planner_sync.set_sync_item_checked(self.plan, Path(item_key), checked)
        return True

    def set_all_checked(self, checked: bool) -> bool:
        if self.plan is None:
            return False
        for it in self.plan.items:
            it.checked = checked
        planner_sync.recalculate_sync_plan(self.plan)
        return True

    def inspect_item(self, item_key: str) -> LightboxInfo:
        path = Path(item_key)
        if self.plan is not None:
            match_s = next((it for it in self.plan.items if it.jpg_path == path), None)
            if match_s:
                return LightboxInfo(path, (), f"{match_s.target_rating}* ({match_s.action})", "-")
        return LightboxInfo(path, (), "", "-")

    def build_execute_request(
        self, ctx: ExecContext, tr: Callable[..., str]
    ) -> ExecuteRequest | None:
        plan: SyncPlan | None = self.plan
        if plan is None or plan.checked_write_count <= 0:
            return None
        mode_lbl = tr("SyncWriteSidecar") if plan.sidecar_only else tr("SyncWriteJpg")
        confirm = tr("ConfirmSyncBody", plan.checked_write_count, mode_lbl)
        et = ctx.exiftool_path

        def _job(prog, cancel):
            return planner_sync.execute_sync_plan(
                plan, ctx.project_root, exiftool_path=et, progress_cb=prog, cancel_flag=cancel
            )

        def _done_status(res, tr_fn: Callable[..., str]) -> str:
            written, failed, bdir, _ = res
            return tr_fn("StatusSyncDone", written, failed, str(bdir or "-"))

        return ExecuteRequest(confirm, _job, _done_status, refresh_backups_after=True)
