from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import configparser
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from linux_mgr.core.backup import create_backup
from linux_mgr.core.config import ensure_initialized, load_config
from linux_mgr.core.paths import config_root, registry_file
from linux_mgr.core.privilege import run_privileged
from linux_mgr.core.toml_io import dump_toml, load_toml

FIELD_CODE_RE = re.compile(r"%[fFuUdDnNickvm]")
VERSION_NUM_RE = re.compile(r"\d+(?:\.\d+)+")
GITHUB_REPO_RE = re.compile(r"[A-Za-z0-9](?:-?[A-Za-z0-9])*/[A-Za-z0-9._-]{1,100}")
DPKG_PKG_RE = re.compile(r"dpkg-query\s+.*?\s([a-z0-9][a-z0-9+.-]+)\s*(?:2>|;|\||$)")
_ETAG_LOCK = threading.Lock()
_ETAG_CACHE_PATH = Path.home() / ".cache" / "linux-manager" / "github_etags.json"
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
    items: list[dict[str, Any]] = []
    opt_dir = Path.home() / ".local" / "opt"
    if opt_dir.exists():
        for child in sorted(opt_dir.iterdir()):
            if child.name.startswith("."):
                continue
            items.append(
                {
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
            )

    bin_dir = Path.home() / ".local" / "bin"
    if bin_dir.exists():
        for child in sorted(bin_dir.iterdir()):
            if child.name.startswith(".") or child.name.endswith(".bak-20261228"):
                continue
            target = str(child.resolve()) if child.is_symlink() else str(child)
            items.append(
                {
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
            )
    return items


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
                "install_dir": "/usr/bin",
                "launch_cmd": "",
                "description": f"{old_ver} -> {new_ver}" if old_ver else new_ver,
                "version": old_ver,
                "latest_version": new_ver,
                "has_update": True,
                "exists": True,
            }
        )
    return items


def list_snap_apps() -> list[dict[str, Any]]:
    if not shutil.which("snap"):
        return []
    proc = subprocess.run(["snap", "list"], capture_output=True, text=True, timeout=4.0, check=False)
    items: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2:
            continue
        name, ver = parts[0], parts[1]
        items.append(
            {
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
        )
    return items


def list_flatpak_apps() -> list[dict[str, Any]]:
    if not shutil.which("flatpak"):
        return []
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
        items.append(
            {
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
        )
    return items


def list_apps(view: str = "managed", group: str | None = None, include_version: bool = True) -> list[dict[str, Any]]:
    if view == "managed":
        registry = _load_registry()
        results: list[dict[str, Any]] = []
        for raw in registry["items"]:
            grp = str(raw.get("group", "其他"))
            if group and grp != group:
                continue
            install_dir = str(Path(str(raw.get("install_dir", ""))).expanduser()) if raw.get("install_dir") else ""
            launch_cmd = str(raw.get("launch_cmd", ""))
            version = _run_short_cmd(raw.get("version_cmd")) if include_version else ""
            exists = Path(install_dir).exists() if install_dir else True
            results.append(
                {
                    "id": str(raw["id"]),
                    "name": str(raw.get("name", raw["id"])),
                    "group": grp,
                    "source": str(raw.get("source", "opt")),
                    "install_dir": install_dir,
                    "launch_cmd": launch_cmd,
                    "desktop_id": str(raw.get("desktop_id", "")),
                    "github_repo": str(raw.get("github_repo", "")),
                    "update_cmd": str(raw.get("update_cmd", "")),
                    "update_note": str(raw.get("update_note", "")),
                    "description": str(raw.get("description", "")),
                    "version": version,
                    "exists": exists,
                }
            )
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

    subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True, "dry_run": False, "target": target, "command": cmd}


def _valid_github_repo(repo: str) -> bool:
    if not isinstance(repo, str) or not GITHUB_REPO_RE.fullmatch(repo):
        return False
    owner, name = repo.split("/")
    return len(owner) <= 39 and name not in {".", ".."} and not name.lower().endswith(".git")


def release_url(target: str) -> str:
    for item in _load_registry()["items"]:
        if item.get("id") == target:
            repo = item.get("github_repo", "")
            if not _valid_github_repo(repo):
                raise ValueError(f"Invalid or missing github_repo for '{target}': expected owner/repo")
            return f"https://github.com/{repo}/releases/latest"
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


def _fetch_github_latest_tag(repo: str, timeout: float = 12.0) -> str | None:
    if not _valid_github_repo(repo):
        return None
    url = f"https://api.github.com/repos/{repo}/releases/latest"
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

    cached_tag: str | None = None
    with _ETAG_LOCK:
        cache = _load_etag_cache()
        entry = cache.get(repo)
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
                    latest_cache[repo] = {"etag": etag, "tag": tag}
                    _save_etag_cache(latest_cache)
            return tag
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and cached_tag:
            return cached_tag
        return cached_tag
    except Exception:
        return cached_tag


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
                "github_repo": "",
                "update_cmd": "",
                "update_note": "待配置更新源（可补充 github_repo 或内置更新说明）",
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
        slug = re.sub(r"[^a-z0-9._-]+", "-", child.name.lower()).strip("-") or child.name.lower()
        candidates.append(
            {
                "id": slug,
                "name": child.name,
                "group": "本地安装 (opt)",
                "source": "opt",
                "install_dir": str(child),
                "desktop_id": "",
                "launch_cmd": "",
                "version": "",
                "version_cmd": "",
                "github_repo": "",
                "update_cmd": "",
                "update_note": "手动目录（可补充启动命令与更新源）",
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
            slug = re.sub(r"[^a-z0-9._-]+", "-", stem.lower()).strip("-") or stem.lower()
            candidates.append(
                {
                    "id": slug,
                    "name": stem,
                    "group": "AppImage 应用",
                    "source": "appimage",
                    "install_dir": str(current),
                    "desktop_id": "",
                    "launch_cmd": str(fpath),
                    "version": "",
                    "version_cmd": "",
                    "github_repo": "",
                    "update_cmd": "",
                    "update_note": "AppImage 便携包（可补充 github_repo）",
                    "description": f"AppImage 应用 ({fpath})",
                }
            )
    return candidates


def discover_unmanaged_apps(
    home_dir: Path | None = None,
    opt_dir: Path | None = None,
    include_deb: bool = True,
) -> list[dict[str, Any]]:
    managed = list_apps(view="managed", include_version=False)
    managed_ids = {str(item.get("id", "")).lower() for item in managed}
    managed_dirs: set[str] = set()
    managed_cmds: set[str] = set()
    managed_pkgs: set[str] = set()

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

    discovered: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    pool: list[dict[str, Any]] = []
    if include_deb:
        pool.extend(_scan_local_deb_candidates())
    pool.extend(_scan_opt_candidates(opt_dir=opt_dir))
    pool.extend(_scan_appimage_candidates(home_dir=home_dir))

    for cand in pool:
        cid = str(cand["id"]).lower()
        if cid in managed_ids or cid in managed_pkgs or cid in seen_ids:
            continue
        if cand["source"] == "opt" and cand.get("install_dir"):
            try:
                resolved_dir = str(Path(cand["install_dir"]).expanduser().resolve())
            except Exception:
                resolved_dir = cand["install_dir"]
            if resolved_dir in managed_dirs:
                continue
        if cand["source"] == "appimage" and cand.get("launch_cmd") in managed_cmds:
            continue
        seen_ids.add(cid)
        discovered.append(cand)

    discovered.sort(key=lambda x: (x["group"], x["name"].lower()))
    return discovered


def check_updates(
    source: str = "all",
    refresh_apt: bool = False,
    privilege_mode: str = "cli",
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "apt_upgradable": [],
        "snap_updates": [],
        "flatpak_updates": [],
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

    if source in ("all", "managed"):
        managed_items = list_apps(view="managed", include_version=True)
        github_items: list[dict[str, Any]] = []
        for item in managed_items:
            repo = item.get("github_repo", "")
            if repo:
                github_items.append(item)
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
            repo = item["github_repo"]
            latest = _fetch_github_latest_tag(repo)
            cur = item.get("version", "")
            cur_v = _extract_version_tuple(cur)
            lat_v = _extract_version_tuple(latest or "")
            has_update = bool(cur_v and lat_v and lat_v > cur_v)
            return {
                "id": item["id"],
                "name": item["name"],
                "github_repo": repo,
                "current_version": cur or "未知",
                "latest_version": latest or "查询失败",
                "has_update": has_update,
                "update_cmd": item.get("update_cmd", ""),
            }

        if github_items:
            max_workers = min(4, len(github_items))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                report["managed_updates"] = list(pool.map(_check_one, github_items))

    report["summary"] = {
        "apt_count": len(report["apt_upgradable"]),
        "snap_count": len(report["snap_updates"]),
        "flatpak_count": len(report["flatpak_updates"]),
        "managed_updates_count": sum(1 for m in report["managed_updates"] if m.get("has_update")),
        "managed_checked_count": len(report["managed_updates"]),
        "managed_manual_count": len(report["managed_manual"]),
    }
    return report


def run_update(target: str, privilege_mode: str = "cli", dry_run: bool = False) -> dict[str, Any]:
    if target == "apt":
        cmd = ["/bin/sh", "-c", "apt-get update && apt-get upgrade -y"]
        if dry_run:
            return {"ok": True, "dry_run": True, "target": "apt", "command": cmd}
        proc = run_privileged(cmd, mode=privilege_mode, timeout=180.0)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"apt upgrade failed ({proc.returncode})")
        return {"ok": True, "dry_run": False, "target": "apt", "output": proc.stdout[-4000:]}

    if target == "snap":
        cmd = ["snap", "refresh"]
        if dry_run:
            return {"ok": True, "dry_run": True, "target": "snap", "command": cmd}
        proc = run_privileged(cmd, mode=privilege_mode, timeout=180.0)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"snap refresh failed ({proc.returncode})")
        return {"ok": True, "dry_run": False, "target": "snap", "output": proc.stdout[-4000:]}

    if target == "flatpak":
        cmd = ["flatpak", "update", "-y"]
        if dry_run:
            return {"ok": True, "dry_run": True, "target": "flatpak", "command": cmd}
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180.0, check=False)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"flatpak update failed ({proc.returncode})")
        return {"ok": True, "dry_run": False, "target": "flatpak", "output": proc.stdout[-4000:]}

    # Managed app custom update_cmd
    for item in list_apps(view="managed", include_version=False):
        if item["id"] == target:
            update_cmd = item.get("update_cmd", "")
            if not update_cmd:
                raise RuntimeError(f"应用 '{target}' 未配置自动更新命令（可前往 {item.get('github_repo') or item.get('install_dir')} 手动更新）")
            if dry_run:
                return {"ok": True, "dry_run": True, "target": target, "command": update_cmd}
            proc = subprocess.run(["/bin/sh", "-c", update_cmd], capture_output=True, text=True, timeout=120.0, check=False)
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"update_cmd exited {proc.returncode}")
            return {"ok": True, "dry_run": False, "target": target, "output": proc.stdout[-4000:]}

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
    update_cmd: str = "",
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
    if update_cmd:
        entry["update_cmd"] = update_cmd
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
