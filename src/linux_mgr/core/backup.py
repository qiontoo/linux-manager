from __future__ import annotations

import json
import shutil
import tomllib
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from linux_mgr.core.paths import backup_dir, config_file, config_root


@dataclass(frozen=True)
class BackupRecord:
    id: str
    created_at: str
    source_path: str
    snapshot_path: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def create_backup(source: Path, reason: str = "update", max_keep: int = 30) -> BackupRecord:
    resolved = source.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Cannot back up missing file: {resolved}")

    root = backup_dir()
    root.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%S_%fZ")
    safe_name = resolved.name.replace("/", "_")
    backup_id = f"{stamp}-{safe_name}"

    entry_dir = root / backup_id
    entry_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = entry_dir / safe_name
    shutil.copy2(resolved, snapshot_path)

    record = BackupRecord(
        id=backup_id,
        created_at=now.isoformat(),
        source_path=str(resolved),
        snapshot_path=str(snapshot_path),
        reason=reason,
    )
    (entry_dir / "meta.json").write_text(
        json.dumps(record.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _prune_backups(root, max_keep=max_keep)
    return record


def _prune_backups(root: Path, max_keep: int) -> None:
    if max_keep <= 0:
        return
    entries = sorted([p for p in root.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True)
    for old_dir in entries[max_keep:]:
        shutil.rmtree(old_dir, ignore_errors=True)


def list_backups(limit: int = 20) -> list[BackupRecord]:
    root = backup_dir()
    if not root.exists():
        return []
    records: list[BackupRecord] = []
    for entry_dir in sorted([p for p in root.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True):
        meta_file = entry_dir / "meta.json"
        if not meta_file.exists():
            continue
        try:
            raw = json.loads(meta_file.read_text(encoding="utf-8"))
            records.append(BackupRecord(**raw))
        except Exception:
            continue
        if len(records) >= limit:
            break
    return records


def rollback_backup(backup_id: str, dry_run: bool = False) -> dict[str, Any]:
    if not backup_id or backup_id in (".", "..") or Path(backup_id).name != backup_id:
        raise ValueError("无效快照 ID")
    entry_dir = backup_dir() / backup_id
    meta_file = entry_dir / "meta.json"
    if entry_dir.is_symlink() or meta_file.is_symlink():
        raise ValueError("无效快照目录")
    if not meta_file.exists():
        raise FileNotFoundError(f"Backup not found: {backup_id}")

    raw = json.loads(meta_file.read_text(encoding="utf-8"))
    record = BackupRecord(**raw)
    snapshot = Path(record.snapshot_path)
    target = Path(record.source_path)
    root = config_root().resolve()
    if (record.id != backup_id or snapshot != entry_dir / target.name or snapshot.is_symlink()
            or target != target.resolve() or target.parent not in (root, root / "registry")
            or target.suffix not in (".toml", ".conf") or not backup_id.endswith("-" + target.name)):
        raise ValueError("快照路径与本机配置不匹配")
    if not snapshot.is_file():
        raise FileNotFoundError(f"Snapshot payload missing: {snapshot}")

    payload = snapshot.read_bytes()
    if target.suffix == ".toml":
        tomllib.loads(payload.decode("utf-8"))
    previous_id = None
    if not dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            keep = 30
            if config_file().is_file():
                try:
                    general = tomllib.loads(config_file().read_text(encoding="utf-8")).get("general", {})
                    keep = int(general.get("max_backups", 30))
                except (ValueError, TypeError, AttributeError):
                    pass
            previous_id = create_backup(target, reason="before-rollback", max_keep=keep).id
        with NamedTemporaryFile(dir=target.parent, delete_on_close=False) as staged:
            staged.write(payload)
            staged.flush()
            Path(staged.name).replace(target)

    return {
        "backup_id": record.id,
        "restored_to": str(target),
        "previous_backup_id": previous_id,
        "dry_run": dry_run,
    }
