from __future__ import annotations

import json
import math
import os
import socket
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from linux_mgr.core.config import load_config
from linux_mgr.core.paths import config_root

DEFAULT_SOCKET_PATH = "/run/rmechrevo/daemon.sock"

FAN_CURVE_FACTORS: tuple[int, ...] = (30, 35, 40, 50, 55, 60, 70, 80, 90, 100)

TUNING_SCALAR_KEYS: tuple[str, ...] = (
    "cpu_pl1",
    "cpu_pl2",
    "cpu_pl4",
    "gpu_core_offset",
    "gpu_mem_offset",
    "gpu_dynamic_boost",
    "fan_left_duty",
    "fan_right_duty",
)

TUNING_CURVE_KEYS: tuple[str, ...] = (
    "fan_left_curve",
    "fan_right_curve",
)

TUNING_ALL_KEYS: tuple[str, ...] = TUNING_SCALAR_KEYS + TUNING_CURVE_KEYS

DEFAULT_TUNING_CONFIG: dict[str, int] = {
    "cpu_pl1": 80,
    "cpu_pl2": 115,
    "cpu_pl4": 180,
    "gpu_core_offset": 0,
    "gpu_mem_offset": 0,
    "gpu_dynamic_boost": 25,
    "fan_left_duty": 80,
    "fan_right_duty": 80,
}

SUPPORTED_ACTIONS: tuple[str, ...] = (
    "tuning_set_custom_mode",
    "tuning_set_turbo_sub_mode",
    "tuning_set_silent_turbo",
    "tuning_apply",
    "tuning_save_preset",
    "tuning_delete_preset",
)


class TuningError(RuntimeError):
    """rmechrevo 自定义调优执行失败。"""


def default_tuning_config() -> dict[str, Any]:
    return dict(DEFAULT_TUNING_CONFIG)


def presets_file() -> Path:
    return config_root() / "tuning_presets.json"


def _socket_path() -> str:
    try:
        configured = load_config().get("power", {}).get("rmechrevo_socket")
    except Exception:
        configured = None
    return str(configured or DEFAULT_SOCKET_PATH)


def _normalize_action(action: str) -> str:
    if not isinstance(action, str) or not action.strip():
        raise ValueError("调优操作名不能为空")
    lowered = action.strip().lower()
    if lowered in SUPPORTED_ACTIONS:
        return lowered
    raise ValueError(f"不支持的调优操作: {action}")


def _payload_dict(payload: Any) -> dict[str, Any]:
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise ValueError("调优操作 payload 必须是字典")
    return payload


def _as_int(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"参数 {label} 必须是整数")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    raise ValueError(f"参数 {label} 必须是整数")


def _require_bool(payload: dict[str, Any], key: str) -> bool:
    value = payload.get(key)
    if not isinstance(value, bool):
        raise ValueError(f"参数 {key} 必须是布尔值")
    return value


def automatic_fan_curve(duty: int) -> list[int]:
    duty_int = _as_int(duty, "fan_duty")
    if not 20 <= duty_int <= 100:
        raise ValueError("风扇上限应在 20% 至 100% 之间")
    maximum = duty_int * 2
    return [max(30, (maximum * factor + 50) // 100) for factor in FAN_CURVE_FACTORS]


def fan_steps(duty: int, curve: list[Any] | tuple[Any, ...] | None = None) -> list[int]:
    duty_int = _as_int(duty, "fan_duty")
    if not 20 <= duty_int <= 100:
        raise ValueError("风扇上限应在 20% 至 100% 之间")
    maximum = duty_int * 2
    if curve is None:
        return automatic_fan_curve(duty_int)
    if not isinstance(curve, (list, tuple)) or len(curve) != 10:
        raise ValueError("风扇曲线必须包含 10 个整数阶梯")
    steps = [_as_int(item, f"curve[{idx}]") for idx, item in enumerate(curve)]
    if steps[0] < 30 or steps[9] != maximum:
        raise ValueError("风扇曲线应从至少 15% 逐级递增，末阶等于风扇上限")
    for idx in range(1, 10):
        if steps[idx] < steps[idx - 1]:
            raise ValueError("风扇曲线应从至少 15% 逐级递增，末阶等于风扇上限")
    return steps


def validate_tuning(
    config: Any,
    *,
    unlock_high_pl1: bool = True,
) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ValueError("调优配置必须是字典")

    parsed: dict[str, Any] = {}
    for key in TUNING_SCALAR_KEYS:
        if key not in config or config[key] is None:
            raise ValueError(f"缺少必填调优参数: {key}")
        parsed[key] = _as_int(config[key], key)

    cpu_pl1 = parsed["cpu_pl1"]
    cpu_pl2 = parsed["cpu_pl2"]
    cpu_pl4 = parsed["cpu_pl4"]
    gpu_core_offset = parsed["gpu_core_offset"]
    gpu_mem_offset = parsed["gpu_mem_offset"]
    gpu_dynamic_boost = parsed["gpu_dynamic_boost"]
    fan_left_duty = parsed["fan_left_duty"]
    fan_right_duty = parsed["fan_right_duty"]

    if not 35 <= cpu_pl1 <= 140:
        raise ValueError(f"持续功耗 cpu_pl1 越界: {cpu_pl1} (允许范围 35..140 W)")
    if not unlock_high_pl1 and cpu_pl1 > 120:
        raise ValueError("持续功耗超过 120 W 需先解锁 140 W 上限")
    if not 35 <= cpu_pl2 <= 140:
        raise ValueError(f"短时功耗 cpu_pl2 越界: {cpu_pl2} (允许范围 35..140 W)")
    if not 35 <= cpu_pl4 <= 215:
        raise ValueError(f"峰值功耗 cpu_pl4 越界: {cpu_pl4} (允许范围 35..215 W)")
    if cpu_pl1 > cpu_pl2 or cpu_pl2 > cpu_pl4:
        raise ValueError(
            f"功耗墙顺序非法: 必须满足 SPL ({cpu_pl1}W) <= sPPT ({cpu_pl2}W) <= fPPT ({cpu_pl4}W)"
        )

    if not 0 <= gpu_dynamic_boost <= 25:
        raise ValueError(
            f"gpu_dynamic_boost 越界: {gpu_dynamic_boost} (允许范围 0..25 W)"
        )
    if not -500 <= gpu_core_offset <= 500:
        raise ValueError(
            f"gpu_core_offset 越界: {gpu_core_offset} (允许范围 -500..500 MHz)"
        )
    if not -1000 <= gpu_mem_offset <= 1500:
        raise ValueError(
            f"gpu_mem_offset 越界: {gpu_mem_offset} (允许范围 -1000..1500 MHz)"
        )

    if not 20 <= fan_left_duty <= 100 or not 20 <= fan_right_duty <= 100:
        raise ValueError(
            f"风扇占空比越界: 左={fan_left_duty}%, 右={fan_right_duty}% (允许范围 20..100%)"
        )

    for duty_key, curve_key in (
        ("fan_left_duty", "fan_left_curve"),
        ("fan_right_duty", "fan_right_curve"),
    ):
        raw_curve = config.get(curve_key)
        if raw_curve is not None:
            parsed[curve_key] = fan_steps(parsed[duty_key], raw_curve)

    return parsed


def config_differences(first: dict[str, Any], second: dict[str, Any]) -> list[str]:
    diffs: list[str] = []
    for key in TUNING_ALL_KEYS:
        left_val = first.get(key)
        right_val = second.get(key)
        if key in TUNING_CURVE_KEYS:
            if left_val is None and right_val is None:
                continue
        if left_val != right_val:
            diffs.append(key)
    return diffs


def describe_tuning_warnings(message: str) -> list[str]:
    text = str(message or "")
    warnings: list[str] = []
    if "已缓存" in text:
        warnings.append("GPU 频率偏移仅缓存，请检查 X11 / Coolbits")
    if "归零未确认" in text:
        warnings.append("GPU 偏移归零未确认，请检查 X11 / Coolbits")
    if "接口不可用" in text:
        warnings.append("Dynamic Boost 接口不可用，设置仅保存")
    return warnings


def list_presets(*, presets_path: Path | None = None) -> list[dict[str, Any]]:
    target = presets_path or presets_file()
    if not target.exists():
        return []
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []
    valid: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        cfg = entry.get("config")
        if not isinstance(name, str):
            continue
        clean_name = name.strip()
        if not 1 <= len(clean_name) <= 24 or clean_name in seen:
            continue
        try:
            normalized = validate_tuning(cfg, unlock_high_pl1=True)
        except ValueError:
            continue
        seen.add(clean_name)
        valid.append({"name": clean_name, "config": normalized})
    return valid


def _write_presets_atomic(items: list[dict[str, Any]], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(items, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".tuning_presets.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def save_preset(
    name: str,
    config: dict[str, Any],
    *,
    presets_path: Path | None = None,
) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("预设名称不能为空")
    clean_name = name.strip()
    if len(clean_name) > 24:
        raise ValueError("预设名称最多 24 个字符")
    normalized = validate_tuning(config, unlock_high_pl1=True)
    target = presets_path or presets_file()
    existing = list_presets(presets_path=target)
    if any(item["name"] == clean_name for item in existing):
        raise ValueError("已有同名预设，请更换名称")
    existing.append({"name": clean_name, "config": normalized})
    _write_presets_atomic(existing, target)
    return f"已保存调优预设「{clean_name}」"


def delete_preset(
    name: str,
    *,
    presets_path: Path | None = None,
) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("预设名称不能为空")
    clean_name = name.strip()
    target = presets_path or presets_file()
    existing = list_presets(presets_path=target)
    remaining = [item for item in existing if item["name"] != clean_name]
    if len(remaining) == len(existing):
        raise ValueError(f"未找到调优预设「{clean_name}」")
    _write_presets_atomic(remaining, target)
    return f"已删除调优预设「{clean_name}」"


def _error_message(payload: Any, fallback: str = "rmechrevo 调优操作失败") -> str:
    if isinstance(payload, dict):
        message = payload.get("message") or payload.get("result") or payload.get("error")
        if message:
            return str(message)
    if isinstance(payload, str) and payload.strip():
        return payload.strip()
    return fallback


def _read_event(events: Any) -> dict[str, Any]:
    raw = events.readline(65536)
    if not raw:
        raise TuningError("rmechrevo 服务提前断开连接")
    try:
        event = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TuningError("rmechrevo 返回了无效的 JSON 数据") from exc
    if not isinstance(event, dict):
        raise TuningError("rmechrevo 返回了无效的事件格式")
    return event


def _exchange(
    ipc_action: str,
    request_payload: dict[str, Any],
    expected_events: tuple[str, ...],
    socket_path: str,
    timeout: float,
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout)
            client.connect(socket_path)
            with client.makefile("rb") as events:
                initial_event = _read_event(events)
                if initial_event.get("type") != "FullStatus":
                    raise TuningError(
                        f"rmechrevo 初始消息类型异常: {initial_event.get('type')}"
                    )
                initial_payload = initial_event.get("payload")
                if not isinstance(initial_payload, dict):
                    initial_payload = {}

                command: dict[str, Any] = {
                    "action": ipc_action,
                    "payload": request_payload,
                }
                request_id: str | None = None
                protocol_version = initial_payload.get("protocol_version")
                if isinstance(protocol_version, int) and protocol_version >= 2:
                    request_id = f"lm-{uuid.uuid4().hex[:12]}"
                    command["request_id"] = request_id

                client.sendall(
                    (json.dumps(command, ensure_ascii=False) + "\n").encode("utf-8")
                )

                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    event = _read_event(events)
                    event_rid = event.get("request_id")
                    if request_id is not None and event_rid is not None and event_rid != request_id:
                        continue
                    event_type = event.get("type")
                    if event_type == "Error":
                        raise TuningError(_error_message(event.get("payload")))
                    if event_type not in expected_events:
                        continue
                    response_payload = event.get("payload")
                    if not isinstance(response_payload, dict):
                        raise TuningError(f"{ipc_action} 返回了无效的回执")
                    if response_payload.get("success", True) is False:
                        raise TuningError(
                            _error_message(response_payload, f"{ipc_action} 被 rmechrevo 拒绝")
                        )
                    return initial_payload, str(event_type), response_payload
    except TuningError:
        raise
    except TimeoutError as exc:
        raise TuningError("等待 rmechrevo 调优确认超时") from exc
    except OSError as exc:
        raise TuningError(f"无法与 rmechrevo 服务通信: {exc}") from exc

    raise TuningError(f"等待 {'/'.join(expected_events)} 回执超时")


def _extract_tuning_config(data: dict[str, Any]) -> Any:
    if "config" in data:
        return data["config"]
    if any(key in data for key in TUNING_SCALAR_KEYS):
        return {key: data[key] for key in TUNING_ALL_KEYS if key in data}
    raise ValueError("缺少调优参数 config")


def execute(
    action: str,
    payload: dict[str, Any] | None = None,
    *,
    socket_path: str | None = None,
    timeout: float = 15.0,
    presets_path: Path | None = None,
) -> str:
    """执行 rmechrevo v0.1.6 自定义调优相关操作，成功返回中文回执，失败抛出异常。"""
    canonical = _normalize_action(action)
    data = _payload_dict(payload)

    if canonical == "tuning_save_preset":
        preset_name = data.get("name")
        raw_config = _extract_tuning_config(data)
        return save_preset(preset_name, raw_config, presets_path=presets_path)

    if canonical == "tuning_delete_preset":
        preset_name = data.get("name")
        return delete_preset(preset_name, presets_path=presets_path)

    target_socket = socket_path or _socket_path()

    if canonical == "tuning_set_custom_mode":
        enabled = _require_bool(data, "enabled")
        _, event_type, response = _exchange(
            "SetCustomMode",
            {"enabled": enabled},
            ("ModeChanged", "CustomModeChanged"),
            target_socket,
            timeout,
        )
        if event_type == "ModeChanged":
            actual_mode = response.get("mode")
            if enabled and actual_mode != 3:
                raise TuningError(f"自定义模式未确认开启，回读模式为 {actual_mode}")
            if not enabled and actual_mode == 3:
                raise TuningError("自定义模式未确认关闭，当前仍处于自定义模式")
            warnings = describe_tuning_warnings(str(response.get("result") or ""))
            if enabled:
                base = "自定义模式已开启"
                if warnings:
                    return f"{base}（{'，'.join(warnings)}）"
                return base
            return "自定义模式已关闭，已切回均衡模式"

        if "enabled" in response and response["enabled"] is not enabled:
            raise TuningError("自定义模式回读状态与请求不一致")
        return "自定义模式已开启" if enabled else "自定义模式已关闭，已切回均衡模式"

    if canonical in ("tuning_set_turbo_sub_mode", "tuning_set_silent_turbo"):
        if canonical == "tuning_set_silent_turbo":
            silent_enabled = _require_bool(data, "enabled")
            sub_mode = 0 if silent_enabled else 1
        else:
            if "sub_mode" not in data:
                raise ValueError("缺少参数 sub_mode")
            sub_mode = _as_int(data.get("sub_mode"), "sub_mode")
            if sub_mode not in (0, 1):
                raise ValueError("参数 sub_mode 必须为 0（静音狂暴）或 1（高能满血）")

        _, event_type, response = _exchange(
            "SetTurboSubMode",
            {"sub_mode": sub_mode},
            ("TurboSubModeChanged", "SilentTurboChanged"),
            target_socket,
            timeout,
        )
        if event_type == "TurboSubModeChanged":
            if "sub_mode" in response and response["sub_mode"] != sub_mode:
                raise TuningError("狂暴子模式回读状态与请求不一致")
        elif "enabled" in response and response["enabled"] is not (sub_mode == 0):
            raise TuningError("静音狂暴回读状态与请求不一致")

        if sub_mode == 0:
            return "狂暴子模式已设为静音狂暴（风扇限速 80%）"
        return "狂暴子模式已设为高能满血狂暴"

    if canonical == "tuning_apply":
        unlock_high_pl1 = data.get("unlock_high_pl1", True)
        if not isinstance(unlock_high_pl1, bool):
            raise ValueError("参数 unlock_high_pl1 必须是布尔值")
        raw_config = _extract_tuning_config(data)
        normalized = validate_tuning(raw_config, unlock_high_pl1=unlock_high_pl1)

        _, _, response = _exchange(
            "SetCustomTuning",
            {"config": normalized},
            ("TuningResult",),
            target_socket,
            timeout,
        )
        returned_config = response.get("config")
        if returned_config is not None:
            if not isinstance(returned_config, dict):
                raise TuningError("自定义调优回执中的 config 格式无效")
            diffs = config_differences(normalized, returned_config)
            if diffs:
                raise TuningError(
                    f"自定义调优回读参数与提交不一致: {', '.join(diffs)}"
                )

        warnings = describe_tuning_warnings(str(response.get("message") or ""))
        summary = (
            f"自定义调优已应用（CPU {normalized['cpu_pl1']}/{normalized['cpu_pl2']}/{normalized['cpu_pl4']} W"
            f" · GPU {normalized['gpu_core_offset']:+d}/{normalized['gpu_mem_offset']:+d} MHz"
            f" · Boost +{normalized['gpu_dynamic_boost']} W"
            f" · 风扇 {normalized['fan_left_duty']}%/{normalized['fan_right_duty']}%）"
        )
        if warnings:
            return f"{summary} · 注意：{'，'.join(warnings)}"
        return summary

    raise ValueError(f"不支持的调优操作: {action}")
