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
        if (kind === "udev") return "#e08a1e"
        if (kind === "config") return "#2eb860"
        return "#6b7280"
    }

    function scriptStats() {
        var all = (managerBridge && managerBridge.scriptsData) ? managerBridge.scriptsData : []
        var missing = 0
        for (var i = 0; i < all.length; i++) {
            if (!all[i].exists) missing++
        }
        return { total: all.length, missing: missing }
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

        // Top Header Card
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: GridLayout {
                columns: page.width < 640 ? 1 : 2
                columnSpacing: Kirigami.Units.largeSpacing
                rowSpacing: Kirigami.Units.smallSpacing

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Kirigami.Heading { level: 2; text: "脚本与规则" }
                    Rectangle {
                        property var stats: page.scriptStats()
                        property string accent: stats.missing > 0 ? "#d94343" : "#2eb860"
                        radius: 12
                        implicitHeight: 26
                        implicitWidth: pillRow.implicitWidth + 18
                        color: Qt.rgba(Qt.color(accent).r, Qt.color(accent).g, Qt.color(accent).b, 0.14)
                        border.width: 1
                        border.color: Qt.rgba(Qt.color(accent).r, Qt.color(accent).g, Qt.color(accent).b, 0.40)

                        RowLayout {
                            id: pillRow
                            anchors.centerIn: parent
                            spacing: 6
                            Rectangle { width: 7; height: 7; radius: 3.5; color: parent.parent.accent }
                            Controls.Label {
                                font.bold: true
                                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 0.5)
                                color: parent.parent.accent
                                text: parent.parent.stats.total + " 项纳管"
                                    + (parent.parent.stats.missing > 0 ? (" · " + parent.parent.stats.missing + " 缺失") : " · 全部就绪")
                            }
                        }
                    }
                    Item { Layout.fillWidth: true }
                }

                Flow {
                    Layout.alignment: page.width < 640 ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
                    spacing: 6
                    Controls.Button {
                        text: "刷新清单"
                        icon.name: "view-refresh"
                        onClicked: {
                            managerBridge.refreshScripts()
                            if (page.selectedItem) {
                                managerBridge.selectScript(page.selectedItem.id)
                            }
                        }
                    }
                }
            }
        }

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

        // Main split
        Controls.SplitView {
            Layout.preferredHeight: detailCard.Controls.SplitView.minimumHeight + (page.stacked ? 210 : 0)
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: page.stacked ? Qt.Vertical : Qt.Horizontal

            ListView {
                id: scriptList
                Controls.SplitView.preferredWidth: page.stacked ? page.width : Math.max(250, Math.min(370, Math.round(page.width * 0.37)))
                Controls.SplitView.minimumWidth: 190
                Controls.SplitView.preferredHeight: page.stacked ? Math.max(170, Math.round(page.height * 0.36)) : page.height
                Controls.SplitView.minimumHeight: page.stacked ? 140 : 0
                clip: true
                spacing: 5
                boundsBehavior: Flickable.StopAtBounds
                model: page.groupedData()
                Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }

                delegate: Item {
                    width: Math.max(0, scriptList.width - 10)
                    height: modelData.isHeader ? 30 : 58

                    Rectangle {
                        anchors.fill: parent
                        visible: modelData.isHeader
                        radius: 6
                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.05)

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
                            Controls.Label { text: modelData.collapsed ? "▸" : "▾"; opacity: 0.65 }
                            Controls.Label { text: modelData.groupName || ""; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
                            Controls.Label { text: (modelData.count || 0) + " 项"; font.pixelSize: 11; opacity: 0.6 }
                        }
                    }

                    Rectangle {
                        id: scriptCard
                        anchors.fill: parent
                        visible: !modelData.isHeader
                        radius: 9
                        property var rowItem: modelData.item || ({})
                        property bool isSelected: Boolean(page.selectedItem && rowItem.id && page.selectedItem.id === rowItem.id)
                        property string accent: page.kindColor(rowItem.kind)
                        color: isSelected
                            ? Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.14)
                            : Qt.rgba(Kirigami.Theme.backgroundColor.r, Kirigami.Theme.backgroundColor.g, Kirigami.Theme.backgroundColor.b, 0.78)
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
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 3

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 7

                                Rectangle {
                                    width: 8
                                    height: 8
                                    radius: 4
                                    color: scriptCard.rowItem.exists ? "#2eb860" : "#d94343"
                                }

                                Controls.Label {
                                    text: scriptCard.rowItem.name || scriptCard.rowItem.id || ""
                                    font.bold: true
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }

                                Rectangle {
                                    radius: 5
                                    implicitHeight: 19
                                    implicitWidth: kindBadge.implicitWidth + 10
                                    color: Qt.rgba(Qt.color(scriptCard.accent).r, Qt.color(scriptCard.accent).g, Qt.color(scriptCard.accent).b, 0.14)
                                    Controls.Label {
                                        id: kindBadge
                                        anchors.centerIn: parent
                                        font.pixelSize: 10
                                        font.bold: true
                                        color: scriptCard.accent
                                        text: page.kindLabel(scriptCard.rowItem.kind)
                                    }
                                }
                            }

                            Controls.Label {
                                text: scriptCard.rowItem.systemd
                                    ? (scriptCard.rowItem.systemd.active + " · " + scriptCard.rowItem.path)
                                    : (scriptCard.rowItem.path || "")
                                opacity: 0.62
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
                Controls.SplitView.minimumWidth: 230
                Controls.SplitView.minimumHeight: implicitHeight

                contentItem: ColumnLayout {
                    spacing: Kirigami.Units.smallSpacing

                    RowLayout {
                        Layout.fillWidth: true
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Kirigami.Heading {
                                level: 2
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                text: page.selectedItem ? (page.selectedItem.name || page.selectedItem.id) : "点击左侧查看脚本与日志"
                            }
                            Controls.Label {
                                opacity: 0.65
                                elide: Text.ElideMiddle
                                Layout.fillWidth: true
                                text: page.selectedItem ? page.selectedItem.path : ""
                            }
                        }

                        Rectangle {
                            visible: page.selectedItem !== null
                            radius: 5
                            property string clr: page.kindColor(page.selectedItem ? page.selectedItem.kind : "")
                            implicitHeight: 22
                            implicitWidth: dKindLbl.implicitWidth + 14
                            color: Qt.rgba(Qt.color(clr).r, Qt.color(clr).g, Qt.color(clr).b, 0.15)
                            Controls.Label {
                                id: dKindLbl
                                anchors.centerIn: parent
                                font.pixelSize: 10
                                font.bold: true
                                color: parent.clr
                                text: page.kindLabel(page.selectedItem ? page.selectedItem.kind : "")
                            }
                        }
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        Controls.Button {
                            text: "运行"
                            icon.name: "media-playback-start"
                            enabled: page.selectedItem !== null && page.selectedItem.kind === "script" && page.selectedItem.exists
                            onClicked: managerBridge.runScript(page.selectedItem.id)
                        }
                        Controls.Button {
                            text: "文件内容"
                            highlighted: page.detailTab === 0
                            onClicked: page.detailTab = 0
                        }
                        Controls.Button {
                            text: "运行日志"
                            highlighted: page.detailTab === 1
                            onClicked: page.detailTab = 1
                        }
                        Controls.Button {
                            text: "打开目录"
                            icon.name: "folder-open"
                            enabled: page.selectedItem !== null
                            onClicked: managerBridge.openPathInFiles(page.selectedItem.path)
                        }
                        Controls.Button {
                            text: "外部编辑"
                            icon.name: "document-edit"
                            enabled: page.selectedItem !== null && page.selectedItem.exists
                            onClicked: managerBridge.openFileInEditor(page.selectedItem.path)
                        }
                    }

                    Kirigami.Separator { Layout.fillWidth: true }

                    Controls.ScrollView {
                        Layout.preferredHeight: 140
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true

                        Controls.TextArea {
                            readOnly: true
                            wrapMode: TextEdit.NoWrap
                            font.family: "monospace"
                            font.pixelSize: 11
                            text: !managerBridge ? "" : (page.detailTab === 0 ? managerBridge.selectedContent : managerBridge.selectedLogs)
                        }
                    }
                }
            }
        }
    }
}
