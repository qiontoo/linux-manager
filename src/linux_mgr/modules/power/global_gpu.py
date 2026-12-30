"""PRIME defaults for KDE app-*.service units and interactive Bash, scoped to one user."""
import os
from pathlib import Path
import subprocess
import tempfile

RUN = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
DEFAULT = RUN / "lm-global-gpu.env"
MODES = ("auto", "amd", "nvidia", "system")
FILE = "85-linux-manager-route.conf"
HEADER = "# Managed by Linux Manager GPU policy\n[Service]\n"
VARS = ("DRI_PRIME", "__GLX_VENDOR_LIBRARY_NAME", "__NV_PRIME_RENDER_OFFLOAD",
        "__VK_LAYER_NV_optimus", "VK_LOADER_DRIVERS_SELECT", "LM_GLOBAL_GPU", "LM_PLASMA_GPU")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text() == text:
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        tmp.write(text)
    Path(tmp.name).replace(path)


def gpu_text(mode):
    # Override stale values inherited from an already-running launcher in both directions.
    if mode == "amd":
        values = ("pci-0000_05_00_0", "mesa", "0", "non_NVIDIA_only", "*radeon*", "amd")
    elif mode == "nvidia":
        values = ("0", "nvidia", "1", "NVIDIA_only", "*nvidia*", "nvidia")
    else:
        raise ValueError(mode)
    return "".join(f"{k}={v}\n" for k, v in zip(VARS, values))


def publish(mode):
    if mode == "system":
        DEFAULT.unlink(missing_ok=True)
    else:
        write(DEFAULT, gpu_text(mode))


def active():
    try:
        for line in DEFAULT.read_text().splitlines():
            if line in ("LM_GLOBAL_GPU=nvidia", "LM_GLOBAL_GPU=amd"):
                return line.split("=")[1]
    except OSError:
        pass
    return "system"


def choices(labels):
    from linux_mgr.modules.apps.service import scan_desktop_apps
    result = [{'key': k, 'name': label} for k, label in labels.items()]
    for app in scan_desktop_apps():
        key = app['desktop_id'].removesuffix('.desktop')
        if key in labels or 'lm-gpu ' in app['launch_cmd'] or not key or key.startswith('-'):
            continue
        result.append({'key': key, 'name': f"{app['name']}  ({key})"})
    return result


def unit_path(key):
    if not key or "/" in key or key.startswith("-") or len(key.encode()) > 180:
        raise ValueError("无效应用 ID")
    escaped = subprocess.check_output(["systemd-escape", "--", key], text=True, timeout=3).strip()
    return RUN / "systemd/user" / f"app-{escaped}@.service.d" / FILE


def apply_routes(routes):
    """Only write drop-ins for explicit exceptions. Never change vendor .desktop files."""
    root = RUN / "systemd/user"
    wanted = {}
    for key, mode in routes.items():
        if mode not in ("system", "amd", "nvidia"):
            continue
        path = unit_path(key)
        if mode == "system":
            text = "UnsetEnvironment=" + " ".join(VARS) + "\n"
        else:
            write(RUN / f"lm-route-{mode}.env", gpu_text(mode))
            text = f"EnvironmentFile=-%t/lm-route-{mode}.env\n"
        wanted[path] = HEADER + text
    changed = False
    for path in root.glob("app-*@.service.d/" + FILE):
        if path not in wanted and path.read_text().startswith(HEADER):
            path.unlink()
            changed = True
            try:
                path.parent.rmdir()
            except OSError:
                pass
    for path, contents in wanted.items():
        if path.exists():
            old = path.read_text()
            if not old.startswith(HEADER):
                raise ValueError("已有其他同名配置，未覆盖")
            if old == contents:
                continue
        write(path, contents)
        changed = True
    if changed:
        subprocess.run(["systemctl","--user","daemon-reload"],check=True,timeout=12)
    return changed
