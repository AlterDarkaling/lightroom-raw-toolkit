from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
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
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 2)
        lay.setSpacing(10)

        self.lbl_rb_list = QLabel(self)
        self.lbl_rb_list.setObjectName("SectionTitle")
        self.list_backups = QListWidget(self)
        self.list_backups.currentRowChanged.connect(lambda *_a: self.optionsChanged.emit())
        lay.addWidget(self.lbl_rb_list)
        lay.addWidget(self.list_backups, stretch=1)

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

    def refresh_backup_list(self, project_root: Path) -> None:
        self._populating = True
        try:
            self.list_backups.clear()
            bks = planner_rollback.discover_backups(project_root)
            if not bks:
                it = QListWidgetItem(self._no_backups_text)
                it.setData(Qt.ItemDataRole.UserRole, None)
                self.list_backups.addItem(it)
                return
            for bk in bks:
                lbl = f"{bk['name']}  ({bk['file_count']} files, {logger.format_size(bk['total_bytes'])})"
                it = QListWidgetItem(lbl)
                it.setData(Qt.ItemDataRole.UserRole, bk["backup_dir"])
                self.list_backups.addItem(it)
            self.list_backups.setCurrentRow(0)
        finally:
            self._populating = False

    def on_activated(self, project_root: Path) -> None:
        self.refresh_backup_list(project_root)

    def retranslate(self, tr: Callable[..., str]) -> None:
        self._no_backups_text = tr("RbNoBackups")
        self.lbl_rb_list.setText(tr("RbListLabel"))
        self.lbl_rb_target.setText(tr("RbTargetOverride"))
        self.txt_rb_target.setPlaceholderText(tr("RbTargetPlaceholder"))
        self._sw_remove_after.lbl_title.setText(tr("RbRemoveAfter"))
        self._sw_remove_after.lbl_sub.hide()
        if self.list_backups.count() == 1:
            first = self.list_backups.item(0)
            if first is not None and first.data(Qt.ItemDataRole.UserRole) is None:
                first.setText(self._no_backups_text)

    def build_scan_job(self, ctx: ScanContext):
        cur = self.list_backups.currentItem()
        bdir = cur.data(Qt.ItemDataRole.UserRole) if cur else None
        if not bdir:
            return None
        tgt_ovr_txt = self.txt_rb_target.text().strip().strip('"')
        tgt_ovr = Path(tgt_ovr_txt) if tgt_ovr_txt else None

        def _job(_prog, _cancel):
            return planner_rollback.plan_rollback(Path(bdir), target_root_override=tgt_ovr)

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

    def build_preview_snapshot(self, tr: Callable[..., str]) -> PreviewSnapshot:
        plan: RollbackPlan | None = self.plan
        if plan is None:
            return self.build_idle_snapshot(tr)

        items = [
            PreviewItemRow(
                key=str(ent.backup_file),
                display_name=ent.relative_path,
                thumb_title=ent.backup_file.name,
                size_text=logger.format_size(ent.size_bytes),
                rating_text="-",
                status_text="restore",
                tooltip=str(ent.target_path),
                primary_path=ent.backup_file,
                companion_images=(),
                checkable=False,
                checked=True,
            )
            for ent in plan.entries
        ]
        return PreviewSnapshot(
            groups=[],
            items=items,
            summary_text=tr(
                "RbSummaryText",
                plan.backup_dir.name,
                str(plan.target_root),
                len(plan.entries),
                logger.format_size(plan.total_bytes),
            ),
            warnings=[],
            exec_button_text=tr("BtnExecRollback", len(plan.entries)),
            exec_count=len(plan.entries),
        )

    def build_execute_request(
        self, ctx: ExecContext, tr: Callable[..., str]
    ) -> ExecuteRequest | None:
        plan: RollbackPlan | None = self.plan
        if plan is None or not plan.entries:
            return None
        confirm = tr("ConfirmRollbackBody", len(plan.entries), logger.format_size(plan.total_bytes))
        rm_after = self.chk_rb_remove_after.isChecked()

        def _job(_prog, _cancel):
            return planner_rollback.execute_rollback(plan, remove_backup_after=rm_after)

        def _done_status(res, tr_fn: Callable[..., str]) -> str:
            restored, fails = res
            return tr_fn("StatusRollbackDone", restored, len(fails))

        return ExecuteRequest(confirm, _job, _done_status, refresh_backups_after=True)
