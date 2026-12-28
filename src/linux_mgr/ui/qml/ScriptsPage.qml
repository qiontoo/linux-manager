import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: "本机脚本与自动化规则"
    property bool stacked: page.width < 720

    property string filterKind: "all"
    property string searchQuery: ""
    property var selectedItem: null
    property int detailTab: 0
    property var collapsedGroups: ({})

    actions: [
        Kirigami.Action {
            text: "刷新清单"
            icon.name: "view-refresh"
            onTriggered: {
                managerBridge.refreshScripts()
                if (page.selectedItem) {
                    managerBridge.selectScript(page.selectedItem.id)
                }
            }
        }
    ]

    function kindLabel(kind) {
        if (kind === "script") return "脚本"
        if (kind === "systemd") return "systemd"
        if (kind === "udev") return "udev"
        if (kind === "config") return "配置"
        return kind || "其他"
    }

    function kindColor(kind) {
        if (kind === "script") return "#3b82f6"
        if (kind === "systemd") return "#8b5cf6"
        if (kind === "udev") return "#f59e0b"
        if (kind === "config") return "#10b981"
        return "#6b7280"
    }

    function toggleGroup(groupName) {
        var next = Object.assign({}, page.collapsedGroups)
        next[groupName] = !Boolean(next[groupName])
        page.collapsedGroups = next
    }

    function groupedData() {
        var all = (managerBridge && managerBridge.scriptsData) ? managerBridge.scriptsData : []
        var q = (page.searchQuery || "").trim().toLowerCase()
        var map = {}
        var order = []
        for (var i = 0; i < all.length; i++) {
            var item = all[i]
            if (page.filterKind !== "all" && item.kind !== page.filterKind) continue
            if (q.length > 0) {
                var hay = ((item.name || "") + " " + (item.id || "") + " " + (item.path || "") + " " + (item.group || "")).toLowerCase()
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

        // Filter bar
        Flow {
            Layout.fillWidth: true
            spacing: 6

            Controls.TextField {
                width: Math.min(240, Math.max(150, page.width - 32))
                placeholderText: "搜索脚本、路径或分组..."
                text: page.searchQuery
                onTextChanged: page.searchQuery = text
            }

            Repeater {
                model: [
                    { key: "all", label: "全部" },
                    { key: "script", label: "脚本" },
                    { key: "systemd", label: "systemd" },
                    { key: "udev", label: "udev" },
                    { key: "config", label: "配置" }
                ]
                delegate: Controls.Button {
                    text: modelData.label
                    highlighted: page.filterKind === modelData.key
                    onClicked: page.filterKind = modelData.key
                }
            }
        }

        // Main split: list on left, content/logs on right
        Controls.SplitView {
            Layout.preferredHeight: detailCard.Controls.SplitView.minimumHeight + (page.stacked ? 190 : 0)
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: page.stacked ? Qt.Vertical : Qt.Horizontal

            ListView {
                id: scriptList
                Controls.SplitView.preferredWidth: page.stacked ? page.width : Math.max(220, Math.min(340, Math.round(page.width * 0.34)))
                Controls.SplitView.minimumWidth: 180
                Controls.SplitView.preferredHeight: page.stacked ? Math.max(150, Math.round(page.height * 0.36)) : page.height
                Controls.SplitView.minimumHeight: page.stacked ? 140 : 0
                clip: true
                spacing: 4
                boundsBehavior: Flickable.StopAtBounds
                model: page.groupedData()
                Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }

                delegate: Item {
                    width: Math.max(0, scriptList.width - 10)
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
                        id: scriptCard
                        anchors.fill: parent
                        visible: !modelData.isHeader
                        radius: 6
                        property var rowItem: modelData.item || ({})
                        property bool isSelected: Boolean(page.selectedItem && rowItem.id && page.selectedItem.id === rowItem.id)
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
                                page.selectedItem = scriptCard.rowItem
                                managerBridge.selectScript(scriptCard.rowItem.id)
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
                                    color: scriptCard.rowItem.exists ? "#2eb860" : "#e05252"
                                }

                                Controls.Label {
                                    text: scriptCard.rowItem.name || scriptCard.rowItem.id || ""
                                    font.bold: scriptCard.isSelected
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }

                                Rectangle {
                                    radius: 4
                                    implicitHeight: 18
                                    implicitWidth: kindBadge.implicitWidth + 10
                                    color: Qt.rgba(0.5, 0.5, 0.5, 0.14)
                                    Controls.Label {
                                        id: kindBadge
                                        anchors.centerIn: parent
                                        font.pixelSize: 10
                                        color: page.kindColor(scriptCard.rowItem.kind)
                                        text: page.kindLabel(scriptCard.rowItem.kind)
                                    }
                                }
                            }

                            Controls.Label {
                                text: scriptCard.rowItem.systemd
                                    ? (scriptCard.rowItem.systemd.active + " · " + scriptCard.rowItem.path)
                                    : (scriptCard.rowItem.path || "")
                                opacity: 0.65
                                font.pixelSize: 11
                                elide: Text.ElideMiddle
                                Layout.fillWidth: true
                            }
                        }
                    }
                }
            }

            // Detail pane
            Kirigami.AbstractCard {
                id: detailCard
                Controls.SplitView.fillWidth: true
                Controls.SplitView.fillHeight: true
                Controls.SplitView.minimumWidth: 220
                Controls.SplitView.minimumHeight: implicitHeight

                contentItem: ColumnLayout {
                    spacing: Kirigami.Units.smallSpacing

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Kirigami.Heading {
                            level: 3
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: page.selectedItem ? (page.selectedItem.name || page.selectedItem.id) : "点击列表项查看脚本与日志"
                        }
                        Controls.Label {
                            opacity: 0.7
                            elide: Text.ElideMiddle
                            Layout.fillWidth: true
                            text: page.selectedItem ? page.selectedItem.path : ""
                        }
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Controls.Button {
                            text: "文件内容"
                            highlighted: page.detailTab === 0
                            onClicked: page.detailTab = 0
                        }
                        Controls.Button {
                            text: "运行日志 (journalctl)"
                            highlighted: page.detailTab === 1
                            onClicked: page.detailTab = 1
                        }
                        Controls.Button {
                            text: "打开目录"
                            enabled: page.selectedItem !== null
                            onClicked: managerBridge.openPathInFiles(page.selectedItem.path)
                        }
                        Controls.Button {
                            text: "外部打开"
                            enabled: page.selectedItem !== null && page.selectedItem.exists
                            onClicked: managerBridge.openFileInEditor(page.selectedItem.path)
                        }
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
                            text: !managerBridge ? "" : (page.detailTab === 0 ? managerBridge.selectedContent : managerBridge.selectedLogs)
                        }
                    }
                }
            }
        }
    }
}
