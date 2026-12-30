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
    property string logFilter: ""
    property bool errorsOnly: false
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
        if (activeState === "failed") return "#d94343"
        if (activeState === "activating" || activeState === "reloading") return "#e08a1e"
        return "#8a8f98"
    }

    function countsSummary() {
        var all = (managerBridge && managerBridge.servicesData) ? managerBridge.servicesData : []
        var active = 0
        var failed = 0
        for (var i = 0; i < all.length; i++) {
            if (all[i].active === "active") active++
            else if (all[i].active === "failed") failed++
        }
        return { total: all.length, active: active, failed: failed }
    }

    function filteredLogsText() {
        var raw = managerBridge ? (managerBridge.selectedServiceLogs || "") : ""
        if (!raw) return ""
        var q = (page.logFilter || "").trim().toLowerCase()
        if (!page.errorsOnly && q.length === 0) return raw
        var lines = raw.split("\n")
        var out = []
        for (var i = 0; i < lines.length; i++) {
            var line = lines[i]
            var low = line.toLowerCase()
            if (page.errorsOnly) {
                if (low.indexOf("error") === -1 && low.indexOf("fail") === -1
                    && low.indexOf("warn") === -1 && low.indexOf("crit") === -1
                    && low.indexOf("traceback") === -1 && low.indexOf("异常") === -1
                    && low.indexOf("失败") === -1 && low.indexOf("错误") === -1) {
                    continue
                }
            }
            if (q.length > 0 && low.indexOf(q) === -1) continue
            out.push(line)
        }
        return out.length > 0 ? out.join("\n") : "（没有匹配的日志行）"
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
                    Kirigami.Heading { level: 2; text: "系统服务" }

                    Rectangle {
                        property var stats: page.countsSummary()
                        property string accent: stats.failed > 0 ? "#d94343" : "#2eb860"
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
                                text: parent.parent.stats.active + " / " + parent.parent.stats.total + " 运行中"
                                    + (parent.parent.stats.failed > 0 ? (" · " + parent.parent.stats.failed + " 异常") : "")
                            }
                        }
                    }
                    Item { Layout.fillWidth: true }
                }

                Flow {
                    Layout.alignment: page.width < 640 ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
                    spacing: 6
                    Controls.Button {
                        text: "刷新服务"
                        icon.name: "view-refresh"
                        onClicked: {
                            managerBridge.refreshServices(page.currentView)
                            if (page.selectedService) {
                                managerBridge.selectService(page.selectedService.id, page.selectedService.scope)
                            }
                        }
                    }
                }
            }
        }

        // Filter & view bar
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
            Layout.preferredHeight: detailCard.Controls.SplitView.minimumHeight + (page.stacked ? 210 : 0)
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: page.stacked ? Qt.Vertical : Qt.Horizontal

            ListView {
                id: serviceList
                Controls.SplitView.preferredWidth: page.stacked ? page.width : Math.max(250, Math.min(370, Math.round(page.width * 0.37)))
                Controls.SplitView.minimumWidth: 190
                Controls.SplitView.preferredHeight: page.stacked ? Math.max(170, Math.round(page.height * 0.36)) : page.height
                Controls.SplitView.minimumHeight: page.stacked ? 140 : 0
                clip: true
                spacing: 5
                boundsBehavior: Flickable.StopAtBounds
                model: page.groupedServices()
                Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }

                delegate: Item {
                    width: Math.max(0, serviceList.width - 10)
                    height: modelData.isHeader ? 30 : 60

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
                        id: svcCard
                        anchors.fill: parent
                        visible: !modelData.isHeader
                        radius: 9
                        property var rowItem: modelData.item || ({})
                        property bool isSelected: Boolean(page.selectedService && rowItem.unit && page.selectedService.unit === rowItem.unit && page.selectedService.scope === rowItem.scope)
                        property string dotClr: page.statusColor(rowItem.active)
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
                                page.selectedService = svcCard.rowItem
                                managerBridge.selectService(svcCard.rowItem.id, svcCard.rowItem.scope)
                            }
                        }

                        ColumnLayout {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 4

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Rectangle {
                                    width: 9
                                    height: 9
                                    radius: 4.5
                                    color: svcCard.dotClr
                                }

                                Controls.Label {
                                    text: svcCard.rowItem.name || svcCard.rowItem.unit || ""
                                    font.bold: true
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }

                                Rectangle {
                                    radius: 5
                                    implicitHeight: 19
                                    implicitWidth: scopeLbl.implicitWidth + 10
                                    property string clr: svcCard.rowItem.scope === "system" ? "#8b5cf6" : "#3daee9"
                                    color: Qt.rgba(Qt.color(clr).r, Qt.color(clr).g, Qt.color(clr).b, 0.14)
                                    Controls.Label {
                                        id: scopeLbl
                                        anchors.centerIn: parent
                                        font.pixelSize: 10
                                        font.bold: true
                                        color: parent.clr
                                        text: svcCard.rowItem.scope === "system" ? "系统" : "用户"
                                    }
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Controls.Label {
                                    text: {
                                        var item = svcCard.rowItem
                                        if (!item.active) return ""
                                        var parts = [item.active + "/" + (item.sub || "")]
                                        if (item.memory_mb !== null && item.memory_mb !== undefined) {
                                            parts.push(item.memory_mb + " MB")
                                        }
                                        return parts.join(" · ")
                                    }
                                    opacity: 0.65
                                    font.pixelSize: 11
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                // Mini memory bar
                                Rectangle {
                                    visible: svcCard.rowItem.memory_mb !== null && svcCard.rowItem.memory_mb !== undefined && svcCard.rowItem.memory_mb > 0
                                    width: 56
                                    height: 5
                                    radius: 2.5
                                    color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)
                                    Rectangle {
                                        height: parent.height
                                        radius: 2.5
                                        color: svcCard.rowItem.memory_mb > 500 ? "#e08a1e" : "#3daee9"
                                        width: Math.max(4, parent.width * Math.min(1.0, (svcCard.rowItem.memory_mb || 0) / 800))
                                    }
                                }
                            }
                        }
                    }
                }
            }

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
                                text: detail.name ? detail.name : "点击左侧服务查看状态与日志"
                            }
                            Controls.Label {
                                opacity: 0.65
                                elide: Text.ElideMiddle
                                Layout.fillWidth: true
                                text: detail.unit ? (detail.unit + " (" + detail.scope + ")") : ""
                            }
                        }

                        Rectangle {
                            visible: Boolean(detail.active)
                            radius: 12
                            property string clr: page.statusColor(detail.active)
                            implicitHeight: 28
                            implicitWidth: stateLbl.implicitWidth + 20
                            color: Qt.rgba(Qt.color(clr).r, Qt.color(clr).g, Qt.color(clr).b, 0.15)
                            border.width: 1
                            border.color: Qt.rgba(Qt.color(clr).r, Qt.color(clr).g, Qt.color(clr).b, 0.42)
                            Controls.Label {
                                id: stateLbl
                                anchors.centerIn: parent
                                font.bold: true
                                color: parent.clr
                                text: (detail.active || "") + (detail.sub ? (" · " + detail.sub) : "")
                            }
                        }
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        visible: Boolean(detail.unit)

                        Repeater {
                            model: {
                                if (!detail.unit) return []
                                var chips = ["自启: " + (detail.enabled || "未知")]
                                if (detail.pid > 0) chips.push("PID " + detail.pid)
                                if (detail.memory_mb !== null && detail.memory_mb !== undefined) chips.push("内存 " + detail.memory_mb + " MB")
                                if (detail.version) chips.push("v" + detail.version)
                                if (detail.ports && detail.ports.length > 0) chips.push("端口 " + detail.ports.join(", "))
                                return chips
                            }
                            delegate: Rectangle {
                                required property string modelData
                                radius: 6
                                implicitHeight: 22
                                implicitWidth: chipLbl.implicitWidth + 14
                                color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.06)
                                Controls.Label {
                                    id: chipLbl
                                    anchors.centerIn: parent
                                    font.pixelSize: 11
                                    text: modelData
                                }
                            }
                        }
                    }

                    Flow {
                        Layout.fillWidth: true
                        visible: Boolean(detail.unit)
                        spacing: 8

                        Controls.Button {
                            text: "启动"
                            icon.name: "media-playback-start"
                            highlighted: detail.active !== "active"
                            enabled: detail.active !== "active"
                            onClicked: managerBridge.runServiceAction("start", detail.id, detail.scope)
                        }
                        Controls.Button {
                            text: "重启"
                            icon.name: "view-refresh"
                            onClicked: managerBridge.runServiceAction("restart", detail.id, detail.scope)
                        }
                        Controls.Button {
                            text: "停止"
                            icon.name: "media-playback-stop"
                            enabled: detail.active === "active"
                            onClicked: managerBridge.runServiceAction("stop", detail.id, detail.scope)
                        }
                        Controls.Button {
                            text: detail.enabled === "enabled" ? "关闭自启" : "开启自启"
                            enabled: detail.enabled === "enabled" || detail.enabled === "disabled"
                            onClicked: managerBridge.runServiceAction(detail.enabled === "enabled" ? "disable" : "enable", detail.id, detail.scope)
                        }
                    }

                    Kirigami.Separator { Layout.fillWidth: true }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Controls.Label {
                            text: "日志 (journalctl)"
                            font.bold: true
                            opacity: 0.78
                        }
                        Item { Layout.fillWidth: true }
                        Controls.TextField {
                            Layout.preferredWidth: Math.min(180, Math.max(100, detailCard.width * 0.35))
                            placeholderText: "筛选日志..."
                            text: page.logFilter
                            onTextChanged: page.logFilter = text
                        }
                        Controls.Button {
                            text: "只看报错"
                            checkable: true
                            checked: page.errorsOnly
                            highlighted: page.errorsOnly
                            onToggled: page.errorsOnly = checked
                        }
                    }

                    Controls.ScrollView {
                        Layout.preferredHeight: 130
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true

                        Controls.TextArea {
                            readOnly: true
                            wrapMode: TextEdit.NoWrap
                            font.family: "monospace"
                            font.pixelSize: 11
                            text: page.filteredLogsText()
                        }
                    }
                }
            }
        }
    }
}
