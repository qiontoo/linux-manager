import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: "代理控制"
    property bool narrow: page.width < 760
    readonly property var snap: proxyBridge ? proxyBridge.proxyData : ({})
    readonly property var delays: proxyBridge ? proxyBridge.delays : ({})
    readonly property var exitIp: proxyBridge ? proxyBridge.exitIp : ({})
    readonly property bool running: Boolean(snap.running)
    readonly property bool busy: proxyBridge ? proxyBridge.busy : false
    readonly property var groups: snap.groups || []
    readonly property color accent: Kirigami.Theme.highlightColor
    readonly property color ink: Kirigami.Theme.textColor
    property string selectedGroup: ""
    property bool sortByDelay: false

    readonly property var currentGroupObj: {
        if (!groups.length) return null
        for (var i = 0; i < groups.length; i++) {
            if (groups[i].name === selectedGroup) return groups[i]
        }
        return groups[0]
    }

    readonly property var displayedNodes: {
        if (!currentGroupObj || !currentGroupObj.nodes) return []
        var list = currentGroupObj.nodes.slice()
        if (!sortByDelay) return list
        list.sort(function(a, b) {
            var da = nodeDelay(a)
            var db = nodeDelay(b)
            var va = (da === null || da === undefined || da < 0) ? 999999 : da
            var vb = (db === null || db === undefined || db < 0) ? 999999 : db
            return va - vb
        })
        return list
    }

    Component.onCompleted: {
        if (proxyBridge) proxyBridge.refresh()
    }

    function nodeDelay(node) {
        if (delays && delays[node.name] !== undefined) return delays[node.name]
        return node.delay !== undefined && node.delay !== null ? node.delay : null
    }

    function delayColor(ms) {
        if (ms === null || ms === undefined) return "#8a8f98"
        if (ms < 0) return "#e05252"
        if (ms < 180) return "#2eb860"
        if (ms < 450) return "#e08a1e"
        return "#e05252"
    }

    function delayText(ms) {
        if (ms === null || ms === undefined) return "—"
        if (ms < 0) return "超时"
        return ms + " ms"
    }

    component IconBadge: Rectangle {
        property string iconName: "network-vpn"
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
            fallback: "network-wired"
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

    component PillOption: Controls.AbstractButton {
        id: opt
        property color tint: page.accent
        implicitHeight: 32
        implicitWidth: Math.max(66, lbl.implicitWidth + 24)
        background: Rectangle {
            radius: 8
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

        // === HERO CARD ===
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: 16
            contentItem: ColumnLayout {
                spacing: 14

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12
                    IconBadge { iconName: "network-vpn"; tint: page.running ? "#2eb860" : "#8a8f98"; boxSize: 44 }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        RowLayout {
                            spacing: 8
                            Kirigami.Heading { level: 2; text: "mihomo 代理核心" }
                            StatusPill {
                                tinted: true
                                dotColor: page.running ? "#2eb860" : "#e08a1e"
                                pillText: page.running ? "运行中" : "已停止"
                            }
                            StatusPill {
                                visible: page.running && Boolean(snap.tun_enabled)
                                dotColor: "#3daee9"
                                pillText: "TUN 已开启"
                            }
                        }
                        Controls.Label {
                            opacity: 0.65
                            font.pixelSize: 11
                            font.family: "monospace"
                            text: page.running
                                ? ("端口 127.0.0.1:" + (snap.mixed_port || 7890)
                                   + (snap.version ? " · " + snap.version : "")
                                   + (snap.updated_at ? " · 更新 " + snap.updated_at : ""))
                                : (snap.error || "纯核心常驻，无 Flutter 界面与显卡句柄")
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
                        text: "刷新"
                        icon.name: "view-refresh"
                        enabled: !page.busy
                        onClicked: proxyBridge.refresh()
                    }
                }

                // Actions & Mode row
                Flow {
                    Layout.fillWidth: true
                    spacing: 8

                    Controls.Button {
                        text: page.running ? "停止服务" : "启动服务"
                        highlighted: !page.running
                        enabled: !page.busy
                        onClicked: proxyBridge.serviceAction(page.running ? "stop" : "start")
                    }
                    Controls.Button {
                        visible: page.running
                        text: "重启"
                        enabled: !page.busy
                        onClicked: proxyBridge.serviceAction("restart")
                    }
                    Controls.Button {
                        visible: page.running
                        text: "更新订阅"
                        icon.name: "download"
                        enabled: !page.busy
                        onClicked: proxyBridge.updateSub()
                    }

                    Controls.Button {
                        visible: page.running
                        text: "查出口 IP"
                        icon.name: "network-server"
                        enabled: !page.busy
                        onClicked: proxyBridge.checkExitIp()
                    }
                    Controls.Switch {
                        text: "每日自动更新订阅"
                        checked: Boolean(snap.auto_update_enabled)
                        enabled: !page.busy
                        onToggled: proxyBridge.setAutoUpdate(checked)
                    }

                    Item { width: 10; height: 1 }

                    PillOption {
                        visible: page.running
                        text: "规则"
                        tint: "#3daee9"
                        checked: snap.mode === "rule"
                        enabled: !page.busy
                        onClicked: proxyBridge.setMode("rule")
                    }
                    PillOption {
                        visible: page.running
                        text: "全局"
                        tint: "#9b72ff"
                        checked: snap.mode === "global"
                        enabled: !page.busy
                        onClicked: proxyBridge.setMode("global")
                    }
                    PillOption {
                        visible: page.running
                        text: "直连"
                        tint: "#2eb860"
                        checked: snap.mode === "direct"
                        enabled: !page.busy
                        onClicked: proxyBridge.setMode("direct")
                    }
                }

                // On-demand exit IP banner
                Rectangle {
                    visible: Boolean(page.exitIp && (page.exitIp.ip || page.exitIp.error))
                    Layout.fillWidth: true
                    implicitHeight: 38
                    radius: 8
                    color: Qt.alpha(page.exitIp && page.exitIp.ok ? "#2eb860" : "#e05252", 0.10)
                    border.width: 1
                    border.color: Qt.alpha(page.exitIp && page.exitIp.ok ? "#2eb860" : "#e05252", 0.28)
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 12
                        spacing: 8
                        Controls.Label {
                            text: page.exitIp.ok ? ("出口 IP：" + page.exitIp.ip) : ("出口查询失败：" + (page.exitIp.error || ""))
                            font.pixelSize: 12
                            font.family: page.exitIp.ok ? "monospace" : undefined
                            font.weight: Font.DemiBold
                        }
                        Controls.Label {
                            visible: Boolean(page.exitIp.ok)
                            text: [page.exitIp.country, page.exitIp.city, page.exitIp.org].filter(Boolean).join(" · ")
                            font.pixelSize: 11
                            opacity: 0.72
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                        Controls.Label {
                            visible: Boolean(page.exitIp.checked_at)
                            text: page.exitIp.checked_at || ""
                            font.pixelSize: 10
                            opacity: 0.55
                        }
                    }
                }
            }
        }

        // === PROXY GROUPS & NODES ===
        Kirigami.AbstractCard {
            visible: page.running && page.groups.length > 0
            Layout.fillWidth: true
            padding: 16
            contentItem: ColumnLayout {
                spacing: 12

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Kirigami.Heading { level: 3; text: "策略组与节点"; Layout.fillWidth: true }
                    PillOption {
                        text: page.sortByDelay ? "按延迟" : "默认顺序"
                        tint: "#3daee9"
                        checked: page.sortByDelay
                        onClicked: page.sortByDelay = !page.sortByDelay
                    }
                    Controls.Button {
                        visible: Boolean(page.currentGroupObj)
                        text: "测速当前组"
                        icon.name: "speedometer"
                        enabled: !page.busy
                        onClicked: proxyBridge.testGroupDelays(page.currentGroupObj.name)
                    }
                    Controls.Button {
                        visible: Boolean(page.currentGroupObj)
                        text: page.currentGroupObj && page.currentGroupObj.selectable ? "一键选最快" : "测出最快"
                        highlighted: true
                        enabled: !page.busy
                        onClicked: proxyBridge.selectFastest(page.currentGroupObj.name)
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 6
                    Repeater {
                        model: page.groups
                        delegate: PillOption {
                            required property var modelData
                            text: modelData.name + (modelData.now ? (" · " + modelData.now) : "")
                            tint: modelData.selectable ? page.accent : "#9b72ff"
                            checked: Boolean(page.currentGroupObj && page.currentGroupObj.name === modelData.name)
                            onClicked: page.selectedGroup = modelData.name
                        }
                    }
                }

                Kirigami.Separator { Layout.fillWidth: true }

                GridLayout {
                    visible: Boolean(page.currentGroupObj)
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 3
                    columnSpacing: 8
                    rowSpacing: 8

                    Repeater {
                        model: page.displayedNodes
                        delegate: Rectangle {
                            id: nodeCard
                            required property var modelData
                            readonly property bool active: Boolean(page.currentGroupObj && page.currentGroupObj.now === modelData.name)
                            readonly property var ms: page.nodeDelay(modelData)
                            Layout.fillWidth: true
                            Layout.preferredWidth: page.narrow ? -1 : 1
                            Layout.minimumWidth: 0
                            implicitHeight: 52
                            radius: 10
                            color: nodeCard.active ? Qt.alpha(page.accent, 0.15)
                                : nodeMouse.containsMouse ? Qt.alpha(page.ink, 0.08)
                                : Qt.alpha(page.ink, 0.03)
                            border.width: nodeCard.active ? 1.5 : 1
                            border.color: nodeCard.active ? Qt.alpha(page.accent, 0.62) : Qt.alpha(page.ink, 0.09)

                            MouseArea {
                                id: nodeMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: page.currentGroupObj && page.currentGroupObj.selectable ? Qt.PointingHandCursor : Qt.ArrowCursor
                                onClicked: {
                                    if (page.currentGroupObj && page.currentGroupObj.selectable && !page.busy) {
                                        proxyBridge.selectNode(page.currentGroupObj.name, nodeCard.modelData.name)
                                    }
                                }
                            }

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 8
                                spacing: 6
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 1
                                    Controls.Label {
                                        text: nodeCard.modelData.name
                                        font.pixelSize: 12
                                        font.weight: nodeCard.active ? Font.DemiBold : Font.Normal
                                        color: nodeCard.active ? page.accent : page.ink
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                    Controls.Label {
                                        text: nodeCard.modelData.type || "节点"
                                        font.pixelSize: 10
                                        opacity: 0.56
                                    }
                                }
                                Controls.Label {
                                    text: page.delayText(nodeCard.ms)
                                    font.pixelSize: 11
                                    font.family: "monospace"
                                    font.weight: Font.Medium
                                    color: page.delayColor(nodeCard.ms)
                                }
                                Controls.ToolButton {
                                    icon.name: "speedometer"
                                    implicitWidth: 26; implicitHeight: 26
                                    Controls.ToolTip.visible: hovered
                                    Controls.ToolTip.text: "测速此节点"
                                    onClicked: proxyBridge.testDelay(nodeCard.modelData.name)
                                }
                            }
                        }
                    }
                }
            }
        }

        Item { Layout.fillHeight: true }
    }
}
