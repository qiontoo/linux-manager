"""HUAWEI FreeBuds 6i earbuds management module (pure Python RFCOMM SPP)."""
from __future__ import annotations

from .protocol import (
    ANC_LEVEL_LABELS_ZH,
    ANC_MODES,
    ANC_MODE_LABELS_ZH,
    FreeBudsClient,
    build_frame,
    crc16_xmodem,
    parse_frame,
)
from .service import (
    DEFAULT_MAC,
    bt_connect,
    bt_disconnect,
    earbuds_status,
    set_anc_level,
    set_anc_mode,
    set_dual_connect_device,
    set_dual_connect_enabled,
)

__all__ = [
    "ANC_LEVEL_LABELS_ZH",
    "ANC_MODES",
    "ANC_MODE_LABELS_ZH",
    "DEFAULT_MAC",
    "FreeBudsClient",
    "bt_connect",
    "bt_disconnect",
    "build_frame",
    "crc16_xmodem",
    "earbuds_status",
    "parse_frame",
    "set_anc_level",
    "set_anc_mode",
    "set_dual_connect_device",
    "set_dual_connect_enabled",
]
