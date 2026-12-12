from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class DbSourceStatus:
    name: str
    path: str
    count: int = 0
    locked: bool = False
    experimental: bool = False


@dataclass
class DbLoadResult:
    ratings: dict[tuple[str, str], int]
    labels: list[str]
    lock_warnings: list[str]
    sources: list[DbSourceStatus]


@dataclass
class CleanupItem:
    raw_path: Path
    group_key: str
    folder_path: Path
    base_lower: str
    size_bytes: int
    extension: str
    delete_sidecars: tuple[Path, ...]
    companion_images: tuple[Path, ...]
    is_raw_only: bool
    acr_path: Path | None
    checked: bool = True
    star_rating: int = 0
    is_orphan_raw: bool = False
    has_edit_settings: bool = False


@dataclass
class CleanupGroup:
    group_key: str
    group_name: str
    folder_path: Path
    total_raw: int
    xmp_count: int
    kept_rated: int
    kept_unknown: int
    kept_raw_only: int
    items: list[CleanupItem] = field(default_factory=list)
    checked_target_count: int = 0
    checked_target_bytes: int = 0
    checked_raw_only_count: int = 0
    has_no_xmp_zero_rated: bool = False
    checked: bool = True
    checked_orphan_count: int = 0
    is_pure_raw_folder: bool = False


@dataclass
class CleanupPlan:
    root_path: Path
    rule_desc: str
    use_file_date: bool
    delete_raw_only: bool
    db_labels: list[str]
    lock_warnings: list[str]
    has_active_lr_lock: bool
    no_catalog: bool
    groups: list[CleanupGroup]
    items: list[CleanupItem]
    kept_rated: int
    kept_unknown: int
    kept_raw_only: int
    kept_by_db_hit: int
    checked_target_count: int = 0
    checked_target_bytes: int = 0
    checked_sidecar_count: int = 0
    checked_acr_count: int = 0
    checked_raw_only_count: int = 0
    checked_format_counts: dict[str, int] = field(default_factory=dict)
    no_xmp_zero_group_count: int = 0
    include_orphan_raw: bool = False
    checked_orphan_count: int = 0
    kept_orphan_raw: int = 0
    cleanup_mode: str = "trash"


@dataclass
class SyncItem:
    jpg_path: Path
    relative_path: str
    folder_key: str
    target_path: Path
    is_sidecar: bool
    is_existing_sidecar: bool
    target_rating: int
    existing_rating: int
    action: str  # 'new' or 'update'
    size_bytes: int
    rating_source_label: str = ""
    checked: bool = True


@dataclass
class SyncFolderStat:
    folder_key: str
    new_count: int = 0
    update_count: int = 0
    skip_same_count: int = 0
    conflict_skip_count: int = 0
    unreadable_skip_count: int = 0


@dataclass
class SyncPlan:
    jpg_root: Path
    scope_desc: str
    sidecar_only: bool
    rating_source: str
    db_labels: list[str]
    lock_warnings: list[str]
    has_active_lr_lock: bool
    no_catalog: bool
    total_jpgs: int
    items: list[SyncItem]
    folder_stats: dict[str, SyncFolderStat]
    skipped_same_count: int
    safety_conflict_count: int
    safety_unreadable_count: int
    no_rating_count: int
    checked_write_count: int = 0
    checked_new_count: int = 0
    checked_update_count: int = 0


@dataclass
class RollbackEntry:
    backup_file: Path
    relative_path: str
    target_path: Path
    size_bytes: int
    checked: bool = True


@dataclass
class RollbackPlan:
    backup_dir: Path
    target_root: Path
    entries: list[RollbackEntry]
    total_bytes: int
    kind: str = "jpg_backup"
    action_mode: str = "restore"


@dataclass
class ThumbnailResult:
    ok: bool
    path: Path
    source: str  # 'companion', 'direct', 'raw_native', 'exiftool', 'cache', 'none'
    image_bytes: bytes = b""
    width: int = 0
    height: int = 0
    error: str = ""
