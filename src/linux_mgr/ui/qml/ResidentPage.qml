import QtQuick
import QtQuick.Controls as C
import QtQuick.Layouts
import org.kde.kirigami as K

K.ScrollablePage {
    id: page
    title: "托盘与自动化"
    readonly property var opts: resident ? resident.settings : ({})
    readonly property var rm: managerBridge ? (managerBridge.powerData.rmechrevo || {}) : ({})
    readonly property var driver: rm.driver_status || ({})
    readonly property var hw: rm.hardware_info || ({})
    readonly property var bat: rm.battery_info || ({})
    readonly property var startupNames: ["off", "window", "tray"]
    readonly property bool compact: width < 580
    function value(x, unit) { return x === undefined || x === null ? "—" : x + (unit || "") }

    component Line: C.Label {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
    }
    ColumnLayout {
        spacing: K.Units.largeSpacing
        K.Heading { level: 2; text: "登录与电源联动" }
        K.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 10
                GridLayout {
                    Layout.fillWidth: true
                    columns: page.compact ? 1 : 2
                    columnSpacing: 24
                    C.Label { text: "登录 KDE 后" }
                    C.ComboBox {
                        Layout.fillWidth: true
                        model: ["不自动启动", "打开窗口", "仅显示托盘"]
                        enabled: page.opts.startup !== "external"
                        currentIndex: page.startupNames.indexOf(page.opts.startup)
                        onActivated: resident.configure("startup", page.startupNames[index])
                    }
                    C.Label { text: "接通电源" }
                    C.ComboBox {
                        Layout.fillWidth: true
                        model: ["保持当前机身模式", "狂暴", "均衡", "办公", "自定义"]
                        currentIndex: (page.opts.plugged ?? -1) + 1
                        onActivated: resident.configure("plugged", String(index - 1))
                    }
                    C.Label { text: "使用电池" }
                    C.ComboBox {
                        Layout.fillWidth: true
                        model: ["保持当前机身模式", "狂暴", "均衡", "办公", "自定义"]
                        currentIndex: (page.opts.unplugged ?? -1) + 1
                        onActivated: resident.configure("unplugged", String(index - 1))
                    }
                }
                Line { opacity: 0.75; text: "关闭窗口后托盘继续运行。自动档在登录和供电变化时生效，手动选择会保持到下次插拔电。两项都设为保持当前时结束临时模式。" }
                C.CheckBox {
                    text: "智能提醒切换 MUX"
                    checked: !!page.opts.smart
                    onClicked: resident.configure("smart", checked ? "on" : "off")
                }
                Line { text: "插电且非办公时推荐独显直连，其他情况推荐混合输出。只提醒，由你确认切换和重启。" }
                Line { visible: !!page.opts.suggested; font.bold: true; text: "当前建议 · " + (page.opts.suggested === "direct" ? "独显直连" : "混合输出") }
            }
        }
        K.Heading { level: 2; text: "设备与驱动" }
        K.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 8
                C.TextArea {
                    id: specs
                    Layout.fillWidth: true
                    readOnly: true
                    selectByMouse: true
                    wrapMode: TextEdit.Wrap
                    text: ["机型    " + page.value(page.hw.product_name), "主板    " + page.value(page.hw.board_name),
                        "BIOS / EC    " + page.value(page.hw.bios_version) + " / " + page.value(page.hw.ec_version),
                        "内核    " + page.value(page.hw.kernel_version), "处理器    " + page.value(page.hw.cpu_model),
                        "独显    " + page.value(page.hw.gpu_model)].join("\n")
                }
                Line { text: "acpi_call  " + (page.driver.acpi_call_loaded ? "已加载" : page.driver.acpi_call_installed ? "未加载" : "未检测到") + "    ·    Uniwill  " + (page.driver.uniwill_loaded ? "已加载" : "未加载") }
                Line { text: "机身热键    " + (page.driver.hotkey_ready ? (page.driver.hotkey_name + "  " + page.driver.hotkey_device) : "未就绪") }
                Line { text: page.driver.message || "正在等待硬件服务连接"; opacity: 0.8 }
                Line { visible: text.length > 0; text: (page.rm.sync_warnings || []).join(" · "); color: K.Theme.negativeTextColor }
                Flow {
                    Layout.fillWidth: true
                    spacing: 6
                    C.Button { text: "复制设备信息"; enabled: !!page.rm.available; onClicked: { specs.selectAll(); specs.copy(); specs.deselect() } }
                    C.Button { text: "刷新"; onClicked: managerBridge.refreshPower() }
                    C.Button { text: "安装并加载驱动…"; enabled: !!page.rm.available; onClicked: install.open() }
                }
            }
        }
        K.Heading { level: 2; text: "电池与充电区间" }
        K.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                Line { text: page.value(page.bat.capacity,"%") + "    ·    " + page.value(page.bat.status) + "    ·    充电区间 " + page.value(page.bat.limit_down,"%") + " – " + page.value(page.bat.limit_up,"%") }
                Line { text: "实际 / 设计容量    " + page.value(page.bat.charge_full_mah) + " / " + page.value(page.bat.charge_design_mah, " mAh") + "    ·    健康度 " + page.value(page.bat.health_percent,"%") + "    ·    循环 " + page.value(page.bat.cycle_count," 次") }
                Line { text: page.value(page.bat.voltage?.toFixed(2), " V") + "    ·    " + page.value(page.bat.current_ma," mA") + "    ·    " + page.value(page.bat.power_w?.toFixed(2)," W") + "    ·    剩余 " + page.value(page.bat.charge_now_mah," mAh") }
                Line { text: page.bat.hardware_status_msg || ""; opacity: 0.8 }
            }
        }
        K.Heading { level: 2; text: "本次操作记录" }
        Line { visible: !resident || resident.history.length === 0; text: "暂无操作"; opacity: 0.7 }
        Repeater {
            model: resident ? resident.history : []
            Line { required property string modelData; text: modelData }
        }
    }
    C.Dialog {
        id: install
        implicitHeight: 198
        parent: C.Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(440, page.width - 24)
        modal: true
        title: "安装并加载硬件驱动？"
        standardButtons: C.Dialog.Ok | C.Dialog.Cancel
        contentItem: C.Label { wrapMode: Text.Wrap; text: "硬件服务将按需安装 acpi_call，加载内核模块并重新应用机身配置。需要系统授权。" }
        onAccepted: managerBridge.hardwareAction("InstallDrivers", {"confirmed": true})
    }
}
