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
    property var updateProg: (managerBridge && managerBridge.updateProgress)
        ? managerBridge.updateProgress
        : ({ active: false, target: "", stage: "", percent: 0, detail: "" })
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
        if (src === "flatpak") return "#06b6d4"
        if (src === "fwupd") return "#f97316"
        return "#6b7280"
    }

    function sourceLabel(src) {
        if (src === "deb") return "deb"
        if (src === "opt") return "opt"
        if (src === "bin") return "bin"
        if (src === "appimage") return "AppImage"
        if (src === "github") return "GitHub"
        if (src === "desktop") return "桌面"
        if (src === "apt") return "APT"
        if (src === "snap") return "Snap"
        if (src === "flatpak") return "Flatpak"
        if (src === "fwupd") return "固件"
        return src || "app"
    }

    function canLaunch(item) {
        return Boolean(item && (item.launch_cmd || item.desktop_id))
    }

    function isBusyUpdating() {
        return Boolean(managerBridge && managerBridge.updatingTarget && managerBridge.updatingTarget.length > 0)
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

                    Kirigami.Heading { level: 2; text: "软件管理" }

                    Rectangle {
                        id: updatePill
                        radius: 12
                        property bool checking: Boolean(managerBridge && managerBridge.checkingUpdates)
                        property int count: managerBridge ? managerBridge.updatesCount : 0
                        property string accent: checking ? "#3daee9" : (count > 0 ? "#e08a1e" : "#2eb860")

                        color: Qt.rgba(Qt.color(accent).r, Qt.color(accent).g, Qt.color(accent).b, 0.14)
                        border.width: 1
                        border.color: Qt.rgba(Qt.color(accent).r, Qt.color(accent).g, Qt.color(accent).b, 0.42)
                        implicitHeight: 28
                        implicitWidth: pillRow.implicitWidth + 20

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                page.currentView = "updates"
                                page.collapsedGroups = ({})
                            }
                        }

                        RowLayout {
                            id: pillRow
                            anchors.centerIn: parent
                            spacing: 6

                            Controls.BusyIndicator {
                                visible: updatePill.checking
                                running: updatePill.checking
                                implicitWidth: 14
                                implicitHeight: 14
                            }
                            Rectangle {
                                visible: !updatePill.checking
                                width: 8
                                height: 8
                                radius: 4
                                color: updatePill.accent
                            }
                            Controls.Label {
                                text: {
                                    if (updatePill.checking) return "正在检查更新…"
                                    if (page.isBusyUpdating()) return "正在更新 " + managerBridge.updatingTarget + "…"
                                    if (updatePill.count > 0) return "发现 " + updatePill.count + " 项可更新"
                                    return "全部最新"
                                }
                                font.bold: true
                                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 0.5)
                                color: updatePill.accent
                            }
                        }
                    }

                    Item { Layout.fillWidth: true }
                }

                Flow {
                    Layout.alignment: page.width < 640 ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
                    Layout.fillWidth: page.width < 640
                    spacing: 6

                    Controls.Button {
                        text: "扫描新软件"
                        icon.name: "edit-find"
                        onClicked: managerBridge.discoverApps()
                    }
                    Controls.Button {
                        text: "刷新 APT"
                        icon.name: "download"
                        enabled: managerBridge && !managerBridge.checkingUpdates && !page.isBusyUpdating()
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
            }
        }

        // Search & View Tabs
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

        // Batch update bar in updates view
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            visible: Boolean(page.currentView === "updates" && managerBridge && managerBridge.updatesCount > 0)
            contentItem: Flow {
                Layout.fillWidth: true
                spacing: 8

                Controls.Label {
                    text: "批量操作："
                    font.bold: true
                    opacity: 0.78
                    height: 30
                    verticalAlignment: Text.AlignVCenter
                }
                Controls.Button {
                    text: "一键升级全部 APT"
                    icon.name: "system-software-update"
                    enabled: !page.isBusyUpdating()
                    onClicked: managerBridge.triggerUpdate("apt")
                }
                Controls.Button {
                    text: "一键升级全部 Snap"
                    icon.name: "package-x-generic"
                    enabled: !page.isBusyUpdating()
                    onClicked: managerBridge.triggerUpdate("snap")
                }
                Controls.Button {
                    text: "一键更新全部固件"
                    icon.name: "application-x-firmware"
                    enabled: !page.isBusyUpdating()
                    onClicked: managerBridge.triggerUpdate("fwupd")
                }
            }
        }

        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: Boolean(managerBridge && managerBridge.discoveredCount > 0 && (page.height >= 540 || page.currentView === "discovered"))
            type: Kirigami.MessageType.Information
            text: managerBridge
                ? ("发现 " + managerBridge.discoveredCount + " 个未纳管的新软件，可一键加入重点管理。")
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

        // Main split: grouped icon list on left, hero detail on right
        Controls.SplitView {
            Layout.preferredHeight: detailCard.Controls.SplitView.minimumHeight + (page.stacked ? 220 : 0)
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: page.stacked ? Qt.Vertical : Qt.Horizontal

            ListView {
                id: appList
                Controls.SplitView.preferredWidth: page.stacked ? page.width : Math.max(260, Math.min(390, Math.round(page.width * 0.40)))
                Controls.SplitView.minimumWidth: 200
                Controls.SplitView.preferredHeight: page.stacked ? Math.max(180, Math.round(page.height * 0.38)) : page.height
                Controls.SplitView.minimumHeight: page.stacked ? 150 : 0
                clip: true
                spacing: 5
                boundsBehavior: Flickable.StopAtBounds
                model: page.groupedApps()
                Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }

                delegate: Item {
                    width: Math.max(0, appList.width - 10)
                    height: modelData.isHeader ? 30 : 60

                    // Group Header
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
                            Controls.Label {
                                text: modelData.collapsed ? "▸" : "▾"
                                opacity: 0.65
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
                                opacity: 0.6
                            }
                        }
                    }

                    // App Row Card
                    Rectangle {
                        id: appCard
                        anchors.fill: parent
                        visible: !modelData.isHeader
                        radius: 9
                        property var rowItem: modelData.item || ({})
                        property bool isSelected: Boolean(page.selectedApp && rowItem.id && page.selectedApp.id === rowItem.id)
                        property string accent: page.sourceColor(rowItem.source)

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
                                page.selectedApp = appCard.rowItem
                                if ((appCard.rowItem.github_repo || appCard.rowItem.gitea_repo || appCard.rowItem.radicle_repo) && !page.isBusyUpdating()) {
                                    managerBridge.loadReleaseNotes(appCard.rowItem.id)
                                }
                            }
                        }

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 10

                            // Rounded Icon Frame
                            Rectangle {
                                width: 40
                                height: 40
                                radius: 10
                                Layout.alignment: Qt.AlignVCenter
                                color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.05)

                                Kirigami.Icon {
                                    anchors.centerIn: parent
                                    width: 30
                                    height: 30
                                    source: appCard.rowItem.icon || "application-x-executable"
                                    fallback: "application-x-executable"
                                }
                            }

                            // Name + Subtitle
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.alignment: Qt.AlignVCenter
                                spacing: 2

                                Controls.Label {
                                    text: appCard.rowItem.name || appCard.rowItem.id || ""
                                    font.bold: true
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }

                                Controls.Label {
                                    text: {
                                        if (page.currentView === "updates") {
                                            return appCard.rowItem.version || appCard.rowItem.description || ""
                                        }
                                        return appCard.rowItem.version
                                            ? appCard.rowItem.version
                                            : (appCard.rowItem.description || appCard.rowItem.install_dir || "")
                                    }
                                    color: page.currentView === "updates" ? "#e08a1e" : Kirigami.Theme.textColor
                                    opacity: page.currentView === "updates" ? 0.95 : 0.62
                                    font.pixelSize: 11
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                            }

                            // Right inline quick actions
                            Controls.Button {
                                visible: page.currentView === "updates" && Boolean(appCard.rowItem.can_auto_update)
                                text: (managerBridge && managerBridge.updatingTarget === appCard.rowItem.update_target) ? "更新中" : "更新"
                                highlighted: true
                                enabled: !page.isBusyUpdating()
                                Layout.preferredHeight: 28
                                onClicked: {
                                    page.selectedApp = appCard.rowItem
                                    managerBridge.triggerUpdate(appCard.rowItem.update_target)
                                }
                            }

                            Controls.Button {
                                visible: page.currentView === "updates" && !Boolean(appCard.rowItem.can_auto_update) && Boolean(appCard.rowItem.github_repo || appCard.rowItem.gitea_repo || appCard.rowItem.radicle_repo)
                                text: "下载"
                                Layout.preferredHeight: 28
                                onClicked: {
                                    page.selectedApp = appCard.rowItem
                                    managerBridge.openRelease(appCard.rowItem.id)
                                }
                            }

                            Controls.Button {
                                visible: page.currentView === "discovered"
                                text: "纳管"
                                highlighted: true
                                Layout.preferredHeight: 28
                                onClicked: managerBridge.registerDiscoveredApp(appCard.rowItem)
                            }

                            RowLayout {
                                visible: page.currentView !== "updates" && page.currentView !== "discovered"
                                spacing: 4

                                Rectangle {
                                    radius: 5
                                    implicitHeight: 20
                                    implicitWidth: srcLbl.implicitWidth + 12
                                    color: Qt.rgba(Qt.color(appCard.accent).r, Qt.color(appCard.accent).g, Qt.color(appCard.accent).b, 0.14)
                                    Controls.Label {
                                        id: srcLbl
                                        anchors.centerIn: parent
                                        font.pixelSize: 10
                                        font.bold: true
                                        color: appCard.accent
                                        text: page.sourceLabel(appCard.rowItem.source)
                                    }
                                }

                                Controls.ToolButton {
                                    visible: page.canLaunch(appCard.rowItem)
                                    icon.name: "media-playback-start"
                                    implicitWidth: 28
                                    implicitHeight: 28
                                    Controls.ToolTip.visible: hovered
                                    Controls.ToolTip.text: "启动"
                                    onClicked: managerBridge.launchAppItem(
                                        appCard.rowItem.id,
                                        appCard.rowItem.desktop_id || "",
                                        appCard.rowItem.launch_cmd || ""
                                    )
                                }
                            }
                        }
                    }
                }
            }

            // Right Hero Detail + Update Center
            Kirigami.AbstractCard {
                id: detailCard
                Controls.SplitView.fillWidth: true
                Controls.SplitView.fillHeight: true
                Controls.SplitView.minimumWidth: 230
                Controls.SplitView.minimumHeight: implicitHeight

                contentItem: ColumnLayout {
                    spacing: Kirigami.Units.mediumSpacing

                    // Hero Header
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 14

                        Rectangle {
                            width: 58
                            height: 58
                            radius: 14
                            visible: page.selectedApp !== null
                            color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.05)
                            border.width: 1
                            border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)

                            Kirigami.Icon {
                                anchors.centerIn: parent
                                width: 42
                                height: 42
                                source: (page.selectedApp && page.selectedApp.icon) ? page.selectedApp.icon : "application-x-executable"
                                fallback: "application-x-executable"
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4

                            Kirigami.Heading {
                                level: 2
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                text: page.selectedApp ? (page.selectedApp.name || page.selectedApp.id) : "点击左侧软件查看详情与更新"
                            }

                            Flow {
                                Layout.fillWidth: true
                                spacing: 6
                                visible: page.selectedApp !== null

                                Rectangle {
                                    radius: 5
                                    implicitHeight: 20
                                    implicitWidth: dSrcLbl.implicitWidth + 12
                                    property string clr: page.sourceColor(page.selectedApp ? page.selectedApp.source : "")
                                    color: Qt.rgba(Qt.color(clr).r, Qt.color(clr).g, Qt.color(clr).b, 0.15)
                                    Controls.Label {
                                        id: dSrcLbl
                                        anchors.centerIn: parent
                                        font.pixelSize: 10
                                        font.bold: true
                                        color: parent.clr
                                        text: page.sourceLabel(page.selectedApp ? page.selectedApp.source : "")
                                    }
                                }

                                Rectangle {
                                    visible: Boolean(page.selectedApp && page.selectedApp.version)
                                    radius: 5
                                    implicitHeight: 20
                                    implicitWidth: dVerLbl.implicitWidth + 12
                                    color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.08)
                                    Controls.Label {
                                        id: dVerLbl
                                        anchors.centerIn: parent
                                        font.pixelSize: 10
                                        text: (page.selectedApp && page.selectedApp.version) ? page.selectedApp.version : ""
                                    }
                                }
                            }

                            Controls.Label {
                                visible: page.selectedApp !== null && Boolean(page.selectedApp.description)
                                wrapMode: Text.Wrap
                                Layout.fillWidth: true
                                opacity: 0.72
                                text: (page.selectedApp && page.selectedApp.description) ? page.selectedApp.description : ""
                            }
                        }
                    }

                    // Metadata chips line
                    Controls.Label {
                        visible: page.selectedApp !== null
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                        opacity: 0.65
                        font.pixelSize: 11
                        text: {
                            if (!page.selectedApp) return ""
                            var parts = []
                            if (page.selectedApp.install_dir) parts.push("位置: " + page.selectedApp.install_dir)
                            if (page.selectedApp.github_repo) parts.push("GitHub: " + page.selectedApp.github_repo)
                            if (page.selectedApp.gitea_repo) parts.push("Gitea: " + page.selectedApp.gitea_repo)
                            if (page.selectedApp.radicle_repo) parts.push("Radicle: " + page.selectedApp.radicle_repo + "@" + (page.selectedApp.radicle_branch || "main"))
                            if (page.selectedApp.update_note) parts.push(page.selectedApp.update_note)
                            return parts.join("  ·  ")
                        }
                    }

                    // Action Buttons
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8

                        Controls.Button {
                            text: "加入重点纳管"
                            highlighted: true
                            icon.name: "list-add"
                            visible: Boolean(page.currentView === "discovered" && page.selectedApp)
                            onClicked: managerBridge.registerDiscoveredApp(page.selectedApp)
                        }

                        Controls.Button {
                            text: (managerBridge && managerBridge.updatingTarget && page.selectedApp && managerBridge.updatingTarget === (page.selectedApp.update_target || page.selectedApp.id))
                                ? "正在更新…"
                                : "一键更新"
                            highlighted: true
                            icon.name: "system-software-update"
                            enabled: !page.isBusyUpdating()
                            visible: Boolean(page.selectedApp && page.selectedApp.can_auto_update && page.currentView !== "discovered")
                            onClicked: managerBridge.triggerUpdate(page.selectedApp.update_target || page.selectedApp.id)
                        }

                        Controls.Button {
                            text: "启动应用"
                            icon.name: "media-playback-start"
                            visible: Boolean(page.selectedApp && page.canLaunch(page.selectedApp))
                            onClicked: managerBridge.launchAppItem(
                                page.selectedApp.id,
                                page.selectedApp.desktop_id || "",
                                page.selectedApp.launch_cmd || ""
                            )
                        }

                        Controls.Button {
                            text: "打开目录"
                            icon.name: "folder-open"
                            visible: Boolean(page.selectedApp && page.selectedApp.install_dir)
                            onClicked: managerBridge.openPathInFiles(page.selectedApp.install_dir)
                        }

                        Controls.Button {
                            objectName: "openReleaseButton"
                            text: "官方 Release"
                            icon.name: "globe"
                            visible: Boolean(page.selectedApp && page.selectedApp.id && (page.selectedApp.github_repo || page.selectedApp.gitea_repo || page.selectedApp.radicle_repo))
                            onClicked: managerBridge.openRelease(page.selectedApp.id)
                        }

                        Controls.Button {
                            text: "打开官网下载"
                            icon.name: "download"
                            visible: Boolean(page.selectedApp && page.selectedApp.update_url && !page.selectedApp.github_repo && !page.selectedApp.gitea_repo && !page.selectedApp.radicle_repo)
                            onClicked: managerBridge.openUrl(page.selectedApp.update_url)
                        }
                    }

                    Kirigami.Separator { Layout.fillWidth: true }

                    // Sleek live update progress card
                    Rectangle {
                        id: progressCard
                        Layout.fillWidth: true
                        visible: Boolean(page.updateProg && page.updateProg.active)
                        radius: 10
                        color: Qt.rgba(0.24, 0.68, 0.91, 0.10)
                        border.width: 1
                        border.color: Qt.rgba(0.24, 0.68, 0.91, 0.36)
                        implicitHeight: progCol.implicitHeight + 20

                        property real pct: (page.updateProg && page.updateProg.percent !== undefined) ? page.updateProg.percent : -1
                        property bool determinate: pct >= 0

                        ColumnLayout {
                            id: progCol
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: 12
                            anchors.rightMargin: 12
                            spacing: 7

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Controls.BusyIndicator {
                                    visible: progressCard.visible
                                    running: progressCard.visible
                                    implicitWidth: 16
                                    implicitHeight: 16
                                }
                                Controls.Label {
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    font.bold: true
                                    text: (page.updateProg.stage || "更新中")
                                        + (page.updateProg.target ? (" · " + page.updateProg.target) : "")
                                }
                                Controls.Label {
                                    font.bold: true
                                    color: "#2ea3d6"
                                    text: progressCard.determinate ? (Math.round(progressCard.pct) + "%") : "处理中"
                                }
                            }

                            Rectangle {
                                id: progTrack
                                Layout.fillWidth: true
                                height: 8
                                radius: 4
                                clip: true
                                color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.12)

                                // Determinate smooth bar
                                Rectangle {
                                    visible: progressCard.determinate
                                    height: parent.height
                                    radius: 4
                                    color: progressCard.pct >= 100 ? "#2eb860" : "#3daee9"
                                    width: Math.max(8, parent.width * Math.max(0.02, Math.min(1.0, progressCard.pct / 100)))
                                    Behavior on width {
                                        NumberAnimation { duration: 220; easing.type: Easing.OutCubic }
                                    }
                                }

                                // Indeterminate sliding pill
                                Rectangle {
                                    id: pulseBar
                                    visible: !progressCard.determinate && progressCard.visible
                                    width: Math.max(48, parent.width * 0.28)
                                    height: parent.height
                                    radius: 4
                                    color: "#3daee9"
                                    SequentialAnimation on x {
                                        running: pulseBar.visible
                                        loops: Animation.Infinite
                                        NumberAnimation {
                                            from: 0
                                            to: Math.max(0, progTrack.width - pulseBar.width)
                                            duration: 950
                                            easing.type: Easing.InOutQuad
                                        }
                                        NumberAnimation {
                                            from: Math.max(0, progTrack.width - pulseBar.width)
                                            to: 0
                                            duration: 950
                                            easing.type: Easing.InOutQuad
                                        }
                                    }
                                }
                            }

                            Controls.Label {
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                opacity: 0.72
                                font.pixelSize: 11
                                text: page.updateProg.detail || ""
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Controls.Label {
                            text: "版本更新内容 / 运行日志"
                            font.bold: true
                            opacity: 0.78
                        }
                        Controls.BusyIndicator {
                            visible: Boolean(
                                (managerBridge && (managerBridge.checkingUpdates || managerBridge.loadingReleaseNotes))
                                || page.isBusyUpdating()
                            )
                            running: visible
                            implicitWidth: 16
                            implicitHeight: 16
                        }
                        Item { Layout.fillWidth: true }
                        Controls.ToolButton {
                            text: "更新总览"
                            visible: !page.isBusyUpdating()
                            onClicked: managerBridge.showUpdatesSummary()
                        }
                        Controls.Label {
                            opacity: 0.55
                            font.pixelSize: 11
                            text: managerBridge ? managerBridge.updateStatus : ""
                        }
                    }

                    Controls.ScrollView {
                        Layout.preferredHeight: 120
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true

                        Controls.TextArea {
                            readOnly: true
                            wrapMode: TextEdit.WordWrap
                            font.family: "monospace"
                            font.pixelSize: 11
                            text: managerBridge ? managerBridge.updatesLog : ""
                        }
                    }
                }
            }
        }
    }
}
