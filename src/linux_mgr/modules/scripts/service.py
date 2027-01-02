from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any

from linux_mgr.core.backup import create_backup
from linux_mgr.core.config import ensure_initialized, load_config
from linux_mgr.core.paths import registry_file
from linux_mgr.core.toml_io import dump_toml, load_toml


def _load_registry() -> dict[str, Any]:
    ensure_initialized()
    path = registry_file("scripts")
    data = load_toml(path)
    if "items" not in data or not isinstance(data["items"], list):
        data["items"] = []
    return data


def _save_registry(data: dict[str, Any], reason: str, dry_run: bool = False) -> dict[str, Any]:
    path = registry_file("scripts")
    backup_id: str | None = None
    if not dry_run and path.exists():
        max_keep = int(load_config()["general"].get("max_backups", 30))
        backup_id = create_backup(path, reason=reason, max_keep=max_keep).id
    if not dry_run:
        dump_toml(path, data)
    return {"path": str(path), "backup_id": backup_id, "dry_run": dry_run}


def _query_systemd_unit(unit: str, scope: str = "user") -> dict[str, str]:
    base = ["systemctl", "--user"] if scope == "user" else ["systemctl"]
    try:
        active = subprocess.run(
            [*base, "is-active", unit],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        ).stdout.strip() or "unknown"
        enabled = subprocess.run(
            [*base, "is-enabled", unit],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        ).stdout.strip() or "unknown"
        return {"active": active, "enabled": enabled}
    except Exception:
        return {"active": "unknown", "enabled": "unknown"}


def _infer_group(item: dict[str, Any]) -> str:
    explicit = str(item.get("group", "")).strip()
    if explicit:
        return explicit
    tags = set(item.get("tags") or [])
    if "streaming" in tags:
        return "串流与显示"
    if "gpu" in tags:
        return "系统工具"
    if "power" in tags or "rmechrevo" in tags:
        return "电源与散热"
    return "其他"


def list_items(
    kind: str | None = None,
    group: str | None = None,
    include_systemd_status: bool = True,
) -> list[dict[str, Any]]:
    registry = _load_registry()
    results: list[dict[str, Any]] = []
    for raw in registry["items"]:
        if kind and raw.get("kind") != kind:
            continue
        item = dict(raw)
        item["group"] = _infer_group(item)
        if group and item["group"] != group:
            continue
        file_path = Path(str(item.get("path", ""))).expanduser()
        exists = file_path.exists()
        item["exists"] = exists
        item["executable"] = bool(exists and os.access(file_path, os.X_OK))
        item["size_bytes"] = file_path.stat().st_size if exists and file_path.is_file() else 0
        unit = item.get("unit")
        if unit and include_systemd_status:
            scope = str(item.get("scope", "user"))
            item["systemd"] = _query_systemd_unit(str(unit), scope=scope)
        else:
            item["systemd"] = None
        results.append(item)
    results.sort(key=lambda x: (str(x.get("group", "")), str(x.get("kind", "")), str(x.get("name", x.get("id", "")))))
    return results


def get_item(item_id: str) -> dict[str, Any]:
    for item in list_items():
        if item.get("id") == item_id:
            return item
    raise KeyError(f"Managed script item not found: {item_id}")


def read_item_content(item_id: str, max_bytes: int = 65536) -> dict[str, Any]:
    item = get_item(item_id)
    path = Path(str(item["path"])).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"File does not exist: {path}")
    raw = path.read_bytes()
    truncated = len(raw) > max_bytes
    text = raw[:max_bytes].decode("utf-8", errors="replace")
    return {
        "id": item_id,
        "path": str(path),
        "truncated": truncated,
        "lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0),
        "content": text,
    }


def read_item_logs(item_id: str, lines: int = 80) -> dict[str, Any]:
    item = get_item(item_id)
    unit = item.get("unit")
    if not unit:
        return {
            "id": item_id,
            "unit": None,
            "scope": None,
            "logs": "该纳管项未关联 systemd 服务单元，暂无 journalctl 日志。",
        }
    scope = str(item.get("scope", "user"))
    cmd = ["journalctl"]
    if scope == "user":
        cmd.append("--user")
    cmd.extend(["-u", str(unit), "-n", str(lines), "--no-pager", "-o", "short-iso"])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=4.0, check=False)
    output = proc.stdout.strip() or proc.stderr.strip() or "(暂无日志输出)"
    return {
        "id": item_id,
        "unit": str(unit),
        "scope": scope,
        "returncode": proc.returncode,
        "logs": output,
    }


def run_item(item_id: str, timeout: float = 300.0) -> dict[str, Any]:
    item = get_item(item_id)
    if item.get("kind") != "script":
        raise ValueError(f"Only kind=script items can be run: {item_id}")
    path = Path(str(item["path"])).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"File does not exist: {path}")
    if not os.access(path, os.X_OK):
        raise PermissionError(f"File is not executable: {path}")
    started = time.monotonic()
    proc = subprocess.run(
        [str(path)],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        cwd=str(path.parent),
    )
    return {
        "id": item_id,
        "path": str(path),
        "returncode": proc.returncode,
        "stdout": (proc.stdout or "").strip(),
        "stderr": (proc.stderr or "").strip(),
        "duration": round(time.monotonic() - started, 2),
    }


def register_item(
    item_id: str,
    name: str,
    kind: str,
    path: str,
    description: str = "",
    group: str = "其他",
    unit: str | None = None,
    scope: str | None = None,
    tags: list[str] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    registry = _load_registry()
    items: list[dict[str, Any]] = registry["items"]
    entry: dict[str, Any] = {
        "id": item_id,
        "name": name,
        "group": group or "其他",
        "kind": kind,
        "path": str(Path(path).expanduser()),
        "description": description,
        "tags": tags or [],
    }
    if unit:
        entry["unit"] = unit
        entry["scope"] = scope or "user"

    updated = False
    for idx, existing in enumerate(items):
        if existing.get("id") == item_id:
            items[idx] = entry
            updated = True
            break
    if not updated:
        items.append(entry)

    save_info = _save_registry(registry, reason=f"scripts-register-{item_id}", dry_run=dry_run)
    return {"action": "updated" if updated else "added", "item": entry, **save_info}


def remove_item(item_id: str, dry_run: bool = False) -> dict[str, Any]:
    registry = _load_registry()
    before = len(registry["items"])
    registry["items"] = [item for item in registry["items"] if item.get("id") != item_id]
    if len(registry["items"]) == before:
        raise KeyError(f"Managed script item not found: {item_id}")
    save_info = _save_registry(registry, reason=f"scripts-remove-{item_id}", dry_run=dry_run)
    return {"action": "removed", "id": item_id, **save_info}
