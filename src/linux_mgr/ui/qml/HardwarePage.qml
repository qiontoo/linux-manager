import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page
    title: "硬件快捷控制"
    property bool narrow: page.width < 760

    actions: [
        Kirigami.Action {
            text: "立即刷新"
            icon.name: "view-refresh"
            onTriggered: managerBridge.refreshPower()
        }
    ]

    property var snap: (managerBridge && managerBridge.powerData) ? managerBridge.powerData : ({})
    property var rm: snap.rmechrevo || ({})
    property var driver: rm.driver_status || ({})
    property var warnings: rm.sync_warnings || []
    property var pendingMux: null
    property string colorDraft: ""
    property string colorError: ""
    property var staticSwatches: [
        { name: "红", hex: "#FF0000", r: 255, g: 0, b: 0 },
        { name: "橙", hex: "#FF8000", r: 255, g: 128, b: 0 },
        { name: "黄", hex: "#FFD000", r: 255, g: 208, b: 0 },
        { name: "绿", hex: "#00FF00", r: 0, g: 255, b: 0 },
        { name: "青", hex: "#00FFFF", r: 0, g: 255, b: 255 },
        { name: "蓝", hex: "#0000FF", r: 0, g: 0, b: 255 },
        { name: "紫", hex: "#B000FF", r: 176, g: 0, b: 255 },
        { name: "白", hex: "#FFFFFF", r: 255, g: 255, b: 255 }
    ]
    property var breathingSwatches: [
        { name: "红", hex: "#FF0000", r: 255, g: 0, b: 0 },
        { name: "绿", hex: "#00FF00", r: 0, g: 255, b: 0 },
        { name: "蓝", hex: "#0000FF", r: 0, g: 0, b: 255 },
        { name: "白", hex: "#FFFFFF", r: 255, g: 255, b: 255 }
    ]

    readonly property bool online: Boolean(rm.available)
    readonly property bool fanSupported: page.online && page.hasValue(rm.fan_boost)
    readonly property bool rgbSupported: page.online && page.hasValue(rm.rgb_power)
        && page.hasValue(rm.rgb_brightness) && page.hasValue(rm.rgb_effect_mode)
    readonly property bool rgbLit: page.rgbSupported && Boolean(rm.rgb_power)
        && Number(rm.rgb_brightness || 0) > 0
    readonly property int rgbBrightness: page.hasValue(rm.rgb_brightness) ? Number(rm.rgb_brightness) : 0
    readonly property int rgbEffect: page.hasValue(rm.rgb_effect_mode) ? Number(rm.rgb_effect_mode) : 0
    readonly property var colorSwatches: page.rgbEffect === 2 ? page.breathingSwatches : page.staticSwatches
    readonly property bool muxKnown: rm.gpu_mode_code === "direct" || rm.gpu_mode_code === "hybrid"
    readonly property bool muxSupported: page.online && page.muxKnown && !rm.dgpu_power_unknown
    readonly property bool muxDirect: rm.gpu_mode_code === "direct"
    readonly property bool muxPending: Boolean(rm.pending_gpu_mode)
    readonly property string suggestedMux: (typeof resident !== "undefined" && resident && resident.settings && resident.settings.suggested)
        ? String(resident.settings.suggested)
        : ""
    readonly property string noticeText: {
        if (!page.online) {
            return "rmechrevo 守护服务离线，当前无法读取或修改硬件状态。"
        }
        var parts = []
        if (page.driver && page.driver.ready === false) {
            parts.push("驱动通道尚未就绪")
        }
        if (page.warnings.length > 0) {
            parts.push("同步提示：" + page.warnings.join("；"))
        }
        if (page.hasValue(rm.protocol_version) && Number(rm.protocol_version) < 2) {
            parts.push("协议版本低于 v2，部分控件可能不可用")
        }
        return parts.join(" · ")
    }

    function hasValue(value) {
        return value !== undefined && value !== null
    }

    function hexByte(value) {
        var number = Math.max(0, Math.min(255, Number(value) || 0))
        var text = number.toString(16).toUpperCase()
        return text.length < 2 ? ("0" + text) : text
    }

    function rgbHex() {
        if (!page.hasValue(rm.rgb_r) || !page.hasValue(rm.rgb_g) || !page.hasValue(rm.rgb_b)) {
            return "#FFFFFF"
        }
        return "#" + page.hexByte(rm.rgb_r) + page.hexByte(rm.rgb_g) + page.hexByte(rm.rgb_b)
    }

    function parseHexColor(text) {
        var raw = String(text || "").trim()
        if (raw.charAt(0) === "#") {
            raw = raw.slice(1)
        }
        if (!/^[0-9a-fA-F]{6}$/.test(raw)) {
            return null
        }
        return {
            r: parseInt(raw.slice(0, 2), 16),
            g: parseInt(raw.slice(2, 4), 16),
            b: parseInt(raw.slice(4, 6), 16)
        }
    }

    function effectLabel(mode) {
        if (mode === 1) return "彩虹"
        if (mode === 2) return "呼吸"
        return "常亮"
    }

    function gpuModeLabel() {
        if (!page.online) return "服务离线"
        if (rm.gpu_mode) return rm.gpu_mode
        if (rm.gpu_mode_code === "direct") return "独显直连"
        if (rm.gpu_mode_code === "hybrid") return "混合输出"
        return "未确认"
    }

    function isCurrentColor(swatch) {
        return Number(rm.rgb_r) === Number(swatch.r)
            && Number(rm.rgb_g) === Number(swatch.g)
            && Number(rm.rgb_b) === Number(swatch.b)
    }

    function applyHexColor(text) {
        var color = page.parseHexColor(text)
        if (!color) {
            page.colorError = "请输入 #RRGGBB 格式的颜色"
            return
        }
        if (color.r === 0 && color.g === 0 && color.b === 0) {
            page.colorError = "纯黑会被硬件映射为白色，请使用背光总开关关灯"
            return
        }
        page.colorError = ""
        page.colorDraft = ""
        managerBridge.hardwareAction("SetRgbColor", { "r": color.r, "g": color.g, "b": color.b })
    }

    function selectColor(swatch) {
        page.colorError = ""
        page.colorDraft = ""
        managerBridge.hardwareAction("SetRgbColor", {
            "r": Number(swatch.r),
            "g": Number(swatch.g),
            "b": Number(swatch.b)
        })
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

    component StatusPill: Rectangle {
        property string pillText: ""
        property string dotColor: "#8a8f98"
        property bool tinted: false

        radius: 12
        color: tinted
            ? Qt.rgba(Qt.color(dotColor).r, Qt.color(dotColor).g, Qt.color(dotColor).b, 0.14)
            : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.06)
        border.width: 1
        border.color: tinted
            ? Qt.rgba(Qt.color(dotColor).r, Qt.color(dotColor).g, Qt.color(dotColor).b, 0.42)
            : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.12)
        implicitHeight: 28
        implicitWidth: pillRow.implicitWidth + 20

        RowLayout {
            id: pillRow
            anchors.centerIn: parent
            spacing: 6
            Rectangle {
                width: 8
                height: 8
                radius: 4
                color: dotColor
            }
            Controls.Label {
                text: pillText
                font.bold: tinted
                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 0.5)
                color: tinted ? dotColor : Kirigami.Theme.textColor
            }
        }
    }

    component LockRow: Rectangle {
        id: row
        property string titleText: ""
        property string descriptionText: ""
        property bool active: false
        property bool supported: false
        property string actionName: ""
        property string payloadKey: ""
        property string activeButtonText: "关闭"
        property string inactiveButtonText: "开启"
        property string activeStatusText: "已开启"
        property string inactiveStatusText: "已关闭"

        Layout.fillWidth: true
        implicitHeight: lockLayout.implicitHeight + 20
        radius: 8
        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.04)
        border.width: 1
        border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.09)

        RowLayout {
            id: lockLayout
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: 12
            anchors.rightMargin: 12
            spacing: 10

            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 2
                Controls.Label {
                    text: row.titleText
                    font.bold: true
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
                Controls.Label {
                    text: row.descriptionText
                    opacity: 0.66
                    wrapMode: Text.WordWrap
                    font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                    Layout.fillWidth: true
                }
            }

            Controls.Label {
                text: row.supported
                    ? (row.active ? row.activeStatusText : row.inactiveStatusText)
                    : "不可用"
                color: row.supported ? (row.active ? "#2eb860" : "#8a8f98") : "#8a8f98"
                font.bold: true
                visible: row.width >= 520
            }

            Controls.Button {
                text: row.active ? row.activeButtonText : row.inactiveButtonText
                enabled: row.supported
                onClicked: {
                    var payload = {}
                    payload[row.payloadKey] = !row.active
                    managerBridge.hardwareAction(row.actionName, payload)
                }
            }
        }
    }

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        // Header and support status
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 10

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 2
                    columnSpacing: Kirigami.Units.largeSpacing
                    rowSpacing: Kirigami.Units.smallSpacing

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Kirigami.Heading {
                            level: 2
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: (rm.hardware_info && rm.hardware_info.product_name)
                                || (snap.hardware && snap.hardware.product_name)
                                || "机械革命硬件控制"
                        }
                        Controls.Label {
                            opacity: 0.74
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                            text: "常用硬件开关、单区键盘背光与显卡 MUX 下次启动配置"
                        }
                    }

                    Flow {
                        Layout.alignment: page.narrow ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
                        Layout.fillWidth: page.narrow
                        spacing: 8

                        StatusPill {
                            tinted: page.online
                            dotColor: page.online ? "#2eb860" : "#8a8f98"
                            pillText: page.online ? "rmechrevo 在线" : "rmechrevo 离线"
                        }

                        StatusPill {
                            pillText: page.hasValue(rm.protocol_version)
                                ? ("协议 v" + rm.protocol_version)
                                : "协议未确认"
                        }

                        StatusPill {
                            visible: Boolean(page.driver && page.hasValue(page.driver.ready))
                            tinted: page.driver.ready === true
                            dotColor: page.driver.ready === true ? "#2eb860" : "#e08a1e"
                            pillText: page.driver.ready === true ? "驱动就绪" : "驱动未就绪"
                        }
                    }
                }

                Controls.Label {
                    visible: page.noticeText.length > 0
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#e08a1e"
                    text: page.noticeText
                }
            }
        }

        // Fan boost and MUX
        GridLayout {
            Layout.fillWidth: true
            columns: page.narrow ? 1 : 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.largeSpacing

            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true
                        Kirigami.Heading { level: 3; text: "风扇增强" }
                        Item { Layout.fillWidth: true }
                        StatusPill {
                            tinted: page.fanSupported && Boolean(rm.fan_boost)
                            dotColor: page.fanSupported && Boolean(rm.fan_boost) ? "#e08a1e" : "#8a8f98"
                            pillText: !page.fanSupported
                                ? "当前版本不支持"
                                : (rm.fan_boost ? "暴风强冷已开启" : "暴风强冷已关闭")
                        }
                    }

                    Controls.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        opacity: 0.74
                        text: "提高风扇转速，适合长时间高负载。风噪会增大。"
                    }

                    Controls.Button {
                        Layout.fillWidth: true
                        text: rm.fan_boost ? "关闭暴风强冷" : "开启暴风强冷"
                        icon.name: "weather-windy"
                        highlighted: !Boolean(rm.fan_boost)
                        enabled: page.fanSupported
                        onClicked: managerBridge.hardwareAction("SetFanBoost", {
                            "enabled": !Boolean(rm.fan_boost)
                        })
                    }
                }
            }

            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true
                        Kirigami.Heading { level: 3; text: "显卡 MUX" }
                        Item { Layout.fillWidth: true }
                        StatusPill {
                            tinted: page.muxPending
                            dotColor: page.muxPending ? "#e08a1e" : (page.muxKnown ? "#3daee9" : "#8a8f98")
                            pillText: page.muxPending
                                ? "待重启切换"
                                : (page.muxKnown ? "当前模式已确认" : "模式未确认")
                        }
                    }

                    Controls.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: "当前输出：" + page.gpuModeLabel()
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
            }
        }

        // Keyboard backlight
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 12

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 2
                    columnSpacing: Kirigami.Units.largeSpacing
                    rowSpacing: Kirigami.Units.smallSpacing

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Kirigami.Heading { level: 3; text: "键盘背光" }
                        Rectangle {
                            width: 30
                            height: 30
                            radius: 15
                            color: page.rgbHex()
                            border.width: 1
                            border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.28)
                            opacity: page.rgbLit ? 1 : 0.35
                        }
                    }

                    Flow {
                        Layout.alignment: page.narrow ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
                        Layout.fillWidth: page.narrow
                        spacing: 8

                        StatusPill {
                            tinted: page.rgbLit
                            dotColor: page.rgbLit ? "#3daee9" : "#8a8f98"
                            pillText: !page.rgbSupported
                                ? "当前版本不支持"
                                : (page.rgbLit
                                    ? ("已开启 · " + page.rgbBrightness + "% · " + page.effectLabel(page.rgbEffect))
                                    : "已关闭")
                        }

                        Controls.Button {
                            text: rm.rgb_power ? "关闭键盘背光" : "开启键盘背光"
                            icon.name: "keyboard"
                            enabled: page.rgbSupported
                            onClicked: managerBridge.hardwareAction("SetRgbPower", {
                                "enabled": !Boolean(rm.rgb_power)
                            })
                        }
                    }
                }

                Controls.Label {
                    visible: !page.rgbSupported && page.online
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#e08a1e"
                    text: "当前守护服务未提供单区键盘背光状态，已禁用相关控制。"
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Controls.Label {
                        text: "亮度"
                        font.bold: true
                        Layout.preferredWidth: 52
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: [25, 50, 75, 100]
                            delegate: Controls.Button {
                                required property int modelData
                                text: modelData + "%"
                                highlighted: page.rgbBrightness === modelData
                                enabled: page.rgbLit
                                onClicked: managerBridge.hardwareAction("SetRgbBrightness", {
                                    "percent": modelData
                                })
                            }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Controls.Label {
                        text: "灯效"
                        font.bold: true
                        Layout.preferredWidth: 52
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: [
                                { mode: 0, label: "常亮" },
                                { mode: 1, label: "彩虹" },
                                { mode: 2, label: "呼吸" }
                            ]
                            delegate: Controls.Button {
                                required property var modelData
                                text: modelData.label
                                highlighted: page.rgbEffect === modelData.mode
                                enabled: page.rgbLit
                                onClicked: managerBridge.hardwareAction("SetRgbEffect", {
                                    "effect_mode": modelData.mode
                                })
                            }
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Controls.Label {
                            text: "颜色"
                            font.bold: true
                            Layout.preferredWidth: 52
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            opacity: 0.7
                            elide: Text.ElideRight
                            text: page.rgbEffect === 1
                                ? "彩虹模式由硬件自动循环颜色"
                                : (page.rgbEffect === 2
                                    ? "呼吸模式仅支持红、绿、蓝、白四种固定颜色"
                                    : ("当前颜色 " + page.rgbHex()))
                        }
                    }

                    Flow {
                        Layout.fillWidth: true
                        Layout.leftMargin: 62
                        spacing: 10
                        visible: page.rgbEffect !== 1

                        Repeater {
                            model: page.colorSwatches
                            delegate: Rectangle {
                                id: swatch
                                required property var modelData
                                width: 32
                                height: 32
                                radius: 16
                                color: modelData.hex
                                opacity: (page.rgbLit && page.rgbEffect !== 1) ? 1 : 0.35
                                border.width: page.isCurrentColor(modelData) ? 3 : 1
                                border.color: page.isCurrentColor(modelData)
                                    ? Kirigami.Theme.highlightColor
                                    : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.35)

                                Controls.ToolTip.visible: hoverArea.containsMouse
                                Controls.ToolTip.text: modelData.name

                                MouseArea {
                                    id: hoverArea
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    enabled: page.rgbLit && page.rgbEffect !== 1
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: page.selectColor(swatch.modelData)
                                }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: 62
                        spacing: 8
                        visible: page.rgbEffect === 0

                        Controls.TextField {
                            id: colorField
                            Layout.preferredWidth: 138
                            placeholderText: "#RRGGBB"
                            text: page.colorDraft.length > 0 ? page.colorDraft : page.rgbHex()
                            enabled: page.rgbLit && page.rgbEffect === 0
                            onTextEdited: page.colorDraft = text
                            onAccepted: page.applyHexColor(text)
                        }

                        Controls.Button {
                            text: "应用颜色"
                            enabled: page.rgbLit && page.rgbEffect === 0
                            onClicked: page.applyHexColor(colorField.text)
                        }
                    }

                    Controls.Label {
                        visible: page.colorError.length > 0
                        Layout.leftMargin: 62
                        color: "#d94343"
                        wrapMode: Text.WordWrap
                        text: page.colorError
                    }
                }
            }
        }

        // Key and touchpad locks
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 10

                RowLayout {
                    Layout.fillWidth: true
                    Kirigami.Heading { level: 3; text: "键锁与触控板" }
                    Item { Layout.fillWidth: true }
                    StatusPill {
                        pillText: page.online ? "rmechrevo 硬件开关" : "服务离线"
                    }
                }

                LockRow {
                    titleText: "Fn 键翻转"
                    descriptionText: page.hasValue(rm.fn_lock)
                        ? "开启后 F1–F12 默认使用多媒体功能"
                        : "当前守护服务未提供 Fn 锁状态"
                    active: Boolean(rm.fn_lock)
                    supported: page.online && page.hasValue(rm.fn_lock)
                    actionName: "SetFnLock"
                    payloadKey: "enabled"
                    activeButtonText: "关闭 Fn 翻转"
                    inactiveButtonText: "开启 Fn 翻转"
                    activeStatusText: "已开启"
                    inactiveStatusText: "已关闭"
                }

                LockRow {
                    titleText: "Win 键锁定"
                    descriptionText: page.hasValue(rm.win_lock)
                        ? "锁定 Super/Win 键，避免游戏中误触"
                        : "当前守护服务未提供 Win 键锁状态"
                    active: Boolean(rm.win_lock)
                    supported: page.online && page.hasValue(rm.win_lock)
                    actionName: "SetWinLock"
                    payloadKey: "locked"
                    activeButtonText: "解锁 Win 键"
                    inactiveButtonText: "锁定 Win 键"
                    activeStatusText: "已锁定"
                    inactiveStatusText: "未锁定"
                }

                LockRow {
                    titleText: "内置触控板"
                    descriptionText: page.hasValue(rm.touchpad_disabled)
                        ? "禁用内置触控板，适合外接鼠标时使用"
                        : "当前守护服务未提供触控板状态"
                    active: Boolean(rm.touchpad_disabled)
                    supported: page.online && page.hasValue(rm.touchpad_disabled)
                    actionName: "SetTouchpadDisable"
                    payloadKey: "disabled"
                    activeButtonText: "启用触控板"
                    inactiveButtonText: "禁用触控板"
                    activeStatusText: "已禁用"
                    inactiveStatusText: "已启用"
                }
            }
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
            if (page.pendingMux) {
                managerBridge.hardwareAction("SwitchGpuMode", {
                    "to_direct": Boolean(page.pendingMux.toDirect)
                })
            }
            page.pendingMux = null
        }
        onRejected: page.pendingMux = null
    }
}
