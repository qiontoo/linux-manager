import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: root
    title: "Linux管理"
    width: 1080
    height: 700
    minimumWidth: 420
    minimumHeight: 380

    property int currentTab: 0
    property bool compactWindow: root.width < 760
    readonly property var pages: [
        { label: "电源与监控", shortName: "电源", icon: "battery-good", source: "PowerPage.qml" },
        { label: "脚本与规则", shortName: "脚本", icon: "utilities-terminal", source: "ScriptsPage.qml" },
        { label: "系统服务", shortName: "服务", icon: "system-run", source: "ServicesPage.qml" },
        { label: "软件管理", shortName: "软件", icon: "applications-all", source: "AppsPage.qml" },
        { label: "网络状态", shortName: "网络", icon: "network-wired", source: "NetworkPage.qml" },
        { label: "配置与备份", shortName: "配置", icon: "document-revert", source: "RegistryPage.qml" }
    ]

    function switchTab(idx) {
        root.currentTab = idx
        if (idx === 1) {
            managerBridge.refreshScripts()
        } else if (idx === 2) {
            managerBridge.refreshServices("managed")
        } else if (idx === 3) {
            managerBridge.refreshApps("managed")
        }
    }

    Connections {
        target: managerBridge
        function onToastMessage(level, message) {
            root.showPassiveNotification(message, level === "error" ? 4500 : 2500)
        }
    }

    pageStack.initialPage: stackContainer

    Kirigami.Page {
        id: stackContainer
        padding: 0
        globalToolBarStyle: Kirigami.ApplicationHeaderStyle.None

        GridLayout {
            anchors.fill: parent
            columns: root.compactWindow ? 1 : 2
            columnSpacing: 0
            rowSpacing: 0

            Rectangle {
                Layout.fillWidth: root.compactWindow
                Layout.fillHeight: !root.compactWindow
                implicitWidth: Math.max(56, Math.min(196, root.width - 704))
                implicitHeight: navigation.implicitHeight + 12
                color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.04)

                GridLayout {
                    id: navigation
                    anchors.top: parent.top
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.margins: 6
                    columns: root.compactWindow ? root.pages.length : 1
                    uniformCellWidths: true

                    Repeater {
                        model: root.pages
                        delegate: Controls.Button {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: root.compactWindow ? modelData.shortName : modelData.label
                            icon.name: modelData.icon
                            display: root.width < 600 ? Controls.AbstractButton.TextOnly
                                : !root.compactWindow && navigation.width < 132 ? Controls.AbstractButton.IconOnly : Controls.AbstractButton.TextBesideIcon
                            Controls.ToolTip.visible: hovered && display === Controls.AbstractButton.IconOnly
                            Controls.ToolTip.text: modelData.label
                            checked: root.currentTab === index
                            onClicked: root.switchTab(index)
                        }
                    }
                }
            }

            Loader {
                id: pageLoader
                Layout.minimumWidth: 0
                Layout.minimumHeight: 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                source: root.pages[root.currentTab].source
            }
        }
    }
}
