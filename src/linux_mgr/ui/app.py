from __future__ import annotations

import gc
import os
import sys
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QObject, QUrl, QLockFile, QTimer, QStandardPaths
from PyQt6.QtGui import QIcon, QWindow
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

from linux_mgr.modules.power.global_gpu import VARS
from linux_mgr.ui.resident import Resident
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtQml import QQmlApplicationEngine

from linux_mgr.core.config import ensure_initialized
from linux_mgr.ui.bridge import ManagerBridge
from linux_mgr.ui.network_bridge import NetworkBridge
from linux_mgr.ui.peripherals_bridge import PeripheralsBridge
from linux_mgr.ui.registry_bridge import RegistryBridge


class SingleInstanceGuard:
    """Ensure only one Linux管理 window runs per user and reactivate it on relaunch."""

    def __init__(self, server_name: str | None = None) -> None:
        uid = os.getuid() if hasattr(os, "getuid") else 0
        self.server_name = server_name or f"linux-manager-{uid}"
        self._server: QLocalServer | None = None
        self._on_activate: Callable[[], None] | None = None

    def try_activate_existing(self, timeout_ms: int = 250, *, hidden=False) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self.server_name)
        if not socket.waitForConnected(timeout_ms):
            return False
        socket.write(b"PING\n" if hidden else b"ACTIVATE\n")
        socket.waitForBytesWritten(timeout_ms)
        socket.disconnectFromServer()
        return True

    def start_server(self, on_activate: Callable[[], None], parent: QObject | None = None) -> bool:
        self._on_activate = on_activate
        QLocalServer.removeServer(self.server_name)
        server = QLocalServer(parent)
        server.newConnection.connect(self._handle_new_connection)
        if not server.listen(self.server_name):
            return False
        self._server = server
        return True

    def _handle_new_connection(self) -> None:
        if self._server is None:
            return
        activate = False
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if client is not None:
                if client.bytesAvailable() > 0 or client.waitForReadyRead(100):
                    activate |= bytes(client.readAll()).strip() == b"ACTIVATE"
                client.disconnectFromServer()
                client.deleteLater()
        if activate and self._on_activate is not None:
            self._on_activate()

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        QLocalServer.removeServer(self.server_name)


def launch_gui(hidden: bool = False) -> int:
    ensure_initialized()
    # A resident controller must not inherit NVIDIA offload from the launching app.
    for key in VARS:
        os.environ.pop(key, None)
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
    app = QApplication(sys.argv)
    guard = SingleInstanceGuard()
    runtime = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.RuntimeLocation) or str(Path.home() / ".cache")
    lock = QLockFile(str(Path(runtime) / "linux-manager.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(500):
        guard.try_activate_existing(timeout_ms=1000, hidden=hidden)
        return 0
    if guard.try_activate_existing(timeout_ms=1000, hidden=hidden):
        lock.unlock()
        return 0
    app.setApplicationName("linux-manager")
    app.setApplicationDisplayName("Linux管理")
    app.setDesktopFileName("linux-manager")
    icon_path = Path(__file__).resolve().parents[3] / "assets" / "linux-manager.svg"
    icon = QIcon.fromTheme("linux-manager", QIcon(str(icon_path)))
    app.setWindowIcon(icon)
    app.setQuitOnLastWindowClosed(False)
    bridge = ManagerBridge()
    engine = None
    root = None
    destroy_timer = QTimer(app)
    destroy_timer.setSingleShot(True)
    destroy_timer.setInterval(30000)

    def release_window() -> None:
        nonlocal engine, root
        if root is None or root.visibility() != QWindow.Visibility.Hidden:
            return
        old_root, old_engine = root, engine
        root = None
        engine = None
        bridge.set_foreground(False)
        old_root.close()
        old_root.deleteLater()
        if old_engine is not None:
            old_engine.clearComponentCache()
            old_engine.deleteLater()
        gc.collect()

    destroy_timer.timeout.connect(release_window)

    def activate(tab=None):
        nonlocal engine, root
        destroy_timer.stop()
        if root is None:
            engine = QQmlApplicationEngine(app)
            registry = RegistryBridge(engine)
            registry.changed.connect(bridge.registryChanged)
            peripherals = PeripheralsBridge(engine)
            peripherals.toastMessage.connect(bridge.toastMessage)
            context = engine.rootContext()
            context.setContextProperty("networkBridge", NetworkBridge(engine))
            context.setContextProperty("peripheralsBridge", peripherals)
            context.setContextProperty("registryBridge", registry)
            context.setContextProperty("managerBridge", bridge)
            context.setContextProperty("resident", resident)
            engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / "qml" / "Main.qml")))
            if not engine.rootObjects():
                resident.log("error", "窗口加载失败，请检查 Linux管理 日志")
                engine.deleteLater()
                engine = None
                return
            root = engine.rootObjects()[0]

            def on_visibility(v):
                if v == QWindow.Visibility.Hidden:
                    bridge.set_foreground(False)
                    destroy_timer.start()
                elif v == QWindow.Visibility.Minimized:
                    destroy_timer.stop()
                    bridge.set_foreground(False)
                else:
                    destroy_timer.stop()
                    bridge.set_foreground(True)

            root.visibilityChanged.connect(on_visibility)
            bridge.setPowerPolling(root.property("currentTab") == "Power")
            if root.isVisible():
                bridge.set_foreground(True)
        if tab is not None:
            root.setProperty("currentTab", tab)
        if root.visibility() == QWindow.Visibility.Minimized:
            root.showNormal()
        else:
            root.show()
        if app.platformName() not in ("wayland", "offscreen"):
            root.raise_()
        root.requestActivate()

    resident = Resident(app, icon, bridge, activate)
    if not guard.start_server(activate, parent=app):
        lock.unlock()
        return 1
    app.aboutToQuit.connect(guard.close)
    app.aboutToQuit.connect(lock.unlock)
    app.aboutToQuit.connect(bridge.shutdown)
    if not hidden:
        activate()
    else:
        QTimer.singleShot(15000, lambda: None if QSystemTrayIcon.isSystemTrayAvailable() else activate())
    result = app.exec()
    if root is not None:
        root.hide()
    return result
