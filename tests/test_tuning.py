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

from linux_mgr.modules.power.tuning import (
    TuningError,
    automatic_fan_curve,
    config_differences,
    default_tuning_config,
    execute,
    fan_steps,
    list_presets,
    validate_tuning,
)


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
    "rgb_g": 255,
    "rgb_b": 255,
    "rgb_brightness": 100,
    "rgb_effect_mode": 0,
    "battery_limit_mode": 1,
    "battery_info": {"capacity": 80},
    "tuning": default_tuning_config(),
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
        handler: Callable[[dict[str, Any]], list[dict[str, Any]] | dict[str, Any]] | None,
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
            result = self.handler(request)
            replies = result if isinstance(result, list) else [result]
            for item in replies:
                connection.sendall((json.dumps(item, ensure_ascii=False) + "\n").encode("utf-8"))

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._server is not None:
            self._server.close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._temp.cleanup()


class TestTuningValidation(unittest.TestCase):
    def test_automatic_fan_curve_matches_upstream_rust(self) -> None:
        self.assertEqual(
            automatic_fan_curve(80),
            [48, 56, 64, 80, 88, 96, 112, 128, 144, 160],
        )
        self.assertEqual(automatic_fan_curve(20)[0], 30)
        self.assertEqual(automatic_fan_curve(20)[9], 40)
        self.assertEqual(automatic_fan_curve(75)[1], 53)

    def test_manual_fan_curve_validation(self) -> None:
        valid = [30, 45, 50, 58, 80, 87, 90, 100, 120, 160]
        self.assertEqual(fan_steps(80, valid), valid)

        with self.assertRaises(ValueError):
            fan_steps(65, valid)

        non_monotonic = list(valid)
        non_monotonic[4] = 40
        with self.assertRaises(ValueError):
            fan_steps(80, non_monotonic)

        below_min = list(valid)
        below_min[0] = 29
        with self.assertRaises(ValueError):
            fan_steps(80, below_min)

        with self.assertRaises(ValueError):
            fan_steps(80, valid[:9])

    def test_validate_tuning_bounds_and_unlock_gate(self) -> None:
        base = default_tuning_config()
        normalized = validate_tuning(base, unlock_high_pl1=False)
        self.assertNotIn("fan_left_curve", normalized)
        self.assertNotIn("fan_right_curve", normalized)

        high_pl1 = dict(base, cpu_pl1=130, cpu_pl2=140, cpu_pl4=200)
        with self.assertRaisesRegex(ValueError, "120 W"):
            validate_tuning(high_pl1, unlock_high_pl1=False)
        self.assertEqual(validate_tuning(high_pl1, unlock_high_pl1=True)["cpu_pl1"], 130)

        invalid_cases = [
            dict(base, cpu_pl1=34),
            dict(base, cpu_pl1=141, cpu_pl2=141),
            dict(base, cpu_pl1=120, cpu_pl2=100),
            dict(base, cpu_pl2=140, cpu_pl4=130),
            dict(base, cpu_pl4=216),
            dict(base, gpu_dynamic_boost=-1),
            dict(base, gpu_dynamic_boost=26),
            dict(base, gpu_core_offset=-501),
            dict(base, gpu_core_offset=501),
            dict(base, gpu_mem_offset=-1001),
            dict(base, gpu_mem_offset=1501),
            dict(base, fan_left_duty=19),
            dict(base, fan_right_duty=101),
            dict(base, cpu_pl1=80.5),
            dict(base, cpu_pl1=True),
        ]
        for bad_cfg in invalid_cases:
            with self.subTest(bad_cfg=bad_cfg):
                with self.assertRaises(ValueError):
                    validate_tuning(bad_cfg, unlock_high_pl1=True)

    def test_config_differences_treats_omitted_and_none_curve_equal(self) -> None:
        first = default_tuning_config()
        second = dict(first, fan_left_curve=None, fan_right_curve=None)
        self.assertEqual(config_differences(first, second), [])
        third = dict(first, fan_left_curve=automatic_fan_curve(80))
        self.assertEqual(config_differences(first, third), ["fan_left_curve"])


class TestTuningIpc(unittest.TestCase):
    def test_set_custom_mode_enable_and_disable(self) -> None:
        def enable_handler(request: dict[str, Any]) -> dict[str, Any]:
            self.assertEqual(request["action"], "SetCustomMode")
            self.assertEqual(request["payload"], {"enabled": True})
            self.assertIn("request_id", request)
            return {
                "request_id": request["request_id"],
                "type": "ModeChanged",
                "payload": {
                    "success": True,
                    "mode": 3,
                    "mode_name": "自定义模式 (Custom)",
                    "turbo_sub_mode": 1,
                    "fan_boost": False,
                    "source": "桌面控制台面板",
                    "result": "自定义调优参数已生效 (GPU 频率偏移已缓存)",
                },
            }

        with _FakeDaemon(enable_handler) as daemon:
            msg = execute(
                "tuning_set_custom_mode",
                {"enabled": True},
                socket_path=daemon.socket_path,
            )
            self.assertIn("自定义模式已开启", msg)
            self.assertIn("X11 / Coolbits", msg)

        def disable_handler(request: dict[str, Any]) -> dict[str, Any]:
            self.assertEqual(request["payload"], {"enabled": False})
            return {
                "request_id": request["request_id"],
                "type": "ModeChanged",
                "payload": {
                    "success": True,
                    "mode": 1,
                    "mode_name": "均衡模式 (Balanced)",
                    "source": "桌面控制台面板",
                    "result": "ok",
                },
            }

        with _FakeDaemon(disable_handler) as daemon:
            msg = execute(
                "tuning_set_custom_mode",
                {"enabled": False},
                socket_path=daemon.socket_path,
            )
            self.assertIn("已关闭", msg)
            self.assertIn("均衡模式", msg)

    def test_set_custom_mode_readback_mismatch_raises(self) -> None:
        def bad_handler(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "request_id": request["request_id"],
                "type": "ModeChanged",
                "payload": {"success": True, "mode": 1, "mode_name": "均衡模式"},
            }

        with _FakeDaemon(bad_handler) as daemon:
            with self.assertRaisesRegex(TuningError, "未确认开启"):
                execute(
                    "tuning_set_custom_mode",
                    {"enabled": True},
                    socket_path=daemon.socket_path,
                )

    def test_turbo_sub_mode_and_silent_alias(self) -> None:
        turbo_status = dict(FULL_STATUS, mode=0, turbo_sub_mode=1)

        def handler(request: dict[str, Any]) -> dict[str, Any]:
            self.assertEqual(request["action"], "SetTurboSubMode")
            return {
                "request_id": request["request_id"],
                "type": "TurboSubModeChanged",
                "payload": {
                    "success": True,
                    "sub_mode": request["payload"]["sub_mode"],
                    "message": "ok",
                },
            }

        with _FakeDaemon(handler, turbo_status) as daemon:
            msg = execute(
                "tuning_set_turbo_sub_mode",
                {"sub_mode": 0},
                socket_path=daemon.socket_path,
            )
            self.assertIn("静音狂暴", msg)
            self.assertEqual(daemon.requests[0]["payload"], {"sub_mode": 0})

        with _FakeDaemon(handler, turbo_status) as daemon:
            msg = execute(
                "tuning_set_silent_turbo",
                {"enabled": False},
                socket_path=daemon.socket_path,
            )
            self.assertIn("高能满血", msg)
            self.assertEqual(daemon.requests[0]["payload"], {"sub_mode": 1})

    def test_turbo_sub_mode_daemon_error_and_mismatch(self) -> None:
        def error_handler(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "request_id": request["request_id"],
                "type": "Error",
                "payload": {"action": "SetTurboSubMode", "message": "仅狂暴模式可调整子模式"},
            }

        with _FakeDaemon(error_handler) as daemon:
            with self.assertRaisesRegex(TuningError, "仅狂暴模式"):
                execute(
                    "tuning_set_turbo_sub_mode",
                    {"sub_mode": 0},
                    socket_path=daemon.socket_path,
                )

        def mismatch_handler(request: dict[str, Any]) -> dict[str, Any]:
            return {
                "request_id": request["request_id"],
                "type": "TurboSubModeChanged",
                "payload": {"success": True, "sub_mode": 1, "message": "ok"},
            }

        with _FakeDaemon(mismatch_handler) as daemon:
            with self.assertRaisesRegex(TuningError, "不一致"):
                execute(
                    "tuning_set_turbo_sub_mode",
                    {"sub_mode": 0},
                    socket_path=daemon.socket_path,
                )

    def test_tuning_apply_handles_broadcast_and_manual_curves(self) -> None:
        left_curve = [36, 48, 60, 74, 88, 102, 118, 134, 152, 170]
        right_curve = [40, 50, 62, 76, 90, 106, 122, 140, 160, 180]
        cfg = {
            "cpu_pl1": 95,
            "cpu_pl2": 125,
            "cpu_pl4": 190,
            "gpu_core_offset": 120,
            "gpu_mem_offset": 300,
            "gpu_dynamic_boost": 20,
            "fan_left_duty": 85,
            "fan_right_duty": 90,
            "fan_left_curve": left_curve,
            "fan_right_curve": right_curve,
        }

        def handler(request: dict[str, Any]) -> list[dict[str, Any]]:
            self.assertEqual(request["action"], "SetCustomTuning")
            self.assertEqual(request["payload"]["config"], cfg)
            return [
                {
                    "request_id": "foreign-client-99",
                    "type": "Error",
                    "payload": {"action": "SetCustomTuning", "message": "unrelated"},
                },
                {
                    "type": "ModeChanged",
                    "payload": {
                        "success": True,
                        "mode": 3,
                        "mode_name": "自定义模式 (Custom)",
                        "source": "自定义模式",
                        "result": "ok",
                    },
                },
                {
                    "request_id": request["request_id"],
                    "type": "TuningResult",
                    "payload": {
                        "success": True,
                        "config": cfg,
                        "message": "自定义调优参数已生效 (GPU 频率偏移已缓存，Dynamic Boost 接口不可用，设置仅保存)",
                    },
                },
            ]

        with _FakeDaemon(handler) as daemon:
            msg = execute(
                "tuning_apply",
                {"config": cfg, "unlock_high_pl1": False},
                socket_path=daemon.socket_path,
            )
            self.assertIn("CPU 95/125/190 W", msg)
            self.assertIn("GPU +120/+300 MHz", msg)
            self.assertIn("Boost +20 W", msg)
            self.assertIn("85%/90%", msg)
            self.assertIn("X11 / Coolbits", msg)
            self.assertIn("Dynamic Boost 接口不可用", msg)

    def test_tuning_apply_config_mismatch_raises(self) -> None:
        cfg = default_tuning_config()

        def bad_handler(request: dict[str, Any]) -> dict[str, Any]:
            mutated = dict(cfg, cpu_pl1=70)
            return {
                "request_id": request["request_id"],
                "type": "TuningResult",
                "payload": {"success": True, "config": mutated, "message": "ok"},
            }

        with _FakeDaemon(bad_handler) as daemon:
            with self.assertRaisesRegex(TuningError, "不一致"):
                execute("tuning_apply", {"config": cfg}, socket_path=daemon.socket_path)

    def test_tuning_apply_accepts_flat_payload_and_legacy_protocol(self) -> None:
        legacy_status = dict(FULL_STATUS, protocol_version=1)
        cfg = default_tuning_config()

        def handler(request: dict[str, Any]) -> dict[str, Any]:
            self.assertNotIn("request_id", request)
            self.assertEqual(request["action"], "SetCustomTuning")
            self.assertEqual(request["payload"]["config"], cfg)
            return {
                "type": "TuningResult",
                "payload": {"success": True, "config": cfg, "message": "ok"},
            }

        with _FakeDaemon(handler, legacy_status) as daemon:
            msg = execute("tuning_apply", cfg, socket_path=daemon.socket_path)
            self.assertIn("自定义调优已应用", msg)

    def test_invalid_inputs_fail_before_socket_io(self) -> None:
        missing = "/tmp/linux-manager-missing-tuning-test.sock"
        cases = [
            ("", {}),
            ("SetCustomTuning", {"config": default_tuning_config()}),
            ("tuning_unknown", {}),
            ("tuning_set_custom_mode", {"enabled": "yes"}),
            ("tuning_set_turbo_sub_mode", {"sub_mode": 2}),
            ("tuning_set_silent_turbo", {"enabled": 1}),
            ("tuning_apply", {"config": dict(default_tuning_config(), cpu_pl1=130), "unlock_high_pl1": False}),
            ("tuning_apply", {"config": dict(default_tuning_config(), cpu_pl1=120, cpu_pl2=100)}),
            ("tuning_apply", {"config": dict(default_tuning_config(), fan_left_curve=[30] * 9)}),
            ("tuning_apply", {"config": default_tuning_config(), "unlock_high_pl1": "yes"}),
        ]
        for action, payload in cases:
            with self.subTest(action=action, payload=payload):
                with self.assertRaises(ValueError):
                    execute(action, payload, socket_path=missing)


class TestTuningPresets(unittest.TestCase):
    def test_save_list_and_delete_presets(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            presets_path = Path(tmpdir) / "tuning_presets.json"
            cfg = dict(default_tuning_config(), cpu_pl1=90, cpu_pl2=120, cpu_pl4=185)

            saved_msg = execute(
                "tuning_save_preset",
                {"name": "安静游戏", "config": cfg},
                presets_path=presets_path,
            )
            self.assertIn("安静游戏", saved_msg)
            items = list_presets(presets_path=presets_path)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["name"], "安静游戏")
            self.assertEqual(items[0]["config"]["cpu_pl1"], 90)

            with self.assertRaisesRegex(ValueError, "同名"):
                execute(
                    "tuning_save_preset",
                    {"name": "安静游戏", "config": cfg},
                    presets_path=presets_path,
                )

            with self.assertRaisesRegex(ValueError, "24"):
                execute(
                    "tuning_save_preset",
                    {"name": "a" * 25, "config": cfg},
                    presets_path=presets_path,
                )

            del_msg = execute(
                "tuning_delete_preset",
                {"name": "安静游戏"},
                presets_path=presets_path,
            )
            self.assertIn("已删除", del_msg)
            self.assertEqual(list_presets(presets_path=presets_path), [])

            with self.assertRaises(ValueError):
                execute(
                    "tuning_delete_preset",
                    {"name": "不存在"},
                    presets_path=presets_path,
                )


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

        def setPowerData(self, data: dict[str, Any]) -> None:
            self._data = data
            self.powerChanged.emit()

        @pyqtSlot()
        def refreshPower(self) -> None:
            pass

        @pyqtSlot(str, "QVariantMap")
        def hardwareAction(self, action: str, payload: dict[str, Any]) -> None:
            self.calls.append((action, dict(payload)))

    def _as_py(value: Any) -> Any:
        if hasattr(value, "toVariant"):
            return value.toVariant()
        return value

    class TestTuningQml(unittest.TestCase):
        def test_tuning_page_loads_and_interacts(self) -> None:
            sample: dict[str, Any] = {
                "rmechrevo": {
                    "available": True,
                    "mode_id": 0,
                    "mode": "turbo",
                    "mode_label": "狂暴模式 (Turbo)",
                    "turbo_sub_mode": 1,
                    "custom_mode_enabled": False,
                    "fan_boost": False,
                    "protocol_version": 2,
                    "driver_status": {"ready": True},
                    "sync_warnings": [],
                    "tuning": {
                        "cpu_pl1": 80,
                        "cpu_pl2": 115,
                        "cpu_pl4": 180,
                        "gpu_core_offset": 0,
                        "gpu_mem_offset": 0,
                        "gpu_dynamic_boost": 25,
                        "fan_left_duty": 80,
                        "fan_right_duty": 80,
                    },
                    "tuning_presets": [
                        {
                            "name": "日常静音",
                            "config": {
                                "cpu_pl1": 65,
                                "cpu_pl2": 95,
                                "cpu_pl4": 140,
                                "gpu_core_offset": 0,
                                "gpu_mem_offset": 0,
                                "gpu_dynamic_boost": 15,
                                "fan_left_duty": 60,
                                "fan_right_duty": 60,
                            },
                        }
                    ],
                }
            }
            bridge = _StubManagerBridge(sample)
            qml = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/TuningPage.qml"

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
                        [err.toString() for err in view.errors()],
                    )
                    view.show()
                    app.processEvents()
                    self.assertEqual(
                        len(view.errors()), 0, [err.toString() for err in view.errors()]
                    )

                    if width == 1080:
                        root = view.rootObject()
                        self.assertIsNotNone(root)
                        self.assertEqual(
                            list(_as_py(root.automaticCurve(80))),
                            [48, 56, 64, 80, 88, 96, 112, 128, 144, 160],
                        )

                        root.updateDraftField("cpu_pl1", 100)
                        app.processEvents()
                        self.assertTrue(root.property("hasDraftChanges"))
                        self.assertEqual(root.property("validationError"), "")

                        bridge.setPowerData(sample)
                        app.processEvents()
                        self.assertEqual(_as_py(root.property("draftConfig"))["cpu_pl1"], 100)

                        root.updateDraftField("cpu_pl1", 130)
                        app.processEvents()
                        self.assertIn("120", root.property("validationError"))

                        root.setHighPowerUnlock(True)
                        root.updateDraftField("cpu_pl2", 135)
                        app.processEvents()
                        self.assertEqual(root.property("validationError"), "")

                        manual_curve = [36, 48, 60, 74, 88, 102, 118, 134, 152, 170]
                        root.updateFanDraft("left", 85, manual_curve)
                        app.processEvents()
                        root.applyTuningDraft()
                        app.processEvents()

                        self.assertEqual(len(bridge.calls), 1)
                        action, payload = bridge.calls[-1]
                        self.assertEqual(action, "tuning_apply")
                        self.assertTrue(payload["unlock_high_pl1"])
                        self.assertEqual(payload["config"]["cpu_pl1"], 130)
                        self.assertEqual(payload["config"]["fan_left_duty"], 85)
                        self.assertEqual(payload["config"]["fan_left_curve"], manual_curve)
                        self.assertNotIn("fan_right_curve", payload["config"])

                        updated_sample = json.loads(json.dumps(sample))
                        updated_sample["rmechrevo"]["mode_id"] = 3
                        updated_sample["rmechrevo"]["custom_mode_enabled"] = True
                        updated_sample["rmechrevo"]["tuning"] = payload["config"]
                        bridge.setPowerData(updated_sample)
                        app.processEvents()
                        self.assertFalse(root.property("hasDraftChanges"))
                        self.assertTrue(root.property("customModeActive"))

                        root.loadPresetByName("日常静音")
                        app.processEvents()
                        self.assertEqual(_as_py(root.property("draftConfig"))["cpu_pl1"], 65)
                        self.assertEqual(root.property("selectedPresetName"), "日常静音")

                        root.setProperty("presetNameDraft", "游戏测试")
                        root.saveCurrentPreset()
                        app.processEvents()
                        self.assertEqual(bridge.calls[-1][0], "tuning_save_preset")
                        self.assertEqual(bridge.calls[-1][1]["name"], "游戏测试")

                        root.deleteSelectedPreset()
                        app.processEvents()
                        self.assertEqual(bridge.calls[-1][0], "tuning_delete_preset")

                    view.close()
                    view.setSource(QUrl())

            source = qml.read_text(encoding="utf-8")
            for expected_action in (
                "tuning_set_custom_mode",
                "tuning_set_turbo_sub_mode",
                "tuning_apply",
                "tuning_save_preset",
                "tuning_delete_preset",
            ):
                self.assertIn(f'managerBridge.hardwareAction("{expected_action}"', source)

        def test_tuning_page_handles_offline_and_missing_optional_fields(self) -> None:
            minimal = {"rmechrevo": {"available": False, "error": "offline"}}
            bridge = _StubManagerBridge(minimal)
            qml = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/TuningPage.qml"

            with patch.dict(
                os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"
            ):
                app = QGuiApplication.instance() or QGuiApplication([])
                view = QQuickView()
                view.rootContext().setContextProperty("managerBridge", bridge)
                view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
                view.resize(420, 380)
                view.setSource(QUrl.fromLocalFile(str(qml)))
                self.assertEqual(
                    view.status(),
                    QQuickView.Status.Ready,
                    [err.toString() for err in view.errors()],
                )
                view.show()
                app.processEvents()
                root = view.rootObject()
                self.assertIsNotNone(root)
                self.assertFalse(root.property("online"))
                self.assertEqual(len(view.errors()), 0, [err.toString() for err in view.errors()])
                view.close()
                view.setSource(QUrl())

        def test_tuning_page_initial_high_pl1_and_manual_curve_sync(self) -> None:
            manual_curve = [36, 48, 60, 74, 88, 102, 118, 134, 152, 170]
            sample = {
                "rmechrevo": {
                    "available": True,
                    "mode_id": 3,
                    "custom_mode_enabled": True,
                    "turbo_sub_mode": 1,
                    "protocol_version": 2,
                    "driver_status": {"ready": True},
                    "sync_warnings": [],
                    "tuning": {
                        "cpu_pl1": 130,
                        "cpu_pl2": 140,
                        "cpu_pl4": 200,
                        "gpu_core_offset": 100,
                        "gpu_mem_offset": 200,
                        "gpu_dynamic_boost": 20,
                        "fan_left_duty": 85,
                        "fan_right_duty": 80,
                        "fan_left_curve": manual_curve,
                    },
                }
            }
            bridge = _StubManagerBridge(sample)
            qml = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/TuningPage.qml"

            with patch.dict(
                os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"
            ):
                app = QGuiApplication.instance() or QGuiApplication([])
                view = QQuickView()
                view.rootContext().setContextProperty("managerBridge", bridge)
                view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
                view.resize(1080, 700)
                view.setSource(QUrl.fromLocalFile(str(qml)))
                self.assertEqual(
                    view.status(),
                    QQuickView.Status.Ready,
                    [err.toString() for err in view.errors()],
                )
                view.show()
                app.processEvents()
                root = view.rootObject()
                self.assertIsNotNone(root)
                self.assertTrue(root.property("highPowerUnlocked"))
                self.assertFalse(root.property("hasDraftChanges"))
                self.assertEqual(root.property("validationError"), "")
                built = _as_py(root.buildPayloadConfig())
                self.assertEqual(built["cpu_pl1"], 130)
                self.assertEqual(built["fan_left_curve"], manual_curve)
                self.assertNotIn("fan_right_curve", built)

                root.applyTuningDraft()
                app.processEvents()
                action, payload = bridge.calls[-1]
                self.assertEqual(action, "tuning_apply")

                def handler(request: dict[str, Any]) -> dict[str, Any]:
                    return {
                        "request_id": request["request_id"],
                        "type": "TuningResult",
                        "payload": {
                            "success": True,
                            "config": request["payload"]["config"],
                            "message": "ok",
                        },
                    }

                with _FakeDaemon(handler) as daemon:
                    receipt = execute(action, payload, socket_path=daemon.socket_path)
                    self.assertIn("CPU 130/140/200 W", receipt)

                view.close()
                view.setSource(QUrl())


if __name__ == "__main__":
    unittest.main()
