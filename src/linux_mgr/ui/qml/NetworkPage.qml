import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: "本机网络状态"
    readonly property var snapshot: networkBridge ? networkBridge.networkData : ({})
    readonly property var services: snapshot.services || ({})
    readonly property var ufw: snapshot.ufw || ({})

    Component.onCompleted: networkBridge.refreshNetwork()

    component ValueLabel: Controls.Label {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
    }

    ResponsiveColumn {
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            Kirigami.Heading {
                Layout.fillWidth: true
                level: 3
                text: page.title
            }
            Controls.BusyIndicator {
                running: networkBridge && networkBridge.busy
                visible: running
                implicitHeight: Kirigami.Units.iconSizes.smallMedium
                implicitWidth: implicitHeight
            }
            Controls.Button {
                text: "立即刷新"
                icon.name: "view-refresh"
                enabled: networkBridge && !networkBridge.busy
                onClicked: networkBridge.refreshNetwork()
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            contentItem: ColumnLayout {
                Kirigami.Heading { level: 4; text: "Tailscale / FlClash 服务" }
                ValueLabel { text: "tailscaled.service · " + (page.services["tailscaled.service"] || "未知") }
                ValueLabel { text: "flclash-helper.service · " + (page.services["flclash-helper.service"] || "未知") }
                Kirigami.Separator { Layout.fillWidth: true }
                Kirigami.Heading { level: 4; text: "UFW 状态" }
                ValueLabel { text: "ufw.service · " + (page.services["ufw.service"] || "未知") }
                ValueLabel {
                    text: "配置: " + (page.ufw.configured || "未知") + "   |   状态: " + (page.ufw.runtime || "未知")
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            contentItem: ColumnLayout {
                Kirigami.Heading { level: 4; text: "本机接口" }
                ValueLabel {
                    visible: !page.snapshot.interfaces || !page.snapshot.interfaces.length
                    text: page.snapshot.interfaces ? "0 项" : "未知"
                }
                Repeater {
                    model: page.snapshot.interfaces || []
                    delegate: ColumnLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 2
                        ValueLabel {
                            font.bold: true
                            text: modelData.name + " · " + modelData.state
                        }
                        ValueLabel {
                            visible: text.length > 0
                            opacity: 0.75
                            text: modelData.addresses.join("  ·  ")
                        }
                    }
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            contentItem: ColumnLayout {
                Kirigami.Heading { level: 4; text: "本机监听端口摘要" }
                Repeater {
                    model: ["tcp", "udp"]
                    delegate: ValueLabel {
                        required property string modelData
                        readonly property var ports: page.snapshot.ports ? page.snapshot.ports[modelData] : null
                        text: modelData.toUpperCase() + " · " + (ports
                            ? ports.length + " 项   " + ports.slice(0, 16).join(", ") + (ports.length > 16 ? " …" : "")
                            : "未知")
                    }
                }
            }
        }
        Item { Layout.fillHeight: true }
    }
}
