from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from linux_mgr.modules.peripherals import protocol, registry, service
from linux_mgr.modules.peripherals.rapoo import MouseSettings, RapooMouse
from linux_mgr.modules.peripherals.transport import DeviceEndpoint, response_status_index

try:
    from PyQt6.QtCore import QObject, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtQuick import QQuickView
except ModuleNotFoundError as error:
    if not error.name.startswith("PyQt6"):
        raise
    QObject = None


def _fake_settings(**overrides: Any) -> MouseSettings:
    defaults = dict(
        current_dpi_stage=2,
        dpi_stages_x=[400, 800, 1200, 1600, 3200, 6400, 30000],
        dpi_stages_y=[400, 800, 1200, 1600, 3200, 6400, 30000],
        polling_rate_raw=1,
        polling_rate_label="1000Hz",
        sleep_time_minutes=10,
        sensor_angle=0,
        glass_tracking=False,
        motion_sync=True,
        linear_correction=True,
        ripple_correction=True,
        debounce_press_ms=8,
        debounce_release_ms=16,
        key_scan_rate_index=3,
        key_scan_rate_label="1000Hz",
        sensor_mode_slots=[0, 0, 1, 2, 3, 5, 3],
        sensor_mode_preset="firepower",
        rf_protocol_raw=2,
        rf_protocol_label="initial",
        rf_boost_enabled=False,
        low_battery_light_enabled=True,
        dc_switch_enabled=False,
        liftoff_index=5,
        liftoff_label="1.1 mm",
        liftoff_scale=list(protocol.LOD_SCALE_LV),
        sensor_scan_label="13K",
    )
    defaults.update(overrides)
    return MouseSettings(**defaults)


class _FakeMouse:
    def __init__(self, settings: MouseSettings | None = None) -> None:
        self.endpoint = DeviceEndpoint(
            path="/dev/hidraw2",
            vendor_id=0x24AE,
            product_id=0x1462,
            interface_num=1,
            name="Rapoo Gaming Device",
        )
        self.model = registry.find_model_by_pid(0x1462)
        self.connection_type = protocol.CONN_WIRELESS
        self._settings = settings or _fake_settings()
        self.calls: list[tuple[str, Any]] = []

    def __enter__(self) -> "_FakeMouse":
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def get_settings(self) -> MouseSettings:
        return self._settings

    def get_polling_rate_raw(self) -> int:
        return self._settings.polling_rate_raw

    def read_status(self, timeout_s: float = 6.0) -> dict[str, Any]:
        return {"battery_percent": 50, "rf_rssi": 40, "rf_connected": True, "connect_type": "2.4GHz 接收器"}

    def backup_to_file(self, filepath: Path) -> MouseSettings:
        filepath.parent.mkdir(parents=True, exist_ok=True)
        filepath.write_text(json.dumps({"polling_rate_raw": self._settings.polling_rate_raw}), encoding="utf-8")
        self.calls.append(("backup", str(filepath)))
        return self._settings

    def set_polling_rate(self, rate: int | str) -> None:
        raw = protocol.LABEL_TO_POLLING_RATE[rate] if isinstance(rate, str) else int(rate)
        self._settings.polling_rate_raw = raw
        self._settings.polling_rate_label = protocol.POLLING_RATE_LABELS[raw]
        self.calls.append(("polling_rate", raw))

    def set_dpi_stage(self, stage: int) -> None:
        self._settings.current_dpi_stage = stage
        self.calls.append(("dpi_stage", stage))

    def set_stage_dpi(self, stage: int, dpi: int) -> None:
        self._settings.dpi_stages_x[stage] = dpi
        self._settings.dpi_stages_y[stage] = dpi
        self.calls.append(("stage_dpi", (stage, dpi)))

    def set_sensor_mode(self, preset: str, polling_rate: Any = None) -> None:
        self._settings.sensor_mode_preset = preset
        self.calls.append(("sensor_mode", (preset, polling_rate)))

    def set_motion_sync(self, enabled: bool) -> None:
        self._settings.motion_sync = enabled
        self.calls.append(("motion_sync", enabled))

    def set_sleep_time(self, mins: int) -> None:
        self._settings.sleep_time_minutes = mins
        self.calls.append(("sleep_time", mins))


class TestPeripheralsProtocolAndService(unittest.TestCase):
    def test_packet_builders_and_status_index(self) -> None:
        addr = protocol.get_address(protocol.OFFSET_MOUSE_REPORT, 0)
        self.assertEqual(len(addr), 4)
        pkt = protocol.build_read_packet(protocol.CONN_WIRELESS, addr, 8)
        self.assertEqual(len(pkt), 32)
        self.assertEqual(pkt[0], protocol.CONN_WIRELESS)
        self.assertEqual(pkt[1], protocol.CMD_READ_EEPROM)
        self.assertEqual(pkt[2], 8)

        wpkt = protocol.build_write_packet(protocol.CONN_WIRELESS, addr, [132])
        self.assertEqual(wpkt[1], protocol.CMD_WRITE_EEPROM)
        self.assertEqual(wpkt[2], 1)
        self.assertEqual(wpkt[7], 132)

        self.assertEqual(response_status_index(bytes([1, 0, 0])), 0)
        self.assertEqual(response_status_index(bytes([8, 1, 0])), 1)

    def test_vt3v2_registry_lookup(self) -> None:
        dongle = registry.find_model_by_pid(0x1462)
        wired = registry.find_model_by_pid(0x4662)
        self.assertIsNotNone(dongle)
        self.assertEqual(dongle, wired)
        self.assertEqual(dongle.model, "VT3 V2")
        self.assertEqual(dongle.sensor, "PAW3950U")
        self.assertEqual(dongle.mcu, "N54L15")

    def test_power_link_config_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(service, "config_root", return_value=Path(tmp)):
                self.assertEqual(
                    service.load_power_link(),
                    {"power_link_enabled": True, "ac_polling_rate": "2000Hz", "battery_polling_rate": "500Hz"},
                )
                saved = service.save_power_link(
                    {"power_link_enabled": False, "ac_polling_rate": "4000Hz", "battery_polling_rate": "250Hz"}
                )
                self.assertFalse(saved["power_link_enabled"])
                self.assertEqual(saved["ac_polling_rate"], "4000Hz")
                self.assertEqual(service.load_power_link()["battery_polling_rate"], "250Hz")

                with self.assertRaises(ValueError):
                    service.save_power_link({"power_link_enabled": "yes"})
                with self.assertRaises(ValueError):
                    service.save_power_link({"ac_polling_rate": "999Hz"})

    def test_apply_settings_creates_auto_backup_once(self) -> None:
        fake = _FakeMouse()
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(service, "config_root", return_value=Path(tmp)):
                res1 = service.mouse_apply_settings({"polling_rate": "2000Hz"}, mouse_factory=lambda: fake)
                self.assertTrue(res1["auto_backup_created"])
                self.assertTrue(Path(res1["auto_backup_created"]).is_file())
                self.assertEqual(res1["settings"]["polling_rate_label"], "2000Hz")

                res2 = service.mouse_apply_settings({"sleep_time_minutes": 15}, mouse_factory=lambda: fake)
                self.assertEqual(res2["auto_backup_created"], "")
                self.assertEqual([c[0] for c in fake.calls], ["backup", "polling_rate", "sleep_time"])

                dry = service.mouse_apply_settings({"polling_rate": "500Hz"}, dry_run=True, mouse_factory=lambda: fake)
                self.assertTrue(dry["dry_run"])
                self.assertEqual(fake._settings.polling_rate_label, "2000Hz")

    def test_apply_power_link_paths(self) -> None:
        fake = _FakeMouse(_fake_settings(polling_rate_raw=1, polling_rate_label="1000Hz"))
        ep = DeviceEndpoint("/dev/hidraw2", 0x24AE, 0x1462, 1, "Rapoo")
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(service, "config_root", return_value=Path(tmp)):
                with patch.object(service, "enumerate_rapoo_endpoints", return_value=[]):
                    res = service.apply_power_link(False, mouse_factory=lambda: fake)
                    self.assertEqual(res["action"], "not_connected")

                with patch.object(service, "enumerate_rapoo_endpoints", return_value=[ep]):
                    res = service.apply_power_link(False, mouse_factory=lambda: fake)
                    self.assertEqual(res["action"], "applied")
                    self.assertEqual(res["target"], "500Hz")
                    self.assertEqual(fake._settings.polling_rate_label, "500Hz")

                    res_same = service.apply_power_link(False, mouse_factory=lambda: fake)
                    self.assertEqual(res_same["action"], "unchanged")

                    service.save_power_link({"power_link_enabled": False})
                    res_off = service.apply_power_link(True, mouse_factory=lambda: fake)
                    self.assertEqual(res_off["action"], "disabled")

    def test_rapoo_mouse_validation(self) -> None:
        ep = DeviceEndpoint("/dev/hidraw2", 0x24AE, 0x1462, 1, "Rapoo")
        mouse = RapooMouse(endpoint=ep)
        mouse.write_memory = MagicMock()  # type: ignore[method-assign]
        with self.assertRaises(ValueError):
            mouse.set_dpi_stage(7)
        with self.assertRaises(ValueError):
            mouse.set_stage_dpi(0, 40)
        with self.assertRaises(ValueError):
            mouse.set_angle(45)
        with self.assertRaises(ValueError):
            mouse.set_sleep_time(0)
        with self.assertRaises(ValueError):
            mouse.set_debounce(press_ms=40)
        with self.assertRaises(ValueError):
            mouse.set_sensor_mode("frenzy", polling_rate="500Hz")


if QObject is not None:

    class _StubPeripheralsBridge(QObject):
        dataChanged = pyqtSignal()
        busyChanged = pyqtSignal()
        toastMessage = pyqtSignal(str, str)

        def __init__(self, data: dict[str, Any]) -> None:
            super().__init__()
            self._data = data

        @pyqtProperty("QVariantMap", notify=dataChanged)
        def mouseData(self) -> dict[str, Any]:
            return self._data

        @pyqtProperty(bool, notify=busyChanged)
        def busy(self) -> bool:
            return False

        @pyqtSlot()
        def refresh(self) -> None:
            pass

        @pyqtSlot(str, "QVariant")
        def applySetting(self, key: str, value: Any) -> None:
            pass

        @pyqtSlot(int, int)
        def applyStageDpi(self, stage: int, dpi: int) -> None:
            pass

        @pyqtSlot(int, int)
        def applyDebounce(self, press_ms: int, release_ms: int) -> None:
            pass

        @pyqtSlot(bool, str, str)
        def savePowerLink(self, enabled: bool, ac_rate: str, battery_rate: str) -> None:
            pass

        @pyqtSlot()
        def applyPowerLinkNow(self) -> None:
            pass

        @pyqtSlot()
        def backupNow(self) -> None:
            pass

        @pyqtSlot()
        def restoreBackup(self) -> None:
            pass


    class TestPeripheralsGui(unittest.TestCase):
        def test_peripherals_page_loads_connected_and_narrow(self) -> None:
            sample = {
                "connected": True,
                "permission_error": False,
                "error": "",
                "device": {
                    "model": "VT3 V2",
                    "vendor_id": "0x24ae",
                    "product_id": "0x1462",
                    "path": "/dev/hidraw2",
                    "mcu": "N54L15",
                    "sensor": "PAW3950U",
                    "link_mode": "2.4GHz 接收器",
                },
                "settings": {
                    "current_dpi_stage": 2,
                    "dpi_stages_x": [400, 800, 1200, 1600, 3200, 6400, 30000],
                    "polling_rate_label": "1000Hz",
                    "sensor_mode_preset": "firepower",
                    "key_scan_rate_label": "1000Hz",
                    "liftoff_index": 5,
                    "sensor_angle": 0,
                    "motion_sync": True,
                    "glass_tracking": False,
                    "linear_correction": True,
                    "ripple_correction": True,
                    "debounce_press_ms": 8,
                    "debounce_release_ms": 16,
                    "rf_protocol_label": "initial",
                    "rf_boost_enabled": False,
                    "sleep_time_minutes": 10,
                    "low_battery_light_enabled": True,
                },
                "live": {"battery_percent": 39, "rf_rssi": 40, "rf_connected": True},
                "capabilities": {
                    "polling_rates": ["125Hz", "250Hz", "500Hz", "1000Hz", "2000Hz", "4000Hz", "8000Hz"],
                    "key_scan_rates": ["1000Hz", "2000Hz", "4000Hz", "8000Hz"],
                    "sensor_modes": [{"id": "balanced", "label": "均衡"}, {"id": "firepower", "label": "火力"}],
                    "liftoff_scale": list(protocol.LOD_SCALE_LV),
                    "rf_protocols": [{"id": "turbo", "label": "Turbo"}, {"id": "initial", "label": "Initial"}],
                    "rf_boost_modes": [{"id": "adaptive", "label": "自适应"}, {"id": "maximum", "label": "最大抗干扰"}],
                },
                "power_link": {"power_link_enabled": True, "ac_polling_rate": "2000Hz", "battery_polling_rate": "500Hz"},
                "backup": {"exists": True, "path": "/tmp/backup.json", "updated_at": "2027-01-02 20:00:00"},
            }
            bridge = _StubPeripheralsBridge(sample)
            qml = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/PeripheralsPage.qml"

            with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"):
                app = QGuiApplication.instance() or QGuiApplication([])
                for width, height in ((1080, 700), (420, 380)):
                    view = QQuickView()
                    view.rootContext().setContextProperty("peripheralsBridge", bridge)
                    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
                    view.resize(width, height)
                    view.setSource(QUrl.fromLocalFile(str(qml)))
                    self.assertEqual(
                        view.status(),
                        QQuickView.Status.Ready,
                        [err.toString() for err in view.errors()],
                    )
                    view.show()
                    app.processEvents()
                    self.assertEqual(len(view.errors()), 0, [err.toString() for err in view.errors()])
                    view.close()
                    view.setSource(QUrl())


if __name__ == "__main__":
    unittest.main()
