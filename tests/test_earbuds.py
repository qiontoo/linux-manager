from __future__ import annotations

import os
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from linux_mgr.modules.earbuds import protocol, service

try:
    from PyQt6.QtCore import QObject, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtQuick import QQuickView
except ModuleNotFoundError as error:
    if not error.name.startswith("PyQt6"):
        raise
    QObject = None


class _FakeEarbudsClient:
    def __init__(self, mac: str) -> None:
        self.mac = mac
        self.mode = "cancellation"
        self.level = "dynamic"
        self.dc_enabled = True

    def __enter__(self) -> "_FakeEarbudsClient":
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def read_battery(self) -> dict[str, Any]:
        return {"global": 35, "left": 35, "right": 37, "case": 86, "charging": False}

    def read_anc(self) -> dict[str, str]:
        return {"mode": self.mode, "mode_label": protocol.ANC_MODE_LABELS_ZH[self.mode], "level": self.level, "level_label": protocol.ANC_LEVEL_LABELS_ZH.get(self.level, "")}

    def read_dual_connect(self) -> dict[str, Any]:
        return {"enabled": self.dc_enabled, "devices": [{"mac": "1D42DDC63DF8", "name": "dragon-linux", "connected": True, "preferred": True}]}

    def set_anc(self, mode: str, level: str | None = None) -> dict[str, str]:
        self.mode = mode
        if level:
            self.level = level
        return self.read_anc()


class TestEarbudsProtocolAndService(unittest.TestCase):
    def test_spp_frame_build_and_parse(self) -> None:
        raw = protocol.build_frame(protocol.CMD_BATTERY_READ, [(1, b""), (2, b""), (3, b"")])
        frame = protocol.parse_frame(raw, validate_crc=True)
        self.assertEqual(frame.command_id, protocol.CMD_BATTERY_READ)
        self.assertEqual(set(frame.parameters.keys()), {1, 2, 3})

        corrupted = bytearray(raw)
        corrupted[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            protocol.parse_frame(bytes(corrupted), validate_crc=True)

    def test_set_anc_writes_mode_before_level(self) -> None:
        client = protocol.FreeBudsClient("00:00:00:00:00:00")
        sent: list[tuple[bytes, list[tuple[int, bytes | int]]]] = []

        def fake_request(cmd: bytes, params: list[tuple[int, bytes | int]], *, expect_cmd: bytes | None = None):
            sent.append((cmd, params))
            return protocol.SppFrame(command_id=cmd, parameters={1: b"\x03\x01"})

        client.request = fake_request  # type: ignore[method-assign]
        client.set_anc("awareness")
        self.assertEqual(sent[0], (protocol.CMD_ANC_WRITE, [(1, b"\x02\xff")]))
        sent.clear()
        client.set_anc("normal")
        self.assertEqual(sent[0], (protocol.CMD_ANC_WRITE, [(1, b"\x00\x00")]))
        sent.clear()
        client.set_anc("cancellation", "ultra")
        self.assertEqual(sent[0], (protocol.CMD_ANC_WRITE, [(1, b"\x01\x02")]))

    def test_extra_earbuds_commands_byte_format(self) -> None:
        client = protocol.FreeBudsClient("00:00:00:00:00:00")
        sent: list[tuple[bytes, list[tuple[int, bytes | int]]]] = []

        def fake_request(cmd: bytes, params: list[tuple[int, bytes | int]], *, expect_cmd: bytes | None = None):
            sent.append((cmd, params))
            if cmd == protocol.CMD_WEAR_STATE_READ:
                return protocol.SppFrame(cmd, {1: b"\x01", 2: b"\x00"})
            if cmd == protocol.CMD_AUTO_PAUSE_READ:
                return protocol.SppFrame(cmd, {1: b"\x01"})
            if cmd == protocol.CMD_LOW_LATENCY:
                return protocol.SppFrame(cmd, {2: b"\x01"})
            if cmd == protocol.CMD_SOUND_QUALITY_READ:
                return protocol.SppFrame(cmd, {2: b"\x01"})
            return protocol.SppFrame(cmd, {127: b"\x00"})

        client.request = fake_request  # type: ignore[method-assign]
        self.assertEqual(client.read_wear_state(), {"left_in_ear": True, "right_in_ear": False, "in_ear": True})
        self.assertTrue(client.read_auto_pause())
        self.assertTrue(client.read_low_latency())
        self.assertEqual(client.read_sound_quality()["mode"], "quality")
        sent.clear()
        client.set_auto_pause(False)
        client.set_low_latency(True)
        client.set_sound_quality("connectivity")
        self.assertEqual(sent[0], (protocol.CMD_AUTO_PAUSE_WRITE, [(1, 0)]))
        self.assertEqual(sent[1], (protocol.CMD_LOW_LATENCY, [(1, b"\x01")]))
        self.assertEqual(sent[2], (protocol.CMD_SOUND_QUALITY_WRITE, [(1, 0)]))
        with self.assertRaises(ValueError):
            client.set_sound_quality("invalid")

    def test_earbuds_status_disconnected_and_connected(self) -> None:
        off = service.earbuds_status(
            client_factory=_FakeEarbudsClient,
            bt_info_fn=lambda _: {"name": "HUAWEI FreeBuds 6i", "paired": True, "trusted": True, "connected": False},
        )
        self.assertFalse(off["connected"])
        self.assertFalse(off["spp_ok"])

        on = service.earbuds_status(
            client_factory=_FakeEarbudsClient,
            bt_info_fn=lambda _: {"name": "HUAWEI FreeBuds 6i", "paired": True, "trusted": True, "connected": True},
        )
        self.assertTrue(on["spp_ok"])
        self.assertEqual(on["battery"]["left"], 35)
        self.assertEqual(on["anc"]["mode_label"], "降噪")
        self.assertEqual(on["dual_connect"]["devices"][0]["name"], "dragon-linux")


if QObject is not None:

    class _StubEarbudsBridge(QObject):
        dataChanged = pyqtSignal()
        busyChanged = pyqtSignal()

        def __init__(self, data: dict[str, Any]) -> None:
            super().__init__()
            self._data = data

        @pyqtProperty("QVariantMap", notify=dataChanged)
        def earbudsData(self) -> dict[str, Any]:
            return self._data

        @pyqtProperty(bool, notify=busyChanged)
        def busy(self) -> bool:
            return False

        @pyqtSlot()
        def refresh(self) -> None:
            pass

        @pyqtSlot(str)
        def setAncMode(self, mode: str) -> None:
            pass

        @pyqtSlot(str)
        def setAncLevel(self, level: str) -> None:
            pass

        @pyqtSlot(bool)
        def setDualConnectEnabled(self, enabled: bool) -> None:
            pass

        @pyqtSlot(str, bool)
        def setDualConnectDevice(self, mac_hex: str, connect: bool) -> None:
            pass

        @pyqtSlot()
        def connectBt(self) -> None:
            pass

        @pyqtSlot()
        def disconnectBt(self) -> None:
            pass

        @pyqtSlot(bool)
        def setAutoPause(self, enabled: bool) -> None:
            pass

        @pyqtSlot(bool)
        def setLowLatency(self, enabled: bool) -> None:
            pass

        @pyqtSlot(str)
        def setSoundQuality(self, mode: str) -> None:
            pass


    class TestEarbudsGui(unittest.TestCase):
        def test_earbuds_page_loads_desktop_and_narrow(self) -> None:
            bridge = _StubEarbudsBridge(
                {
                    "mac": "30:96:10:17:41:45",
                    "name": "HUAWEI FreeBuds 6i",
                    "paired": True,
                    "trusted": True,
                    "connected": True,
                    "spp_ok": True,
                    "battery": {"left": 35, "right": 37, "case": 86},
                    "anc": {"mode": "cancellation", "mode_label": "降噪", "level": "dynamic", "level_label": "动态"},
                    "wear": {"left_in_ear": True, "right_in_ear": True, "in_ear": True},
                    "auto_pause": True,
                    "low_latency": False,
                    "sound_quality": {"mode": "connectivity", "mode_label": "连接稳定优先"},
                    "quality_modes": [{"id": "connectivity", "label": "连接稳定优先"}, {"id": "quality", "label": "音质优先"}],
                    "dual_connect": {
                        "enabled": True,
                        "devices": [{"mac": "1D42DDC63DF8", "name": "dragon-linux", "connected": True}],
                    },
                    "anc_modes": [{"id": "normal", "label": "关闭"}, {"id": "cancellation", "label": "降噪"}, {"id": "awareness", "label": "透传"}],
                    "anc_levels": [{"id": "comfort", "label": "轻度"}, {"id": "normal", "label": "均衡"}, {"id": "ultra", "label": "深度"}, {"id": "dynamic", "label": "动态"}],
                }
            )
            qml = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/EarbudsPage.qml"
            with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"):
                app = QGuiApplication.instance() or QGuiApplication([])
                for width, height in ((1080, 700), (420, 380)):
                    view = QQuickView()
                    view.rootContext().setContextProperty("earbudsBridge", bridge)
                    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
                    view.resize(width, height)
                    view.setSource(QUrl.fromLocalFile(str(qml)))
                    self.assertEqual(view.status(), QQuickView.Status.Ready, [e.toString() for e in view.errors()])
                    view.show()
                    app.processEvents()
                    self.assertEqual(len(view.errors()), 0, [e.toString() for e in view.errors()])
                    view.close()
                    view.setSource(QUrl())


if __name__ == "__main__":
    unittest.main()
