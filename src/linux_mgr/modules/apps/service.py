from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
import configparser
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse
from pathlib import Path
from typing import Any

from linux_mgr.core.backup import create_backup
from linux_mgr.core.config import ensure_initialized, load_config, save_config
from linux_mgr.core.paths import config_root, registry_file
from linux_mgr.core.privilege import build_privileged_command, run_privileged
from linux_mgr.core.toml_io import dump_toml, load_toml

FIELD_CODE_RE = re.compile(r"%[fFuUdDnNickvm]")
VERSION_NUM_RE = re.compile(r"\d+(?:\.\d+)+")
URL_RE = re.compile(r"https?://[^\s）)]+")
APT_PKG_RE = re.compile(r"[a-z0-9][a-z0-9+.-]+")
FWUPD_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
GITHUB_REPO_RE = re.compile(r"[A-Za-z0-9](?:-?[A-Za-z0-9])*/[A-Za-z0-9._-]{1,100}")
GITEA_REPO_RE = re.compile(
    r"([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+)"
    r"/([A-Za-z0-9](?:-?[A-Za-z0-9])*)/([A-Za-z0-9._-]{1,100})"
)
RADICLE_REPO_RE = re.compile(
    r"([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+)"
    r"/(rad:[A-Za-z0-9]{1,100})"
)
RADICLE_BRANCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}")
COMMIT_HASH_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9a-fA-F]{7,40}(?![0-9A-Fa-f])")
DPKG_PKG_RE = re.compile(r"dpkg-query\s+.*?\s([a-z0-9][a-z0-9+.-]+)\s*(?:2>|;|\||$)")
_EXCLUDED_ARCH_TOKENS = (
    "arm64",
    "aarch64",
    "armhf",
    "armv7",
    "i386",
    "i686",
    "riscv",
    "ppc64",
    "s390x",
    "dbgsym",
    "-dbg",
)
_ETAG_LOCK = threading.Lock()
_ETAG_CACHE_PATH = Path.home() / ".cache" / "linux-manager" / "github_etags.json"
_RELEASE_NOTES_LOCK = threading.Lock()
_RELEASE_NOTES_CACHE: dict[str, dict[str, Any]] = {}
SKIP_SHARE_DIRS = {
    "Trash",
    "applications",
    "color-schemes",
    "dolphin",
    "fcitx5",
    "flatpak",
    "fonts",
    "gvfs-metadata",
    "icons",
    "keyrings",
    "konsole",
    "kxmlgui5",
    "mime",
    "plasma",
    "sounds",
    "Steam",
    "themes",
    "wallpaper",
}
_UNIT_EXEC_RE = re.compile(r"^Exec(?:Start|StartPre|Reload)=(.+)$", re.MULTILINE)
_UNIT_DESC_RE = re.compile(r"^Description=(.+)$", re.MULTILINE)
_SSH_GIT_RE = re.compile(r"^git@([^:]+):(.+)$")
_NON_REPO_HOSTS = {"localhost", "127.0.0.1", "example.com"}
SKIP_WALK_DIRS = {
    ".cache",
    ".config",
    ".git",
    ".local",
    ".mozilla",
    ".npm",
    ".cargo",
    ".rustup",
    ".venv",
    "node_modules",
    "__pycache__",
}

CATEGORY_MAP: list[tuple[str, str]] = [
    ("Development", "开发工具"),
    ("IDE", "开发工具"),
    ("Network", "网络与通信"),
    ("WebBrowser", "网络与通信"),
    ("InstantMessaging", "网络与通信"),
    ("AudioVideo", "影音娱乐"),
    ("Audio", "影音娱乐"),
    ("Video", "影音娱乐"),
    ("Game", "游戏"),
    ("Office", "办公与阅读"),
    ("Graphics", "图像与设计"),
    ("System", "系统与工具"),
    ("Settings", "系统与工具"),
    ("Utility", "系统与工具"),
]


def _load_registry() -> dict[str, Any]:
    ensure_initialized()
    path = registry_file("apps")
    data = load_toml(path)
    if "items" not in data or not isinstance(data["items"], list):
        data["items"] = []
    return data


def _save_registry(data: dict[str, Any], reason: str, dry_run: bool = False) -> dict[str, Any]:
    path = registry_file("apps")
    backup_id: str | None = None
    if not dry_run and path.exists():
        max_keep = int(load_config()["general"].get("max_backups", 30))
        backup_id = create_backup(path, reason=reason, max_keep=max_keep).id
    if not dry_run:
        dump_toml(path, data)
    return {"path": str(path), "backup_id": backup_id, "dry_run": dry_run}


def _run_short_cmd(cmd_str: str | None, timeout: float = 2.5) -> str:
    if not cmd_str:
        return ""
    try:
        proc = subprocess.run(
            ["/bin/sh", "-c", cmd_str],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        out = proc.stdout.strip()
        return out.splitlines()[0].strip() if out else ""
    except Exception:
        return ""


def _map_desktop_group(categories_raw: str) -> str:
    cats = {c.strip() for c in categories_raw.split(";") if c.strip()}
    for key, label in CATEGORY_MAP:
        if key in cats:
            return label
    return "其他应用"


def _extract_url(text: str) -> str:
    match = URL_RE.search(text or "")
    return match.group(0) if match else ""


def _build_desktop_icon_index() -> dict[str, str]:
    index: dict[str, str] = {}
    search_dirs = [
        Path.home() / ".local" / "share" / "applications",
        Path("/usr/share/applications"),
        Path("/var/lib/snapd/desktop/applications"),
    ]
    for directory in search_dirs:
        if not directory.exists():
            continue
        for desktop_file in sorted(directory.glob("*.desktop")):
            parser = configparser.RawConfigParser(interpolation=None)
            try:
                parser.read(desktop_file, encoding="utf-8")
            except Exception:
                continue
            if not parser.has_section("Desktop Entry"):
                continue
            icon = parser["Desktop Entry"].get("Icon", "").strip()
            if not icon:
                continue
            index.setdefault(desktop_file.name, icon)
            index.setdefault(desktop_file.stem.lower(), icon)
    return index


def resolve_app_icon(item: dict[str, Any], desktop_icons: dict[str, str] | None = None) -> str:
    direct = str(item.get("icon") or "").strip()
    if direct:
        return direct

    icons = desktop_icons or {}
    desktop_id = str(item.get("desktop_id") or "").strip()
    if desktop_id and desktop_id in icons:
        return icons[desktop_id]

    candidates: list[str] = []
    app_id = str(item.get("id") or "").strip().lower()
    if app_id:
        candidates.append(app_id)
        if app_id.endswith("-app") and len(app_id) > 4:
            candidates.append(app_id[:-4])
    launch_cmd = str(item.get("launch_cmd") or "").strip()
    if launch_cmd:
        try:
            first_tok = shlex.split(launch_cmd)[0]
        except Exception:
            first_tok = launch_cmd.split()[0]
        cmd_name = Path(first_tok).name.lower()
        if cmd_name and cmd_name not in candidates:
            candidates.append(cmd_name)

    for key in candidates:
        if key in icons:
            return icons[key]
        for dkey, val in icons.items():
            stem_parts = dkey.lower().removesuffix(".desktop").split(".")
            if key in stem_parts:
                return val

    source = str(item.get("source") or "").lower()
    if app_id in {"tailscale", "cloudflared"}:
        return "network-vpn"
    if app_id in {"powershell", "uv"} or source == "bin":
        return "utilities-terminal"
    if source == "apt":
        return "system-software-update"
    if source in {"snap", "flatpak"}:
        return "package-x-generic"
    if source == "fwupd":
        return "application-x-firmware"
    return "application-x-executable"


def _parse_desktop_file(path: Path, is_user: bool) -> dict[str, Any] | None:
    parser = configparser.RawConfigParser(interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except Exception:
        return None
    if not parser.has_section("Desktop Entry"):
        return None
    entry = parser["Desktop Entry"]
    if entry.get("Type", "") != "Application":
        return None
    if entry.get("NoDisplay", "").lower() == "true" or entry.get("Hidden", "").lower() == "true":
        return None
    name = entry.get("Name[zh_CN]") or entry.get("Name") or path.stem
    icon = entry.get("Icon", "").strip()
    exec_line = entry.get("Exec", "").strip()
    if not exec_line:
        return None
    clean_exec = FIELD_CODE_RE.sub("", exec_line).strip()
    try:
        first_token = shlex.split(clean_exec)[0]
    except Exception:
        first_token = clean_exec.split()[0]
    resolved_bin = shutil.which(first_token) or first_token
    install_dir = str(Path(resolved_bin).expanduser().parent) if "/" in resolved_bin else str(path.parent)

    return {
        "id": path.name,
        "name": name,
        "group": "用户安装 (.desktop)" if is_user else _map_desktop_group(entry.get("Categories", "")),
        "source": "desktop",
        "icon": icon or "application-x-executable",
        "install_dir": install_dir,
        "desktop_path": str(path),
        "desktop_id": path.name,
        "launch_cmd": clean_exec,
        "description": entry.get("Comment[zh_CN]") or entry.get("Comment") or "",
        "version": "",
        "exists": True,
    }


def scan_desktop_apps() -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    search_dirs = [
        (Path.home() / ".local" / "share" / "applications", True),
        (Path("/usr/share/applications"), False),
        (Path("/var/lib/snapd/desktop/applications"), False),
    ]
    for directory, is_user in search_dirs:
        if not directory.exists():
            continue
        for desktop_file in sorted(directory.glob("*.desktop")):
            if desktop_file.name in seen:
                continue
            parsed = _parse_desktop_file(desktop_file, is_user=is_user)
            if parsed:
                seen[desktop_file.name] = parsed
    items = list(seen.values())
    items.sort(key=lambda x: (0 if x["group"].startswith("用户安装") else 1, x["group"], x["name"].lower()))
    return items


def scan_local_opt_and_bin() -> list[dict[str, Any]]:
    desktop_icons = _build_desktop_icon_index()
    items: list[dict[str, Any]] = []
    opt_dir = Path.home() / ".local" / "opt"
    if opt_dir.exists():
        for child in sorted(opt_dir.iterdir()):
            if child.name.startswith("."):
                continue
            item = {
                "id": f"opt:{child.name}",
                "name": child.name,
                "group": "~/.local/opt 手动目录",
                "source": "opt",
                "install_dir": str(child),
                "launch_cmd": "",
                "description": "手动解压或安装的独立软件目录",
                "version": "",
                "exists": child.exists(),
            }
            item["icon"] = resolve_app_icon({**item, "id": child.name}, desktop_icons)
            items.append(item)

    bin_dir = Path.home() / ".local" / "bin"
    if bin_dir.exists():
        for child in sorted(bin_dir.iterdir()):
            if child.name.startswith(".") or child.name.endswith(".bak-20261228"):
                continue
            target = str(child.resolve()) if child.is_symlink() else str(child)
            item = {
                "id": f"bin:{child.name}",
                "name": child.name,
                "group": "~/.local/bin 可执行文件",
                "source": "bin",
                "install_dir": str(Path(target).parent),
                "launch_cmd": str(child),
                "description": f"指向 {target}" if child.is_symlink() else "本地用户命令/二进制",
                "version": "",
                "exists": child.exists(),
            }
            item["icon"] = resolve_app_icon({**item, "id": child.name}, desktop_icons)
            items.append(item)
    return items


_APT_FAMILIES: list[tuple[str, str, tuple[str, ...]]] = [
    ("nvidia", "NVIDIA 显卡驱动", ("nvidia-", "libnvidia-", "linux-modules-nvidia-", "xserver-xorg-video-nvidia-")),
    ("linux-kernel", "Linux 内核组件", ("linux-image-", "linux-headers-", "linux-modules-", "linux-tools-")),
    ("kde-plasma", "KDE Plasma 桌面组件", ("plasma-", "libkf6", "kde-", "kwin-")),
]


def fold_apt_updates(apt_upgradable: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    ungrouped: list[dict[str, Any]] = []

    for item in apt_upgradable or []:
        name = str(item.get("name") or "").lower()
        matched_key = None
        for key, _label, prefixes in _APT_FAMILIES:
            if name.startswith(prefixes):
                matched_key = key
                break
        if matched_key is not None:
            grouped.setdefault(matched_key, []).append(item)
        else:
            ungrouped.append(item)

    result: list[dict[str, Any]] = []
    family_labels = {key: label for key, label, _ in _APT_FAMILIES}
    for key, pkgs in grouped.items():
        if len(pkgs) >= 3:
            names = [str(p.get("name") or "") for p in pkgs]
            sample_ver = str(pkgs[0].get("latest_version") or pkgs[0].get("description") or "")
            label = family_labels[key]
            result.append(
                {
                    "id": f"apt-group:{key}",
                    "name": f"{label}（共 {len(pkgs)} 项）",
                    "group": "APT 可更新",
                    "source": "apt",
                    "icon": "system-software-update",
                    "version": sample_ver,
                    "description": f"包含 {', '.join(names[:3])} 等 {len(pkgs)} 个配套包，建议一键整套升级",
                    "install_dir": "/usr/bin",
                    "can_auto_update": True,
                    "update_target": "apt",
                }
            )
        else:
            ungrouped.extend(pkgs)

    for item in ungrouped:
        result.append(
            {
                "id": item["id"],
                "name": item["name"],
                "group": "APT 可更新",
                "source": "apt",
                "icon": "system-software-update",
                "version": item.get("description", ""),
                "description": f"APT 包可更新：{item.get('description', '')}",
                "install_dir": "/usr/bin",
                "can_auto_update": True,
                "update_target": item["id"],
            }
        )
    return result


def list_apt_upgradable() -> list[dict[str, Any]]:
    proc = subprocess.run(
        ["apt", "list", "--upgradable"],
        capture_output=True,
        text=True,
        timeout=6.0,
        check=False,
    )
    items: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        if "/" not in line or line.startswith("Listing"):
            continue
        # Example: pkg/resolute-updates 1.2.3 amd64 [upgradable from: 1.2.2]
        pkg = line.split("/", 1)[0].strip()
        parts = line.split()
        new_ver = parts[1] if len(parts) > 1 else ""
        old_ver = ""
        if "upgradable from:" in line:
            old_ver = line.split("upgradable from:", 1)[1].rstrip("]").strip()
        items.append(
            {
                "id": f"apt:{pkg}",
                "name": pkg,
                "group": "APT 可更新包",
                "source": "apt",
                "icon": "system-software-update",
                "install_dir": "/usr/bin",
                "launch_cmd": "",
                "description": f"{old_ver} -> {new_ver}" if old_ver else new_ver,
                "version": old_ver,
                "latest_version": new_ver,
                "has_update": True,
                "can_auto_update": True,
                "exists": True,
            }
        )
    return items


def list_snap_apps() -> list[dict[str, Any]]:
    if not shutil.which("snap"):
        return []
    desktop_icons = _build_desktop_icon_index()
    proc = subprocess.run(["snap", "list"], capture_output=True, text=True, timeout=4.0, check=False)
    items: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2:
            continue
        name, ver = parts[0], parts[1]
        item = {
            "id": f"snap:{name}",
            "name": name,
            "group": "Snap 应用",
            "source": "snap",
            "install_dir": f"/snap/{name}/current",
            "launch_cmd": f"/snap/bin/{name}" if Path(f"/snap/bin/{name}").exists() else "",
            "description": f"Snap 包 ({ver})",
            "version": ver,
            "exists": True,
        }
        item["icon"] = resolve_app_icon({**item, "id": name}, desktop_icons)
        items.append(item)
    return items


def list_flatpak_apps() -> list[dict[str, Any]]:
    if not shutil.which("flatpak"):
        return []
    desktop_icons = _build_desktop_icon_index()
    proc = subprocess.run(
        ["flatpak", "list", "--app", "--columns=application,name,version"],
        capture_output=True,
        text=True,
        timeout=4.0,
        check=False,
    )
    items: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        app_id = parts[0].strip()
        name = parts[1].strip()
        ver = parts[2].strip() if len(parts) > 2 else ""
        item = {
            "id": f"flatpak:{app_id}",
            "name": name,
            "group": "Flatpak 应用",
            "source": "flatpak",
            "install_dir": str(Path.home() / ".local" / "share" / "flatpak"),
            "launch_cmd": f"flatpak run {app_id}",
            "description": app_id,
            "version": ver,
            "exists": True,
        }
        item["icon"] = resolve_app_icon({**item, "id": app_id}, desktop_icons)
        items.append(item)
    return items


def list_apps(view: str = "managed", group: str | None = None, include_version: bool = True) -> list[dict[str, Any]]:
    if view == "managed":
        registry = _load_registry()
        desktop_icons = _build_desktop_icon_index()
        results: list[dict[str, Any]] = []
        for raw in registry["items"]:
            grp = str(raw.get("group", "其他"))
            if group and grp != group:
                continue
            install_dir = str(Path(str(raw.get("install_dir", ""))).expanduser()) if raw.get("install_dir") else ""
            launch_cmd = str(raw.get("launch_cmd", ""))
            source = str(raw.get("source", "opt"))
            github_repo = str(raw.get("github_repo", ""))
            gitea_repo = str(raw.get("gitea_repo", ""))
            radicle_repo = str(raw.get("radicle_repo", ""))
            radicle_branch = str(raw.get("radicle_branch", "") or "main")
            update_cmd = str(raw.get("update_cmd", ""))
            update_timeout_sec = int(_update_timeout(raw, default=0.0))
            update_note = str(raw.get("update_note", ""))
            version = _run_short_cmd(raw.get("version_cmd")) if include_version else ""
            exists = Path(install_dir).exists() if install_dir else True
            item: dict[str, Any] = {
                "id": str(raw["id"]),
                "name": str(raw.get("name", raw["id"])),
                "group": grp,
                "source": source,
                "install_dir": install_dir,
                "launch_cmd": launch_cmd,
                "desktop_id": str(raw.get("desktop_id", "")),
                "github_repo": github_repo,
                "gitea_repo": gitea_repo,
                "radicle_repo": radicle_repo,
                "radicle_branch": radicle_branch,
                "update_cmd": update_cmd,
                "update_timeout_sec": update_timeout_sec,
                "update_privileged": bool(raw.get("update_privileged", False)),
                "update_note": update_note,
                "update_url": _extract_url(update_note),
                "can_auto_update": bool(update_cmd or (source == "deb" and _valid_github_repo(github_repo))),
                "description": str(raw.get("description", "")),
                "version": version,
                "exists": exists,
            }
            item["icon"] = resolve_app_icon({**item, "icon": raw.get("icon", "")}, desktop_icons)
            results.append(item)
        results.sort(key=lambda x: (x["group"], x["name"].lower()))
        return results

    if view == "desktop":
        items = scan_desktop_apps()
    elif view == "opt":
        items = scan_local_opt_and_bin()
    elif view == "apt":
        items = list_apt_upgradable()
    elif view == "snap":
        items = list_snap_apps()
    elif view == "flatpak":
        items = list_flatpak_apps()
    else:
        raise ValueError(f"Unsupported view '{view}'. Expected: managed, desktop, opt, apt, snap, flatpak.")

    if group:
        items = [x for x in items if x.get("group") == group]
    return items


def launch_app(target: str, desktop_id: str = "", launch_cmd: str = "", dry_run: bool = False) -> dict[str, Any]:
    resolved_desktop = desktop_id
    resolved_cmd = launch_cmd

    if not resolved_desktop and not resolved_cmd:
        for item in list_apps(view="managed", include_version=False):
            if item["id"] == target or item["name"] == target:
                resolved_desktop = item.get("desktop_id", "")
                resolved_cmd = item.get("launch_cmd", "")
                break

    if not resolved_desktop and not resolved_cmd:
        for item in scan_desktop_apps():
            if item["id"] == target or item["name"] == target:
                resolved_desktop = item.get("desktop_id", "")
                resolved_cmd = item.get("launch_cmd", "")
                break

    if resolved_desktop and shutil.which("gtk-launch"):
        cmd = ["gtk-launch", resolved_desktop]
    elif resolved_cmd:
        cmd = shlex.split(resolved_cmd)
    else:
        raise RuntimeError(f"Cannot resolve launch command for '{target}'")

    if dry_run:
        return {"ok": True, "dry_run": True, "target": target, "command": cmd}

    from linux_mgr.modules.power.gpu import menu_env
    app_key = resolved_desktop.removesuffix(".desktop") if resolved_desktop else Path(cmd[0]).name
    subprocess.Popen(cmd, start_new_session=True, env=menu_env(app_key),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True, "dry_run": False, "target": target, "command": cmd}


def _valid_github_repo(repo: str) -> bool:
    if not isinstance(repo, str) or not GITHUB_REPO_RE.fullmatch(repo):
        return False
    owner, name = repo.split("/")
    return len(owner) <= 39 and name not in {".", ".."} and not name.lower().endswith(".git")


def _parse_gitea_repo(repo: str) -> tuple[str, str, str] | None:
    if not isinstance(repo, str):
        return None
    m = GITEA_REPO_RE.fullmatch(repo)
    if not m:
        return None
    host, owner, name = m.groups()
    if len(host) > 253 or not any(ch.isalpha() for ch in host):
        return None
    if len(owner) > 39 or name in {".", ".."} or name.lower().endswith(".git"):
        return None
    return host, owner, name


def _valid_gitea_repo(repo: str) -> bool:
    return _parse_gitea_repo(repo) is not None


def _parse_radicle_repo(repo: str) -> tuple[str, str] | None:
    if not isinstance(repo, str):
        return None
    match = RADICLE_REPO_RE.fullmatch(repo)
    if not match:
        return None
    host, rid = match.groups()
    if len(host) > 253 or not any(ch.isalpha() for ch in host):
        return None
    return host, rid


def _valid_radicle_repo(repo: str) -> bool:
    return _parse_radicle_repo(repo) is not None


def _valid_radicle_branch(branch: str) -> bool:
    if not isinstance(branch, str) or not RADICLE_BRANCH_RE.fullmatch(branch):
        return False
    return ".." not in branch and "//" not in branch and not branch.startswith("/") and not branch.endswith("/")


def _radicle_branch(item: dict[str, Any]) -> str:
    branch = str(item.get("radicle_branch") or "main").strip() or "main"
    return branch


def _update_timeout(item: dict[str, Any], default: float = 180.0) -> float:
    raw = item.get("update_timeout_sec")
    try:
        value = int(raw) if raw is not None and raw != "" else 0
    except (TypeError, ValueError):
        value = 0
    return float(value) if value > 0 else float(default)


def _resolve_release_source(item: dict[str, Any], target: str) -> tuple[str, str]:
    raw_github = item.get("github_repo")
    if raw_github is not None and raw_github != "":
        if not _valid_github_repo(raw_github):
            raise ValueError(f"Invalid or missing github_repo for '{target}': expected owner/repo")
        return "github", raw_github
    raw_gitea = item.get("gitea_repo")
    if raw_gitea is not None and raw_gitea != "":
        if not _valid_gitea_repo(raw_gitea):
            raise ValueError(f"Invalid gitea_repo for '{target}': expected host/owner/repo")
        return "gitea", raw_gitea
    raw_radicle = item.get("radicle_repo")
    if raw_radicle is not None and raw_radicle != "":
        if not _valid_radicle_repo(raw_radicle):
            raise ValueError(f"Invalid or missing radicle_repo for '{target}': expected host/rad:rid")
        return "radicle", raw_radicle
    raise ValueError(f"Invalid or missing github_repo for '{target}': expected owner/repo")


def release_url(target: str) -> str:
    for item in _load_registry()["items"]:
        if item.get("id") == target:
            kind, repo = _resolve_release_source(item, target)
            if kind == "github":
                return f"https://github.com/{repo}/releases/latest"
            if kind == "gitea":
                host, owner, name = _parse_gitea_repo(repo) or ("", "", "")
                return f"https://{host}/{owner}/{name}/releases/latest"
            host, rid = _parse_radicle_repo(repo) or ("", "")
            return f"https://radicle.network/nodes/{host}/{rid}"
    raise KeyError(f"Managed app not found: {target}")


def _load_etag_cache() -> dict[str, dict[str, str]]:
    try:
        if _ETAG_CACHE_PATH.exists():
            data = json.loads(_ETAG_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_etag_cache(cache: dict[str, dict[str, str]]) -> None:
    try:
        _ETAG_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _ETAG_CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def pick_amd64_deb_asset(assets: list[dict[str, Any]]) -> dict[str, Any] | None:
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for asset in assets or []:
        name = str(asset.get("name") or "").strip()
        url = str(asset.get("browser_download_url") or "").strip()
        low = name.lower()
        if not low.endswith(".deb") or not url.startswith("https://github.com/"):
            continue
        if any(tok in low for tok in _EXCLUDED_ARCH_TOKENS):
            continue
        score = 0
        if any(tok in low for tok in ("amd64", "x86_64", "x64")):
            score += 10
        if "ubuntu" in low:
            score += 5
            if "24.04" in low or "26.04" in low:
                score += 2
        if "debian" in low:
            score += 2
        size = int(asset.get("size") or 0)
        scored.append((score, -len(name), {"name": name, "url": url, "size": size}))
    if not scored:
        return None
    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return scored[0][2]


def _github_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "linux-manager/0.1"}
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if not token:
        token_file = config_root() / "github_token"
        if token_file.exists():
            try:
                token = token_file.read_text(encoding="utf-8").strip()
            except Exception:
                token = ""
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _gitea_headers() -> dict[str, str]:
    return {"Accept": "application/json", "User-Agent": "linux-manager/0.1"}


def _fetch_github_latest_release(repo: str, timeout: float = 15.0) -> dict[str, Any] | None:
    if not _valid_github_repo(repo):
        return None
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(url, headers=_github_headers())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def _fetch_gitea_latest_release(repo: str, timeout: float = 15.0) -> dict[str, Any] | None:
    parsed = _parse_gitea_repo(repo)
    if not parsed:
        return None
    host, owner, name = parsed
    url = f"https://{host}/api/v1/repos/{owner}/{name}/releases/latest"
    req = urllib.request.Request(url, headers=_gitea_headers())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def format_release_notes(
    app_name: str,
    repo: str,
    release: dict[str, Any],
    deb_asset: dict[str, Any] | None = None,
) -> str:
    tag = str(release.get("tag_name") or "未知").strip()
    published_raw = str(release.get("published_at") or "").strip()
    published_date = published_raw[:10] if len(published_raw) >= 10 else (published_raw or "未知")
    body = str(release.get("body") or "").strip() or "（该版本未填写更新说明）"

    header = [
        f"【{app_name} 最新更新内容】",
        f"版本: {tag} · 发布日期: {published_date}",
        f"仓库: {repo}",
    ]
    if deb_asset:
        size_mb = float(deb_asset.get("size") or 0) / (1024 * 1024)
        size_txt = f" ({size_mb:.1f} MiB)" if size_mb > 0 else ""
        header.append(f"自动安装包: {deb_asset['name']}{size_txt}")
    header.append("─" * 40)
    return "\n".join(header) + "\n" + body


def fetch_release_notes(target: str, use_cache: bool = True) -> dict[str, Any]:
    app_entry = None
    for item in _load_registry()["items"]:
        if item.get("id") == target:
            app_entry = item
            break
    if not app_entry:
        raise KeyError(f"Managed app not found: {target}")

    kind, repo = _resolve_release_source(app_entry, target)
    branch = _radicle_branch(app_entry) if kind == "radicle" else ""
    cache_key = repo if kind == "github" else (f"gitea:{repo}" if kind == "gitea" else f"radicle:{repo}@{branch}")

    if use_cache:
        with _RELEASE_NOTES_LOCK:
            cached = _RELEASE_NOTES_CACHE.get(cache_key)
            if cached is not None:
                return dict(cached)

    commit = ""
    if kind == "github":
        release = _fetch_github_latest_release(repo)
        fallback_url = f"https://github.com/{repo}/releases/latest"
        provider_label = "GitHub"
    elif kind == "gitea":
        release = _fetch_gitea_latest_release(repo)
        host, owner, name_part = _parse_gitea_repo(repo) or ("", "", "")
        fallback_url = f"https://{host}/{owner}/{name_part}/releases/latest"
        provider_label = "Gitea"
    else:
        commit = _fetch_radicle_branch_head(repo, branch) or ""
        fallback_url = _radicle_web_url(repo)
        provider_label = "Radicle"
        release = None
        if commit:
            detail = _fetch_radicle_commit(repo, commit) or {}
            commit_obj = detail.get("commit") if isinstance(detail.get("commit"), dict) else detail
            summary = str(commit_obj.get("summary") or "").strip()
            description = str(commit_obj.get("description") or "").strip()
            if summary and description and summary not in description:
                body_text = f"{summary}\n\n{description}"
            else:
                body_text = description or summary
            committer = commit_obj.get("committer") if isinstance(commit_obj.get("committer"), dict) else {}
            timestamp = committer.get("time")
            published = ""
            if timestamp:
                try:
                    published = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(timestamp)))
                except (TypeError, ValueError, OverflowError):
                    published = ""
            release = {
                "tag_name": commit[:8],
                "published_at": published,
                "html_url": fallback_url,
                "body": body_text or "（该提交未填写更新说明）",
                "assets": [],
            }

    if not release:
        target_label = f"{repo}@{branch}" if kind == "radicle" else repo
        raise RuntimeError(f"无法从 {provider_label} ({target_label}) 拉取最新发布说明")

    deb_asset = None
    if kind == "github" and str(app_entry.get("source") or "") == "deb":
        deb_asset = pick_amd64_deb_asset(release.get("assets") or [])

    name = str(app_entry.get("name") or target)
    tag = str(release.get("tag_name") or "").strip()
    published_raw = str(release.get("published_at") or "").strip()
    date_str = published_raw[:10] if len(published_raw) >= 10 else published_raw
    html_url = str(release.get("html_url") or fallback_url)
    body = str(release.get("body") or "").strip()
    repo_display = f"{repo}@{branch}" if kind == "radicle" else repo
    formatted = format_release_notes(name, repo_display, release, deb_asset=deb_asset)

    result: dict[str, Any] = {
        "id": target,
        "name": name,
        "repo": repo,
        "tag": tag,
        "published_at": date_str,
        "html_url": html_url,
        "body": body,
        "formatted": formatted,
    }
    if kind == "radicle":
        result["branch"] = branch
        result["commit"] = commit
    with _RELEASE_NOTES_LOCK:
        _RELEASE_NOTES_CACHE[cache_key] = dict(result)
    return result


def _fetch_latest_tag_from_url(url: str, cache_key: str, headers: dict[str, str], timeout: float = 12.0) -> str | None:
    cached_tag: str | None = None
    with _ETAG_LOCK:
        cache = _load_etag_cache()
        entry = cache.get(cache_key)
        if isinstance(entry, dict) and entry.get("etag") and entry.get("tag"):
            headers["If-None-Match"] = entry["etag"]
            cached_tag = entry["tag"]

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            tag = str(payload.get("tag_name", "")).strip() or None
            etag = resp.headers.get("ETag", "").strip()
            if tag and etag:
                with _ETAG_LOCK:
                    latest_cache = _load_etag_cache()
                    latest_cache[cache_key] = {"etag": etag, "tag": tag}
                    _save_etag_cache(latest_cache)
            return tag
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and cached_tag:
            return cached_tag
        return cached_tag
    except Exception:
        return cached_tag


def _fetch_github_latest_tag(repo: str, timeout: float = 12.0) -> str | None:
    if not _valid_github_repo(repo):
        return None
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    return _fetch_latest_tag_from_url(url, repo, _github_headers(), timeout=timeout)


def _fetch_gitea_latest_tag(repo: str, timeout: float = 12.0) -> str | None:
    parsed = _parse_gitea_repo(repo)
    if not parsed:
        return None
    host, owner, name = parsed
    url = f"https://{host}/api/v1/repos/{owner}/{name}/releases/latest"
    return _fetch_latest_tag_from_url(url, f"gitea:{repo}", _gitea_headers(), timeout=timeout)


def _radicle_headers() -> dict[str, str]:
    return {"Accept": "application/json", "User-Agent": "linux-manager/0.1"}


def _radicle_api_base(repo: str) -> str | None:
    parsed = _parse_radicle_repo(repo)
    if not parsed:
        return None
    host, rid = parsed
    return f"https://{host}/api/v1/repos/{rid}"


def _radicle_web_url(repo: str) -> str:
    parsed = _parse_radicle_repo(repo)
    if not parsed:
        return ""
    host, rid = parsed
    return f"https://radicle.network/nodes/{host}/{rid}"


def _fetch_radicle_branch_head(repo: str, branch: str = "main", timeout: float = 12.0) -> str | None:
    base = _radicle_api_base(repo)
    if not base or not _valid_radicle_branch(branch):
        return None
    headers = _radicle_headers()
    try:
        with urllib.request.urlopen(urllib.request.Request(base, headers=headers), timeout=timeout) as resp:
            project = json.loads(resp.read().decode("utf-8"))
        delegate = ""
        for entry in project.get("delegates") or []:
            did = str(entry.get("id") or "").strip()
            if did.startswith("did:key:"):
                did = did[len("did:key:"):]
            if did:
                delegate = did
                break
        if not delegate:
            return None
        remote_url = f"{base}/remotes/{delegate}"
        with urllib.request.urlopen(urllib.request.Request(remote_url, headers=headers), timeout=timeout) as resp:
            remote = json.loads(resp.read().decode("utf-8"))
        head = str((remote.get("heads") or {}).get(branch) or "").strip()
        if not head:
            refs = remote.get("refs") or {}
            head = str(refs.get(f"refs/heads/{branch}") or "").strip()
        return head or None
    except Exception:
        return None


def _fetch_radicle_commit(repo: str, commit: str, timeout: float = 12.0) -> dict[str, Any] | None:
    base = _radicle_api_base(repo)
    if not base or not COMMIT_HASH_RE.fullmatch(commit or ""):
        return None
    try:
        url = f"{base}/commits/{commit}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=_radicle_headers()), timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def _extract_commit_hash(text: str) -> str | None:
    matches = COMMIT_HASH_RE.findall(text or "")
    return matches[-1].lower() if matches else None


def _extract_version_tuple(text: str) -> tuple[int, ...] | None:
    match = VERSION_NUM_RE.search(text or "")
    if not match:
        return None
    return tuple(int(part) for part in match.group(0).split("."))


def _inspect_deb_package(pkg: str) -> tuple[str, str]:
    install_dir = "/usr/bin"
    desktop_id = ""
    try:
        proc = subprocess.run(
            ["dpkg-query", "-L", pkg],
            capture_output=True,
            text=True,
            timeout=2.5,
            check=False,
        )
        for line in proc.stdout.splitlines():
            stripped = line.strip()
            if not desktop_id and stripped.startswith("/usr/share/applications/") and stripped.endswith(".desktop"):
                desktop_id = Path(stripped).name
            if install_dir == "/usr/bin" and stripped.startswith("/opt/"):
                parts = Path(stripped).parts
                if len(parts) >= 3:
                    install_dir = str(Path(parts[0]) / parts[1] / parts[2])
    except Exception:
        pass
    return install_dir, desktop_id


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", (text or "").lower()).strip("-") or (text or "").lower()


def _parse_repo_from_url(url: str) -> tuple[str, str]:
    """Extract ('github', 'owner/repo') or ('gitea', 'host/owner/repo') from a URL or git remote."""
    raw = (url or "").strip()
    if not raw:
        return "", ""
    host = ""
    path = ""
    ssh_match = _SSH_GIT_RE.match(raw)
    if ssh_match:
        host = ssh_match.group(1).lower()
        path = ssh_match.group(2)
    else:
        parsed = urlparse(raw)
        if parsed.scheme not in {"http", "https", "ssh", "git"}:
            return "", ""
        host = (parsed.hostname or "").lower()
        path = parsed.path
    if not host or host in _NON_REPO_HOSTS:
        return "", ""
    parts = [part for part in path.strip("/").split("/") if part]
    if len(parts) < 2:
        return "", ""
    owner = parts[0]
    name = parts[1].removesuffix(".git")
    if host == "github.com":
        repo = f"{owner}/{name}"
        if _valid_github_repo(repo):
            return "github", repo
        return "", ""
    gitea_candidate = f"{host}/{owner}/{name}"
    if _valid_gitea_repo(gitea_candidate) and len(parts) == 2:
        return "gitea", gitea_candidate
    if _valid_gitea_repo(gitea_candidate) and parts[2].lower() in {"releases", "tags", "tree", "blob"}:
        return "gitea", gitea_candidate
    return "", ""


def _infer_deb_update_source(pkg: str) -> tuple[str, str]:
    try:
        proc = subprocess.run(
            ["dpkg-query", "-s", pkg],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except Exception:
        return "", ""
    if proc.returncode != 0:
        return "", ""
    for line in proc.stdout.splitlines():
        if line.lower().startswith("homepage:"):
            homepage = line.split(":", 1)[1].strip()
            kind, repo = _parse_repo_from_url(homepage)
            if kind == "github":
                return repo, ""
            if kind == "gitea":
                return "", repo
    return "", ""


def _find_git_repo_dir(path: Path) -> Path | None:
    if not path.exists():
        return None
    if (path / ".git").exists():
        return path
    source_sub = path / "source"
    if source_sub.is_dir() and (source_sub / ".git").exists():
        return source_sub
    return None


def _infer_git_info(path: Path) -> dict[str, str]:
    repo_dir = _find_git_repo_dir(path)
    if not repo_dir:
        return {}
    info: dict[str, str] = {"repo_dir": str(repo_dir)}
    try:
        remote = subprocess.run(
            ["git", "-C", str(repo_dir), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if remote.returncode == 0 and remote.stdout.strip():
            kind, repo = _parse_repo_from_url(remote.stdout.strip())
            if kind == "github":
                info["github_repo"] = repo
            elif kind == "gitea":
                info["gitea_repo"] = repo
    except Exception:
        pass
    vcmd = f"git -C {shlex.quote(str(repo_dir))} describe --tags --always 2>/dev/null || true"
    try:
        ver_proc = subprocess.run(
            ["git", "-C", str(repo_dir), "describe", "--tags", "--always"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if ver_proc.returncode == 0 and ver_proc.stdout.strip():
            info["version"] = ver_proc.stdout.strip()
            info["version_cmd"] = vcmd
    except Exception:
        pass
    return info


def _infer_version_from_filename(stem: str) -> str:
    match = re.search(r"(?:^|[-_])v?(\d+(?:\.\d+)+)(?:[-_]|$)", stem or "", re.IGNORECASE)
    return match.group(1) if match else ""


def _scan_local_deb_candidates() -> list[dict[str, Any]]:
    if not shutil.which("apt"):
        return []
    try:
        proc = subprocess.run(
            ["apt", "list", "--installed"],
            capture_output=True,
            text=True,
            timeout=6.0,
            check=False,
        )
    except Exception:
        return []

    candidates: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        if "[installed,local]" not in line or "/" not in line:
            continue
        pkg = line.split("/", 1)[0].strip()
        parts = line.split()
        ver = parts[1] if len(parts) > 1 else ""
        install_dir, desktop_id = _inspect_deb_package(pkg)
        github_repo, gitea_repo = _infer_deb_update_source(pkg)
        update_note = (
            f"已自动识别更新源（{github_repo or gitea_repo}）"
            if (github_repo or gitea_repo)
            else "待配置更新源（可补充 github_repo 或内置更新说明）"
        )
        candidates.append(
            {
                "id": pkg,
                "name": pkg,
                "group": "本地安装 (.deb)",
                "source": "deb",
                "install_dir": install_dir,
                "desktop_id": desktop_id,
                "launch_cmd": "",
                "version": ver,
                "version_cmd": f"dpkg-query -W -f='${{Version}}' {pkg} 2>/dev/null || true",
                "github_repo": github_repo,
                "gitea_repo": gitea_repo,
                "update_cmd": "",
                "update_note": update_note,
                "description": f"本地手动安装的 .deb 包 ({ver})" if ver else "本地手动安装的 .deb 包",
            }
        )
    return candidates


def _scan_opt_candidates(opt_dir: Path | None = None) -> list[dict[str, Any]]:
    root = opt_dir or (Path.home() / ".local" / "opt")
    if not root.exists():
        return []
    candidates: list[dict[str, Any]] = []
    for child in sorted(root.iterdir()):
        if child.name.startswith("."):
            continue
        slug = _slugify(child.name)
        git_info = _infer_git_info(child)
        github_repo = git_info.get("github_repo", "")
        gitea_repo = git_info.get("gitea_repo", "")
        update_note = (
            f"已从 Git 远端识别更新源（{github_repo or gitea_repo}）"
            if (github_repo or gitea_repo)
            else "手动目录（可补充启动命令与更新源）"
        )
        candidates.append(
            {
                "id": slug,
                "name": child.name,
                "group": "本地安装 (opt)",
                "source": "opt",
                "install_dir": str(child),
                "desktop_id": "",
                "launch_cmd": "",
                "version": git_info.get("version", ""),
                "version_cmd": git_info.get("version_cmd", ""),
                "github_repo": github_repo,
                "gitea_repo": gitea_repo,
                "update_cmd": "",
                "update_note": update_note,
                "description": f"~/.local/opt 目录下的独立软件 ({child.name})",
            }
        )
    return candidates


def _scan_appimage_candidates(home_dir: Path | None = None, max_depth: int = 3) -> list[dict[str, Any]]:
    root = (home_dir or Path.home()).resolve()
    if not root.exists():
        return []
    candidates: list[dict[str, Any]] = []
    root_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        depth = len(current.parts) - root_depth
        if depth >= max_depth:
            dirnames[:] = []
        else:
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP_WALK_DIRS]
        for fname in sorted(filenames):
            if not fname.lower().endswith(".appimage"):
                continue
            fpath = current / fname
            stem = fpath.stem
            slug = _slugify(stem)
            ver = _infer_version_from_filename(stem)
            candidates.append(
                {
                    "id": slug,
                    "name": stem,
                    "group": "AppImage 应用",
                    "source": "appimage",
                    "install_dir": str(current),
                    "desktop_id": "",
                    "launch_cmd": str(fpath),
                    "version": ver,
                    "version_cmd": "",
                    "github_repo": "",
                    "gitea_repo": "",
                    "update_cmd": "",
                    "update_note": "AppImage 便携包（可补充 github_repo）",
                    "description": f"AppImage 应用 ({fpath})",
                }
            )
    return candidates


def _scan_fcitx5_addon_candidates(home_dir: Path | None = None) -> list[dict[str, Any]]:
    root = home_dir or Path.home()
    addon_dir = root / ".local" / "share" / "fcitx5" / "addon"
    if not addon_dir.is_dir():
        return []
    share_root = root / ".local" / "share"
    candidates: list[dict[str, Any]] = []
    for conf in sorted(addon_dir.glob("*.conf")):
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(conf, encoding="utf-8")
        except Exception:
            continue
        if not parser.has_section("Addon"):
            continue
        addon = parser["Addon"]
        display_name = addon.get("Name", "").strip() or conf.stem
        comment = addon.get("Comment", "").strip()
        library = addon.get("Library", "").strip()
        stem_slug = _slugify(conf.stem)
        install_dir = str(Path(library).parent) if library else str(addon_dir)

        git_info: dict[str, str] = {}
        matched_share_dir: Path | None = None
        if share_root.is_dir():
            for candidate_name in (conf.stem, f"{conf.stem}-ime"):
                probe = share_root / candidate_name
                if probe.is_dir():
                    found = _infer_git_info(probe)
                    if found:
                        git_info = found
                        matched_share_dir = probe
                        break
        if not git_info and library:
            lib_parent = Path(library).parent
            git_info = _infer_git_info(lib_parent)
        github_repo = git_info.get("github_repo", "")
        gitea_repo = git_info.get("gitea_repo", "")
        repo_slug = _slugify(github_repo.split("/", 1)[1]) if github_repo else (
            _slugify(gitea_repo.rsplit("/", 1)[1]) if gitea_repo else stem_slug
        )
        candidates.append(
            {
                "id": repo_slug,
                "name": f"{display_name} (Fcitx5 插件)",
                "group": "输入法与插件",
                "source": "github" if github_repo else ("opt" if not gitea_repo else "gitea"),
                "install_dir": str(matched_share_dir) if matched_share_dir and not library else install_dir,
                "source_dir": git_info.get("repo_dir", ""),
                "desktop_id": "",
                "launch_cmd": "systemsettings kcm_fcitx5",
                "version": git_info.get("version", ""),
                "version_cmd": git_info.get("version_cmd", ""),
                "github_repo": github_repo,
                "gitea_repo": gitea_repo,
                "update_cmd": "",
                "update_note": (
                    f"已从源码仓库识别更新源（{github_repo or gitea_repo}）"
                    if (github_repo or gitea_repo)
                    else "用户级 Fcitx5 插件（可补充 github_repo）"
                ),
                "description": comment or f"Fcitx5 用户级插件 ({conf.name})",
            }
        )
    return candidates


def _scan_local_share_git_candidates(share_dir: Path | None = None) -> list[dict[str, Any]]:
    root = share_dir or (Path.home() / ".local" / "share")
    if not root.is_dir():
        return []
    candidates: list[dict[str, Any]] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith(".") or child.name in SKIP_SHARE_DIRS:
            continue
        git_info = _infer_git_info(child)
        if not git_info:
            continue
        github_repo = git_info.get("github_repo", "")
        gitea_repo = git_info.get("gitea_repo", "")
        repo_slug = _slugify(github_repo.split("/", 1)[1]) if github_repo else (
            _slugify(gitea_repo.rsplit("/", 1)[1]) if gitea_repo else _slugify(child.name)
        )
        candidates.append(
            {
                "id": repo_slug,
                "name": child.name,
                "group": "本地源码工具",
                "source": "github" if github_repo else ("gitea" if gitea_repo else "opt"),
                "install_dir": str(child),
                "source_dir": git_info.get("repo_dir", ""),
                "desktop_id": "",
                "launch_cmd": "",
                "version": git_info.get("version", ""),
                "version_cmd": git_info.get("version_cmd", ""),
                "github_repo": github_repo,
                "gitea_repo": gitea_repo,
                "update_cmd": "",
                "update_note": (
                    f"已从 Git 远端识别更新源（{github_repo or gitea_repo}）"
                    if (github_repo or gitea_repo)
                    else "本地 Git 仓库（未配置 GitHub/Gitea 远端）"
                ),
                "description": f"~/.local/share 下的源码安装项目 ({child.name})",
            }
        )
    return candidates


def _scan_local_bin_candidates(bin_dir: Path | None = None, home_dir: Path | None = None) -> list[dict[str, Any]]:
    home = (home_dir or Path.home()).resolve()
    root = bin_dir or (home / ".local" / "bin")
    if not root.is_dir():
        return []
    local_roots = [home / ".local" / "opt", home / ".local" / "share"]
    candidates: list[dict[str, Any]] = []
    for child in sorted(root.iterdir()):
        if child.name.startswith(".") or ".bak" in child.name or child.name == "lm":
            continue
        if not child.is_symlink() and not child.is_file():
            continue
        if not os.access(child, os.X_OK):
            continue
        try:
            resolved = child.resolve()
        except Exception:
            continue
        under_local = any(resolved.is_relative_to(base) for base in local_roots if base.exists())
        if not child.is_symlink() and not under_local:
            continue
        git_info: dict[str, str] = {}
        if under_local:
            for parent in (resolved.parent, *list(resolved.parents)[:3]):
                git_info = _infer_git_info(parent)
                if git_info:
                    break
        github_repo = git_info.get("github_repo", "")
        gitea_repo = git_info.get("gitea_repo", "")
        if not (github_repo or gitea_repo):
            # Only surface ~/.local/bin items without a git repo when pointing directly into ~/.local/opt.
            if not (child.is_symlink() and (home / ".local" / "opt").exists() and resolved.is_relative_to(home / ".local" / "opt")):
                continue
        candidates.append(
            {
                "id": _slugify(child.name),
                "name": child.name,
                "group": "命令行工具 (bin)",
                "source": "bin",
                "install_dir": str(resolved.parent),
                "source_dir": git_info.get("repo_dir", ""),
                "desktop_id": "",
                "launch_cmd": str(child),
                "version": git_info.get("version", ""),
                "version_cmd": git_info.get("version_cmd", ""),
                "github_repo": github_repo,
                "gitea_repo": gitea_repo,
                "update_cmd": "",
                "update_note": (
                    f"已从 Git 远端识别更新源（{github_repo or gitea_repo}）"
                    if (github_repo or gitea_repo)
                    else "用户命令行工具（可补充更新源）"
                ),
                "description": f"~/.local/bin 工具 -> {resolved}",
            }
        )
    return candidates


def _load_managed_service_units() -> set[str]:
    path = registry_file("services")
    if not path.exists():
        return set()
    try:
        data = load_toml(path)
    except Exception:
        return set()
    return {str(item.get("unit", "")).strip() for item in data.get("items", []) if item.get("unit")}


def _discover_companion_units(
    cand: dict[str, Any],
    user_unit_dir: Path | None = None,
    managed_units: set[str] | None = None,
) -> list[dict[str, Any]]:
    unit_dir = user_unit_dir or (Path.home() / ".config" / "systemd" / "user")
    if not unit_dir.is_dir():
        return []
    managed = managed_units if managed_units is not None else _load_managed_service_units()
    tokens: set[str] = set()
    for key in ("install_dir", "source_dir"):
        val = str(cand.get(key) or "").strip()
        if val and val not in {"/usr/bin", "/usr/share"}:
            tokens.add(val)
            base_name = Path(val).name
            if base_name and base_name not in {"source", "arm64", "bin", "lib", "opt"}:
                tokens.add(base_name)
    prefixes: set[str] = set()
    cid = _slugify(str(cand.get("id") or ""))
    if len(cid) >= 4:
        prefixes.add(cid)
        prefixes.add(cid.split("-", 1)[0])
    for key in ("install_dir", "source_dir"):
        val = str(cand.get(key) or "").strip()
        if val:
            part = Path(val).name.lower()
            if part in {"source", "arm64", "bin"}:
                part = Path(val).parent.name.lower()
            head = part.split("-", 1)[0]
            if len(head) >= 4:
                prefixes.add(head)

    matched: list[dict[str, Any]] = []
    for unit_path in sorted(unit_dir.iterdir()):
        if not unit_path.is_file() or not unit_path.name.endswith((".service", ".timer")):
            continue
        uname = unit_path.name
        if uname in managed:
            continue
        try:
            content = unit_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        exec_lines = "\n".join(_UNIT_EXEC_RE.findall(content))
        stem_low = unit_path.stem.lower()
        hit = any(tok in exec_lines for tok in tokens if len(tok) >= 4) or any(
            stem_low == pref or stem_low.startswith(f"{pref}-") or stem_low.startswith(f"{pref}_")
            for pref in prefixes
        )
        if not hit:
            continue
        desc_match = _UNIT_DESC_RE.search(content)
        matched.append(
            {
                "id": _slugify(unit_path.stem),
                "unit": uname,
                "scope": "user",
                "kind": "timer" if uname.endswith(".timer") else "service",
                "description": desc_match.group(1).strip() if desc_match else "",
            }
        )
    return matched


def get_ignored_discover_ids() -> list[str]:
    cfg = load_config()
    raw = cfg.get("apps", {}).get("ignored_discover", [])
    return sorted({str(x).strip().lower() for x in raw if str(x).strip()})


def set_discover_ignored(app_id: str, ignored: bool = True, dry_run: bool = False) -> dict[str, Any]:
    norm = str(app_id).strip().lower()
    if not norm:
        raise ValueError("app_id 不能为空")
    cfg = load_config()
    current = {str(x).strip().lower() for x in cfg.get("apps", {}).get("ignored_discover", []) if str(x).strip()}
    if ignored:
        current.add(norm)
    else:
        current.discard(norm)
    cfg.setdefault("apps", {})["ignored_discover"] = sorted(current)
    saved = save_config(cfg, reason="update-ignored-discover", dry_run=dry_run)
    return {"ok": True, "id": norm, "ignored": ignored, "ignored_discover": sorted(current), **saved}


def discover_unmanaged_apps(
    home_dir: Path | None = None,
    opt_dir: Path | None = None,
    share_dir: Path | None = None,
    bin_dir: Path | None = None,
    user_unit_dir: Path | None = None,
    include_deb: bool = True,
    include_local_tools: bool = True,
    include_ignored: bool = False,
) -> list[dict[str, Any]]:
    managed = list_apps(view="managed", include_version=False)
    managed_ids = {str(item.get("id", "")).lower() for item in managed}
    managed_dirs: set[str] = set()
    managed_cmds: set[str] = set()
    managed_pkgs: set[str] = set()
    managed_repos: set[str] = set()

    registry = _load_registry()
    for raw in registry["items"]:
        if raw.get("install_dir"):
            try:
                managed_dirs.add(str(Path(str(raw["install_dir"])).expanduser().resolve()))
            except Exception:
                managed_dirs.add(str(Path(str(raw["install_dir"])).expanduser()))
        if raw.get("launch_cmd"):
            managed_cmds.add(str(raw["launch_cmd"]).strip())
        vcmd = str(raw.get("version_cmd", ""))
        match = DPKG_PKG_RE.search(vcmd)
        if match:
            managed_pkgs.add(match.group(1).lower())
        for rkey in ("github_repo", "gitea_repo", "radicle_repo"):
            if raw.get(rkey):
                managed_repos.add(str(raw[rkey]).strip().lower())

    effective_home = home_dir or Path.home()
    effective_share = share_dir if share_dir is not None else (effective_home / ".local" / "share")
    effective_bin = bin_dir if bin_dir is not None else (effective_home / ".local" / "bin")
    effective_unit_dir = user_unit_dir if user_unit_dir is not None else (effective_home / ".config" / "systemd" / "user")
    ignored_ids = set(get_ignored_discover_ids())
    managed_units = _load_managed_service_units()

    discovered: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_repos: set[str] = set()

    pool: list[dict[str, Any]] = []
    if include_deb:
        pool.extend(_scan_local_deb_candidates())
    if include_local_tools:
        pool.extend(_scan_fcitx5_addon_candidates(home_dir=effective_home))
        pool.extend(_scan_local_share_git_candidates(share_dir=effective_share))
        pool.extend(_scan_local_bin_candidates(bin_dir=effective_bin, home_dir=effective_home))
    pool.extend(_scan_opt_candidates(opt_dir=opt_dir))
    pool.extend(_scan_appimage_candidates(home_dir=home_dir))

    desktop_icons = _build_desktop_icon_index()
    for cand in pool:
        cid = str(cand["id"]).lower()
        if cid in managed_ids or cid in managed_pkgs or cid in seen_ids:
            continue
        is_ignored = cid in ignored_ids
        if is_ignored and not include_ignored:
            continue
        repo = str(cand.get("github_repo") or cand.get("gitea_repo") or cand.get("radicle_repo") or "").strip().lower()
        if repo and (repo in managed_repos or repo in seen_repos):
            continue
        if cand.get("install_dir") and cand["source"] != "deb":
            try:
                resolved_dir = str(Path(cand["install_dir"]).expanduser().resolve())
            except Exception:
                resolved_dir = cand["install_dir"]
            if resolved_dir in managed_dirs:
                continue
        if cand["source"] == "appimage" and cand.get("launch_cmd") in managed_cmds:
            continue
        cand["ignored"] = is_ignored
        cand["related_units"] = _discover_companion_units(
            cand, user_unit_dir=effective_unit_dir, managed_units=managed_units
        )
        cand["ready_level"] = "ready" if repo else "local"
        cand["readiness_label"] = "已识别更新源" if repo else "待补更新源"
        cand["icon"] = resolve_app_icon(cand, desktop_icons)
        seen_ids.add(cid)
        if repo:
            seen_repos.add(repo)
        discovered.append(cand)

    discovered.sort(key=lambda x: (0 if x["ready_level"] == "ready" else 1, x["group"], x["name"].lower()))
    return discovered


def list_fwupd_updates() -> list[dict[str, Any]]:
    if not shutil.which("fwupdmgr"):
        return []
    try:
        proc = subprocess.run(
            ["fwupdmgr", "get-updates", "--json", "--no-authenticate"],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    raw_out = (proc.stdout or "").strip()
    if not raw_out:
        return []
    try:
        payload = json.loads(raw_out)
    except json.JSONDecodeError:
        return []
    devices = payload.get("Devices") if isinstance(payload, dict) else None
    if not isinstance(devices, list):
        return []
    updates: list[dict[str, Any]] = []
    for dev in devices:
        if not isinstance(dev, dict):
            continue
        releases = dev.get("Releases")
        if not isinstance(releases, list) or not releases:
            continue
        rel = releases[0] if isinstance(releases[0], dict) else {}
        device_id = str(dev.get("DeviceId") or "").strip()
        name = str(dev.get("Name") or device_id or "未知固件设备").strip()
        current_version = str(dev.get("Version") or "").strip()
        latest_version = str(rel.get("Version") or "").strip()
        summary = str(rel.get("Summary") or dev.get("Summary") or "").strip()
        vendor = str(dev.get("Vendor") or "").strip()
        flags = dev.get("Flags") if isinstance(dev.get("Flags"), list) else []
        icons = dev.get("Icons") if isinstance(dev.get("Icons"), list) else []
        icon = str(icons[0]).strip() if icons and str(icons[0]).strip() else "application-x-firmware"
        updates.append(
            {
                "device_id": device_id,
                "name": name,
                "current_version": current_version,
                "latest_version": latest_version,
                "summary": summary,
                "vendor": vendor,
                "needs_reboot": "needs-reboot" in flags,
                "icon": icon,
            }
        )
    return updates


def check_updates(
    source: str = "all",
    refresh_apt: bool = False,
    privilege_mode: str = "cli",
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "apt_upgradable": [],
        "snap_updates": [],
        "flatpak_updates": [],
        "fwupd_updates": [],
        "managed_updates": [],
        "managed_manual": [],
        "apt_refreshed": False,
        "apt_refresh_error": None,
    }

    if source in ("all", "apt"):
        if refresh_apt:
            try:
                proc = run_privileged(["apt-get", "update"], mode=privilege_mode, timeout=60.0)
                if proc.returncode == 0:
                    report["apt_refreshed"] = True
                else:
                    report["apt_refresh_error"] = (
                        proc.stderr.strip() or proc.stdout.strip() or f"apt-get update exited {proc.returncode}"
                    )
            except Exception as exc:
                report["apt_refresh_error"] = str(exc)
        report["apt_upgradable"] = list_apt_upgradable()

    if source in ("all", "snap") and shutil.which("snap"):
        proc = subprocess.run(["snap", "refresh", "--list"], capture_output=True, text=True, timeout=6.0, check=False)
        for line in proc.stdout.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2:
                report["snap_updates"].append({"name": parts[0], "latest_version": parts[1]})

    if source in ("all", "flatpak") and shutil.which("flatpak"):
        proc = subprocess.run(
            ["flatpak", "remote-ls", "--updates", "--columns=application,version"],
            capture_output=True,
            text=True,
            timeout=6.0,
            check=False,
        )
        for line in proc.stdout.splitlines():
            parts = line.split("\t")
            if parts and parts[0].strip():
                report["flatpak_updates"].append(
                    {"name": parts[0].strip(), "latest_version": parts[1].strip() if len(parts) > 1 else ""}
                )

    if source in ("all", "fwupd"):
        report["fwupd_updates"] = list_fwupd_updates()

    if source in ("all", "managed"):
        managed_items = list_apps(view="managed", include_version=True)
        remote_items: list[dict[str, Any]] = []
        for item in managed_items:
            if item.get("github_repo") or item.get("gitea_repo") or item.get("radicle_repo"):
                remote_items.append(item)
            elif item.get("update_note"):
                report["managed_manual"].append(
                    {
                        "id": item["id"],
                        "name": item["name"],
                        "current_version": item.get("version") or "未知",
                        "update_note": item["update_note"],
                    }
                )

        def _check_one(item: dict[str, Any]) -> dict[str, Any]:
            github_repo = item.get("github_repo", "")
            gitea_repo = item.get("gitea_repo", "")
            radicle_repo = item.get("radicle_repo", "")
            radicle_branch = _radicle_branch(item) if radicle_repo else ""
            latest_commit = ""
            cur = item.get("version", "")
            if github_repo:
                latest = _fetch_github_latest_tag(github_repo)
                cur_v = _extract_version_tuple(cur)
                lat_v = _extract_version_tuple(latest or "")
                has_update = bool(cur_v and lat_v and lat_v > cur_v)
            elif gitea_repo:
                latest = _fetch_gitea_latest_tag(gitea_repo)
                cur_v = _extract_version_tuple(cur)
                lat_v = _extract_version_tuple(latest or "")
                has_update = bool(cur_v and lat_v and lat_v > cur_v)
            elif radicle_repo:
                latest_commit = _fetch_radicle_branch_head(radicle_repo, radicle_branch) or ""
                latest = latest_commit[:8] if latest_commit else "查询失败"
                cur_commit = _extract_commit_hash(cur)
                has_update = bool(
                    latest_commit
                    and cur_commit
                    and not latest_commit.lower().startswith(cur_commit)
                )
            else:
                latest = "查询失败"
                has_update = False
            return {
                "id": item["id"],
                "name": item["name"],
                "source": item.get("source", "github"),
                "icon": item.get("icon", "application-x-executable"),
                "desktop_id": item.get("desktop_id", ""),
                "install_dir": item.get("install_dir", ""),
                "launch_cmd": item.get("launch_cmd", ""),
                "github_repo": github_repo,
                "gitea_repo": gitea_repo,
                "radicle_repo": radicle_repo,
                "radicle_branch": radicle_branch,
                "latest_commit": latest_commit,
                "current_version": cur or "未知",
                "latest_version": latest or "查询失败",
                "has_update": has_update,
                "update_cmd": item.get("update_cmd", ""),
                "update_url": item.get("update_url", ""),
                "can_auto_update": bool(item.get("can_auto_update")),
            }

        if remote_items:
            max_workers = min(4, len(remote_items))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                report["managed_updates"] = list(pool.map(_check_one, remote_items))

    report["summary"] = {
        "apt_count": len(report["apt_upgradable"]),
        "snap_count": len(report["snap_updates"]),
        "flatpak_count": len(report["flatpak_updates"]),
        "fwupd_count": len(report["fwupd_updates"]),
        "managed_updates_count": sum(1 for m in report["managed_updates"] if m.get("has_update")),
        "managed_checked_count": len(report["managed_updates"]),
        "managed_manual_count": len(report["managed_manual"]),
    }
    return report


def _emit_progress(
    cb: Callable[[dict[str, Any]], None] | None,
    stage: str,
    percent: float,
    detail: str = "",
    log_line: str | None = None,
) -> None:
    if cb is None:
        return
    event: dict[str, Any] = {
        "stage": stage,
        "percent": float(percent),
        "detail": detail,
    }
    if log_line is not None:
        event["log_line"] = log_line
    cb(event)


def _run_streaming(
    cmd: Sequence[str],
    timeout: float,
    on_line: Callable[[str], None] | None = None,
) -> tuple[int, str]:
    deadline = time.monotonic() + timeout
    lines: list[str] = []
    proc = subprocess.Popen(
        list(cmd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.rstrip("\n")
            lines.append(line)
            if on_line is not None:
                on_line(line)
            if time.monotonic() > deadline:
                proc.kill()
                raise TimeoutError(f"Command timed out after {timeout:.0f}s")
        remaining = max(0.5, deadline - time.monotonic())
        returncode = proc.wait(timeout=remaining)
    except Exception:
        if proc.poll() is None:
            proc.kill()
        raise
    joined = "\n".join(lines)
    return returncode, joined[-4000:]


def _apt_progress_updater(
    cb: Callable[[dict[str, Any]], None] | None,
    base_pct: float = 12.0,
    max_pct: float = 96.0,
) -> Callable[[str], None]:
    state = {"pct": base_pct, "stage": "准备更新"}

    def _on_line(line: str) -> None:
        clean = line.strip()
        if not clean:
            return
        low = clean.lower()
        pct = state["pct"]
        stage = state["stage"]
        if any(tok in low for tok in ("hit:", "命中", "get:", "获取:")):
            stage = "下载索引 / 更新包"
            pct = min(max(pct + 2.0, base_pct), max_pct * 0.57)
        elif any(tok in low for tok in ("unpacking ", "正在解包")):
            stage = "解包安装中"
            pct = min(max(pct + 2.5, max_pct * 0.58), max_pct * 0.81)
        elif any(tok in low for tok in ("setting up ", "正在设置")):
            stage = "配置软件中"
            pct = min(max(pct + 2.5, max_pct * 0.82), max_pct * 0.96)
        elif any(tok in low for tok in ("processing triggers", "正在处理")):
            stage = "收尾处理中"
            pct = max(pct, max_pct * 0.98)
        state["pct"] = pct
        state["stage"] = stage
        _emit_progress(cb, stage, pct, clean[:80], log_line=clean)

    return _on_line


def run_update(
    target: str,
    privilege_mode: str = "cli",
    dry_run: bool = False,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    if target == "apt":
        cmd = [
            "/bin/sh",
            "-c",
            "DEBIAN_FRONTEND=noninteractive apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade --with-new-pkgs -y",
        ]
        if dry_run:
            return {"ok": True, "dry_run": True, "target": "apt", "command": cmd}
        _emit_progress(progress_cb, "准备授权升级", 5, "等待管理员授权...")
        elevated = build_privileged_command(cmd, mode=privilege_mode)
        rc, output = _run_streaming(elevated, timeout=300.0, on_line=_apt_progress_updater(progress_cb))
        if rc != 0:
            raise RuntimeError(output or f"apt upgrade failed ({rc})")
        _emit_progress(progress_cb, "更新完成", 100, "APT 升级已完成")
        return {"ok": True, "dry_run": False, "target": "apt", "output": output}

    if target == "snap":
        cmd = ["snap", "refresh"]
        if dry_run:
            return {"ok": True, "dry_run": True, "target": "snap", "command": cmd}
        _emit_progress(progress_cb, "执行更新", -1, "正在刷新 Snap 应用（等待授权）...")
        elevated = build_privileged_command(cmd, mode=privilege_mode)
        rc, output = _run_streaming(
            elevated,
            timeout=180.0,
            on_line=lambda line: _emit_progress(progress_cb, "刷新 Snap", -1, line.strip()[:80], log_line=line.rstrip()),
        )
        if rc != 0:
            raise RuntimeError(output or f"snap refresh failed ({rc})")
        _emit_progress(progress_cb, "更新完成", 100, "Snap 更新完成")
        return {"ok": True, "dry_run": False, "target": "snap", "output": output}

    if target == "flatpak":
        cmd = ["flatpak", "update", "-y"]
        if dry_run:
            return {"ok": True, "dry_run": True, "target": "flatpak", "command": cmd}
        _emit_progress(progress_cb, "执行更新", -1, "正在更新 Flatpak 应用...")
        rc, output = _run_streaming(
            cmd,
            timeout=180.0,
            on_line=lambda line: _emit_progress(progress_cb, "更新 Flatpak", -1, line.strip()[:80], log_line=line.rstrip()),
        )
        if rc != 0:
            raise RuntimeError(output or f"flatpak update failed ({rc})")
        _emit_progress(progress_cb, "更新完成", 100, "Flatpak 更新完成")
        return {"ok": True, "dry_run": False, "target": "flatpak", "output": output}

    if target == "fwupd" or target.startswith("fwupd:"):
        device_id = target[6:].strip() if target.startswith("fwupd:") else ""
        if target.startswith("fwupd:") and not FWUPD_ID_RE.fullmatch(device_id):
            raise ValueError(f"Invalid fwupd device ID: {device_id}")
        cmd = ["fwupdmgr", "update", "-y", "--no-reboot-check"]
        if device_id:
            cmd.append(device_id)
        if dry_run:
            return {"ok": True, "dry_run": True, "target": target, "command": cmd}
        if not shutil.which("fwupdmgr"):
            raise RuntimeError("未检测到 fwupdmgr，无法执行固件更新")
        _emit_progress(progress_cb, "准备固件更新", -1, "正在等待管理员授权并更新固件...")
        elevated = build_privileged_command(cmd, mode=privilege_mode)
        rc, output = _run_streaming(
            elevated,
            timeout=300.0,
            on_line=lambda line: _emit_progress(progress_cb, "更新固件", -1, line.strip()[:80], log_line=line.rstrip()),
        )
        if rc not in (0, 2):
            raise RuntimeError(output or f"fwupdmgr update failed ({rc})")
        _emit_progress(progress_cb, "更新完成", 100, "固件更新完成（部分固件需重启生效）")
        return {"ok": True, "dry_run": False, "target": target, "output": output}

    if target.startswith("apt:"):
        pkg = target[4:].strip()
        if not APT_PKG_RE.fullmatch(pkg):
            raise ValueError(f"Invalid APT package name: {pkg}")
        cmd = ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "--only-upgrade", pkg]
        if dry_run:
            return {"ok": True, "dry_run": True, "target": target, "command": cmd}
        _emit_progress(progress_cb, "准备授权升级", 5, f"等待管理员授权升级 {pkg}...")
        elevated = build_privileged_command(cmd, mode=privilege_mode)
        rc, output = _run_streaming(elevated, timeout=300.0, on_line=_apt_progress_updater(progress_cb))
        if rc != 0:
            raise RuntimeError(output or f"apt upgrade {pkg} failed ({rc})")
        _emit_progress(progress_cb, "更新完成", 100, f"{pkg} 升级已完成")
        return {"ok": True, "dry_run": False, "target": target, "output": output}

    # Managed app custom update_cmd or GitHub .deb installer
    for item in list_apps(view="managed", include_version=False):
        if item["id"] == target:
            update_cmd = item.get("update_cmd", "")
            if update_cmd:
                is_priv = bool(item.get("update_privileged", False))
                exec_cmd: list[str] = ["/bin/sh", "-c", update_cmd]
                if is_priv:
                    exec_cmd = build_privileged_command(exec_cmd, mode=privilege_mode)
                if dry_run:
                    return {
                        "ok": True,
                        "dry_run": True,
                        "target": target,
                        "command": exec_cmd,
                        "privileged": is_priv,
                    }
                _emit_progress(
                    progress_cb,
                    "执行更新",
                    -1,
                    f"正在更新 {target}（{'等待管理员授权' if is_priv else '运行内置更新'}）...",
                )
                rc, output = _run_streaming(
                    exec_cmd,
                    timeout=_update_timeout(item),
                    on_line=lambda line: _emit_progress(
                        progress_cb, "执行更新", -1, line.strip()[:80], log_line=line.rstrip()
                    ),
                )
                if rc != 0:
                    raise RuntimeError(output or f"update_cmd exited {rc}")
                _emit_progress(progress_cb, "更新完成", 100, f"{target} 更新完成")
                return {"ok": True, "dry_run": False, "target": target, "output": output}

            repo = item.get("github_repo", "") or item.get("gitea_repo", "") or item.get("radicle_repo", "")
            if item.get("source") == "deb" and _valid_github_repo(repo):
                _emit_progress(progress_cb, "查询最新版本", 5, f"正在从 {repo} 获取发布信息...")
                release = _fetch_github_latest_release(repo)
                asset = pick_amd64_deb_asset((release or {}).get("assets") or [])
                if not asset:
                    raise RuntimeError(
                        f"未在 {repo} 最新发布中找到适配 amd64 的 .deb 安装包，请点击「官方 Release」手动下载"
                    )
                if dry_run:
                    return {
                        "ok": True,
                        "dry_run": True,
                        "target": target,
                        "method": "github-deb",
                        "asset": asset,
                    }
                safe_name = Path(asset["name"]).name
                if not safe_name.lower().endswith(".deb"):
                    safe_name = f"{target}.deb"
                with tempfile.TemporaryDirectory(prefix="linux-mgr-deb-") as tmp_dir:
                    deb_path = Path(tmp_dir) / safe_name
                    req = urllib.request.Request(asset["url"], headers={"User-Agent": "linux-manager/0.1"})
                    _emit_progress(progress_cb, "下载安装包", 10, f"开始下载 {safe_name}...", log_line=f"正在下载 {safe_name}")
                    start_t = time.monotonic()
                    last_emit = 0.0
                    downloaded = 0
                    with urllib.request.urlopen(req, timeout=120.0) as resp:
                        cl = resp.headers.get("Content-Length")
                        total = int(cl) if (cl and cl.isdigit()) else int(asset.get("size") or 0)
                        with deb_path.open("wb") as fh:
                            while True:
                                chunk = resp.read(65536)
                                if not chunk:
                                    break
                                fh.write(chunk)
                                downloaded += len(chunk)
                                now = time.monotonic()
                                if now - last_emit >= 0.15:
                                    elapsed = max(0.05, now - start_t)
                                    speed_mb = (downloaded / (1024 * 1024)) / elapsed
                                    dl_mb = downloaded / (1024 * 1024)
                                    if total > 0:
                                        ratio = min(1.0, downloaded / total)
                                        total_mb = total / (1024 * 1024)
                                        pct = 10.0 + 65.0 * ratio
                                        _emit_progress(
                                            progress_cb,
                                            "下载安装包",
                                            pct,
                                            f"{dl_mb:.1f} / {total_mb:.1f} MiB · {speed_mb:.1f} MB/s",
                                        )
                                    else:
                                        _emit_progress(
                                            progress_cb,
                                            "下载安装包",
                                            -1,
                                            f"已下载 {dl_mb:.1f} MiB · {speed_mb:.1f} MB/s",
                                        )
                                    last_emit = now
                    if not deb_path.exists() or deb_path.stat().st_size == 0:
                        raise RuntimeError(f"下载 {safe_name} 失败（文件为空）")
                    dl_mb = downloaded / (1024 * 1024)
                    _emit_progress(
                        progress_cb,
                        "安装更新包",
                        78,
                        f"正在安装 {safe_name}（等待授权）...",
                        log_line=f"下载完成 ({dl_mb:.1f} MiB)，正在安装 {safe_name}...",
                    )
                    install_cmd = build_privileged_command(
                        ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", str(deb_path)],
                        mode=privilege_mode,
                    )
                    rc, output = _run_streaming(
                        install_cmd,
                        timeout=300.0,
                        on_line=_apt_progress_updater(progress_cb, base_pct=80.0, max_pct=96.0),
                    )
                    if rc != 0:
                        raise RuntimeError(output or f"apt-get install {safe_name} failed ({rc})")
                    _emit_progress(progress_cb, "更新完成", 100, f"已安装 {safe_name}")
                    return {
                        "ok": True,
                        "dry_run": False,
                        "target": target,
                        "method": "github-deb",
                        "asset": safe_name,
                        "output": output,
                    }

            raise RuntimeError(
                f"应用 '{target}' 未配置自动更新命令（可前往 {repo or item.get('update_url') or item.get('install_dir')} 手动更新）"
            )

    raise KeyError(f"Unknown update target: {target}")


def register_app(
    app_id: str,
    name: str,
    source: str = "opt",
    group: str = "其他",
    install_dir: str = "",
    launch_cmd: str = "",
    desktop_id: str = "",
    version_cmd: str = "",
    github_repo: str = "",
    gitea_repo: str = "",
    radicle_repo: str = "",
    radicle_branch: str = "",
    update_cmd: str = "",
    update_timeout_sec: int = 0,
    update_note: str = "",
    description: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    registry = _load_registry()
    items: list[dict[str, Any]] = registry["items"]
    entry: dict[str, Any] = {
        "id": app_id,
        "name": name,
        "group": group or "其他",
        "source": source,
        "description": description,
    }
    if install_dir:
        entry["install_dir"] = str(Path(install_dir).expanduser())
    if launch_cmd:
        entry["launch_cmd"] = launch_cmd
    if desktop_id:
        entry["desktop_id"] = desktop_id
    if version_cmd:
        entry["version_cmd"] = version_cmd
    if github_repo:
        entry["github_repo"] = github_repo
    if gitea_repo:
        entry["gitea_repo"] = gitea_repo
    if radicle_repo:
        entry["radicle_repo"] = radicle_repo
    if radicle_branch:
        entry["radicle_branch"] = radicle_branch
    if update_cmd:
        entry["update_cmd"] = update_cmd
    if update_timeout_sec and int(update_timeout_sec) > 0:
        entry["update_timeout_sec"] = int(update_timeout_sec)
    if update_note:
        entry["update_note"] = update_note

    updated = False
    for idx, existing in enumerate(items):
        if existing.get("id") == app_id:
            items[idx] = entry
            updated = True
            break
    if not updated:
        items.append(entry)

    save_info = _save_registry(registry, reason=f"apps-register-{app_id}", dry_run=dry_run)
    return {"action": "updated" if updated else "added", "item": entry, **save_info}


def remove_app(app_id: str, dry_run: bool = False) -> dict[str, Any]:
    registry = _load_registry()
    before = len(registry["items"])
    registry["items"] = [item for item in registry["items"] if item.get("id") != app_id]
    if len(registry["items"]) == before:
        raise KeyError(f"Managed app not found: {app_id}")
    save_info = _save_registry(registry, reason=f"apps-remove-{app_id}", dry_run=dry_run)
    return {"action": "removed", "id": app_id, **save_info}
