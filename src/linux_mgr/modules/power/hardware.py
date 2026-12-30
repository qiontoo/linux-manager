from __future__ import annotations

import json
import socket
import time
from typing import Any

from linux_mgr.core.config import load_config

DEFAULT_SOCKET_PATH = "/run/rmechrevo/daemon.sock"


class HardwareError(RuntimeError):
    """rmechrevo 硬件操作失败。"""


_EXPECTED_EVENTS: dict[str, str] = {
    "SetFanBoost": "FanBoostChanged",
    "SetRgbPower": "RgbChanged",
    "SetRgbBrightness": "RgbChanged",
    "SetRgbColor": "RgbChanged",
    "SetRgbEffect": "RgbChanged",
    "SetFnLock": "SwitchChanged",
    "SetWinLock": "SwitchChanged",
    "SetTouchpadDisable": "SwitchChanged",
    "SwitchGpuMode": "GpuModeResult",
    "SetDgpuRuntimePower": "GpuModeResult",
    "InstallDrivers": "DriverInstallResult",
    "ExitAndRestoreHardware": "ShutdownAck",
}

_ACTION_ALIASES: dict[str, str] = {
    "fan_boost": "SetFanBoost",
    "set_fan_boost": "SetFanBoost",
    "rgb_power": "SetRgbPower",
    "set_rgb_power": "SetRgbPower",
    "rgb_brightness": "SetRgbBrightness",
    "set_rgb_brightness": "SetRgbBrightness",
    "rgb_color": "SetRgbColor",
    "set_rgb_color": "SetRgbColor",
    "rgb_effect": "SetRgbEffect",
    "set_rgb_effect": "SetRgbEffect",
    "fn_lock": "SetFnLock",
    "set_fn_lock": "SetFnLock",
    "win_lock": "SetWinLock",
    "set_win_lock": "SetWinLock",
    "touchpad_disable": "SetTouchpadDisable",
    "touchpad_disabled": "SetTouchpadDisable",
    "set_touchpad_disable": "SetTouchpadDisable",
    "mux_switch": "SwitchGpuMode",
    "switch_gpu_mode": "SwitchGpuMode",
}

_RGB_EFFECT_LABELS = {
    0: "常亮",
    1: "彩虹",
    2: "呼吸",
}


def _socket_path() -> str:
    try:
        configured = load_config().get("power", {}).get("rmechrevo_socket")
    except Exception:
        configured = None
    return str(configured or DEFAULT_SOCKET_PATH)


def _normalize_action(action: str) -> str:
    if not isinstance(action, str) or not action.strip():
        raise ValueError("硬件操作名不能为空")
    key = action.strip()
    lowered = key.lower()
    for canonical in _EXPECTED_EVENTS:
        if lowered == canonical.lower():
            return canonical
    alias = _ACTION_ALIASES.get(lowered)
    if alias:
        return alias
    raise ValueError(f"不支持的硬件操作: {action}")


def _payload_dict(payload: Any) -> dict[str, Any]:
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise ValueError("硬件操作 payload 必须是字典")
    return payload


def _require_bool(payload: dict[str, Any], key: str) -> bool:
    value = payload.get(key)
    if not isinstance(value, bool):
        raise ValueError(f"参数 {key} 必须是布尔值")
    return value


def _require_int(payload: dict[str, Any], key: str, minimum: int, maximum: int) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"参数 {key} 必须是整数")
    if not minimum <= value <= maximum:
        raise ValueError(f"参数 {key} 必须在 {minimum}~{maximum} 之间")
    return value


def _error_message(payload: Any, fallback: str = "rmechrevo 操作失败") -> str:
    if isinstance(payload, dict):
        message = payload.get("message") or payload.get("error")
        if message:
            return str(message)
    if isinstance(payload, str) and payload.strip():
        return payload.strip()
    return fallback


def _read_event(events: Any) -> dict[str, Any]:
    raw = events.readline(65536)
    if not raw:
        raise HardwareError("rmechrevo 服务提前断开连接")
    try:
        event = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HardwareError("rmechrevo 返回了无效的 JSON 数据") from exc
    if not isinstance(event, dict):
        raise HardwareError("rmechrevo 返回了无效的事件格式")
    return event


def _raise_for_error(event: dict[str, Any]) -> None:
    if event.get("type") == "Error":
        raise HardwareError(_error_message(event.get("payload")))


def _exchange(
    ipc_action: str,
    request_payload: dict[str, Any],
    expected_event: str,
    socket_path: str,
    timeout: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout)
            client.connect(socket_path)
            with client.makefile("rb") as events:
                initial_event = _read_event(events)
                if initial_event.get("type") != "FullStatus":
                    raise HardwareError(
                        f"rmechrevo 初始消息类型异常: {initial_event.get('type')}"
                    )
                initial_payload = initial_event.get("payload")
                if not isinstance(initial_payload, dict):
                    initial_payload = {}

                if ipc_action == "SetDgpuRuntimePower" and not request_payload["power_on"]:
                    from .sensors import read_dgpu_processes
                    if (initial_payload.get("gpu_mode_code") != "hybrid"
                            or initial_payload.get("dgpu_power_unknown")
                            or initial_payload.get("pending_gpu_mode")):
                        raise HardwareError("请先确认混合输出、独显供电和 MUX 状态")
                    clients = sorted({p["name"] for p in read_dgpu_processes()})
                    if clients:
                        raise HardwareError("请先关闭占用独显的程序 · " + "、".join(clients))
                command = {"action": ipc_action}
                if request_payload:
                    command["payload"] = request_payload
                if ipc_action in ("InstallDrivers", "ExitAndRestoreHardware", "SetDgpuRuntimePower"):
                    command["request_id"] = str(time.monotonic_ns())
                client.sendall((json.dumps(command, ensure_ascii=False) + "\n").encode("utf-8"))

                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    client.settimeout(max(0.1, deadline - time.monotonic()))
                    event = _read_event(events)
                    if "request_id" in command and event.get("request_id") != command["request_id"]:
                        continue
                    _raise_for_error(event)
                    if event.get("type") != expected_event:
                        continue
                    response_payload = event.get("payload")
                    if not isinstance(response_payload, dict):
                        raise HardwareError(f"{ipc_action} 返回了无效的回执")
                    if response_payload.get("success", True) is False:
                        raise HardwareError(
                            _error_message(response_payload, f"{ipc_action} 被 rmechrevo 拒绝")
                        )
                    return initial_payload, response_payload
    except HardwareError:
        raise
    except TimeoutError as exc:
        raise HardwareError("等待 rmechrevo 确认超时") from exc
    except OSError as exc:
        raise HardwareError(f"无法与 rmechrevo 服务通信: {exc}") from exc

    raise HardwareError(f"等待 {expected_event} 回执超时")


def _expect_response_bool(
    response: dict[str, Any], key: str, expected: bool, action: str
) -> None:
    if key in response and response[key] is not expected:
        raise HardwareError(f"{action} 回读状态与请求不一致")


def _gpu_mode_matches(pending: Any, to_direct: bool) -> bool:
    text = str(pending or "").lower()
    if to_direct:
        return "direct" in text or "独显直连" in text
    return "hybrid" in text or "混合输出" in text


def _handle_gpu_mode(
    initial: dict[str, Any],
    response: dict[str, Any],
    to_direct: bool,
) -> str:
    target_label = "独显直连" if to_direct else "混合输出"
    current_code = response.get("gpu_mode_code") or initial.get("gpu_mode_code")
    current_is_direct = current_code == "direct"
    current_is_hybrid = current_code in ("hybrid", "integrated_only")
    pending = response.get("pending_gpu_mode")

    if (current_is_direct or current_is_hybrid) and to_direct == current_is_direct:
        if pending:
            raise HardwareError("取消 MUX 切换后，下次启动配置仍未恢复为当前模式")
        if initial.get("pending_gpu_mode"):
            return f"已取消待生效的显卡模式切换，下次启动保持{target_label}"
        return f"下次启动已是{target_label}，无需改动"

    if not pending:
        raise HardwareError("MUX 启动配置未确认，rmechrevo 未返回待生效模式")
    if not _gpu_mode_matches(pending, to_direct):
        raise HardwareError("MUX 启动配置回读与目标模式不一致")
    return f"已设置下次启动为{target_label}，重启后生效"


def execute(
    action: str,
    payload: dict[str, Any] | None = None,
    *,
    socket_path: str | None = None,
    timeout: float = 10.0,
) -> str:
    """执行 rmechrevo v0.1.6 常用硬件操作，成功返回中文提示，失败抛出异常。"""
    canonical = _normalize_action(action)
    data = _payload_dict(payload)
    expected_event = _EXPECTED_EVENTS[canonical]
    request_payload: dict[str, Any]
    message: str

    if canonical == "SetFanBoost":
        enabled = _require_bool(data, "enabled")
        request_payload = {"enabled": enabled}
        message = "暴风强冷已开启" if enabled else "暴风强冷已关闭"
    elif canonical == "SetRgbPower":
        enabled = _require_bool(data, "enabled")
        request_payload = {"enabled": enabled}
        message = "键盘背光已开启" if enabled else "键盘背光已关闭"
    elif canonical == "SetRgbBrightness":
        percent = _require_int(data, "percent", 0, 100)
        request_payload = {"percent": percent}
        message = f"键盘亮度已设为 {percent}%"
    elif canonical == "SetRgbColor":
        red = _require_int(data, "r", 0, 255)
        green = _require_int(data, "g", 0, 255)
        blue = _require_int(data, "b", 0, 255)
        request_payload = {"r": red, "g": green, "b": blue}
        message = f"键盘颜色已设为 #{red:02X}{green:02X}{blue:02X}"
    elif canonical == "SetRgbEffect":
        effect_mode = _require_int(data, "effect_mode", 0, 2)
        request_payload = {"effect_mode": effect_mode}
        message = f"键盘灯效已设为{_RGB_EFFECT_LABELS[effect_mode]}"
    elif canonical == "SetFnLock":
        enabled = _require_bool(data, "enabled")
        request_payload = {"enabled": enabled}
        message = "Fn 键翻转已开启" if enabled else "Fn 键翻转已关闭"
    elif canonical == "SetWinLock":
        locked = _require_bool(data, "locked")
        request_payload = {"locked": locked}
        message = "Win 键已锁定" if locked else "Win 键已解锁"
    elif canonical == "SetTouchpadDisable":
        disabled = _require_bool(data, "disabled")
        request_payload = {"disabled": disabled}
        message = "触控板已禁用" if disabled else "触控板已启用"
    elif canonical in ("InstallDrivers", "ExitAndRestoreHardware", "SetDgpuRuntimePower"):
        if _require_bool(data, "confirmed") is not True:
            raise ValueError("需要先确认操作")
        request_payload = {}
        if canonical == "SetDgpuRuntimePower":
            request_payload["power_on"] = _require_bool(data, "power_on")
        message = ""
        timeout = max(timeout, 180.0)
    elif canonical == "SwitchGpuMode":
        timeout = max(timeout, 90.0)
        to_direct = _require_bool(data, "to_direct")
        request_payload = {"to_direct": to_direct}
        message = ""
    else:
        raise ValueError(f"不支持的硬件操作: {action}")

    initial, response = _exchange(
        canonical,
        request_payload,
        expected_event,
        socket_path or _socket_path(),
        timeout,
    )

    if canonical == "SetFanBoost":
        _expect_response_bool(response, "enabled", request_payload["enabled"], canonical)
    elif canonical == "SetRgbPower":
        _expect_response_bool(response, "enabled", request_payload["enabled"], canonical)
    elif canonical == "SetRgbBrightness":
        if "brightness" in response and response["brightness"] != request_payload["percent"]:
            raise HardwareError("键盘亮度回读与请求不一致")
    elif canonical == "SetRgbColor":
        for key in ("r", "g", "b"):
            if key in response and response[key] != request_payload[key]:
                raise HardwareError("键盘颜色回读与请求不一致")
    elif canonical == "SetRgbEffect":
        if (
            "effect_mode" in response
            and response["effect_mode"] != request_payload["effect_mode"]
        ):
            raise HardwareError("键盘灯效回读与请求不一致")
    elif canonical == "SetFnLock":
        if response.get("switch_name") != "fn_lock":
            raise HardwareError("Fn 键开关回执不匹配")
        _expect_response_bool(response, "state", request_payload["enabled"], canonical)
    elif canonical == "SetWinLock":
        if response.get("switch_name") != "win_lock":
            raise HardwareError("Win 键开关回执不匹配")
        _expect_response_bool(response, "state", request_payload["locked"], canonical)
    elif canonical == "SetTouchpadDisable":
        if response.get("switch_name") not in ("touchpad_disabled", "touchpad"):
            raise HardwareError("触控板开关回执不匹配")
        _expect_response_bool(response, "state", request_payload["disabled"], canonical)
    elif canonical == "SwitchGpuMode":
        message = _handle_gpu_mode(initial, response, request_payload["to_direct"])
    elif canonical == "SetDgpuRuntimePower":
        expected = "hybrid" if request_payload["power_on"] else "integrated_only"
        if response.get("dgpu_power_unknown") or response.get("gpu_mode_code") != expected:
            raise HardwareError("独显供电状态未确认，请检查后再操作")
        message = response.get("message") or "独显供电切换完成"
    elif canonical in ("InstallDrivers", "ExitAndRestoreHardware"):
        if response.get("success") is not True:
            raise HardwareError("未确认操作结果")
        message = response.get("message") or "操作完成"

    return message
