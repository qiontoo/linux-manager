from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any


def _read(*command: str) -> str | None:
    try:
        result = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=2,
            env={**os.environ, "LC_ALL": "C"},
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _interfaces() -> list[dict[str, Any]] | None:
    try:
        links = json.loads(_read("ip", "-j", "address", "show") or "")
    except json.JSONDecodeError:
        return None
    if not isinstance(links, list):
        return None
    interfaces = []
    for link in links:
        if not isinstance(link, dict) or not link.get("ifname"):
            continue
        addresses = [
            address["local"]
            for address in link.get("addr_info") or []
            if isinstance(address, dict) and isinstance(address.get("local"), str)
        ]
        interfaces.append({
            "name": link["ifname"],
            "state": link.get("operstate", "UNKNOWN"),
            "addresses": addresses,
        })
    return interfaces


def _services() -> dict[str, str]:
    states = dict.fromkeys(("tailscaled.service", "flclash-helper.service", "ufw.service"), "unknown")
    output = _read("systemctl", "show", "--property=Id,LoadState,ActiveState,SubState", *states)
    for block in (output or "").split("\n\n"):
        props = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        unit = props.get("Id")
        if unit in states:
            if props.get("LoadState") == "not-found":
                states[unit] = "not-found"
            else:
                states[unit] = "/".join(filter(None, (props.get("ActiveState"), props.get("SubState")))) or "unknown"
    return states


def _ufw() -> dict[str, str]:
    configured = "unknown"
    try:
        lines = Path("/etc/ufw/ufw.conf").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        key, _, value = line.partition("#")[0].partition("=")
        if key.strip() == "ENABLED":
            configured = {"yes": "enabled", "no": "disabled"}.get(value.strip().lower(), "unknown")
    output = _read("ufw", "status") or ""
    status = output.partition("\n")[0].removeprefix("Status: ").strip()
    return {"configured": configured, "runtime": status if status in ("active", "inactive") else "unknown"}


def _ports() -> dict[str, list[int]] | None:
    output = _read("ss", "-H", "-lntu")
    if output is None:
        return None
    ports: dict[str, set[int]] = {"tcp": set(), "udp": set()}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 5 or fields[0] not in ports:
            continue
        port = fields[4].rpartition(":")[2]
        if port.isdecimal() and 0 < int(port) <= 65535:
            ports[fields[0]].add(int(port))
    return {protocol: sorted(numbers) for protocol, numbers in ports.items()}


def network_status() -> dict[str, Any]:
    return {
        "interfaces": _interfaces(),
        "services": _services(),
        "ufw": _ufw(),
        "ports": _ports(),
    }
