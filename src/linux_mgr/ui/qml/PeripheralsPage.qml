import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: "外设管理"
    property bool narrow: page.width < 720
    readonly property var snap: peripheralsBridge ? peripheralsBridge.mouseData : ({})
    readonly property bool connected: Boolean(snap.connected)
    readonly property bool busy: peripheralsBridge ? peripheralsBridge.busy : false
    readonly property var dev: snap.device || ({})
    readonly property var cfg: snap.settings || ({})
    readonly property var live: snap.live || ({})
    readonly property var caps: snap.capabilities || ({})
    readonly property var link: snap.power_link || ({})
    readonly property var backup: snap.backup || ({})
    readonly property var dpiList: cfg.dpi_stages_x || []
    readonly property int activeStage: cfg.current_dpi_stage !== undefined ? cfg.current_dpi_stage : 0
    readonly property var modeLabels: ({
        office: "办公", balanced: "均衡", firepower: "火力",
        hyperCore: "超核", competitive: "竞技", frenzy: "狂暴"
    })
    property int editDpiValue: dpiList.length > activeStage ? dpiList[activeStage] : 1600
    property int editPressMs: cfg.debounce_press_ms !== undefined ? cfg.debounce_press_ms : 8
    property int editReleaseMs: cfg.debounce_release_ms !== undefined ? cfg.debounce_release_ms : 16
    property int editSleepMin: cfg.sleep_time_minutes !== undefined ? cfg.sleep_time_minutes : 10
    property int editAngle: cfg.sensor_angle !== undefined ? cfg.sensor_angle : 0
    property bool editLinkEnabled: link.power_link_enabled !== undefined ? link.power_link_enabled : true
    property string editAcRate: link.ac_polling_rate || "2000Hz"
    property string editBatteryRate: link.battery_polling_rate || "500Hz"

    Component.onCompleted: {
        if (peripheralsBridge) peripheralsBridge.refresh()
    }

    onCfgChanged: syncEdits()
    onLinkChanged: {
        editLinkEnabled = link.power_link_enabled !== undefined ? link.power_link_enabled : true
        editAcRate = link.ac_polling_rate || "2000Hz"
        editBatteryRate = link.battery_polling_rate || "500Hz"
    }

    function syncEdits() {
        var list = cfg.dpi_stages_x || []
        var st = cfg.current_dpi_stage !== undefined ? cfg.current_dpi_stage : 0
        if (list.length > st) editDpiValue = list[st]
        if (cfg.debounce_press_ms !== undefined) editPressMs = cfg.debounce_press_ms
        if (cfg.debounce_release_ms !== undefined) editReleaseMs = cfg.debounce_release_ms
        if (cfg.sleep_time_minutes !== undefined) editSleepMin = cfg.sleep_time_minutes
        if (cfg.sensor_angle !== undefined) editAngle = cfg.sensor_angle
    }

    function batteryColor(pct) {
        if (pct === undefined || pct === null) return "#8a8f98"
        if (pct <= 20) return "#e05252"
        if (pct <= 45) return "#e08a1e"
        return "#2eb860"
    }

    ResponsiveColumn {
        spacing: Kirigami.Units.largeSpacing

        // Top Overview Card
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 12

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Kirigami.Icon { source: "input-mouse"; implicitWidth: 28; implicitHeight: 28 }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Kirigami.Heading {
                            level: 2
                            text: page.connected ? ("雷柏 " + (dev.model || "VT3 V2")) : "雷柏 VT3 V2"
                        }
                        Controls.Label {
                            opacity: 0.7
                            font.pixelSize: 11
                            text: page.connected
                                ? ((dev.link_mode || "") + " · " + (dev.vendor_id || "") + ":" + (dev.product_id || "")
                                   + (dev.sensor ? " · " + dev.sensor : "")
                                   + (dev.mcu ? " · " + dev.mcu : ""))
                                : (snap.error || "正在检测鼠标…")
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }
                    Controls.BusyIndicator {
                        running: page.busy
                        visible: running
                        implicitWidth: 20
                        implicitHeight: 20
                    }
                    Controls.Button {
                        text: "读取状态"
                        icon.name: "view-refresh"
                        enabled: peripheralsBridge && !page.busy
                        onClicked: peripheralsBridge.refresh()
                    }
                }

                // Live badges row
                GridLayout {
                    visible: page.connected
                    Layout.fillWidth: true
                    columns: page.narrow ? 2 : 4
                    columnSpacing: Kirigami.Units.mediumSpacing
                    rowSpacing: Kirigami.Units.smallSpacing

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 54
                        radius: 10
                        property var pct: page.live.battery_percent
                        property string accent: page.batteryColor(pct)
                        color: Qt.rgba(Qt.color(accent).r, Qt.color(accent).g, Qt.color(accent).b, 0.12)
                        border.width: 1
                        border.color: Qt.rgba(Qt.color(accent).r, Qt.color(accent).g, Qt.color(accent).b, 0.36)
                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 1
                            Controls.Label { text: "电池电量"; opacity: 0.7; font.pixelSize: 11 }
                            Controls.Label {
                                text: parent.parent.pct !== undefined ? (parent.parent.pct + "%") : "未读取"
                                font.bold: true
                                color: parent.parent.accent
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 54
                        radius: 10
                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.05)
                        border.width: 1
                        border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)
                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 1
                            Controls.Label { text: "当前 DPI"; opacity: 0.7; font.pixelSize: 11 }
                            Controls.Label {
                                font.bold: true
                                text: page.dpiList.length > page.activeStage
                                    ? (page.dpiList[page.activeStage] + "（档位 " + (page.activeStage + 1) + "）")
                                    : "-"
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 54
                        radius: 10
                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.05)
                        border.width: 1
                        border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)
                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 1
                            Controls.Label { text: "回报率 / 模式"; opacity: 0.7; font.pixelSize: 11 }
                            Controls.Label {
                                font.bold: true
                                text: (page.cfg.polling_rate_label || "-") + " · " + (page.modeLabels[page.cfg.sensor_mode_preset] || page.cfg.sensor_mode_preset || "-")
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 54
                        radius: 10
                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.05)
                        border.width: 1
                        border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)
                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 1
                            Controls.Label { text: "无线信号 / 状态"; opacity: 0.7; font.pixelSize: 11 }
                            Controls.Label {
                                font.bold: true
                                text: page.live.rf_rssi !== undefined
                                    ? ("RSSI " + page.live.rf_rssi + (page.live.rf_connected ? " · 在线" : " · 休眠"))
                                    : (page.dev.link_mode || "-")
                            }
                        }
                    }
                }

                // Backup actions row
                RowLayout {
                    visible: page.connected
                    Layout.fillWidth: true
                    spacing: 8
                    Controls.Label {
                        Layout.fillWidth: true
                        opacity: 0.65
                        font.pixelSize: 11
                        elide: Text.ElideMiddle
                        text: page.backup.exists
                            ? ("自动备份已就绪" + (page.backup.updated_at ? "（" + page.backup.updated_at + "）" : ""))
                            : "首次写入前会自动备份原始鼠标设置"
                    }
                    Controls.Button {
                        text: "手动备份"
                        enabled: !page.busy
                        onClicked: peripheralsBridge.backupNow()
                    }
                    Controls.Button {
                        text: "恢复备份"
                        enabled: !page.busy && Boolean(page.backup.exists)
                        onClicked: peripheralsBridge.restoreBackup()
                    }
                }
            }
        }

        // DPI Card
        Kirigami.AbstractCard {
            visible: page.connected
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 12
                Kirigami.Heading { level: 3; text: "DPI 档位" }

                Flow {
                    Layout.fillWidth: true
                    spacing: 6
                    Repeater {
                        model: page.dpiList
                        delegate: ChoiceButton {
                            required property int index
                            required property var modelData
                            text: (index + 1) + " · " + modelData
                            checked: index === page.activeStage
                            enabled: !page.busy
                            onClicked: peripheralsBridge.applySetting("dpi_stage", index)
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Controls.Label { text: "当前档位（" + (page.activeStage + 1) + "）DPI：" }
                    Controls.SpinBox {
                        id: dpiSpin
                        from: 50
                        to: 30000
                        stepSize: 50
                        editable: true
                        value: page.editDpiValue
                        onValueModified: page.editDpiValue = value
                    }
                    Controls.Button {
                        text: "应用 DPI"
                        enabled: !page.busy
                        onClicked: peripheralsBridge.applyStageDpi(page.activeStage, page.editDpiValue)
                    }
                    Item { Layout.fillWidth: true }
                    Controls.Label {
                        visible: !page.narrow
                        opacity: 0.65
                        font.pixelSize: 11
                        text: "范围 50–30000"
                    }
                }
            }
        }

        // 2-column grid for Performance & Tracking
        GridLayout {
            visible: page.connected
            Layout.fillWidth: true
            columns: page.narrow ? 1 : 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.largeSpacing

            // Performance
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.preferredWidth: page.narrow ? -1 : 1
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 10
                    Kirigami.Heading { level: 3; text: "性能与回报率" }

                    Controls.Label { text: "回报率"; opacity: 0.75; font.pixelSize: 12 }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: page.caps.polling_rates || []
                            delegate: ChoiceButton {
                                required property string modelData
                                text: modelData
                                checked: page.cfg.polling_rate_label === modelData
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("polling_rate", modelData)
                            }
                        }
                    }

                    Controls.Label { text: "传感器模式（随当前回报率过滤）"; opacity: 0.75; font.pixelSize: 12 }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: page.caps.sensor_modes || []
                            delegate: ChoiceButton {
                                required property var modelData
                                text: modelData.label
                                checked: page.cfg.sensor_mode_preset === modelData.id
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("sensor_mode", modelData.id)
                            }
                        }
                    }

                    Controls.Label { text: "按键扫描率"; opacity: 0.75; font.pixelSize: 12 }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: page.caps.key_scan_rates || []
                            delegate: ChoiceButton {
                                required property string modelData
                                text: modelData
                                checked: page.cfg.key_scan_rate_label === modelData
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("key_scan_rate", modelData)
                            }
                        }
                    }

                    Controls.Label { text: "静默高度（LOD）"; opacity: 0.75; font.pixelSize: 12 }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 5
                        Repeater {
                            model: page.caps.liftoff_scale || []
                            delegate: ChoiceButton {
                                required property int index
                                required property real modelData
                                text: modelData.toFixed(1) + "mm"
                                checked: page.cfg.liftoff_index === (index + 1)
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("liftoff_mm", modelData)
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Controls.Label { text: "传感器角度：" }
                        Controls.SpinBox {
                            from: -30
                            to: 30
                            value: page.editAngle
                            editable: true
                            onValueModified: page.editAngle = value
                        }
                        Controls.Label { text: "°" }
                        Controls.Button {
                            text: "应用"
                            enabled: !page.busy
                            onClicked: peripheralsBridge.applySetting("angle", page.editAngle)
                        }
                    }
                }
            }

            // Tracking & switches
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.preferredWidth: page.narrow ? -1 : 1
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 10
                    Kirigami.Heading { level: 3; text: "跟踪与按键防抖" }

                    Controls.Switch {
                        text: "Motion Sync（同步传感器帧）"
                        checked: Boolean(page.cfg.motion_sync)
                        enabled: !page.busy
                        onToggled: peripheralsBridge.applySetting("motion_sync", checked)
                    }
                    Controls.Switch {
                        text: "玻璃鼠标垫模式"
                        checked: Boolean(page.cfg.glass_tracking)
                        enabled: !page.busy
                        onToggled: peripheralsBridge.applySetting("glass_tracking", checked)
                    }
                    Controls.Switch {
                        text: "直线修正（Angle Snapping）"
                        checked: Boolean(page.cfg.linear_correction)
                        enabled: !page.busy
                        onToggled: peripheralsBridge.applySetting("linear_correction", checked)
                    }
                    Controls.Switch {
                        text: "波纹修正（Ripple Control）"
                        checked: Boolean(page.cfg.ripple_correction)
                        enabled: !page.busy
                        onToggled: peripheralsBridge.applySetting("ripple_correction", checked)
                    }

                    Kirigami.Separator { Layout.fillWidth: true }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 10
                        rowSpacing: 6
                        Controls.Label { text: "按下防抖 (ms)" }
                        Controls.SpinBox {
                            from: 0; to: 32; editable: true
                            value: page.editPressMs
                            onValueModified: page.editPressMs = value
                        }
                        Controls.Label { text: "抬起防抖 (ms)" }
                        Controls.SpinBox {
                            from: 0; to: 32; editable: true
                            value: page.editReleaseMs
                            onValueModified: page.editReleaseMs = value
                        }
                    }
                    Controls.Button {
                        text: "应用防抖延迟"
                        enabled: !page.busy
                        onClicked: peripheralsBridge.applyDebounce(page.editPressMs, page.editReleaseMs)
                    }
                }
            }
        }

        // RF & Sleep Card + Power Linkage Card
        GridLayout {
            Layout.fillWidth: true
            columns: page.narrow ? 1 : 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.largeSpacing

            Kirigami.AbstractCard {
                visible: page.connected
                Layout.fillWidth: true
                Layout.preferredWidth: page.narrow ? -1 : 1
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 10
                    Kirigami.Heading { level: 3; text: "无线与省电" }

                    Controls.Label { text: "通信协议"; opacity: 0.75; font.pixelSize: 12 }
                    RowLayout {
                        spacing: 6
                        Repeater {
                            model: page.caps.rf_protocols || []
                            delegate: ChoiceButton {
                                required property var modelData
                                text: modelData.label
                                checked: page.cfg.rf_protocol_label === modelData.id
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("rf_protocol", modelData.id)
                            }
                        }
                    }

                    Controls.Label { text: "无线策略"; opacity: 0.75; font.pixelSize: 12 }
                    RowLayout {
                        spacing: 6
                        Repeater {
                            model: page.caps.rf_boost_modes || []
                            delegate: ChoiceButton {
                                required property var modelData
                                text: modelData.label
                                checked: (page.cfg.rf_boost_enabled ? "maximum" : "adaptive") === modelData.id
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("rf_boost", modelData.id)
                            }
                        }
                    }

                    RowLayout {
                        spacing: 8
                        Controls.Label { text: "无线休眠：" }
                        Controls.SpinBox {
                            from: 1; to: 60; editable: true
                            value: page.editSleepMin
                            onValueModified: page.editSleepMin = value
                        }
                        Controls.Label { text: "分钟" }
                        Controls.Button {
                            text: "应用"
                            enabled: !page.busy
                            onClicked: peripheralsBridge.applySetting("sleep_time_minutes", page.editSleepMin)
                        }
                    }

                    Controls.Switch {
                        text: "低电量闪灯提醒"
                        checked: Boolean(page.cfg.low_battery_light_enabled)
                        enabled: !page.busy
                        onToggled: peripheralsBridge.applySetting("low_battery_light", checked)
                    }
                }
            }

            // AC/Battery power linkage card (always visible so users can configure offline too)
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.preferredWidth: page.narrow ? -1 : 1
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 10
                    Kirigami.Heading { level: 3; text: "插拔电自动联动" }
                    Controls.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        opacity: 0.7
                        font.pixelSize: 11
                        text: "仅在电脑插入或拔出电源的那一刻切换一次鼠标回报率；平时不会在后台轮询鼠标或显示在托盘里。"
                    }

                    Controls.Switch {
                        text: "开启插拔电自动切换回报率"
                        checked: page.editLinkEnabled
                        onToggled: page.editLinkEnabled = checked
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 10
                        rowSpacing: 8
                        Controls.Label { text: "插电回报率" }
                        Controls.ComboBox {
                            id: acBox
                            model: ["125Hz", "250Hz", "500Hz", "1000Hz", "2000Hz", "4000Hz", "8000Hz"]
                            currentIndex: Math.max(0, model.indexOf(page.editAcRate))
                            onActivated: page.editAcRate = currentText
                        }
                        Controls.Label { text: "拔电回报率" }
                        Controls.ComboBox {
                            id: batBox
                            model: ["125Hz", "250Hz", "500Hz", "1000Hz", "2000Hz", "4000Hz", "8000Hz"]
                            currentIndex: Math.max(0, model.indexOf(page.editBatteryRate))
                            onActivated: page.editBatteryRate = currentText
                        }
                    }

                    RowLayout {
                        spacing: 8
                        Controls.Button {
                            text: "保存联动设置"
                            onClicked: peripheralsBridge.savePowerLink(page.editLinkEnabled, page.editAcRate, page.editBatteryRate)
                        }
                        Controls.Button {
                            text: "立即按当前供电应用"
                            enabled: !page.busy && page.connected
                            onClicked: peripheralsBridge.applyPowerLinkNow()
                        }
                    }
                }
            }
        }
    }
}
