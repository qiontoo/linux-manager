from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from linux_mgr.modules.proxy import service

try:
    from PyQt6.QtCore import QObject, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtQuick import QQuickView
except ModuleNotFoundError as error:
    if not error.name.startswith("PyQt6"):
        raise
    QObject = None


class TestProxyService(unittest.TestCase):
    def test_config_roundtrip_and_mode_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(service, "config_root", return_value=Path(tmp)):
                saved = service.save_proxy_config({"mixed_port": 7891, "secret": "test-only"})
                self.assertEqual(saved["mixed_port"], 7891)
                self.assertEqual(service.load_proxy_config()["secret"], "test-only")
                mode = (Path(tmp) / "proxy.json").stat().st_mode & 0o777
                self.assertEqual(mode, 0o600)
                with self.assertRaises(ValueError):
                    service.save_proxy_config({"mixed_port": 99999})

    def test_proxy_status_and_group_extraction(self) -> None:
        def fake_api(method: str, endpoint: str, payload: Any = None, timeout_s: float = 4.0, cfg: Any = None) -> Any:
            if endpoint == "/configs":
                return {"mode": "rule", "mixed-port": 7890, "tun": {"enable": True}}
            if endpoint == "/version":
                return {"version": "v1.19.36"}
            if endpoint == "/proxies":
                return {
                    "proxies": {
                        "GLOBAL": {"type": "Selector", "all": ["DIRECT"], "now": "DIRECT"},
                        "PROXY": {
                            "type": "Selector",
                            "all": ["JP-01", "AUTO"],
                            "now": "JP-01",
                        },
                        "AUTO": {"type": "URLTest", "all": ["JP-01"], "now": "JP-01"},
                        "JP-01": {"type": "Vless", "history": [{"delay": 88}]},
                    }
                }
            return {}

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(service, "config_root", return_value=Path(tmp)):
                st = service.proxy_status(api_fn=fake_api, state_fn=lambda _: "active")
                self.assertTrue(st["running"])
                self.assertTrue(st["tun_enabled"])
                self.assertEqual(st["mode_label"], "规则")
                self.assertEqual(len(st["groups"]), 2)
                self.assertEqual(st["groups"][0]["name"], "PROXY")
                self.assertTrue(st["groups"][0]["selectable"])
                self.assertEqual(st["groups"][0]["nodes"][0]["delay"], 88)

    def test_set_mode_and_select_validation(self) -> None:
        calls: list[tuple[str, str, Any]] = []

        def fake_api(method: str, endpoint: str, payload: Any = None, timeout_s: float = 4.0, cfg: Any = None) -> Any:
            calls.append((method, endpoint, payload))
            if endpoint == "/configs":
                return {"mode": "global", "mixed-port": 7890, "tun": {"enable": False}}
            if endpoint == "/version":
                return {"version": "v1.19.36"}
            return {"proxies": {}}

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(service, "config_root", return_value=Path(tmp)):
                with self.assertRaises(ValueError):
                    service.set_proxy_mode("invalid", api_fn=fake_api)
                service.set_proxy_mode("global", api_fn=fake_api)
                self.assertEqual(calls[0], ("PATCH", "/configs", {"mode": "global"}))
                service.select_proxy("代理 组", "日本 01", api_fn=fake_api)
                put_calls = [c for c in calls if c[0] == "PUT"]
                self.assertEqual(len(put_calls), 1)
                self.assertIn("%E4%BB%A3%E7%90%86", put_calls[0][1])

    def test_select_fastest_picks_lowest_positive_delay(self) -> None:
        selected: list[tuple[str, str]] = []

        def fake_api(method: str, endpoint: str, payload: Any = None, timeout_s: float = 4.0, cfg: Any = None) -> Any:
            if endpoint == "/configs":
                return {"mode": "rule", "mixed-port": 7890, "tun": {"enable": True}}
            if endpoint == "/version":
                return {"version": "v1.19.36"}
            if endpoint == "/proxies":
                return {
                    "proxies": {
                        "PROXY": {"type": "Selector", "all": ["A", "B", "C"], "now": "A"},
                        "A": {"type": "Vless"},
                        "B": {"type": "Vless"},
                        "C": {"type": "Vless"},
                    }
                }
            if method == "GET" and endpoint.startswith("/proxies/A/delay"):
                return {"delay": 240}
            if method == "GET" and endpoint.startswith("/proxies/B/delay"):
                return {"delay": 75}
            if method == "GET" and endpoint.startswith("/proxies/C/delay"):
                raise TimeoutError("timeout")
            if method == "PUT":
                selected.append((endpoint, payload["name"]))
                return {}
            return {}

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(service, "config_root", return_value=Path(tmp)):
                res = service.select_fastest_in_group("PROXY", api_fn=fake_api)
                self.assertEqual(res["best_node"], "B")
                self.assertEqual(res["best_delay"], 75)
                self.assertTrue(res["switched"])
                self.assertEqual(selected, [("/proxies/PROXY", "B")])


if QObject is not None:

    class _StubProxyBridge(QObject):
        dataChanged = pyqtSignal()
        busyChanged = pyqtSignal()
        delaysChanged = pyqtSignal()
        exitIpChanged = pyqtSignal()

        def __init__(self, data: dict[str, Any]) -> None:
            super().__init__()
            self._data = data

        @pyqtProperty("QVariantMap", notify=dataChanged)
        def proxyData(self) -> dict[str, Any]:
            return self._data

        @pyqtProperty("QVariantMap", notify=delaysChanged)
        def delays(self) -> dict[str, Any]:
            return {"JP-01": 65}

        @pyqtProperty("QVariantMap", notify=exitIpChanged)
        def exitIp(self) -> dict[str, Any]:
            return {"ok": True, "ip": "1.2.3.4", "country": "US", "city": "LA", "checked_at": "21:20:00"}

        @pyqtProperty(bool, notify=busyChanged)
        def busy(self) -> bool:
            return False

        @pyqtSlot()
        def refresh(self) -> None:
            pass

        @pyqtSlot(str)
        def serviceAction(self, action: str) -> None:
            pass

        @pyqtSlot(str)
        def setMode(self, mode: str) -> None:
            pass

        @pyqtSlot(str, str)
        def selectNode(self, group: str, node: str) -> None:
            pass

        @pyqtSlot(str)
        def testDelay(self, node: str) -> None:
            pass

        @pyqtSlot(str)
        def testGroupDelays(self, group_name: str) -> None:
            pass

        @pyqtSlot()
        def updateSub(self) -> None:
            pass

        @pyqtSlot(str)
        def selectFastest(self, group_name: str) -> None:
            pass

        @pyqtSlot()
        def checkExitIp(self) -> None:
            pass

        @pyqtSlot(bool)
        def setAutoUpdate(self, enabled: bool) -> None:
            pass


    class TestProxyGui(unittest.TestCase):
        def test_proxy_page_loads_desktop_and_narrow(self) -> None:
            bridge = _StubProxyBridge(
                {
                    "running": True,
                    "mode": "rule",
                    "mode_label": "规则",
                    "tun_enabled": True,
                    "mixed_port": 7890,
                    "version": "v1.19.36",
                    "updated_at": "20:55:00",
                    "groups": [
                        {
                            "name": "PROXY",
                            "type": "Selector",
                            "selectable": True,
                            "now": "JP-01",
                            "nodes": [{"name": "JP-01", "type": "Vless", "delay": 65}],
                        }
                    ],
                }
            )
            qml = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/ProxyPage.qml"
            with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"):
                app = QGuiApplication.instance() or QGuiApplication([])
                for width, height in ((1080, 700), (420, 380)):
                    view = QQuickView()
                    view.rootContext().setContextProperty("proxyBridge", bridge)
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
