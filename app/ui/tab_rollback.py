from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from app.core import logger, planner_rollback
from app.core.models import RollbackPlan
from app.ui.theme import ThemeSpec
from app.ui.widgets import SwitchRow
from app.ui.workflows import (
    ExecContext,
    ExecuteRequest,
    PreviewItemRow,
    PreviewSnapshot,
    ScanContext,
    WorkflowTab,
)


class RollbackTab(WorkflowTab):
    """Workflow panel for inspecting and restoring JPG backup batches."""

    tab_title_key = "TabRollbackShort"
    requires_exiftool = False
    supports_catalog_lock = False

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._no_backups_text = "No JPG backups found in backups/."
        self._photo_root: Path | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 2)
        lay.setSpacing(10)

        self.lbl_rb_list = QLabel(self)
        self.lbl_rb_list.setObjectName("SectionTitle")
        self.list_backups = QListWidget(self)
        self.list_backups.currentRowChanged.connect(self._on_batch_selection_changed)
        lay.addWidget(self.lbl_rb_list)
        lay.addWidget(self.list_backups, stretch=1)

        self.lbl_rb_action = QLabel(self)
        self.lbl_rb_action.setObjectName("MutedLabel")
        self.cmb_rb_action = QComboBox(self)
        self.cmb_rb_action.addItem("", "restore")
        self.cmb_rb_action.addItem("", "purge")
        self.cmb_rb_action.currentIndexChanged.connect(self._on_action_mode_changed)
        lay.addWidget(self.lbl_rb_action)
        lay.addWidget(self.cmb_rb_action)
        self.lbl_rb_action.hide()
        self.cmb_rb_action.hide()

        rb_tgt_row = QHBoxLayout()
        rb_tgt_row.setSpacing(6)
        self.lbl_rb_target = QLabel(self)
        self.txt_rb_target = QLineEdit(self)
        self.txt_rb_target.textChanged.connect(lambda *_a: self.optionsChanged.emit())
        self.btn_rb_target = QPushButton("...", self)
        self.btn_rb_target.setFixedWidth(36)
        self.btn_rb_target.clicked.connect(self._browse_rb_target)
        rb_tgt_row.addWidget(self.lbl_rb_target)
        rb_tgt_row.addWidget(self.txt_rb_target, stretch=1)
        rb_tgt_row.addWidget(self.btn_rb_target)
        lay.addLayout(rb_tgt_row)

        self._sw_remove_after = SwitchRow(self)
        self.chk_rb_remove_after = self._sw_remove_after.switch
        lay.addWidget(self._sw_remove_after)

    def apply_theme(self, spec: ThemeSpec) -> None:
        self._sw_remove_after.apply_theme(spec)

    def _browse_rb_target(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, self.lbl_rb_target.text() or "Target")
        if chosen:
            self.txt_rb_target.setText(chosen)

    def _selected_batch_meta(self) -> dict | None:
        cur = self.list_backups.currentItem()
        if cur is None:
            return None
        data = cur.data(Qt.ItemDataRole.UserRole)
        return data if isinstance(data, dict) else None

    def _on_batch_selection_changed(self, _row: int) -> None:
        meta = self._selected_batch_meta()
        is_staging = bool(meta and meta.get("kind") == "staging")
        self.lbl_rb_action.setVisible(is_staging)
        self.cmb_rb_action.setVisible(is_staging)
        if not is_staging:
            self.cmb_rb_action.setCurrentIndex(0)
        self._sync_action_visibility(is_staging)
        self.optionsChanged.emit()

    def _on_action_mode_changed(self, _idx: int) -> None:
        meta = self._selected_batch_meta()
        self._sync_action_visibility(bool(meta and meta.get("kind") == "staging"))
        self.optionsChanged.emit()

    def _sync_action_visibility(self, is_staging: bool) -> None:
        purge = is_staging and str(self.cmb_rb_action.currentData() or "restore") == "purge"
        self.txt_rb_target.setEnabled(not purge)
        self.btn_rb_target.setEnabled(not purge)
        self._sw_remove_after.setVisible(not is_staging)

    def refresh_backup_list(self, project_root: Path, photo_root: Path | None = None) -> None:
        if photo_root is not None:
            self._photo_root = photo_root
        self._populating = True
        try:
            self.list_backups.clear()
            bks = planner_rollback.discover_all_batches(project_root, self._photo_root)
            if not bks:
                it = QListWidgetItem(self._no_backups_text)
                it.setData(Qt.ItemDataRole.UserRole, None)
                self.list_backups.addItem(it)
                self.lbl_rb_action.hide()
                self.cmb_rb_action.hide()
                return
            for bk in bks:
                prefix = "[Staging RAW] " if bk.get("kind") == "staging" else "[JPG Backup] "
                lbl = f"{prefix}{bk['name']}  ({bk['file_count']} files, {logger.format_size(bk['total_bytes'])})"
                it = QListWidgetItem(lbl)
                it.setData(Qt.ItemDataRole.UserRole, {"path": str(bk["backup_dir"]), "kind": bk.get("kind", "jpg_backup")})
                self.list_backups.addItem(it)
            self.list_backups.setCurrentRow(0)
            self._on_batch_selection_changed(0)
        finally:
            self._populating = False

    def on_activated(self, project_root: Path, photo_root: Path | None = None) -> None:
        self.refresh_backup_list(project_root, photo_root)

    def retranslate(self, tr: Callable[..., str]) -> None:
        self._no_backups_text = tr("RbNoBackups")
        self.lbl_rb_list.setText(tr("RbListLabel"))
        self.lbl_rb_action.setText(tr("RbActionLabel"))
        self.cmb_rb_action.setItemText(0, tr("RbActionRestoreStaging"))
        self.cmb_rb_action.setItemText(1, tr("RbActionPurgeStaging"))
        self.lbl_rb_target.setText(tr("RbTargetOverride"))
        self.txt_rb_target.setPlaceholderText(tr("RbTargetPlaceholder"))
        self._sw_remove_after.lbl_title.setText(tr("RbRemoveAfter"))
        self._sw_remove_after.lbl_sub.hide()
        if self.list_backups.count() == 1:
            first = self.list_backups.item(0)
            if first is not None and first.data(Qt.ItemDataRole.UserRole) is None:
                first.setText(self._no_backups_text)

    def build_scan_job(self, ctx: ScanContext):
        self._photo_root = ctx.photo_root
        meta = self._selected_batch_meta()
        if not meta or not meta.get("path"):
            return None
        bdir = Path(str(meta["path"]))
        act = str(self.cmb_rb_action.currentData() or "restore") if meta.get("kind") == "staging" else "restore"
        tgt_ovr_txt = self.txt_rb_target.text().strip().strip('"')
        tgt_ovr = Path(tgt_ovr_txt) if tgt_ovr_txt else None

        def _job(_prog, _cancel):
            return planner_rollback.plan_rollback(bdir, target_root_override=tgt_ovr, action_mode=act)

        return _job

    def build_idle_snapshot(self, tr: Callable[..., str]) -> PreviewSnapshot:
        return PreviewSnapshot(
            groups=[],
            items=[],
            summary_text=tr("StatusIdle"),
            warnings=[],
            exec_button_text=tr("BtnExecRollback", 0),
            exec_count=0,
        )

    def toggle_item_check(self, key: str, checked: bool) -> bool:
        if not self.plan or self.plan.kind != "staging" or self.plan.action_mode != "restore":
            return False
        for ent in self.plan.entries:
            if str(ent.backup_file) == key:
                ent.checked = checked
                return True
        return False

    def set_all_checked(self, checked: bool) -> bool:
        if not self.plan or self.plan.kind != "staging" or self.plan.action_mode != "restore":
            return False
        for ent in self.plan.entries:
            ent.checked = checked
        return True

    def build_preview_snapshot(self, tr: Callable[..., str]) -> PreviewSnapshot:
        plan: RollbackPlan | None = self.plan
        if plan is None:
            return self.build_idle_snapshot(tr)

        is_staging = plan.kind == "staging"
        is_purge = is_staging and plan.action_mode == "purge"
        can_pick = is_staging and not is_purge
        active_entries = [ent for ent in plan.entries if getattr(ent, "checked", True)]
        active_bytes = sum(ent.size_bytes for ent in active_entries)

        items = [
            PreviewItemRow(
                key=str(ent.backup_file),
                display_name=ent.relative_path,
                thumb_title=ent.backup_file.name,
                size_text=logger.format_size(ent.size_bytes),
                rating_text="-",
                status_text="trash" if is_purge else ("restore-raw" if is_staging else "restore"),
                tooltip=str(ent.target_path),
                primary_path=ent.backup_file,
                companion_images=(),
                checkable=can_pick,
                checked=bool(getattr(ent, "checked", True)),
                size_bytes=ent.size_bytes,
            )
            for ent in plan.entries
        ]
        if is_purge:
            sum_txt = tr("RbStagingPurgeSummary", plan.backup_dir.name, len(plan.entries), logger.format_size(plan.total_bytes))
            btn_txt = tr("BtnExecRollbackPurge", len(plan.entries), logger.format_size(plan.total_bytes))
            exec_cnt = len(plan.entries)
        elif is_staging:
            sum_txt = tr("RbStagingRestoreSummary", plan.backup_dir.name, len(active_entries), logger.format_size(active_bytes))
            btn_txt = tr("BtnExecRollback", len(active_entries))
            exec_cnt = len(active_entries)
        else:
            sum_txt = tr("RbSummaryText", plan.backup_dir.name, str(plan.target_root), len(plan.entries), logger.format_size(plan.total_bytes))
            btn_txt = tr("BtnExecRollback", len(plan.entries))
            exec_cnt = len(plan.entries)

        return PreviewSnapshot(
            groups=[],
            items=items,
            summary_text=sum_txt,
            warnings=[],
            exec_button_text=btn_txt,
            exec_count=exec_cnt,
        )

    def build_execute_request(
        self, ctx: ExecContext, tr: Callable[..., str]
    ) -> ExecuteRequest | None:
        plan: RollbackPlan | None = self.plan
        if plan is None or not plan.entries:
            return None
        is_purge = plan.kind == "staging" and plan.action_mode == "purge"
        active_entries = plan.entries if is_purge else [e for e in plan.entries if getattr(e, "checked", True)]
        if not active_entries:
            return None
        active_bytes = sum(e.size_bytes for e in active_entries)
        if is_purge:
            confirm = tr("ConfirmRollbackPurgeBody", len(active_entries), logger.format_size(active_bytes), plan.backup_dir.name)
        else:
            confirm = tr("ConfirmRollbackBody", len(active_entries), logger.format_size(active_bytes))
        rm_after = self.chk_rb_remove_after.isChecked()

        def _job(_prog, _cancel):
            return planner_rollback.execute_rollback(plan, remove_backup_after=rm_after)

        def _done_status(res, tr_fn: Callable[..., str]) -> str:
            done_cnt, fails = res
            if is_purge:
                return tr_fn("StatusRollbackPurgeDone", done_cnt, len(fails))
            return tr_fn("StatusRollbackDone", done_cnt, len(fails))

        return ExecuteRequest(confirm, _job, _done_status, refresh_backups_after=True)
