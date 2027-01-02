from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from linux_mgr import __version__
from linux_mgr.core.backup import list_backups, rollback_backup
from linux_mgr.core.config import ensure_initialized, load_config
from linux_mgr.core.paths import config_file, registry_file
from linux_mgr.modules.power.service import (
    get_power_snapshot,
    set_cpu_boost,
    set_refresh_rate,
    switch_chassis_mode,
)
from linux_mgr.modules.scripts.service import (
    list_items as list_script_items,
    read_item_content,
    read_item_logs,
    register_item,
    remove_item,
)
from linux_mgr.modules.services.service import (
    control_service,
    get_service_detail,
    list_services,
    read_service_logs,
    register_service,
    remove_service,
)
from linux_mgr.modules.apps.service import (
    check_updates,
    discover_unmanaged_apps,
    launch_app,
    list_apps,
    register_app,
    remove_app,
    run_update,
    set_discover_ignored,
)


def _emit(payload: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if isinstance(payload, str):
        print(payload)
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def _format_size(gb: float | None, mb: int | None) -> str:
    if gb is not None and gb < 1.0 and mb is not None:
        return f"{mb} MiB"
    if gb is not None:
        return f"{gb} GiB"
    return "?"


def _format_power_text(snap: dict[str, Any]) -> str:
    rm = snap["rmechrevo"]
    sensors = snap["sensors"]
    cpu = snap.get("cpu") or {}
    mem = snap.get("memory") or {}
    igpu = snap.get("igpu") or {}
    disks = snap.get("disks") or []
    supply = snap["supply"]
    dgpu = snap["dgpu"]
    disp = snap["display"]

    mode_str = rm.get("mode_label", "不可用") if rm.get("available") else f"离线 ({rm.get('error', '')})"
    ac_str = "接通电源" if supply.get("ac_online") else "电池供电"
    bat_str = f"{supply.get('battery_capacity', '?')}% ({supply.get('battery_status', '?')})"
    boost_val = snap.get("cpu_boost")
    boost_str = "开启" if boost_val is True else ("关闭" if boost_val is False else "未知")
    usage = dgpu.get("usage_percent")
    activity = "休眠省电" if dgpu["sleeping"] else (f"占用 {usage}%" if usage is not None else "占用未知")
    dgpu_tag = f"{dgpu['power_state']} ({activity})"

    cpu_usage = f"{cpu['usage_percent']}%" if cpu.get("usage_percent") is not None else "?"
    load_str = (
        f"{cpu.get('load_1m')} / {cpu.get('load_5m')} / {cpu.get('load_15m')}"
        if cpu.get("load_1m") is not None
        else "?"
    )
    mem_str = (
        f"{mem.get('used_gb')} / {mem.get('total_gb')} GiB ({mem.get('used_percent')}%)"
        if mem.get("total_gb") is not None
        else "?"
    )
    swap_str = (
        f"{mem.get('swap_used_gb')} / {mem.get('swap_total_gb')} GiB"
        if mem.get("swap_total_gb") is not None
        else "?"
    )
    if igpu.get("available"):
        igpu_usage = f"{igpu['usage_percent']}%" if igpu.get("usage_percent") is not None else "?"
        igpu_vram = (
            f"{igpu.get('vram_used_mb')} / {igpu.get('vram_total_mb')} MiB ({igpu.get('vram_percent')}%)"
            if igpu.get("vram_total_mb") is not None
            else "?"
        )
        igpu_str = f"{igpu_usage} | 显存 {igpu_vram}"
    else:
        igpu_str = "不可用"

    temps = sensors.get("temperatures") or []
    temp_str = " | ".join(f"{t['label']} {t['temp_c']}°C" for t in temps) if temps else (
        f"CPU {sensors.get('cpu_temp_c', '?')}°C | 核显 {sensors.get('igpu_temp_c', '?')}°C"
    )

    lines = []
    hw = snap.get("hardware") or {}
    if hw:
        hw_parts = [hw.get("product_name") or "Linux 主机"]
        if hw.get("cpu_model"):
            hw_parts.append(f"CPU: {hw['cpu_model']}")
        if hw.get("dgpu_model"):
            hw_parts.append(f"独显: {hw['dgpu_model']}")
        if hw.get("nvme_model"):
            hw_parts.append(f"硬盘: {hw['nvme_model']}")
        lines.append("硬件配置: " + " | ".join(hw_parts))
    lines.extend([
        f"机身模式: {mode_str} | KDE 电源档位: {snap.get('power_profile') or '未知'}",
        f"供电状态: {ac_str} | 电池: {bat_str}",
        f"CPU 占用: {cpu_usage} ({cpu.get('cores') or '?'} 核) | 负载: {load_str} | 睿频: {boost_str}",
        f"内存占用: {mem_str} | Swap/ZRAM: {swap_str}",
        f"核显占用: {igpu_str}",
        f"独显状态: {dgpu_tag} ({dgpu['pci_address']})",
        f"APU 功耗: {sensors.get('apu_ppt_w', '?')} W | 风扇转速: 主 {sensors.get('fan_main_rpm', '?')} RPM / 副 {sensors.get('fan_secondary_rpm', '?')} RPM",
        f"硬件温度: {temp_str}",
        f"显示输出: {disp.get('output')} {disp.get('mode') or '未知'} | 亮度: {disp.get('brightness_percent', '?')}%",
    ])
    if disks:
        lines.append("磁盘占用:")
        for d in disks:
            used_s = _format_size(d.get("used_gb"), d.get("used_mb"))
            total_s = _format_size(d.get("total_gb"), d.get("total_mb"))
            free_s = _format_size(d.get("free_gb"), d.get("free_mb"))
            lines.append(
                f"  - {d['mountpoint']} ({d['fstype']}): {used_s} / {total_s} ({d.get('used_percent')}%) · 剩余 {free_s}"
            )
    return "\n".join(lines)


def _format_scripts_text(items: list[dict[str, Any]]) -> str:
    if not items:
        return "(暂无纳管项)"
    lines: list[str] = []
    current_group = None
    for item in items:
        grp = item.get("group", "其他")
        if grp != current_group:
            if lines:
                lines.append("")
            lines.append(f"[{grp}]")
            current_group = grp
        status = "OK" if item.get("exists") else "MISSING"
        unit_info = ""
        if item.get("systemd"):
            sd = item["systemd"]
            unit_info = f" [systemd:{sd.get('active')}/{sd.get('enabled')}]"
        lines.append(f"  - {item['id']} ({item['kind']}, {status}{unit_info}) -> {item['path']}")
    return "\n".join(lines)


def _format_services_text(items: list[dict[str, Any]]) -> str:
    if not items:
        return "(暂无服务)"
    lines: list[str] = []
    current_group = None
    for item in items:
        grp = item.get("group", "其他")
        if grp != current_group:
            if lines:
                lines.append("")
            lines.append(f"[{grp}]")
            current_group = grp
        mem = f", {item['memory_mb']}MB" if item.get("memory_mb") is not None else ""
        ver = f", v={item['version']}" if item.get("version") else ""
        ports = f", ports={','.join(item['ports'])}" if item.get("ports") else ""
        lines.append(
            f"  - {item['id']} ({item['scope']}, {item['active']}/{item['sub']}{mem}{ver}{ports}) -> {item['unit']}"
        )
    return "\n".join(lines)


def _format_apps_text(items: list[dict[str, Any]]) -> str:
    if not items:
        return "(暂无软件)"
    lines: list[str] = []
    current_group = None
    for item in items:
        grp = item.get("group", "其他")
        if grp != current_group:
            if lines:
                lines.append("")
            lines.append(f"[{grp}]")
            current_group = grp
        ver = f", v={item['version']}" if item.get("version") else ""
        loc = item.get("install_dir") or ""
        lines.append(f"  - {item['id']} ({item.get('source', '?')}{ver}) {item['name']} -> {loc}")
    return "\n".join(lines)


def _format_updates_text(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        f"可更新汇总: APT {s['apt_count']} 项 | Snap {s['snap_count']} 项 | Flatpak {s['flatpak_count']} 项 | 固件 {s.get('fwupd_count', 0)} 项 | 重点纳管 {s['managed_updates_count']} 项",
    ]
    if report.get("apt_refreshed"):
        lines.append("APT 索引: 已刷新最新缓存")
    elif report.get("apt_refresh_error"):
        lines.append(f"APT 索引刷新失败: {report['apt_refresh_error']}")
    if report["apt_upgradable"]:
        lines.append("\n[APT 可更新]")
        for item in report["apt_upgradable"][:20]:
            lines.append(f"  - {item['name']}: {item['description']}")
        if len(report["apt_upgradable"]) > 20:
            lines.append(f"  ... 共 {len(report['apt_upgradable'])} 项")
    if report["snap_updates"]:
        lines.append("\n[Snap 可更新]")
        for item in report["snap_updates"]:
            lines.append(f"  - {item['name']}: -> {item['latest_version']}")
    if report["flatpak_updates"]:
        lines.append("\n[Flatpak 可更新]")
        for item in report["flatpak_updates"]:
            lines.append(f"  - {item['name']}: -> {item['latest_version']}")
    if report.get("fwupd_updates"):
        lines.append("\n[固件可更新 (fwupd)]")
        for item in report["fwupd_updates"]:
            cur = item.get("current_version") or "未知"
            lat = item.get("latest_version") or "未知"
            reboot_tag = "（需重启）" if item.get("needs_reboot") else ""
            lines.append(f"  - {item['name']}: {cur} -> {lat}{reboot_tag}")
    if report["managed_updates"]:
        lines.append("\n[重点软件版本对比]")
        for m in report["managed_updates"]:
            mark = "有更新" if m["has_update"] else "已是最新/待核对"
            source = ""
            if m.get("radicle_repo"):
                source = f" [Radicle {m['radicle_repo']}@{m.get('radicle_branch') or 'main'}]"
            lines.append(f"  - {m['name']}: 当前 {m['current_version']} | 最新 {m['latest_version']} ({mark}){source}")
    if report.get("managed_manual"):
        lines.append(f"\n[闭源 / 内置更新软件 ({len(report['managed_manual'])} 项)]")
        for m in report["managed_manual"]:
            lines.append(f"  - {m['name']}: 当前 {m['current_version']} | {m['update_note']}")
    return "\n".join(lines)


def _format_discover_text(items: list[dict[str, Any]]) -> str:
    if not items:
        return "未发现新的未纳管软件（本地 .deb / 插件 / 源码工具 / opt / bin / AppImage 均已同步）。"
    lines = [f"发现 {len(items)} 个未纳管软件："]
    current_group = None
    for item in items:
        grp = item.get("group", "其他")
        if grp != current_group:
            lines.append(f"\n[{grp}]")
            current_group = grp
        ver = f", v={item['version']}" if item.get("version") else ""
        repo = item.get("github_repo") or item.get("gitea_repo") or item.get("radicle_repo") or ""
        badge = "可查更新" if item.get("ready_level") == "ready" else "待补源"
        repo_str = f" [{repo}]" if repo else ""
        ign = " [已忽略]" if item.get("ignored") else ""
        lines.append(f"  - [{badge}]{ign} {item['id']} ({item['source']}{ver}){repo_str} -> {item.get('install_dir', '')}")
        for unit in item.get("related_units") or []:
            lines.append(f"      ↳ 关联单元: {unit['unit']} ({unit.get('kind', 'service')})")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lm",
        description="Linux管理 — CLI-First 本机统一管理中心",
    )
    parser.add_argument("--version", action="version", version=f"linux-manager {__version__}")
    parser.add_argument("--json", action="store_true", help="输出结构化 JSON")

    sub = parser.add_subparsers(dest="command")
    gpu_parser = sub.add_parser("gpu", help="显卡策略与按供电状态启动程序")
    gpu_parser.add_argument("operation", choices=["status", "run", "enable", "disable", "route", "list"], nargs="?", default="status")
    gpu_parser.add_argument("params", nargs=argparse.REMAINDER)

    # status
    p_status = sub.add_parser("status", help="查看本机整体概览")
    p_status.add_argument("--json", action="store_true", dest="json_flag")

    # gui
    gui = sub.add_parser("gui", help="启动 Kirigami 6 桌面管理界面")
    gui.add_argument("--tray", action="store_true", help="仅启动后台托盘")
    gui.add_argument("--window", action="store_true", help="仅运行主窗口子进程（关闭即退出并释放 GPU 内存）")
    gui.add_argument("--tab", default=None, help="启动后直接打开的页面名称")
    network = sub.add_parser("network", help="只读本机网络状态")
    network_status_parser = network.add_subparsers(dest="network_cmd", required=True).add_parser("status")
    network_status_parser.add_argument("--json", action="store_true", dest="json_flag")

    # power
    p_power = sub.add_parser("power", help="电源、散热、显示与独显状态管理")
    power_sub = p_power.add_subparsers(dest="power_cmd", required=True)

    p_power_status = power_sub.add_parser("status", help="查看实时电源与传感器状态")
    p_power_status.add_argument("--json", action="store_true", dest="json_flag")

    p_power_mode = power_sub.add_parser("set-mode", help="切换 RMechrevo 机身模式")
    p_power_mode.add_argument("mode", choices=["turbo", "balanced", "office", "custom"])
    p_power_mode.add_argument("--dry-run", action="store_true")
    p_power_mode.add_argument("--json", action="store_true", dest="json_flag")

    p_power_refresh = power_sub.add_parser("set-refresh", help="切换内屏刷新率 (60 / 240)")
    p_power_refresh.add_argument("hz", type=int, choices=[60, 240])
    p_power_refresh.add_argument("--dry-run", action="store_true")
    p_power_refresh.add_argument("--json", action="store_true", dest="json_flag")

    p_power_boost = power_sub.add_parser("set-boost", help="开关 CPU 睿频 (需提权)")
    p_power_boost.add_argument("state", choices=["on", "off"])
    p_power_boost.add_argument("--dry-run", action="store_true")
    p_power_boost.add_argument("--json", action="store_true", dest="json_flag")

    # scripts
    p_scripts = sub.add_parser("scripts", help="本机脚本、udev 规则与联动服务纳管")
    scripts_sub = p_scripts.add_subparsers(dest="scripts_cmd", required=True)

    p_sc_list = scripts_sub.add_parser("list", help="列出所有纳管脚本与规则")
    p_sc_list.add_argument("--kind", choices=["script", "udev", "systemd", "config"])
    p_sc_list.add_argument("--group")
    p_sc_list.add_argument("--json", action="store_true", dest="json_flag")

    p_sc_show = scripts_sub.add_parser("show", help="查看纳管文件内容")
    p_sc_show.add_argument("id")
    p_sc_show.add_argument("--json", action="store_true", dest="json_flag")

    p_sc_logs = scripts_sub.add_parser("logs", help="查看关联 systemd 服务的日志")
    p_sc_logs.add_argument("id")
    p_sc_logs.add_argument("--lines", type=int, default=80)
    p_sc_logs.add_argument("--json", action="store_true", dest="json_flag")

    p_sc_reg = scripts_sub.add_parser("register", help="新增或更新一个纳管项")
    p_sc_reg.add_argument("--id", required=True)
    p_sc_reg.add_argument("--name", required=True)
    p_sc_reg.add_argument("--kind", required=True, choices=["script", "udev", "systemd", "config"])
    p_sc_reg.add_argument("--path", required=True)
    p_sc_reg.add_argument("--group", default="其他")
    p_sc_reg.add_argument("--desc", default="")
    p_sc_reg.add_argument("--unit")
    p_sc_reg.add_argument("--scope", choices=["user", "system"], default="user")
    p_sc_reg.add_argument("--tags", default="")
    p_sc_reg.add_argument("--dry-run", action="store_true")
    p_sc_reg.add_argument("--json", action="store_true", dest="json_flag")

    p_sc_rm = scripts_sub.add_parser("remove", help="从清单中移除纳管项（不删原文件）")
    p_sc_rm.add_argument("id")
    p_sc_rm.add_argument("--dry-run", action="store_true")
    p_sc_rm.add_argument("--json", action="store_true", dest="json_flag")

    # services
    p_svc = sub.add_parser("services", help="系统服务与自部署后台管理")
    svc_sub = p_svc.add_subparsers(dest="services_cmd", required=True)

    p_svc_list = svc_sub.add_parser("list", help="列出纳管或全部 systemd 服务")
    p_svc_list.add_argument("--view", choices=["managed", "user", "system"], default="managed")
    p_svc_list.add_argument("--group")
    p_svc_list.add_argument("--json", action="store_true", dest="json_flag")

    p_svc_status = svc_sub.add_parser("status", help="查看单个服务详细状态、内存与端口")
    p_svc_status.add_argument("target")
    p_svc_status.add_argument("--scope", choices=["user", "system"])
    p_svc_status.add_argument("--json", action="store_true", dest="json_flag")

    p_svc_logs = svc_sub.add_parser("logs", help="查看服务 journalctl 日志")
    p_svc_logs.add_argument("target")
    p_svc_logs.add_argument("--scope", choices=["user", "system"])
    p_svc_logs.add_argument("--lines", type=int, default=80)
    p_svc_logs.add_argument("--json", action="store_true", dest="json_flag")

    p_svc_act = svc_sub.add_parser("action", help="对服务执行启停/重启/自启开关")
    p_svc_act.add_argument("act", choices=["start", "stop", "restart", "enable", "disable"])
    p_svc_act.add_argument("target")
    p_svc_act.add_argument("--scope", choices=["user", "system"])
    p_svc_act.add_argument("--dry-run", action="store_true")
    p_svc_act.add_argument("--json", action="store_true", dest="json_flag")

    p_svc_reg = svc_sub.add_parser("register", help="注册或更新纳管服务")
    p_svc_reg.add_argument("--id", required=True)
    p_svc_reg.add_argument("--name", required=True)
    p_svc_reg.add_argument("--unit", required=True)
    p_svc_reg.add_argument("--scope", choices=["user", "system"], default="user")
    p_svc_reg.add_argument("--group", default="其他")
    p_svc_reg.add_argument("--desc", default="")
    p_svc_reg.add_argument("--version-cmd")
    p_svc_reg.add_argument("--dry-run", action="store_true")
    p_svc_reg.add_argument("--json", action="store_true", dest="json_flag")

    p_svc_rm = svc_sub.add_parser("remove", help="移除纳管服务（不影响实际 systemd 服务）")
    p_svc_rm.add_argument("id")
    p_svc_rm.add_argument("--dry-run", action="store_true")
    p_svc_rm.add_argument("--json", action="store_true", dest="json_flag")

    # apps
    p_apps = sub.add_parser("apps", help="Linux 软件发现、启动、目录定位与更新检查")
    apps_sub = p_apps.add_subparsers(dest="apps_cmd", required=True)

    p_apps_list = apps_sub.add_parser("list", help="列出不同来源的已安装软件")
    p_apps_list.add_argument("--view", choices=["managed", "desktop", "opt", "apt", "snap", "flatpak"], default="managed")
    p_apps_list.add_argument("--group")
    p_apps_list.add_argument("--json", action="store_true", dest="json_flag")

    p_apps_launch = apps_sub.add_parser("launch", help="一键启动指定软件")
    p_apps_launch.add_argument("target")
    p_apps_launch.add_argument("--dry-run", action="store_true")
    p_apps_launch.add_argument("--json", action="store_true", dest="json_flag")

    p_apps_chk = apps_sub.add_parser("check-updates", help="检查 APT/Snap/Flatpak/固件/重点软件更新")
    p_apps_chk.add_argument("--source", choices=["all", "apt", "snap", "flatpak", "fwupd", "managed"], default="all")
    p_apps_chk.add_argument("--refresh-apt", action="store_true", help="检查前先执行 apt-get update 刷新本地索引")
    p_apps_chk.add_argument("--json", action="store_true", dest="json_flag")

    p_apps_disc = apps_sub.add_parser("discover", help="扫描未纳管的本地 .deb / 插件 / 源码工具 / opt / bin / AppImage 软件")
    p_apps_disc.add_argument("--auto-register", action="store_true", help="将发现的软件自动写入 apps.toml")
    p_apps_disc.add_argument("--with-services", action="store_true", help="配合 --auto-register 一并登记关联的 systemd 用户单元")
    p_apps_disc.add_argument("--ignore", default="", help="将指定候选 ID 加入忽略名单")
    p_apps_disc.add_argument("--unignore", default="", help="将指定候选 ID 移出忽略名单")
    p_apps_disc.add_argument("--show-ignored", action="store_true", help="同时显示已忽略的候选软件")
    p_apps_disc.add_argument("--dry-run", action="store_true")
    p_apps_disc.add_argument("--json", action="store_true", dest="json_flag")

    release = apps_sub.add_parser("release", help="显示纳管软件的 GitHub / Gitea / Radicle 发布页")
    release.add_argument("target")
    release.add_argument("--json", action="store_true", dest="json_flag")

    p_apps_upd = apps_sub.add_parser("update", help="触发更新（apt / snap / flatpak / fwupd / 纳管软件 ID）")
    p_apps_upd.add_argument("target")
    p_apps_upd.add_argument("--dry-run", action="store_true")
    p_apps_upd.add_argument("--json", action="store_true", dest="json_flag")

    p_apps_reg = apps_sub.add_parser("register", help="新增或更新重点纳管软件")
    p_apps_reg.add_argument("--id", required=True)
    p_apps_reg.add_argument("--name", required=True)
    p_apps_reg.add_argument("--source", default="opt")
    p_apps_reg.add_argument("--group", default="其他")
    p_apps_reg.add_argument("--install-dir", default="")
    p_apps_reg.add_argument("--launch-cmd", default="")
    p_apps_reg.add_argument("--desktop-id", default="")
    p_apps_reg.add_argument("--version-cmd", default="")
    p_apps_reg.add_argument("--github-repo", default="")
    p_apps_reg.add_argument("--gitea-repo", default="")
    p_apps_reg.add_argument("--radicle-repo", default="")
    p_apps_reg.add_argument("--radicle-branch", default="")
    p_apps_reg.add_argument("--update-cmd", default="")
    p_apps_reg.add_argument("--update-timeout-sec", type=int, default=0)
    p_apps_reg.add_argument("--update-note", default="")
    p_apps_reg.add_argument("--desc", default="")
    p_apps_reg.add_argument("--dry-run", action="store_true")
    p_apps_reg.add_argument("--json", action="store_true", dest="json_flag")

    p_apps_rm = apps_sub.add_parser("remove", help="从重点清单移除软件（不卸载）")
    p_apps_rm.add_argument("id")
    p_apps_rm.add_argument("--dry-run", action="store_true")
    p_apps_rm.add_argument("--json", action="store_true", dest="json_flag")

    # config
    p_cfg = sub.add_parser("config", help="查看或初始化声明式配置")
    cfg_sub = p_cfg.add_subparsers(dest="config_cmd", required=True)

    p_cfg_show = cfg_sub.add_parser("show", help="显示当前生效配置")
    p_cfg_show.add_argument("--json", action="store_true", dest="json_flag")

    p_cfg_init = cfg_sub.add_parser("init", help="初始化默认配置与清单")
    p_cfg_init.add_argument("--json", action="store_true", dest="json_flag")

    # backup
    p_bak = sub.add_parser("backup", help="查看与回滚配置快照")
    bak_sub = p_bak.add_subparsers(dest="backup_cmd", required=True)

    p_bak_list = bak_sub.add_parser("list", help="列出最近备份")
    p_bak_list.add_argument("--limit", type=int, default=20)
    p_bak_list.add_argument("--json", action="store_true", dest="json_flag")

    p_bak_rb = bak_sub.add_parser("rollback", help="按 backup_id 回滚文件")
    p_bak_rb.add_argument("backup_id")
    p_bak_rb.add_argument("--dry-run", action="store_true")
    p_bak_rb.add_argument("--json", action="store_true", dest="json_flag")

    # mouse (peripherals)
    p_mouse = sub.add_parser("mouse", help="雷柏 VT 系列鼠标配置与电量读取")
    mouse_sub = p_mouse.add_subparsers(dest="mouse_cmd", required=True)

    p_ms_list = mouse_sub.add_parser("list", help="列出已连接的雷柏 HID 接口")
    p_ms_list.add_argument("--json", action="store_true", dest="json_flag")

    p_ms_status = mouse_sub.add_parser("status", help="查看实时电量、连接与当前参数")
    p_ms_status.add_argument("--no-live", action="store_true", help="仅读取 EEPROM 设置，不等待心跳报告")
    p_ms_status.add_argument("--json", action="store_true", dest="json_flag")

    p_ms_set = mouse_sub.add_parser("set", help="修改鼠标参数（首次写入前自动备份）")
    p_ms_set.add_argument("--stage", type=int, help="当前 DPI 档位（0-6）")
    p_ms_set.add_argument("--dpi", type=int, help="设置指定档位的 DPI（50-30000，配合 --stage 或默认第 0 档）")
    p_ms_set.add_argument("--polling", help="回报率（125Hz..8000Hz）")
    p_ms_set.add_argument("--sensor-mode", help="传感器模式（office/balanced/firepower/hyperCore/competitive/frenzy）")
    p_ms_set.add_argument("--key-scan", help="按键扫描率（1000Hz/2000Hz/4000Hz/8000Hz）")
    p_ms_set.add_argument("--lod", type=float, help="静默高度 mm（如 1.1）")
    p_ms_set.add_argument("--angle", type=int, help="传感器角度（-30..30）")
    p_ms_set.add_argument("--motion-sync", choices=("on", "off"))
    p_ms_set.add_argument("--glass", choices=("on", "off"))
    p_ms_set.add_argument("--linear", choices=("on", "off"))
    p_ms_set.add_argument("--ripple", choices=("on", "off"))
    p_ms_set.add_argument("--debounce-press", type=int)
    p_ms_set.add_argument("--debounce-release", type=int)
    p_ms_set.add_argument("--rf-protocol", choices=("turbo", "initial"))
    p_ms_set.add_argument("--rf-boost", choices=("adaptive", "maximum"))
    p_ms_set.add_argument("--sleep", type=int, help="无线休眠时间（1-60 分钟）")
    p_ms_set.add_argument("--low-bat-light", choices=("on", "off"))
    p_ms_set.add_argument("--dry-run", action="store_true")
    p_ms_set.add_argument("--json", action="store_true", dest="json_flag")

    p_ms_bak = mouse_sub.add_parser("backup", help="备份鼠标当前设置")
    p_ms_bak.add_argument("--path", help="自定义备份路径")
    p_ms_bak.add_argument("--json", action="store_true", dest="json_flag")

    p_ms_res = mouse_sub.add_parser("restore", help="从备份恢复鼠标设置")
    p_ms_res.add_argument("--path", help="自定义备份路径")
    p_ms_res.add_argument("--dry-run", action="store_true")
    p_ms_res.add_argument("--json", action="store_true", dest="json_flag")

    p_ms_link = mouse_sub.add_parser("power-link", help="查看或配置电脑插拔电回报率联动")
    p_ms_link.add_argument("--enable", action="store_true")
    p_ms_link.add_argument("--disable", action="store_true")
    p_ms_link.add_argument("--ac", help="插电回报率（如 2000Hz）")
    p_ms_link.add_argument("--battery", help="拔电回报率（如 500Hz）")
    p_ms_link.add_argument("--apply", action="store_true", help="按当前供电状态立即执行一次联动")
    p_ms_link.add_argument("--json", action="store_true", dest="json_flag")

    # proxy (mihomo)
    p_proxy = sub.add_parser("proxy", help="本机 mihomo 代理服务与节点管理")
    proxy_sub = p_proxy.add_subparsers(dest="proxy_cmd", required=True)

    p_px_status = proxy_sub.add_parser("status", help="查看代理状态、模式与策略组")
    p_px_status.add_argument("--no-proxies", action="store_true")
    p_px_status.add_argument("--json", action="store_true", dest="json_flag")

    for act_name, act_help in [("start", "启动 mihomo 服务"), ("stop", "停止 mihomo 服务"), ("restart", "重启 mihomo 服务")]:
        p_px_act = proxy_sub.add_parser(act_name, help=act_help)
        p_px_act.add_argument("--json", action="store_true", dest="json_flag")

    p_px_mode = proxy_sub.add_parser("mode", help="切换代理模式 (rule / global / direct)")
    p_px_mode.add_argument("value", choices=("rule", "global", "direct"))
    p_px_mode.add_argument("--json", action="store_true", dest="json_flag")

    p_px_sel = proxy_sub.add_parser("select", help="为策略组选择节点")
    p_px_sel.add_argument("group")
    p_px_sel.add_argument("node")
    p_px_sel.add_argument("--json", action="store_true", dest="json_flag")

    p_px_delay = proxy_sub.add_parser("delay", help="测试指定节点延迟")
    p_px_delay.add_argument("node")
    p_px_delay.add_argument("--timeout", type=int, default=4000)
    p_px_delay.add_argument("--json", action="store_true", dest="json_flag")

    p_px_upd = proxy_sub.add_parser("update", help="刷新代理订阅或 HTTP Provider")
    p_px_upd.add_argument("--json", action="store_true", dest="json_flag")

    p_px_fast = proxy_sub.add_parser("fastest", help="并发测速策略组并自动切换最快节点")
    p_px_fast.add_argument("group")
    p_px_fast.add_argument("--json", action="store_true", dest="json_flag")

    p_px_ip = proxy_sub.add_parser("exit-ip", help="经由本地代理查询当前出口 IP 与地区")
    p_px_ip.add_argument("--json", action="store_true", dest="json_flag")

    p_px_auto = proxy_sub.add_parser("auto-update", help="开关每日自动更新订阅定时器")
    p_px_auto.add_argument("state", choices=("status", "on", "off"))
    p_px_auto.add_argument("--json", action="store_true", dest="json_flag")

    # earbuds (HUAWEI FreeBuds 6i)
    p_eb = sub.add_parser("earbuds", help="华为 FreeBuds 6i 耳机电量、降噪与双设备连接")
    eb_sub = p_eb.add_subparsers(dest="earbuds_cmd", required=True)

    p_eb_status = eb_sub.add_parser("status", help="查看耳机电量、降噪与双设备状态")
    p_eb_status.add_argument("--json", action="store_true", dest="json_flag")

    p_eb_anc = eb_sub.add_parser("anc", help="切换降噪模式或强度")
    p_eb_anc.add_argument("mode", choices=("normal", "cancellation", "awareness"))
    p_eb_anc.add_argument("--level", choices=("comfort", "normal", "ultra", "dynamic"))
    p_eb_anc.add_argument("--json", action="store_true", dest="json_flag")

    p_eb_dc = eb_sub.add_parser("dual-connect", help="开关双设备连接")
    p_eb_dc.add_argument("state", choices=("on", "off"))
    p_eb_dc.add_argument("--json", action="store_true", dest="json_flag")

    p_eb_ap = eb_sub.add_parser("auto-pause", help="开关摘下自动暂停")
    p_eb_ap.add_argument("state", choices=("on", "off"))
    p_eb_ap.add_argument("--json", action="store_true", dest="json_flag")

    p_eb_ll = eb_sub.add_parser("low-latency", help="开关低延迟游戏模式")
    p_eb_ll.add_argument("state", choices=("on", "off"))
    p_eb_ll.add_argument("--json", action="store_true", dest="json_flag")

    p_eb_q = eb_sub.add_parser("quality", help="切换音质偏好")
    p_eb_q.add_argument("mode", choices=("connectivity", "quality"))
    p_eb_q.add_argument("--json", action="store_true", dest="json_flag")

    for act_name, act_help in [("connect", "通过蓝牙连接耳机"), ("disconnect", "断开蓝牙耳机")]:
        p_eb_act = eb_sub.add_parser(act_name, help=act_help)
        p_eb_act.add_argument("--json", action="store_true", dest="json_flag")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = bool(getattr(args, "json", False) or getattr(args, "json_flag", False))

    try:
        if args.command == "gpu":
            from linux_mgr.modules.power import gpu
            if args.operation == "list":
                print(json.dumps(gpu.global_gpu.choices(gpu.APPS), ensure_ascii=False, indent=2))
                return 0
            if args.operation == "route":
                if len(args.params) != 2:
                    parser.error("lm gpu route APP-ID auto|amd|nvidia|system")
                gpu.route(*args.params)
            if args.operation == "run":
                if not args.params:
                    parser.error("lm gpu run COMMAND [ARGS...]")
                gpu.launch("run", args.params)
            if args.operation in ("enable", "disable"):
                if len(args.params) != 1 or args.params[0] not in gpu.KEYS:
                    parser.error("选择 " + ", ".join(sorted(gpu.KEYS)))
                gpu.configure(args.params[0], args.operation == "enable")
            print(json.dumps(get_power_snapshot(False)["gpu_policy"], ensure_ascii=False, indent=2))
            return 0
        if not args.command or args.command == "status":
            snap = get_power_snapshot(include_display=True)
            scripts = list_script_items(include_systemd_status=True)
            services = list_services(view="managed", include_version=False)
            apps = list_apps(view="managed", include_version=False)
            svc_active = sum(1 for item in services if item.get("active") == "active")
            summary = {
                "version": __version__,
                "power": snap,
                "scripts_count": len(scripts),
                "scripts_missing": sum(1 for item in scripts if not item.get("exists")),
                "services_count": len(services),
                "services_active": svc_active,
                "apps_count": len(apps),
            }
            if as_json:
                _emit(summary, True)
            else:
                print(f"Linux管理 v{__version__}")
                print(_format_power_text(snap))
                print(f"纳管脚本/规则: 共 {summary['scripts_count']} 项（缺失 {summary['scripts_missing']} 项）")
                print(f"重点纳管服务: {svc_active}/{summary['services_count']} 运行中")
                print(f"重点纳管软件: 共 {summary['apps_count']} 项")
            return 0

        if args.command == "network":
            from linux_mgr.modules.network.service import network_status

            _emit(network_status(), as_json)
            return 0

        if args.command == "proxy":
            from linux_mgr.modules.proxy.service import (
                auto_update_status,
                fetch_exit_ip,
                get_proxy_delay,
                proxy_service_action,
                proxy_status,
                select_fastest_in_group,
                select_proxy,
                set_auto_update,
                set_proxy_mode,
                update_subscription,
            )

            if args.proxy_cmd == "status":
                data = proxy_status(include_proxies=not args.no_proxies)
                if as_json:
                    _emit(data, True)
                else:
                    tun = "TUN 已开" if data["tun_enabled"] else "TUN 未开"
                    print(f"mihomo: {data['service_state']} · 模式 {data['mode_label']} · {tun} · 端口 {data['mixed_port']}")
                    if data["error"]:
                        print(f"提示: {data['error']}")
                return 0
            if args.proxy_cmd in ("start", "stop", "restart"):
                _emit(proxy_service_action(args.proxy_cmd), as_json)
                return 0
            if args.proxy_cmd == "mode":
                _emit(set_proxy_mode(args.value), as_json)
                return 0
            if args.proxy_cmd == "select":
                _emit(select_proxy(args.group, args.node), as_json)
                return 0
            if args.proxy_cmd == "delay":
                _emit(get_proxy_delay(args.node, timeout_ms=args.timeout), as_json)
                return 0
            if args.proxy_cmd == "update":
                _emit(update_subscription(), as_json)
                return 0
            if args.proxy_cmd == "fastest":
                _emit(select_fastest_in_group(args.group), as_json)
                return 0
            if args.proxy_cmd == "exit-ip":
                _emit(fetch_exit_ip(), as_json)
                return 0
            if args.proxy_cmd == "auto-update":
                if args.state == "status":
                    _emit(auto_update_status(), as_json)
                else:
                    _emit(set_auto_update(args.state == "on"), as_json)
                return 0

        if args.command == "earbuds":
            from linux_mgr.modules.earbuds.service import (
                bt_connect,
                bt_disconnect,
                earbuds_status,
                set_anc_mode,
                set_auto_pause,
                set_dual_connect_enabled,
                set_low_latency,
                set_sound_quality,
            )

            if args.earbuds_cmd == "status":
                data = earbuds_status()
                if as_json:
                    _emit(data, True)
                elif not data["connected"]:
                    print(f"{data['name']} ({data['mac']}): 未连接")
                else:
                    bat = data.get("battery") or {}
                    anc = data.get("anc") or {}
                    print(f"{data['name']} ({data['mac']}) · 已连接")
                    print(f"电量: 左 {bat.get('left')}% / 右 {bat.get('right')}% / 盒 {bat.get('case')}% · 降噪: {anc.get('mode_label', '?')} {anc.get('level_label', '')}")
                    if data["error"]:
                        print(f"提示: {data['error']}")
                return 0
            if args.earbuds_cmd == "anc":
                _emit(set_anc_mode(args.mode, level=args.level), as_json)
                return 0
            if args.earbuds_cmd == "dual-connect":
                _emit(set_dual_connect_enabled(args.state == "on"), as_json)
                return 0
            if args.earbuds_cmd == "auto-pause":
                _emit(set_auto_pause(args.state == "on"), as_json)
                return 0
            if args.earbuds_cmd == "low-latency":
                _emit(set_low_latency(args.state == "on"), as_json)
                return 0
            if args.earbuds_cmd == "quality":
                _emit(set_sound_quality(args.mode), as_json)
                return 0
            if args.earbuds_cmd == "connect":
                _emit(bt_connect(), as_json)
                return 0
            if args.earbuds_cmd == "disconnect":
                _emit(bt_disconnect(), as_json)
                return 0

        if args.command == "mouse":
            from pathlib import Path as _Path
            from linux_mgr.modules.peripherals.service import (
                apply_power_link,
                list_mice,
                load_power_link,
                mouse_apply_settings,
                mouse_backup,
                mouse_restore,
                mouse_status,
                save_power_link,
            )
            from linux_mgr.modules.power.display_sync import read_mains_online

            if args.mouse_cmd == "list":
                _emit(list_mice(), as_json)
                return 0
            if args.mouse_cmd == "status":
                data = mouse_status(include_live=not args.no_live)
                if as_json:
                    _emit(data, True)
                elif not data["connected"]:
                    print(data["error"])
                else:
                    dev = data["device"]
                    s = data["settings"]
                    live = data["live"]
                    bat = f"{live['battery_percent']}%" if "battery_percent" in live else "未读取"
                    print(f"{dev['model']} ({dev['vendor_id']}:{dev['product_id']} · {dev['link_mode']})")
                    print(f"电量: {bat} · 当前 DPI: 档位 {s['current_dpi_stage'] + 1} ({s['dpi_stages_x'][s['current_dpi_stage']]}) · 回报率: {s['polling_rate_label']}")
                    print(f"模式: {s['sensor_mode_preset']} · 按键扫描: {s['key_scan_rate_label']} · 静默高度: {s['liftoff_label']} · 休眠: {s['sleep_time_minutes']} 分钟")
                    pl = data["power_link"]
                    print(f"插拔电联动: {'已开启' if pl['power_link_enabled'] else '已关闭'}（插电 {pl['ac_polling_rate']} / 拔电 {pl['battery_polling_rate']}）")
                return 0
            if args.mouse_cmd == "set":
                changes: dict[str, Any] = {}
                if args.dpi is not None:
                    changes["stage_dpi"] = {"stage": args.stage if args.stage is not None else 0, "dpi": args.dpi}
                elif args.stage is not None:
                    changes["dpi_stage"] = args.stage
                if args.polling:
                    changes["polling_rate"] = args.polling
                if args.sensor_mode:
                    changes["sensor_mode"] = args.sensor_mode
                if args.key_scan:
                    changes["key_scan_rate"] = args.key_scan
                if args.lod is not None:
                    changes["liftoff_mm"] = args.lod
                if args.angle is not None:
                    changes["angle"] = args.angle
                if args.motion_sync:
                    changes["motion_sync"] = args.motion_sync == "on"
                if args.glass:
                    changes["glass_tracking"] = args.glass == "on"
                if args.linear:
                    changes["linear_correction"] = args.linear == "on"
                if args.ripple:
                    changes["ripple_correction"] = args.ripple == "on"
                if args.debounce_press is not None:
                    changes["debounce_press_ms"] = args.debounce_press
                if args.debounce_release is not None:
                    changes["debounce_release_ms"] = args.debounce_release
                if args.rf_protocol:
                    changes["rf_protocol"] = args.rf_protocol
                if args.rf_boost:
                    changes["rf_boost"] = args.rf_boost
                if args.sleep is not None:
                    changes["sleep_time_minutes"] = args.sleep
                if args.low_bat_light:
                    changes["low_battery_light"] = args.low_bat_light == "on"
                _emit(mouse_apply_settings(changes, dry_run=args.dry_run), as_json)
                return 0
            if args.mouse_cmd == "backup":
                _emit(mouse_backup(_Path(args.path) if args.path else None), as_json)
                return 0
            if args.mouse_cmd == "restore":
                _emit(mouse_restore(_Path(args.path) if args.path else None, dry_run=args.dry_run), as_json)
                return 0
            if args.mouse_cmd == "power-link":
                if args.enable and args.disable:
                    raise ValueError("--enable 与 --disable 不能同时指定")
                updates: dict[str, Any] = {}
                if args.enable:
                    updates["power_link_enabled"] = True
                elif args.disable:
                    updates["power_link_enabled"] = False
                if args.ac:
                    updates["ac_polling_rate"] = args.ac
                if args.battery:
                    updates["battery_polling_rate"] = args.battery
                cfg = save_power_link(updates) if updates else load_power_link()
                result: dict[str, Any] = {"config": cfg}
                if args.apply:
                    ac = read_mains_online()
                    if ac is None:
                        result["applied"] = {"action": "unknown_ac"}
                    else:
                        result["applied"] = apply_power_link(ac, force=True)
                _emit(result, as_json)
                return 0

        if args.command == "gui":
            from linux_mgr.ui.app import launch_gui

            return launch_gui(hidden=args.tray, initial_tab=args.tab, window_only=args.window)

        if args.command == "power":
            if args.power_cmd == "status":
                snap = get_power_snapshot(include_display=True)
                _emit(snap if as_json else _format_power_text(snap), as_json)
                return 0
            if args.power_cmd == "set-mode":
                res = switch_chassis_mode(args.mode, dry_run=args.dry_run)
                _emit(res, as_json)
                return 0
            if args.power_cmd == "set-refresh":
                res = set_refresh_rate(args.hz, dry_run=args.dry_run)
                _emit(res, as_json)
                return 0
            if args.power_cmd == "set-boost":
                res = set_cpu_boost(args.state == "on", privilege_mode="cli", dry_run=args.dry_run)
                _emit(res, as_json)
                return 0

        if args.command == "scripts":
            if args.scripts_cmd == "list":
                items = list_script_items(kind=args.kind, group=args.group, include_systemd_status=True)
                _emit(items if as_json else _format_scripts_text(items), as_json)
                return 0
            if args.scripts_cmd == "show":
                res = read_item_content(args.id)
                _emit(res if as_json else res["content"], as_json)
                return 0
            if args.scripts_cmd == "logs":
                res = read_item_logs(args.id, lines=args.lines)
                _emit(res if as_json else res["logs"], as_json)
                return 0
            if args.scripts_cmd == "register":
                tags = [t.strip() for t in args.tags.split(",") if t.strip()]
                res = register_item(
                    item_id=args.id,
                    name=args.name,
                    kind=args.kind,
                    path=args.path,
                    description=args.desc,
                    group=args.group,
                    unit=args.unit,
                    scope=args.scope,
                    tags=tags,
                    dry_run=args.dry_run,
                )
                _emit(res, as_json)
                return 0
            if args.scripts_cmd == "remove":
                res = remove_item(args.id, dry_run=args.dry_run)
                _emit(res, as_json)
                return 0

        if args.command == "services":
            if args.services_cmd == "list":
                items = list_services(view=args.view, group=args.group, include_version=(args.view == "managed"))
                _emit(items if as_json else _format_services_text(items), as_json)
                return 0
            if args.services_cmd == "status":
                detail = get_service_detail(args.target, scope_hint=args.scope)
                _emit(detail, as_json)
                return 0
            if args.services_cmd == "logs":
                res = read_service_logs(args.target, scope_hint=args.scope, lines=args.lines)
                _emit(res if as_json else res["logs"], as_json)
                return 0
            if args.services_cmd == "action":
                res = control_service(
                    args.act,
                    args.target,
                    scope_hint=args.scope,
                    privilege_mode="cli",
                    dry_run=args.dry_run,
                )
                _emit(res, as_json)
                return 0
            if args.services_cmd == "register":
                res = register_service(
                    service_id=args.id,
                    name=args.name,
                    unit=args.unit,
                    scope=args.scope,
                    group=args.group,
                    description=args.desc,
                    version_cmd=args.version_cmd,
                    dry_run=args.dry_run,
                )
                _emit(res, as_json)
                return 0
            if args.services_cmd == "remove":
                res = remove_service(args.id, dry_run=args.dry_run)
                _emit(res, as_json)
                return 0

        if args.command == "apps":
            if args.apps_cmd == "list":
                items = list_apps(view=args.view, group=args.group, include_version=(args.view == "managed"))
                _emit(items if as_json else _format_apps_text(items), as_json)
                return 0
            if args.apps_cmd == "launch":
                res = launch_app(args.target, dry_run=args.dry_run)
                _emit(res, as_json)
                return 0
            if args.apps_cmd == "check-updates":
                report = check_updates(source=args.source, refresh_apt=args.refresh_apt, privilege_mode="cli")
                _emit(report if as_json else _format_updates_text(report), as_json)
                return 0
            if args.apps_cmd == "discover":
                if args.ignore:
                    res = set_discover_ignored(args.ignore, ignored=True, dry_run=args.dry_run)
                    _emit(res if as_json else f"已忽略候选软件：{args.ignore}", as_json)
                    return 0
                if args.unignore:
                    res = set_discover_ignored(args.unignore, ignored=False, dry_run=args.dry_run)
                    _emit(res if as_json else f"已取消忽略候选软件：{args.unignore}", as_json)
                    return 0
                discovered = discover_unmanaged_apps(include_ignored=args.show_ignored)
                if args.auto_register and discovered:
                    registered = []
                    registered_services = []
                    for item in discovered:
                        if item.get("ignored"):
                            continue
                        registered.append(
                            register_app(
                                app_id=item["id"],
                                name=item["name"],
                                source=item["source"],
                                group=item.get("group", "其他"),
                                install_dir=item.get("install_dir", ""),
                                launch_cmd=item.get("launch_cmd", ""),
                                desktop_id=item.get("desktop_id", ""),
                                version_cmd=item.get("version_cmd", ""),
                                github_repo=item.get("github_repo", ""),
                                gitea_repo=item.get("gitea_repo", ""),
                                radicle_repo=item.get("radicle_repo", ""),
                                radicle_branch=item.get("radicle_branch", ""),
                                update_cmd=item.get("update_cmd", ""),
                                update_note=item.get("update_note", ""),
                                description=item.get("description", ""),
                                dry_run=args.dry_run,
                            )
                        )
                        if args.with_services:
                            for unit in item.get("related_units") or []:
                                registered_services.append(
                                    register_service(
                                        svc_id=unit["id"],
                                        name=f"{item['name']} · {unit['unit']}",
                                        unit=unit["unit"],
                                        scope=unit.get("scope", "user"),
                                        group="输入法与同步" if item.get("group") == "输入法与插件" else "关联服务",
                                        description=unit.get("description", ""),
                                        dry_run=args.dry_run,
                                    )
                                )
                    payload = {
                        "discovered": discovered,
                        "registered": registered,
                        "registered_services": registered_services,
                        "dry_run": args.dry_run,
                    }
                    _emit(payload if as_json else f"已处理 {len(registered)} 个新发现软件。", as_json)
                else:
                    _emit(discovered if as_json else _format_discover_text(discovered), as_json)
                return 0
            if args.apps_cmd == "release":
                from linux_mgr.modules.apps.service import release_url

                url = release_url(args.target)
                _emit({"id": args.target, "url": url} if as_json else url, as_json)
                return 0
            if args.apps_cmd == "update":
                res = run_update(args.target, privilege_mode="cli", dry_run=args.dry_run)
                _emit(res, as_json)
                return 0
            if args.apps_cmd == "register":
                res = register_app(
                    app_id=args.id,
                    name=args.name,
                    source=args.source,
                    group=args.group,
                    install_dir=args.install_dir,
                    launch_cmd=args.launch_cmd,
                    desktop_id=args.desktop_id,
                    version_cmd=args.version_cmd,
                    github_repo=args.github_repo,
                    gitea_repo=args.gitea_repo,
                    radicle_repo=args.radicle_repo,
                    radicle_branch=args.radicle_branch,
                    update_cmd=args.update_cmd,
                    update_timeout_sec=args.update_timeout_sec,
                    update_note=args.update_note,
                    description=args.desc,
                    dry_run=args.dry_run,
                )
                _emit(res, as_json)
                return 0
            if args.apps_cmd == "remove":
                res = remove_app(args.id, dry_run=args.dry_run)
                _emit(res, as_json)
                return 0

        if args.command == "config":
            if args.config_cmd == "init":
                created = ensure_initialized()
                _emit(
                    {
                        "config_file": str(config_file()),
                        "scripts_registry": str(registry_file("scripts")),
                        "created": created,
                    },
                    as_json,
                )
                return 0
            if args.config_cmd == "show":
                _emit(load_config(), as_json)
                return 0

        if args.command == "backup":
            if args.backup_cmd == "list":
                records = [r.to_dict() for r in list_backups(limit=args.limit)]
                _emit(records, as_json)
                return 0
            if args.backup_cmd == "rollback":
                res = rollback_backup(args.backup_id, dry_run=args.dry_run)
                _emit(res, as_json)
                return 0

        parser.print_help()
        return 1
    except Exception as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"错误: {exc}", file=sys.stderr)
        return 1
