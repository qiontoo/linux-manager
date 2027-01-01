from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from PyQt6.QtCore import QObject, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtQuick import QQuickView
except ModuleNotFoundError as error:
    if not error.name.startswith("PyQt6"):
        raise
    raise unittest.SkipTest(str(error)) from error


class _StubManagerBridge(QObject):
    powerChanged = pyqtSignal()
    cleanupChanged = pyqtSignal()

    def __init__(self, data: dict, history: dict) -> None:
        super().__init__()
        self._data = data
        self._history = history
        self.reboots = 0

    @pyqtProperty("QVariantMap", notify=powerChanged)
    def powerData(self) -> dict:
        return self._data

    @pyqtProperty("QVariantMap", notify=powerChanged)
    def powerHistory(self) -> dict:
        return self._history

    @pyqtProperty("QVariantMap", notify=cleanupChanged)
    def cleanupData(self) -> dict:
        return {"items": [], "total_mb": 0.0, "top_home_dirs": []}

    @pyqtProperty(bool, notify=cleanupChanged)
    def scanningCleanup(self) -> bool:
        return False

    @pyqtProperty(bool, notify=cleanupChanged)
    def runningCleanup(self) -> bool:
        return False

    @pyqtSlot()
    def refreshPower(self) -> None:
        pass

    @pyqtSlot(str)
    def setChassisMode(self, mode: str) -> None:
        pass

    @pyqtSlot(int)
    def setRefreshRate(self, hz: int) -> None:
        pass

    @pyqtSlot(bool)
    def setCpuBoost(self, enabled: bool) -> None:
        pass

    @pyqtSlot(str)
    def applyScenePreset(self, scene: str) -> None:
        pass

    @pyqtSlot(int)
    def setBatteryLimit(self, mode: int) -> None:
        pass

    @pyqtSlot()
    def rebootToWindows(self) -> None:
        self.reboots += 1

    @pyqtSlot(int)
    def terminateProcess(self, pid: int) -> None:
        pass

    @pyqtSlot()
    def scanCleanup(self) -> None:
        pass

    @pyqtSlot("QVariantList")
    def runCleanup(self, targets: list) -> None:
        pass


class TestPowerGui(unittest.TestCase):
    def test_power_page_loads_desktop_and_narrow(self) -> None:
        sample = {
            "rmechrevo": {
                "available": True,
                "mode": "office",
                "mode_label": "办公静音 (Office)",
                "hardware_info": {"product_name": "MECHREVO JIAOLONG Series"},
                "battery_info": {"health_percent": 100},
            },
            "hardware": {
                "product_name": "MECHREVO JIAOLONG Series",
                "cpu_model": "AMD Ryzen 9 8945HX",
                "dgpu_model": "NVIDIA GeForce RTX 5070 Ti Mobile",
                "nvme_model": "YMTC PC41Q-1TB-B",
                "os_name": "Ubuntu 26.04.1 LTS",
            },
            "sensors": {
                "apu_ppt_w": 24.5,
                "fan_main_rpm": 1900,
                "fan_secondary_rpm": 1850,
                "cpu_temp_c": 52.3,
                "igpu_temp_c": 48.0,
                "temperatures": [
                    {"id": "cpu", "label": "CPU (Tctl)", "temp_c": 52.3},
                    {"id": "igpu", "label": "核显 (AMD)", "temp_c": 48.0},
                    {"id": "dgpu_ec", "label": "独显传感 (EC)", "temp_c": 41.0},
                    {"id": "nvme", "label": "NVMe 固态", "temp_c": 32.0},
                    {"id": "ram", "label": "内存 (DDR5)", "temp_c": 42.0},
                    {"id": "wifi", "label": "Wi-Fi 网卡", "temp_c": 44.0},
                    {"id": "acpi", "label": "主板 ACPI", "temp_c": 51.0},
                ],
            },
            "cpu": {"usage_percent": 18.4, "cores": 32, "load_1m": 0.45, "load_5m": 0.51, "load_15m": 0.62},
            "memory": {
                "total_gb": 30.6,
                "used_gb": 6.8,
                "available_gb": 23.8,
                "used_percent": 22.2,
                "swap_total_gb": 4.5,
                "swap_used_gb": 0.0,
                "swap_used_percent": 0.0,
            },
            "igpu": {
                "available": True,
                "card": "card2",
                "usage_percent": 42,
                "vram_used_mb": 420,
                "vram_total_mb": 512,
                "vram_percent": 82.0,
            },
            "disks": [
                {
                    "mountpoint": "/",
                    "device": "/dev/nvme0n1p5",
                    "fstype": "ext4",
                    "total_gb": 642.0,
                    "used_gb": 114.0,
                    "free_gb": 495.0,
                    "total_mb": 657425,
                    "used_mb": 116643,
                    "free_mb": 507315,
                    "used_percent": 17.7,
                },
                {
                    "mountpoint": "/mnt/windows",
                    "device": "/dev/nvme0n1p3",
                    "fstype": "ntfs3",
                    "total_gb": 299.5,
                    "used_gb": 164.7,
                    "free_gb": 134.8,
                    "total_mb": 306727,
                    "used_mb": 168656,
                    "free_mb": 138071,
                    "used_percent": 55.0,
                },
                {
                    "mountpoint": "/boot/efi",
                    "device": "/dev/nvme0n1p1",
                    "fstype": "vfat",
                    "total_gb": 0.1,
                    "used_gb": 0.1,
                    "free_gb": 0.0,
                    "total_mb": 96,
                    "used_mb": 58,
                    "free_mb": 38,
                    "used_percent": 60.8,
                },
            ],
            "supply": {"ac_online": False, "battery_status": "Discharging", "battery_capacity": 63},
            "power": {"apu_w": 24.5, "dgpu_w": 18.0, "battery_w": 52.3, "total_w": 52.3, "source": "battery"},
            "dgpu": {"pci_address": "0000:01:00.0", "power_state": "D3cold", "sleeping": True},
            "cpu_boost": False,
            "power_profile": "power-saver",
            "display": {"output": "eDP-2", "mode": "2560x1600@60.00", "brightness_percent": 100},
            "processes": {
                "by_memory": [
                    {"pid": 1001, "name": "chrome", "cpu_percent": 4.2, "mem_percent": 6.1, "rss_mb": 1920.5},
                    {"pid": 1002, "name": "code", "cpu_percent": 1.8, "mem_percent": 3.2, "rss_mb": 1024.0},
                ],
                "by_cpu": [
                    {"pid": 1001, "name": "chrome", "cpu_percent": 4.2, "mem_percent": 6.1, "rss_mb": 1920.5},
                ],
            },
            "dgpu_processes": [],
            "windows_boot": {"boot_num": "0003", "label": "Windows Boot Manager"},
        }
        history = {
            "cpu": [12, 15, 22, 19, 14, 16, 28, 25, 20, 18.4],
            "memory": [21, 21.3, 21.5, 21.8, 22.0, 21.9, 22.1, 22.3, 22.2, 22.2],
            "igpu": [15, 28, 35, 22, 48, 60, 52, 39, 44, 42],
            "temp": [46, 47, 49, 48, 50, 53, 55, 54, 53, 52.3],
            "power": [41.2, 43.8, 45.1, 44.0, 47.6, 50.2, 49.4, 51.8, 52.0, 52.3],
        }
        bridge = _StubManagerBridge(sample, history)
        page = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/PowerPage.qml"

        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"):
            app = QGuiApplication.instance() or QGuiApplication([])
            sleeping = sample["dgpu"]
            battery_power = dict(sample["power"])
            for width, height in ((1080, 700), (420, 380)):
                sample["dgpu"] = sleeping
                sample["power"] = dict(battery_power)
                view = QQuickView()
                view.rootContext().setContextProperty("managerBridge", bridge)
                view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
                view.resize(width, height)
                view.setSource(QUrl.fromLocalFile(str(page)))
                self.assertEqual(
                    view.status(),
                    QQuickView.Status.Ready,
                    [error.toString() for error in view.errors()],
                )
                view.show()
                app.processEvents()
                self.assertEqual(len(view.errors()), 0, [error.toString() for error in view.errors()])
                root = view.rootObject()
                self.assertEqual(root.property("gpuState"), "休眠")
                self.assertEqual(root.property("totalPowerText"), "52.3")
                self.assertEqual(root.property("powerSourceText"), "电池放电实测")
                card = root.findChild(QObject, "powerCard")
                self.assertTrue(card is not None)
                for usage in (0, 42):
                    sample["dgpu"] = {"power_state": "D0", "sleeping": False, "usage_percent": usage, "power_w": 12.3}
                    sample["power"] = {"apu_w": 24.5, "dgpu_w": 12.3, "battery_w": 0.0, "total_w": 36.8, "source": "ac"}
                    bridge.powerChanged.emit()
                    self.assertEqual(root.property("gpuState"), f"{usage}%")
                    self.assertEqual(root.property("totalPowerText"), "36.8")
                    self.assertEqual(root.property("powerSourceText"), "整机估算 · APU + 独显")
                sample["dgpu"] = sleeping
                sample["power"] = dict(battery_power)
                bridge.powerChanged.emit()
                self.assertFalse(root.property("gpuSample"))
                button = root.findChild(QObject, "windowsButton")
                self.assertTrue(button.property("visible"))
                button.click()
                app.processEvents()
                dialog = root.findChild(QObject, "winRebootDialog")
                self.assertTrue(dialog.property("visible"))
                dialog.reject()
                self.assertEqual(bridge.reboots, 0)
                view.close()
                view.setSource(QUrl())
