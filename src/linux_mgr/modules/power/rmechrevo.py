from __future__ import annotations

import json
import socket
import time
from typing import Any

MODE_NAME_TO_ID: dict[str, int] = {
    "turbo": 0,
    "balanced": 1,
    "office": 2,
}

MODE_ID_TO_NAME: dict[int, str] = {
    0: "turbo",
    1: "balanced",
    2: "office",
}

MODE_ID_TO_LABEL: dict[int, str] = {
    0: "狂暴模式 (Turbo)",
    1: "均衡模式 (Balanced)",
    2: "办公静音 (Office)",
}


def normalize_mode(mode: str | int) -> int:
    if isinstance(mode, int):
        if mode in MODE_ID_TO_NAME:
            return mode
        raise ValueError(f"Unsupported mode id: {mode}")
    key = str(mode).strip().lower()
    if key.isdigit():
        return normalize_mode(int(key))
    if key in MODE_NAME_TO_ID:
        return MODE_NAME_TO_ID[key]
    raise ValueError(f"Unsupported mode '{mode}'. Expected one of: turbo, balanced, office.")


def get_full_status(socket_path: str = "/run/rmechrevo/daemon.sock", timeout: float = 3.0) -> dict[str, Any]:
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(timeout)
            client.connect(socket_path)
            with client.makefile("rb") as events:
                raw = events.readline(65536)
                if not raw:
                    return {"available": False, "error": "Empty response from rmechrevo daemon"}
                msg = json.loads(raw.decode("utf-8"))
                if msg.get("type") != "FullStatus":
                    return {"available": False, "error": f"Unexpected message type: {msg.get('type')}"}
                payload = msg.get("payload", {})
                mode_id = payload.get("mode")
                return {
                    "available": True,
                    "mode_id": mode_id,
                    "mode": MODE_ID_TO_NAME.get(mode_id, f"unknown({mode_id})"),
                    "mode_label": MODE_ID_TO_LABEL.get(mode_id, f"模式 {mode_id}"),
                    "fan_boost": bool(payload.get("fan_boost", False)),
                    "gpu_mode": payload.get("gpu_mode"),
                    "gpu_mode_code": payload.get("gpu_mode_code"),
                    "battery_info": payload.get("battery_info", {}),
                    "tuning": payload.get("tuning", {}),
                    "hardware_info": payload.get("driver_status", {}).get("hardware_info", {}),
                }
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def set_mode(
    mode: str | int,
    socket_path: str = "/run/rmechrevo/daemon.sock",
    timeout: float = 5.0,
    dry_run: bool = False,
) -> dict[str, Any]:
    target = normalize_mode(mode)
    target_name = MODE_ID_TO_NAME[target]
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "mode_id": target,
            "mode": target_name,
            "status": "dry-run",
        }

    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(timeout)
        client.connect(socket_path)
        with client.makefile("rb") as events:
            initial = json.loads(events.readline(65536).decode("utf-8"))
            if initial.get("type") != "FullStatus":
                raise RuntimeError("Missing initial FullStatus from rmechrevo daemon")
            if initial.get("payload", {}).get("mode") == target:
                return {
                    "ok": True,
                    "dry_run": False,
                    "mode_id": target,
                    "mode": target_name,
                    "status": "already_active",
                }

            cmd = {"action": "SetMode", "payload": {"mode": target}}
            client.sendall((json.dumps(cmd) + "\n").encode("utf-8"))

            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                raw = events.readline(65536)
                if not raw:
                    break
                event = json.loads(raw.decode("utf-8"))
                if event.get("type") == "ModeChanged":
                    info = event.get("payload", {})
                    if info.get("success", True) and info.get("mode") == target:
                        return {
                            "ok": True,
                            "dry_run": False,
                            "mode_id": target,
                            "mode": target_name,
                            "status": "applied",
                        }
                    raise RuntimeError(f"Mode change rejected: {info}")
                if event.get("type") == "Error":
                    raise RuntimeError(str(event.get("payload")))

    raise TimeoutError("Timed out waiting for ModeChanged acknowledgement from rmechrevo daemon")
