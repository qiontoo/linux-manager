"""Pure-stdlib Linux hidraw transport for Rapoo gaming devices.

Adapted from pedro3z0/rapoo-software-linux (MIT License).
"""
from __future__ import annotations

from dataclasses import dataclass
import fcntl
import glob
import os
from pathlib import Path
import re
import select
import time
from typing import List, Optional

from .protocol import (
    ACK_BUSY,
    RAPOO_VENDOR_ID,
    REPORT_ID_FEATURE,
    REPORT_ID_OUTPUT,
)

IOC_WRITE = 1
IOC_READ = 2
IOC_NRSHIFT = 0
IOC_TYPESHIFT = 8
IOC_SIZESHIFT = 16
IOC_DIRSHIFT = 30

PAYLOAD_OFFSET_CANDIDATES = (5, 4, 6)


def _ioc(dir_: int, type_: str, nr: int, size: int) -> int:
    return (dir_ << IOC_DIRSHIFT) | (ord(type_) << IOC_TYPESHIFT) | (nr << IOC_NRSHIFT) | (size << IOC_SIZESHIFT)


def hidiocgfeature(length: int) -> int:
    return _ioc(IOC_WRITE | IOC_READ, "H", 0x07, length)


@dataclass
class DeviceEndpoint:
    path: str
    vendor_id: int
    product_id: int
    interface_num: int
    name: str = ""


class RapooProtocolError(RuntimeError):
    """Raised when the device returns an unexpected or unparseable response."""


def response_status_index(resp: bytes) -> int:
    """Return index of the ACK status byte (0=WebHID layout, 1=report-ID-prefixed)."""
    if resp and resp[0] in (1, ACK_BUSY):
        return 0
    return 1


class RapooTransport:
    def __init__(self, hidraw_path: str):
        self.path = hidraw_path
        self._fd: Optional[int] = None

    def open(self) -> None:
        if self._fd is not None:
            return
        try:
            self._fd = os.open(self.path, os.O_RDWR)
        except PermissionError as exc:
            raise PermissionError(
                f"无权访问 {self.path}，请确认 udev 规则 /etc/udev/rules.d/70-rapoo-vt3v2.rules 已生效并重新插拔接收器"
            ) from exc

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None

    def __enter__(self) -> "RapooTransport":
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def send_output_report(self, report_id: int, payload: bytes) -> None:
        if self._fd is None:
            raise RuntimeError("Device is not open")
        os.write(self._fd, bytes([report_id]) + payload)

    def get_feature_report(self, report_id: int, length: int = 33) -> bytes:
        if self._fd is None:
            raise RuntimeError("Device is not open")
        buf = bytearray(length)
        buf[0] = report_id
        fcntl.ioctl(self._fd, hidiocgfeature(length), buf)
        return bytes(buf)

    def wait_for_report(self, report_id: int, timeout_s: float = 2.0) -> Optional[bytes]:
        if self._fd is None:
            raise RuntimeError("Device is not open")
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            r, _, _ = select.select([self._fd], [], [], remaining)
            if not r:
                break
            try:
                chunk = os.read(self._fd, 512)
            except OSError:
                break
            if chunk and chunk[0] == report_id:
                return chunk
        return None

    def request(self, payload: bytes, timeout_ms: int = 2000, max_retries: int = 5) -> bytes:
        self.send_output_report(REPORT_ID_OUTPUT, payload)
        start = time.monotonic()
        for _ in range(max_retries):
            if (time.monotonic() - start) * 1000 > timeout_ms:
                raise TimeoutError(f"Rapoo 请求超时（>{timeout_ms}ms）")
            time.sleep(0.010)
            resp = self.get_feature_report(REPORT_ID_FEATURE, 33)
            status = resp[response_status_index(resp)] if len(resp) > 1 else resp[0]
            if status != ACK_BUSY:
                return resp
            time.sleep(0.050)
        raise TimeoutError("Rapoo 鼠标忙，已超过最大重试次数")


def enumerate_rapoo_endpoints() -> List[DeviceEndpoint]:
    """Enumerate all connected Rapoo (0x24AE) hidraw interfaces."""
    endpoints: List[DeviceEndpoint] = []
    for uevent_path in glob.glob("/sys/class/hidraw/hidraw*/device/uevent"):
        try:
            content = Path(uevent_path).read_text(encoding="utf-8")
            props = {}
            for line in content.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    props[k.strip()] = v.strip()
            parts = props.get("HID_ID", "").split(":")
            if len(parts) < 3:
                continue
            vid = int(parts[1], 16)
            pid = int(parts[2], 16)
            if vid != RAPOO_VENDOR_ID:
                continue
            hidraw_node = "/dev/" + Path(uevent_path).parent.parent.name
            real_parent = os.path.realpath(os.path.dirname(uevent_path))
            match = re.search(r"/\d+-\d+(?:\.\d+)*:\d+\.(\d+)/", real_parent)
            ifnum = int(match.group(1)) if match else 0
            endpoints.append(
                DeviceEndpoint(
                    path=hidraw_node,
                    vendor_id=vid,
                    product_id=pid,
                    interface_num=ifnum,
                    name=props.get("HID_NAME", "Rapoo Device"),
                )
            )
        except Exception:
            continue
    return sorted(endpoints, key=lambda ep: (ep.product_id, ep.interface_num, ep.path))
