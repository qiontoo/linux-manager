from __future__ import annotations

import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QDesktopServices

from linux_mgr.core.config import load_config
from linux_mgr.modules.power.service import (
    get_power_snapshot,
    set_cpu_boost,
    set_refresh_rate,
    switch_chassis_mode,
)
from linux_mgr.modules.scripts.service import (
    list_items as list_script_items,
    read_item_content,
    read_item_logs,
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
    availableUpdatesChanged = pyqtSignal()
    discoveredAppsChanged = pyqtSignal()
    _checkFinished = pyqtSignal(str)
    toastMessage = pyqtSignal(str, str)  # (level, message)
    _powerPayloadReady = pyqtSignal(object)
    _scriptsPayloadReady = pyqtSignal(object)
    _detailReady = pyqtSignal(str, str, str)  # (item_id, content, logs)
    _servicesPayloadReady = pyqtSignal(object)
    _serviceDetailReady = pyqtSignal(str, object, str)  # (unit_key, detail, logs)
    _appsPayloadReady = pyqtSignal(object)
    _updatesLogReady = pyqtSignal(str)
    _availableUpdatesReady = pyqtSignal(object)
    _discoveredAppsReady = pyqtSignal(object)
    _appsMutationDone = pyqtSignal(str, str)  # (level, message)
    _actionFinished = pyqtSignal(str, str, bool)  # (level, message, should_refresh)
    _serviceActionFinished = pyqtSignal(str, str, str, str)  # (level, message, target, scope)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        cfg = load_config()
        self._poll_ms = int(cfg["general"].get("poll_interval_ms", 2000))
        self._power: dict[str, Any] = {}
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
        self._updates_log: str = "正在自动检查更新（APT / Snap / Flatpak / 重点软件 GitHub 版本）..."
        self._polling_power = False
        self._checking_updates = False
        self._update_status = ""
        self._checkFinished.connect(self._finish_check)
        self._closing = False

        self._powerPayloadReady.connect(self._on_power_ready)
        self._scriptsPayloadReady.connect(self._on_scripts_ready)
        self._detailReady.connect(self._on_detail_ready)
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
        self._timer.start()

        self.refreshPower()
        self.refreshScripts()
        self.refreshApps("managed")
        self.discoverApps()
        self._start_update_check("all", notify_if_clean=False)

    def shutdown(self) -> None:
        self._closing = True
        if self._timer.isActive():
            self._timer.stop()

    @pyqtProperty("QVariantMap", notify=powerChanged)
    def powerData(self) -> dict[str, Any]:
        return self._power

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
                self._powerPayloadReady.emit(snap)
            except Exception as exc:
                self._actionFinished.emit("error", f"刷新电源数据失败: {exc}", False)
            finally:
                self._polling_power = False

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(object)
    def _on_power_ready(self, snap: dict[str, Any]) -> None:
        self._power = snap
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
        if should_refresh:
            self.refreshPower()

    @pyqtSlot(str)
    def setChassisMode(self, mode: str) -> None:
        def worker() -> None:
            try:
                res = switch_chassis_mode(mode, dry_run=False)
                self._actionFinished.emit("info", f"机身模式已切换: {res['mode']} ({res['status']})", True)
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
                    update_cmd=str(candidate.get("update_cmd") or ""),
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
                        update_cmd=str(cand.get("update_cmd") or ""),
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

    @pyqtProperty(str, notify=updateStatusChanged)
    def updateStatus(self) -> str:
        return self._update_status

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
        self._update_status = "正在刷新 APT 索引并检查更新…" if refresh_apt else "正在检查更新…"
        self.updateStatusChanged.emit()
        self._updatesLogReady.emit("正在刷新 APT 索引并检查更新，请稍候..." if refresh_apt else "正在检查更新，请稍候...")

        def worker() -> None:
            try:
                report = check_updates(source=source, refresh_apt=refresh_apt, privilege_mode="gui")
                s = report["summary"]
                lines = [
                    f"检查完成：APT 可更新 {s['apt_count']} 项 | Snap {s['snap_count']} 项 | Flatpak {s['flatpak_count']} 项 | 重点软件可更新 {s['managed_updates_count']} 项",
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
                if report["managed_updates"]:
                    lines.append("\n[重点软件 GitHub 版本对比]")
                    for m in report["managed_updates"]:
                        mark = "有新版本" if m["has_update"] else "未发现更新"
                        if m["latest_version"] == "查询失败" or m["current_version"] == "未知":
                            mark = "无法比较"
                        lines.append(f"  - {m['name']}: 本地 {m['current_version']} | 最新 {m['latest_version']} ({mark})")
                if report.get("managed_manual"):
                    lines.append(f"\n[闭源 / 内置更新软件 ({len(report['managed_manual'])} 项)]")
                    for m in report["managed_manual"]:
                        lines.append(f"  - {m['name']}: 本地 {m['current_version']} | {m['update_note']}")

                unified_updates: list[dict[str, Any]] = []
                for item in report["apt_upgradable"]:
                    unified_updates.append(
                        {
                            "id": item["id"],
                            "name": item["name"],
                            "group": "APT 可更新",
                            "source": "apt",
                            "version": item.get("description", ""),
                            "description": f"APT 包可更新：{item.get('description', '')}",
                            "install_dir": "/usr/bin",
                            "update_target": "apt",
                        }
                    )
                for item in report["snap_updates"]:
                    unified_updates.append(
                        {
                            "id": f"snap:{item['name']}",
                            "name": item["name"],
                            "group": "Snap 可更新",
                            "source": "snap",
                            "version": f"-> {item['latest_version']}",
                            "description": f"Snap 可刷新到 {item['latest_version']}",
                            "install_dir": f"/snap/{item['name']}/current",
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
                            "version": f"-> {item['latest_version']}",
                            "description": f"Flatpak 可更新到 {item['latest_version']}",
                            "install_dir": "",
                            "update_target": "flatpak",
                        }
                    )
                for m in report["managed_updates"]:
                    if m.get("has_update"):
                        unified_updates.append(
                            {
                                "id": m["id"],
                                "name": m["name"],
                                "group": "重点软件可更新",
                                "source": "github",
                                "github_repo": m["github_repo"],
                                "version": f"{m['current_version']} -> {m['latest_version']}",
                                "description": f"GitHub ({m['github_repo']}) 有新版本 {m['latest_version']}",
                                "install_dir": "",
                                "update_cmd": m.get("update_cmd", ""),
                                "update_target": m["id"] if m.get("update_cmd") else "",
                            }
                        )

                if self._closing:
                    return
                self._availableUpdatesReady.emit(unified_updates)
                self._updatesLogReady.emit("\n".join(lines))
                total_updates = (
                    s["apt_count"]
                    + s["snap_count"]
                    + s["flatpak_count"]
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

    @pyqtSlot(str)
    def triggerUpdate(self, target: str) -> None:
        self._updatesLogReady.emit(f"正在执行更新 ({target})，请稍候...")

        def worker() -> None:
            try:
                res = run_update(target, privilege_mode="gui", dry_run=False)
                out = res.get("output", "") or "更新完成。"
                self._updatesLogReady.emit(f"[{target} 更新输出]\n{out}")
                self._actionFinished.emit("info", f"更新完成: {target}", False)
            except Exception as exc:
                self._updatesLogReady.emit(f"更新失败 ({target}): {exc}")
                self._actionFinished.emit("error", f"更新失败: {exc}", False)

        threading.Thread(target=worker, daemon=True).start()
