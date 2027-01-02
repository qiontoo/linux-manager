import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: "华为耳机"
    property bool narrow: page.width < 720
    readonly property var snap: earbudsBridge ? earbudsBridge.earbudsData : ({})
    readonly property bool connected: Boolean(snap.connected)
    readonly property bool sppOk: Boolean(snap.spp_ok)
    readonly property bool busy: earbudsBridge ? earbudsBridge.busy : false
    readonly property var bat: snap.battery || ({})
    readonly property var anc: snap.anc || ({})
    readonly property var wear: snap.wear || ({ left_in_ear: false, right_in_ear: false, in_ear: false })
    readonly property var sqp: snap.sound_quality || ({ mode: "connectivity", mode_label: "连接稳定优先" })
    readonly property var dc: snap.dual_connect || ({ enabled: false, devices: [] })
    readonly property color accent: Kirigami.Theme.highlightColor
    readonly property color ink: Kirigami.Theme.textColor

    Component.onCompleted: {
        if (earbudsBridge) earbudsBridge.refresh()
    }

    function batteryColor(pct) {
        if (pct === undefined || pct === null) return "#8a8f98"
        if (pct <= 20) return "#e05252"
        if (pct <= 45) return "#e08a1e"
        return "#2eb860"
    }

    component IconBadge: Rectangle {
        property string iconName: "audio-headphones"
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
            fallback: "audio-headphones"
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

    component BatteryCard: Rectangle {
        property string label: ""
        property var pct: null
        readonly property string tint: page.batteryColor(pct)
        Layout.fillWidth: true
        Layout.preferredWidth: page.narrow ? -1 : 1
        Layout.minimumWidth: 0
        implicitHeight: 96
        radius: 12
        color: Qt.alpha(Qt.color(tint), 0.10)
        border.width: 1
        border.color: Qt.alpha(Qt.color(tint), 0.28)
        RowLayout {
            anchors.fill: parent
            anchors.margins: 12
            spacing: 12
            RingGauge {
                ringSize: 64
                strokeWidth: 6
                value: pct !== undefined && pct !== null ? pct : 0
                maxValue: 100
                accentColor: tint
                centerText: pct !== undefined && pct !== null ? (pct + "%") : "--"
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Controls.Label { text: label; font.pixelSize: 13; font.weight: Font.DemiBold }
                Controls.Label {
                    text: pct !== undefined && pct !== null ? (pct > 20 ? "电量正常" : "电量偏低") : "未读取"
                    font.pixelSize: 11
                    opacity: 0.65
                }
            }
        }
    }

    component PillOption: Controls.AbstractButton {
        id: opt
        property color tint: page.accent
        implicitHeight: 36
        implicitWidth: Math.max(76, lbl.implicitWidth + 24)
        background: Rectangle {
            radius: 9
            color: opt.checked ? Qt.alpha(opt.tint, 0.18)
                : opt.hovered ? Qt.alpha(page.ink, 0.09)
                : Qt.alpha(page.ink, 0.04)
            border.width: 1
            border.color: opt.checked ? Qt.alpha(opt.tint, 0.58) : Qt.alpha(page.ink, 0.10)
        }
        contentItem: Controls.Label {
            id: lbl
            text: opt.text
            font.pixelSize: 12
            font.weight: opt.checked ? Font.DemiBold : Font.Normal
            color: opt.checked ? opt.tint : page.ink
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
    }

    ResponsiveColumn {
        spacing: Kirigami.Units.largeSpacing

        // === HERO OVERVIEW ===
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: 16
            contentItem: ColumnLayout {
                spacing: 14

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12
                    IconBadge { iconName: "audio-headphones"; tint: page.connected ? "#2eb860" : "#8a8f98"; boxSize: 44 }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        RowLayout {
                            spacing: 8
                            Kirigami.Heading { level: 2; text: snap.name || "HUAWEI FreeBuds 6i" }
                            StatusPill {
                                tinted: true
                                dotColor: page.connected ? "#2eb860" : "#8a8f98"
                                pillText: page.connected ? "已连接" : "未连接"
                            }
                            StatusPill {
                                visible: Boolean(snap.trusted)
                                dotColor: "#3daee9"
                                pillText: "自动重连已信任"
                            }
                            StatusPill {
                                visible: page.sppOk
                                tinted: page.wear.in_ear
                                dotColor: page.wear.in_ear ? "#2eb860" : "#8a8f98"
                                pillText: (page.wear.left_in_ear && page.wear.right_in_ear) ? "双耳佩戴中"
                                    : page.wear.left_in_ear ? "左耳佩戴中"
                                    : page.wear.right_in_ear ? "右耳佩戴中"
                                    : "离耳"
                            }
                        }
                        Controls.Label {
                            opacity: 0.65
                            font.pixelSize: 11
                            font.family: "monospace"
                            text: (snap.mac || "30:96:10:17:41:45")
                                + (snap.error ? (" · " + snap.error) : "")
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                    }
                    Controls.BusyIndicator {
                        running: page.busy
                        visible: running
                        implicitWidth: 20; implicitHeight: 20
                    }
                    Controls.Button {
                        text: page.connected ? "断开" : "连接"
                        highlighted: !page.connected
                        enabled: !page.busy
                        onClicked: page.connected ? earbudsBridge.disconnectBt() : earbudsBridge.connectBt()
                    }
                    Controls.Button {
                        text: "读取状态"
                        icon.name: "view-refresh"
                        enabled: !page.busy
                        onClicked: earbudsBridge.refresh()
                    }
                }

                // Battery rings
                GridLayout {
                    visible: page.sppOk
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 3
                    columnSpacing: 12
                    rowSpacing: 10
                    BatteryCard { label: "左耳"; pct: page.bat.left }
                    BatteryCard { label: "右耳"; pct: page.bat.right }
                    BatteryCard { label: "充电盒"; pct: page.bat.case }
                }
            }
        }

        // === ANC & DUAL CONNECT ===
        GridLayout {
            visible: page.sppOk
            Layout.fillWidth: true
            columns: page.narrow ? 1 : 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.largeSpacing

            // ANC
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.fillHeight: !page.narrow
                Layout.preferredWidth: page.narrow ? -1 : 1
                padding: 16
                contentItem: ColumnLayout {
                    spacing: 12
                    RowLayout {
                        spacing: 10
                        IconBadge { iconName: "audio-volume-muted"; tint: "#9b72ff"; boxSize: 30 }
                        ColumnLayout {
                            spacing: 0
                            Controls.Label { text: "主动降噪"; font.pixelSize: 14; font.bold: true }
                            Controls.Label { text: "切换降噪 / 透传 / 关闭"; font.pixelSize: 11; opacity: 0.62 }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Repeater {
                            model: snap.anc_modes || []
                            delegate: PillOption {
                                required property var modelData
                                Layout.fillWidth: true
                                text: modelData.label
                                tint: "#9b72ff"
                                checked: page.anc.mode === modelData.id
                                enabled: !page.busy
                                onClicked: earbudsBridge.setAncMode(modelData.id)
                            }
                        }
                    }

                    Controls.Label {
                        visible: page.anc.mode === "cancellation"
                        text: "降噪强度"
                        opacity: 0.72
                        font.pixelSize: 12
                        font.weight: Font.Medium
                    }
                    RowLayout {
                        visible: page.anc.mode === "cancellation"
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: snap.anc_levels || []
                            delegate: PillOption {
                                required property var modelData
                                Layout.fillWidth: true
                                implicitWidth: 52
                                text: modelData.label
                                tint: "#9b72ff"
                                checked: page.anc.level === modelData.id
                                enabled: !page.busy
                                onClicked: earbudsBridge.setAncLevel(modelData.id)
                            }
                        }
                    }

                    Kirigami.Separator { Layout.fillWidth: true }

                    Controls.Label { text: "音质偏好"; opacity: 0.72; font.pixelSize: 12; font.weight: Font.Medium }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Repeater {
                            model: snap.quality_modes || []
                            delegate: PillOption {
                                required property var modelData
                                Layout.fillWidth: true
                                text: modelData.label
                                tint: "#3daee9"
                                checked: page.sqp.mode === modelData.id
                                enabled: !page.busy
                                onClicked: earbudsBridge.setSoundQuality(modelData.id)
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 46
                        radius: 10
                        color: Qt.alpha(page.ink, snap.auto_pause ? 0.06 : 0.03)
                        border.width: 1
                        border.color: snap.auto_pause ? Qt.alpha(page.accent, 0.28) : Qt.alpha(page.ink, 0.08)
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 10
                            Controls.Label { Layout.fillWidth: true; text: "摘下自动暂停播放"; font.pixelSize: 12 }
                            Controls.Switch {
                                checked: Boolean(snap.auto_pause)
                                enabled: !page.busy
                                onToggled: earbudsBridge.setAutoPause(checked)
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 46
                        radius: 10
                        color: Qt.alpha(page.ink, snap.low_latency ? 0.06 : 0.03)
                        border.width: 1
                        border.color: snap.low_latency ? Qt.alpha("#e08a1e", 0.32) : Qt.alpha(page.ink, 0.08)
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 10
                            Controls.Label { Layout.fillWidth: true; text: "低延迟游戏模式"; font.pixelSize: 12 }
                            Controls.Switch {
                                checked: Boolean(snap.low_latency)
                                enabled: !page.busy
                                onToggled: earbudsBridge.setLowLatency(checked)
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }

            // Dual connect
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.fillHeight: !page.narrow
                Layout.preferredWidth: page.narrow ? -1 : 1
                padding: 16
                contentItem: ColumnLayout {
                    spacing: 12
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        IconBadge { iconName: "preferences-system-bluetooth"; tint: "#3daee9"; boxSize: 30 }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            Controls.Label { text: "双设备连接"; font.pixelSize: 14; font.bold: true }
                            Controls.Label { text: "管理耳机同时连接的设备"; font.pixelSize: 11; opacity: 0.62 }
                        }
                        Controls.Switch {
                            checked: Boolean(page.dc.enabled)
                            enabled: !page.busy
                            onToggled: earbudsBridge.setDualConnectEnabled(checked)
                        }
                    }

                    Repeater {
                        model: page.dc.devices || []
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: 46
                            radius: 10
                            color: Qt.alpha(page.ink, modelData.connected ? 0.06 : 0.03)
                            border.width: 1
                            border.color: modelData.connected ? Qt.alpha("#2eb860", 0.30) : Qt.alpha(page.ink, 0.08)
                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 8
                                spacing: 8
                                Rectangle { width: 7; height: 7; radius: 3.5; color: modelData.connected ? "#2eb860" : "#8a8f98" }
                                Controls.Label {
                                    Layout.fillWidth: true
                                    text: modelData.name || modelData.mac
                                    font.pixelSize: 12
                                    elide: Text.ElideRight
                                }
                                Controls.Button {
                                    text: modelData.connected ? "断开" : "连接"
                                    enabled: !page.busy
                                    onClicked: earbudsBridge.setDualConnectDevice(modelData.mac, !modelData.connected)
                                }
                            }
                        }
                    }
                    Controls.Label {
                        visible: !page.dc.devices || page.dc.devices.length === 0
                        opacity: 0.6
                        font.pixelSize: 11
                        text: "暂无双设备列表记录"
                    }
                    Item { Layout.fillHeight: true }
                }
            }
        }

        Item { Layout.fillHeight: true }
    }
}
