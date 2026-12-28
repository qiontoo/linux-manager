from __future__ import annotations

import shutil
import subprocess
from typing import Any

from linux_mgr.core.config import load_config
from linux_mgr.core.privilege import run_privileged
from linux_mgr.modules.power.rmechrevo import get_full_status, set_mode
from linux_mgr.modules.power.sensors import (
    read_ac_battery,
    read_backlight_percent,
    read_cpu_boost,
    read_dgpu_power_state,
    read_display_mode,
    read_hwmon_metrics,
    read_power_profile,
)


def get_power_snapshot(include_display: bool = True) -> dict[str, Any]:
    cfg = load_config()
    power_cfg = cfg["power"]
    socket_path = power_cfg["rmechrevo_socket"]
    dgpu_addr = power_cfg["dgpu_pci_address"]

    rmechrevo = get_full_status(socket_path=socket_path)
    hwmon = read_hwmon_metrics()
    supply = read_ac_battery()
    dgpu_state = read_dgpu_power_state(dgpu_addr)
    cpu_boost = read_cpu_boost()
    backlight_pct = read_backlight_percent()
    profile = read_power_profile()
    display_mode = read_display_mode() if include_display else None

    return {
        "rmechrevo": rmechrevo,
        "sensors": hwmon,
        "supply": supply,
        "dgpu": {
            "pci_address": dgpu_addr,
            "power_state": dgpu_state,
            "sleeping": dgpu_state.lower() == "d3cold",
        },
        "cpu_boost": cpu_boost,
        "power_profile": profile,
        "display": {
            "output": power_cfg["display_output"],
            "mode": display_mode,
            "brightness_percent": backlight_pct,
        },
    }


def switch_chassis_mode(mode: str, dry_run: bool = False) -> dict[str, Any]:
    cfg = load_config()
    return set_mode(mode, socket_path=cfg["power"]["rmechrevo_socket"], dry_run=dry_run)


def set_refresh_rate(refresh_hz: int, dry_run: bool = False) -> dict[str, Any]:
    cfg = load_config()
    output_name = cfg["power"]["display_output"]
    mode_spec = f"2560x1600@{refresh_hz}"
    if dry_run:
        return {"ok": True, "dry_run": True, "output": output_name, "mode": mode_spec}

    exe = shutil.which("kscreen-doctor")
    if not exe:
        raise RuntimeError("kscreen-doctor not found")
    proc = subprocess.run(
        [exe, f"output.{output_name}.mode.{mode_spec}"],
        capture_output=True,
        text=True,
        timeout=5.0,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"kscreen-doctor exited {proc.returncode}")
    return {"ok": True, "dry_run": False, "output": output_name, "mode": mode_spec}


def set_cpu_boost(enabled: bool, privilege_mode: str = "cli", dry_run: bool = False) -> dict[str, Any]:
    target_val = "1" if enabled else "0"
    if dry_run:
        return {"ok": True, "dry_run": True, "cpu_boost": enabled}

    proc = run_privileged(
        ["/bin/sh", "-c", f"echo {target_val} > /sys/devices/system/cpu/cpufreq/boost"],
        mode=privilege_mode,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"Failed to set CPU boost ({proc.returncode})")
    return {"ok": True, "dry_run": False, "cpu_boost": enabled}
