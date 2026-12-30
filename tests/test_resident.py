from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

from linux_mgr.ui import resident as resident_mod

try:
    from PyQt6.QtCore import QObject, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtQuick import QQuickView
    from linux_mgr.ui.app import SingleInstanceGuard
except ModuleNotFoundError as error:
    if not error.name.startswith("PyQt6"):
        raise
    QObject = None


class TestResidentPureLogic(unittest.TestCase):
    def test_startup_state_and_transitions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            desktop = Path(tmp) / "linux-manager.desktop"
            self.assertEqual(resident_mod.startup_state(desktop), "off")

            resident_mod.startup("tray", desktop)
            self.assertEqual(resident_mod.startup_state(desktop), "tray")
            text = desktop.read_text(encoding="utf-8")
            self.assertIn(" gui --tray", text)
            self.assertIn(resident_mod.MARK, text)

            resident_mod.startup("window", desktop)
            self.assertEqual(resident_mod.startup_state(desktop), "window")
            self.assertNotIn(" gui --tray", desktop.read_text(encoding="utf-8"))

            resident_mod.startup("off", desktop)
            self.assertFalse(desktop.exists())
            self.assertEqual(resident_mod.startup_state(desktop), "off")

    def test_startup_protects_external_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            desktop = Path(tmp) / "linux-manager.desktop"
            desktop.write_text("[Desktop Entry]\nName=Custom\nExec=foo\n", encoding="utf-8")
            self.assertEqual(resident_mod.startup_state(desktop), "external")
            with self.assertRaises(ValueError):
                resident_mod.startup("tray", desktop)
            with self.assertRaises(ValueError):
                resident_mod.startup("off", desktop)
            self.assertTrue(desktop.exists())

            with self.assertRaises(ValueError):
                resident_mod.startup("invalid", Path(tmp) / "other.desktop")

    def test_recommendation_matrix(self) -> None:
        cases = [
            ({"gpu_mode_code": "hybrid", "mode": 1}, True, "direct"),
            ({"gpu_mode_code": "hybrid", "mode": 0}, True, "direct"),
            ({"gpu_mode_code": "hybrid", "mode": 3}, True, "direct"),
            ({"gpu_mode_code": "hybrid", "mode": 2}, True, None),
            ({"gpu_mode_code": "hybrid", "mode": 1}, False, None),
            ({"gpu_mode_code": "direct", "mode": 1}, True, None),
            ({"gpu_mode_code": "direct", "mode": 2}, True, "hybrid"),
            ({"gpu_mode_code": "direct", "mode": 1}, False, "hybrid"),
            ({"gpu_mode_code": "hybrid", "mode": 1, "pending_gpu_mode": "direct"}, True, None),
            ({"gpu_mode_code": "hybrid", "mode": 1, "dgpu_power_unknown": True}, True, None),
            ({"gpu_mode_code": "integrated_only", "mode": 1}, True, None),
            ({"gpu_mode_code": "hybrid", "mode": 1}, None, None),
            ({"gpu_mode_code": "hybrid", "mode": 9}, True, None),
        ]
        for status, ac, expected in cases:
            with self.subTest(status=status, ac=ac):
                self.assertEqual(resident_mod.recommendation(status, ac), expected)

    def test_rules_validation_rejects_bool_as_int_and_int_as_bool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp)
            with patch.object(resident_mod, "config_root", return_value=cfg_dir):
                self.assertEqual(
                    resident_mod.rules(),
                    {"plugged": -1, "unplugged": -1, "smart": True},
                )

                (cfg_dir / "resident.json").write_text(
                    json.dumps({"plugged": 1, "unplugged": 2, "smart": False}),
                    encoding="utf-8",
                )
                self.assertEqual(
                    resident_mod.rules(),
                    {"plugged": 1, "unplugged": 2, "smart": False},
                )

                (cfg_dir / "resident.json").write_text(
                    json.dumps({"plugged": True, "unplugged": False, "smart": 1}),
                    encoding="utf-8",
                )
                self.assertEqual(
                    resident_mod.rules(),
                    {"plugged": -1, "unplugged": -1, "smart": True},
                )

                (cfg_dir / "resident.json").write_text(
                    json.dumps({"plugged": 4, "unplugged": -2, "smart": "yes"}),
                    encoding="utf-8",
                )
                self.assertEqual(
                    resident_mod.rules(),
                    {"plugged": -1, "unplugged": -1, "smart": True},
                )


if QObject is not None:

    class _StubBridge(QObject):
        powerChanged = pyqtSignal()

        def __init__(self, data: dict[str, Any]) -> None:
            super().__init__()
            self._data = data

        @pyqtProperty("QVariantMap", notify=powerChanged)
        def powerData(self) -> dict[str, Any]:
            return self._data

        @pyqtSlot()
        def refreshPower(self) -> None:
            pass

        @pyqtSlot(str, "QVariantMap")
        def hardwareAction(self, action: str, payload: dict[str, Any]) -> None:
            pass


    class _StubResident(QObject):
        changed = pyqtSignal()
        historyChanged = pyqtSignal()

        def __init__(self) -> None:
            super().__init__()
            self._settings = {
                "plugged": 1,
                "unplugged": 2,
                "smart": True,
                "startup": "tray",
                "suggested": "direct",
            }
            self._history = ["01:00:00  自动模式 · 均衡"]
            self.configured: list[tuple[str, str]] = []

        @pyqtProperty("QVariantMap", notify=changed)
        def settings(self) -> dict[str, Any]:
            return self._settings

        @pyqtProperty("QStringList", notify=historyChanged)
        def history(self) -> list[str]:
            return self._history

        @pyqtSlot(str, str)
        def configure(self, key: str, value: str) -> None:
            self.configured.append((key, value))


    class TestResidentGuiAndIpc(unittest.TestCase):
        def test_single_instance_ping_vs_activate(self) -> None:
            server_name = f"linux-mgr-ping-{uuid.uuid4().hex}"
            activated: list[bool] = []

            with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
                app = QGuiApplication.instance() or QGuiApplication([])
                primary = SingleInstanceGuard(server_name=server_name)
                secondary = SingleInstanceGuard(server_name=server_name)
                try:
                    self.assertTrue(
                        primary.start_server(lambda: activated.append(True), parent=app)
                    )
                    self.assertTrue(secondary.try_activate_existing(timeout_ms=250, hidden=True))
                    app.processEvents()
                    self.assertEqual(activated, [])

                    self.assertTrue(secondary.try_activate_existing(timeout_ms=250, hidden=False))
                    app.processEvents()
                    self.assertEqual(activated, [True])
                finally:
                    primary.close()

        def test_resident_page_loads_desktop_and_narrow(self) -> None:
            sample = {
                "rmechrevo": {
                    "available": True,
                    "driver_status": {
                        "acpi_call_loaded": True,
                        "acpi_call_installed": True,
                        "uniwill_loaded": True,
                        "hotkey_ready": True,
                        "hotkey_name": "Uniwill WMI",
                        "hotkey_device": "/dev/input/event10",
                        "message": "驱动已就绪",
                    },
                    "hardware_info": {
                        "product_name": "MECHREVO JIAOLONG Series",
                        "board_name": "X6xR55xK",
                        "bios_version": "N.1.00",
                        "ec_version": "1.00",
                        "kernel_version": "7.0.0",
                        "cpu_model": "AMD Ryzen 9 8945HX",
                        "gpu_model": "RTX 5070 Ti",
                    },
                    "battery_info": {
                        "capacity": 80,
                        "status": "Charging",
                        "limit_down": 60,
                        "limit_up": 80,
                        "charge_full_mah": 4800,
                        "charge_design_mah": 5000,
                        "health_percent": 96,
                        "cycle_count": 12,
                        "voltage": 16.4,
                        "current_ma": 500,
                        "power_w": 8.2,
                        "charge_now_mah": 3840,
                        "hardware_status_msg": "充电保护生效中",
                    },
                    "sync_warnings": [],
                }
            }
            bridge = _StubBridge(sample)
            stub_resident = _StubResident()
            qml = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/ResidentPage.qml"

            with patch.dict(
                os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"
            ):
                app = QGuiApplication.instance() or QGuiApplication([])
                for width, height in ((1080, 700), (420, 380)):
                    view = QQuickView()
                    view.rootContext().setContextProperty("managerBridge", bridge)
                    view.rootContext().setContextProperty("resident", stub_resident)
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
                    self.assertEqual(
                        len(view.errors()), 0, [err.toString() for err in view.errors()]
                    )
                    view.close()
                    view.setSource(QUrl())

        def test_resident_ipc_and_automation_in_isolated_qapplication(self) -> None:
            src_dir = str(Path(__file__).resolve().parents[1] / "src")
            script = textwrap.dedent(
                """
                import json, os, tempfile, time
                from pathlib import Path
                from unittest.mock import patch
                from PyQt6.QtCore import QObject, pyqtSignal
                from PyQt6.QtGui import QIcon
                from PyQt6.QtNetwork import QLocalServer
                from PyQt6.QtWidgets import QApplication
                from linux_mgr.ui import resident as mod

                class FakeBridge(QObject):
                    toastMessage = pyqtSignal(str, str)
                    def __init__(self):
                        super().__init__()
                        self.foreground = False
                    @property
                    def is_foreground(self):
                        return self.foreground
                    def setChassisMode(self, name):
                        pass
                    def hardwareAction(self, action, payload):
                        pass

                app = QApplication([])
                with tempfile.TemporaryDirectory() as tmp:
                    cfg_dir = Path(tmp)
                    (cfg_dir / "resident.json").write_text(
                        json.dumps({"plugged": 1, "unplugged": 2, "smart": True}),
                        encoding="utf-8",
                    )
                    sock_path = str(cfg_dir / "daemon.sock")
                    server = QLocalServer()
                    assert server.listen(sock_path)
                    received = []
                    clients = []

                    def on_conn():
                        c = server.nextPendingConnection()
                        clients.append(c)
                        c.write((json.dumps({
                            "type": "FullStatus",
                            "payload": {"mode": 2, "fan_boost": False, "gpu_mode_code": "hybrid"},
                        }) + "\\n").encode())
                        c.flush()
                        def on_read():
                            while c.canReadLine():
                                req = json.loads(bytes(c.readLine()))
                                received.append(req)
                                c.write((json.dumps({
                                    "type": "ModeChanged",
                                    "request_id": req.get("request_id"),
                                    "payload": {"success": True, "mode": req["payload"]["mode"]},
                                }) + "\\n").encode())
                                c.flush()
                        c.readyRead.connect(on_read)

                    server.newConnection.connect(on_conn)
                    bridge = FakeBridge()
                    notified = []
                    tray_msgs = []
                    shown_tabs = []

                    with patch.object(mod, "config_root", return_value=cfg_dir), \\
                         patch.object(mod, "load_config", return_value={"power": {"rmechrevo_socket": sock_path}}), \\
                         patch.object(mod, "read_mains_online", return_value=True), \\
                         patch.object(mod.Resident, "MUX_DELAY_MS", 50), \\
                         patch.object(mod.Resident, "notify_mux", lambda self, want, retries=0: notified.append((want, retries))):
                        res = mod.Resident(app, QIcon(), bridge, lambda tab=None: shown_tabs.append(tab))
                        res.tray.showMessage = lambda *args: tray_msgs.append(args)
                        try:
                            deadline = time.monotonic() + 3.0
                            while time.monotonic() < deadline and not res.state:
                                app.processEvents()
                                time.sleep(0.02)
                            assert res.state.get("mode") == 2, res.state

                            # Second tick stabilizes AC=True and dispatches SetAutomaticMode -> mode 1
                            res.tick()
                            deadline = time.monotonic() + 3.0
                            while time.monotonic() < deadline and not received:
                                app.processEvents()
                                time.sleep(0.02)
                            assert received and received[0]["action"] == "SetAutomaticMode", received
                            assert received[0]["payload"] == {"mode": 1}, received

                            deadline = time.monotonic() + 3.0
                            while time.monotonic() < deadline and res.pending is not None:
                                app.processEvents()
                                time.sleep(0.02)
                            assert res.state.get("mode") == 1, res.state
                            assert any("自动模式 · 均衡" in r for r in res.history), res.history

                            # Next tick evaluates smart MUX recommendation (AC + mode 1 + hybrid -> direct)
                            res.tick()
                            assert res.suggested == "direct", res.suggested
                            assert notified == [], notified
                            deadline = time.monotonic() + 1.0
                            while time.monotonic() < deadline and not notified:
                                app.processEvents()
                                time.sleep(0.02)
                            assert notified == [("direct", 2)], notified
                            assert any("建议切换至独显直连" in r for r in res.history), res.history

                            # ActionInvoked: open -> show('Gpu'), later -> schedule 15 min reminder
                            res.notice_id = 42
                            res.notice_want = "direct"
                            res.on_notice_action(42, "open")
                            assert shown_tabs == ["Gpu"], shown_tabs
                            assert res.notice_id == 0

                            res.notice_id = 43
                            res.notice_want = "direct"
                            res.on_notice_action(43, "later")
                            assert res.mux_timer.isActive()
                            assert res.mux_target == "direct"
                            res.mux_timer.stop()

                            res.notice_id = 44
                            res.notice_want = "direct"
                            res.on_notice_closed(44, 1)
                            assert res.notice_id == 0 and res.notice_want is None

                            # FanBoostChanged + physical hotkey ModeChanged + Error hotkey
                            c = clients[0]
                            c.write((json.dumps({"type": "FanBoostChanged", "payload": {"enabled": True}}) + "\\n").encode())
                            c.write((json.dumps({"type": "ModeChanged", "payload": {"mode": 0, "source": "物理按键", "mode_name": "狂暴"}}) + "\\n").encode())
                            c.write((json.dumps({"type": "Error", "payload": {"action": "Hotkey", "message": "热键失败"}}) + "\\n").encode())
                            c.flush()
                            deadline = time.monotonic() + 2.0
                            while time.monotonic() < deadline and res.state.get("mode") != 0:
                                app.processEvents()
                                time.sleep(0.02)
                            app.processEvents()
                            assert res.state.get("fan_boost") is True
                            assert any("机身按键" in r for r in res.history), res.history
                            assert any("热键失败" in r for r in res.history), res.history
                            assert len(tray_msgs) >= 1, tray_msgs

                            # When foregrounded, error log should not emit tray balloon
                            before = len(tray_msgs)
                            bridge.foreground = True
                            res.log("error", "前台错误")
                            assert len(tray_msgs) == before
                        finally:
                            res.stop()
                            server.close()
                """
            )
            env = dict(os.environ, PYTHONPATH=src_dir, QT_QPA_PLATFORM="offscreen")
            result = subprocess.run(
                [sys.executable, "-c", script],
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(
                result.returncode,
                0,
                f"stdout={result.stdout}\nstderr={result.stderr}",
            )


if __name__ == "__main__":
    unittest.main()
