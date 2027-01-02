from __future__ import annotations

import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QDesktopServices

from linux_mgr.core.config import load_config
from linux_mgr.modules.power.cleanup import run_cleanup, scan_cleanup_targets
from linux_mgr.modules.power.service import (
    apply_scene_preset,
    get_power_snapshot,
    reboot_to_windows,
    set_battery_limit_mode,
    set_cpu_boost,
    set_refresh_rate,
    switch_chassis_mode,
    terminate_process,
)
from linux_mgr.modules.scripts.service import (
    list_items as list_script_items,
    read_item_content,
    read_item_logs,
    run_item as run_script_item,
)
from linux_mgr.modules.services.service import (
    control_service,
    get_service_detail,
    list_services,
    read_service_logs,
)
from linux_mgr.modules.apps.service import (
    check_updates,
    discover_unmanaged_apps,
    fetch_release_notes,
    fold_apt_updates,
    launch_app,
    list_apps,
    register_app,
    release_url,
    run_update,
)


class ManagerBridge(QObject):
    powerChanged = pyqtSignal()
    scriptsChanged = pyqtSignal()
    selectedContentChanged = pyqtSignal()
    selectedLogsChanged = pyqtSignal()
    servicesChanged = pyqtSignal()
    selectedServiceChanged = pyqtSignal()
    selectedServiceLogsChanged = pyqtSignal()
    appsChanged = pyqtSignal()
    updatesLogChanged = pyqtSignal()
    updateStatusChanged = pyqtSignal()
    updateProgressChanged = pyqtSignal()
    availableUpdatesChanged = pyqtSignal()
    discoveredAppsChanged = pyqtSignal()
    cleanupChanged = pyqtSignal()
    _cleanupReady = pyqtSignal(object)
    _checkFinished = pyqtSignal(str)
    toastMessage = pyqtSignal(str, str)  # (level, message)
    _powerPayloadReady = pyqtSignal(object)
    _scriptsPayloadReady = pyqtSignal(object)
    _detailReady = pyqtSignal(str, str, str)  # (item_id, content, logs)
    _scriptRunFinished = pyqtSignal(str, str)  # (level, message)
    _servicesPayloadReady = pyqtSignal(object)
    _serviceDetailReady = pyqtSignal(str, object, str)  # (unit_key, detail, logs)
    _appsPayloadReady = pyqtSignal(object)
    _updatesLogReady = pyqtSignal(str)
    _availableUpdatesReady = pyqtSignal(object)
    _discoveredAppsReady = pyqtSignal(object)
    _appsMutationDone = pyqtSignal(str, str)  # (level, message)
    _updateProgressReady = pyqtSignal(object)
    _releaseNotesReady = pyqtSignal(str, str)  # (app_id, text)
    _updateRunFinished = pyqtSignal(str, str, bool)  # (level, message, refresh)
    _actionFinished = pyqtSignal(str, str, bool)  # (level, message, should_refresh)
    _serviceActionFinished = pyqtSignal(str, str, str, str)  # (level, message, target, scope)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        cfg = load_config()
        self._poll_ms = int(cfg["general"].get("poll_interval_ms", 2000))
        self._power: dict[str, Any] = {}
        self._power_history: dict[str, list[float]] = {"cpu": [], "memory": [], "igpu": [], "dgpu": [], "temp": [], "power": []}
        self._history_limit: int = 30
        self._scripts: list[dict[str, Any]] = []
        self._selected_id: str = ""
        self._selected_content: str = ""
        self._selected_logs: str = ""
        self._services_view: str = "managed"
        self._services: list[dict[str, Any]] = []
        self._selected_service_key: str = ""
        self._selected_service_detail: dict[str, Any] = {}
        self._selected_service_logs: str = ""
        self._apps_view: str = "managed"
        self._apps: list[dict[str, Any]] = []
        self._available_updates: list[dict[str, Any]] = []
        self._discovered_apps: list[dict[str, Any]] = []
        self._discovering_apps = False
        self._updates_log: str = "正在自动检查更新（APT / Snap / Flatpak / 固件 / 重点软件版本）..."
        self._summary_updates_log: str = self._updates_log
        self._live_log_lines: list[str] = []
        self._polling_power = False
        self._checking_updates = False
        self._update_recheck_seconds: float = max(
            0.0,
            float((cfg.get("apps") or {}).get("update_check_interval_minutes", 360)) * 60.0,
        )
        self._last_update_check_monotonic: float | None = None
        self._updating_target = ""
        self._loading_release_notes = False
        self._requested_notes_id = ""
        self._update_status = ""
        self._update_progress: dict[str, Any] = {
            "active": False,
            "target": "",
            "stage": "",
            "percent": 0.0,
            "detail": "",
        }
        self._cleanup_data: dict[str, Any] = {"items": [], "total_mb": 0.0, "top_home_dirs": []}
        self._scanning_cleanup = False
        self._running_cleanup = False
        self._cleanupReady.connect(self._on_cleanup_ready)
        self._checkFinished.connect(self._finish_check)
        self._updateProgressReady.connect(self._on_update_progress)
        self._releaseNotesReady.connect(self._on_release_notes_ready)
        self._updateRunFinished.connect(self._on_update_run_finished)
        self._closing = False

        self._powerPayloadReady.connect(self._on_power_ready)
        self._scriptsPayloadReady.connect(self._on_scripts_ready)
        self._detailReady.connect(self._on_detail_ready)
        self._scriptRunFinished.connect(self._on_script_run_finished)
        self._servicesPayloadReady.connect(self._on_services_ready)
        self._serviceDetailReady.connect(self._on_service_detail_ready)
        self._appsPayloadReady.connect(self._on_apps_ready)
        self._updatesLogReady.connect(self._on_updates_log_ready)
        self._availableUpdatesReady.connect(self._on_available_updates_ready)
        self._discoveredAppsReady.connect(self._on_discovered_apps_ready)
        self._appsMutationDone.connect(self._on_apps_mutation_done)
        self._actionFinished.connect(self._on_action_finished)
        self._serviceActionFinished.connect(self._on_service_action_finished)

        self._timer = QTimer(self)
        self._timer.setInterval(max(1000, self._poll_ms))
        self._timer.timeout.connect(self.refreshPower)
        self._foreground = False
        self._power_polling_enabled = True
        self._started = False

    def _sync_power_timer(self) -> None:
        if self._closing or not self._foreground or not self._power_polling_enabled:
            self._timer.stop()
        else:
            self._timer.start()

    @pyqtSlot(bool)
    def setPowerPolling(self, enabled: bool) -> None:
        self._power_polling_enabled = bool(enabled)
        self._sync_power_timer()

    def set_foreground(self, visible: bool) -> None:
        if self._closing:
            return
        self._foreground = bool(visible)
        if not visible:
            self._timer.stop()
            return
        self._sync_power_timer()
        self.refreshPower()
        if not self._started:
            self._started = True
            self.refreshScripts()
            self.refreshApps("managed")
            self.discoverApps()
            self._start_update_check("all", notify_if_clean=False)
            return
        if self._should_auto_recheck_updates():
            self._start_update_check("all", notify_if_clean=False)

    def _should_auto_recheck_updates(self) -> bool:
        if self._update_recheck_seconds <= 0:
            return False
        if self._checking_updates or self._updating_target:
            return False
        if self._last_update_check_monotonic is None:
            return True
        return (time.monotonic() - self._last_update_check_monotonic) >= self._update_recheck_seconds

    @property
    def is_foreground(self) -> bool:
        return self._foreground

    def shutdown(self) -> None:
        self._closing = True
        self._foreground = False
        if self._timer.isActive():
            self._timer.stop()

    @pyqtProperty("QVariantMap", notify=powerChanged)
    def powerData(self) -> dict[str, Any]:
        return self._power

    @pyqtProperty("QVariantMap", notify=powerChanged)
    def powerHistory(self) -> dict[str, list[float]]:
        return self._power_history

    @pyqtProperty("QVariantList", notify=scriptsChanged)
    def scriptsData(self) -> list[dict[str, Any]]:
        return self._scripts

    @pyqtProperty(str, notify=selectedContentChanged)
    def selectedContent(self) -> str:
        return self._selected_content

    @pyqtProperty(str, notify=selectedLogsChanged)
    def selectedLogs(self) -> str:
        return self._selected_logs

    @pyqtProperty("QVariantList", notify=servicesChanged)
    def servicesData(self) -> list[dict[str, Any]]:
        return self._services

    @pyqtProperty("QVariantMap", notify=selectedServiceChanged)
    def selectedServiceDetail(self) -> dict[str, Any]:
        return self._selected_service_detail

    @pyqtProperty(str, notify=selectedServiceLogsChanged)
    def selectedServiceLogs(self) -> str:
        return self._selected_service_logs

    @pyqtProperty("QVariantList", notify=appsChanged)
    def appsData(self) -> list[dict[str, Any]]:
        return self._apps

    @pyqtProperty(str, notify=updatesLogChanged)
    def updatesLog(self) -> str:
        return self._updates_log

    @pyqtProperty("QVariantList", notify=availableUpdatesChanged)
    def availableUpdates(self) -> list[dict[str, Any]]:
        return self._available_updates

    @pyqtProperty(int, notify=availableUpdatesChanged)
    def updatesCount(self) -> int:
        return len(self._available_updates)

    @pyqtProperty("QVariantList", notify=discoveredAppsChanged)
    def discoveredApps(self) -> list[dict[str, Any]]:
        return self._discovered_apps

    @pyqtProperty(int, notify=discoveredAppsChanged)
    def discoveredCount(self) -> int:
        return len(self._discovered_apps)

    @pyqtSlot()
    def refreshPower(self) -> None:
        if self._polling_power:
            return
        self._polling_power = True

        def worker() -> None:
            try:
                snap = get_power_snapshot(include_display=True)
                if not self._closing:
                    self._powerPayloadReady.emit(snap)
            except Exception as exc:
                if not self._closing:
                    self._actionFinished.emit("error", f"刷新电源数据失败: {exc}", False)
            finally:
                self._polling_power = False

        threading.Thread(target=worker, daemon=True).start()

    def _append_history(self, key: str, value: Any) -> None:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            series = list(self._power_history.get(key, []))
            series.append(float(value))
            if len(series) > self._history_limit:
                series = series[-self._history_limit :]
            self._power_history[key] = series

    @pyqtSlot(object)
    def _on_power_ready(self, snap: dict[str, Any]) -> None:
        self._power = snap
        cpu_val = (snap.get("cpu") or {}).get("usage_percent")
        mem_val = (snap.get("memory") or {}).get("used_percent")
        igpu_val = (snap.get("igpu") or {}).get("usage_percent")
        temp_val = (snap.get("sensors") or {}).get("cpu_temp_c")
        self._append_history("cpu", cpu_val)
        self._append_history("memory", mem_val)
        self._append_history("igpu", igpu_val)
        usage = (snap.get("dgpu") or {}).get("usage_percent")
        if usage is None:
            self._power_history["dgpu"] = []
        else:
            self._append_history("dgpu", usage)
        power_total = (snap.get("power") or {}).get("total_w")
        if power_total is None:
            self._power_history["power"] = []
        else:
            self._append_history("power", power_total)
        self._append_history("temp", temp_val)
        self.powerChanged.emit()

    @pyqtSlot()
    def refreshScripts(self) -> None:
        def worker() -> None:
            try:
                items = list_script_items(include_systemd_status=True)
                self._scriptsPayloadReady.emit(items)
            except Exception as exc:
                self._actionFinished.emit("error", f"读取脚本清单失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(object)
    def _on_scripts_ready(self, items: list[dict[str, Any]]) -> None:
        self._scripts = items
        self.scriptsChanged.emit()
        if items and not self._selected_id:
            self.selectScript(str(items[0].get("id", "")))

    @pyqtSlot(str)
    def selectScript(self, item_id: str) -> None:
        if not item_id:
            return
        self._selected_id = item_id

        def worker() -> None:
            try:
                content_res = read_item_content(item_id)
                content = content_res.get("content", "")
            except Exception as exc:
                content = f"无法读取文件内容: {exc}"
            try:
                logs_res = read_item_logs(item_id, lines=80)
                logs = logs_res.get("logs", "")
            except Exception as exc:
                logs = f"无法读取日志: {exc}"
            self._detailReady.emit(item_id, content, logs)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str, str, str)
    def _on_detail_ready(self, item_id: str, content: str, logs: str) -> None:
        if item_id != self._selected_id:
            return
        self._selected_content = content
        self._selected_logs = logs
        self.selectedContentChanged.emit()
        self.selectedLogsChanged.emit()

    @pyqtSlot(str, str, bool)
    def _on_action_finished(self, level: str, message: str, should_refresh: bool) -> None:
        self.toastMessage.emit(level, message)
        if should_refresh and self._timer.isActive():
            self.refreshPower()

    @pyqtSlot(str)
    def runScript(self, item_id: str) -> None:
        if not item_id:
            return

        def worker() -> None:
            try:
                res = run_script_item(item_id)
                if res["returncode"] == 0:
                    self._scriptRunFinished.emit("info", f"已运行 {item_id}（{res['duration']}s）")
                    return
                lines = (res["stderr"] or res["stdout"] or "").splitlines()
                detail = lines[-1] if lines else f"退出码 {res['returncode']}"
                self._scriptRunFinished.emit("error", f"{item_id} 运行失败: {detail}")
            except Exception as exc:
                self._scriptRunFinished.emit("error", f"运行 {item_id} 失败: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str, str)
    def _on_script_run_finished(self, level: str, message: str) -> None:
        self.toastMessage.emit(level, message)
        if self._selected_id:
            self.selectScript(self._selected_id)

    @pyqtSlot(result="QVariantList")
    def gpuChoices(self):
        from linux_mgr.modules.power import gpu, global_gpu
        return global_gpu.choices(gpu.APPS)

    @pyqtSlot(str, str)
    def gpuRoute(self, key: str, mode: str) -> None:
        from linux_mgr.modules.power import gpu
        try:
            gpu.route(key, mode)
            self.refreshPower()
            self.toastMessage.emit("info","已更新例外名单，下次启动应用时生效")
        except Exception as exc:
            self.toastMessage.emit("error", str(exc))

    @pyqtSlot(str, bool)
    def gpuPolicy(self, key: str, enabled: bool) -> None:
        from linux_mgr.modules.power import gpu
        try:
            gpu.configure(key, enabled)
            self.refreshPower()
            message = "已更新桌面策略，切换时任务栏会短暂重载" if key == "plasma" else "下次启动应用时生效"
            if key.startswith("restart_"):
                message = "下次切换显卡时自动重启" if enabled else "自动重启已关闭"
            if key == "global":
                message = "全局显卡调度已开启" if enabled else "已恢复原有应用调度，保留例外名单"
            self.toastMessage.emit("info", message)
        except Exception as exc:
            self.toastMessage.emit("error", str(exc))

    @pyqtSlot(str, "QVariantMap")
    def hardwareAction(self, action: str, payload: dict) -> None:
        def worker():
            try:
                from linux_mgr.modules.power import hardware, tuning
                module = tuning if action.startswith("tuning_") else hardware
                message = module.execute(action, payload)
                self._actionFinished.emit("info", message, True)
            except Exception as exc:
                self._actionFinished.emit("error", f"硬件设置失败 · {exc}", True)
        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str)
    def setChassisMode(self, mode: str) -> None:
        def worker() -> None:
            try:
                res = switch_chassis_mode(mode, dry_run=False)
                from linux_mgr.modules.power.rmechrevo import MODE_ID_TO_LABEL
                self._actionFinished.emit("info", MODE_ID_TO_LABEL[res["mode_id"]], True)
            except Exception as exc:
                self._actionFinished.emit("error", f"切换模式失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(int)
    def setRefreshRate(self, hz: int) -> None:
        def worker() -> None:
            try:
                res = set_refresh_rate(hz, dry_run=False)
                self._actionFinished.emit("info", f"刷新率已切换为 {res['mode']}", True)
            except Exception as exc:
                self._actionFinished.emit("error", f"切换刷新率失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtProperty("QVariantMap", notify=cleanupChanged)
    def cleanupData(self) -> dict[str, Any]:
        return self._cleanup_data

    @pyqtProperty(bool, notify=cleanupChanged)
    def scanningCleanup(self) -> bool:
        return self._scanning_cleanup

    @pyqtProperty(bool, notify=cleanupChanged)
    def runningCleanup(self) -> bool:
        return self._running_cleanup

    @pyqtSlot(object)
    def _on_cleanup_ready(self, data: dict[str, Any]) -> None:
        self._cleanup_data = data
        self._scanning_cleanup = False
        self.cleanupChanged.emit()

    @pyqtSlot()
    def scanCleanup(self) -> None:
        if self._scanning_cleanup:
            return
        self._scanning_cleanup = True
        self.cleanupChanged.emit()

        def worker() -> None:
            try:
                data = scan_cleanup_targets()
                if not self._closing:
                    self._cleanupReady.emit(data)
            except Exception as exc:
                self._scanning_cleanup = False
                if not self._closing:
                    self._cleanupReady.emit({"items": [], "total_mb": 0.0, "top_home_dirs": []})
                    self._actionFinished.emit("error", f"扫描空间失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot("QVariantList")
    def runCleanup(self, targets: list[Any]) -> None:
        if self._running_cleanup:
            return
        chosen = [str(t) for t in (targets or []) if t]
        if not chosen:
            self.toastMessage.emit("error", "请先勾选至少一项清理内容")
            return
        self._running_cleanup = True
        self.cleanupChanged.emit()

        def worker() -> None:
            try:
                res = run_cleanup(chosen, privilege_mode="gui", dry_run=False)
                freed = res.get("freed_mb", 0.0)
                errs = res.get("errors") or []
                msg = f"已清理 {len(res.get('cleaned', []))} 项，释放约 {freed} MiB"
                if errs:
                    msg += f"（部分失败：{errs[0]}）"
                if not self._closing:
                    self._actionFinished.emit("info" if not errs else "error", msg, True)
            except Exception as exc:
                if not self._closing:
                    self._actionFinished.emit("error", f"清理失败: {exc}", False)
            finally:
                self._running_cleanup = False
                if not self._closing:
                    self.scanCleanup()

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str)
    def applyScenePreset(self, scene: str) -> None:
        def worker() -> None:
            try:
                res = apply_scene_preset(scene, privilege_mode="gui", dry_run=False)
                if res.get("ok"):
                    self._actionFinished.emit("info", f"已切换至「{res['label']}」场景", True)
                else:
                    errs = "; ".join(res.get("errors") or [])
                    self._actionFinished.emit("error", f"「{res['label']}」部分生效: {errs}", True)
            except Exception as exc:
                self._actionFinished.emit("error", f"切换场景失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(int)
    def setBatteryLimit(self, mode: int) -> None:
        labels = {0: "充满 100%", 1: "养护 80%", 2: "长效 60%"}

        def worker() -> None:
            try:
                set_battery_limit_mode(int(mode), dry_run=False)
                self._actionFinished.emit("info", f"充电上限已设为: {labels.get(int(mode), mode)}", True)
            except Exception as exc:
                self._actionFinished.emit("error", f"设置充电上限失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot()
    def rebootToWindows(self) -> None:
        def worker() -> None:
            try:
                reboot_to_windows(privilege_mode="gui", dry_run=False)
            except Exception as exc:
                self._actionFinished.emit("error", f"重启进 Windows 失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(int)
    def terminateProcess(self, pid: int) -> None:
        def worker() -> None:
            try:
                terminate_process(int(pid), dry_run=False)
                self._actionFinished.emit("info", f"已发送结束信号 (PID {pid})", True)
            except Exception as exc:
                self._actionFinished.emit("error", f"结束进程失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(bool)
    def setCpuBoost(self, enabled: bool) -> None:
        def worker() -> None:
            try:
                set_cpu_boost(enabled, privilege_mode="gui", dry_run=False)
                state_text = "开启" if enabled else "关闭"
                self._actionFinished.emit("info", f"CPU 睿频已{state_text}", True)
            except Exception as exc:
                self._actionFinished.emit("error", f"设置 CPU 睿频失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str)
    def openPathInFiles(self, path_str: str) -> None:
        target = Path(path_str).expanduser()
        folder = target if target.is_dir() else target.parent
        if folder.exists():
            subprocess.Popen(["xdg-open", str(folder)])

    @pyqtSlot(str)
    def openFileInEditor(self, path_str: str) -> None:
        target = Path(path_str).expanduser()
        if target.exists():
            subprocess.Popen(["xdg-open", str(target)])

    @pyqtSlot(str)
    def refreshServices(self, view: str = "managed") -> None:
        self._services_view = view or "managed"

        def worker() -> None:
            try:
                items = list_services(view=self._services_view, include_version=(self._services_view == "managed"))
                self._servicesPayloadReady.emit(items)
            except Exception as exc:
                self._actionFinished.emit("error", f"读取服务列表失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(object)
    def _on_services_ready(self, items: list[dict[str, Any]]) -> None:
        self._services = items
        self.servicesChanged.emit()

    @pyqtSlot(str, str)
    def selectService(self, target: str, scope: str) -> None:
        if not target:
            return
        key = f"{scope}:{target}"
        self._selected_service_key = key

        def worker() -> None:
            try:
                detail = get_service_detail(target, scope_hint=scope)
            except Exception as exc:
                detail = {"name": target, "unit": target, "scope": scope, "active": "error", "description": str(exc)}
            try:
                logs_res = read_service_logs(target, scope_hint=scope, lines=80)
                logs = logs_res.get("logs", "")
            except Exception as exc:
                logs = f"无法读取日志: {exc}"
            self._serviceDetailReady.emit(key, detail, logs)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str, object, str)
    def _on_service_detail_ready(self, key: str, detail: dict[str, Any], logs: str) -> None:
        if key != self._selected_service_key:
            return
        self._selected_service_detail = detail
        self._selected_service_logs = logs
        self.selectedServiceChanged.emit()
        self.selectedServiceLogsChanged.emit()

    @pyqtSlot(str, str, str)
    def runServiceAction(self, action: str, target: str, scope: str) -> None:
        def worker() -> None:
            try:
                res = control_service(action, target, scope_hint=scope, privilege_mode="gui", dry_run=False)
                self._serviceActionFinished.emit("info", f"已执行 {action}: {res['unit']}", target, scope)
            except Exception as exc:
                self._serviceActionFinished.emit("error", f"执行 {action} 失败: {exc}", target, scope)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str, str, str, str)
    def _on_service_action_finished(self, level: str, message: str, target: str, scope: str) -> None:
        self.toastMessage.emit(level, message)
        self.refreshServices(self._services_view)
        if target:
            self.selectService(target, scope)

    @pyqtSlot(str)
    def refreshApps(self, view: str = "managed") -> None:
        self._apps_view = view or "managed"

        def worker() -> None:
            try:
                items = list_apps(view=self._apps_view, include_version=(self._apps_view == "managed"))
                self._appsPayloadReady.emit(items)
            except Exception as exc:
                self._actionFinished.emit("error", f"读取软件列表失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(object)
    def _on_apps_ready(self, items: list[dict[str, Any]]) -> None:
        self._apps = items
        self.appsChanged.emit()

    @pyqtSlot(str)
    def _on_updates_log_ready(self, text: str) -> None:
        self._updates_log = text
        self.updatesLogChanged.emit()

    @pyqtSlot(object)
    def _on_available_updates_ready(self, items: list[dict[str, Any]]) -> None:
        self._available_updates = items
        self.availableUpdatesChanged.emit()

    @pyqtSlot(object)
    def _on_discovered_apps_ready(self, items: list[dict[str, Any]]) -> None:
        self._discovered_apps = items
        self.discoveredAppsChanged.emit()

    @pyqtSlot(str, str)
    def _on_apps_mutation_done(self, level: str, message: str) -> None:
        self.toastMessage.emit(level, message)
        self.refreshApps(self._apps_view)
        self.discoverApps()

    @pyqtSlot()
    def discoverApps(self) -> None:
        if self._discovering_apps:
            return
        self._discovering_apps = True

        def worker() -> None:
            try:
                items = discover_unmanaged_apps()
                if not self._closing:
                    self._discoveredAppsReady.emit(items)
            except Exception as exc:
                if not self._closing:
                    self._actionFinished.emit("error", f"扫描新软件失败: {exc}", False)
            finally:
                self._discovering_apps = False

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot("QVariantMap")
    def registerDiscoveredApp(self, candidate: dict[str, Any]) -> None:
        if not candidate or not candidate.get("id"):
            return

        def worker() -> None:
            try:
                res = register_app(
                    app_id=str(candidate["id"]),
                    name=str(candidate.get("name") or candidate["id"]),
                    source=str(candidate.get("source") or "opt"),
                    group=str(candidate.get("group") or "其他"),
                    install_dir=str(candidate.get("install_dir") or ""),
                    launch_cmd=str(candidate.get("launch_cmd") or ""),
                    desktop_id=str(candidate.get("desktop_id") or ""),
                    version_cmd=str(candidate.get("version_cmd") or ""),
                    github_repo=str(candidate.get("github_repo") or ""),
                    gitea_repo=str(candidate.get("gitea_repo") or ""),
                    radicle_repo=str(candidate.get("radicle_repo") or ""),
                    radicle_branch=str(candidate.get("radicle_branch") or ""),
                    update_cmd=str(candidate.get("update_cmd") or ""),
                    update_timeout_sec=int(candidate.get("update_timeout_sec") or 0),
                    update_note=str(candidate.get("update_note") or ""),
                    description=str(candidate.get("description") or ""),
                    dry_run=False,
                )
                self._appsMutationDone.emit("info", f"已纳入重点管理: {res['item']['name']}")
            except Exception as exc:
                self._appsMutationDone.emit("error", f"纳管失败: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot()
    def registerAllDiscoveredApps(self) -> None:
        snapshot = list(self._discovered_apps)
        if not snapshot:
            self.toastMessage.emit("info", "当前没有待纳管的新软件")
            return

        def worker() -> None:
            added = 0
            try:
                for cand in snapshot:
                    register_app(
                        app_id=str(cand["id"]),
                        name=str(cand.get("name") or cand["id"]),
                        source=str(cand.get("source") or "opt"),
                        group=str(cand.get("group") or "其他"),
                        install_dir=str(cand.get("install_dir") or ""),
                        launch_cmd=str(cand.get("launch_cmd") or ""),
                        desktop_id=str(cand.get("desktop_id") or ""),
                        version_cmd=str(cand.get("version_cmd") or ""),
                        github_repo=str(cand.get("github_repo") or ""),
                        gitea_repo=str(cand.get("gitea_repo") or ""),
                        radicle_repo=str(cand.get("radicle_repo") or ""),
                        radicle_branch=str(cand.get("radicle_branch") or ""),
                        update_cmd=str(cand.get("update_cmd") or ""),
                        update_timeout_sec=int(cand.get("update_timeout_sec") or 0),
                        update_note=str(cand.get("update_note") or ""),
                        description=str(cand.get("description") or ""),
                        dry_run=False,
                    )
                    added += 1
                self._appsMutationDone.emit("info", f"已一键纳管 {added} 个新软件")
            except Exception as exc:
                self._appsMutationDone.emit("error", f"批量纳管失败（已成功 {added} 个）: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot()
    def registryChanged(self) -> None:
        self._selected_id = ""
        self._selected_service_key = ""
        self._on_service_detail_ready("", {}, "")
        self._on_detail_ready("", "", "")

    @pyqtSlot(str)
    def openUrl(self, url: str) -> None:
        clean = (url or "").strip()
        if not clean.startswith(("https://", "http://")):
            self.toastMessage.emit("error", "无效的网页链接")
            return
        if not QDesktopServices.openUrl(QUrl(clean)):
            self.toastMessage.emit("error", "无法打开默认浏览器")

    @pyqtSlot(str)
    def openRelease(self, target: str) -> None:
        try:
            if not QDesktopServices.openUrl(QUrl(release_url(target))):
                self.toastMessage.emit("error", "无法打开默认浏览器")
        except (ValueError, KeyError, OSError) as exc:
            self.toastMessage.emit("error", str(exc))

    @pyqtSlot(str, str, str)
    def launchAppItem(self, target: str, desktop_id: str, launch_cmd: str) -> None:
        def worker() -> None:
            try:
                launch_app(target, desktop_id=desktop_id, launch_cmd=launch_cmd, dry_run=False)
                self._actionFinished.emit("info", f"已启动: {target}", False)
            except Exception as exc:
                self._actionFinished.emit("error", f"启动失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtProperty(bool, notify=updateStatusChanged)
    def checkingUpdates(self) -> bool:
        return self._checking_updates

    @pyqtProperty(bool, notify=updateStatusChanged)
    def loadingReleaseNotes(self) -> bool:
        return self._loading_release_notes

    @pyqtProperty(str, notify=updateStatusChanged)
    def updatingTarget(self) -> str:
        return self._updating_target

    @pyqtProperty("QVariantMap", notify=updateProgressChanged)
    def updateProgress(self) -> dict[str, Any]:
        return self._update_progress

    @pyqtProperty(str, notify=updateStatusChanged)
    def updateStatus(self) -> str:
        return self._update_status

    @pyqtSlot()
    def showUpdatesSummary(self) -> None:
        if self._updating_target:
            return
        self._requested_notes_id = ""
        self._updates_log = self._summary_updates_log
        self.updatesLogChanged.emit()

    @pyqtSlot(str)
    def loadReleaseNotes(self, target: str) -> None:
        if not target or self._updating_target:
            return
        self._requested_notes_id = target
        self._loading_release_notes = True
        self.updateStatusChanged.emit()
        self._updates_log = f"正在从更新源拉取 {target} 的最新更新内容..."
        self.updatesLogChanged.emit()

        def worker() -> None:
            try:
                notes = fetch_release_notes(target, use_cache=True)
                text = notes.get("formatted") or "（无更新说明）"
            except Exception as exc:
                text = f"无法拉取 {target} 的更新内容: {exc}"
            if not self._closing:
                self._releaseNotesReady.emit(target, text)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str, str)
    def _on_release_notes_ready(self, app_id: str, text: str) -> None:
        if app_id != self._requested_notes_id:
            return
        self._loading_release_notes = False
        self.updateStatusChanged.emit()
        if not self._updating_target:
            self._updates_log = text
            self.updatesLogChanged.emit()

    @pyqtSlot(str)
    def _finish_check(self, status: str) -> None:
        self._checking_updates = False
        self._update_status = f"{datetime.now():%H:%M:%S} · {status}"
        self.updateStatusChanged.emit()

    @pyqtSlot(str)
    def checkUpdates(self, source: str = "all") -> None:
        self._start_update_check(source, notify_if_clean=True, refresh_apt=False)

    @pyqtSlot()
    def refreshAptAndCheckUpdates(self) -> None:
        self._start_update_check("all", notify_if_clean=True, refresh_apt=True)

    def _start_update_check(
        self,
        source: str = "all",
        notify_if_clean: bool = True,
        refresh_apt: bool = False,
    ) -> None:
        if self._checking_updates:
            return
        self._checking_updates = True
        if source == "all":
            self._last_update_check_monotonic = time.monotonic()
        self._update_status = "正在刷新 APT 索引并检查更新…" if refresh_apt else "正在检查更新…"
        self.updateStatusChanged.emit()
        self._updatesLogReady.emit("正在刷新 APT 索引并检查更新，请稍候..." if refresh_apt else "正在检查更新，请稍候...")

        def worker() -> None:
            try:
                report = check_updates(source=source, refresh_apt=refresh_apt, privilege_mode="gui")
                s = report["summary"]
                fwupd_count = int(s.get("fwupd_count", 0))
                lines = [
                    f"检查完成：APT 可更新 {s['apt_count']} 项 | Snap {s['snap_count']} 项 | Flatpak {s['flatpak_count']} 项 | 固件 {fwupd_count} 项 | 重点软件可更新 {s['managed_updates_count']} 项",
                ]
                if report.get("apt_refreshed"):
                    lines.append("APT 索引：已执行 apt-get update 刷新")
                elif report.get("apt_refresh_error"):
                    lines.append(f"APT 索引刷新失败：{report['apt_refresh_error']}")
                if report["apt_upgradable"]:
                    lines.append("\n[APT 可更新]")
                    for item in report["apt_upgradable"][:25]:
                        lines.append(f"  - {item['name']}: {item['description']}")
                    if len(report["apt_upgradable"]) > 25:
                        lines.append(f"  ... 共 {len(report['apt_upgradable'])} 项")
                if report["snap_updates"]:
                    lines.append("\n[Snap 可更新]")
                    for item in report["snap_updates"]:
                        lines.append(f"  - {item['name']}: -> {item['latest_version']}")
                if report["flatpak_updates"]:
                    lines.append("\n[Flatpak 可更新]")
                    for item in report["flatpak_updates"]:
                        lines.append(f"  - {item['name']}: -> {item['latest_version']}")
                if report.get("fwupd_updates"):
                    lines.append("\n[固件可更新 (fwupd)]")
                    for item in report["fwupd_updates"]:
                        cur = item.get("current_version") or "未知"
                        lat = item.get("latest_version") or "未知"
                        reboot_tag = "（需重启）" if item.get("needs_reboot") else ""
                        lines.append(f"  - {item['name']}: {cur} -> {lat}{reboot_tag}")
                if report["managed_updates"]:
                    lines.append("\n[重点软件版本对比]")
                    for m in report["managed_updates"]:
                        mark = "有新版本" if m["has_update"] else "未发现更新"
                        if m["latest_version"] == "查询失败" or m["current_version"] == "未知":
                            mark = "无法比较"
                        source = ""
                        if m.get("radicle_repo"):
                            source = f" [Radicle {m['radicle_repo']}@{m.get('radicle_branch') or 'main'}]"
                        lines.append(
                            f"  - {m['name']}: 本地 {m['current_version']} | 最新 {m['latest_version']} ({mark}){source}"
                        )
                if report.get("managed_manual"):
                    lines.append(f"\n[闭源 / 内置更新软件 ({len(report['managed_manual'])} 项)]")
                    for m in report["managed_manual"]:
                        lines.append(f"  - {m['name']}: 本地 {m['current_version']} | {m['update_note']}")

                unified_updates: list[dict[str, Any]] = []
                unified_updates.extend(fold_apt_updates(report["apt_upgradable"]))
                for item in report["snap_updates"]:
                    unified_updates.append(
                        {
                            "id": f"snap:{item['name']}",
                            "name": item["name"],
                            "group": "Snap 可更新",
                            "source": "snap",
                            "icon": "package-x-generic",
                            "version": f"-> {item['latest_version']}",
                            "description": f"Snap 可刷新到 {item['latest_version']}",
                            "install_dir": f"/snap/{item['name']}/current",
                            "can_auto_update": True,
                            "update_target": "snap",
                        }
                    )
                for item in report["flatpak_updates"]:
                    unified_updates.append(
                        {
                            "id": f"flatpak:{item['name']}",
                            "name": item["name"],
                            "group": "Flatpak 可更新",
                            "source": "flatpak",
                            "icon": "package-x-generic",
                            "version": f"-> {item['latest_version']}",
                            "description": f"Flatpak 可更新到 {item['latest_version']}",
                            "install_dir": "",
                            "can_auto_update": True,
                            "update_target": "flatpak",
                        }
                    )
                for item in report.get("fwupd_updates") or []:
                    device_id = str(item.get("device_id") or "").strip()
                    cur = item.get("current_version") or "未知"
                    lat = item.get("latest_version") or "未知"
                    reboot_note = "更新后需重启生效" if item.get("needs_reboot") else ""
                    desc_parts = [p for p in [item.get("summary") or f"固件可更新到 {lat}", reboot_note] if p]
                    unified_updates.append(
                        {
                            "id": f"fwupd:{device_id}" if device_id else f"fwupd:{item['name']}",
                            "name": item["name"],
                            "group": "固件可更新 (fwupd)",
                            "source": "fwupd",
                            "icon": item.get("icon") or "application-x-firmware",
                            "version": f"{cur} → {lat}",
                            "description": "；".join(desc_parts),
                            "install_dir": "",
                            "update_note": "通过 fwupdmgr 更新（部分固件需重启生效）",
                            "can_auto_update": True,
                            "update_target": f"fwupd:{device_id}" if device_id else "fwupd",
                        }
                    )
                for m in report["managed_updates"]:
                    if m.get("has_update"):
                        can_auto = bool(m.get("can_auto_update"))
                        gh_repo = m.get("github_repo", "")
                        gt_repo = m.get("gitea_repo", "")
                        rad_repo = m.get("radicle_repo", "")
                        rad_branch = m.get("radicle_branch", "") or "main"
                        if gh_repo:
                            repo_desc = f"GitHub ({gh_repo}) 有新版本 {m['latest_version']}"
                        elif gt_repo:
                            repo_desc = f"Gitea ({gt_repo}) 有新版本 {m['latest_version']}"
                        else:
                            repo_desc = f"Radicle ({rad_repo}@{rad_branch}) 有新提交 {m['latest_version']}"
                        unified_updates.append(
                            {
                                "id": m["id"],
                                "name": m["name"],
                                "group": "重点软件可更新",
                                "source": m.get("source", "github"),
                                "icon": m.get("icon", "application-x-executable"),
                                "desktop_id": m.get("desktop_id", ""),
                                "launch_cmd": m.get("launch_cmd", ""),
                                "github_repo": gh_repo,
                                "gitea_repo": gt_repo,
                                "radicle_repo": rad_repo,
                                "radicle_branch": rad_branch,
                                "version": f"{m['current_version']} → {m['latest_version']}",
                                "description": repo_desc,
                                "install_dir": m.get("install_dir", ""),
                                "update_cmd": m.get("update_cmd", ""),
                                "update_url": m.get("update_url", ""),
                                "can_auto_update": can_auto,
                                "update_target": m["id"] if can_auto else "",
                            }
                        )

                if self._closing:
                    return
                summary_text = "\n".join(lines)
                self._summary_updates_log = summary_text
                self._availableUpdatesReady.emit(unified_updates)
                if not self._updating_target and not self._requested_notes_id:
                    self._updatesLogReady.emit(summary_text)
                total_updates = (
                    s["apt_count"]
                    + s["snap_count"]
                    + s["flatpak_count"]
                    + fwupd_count
                    + s["managed_updates_count"]
                )
                self._checkFinished.emit(f"发现 {total_updates} 项更新" if total_updates else "未发现可用更新")
                if total_updates > 0:
                    self._actionFinished.emit("info", f"发现 {total_updates} 项可用更新，可在「软件管理」查看", False)
                elif notify_if_clean:
                    self._actionFinished.emit("info", "更新检查完成", False)
            except Exception as exc:
                if self._closing:
                    return
                self._updatesLogReady.emit(f"检查更新失败: {exc}")
                self._checkFinished.emit("检查失败，请重试")
                if notify_if_clean:
                    self._actionFinished.emit("error", f"检查更新失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(object)
    def _on_update_progress(self, event: dict[str, Any]) -> None:
        if not self._updating_target:
            return
        self._update_progress = {
            "active": True,
            "target": self._updating_target,
            "stage": str(event.get("stage") or "更新中"),
            "percent": float(event.get("percent", -1.0)),
            "detail": str(event.get("detail") or ""),
        }
        self.updateProgressChanged.emit()
        log_line = event.get("log_line")
        if log_line is not None:
            self._live_log_lines.append(str(log_line))
            if len(self._live_log_lines) > 200:
                self._live_log_lines = self._live_log_lines[-200:]
            self._updates_log = "\n".join(self._live_log_lines)
            self.updatesLogChanged.emit()

    @pyqtSlot(str, str, bool)
    def _on_update_run_finished(self, level: str, message: str, refresh: bool) -> None:
        self._updating_target = ""
        self._update_progress = {
            "active": False,
            "target": "",
            "stage": "",
            "percent": 0.0,
            "detail": "",
        }
        self.updateProgressChanged.emit()
        self.updateStatusChanged.emit()
        self.toastMessage.emit(level, message)
        if refresh and not self._closing:
            self._requested_notes_id = ""
            self.refreshApps(self._apps_view)
            self._start_update_check("all", notify_if_clean=False)

    @pyqtSlot(str)
    def triggerUpdate(self, target: str) -> None:
        if not target or self._updating_target:
            return
        self._updating_target = target
        self._live_log_lines = [f"正在启动更新: {target} ..."]
        self._updates_log = "\n".join(self._live_log_lines)
        self._update_progress = {
            "active": True,
            "target": target,
            "stage": "准备更新",
            "percent": 2.0,
            "detail": "正在启动更新任务...",
        }
        self.updatesLogChanged.emit()
        self.updateProgressChanged.emit()
        self.updateStatusChanged.emit()

        def worker() -> None:
            try:
                res = run_update(
                    target,
                    privilege_mode="gui",
                    dry_run=False,
                    progress_cb=lambda ev: (None if self._closing else self._updateProgressReady.emit(ev)),
                )
                out = res.get("output", "") or "更新完成。"
                asset_note = f"（已安装 {res['asset']}）" if res.get("asset") else ""
                if not self._closing:
                    self._updatesLogReady.emit(f"[{target} 更新完成]{asset_note}\n{out}")
                    self._updateRunFinished.emit("info", f"更新完成: {target}{asset_note}", True)
            except Exception as exc:
                if not self._closing:
                    self._updatesLogReady.emit(f"更新失败 ({target}): {exc}")
                    self._updateRunFinished.emit("error", f"更新失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()
