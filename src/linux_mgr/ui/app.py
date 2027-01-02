from __future__ import annotations

import inspect
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QLockFile, QObject, QProcess, QStandardPaths, QTimer, QUrl
from PyQt6.QtGui import QIcon, QWindow
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtQml import QQmlApplicationEngine
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

from linux_mgr.core.config import ensure_initialized
from linux_mgr.modules.power.global_gpu import VARS
from linux_mgr.ui.bridge import ManagerBridge
from linux_mgr.ui.earbuds_bridge import EarbudsBridge
from linux_mgr.ui.network_bridge import NetworkBridge
from linux_mgr.ui.peripherals_bridge import PeripheralsBridge
from linux_mgr.ui.proxy_bridge import ProxyBridge
from linux_mgr.ui.registry_bridge import RegistryBridge
from linux_mgr.ui.resident import Resident
from linux_mgr.ui.resident_client import ResidentClient


class SingleInstanceGuard:
    """Ensure only one Linux管理 instance runs per user and route wake/IPC messages."""

    def __init__(self, server_name: str | None = None) -> None:
        uid = os.getuid() if hasattr(os, "getuid") else 0
        self.server_name = server_name or f"linux-manager-{uid}"
        self._server: QLocalServer | None = None
        self._on_activate: Callable[..., None] | None = None
        self._on_message: Callable[[bytes], bytes | None] | None = None

    def try_activate_existing(
        self,
        timeout_ms: int = 250,
        *,
        hidden: bool = False,
        tab: str | None = None,
    ) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self.server_name)
        if not socket.waitForConnected(timeout_ms):
            return False
        if hidden:
            payload = b"PING\n"
        elif tab:
            payload = f"ACTIVATE:{tab}\n".encode("utf-8")
        else:
            payload = b"ACTIVATE\n"
        socket.write(payload)
        socket.waitForBytesWritten(timeout_ms)
        socket.disconnectFromServer()
        return True

    def start_server(
        self,
        on_activate: Callable[..., None],
        parent: QObject | None = None,
        *,
        on_message: Callable[[bytes], bytes | None] | None = None,
    ) -> bool:
        self._on_activate = on_activate
        self._on_message = on_message
        QLocalServer.removeServer(self.server_name)
        server = QLocalServer(parent)
        server.newConnection.connect(self._handle_new_connection)
        if not server.listen(self.server_name):
            return False
        self._server = server
        return True

    def _call_activate(self, tab: str | None) -> None:
        if self._on_activate is None:
            return
        try:
            sig = inspect.signature(self._on_activate)
            takes_arg = len(sig.parameters) > 0
        except (TypeError, ValueError):
            takes_arg = False
        if takes_arg:
            self._on_activate(tab)
        else:
            self._on_activate()

    def _handle_new_connection(self) -> None:
        if self._server is None:
            return
        activate = False
        requested_tab: str | None = None
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if client is not None:
                if client.bytesAvailable() > 0 or client.waitForReadyRead(100):
                    raw = bytes(client.readAll()).strip()
                    if raw == b"ACTIVATE":
                        activate = True
                    elif raw.startswith(b"ACTIVATE:"):
                        activate = True
                        requested_tab = raw.split(b":", 1)[1].decode("utf-8", errors="ignore") or None
                    elif raw != b"PING" and self._on_message is not None:
                        reply = self._on_message(raw)
                        if reply is not None:
                            client.write(reply + b"\n")
                            client.flush()
                            client.waitForBytesWritten(200)
                client.disconnectFromServer()
                client.deleteLater()
        if activate:
            self._call_activate(requested_tab)

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        QLocalServer.removeServer(self.server_name)


def _runtime_lock_path(name: str) -> str:
    runtime = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.RuntimeLocation) or str(
        Path.home() / ".cache"
    )
    return str(Path(runtime) / name)


def _configure_app(app: QApplication) -> QIcon:
    app.setApplicationName("linux-manager")
    app.setApplicationDisplayName("Linux管理")
    app.setDesktopFileName("linux-manager")
    icon_path = Path(__file__).resolve().parents[3] / "assets" / "linux-manager.svg"
    icon = QIcon.fromTheme("linux-manager", QIcon(str(icon_path)))
    app.setWindowIcon(icon)
    return icon


def launch_window(initial_tab: str | None = None) -> int:
    """Run the on-demand QML UI window as its own process so closing frees 100% GPU/QML RAM."""
    ensure_initialized()
    for key in VARS:
        os.environ.pop(key, None)
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
    app = QApplication(sys.argv)
    uid = os.getuid() if hasattr(os, "getuid") else 0
    ui_guard = SingleInstanceGuard(server_name=f"linux-manager-ui-{uid}")
    lock = QLockFile(_runtime_lock_path("linux-manager-ui.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(500):
        ui_guard.try_activate_existing(timeout_ms=1000, tab=initial_tab)
        return 0
    if ui_guard.try_activate_existing(timeout_ms=1000, tab=initial_tab):
        lock.unlock()
        return 0

    _configure_app(app)
    app.setQuitOnLastWindowClosed(True)

    bridge = ManagerBridge()
    resident_client = ResidentClient(server_name=f"linux-manager-{uid}", parent=app)
    bridge.toastMessage.connect(resident_client.log)

    engine = QQmlApplicationEngine(app)
    registry = RegistryBridge(engine)
    registry.changed.connect(bridge.registryChanged)
    peripherals = PeripheralsBridge(engine)
    peripherals.toastMessage.connect(bridge.toastMessage)
    earbuds = EarbudsBridge(engine)
    earbuds.toastMessage.connect(bridge.toastMessage)
    proxy = ProxyBridge(engine)
    proxy.toastMessage.connect(bridge.toastMessage)
    context = engine.rootContext()
    context.setContextProperty("networkBridge", NetworkBridge(engine))
    context.setContextProperty("peripheralsBridge", peripherals)
    context.setContextProperty("earbudsBridge", earbuds)
    context.setContextProperty("proxyBridge", proxy)
    context.setContextProperty("registryBridge", registry)
    context.setContextProperty("managerBridge", bridge)
    context.setContextProperty("resident", resident_client)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / "qml" / "Main.qml")))
    if not engine.rootObjects():
        resident_client.log("error", "窗口加载失败，请检查 Linux管理 日志")
        lock.unlock()
        return 1

    root = engine.rootObjects()[0]

    def show_window(tab: str | None = None) -> None:
        if tab:
            root.setProperty("currentTab", tab)
        if root.visibility() == QWindow.Visibility.Minimized:
            root.showNormal()
        else:
            root.show()
        if app.platformName() not in ("wayland", "offscreen"):
            root.raise_()
        root.requestActivate()

    def on_visibility(v) -> None:
        bridge.set_foreground(v not in (QWindow.Visibility.Hidden, QWindow.Visibility.Minimized))

    root.visibilityChanged.connect(on_visibility)
    if not ui_guard.start_server(show_window, parent=app):
        lock.unlock()
        return 1

    app.aboutToQuit.connect(ui_guard.close)
    app.aboutToQuit.connect(lock.unlock)
    app.aboutToQuit.connect(bridge.shutdown)

    if initial_tab:
        root.setProperty("currentTab", initial_tab)
    bridge.setPowerPolling(root.property("currentTab") == "Power")
    show_window(initial_tab)
    bridge.set_foreground(True)
    rc = app.exec()
    ui_guard.close()
    lock.unlock()
    bridge.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    # Prevent lingering CUDA/Wayland teardown threads from trapping the closed UI process.
    os._exit(rc)


def launch_gui(hidden: bool = False, initial_tab: str | None = None, window_only: bool = False) -> int:
    if window_only:
        return launch_window(initial_tab=initial_tab)

    ensure_initialized()
    # A resident controller must not inherit NVIDIA offload from the launching app.
    for key in VARS:
        os.environ.pop(key, None)
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
    app = QApplication(sys.argv)
    uid = os.getuid() if hasattr(os, "getuid") else 0
    guard = SingleInstanceGuard(server_name=f"linux-manager-{uid}")
    ui_guard = SingleInstanceGuard(server_name=f"linux-manager-ui-{uid}")
    lock = QLockFile(_runtime_lock_path("linux-manager.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(500):
        guard.try_activate_existing(timeout_ms=1000, hidden=hidden, tab=initial_tab)
        return 0
    if guard.try_activate_existing(timeout_ms=1000, hidden=hidden, tab=initial_tab):
        lock.unlock()
        return 0

    icon = _configure_app(app)
    app.setQuitOnLastWindowClosed(False)
    bridge = ManagerBridge()
    ui_proc: QProcess | None = None
    ui_started_at = 0.0

    def open_ui(tab: str | None = None) -> None:
        nonlocal ui_proc, ui_started_at
        if ui_guard.try_activate_existing(timeout_ms=400, tab=tab):
            return
        if ui_proc is not None and ui_proc.state() != QProcess.ProcessState.NotRunning:
            if time.monotonic() - ui_started_at < 3.0:
                QTimer.singleShot(300, lambda: ui_guard.try_activate_existing(timeout_ms=400, tab=tab))
                return
            # Dead socket on a lingering window process: reclaim it and relaunch cleanly.
            stale = ui_proc
            ui_proc = None
            stale.terminate()
            if not stale.waitForFinished(800):
                stale.kill()
                stale.waitForFinished(400)
            stale.deleteLater()
        proc = QProcess(app)
        args = ["-m", "linux_mgr", "gui", "--window"]
        if tab:
            args.extend(["--tab", tab])
        proc.finished.connect(lambda *_: _clear_ui_proc(proc))
        proc.start(sys.executable, args)
        ui_proc = proc
        ui_started_at = time.monotonic()

    def _clear_ui_proc(proc: QProcess) -> None:
        nonlocal ui_proc
        if ui_proc is proc:
            ui_proc = None
        proc.deleteLater()

    def resident_snapshot() -> bytes:
        return json.dumps(
            {"settings": resident.settings, "history": resident.history},
            ensure_ascii=False,
        ).encode("utf-8")

    def handle_ipc(raw: bytes) -> bytes | None:
        if raw == b"RESIDENT_GET":
            return resident_snapshot()
        if raw.startswith(b"RESIDENT_SET:"):
            try:
                data = json.loads(raw.split(b":", 1)[1].decode("utf-8"))
                resident.configure(str(data["key"]), str(data["value"]))
            except (ValueError, KeyError, TypeError):
                pass
            return resident_snapshot()
        if raw.startswith(b"RESIDENT_LOG:"):
            try:
                data = json.loads(raw.split(b":", 1)[1].decode("utf-8"))
                resident.log(str(data.get("level", "info")), str(data.get("message", "")))
            except (ValueError, TypeError):
                pass
            return b"{}"
        if raw == b"RESIDENT_REBOOT":
            resident.promptReboot()
            return b"{}"
        return None

    def stop_ui() -> None:
        nonlocal ui_proc
        if ui_proc is not None and ui_proc.state() != QProcess.ProcessState.NotRunning:
            ui_proc.terminate()
            if not ui_proc.waitForFinished(1500):
                ui_proc.kill()
                ui_proc.waitForFinished(500)
        ui_proc = None

    resident = Resident(app, icon, bridge, open_ui)
    if not guard.start_server(open_ui, parent=app, on_message=handle_ipc):
        lock.unlock()
        return 1
    app.aboutToQuit.connect(stop_ui)
    app.aboutToQuit.connect(guard.close)
    app.aboutToQuit.connect(lock.unlock)
    app.aboutToQuit.connect(bridge.shutdown)
    if not hidden:
        open_ui(initial_tab)
    else:
        QTimer.singleShot(15000, lambda: None if QSystemTrayIcon.isSystemTrayAvailable() else open_ui())
    return app.exec()
