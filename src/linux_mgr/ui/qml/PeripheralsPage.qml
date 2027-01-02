import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: "外设管理"
    property bool narrow: page.width < 760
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
    readonly property color accent: Kirigami.Theme.highlightColor
    readonly property color ink: Kirigami.Theme.textColor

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

    function modeText(id) {
        return modeLabels[id] || id || "—"
    }

    // --- Reusable styled primitives ---
    component IconBadge: Rectangle {
        property string iconName: "input-mouse"
        property color tint: page.accent
        property int boxSize: 32
        implicitWidth: boxSize
        implicitHeight: boxSize
        radius: Math.round(boxSize * 0.28)
        color: Qt.alpha(tint, 0.14)
        border.width: 1
        border.color: Qt.alpha(tint, 0.25)
        Kirigami.Icon {
            anchors.centerIn: parent
            source: parent.iconName
            fallback: "input-mouse"
            isMask: true
            color: parent.tint
            implicitWidth: Math.round(parent.boxSize * 0.56)
            implicitHeight: Math.round(parent.boxSize * 0.56)
        }
    }

    component StatusPill: Rectangle {
        property string pillText: ""
        property color dotColor: "#8a8f98"
        property bool tinted: false
        radius: 11
        implicitHeight: 22
        implicitWidth: row.implicitWidth + 16
        color: tinted ? Qt.alpha(dotColor, 0.14) : Qt.alpha(page.ink, 0.06)
        border.width: 1
        border.color: tinted ? Qt.alpha(dotColor, 0.36) : Qt.alpha(page.ink, 0.12)
        RowLayout {
            id: row
            anchors.centerIn: parent
            spacing: 5
            Rectangle { width: 6; height: 6; radius: 3; color: dotColor }
            Controls.Label {
                text: pillText
                font.pixelSize: 11
                font.weight: tinted ? Font.DemiBold : Font.Normal
                color: tinted ? dotColor : page.ink
            }
        }
    }

    component CardHeader: RowLayout {
        property string titleText: ""
        property string subText: ""
        property string iconName: "input-mouse"
        property color tint: page.accent
        Layout.fillWidth: true
        spacing: 10
        IconBadge { iconName: parent.iconName; tint: parent.tint; boxSize: 30 }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 0
            Controls.Label {
                text: parent.parent.titleText
                font.pixelSize: 14
                font.bold: true
            }
            Controls.Label {
                visible: parent.parent.subText.length > 0
                text: parent.parent.subText
                font.pixelSize: 11
                opacity: 0.62
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
        }
    }

    component MetricTile: Rectangle {
        property string titleText: ""
        property string valueText: "—"
        property string subText: ""
        property color valueColor: page.ink
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        Layout.preferredWidth: page.narrow ? -1 : 1
        implicitHeight: 74
        radius: 10
        color: Qt.alpha(page.ink, 0.04)
        border.width: 1
        border.color: Qt.alpha(page.ink, 0.09)
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 11
            spacing: 2
            Controls.Label {
                text: titleText
                font.pixelSize: 11
                opacity: 0.62
            }
            Controls.Label {
                text: valueText
                font.pixelSize: 17
                font.weight: Font.DemiBold
                color: valueColor
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            Controls.Label {
                visible: subText.length > 0
                text: subText
                font.pixelSize: 10
                opacity: 0.56
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
        }
    }

    component PillOption: Controls.AbstractButton {
        id: opt
        property color tint: page.accent
        property string subText: ""
        implicitHeight: subText.length > 0 ? 44 : 30
        implicitWidth: Math.max(58, contentCol.implicitWidth + 22)
        background: Rectangle {
            radius: 8
            color: opt.checked ? Qt.alpha(opt.tint, 0.18)
                : opt.hovered ? Qt.alpha(page.ink, 0.09)
                : Qt.alpha(page.ink, 0.04)
            border.width: 1
            border.color: opt.checked ? Qt.alpha(opt.tint, 0.58)
                : opt.visualFocus ? opt.tint
                : Qt.alpha(page.ink, 0.10)
            Behavior on color { ColorAnimation { duration: 120 } }
        }
        contentItem: ColumnLayout {
            id: contentCol
            spacing: 0
            Controls.Label {
                Layout.alignment: Qt.AlignHCenter
                text: opt.text
                font.pixelSize: 12
                font.weight: opt.checked ? Font.DemiBold : Font.Normal
                color: opt.checked ? opt.tint : page.ink
            }
            Controls.Label {
                visible: opt.subText.length > 0
                Layout.alignment: Qt.AlignHCenter
                text: opt.subText
                font.pixelSize: 10
                opacity: opt.checked ? 0.85 : 0.58
                color: page.ink
            }
        }
    }

    component ToggleRow: Rectangle {
        id: trow
        property string titleText: ""
        property string descText: ""
        property bool checked: false
        property bool controlEnabled: true
        signal toggledState(bool value)
        Layout.fillWidth: true
        implicitHeight: rowLayout.implicitHeight + 16
        radius: 10
        color: Qt.alpha(page.ink, trow.checked ? 0.06 : 0.03)
        border.width: 1
        border.color: trow.checked ? Qt.alpha(page.accent, 0.28) : Qt.alpha(page.ink, 0.08)
        Behavior on color { ColorAnimation { duration: 140 } }

        RowLayout {
            id: rowLayout
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 10
            anchors.topMargin: 8
            anchors.bottomMargin: 8
            spacing: 10
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 1
                Controls.Label {
                    text: trow.titleText
                    font.pixelSize: 13
                    font.weight: Font.Medium
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
                Controls.Label {
                    visible: trow.descText.length > 0
                    text: trow.descText
                    font.pixelSize: 11
                    opacity: 0.58
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }
            Controls.Switch {
                checked: trow.checked
                enabled: trow.controlEnabled
                onToggled: trow.toggledState(checked)
            }
        }
    }

    ResponsiveColumn {
        spacing: Kirigami.Units.largeSpacing

        // === HERO OVERVIEW CARD ===
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: 16
            contentItem: ColumnLayout {
                spacing: 14

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12
                    IconBadge { iconName: "input-mouse"; tint: page.connected ? "#3daee9" : "#8a8f98"; boxSize: 44 }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Kirigami.Heading {
                                level: 2
                                text: page.connected ? ("雷柏 " + (dev.model || "VT3 V2")) : "雷柏 VT3 V2"
                            }
                            StatusPill {
                                visible: page.connected
                                tinted: true
                                dotColor: page.live.rf_connected === false ? "#e08a1e" : "#2eb860"
                                pillText: page.live.rf_connected === false ? "休眠中" : "已连接"
                            }
                        }
                        Flow {
                            Layout.fillWidth: true
                            spacing: 6
                            StatusPill {
                                visible: page.connected && Boolean(dev.link_mode)
                                dotColor: "#3daee9"
                                pillText: dev.link_mode || ""
                            }
                            StatusPill {
                                visible: page.connected && page.live.rf_rssi !== undefined
                                dotColor: page.live.rf_rssi >= 30 ? "#2eb860" : "#e08a1e"
                                pillText: "信号 " + page.live.rf_rssi
                            }
                            Controls.Label {
                                visible: page.connected
                                opacity: 0.58
                                font.pixelSize: 11
                                font.family: "monospace"
                                height: 22
                                verticalAlignment: Text.AlignVCenter
                                text: (dev.vendor_id || "") + ":" + (dev.product_id || "")
                                    + (dev.sensor ? " · " + dev.sensor : "")
                                    + (dev.mcu ? " · " + dev.mcu : "")
                            }
                            Controls.Label {
                                visible: !page.connected
                                opacity: 0.72
                                font.pixelSize: 12
                                text: snap.error || "正在检测雷柏 VT3 V2…"
                                wrapMode: Text.WordWrap
                            }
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

                // Ring gauge + key stats row
                GridLayout {
                    visible: page.connected
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 4
                    columnSpacing: 12
                    rowSpacing: 10

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.preferredWidth: page.narrow ? -1 : 1
                        implicitHeight: 74
                        radius: 10
                        property var pct: page.live.battery_percent
                        property string tint: page.batteryColor(pct)
                        color: Qt.alpha(Qt.color(tint), 0.10)
                        border.width: 1
                        border.color: Qt.alpha(Qt.color(tint), 0.28)
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 12
                            spacing: 10
                            RingGauge {
                                ringSize: 52
                                strokeWidth: 5
                                value: parent.parent.pct !== undefined ? parent.parent.pct : 0
                                maxValue: 100
                                accentColor: parent.parent.tint
                                centerText: parent.parent.pct !== undefined ? (parent.parent.pct + "%") : "--"
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Controls.Label { text: "电池电量"; font.pixelSize: 11; opacity: 0.68 }
                                Controls.Label {
                                    text: page.dev.battery_mah ? (page.dev.battery_mah + " mAh") : "无线电池"
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    opacity: 0.88
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                            }
                        }
                    }

                    MetricTile {
                        titleText: "当前 DPI"
                        valueText: page.dpiList.length > page.activeStage ? String(page.dpiList[page.activeStage]) : "—"
                        subText: "第 " + (page.activeStage + 1) + " / " + (page.dpiList.length || 7) + " 档"
                    }

                    MetricTile {
                        titleText: "回报率与模式"
                        valueText: page.cfg.polling_rate_label || "—"
                        subText: "模式 · " + page.modeText(page.cfg.sensor_mode_preset)
                    }

                    MetricTile {
                        titleText: "按键与休眠"
                        valueText: page.cfg.key_scan_rate_label || "—"
                        subText: "休眠 " + (page.cfg.sleep_time_minutes !== undefined ? page.cfg.sleep_time_minutes : "—") + " 分钟 · 静默 " + (page.cfg.liftoff_label || "—")
                    }
                }

                // Footer strip: backup & restore
                Rectangle {
                    visible: page.connected
                    Layout.fillWidth: true
                    implicitHeight: 40
                    radius: 8
                    color: Qt.alpha(page.ink, 0.03)
                    border.width: 1
                    border.color: Qt.alpha(page.ink, 0.07)
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 8
                        spacing: 8
                        Kirigami.Icon {
                            source: page.backup.exists ? "emblem-checked" : "document-save"
                            implicitWidth: 16; implicitHeight: 16
                            opacity: 0.75
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            opacity: 0.68
                            font.pixelSize: 11
                            elide: Text.ElideMiddle
                            text: page.backup.exists
                                ? ("原始配置已自动备份" + (page.backup.updated_at ? " · " + page.backup.updated_at : ""))
                                : "首次写入前会自动备份原始鼠标设置"
                        }
                        Controls.ToolButton {
                            text: "手动备份"
                            icon.name: "document-save"
                            enabled: !page.busy
                            onClicked: peripheralsBridge.backupNow()
                        }
                        Controls.ToolButton {
                            text: "恢复备份"
                            icon.name: "edit-undo"
                            enabled: !page.busy && Boolean(page.backup.exists)
                            onClicked: peripheralsBridge.restoreBackup()
                        }
                    }
                }
            }
        }

        // === DPI STAGES CARD ===
        Kirigami.AbstractCard {
            visible: page.connected
            Layout.fillWidth: true
            padding: 16
            contentItem: ColumnLayout {
                spacing: 14

                CardHeader {
                    iconName: "transform-scale"
                    tint: "#3daee9"
                    titleText: "DPI 档位"
                    subText: "点击卡片切换当前档位，下方可修改该档位灵敏度（50–30000）"
                }

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 4 : 7
                    columnSpacing: 8
                    rowSpacing: 8
                    Repeater {
                        model: page.dpiList
                        delegate: Controls.AbstractButton {
                            id: stageBtn
                            required property int index
                            required property var modelData
                            readonly property bool selected: index === page.activeStage
                            Layout.fillWidth: true
                            implicitHeight: 62
                            enabled: !page.busy
                            onClicked: peripheralsBridge.applySetting("dpi_stage", index)
                            background: Rectangle {
                                radius: 10
                                color: stageBtn.selected ? Qt.alpha(page.accent, 0.16)
                                    : stageBtn.hovered ? Qt.alpha(page.ink, 0.08)
                                    : Qt.alpha(page.ink, 0.04)
                                border.width: stageBtn.selected ? 1.5 : 1
                                border.color: stageBtn.selected ? Qt.alpha(page.accent, 0.65) : Qt.alpha(page.ink, 0.10)
                                Rectangle {
                                    visible: stageBtn.selected
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    anchors.bottom: parent.bottom
                                    anchors.bottomMargin: 5
                                    width: 22; height: 3; radius: 1.5
                                    color: page.accent
                                }
                            }
                            contentItem: ColumnLayout {
                                spacing: 1
                                Item { Layout.preferredHeight: 0 }
                                Controls.Label {
                                    Layout.alignment: Qt.AlignHCenter
                                    text: (stageBtn.index + 1) + " 档"
                                    font.pixelSize: 10
                                    opacity: stageBtn.selected ? 0.9 : 0.55
                                    color: stageBtn.selected ? page.accent : page.ink
                                }
                                Controls.Label {
                                    Layout.alignment: Qt.AlignHCenter
                                    text: String(stageBtn.modelData)
                                    font.pixelSize: 14
                                    font.weight: stageBtn.selected ? Font.Bold : Font.Medium
                                    color: stageBtn.selected ? page.accent : page.ink
                                }
                                Item { Layout.preferredHeight: stageBtn.selected ? 6 : 2 }
                            }
                        }
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    Controls.Label {
                        text: "调整第 " + (page.activeStage + 1) + " 档："
                        height: dpiSpin.implicitHeight
                        verticalAlignment: Text.AlignVCenter
                        font.pixelSize: 12
                        opacity: 0.8
                    }
                    Controls.SpinBox {
                        id: dpiSpin
                        implicitWidth: 118
                        from: 50; to: 30000; stepSize: 50
                        editable: true
                        value: page.editDpiValue
                        textFromValue: function(value, locale) { return String(value) }
                        valueFromText: function(text, locale) { return Math.max(50, Math.min(30000, parseInt(text, 10) || 50)) }
                        onValueModified: page.editDpiValue = value
                    }
                    Controls.Button {
                        text: "应用 DPI"
                        highlighted: true
                        enabled: !page.busy
                        onClicked: peripheralsBridge.applyStageDpi(page.activeStage, page.editDpiValue)
                    }
                    Repeater {
                        model: [400, 800, 1200, 1600, 2400, 3200]
                        delegate: PillOption {
                            required property int modelData
                            text: String(modelData)
                            checked: page.editDpiValue === modelData
                            enabled: !page.busy
                            implicitWidth: 52
                            onClicked: page.editDpiValue = modelData
                        }
                    }
                }
            }
        }

        // === PERFORMANCE & TRACKING 2-COL GRID ===
        GridLayout {
            visible: page.connected
            Layout.fillWidth: true
            columns: page.narrow ? 1 : 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.largeSpacing

            // Performance Card
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.fillHeight: !page.narrow
                Layout.preferredWidth: page.narrow ? -1 : 1
                padding: 16
                contentItem: ColumnLayout {
                    spacing: 12

                    CardHeader {
                        iconName: "speedometer"
                        tint: "#9b72ff"
                        titleText: "性能与回报率"
                        subText: "高回报率更跟手，但会增加鼠标耗电"
                    }

                    Controls.Label { text: "回报率（Polling Rate）"; opacity: 0.7; font.pixelSize: 12; font.weight: Font.Medium }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: page.caps.polling_rates || []
                            delegate: PillOption {
                                required property string modelData
                                text: modelData
                                tint: "#9b72ff"
                                checked: page.cfg.polling_rate_label === modelData
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("polling_rate", modelData)
                            }
                        }
                    }

                    Controls.Label { text: "传感器模式（随回报率自动过滤）"; opacity: 0.7; font.pixelSize: 12; font.weight: Font.Medium }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: page.caps.sensor_modes || []
                            delegate: PillOption {
                                required property var modelData
                                text: modelData.label
                                tint: "#9b72ff"
                                checked: page.cfg.sensor_mode_preset === modelData.id
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("sensor_mode", modelData.id)
                            }
                        }
                    }

                    Controls.Label { text: "按键扫描率"; opacity: 0.7; font.pixelSize: 12; font.weight: Font.Medium }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: page.caps.key_scan_rates || []
                            delegate: PillOption {
                                required property string modelData
                                text: modelData
                                tint: "#9b72ff"
                                checked: page.cfg.key_scan_rate_label === modelData
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("key_scan_rate", modelData)
                            }
                        }
                    }

                    Controls.Label { text: "静默高度（LOD）"; opacity: 0.7; font.pixelSize: 12; font.weight: Font.Medium }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 5
                        Repeater {
                            model: page.caps.liftoff_scale || []
                            delegate: PillOption {
                                required property int index
                                required property real modelData
                                text: modelData.toFixed(1)
                                tint: "#9b72ff"
                                implicitWidth: 44
                                checked: page.cfg.liftoff_index === (index + 1)
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("liftoff_mm", modelData)
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 46
                        radius: 10
                        color: Qt.alpha(page.ink, 0.03)
                        border.width: 1
                        border.color: Qt.alpha(page.ink, 0.08)
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 10
                            spacing: 8
                            Controls.Label { Layout.fillWidth: true; text: "传感器角度补偿（°）"; font.pixelSize: 12 }
                            Controls.SpinBox {
                                implicitWidth: 104
                                from: -30; to: 30
                                editable: true
                                value: page.editAngle
                                onValueModified: page.editAngle = value
                            }
                            Controls.Button {
                                text: "应用"
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("angle", page.editAngle)
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }

            // Tracking & Debounce Card
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.fillHeight: !page.narrow
                Layout.preferredWidth: page.narrow ? -1 : 1
                padding: 16
                contentItem: ColumnLayout {
                    spacing: 10

                    CardHeader {
                        iconName: "preferences-desktop-mouse"
                        tint: "#2eb860"
                        titleText: "跟踪与按键防抖"
                        subText: "日常/游戏推荐：只开 Motion Sync，防抖 2–4 ms"
                    }

                    ToggleRow {
                        titleText: "Motion Sync"
                        descText: "同步传感器帧与回报节拍，轨迹更均匀"
                        checked: Boolean(page.cfg.motion_sync)
                        controlEnabled: !page.busy
                        onToggledState: value => peripheralsBridge.applySetting("motion_sync", value)
                    }
                    ToggleRow {
                        titleText: "玻璃鼠标垫模式"
                        descText: "仅在使用玻璃/透明反光垫时开启"
                        checked: Boolean(page.cfg.glass_tracking)
                        controlEnabled: !page.busy
                        onToggledState: value => peripheralsBridge.applySetting("glass_tracking", value)
                    }
                    ToggleRow {
                        titleText: "直线修正（Angle Snapping）"
                        descText: "把微抖拉成直线，游戏瞄准建议关闭"
                        checked: Boolean(page.cfg.linear_correction)
                        controlEnabled: !page.busy
                        onToggledState: value => peripheralsBridge.applySetting("linear_correction", value)
                    }
                    ToggleRow {
                        titleText: "波纹修正（Ripple Control）"
                        descText: "高 DPI 平滑滤波，可能略微增加延迟"
                        checked: Boolean(page.cfg.ripple_correction)
                        controlEnabled: !page.busy
                        onToggledState: value => peripheralsBridge.applySetting("ripple_correction", value)
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: debCol.implicitHeight + 18
                        radius: 10
                        color: Qt.alpha(page.ink, 0.03)
                        border.width: 1
                        border.color: Qt.alpha(page.ink, 0.08)
                        ColumnLayout {
                            id: debCol
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 8
                            RowLayout {
                                Layout.fillWidth: true
                                Controls.Label { Layout.fillWidth: true; text: "按下防抖延迟 (ms)"; font.pixelSize: 12 }
                                Controls.SpinBox {
                                    implicitWidth: 108
                                    from: 0; to: 32; editable: true
                                    value: page.editPressMs
                                    onValueModified: page.editPressMs = value
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Controls.Label { Layout.fillWidth: true; text: "抬起防抖延迟 (ms)"; font.pixelSize: 12 }
                                Controls.SpinBox {
                                    implicitWidth: 108
                                    from: 0; to: 32; editable: true
                                    value: page.editReleaseMs
                                    onValueModified: page.editReleaseMs = value
                                }
                            }
                            Controls.Button {
                                Layout.fillWidth: true
                                text: "应用防抖延迟"
                                highlighted: true
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applyDebounce(page.editPressMs, page.editReleaseMs)
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }
        }

        // === RF & POWER LINK 2-COL GRID ===
        GridLayout {
            Layout.fillWidth: true
            columns: page.narrow ? 1 : 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.largeSpacing

            Kirigami.AbstractCard {
                visible: page.connected
                Layout.fillWidth: true
                Layout.fillHeight: !page.narrow
                Layout.preferredWidth: page.narrow ? -1 : 1
                padding: 16
                contentItem: ColumnLayout {
                    spacing: 12

                    CardHeader {
                        iconName: "network-wireless"
                        tint: "#e08a1e"
                        titleText: "无线与省电"
                        subText: "平衡抗干扰能力与续航时间"
                    }

                    Controls.Label { text: "通信协议"; opacity: 0.7; font.pixelSize: 12; font.weight: Font.Medium }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Repeater {
                            model: page.caps.rf_protocols || []
                            delegate: PillOption {
                                required property var modelData
                                Layout.fillWidth: true
                                text: modelData.id === "turbo" ? "Turbo" : "Initial"
                                subText: modelData.id === "turbo" ? "更低延迟" : "省电兼容"
                                tint: "#e08a1e"
                                checked: page.cfg.rf_protocol_label === modelData.id
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("rf_protocol", modelData.id)
                            }
                        }
                    }

                    Controls.Label { text: "无线策略"; opacity: 0.7; font.pixelSize: 12; font.weight: Font.Medium }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Repeater {
                            model: page.caps.rf_boost_modes || []
                            delegate: PillOption {
                                required property var modelData
                                Layout.fillWidth: true
                                text: modelData.label
                                subText: modelData.id === "adaptive" ? "按信号省电" : "满功率抗干扰"
                                tint: "#e08a1e"
                                checked: (page.cfg.rf_boost_enabled ? "maximum" : "adaptive") === modelData.id
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("rf_boost", modelData.id)
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 46
                        radius: 10
                        color: Qt.alpha(page.ink, 0.03)
                        border.width: 1
                        border.color: Qt.alpha(page.ink, 0.08)
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 10
                            spacing: 8
                            Controls.Label { Layout.fillWidth: true; text: "无线自动休眠（分钟）"; font.pixelSize: 12 }
                            Controls.SpinBox {
                                implicitWidth: 104
                                from: 1; to: 60; editable: true
                                value: page.editSleepMin
                                onValueModified: page.editSleepMin = value
                            }
                            Controls.Button {
                                text: "应用"
                                enabled: !page.busy
                                onClicked: peripheralsBridge.applySetting("sleep_time_minutes", page.editSleepMin)
                            }
                        }
                    }

                    ToggleRow {
                        titleText: "低电量闪灯提醒"
                        descText: "鼠标电量偏低时通过指示灯提醒充电"
                        checked: Boolean(page.cfg.low_battery_light_enabled)
                        controlEnabled: !page.busy
                        onToggledState: value => peripheralsBridge.applySetting("low_battery_light", value)
                    }
                    Item { Layout.fillHeight: true }
                }
            }

            // AC/Battery power linkage card (always visible)
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.fillHeight: !page.narrow
                Layout.preferredWidth: page.narrow ? -1 : 1
                padding: 16
                contentItem: ColumnLayout {
                    spacing: 12

                    CardHeader {
                        iconName: "battery-good-charging"
                        tint: "#3daee9"
                        titleText: "插拔电自动联动"
                        subText: "仅在插入或拔出电源瞬间切一次回报率，零后台轮询"
                    }

                    ToggleRow {
                        titleText: "开启插拔电自动切换"
                        descText: "不在托盘显示鼠标电量，也不定时唤醒查询"
                        checked: page.editLinkEnabled
                        onToggledState: value => page.editLinkEnabled = value
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: acCol.implicitHeight + 18
                            radius: 10
                            color: Qt.alpha("#2eb860", 0.08)
                            border.width: 1
                            border.color: Qt.alpha("#2eb860", 0.24)
                            ColumnLayout {
                                id: acCol
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 6
                                Controls.Label { text: "插电时回报率"; font.pixelSize: 11; opacity: 0.78 }
                                Controls.ComboBox {
                                    Layout.fillWidth: true
                                    model: ["125Hz", "250Hz", "500Hz", "1000Hz", "2000Hz", "4000Hz", "8000Hz"]
                                    currentIndex: Math.max(0, model.indexOf(page.editAcRate))
                                    onActivated: page.editAcRate = currentText
                                }
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: batCol.implicitHeight + 18
                            radius: 10
                            color: Qt.alpha("#e08a1e", 0.08)
                            border.width: 1
                            border.color: Qt.alpha("#e08a1e", 0.24)
                            ColumnLayout {
                                id: batCol
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 6
                                Controls.Label { text: "拔电时回报率"; font.pixelSize: 11; opacity: 0.78 }
                                Controls.ComboBox {
                                    Layout.fillWidth: true
                                    model: ["125Hz", "250Hz", "500Hz", "1000Hz", "2000Hz", "4000Hz", "8000Hz"]
                                    currentIndex: Math.max(0, model.indexOf(page.editBatteryRate))
                                    onActivated: page.editBatteryRate = currentText
                                }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Controls.Button {
                            Layout.fillWidth: true
                            text: "保存联动设置"
                            highlighted: true
                            onClicked: peripheralsBridge.savePowerLink(page.editLinkEnabled, page.editAcRate, page.editBatteryRate)
                        }
                        Controls.Button {
                            text: "立即应用"
                            enabled: !page.busy && page.connected
                            onClicked: peripheralsBridge.applyPowerLinkNow()
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }
        }

        Item { Layout.fillHeight: true }
    }
}
