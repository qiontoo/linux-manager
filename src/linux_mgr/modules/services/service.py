from __future__ import annotations

import re
import subprocess
from typing import Any

from linux_mgr.core.backup import create_backup
from linux_mgr.core.config import ensure_initialized, load_config
from linux_mgr.core.paths import registry_file
from linux_mgr.core.privilege import run_privileged
from linux_mgr.core.toml_io import dump_toml, load_toml

PID_RE = re.compile(r"pid=(\d+)")
ALLOWED_ACTIONS = {"start", "stop", "restart", "enable", "disable"}


def _load_registry() -> dict[str, Any]:
    ensure_initialized()
    path = registry_file("services")
    data = load_toml(path)
    if "items" not in data or not isinstance(data["items"], list):
        data["items"] = []
    return data


def _save_registry(data: dict[str, Any], reason: str, dry_run: bool = False) -> dict[str, Any]:
    path = registry_file("services")
    backup_id: str | None = None
    if not dry_run and path.exists():
        max_keep = int(load_config()["general"].get("max_backups", 30))
        backup_id = create_backup(path, reason=reason, max_keep=max_keep).id
    if not dry_run:
        dump_toml(path, data)
    return {"path": str(path), "backup_id": backup_id, "dry_run": dry_run}


def collect_listening_ports_by_pid() -> dict[int, list[str]]:
    """Parse `ss -tulpn` once and map PID -> sorted unique `proto:addr:port` list."""
    mapping: dict[int, set[str]] = {}
    try:
        proc = subprocess.run(
            ["ss", "-tulpnH"],
            capture_output=True,
            text=True,
            timeout=2.5,
            check=False,
        )
        if proc.returncode != 0:
            return {}
        for line in proc.stdout.splitlines():
            parts = line.split()
            if len(parts) < 6:
                continue
            proto = parts[0]
            local_addr = parts[4]
            pids = PID_RE.findall(line)
            for pid_str in pids:
                pid = int(pid_str)
                mapping.setdefault(pid, set()).add(f"{proto}:{local_addr}")
    except Exception:
        return {}
    return {pid: sorted(addrs) for pid, addrs in mapping.items()}


def _query_unit_props(unit: str, scope: str) -> dict[str, Any]:
    base = ["systemctl", "--user"] if scope == "user" else ["systemctl"]
    props = [
        "LoadState",
        "ActiveState",
        "SubState",
        "UnitFileState",
        "MainPID",
        "MemoryCurrent",
        "Description",
    ]
    cmd = [*base, "show", unit, *[f"-p{p}" for p in props]]
    out: dict[str, str] = {}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=2.5, check=False)
        for line in proc.stdout.splitlines():
            if "=" in line:
                key, val = line.split("=", 1)
                out[key] = val
    except Exception:
        pass

    pid_raw = out.get("MainPID", "0")
    pid = int(pid_raw) if pid_raw.isdigit() else 0

    mem_raw = out.get("MemoryCurrent", "")
    memory_mb: float | None = None
    if mem_raw.isdigit():
        mem_bytes = int(mem_raw)
        # systemd uses UINT64_MAX when memory accounting is disabled
        if 0 < mem_bytes < (1 << 50):
            memory_mb = round(mem_bytes / (1024 * 1024), 1)

    return {
        "load_state": out.get("LoadState", "unknown"),
        "active": out.get("ActiveState", "unknown"),
        "sub": out.get("SubState", "unknown"),
        "enabled": out.get("UnitFileState", "unknown") or "unknown",
        "pid": pid,
        "memory_mb": memory_mb,
        "systemd_description": out.get("Description", ""),
    }


def _run_version_cmd(version_cmd: str | None) -> str | None:
    if not version_cmd:
        return None
    try:
        proc = subprocess.run(
            ["/bin/sh", "-c", version_cmd],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        val = proc.stdout.strip()
        return val.splitlines()[0].strip() if val else None
    except Exception:
        return None


def list_services(
    view: str = "managed",
    group: str | None = None,
    include_version: bool = True,
) -> list[dict[str, Any]]:
    ports_map = collect_listening_ports_by_pid()

    if view == "managed":
        registry = _load_registry()
        results: list[dict[str, Any]] = []
        for raw in registry["items"]:
            item_group = str(raw.get("group", "其他"))
            if group and item_group != group:
                continue
            unit = str(raw["unit"])
            scope = str(raw.get("scope", "user"))
            props = _query_unit_props(unit, scope)
            pid = props["pid"]
            version = _run_version_cmd(raw.get("version_cmd")) if include_version else None
            results.append(
                {
                    "id": str(raw["id"]),
                    "name": str(raw.get("name", raw["id"])),
                    "group": item_group,
                    "unit": unit,
                    "scope": scope,
                    "managed": True,
                    "description": str(raw.get("description") or props["systemd_description"]),
                    "version": version or "",
                    "ports": ports_map.get(pid, []) if pid > 0 else [],
                    **props,
                }
            )
        results.sort(key=lambda x: (x["group"], x["name"]))
        return results

    if view in ("user", "system"):
        base = ["systemctl", "--user"] if view == "user" else ["systemctl"]
        proc = subprocess.run(
            [*base, "list-units", "--type=service,timer", "--all", "--no-legend", "--no-pager", "--plain"],
            capture_output=True,
            text=True,
            timeout=4.0,
            check=False,
        )
        results = []
        for line in proc.stdout.splitlines():
            parts = line.split(None, 4)
            if len(parts) < 4:
                continue
            unit, load_state, active, sub = parts[0], parts[1], parts[2], parts[3]
            desc = parts[4] if len(parts) > 4 else ""
            if active == "failed":
                grp = "异常 (failed)"
            elif active == "active":
                grp = "运行中 (active)"
            else:
                grp = "未运行 (inactive)"
            if group and grp != group:
                continue
            results.append(
                {
                    "id": unit,
                    "name": unit.removesuffix(".service"),
                    "group": grp,
                    "unit": unit,
                    "scope": view,
                    "managed": False,
                    "description": desc,
                    "version": "",
                    "load_state": load_state,
                    "active": active,
                    "sub": sub,
                    "enabled": "",
                    "pid": 0,
                    "memory_mb": None,
                    "ports": [],
                    "kind": "timer" if unit.endswith(".timer") else "service",
                }
            )
        order = {"异常 (failed)": 0, "运行中 (active)": 1, "未运行 (inactive)": 2}
        results.sort(key=lambda x: (order.get(x["group"], 9), x["unit"]))
        return results

    raise ValueError(f"Unsupported view '{view}'. Expected: managed, user, system.")


def resolve_service(target: str, scope_hint: str | None = None) -> tuple[str, str, dict[str, Any] | None]:
    """Resolve a service ID or systemd unit name into (unit, scope, registry_entry)."""
    registry = _load_registry()
    for entry in registry["items"]:
        if entry.get("id") == target or entry.get("unit") == target:
            return str(entry["unit"]), str(entry.get("scope", "user")), dict(entry)
    unit_suffixes = (".service", ".timer", ".socket", ".path")
    unit = target if target.endswith(unit_suffixes) else f"{target}.service"
    return unit, (scope_hint or "user"), None


def get_service_detail(target: str, scope_hint: str | None = None) -> dict[str, Any]:
    unit, scope, entry = resolve_service(target, scope_hint=scope_hint)
    props = _query_unit_props(unit, scope)
    ports_map = collect_listening_ports_by_pid()
    pid = props["pid"]
    version = _run_version_cmd(entry.get("version_cmd")) if entry else None
    return {
        "id": str(entry["id"]) if entry else unit,
        "name": str(entry.get("name", unit)) if entry else unit.removesuffix(".service"),
        "group": str(entry.get("group", "未分组")) if entry else ("用户服务" if scope == "user" else "系统服务"),
        "unit": unit,
        "scope": scope,
        "managed": entry is not None,
        "description": str((entry or {}).get("description") or props["systemd_description"]),
        "version": version or "",
        "ports": ports_map.get(pid, []) if pid > 0 else [],
        **props,
    }


def read_service_logs(target: str, scope_hint: str | None = None, lines: int = 80) -> dict[str, Any]:
    unit, scope, _ = resolve_service(target, scope_hint=scope_hint)
    cmd = ["journalctl"]
    if scope == "user":
        cmd.append("--user")
    cmd.extend(["-u", unit, "-n", str(lines), "--no-pager", "-o", "short-iso"])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=4.0, check=False)
    output = proc.stdout.strip() or proc.stderr.strip() or "(暂无日志输出)"
    return {
        "unit": unit,
        "scope": scope,
        "returncode": proc.returncode,
        "logs": output,
    }


def control_service(
    action: str,
    target: str,
    scope_hint: str | None = None,
    privilege_mode: str = "cli",
    dry_run: bool = False,
) -> dict[str, Any]:
    if action not in ALLOWED_ACTIONS:
        raise ValueError(f"Unsupported action '{action}'. Allowed: {sorted(ALLOWED_ACTIONS)}")
    unit, scope, _ = resolve_service(target, scope_hint=scope_hint)

    if dry_run:
        return {"ok": True, "dry_run": True, "action": action, "unit": unit, "scope": scope}

    if scope == "user":
        proc = subprocess.run(
            ["systemctl", "--user", action, unit],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
    else:
        proc = run_privileged(["systemctl", action, unit], mode=privilege_mode, timeout=15.0)

    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or f"systemctl exited {proc.returncode}"
        raise RuntimeError(err)

    return {"ok": True, "dry_run": False, "action": action, "unit": unit, "scope": scope}


def register_service(
    service_id: str,
    name: str,
    unit: str,
    scope: str = "user",
    group: str = "其他",
    description: str = "",
    version_cmd: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    registry = _load_registry()
    items: list[dict[str, Any]] = registry["items"]
    entry: dict[str, Any] = {
        "id": service_id,
        "name": name,
        "group": group or "其他",
        "unit": unit,
        "scope": scope,
        "description": description,
    }
    if version_cmd:
        entry["version_cmd"] = version_cmd

    updated = False
    for idx, existing in enumerate(items):
        if existing.get("id") == service_id:
            items[idx] = entry
            updated = True
            break
    if not updated:
        items.append(entry)

    save_info = _save_registry(registry, reason=f"services-register-{service_id}", dry_run=dry_run)
    return {"action": "updated" if updated else "added", "item": entry, **save_info}


def remove_service(service_id: str, dry_run: bool = False) -> dict[str, Any]:
    registry = _load_registry()
    before = len(registry["items"])
    registry["items"] = [item for item in registry["items"] if item.get("id") != service_id]
    if len(registry["items"]) == before:
        raise KeyError(f"Managed service not found: {service_id}")
    save_info = _save_registry(registry, reason=f"services-remove-{service_id}", dry_run=dry_run)
    return {"action": "removed", "id": service_id, **save_info}
