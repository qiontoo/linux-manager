from __future__ import annotations

import threading
from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

from linux_mgr.modules.network.service import network_status


class NetworkBridge(QObject):
    networkChanged = pyqtSignal()
    busyChanged = pyqtSignal()
    _ready = pyqtSignal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._data: dict[str, Any] = {}
        self._busy = False
        self._ready.connect(self._finish)

    @pyqtProperty("QVariantMap", notify=networkChanged)
    def networkData(self) -> dict[str, Any]:
        return self._data

    @pyqtProperty(bool, notify=busyChanged)
    def busy(self) -> bool:
        return self._busy

    @pyqtSlot()
    def refreshNetwork(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.busyChanged.emit()
        threading.Thread(target=self._collect, daemon=True).start()

    def _collect(self) -> None:
        try:
            data = network_status()
        except Exception:
            data = {}
        try:
            self._ready.emit(data)
        except RuntimeError:
            return

    @pyqtSlot(object)
    def _finish(self, data: dict[str, Any]) -> None:
        self._data = data
        self._busy = False
        self.networkChanged.emit()
        self.busyChanged.emit()
