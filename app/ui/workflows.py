from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget


@dataclass(frozen=True)
class PreviewGroupRow:
    key: str
    name: str
    col_target: str
    col_keep: str
    col_size: str
    col_notes: str
    checkable: bool
    checked: bool


@dataclass(frozen=True)
class PreviewItemRow:
    key: str
    display_name: str
    thumb_title: str
    size_text: str
    rating_text: str
    status_text: str
    tooltip: str
    primary_path: Path
    companion_images: tuple[Path, ...]
    checkable: bool
    checked: bool
    group_key: str = ""
    size_bytes: int = 0
    badge_text: str = ""
    badge_kind: str = ""
    is_orphan: bool = False
    star_rating: int = 0


@dataclass(frozen=True)
class PreviewSnapshot:
    groups: list[PreviewGroupRow]
    items: list[PreviewItemRow]
    summary_text: str
    warnings: list[str]
    exec_button_text: str
    exec_count: int


@dataclass(frozen=True)
class LightboxInfo:
    path: Path
    companions: tuple[Path, ...]
    source_text: str
    companions_text: str


@dataclass(frozen=True)
class ScanContext:
    photo_root: Path
    project_root: Path
    exiftool_path: Path | None
    explicit_catalog: Path | None
    no_catalog: bool
    extra_raw_extensions: list[str] | None
    pair_sibling_dirs: bool = False


@dataclass(frozen=True)
class ExecContext:
    project_root: Path
    exiftool_path: Path | None


@dataclass(frozen=True)
class ExecuteRequest:
    confirm_body: str
    job_fn: Callable[[Any, Any], Any]
    format_done_status: Callable[[Any, Callable[..., str]], str]
    refresh_backups_after: bool = False


class WorkflowTab(QWidget):
    """Deep-module seam for workflow tabs sharing MainWindow + PreviewPanel."""

    optionsChanged = Signal()
    planUpdated = Signal()

    tab_title_key: str = ""
    requires_exiftool: bool = True
    supports_catalog_lock: bool = True

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.plan: Any = None
        self.stale: bool = False
        self.options_epoch: int = 0
        self._populating: bool = False

    def has_plan_lock(self) -> bool:
        return bool(self.supports_catalog_lock and self.plan is not None and getattr(self.plan, "has_active_lr_lock", False))

    def clear_plan_lock_if_stale(self) -> bool:
        if self.has_plan_lock():
            self.plan.has_active_lr_lock = False
            self.stale = True
            return True
        return False

    def mark_stale(self, force: bool = False) -> bool:
        if self._populating:
            return False
        self.options_epoch += 1
        if self.plan is not None or force:
            if self.plan is not None:
                self.stale = True
            return True
        return False

    def on_activated(self, project_root: Path, photo_root: Path | None = None) -> None:
        return

    def set_plan(self, plan: Any, start_epoch: int | None = None) -> None:
        self.plan = plan
        self.stale = (start_epoch is not None and start_epoch != self.options_epoch)
        self.planUpdated.emit()

    def build_scan_job(self, ctx: ScanContext) -> Callable[[Any, Any], Any] | None:
        raise NotImplementedError

    def build_idle_snapshot(self, tr: Callable[..., str]) -> PreviewSnapshot:
        raise NotImplementedError

    def build_preview_snapshot(self, tr: Callable[..., str]) -> PreviewSnapshot:
        if self.plan is None:
            return self.build_idle_snapshot(tr)
        raise NotImplementedError

    def toggle_group_check(self, group_key: str, checked: bool) -> bool:
        return False

    def toggle_item_check(self, item_key: str, checked: bool) -> bool:
        return False

    def set_all_checked(self, checked: bool) -> bool:
        return False

    def inspect_item(self, item_key: str) -> LightboxInfo:
        return LightboxInfo(Path(item_key), (), "", "-")

    def item_rating(self, item_key: str) -> int:
        return 0

    def rate_item(self, item_key: str, stars: int, exiftool_path: Path | None) -> int | None:
        return None

    def build_execute_request(
        self, ctx: ExecContext, tr: Callable[..., str]
    ) -> ExecuteRequest | None:
        raise NotImplementedError

    def retranslate(self, tr: Callable[..., str]) -> None:
        raise NotImplementedError
