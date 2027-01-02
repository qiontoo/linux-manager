"""High-level peripheral service used by CLI, GUI bridge, and resident tray."""
from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import threading
import time
from typing import Any, Callable, Dict, Optional

from linux_mgr.core.paths import config_root

from .protocol import (
    KEY_SCAN_RATE_ALLOWED,
    KEY_SCAN_RATE_VALUES,
    LABEL_TO_POLLING_RATE,
    POLLING_RATE_LABELS,
    POLLING_SLOTS_FOR_SENSOR_MODE,
    SENSOR_MODE_LABELS_ZH,
    SENSOR_MODE_VALUES,
)
from .rapoo import RapooMouse
from .registry import find_model_by_pid
from .transport import enumerate_rapoo_endpoints

_IO_LOCK = threading.Lock()

DEFAULT_POWER_LINK: Dict[str, Any] = {
    "power_link_enabled": True,
    "ac_polling_rate": "2000Hz",
    "battery_polling_rate": "500Hz",
}


def default_backup_path() -> Path:
    return config_root() / "peripherals" / "rapoo-auto-backup.json"


def power_link_path() -> Path:
    return config_root() / "peripherals.json"


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def load_power_link() -> Dict[str, Any]:
    out = dict(DEFAULT_POWER_LINK)
    path = power_link_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return out
        if type(data.get("power_link_enabled")) is bool:
            out["power_link_enabled"] = data["power_link_enabled"]
        for key in ("ac_polling_rate", "battery_polling_rate"):
            val = data.get(key)
            if isinstance(val, str) and val in LABEL_TO_POLLING_RATE:
                out[key] = val
    except (OSError, ValueError):
        pass
    return out


def save_power_link(updates: Dict[str, Any]) -> Dict[str, Any]:
    current = load_power_link()
    if "power_link_enabled" in updates:
        val = updates["power_link_enabled"]
        if type(val) is not bool:
            raise ValueError("power_link_enabled 必须是布尔值")
        current["power_link_enabled"] = val
    for key in ("ac_polling_rate", "battery_polling_rate"):
        if key in updates:
            val = str(updates[key]).strip()
            if val not in LABEL_TO_POLLING_RATE:
                raise ValueError(f"{key} 不支持 '{val}'，可选：{list(LABEL_TO_POLLING_RATE.keys())}")
            current[key] = val
    _write_atomic(power_link_path(), json.dumps(current, indent=2, ensure_ascii=False) + "\n")
    return current


def list_mice() -> list[Dict[str, Any]]:
    endpoints = enumerate_rapoo_endpoints()
    result = []
    for ep in endpoints:
        model = find_model_by_pid(ep.product_id)
        result.append(
            {
                "path": ep.path,
                "vendor_id": f"0x{ep.vendor_id:04x}",
                "product_id": f"0x{ep.product_id:04x}",
                "interface_num": ep.interface_num,
                "is_config": ep.interface_num == 1,
                "name": ep.name,
                "model": model.model if model else "Rapoo 未知型号",
                "mcu": model.mcu if model else "",
                "sensor": model.sensor if model else "",
                "battery_mah": model.battery_mah if model else 0,
            }
        )
    return result


def _meta_payload(mouse: RapooMouse) -> Dict[str, Any]:
    model = mouse.model
    return {
        "model": model.model if model else mouse.endpoint.name,
        "vendor_id": f"0x{mouse.endpoint.vendor_id:04x}",
        "product_id": f"0x{mouse.endpoint.product_id:04x}",
        "path": mouse.endpoint.path,
        "mcu": model.mcu if model else "",
        "sensor": model.sensor if model else "",
        "battery_mah": model.battery_mah if model else 0,
        "link_mode": "USB 有线" if mouse.connection_type == 0xFF else "2.4GHz 接收器",
    }


def _capabilities_payload(settings_dict: Dict[str, Any]) -> Dict[str, Any]:
    poll_raw = settings_dict.get("polling_rate_raw", 1)
    allowed_modes = POLLING_SLOTS_FOR_SENSOR_MODE.get(poll_raw, list(SENSOR_MODE_VALUES.keys()))
    return {
        "polling_rates": list(POLLING_RATE_LABELS.values()),
        "key_scan_rates": [f"{KEY_SCAN_RATE_VALUES[i]}Hz" for i in KEY_SCAN_RATE_ALLOWED],
        "sensor_modes": [
            {"id": SENSOR_MODE_VALUES[v], "label": SENSOR_MODE_LABELS_ZH.get(SENSOR_MODE_VALUES[v], SENSOR_MODE_VALUES[v])}
            for v in allowed_modes
            if v in SENSOR_MODE_VALUES
        ],
        "liftoff_scale": settings_dict.get("liftoff_scale", []),
        "rf_protocols": [
            {"id": "turbo", "label": "Turbo（低延迟）"},
            {"id": "initial", "label": "Initial（省电兼容）"},
        ],
        "rf_boost_modes": [
            {"id": "adaptive", "label": "自适应"},
            {"id": "maximum", "label": "最大抗干扰"},
        ],
    }


def mouse_status(
    *,
    include_live: bool = True,
    live_timeout_s: float = 6.0,
    mouse_factory: Callable[[], RapooMouse] = RapooMouse,
) -> Dict[str, Any]:
    power_link = load_power_link()
    backup = default_backup_path()
    base: Dict[str, Any] = {
        "connected": False,
        "permission_error": False,
        "error": "",
        "device": {},
        "settings": {},
        "live": {},
        "capabilities": {},
        "power_link": power_link,
        "backup": {
            "path": str(backup),
            "exists": backup.is_file(),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(backup.stat().st_mtime))
            if backup.is_file()
            else "",
        },
        "updated_at": time.strftime("%H:%M:%S"),
    }
    endpoints = enumerate_rapoo_endpoints()
    if not any(ep.interface_num == 1 for ep in endpoints):
        base["error"] = "未检测到雷柏 VT3 V2（请插上 2.4GHz 接收器或 USB 数据线）"
        return base

    with _IO_LOCK:
        try:
            with mouse_factory() as mouse:
                settings_dict = asdict(mouse.get_settings())
                live = mouse.read_status(timeout_s=live_timeout_s) if include_live else {}
                base.update(
                    {
                        "connected": True,
                        "device": _meta_payload(mouse),
                        "settings": settings_dict,
                        "live": live or {},
                        "capabilities": _capabilities_payload(settings_dict),
                    }
                )
        except PermissionError as exc:
            base["permission_error"] = True
            base["error"] = str(exc)
        except Exception as exc:
            base["error"] = str(exc)
    return base


def _ensure_auto_backup(mouse: RapooMouse) -> Optional[Path]:
    backup = default_backup_path()
    if backup.is_file():
        return None
    mouse.backup_to_file(backup)
    return backup


def mouse_apply_settings(
    changes: Dict[str, Any],
    *,
    dry_run: bool = False,
    mouse_factory: Callable[[], RapooMouse] = RapooMouse,
) -> Dict[str, Any]:
    if not changes:
        raise ValueError("没有需要修改的参数")
    applied: list[str] = []
    if dry_run:
        return {"dry_run": True, "planned": dict(changes), "applied": []}

    with _IO_LOCK:
        with mouse_factory() as mouse:
            backup_created = _ensure_auto_backup(mouse)
            if "dpi_stage" in changes:
                mouse.set_dpi_stage(int(changes["dpi_stage"]))
                applied.append("dpi_stage")
            if "stage_dpi" in changes:
                item = changes["stage_dpi"]
                mouse.set_stage_dpi(int(item["stage"]), int(item["dpi"]))
                applied.append(f"stage_dpi[{item['stage']}]")
            if "polling_rate" in changes:
                mouse.set_polling_rate(changes["polling_rate"])
                applied.append("polling_rate")
            if "sensor_mode" in changes:
                mouse.set_sensor_mode(
                    changes["sensor_mode"],
                    polling_rate=changes.get("polling_rate"),
                )
                applied.append("sensor_mode")
            if "key_scan_rate" in changes:
                mouse.set_key_scan_rate(changes["key_scan_rate"])
                applied.append("key_scan_rate")
            if "liftoff_mm" in changes:
                mouse.set_liftoff(float(changes["liftoff_mm"]))
                applied.append("liftoff_mm")
            elif "liftoff_index" in changes:
                mouse.set_liftoff(int(changes["liftoff_index"]))
                applied.append("liftoff_index")
            if "angle" in changes:
                mouse.set_angle(int(changes["angle"]))
                applied.append("angle")
            if "motion_sync" in changes:
                mouse.set_motion_sync(bool(changes["motion_sync"]))
                applied.append("motion_sync")
            if "glass_tracking" in changes:
                mouse.set_glass_tracking(bool(changes["glass_tracking"]))
                applied.append("glass_tracking")
            if "linear_correction" in changes or "ripple_correction" in changes:
                mouse.set_corrections(
                    linear=bool(changes["linear_correction"]) if "linear_correction" in changes else None,
                    ripple=bool(changes["ripple_correction"]) if "ripple_correction" in changes else None,
                )
                applied.append("corrections")
            if "debounce_press_ms" in changes or "debounce_release_ms" in changes:
                mouse.set_debounce(
                    press_ms=int(changes["debounce_press_ms"]) if "debounce_press_ms" in changes else None,
                    release_ms=int(changes["debounce_release_ms"]) if "debounce_release_ms" in changes else None,
                )
                applied.append("debounce")
            if "rf_protocol" in changes:
                mouse.set_rf_protocol(changes["rf_protocol"])
                applied.append("rf_protocol")
            if "rf_boost" in changes:
                mouse.set_rf_boost(changes["rf_boost"])
                applied.append("rf_boost")
            if "sleep_time_minutes" in changes:
                mouse.set_sleep_time(int(changes["sleep_time_minutes"]))
                applied.append("sleep_time_minutes")
            if "low_battery_light" in changes:
                mouse.set_low_battery_light(bool(changes["low_battery_light"]))
                applied.append("low_battery_light")
            settings_dict = asdict(mouse.get_settings())
            return {
                "dry_run": False,
                "applied": applied,
                "auto_backup_created": str(backup_created) if backup_created else "",
                "device": _meta_payload(mouse),
                "settings": settings_dict,
                "capabilities": _capabilities_payload(settings_dict),
            }


def mouse_backup(
    path: Optional[Path] = None,
    *,
    mouse_factory: Callable[[], RapooMouse] = RapooMouse,
) -> Dict[str, Any]:
    target = Path(path) if path else default_backup_path()
    with _IO_LOCK:
        with mouse_factory() as mouse:
            settings = mouse.backup_to_file(target)
    return {"path": str(target), "settings": asdict(settings)}


def mouse_restore(
    path: Optional[Path] = None,
    *,
    dry_run: bool = False,
    mouse_factory: Callable[[], RapooMouse] = RapooMouse,
) -> Dict[str, Any]:
    target = Path(path) if path else default_backup_path()
    if not target.is_file():
        raise FileNotFoundError(f"未找到备份文件：{target}")
    if dry_run:
        data = json.loads(target.read_text(encoding="utf-8"))
        return {"dry_run": True, "path": str(target), "preview": data}
    with _IO_LOCK:
        with mouse_factory() as mouse:
            restored = mouse.restore_from_file(target)
    return {"dry_run": False, "path": str(target), "restored": restored}


def apply_power_link(
    ac_online: bool,
    *,
    force: bool = False,
    mouse_factory: Callable[[], RapooMouse] = RapooMouse,
) -> Dict[str, Any]:
    """Apply AC/battery polling rate linkage once (no periodic polling)."""
    cfg = load_power_link()
    if not cfg["power_link_enabled"] and not force:
        return {"action": "disabled", "target": "", "ac_online": ac_online}
    target = cfg["ac_polling_rate"] if ac_online else cfg["battery_polling_rate"]
    target_raw = LABEL_TO_POLLING_RATE[target]
    endpoints = enumerate_rapoo_endpoints()
    if not any(ep.interface_num == 1 for ep in endpoints):
        return {"action": "not_connected", "target": target, "ac_online": ac_online}
    with _IO_LOCK:
        try:
            with mouse_factory() as mouse:
                current_raw = mouse.get_polling_rate_raw()
                if current_raw == target_raw:
                    return {"action": "unchanged", "target": target, "ac_online": ac_online}
                backup_created = _ensure_auto_backup(mouse)
                mouse.set_polling_rate(target_raw)
                return {
                    "action": "applied",
                    "target": target,
                    "previous": POLLING_RATE_LABELS.get(current_raw, str(current_raw)),
                    "ac_online": ac_online,
                    "auto_backup_created": str(backup_created) if backup_created else "",
                }
        except Exception as exc:
            return {"action": "error", "target": target, "ac_online": ac_online, "error": str(exc)}
