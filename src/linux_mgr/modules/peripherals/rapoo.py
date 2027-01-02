"""High-level Rapoo VT / nRF54L mouse controller.

Adapted from pedro3z0/rapoo-software-linux (MIT License).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from .protocol import (
    ACK_OK,
    CONN_WIRED,
    CONN_WIRELESS,
    KEY_SCAN_RATE_ALLOWED,
    KEY_SCAN_RATE_VALUES,
    LABEL_TO_POLLING_RATE,
    LOD_SCALE_LV,
    LOD_SCALE_MV,
    OFFSET_DC_SWITCH,
    OFFSET_LOW_BATTERY_LIGHT_SWITCH,
    OFFSET_MOUSE_DOWNDELAY,
    OFFSET_MOUSE_DPI_CUR,
    OFFSET_MOUSE_DPI_X_LIST,
    OFFSET_MOUSE_DPI_Y_LIST,
    OFFSET_MOUSE_GLASS,
    OFFSET_MOUSE_LINEAR_RIPPLE,
    OFFSET_MOUSE_MOTION,
    OFFSET_MOUSE_REPORT,
    OFFSET_MOUSE_SCAN_RATE,
    OFFSET_MOUSE_SENSORANGLE,
    OFFSET_MOUSE_SLEEPTIME,
    OFFSET_MOUSE_SLIGHT,
    OFFSET_RF_BOOST_SWITCH,
    OFFSET_RF_PROTOCOL_SETTING,
    POLLING_RATE_LABELS,
    POLLING_RATE_SLOTS,
    POLLING_SLOTS_FOR_SENSOR_MODE,
    RF_BOOST_FULL,
    RF_BOOST_SMART,
    RF_PROTOCOL_INITIAL,
    RF_PROTOCOL_TURBO,
    SENSOR_MODE_DEFAULT,
    SENSOR_MODE_OFFSET,
    SENSOR_MODE_VALUES,
    STATUS_REPORT_ID,
    build_read_packet,
    build_write_packet,
    get_absolute_address,
    get_address,
)
from .registry import DeviceModel, find_model_by_pid
from .transport import (
    DeviceEndpoint,
    PAYLOAD_OFFSET_CANDIDATES,
    RapooProtocolError,
    RapooTransport,
    enumerate_rapoo_endpoints,
    response_status_index,
)


@dataclass
class MouseSettings:
    current_dpi_stage: int
    dpi_stages_x: List[int]
    dpi_stages_y: List[int]
    polling_rate_raw: int
    polling_rate_label: str
    sleep_time_minutes: int
    sensor_angle: int
    glass_tracking: bool
    motion_sync: bool
    linear_correction: bool
    ripple_correction: bool
    debounce_press_ms: int
    debounce_release_ms: int
    key_scan_rate_index: int
    key_scan_rate_label: str
    sensor_mode_slots: List[int]
    sensor_mode_preset: str
    rf_protocol_raw: int
    rf_protocol_label: str
    rf_boost_enabled: bool
    low_battery_light_enabled: bool
    dc_switch_enabled: bool
    liftoff_index: int
    liftoff_label: str
    liftoff_scale: List[float]
    sensor_scan_label: str = ""


class RapooMouse:
    def __init__(self, endpoint: Optional[DeviceEndpoint] = None):
        if endpoint is None:
            endpoints = enumerate_rapoo_endpoints()
            config_endpoints = [e for e in endpoints if e.interface_num == 1]
            if not config_endpoints:
                raise RuntimeError("未检测到雷柏鼠标配置接口（interface 1），请检查接收器或数据线")
            endpoint = config_endpoints[0]
        self.endpoint = endpoint
        self.transport = RapooTransport(endpoint.path)
        self.model: Optional[DeviceModel] = find_model_by_pid(endpoint.product_id)
        pid = endpoint.product_id
        if self.model and len(self.model.pids) >= 2:
            self.connection_type = CONN_WIRED if pid == self.model.pids[0] else CONN_WIRELESS
        else:
            self.connection_type = CONN_WIRED if pid > 10000 else CONN_WIRELESS
        env_offset = os.environ.get("RAPOO_DATA_OFFSET")
        self.payload_offset: Optional[int] = int(env_offset) if env_offset else None

    def open(self) -> None:
        self.transport.open()

    def close(self) -> None:
        self.transport.close()

    def __enter__(self) -> "RapooMouse":
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def _probe_payload_offset(self, offset: int) -> bool:
        try:
            resp = self.transport.request(
                build_read_packet(self.connection_type, get_address(OFFSET_MOUSE_REPORT, 0), 8)
            )
            perf = resp[offset : offset + 8]
            if len(perf) < 6:
                return False
            if perf[0] not in POLLING_RATE_LABELS:
                return False
            if not (0 <= perf[1] <= 6):
                return False
            if not (1 <= perf[4] <= 12):
                return False
            if perf[5] not in (0, 1):
                return False
            resp2 = self.transport.request(
                build_read_packet(self.connection_type, get_address(OFFSET_MOUSE_DPI_CUR, 0), 1)
            )
            return 0 <= resp2[offset] <= 6
        except Exception:
            return False

    def calibrate(self) -> int:
        if self.payload_offset is not None:
            return self.payload_offset
        for candidate in PAYLOAD_OFFSET_CANDIDATES:
            if self._probe_payload_offset(candidate):
                self.payload_offset = candidate
                return candidate
        raise RapooProtocolError("无法自动识别鼠标响应偏移，请确认鼠标已唤醒且未被其他程序占用")

    def _slice(self, resp: bytes) -> tuple[int, bytes]:
        offset = self.calibrate()
        status = resp[response_status_index(resp)] if len(resp) > 1 else resp[0]
        if status != ACK_OK:
            raise RapooProtocolError(f"鼠标返回异常 ACK 0x{status:02X}")
        return status, resp[offset:]

    def read_memory(self, offset: int, length: int, profile: int = 0) -> bytes:
        pkt = build_read_packet(self.connection_type, get_address(offset, profile), length)
        _status, payload = self._slice(self.transport.request(pkt))
        return payload[:length]

    def write_memory(self, offset: int, data: bytes | List[int], profile: int = 0) -> None:
        pkt = build_write_packet(self.connection_type, get_address(offset, profile), data)
        resp = self.transport.request(pkt)
        status = resp[response_status_index(resp)] if len(resp) > 1 else resp[0]
        if status != ACK_OK:
            raise RapooProtocolError(f"写入失败，ACK 0x{status:02X}")

    def read_absolute_memory(self, offset: int, length: int) -> bytes:
        pkt = build_read_packet(self.connection_type, get_absolute_address(offset), length)
        _status, payload = self._slice(self.transport.request(pkt))
        return payload[:length]

    def write_absolute_memory(self, offset: int, data: bytes | List[int]) -> None:
        pkt = build_write_packet(self.connection_type, get_absolute_address(offset), data)
        resp = self.transport.request(pkt)
        status = resp[response_status_index(resp)] if len(resp) > 1 else resp[0]
        if status != ACK_OK:
            raise RapooProtocolError(f"写入失败，ACK 0x{status:02X}")

    def _lod_scale(self) -> List[float]:
        sensor = self.model.sensor if self.model else ""
        return LOD_SCALE_MV if sensor == "PAW3398" else LOD_SCALE_LV

    def get_settings(self, profile: int = 0) -> MouseSettings:
        cur_dpi_raw = self.read_memory(OFFSET_MOUSE_DPI_CUR, 1, profile)
        cur_dpi = cur_dpi_raw[0] if cur_dpi_raw else 0

        dpi_x_raw = self.read_memory(OFFSET_MOUSE_DPI_X_LIST, 14, profile)
        dpi_y_raw = self.read_memory(OFFSET_MOUSE_DPI_Y_LIST, 14, profile)
        stages_x = [dpi_x_raw[i * 2] | (dpi_x_raw[i * 2 + 1] << 8) for i in range(len(dpi_x_raw) // 2)]
        stages_y = [dpi_y_raw[i * 2] | (dpi_y_raw[i * 2 + 1] << 8) for i in range(len(dpi_y_raw) // 2)]

        perf = self.read_memory(OFFSET_MOUSE_REPORT, 8, profile) + bytes(8)
        poll_val = perf[0]
        poll_label = POLLING_RATE_LABELS.get(poll_val, f"{poll_val} (未知)")
        scan_idx = perf[1]
        scan_hz = KEY_SCAN_RATE_VALUES.get(scan_idx)
        scan_label = f"{scan_hz}Hz" if scan_hz else f"index {scan_idx}"
        lod_index = perf[4]
        scale = self._lod_scale()
        liftoff_label = f"{scale[lod_index - 1]:.1f} mm" if 1 <= lod_index <= len(scale) else f"raw {lod_index}"
        motion = bool(perf[5])

        blk = self.read_memory(OFFSET_MOUSE_DOWNDELAY, 6, profile) + bytes(6)
        press_ms, release_ms, sleep_min = blk[0], blk[1], blk[2]
        corr_val = blk[3]
        linear = bool(corr_val & 0x01)
        ripple = bool((corr_val >> 1) & 0x01)
        angle = int.from_bytes(bytes([blk[4]]), "little", signed=True)
        glass = bool(blk[5])

        rf = self.read_memory(OFFSET_RF_BOOST_SWITCH, 4, profile) + bytes(4)
        rf_boost = bool(rf[0])
        low_bat_light = bool(rf[1])
        dc_switch = bool(rf[2])

        rp_raw = self.read_absolute_memory(OFFSET_RF_PROTOCOL_SETTING, 1)
        rp_val = rp_raw[0] if rp_raw else RF_PROTOCOL_TURBO
        rp_label = {RF_PROTOCOL_TURBO: "turbo", RF_PROTOCOL_INITIAL: "initial"}.get(rp_val, f"raw {rp_val}")

        slots_raw = self.read_memory(SENSOR_MODE_OFFSET, 7, profile)
        slots = list(slots_raw[:7]) if len(slots_raw) >= 7 else list(SENSOR_MODE_DEFAULT)
        try:
            slot_idx = POLLING_RATE_SLOTS.index(poll_val)
        except ValueError:
            slot_idx = 0
        preset = SENSOR_MODE_VALUES.get(slots[slot_idx], f"raw {slots[slot_idx]}") if slots else "unknown"

        return MouseSettings(
            current_dpi_stage=cur_dpi,
            dpi_stages_x=stages_x,
            dpi_stages_y=stages_y,
            polling_rate_raw=poll_val,
            polling_rate_label=poll_label,
            sleep_time_minutes=sleep_min,
            sensor_angle=angle,
            glass_tracking=glass,
            motion_sync=motion,
            linear_correction=linear,
            ripple_correction=ripple,
            debounce_press_ms=press_ms,
            debounce_release_ms=release_ms,
            key_scan_rate_index=scan_idx,
            key_scan_rate_label=scan_label,
            sensor_mode_slots=slots,
            sensor_mode_preset=preset,
            rf_protocol_raw=rp_val,
            rf_protocol_label=rp_label,
            rf_boost_enabled=rf_boost,
            low_battery_light_enabled=low_bat_light,
            dc_switch_enabled=dc_switch,
            liftoff_index=lod_index,
            liftoff_label=liftoff_label,
            liftoff_scale=list(scale),
            sensor_scan_label=self.model.sensor_scan_label if self.model else "",
        )

    def get_polling_rate_raw(self, profile: int = 0) -> int:
        data = self.read_memory(OFFSET_MOUSE_REPORT, 1, profile)
        if not data:
            raise RapooProtocolError("无法读取当前回报率")
        return data[0]

    def set_dpi_stage(self, stage_index: int, profile: int = 0) -> None:
        stage = int(stage_index)
        if not (0 <= stage <= 6):
            raise ValueError(f"DPI 档位需在 0-6 之间，收到 {stage}")
        self.write_memory(OFFSET_MOUSE_DPI_CUR, [stage], profile)

    def set_stage_dpi(self, stage_index: int, dpi: int, profile: int = 0) -> None:
        stage = int(stage_index)
        val_int = int(dpi)
        if not (0 <= stage <= 6):
            raise ValueError(f"DPI 档位需在 0-6 之间，收到 {stage}")
        if not (50 <= val_int <= 30000):
            raise ValueError(f"DPI 需在 50-30000 之间，收到 {val_int}")
        val = [val_int & 0xFF, (val_int >> 8) & 0xFF]
        self.write_memory(OFFSET_MOUSE_DPI_X_LIST + stage * 2, val, profile)
        self.write_memory(OFFSET_MOUSE_DPI_Y_LIST + stage * 2, val, profile)

    def set_polling_rate(self, rate: int | str, profile: int = 0) -> None:
        if isinstance(rate, str):
            if rate not in LABEL_TO_POLLING_RATE:
                raise ValueError(f"不支持的回报率 '{rate}'，可选：{list(LABEL_TO_POLLING_RATE.keys())}")
            raw = LABEL_TO_POLLING_RATE[rate]
        else:
            raw = int(rate)
            if raw not in POLLING_RATE_LABELS:
                raise ValueError(f"不支持的回报率编码 {raw}")
        self.write_memory(OFFSET_MOUSE_REPORT, [raw], profile)

    def set_sleep_time(self, minutes: int, profile: int = 0) -> None:
        mins = int(minutes)
        if not (1 <= mins <= 60):
            raise ValueError(f"休眠时间需在 1-60 分钟之间，收到 {mins}")
        self.write_memory(OFFSET_MOUSE_SLEEPTIME, [mins], profile)

    def set_motion_sync(self, enabled: bool, profile: int = 0) -> None:
        self.write_memory(OFFSET_MOUSE_MOTION, [1 if enabled else 0], profile)

    def set_glass_tracking(self, enabled: bool, profile: int = 0) -> None:
        self.write_memory(OFFSET_MOUSE_GLASS, [1 if enabled else 0], profile)

    def set_angle(self, angle: int, profile: int = 0) -> None:
        ang = int(angle)
        if not (-30 <= ang <= 30):
            raise ValueError(f"传感器角度需在 -30 到 +30 度之间，收到 {ang}")
        self.write_memory(OFFSET_MOUSE_SENSORANGLE, ang.to_bytes(1, "little", signed=True), profile)

    def set_corrections(self, linear: bool | None = None, ripple: bool | None = None, profile: int = 0) -> None:
        if linear is None or ripple is None:
            cur = self.read_memory(OFFSET_MOUSE_LINEAR_RIPPLE, 1, profile)[0]
            if linear is None:
                linear = bool(cur & 0x01)
            if ripple is None:
                ripple = bool(cur & 0x02)
        val = (1 if linear else 0) | ((1 if ripple else 0) << 1)
        self.write_memory(OFFSET_MOUSE_LINEAR_RIPPLE, [val], profile)

    def set_debounce(self, press_ms: int | None = None, release_ms: int | None = None, profile: int = 0) -> None:
        for name, value in (("按下", press_ms), ("抬起", release_ms)):
            if value is not None and not (0 <= int(value) <= 32):
                raise ValueError(f"{name}防抖需在 0-32 ms 之间，收到 {value}")
        if press_ms is None or release_ms is None:
            blk = self.read_memory(OFFSET_MOUSE_DOWNDELAY, 2, profile)
            if press_ms is None:
                press_ms = blk[0]
            if release_ms is None:
                release_ms = blk[1] if len(blk) > 1 else blk[0]
        self.write_memory(OFFSET_MOUSE_DOWNDELAY, [int(press_ms), int(release_ms)], profile)

    def _resolve_polling(self, polling_rate: int | str | None, profile: int) -> int:
        if polling_rate is None:
            return self.get_polling_rate_raw(profile)
        if isinstance(polling_rate, str):
            if polling_rate not in LABEL_TO_POLLING_RATE:
                raise ValueError(f"不支持的回报率 '{polling_rate}'")
            return LABEL_TO_POLLING_RATE[polling_rate]
        return int(polling_rate)

    def set_sensor_mode(
        self,
        preset: int | str,
        polling_rate: int | str | None = None,
        profile: int = 0,
    ) -> None:
        if isinstance(preset, str):
            name = preset.strip().lower()
            matches = [v for v, n in SENSOR_MODE_VALUES.items() if n.lower() == name]
            if not matches:
                raise ValueError(f"不支持的传感器模式 '{preset}'")
            value = matches[0]
        else:
            value = int(preset)
        if value not in SENSOR_MODE_VALUES:
            raise ValueError(f"不支持的传感器模式编码 {value}")
        poll_raw = self._resolve_polling(polling_rate, profile)
        if poll_raw not in POLLING_RATE_SLOTS:
            raise ValueError(f"回报率编码 {poll_raw} 无法映射到传感器模式槽位")
        allowed = POLLING_SLOTS_FOR_SENSOR_MODE.get(poll_raw)
        if allowed and value not in allowed:
            allowed_names = [SENSOR_MODE_VALUES[v] for v in allowed if v in SENSOR_MODE_VALUES]
            raise ValueError(
                f"{POLLING_RATE_LABELS.get(poll_raw, poll_raw)} 下不支持 '{SENSOR_MODE_VALUES[value]}' 模式，可选：{allowed_names}"
            )
        slot = POLLING_RATE_SLOTS.index(poll_raw)
        self.write_memory(SENSOR_MODE_OFFSET + slot, [value], profile)

    def set_sensor_mode_list(self, slots: List[int], profile: int = 0) -> None:
        if len(slots) != 7:
            raise ValueError(f"传感器模式槽位需恰好 7 项，收到 {len(slots)}")
        self.write_memory(SENSOR_MODE_OFFSET, [int(v) for v in slots], profile)

    def set_rf_protocol(self, protocol: int | str) -> None:
        if isinstance(protocol, str):
            table = {"turbo": RF_PROTOCOL_TURBO, "initial": RF_PROTOCOL_INITIAL}
            key = protocol.strip().lower()
            if key not in table:
                raise ValueError(f"不支持的通信协议 '{protocol}'，可选：turbo / initial")
            raw = table[key]
        else:
            raw = int(protocol)
        if raw not in (RF_PROTOCOL_TURBO, RF_PROTOCOL_INITIAL):
            raise ValueError(f"通信协议编码需为 0 或 2，收到 {raw}")
        self.write_absolute_memory(OFFSET_RF_PROTOCOL_SETTING, [raw])

    def set_rf_boost(self, mode: int | bool | str, profile: int = 0) -> None:
        if isinstance(mode, str):
            table = {"adaptive": RF_BOOST_SMART, "maximum": RF_BOOST_FULL}
            key = mode.strip().lower()
            if key not in table:
                raise ValueError(f"不支持的无线策略 '{mode}'，可选：adaptive / maximum")
            raw = table[key]
        elif isinstance(mode, bool):
            raw = RF_BOOST_FULL if mode else RF_BOOST_SMART
        else:
            raw = int(mode)
        if raw not in (RF_BOOST_SMART, RF_BOOST_FULL):
            raise ValueError(f"无线策略编码需为 0 或 1，收到 {raw}")
        self.write_memory(OFFSET_RF_BOOST_SWITCH, [raw], profile)

    def set_low_battery_light(self, enabled: bool, profile: int = 0) -> None:
        self.write_memory(OFFSET_LOW_BATTERY_LIGHT_SWITCH, [1 if enabled else 0], profile)

    def set_dc_switch(self, enabled: bool, profile: int = 0) -> None:
        self.write_memory(OFFSET_DC_SWITCH, [1 if enabled else 0], profile)

    def set_liftoff(self, value: float | int, profile: int = 0) -> None:
        scale = self._lod_scale()
        if isinstance(value, int) and not isinstance(value, bool):
            if not (1 <= value <= len(scale)):
                raise ValueError(f"静默高度档位需在 1-{len(scale)} 之间，收到 {value}")
            index = value
        else:
            mm = float(value)
            matches = [i for i, v in enumerate(scale, start=1) if abs(v - mm) < 1e-6]
            if not matches:
                raise ValueError(f"静默高度 {mm} mm 不在当前型号范围（{scale[0]:.1f}..{scale[-1]:.1f} mm）")
            index = matches[0]
        self.write_memory(OFFSET_MOUSE_SLIGHT, [index], profile)

    def set_key_scan_rate(self, rate: int | str, profile: int = 0) -> None:
        if isinstance(rate, str):
            label = rate.strip().lower().replace(" ", "")
            table = {f"{hz}hz": idx for idx, hz in KEY_SCAN_RATE_VALUES.items()}
            if label not in table:
                raise ValueError(f"不支持的按键扫描率 '{rate}'")
            raw = table[label]
        else:
            raw = int(rate)
        if raw not in KEY_SCAN_RATE_ALLOWED:
            raise ValueError(
                f"按键扫描率编码 {raw} 不在允许范围：{[KEY_SCAN_RATE_VALUES[i] for i in KEY_SCAN_RATE_ALLOWED]}"
            )
        self.write_memory(OFFSET_MOUSE_SCAN_RATE, [raw], profile)

    def backup_to_file(self, filepath: Path) -> MouseSettings:
        settings = self.get_settings()
        filepath.parent.mkdir(parents=True, exist_ok=True)
        filepath.write_text(json.dumps(asdict(settings), indent=2, ensure_ascii=False), encoding="utf-8")
        return settings

    def restore_from_file(self, filepath: Path, profile: int = 0) -> Dict[str, Any]:
        data = json.loads(filepath.read_text(encoding="utf-8"))
        self.set_dpi_stage(data["current_dpi_stage"], profile)
        for idx, (x, y) in enumerate(zip(data["dpi_stages_x"], data["dpi_stages_y"])):
            self.write_memory(OFFSET_MOUSE_DPI_X_LIST + idx * 2, [x & 0xFF, (x >> 8) & 0xFF], profile)
            self.write_memory(OFFSET_MOUSE_DPI_Y_LIST + idx * 2, [y & 0xFF, (y >> 8) & 0xFF], profile)
        self.set_polling_rate(data["polling_rate_raw"], profile)
        self.set_sleep_time(data["sleep_time_minutes"], profile)
        self.set_motion_sync(bool(data["motion_sync"]), profile)
        self.set_glass_tracking(bool(data["glass_tracking"]), profile)
        self.set_angle(data["sensor_angle"], profile)
        self.set_corrections(bool(data["linear_correction"]), bool(data["ripple_correction"]), profile)
        if "debounce_press_ms" in data or "debounce_release_ms" in data:
            self.set_debounce(data.get("debounce_press_ms"), data.get("debounce_release_ms"), profile)
        if "key_scan_rate_index" in data:
            self.set_key_scan_rate(data["key_scan_rate_index"], profile)
        if "sensor_mode_slots" in data:
            self.set_sensor_mode_list(list(data["sensor_mode_slots"]), profile)
        if "rf_protocol_raw" in data:
            self.set_rf_protocol(data["rf_protocol_raw"])
        if "rf_boost_enabled" in data:
            self.set_rf_boost(bool(data["rf_boost_enabled"]), profile)
        if "low_battery_light_enabled" in data:
            self.set_low_battery_light(bool(data["low_battery_light_enabled"]), profile)
        if "dc_switch_enabled" in data:
            self.set_dc_switch(bool(data["dc_switch_enabled"]), profile)
        if data.get("liftoff_index"):
            self.set_liftoff(int(data["liftoff_index"]), profile)
        return data

    def read_status(self, timeout_s: float = 6.0) -> Optional[dict]:
        raw = self.transport.wait_for_report(STATUS_REPORT_ID, timeout_s=min(4.0, timeout_s))
        if raw is None and timeout_s > 4.0:
            try:
                self.read_memory(OFFSET_MOUSE_DPI_CUR, 1, profile=0)
            except Exception:
                pass
            raw = self.transport.wait_for_report(STATUS_REPORT_ID, timeout_s=timeout_s - 4.0)
        if raw is None or len(raw) < 13:
            return None
        o = raw[1:]
        con = o[0] & 0x0F
        conn_label = {0: "2.4GHz 接收器", 2: "USB 有线"}.get(con, f"未知 ({con})")
        bat_raw = o[6]
        out: Dict[str, Any] = {
            "connect_type": conn_label,
            "connect_code": con,
            "dpi_stage": o[1],
            "dpi_x": o[2] | (o[3] << 8),
            "dpi_y": o[4] | (o[5] << 8),
            "battery_status_raw": bat_raw,
            "battery_percent": o[7],
            "key_scan_rate_index": o[9],
            "polling_raw": o[10],
            "polling_rate": POLLING_RATE_LABELS.get(o[10], f"raw {o[10]}"),
            "profile": o[11],
        }
        if len(o) > 13:
            out["usb_pid"] = f"0x{(o[12] | (o[13] << 8)):04x}"
        if len(o) > 16:
            out["sensor_mode_raw"] = o[16]
            out["sensor_mode_preset"] = SENSOR_MODE_VALUES.get(o[16], f"raw {o[16]}")
        if len(o) > 17:
            out["rf_connected"] = bool((o[17] >> 7) & 1)
            out["rf_rssi"] = o[17] & 0x7F
        return out
