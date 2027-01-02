from __future__ import annotations

import threading
from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

from linux_mgr.modules.earbuds.service import (
    bt_connect,
    bt_disconnect,
    earbuds_status,
    set_anc_level,
    set_anc_mode,
    set_auto_pause,
    set_dual_connect_device,
    set_dual_connect_enabled,
    set_low_latency,
    set_sound_quality,
)


class EarbudsBridge(QObject):
    dataChanged = pyqtSignal()
    busyChanged = pyqtSignal()
    toastMessage = pyqtSignal(str, str)
    _ready = pyqtSignal(object, str, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._data: dict[str, Any] = {}
        self._busy = False
        self._ready.connect(self._finish)

    @pyqtProperty("QVariantMap", notify=dataChanged)
    def earbudsData(self) -> dict[str, Any]:
        return self._data

    @pyqtProperty(bool, notify=busyChanged)
    def busy(self) -> bool:
        return self._busy

    def _run_async(self, fn) -> None:
        if self._busy:
            return
        self._busy = True
        self.busyChanged.emit()

        def worker() -> None:
            try:
                data, level, message = fn()
            except Exception as exc:
                data, level, message = None, "error", str(exc)
            try:
                self._ready.emit(data, level, message)
            except RuntimeError:
                return

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(object, str, str)
    def _finish(self, data: Any, level: str, message: str) -> None:
        if isinstance(data, dict):
            self._data = data
            self.dataChanged.emit()
        self._busy = False
        self.busyChanged.emit()
        if message:
            self.toastMessage.emit(level or "info", message)

    @pyqtSlot()
    def refresh(self) -> None:
        self._run_async(lambda: (earbuds_status(), "", ""))

    @pyqtSlot(str)
    def setAncMode(self, mode: str) -> None:
        labels = {"normal": "关闭降噪", "cancellation": "降噪模式", "awareness": "透传模式"}
        self._run_async(lambda: (set_anc_mode(mode), "info", f"已切换到{labels.get(mode, mode)}"))

    @pyqtSlot(str)
    def setAncLevel(self, level: str) -> None:
        labels = {"comfort": "轻度", "normal": "均衡", "ultra": "深度", "dynamic": "动态"}
        self._run_async(lambda: (set_anc_level(level), "info", f"降噪强度已设为{labels.get(level, level)}"))

    @pyqtSlot(bool)
    def setDualConnectEnabled(self, enabled: bool) -> None:
        self._run_async(
            lambda: (set_dual_connect_enabled(enabled), "info", "已开启双设备连接" if enabled else "已关闭双设备连接")
        )

    @pyqtSlot(str, bool)
    def setDualConnectDevice(self, mac_hex: str, connect: bool) -> None:
        self._run_async(
            lambda: (set_dual_connect_device(mac_hex, connect), "info", "已发起连接" if connect else "已断开设备")
        )

    @pyqtSlot()
    def connectBt(self) -> None:
        self._run_async(lambda: (bt_connect(), "info", "已连接蓝牙耳机"))

    @pyqtSlot()
    def disconnectBt(self) -> None:
        self._run_async(lambda: (bt_disconnect(), "info", "已断开蓝牙耳机"))

    @pyqtSlot(bool)
    def setAutoPause(self, enabled: bool) -> None:
        self._run_async(
            lambda: (set_auto_pause(enabled), "info", "已开启摘下自动暂停" if enabled else "已关闭摘下自动暂停")
        )

    @pyqtSlot(bool)
    def setLowLatency(self, enabled: bool) -> None:
        self._run_async(
            lambda: (set_low_latency(enabled), "info", "已开启低延迟游戏模式" if enabled else "已关闭低延迟游戏模式")
        )

    @pyqtSlot(str)
    def setSoundQuality(self, mode: str) -> None:
        label = "音质优先" if mode == "quality" else "连接稳定优先"
        self._run_async(lambda: (set_sound_quality(mode), "info", f"已切换为{label}"))
