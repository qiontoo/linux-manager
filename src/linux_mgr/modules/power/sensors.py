from __future__ import annotations

import functools
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
ACTIVE_MODE_RE = re.compile(r"\d+:(\d+x\d+@[\d.]+)\*")
_LAST_CPU_SAMPLE: tuple[int, int] | None = None
_SKIP_FS_TYPES = frozenset({"squashfs", "tmpfs", "devtmpfs", "overlay", "efivarfs", "iso9660"})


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
        "nvme_temp_c": None,
        "ram_temp_c": None,
        "wifi_temp_c": None,
        "acpi_temp_c": None,
        "apu_ppt_w": None,
        "fan_main_rpm": None,
        "fan_secondary_rpm": None,
        "temperatures": [],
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

    nvme = find_hwmon_by_name("nvme", hwmon_root)
    if nvme:
        val = _read_int(nvme / "temp1_input")
        if val is not None:
            metrics["nvme_temp_c"] = round(val / 1000.0, 1)

    spd = find_hwmon_by_name("spd5118", hwmon_root)
    if spd:
        val = _read_int(spd / "temp1_input")
        if val is not None:
            metrics["ram_temp_c"] = round(val / 1000.0, 1)

    if hwmon_root.exists():
        for entry in sorted(hwmon_root.iterdir()):
            name = _read_text(entry / "name") or ""
            if name.startswith(("mt7921", "iwlwifi", "ath11k")):
                val = _read_int(entry / "temp1_input")
                if val is not None:
                    metrics["wifi_temp_c"] = round(val / 1000.0, 1)
                    break

    acpi = find_hwmon_by_name("acpitz", hwmon_root)
    if acpi:
        val = _read_int(acpi / "temp1_input")
        if val is not None:
            metrics["acpi_temp_c"] = round(val / 1000.0, 1)

    temp_specs = [
        ("cpu", "CPU (Tctl)", metrics["cpu_temp_c"]),
        ("igpu", "核显 (AMD)", metrics["igpu_temp_c"]),
        ("dgpu_ec", "独显传感 (EC)", metrics["uniwill_gpu_temp_c"]),
        ("nvme", "NVMe 固态", metrics["nvme_temp_c"]),
        ("ram", "内存 (DDR5)", metrics["ram_temp_c"]),
        ("wifi", "Wi-Fi 网卡", metrics["wifi_temp_c"]),
        ("acpi", "主板 ACPI", metrics["acpi_temp_c"]),
    ]
    metrics["temperatures"] = [
        {"id": tid, "label": label, "temp_c": temp_c}
        for tid, label, temp_c in temp_specs
        if temp_c is not None
    ]

    return metrics


def _parse_proc_stat_cpu(text: str) -> tuple[int, int] | None:
    for line in text.splitlines():
        if line.startswith("cpu "):
            parts = line.split()[1:]
            if len(parts) < 4:
                return None
            try:
                nums = [int(p) for p in parts]
            except ValueError:
                return None
            total = sum(nums)
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
            return total, idle
    return None


def compute_cpu_percent(prev: tuple[int, int], curr: tuple[int, int]) -> float | None:
    delta_total = curr[0] - prev[0]
    delta_idle = curr[1] - prev[1]
    if delta_total <= 0:
        return None
    usage = (1.0 - (delta_idle / delta_total)) * 100.0
    return round(max(0.0, min(100.0, usage)), 1)


def read_cpu_metrics(
    proc_stat: Path = Path("/proc/stat"),
    loadavg_path: Path = Path("/proc/loadavg"),
    sample_interval_s: float = 0.1,
) -> dict[str, Any]:
    global _LAST_CPU_SAMPLE
    usage_percent: float | None = None
    is_default = proc_stat == Path("/proc/stat")

    raw1 = _read_text(proc_stat)
    sample1 = _parse_proc_stat_cpu(raw1) if raw1 else None
    if sample1 is not None:
        if is_default and _LAST_CPU_SAMPLE is not None:
            usage_percent = compute_cpu_percent(_LAST_CPU_SAMPLE, sample1)
            _LAST_CPU_SAMPLE = sample1
        else:
            if sample_interval_s > 0:
                time.sleep(sample_interval_s)
            raw2 = _read_text(proc_stat)
            sample2 = _parse_proc_stat_cpu(raw2) if raw2 else None
            if sample2 is not None:
                usage_percent = compute_cpu_percent(sample1, sample2)
                if is_default:
                    _LAST_CPU_SAMPLE = sample2
            elif is_default:
                _LAST_CPU_SAMPLE = sample1

    load_1m: float | None = None
    load_5m: float | None = None
    load_15m: float | None = None
    raw_load = _read_text(loadavg_path)
    if raw_load:
        parts = raw_load.split()
        if len(parts) >= 3:
            try:
                load_1m = round(float(parts[0]), 2)
                load_5m = round(float(parts[1]), 2)
                load_15m = round(float(parts[2]), 2)
            except ValueError:
                pass

    return {
        "usage_percent": usage_percent,
        "cores": os.cpu_count(),
        "load_1m": load_1m,
        "load_5m": load_5m,
        "load_15m": load_15m,
    }


def read_memory_metrics(meminfo_path: Path = Path("/proc/meminfo")) -> dict[str, Any]:
    values: dict[str, int] = {}
    raw = _read_text(meminfo_path)
    if raw:
        for line in raw.splitlines():
            if ":" not in line:
                continue
            key, rest = line.split(":", 1)
            tokens = rest.strip().split()
            if not tokens:
                continue
            try:
                values[key.strip()] = int(tokens[0])
            except ValueError:
                continue

    kb_per_gib = 1024 * 1024
    mem_total = values.get("MemTotal")
    mem_avail = values.get("MemAvailable")
    if mem_avail is None and mem_total is not None and "MemFree" in values:
        mem_avail = values["MemFree"]

    total_gb: float | None = None
    used_gb: float | None = None
    available_gb: float | None = None
    used_percent: float | None = None
    if mem_total is not None and mem_total > 0 and mem_avail is not None:
        used_kb = max(0, mem_total - mem_avail)
        total_gb = round(mem_total / kb_per_gib, 1)
        used_gb = round(used_kb / kb_per_gib, 1)
        available_gb = round(mem_avail / kb_per_gib, 1)
        used_percent = round(used_kb * 100.0 / mem_total, 1)

    swap_total = values.get("SwapTotal")
    swap_free = values.get("SwapFree")
    swap_total_gb: float | None = None
    swap_used_gb: float | None = None
    swap_used_percent: float | None = None
    if swap_total is not None and swap_free is not None:
        swap_used_kb = max(0, swap_total - swap_free)
        swap_total_gb = round(swap_total / kb_per_gib, 1)
        swap_used_gb = round(swap_used_kb / kb_per_gib, 1)
        swap_used_percent = round(swap_used_kb * 100.0 / swap_total, 1) if swap_total > 0 else 0.0

    return {
        "total_gb": total_gb,
        "used_gb": used_gb,
        "available_gb": available_gb,
        "used_percent": used_percent,
        "swap_total_gb": swap_total_gb,
        "swap_used_gb": swap_used_gb,
        "swap_used_percent": swap_used_percent,
    }


def read_igpu_metrics(drm_root: Path = Path("/sys/class/drm")) -> dict[str, Any]:
    empty: dict[str, Any] = {
        "available": False,
        "card": None,
        "usage_percent": None,
        "vram_used_mb": None,
        "vram_total_mb": None,
        "vram_percent": None,
        "gtt_used_mb": None,
        "gtt_total_mb": None,
    }
    if not drm_root.exists():
        return empty

    bytes_per_mib = 1024 * 1024
    for entry in sorted(drm_root.glob("card[0-9]*")):
        if "-" in entry.name:
            continue
        dev = entry / "device"
        vendor = (_read_text(dev / "vendor") or "").lower()
        if vendor != "0x1002":
            continue
        busy = _read_int(dev / "gpu_busy_percent")
        vram_used = _read_int(dev / "mem_info_vram_used")
        vram_total = _read_int(dev / "mem_info_vram_total")
        gtt_used = _read_int(dev / "mem_info_gtt_used")
        gtt_total = _read_int(dev / "mem_info_gtt_total")

        vram_used_mb = round(vram_used / bytes_per_mib) if vram_used is not None else None
        vram_total_mb = round(vram_total / bytes_per_mib) if vram_total is not None else None
        vram_percent = (
            round(vram_used * 100.0 / vram_total, 1)
            if vram_used is not None and vram_total is not None and vram_total > 0
            else None
        )
        gtt_used_mb = round(gtt_used / bytes_per_mib) if gtt_used is not None else None
        gtt_total_mb = round(gtt_total / bytes_per_mib) if gtt_total is not None else None

        return {
            "available": True,
            "card": entry.name,
            "usage_percent": busy,
            "vram_used_mb": vram_used_mb,
            "vram_total_mb": vram_total_mb,
            "vram_percent": vram_percent,
            "gtt_used_mb": gtt_used_mb,
            "gtt_total_mb": gtt_total_mb,
        }

    return empty


def read_disk_metrics(mounts_path: Path = Path("/proc/mounts")) -> list[dict[str, Any]]:
    raw = _read_text(mounts_path)
    if not raw:
        return []

    by_device: dict[str, tuple[str, str]] = {}
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        device, mountpoint_raw, fstype = parts[0], parts[1], parts[2]
        if not device.startswith("/dev/") or device.startswith("/dev/loop"):
            continue
        if fstype in _SKIP_FS_TYPES:
            continue
        mountpoint = mountpoint_raw.replace("\\040", " ")
        if mountpoint.startswith(("/snap/", "/var/snap/")):
            continue

        existing = by_device.get(device)
        if existing is None:
            by_device[device] = (mountpoint, fstype)
        else:
            prev_mp, _ = existing
            if prev_mp != "/" and (mountpoint == "/" or len(mountpoint) < len(prev_mp)):
                by_device[device] = (mountpoint, fstype)

    bytes_per_gib = 1024**3
    bytes_per_mib = 1024**2
    disks: list[dict[str, Any]] = []
    for device, (mountpoint, fstype) in by_device.items():
        try:
            usage = shutil.disk_usage(mountpoint)
        except OSError:
            continue
        used_percent = round(usage.used * 100.0 / usage.total, 1) if usage.total > 0 else 0.0
        disks.append(
            {
                "mountpoint": mountpoint,
                "device": device,
                "fstype": fstype,
                "total_gb": round(usage.total / bytes_per_gib, 1),
                "used_gb": round(usage.used / bytes_per_gib, 1),
                "free_gb": round(usage.free / bytes_per_gib, 1),
                "total_mb": round(usage.total / bytes_per_mib),
                "used_mb": round(usage.used / bytes_per_mib),
                "free_mb": round(usage.free / bytes_per_mib),
                "used_percent": used_percent,
            }
        )

    def _sort_key(item: dict[str, Any]) -> tuple[int, str]:
        mp = item["mountpoint"]
        if mp == "/":
            return (0, mp)
        if mp == "/home":
            return (1, mp)
        if mp == "/boot/efi":
            return (3, mp)
        return (2, mp)

    disks.sort(key=_sort_key)
    return disks


def read_dgpu_power_state(pci_address: str = "0000:01:00.0") -> str:
    """Read dGPU PCI power_state strictly from sysfs without waking the GPU."""
    path = Path("/sys/bus/pci/devices") / pci_address / "power_state"
    return _read_text(path) or "unknown"


@functools.lru_cache(maxsize=1)
def _read_static_hardware() -> dict[str, Any]:
    cpu_model = ""
    raw_cpu = _read_text(Path("/proc/cpuinfo")) or ""
    for line in raw_cpu.splitlines():
        if line.startswith("model name") and ":" in line:
            val = line.split(":", 1)[1].strip()
            cpu_model = re.sub(r"\s+with\s+Radeon\s+Graphics$", "", val, flags=re.IGNORECASE).strip()
            break

    nvme_models: list[str] = []
    block_root = Path("/sys/block")
    if block_root.exists():
        for model_path in sorted(block_root.glob("nvme*/device/model")):
            model = _read_text(model_path)
            if model and model not in nvme_models:
                nvme_models.append(model)

    os_name = ""
    raw_os = _read_text(Path("/etc/os-release")) or ""
    for line in raw_os.splitlines():
        if line.startswith("PRETTY_NAME="):
            os_name = line.split("=", 1)[1].strip().strip('"').strip("'")
            break

    return {
        "cpu_model": cpu_model,
        "nvme_models": nvme_models,
        "os_name": os_name,
        "kernel": platform.release(),
        "dmi_product": _read_text(Path("/sys/devices/virtual/dmi/id/product_name")) or "",
    }


def read_hardware_info(rmechrevo_hw: dict[str, Any] | None = None) -> dict[str, Any]:
    static = _read_static_hardware()
    rm_hw = rmechrevo_hw or {}
    return {
        "product_name": str(rm_hw.get("product_name") or static["dmi_product"] or "Linux 主机"),
        "cpu_model": str(rm_hw.get("cpu_model") or static["cpu_model"] or ""),
        "dgpu_model": str(rm_hw.get("gpu_model") or ""),
        "nvme_model": " / ".join(static["nvme_models"]),
        "os_name": str(static["os_name"] or ""),
        "kernel": str(static["kernel"] or ""),
        "bios_version": str(rm_hw.get("bios_version") or ""),
        "ec_version": str(rm_hw.get("ec_version") or ""),
    }


def read_top_processes(limit: int = 5) -> dict[str, list[dict[str, Any]]]:
    try:
        proc = subprocess.run(
            ["ps", "-eo", "pid=,comm=,pcpu=,pmem=,rss=", "--no-headers"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except Exception:
        return {"by_memory": [], "by_cpu": []}
    if proc.returncode != 0:
        return {"by_memory": [], "by_cpu": []}

    rows: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        try:
            pid = int(parts[0])
            name = parts[1]
            cpu_pct = round(float(parts[2]), 1)
            mem_pct = round(float(parts[3]), 1)
            rss_kb = int(parts[4])
        except ValueError:
            continue
        rows.append(
            {
                "pid": pid,
                "name": name,
                "cpu_percent": cpu_pct,
                "mem_percent": mem_pct,
                "rss_mb": round(rss_kb / 1024.0, 1),
            }
        )

    by_memory = sorted(rows, key=lambda r: r["rss_mb"], reverse=True)[:limit]
    by_cpu = sorted(rows, key=lambda r: r["cpu_percent"], reverse=True)[:limit]
    return {"by_memory": by_memory, "by_cpu": by_cpu}


def read_dgpu_processes(proc_root: Path = Path("/proc")) -> list[dict[str, Any]]:
    """Inspect /proc/<pid>/fd strictly without calling nvidia-smi."""
    if not proc_root.exists():
        return []
    found: dict[int, dict[str, Any]] = {}
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        fd_dir = entry / "fd"
        if not fd_dir.is_dir():
            continue
        try:
            fd_entries = list(fd_dir.iterdir())
        except OSError:
            continue
        uses_nvidia = False
        for fd in fd_entries:
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if target.startswith("/dev/nvidia"):
                uses_nvidia = True
                break
        if uses_nvidia:
            pid = int(entry.name)
            name = _read_text(entry / "comm") or str(pid)
            found[pid] = {"pid": pid, "name": name}
    return sorted(found.values(), key=lambda x: x["name"].lower())


def parse_windows_boot_entry(output: str) -> dict[str, str] | None:
    pattern = re.compile(r"^Boot([0-9A-Fa-f]{4})\*?\s+(.+)$")
    for line in (output or "").splitlines():
        match = pattern.match(line.strip())
        if not match:
            continue
        boot_num, rest = match.group(1).upper(), match.group(2)
        if "windows boot manager" in rest.lower():
            label = rest.split("\t", 1)[0].strip() or "Windows Boot Manager"
            return {"boot_num": boot_num, "label": label}
    return None


@functools.lru_cache(maxsize=1)
def find_windows_boot_entry() -> dict[str, str] | None:
    exe = shutil.which("efibootmgr")
    if not exe:
        return None
    try:
        proc = subprocess.run([exe], capture_output=True, text=True, timeout=2.5, check=False)
        if proc.returncode == 0:
            return parse_windows_boot_entry(proc.stdout)
    except Exception:
        return None
    return None


def read_ac_battery(power_supply_root: Path = Path("/sys/class/power_supply")) -> dict[str, Any]:
    ac_online = _read_int(power_supply_root / "AC0" / "online")
    bat_status = _read_text(power_supply_root / "BAT0" / "status")
    bat_capacity = _read_int(power_supply_root / "BAT0" / "capacity")
    return {
        "ac_online": bool(ac_online) if ac_online is not None else None,
        "battery_status": bat_status or "unknown",
        "battery_capacity": bat_capacity,
    }


def read_cpu_boost(
    boost_path: Path = Path("/sys/devices/system/cpu/cpufreq/boost"),
    cpufreq_root: Path | None = None,
) -> bool | None:
    global_val = _read_int(boost_path)
    if global_val == 0:
        return False
    root = cpufreq_root if cpufreq_root is not None else boost_path.parent
    if root.exists():
        policy_vals: list[int] = []
        for path in sorted(root.glob("policy*/boost")):
            val = _read_int(path)
            if val is not None:
                policy_vals.append(val)
        if policy_vals:
            return any(val != 0 for val in policy_vals)
    return bool(global_val) if global_val is not None else None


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


def parse_kscreen_internal_output(raw_json: str) -> str | None:
    try:
        data = json.loads(raw_json)
    except (ValueError, TypeError):
        return None
    fallback: str | None = None
    for out in data.get("outputs") or []:
        name = out.get("name", "")
        if not name.startswith("eDP-"):
            continue
        if out.get("connected"):
            if out.get("enabled"):
                return name
            if fallback is None:
                fallback = name
    return fallback


def detect_internal_display_output(fallback: str | None = None) -> str | None:
    exe = shutil.which("kscreen-doctor")
    if not exe:
        return fallback
    try:
        proc = subprocess.run([exe, "-j"], capture_output=True, text=True, timeout=2.5, check=False)
        if proc.returncode == 0:
            detected = parse_kscreen_internal_output(proc.stdout)
            if detected:
                return detected
    except Exception:
        return fallback
    return fallback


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
