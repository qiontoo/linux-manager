import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: "Linux 软件管理"
    property bool stacked: page.width < 720

    property string currentView: "managed"
    property string searchQuery: ""
    property var selectedApp: null
    property var collapsedGroups: ({})
    onCurrentViewChanged: page.selectedApp = null

    function sourceColor(src) {
        if (src === "opt") return "#3b82f6"
        if (src === "bin") return "#8b5cf6"
        if (src === "deb") return "#0ea5e9"
        if (src === "appimage") return "#14b8a6"
        if (src === "github") return "#6366f1"
        if (src === "desktop") return "#10b981"
        if (src === "apt") return "#f59e0b"
        if (src === "snap") return "#ec4899"
        return "#6b7280"
    }

    function toggleGroup(groupName) {
        var next = Object.assign({}, page.collapsedGroups)
        next[groupName] = !Boolean(next[groupName])
        page.collapsedGroups = next
    }

    function groupedApps() {
        var all = []
        if (managerBridge) {
            if (page.currentView === "updates") {
                all = managerBridge.availableUpdates || []
            } else if (page.currentView === "discovered") {
                all = managerBridge.discoveredApps || []
            } else {
                all = managerBridge.appsData || []
            }
        }
        var q = (page.searchQuery || "").trim().toLowerCase()
        var map = {}
        var order = []
        for (var i = 0; i < all.length; i++) {
            var item = all[i]
            if (q.length > 0) {
                var hay = ((item.name || "") + " " + (item.id || "") + " " + (item.group || "") + " " + (item.description || "") + " " + (item.install_dir || "")).toLowerCase()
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

            Kirigami.Heading { level: 2; text: "软件管理" }
            Controls.ToolButton {
                text: managerBridge ? managerBridge.updateStatus : ""
                onClicked: {
                    page.currentView = "updates"
                    page.collapsedGroups = ({})
                }
            }
            Controls.Button {
                text: "刷新列表"
                icon.name: "view-refresh"
                onClicked: {
                    if (page.currentView === "discovered") {
                        managerBridge.discoverApps()
                    } else if (page.currentView === "updates") {
                        managerBridge.checkUpdates("all")
                    } else {
                        managerBridge.refreshApps(page.currentView)
                    }
                }
            }
            Controls.Button {
                text: "扫描新软件"
                icon.name: "edit-find"
                onClicked: managerBridge.discoverApps()
            }
            Controls.Button {
                text: "刷新 APT 并检查"
                icon.name: "download"
                enabled: managerBridge && !managerBridge.checkingUpdates
                onClicked: managerBridge.refreshAptAndCheckUpdates()
            }
            Controls.Button {
                objectName: "checkUpdatesButton"
                text: "检查更新"
                highlighted: true
                icon.name: "system-software-update"
                enabled: managerBridge && !managerBridge.checkingUpdates
                onClicked: managerBridge.checkUpdates("all")
            }
        }

        Flow {
            Layout.fillWidth: true
            spacing: 6

            Controls.TextField {
                width: Math.min(220, Math.max(150, page.width - 32))
                placeholderText: "搜索软件名、路径或分组..."
                text: page.searchQuery
                onTextChanged: page.searchQuery = text
            }

            Repeater {
                model: [
                    { key: "managed", label: "重点软件" },
                    { key: "updates", label: "可用更新" },
                    { key: "discovered", label: "新发现" },
                    { key: "desktop", label: "桌面应用" },
                    { key: "opt", label: "opt / bin" },
                    { key: "apt", label: "APT 可更新" },
                    { key: "snap", label: "Snap" }
                ]
                delegate: Controls.Button {
                    text: {
                        if (modelData.key === "updates" && managerBridge && managerBridge.updatesCount > 0) {
                            return modelData.label + " (" + managerBridge.updatesCount + ")"
                        }
                        if (modelData.key === "discovered" && managerBridge && managerBridge.discoveredCount > 0) {
                            return modelData.label + " (" + managerBridge.discoveredCount + ")"
                        }
                        return modelData.label
                    }
                    highlighted: page.currentView === modelData.key
                    onClicked: {
                        page.currentView = modelData.key
                        page.collapsedGroups = ({})
                        if (modelData.key === "discovered") {
                            managerBridge.discoverApps()
                        } else if (modelData.key !== "updates") {
                            managerBridge.refreshApps(modelData.key)
                        }
                    }
                }
            }
        }

        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: Boolean(managerBridge && managerBridge.discoveredCount > 0 && (page.height >= 520 || page.currentView === "discovered"))
            type: Kirigami.MessageType.Information
            text: managerBridge
                ? ("自动扫描发现 " + managerBridge.discoveredCount + " 个未纳管的新软件（本地 .deb / opt / AppImage），可一键加入重点管理。")
                : ""
            actions: [
                Kirigami.Action {
                    text: "查看新发现"
                    onTriggered: {
                        page.currentView = "discovered"
                        page.collapsedGroups = ({})
                    }
                },
                Kirigami.Action {
                    text: "一键全部纳管"
                    onTriggered: managerBridge.registerAllDiscoveredApps()
                }
            ]
        }

        // Main split: grouped apps list on left, launch & updates on right
        Controls.SplitView {
            Layout.preferredHeight: detailCard.Controls.SplitView.minimumHeight + (page.stacked ? 190 : 0)
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: page.stacked ? Qt.Vertical : Qt.Horizontal

            ListView {
                id: appList
                Controls.SplitView.preferredWidth: page.stacked ? page.width : Math.max(220, Math.min(340, Math.round(page.width * 0.34)))
                Controls.SplitView.minimumWidth: 180
                Controls.SplitView.preferredHeight: page.stacked ? Math.max(150, Math.round(page.height * 0.36)) : page.height
                Controls.SplitView.minimumHeight: page.stacked ? 140 : 0
                clip: true
                spacing: 4
                boundsBehavior: Flickable.StopAtBounds
                model: page.groupedApps()
                Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }

                delegate: Item {
                    width: Math.max(0, appList.width - 10)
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
                        id: appCard
                        anchors.fill: parent
                        visible: !modelData.isHeader
                        radius: 6
                        property var rowItem: modelData.item || ({})
                        property bool isSelected: Boolean(page.selectedApp && rowItem.id && page.selectedApp.id === rowItem.id)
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
                            onClicked: page.selectedApp = appCard.rowItem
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

                                Controls.Label {
                                    text: appCard.rowItem.name || appCard.rowItem.id || ""
                                    font.bold: appCard.isSelected
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }

                                Rectangle {
                                    radius: 4
                                    implicitHeight: 18
                                    implicitWidth: srcLbl.implicitWidth + 10
                                    color: Qt.rgba(0.5, 0.5, 0.5, 0.14)
                                    Controls.Label {
                                        id: srcLbl
                                        anchors.centerIn: parent
                                        font.pixelSize: 10
                                        color: page.sourceColor(appCard.rowItem.source)
                                        text: appCard.rowItem.source || "app"
                                    }
                                }
                            }

                            Controls.Label {
                                text: appCard.rowItem.version
                                    ? (appCard.rowItem.version + " · " + (appCard.rowItem.install_dir || appCard.rowItem.description || ""))
                                    : (appCard.rowItem.description || appCard.rowItem.install_dir || "")
                                opacity: 0.65
                                font.pixelSize: 11
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                    }
                }
            }

            // Right detail + update center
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
                            text: page.selectedApp ? (page.selectedApp.name || page.selectedApp.id) : "点击列表软件启动、定位目录或检查更新"
                        }
                        Controls.Label {
                            opacity: 0.7
                            elide: Text.ElideMiddle
                            Layout.fillWidth: true
                            text: page.selectedApp ? (page.selectedApp.install_dir || page.selectedApp.description || "") : ""
                        }
                    }

                    Controls.Label {
                        visible: page.selectedApp !== null
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                        opacity: 0.85
                        text: {
                            if (!page.selectedApp) return ""
                            var parts = ["来源: " + (page.selectedApp.source || "未知")]
                            if (page.selectedApp.version) parts.push("当前版本: " + page.selectedApp.version)
                            if (page.selectedApp.github_repo) parts.push("GitHub: " + page.selectedApp.github_repo)
                            if (page.selectedApp.update_note) parts.push("更新方式: " + page.selectedApp.update_note)
                            if (page.selectedApp.description) parts.push(page.selectedApp.description)
                            return parts.join("   |   ")
                        }
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6

                        Controls.Button {
                            text: "加入重点纳管"
                            highlighted: true
                            visible: Boolean(page.currentView === "discovered" && page.selectedApp)
                            onClicked: managerBridge.registerDiscoveredApp(page.selectedApp)
                        }
                        Controls.Button {
                            text: "启动应用"
                            enabled: Boolean(page.selectedApp && (page.selectedApp.launch_cmd || page.selectedApp.desktop_id))
                            onClicked: managerBridge.launchAppItem(
                                page.selectedApp.id,
                                page.selectedApp.desktop_id || "",
                                page.selectedApp.launch_cmd || ""
                            )
                        }
                        Controls.Button {
                            text: "打开安装目录"
                            enabled: Boolean(page.selectedApp && page.selectedApp.install_dir)
                            onClicked: managerBridge.openPathInFiles(page.selectedApp.install_dir)
                        }
                        Controls.Button {
                            objectName: "openReleaseButton"
                            text: "官方稳定版 Release"
                            visible: Boolean(page.selectedApp && page.selectedApp.id && page.selectedApp.github_repo)
                            onClicked: managerBridge.openRelease(page.selectedApp.id)
                        }
                        Controls.Button {
                            text: "更新此项"
                            visible: Boolean(page.selectedApp && !page.selectedApp.github_repo && page.selectedApp.update_cmd)
                            onClicked: managerBridge.triggerUpdate(page.selectedApp.id)
                        }
                        Controls.Button {
                            text: "一键升级 Snap"
                            onClicked: managerBridge.triggerUpdate("snap")
                        }
                        Controls.Button {
                            text: "一键升级 APT"
                            onClicked: managerBridge.triggerUpdate("apt")
                        }
                    }

                    Controls.Label {
                        text: "更新检查与升级输出"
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
                            wrapMode: TextEdit.WordWrap
                            font.family: "monospace"
                            font.pixelSize: 12
                            text: managerBridge ? managerBridge.updatesLog : ""
                        }
                    }
                }
            }
        }
    }
}
