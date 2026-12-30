from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

from linux_mgr.modules.power.hardware import HardwareError, execute
from linux_mgr.modules.power.rmechrevo import get_full_status


FULL_STATUS: dict[str, Any] = {
    "mode": 1,
    "turbo_sub_mode": 1,
    "custom_mode_enabled": False,
    "fan_boost": False,
    "fn_lock": False,
    "win_lock": False,
    "touchpad_disabled": False,
    "rgb_power": True,
    "rgb_r": 255,
    "rgb_g": 128,
    "rgb_b": 0,
    "rgb_brightness": 75,
    "rgb_effect_mode": 0,
    "battery_limit_mode": 2,
    "battery_info": {"capacity": 80},
    "tuning": {},
    "gpu_mode": "混合输出 (Hybrid)",
    "gpu_mode_code": "hybrid",
    "pending_gpu_mode": None,
    "dgpu_power_unknown": False,
    "driver_status": {
        "ready": True,
        "hardware_info": {"product_name": "MECHREVO JIAOLONG Series"},
    },
    "protocol_version": 2,
    "sync_warnings": [],
}


class _FakeDaemon:
    def __init__(
        self,
        handler: Callable[[dict[str, Any]], dict[str, Any]] | None,
        initial: dict[str, Any] | None = None,
    ) -> None:
        self.handler = handler
        self.initial = initial or FULL_STATUS
        self.requests: list[dict[str, Any]] = []
        self._temp = tempfile.TemporaryDirectory()
        self.socket_path = str(Path(self._temp.name) / "daemon.sock")
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> _FakeDaemon:
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(self.socket_path)
        server.listen(1)
        server.settimeout(2.0)
        self._server = server
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self) -> None:
        assert self._server is not None
        try:
            connection, _ = self._server.accept()
        except OSError:
            return
        with connection:
            connection.settimeout(2.0)
            initial = {"type": "FullStatus", "payload": self.initial}
            connection.sendall((json.dumps(initial, ensure_ascii=False) + "\n").encode("utf-8"))
            if self.handler is None:
                return
            with connection.makefile("rb") as events:
                raw = events.readline(65536)
            if not raw:
                return
            request = json.loads(raw.decode("utf-8"))
            self.requests.append(request)
            response = self.handler(request)
            connection.sendall((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._server is not None:
            self._server.close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._temp.cleanup()


def _ack(request: dict[str, Any]) -> dict[str, Any]:
    action = request["action"]
    payload = request["payload"]
    if action == "SetFanBoost":
        return {
            "type": "FanBoostChanged",
            "payload": {
                "success": True,
                "enabled": payload["enabled"],
                "message": "暴风强冷已更新",
            },
        }
    if action in ("SetRgbPower", "SetRgbBrightness", "SetRgbColor", "SetRgbEffect"):
        rgb = {
            "success": True,
            "enabled": True,
            "r": FULL_STATUS["rgb_r"],
            "g": FULL_STATUS["rgb_g"],
            "b": FULL_STATUS["rgb_b"],
            "brightness": FULL_STATUS["rgb_brightness"],
            "effect_mode": FULL_STATUS["rgb_effect_mode"],
            "message": "背光已更新",
        }
        if action == "SetRgbPower":
            rgb["enabled"] = payload["enabled"]
        elif action == "SetRgbBrightness":
            rgb["brightness"] = payload["percent"]
            rgb["enabled"] = payload["percent"] != 0
        elif action == "SetRgbColor":
            rgb["r"] = payload["r"]
            rgb["g"] = payload["g"]
            rgb["b"] = payload["b"]
            rgb["effect_mode"] = 0
        elif action == "SetRgbEffect":
            rgb["effect_mode"] = payload["effect_mode"]
        return {"type": "RgbChanged", "payload": rgb}
    if action in ("SetFnLock", "SetWinLock", "SetTouchpadDisable"):
        switch_name = {
            "SetFnLock": "fn_lock",
            "SetWinLock": "win_lock",
            "SetTouchpadDisable": "touchpad_disabled",
        }[action]
        state_key = {
            "SetFnLock": "enabled",
            "SetWinLock": "locked",
            "SetTouchpadDisable": "disabled",
        }[action]
        return {
            "type": "SwitchChanged",
            "payload": {
                "success": True,
                "switch_name": switch_name,
                "state": payload[state_key],
                "message": "硬件开关已更新",
            },
        }
    raise AssertionError(f"unexpected action: {action}")


class TestHardwareModule(unittest.TestCase):
    def test_get_full_status_exposes_v016_hardware_fields(self) -> None:
        with _FakeDaemon(None) as daemon:
            status = get_full_status(socket_path=daemon.socket_path, timeout=2.0)

        self.assertTrue(status["available"])
        self.assertEqual(status["mode"], "balanced")
        self.assertFalse(status["fan_boost"])
        self.assertFalse(status["fn_lock"])
        self.assertFalse(status["win_lock"])
        self.assertFalse(status["touchpad_disabled"])
        self.assertTrue(status["rgb_power"])
        self.assertEqual(
            (status["rgb_r"], status["rgb_g"], status["rgb_b"], status["rgb_brightness"]),
            (255, 128, 0, 75),
        )
        self.assertEqual(status["rgb_effect_mode"], 0)
        self.assertEqual(status["gpu_mode_code"], "hybrid")
        self.assertIsNone(status["pending_gpu_mode"])
        self.assertEqual(status["protocol_version"], 2)
        self.assertEqual(status["driver_status"]["ready"], True)
        self.assertEqual(status["hardware_info"]["product_name"], "MECHREVO JIAOLONG Series")
        self.assertEqual(status["sync_warnings"], [])

    def test_fan_boost_roundtrip_and_alias(self) -> None:
        for action in ("SetFanBoost", "fan_boost"):
            with self.subTest(action=action), _FakeDaemon(_ack) as daemon:
                message = execute(action, {"enabled": True}, socket_path=daemon.socket_path)
                self.assertEqual(message, "暴风强冷已开启")
                self.assertEqual(
                    daemon.requests,
                    [{"action": "SetFanBoost", "payload": {"enabled": True}}],
                )

    def test_rgb_actions_roundtrip(self) -> None:
        cases = [
            ("SetRgbPower", {"enabled": True}, "键盘背光已开启"),
            ("SetRgbBrightness", {"percent": 75}, "键盘亮度已设为 75%"),
            ("SetRgbColor", {"r": 0, "g": 128, "b": 255}, "键盘颜色已设为 #0080FF"),
            ("SetRgbEffect", {"effect_mode": 2}, "键盘灯效已设为呼吸"),
        ]
        for action, payload, expected in cases:
            with self.subTest(action=action), _FakeDaemon(_ack) as daemon:
                message = execute(action, payload, socket_path=daemon.socket_path)
                self.assertEqual(message, expected)
                self.assertEqual(daemon.requests[0]["action"], action)
                self.assertEqual(daemon.requests[0]["payload"], payload)

    def test_key_and_touchpad_actions_roundtrip(self) -> None:
        cases = [
            ("SetFnLock", {"enabled": True}, "Fn 键翻转已开启"),
            ("SetWinLock", {"locked": True}, "Win 键已锁定"),
            ("SetTouchpadDisable", {"disabled": True}, "触控板已禁用"),
        ]
        for action, payload, expected in cases:
            with self.subTest(action=action), _FakeDaemon(_ack) as daemon:
                message = execute(action, payload, socket_path=daemon.socket_path)
                self.assertEqual(message, expected)
                self.assertEqual(daemon.requests[0]["action"], action)
                self.assertEqual(daemon.requests[0]["payload"], payload)

    def test_mux_switch_to_next_boot(self) -> None:
        def handler(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "type": "GpuModeResult",
                "payload": {
                    "success": True,
                    "current_mode": "混合输出 (Hybrid)",
                    "gpu_mode_code": "hybrid",
                    "pending_gpu_mode": "独显直连 (dGPU Only)",
                    "message": "成功修改显卡模式",
                },
            }

        with _FakeDaemon(handler, FULL_STATUS) as daemon:
            message = execute(
                "SwitchGpuMode", {"to_direct": True}, socket_path=daemon.socket_path
            )
            self.assertIn("独显直连", message)
            self.assertIn("重启后生效", message)
            self.assertEqual(
                daemon.requests,
                [{"action": "SwitchGpuMode", "payload": {"to_direct": True}}],
            )

    def test_mux_cancel_restores_current_mode(self) -> None:
        initial = dict(FULL_STATUS, pending_gpu_mode="独显直连 (dGPU Only)")

        def handler(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "type": "GpuModeResult",
                "payload": {
                    "success": True,
                    "current_mode": "混合输出 (Hybrid)",
                    "gpu_mode_code": "hybrid",
                    "pending_gpu_mode": None,
                    "message": "当前已是 混合输出 (Hybrid)，无需改动",
                },
            }

        with _FakeDaemon(handler, initial) as daemon:
            message = execute(
                "SwitchGpuMode", {"to_direct": False}, socket_path=daemon.socket_path
            )
            self.assertIn("已取消", message)
            self.assertIn("混合输出", message)
            self.assertEqual(
                daemon.requests,
                [{"action": "SwitchGpuMode", "payload": {"to_direct": False}}],
            )

    def test_mux_readback_mismatch_raises(self) -> None:
        def handler(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "type": "GpuModeResult",
                "payload": {
                    "success": True,
                    "current_mode": "混合输出 (Hybrid)",
                    "gpu_mode_code": "hybrid",
                    "pending_gpu_mode": "混合输出 (Hybrid)",
                },
            }

        with _FakeDaemon(handler, FULL_STATUS) as daemon:
            with self.assertRaisesRegex(HardwareError, "不一致"):
                execute("SwitchGpuMode", {"to_direct": True}, socket_path=daemon.socket_path)

    def test_daemon_error_and_mismatched_ack_raise(self) -> None:
        def error_handler(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "type": "Error",
                "payload": {"action": request["action"], "message": "当前硬件不支持该操作"},
            }

        with _FakeDaemon(error_handler) as daemon:
            with self.assertRaisesRegex(HardwareError, "当前硬件不支持"):
                execute("SetFanBoost", {"enabled": True}, socket_path=daemon.socket_path)

        def rejected_handler(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "type": "FanBoostChanged",
                "payload": {"success": False, "message": "驱动拒绝写入"},
            }

        with _FakeDaemon(rejected_handler) as daemon:
            with self.assertRaisesRegex(HardwareError, "驱动拒绝写入"):
                execute("SetFanBoost", {"enabled": True}, socket_path=daemon.socket_path)

        def mismatch_handler(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "type": "SwitchChanged",
                "payload": {
                    "success": True,
                    "switch_name": "win_lock",
                    "state": False,
                    "message": "硬件开关已更新",
                },
            }

        with _FakeDaemon(mismatch_handler) as daemon:
            with self.assertRaisesRegex(HardwareError, "不一致"):
                execute("SetWinLock", {"locked": True}, socket_path=daemon.socket_path)

    def test_invalid_payloads_and_unknown_actions_raise_before_io(self) -> None:
        missing_socket = "/tmp/linux-manager-missing-rmechrevo.sock"
        cases = [
            ("SetFanBoost", {"enabled": "yes"}),
            ("SetRgbBrightness", {"percent": 101}),
            ("SetRgbColor", {"r": 0, "g": 0, "b": 256}),
            ("SetRgbEffect", {"effect_mode": 3}),
            ("SetFnLock", {"enabled": 1}),
            ("SetWinLock", {}),
            ("SetTouchpadDisable", {"disabled": None}),
            ("SwitchGpuMode", {"to_direct": "yes"}),
            ("SetDgpuRuntimePower", {"power_on": False}),
            ("SetCustomTuning", {"config": {}}),
        ]
        for action, payload in cases:
            with self.subTest(action=action):
                with self.assertRaises(ValueError):
                    execute(action, payload, socket_path=missing_socket)

        with self.assertRaises(ValueError):
            execute("SetFanBoost", ["enabled"], socket_path=missing_socket)
        with self.assertRaises(ValueError):
            execute("", {}, socket_path=missing_socket)

    def test_dgpu_runtime_power_prechecks_and_roundtrip(self) -> None:
        def power_off_handler(request: dict[str, Any]) -> dict[str, Any]:
            self.assertTrue(request.get("request_id"))
            return {
                "type": "GpuModeResult",
                "request_id": request["request_id"],
                "payload": {
                    "success": True,
                    "gpu_mode_code": "integrated_only",
                    "dgpu_power_unknown": False,
                    "message": "独显已断开运行时供电",
                },
            }

        with _FakeDaemon(power_off_handler, FULL_STATUS) as daemon, patch(
            "linux_mgr.modules.power.sensors.read_dgpu_processes",
            return_value=[{"pid": 1001, "name": "steam"}],
        ):
            with self.assertRaisesRegex(HardwareError, "占用独显"):
                execute(
                    "SetDgpuRuntimePower",
                    {"power_on": False, "confirmed": True},
                    socket_path=daemon.socket_path,
                )
            self.assertEqual(daemon.requests, [])

        pending_status = dict(FULL_STATUS, pending_gpu_mode="独显直连 (dGPU Only)")
        with _FakeDaemon(power_off_handler, pending_status) as daemon, patch(
            "linux_mgr.modules.power.sensors.read_dgpu_processes", return_value=[]
        ):
            with self.assertRaisesRegex(HardwareError, "混合输出"):
                execute(
                    "SetDgpuRuntimePower",
                    {"power_on": False, "confirmed": True},
                    socket_path=daemon.socket_path,
                )
            self.assertEqual(daemon.requests, [])

        with _FakeDaemon(power_off_handler, FULL_STATUS) as daemon, patch(
            "linux_mgr.modules.power.sensors.read_dgpu_processes", return_value=[]
        ):
            msg = execute(
                "SetDgpuRuntimePower",
                {"power_on": False, "confirmed": True},
                socket_path=daemon.socket_path,
            )
            self.assertEqual(msg, "独显已断开运行时供电")
            self.assertEqual(daemon.requests[0]["payload"], {"power_on": False})

        def power_on_handler(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "type": "GpuModeResult",
                "request_id": request["request_id"],
                "payload": {
                    "success": True,
                    "gpu_mode_code": "hybrid",
                    "dgpu_power_unknown": False,
                    "message": "独显已恢复供电",
                },
            }

        integrated = dict(FULL_STATUS, gpu_mode_code="integrated_only")
        with _FakeDaemon(power_on_handler, integrated) as daemon:
            msg = execute(
                "SetDgpuRuntimePower",
                {"power_on": True, "confirmed": True},
                socket_path=daemon.socket_path,
            )
            self.assertEqual(msg, "独显已恢复供电")

    def test_install_drivers_and_exit_restore_roundtrip(self) -> None:
        missing_socket = "/tmp/linux-manager-missing-rmechrevo.sock"
        with self.assertRaises(ValueError):
            execute("InstallDrivers", {}, socket_path=missing_socket)
        with self.assertRaises(ValueError):
            execute("ExitAndRestoreHardware", {"confirmed": False}, socket_path=missing_socket)

        def install_ok(request: dict[str, Any]) -> dict[str, Any]:
            self.assertTrue(request.get("request_id"))
            return {
                "type": "DriverInstallResult",
                "request_id": request["request_id"],
                "payload": {"success": True, "message": "驱动已安装并加载"},
            }

        with _FakeDaemon(install_ok, FULL_STATUS) as daemon:
            msg = execute(
                "InstallDrivers", {"confirmed": True}, socket_path=daemon.socket_path
            )
            self.assertEqual(msg, "驱动已安装并加载")

        def install_fail(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "type": "DriverInstallResult",
                "request_id": request["request_id"],
                "payload": {"success": False, "message": "DKMS 编译失败"},
            }

        with _FakeDaemon(install_fail, FULL_STATUS) as daemon:
            with self.assertRaisesRegex(HardwareError, "DKMS 编译失败"):
                execute("InstallDrivers", {"confirmed": True}, socket_path=daemon.socket_path)

        def shutdown_ok(request: dict[str, Any]) -> dict[str, Any]:
            self.assertTrue(request.get("request_id"))
            return {
                "type": "ShutdownAck",
                "request_id": request["request_id"],
                "payload": {"success": True, "message": "已还原硬件并准备退出"},
            }

        with _FakeDaemon(shutdown_ok, FULL_STATUS) as daemon:
            msg = execute(
                "ExitAndRestoreHardware", {"confirmed": True}, socket_path=daemon.socket_path
            )
            self.assertEqual(msg, "已还原硬件并准备退出")


try:
    from PyQt6.QtCore import QObject, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtQuick import QQuickView
except ModuleNotFoundError as error:
    if not error.name.startswith("PyQt6"):
        raise
    QObject = None


if QObject is not None:

    class _StubManagerBridge(QObject):
        powerChanged = pyqtSignal()

        def __init__(self, data: dict[str, Any]) -> None:
            super().__init__()
            self._data = data
            self.calls: list[tuple[str, dict[str, Any]]] = []

        @pyqtProperty("QVariantMap", notify=powerChanged)
        def powerData(self) -> dict[str, Any]:
            return self._data

        @pyqtSlot()
        def refreshPower(self) -> None:
            pass

        @pyqtSlot(str, "QVariantMap")
        def hardwareAction(self, action: str, payload: dict[str, Any]) -> None:
            self.calls.append((action, dict(payload)))


    class TestHardwareQml(unittest.TestCase):
        def test_hardware_page_loads_desktop_and_narrow(self) -> None:
            sample = {
                "rmechrevo": {
                    "available": True,
                    "protocol_version": 2,
                    "fan_boost": False,
                    "fn_lock": False,
                    "win_lock": False,
                    "touchpad_disabled": False,
                    "rgb_power": True,
                    "rgb_r": 255,
                    "rgb_g": 128,
                    "rgb_b": 0,
                    "rgb_brightness": 75,
                    "rgb_effect_mode": 0,
                    "gpu_mode": "混合输出 (Hybrid)",
                    "gpu_mode_code": "hybrid",
                    "pending_gpu_mode": "独显直连 (dGPU Only)",
                    "driver_status": {"ready": True},
                    "sync_warnings": [],
                    "hardware_info": {"product_name": "MECHREVO JIAOLONG Series"},
                },
                "hardware": {"product_name": "MECHREVO JIAOLONG Series"},
            }
            bridge = _StubManagerBridge(sample)
            qml = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/HardwarePage.qml"

            with patch.dict(
                os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"
            ):
                app = QGuiApplication.instance() or QGuiApplication([])
                for width, height in ((1080, 700), (420, 380)):
                    view = QQuickView()
                    view.rootContext().setContextProperty("managerBridge", bridge)
                    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
                    view.resize(width, height)
                    view.setSource(QUrl.fromLocalFile(str(qml)))
                    self.assertEqual(
                        view.status(),
                        QQuickView.Status.Ready,
                        [error.toString() for error in view.errors()],
                    )
                    view.show()
                    app.processEvents()
                    self.assertEqual(len(view.errors()), 0, [error.toString() for error in view.errors()])
                    view.close()
                    view.setSource(QUrl())

            self.assertNotIn("SwitchGpuMode", qml.read_text(encoding="utf-8"))
            source = qml.with_name("MuxCard.qml").read_text(encoding="utf-8")
            self.assertIn('managerBridge.hardwareAction("SwitchGpuMode"', source)
            self.assertIn("确认取消 MUX 待重启切换", source)
            self.assertIn("必须重启电脑后才生效", source)
            self.assertIn("（当前推荐）", source)
            self.assertIn("muxButtonHighlighted", source)


if __name__ == "__main__":
    unittest.main()
