from __future__ import annotations

import threading
from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

from linux_mgr.modules.peripherals.service import (
    apply_power_link,
    mouse_apply_settings,
    mouse_backup,
    mouse_restore,
    mouse_status,
    save_power_link,
)
from linux_mgr.modules.power.display_sync import read_mains_online


class PeripheralsBridge(QObject):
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
    def mouseData(self) -> dict[str, Any]:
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
        self._run_async(lambda: (mouse_status(include_live=True), "", ""))

    def _apply_changes(self, changes: dict[str, Any], ok_msg: str) -> None:
        def task():
            res = mouse_apply_settings(changes)
            status = dict(self._data) if self._data else {}
            status.update(
                {
                    "connected": True,
                    "error": "",
                    "permission_error": False,
                    "device": res.get("device", status.get("device", {})),
                    "settings": res.get("settings", status.get("settings", {})),
                    "capabilities": res.get("capabilities", status.get("capabilities", {})),
                }
            )
            if res.get("auto_backup_created"):
                backup = dict(status.get("backup") or {})
                backup.update({"exists": True, "path": res["auto_backup_created"]})
                status["backup"] = backup
            note = f"{ok_msg}（已先自动备份原配置）" if res.get("auto_backup_created") else ok_msg
            return status, "info", note

        self._run_async(task)

    @pyqtSlot(str, "QVariant")
    def applySetting(self, key: str, value: Any) -> None:
        labels = {
            "dpi_stage": "已切换 DPI 档位",
            "polling_rate": "已更新回报率",
            "sensor_mode": "已切换传感器模式",
            "key_scan_rate": "已更新按键扫描率",
            "liftoff_mm": "已更新静默高度",
            "angle": "已更新传感器角度",
            "motion_sync": "已更新 Motion Sync",
            "glass_tracking": "已更新玻璃模式",
            "linear_correction": "已更新直线修正",
            "ripple_correction": "已更新波纹修正",
            "debounce_press_ms": "已更新按下防抖",
            "debounce_release_ms": "已更新抬起防抖",
            "rf_protocol": "已更新通信协议",
            "rf_boost": "已更新无线策略",
            "sleep_time_minutes": "已更新休眠时间",
            "low_battery_light": "已更新低电指示灯",
        }
        if key not in labels:
            self.toastMessage.emit("error", f"不支持的参数：{key}")
            return
        self._apply_changes({key: value}, labels[key])

    @pyqtSlot(int, int)
    def applyStageDpi(self, stage: int, dpi: int) -> None:
        self._apply_changes({"stage_dpi": {"stage": stage, "dpi": dpi}}, f"已将档位 {stage + 1} 设为 {dpi} DPI")

    @pyqtSlot(int, int)
    def applyDebounce(self, press_ms: int, release_ms: int) -> None:
        self._apply_changes(
            {"debounce_press_ms": press_ms, "debounce_release_ms": release_ms},
            f"已更新防抖：按下 {press_ms} ms / 抬起 {release_ms} ms",
        )

    @pyqtSlot(bool, str, str)
    def savePowerLink(self, enabled: bool, ac_rate: str, battery_rate: str) -> None:
        try:
            cfg = save_power_link(
                {
                    "power_link_enabled": bool(enabled),
                    "ac_polling_rate": ac_rate,
                    "battery_polling_rate": battery_rate,
                }
            )
            data = dict(self._data)
            data["power_link"] = cfg
            self._data = data
            self.dataChanged.emit()
            self.toastMessage.emit("info", "已保存鼠标插拔电联动设置")
        except Exception as exc:
            self.toastMessage.emit("error", str(exc))

    @pyqtSlot()
    def applyPowerLinkNow(self) -> None:
        def task():
            ac = read_mains_online()
            if ac is None:
                return None, "error", "无法读取当前供电状态"
            res = apply_power_link(ac, force=True)
            action = res.get("action")
            status = mouse_status(include_live=False)
            if action == "applied":
                return status, "info", f"已按{'插电' if ac else '拔电'}状态切到 {res['target']}"
            if action == "unchanged":
                return status, "info", f"当前已是 {res['target']}，无需切换"
            if action == "not_connected":
                return status, "error", "未检测到雷柏鼠标接收器"
            return status, "error", res.get("error", "联动执行失败")

        self._run_async(task)

    @pyqtSlot()
    def backupNow(self) -> None:
        def task():
            mouse_backup()
            return mouse_status(include_live=False), "info", "已备份鼠标当前设置"

        self._run_async(task)

    @pyqtSlot()
    def restoreBackup(self) -> None:
        def task():
            mouse_restore()
            return mouse_status(include_live=True), "info", "已从备份恢复鼠标设置"

        self._run_async(task)
