from __future__ import annotations

from pathlib import Path
from typing import Any

from linux_mgr.core.backup import create_backup
from linux_mgr.core.paths import config_file, config_root, registry_dir, registry_file
from linux_mgr.core.toml_io import dump_toml, load_toml

DEFAULT_CONFIG: dict[str, Any] = {
    "general": {
        "poll_interval_ms": 2000,
        "max_backups": 30,
        "exit_on_close": True,
    },
    "power": {
        "rmechrevo_socket": "/run/rmechrevo/daemon.sock",
        "dgpu_pci_address": "0000:01:00.0",
        "forbid_nvidia_smi": True,
        "display_output": "eDP-1",
    },
}


def default_scripts_registry() -> dict[str, Any]:
    home = str(Path.home())
    return {
        "items": [
            {
                "id": "rmechrevo-power",
                "name": "RMechrevo 电源模式切换脚本",
                "group": "电源与散热",
                "kind": "script",
                "path": f"{home}/.local/bin/rmechrevo-power",
                "description": "KDE 电源模式变更时同步切换机身模式与刷新率",
                "tags": ["power", "rmechrevo"],
            },
            {
                "id": "rmechrevo-display-sync",
                "name": "RMechrevo 显示刷新率/亮度同步脚本",
                "group": "电源与散热",
                "kind": "script",
                "path": f"{home}/.local/bin/rmechrevo-display-sync",
                "unit": "rmechrevo-display-sync.service",
                "scope": "user",
                "description": "随机身模式自动同步屏幕刷新率与亮度",
                "tags": ["power", "display", "rmechrevo"],
            },
            {
                "id": "rmechrevo-tray",
                "name": "RMechrevo 托盘启动脚本",
                "group": "电源与散热",
                "kind": "script",
                "path": f"{home}/.local/bin/rmechrevo-tray",
                "description": "启动 RMechrevo 状态栏控制组件",
                "tags": ["power", "rmechrevo"],
            },
            {
                "id": "sunshine-scale",
                "name": "Sunshine 串流缩放同步脚本",
                "group": "串流与显示",
                "kind": "script",
                "path": f"{home}/.local/bin/sunshine-scale",
                "unit": "sunshine-scale.service",
                "scope": "user",
                "description": "Sunshine 串流期间自动调整内屏缩放",
                "tags": ["streaming", "display"],
            },
            {
                "id": "dgpu",
                "name": "按需独显启动包装器",
                "group": "系统工具",
                "kind": "script",
                "path": f"{home}/.local/bin/dgpu",
                "description": "以 PRIME Render Offload 按需在独显上运行指定程序",
                "tags": ["gpu", "power"],
            },
            {
                "id": "cpu-boost-ac-udev",
                "name": "拔电秒关 CPU 睿频 udev 规则",
                "group": "电源与散热",
                "kind": "udev",
                "path": "/etc/udev/rules.d/99-cpu-boost-ac.rules",
                "description": "AC 断开时立即关闭 /sys/devices/system/cpu/cpufreq/boost",
                "tags": ["power", "udev", "cpu"],
            },
            {
                "id": "rmechrevo-mode-sync-unit",
                "name": "RMechrevo 模式联动服务 (系统级)",
                "group": "电源与散热",
                "kind": "systemd",
                "path": "/etc/systemd/system/rmechrevo-mode-sync.service",
                "unit": "rmechrevo-mode-sync.service",
                "scope": "system",
                "description": "监听机身模式并同步 CPU Boost 与 power-profiles-daemon",
                "tags": ["power", "systemd", "rmechrevo"],
            },
            {
                "id": "rmechrevo-display-sync-unit",
                "name": "RMechrevo 显示联动服务 (用户级)",
                "group": "电源与散热",
                "kind": "systemd",
                "path": f"{home}/.config/systemd/user/rmechrevo-display-sync.service",
                "unit": "rmechrevo-display-sync.service",
                "scope": "user",
                "description": "用户会话内监听机身模式并同步刷新率与亮度",
                "tags": ["power", "systemd", "rmechrevo"],
            },
            {
                "id": "powerdevilrc",
                "name": "KDE PowerDevil 电源策略配置",
                "group": "电源与散热",
                "kind": "config",
                "path": f"{home}/.config/powerdevilrc",
                "description": "KDE 电源管理配置文件",
                "tags": ["power", "kde"],
            },
        ]
    }


def default_services_registry() -> dict[str, Any]:
    return {
        "items": [
            {
                "id": "rmechrevo-daemon",
                "name": "RMechrevo 硬件控制守护进程",
                "group": "硬件与电源",
                "unit": "rmechrevo-daemon.service",
                "scope": "system",
                "description": "机械革命 EC 通信与模式控制主服务",
                "version_cmd": "dpkg-query -W -f='${Version}' rmechrevo 2>/dev/null || true",
            },
            {
                "id": "rmechrevo-mode-sync",
                "name": "RMechrevo 模式联动 (系统)",
                "group": "硬件与电源",
                "unit": "rmechrevo-mode-sync.service",
                "scope": "system",
                "description": "随机身模式同步 CPU 睿频与电源档位",
            },
            {
                "id": "rmechrevo-display-sync",
                "name": "RMechrevo 显示联动 (用户)",
                "group": "硬件与电源",
                "unit": "rmechrevo-display-sync.service",
                "scope": "user",
                "description": "随机身模式同步屏幕刷新率与亮度",
            },
            {
                "id": "power-profiles-daemon",
                "name": "Power Profiles 电源档位服务",
                "group": "硬件与电源",
                "unit": "power-profiles-daemon.service",
                "scope": "system",
                "description": "KDE 与系统电源模式调度后台",
            },
            {
                "id": "sunshine",
                "name": "Sunshine 串流服务端",
                "group": "桌面与串流",
                "unit": "app-dev.lizardbyte.app.Sunshine.service",
                "scope": "user",
                "description": "Moonlight 低延迟桌面/游戏串流后台",
                "version_cmd": "dpkg-query -W -f='${Version}' sunshine 2>/dev/null || true",
            },
            {
                "id": "sunshine-scale",
                "name": "Sunshine 串流缩放同步",
                "group": "桌面与串流",
                "unit": "sunshine-scale.service",
                "scope": "user",
                "description": "串流开始/结束时自动切换内屏缩放",
            },
            {
                "id": "hyperclixd",
                "name": "HyperClix 会话守护进程",
                "group": "桌面与串流",
                "unit": "hyperclixd.service",
                "scope": "user",
                "description": "HyperClix 用户会话后台服务",
            },
            {
                "id": "tailscaled",
                "name": "Tailscale 组网守护进程",
                "group": "远程与网络",
                "unit": "tailscaled.service",
                "scope": "system",
                "description": "Tailscale 异地虚拟局域网节点服务",
                "version_cmd": "tailscale version 2>/dev/null | head -n 1",
            },
            {
                "id": "magpie",
                "name": "Magpie 本地代理与 MCP Hub",
                "group": "AI 与开发",
                "unit": "app-magpie@autostart.service",
                "scope": "user",
                "description": "本地 Magpie 后台（:3425）",
                "version_cmd": "magpie --version 2>/dev/null | head -n 1",
            },
        ]
    }


def default_apps_registry() -> dict[str, Any]:
    home = str(Path.home())
    return {
        "items": [
            {
                "id": "ardia",
                "name": "Ardia 浏览器",
                "group": "浏览器与通信",
                "source": "opt",
                "install_dir": f"{home}/.local/opt/ardia",
                "launch_cmd": f"{home}/.local/bin/ardia",
                "description": "本地手动安装的 Ardia 浏览器",
            },
            {
                "id": "telegram",
                "name": "Telegram Desktop",
                "group": "浏览器与通信",
                "source": "opt",
                "install_dir": f"{home}/.local/opt/telegram",
                "launch_cmd": f"{home}/.local/bin/telegram-desktop",
                "github_repo": "telegramdesktop/tdesktop",
                "description": "Telegram 官方 Linux 客户端（~/.local/opt/telegram）",
            },
            {
                "id": "giligili",
                "name": "GiliGili",
                "group": "影音与阅读",
                "source": "opt",
                "install_dir": f"{home}/.local/opt/giligili",
                "launch_cmd": f"{home}/.local/bin/giligili",
                "description": "本地安装的 GiliGili 客户端",
            },
            {
                "id": "wps-office",
                "name": "WPS Office",
                "group": "办公与开发",
                "source": "opt",
                "install_dir": f"{home}/.local/opt/wps-office",
                "desktop_id": "wps-local-wps.desktop",
                "description": "本地解包安装的 WPS Office 套件",
            },
            {
                "id": "powershell",
                "name": "PowerShell 7",
                "group": "办公与开发",
                "source": "opt",
                "install_dir": f"{home}/.local/opt/powershell-7.7.1",
                "launch_cmd": f"{home}/.local/bin/pwsh",
                "version_cmd": f"{home}/.local/bin/pwsh --version 2>/dev/null | head -n 1",
                "github_repo": "PowerShell/PowerShell",
                "description": "跨平台 PowerShell 7（用于知识库脚本）",
            },
            {
                "id": "uv",
                "name": "uv (Python 工具链)",
                "group": "办公与开发",
                "source": "bin",
                "install_dir": f"{home}/.local/bin",
                "version_cmd": f"{home}/.local/bin/uv --version 2>/dev/null | head -n 1",
                "github_repo": "astral-sh/uv",
                "update_cmd": f"{home}/.local/bin/uv self update",
                "description": "极速 Python 包与虚拟环境管理工具",
            },
            {
                "id": "magpie-app",
                "name": "Magpie",
                "group": "办公与开发",
                "source": "bin",
                "install_dir": f"{home}/.local/bin",
                "version_cmd": f"{home}/.local/bin/magpie --version 2>/dev/null | head -n 1",
                "description": "本地 MCP Hub 与代理服务主程序",
            },
            {
                "id": "cloudflared",
                "name": "Cloudflared",
                "group": "网络与远程",
                "source": "deb",
                "install_dir": "/usr/bin",
                "version_cmd": "dpkg-query -W -f='${Version}' cloudflared 2>/dev/null || true",
                "github_repo": "cloudflare/cloudflared",
                "description": "Cloudflare Tunnel 客户端 (.deb)",
            },
            {
                "id": "flclash",
                "name": "FlClash",
                "group": "网络与远程",
                "source": "deb",
                "install_dir": "/opt/FlClash",
                "desktop_id": "com.follow.clash.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' flclash 2>/dev/null || true",
                "github_repo": "chen08209/FlClash",
                "description": "FlClash 代理客户端 (.deb)",
            },
            {
                "id": "tailscale",
                "name": "Tailscale",
                "group": "网络与远程",
                "source": "deb",
                "install_dir": "/usr/bin",
                "version_cmd": "dpkg-query -W -f='${Version}' tailscale 2>/dev/null || true",
                "github_repo": "tailscale/tailscale",
                "description": "Tailscale 异地虚拟局域网客户端 (.deb)",
            },
            {
                "id": "tailremote",
                "name": "TailRemote",
                "group": "网络与远程",
                "source": "deb",
                "install_dir": "/usr/bin",
                "desktop_id": "tailremote.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' tailremote 2>/dev/null || true",
                "update_note": "官网手动更新: https://tailremote.com",
                "description": "TailRemote 远程客户端 (.deb)",
            },
            {
                "id": "uuyc",
                "name": "网易 UU 远程",
                "group": "网络与远程",
                "source": "deb",
                "install_dir": "/opt/uuyc",
                "desktop_id": "uuyc.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' uuyc 2>/dev/null || true",
                "update_note": "软件内置更新（闭源 .deb）",
                "description": "网易 UU 远程桌面客户端 (.deb)",
            },
            {
                "id": "hyperclix",
                "name": "HyperClix",
                "group": "系统与串流",
                "source": "deb",
                "install_dir": "/usr/bin",
                "desktop_id": "xyz.zeroform.HyperClix.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' hyperclix 2>/dev/null || true",
                "github_repo": "ZeroFormStudio/HyperClix",
                "description": "HyperClix 桌面辅助工具 (.deb)",
            },
            {
                "id": "rmechrevo",
                "name": "RMechrevo",
                "group": "系统与串流",
                "source": "deb",
                "install_dir": "/usr/bin",
                "desktop_id": "rmechrevo.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' rmechrevo 2>/dev/null || true",
                "github_repo": "Aut520/rmechrevo",
                "description": "机械革命机身控制中心与守护进程 (.deb)",
            },
            {
                "id": "sunshine",
                "name": "Sunshine",
                "group": "系统与串流",
                "source": "deb",
                "install_dir": "/usr/bin",
                "desktop_id": "dev.lizardbyte.app.Sunshine.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' sunshine 2>/dev/null || true",
                "github_repo": "LizardByte/Sunshine",
                "description": "Sunshine 低延迟桌面与游戏串流服务端 (.deb)",
            },
            {
                "id": "obsidian",
                "name": "Obsidian",
                "group": "办公与开发",
                "source": "deb",
                "install_dir": "/opt/Obsidian",
                "desktop_id": "md.obsidian.Obsidian.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' obsidian 2>/dev/null || true",
                "github_repo": "obsidianmd/obsidian-releases",
                "description": "Obsidian 知识库与 Markdown 笔记 (.deb)",
            },
            {
                "id": "opencode",
                "name": "OpenCode",
                "group": "办公与开发",
                "source": "deb",
                "install_dir": "/opt/OpenCode",
                "desktop_id": "ai.opencode.desktop.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' opencode 2>/dev/null || true",
                "github_repo": "anomalyco/opencode",
                "description": "OpenCode AI 编程客户端 (.deb)",
            },
            {
                "id": "readest",
                "name": "Readest",
                "group": "影音与阅读",
                "source": "deb",
                "install_dir": "/usr/bin",
                "desktop_id": "Readest.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' readest 2>/dev/null || true",
                "github_repo": "readest/readest",
                "description": "Readest 电子书阅读器 (.deb)",
            },
            {
                "id": "vutronmusic",
                "name": "VutronMusic",
                "group": "影音与阅读",
                "source": "deb",
                "install_dir": "/opt/VutronMusic",
                "desktop_id": "vutron.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' vutronmusic 2>/dev/null || true",
                "github_repo": "stark81/VutronMusic",
                "description": "VutronMusic 音乐播放器 (.deb)",
            },
            {
                "id": "box-player-6",
                "name": "BoxPlayer 6",
                "group": "影音与阅读",
                "source": "deb",
                "install_dir": "/usr/bin",
                "desktop_id": "BoxPlayer 6.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' box-player-6 2>/dev/null || true",
                "update_note": "内置/手动更新（闭源 .deb）",
                "description": "BoxPlayer 6 播放器 (.deb)",
            },
            {
                "id": "moonfin",
                "name": "Moonfin",
                "group": "影音与阅读",
                "source": "deb",
                "install_dir": "/usr/bin",
                "desktop_id": "org.moonfin.linux.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' moonfin 2>/dev/null || true",
                "update_note": "官网手动更新: https://moonfin.app/",
                "description": "Moonfin 媒体客户端 (.deb)",
            },
            {
                "id": "linuxqq",
                "name": "Linux QQ",
                "group": "浏览器与通信",
                "source": "deb",
                "install_dir": "/opt/QQ",
                "desktop_id": "qq.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' linuxqq 2>/dev/null || true",
                "update_note": "软件内置更新（闭源 .deb）",
                "description": "QQ Linux 官方客户端 (.deb)",
            },
            {
                "id": "wechat",
                "name": "微信 (WeChat)",
                "group": "浏览器与通信",
                "source": "deb",
                "install_dir": "/opt/wechat",
                "desktop_id": "wechat.desktop",
                "version_cmd": "dpkg-query -W -f='${Version}' wechat 2>/dev/null || true",
                "update_note": "软件内置更新（闭源 .deb）",
                "description": "微信 Linux 官方客户端 (.deb)",
            },
        ]
    }


def ensure_initialized() -> dict[str, str]:
    config_root().mkdir(parents=True, exist_ok=True)
    registry_dir().mkdir(parents=True, exist_ok=True)

    created: dict[str, str] = {}
    cfg_path = config_file()
    if not cfg_path.exists():
        dump_toml(cfg_path, DEFAULT_CONFIG)
        created["config"] = str(cfg_path)

    scripts_path = registry_file("scripts")
    if not scripts_path.exists():
        dump_toml(scripts_path, default_scripts_registry())
        created["scripts_registry"] = str(scripts_path)

    services_path = registry_file("services")
    if not services_path.exists():
        dump_toml(services_path, default_services_registry())
        created["services_registry"] = str(services_path)

    apps_path = registry_file("apps")
    if not apps_path.exists():
        dump_toml(apps_path, default_apps_registry())
        created["apps_registry"] = str(apps_path)

    return created


def load_config() -> dict[str, Any]:
    ensure_initialized()
    loaded = load_toml(config_file())
    merged: dict[str, Any] = {
        "general": {**DEFAULT_CONFIG["general"], **loaded.get("general", {})},
        "power": {**DEFAULT_CONFIG["power"], **loaded.get("power", {})},
    }
    return merged


def save_config(data: dict[str, Any], reason: str = "config-update", dry_run: bool = False) -> dict[str, Any]:
    ensure_initialized()
    cfg_path = config_file()
    backup_id: str | None = None
    if not dry_run and cfg_path.exists():
        max_keep = int(data.get("general", {}).get("max_backups", 30))
        record = create_backup(cfg_path, reason=reason, max_keep=max_keep)
        backup_id = record.id
    if not dry_run:
        dump_toml(cfg_path, data)
    return {"path": str(cfg_path), "backup_id": backup_id, "dry_run": dry_run}
