from __future__ import annotations

import os
import sys
from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtQml import QQmlApplicationEngine

from linux_mgr.core.config import ensure_initialized
from linux_mgr.ui.bridge import ManagerBridge
from linux_mgr.ui.network_bridge import NetworkBridge
from linux_mgr.ui.registry_bridge import RegistryBridge


def launch_gui() -> int:
    ensure_initialized()
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")

    app = QGuiApplication(sys.argv)
    app.setApplicationName("linux-manager")
    app.setApplicationDisplayName("Linux管理")
    app.setDesktopFileName("linux-manager")
    icon_path = Path(__file__).resolve().parents[3] / "assets" / "linux-manager.svg"
    icon = QIcon.fromTheme("linux-manager")
    if icon.isNull() and icon_path.exists():
        icon = QIcon(str(icon_path))
    if not icon.isNull():
        app.setWindowIcon(icon)
    app.setQuitOnLastWindowClosed(True)

    engine = QQmlApplicationEngine()
    bridge = ManagerBridge()
    network = NetworkBridge()
    registry = RegistryBridge()
    registry.changed.connect(bridge.registryChanged)
    engine.rootContext().setContextProperty("networkBridge", network)
    engine.rootContext().setContextProperty("registryBridge", registry)
    engine.rootContext().setContextProperty("managerBridge", bridge)
    app.aboutToQuit.connect(bridge.shutdown)

    qml_path = Path(__file__).resolve().parent / "qml" / "Main.qml"
    engine.load(QUrl.fromLocalFile(str(qml_path)))

    if not engine.rootObjects():
        bridge.shutdown()
        return 1

    return app.exec()
