"""Minimal Rapoo VT / nRF54L device model registry.

Model IDs sourced from pedro3z0/rapoo-software-linux (MIT License).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass(frozen=True)
class DeviceModel:
    model: str
    pids: List[int]  # [wired_pid, dongle_pid]
    mcu: str = ""
    sensor: str = ""
    driver: str = ""
    dongle: str = ""
    battery_mah: int = 0
    sensor_scan_label: str = ""

    def matches_pid(self, pid: int) -> bool:
        return pid in self.pids


KNOWN_MODELS: List[DeviceModel] = [
    DeviceModel(
        model="VT3 V2",
        pids=[0x4662, 0x1462],
        mcu="N54L15",
        sensor="PAW3950U",
        driver="VT_nrf54L",
        dongle="Dongle_NordicL5",
        battery_mah=800,
        sensor_scan_label="13K",
    ),
    DeviceModel(
        model="VT3 PRO V2",
        pids=[0x46A5, 0x14A5],
        mcu="N54L15",
        sensor="PAW3955U",
        driver="VT_nrf54L",
        dongle="Dongle_NordicL5",
        battery_mah=800,
        sensor_scan_label="13K",
    ),
    DeviceModel(
        model="VT3 MAX V2",
        pids=[0x4B06, 0x1B06],
        mcu="N54LM20",
        sensor="PAW3955U",
        driver="VT_nrf54L",
        dongle="Dongle_NordicL5",
        battery_mah=800,
        sensor_scan_label="13K",
    ),
    DeviceModel(
        model="VT3 MAX MASTER V2",
        pids=[0x466D, 0x146D],
        mcu="N54H20",
        sensor="PAW3955U",
        driver="VT_nrf54L",
        dongle="Dongle_NordicL5",
        battery_mah=800,
        sensor_scan_label="13K",
    ),
    DeviceModel(
        model="VT3 MAX",
        pids=[0x4617, 0x1417],
        mcu="N54L15",
        sensor="PAW3950U",
        driver="VT_nrf54L",
        dongle="Dongle_NordicL5",
        battery_mah=800,
        sensor_scan_label="13K",
    ),
    DeviceModel(
        model="VT3",
        pids=[0x4612, 0x1412],
        mcu="N54L15",
        sensor="PAW3398",
        driver="VT_nrf54L",
        dongle="Dongle_NordicL5",
        battery_mah=800,
        sensor_scan_label="10K",
    ),
]


def find_model_by_pid(pid: int) -> Optional[DeviceModel]:
    for model in KNOWN_MODELS:
        if model.matches_pid(pid):
            return model
    return None
