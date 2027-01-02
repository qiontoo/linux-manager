"""High-level HUAWEI FreeBuds 6i service for CLI, GUI, and BlueZ event notifications."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import threading
import time
from typing import Any, Callable, Dict, Optional

from linux_mgr.core.paths import config_root

from .protocol import ANC_LEVEL_LABELS_ZH, ANC_MODE_LABELS_ZH, QUALITY_MODE_LABELS_ZH, FreeBudsClient

DEFAULT_MAC = "30:96:10:17:41:45"
_BT_LOCK = threading.Lock()


def earbuds_config_path() -> Path:
    return config_root() / "earbuds.json"


def load_earbuds_config() -> Dict[str, Any]:
    out = {"mac": DEFAULT_MAC, "name": "HUAWEI FreeBuds 6i", "notify_on_connect": True}
    try:
        data = json.loads(earbuds_config_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            if isinstance(data.get("mac"), str) and data["mac"].strip():
                out["mac"] = data["mac"].strip().upper()
            if isinstance(data.get("name"), str) and data["name"].strip():
                out["name"] = data["name"].strip()
            if type(data.get("notify_on_connect")) is bool:
                out["notify_on_connect"] = data["notify_on_connect"]
    except (OSError, ValueError):
        pass
    return out


def bluetooth_info(mac: str) -> Dict[str, Any]:
    info: Dict[str, Any] = {"paired": False, "trusted": False, "connected": False, "name": ""}
    try:
        res = subprocess.run(
            ["bluetoothctl", "info", mac],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        for line in res.stdout.splitlines():
            stripped = line.strip()
            if stripped.startswith("Name:"):
                info["name"] = stripped.split(":", 1)[1].strip()
            elif stripped.startswith("Paired:"):
                info["paired"] = stripped.endswith("yes")
            elif stripped.startswith("Trusted:"):
                info["trusted"] = stripped.endswith("yes")
            elif stripped.startswith("Connected:"):
                info["connected"] = stripped.endswith("yes")
    except Exception:
        pass
    return info


def _base_status(cfg: Dict[str, Any], bt: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "mac": cfg["mac"],
        "name": bt.get("name") or cfg["name"],
        "paired": bool(bt.get("paired")),
        "trusted": bool(bt.get("trusted")),
        "connected": bool(bt.get("connected")),
        "notify_on_connect": cfg["notify_on_connect"],
        "spp_ok": False,
        "error": "",
        "battery": {},
        "anc": {},
        "wear": {"left_in_ear": False, "right_in_ear": False, "in_ear": False},
        "auto_pause": False,
        "low_latency": False,
        "sound_quality": {"mode": "connectivity", "mode_label": "连接稳定优先"},
        "dual_connect": {"enabled": False, "devices": []},
        "anc_modes": [{"id": k, "label": v} for k, v in ANC_MODE_LABELS_ZH.items()],
        "anc_levels": [{"id": k, "label": v} for k, v in ANC_LEVEL_LABELS_ZH.items()],
        "quality_modes": [{"id": k, "label": v} for k, v in QUALITY_MODE_LABELS_ZH.items()],
        "updated_at": time.strftime("%H:%M:%S"),
    }


def _populate_from_client(out: Dict[str, Any], client: FreeBudsClient) -> Dict[str, Any]:
    out["battery"] = client.read_battery()
    out["anc"] = client.read_anc()
    for key, reader in (
        ("wear", "read_wear_state"),
        ("auto_pause", "read_auto_pause"),
        ("low_latency", "read_low_latency"),
        ("sound_quality", "read_sound_quality"),
    ):
        fn = getattr(client, reader, None)
        if callable(fn):
            try:
                out[key] = fn()
            except Exception:
                pass
    out["dual_connect"] = client.read_dual_connect()
    out["spp_ok"] = True
    out["connected"] = True
    out["updated_at"] = time.strftime("%H:%M:%S")
    return out


def _with_single_session(
    action: Optional[Callable[[FreeBudsClient], None]] = None,
    *,
    post_delay_s: float = 0.0,
    client_factory: Callable[[str], FreeBudsClient] = FreeBudsClient,
    bt_info_fn: Callable[[str], Dict[str, Any]] = bluetooth_info,
) -> Dict[str, Any]:
    cfg = load_earbuds_config()
    bt = bt_info_fn(cfg["mac"])
    out = _base_status(cfg, bt)
    if action is None and not out["connected"]:
        out["error"] = "耳机未通过蓝牙连接"
        return out
    with _BT_LOCK:
        try:
            with client_factory(cfg["mac"]) as client:
                if action is not None:
                    action(client)
                    if post_delay_s > 0:
                        time.sleep(post_delay_s)
                _populate_from_client(out, client)
        except Exception as exc:
            if action is not None:
                raise
            out["error"] = str(exc)
    return out


def earbuds_status(
    *,
    client_factory: Callable[[str], FreeBudsClient] = FreeBudsClient,
    bt_info_fn: Callable[[str], Dict[str, Any]] = bluetooth_info,
) -> Dict[str, Any]:
    return _with_single_session(client_factory=client_factory, bt_info_fn=bt_info_fn)


def set_anc_mode(
    mode: str,
    level: Optional[str] = None,
    *,
    client_factory: Callable[[str], FreeBudsClient] = FreeBudsClient,
    bt_info_fn: Callable[[str], Dict[str, Any]] = bluetooth_info,
) -> Dict[str, Any]:
    return _with_single_session(
        lambda client: client.set_anc(mode, level=level),
        client_factory=client_factory,
        bt_info_fn=bt_info_fn,
    )


def set_anc_level(
    level: str,
    *,
    client_factory: Callable[[str], FreeBudsClient] = FreeBudsClient,
    bt_info_fn: Callable[[str], Dict[str, Any]] = bluetooth_info,
) -> Dict[str, Any]:
    return set_anc_mode("cancellation", level=level, client_factory=client_factory, bt_info_fn=bt_info_fn)


def set_dual_connect_enabled(
    enabled: bool,
    *,
    client_factory: Callable[[str], FreeBudsClient] = FreeBudsClient,
    bt_info_fn: Callable[[str], Dict[str, Any]] = bluetooth_info,
) -> Dict[str, Any]:
    return _with_single_session(
        lambda client: client.set_dual_connect_enabled(enabled),
        post_delay_s=0.15,
        client_factory=client_factory,
        bt_info_fn=bt_info_fn,
    )


def set_dual_connect_device(
    mac_hex: str,
    connect: bool,
    *,
    client_factory: Callable[[str], FreeBudsClient] = FreeBudsClient,
    bt_info_fn: Callable[[str], Dict[str, Any]] = bluetooth_info,
) -> Dict[str, Any]:
    return _with_single_session(
        lambda client: client.dual_connect_action(mac_hex, connect),
        post_delay_s=0.5,
        client_factory=client_factory,
        bt_info_fn=bt_info_fn,
    )


def set_auto_pause(
    enabled: bool,
    *,
    client_factory: Callable[[str], FreeBudsClient] = FreeBudsClient,
    bt_info_fn: Callable[[str], Dict[str, Any]] = bluetooth_info,
) -> Dict[str, Any]:
    return _with_single_session(
        lambda client: client.set_auto_pause(enabled),
        client_factory=client_factory,
        bt_info_fn=bt_info_fn,
    )


def set_low_latency(
    enabled: bool,
    *,
    client_factory: Callable[[str], FreeBudsClient] = FreeBudsClient,
    bt_info_fn: Callable[[str], Dict[str, Any]] = bluetooth_info,
) -> Dict[str, Any]:
    return _with_single_session(
        lambda client: client.set_low_latency(enabled),
        post_delay_s=0.6,
        client_factory=client_factory,
        bt_info_fn=bt_info_fn,
    )


def set_sound_quality(
    mode: str,
    *,
    client_factory: Callable[[str], FreeBudsClient] = FreeBudsClient,
    bt_info_fn: Callable[[str], Dict[str, Any]] = bluetooth_info,
) -> Dict[str, Any]:
    return _with_single_session(
        lambda client: client.set_sound_quality(mode),
        client_factory=client_factory,
        bt_info_fn=bt_info_fn,
    )


def bt_connect() -> Dict[str, Any]:
    cfg = load_earbuds_config()
    res = subprocess.run(["bluetoothctl", "connect", cfg["mac"]], capture_output=True, text=True, timeout=12, check=False)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout or "蓝牙连接失败").strip())
    time.sleep(1.0)
    return earbuds_status()


def bt_disconnect() -> Dict[str, Any]:
    cfg = load_earbuds_config()
    res = subprocess.run(["bluetoothctl", "disconnect", cfg["mac"]], capture_output=True, text=True, timeout=8, check=False)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout or "蓝牙断开失败").strip())
    return earbuds_status()
