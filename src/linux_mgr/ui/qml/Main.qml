import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: root
    title: "Linux管理"
    visible: false
    color: decor.windowBackgroundColor
    Component.onCompleted: decor.applyToWindow(root)
    width: 1120
    height: 740
    minimumWidth: 420
    minimumHeight: 380

    // Page names are shared with tray shortcuts and MUX notifications.
    property string currentTab: "Power"
    readonly property bool compactWindow: width < 800
    readonly property var groups: [
        { label: "电源与监控", shortName: "电源", icon: "battery-good", tabs: ["Power"] },
        { label: "硬件与性能", shortName: "硬件", icon: "computer-laptop", tabs: ["Gpu", "Hardware", "Tuning"] },
        { label: "外设", shortName: "外设", icon: "input-mouse", tabs: ["Peripherals", "Earbuds"] },
        { label: "脚本与服务", shortName: "服务", icon: "utilities-terminal", tabs: ["Scripts", "Services", "Registry"] },
        { label: "软件管理", shortName: "软件", icon: "applications-all", tabs: ["Apps"] },
        { label: "网络状态", shortName: "网络", icon: "network-wired", tabs: ["Network", "Proxy"] },
        { label: "设置", shortName: "设置", icon: "configure", tabs: ["Resident", "Appearance"] }
    ]
    readonly property var labels: ({ Gpu: "显卡模式", Hardware: "硬件开关", Tuning: "性能调优",
        Peripherals: "雷柏鼠标", Earbuds: "华为耳机", Scripts: "脚本与规则", Services: "系统服务", Registry: "配置与恢复",
        Network: "网络概览", Proxy: "代理控制", Resident: "托盘与自动化", Appearance: "外观设置" })
    readonly property var section: groups.find(g => g.tabs.includes(root.currentTab)) || groups[0]
    onCurrentTabChanged: {
        managerBridge.setPowerPolling(currentTab === "Power")
        if (currentTab === "Power" || currentTab === "Gpu" || currentTab === "Hardware" || currentTab === "Tuning") {
            managerBridge.refreshPower()
        }
        if (currentTab === "Scripts") managerBridge.refreshScripts()
        if (currentTab === "Services") managerBridge.refreshServices("managed")
        if (currentTab === "Apps") managerBridge.refreshApps("managed")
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
        background: Item {}
        AppearanceBackground { id: decor; anchors.fill: parent }

        GridLayout {
            anchors.fill: parent
            columns: root.compactWindow ? 1 : 2
            columnSpacing: 0
            rowSpacing: 0

            Rectangle {
                Layout.fillWidth: root.compactWindow
                Layout.fillHeight: !root.compactWindow
                Layout.minimumWidth: 0
                implicitWidth: root.compactWindow ? 0 : (root.width < 960 ? 152 : 180)
                implicitHeight: navigation.implicitHeight + 12
                color: decor.sidebarColor

                GridLayout {
                    id: navigation
                    anchors.top: parent.top
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.margins: 6
                    columns: root.compactWindow ? 7 : 1
                    columnSpacing: 2
                    rowSpacing: decor.compactDensity ? 2 : 5
                    uniformCellWidths: true
                    RowLayout {
                        visible: !root.compactWindow
                        Layout.leftMargin: 12
                        Layout.preferredHeight: 48
                        spacing: 10
                        Kirigami.Icon { source: "linux-manager"; fallback: "computer"; implicitWidth: 26; implicitHeight: 26 }
                        Controls.Label { text: root.title; font.pixelSize: 17; font.bold: true; color: decor.textColor }
                    }
                    Repeater {
                        model: root.groups
                        delegate: Controls.AbstractButton {
                            id: entry
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: root.compactWindow ? 34 : 42
                            checked: modelData.tabs.includes(root.currentTab)
                            text: root.compactWindow ? modelData.shortName : modelData.label
                            Accessible.name: modelData.label
                            onClicked: root.currentTab = modelData.tabs[0]
                            background: Rectangle {
                                radius: 8
                                color: entry.checked ? Qt.alpha(decor.accentColor, 0.20)
                                    : entry.hovered ? Qt.alpha(decor.textColor, 0.08) : "transparent"
                                border.color: entry.visualFocus ? decor.accentColor : "transparent"
                                Rectangle {
                                    visible: entry.checked && !root.compactWindow
                                    anchors.verticalCenter: parent.verticalCenter
                                    height: 20; width: 3; radius: 2; color: decor.accentColor
                                }
                            }
                            contentItem: RowLayout {
                                spacing: root.compactWindow ? 4 : 10
                                Item { Layout.fillWidth: root.compactWindow; implicitWidth: root.compactWindow ? 0 : 4 }
                                Kirigami.Icon {
                                    visible: root.width >= 600
                                    source: entry.modelData.icon
                                    fallback: "applications-system"
                                    implicitWidth: 20; implicitHeight: 20
                                }
                                Controls.Label { text: entry.text; font.bold: entry.checked; color: decor.textColor }
                                Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }
                                Controls.Label {
                                    visible: !root.compactWindow && entry.modelData.tabs[0] === "Apps" && text !== ""
                                    text: managerBridge && managerBridge.updatesCount > 0 ? managerBridge.updatesCount : ""
                                    color: decor.textColor
                                    rightPadding: 8
                                }
                            }
                        }
                    }
                }
            }
            ColumnLayout {
                Layout.minimumWidth: 0
                Layout.minimumHeight: 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 0
                RowLayout {
                    visible: root.section.tabs.length > 1
                    Layout.topMargin: 8
                    Layout.leftMargin: 12
                    Layout.rightMargin: 12
                    Layout.fillWidth: true
                    spacing: 4
                    Repeater {
                        model: root.section.tabs
                        delegate: ChoiceButton {
                            required property string modelData
                            Layout.fillWidth: root.compactWindow
                            Layout.minimumWidth: 0
                            text: root.labels[modelData] || ""
                            accent: decor.accentColor
                            foreground: decor.textColor
                            checked: root.currentTab === modelData
                            onClicked: root.currentTab = modelData
                        }
                    }
                    Item { visible: !root.compactWindow; Layout.fillWidth: true }
                }
                Loader {
                    id: pageLoader
                    objectName: "pageLoader"
                    Layout.minimumWidth: 0
                    Layout.minimumHeight: 0
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    source: root.currentTab + "Page.qml"
                    onLoaded: decor.applyToPage(item)
                }
                Connections {
                    target: pageLoader.item
                    ignoreUnknownSignals: true
                    function onOpenGpu() { root.currentTab = "Gpu" }
                }
            }
        }
    }
}
