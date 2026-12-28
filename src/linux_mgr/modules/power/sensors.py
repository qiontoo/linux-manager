from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
ACTIVE_MODE_RE = re.compile(r"\d+:(\d+x\d+@[\d.]+)\*")


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except Exception:
        return None


def _read_int(path: Path) -> int | None:
    raw = _read_text(path)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def find_hwmon_by_name(target_name: str, hwmon_root: Path = Path("/sys/class/hwmon")) -> Path | None:
    if not hwmon_root.exists():
        return None
    for entry in sorted(hwmon_root.iterdir()):
        if _read_text(entry / "name") == target_name:
            return entry
    return None


def read_hwmon_metrics(hwmon_root: Path = Path("/sys/class/hwmon")) -> dict[str, Any]:
    metrics: dict[str, Any] = {
        "cpu_temp_c": None,
        "igpu_temp_c": None,
        "uniwill_gpu_temp_c": None,
        "apu_ppt_w": None,
        "fan_main_rpm": None,
        "fan_secondary_rpm": None,
    }

    k10 = find_hwmon_by_name("k10temp", hwmon_root)
    if k10:
        val = _read_int(k10 / "temp1_input")
        if val is not None:
            metrics["cpu_temp_c"] = round(val / 1000.0, 1)

    amdgpu = find_hwmon_by_name("amdgpu", hwmon_root)
    if amdgpu:
        ppt = _read_int(amdgpu / "power1_input")
        if ppt is not None:
            metrics["apu_ppt_w"] = round(ppt / 1_000_000.0, 2)
        edge = _read_int(amdgpu / "temp1_input")
        if edge is not None:
            metrics["igpu_temp_c"] = round(edge / 1000.0, 1)

    uniwill = find_hwmon_by_name("uniwill", hwmon_root)
    if uniwill:
        fan1 = _read_int(uniwill / "fan1_input")
        fan2 = _read_int(uniwill / "fan2_input")
        if fan1 is not None:
            metrics["fan_main_rpm"] = fan1
        if fan2 is not None:
            metrics["fan_secondary_rpm"] = fan2
        if metrics["cpu_temp_c"] is None:
            t1 = _read_int(uniwill / "temp1_input")
            if t1 is not None:
                metrics["cpu_temp_c"] = round(t1 / 1000.0, 1)
        t2 = _read_int(uniwill / "temp2_input")
        if t2 is not None:
            metrics["uniwill_gpu_temp_c"] = round(t2 / 1000.0, 1)

    return metrics


def read_dgpu_power_state(pci_address: str = "0000:01:00.0") -> str:
    """Read dGPU PCI power_state strictly from sysfs without waking the GPU."""
    path = Path("/sys/bus/pci/devices") / pci_address / "power_state"
    return _read_text(path) or "unknown"


def read_ac_battery(power_supply_root: Path = Path("/sys/class/power_supply")) -> dict[str, Any]:
    ac_online = _read_int(power_supply_root / "AC0" / "online")
    bat_status = _read_text(power_supply_root / "BAT0" / "status")
    bat_capacity = _read_int(power_supply_root / "BAT0" / "capacity")
    return {
        "ac_online": bool(ac_online) if ac_online is not None else None,
        "battery_status": bat_status or "unknown",
        "battery_capacity": bat_capacity,
    }


def read_cpu_boost(boost_path: Path = Path("/sys/devices/system/cpu/cpufreq/boost")) -> bool | None:
    val = _read_int(boost_path)
    return bool(val) if val is not None else None


def read_backlight_percent(backlight_root: Path = Path("/sys/class/backlight")) -> int | None:
    preferred = [backlight_root / "amdgpu_bl1", backlight_root / "amdgpu_bl0"]
    candidates = [p for p in preferred if p.exists()]
    if not candidates and backlight_root.exists():
        candidates = [p for p in sorted(backlight_root.iterdir()) if p.is_dir()]
    for device in candidates:
        cur = _read_int(device / "brightness")
        maximum = _read_int(device / "max_brightness")
        if cur is not None and maximum and maximum > 0:
            return round(cur * 100 / maximum)
    return None


def read_power_profile() -> str | None:
    exe = shutil.which("powerprofilesctl")
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "get"], capture_output=True, text=True, timeout=2.0, check=False)
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        return None
    return None


def parse_kscreen_active_mode(output: str) -> str | None:
    clean = ANSI_RE.sub("", output)
    match = ACTIVE_MODE_RE.search(clean)
    return match.group(1) if match else None


def read_display_mode() -> str | None:
    exe = shutil.which("kscreen-doctor")
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "-o"], capture_output=True, text=True, timeout=2.5, check=False)
        if proc.returncode == 0:
            return parse_kscreen_active_mode(proc.stdout)
    except Exception:
        return None
    return None
