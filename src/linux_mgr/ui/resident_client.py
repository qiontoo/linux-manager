"""Lightweight client proxy for Resident state living in the tray daemon."""
from __future__ import annotations

import json
import os
from typing import Any

from PyQt6.QtCore import QObject, QTimer, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtNetwork import QLocalSocket

from linux_mgr.ui.resident import rules, startup_state


class ResidentClient(QObject):
    changed = pyqtSignal()
    historyChanged = pyqtSignal()

    def __init__(self, server_name: str | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        uid = os.getuid() if hasattr(os, "getuid") else 0
        self._server_name = server_name or f"linux-manager-{uid}"
        self._settings: dict[str, Any] = dict(rules(), startup=startup_state(), suggested="")
        self._history: list[str] = []
        self._poll = QTimer(self)
        self._poll.setInterval(3000)
        self._poll.timeout.connect(self.refresh)
        self.refresh()
        self._poll.start()

    def _request(self, line: str, timeout_ms: int = 400) -> dict[str, Any] | None:
        sock = QLocalSocket()
        sock.connectToServer(self._server_name)
        if not sock.waitForConnected(timeout_ms):
            return None
        sock.write((line + "\n").encode("utf-8"))
        sock.waitForBytesWritten(timeout_ms)
        if not sock.waitForReadyRead(timeout_ms):
            sock.disconnectFromServer()
            return None
        raw = bytes(sock.readAll()).strip()
        sock.disconnectFromServer()
        if not raw:
            return None
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else None
        except ValueError:
            return None

    def _apply_snapshot(self, data: dict[str, Any] | None) -> None:
        if not data:
            return
        if isinstance(data.get("settings"), dict) and data["settings"] != self._settings:
            self._settings = data["settings"]
            self.changed.emit()
        if isinstance(data.get("history"), list) and data["history"] != self._history:
            self._history = [str(item) for item in data["history"]]
            self.historyChanged.emit()

    @pyqtSlot()
    def refresh(self) -> None:
        self._apply_snapshot(self._request("RESIDENT_GET"))

    @pyqtProperty("QVariantMap", notify=changed)
    def settings(self) -> dict[str, Any]:
        return self._settings

    @pyqtProperty("QStringList", notify=historyChanged)
    def history(self) -> list[str]:
        return self._history

    @pyqtSlot(str, str)
    def configure(self, key: str, value: str) -> None:
        payload = json.dumps({"key": key, "value": value}, ensure_ascii=False)
        self._apply_snapshot(self._request(f"RESIDENT_SET:{payload}", timeout_ms=800))

    @pyqtSlot()
    def promptReboot(self) -> None:
        self._request("RESIDENT_REBOOT", timeout_ms=400)

    @pyqtSlot(str, str)
    def log(self, level: str, message: str) -> None:
        payload = json.dumps({"level": level, "message": message}, ensure_ascii=False)
        self._request(f"RESIDENT_LOG:{payload}", timeout_ms=250)
