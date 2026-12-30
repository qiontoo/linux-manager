from __future__ import annotations

import json
import socket
import time
from typing import Any

MODE_NAME_TO_ID: dict[str, int] = {
    "turbo": 0,
    "balanced": 1,
    "office": 2,
    "custom": 3,
}

MODE_ID_TO_NAME: dict[int, str] = {
    0: "turbo",
    1: "balanced",
    2: "office",
    3: "custom",
}

MODE_ID_TO_LABEL: dict[int, str] = {
    0: "狂暴模式 (Turbo)",
    1: "均衡模式 (Balanced)",
    2: "办公静音 (Office)",
    3: "自定义模式 (Custom)",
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
                driver_status = payload.get("driver_status")
                if not isinstance(driver_status, dict):
                    driver_status = {}
                return {
                    "available": True,
                    "mode_id": mode_id,
                    "mode": MODE_ID_TO_NAME.get(mode_id, f"unknown({mode_id})"),
                    "mode_label": MODE_ID_TO_LABEL.get(mode_id, f"模式 {mode_id}"),
                    "fan_boost": bool(payload.get("fan_boost", False)),
                    "turbo_sub_mode": payload.get("turbo_sub_mode"),
                    "custom_mode_enabled": payload.get("custom_mode_enabled"),
                    "fn_lock": payload.get("fn_lock"),
                    "win_lock": payload.get("win_lock"),
                    "touchpad_disabled": payload.get("touchpad_disabled"),
                    "rgb_power": payload.get("rgb_power"),
                    "rgb_r": payload.get("rgb_r"),
                    "rgb_g": payload.get("rgb_g"),
                    "rgb_b": payload.get("rgb_b"),
                    "rgb_brightness": payload.get("rgb_brightness"),
                    "rgb_effect_mode": payload.get("rgb_effect_mode"),
                    "gpu_mode": payload.get("gpu_mode"),
                    "gpu_mode_code": payload.get("gpu_mode_code"),
                    "pending_gpu_mode": payload.get("pending_gpu_mode"),
                    "dgpu_power_unknown": bool(payload.get("dgpu_power_unknown", False)),
                    "battery_limit_mode": payload.get("battery_limit_mode"),
                    "battery_info": payload.get("battery_info", {}),
                    "tuning": payload.get("tuning", {}),
                    "driver_status": driver_status,
                    "hardware_info": driver_status.get("hardware_info", {}),
                    "protocol_version": payload.get("protocol_version"),
                    "sync_warnings": payload.get("sync_warnings", []),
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


def set_battery_limit(
    mode: int,
    socket_path: str = "/run/rmechrevo/daemon.sock",
    timeout: float = 5.0,
    dry_run: bool = False,
) -> dict[str, Any]:
    if mode not in (0, 1, 2):
        raise ValueError(f"Unsupported battery limit mode: {mode}. Expected 0 (100%), 1 (80%), or 2 (60%).")
    if dry_run:
        return {"ok": True, "dry_run": True, "limit_mode": mode, "status": "dry-run"}

    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(timeout)
        client.connect(socket_path)
        with client.makefile("rb") as events:
            initial = json.loads(events.readline(65536).decode("utf-8"))
            if initial.get("type") != "FullStatus":
                raise RuntimeError("Missing initial FullStatus from rmechrevo daemon")
            cmd = {"action": "SetBatteryLimit", "payload": {"mode": mode}}
            client.sendall((json.dumps(cmd) + "\n").encode("utf-8"))

            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                raw = events.readline(65536)
                if not raw:
                    break
                event = json.loads(raw.decode("utf-8"))
                if event.get("type") == "BatteryLimitChanged":
                    info = event.get("payload", {})
                    if info.get("success", True):
                        return {"ok": True, "dry_run": False, "limit_mode": mode, "status": "applied", "info": info}
                    raise RuntimeError(f"Battery limit change rejected: {info}")
                if event.get("type") == "Error":
                    raise RuntimeError(str(event.get("payload")))

    raise TimeoutError("Timed out waiting for BatteryLimitChanged acknowledgement from rmechrevo daemon")
