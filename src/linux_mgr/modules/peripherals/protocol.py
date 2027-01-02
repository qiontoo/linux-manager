"""Rapoo VT / nRF54L gaming mouse protocol constants and packet helpers.

Protocol definitions adapted from pedro3z0/rapoo-software-linux (MIT License).
"""
from __future__ import annotations

from typing import List

RAPOO_VENDOR_ID = 0x24AE

REPORT_ID_OUTPUT = 6
REPORT_ID_FEATURE = 8
STATUS_REPORT_ID = 7

ACK_OK = 1
ACK_BUSY = 2

CMD_READ_EEPROM = 0xA4
CMD_WRITE_EEPROM = 0xA5

CONN_WIRED = 0xFF
CONN_WIRELESS = 0xA5

PROFILE_BASE_ADDRESSES = [1536, 2560, 3584, 4608, 5632, 6656, 7680, 8704]

# EEPROM offsets relative to profile base address
OFFSET_MOUSE_REPORT = 640
OFFSET_MOUSE_SCAN_RATE = 641
OFFSET_MOUSE_SLIGHT = 644
OFFSET_MOUSE_MOTION = 645
OFFSET_MOUSE_DPI_X_LIST = 648
OFFSET_MOUSE_DPI_ENABLE_GEAR = 662
OFFSET_MOUSE_DPI_CUR = 664
OFFSET_MOUSE_DOWNDELAY = 704
OFFSET_MOUSE_LIFTDELAY = 705
OFFSET_MOUSE_SLEEPTIME = 706
OFFSET_MOUSE_LINEAR_RIPPLE = 707
OFFSET_MOUSE_SENSORANGLE = 708
OFFSET_MOUSE_GLASS = 709
OFFSET_MOUSE_DPI_Y_LIST = 712

# Global EEPROM offset (profile independent)
OFFSET_RF_PROTOCOL_SETTING = 96
RF_PROTOCOL_TURBO = 0
RF_PROTOCOL_INITIAL = 2

# RF strategy & alert block (profile base + 728)
OFFSET_RF_BOOST_SWITCH = 728
OFFSET_LOW_BATTERY_LIGHT_SWITCH = 729
OFFSET_DC_SWITCH = 730
RF_BOOST_SMART = 0
RF_BOOST_FULL = 1

# Lift-off distance scales (1-based index stored at offset 644)
LOD_SCALE_LV = [0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7]
LOD_SCALE_MV = [1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.0]

POLLING_RATE_SLOTS = [8, 4, 2, 1, 132, 130, 129]
POLLING_RATE_LABELS = {
    8: "125Hz",
    4: "250Hz",
    2: "500Hz",
    1: "1000Hz",
    132: "2000Hz",
    130: "4000Hz",
    129: "8000Hz",
}
LABEL_TO_POLLING_RATE = {v: k for k, v in POLLING_RATE_LABELS.items()}

POLLING_SLOTS_FOR_SENSOR_MODE = {
    8: [1, 0],
    4: [1, 0],
    2: [2, 1, 0],
    1: [5, 4, 3, 2, 1],
    132: [5, 4, 3, 2],
    130: [5, 4, 3],
    129: [5, 4, 3],
}

# 13K sensor scan-rate tier presets (nRF54L / VT3 V2 / VT0 Air MAX)
SENSOR_MODE_VALUES = {
    5: "frenzy",
    4: "competitive",
    3: "hyperCore",
    2: "firepower",
    1: "balanced",
    0: "office",
}
SENSOR_MODE_LABELS_ZH = {
    "office": "办公",
    "balanced": "均衡",
    "firepower": "火力",
    "hyperCore": "超核",
    "competitive": "竞技",
    "frenzy": "狂暴",
}
SENSOR_MODE_OFFSET = 732
SENSOR_MODE_DEFAULT = [5, 5, 5, 5, 5, 5, 5]

KEY_SCAN_RATE_VALUES = {0: 125, 1: 250, 2: 500, 3: 1000, 4: 2000, 5: 4000, 6: 8000}
KEY_SCAN_RATE_ALLOWED = (3, 4, 5, 6)


def get_address(offset: int, profile_index: int = 0) -> List[int]:
    """Calculate 4-byte LE EEPROM address for a profile-relative offset."""
    base = PROFILE_BASE_ADDRESSES[profile_index % len(PROFILE_BASE_ADDRESSES)]
    addr = base + offset
    return [
        addr & 0xFF,
        (addr >> 8) & 0xFF,
        (addr >> 16) & 0xFF,
        (addr >> 24) & 0xFF,
    ]


def get_absolute_address(offset: int) -> List[int]:
    """Calculate 4-byte LE EEPROM address for a global offset."""
    return [
        offset & 0xFF,
        (offset >> 8) & 0xFF,
        (offset >> 16) & 0xFF,
        (offset >> 24) & 0xFF,
    ]


def build_read_packet(connection_type: int, address: List[int], length: int) -> bytes:
    """Build a 32-byte output report payload for reading EEPROM memory."""
    pkt = bytearray(32)
    pkt[0] = connection_type
    pkt[1] = CMD_READ_EEPROM
    pkt[2] = length
    for i in range(min(4, len(address))):
        pkt[3 + i] = address[i]
    return bytes(pkt)


def build_write_packet(connection_type: int, address: List[int], data: bytes | List[int]) -> bytes:
    """Build a 32-byte output report payload for writing EEPROM memory."""
    pkt = bytearray(32)
    pkt[0] = connection_type
    pkt[1] = CMD_WRITE_EEPROM
    pkt[2] = len(data)
    for i in range(min(4, len(address))):
        pkt[3 + i] = address[i]
    for i in range(len(data)):
        if 7 + i < 32:
            pkt[7 + i] = data[i]
    return bytes(pkt)
