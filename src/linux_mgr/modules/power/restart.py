"""Opt-in, graceful application restarts on a stable PRIME target change."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

HOME = Path.home()
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
NOTE = RUNTIME / "lm-gpu-restart"
EXE = {
    "giligili": HOME / ".local/opt/giligili/usr/bin/giligili",
    "ardia": HOME / ".local/opt/ardia/ardia",
    "chatgpt": Path("/usr/lib/chatgpt/ChatGPT"),
    "steam": HOME / ".local/share/Steam/ubuntu12_32/steam",
}
MPRIS = ["org.mpris.MediaPlayer2.giligili", "/org/mpris/MediaPlayer2",
         "org.mpris.MediaPlayer2.Player"]


def report(text):
    print(text, flush=True)
    NOTE.write_text(time.strftime("%H:%M  ") + text)


def find(app):
    """Only handle a single, identifiable main process of the current user."""
    expected = EXE[app].resolve()
    matches = []
    for path in Path("/proc").glob("[0-9]*/exe"):
        try:
            if path.lstat().st_uid != os.getuid() or path.readlink() != expected:
                continue
            args = (path.parent/"cmdline").read_bytes().split(b"\0")
            if any(a.startswith(b"--type=") for a in args):
                continue
            env = (path.parent/"environ").read_bytes().split(b"\0")
            if b"__NV_PRIME_RENDER_OFFLOAD=1" in env:
                gpu = "nvidia"
            elif b"DRI_PRIME=pci-0000_05_00_0" in env:
                gpu = "amd"
            else:
                continue
            matches.append((int(path.parent.name), gpu))
        except OSError:
            continue
    return matches[0] if len(matches) == 1 else None


def steam_busy():
    for path in Path("/proc").glob("[0-9]*/environ"):
        try:
            if path.stat().st_uid != os.getuid():
                continue
            for entry in path.read_bytes().split(b"\0"):
                key, _, val = entry.partition(b"=")
                if key in (b"SteamGameId", b"SteamAppId", b"STEAM_COMPAT_APP_ID") and val not in (b"", b"0"):
                    return True
        except OSError:
            continue
    return False


def command(*args):
    return subprocess.check_output(args, text=True, timeout=4, stderr=subprocess.DEVNULL).strip()


def close_window(pid):
    """Ask KWin to close a single matching window. Never signal or kill processes."""
    name = f"lm-restart-{int(pid)}"
    def db(path, method, *args):
        return command("qdbus6", "org.kde.KWin", path, method, *args)
    with tempfile.NamedTemporaryFile(mode="w", suffix=".js", dir=RUNTIME) as script:
        script.write(f"const wins = workspace.windowList().filter(w => w.pid === {int(pid)} && w.normalWindow);\n"
                     "if (wins.length === 1 && wins[0].closeable) wins[0].closeWindow();")
        script.flush()
        idx = int(db("/Scripting", "org.kde.kwin.Scripting.loadScript", script.name, name))
        if idx < 0:
            raise RuntimeError("KWin 无法加载关闭请求")
        try:
            db(f"/Scripting/Script{idx}", "org.kde.kwin.Script.run")
            time.sleep(.3)
        finally:
            db("/Scripting", "org.kde.kwin.Scripting.unloadScript", name)


def media():
    def prop(key):
        return json.loads(command("busctl", "--user", "--json=short", "get-property", *MPRIS, key))["data"]
    try:
        meta = prop("Metadata")
        title = meta.get("xesam:title", {}).get("data")
        state = prop("PlaybackStatus")
        if title and state in ("Playing", "Paused"):
            return title, state, prop("Position"), meta["mpris:trackid"]["data"], meta.get("mpris:length",{}).get("data")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        pass
    return None


def restore(saved):
    if not saved:
        return ""
    for _ in range(24):
        time.sleep(.5)
        now = media()
        if not now or now[0] != saved[0] or now[4] != saved[4]:
            continue
        if saved[4] and abs(now[2] - saved[2]) > 3_000_000:
            command("busctl", "--user", "call", *MPRIS, "SetPosition", "ox", now[3], str(saved[2]))
        if now[1] != saved[1]:
            command("busctl", "--user", "call", *MPRIS, "Play" if saved[1] == "Playing" else "Pause")
        return "，已重新打开原视频"
    return "，未确认原视频恢复"


def relaunch(app, gpu, label, still_wanted):
    match = find(app)
    if not match or match[1] == gpu:
        return
    pid = match[0]
    if app == "steam" and steam_busy():
        report("Steam 有游戏在运行，已跳过")
        return
    saved = media() if app == "giligili" else None
    if not still_wanted() or find(app) != match:
        return
    if app == "steam":
        subprocess.Popen(["/usr/bin/steam","-shutdown"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        close_window(pid)
    for _ in range(60):
        if not Path(f"/proc/{pid}").exists():
            break
        time.sleep(.2)
    else:
        report(f"{label} 未退出，已保留原进程")
        return
    if not find(app):
        subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "--property=ExitType=cgroup", "/usr/bin/gtk-launch", app],
                       check=True, timeout=6)
    for _ in range(40):
        running = find(app)
        if running:
            state = "核显" if running[1] == "amd" else "独显"
            report(f"{label} 已重启 · {state}" + restore(saved))
            return
        time.sleep(.25)
    report(f"{label} 已退出，未确认重启成功")


class Transitions:
    """Ignore service startup, unknown state and short AC bounces. Serialize restarts."""
    def __init__(self, run):
        self.run = run
        self.candidate = self.last = self.worker = None
        self.since = 0

    def update(self, gpu, now):
        if gpu not in ("amd", "nvidia"):
            self.candidate = None
            return
        if gpu != self.candidate:
            self.candidate, self.since = gpu, now
            if self.last is None:
                self.last = gpu
            return
        if self.last == gpu or now - self.since < 2 or (self.worker and self.worker.is_alive()):
            return
        self.last = gpu
        self.worker = threading.Thread(target=self.run, args=(gpu,), daemon=True)
        self.worker.start()
