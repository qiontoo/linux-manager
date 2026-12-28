import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page
    title: "电源与硬件监控"
    property bool narrow: page.width < 620

    actions: [
        Kirigami.Action {
            text: "立即刷新"
            icon.name: "view-refresh"
            onTriggered: managerBridge.refreshPower()
        }
    ]

    property var snap: (managerBridge && managerBridge.powerData) ? managerBridge.powerData : ({})
    property var rm: snap.rmechrevo || ({})
    property var sensors: snap.sensors || ({})
    property var supply: snap.supply || ({})
    property var dgpu: snap.dgpu || ({})
    property var disp: snap.display || ({})

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        // Top hardware + dGPU status banner
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: GridLayout {
                columns: page.narrow ? 1 : 2
                columnSpacing: Kirigami.Units.largeSpacing
                rowSpacing: Kirigami.Units.smallSpacing

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    Kirigami.Heading {
                        level: 3
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: (rm.hardware_info && rm.hardware_info.product_name) ? rm.hardware_info.product_name : "机械革命蛟龙 · 电源与散热中枢"
                    }
                    Controls.Label {
                        opacity: 0.75
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: {
                            var ac = supply.ac_online ? "交流电源已接通" : "电池供电中"
                            var prof = snap.power_profile ? (" · KDE 档位: " + snap.power_profile) : ""
                            var mode = rm.available ? (" · 机身: " + rm.mode_label) : " · rmechrevo 离线"
                            return ac + mode + prof
                        }
                    }
                }

                Rectangle {
                    Layout.alignment: page.narrow ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
                    radius: 8
                    color: dgpu.sleeping ? Qt.rgba(0.18, 0.72, 0.38, 0.18) : Qt.rgba(0.95, 0.62, 0.12, 0.22)
                    border.width: 1
                    border.color: dgpu.sleeping ? "#2eb860" : "#f09c1f"
                    implicitHeight: 34
                    implicitWidth: dgpuBadgeLabel.implicitWidth + 24

                    Controls.Label {
                        id: dgpuBadgeLabel
                        anchors.centerIn: parent
                        font.bold: true
                        color: dgpu.sleeping ? "#2eb860" : "#f09c1f"
                        text: "独显 " + (dgpu.power_state || "unknown") + (dgpu.sleeping ? " · 休眠省电" : " · 已唤醒")
                    }
                }
            }
        }

        // 4 live metric cards
        GridLayout {
            Layout.fillWidth: true
            columns: page.narrow ? 1 : 2
            rowSpacing: Kirigami.Units.largeSpacing
            columnSpacing: Kirigami.Units.largeSpacing

            Kirigami.AbstractCard {
                Layout.fillWidth: true
                contentItem: ColumnLayout {
                    spacing: 6
                    Controls.Label { text: "APU 实时功耗 (PPT)"; opacity: 0.7 }
                    Kirigami.Heading {
                        level: 1
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: (sensors.apu_ppt_w !== undefined && sensors.apu_ppt_w !== null) ? (sensors.apu_ppt_w + " W") : "-- W"
                    }
                    Controls.Label {
                        opacity: 0.75
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: "CPU 温度: " + (sensors.cpu_temp_c ?? "--") + " °C  |  核显: " + (sensors.igpu_temp_c ?? "--") + " °C"
                    }
                }
            }

            Kirigami.AbstractCard {
                Layout.fillWidth: true
                contentItem: ColumnLayout {
                    spacing: 6
                    Controls.Label { text: "双风扇转速 (Uniwill EC)"; opacity: 0.7 }
                    Kirigami.Heading {
                        level: 1
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: (sensors.fan_main_rpm ?? "--") + " / " + (sensors.fan_secondary_rpm ?? "--") + " RPM"
                    }
                    Controls.Label {
                        opacity: 0.75
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: "主板 GPU 传感温度: " + (sensors.uniwill_gpu_temp_c ?? "--") + " °C"
                    }
                }
            }

            Kirigami.AbstractCard {
                Layout.fillWidth: true
                contentItem: ColumnLayout {
                    spacing: 6
                    Controls.Label { text: "电池状态 (BAT0)"; opacity: 0.7 }
                    Kirigami.Heading {
                        level: 1
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: (supply.battery_capacity !== undefined && supply.battery_capacity !== null) ? (supply.battery_capacity + "%") : "--%"
                    }
                    Controls.Label {
                        opacity: 0.75
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: "状态: " + (supply.battery_status || "unknown") + (rm.battery_info && rm.battery_info.health_percent ? ("  |  健康度: " + rm.battery_info.health_percent + "%") : "")
                    }
                }
            }

            Kirigami.AbstractCard {
                Layout.fillWidth: true
                contentItem: ColumnLayout {
                    spacing: 6
                    Controls.Label { text: "屏幕与 CPU 睿频"; opacity: 0.7 }
                    Kirigami.Heading {
                        level: 2
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: (disp.mode || "未知分辨率") + " · 亮度 " + (disp.brightness_percent ?? "--") + "%"
                    }
                    Controls.Label {
                        opacity: 0.75
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: "CPU 睿频 (boost): " + (snap.cpu_boost === true ? "已开启" : (snap.cpu_boost === false ? "已关闭（省电）" : "未知"))
                    }
                }
            }
        }

        // Controls card
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.mediumSpacing

                Kirigami.Heading { level: 3; text: "快捷策略控制" }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Controls.Label { text: "机身性能模式"; opacity: 0.75 }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Controls.Button {
                            text: "办公静音 (Office)"
                            highlighted: rm.mode === "office"
                            onClicked: managerBridge.setChassisMode("office")
                        }
                        Controls.Button {
                            text: "均衡模式 (Balanced)"
                            highlighted: rm.mode === "balanced"
                            onClicked: managerBridge.setChassisMode("balanced")
                        }
                        Controls.Button {
                            text: "狂暴模式 (Turbo)"
                            highlighted: rm.mode === "turbo"
                            onClicked: managerBridge.setChassisMode("turbo")
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Controls.Label { text: "内屏刷新率"; opacity: 0.75 }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Controls.Button {
                            text: "60 Hz（省电）"
                            highlighted: Boolean(disp.mode && disp.mode.indexOf("@60") !== -1)
                            onClicked: managerBridge.setRefreshRate(60)
                        }
                        Controls.Button {
                            text: "240 Hz（高刷）"
                            highlighted: Boolean(disp.mode && disp.mode.indexOf("@240") !== -1)
                            onClicked: managerBridge.setRefreshRate(240)
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Controls.Label { text: "CPU 睿频开关"; opacity: 0.75 }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Controls.Button {
                            text: snap.cpu_boost === true ? "关闭睿频（需授权）" : "开启睿频（需授权）"
                            onClicked: managerBridge.setCpuBoost(!(snap.cpu_boost === true))
                        }
                    }
                    Controls.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        opacity: 0.65
                        text: "注：只读 sysfs 采集独显状态，绝不调用 nvidia-smi 唤醒独显"
                    }
                }
            }
        }
    }
}
