"""Pure-stdlib Huawei FreeBuds 6i SPP protocol client over Bluetooth RFCOMM.

Protocol constants adapted from melianmiko/OpenFreebuds (GPL-3.0 reference).
"""
from __future__ import annotations

from dataclasses import dataclass
import socket
import time
from typing import Dict, List, Optional, Tuple

CMD_BATTERY_READ = b"\x01\x08"
CMD_ANC_WRITE = b"\x2b\x04"
CMD_ANC_READ = b"\x2b\x2a"
CMD_WEAR_STATE_READ = b"\x2b\x25"
CMD_AUTO_PAUSE_WRITE = b"\x2b\x10"
CMD_AUTO_PAUSE_READ = b"\x2b\x11"
CMD_LOW_LATENCY = b"\x2b\x6c"
CMD_SOUND_QUALITY_WRITE = b"\x2b\xa2"
CMD_SOUND_QUALITY_READ = b"\x2b\xa3"
CMD_DUAL_CONNECT_ENABLED_WRITE = b"\x2b\x2e"
CMD_DUAL_CONNECT_ENABLED_READ = b"\x2b\x2f"
CMD_DUAL_CONNECT_ENUMERATE = b"\x2b\x31"
CMD_DUAL_CONNECT_EXECUTE = b"\x2b\x33"

QUALITY_MODES: Dict[int, str] = {0: "connectivity", 1: "quality"}
QUALITY_MODE_TO_CODE: Dict[str, int] = {v: k for k, v in QUALITY_MODES.items()}
QUALITY_MODE_LABELS_ZH: Dict[str, str] = {
    "connectivity": "连接稳定优先",
    "quality": "音质优先",
}

DC_EXEC_CONNECT = 1
DC_EXEC_DISCONNECT = 2

ANC_MODES: Dict[int, str] = {0: "normal", 1: "cancellation", 2: "awareness"}
ANC_MODE_TO_CODE: Dict[str, int] = {v: k for k, v in ANC_MODES.items()}
ANC_MODE_LABELS_ZH: Dict[str, str] = {
    "normal": "关闭",
    "cancellation": "降噪",
    "awareness": "透传",
}

ANC_CANCEL_LEVELS: Dict[int, str] = {1: "comfort", 0: "normal", 2: "ultra", 3: "dynamic"}
ANC_CANCEL_LEVEL_TO_CODE: Dict[str, int] = {v: k for k, v in ANC_CANCEL_LEVELS.items()}
ANC_LEVEL_LABELS_ZH: Dict[str, str] = {
    "comfort": "轻度",
    "normal": "均衡",
    "ultra": "深度",
    "dynamic": "动态",
}


def crc16_xmodem(data: bytes) -> bytes:
    """Compute CRC-16/XMODEM checksum (big-endian 2 bytes)."""
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc.to_bytes(2, "big")


@dataclass
class SppFrame:
    command_id: bytes
    parameters: Dict[int, bytes]

    def find_param(self, key: int) -> bytes:
        return self.parameters.get(key, b"")


def build_frame(cmd: bytes, params: List[Tuple[int, bytes | int]] | None = None) -> bytes:
    if len(cmd) != 2:
        raise ValueError("command id must be 2 bytes")
    body = bytearray(cmd)
    for p_type, p_val in params or []:
        if isinstance(p_val, int):
            raw = p_val.to_bytes(1, "big", signed=False)
        else:
            raw = bytes(p_val)
        body.append(p_type & 0xFF)
        body.append(len(raw) & 0xFF)
        body.extend(raw)
    prefix = b"Z" + (len(body) + 1).to_bytes(2, "big") + b"\x00" + bytes(body)
    return prefix + crc16_xmodem(prefix)


def parse_frame(data: bytes, *, validate_crc: bool = True) -> SppFrame:
    if len(data) < 8 or data[0] != 0x5A or data[3] != 0x00:
        raise ValueError("invalid Huawei SPP frame header")
    if validate_crc:
        expected = crc16_xmodem(data[:-2])
        if expected != data[-2:]:
            raise ValueError("Huawei SPP CRC mismatch")
    length = int.from_bytes(data[1:3], "big")
    cmd = data[4:6]
    params: Dict[int, bytes] = {}
    pos = 6
    end = min(len(data) - 2, length + 3)
    while pos + 2 <= end:
        p_type = data[pos]
        p_len = data[pos + 1]
        if pos + 2 + p_len > end:
            break
        params[p_type] = data[pos + 2 : pos + 2 + p_len]
        pos += 2 + p_len
    return SppFrame(command_id=cmd, parameters=params)


class FreeBudsClient:
    """Short-lived RFCOMM client for HUAWEI FreeBuds 6i (channel 1)."""

    def __init__(self, address: str, channel: int = 1, timeout_s: float = 3.0) -> None:
        self.address = address
        self.channel = channel
        self.timeout_s = timeout_s
        self._sock: Optional[socket.socket] = None

    def open(self) -> None:
        if self._sock is not None:
            return
        if not hasattr(socket, "AF_BLUETOOTH") or not hasattr(socket, "BTPROTO_RFCOMM"):
            raise RuntimeError("当前 Python 不支持蓝牙 RFCOMM 套接字")
        sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        sock.settimeout(self.timeout_s)
        try:
            sock.connect((self.address, self.channel))
        except OSError as exc:
            sock.close()
            raise ConnectionError(f"无法连接耳机 SPP 控制通道（可能被其他程序占用或耳机未佩戴）：{exc}") from exc
        self._sock = sock

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def __enter__(self) -> "FreeBudsClient":
        self.open()
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def _recv_exact(self, size: int) -> bytes:
        assert self._sock is not None
        buf = bytearray()
        while len(buf) < size:
            chunk = self._sock.recv(size - len(buf))
            if not chunk:
                raise ConnectionError("耳机控制通道已断开")
            buf.extend(chunk)
        return bytes(buf)

    def _recv_frame(self) -> SppFrame:
        while True:
            lead = self._recv_exact(1)
            if lead == b"Z":
                break
        hdr_rest = self._recv_exact(3)
        length = int.from_bytes(hdr_rest[:2], "big")
        body_and_crc = self._recv_exact(length + 1)
        return parse_frame(lead + hdr_rest + body_and_crc, validate_crc=True)

    def request(self, cmd: bytes, params: List[Tuple[int, bytes | int]], *, expect_cmd: Optional[bytes] = None) -> SppFrame:
        assert self._sock is not None
        self._sock.sendall(build_frame(cmd, params))
        want = expect_cmd or cmd
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            frame = self._recv_frame()
            if frame.command_id == want:
                return frame
        raise TimeoutError(f"等待耳机响应超时（{want.hex()}）")

    def read_battery(self) -> Dict[str, Optional[int]]:
        resp = self.request(CMD_BATTERY_READ, [(1, b""), (2, b""), (3, b"")])
        out: Dict[str, Optional[int]] = {"global": None, "left": None, "right": None, "case": None}
        p1 = resp.find_param(1)
        if len(p1) == 1:
            out["global"] = int(p1[0])
        p2 = resp.find_param(2)
        if len(p2) == 3:
            out["left"] = int(p2[0])
            out["right"] = int(p2[1])
            out["case"] = int(p2[2])
        p3 = resp.find_param(3)
        out["charging"] = bool(b"\x01" in p3) if p3 else None
        return out

    def read_anc(self) -> Dict[str, str]:
        resp = self.request(CMD_ANC_READ, [(1, b""), (2, b"")])
        data = resp.find_param(1)
        if len(data) < 2:
            return {"mode": "normal", "mode_label": "关闭", "level": "", "level_label": ""}
        level_code, mode_code = data[0], data[1]
        mode = ANC_MODES.get(mode_code, "normal")
        level = ANC_CANCEL_LEVELS.get(level_code, "") if mode == "cancellation" else ""
        return {
            "mode": mode,
            "mode_label": ANC_MODE_LABELS_ZH.get(mode, mode),
            "level": level,
            "level_label": ANC_LEVEL_LABELS_ZH.get(level, ""),
        }

    def set_anc(self, mode: str, level: Optional[str] = None) -> Dict[str, str]:
        if mode not in ANC_MODE_TO_CODE:
            raise ValueError(f"不支持的降噪模式：{mode}")
        mode_code = ANC_MODE_TO_CODE[mode]
        if level is not None:
            if mode != "cancellation" or level not in ANC_CANCEL_LEVEL_TO_CODE:
                raise ValueError(f"不支持的降噪强度：{level}")
            level_code = ANC_CANCEL_LEVEL_TO_CODE[level]
        else:
            level_code = 0 if mode_code == 0 else 0xFF
        # Note: READ (0x2B2A) returns [level, mode], while WRITE (0x2B04) expects [mode, level].
        self.request(CMD_ANC_WRITE, [(1, bytes([mode_code, level_code]))])
        return self.read_anc()

    def read_dual_connect(self) -> Dict[str, object]:
        assert self._sock is not None
        enabled_resp = self.request(CMD_DUAL_CONNECT_ENABLED_READ, [(1, b"")])
        p1 = enabled_resp.find_param(1)
        enabled = bool(len(p1) == 1 and p1[0] == 1)
        devices: List[Dict[str, object]] = []
        self._sock.sendall(build_frame(CMD_DUAL_CONNECT_ENUMERATE, [(1, b"")]))
        expected_count: Optional[int] = None
        seen: Dict[int, Dict[str, object]] = {}
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            try:
                frame = self._recv_frame()
            except (TimeoutError, socket.timeout):
                break
            if frame.command_id != CMD_DUAL_CONNECT_ENUMERATE:
                continue
            mac_raw = frame.find_param(4)
            if len(mac_raw) < 6:
                continue
            count = int.from_bytes(frame.find_param(2), "big", signed=False) if frame.find_param(2) else 0
            idx = int.from_bytes(frame.find_param(3), "big", signed=False) if frame.find_param(3) else len(seen)
            conn_raw = frame.find_param(5)
            pref_raw = frame.find_param(7)
            name = frame.find_param(9).decode("utf-8", errors="ignore")
            seen[idx] = {
                "mac": mac_raw.hex().upper(),
                "name": name or mac_raw.hex().upper(),
                "connected": bool(conn_raw and conn_raw[0] > 0),
                "preferred": bool(pref_raw and pref_raw[0] == 1),
            }
            if count > 0:
                expected_count = count
            if expected_count is not None and len(seen) >= expected_count:
                break
        for key in sorted(seen):
            devices.append(seen[key])
        return {"enabled": enabled, "devices": devices}

    def set_dual_connect_enabled(self, enabled: bool) -> None:
        self.request(CMD_DUAL_CONNECT_ENABLED_WRITE, [(1, 1 if enabled else 0)])

    def dual_connect_action(self, mac_hex: str, connect: bool) -> None:
        assert self._sock is not None
        cleaned = mac_hex.replace(":", "").replace("-", "").strip()
        cmd = DC_EXEC_CONNECT if connect else DC_EXEC_DISCONNECT
        self._sock.sendall(build_frame(CMD_DUAL_CONNECT_EXECUTE, [(cmd, bytes.fromhex(cleaned))]))

    def read_wear_state(self) -> Dict[str, bool]:
        resp = self.request(CMD_WEAR_STATE_READ, [(1, b""), (2, b"")])
        left = resp.find_param(1)
        right = resp.find_param(2)
        left_in = bool(len(left) == 1 and left[0] == 1)
        right_in = bool(len(right) == 1 and right[0] == 1)
        return {"left_in_ear": left_in, "right_in_ear": right_in, "in_ear": left_in or right_in}

    def read_auto_pause(self) -> bool:
        resp = self.request(CMD_AUTO_PAUSE_READ, [(1, b"")])
        p1 = resp.find_param(1)
        return bool(len(p1) == 1 and p1[0] == 1)

    def set_auto_pause(self, enabled: bool) -> None:
        self.request(CMD_AUTO_PAUSE_WRITE, [(1, 1 if enabled else 0)])

    def read_low_latency(self) -> bool:
        resp = self.request(CMD_LOW_LATENCY, [(2, b"")])
        p2 = resp.find_param(2)
        return bool(len(p2) == 1 and p2[0] == 1)

    def set_low_latency(self, enabled: bool) -> None:
        self.request(CMD_LOW_LATENCY, [(1, b"\x01" if enabled else b"\x00")])

    def read_sound_quality(self) -> Dict[str, str]:
        resp = self.request(CMD_SOUND_QUALITY_READ, [(1, b"")])
        p2 = resp.find_param(2)
        code = p2[0] if len(p2) == 1 else 0
        mode = QUALITY_MODES.get(code, "connectivity")
        return {"mode": mode, "mode_label": QUALITY_MODE_LABELS_ZH.get(mode, mode)}

    def set_sound_quality(self, mode: str) -> None:
        if mode not in QUALITY_MODE_TO_CODE:
            raise ValueError(f"不支持的音质偏好：{mode}，可选：connectivity / quality")
        self.request(CMD_SOUND_QUALITY_WRITE, [(1, QUALITY_MODE_TO_CODE[mode])])
