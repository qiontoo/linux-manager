"""Group ps samples by executable, then resolve local desktop names and icons."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

_GENERIC = set("""ash awk bash bun bwrap c++ cargo cat cc clang clang++ cmake csh dash dbus-run-session
    deno dotnet electron env find fish flatpak-spawn g++ gawk gcc go grep head java javaw ksh ld lua
    luajit make mawk ninja node nodejs perl php pkexec powershell pwsh rg rsync ruby rustc scp sed sftp
    sh sleep ssh su sudo systemd-run tail tcsh tee wine wine-preloader wine64 wine64-preloader wineserver
    xargs zsh""".split())


def is_generic_runtime(name: str) -> bool:
    name = name.casefold()
    return name in _GENERIC or bool(re.fullmatch(
        r"(?:python|pypy|perl|ruby|php|lua|node|nodejs)[0-9.]*|qemu-.*", name))


@dataclass(frozen=True)
class ProcessSample:
    pid: int
    ppid: int
    cpu_percent: float
    mem_percent: float
    rss_kb: int
    comm: str


@dataclass(frozen=True)
class App:
    name: str
    icon: str
    hidden: bool


def parse_ps_output(raw_output: str) -> list[ProcessSample]:
    samples = []
    for line in raw_output.splitlines():
        try:
            pid, ppid, cpu, mem, rss, name = line.strip().split(None, 5)
            samples.append(ProcessSample(int(pid), int(ppid), float(cpu), float(mem), int(rss), name))
        except ValueError:
            continue
    return samples


def normalize_icon_value(raw_icon: str, pixmaps_dir: Path = Path("/usr/share/pixmaps")) -> str:
    icon = raw_icon.strip()
    if icon.startswith("file:///"):
        return icon
    if icon.startswith("/"):
        return Path(icon).as_uri() if Path(icon).is_file() else ""
    if "/" in icon or ":" in icon:
        return ""
    if icon.lower().endswith((".png", ".svg", ".xpm", ".ico", ".jpg", ".webp")):
        file = pixmaps_dir / icon
        return file.as_uri() if file.is_file() else Path(icon).stem
    return icon


def _commands(line: str) -> list[str]:
    # Only read launcher metadata, never running applications' command lines.
    try:
        args = shlex.split(line)
    except ValueError:
        return []
    if not args:
        return []
    if Path(args[0]).name == "systemd-run" and "--" in args:
        args = args[args.index("--") + 1:]
    while args and (args[0] in ("env", "dgpu", "prime-run", "gamemoderun") or "=" in args[0]):
        args.pop(0)
    if args and Path(args[0]).name == "lm-gpu":
        return args[1:3]
    if args[:2] == ["flatpak", "run"]:
        return [arg for arg in args[2:] if not arg.startswith("-")][:1]
    return args[:1]


class DesktopAppIndex:
    def __init__(self) -> None:
        self.entries: dict[str, App] = {}

    @classmethod
    def from_directories(cls, app_dirs: Sequence[Path], *, resolve_which=shutil.which,
                         pixmaps_dir: Path = Path("/usr/share/pixmaps")) -> DesktopAppIndex:
        index = cls()
        for directory in app_dirs:
            for path in sorted(directory.glob("*.desktop")):
                try:
                    raw = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                section = raw.partition("[Desktop Entry]")[2].split("\n[", 1)[0]
                data = dict(line.split("=", 1) for line in section.splitlines()
                            if "=" in line and not line.startswith("#"))
                if not data or data.get("Type", "Application") != "Application" or data.get("Hidden") == "true":
                    continue
                app = App(data.get("Name[zh_CN]") or data.get("Name") or path.stem,
                          normalize_icon_value(data.get("Icon", ""), pixmaps_dir), data.get("NoDisplay") == "true")
                keys = [path.stem, path.stem.split(".")[-1], data.get("StartupWMClass")]
                for cmd in _commands(data.get("Exec", "")):
                    if is_generic_runtime(Path(cmd).name):
                        continue
                    keys.append(Path(cmd).name)
                    resolved = cmd if cmd.startswith("/") else resolve_which(cmd)
                    if resolved:
                        keys.append(os.path.realpath(resolved))
                for key in filter(None, keys):
                    key = key if key.startswith("/") else key.casefold()
                    prev = index.entries.get(key)
                    if not prev or (not app.icon, app.hidden) < (not prev.icon, prev.hidden):
                        index.entries[key] = app
        return index

    def match(self, exe_path: str, comm: str) -> App | None:
        base = os.path.basename(exe_path)
        if is_generic_runtime(base or comm):
            return None
        matches = [self.entries[k] for k in (exe_path, base.casefold(), comm.casefold()) if k in self.entries]
        return min(matches, key=lambda a: (not a.icon, a.hidden), default=None)


@lru_cache(maxsize=1)
def _index(signature, minute):
    return DesktopAppIndex.from_directories([directory for directory, _ in signature])


def get_desktop_index(app_dirs: Sequence[Path] | None = None) -> DesktopAppIndex:
    if app_dirs is None:
        home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
        app_dirs = [base / "applications" for base in dict.fromkeys([
            home, *[Path(d) for d in dirs if d], home / "flatpak/exports/share",
            Path("/var/lib/flatpak/exports/share"), Path("/var/lib/snapd/desktop")])]
    signature = []
    for directory in app_dirs:
        try:
            signature.append((directory, directory.stat().st_mtime_ns))
        except OSError:
            pass
    return _index(tuple(signature), int(time.monotonic() // 60))


def _exe(pid: int) -> str:
    try:
        return os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return ""


def group_top_processes(samples: Sequence[ProcessSample], limit: int = 5, *,
                        exe_resolver: Callable[[int], str] = _exe,
                        desktop_index: DesktopAppIndex | None = None) -> dict[str, list[dict[str, Any]]]:
    index = desktop_index or get_desktop_index()
    groups = defaultdict(list)
    for sample in samples:
        exe = exe_resolver(sample.pid).removesuffix(" (deleted)")
        separate = is_generic_runtime(os.path.basename(exe) or sample.comm)
        groups[exe, sample.pid if separate else (exe or sample.comm)].append(sample)

    rows = []
    for (exe, _), members in groups.items():
        pids = {m.pid for m in members}
        roots = [m for m in members if m.ppid not in pids]
        leader = max(roots or members, key=lambda m: m.rss_kb)
        app = index.match(exe, leader.comm)
        name = app.name if app else (os.path.basename(exe) or leader.comm)
        rows.append({
            "pid": leader.pid, "name": name, "icon": app.icon if app else "", "count": len(members),
            "members": [{"pid": m.pid, "name": m.comm, "rss_mb": round(m.rss_kb / 1024, 1)} for m in members],
            "cpu_percent": round(sum(m.cpu_percent for m in members), 1),
            "mem_percent": round(sum(m.mem_percent for m in members), 1),
            "rss_mb": round(sum(m.rss_kb for m in members) / 1024, 1),
        })
    return {key: sorted(rows, key=lambda r: -r[metric])[:max(0, limit)]
            for key, metric in (("by_memory", "rss_mb"), ("by_cpu", "cpu_percent"))}


def group_gpu_clients(clients: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not clients:
        return []
    samples = [ProcessSample(c["pid"], 0, 0, 0, 0, c["name"]) for c in clients]
    rows = group_top_processes(samples, len(samples))["by_memory"]
    for row in rows:
        row["members"] = [{"pid": m["pid"], "name": m["name"]} for m in row["members"]]
    return [{k: row[k] for k in ("pid", "name", "icon", "count", "members")} for row in rows]


def read_top_processes(limit: int = 5) -> dict[str, list[dict[str, Any]]]:
    try:
        output = subprocess.check_output(
            ["ps", "-eo", "pid=,ppid=,pcpu=,pmem=,rss=,comm=", "--no-headers"],
            text=True, errors="replace", timeout=2, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return {"by_memory": [], "by_cpu": []}
    return group_top_processes(parse_ps_output(output), limit)
