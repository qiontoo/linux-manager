from __future__ import annotations

import os
import shutil
import signal
import subprocess
from typing import Any

from linux_mgr.core.config import load_config
from linux_mgr.modules.power import dgpu, gpu, tuning
from linux_mgr.core.privilege import run_privileged
from linux_mgr.modules.power.rmechrevo import get_full_status, set_battery_limit, set_mode
from linux_mgr.modules.power.top_apps import group_gpu_clients
from linux_mgr.modules.power.sensors import (
    detect_internal_display_output,
    find_windows_boot_entry,
    read_ac_battery,
    read_backlight_percent,
    read_cpu_boost,
    read_cpu_metrics,
    read_dgpu_power_state,
    read_dgpu_processes,
    read_disk_metrics,
    read_display_mode,
    read_hardware_info,
    read_hwmon_metrics,
    read_igpu_metrics,
    read_memory_metrics,
    read_power_profile,
    read_top_processes,
)


def _as_watts(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def summarize_power(
    apu_w: Any,
    dgpu_w: Any,
    battery_w: Any,
    ac_online: bool | None,
) -> dict[str, Any]:
    apu = _as_watts(apu_w)
    discrete = _as_watts(dgpu_w)
    battery = _as_watts(battery_w)
    total: float | None = None
    source = "battery" if ac_online is False else "ac"
    if ac_online is False:
        # On battery the pack discharge is the whole-machine draw.
        if battery is not None and battery != 0:
            total = round(abs(battery), 1)
        else:
            parts = [w for w in (apu, discrete) if w is not None]
            total = round(sum(parts), 1) if parts else None
    else:
        parts = [w for w in (apu, discrete) if w is not None]
        if parts:
            total = sum(parts)
            if battery is not None and battery > 0:
                total += battery
            total = round(total, 1)
    return {
        "apu_w": round(apu, 1) if apu is not None else None,
        "dgpu_w": round(discrete, 1) if discrete is not None else None,
        "battery_w": round(battery, 1) if battery is not None else None,
        "total_w": total,
        "source": source,
    }


def get_power_snapshot(include_display: bool = True) -> dict[str, Any]:
    cfg = load_config()
    power_cfg = cfg["power"]
    socket_path = power_cfg["rmechrevo_socket"]
    dgpu_addr = power_cfg["dgpu_pci_address"]

    rmechrevo = get_full_status(socket_path=socket_path)
    rmechrevo["tuning_presets"] = tuning.list_presets()
    hwmon = read_hwmon_metrics()
    cpu = read_cpu_metrics()
    memory = read_memory_metrics()
    igpu = read_igpu_metrics()
    disks = read_disk_metrics()
    supply = read_ac_battery()
    dgpu_state = read_dgpu_power_state(dgpu_addr)
    sleeping = dgpu_state.lower() in ("d3cold", "d3hot")
    dgpu_metrics = dgpu.read_metrics(dgpu_addr, dgpu_state, rmechrevo.get("gpu_mode_code"),
                                     bool(rmechrevo.get("dgpu_power_unknown")))
    usage = dgpu_metrics.get("usage_percent")
    dgpu_power_w = dgpu_metrics.get("power_w")
    battery_info = rmechrevo.get("battery_info") if isinstance(rmechrevo.get("battery_info"), dict) else {}
    power = summarize_power(
        hwmon.get("apu_ppt_w"),
        dgpu_power_w,
        battery_info.get("power_w"),
        supply.get("ac_online"),
    )
    clients = [] if sleeping else read_dgpu_processes()
    cpu_boost = read_cpu_boost()
    backlight_pct = read_backlight_percent()
    profile = read_power_profile()
    display_output = (
        detect_internal_display_output(fallback=power_cfg["display_output"])
        if include_display
        else power_cfg["display_output"]
    )
    display_mode = read_display_mode() if include_display else None

    return {
        "rmechrevo": rmechrevo,
        "gpu_policy": gpu.snapshot(rmechrevo, supply.get("ac_online")),
        "hardware": read_hardware_info(rmechrevo.get("hardware_info")),
        "sensors": hwmon,
        "cpu": cpu,
        "memory": memory,
        "igpu": igpu,
        "disks": disks,
        "processes": read_top_processes(limit=5),
        "dgpu_processes": clients,
        "dgpu_apps": group_gpu_clients(clients),
        "windows_boot": find_windows_boot_entry(),
        "supply": supply,
        "power": power,
        "dgpu": {
            "pci_address": dgpu_addr,
            "power_state": dgpu_state,
            "sleeping": sleeping,
            "usage_percent": usage,
            "power_w": dgpu_power_w,
        },
        "cpu_boost": cpu_boost,
        "power_profile": profile,
        "display": {
            "output": display_output,
            "mode": display_mode,
            "brightness_percent": backlight_pct,
        },
    }


def switch_chassis_mode(mode: str, dry_run: bool = False) -> dict[str, Any]:
    cfg = load_config()
    return set_mode(mode, socket_path=cfg["power"]["rmechrevo_socket"], dry_run=dry_run)


def set_refresh_rate(refresh_hz: int, dry_run: bool = False) -> dict[str, Any]:
    cfg = load_config()
    output_name = detect_internal_display_output(fallback=cfg["power"]["display_output"])
    if not output_name:
        raise RuntimeError("未检测到已连接的内屏 (eDP-*)")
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

    restore_max = (
        '    d=$(dirname "$f")\n'
        '    [ -r "$d/cpuinfo_max_freq" ] && [ -w "$d/scaling_max_freq" ] && cat "$d/cpuinfo_max_freq" > "$d/scaling_max_freq"\n'
        if enabled
        else ""
    )
    script = (
        "set -e\n"
        "found=0\n"
        "for f in /sys/devices/system/cpu/cpufreq/policy*/boost; do\n"
        '  [ -e "$f" ] || continue\n'
        "  found=1\n"
        "  break\n"
        "done\n"
        'if [ "$found" = "1" ]; then\n'
        "  [ -w /sys/devices/system/cpu/cpufreq/boost ] && echo 1 > /sys/devices/system/cpu/cpufreq/boost\n"
        "  for f in /sys/devices/system/cpu/cpufreq/policy*/boost; do\n"
        f'    [ -w "$f" ] && echo {target_val} > "$f"\n'
        f"{restore_max}"
        "  done\n"
        "else\n"
        f"  echo {target_val} > /sys/devices/system/cpu/cpufreq/boost\n"
        "fi\n"
    )
    proc = run_privileged(["/bin/sh", "-c", script], mode=privilege_mode)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"Failed to set CPU boost ({proc.returncode})")
    return {"ok": True, "dry_run": False, "cpu_boost": enabled}


SCENE_PRESETS: dict[str, tuple[str, int, bool, str]] = {
    "battery_saver": ("office", 60, False, "外出省电"),
    "balanced_ac": ("balanced", 240, True, "插电均衡"),
    "turbo_perf": ("turbo", 240, True, "狂暴性能"),
}


def apply_scene_preset(scene: str, privilege_mode: str = "gui", dry_run: bool = False) -> dict[str, Any]:
    if scene not in SCENE_PRESETS:
        raise ValueError(f"Unsupported scene '{scene}'. Expected one of: {', '.join(SCENE_PRESETS)}")
    chassis_mode, refresh_hz, boost_on, label = SCENE_PRESETS[scene]
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "scene": scene,
            "label": label,
            "chassis_mode": chassis_mode,
            "refresh_hz": refresh_hz,
            "cpu_boost": boost_on,
        }

    results: dict[str, Any] = {}
    errors: list[str] = []
    for name, fn in (
        ("chassis", lambda: switch_chassis_mode(chassis_mode, dry_run=False)),
        ("refresh", lambda: set_refresh_rate(refresh_hz, dry_run=False)),
        ("boost", lambda: set_cpu_boost(boost_on, privilege_mode=privilege_mode, dry_run=False)),
    ):
        try:
            results[name] = fn()
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    return {"ok": len(errors) == 0, "scene": scene, "label": label, "results": results, "errors": errors}


def set_battery_limit_mode(mode: int, dry_run: bool = False) -> dict[str, Any]:
    cfg = load_config()
    return set_battery_limit(mode, socket_path=cfg["power"]["rmechrevo_socket"], dry_run=dry_run)


def reboot_to_windows(privilege_mode: str = "gui", dry_run: bool = False) -> dict[str, Any]:
    entry = find_windows_boot_entry()
    if not entry:
        raise RuntimeError("未在 UEFI 启动项中检测到 Windows Boot Manager")
    boot_num = entry["boot_num"]
    cmd = ["/bin/sh", "-c", f"efibootmgr --bootnext {boot_num} && systemctl reboot"]
    if dry_run:
        return {"ok": True, "dry_run": True, "entry": entry, "command": cmd}
    proc = run_privileged(cmd, mode=privilege_mode, timeout=30.0)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"Failed to reboot to Windows ({proc.returncode})")
    return {"ok": True, "dry_run": False, "entry": entry}


def terminate_process(pid: int, dry_run: bool = False) -> dict[str, Any]:
    if pid <= 1 or pid == os.getpid():
        raise ValueError(f"拒绝结束关键或自身进程 (PID {pid})")
    if dry_run:
        return {"ok": True, "dry_run": True, "pid": pid}
    os.kill(pid, signal.SIGTERM)
    return {"ok": True, "dry_run": False, "pid": pid}
