import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: "本机网络状态"
    property bool narrow: page.width < 680
    readonly property var snapshot: networkBridge ? networkBridge.networkData : ({})
    readonly property var services: snapshot.services || ({})
    readonly property var ufw: snapshot.ufw || ({})

    Component.onCompleted: networkBridge.refreshNetwork()

    function serviceHealthy(state) {
        return typeof state === "string" && state.indexOf("active/") === 0
    }

    function stateColor(ok, state) {
        if (ok) return "#2eb860"
        if (!state || state === "unknown") return "#8a8f98"
        return "#e08a1e"
    }

    function stateLabel(state) {
        if (!state || state === "unknown") return "未知"
        if (state.indexOf("active/") === 0) return "运行中"
        if (state === "not-found") return "未安装"
        return state
    }

    component StatusBadge: Rectangle {
        property string titleText: ""
        property string statusText: "未知"
        property string accent: "#8a8f98"

        radius: 10
        color: Qt.rgba(Qt.color(accent).r, Qt.color(accent).g, Qt.color(accent).b, 0.12)
        border.width: 1
        border.color: Qt.rgba(Qt.color(accent).r, Qt.color(accent).g, Qt.color(accent).b, 0.36)
        implicitHeight: 54
        Layout.fillWidth: true

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 12
            spacing: 10
            Rectangle { width: 10; height: 10; radius: 5; color: accent }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 1
                Controls.Label { text: titleText; opacity: 0.7; font.pixelSize: 11 }
                Controls.Label { text: statusText; font.bold: true; color: accent; elide: Text.ElideRight; Layout.fillWidth: true }
            }
        }
    }

    ResponsiveColumn {
        spacing: Kirigami.Units.largeSpacing

        // Top Network Health Card
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 12

                RowLayout {
                    Layout.fillWidth: true
                    Kirigami.Heading { Layout.fillWidth: true; level: 2; text: "网络体检总览" }
                    Controls.BusyIndicator {
                        running: networkBridge && networkBridge.busy
                        visible: running
                        implicitHeight: 20
                        implicitWidth: 20
                    }
                    Controls.Button {
                        text: "立即刷新"
                        icon.name: "view-refresh"
                        enabled: networkBridge && !networkBridge.busy
                        onClicked: networkBridge.refreshNetwork()
                    }
                }

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 3
                    columnSpacing: Kirigami.Units.mediumSpacing
                    rowSpacing: Kirigami.Units.smallSpacing

                    StatusBadge {
                        titleText: "Tailscale 异地组网"
                        statusText: page.stateLabel(page.services["tailscaled.service"])
                        accent: page.stateColor(page.serviceHealthy(page.services["tailscaled.service"]), page.services["tailscaled.service"])
                    }

                    StatusBadge {
                        titleText: "FlClash 代理辅助"
                        statusText: page.stateLabel(page.services["flclash-helper.service"])
                        accent: page.stateColor(page.serviceHealthy(page.services["flclash-helper.service"]), page.services["flclash-helper.service"])
                    }

                    StatusBadge {
                        titleText: "UFW 防火墙"
                        statusText: (page.ufw.runtime === "active" ? "已启用" : (page.ufw.runtime === "inactive" ? "未开启" : "未知"))
                            + (page.ufw.configured && page.ufw.configured !== "unknown" ? (" · 配置 " + page.ufw.configured) : "")
                        accent: page.ufw.runtime === "active" ? "#2eb860" : (page.ufw.runtime === "inactive" ? "#e08a1e" : "#8a8f98")
                    }
                }
            }
        }

        // Interfaces & Ports 2-column grid
        GridLayout {
            Layout.fillWidth: true
            columns: page.narrow ? 1 : 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.largeSpacing

            // Left: Interfaces
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.preferredWidth: page.narrow ? -1 : 1
                Layout.minimumWidth: 0
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 10
                    Kirigami.Heading { level: 3; text: "本机网络接口" }

                    Controls.Label {
                        visible: !page.snapshot.interfaces || !page.snapshot.interfaces.length
                        opacity: 0.65
                        text: page.snapshot.interfaces ? "0 项" : "未知"
                    }

                    Repeater {
                        model: page.snapshot.interfaces || []
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            clip: true
                            radius: 8
                            property bool isUp: String(modelData.state || "").toUpperCase() === "UP"
                            color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.04)
                            border.width: 1
                            border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.09)
                            implicitHeight: ifaceCol.implicitHeight + 18

                            ColumnLayout {
                                id: ifaceCol
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.verticalCenter: parent.verticalCenter
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                spacing: 5

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    Rectangle { width: 8; height: 8; radius: 4; color: parent.parent.parent.isUp ? "#2eb860" : "#8a8f98" }
                                    Controls.Label { font.bold: true; text: modelData.name || ""; textFormat: Text.PlainText; elide: Text.ElideRight }
                                    Item { Layout.fillWidth: true }
                                    Controls.Label {
                                        opacity: 0.65
                                        font.pixelSize: 11
                                        text: modelData.state || ""
                                    }
                                }

                                Flow {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    visible: Boolean(modelData.addresses && modelData.addresses.length > 0)
                                    Repeater {
                                        model: modelData.addresses || []
                                        delegate: Rectangle {
                                            required property string modelData
                                            radius: 5
                                            implicitHeight: 20
                                            implicitWidth: Math.min(addrLbl.implicitWidth + 12, Math.max(80, ifaceCol.width))
                                            color: Qt.rgba(0.24, 0.68, 0.91, 0.12)
                                            Controls.Label {
                                                id: addrLbl
                                                anchors.verticalCenter: parent.verticalCenter
                                                anchors.left: parent.left
                                                anchors.right: parent.right
                                                anchors.leftMargin: 6
                                                anchors.rightMargin: 6
                                                elide: Text.ElideMiddle
                                                font.pixelSize: 10
                                                font.family: "monospace"
                                                textFormat: Text.PlainText
                                                text: modelData
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // Right: Listening ports chips
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.preferredWidth: page.narrow ? -1 : 1
                Layout.minimumWidth: 0
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 12
                    Kirigami.Heading { level: 3; text: "本机监听端口" }

                    Repeater {
                        model: ["tcp", "udp"]
                        delegate: ColumnLayout {
                            required property string modelData
                            readonly property var ports: page.snapshot.ports ? page.snapshot.ports[modelData] : null
                            Layout.fillWidth: true
                            spacing: 6

                            Controls.Label {
                                font.bold: true
                                text: modelData.toUpperCase() + " · " + (ports ? (ports.length + " 个端口") : "未知")
                            }

                            Flow {
                                Layout.fillWidth: true
                                spacing: 6
                                visible: Boolean(ports && ports.length > 0)
                                Repeater {
                                    model: ports ? ports.slice(0, 28) : []
                                    delegate: Rectangle {
                                        required property var modelData
                                        radius: 6
                                        implicitHeight: 24
                                        implicitWidth: pLbl.implicitWidth + 14
                                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.06)
                                        border.width: 1
                                        border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)
                                        Controls.Label {
                                            id: pLbl
                                            anchors.centerIn: parent
                                            font.family: "monospace"
                                            font.pixelSize: 11
                                            text: String(modelData)
                                        }
                                    }
                                }
                            }

                            Controls.Label {
                                visible: Boolean(ports && ports.length > 28)
                                opacity: 0.6
                                font.pixelSize: 11
                                text: "… 其余 " + (ports ? (ports.length - 28) : 0) + " 个端口已省略"
                            }
                        }
                    }
                }
            }
        }
    }
}
