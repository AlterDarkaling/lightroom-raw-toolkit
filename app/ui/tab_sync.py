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
    QWidget,
)

from app.core import logger, planner_sync
from app.core.models import SyncPlan
from app.ui.widgets import InfoTipBadge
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

    tab_title_key = "TabSyncShort"
    requires_exiftool = True
    supports_catalog_lock = True

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 6, 2, 4)
        lay.setSpacing(12)

        # Section 1: Write target mode
        sec_mode = QWidget(self)
        mode_lay = QVBoxLayout(sec_mode)
        mode_lay.setContentsMargins(2, 2, 2, 4)
        mode_lay.setSpacing(7)

        self.lbl_mode_title = QLabel(sec_mode)
        self.lbl_mode_title.setObjectName("SectionTitle")
        mode_lay.addWidget(self.lbl_mode_title)

        self.sync_mode_group = QButtonGroup(self)
        self.rad_sync_jpg = QRadioButton(sec_mode)
        self.rad_sync_sidecar = QRadioButton(sec_mode)
        self.rad_sync_jpg.setChecked(True)
        self.sync_mode_group.addButton(self.rad_sync_jpg)
        self.sync_mode_group.addButton(self.rad_sync_sidecar)
        mode_lay.addWidget(self.rad_sync_jpg)
        sc_row = QHBoxLayout()
        sc_row.setContentsMargins(0, 0, 0, 0)
        sc_row.setSpacing(5)
        self.info_sync_sidecar = InfoTipBadge(sec_mode)
        sc_row.addWidget(self.rad_sync_sidecar, stretch=1)
        sc_row.addWidget(self.info_sync_sidecar)
        mode_lay.addLayout(sc_row)
        lay.addWidget(sec_mode)

        sep1 = QFrame(self)
        sep1.setObjectName("Hairline")
        lay.addWidget(sep1)

        # Section 2: Folder scope
        sec_scope = QWidget(self)
        scope_lay = QVBoxLayout(sec_scope)
        scope_lay.setContentsMargins(2, 2, 2, 4)
        scope_lay.setSpacing(7)

        self.lbl_scope_title = QLabel(sec_scope)
        self.lbl_scope_title.setObjectName("SectionTitle")
        scope_lay.addWidget(self.lbl_scope_title)

        self.sync_scope_group = QButtonGroup(self)
        self.rad_sync_all = QRadioButton(sec_scope)
        self.rad_sync_recent = QRadioButton(sec_scope)
        self.rad_sync_sub = QRadioButton(sec_scope)
        self.rad_sync_all.setChecked(True)
        self.sync_scope_group.addButton(self.rad_sync_all)
        self.sync_scope_group.addButton(self.rad_sync_recent)
        self.sync_scope_group.addButton(self.rad_sync_sub)
        scope_lay.addWidget(self.rad_sync_all)

        srec_row = QHBoxLayout()
        srec_row.setSpacing(8)
        self.spin_sync_days = QSpinBox(sec_scope)
        self.spin_sync_days.setRange(1, 3650)
        self.spin_sync_days.setValue(30)
        self.spin_sync_days.setMinimumWidth(96)
        srec_row.addWidget(self.rad_sync_recent, stretch=1)
        srec_row.addWidget(self.spin_sync_days)
        scope_lay.addLayout(srec_row)

        ssub_row = QHBoxLayout()
        ssub_row.setSpacing(8)
        self.txt_sync_sub = QLineEdit(sec_scope)
        self.txt_sync_sub.setPlaceholderText("2026-11-22")
        ssub_row.addWidget(self.rad_sync_sub)
        ssub_row.addWidget(self.txt_sync_sub, stretch=1)
        scope_lay.addLayout(ssub_row)
        lay.addWidget(sec_scope)

        sep2 = QFrame(self)
        sep2.setObjectName("Hairline")
        lay.addWidget(sep2)

        # Section 3: Rating source
        sec_src = QWidget(self)
        src_lay = QVBoxLayout(sec_src)
        src_lay.setContentsMargins(2, 2, 2, 4)
        src_lay.setSpacing(7)

        src_hdr = QHBoxLayout()
        src_hdr.setContentsMargins(0, 0, 0, 0)
        src_hdr.setSpacing(5)
        self.lbl_source_title = QLabel(sec_src)
        self.lbl_source_title.setObjectName("SectionTitle")
        self.info_sync_source = InfoTipBadge(sec_src)
        src_hdr.addWidget(self.lbl_source_title)
        src_hdr.addWidget(self.info_sync_source)
        src_hdr.addStretch(1)
        src_lay.addLayout(src_hdr)

        self.cmb_sync_source = QComboBox(sec_src)
        self.cmb_sync_source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_sync_source.setMinimumContentsLength(12)
        self.cmb_sync_source.addItem("", "auto")
        self.cmb_sync_source.addItem("", "db")
        self.cmb_sync_source.addItem("", "files")
        src_lay.addWidget(self.cmb_sync_source)
        lay.addWidget(sec_src)
        lay.addStretch(1)

        self.spin_sync_days.valueChanged.connect(lambda *_a: self.rad_sync_recent.setChecked(True))
        self.txt_sync_sub.textEdited.connect(lambda txt: self.rad_sync_sub.setChecked(True) if txt.strip() else None)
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
        self.info_sync_sidecar.set_info_text(tr("InfoTipSyncSidecar"))
        self.info_sync_source.set_info_text(tr("InfoTipSyncSource"))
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
                pair_sibling_dirs=ctx.pair_sibling_dirs,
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
            if not folder_items:
                continue
            all_chk = all(it.checked for it in folder_items)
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
                group_key=it.folder_key,
                size_bytes=it.size_bytes,
                badge_text=(f"★{it.target_rating}" if it.existing_rating == 0 else f"{it.existing_rating}→★{it.target_rating}"),
                badge_kind="star",
                star_rating=it.target_rating,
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
