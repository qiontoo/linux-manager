import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: "系统服务与自部署后台"
    property bool stacked: page.width < 720

    property string currentView: "managed"
    property string searchQuery: ""
    property var selectedService: null
    property var collapsedGroups: ({})

    property var detail: (managerBridge && managerBridge.selectedServiceDetail) ? managerBridge.selectedServiceDetail : ({})

    actions: [
        Kirigami.Action {
            text: "刷新服务"
            icon.name: "view-refresh"
            onTriggered: {
                managerBridge.refreshServices(page.currentView)
                if (page.selectedService) {
                    managerBridge.selectService(page.selectedService.id, page.selectedService.scope)
                }
            }
        }
    ]

    function statusColor(activeState) {
        if (activeState === "active") return "#2eb860"
        if (activeState === "failed") return "#e05252"
        if (activeState === "activating" || activeState === "reloading") return "#f59e0b"
        return "#8a8f98"
    }

    function toggleGroup(groupName) {
        var next = Object.assign({}, page.collapsedGroups)
        next[groupName] = !Boolean(next[groupName])
        page.collapsedGroups = next
    }

    function groupedServices() {
        var all = (managerBridge && managerBridge.servicesData) ? managerBridge.servicesData : []
        var q = (page.searchQuery || "").trim().toLowerCase()
        var map = {}
        var order = []
        for (var i = 0; i < all.length; i++) {
            var item = all[i]
            if (q.length > 0) {
                var hay = ((item.name || "") + " " + (item.unit || "") + " " + (item.group || "") + " " + (item.description || "")).toLowerCase()
                if (hay.indexOf(q) === -1) continue
            }
            var grp = item.group || "其他"
            if (!map[grp]) {
                map[grp] = []
                order.push(grp)
            }
            map[grp].push(item)
        }
        var flat = []
        for (var j = 0; j < order.length; j++) {
            var name = order[j]
            var list = map[name]
            var isCollapsed = Boolean(page.collapsedGroups[name])
            flat.push({ isHeader: true, groupName: name, count: list.length, collapsed: isCollapsed })
            if (!isCollapsed) {
                for (var k = 0; k < list.length; k++) {
                    flat.push({ isHeader: false, item: list[k] })
                }
            }
        }
        return flat
    }

    ResponsiveColumn {
        spacing: Kirigami.Units.smallSpacing

        Flow {
            Layout.fillWidth: true
            spacing: 6

            Controls.TextField {
                width: Math.min(240, Math.max(150, page.width - 32))
                placeholderText: "搜索服务名、unit 或分组..."
                text: page.searchQuery
                onTextChanged: page.searchQuery = text
            }

            Repeater {
                model: [
                    { key: "managed", label: "重点纳管" },
                    { key: "user", label: "全部用户服务" },
                    { key: "system", label: "全部系统服务" }
                ]
                delegate: Controls.Button {
                    text: modelData.label
                    highlighted: page.currentView === modelData.key
                    onClicked: {
                        page.currentView = modelData.key
                        page.collapsedGroups = ({})
                        managerBridge.refreshServices(modelData.key)
                    }
                }
            }
        }

        Controls.SplitView {
            Layout.preferredHeight: detailCard.Controls.SplitView.minimumHeight + (page.stacked ? 190 : 0)
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: page.stacked ? Qt.Vertical : Qt.Horizontal

            ListView {
                id: serviceList
                Controls.SplitView.preferredWidth: page.stacked ? page.width : Math.max(220, Math.min(340, Math.round(page.width * 0.34)))
                Controls.SplitView.minimumWidth: 180
                Controls.SplitView.preferredHeight: page.stacked ? Math.max(150, Math.round(page.height * 0.36)) : page.height
                Controls.SplitView.minimumHeight: page.stacked ? 140 : 0
                clip: true
                spacing: 4
                boundsBehavior: Flickable.StopAtBounds
                model: page.groupedServices()
                Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }

                delegate: Item {
                    width: Math.max(0, serviceList.width - 10)
                    height: modelData.isHeader ? 30 : 52

                    Rectangle {
                        anchors.fill: parent
                        visible: modelData.isHeader
                        radius: 6
                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.06)

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: page.toggleGroup(modelData.groupName)
                        }

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 6
                            Controls.Label {
                                text: modelData.collapsed ? "▸" : "▾"
                                opacity: 0.7
                            }
                            Controls.Label {
                                text: modelData.groupName || ""
                                font.bold: true
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Controls.Label {
                                text: (modelData.count || 0) + " 项"
                                font.pixelSize: 11
                                opacity: 0.65
                            }
                        }
                    }

                    Rectangle {
                        id: svcCard
                        anchors.fill: parent
                        visible: !modelData.isHeader
                        radius: 6
                        property var rowItem: modelData.item || ({})
                        property bool isSelected: Boolean(page.selectedService && rowItem.unit && page.selectedService.unit === rowItem.unit && page.selectedService.scope === rowItem.scope)
                        color: isSelected
                            ? Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.18)
                            : Qt.rgba(Kirigami.Theme.backgroundColor.r, Kirigami.Theme.backgroundColor.g, Kirigami.Theme.backgroundColor.b, 0.7)
                        border.width: 1
                        border.color: isSelected
                            ? Kirigami.Theme.highlightColor
                            : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                page.selectedService = svcCard.rowItem
                                managerBridge.selectService(svcCard.rowItem.id, svcCard.rowItem.scope)
                            }
                        }

                        ColumnLayout {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: 8
                            anchors.rightMargin: 8
                            spacing: 2

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6

                                Rectangle {
                                    width: 7
                                    height: 7
                                    radius: 4
                                    color: page.statusColor(svcCard.rowItem.active)
                                }

                                Controls.Label {
                                    text: svcCard.rowItem.name || svcCard.rowItem.unit || ""
                                    font.bold: svcCard.isSelected
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }

                                Controls.Label {
                                    font.pixelSize: 10
                                    opacity: 0.7
                                    text: svcCard.rowItem.scope === "system" ? "系统" : "用户"
                                }
                            }

                            Controls.Label {
                                text: {
                                    var item = svcCard.rowItem
                                    if (!item.active) return ""
                                    var parts = [item.active + "/" + (item.sub || "")]
                                    if (item.memory_mb !== null && item.memory_mb !== undefined) {
                                        parts.push(item.memory_mb + " MB")
                                    }
                                    if (item.version) {
                                        parts.push(item.version)
                                    }
                                    return parts.join(" · ")
                                }
                                opacity: 0.65
                                font.pixelSize: 11
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                    }
                }
            }

            Kirigami.AbstractCard {
                id: detailCard
                Controls.SplitView.fillWidth: true
                Controls.SplitView.fillHeight: true
                Controls.SplitView.minimumWidth: 220
                Controls.SplitView.minimumHeight: implicitHeight

                contentItem: ColumnLayout {
                    spacing: Kirigami.Units.smallSpacing

                    RowLayout {
                        Layout.fillWidth: true
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Kirigami.Heading {
                                level: 3
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                text: detail.name ? detail.name : "点击列表服务查看状态、端口与日志"
                            }
                            Controls.Label {
                                opacity: 0.7
                                elide: Text.ElideMiddle
                                Layout.fillWidth: true
                                text: detail.unit ? (detail.unit + " (" + detail.scope + ")") : ""
                            }
                        }

                        Rectangle {
                            visible: Boolean(detail.active)
                            radius: 6
                            implicitHeight: 26
                            implicitWidth: stateLbl.implicitWidth + 16
                            color: Qt.rgba(0.5, 0.5, 0.5, 0.14)
                            Controls.Label {
                                id: stateLbl
                                anchors.centerIn: parent
                                font.bold: true
                                color: page.statusColor(detail.active)
                                text: (detail.active || "") + (detail.sub ? (" (" + detail.sub + ")") : "")
                            }
                        }
                    }

                    Controls.Label {
                        visible: Boolean(detail.unit)
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                        opacity: 0.85
                        text: {
                            if (!detail.unit) return ""
                            var items = []
                            items.push("自启: " + (detail.enabled || "未知"))
                            if (detail.pid > 0) items.push("PID: " + detail.pid)
                            if (detail.memory_mb !== null && detail.memory_mb !== undefined) items.push("内存: " + detail.memory_mb + " MB")
                            if (detail.version) items.push("版本: " + detail.version)
                            if (detail.ports && detail.ports.length > 0) items.push("端口: " + detail.ports.join(", "))
                            return items.join("   |   ")
                        }
                    }

                    Flow {
                        Layout.fillWidth: true
                        visible: Boolean(detail.unit)
                        spacing: 6

                        Controls.Button {
                            text: "启动"
                            enabled: detail.active !== "active"
                            onClicked: managerBridge.runServiceAction("start", detail.id, detail.scope)
                        }
                        Controls.Button {
                            text: "重启"
                            onClicked: managerBridge.runServiceAction("restart", detail.id, detail.scope)
                        }
                        Controls.Button {
                            text: "停止"
                            enabled: detail.active === "active"
                            onClicked: managerBridge.runServiceAction("stop", detail.id, detail.scope)
                        }
                        Controls.Button {
                            text: detail.enabled === "enabled" ? "关闭开机自启" : "开启开机自启"
                            enabled: detail.enabled === "enabled" || detail.enabled === "disabled"
                            onClicked: managerBridge.runServiceAction(detail.enabled === "enabled" ? "disable" : "enable", detail.id, detail.scope)
                        }
                    }

                    Controls.Label {
                        text: "最近日志 (journalctl)"
                        font.bold: true
                        opacity: 0.75
                    }

                    Controls.ScrollView {
                        Layout.preferredHeight: 110
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true

                        Controls.TextArea {
                            readOnly: true
                            wrapMode: TextEdit.NoWrap
                            font.family: "monospace"
                            font.pixelSize: 12
                            text: managerBridge ? managerBridge.selectedServiceLogs : ""
                        }
                    }
                }
            }
        }
    }
}
