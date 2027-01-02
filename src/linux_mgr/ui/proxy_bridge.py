from __future__ import annotations

import threading
from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

from linux_mgr.modules.proxy.service import (
    fetch_exit_ip,
    get_proxy_delay,
    proxy_service_action,
    proxy_status,
    select_fastest_in_group,
    select_proxy,
    set_auto_update,
    set_proxy_mode,
    update_subscription,
)


class ProxyBridge(QObject):
    dataChanged = pyqtSignal()
    busyChanged = pyqtSignal()
    delaysChanged = pyqtSignal()
    exitIpChanged = pyqtSignal()
    toastMessage = pyqtSignal(str, str)
    _ready = pyqtSignal(object, str, str)
    _delayReady = pyqtSignal(str, object)
    _exitIpReady = pyqtSignal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._data: dict[str, Any] = {}
        self._delays: dict[str, Any] = {}
        self._exit_ip: dict[str, Any] = {}
        self._busy = False
        self._ready.connect(self._finish)
        self._delayReady.connect(self._on_delay)
        self._exitIpReady.connect(self._on_exit_ip)

    @pyqtProperty("QVariantMap", notify=dataChanged)
    def proxyData(self) -> dict[str, Any]:
        return self._data

    @pyqtProperty("QVariantMap", notify=delaysChanged)
    def delays(self) -> dict[str, Any]:
        return self._delays

    @pyqtProperty("QVariantMap", notify=exitIpChanged)
    def exitIp(self) -> dict[str, Any]:
        return self._exit_ip

    @pyqtSlot(object)
    def _on_exit_ip(self, data: Any) -> None:
        if isinstance(data, dict):
            self._exit_ip = data
            self.exitIpChanged.emit()
            if data.get("ok"):
                loc = " ".join(x for x in (data.get("country"), data.get("city")) if x)
                self.toastMessage.emit("info", f"当前出口：{data['ip']}" + (f"（{loc}）" if loc else ""))
            else:
                self.toastMessage.emit("error", f"出口 IP 查询失败：{data.get('error', '')}")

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

    @pyqtSlot(str, object)
    def _on_delay(self, node: str, val: Any) -> None:
        updated = dict(self._delays)
        updated[node] = val
        self._delays = updated
        self.delaysChanged.emit()

    @pyqtSlot()
    def refresh(self) -> None:
        self._run_async(lambda: (proxy_status(include_proxies=True), "", ""))

    @pyqtSlot(str)
    def serviceAction(self, action: str) -> None:
        labels = {"start": "已启动 mihomo 代理", "stop": "已停止 mihomo 代理", "restart": "已重启 mihomo 代理"}
        self._run_async(lambda: (proxy_service_action(action), "info", labels.get(action, "操作完成")))

    @pyqtSlot(str)
    def setMode(self, mode: str) -> None:
        labels = {"rule": "规则", "global": "全局", "direct": "直连"}
        self._run_async(
            lambda: (
                {**self._data, **set_proxy_mode(mode), "groups": self._data.get("groups", [])}
                if self._data
                else proxy_status(include_proxies=True),
                "info",
                f"已切换到{labels.get(mode, mode)}模式",
            )
        )

    @pyqtSlot(str, str)
    def selectNode(self, group: str, node: str) -> None:
        self._run_async(lambda: (select_proxy(group, node), "info", f"{group} → {node}"))

    @pyqtSlot(str)
    def testDelay(self, node: str) -> None:
        def worker() -> None:
            res = get_proxy_delay(node)
            val = res["delay"] if res.get("ok") else -1
            try:
                self._delayReady.emit(node, val)
            except RuntimeError:
                return

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str)
    def testGroupDelays(self, group_name: str) -> None:
        groups = self._data.get("groups") or []
        target = next((g for g in groups if g.get("name") == group_name), None)
        if not target:
            return
        nodes = [n.get("name", "") for n in (target.get("nodes") or []) if n.get("name")]

        def worker() -> None:
            for node in nodes[:24]:
                res = get_proxy_delay(node, timeout_ms=3000)
                val = res["delay"] if res.get("ok") else -1
                try:
                    self._delayReady.emit(node, val)
                except RuntimeError:
                    return

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot()
    def updateSub(self) -> None:
        def task():
            res = update_subscription()
            status = proxy_status(include_proxies=True)
            note = res.get("message") or f"已刷新 {len(res.get('updated', []))} 项订阅/规则"
            if res.get("errors"):
                return status, "error", f"{note}（部分失败：{'；'.join(res['errors'])}）"
            return status, "info", note

        self._run_async(task)

    @pyqtSlot(str)
    def selectFastest(self, group_name: str) -> None:
        def task():
            res = select_fastest_in_group(group_name)
            for node, ms in (res.get("delays") or {}).items():
                try:
                    self._delayReady.emit(node, ms)
                except RuntimeError:
                    break
            if res.get("best_node"):
                verb = "已切换至最快节点" if res.get("switched") else "当前组最快节点"
                return res["status"], "info", f"{verb}：{res['best_node']}（{res['best_delay']} ms）"
            return res["status"], "error", "该组没有可用节点（全部超时）"

        self._run_async(task)

    @pyqtSlot()
    def checkExitIp(self) -> None:
        def worker() -> None:
            res = fetch_exit_ip()
            try:
                self._exitIpReady.emit(res)
            except RuntimeError:
                return

        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(bool)
    def setAutoUpdate(self, enabled: bool) -> None:
        def task():
            st = set_auto_update(enabled)
            data = dict(self._data)
            data["auto_update_enabled"] = bool(st.get("enabled"))
            return data, "info", "已开启每日自动更新订阅" if st.get("enabled") else "已关闭自动更新订阅"

        self._run_async(task)
