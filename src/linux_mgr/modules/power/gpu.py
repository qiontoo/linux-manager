"""Per-launch PRIME policy and Plasma's user-service environment. No EC writes."""
import json
import os
import select
import socket
from pathlib import Path
import subprocess
import sys
import time

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from linux_mgr.modules.power.rmechrevo import get_full_status
from linux_mgr.modules.power.display_sync import read_mains_online
from linux_mgr.modules.power import restart, global_gpu

CONFIG = Path.home()/".config/linux-manager/gpu.json"
RUNTIME = Path(os.getenv("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
ENV = RUNTIME/"lm-plasma.env"
UNIT = "plasma-plasmashell.service"
NVIDIA = dict(__GLX_VENDOR_LIBRARY_NAME="nvidia", __NV_PRIME_RENDER_OFFLOAD="1",
              __VK_LAYER_NV_optimus="NVIDIA_only", VK_LOADER_DRIVERS_SELECT="*nvidia*")
AMD = dict(DRI_PRIME="pci-0000_05_00_0", VK_LOADER_DRIVERS_SELECT="*radeon*")
APPS = {"steam":"Steam 与游戏", "giligili":"GiliGili", "ardia":"Ardia",
        "chatgpt":"ChatGPT / Codex", "plasma":"Plasma 桌面与动态壁纸"}

RESTART_KEYS = {"restart_" + key for key in restart.EXE}
KEYS = set(APPS) | RESTART_KEYS | {"global"}

def options():
    try:
        data = json.loads(CONFIG.read_text())
        opts = {k:data.get(k, k == "restart_giligili") is True for k in KEYS}
        opts["exceptions"] = {k:v for k,v in data.get("exceptions",{}).items()
                              if isinstance(v,dict) and v.get("mode") in ("amd","nvidia","system")}
        for app, name in APPS.items():
            if not opts[app]:
                opts["exceptions"][app] = {"mode":"system","name":name}
        return opts
    except (OSError, ValueError, AttributeError):
        return {**dict.fromkeys(KEYS, False), "exceptions":{}}

def settings():
    data = options()
    return {key:data[key] for key in APPS}

def atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(text)
    tmp.replace(path)

def configure(key, enabled):
    if key not in KEYS:
        raise ValueError(key)
    data = options()
    data[key] = bool(enabled)
    if key in APPS:
        data["exceptions"].pop(key, None)
    atomic(CONFIG, json.dumps(data, indent=2, sort_keys=True)+"\n")

def route(key, mode):
    data = options()
    if mode not in global_gpu.MODES:
        raise ValueError("显卡选择无效")
    if mode == "auto":
        data["exceptions"].pop(key,None)
    else:
        labels = {x["key"]: x["name"] for x in global_gpu.choices(APPS)}
        if key not in labels:
            raise ValueError("请从应用列表选择")
        data["exceptions"][key] = {"name":labels[key], "mode":mode}
    if key in APPS:
        data[key] = mode != "system"
    atomic(CONFIG, json.dumps(data,indent=2,sort_keys=True)+"\n")

def routes(data):
    return {k:v["mode"] for k,v in data["exceptions"].items()}

def target(rm, ac):
    if rm.get("gpu_mode_code") == "integrated_only" or rm.get("dgpu_power_unknown"):
        return "amd"
    if rm.get("gpu_mode_code") != "hybrid":
        return "system"
    return "nvidia" if ac is True and rm.get("mode_id") in (0,1,3) else "amd"

def current():
    return target(get_full_status(timeout=1), read_mains_online())

def environment(gpu):
    return {"nvidia":NVIDIA, "amd":AMD, "system":{}}[gpu]

def giligili_amd(argv, env, dri=Path("/dev/dri")):
    """Limit only this process and its players to the AMD render and display nodes."""
    links = [dri / "by-path" / f"pci-0000:05:00.0-{kind}" for kind in ("render", "card")]
    nodes = [link.resolve(strict=True) for link in links]
    if any(node.parent != dri for node in nodes):
        raise RuntimeError("AMD 显卡设备路径无效")
    env.update(LIBVA_DRIVER_NAME="radeonsi", CUDA_VISIBLE_DEVICES="",
               __GLX_VENDOR_LIBRARY_NAME="mesa",
               __EGL_VENDOR_LIBRARY_FILENAMES="/usr/share/glvnd/egl_vendor.d/50_mesa.json",
               VK_DRIVER_FILES="/usr/share/vulkan/icd.d/radeon_icd.json")
    # Preserve local files, sound and shared memory. Only /dev is replaced.
    cmd = ["/usr/bin/bwrap", "--bind", "/", "/", "--dev", "/dev",
           "--bind", "/dev/shm", "/dev/shm", "--dev-bind-try", "/dev/snd", "/dev/snd"]
    for link, node in zip(links, nodes):
        cmd.extend(["--dev-bind", str(node), str(node),
                    "--symlink", "../" + node.name, str(link)])
    return [*cmd, "--", *argv]

def launch_env(gpu):
    env = os.environ.copy()
    if gpu != "system" or env.get("LM_PLASMA_GPU") or env.get("LM_GLOBAL_GPU"):
        for k in global_gpu.VARS:
            env.pop(k, None)
        env.update(environment(gpu))
    return env

def menu_env(key):
    data = options()
    default = current() if data["global"] or key in APPS else "system"
    return launch_env(routes(data).get(key, default))

def launch(app, argv):
    gpu = current() if settings().get(app) or app=="run" else "system"
    key = Path(argv[0]).name if app == "run" else app
    gpu = routes(options()).get(key, gpu)
    env = launch_env(gpu)
    if app == "giligili" and gpu == "amd":
        argv = giligili_amd(argv, env)
    os.execvpe(argv[0], argv, env)

def shell_gpu():
    for path in Path("/proc").glob("[0-9]*/comm"):
        try:
            if path.read_text().strip() != "plasmashell" or path.stat().st_uid != os.getuid():
                continue
            for value in path.with_name("environ").read_bytes().split(b"\0"):
                if value.startswith(b"LM_PLASMA_GPU="):
                    return value.split(b"=")[1].decode()
            return "system"
        except OSError:
            continue
    return "offline"

def snapshot(rm, ac):
    data = options()
    try:
        note = restart.NOTE.read_text()
    except OSError:
        note = ""
    return dict(target=target(rm, ac), plasma=shell_gpu(), apps=settings(),
                global_enabled=data["global"], global_target=global_gpu.active(),
                routes={**dict.fromkeys(APPS,"auto"),**routes(data)},
                exceptions=[dict(v,key=k) for k,v in data["exceptions"].items()],
                restart={k:data["restart_"+k] for k in restart.EXE}, restart_note=note,
                labels=APPS, blocked=(RUNTIME/"lm-plasma.failed").exists())

def restart_apps(gpu):
    for app in restart.EXE:
        def enabled():
            data = options()
            return data[app] and app not in routes(data) and data["restart_"+app]
        if enabled():
            try:
                restart.relaunch(app, gpu, APPS[app], lambda: enabled() and current() == gpu)
            except Exception as exc:
                restart.report(f"{APPS[app]} 自动重启未完成 · {type(exc).__name__}")

def sync(gpu):
    if gpu == "system":
        ENV.unlink(missing_ok=True)
    else:
        data = dict(environment(gpu), LM_PLASMA_GPU=gpu)
        atomic(ENV, "".join(f"{k}={v}\n" for k,v in data.items()))
    if shell_gpu() in (gpu, "offline"):
        return
    print("Switching Plasma to", gpu, flush=True)
    try:
        subprocess.run(["systemctl","--user","try-restart",UNIT],check=True,timeout=48)
        time.sleep(4)
        if shell_gpu()!=gpu:
            raise RuntimeError("Plasma did not retain selected GPU")
    except (subprocess.SubprocessError, RuntimeError) as exc:
        ENV.unlink(missing_ok=True)
        (RUNTIME/"lm-plasma.failed").write_text(str(exc))
        subprocess.run(["systemctl","--user","reset-failed",UNIT])
        subprocess.run(["systemctl","--user","restart",UNIT],timeout=48)
        print("Plasma fallback:", exc, flush=True)

def live_targets():
    """Subscribe once. Unplug events must also be noticed when the socket is idle."""
    while True:
        try:
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(3)
                client.connect("/run/rmechrevo/daemon.sock")
                state = {}
                pending = b""
                while True:
                    if select.select([client], [], [], 1.0)[0]:
                        chunk = client.recv(65536)
                        if not chunk:
                            raise ConnectionError("rmechrevo disconnected")
                        pending += chunk
                        while b"\n" in pending:
                            line, pending = pending.split(b"\n", 1)
                            msg = json.loads(line)
                            payload = msg.get("payload") or {}
                            if msg.get("type") == "FullStatus":
                                state = {"gpu_mode_code": payload.get("gpu_mode_code"),
                                         "mode_id": payload.get("mode")}
                                state["dgpu_power_unknown"] = payload.get("dgpu_power_unknown")
                            elif msg.get("type") == "GpuModeResult" and payload.get("success", True):
                                for key in ("gpu_mode_code", "dgpu_power_unknown"):
                                    state[key] = payload.get(key)
                            elif msg.get("type") == "ModeChanged" and payload.get("success", True):
                                state["mode_id"] = payload.get("mode")
                    yield target(state, read_mains_online())
        except (OSError, ValueError):
            yield "system"
            time.sleep(2)

def watch():
    transitions = restart.Transitions(restart_apps)
    last_routes = default = pending = None
    changed = 0
    # Never restart on a transient daemon disconnect or churn through systemd's start limit.
    previous = candidate = None
    since = 0
    switches = []
    for detected in live_targets():
        data = options()
        selected = routes(data)
        if selected != last_routes:
            global_gpu.apply_routes({k:v for k,v in selected.items() if k not in APPS})
            last_routes = selected
        now = time.monotonic()
        desired = detected if data["global"] else "system"
        if pending != desired:
            pending, changed = desired, now
        if desired != default and (default is None or not data["global"] or now-changed >= (10 if desired=="system" else 1)):
            global_gpu.publish(desired)
            default = desired
        transitions.update(detected, now)
        gpu = selected.get("plasma", detected if data["plasma"] else "system")
        if (RUNTIME/"lm-plasma.failed").exists():
            gpu = "system"
        now = time.monotonic()
        if gpu != candidate:
            candidate, since = gpu, now
        switches = [t for t in switches if now-t < 63]
        if gpu != previous and now-since >= (10 if gpu=="system" else 2) and len(switches)<2:
            if shell_gpu() not in (gpu, "offline"):
                switches.append(now)
            sync(gpu)
            previous = gpu

if __name__=="__main__":
    if sys.argv[1:] == ["watch"]:
        watch()
    elif len(sys.argv)>=3 and sys.argv[1] in {*APPS, "run"}:
        launch(sys.argv[1],sys.argv[2:])
    else:
        sys.exit("Usage: gpu.py watch | run COMMAND [ARGS...]")
