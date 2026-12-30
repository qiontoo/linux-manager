from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from linux_mgr.core.privilege import run_privileged

VALID_CLEANUP_TARGETS = frozenset({"apt_cache", "journal_logs", "thumbnails", "trash"})


def _dir_size_bytes(path: Path, glob_pattern: str | None = None) -> int:
    if not path.exists():
        return 0
    total = 0
    try:
        iterator = path.glob(glob_pattern) if glob_pattern else path.rglob("*")
        for entry in iterator:
            try:
                if entry.is_file() and not entry.is_symlink():
                    total += entry.stat().st_size
            except OSError:
                continue
    except OSError:
        return total
    return total


def _clear_dir_contents(path: Path) -> int:
    if not path.exists():
        return 0
    freed = 0
    for child in list(path.iterdir()):
        try:
            if child.is_symlink() or child.is_file():
                freed += child.stat().st_size if not child.is_symlink() else 0
                child.unlink(missing_ok=True)
            elif child.is_dir():
                freed += _dir_size_bytes(child)
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            continue
    return freed


def _top_home_dirs(home: Path, limit: int = 5) -> list[dict[str, Any]]:
    if not home.exists():
        return []
    try:
        proc = subprocess.run(
            ["du", "-s", "-B1", "--max-depth=1", str(home)],
            capture_output=True,
            text=True,
            timeout=4.0,
            check=False,
        )
    except Exception:
        return []
    if not proc.stdout:
        return []

    rows: list[dict[str, Any]] = []
    home_str = str(home.resolve())
    for line in proc.stdout.splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        try:
            size_b = int(parts[0].strip())
        except ValueError:
            continue
        path_str = parts[1].strip()
        try:
            if str(Path(path_str).resolve()) == home_str:
                continue
        except OSError:
            continue
        name = Path(path_str).name or path_str
        rows.append(
            {
                "name": name,
                "path": path_str,
                "size_mb": round(size_b / (1024 * 1024), 1),
                "size_gb": round(size_b / (1024**3), 2),
            }
        )
    rows.sort(key=lambda r: r["size_mb"], reverse=True)
    return rows[:limit]


def scan_cleanup_targets(home_dir: Path | None = None) -> dict[str, Any]:
    home = home_dir or Path.home()
    apt_bytes = _dir_size_bytes(Path("/var/cache/apt/archives"), "*.deb")
    journal_bytes = _dir_size_bytes(Path("/var/log/journal"))
    thumb_bytes = _dir_size_bytes(home / ".cache" / "thumbnails")
    trash_bytes = _dir_size_bytes(home / ".local" / "share" / "Trash" / "files")

    mb = 1024 * 1024
    items = [
        {
            "id": "apt_cache",
            "label": "APT 安装包缓存",
            "description": "/var/cache/apt/archives/*.deb（清理后可重新下载）",
            "size_mb": round(apt_bytes / mb, 1),
            "privileged": True,
        },
        {
            "id": "journal_logs",
            "label": "系统旧日志 (7 天前)",
            "description": "保留最近 7 天 journalctl 日志",
            "size_mb": round(journal_bytes / mb, 1),
            "privileged": True,
        },
        {
            "id": "thumbnails",
            "label": "缩略图缓存",
            "description": "~/.cache/thumbnails（浏览图片时会自动重建）",
            "size_mb": round(thumb_bytes / mb, 1),
            "privileged": False,
        },
        {
            "id": "trash",
            "label": "回收站",
            "description": "~/.local/share/Trash/files（彻底清空）",
            "size_mb": round(trash_bytes / mb, 1),
            "privileged": False,
        },
    ]
    total_mb = round(sum(i["size_mb"] for i in items), 1)
    return {
        "items": items,
        "total_mb": total_mb,
        "top_home_dirs": _top_home_dirs(home, limit=5),
    }


def run_cleanup(
    targets: list[str],
    privilege_mode: str = "gui",
    dry_run: bool = False,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    chosen = [t for t in targets if t in VALID_CLEANUP_TARGETS]
    invalid = [t for t in targets if t not in VALID_CLEANUP_TARGETS]
    if invalid:
        raise ValueError(f"Unsupported cleanup target(s): {', '.join(invalid)}")
    if not chosen:
        raise ValueError("请至少选择一项要清理的内容")
    if dry_run:
        return {"ok": True, "dry_run": True, "targets": chosen}

    home = home_dir or Path.home()
    freed_bytes = 0
    cleaned: list[str] = []
    errors: list[str] = []

    if "thumbnails" in chosen:
        freed_bytes += _clear_dir_contents(home / ".cache" / "thumbnails")
        cleaned.append("thumbnails")

    if "trash" in chosen:
        freed_bytes += _clear_dir_contents(home / ".local" / "share" / "Trash" / "files")
        _clear_dir_contents(home / ".local" / "share" / "Trash" / "info")
        cleaned.append("trash")

    priv_cmds: list[str] = []
    priv_ids: list[str] = []
    priv_est = 0
    if "apt_cache" in chosen:
        priv_est += _dir_size_bytes(Path("/var/cache/apt/archives"), "*.deb")
        priv_cmds.append("apt-get clean")
        priv_ids.append("apt_cache")
    if "journal_logs" in chosen:
        priv_est += _dir_size_bytes(Path("/var/log/journal"))
        priv_cmds.append("journalctl --vacuum-time=7d")
        priv_ids.append("journal_logs")

    if priv_cmds:
        proc = run_privileged(["/bin/sh", "-c", " && ".join(priv_cmds)], mode=privilege_mode, timeout=60.0)
        if proc.returncode == 0:
            cleaned.extend(priv_ids)
            if "apt_cache" in priv_ids:
                after_apt = _dir_size_bytes(Path("/var/cache/apt/archives"), "*.deb")
                freed_bytes += max(0, priv_est - after_apt) if priv_ids == ["apt_cache"] else priv_est
            else:
                after_j = _dir_size_bytes(Path("/var/log/journal"))
                freed_bytes += max(0, priv_est - after_j)
        else:
            errors.append(proc.stderr.strip() or proc.stdout.strip() or f"privileged cleanup failed ({proc.returncode})")

    if errors and not cleaned:
        raise RuntimeError("; ".join(errors))

    return {
        "ok": True,
        "dry_run": False,
        "cleaned": cleaned,
        "errors": errors,
        "freed_mb": round(freed_bytes / (1024 * 1024), 1),
    }
