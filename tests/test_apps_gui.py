from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from PyQt6.QtCore import QObject, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtQml import QQmlEngine, QQmlExpression
    from PyQt6.QtQuick import QQuickView
except ModuleNotFoundError as error:
    if not error.name.startswith("PyQt6"):
        raise
    raise unittest.SkipTest(str(error)) from error


class _StubAppsBridge(QObject):
    appsChanged = pyqtSignal()
    updatesLogChanged = pyqtSignal()
    updateStatusChanged = pyqtSignal()
    updateProgressChanged = pyqtSignal()
    availableUpdatesChanged = pyqtSignal()
    discoveredAppsChanged = pyqtSignal()

    def __init__(self, apps: list[dict], updates: list[dict], progress: dict | None = None) -> None:
        super().__init__()
        self._apps = apps
        self._updates = updates
        self._progress = progress or {"active": False, "target": "", "stage": "", "percent": 0.0, "detail": ""}

    @pyqtProperty("QVariantList", notify=appsChanged)
    def appsData(self) -> list[dict]:
        return self._apps

    @pyqtProperty("QVariantList", notify=availableUpdatesChanged)
    def availableUpdates(self) -> list[dict]:
        return self._updates

    @pyqtProperty(int, notify=availableUpdatesChanged)
    def updatesCount(self) -> int:
        return len(self._updates)

    @pyqtProperty("QVariantList", notify=discoveredAppsChanged)
    def discoveredApps(self) -> list[dict]:
        return []

    @pyqtProperty(int, notify=discoveredAppsChanged)
    def discoveredCount(self) -> int:
        return 0

    @pyqtProperty(str, notify=updatesLogChanged)
    def updatesLog(self) -> str:
        return "检查完成：发现 2 项更新。"

    @pyqtProperty(bool, notify=updateStatusChanged)
    def checkingUpdates(self) -> bool:
        return False

    @pyqtProperty(bool, notify=updateStatusChanged)
    def loadingReleaseNotes(self) -> bool:
        return False

    @pyqtProperty(str, notify=updateStatusChanged)
    def updatingTarget(self) -> str:
        return str(self._progress.get("target") or "") if self._progress.get("active") else ""

    @pyqtProperty("QVariantMap", notify=updateProgressChanged)
    def updateProgress(self) -> dict:
        return self._progress

    @pyqtProperty(str, notify=updateStatusChanged)
    def updateStatus(self) -> str:
        return "19:30:00 · 发现 2 项更新"

    @pyqtSlot()
    def showUpdatesSummary(self) -> None:
        pass

    @pyqtSlot(str)
    def loadReleaseNotes(self, target: str) -> None:
        pass

    @pyqtSlot()
    def discoverApps(self) -> None:
        pass

    @pyqtSlot(str)
    def refreshApps(self, view: str) -> None:
        pass

    @pyqtSlot(str)
    def checkUpdates(self, source: str) -> None:
        pass

    @pyqtSlot()
    def refreshAptAndCheckUpdates(self) -> None:
        pass

    @pyqtSlot(str)
    def triggerUpdate(self, target: str) -> None:
        pass

    @pyqtSlot(str, str, str)
    def launchAppItem(self, target: str, desktop_id: str, launch_cmd: str) -> None:
        pass

    @pyqtSlot(str)
    def openPathInFiles(self, path_str: str) -> None:
        pass

    @pyqtSlot(str)
    def openRelease(self, target: str) -> None:
        pass

    @pyqtSlot(str)
    def openUrl(self, url: str) -> None:
        pass

    @pyqtSlot("QVariantMap")
    def registerDiscoveredApp(self, candidate: dict) -> None:
        pass

    @pyqtSlot()
    def registerAllDiscoveredApps(self) -> None:
        pass


class TestAppsGui(unittest.TestCase):
    def test_apps_page_managed_and_updates_views(self) -> None:
        apps = [
            {
                "id": "obsidian",
                "name": "Obsidian",
                "group": "办公与开发",
                "source": "deb",
                "icon": "obsidian",
                "version": "1.8.9",
                "install_dir": "/opt/Obsidian",
                "desktop_id": "md.obsidian.Obsidian.desktop",
                "github_repo": "obsidianmd/obsidian-releases",
                "can_auto_update": True,
                "description": "Obsidian 知识库与 Markdown 笔记",
            },
            {
                "id": "uv",
                "name": "uv (Python 工具链)",
                "group": "办公与开发",
                "source": "bin",
                "icon": "utilities-terminal",
                "version": "uv 0.6.1",
                "install_dir": "/home/qiont/.local/bin",
                "github_repo": "astral-sh/uv",
                "update_cmd": "uv self update",
                "can_auto_update": True,
                "description": "极速 Python 包与虚拟环境管理工具",
            },
        ]
        updates = [
            {
                "id": "obsidian",
                "name": "Obsidian",
                "group": "重点软件可更新",
                "source": "deb",
                "icon": "obsidian",
                "github_repo": "obsidianmd/obsidian-releases",
                "version": "1.8.9 → 1.8.10",
                "install_dir": "/opt/Obsidian",
                "can_auto_update": True,
                "update_target": "obsidian",
                "description": "GitHub 有新版本 1.8.10",
            },
            {
                "id": "apt:curl",
                "name": "curl",
                "group": "APT 可更新",
                "source": "apt",
                "icon": "system-software-update",
                "version": "8.5.0 -> 8.5.1",
                "install_dir": "/usr/bin",
                "can_auto_update": True,
                "update_target": "apt:curl",
                "description": "APT 包可更新",
            },
            {
                "id": "fwupd:dev-01",
                "name": "System Firmware",
                "group": "固件可更新 (fwupd)",
                "source": "fwupd",
                "icon": "application-x-firmware",
                "version": "1.0.0 → 1.1.0",
                "install_dir": "",
                "can_auto_update": True,
                "update_target": "fwupd:dev-01",
                "description": "BIOS security update；更新后需重启生效",
            },
        ]
        progress = {
            "active": True,
            "target": "obsidian",
            "stage": "下载安装包",
            "percent": 64.0,
            "detail": "42.5 / 66.4 MiB · 12.3 MB/s",
        }
        bridge = _StubAppsBridge(apps, updates, progress=progress)
        page = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/AppsPage.qml"

        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"):
            app = QGuiApplication.instance() or QGuiApplication([])
            for width, height in ((1080, 700), (420, 380)):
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

                root = view.rootObject()
                ctx = QQmlEngine.contextForObject(root)
                expr = QQmlExpression(ctx, root, "page.currentView = 'updates'")
                expr.evaluate()
                self.assertFalse(expr.hasError(), expr.error().toString())
                app.processEvents()

                self.assertEqual(len(view.errors()), 0, [error.toString() for error in view.errors()])
                view.close()
                view.setSource(QUrl())

    def test_foreground_periodic_auto_recheck(self) -> None:
        from linux_mgr.ui.bridge import ManagerBridge

        now = [1000.0]
        cfg = {
            "general": {"poll_interval_ms": 2000},
            "apps": {"update_check_interval_minutes": 60},
        }
        with (
            patch.dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"),
            patch("linux_mgr.ui.bridge.load_config", return_value=cfg),
            patch("linux_mgr.ui.bridge.time.monotonic", side_effect=lambda: now[0]),
        ):
            _app = QGuiApplication.instance() or QGuiApplication([])
            bridge = ManagerBridge()
            calls: list[str] = []

            def fake_check(source: str = "all", notify_if_clean: bool = True, refresh_apt: bool = False) -> None:
                calls.append(source)
                if source == "all":
                    bridge._last_update_check_monotonic = now[0]

            with (
                patch.object(bridge, "refreshPower"),
                patch.object(bridge, "refreshScripts"),
                patch.object(bridge, "refreshApps"),
                patch.object(bridge, "discoverApps"),
                patch.object(bridge, "_start_update_check", side_effect=fake_check),
            ):
                bridge.set_foreground(True)
                self.assertEqual(len(calls), 1)

                bridge.set_foreground(False)
                now[0] += 300.0
                bridge.set_foreground(True)
                self.assertEqual(len(calls), 1)

                bridge.set_foreground(False)
                now[0] += 3600.0
                bridge.set_foreground(True)
                self.assertEqual(len(calls), 2)
            bridge.shutdown()
