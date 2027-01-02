"""Mihomo systemd service and REST API controller for Linux管理.

Zero background polling; callers query on demand when opening the UI or tray menu.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any, Callable, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request

from linux_mgr.core.paths import config_root

DEFAULT_UNIT = "mihomo.service"
DEFAULT_CONTROLLER = "http://127.0.0.1:9090"
DEFAULT_DELAY_URL = "https://www.gstatic.com/generate_204"
SUB_TIMER_NAME = "mihomo-sub-update.timer"
SUB_SERVICE_NAME = "mihomo-sub-update.service"
VALID_MODES = ("rule", "global", "direct")
MODE_LABELS_ZH = {"rule": "规则", "global": "全局", "direct": "直连"}


def proxy_config_path() -> Path:
    return config_root() / "proxy.json"


def _write_atomic(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    if mode is not None:
        tmp.chmod(mode)
    tmp.replace(path)


def load_proxy_config() -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "unit": DEFAULT_UNIT,
        "controller": DEFAULT_CONTROLLER,
        "secret": "",
        "mixed_port": 7890,
        "config_path": "/etc/mihomo/config.yaml",
        "subscription_url": "",
        "delay_url": DEFAULT_DELAY_URL,
    }
    path = proxy_config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for key in ("unit", "controller", "secret", "config_path", "subscription_url", "delay_url"):
                if isinstance(data.get(key), str):
                    out[key] = data[key]
            if type(data.get("mixed_port")) is int and 1 <= data["mixed_port"] <= 65535:
                out["mixed_port"] = data["mixed_port"]
    except (OSError, ValueError):
        pass
    return out


def save_proxy_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    cfg = load_proxy_config()
    for key in ("unit", "controller", "secret", "config_path", "subscription_url", "delay_url"):
        if key in updates:
            cfg[key] = str(updates[key]).strip()
    if "mixed_port" in updates:
        port = int(updates["mixed_port"])
        if not (1 <= port <= 65535):
            raise ValueError(f"mixed_port 无效：{port}")
        cfg["mixed_port"] = port
    _write_atomic(proxy_config_path(), json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", mode=0o600)
    return cfg


def _api_request(
    method: str,
    endpoint: str,
    *,
    payload: Optional[Dict[str, Any]] = None,
    timeout_s: float = 4.0,
    cfg: Optional[Dict[str, Any]] = None,
) -> Any:
    conf = cfg or load_proxy_config()
    base = conf["controller"].rstrip("/")
    url = base + endpoint
    headers = {"Accept": "application/json"}
    if conf.get("secret"):
        headers["Authorization"] = f"Bearer {conf['secret']}"
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        raw = resp.read()
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))


def _systemd_state(unit: str) -> str:
    try:
        res = subprocess.run(
            ["systemctl", "is-active", unit],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        return (res.stdout or res.stderr or "unknown").strip()
    except Exception:
        return "unknown"


def _service_cmd(action: str, unit: str) -> None:
    if action not in ("start", "stop", "restart"):
        raise ValueError(f"不支持的服务操作：{action}")
    qroot = Path.home() / ".local" / "bin" / "qroot"
    if qroot.is_file():
        cmd = [str(qroot), "systemctl", action, unit]
    elif shutil.which("pkexec"):
        cmd = ["pkexec", "systemctl", action, unit]
    else:
        cmd = ["sudo", "-n", "systemctl", action, unit]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout or f"systemctl {action} {unit} 失败").strip())


def proxy_service_action(action: str, *, runner: Optional[Callable[[str, str], None]] = None) -> Dict[str, Any]:
    cfg = load_proxy_config()
    fn = runner or _service_cmd
    fn(action, cfg["unit"])
    if action in ("start", "restart"):
        time.sleep(0.5)
    return proxy_status(include_proxies=(action != "stop"))


def _extract_groups(proxies_resp: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw_map = proxies_resp.get("proxies") or {}
    groups: List[Dict[str, Any]] = []
    for name, item in raw_map.items():
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type", ""))
        if kind not in ("Selector", "URLTest", "Fallback", "LoadBalance"):
            continue
        if name == "GLOBAL":
            continue
        nodes = []
        for member in item.get("all") or []:
            meta = raw_map.get(member) or {}
            history = meta.get("history") or []
            delay = history[-1].get("delay") if history and isinstance(history[-1], dict) else None
            nodes.append(
                {
                    "name": member,
                    "type": str(meta.get("type", "")),
                    "delay": delay if isinstance(delay, int) and delay > 0 else None,
                }
            )
        groups.append(
            {
                "name": name,
                "type": kind,
                "selectable": kind == "Selector",
                "now": str(item.get("now", "")),
                "nodes": nodes,
            }
        )
    # Keep Selector groups first
    groups.sort(key=lambda g: (0 if g["selectable"] else 1, g["name"]))
    return groups


def proxy_status(
    *,
    include_proxies: bool = True,
    api_fn: Callable[..., Any] = _api_request,
    state_fn: Callable[[str], str] = _systemd_state,
) -> Dict[str, Any]:
    cfg = load_proxy_config()
    svc_state = state_fn(cfg["unit"])
    out: Dict[str, Any] = {
        "unit": cfg["unit"],
        "service_state": svc_state,
        "running": svc_state == "active",
        "controller": cfg["controller"],
        "mixed_port": cfg["mixed_port"],
        "has_subscription": bool(cfg.get("subscription_url")),
        "auto_update_enabled": auto_update_status().get("enabled", False),
        "mode": "",
        "mode_label": "未运行",
        "tun_enabled": False,
        "version": "",
        "groups": [],
        "error": "",
        "updated_at": time.strftime("%H:%M:%S"),
    }
    try:
        conf_data = api_fn("GET", "/configs", cfg=cfg)
        ver_data = api_fn("GET", "/version", cfg=cfg)
        mode = str(conf_data.get("mode", "rule")).lower()
        tun = conf_data.get("tun") or {}
        out.update(
            {
                "running": True,
                "mode": mode,
                "mode_label": MODE_LABELS_ZH.get(mode, mode),
                "tun_enabled": bool(tun.get("enable", False)),
                "mixed_port": int(conf_data.get("mixed-port") or cfg["mixed_port"]),
                "version": str(ver_data.get("version", "")),
            }
        )
        if include_proxies:
            proxies_resp = api_fn("GET", "/proxies", cfg=cfg)
            out["groups"] = _extract_groups(proxies_resp)
    except Exception as exc:
        if svc_state == "active":
            out["error"] = f"服务运行中但控制接口不可达：{exc}"
        else:
            out["error"] = ""
    return out


def set_proxy_mode(mode: str, *, api_fn: Callable[..., Any] = _api_request) -> Dict[str, Any]:
    target = mode.strip().lower()
    if target not in VALID_MODES:
        raise ValueError(f"不支持的模式 '{mode}'，可选：{list(VALID_MODES)}")
    cfg = load_proxy_config()
    api_fn("PATCH", "/configs", payload={"mode": target}, cfg=cfg)
    return proxy_status(include_proxies=False, api_fn=api_fn)


def select_proxy(group: str, node: str, *, api_fn: Callable[..., Any] = _api_request) -> Dict[str, Any]:
    if not group or not node:
        raise ValueError("策略组与节点名不能为空")
    cfg = load_proxy_config()
    enc_group = urllib.parse.quote(group, safe="")
    api_fn("PUT", f"/proxies/{enc_group}", payload={"name": node}, cfg=cfg)
    return proxy_status(include_proxies=True, api_fn=api_fn)


def get_proxy_delay(
    node: str,
    *,
    timeout_ms: int = 4000,
    api_fn: Callable[..., Any] = _api_request,
) -> Dict[str, Any]:
    cfg = load_proxy_config()
    enc_node = urllib.parse.quote(node, safe="")
    enc_url = urllib.parse.quote(cfg["delay_url"], safe="")
    try:
        res = api_fn(
            "GET",
            f"/proxies/{enc_node}/delay?timeout={int(timeout_ms)}&url={enc_url}",
            timeout_s=max(3.0, timeout_ms / 1000.0 + 1.5),
            cfg=cfg,
        )
        delay = res.get("delay")
        return {"node": node, "delay": delay if isinstance(delay, int) else None, "ok": isinstance(delay, int)}
    except Exception as exc:
        return {"node": node, "delay": None, "ok": False, "error": str(exc)}


def update_subscription(*, api_fn: Callable[..., Any] = _api_request) -> Dict[str, Any]:
    """Refresh all HTTP proxy providers via mihomo REST API (and optionally re-fetch profile)."""
    cfg = load_proxy_config()
    updated: List[str] = []
    errors: List[str] = []
    try:
        providers = api_fn("GET", "/providers/proxies", cfg=cfg).get("providers") or {}
        for name, item in providers.items():
            if not isinstance(item, dict):
                continue
            if str(item.get("vehicleType", "")).lower() == "http":
                enc = urllib.parse.quote(name, safe="")
                try:
                    api_fn("PUT", f"/providers/proxies/{enc}", timeout_s=15.0, cfg=cfg)
                    updated.append(name)
                except Exception as exc:
                    errors.append(f"{name}: {exc}")
    except Exception as exc:
        errors.append(str(exc))

    # Also support direct subscription update script if installed
    updater = Path.home() / ".local" / "bin" / "mihomo-sub-update"
    script_msg = ""
    if updater.is_file() and cfg.get("subscription_url"):
        res = subprocess.run([str(updater)], capture_output=True, text=True, timeout=30, check=False)
        if res.returncode == 0:
            script_msg = (res.stdout or "已刷新订阅配置").strip()
            updated.append("subscription")
        else:
            errors.append((res.stderr or res.stdout or "订阅脚本更新失败").strip())

    if errors and not updated:
        raise RuntimeError("；".join(errors))
    return {"updated": updated, "errors": errors, "message": script_msg}


def fetch_exit_ip(*, timeout_s: float = 6.0) -> Dict[str, Any]:
    """Query current egress IP/region on demand through the local mixed proxy."""
    cfg = load_proxy_config()
    proxy_url = f"http://127.0.0.1:{cfg['mixed_port']}"
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
    )
    endpoints = (
        ("https://ipinfo.io/json", "ipinfo"),
        ("http://ip-api.com/json/?lang=zh-CN", "ip-api"),
    )
    last_err = ""
    for url, kind in endpoints:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "linux-manager/1.0"})
            with opener.open(req, timeout=timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if kind == "ipinfo" and data.get("ip"):
                return {
                    "ok": True,
                    "ip": str(data.get("ip", "")),
                    "country": str(data.get("country", "")),
                    "city": str(data.get("city", "")),
                    "org": str(data.get("org", "")),
                    "checked_at": time.strftime("%H:%M:%S"),
                }
            if kind == "ip-api" and data.get("query"):
                return {
                    "ok": True,
                    "ip": str(data.get("query", "")),
                    "country": str(data.get("country", "")),
                    "city": str(data.get("city", "")),
                    "org": str(data.get("isp", "") or data.get("org", "")),
                    "checked_at": time.strftime("%H:%M:%S"),
                }
        except Exception as exc:
            last_err = str(exc)
    return {"ok": False, "ip": "", "country": "", "city": "", "org": "", "error": last_err or "查询失败"}


def select_fastest_in_group(
    group_name: str,
    *,
    timeout_ms: int = 3500,
    api_fn: Callable[..., Any] = _api_request,
) -> Dict[str, Any]:
    """Measure all nodes in a group concurrently and select the fastest reachable one."""
    st = proxy_status(include_proxies=True, api_fn=api_fn)
    target = next((g for g in st.get("groups", []) if g.get("name") == group_name), None)
    if not target:
        raise ValueError(f"未找到策略组：{group_name}")
    nodes = [n["name"] for n in target.get("nodes", []) if n.get("name")]
    delays: Dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(nodes)))) as pool:
        futures = {pool.submit(get_proxy_delay, n, timeout_ms=timeout_ms, api_fn=api_fn): n for n in nodes}
        for fut in as_completed(futures):
            node = futures[fut]
            try:
                res = fut.result()
                delays[node] = int(res["delay"]) if res.get("ok") and res.get("delay") else -1
            except Exception:
                delays[node] = -1
    valid = [(ms, name) for name, ms in delays.items() if ms > 0]
    best_node = ""
    best_delay: Optional[int] = None
    switched = False
    if valid:
        best_delay, best_node = min(valid, key=lambda pair: pair[0])
        if target.get("selectable"):
            st = select_proxy(group_name, best_node, api_fn=api_fn)
            switched = True
    return {
        "group": group_name,
        "delays": delays,
        "best_node": best_node,
        "best_delay": best_delay,
        "switched": switched,
        "status": st,
    }


def _user_systemd_dir() -> Path:
    return Path.home() / ".config" / "systemd" / "user"


def auto_update_status() -> Dict[str, Any]:
    unit_dir = _user_systemd_dir()
    timer_path = unit_dir / SUB_TIMER_NAME
    if not timer_path.is_file():
        return {"installed": False, "enabled": False, "active": False}
    try:
        en = subprocess.run(
            ["systemctl", "--user", "is-enabled", SUB_TIMER_NAME],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        ac = subprocess.run(
            ["systemctl", "--user", "is-active", SUB_TIMER_NAME],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        return {
            "installed": True,
            "enabled": en.stdout.strip() == "enabled",
            "active": ac.stdout.strip() == "active",
        }
    except Exception:
        return {"installed": True, "enabled": False, "active": False}


def set_auto_update(enabled: bool) -> Dict[str, Any]:
    unit_dir = _user_systemd_dir()
    unit_dir.mkdir(parents=True, exist_ok=True)
    svc_path = unit_dir / SUB_SERVICE_NAME
    timer_path = unit_dir / SUB_TIMER_NAME
    updater = Path.home() / ".local" / "bin" / "mihomo-sub-update"
    if enabled:
        if not updater.is_file():
            raise FileNotFoundError(f"未找到订阅更新脚本：{updater}")
        svc_path.write_text(
            f"""[Unit]
Description=Update Mihomo subscription daily (managed by Linux管理)
After=network-online.target

[Service]
Type=oneshot
ExecStart={updater}
""",
            encoding="utf-8",
        )
        timer_path.write_text(
            """[Unit]
Description=Daily Mihomo subscription update timer

[Timer]
OnCalendar=daily
RandomizedDelaySec=15m
Persistent=true

[Install]
WantedBy=timers.target
""",
            encoding="utf-8",
        )
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False, timeout=5)
        res = subprocess.run(
            ["systemctl", "--user", "enable", "--now", SUB_TIMER_NAME],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout or "启用定时更新失败").strip())
    elif timer_path.is_file():
        subprocess.run(
            ["systemctl", "--user", "disable", "--now", SUB_TIMER_NAME],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    return auto_update_status()
