import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.AbstractCard {
    id: page
    required property var rm
    padding: 14
    readonly property bool online: Boolean(rm.available)
    property var pendingMux: null
    readonly property bool muxKnown: rm.gpu_mode_code === "direct" || rm.gpu_mode_code === "hybrid"
    readonly property bool muxSupported: page.online && page.muxKnown && !rm.dgpu_power_unknown
    readonly property bool muxDirect: rm.gpu_mode_code === "direct"
    readonly property bool muxPending: Boolean(rm.pending_gpu_mode)
    readonly property string suggestedMux: (typeof resident !== "undefined" && resident && resident.settings && resident.settings.suggested)
        ? String(resident.settings.suggested)
        : ""

    function gpuModeLabel() {
        if (!page.online) return "服务离线"
        if (rm.gpu_mode) return rm.gpu_mode
        if (rm.gpu_mode_code === "direct") return "独显直连"
        if (rm.gpu_mode_code === "hybrid") return "混合输出"
        return "未确认"
    }

    function muxButtonEnabled(toDirect) {
        if (!page.muxSupported) {
            return false
        }
        if (page.muxPending) {
            return Boolean(toDirect) === page.muxDirect
        }
        return Boolean(toDirect) !== page.muxDirect
    }

    function muxButtonText(toDirect, label) {
        var target = Boolean(toDirect)
        if (page.muxPending) {
            return target === page.muxDirect ? ("取消待切换 · 保持" + label) : ("待重启生效 · " + label)
        }
        if (page.muxKnown && target === page.muxDirect) {
            return "当前 · " + label
        }
        var recommended = (target && page.suggestedMux === "direct") || (!target && page.suggestedMux === "hybrid")
        return recommended ? ("切换至" + label + "（当前推荐）") : ("切换至" + label)
    }

    function muxButtonHighlighted(toDirect) {
        if (!page.muxButtonEnabled(toDirect)) {
            return false
        }
        if (page.muxPending) {
            return true
        }
        var target = Boolean(toDirect)
        if (page.suggestedMux === "direct") {
            return target
        }
        if (page.suggestedMux === "hybrid") {
            return !target
        }
        return true
    }

    function requestMuxChange(toDirect) {
        var target = Boolean(toDirect)
        var cancel = page.muxPending && target === page.muxDirect
        page.pendingMux = {
            toDirect: target,
            cancel: cancel,
            label: target ? "独显直连" : "混合输出"
        }
        muxConfirmDialog.open()
    }

    contentItem: ColumnLayout {
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            Kirigami.Icon { source: "video-display"; implicitHeight: 24; implicitWidth: 24 }
            Kirigami.Heading { level: 2; text: page.gpuModeLabel(); Layout.fillWidth: true; wrapMode: Text.Wrap }
            Controls.Label { text: page.muxPending ? "待重启" : "MUX"; opacity: 0.75 }
        }

        Controls.Label {
            visible: page.muxPending
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#e08a1e"
            font.bold: true
            text: "下次启动将切换为：" + (rm.pending_gpu_mode || "")
        }

        Controls.Label {
            visible: !page.muxPending && page.suggestedMux.length > 0
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Kirigami.Theme.highlightColor
            font.bold: true
            text: "按当前供电与性能模式，推荐切换至" + (page.suggestedMux === "direct" ? "独显直连" : "混合输出")
        }

        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            opacity: 0.74
            text: "重启后生效。独显直连时，拔电或切换办公模式也会继续使用独显。"
        }

        Flow {
            Layout.fillWidth: true
            spacing: 8

            Controls.Button {
                text: page.muxButtonText(false, "混合输出")
                highlighted: page.muxButtonHighlighted(false)
                enabled: page.muxButtonEnabled(false)
                onClicked: page.requestMuxChange(false)
            }

            Controls.Button {
                text: page.muxButtonText(true, "独显直连")
                highlighted: page.muxButtonHighlighted(true)
                enabled: page.muxButtonEnabled(true)
                onClicked: page.requestMuxChange(true)
            }
        }

        Controls.CheckBox {
            visible: typeof resident !== "undefined" && !!resident
            checked: visible && !!resident.settings.smart
            text: "根据供电和性能模式提醒切换显卡"
            onClicked: resident.configure("smart", checked ? "on" : "off")
        }
        Controls.Button {
            visible: page.online && (rm.gpu_mode_code === "hybrid" || page.restorePower)
            enabled: page.restorePower || !page.muxPending
            text: page.restorePower ? "恢复独显供电…" : "手动切断独显供电…"
            onClicked: {
                runtimeDialog.restore = page.restorePower
                runtimeDialog.open()
            }
        }
        Controls.Button {
            visible: page.muxPending
            text: "打开 KDE 重启确认…"
            icon.name: "system-reboot"
            highlighted: true
            onClicked: { if (typeof resident !== "undefined" && resident) resident.promptReboot() }
        }
        Controls.Label {
            visible: page.online && !page.muxKnown && !page.restorePower
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#e08a1e"
            text: "显示拓扑未确认，已禁用 MUX 写入以避免黑屏。"
        }
    }

    readonly property bool restorePower: rm.gpu_mode_code === "integrated_only" || Boolean(rm.dgpu_power_unknown)
    Controls.Dialog {
        id: runtimeDialog
        implicitHeight: 218
        property bool restore: false
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: Math.min(460, page.width - 24)
        title: restore ? "恢复独显供电？" : "确认切断独显供电？"
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        contentItem: Controls.Label {
            wrapMode: Text.WordWrap
            text: runtimeDialog.restore ? "重新接通独显。之后系统可按需启用它。" :
                "请先保存工作，断开外接显示器并关闭使用独显的应用。手动断电可能令桌面黑屏或程序崩溃，日常省电建议让独显自行休眠。"
        }
        onAccepted: if (restore === page.restorePower) managerBridge.hardwareAction("SetDgpuRuntimePower", {"confirmed": true, "power_on": restore})
    }

    Controls.Dialog {
        id: muxConfirmDialog
        objectName: "muxConfirmDialog"
        implicitHeight: 230
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        closePolicy: Controls.Popup.CloseOnEscape
        width: Math.min(460, page.width - 24)
        title: page.pendingMux && page.pendingMux.cancel
            ? "确认取消 MUX 待重启切换？"
            : "确认切换 MUX 显卡模式？"
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel

        contentItem: Controls.Label {
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: {
                if (!page.pendingMux) return ""
                if (page.pendingMux.cancel) {
                    return "将把下次启动的显示输出恢复为当前的「" + page.pendingMux.label
                        + "」。此操作只取消待生效切换，当前会话不会改变。"
                }
                return "将把下次启动的显示输出设为「" + page.pendingMux.label
                    + "」，必须重启电脑后才生效。选用独显直连后，自动切回核显的功能将暂停。"
            }
        }

        onAccepted: {
            if (page.pendingMux && page.muxButtonEnabled(page.pendingMux.toDirect)
                    && page.pendingMux.cancel === page.muxPending) {
                managerBridge.hardwareAction("SwitchGpuMode", {
                    "to_direct": Boolean(page.pendingMux.toDirect)
                })
            }
            page.pendingMux = null
        }
        onRejected: page.pendingMux = null
    }
}
