import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page
    title: "电源与硬件监控"
    property bool narrow: page.width < 680

    actions: [
        Kirigami.Action {
            text: "立即刷新"
            icon.name: "view-refresh"
            onTriggered: managerBridge.refreshPower()
        }
    ]

    property var snap: (managerBridge && managerBridge.powerData) ? managerBridge.powerData : ({})
    property var history: (managerBridge && managerBridge.powerHistory) ? managerBridge.powerHistory : ({})
    property var rm: snap.rmechrevo || ({})
    property var sensors: snap.sensors || ({})
    property var cpu: snap.cpu || ({})
    property var mem: snap.memory || ({})
    property var igpu: snap.igpu || ({})
    property var disks: snap.disks || []
    property var supply: snap.supply || ({})
    property var dgpu: snap.dgpu || ({})
    property var power: snap.power || ({})
    property var powerHistory: history.power || []
    property var disp: snap.display || ({})
    property var procs: snap.processes || ({ by_memory: [], by_cpu: [] })
    property var dgpuProcs: snap.dgpu_processes || []
    property var winBoot: snap.windows_boot || null
    property var cleanupData: (managerBridge && managerBridge.cleanupData) ? managerBridge.cleanupData : ({ items: [], total_mb: 0, top_home_dirs: [] })
    property string procTab: "memory"
    property var pendingKill: null
    property var selectedCleanupIds: ({ apt_cache: true, journal_logs: true, thumbnails: true, trash: false })

    function diskColor(pct) {
        if (pct >= 85) {
            return "#d94343"
        }
        if (pct >= 70) {
            return "#e08a1e"
        }
        return "#3daee9"
    }

    function diskTitle(mp) {
        if (mp === "/") {
            return "Linux 系统盘"
        }
        if (mp === "/mnt/windows") {
            return "Windows 分区"
        }
        if (mp === "/boot/efi") {
            return "EFI 引导"
        }
        return mp || "磁盘"
    }

    function formatShortSize(gb, mb) {
        if (gb !== undefined && gb !== null && gb < 1.0 && mb !== undefined && mb !== null) {
            return mb + "M"
        }
        if (gb !== undefined && gb !== null) {
            return (gb < 10 ? gb.toFixed(1) : Math.round(gb)) + "G"
        }
        return "--"
    }

    signal openGpu()
    readonly property var gpuApps: snap.dgpu_apps || dgpuProcs
    readonly property var rows: procTab === "gpu" ? gpuApps : (procTab === "cpu" ? procs.by_cpu : procs.by_memory) || []
    readonly property bool gpuSample: !dgpu.sleeping && dgpu.usage_percent != null
    readonly property string gpuState: dgpu.sleeping ? "休眠" : gpuSample ? pct(dgpu.usage_percent) : "—"
    readonly property string outputName: ({direct: "独显直连", hybrid: "混合输出", integrated_only: "仅核显"})[rm.gpu_mode_code] || "显卡模式"
    function temp(key, value) {
        const t = value ?? (sensors.temperatures || []).find(item => item.id === key)?.temp_c
        return t == null ? "—" : Math.round(t) + " °C"
    }
    function pct(value) { return value == null ? "—" : Math.round(value) + "%" }
    function rss(mb) { return mb >= 1024 ? (mb / 1024).toFixed(2) + " GiB" : Math.round(mb) + " MiB" }
    function watts(value) { return value == null ? "—" : Number(value).toFixed(1) }
    readonly property string totalPowerText: power.total_w == null ? "—" : Number(power.total_w).toFixed(1)
    readonly property string powerSourceText: power.source === "battery" ? "电池放电实测" : "整机估算 · APU + 独显"
    readonly property real powerChartMax: {
        var peak = 0
        var list = powerHistory || []
        for (var i = 0; i < list.length; i++) {
            if (list[i] > peak) {
                peak = list[i]
            }
        }
        if (power.total_w != null && power.total_w > peak) {
            peak = power.total_w
        }
        return Math.max(60, Math.ceil(peak / 20) * 20)
    }
    readonly property real apuShare: (power.total_w && power.total_w > 0 && power.apu_w != null) ? Math.max(0, Math.min(1, power.apu_w / power.total_w)) : 0
    readonly property real dgpuShare: (power.total_w && power.total_w > 0 && power.dgpu_w != null) ? Math.max(0, Math.min(1 - apuShare, power.dgpu_w / power.total_w)) : 0

    component Detail: Controls.Label {
        opacity: 0.75
        font.pixelSize: 13
        textFormat: Text.PlainText
        elide: Text.ElideRight
        Layout.minimumWidth: 0
    }
    component PowerChip: RowLayout {
        id: chip
        required property string dotColor
        required property string name
        required property string value
        spacing: 6
        Rectangle { width: 8; height: 8; radius: 4; color: chip.dotColor }
        Controls.Label { text: chip.name; opacity: 0.66; font.pixelSize: 12 }
        Controls.Label { text: chip.value; font.pixelSize: 12; font.weight: Font.DemiBold }
    }
    component Meter: Kirigami.AbstractCard {
        id: meter
        required property string label
        required property string thermal
        required property string reading
        required property string detail
        required property string accent
        required property string symbol
        property var samples: []
        property bool discrete: false
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        Layout.preferredWidth: 1
        padding: 12
        contentItem: ColumnLayout {
            spacing: 8
            RowLayout {
                Layout.fillWidth: true
                Rectangle {
                    implicitWidth: 28; implicitHeight: 28; radius: 8
                    color: Qt.alpha(meter.accent, 0.14)
                    Kirigami.Icon {
                        anchors.centerIn: parent
                        source: meter.symbol; fallback: "computer"
                        implicitWidth: 18; implicitHeight: 18
                        isMask: true; color: meter.accent
                    }
                }
                Controls.Label { text: meter.label; font.bold: true; Layout.fillWidth: true }
                Controls.Label { text: meter.thermal; opacity: 0.85 }
            }
            RowLayout {
                Layout.fillWidth: true
                Controls.Label { text: meter.reading; font.pixelSize: meter.discrete && !page.gpuSample ? 19 : 26; font.weight: Font.DemiBold }
                Sparkline {
                    visible: !meter.discrete || page.gpuSample
                    Layout.minimumWidth: 0
                    Layout.fillWidth: true
                    Layout.preferredHeight: 32
                    values: meter.samples
                    lineColor: meter.accent
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Detail { text: meter.detail; Layout.fillWidth: true }
                Controls.ToolButton {
                    visible: meter.discrete && !page.dgpu.sleeping
                    implicitHeight: 20
                    padding: 0
                    text: (page.dgpuProcs.length || 0) + " 进程"
                    Accessible.name: "查看使用独显的进程"
                    onClicked: page.procTab = "gpu"
                    Controls.ToolTip.visible: hovered
                    Controls.ToolTip.text: "持有独显设备句柄的进程数，不代表渲染负载"
                }
            }
        }
    }

    ColumnLayout {
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Kirigami.Heading { level: 1; text: "电源与监控"; font.pointSize: 16; font.weight: Font.DemiBold; Layout.fillWidth: true }
            Controls.ToolButton {
                icon.name: "view-refresh"
                text: "刷新"
                display: Controls.AbstractButton.IconOnly
                Controls.ToolTip.visible: hovered
                Controls.ToolTip.text: text
                onClicked: managerBridge.refreshPower()
            }
            Controls.Button {
                objectName: "windowsButton"
                visible: Boolean(page.winBoot && page.winBoot.boot_num)
                text: "重启进 Windows"
                icon.name: "system-reboot"
                onClicked: winRebootDialog.open()
            }
        }
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: GridLayout {
                columns: page.narrow ? 1 : 2
                columnSpacing: 10
                rowSpacing: 8
                RowLayout {
                    Layout.fillWidth: true
                    Kirigami.Icon { source: supply.ac_online ? "battery-charging" : "battery-good"; fallback: "battery"; implicitWidth: 24; implicitHeight: 24 }
                    Controls.Label {
                        font.bold: true
                        text: (supply.ac_online == null ? "供电未知" : supply.ac_online ? "已插电" : "使用电池") + "  " + page.pct(supply.battery_capacity)
                    }
                    Controls.Button {
                        flat: true
                        text: page.outputName + (rm.pending_gpu_mode ? " · 待重启" : "")
                        icon.name: "video-display"
                        onClicked: page.openGpu()
                    }
                }
                RowLayout {
                    Layout.fillWidth: page.narrow
                    Layout.alignment: Qt.AlignRight
                    spacing: 4
                    Repeater {
                        model: ["office", "balanced", "turbo", "custom"]
                        delegate: ChoiceButton {
                            required property string modelData
                            required property int index
                            Layout.fillWidth: page.narrow
                            Layout.minimumWidth: 0
                            text: ["办公", "均衡", "狂暴", "自定义"][index]
                            enabled: !!rm.available
                            checked: rm.mode === modelData
                            onClicked: managerBridge.setChassisMode(modelData)
                        }
                    }
                }
            }
        }
        Kirigami.AbstractCard {
            id: powerCard
            objectName: "powerCard"
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Rectangle {
                        implicitWidth: 28; implicitHeight: 28; radius: 8
                        color: Qt.alpha("#e0a030", 0.14)
                        Kirigami.Icon {
                            anchors.centerIn: parent
                            source: "flash"; fallback: "battery-charging"
                            implicitWidth: 18; implicitHeight: 18
                            isMask: true; color: "#e0a030"
                        }
                    }
                    Controls.Label { text: "功耗"; font.bold: true }
                    Item { Layout.fillWidth: true }
                    Controls.Label { text: page.powerSourceText; opacity: 0.62; font.pixelSize: 12 }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 20
                    ColumnLayout {
                        spacing: 0
                        RowLayout {
                            spacing: 4
                            Controls.Label {
                                objectName: "totalPowerValue"
                                text: page.totalPowerText
                                font.pixelSize: 34
                                font.weight: Font.DemiBold
                                color: "#e0a030"
                            }
                            Controls.Label {
                                text: "W"
                                font.pixelSize: 13
                                opacity: 0.62
                                Layout.alignment: Qt.AlignBottom
                                Layout.bottomMargin: 7
                            }
                        }
                        Controls.Label { text: "总功耗"; opacity: 0.62; font.pixelSize: 12 }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 7
                        Sparkline {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 34
                            values: page.powerHistory
                            maxValue: page.powerChartMax
                            lineColor: "#e0a030"
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            height: 8
                            radius: 4
                            clip: true
                            color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)
                            Row {
                                anchors.fill: parent
                                Rectangle {
                                    height: parent.height
                                    width: parent.width * page.apuShare
                                    color: "#368ee8"
                                }
                                Rectangle {
                                    height: parent.height
                                    width: parent.width * page.dgpuShare
                                    color: "#d98d32"
                                }
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 14
                            PowerChip { dotColor: "#368ee8"; name: "APU"; value: page.watts(page.power.apu_w) + " W" }
                            PowerChip { dotColor: "#d98d32"; name: "独显"; value: page.dgpu.sleeping ? "休眠" : page.watts(page.power.dgpu_w) + " W" }
                            PowerChip { dotColor: "#15aa95"; name: "电池"; value: page.watts(page.power.battery_w) + " W" }
                        }
                    }
                }
            }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: page.width >= 820 ? 4 : (page.width >= 410 ? 2 : 1)
            uniformCellWidths: true
            columnSpacing: 10
            rowSpacing: 10
            Meter {
                label: "CPU"; symbol: "cpu"; accent: "#368ee8"
                thermal: page.temp("cpu", sensors.cpu_temp_c)
                reading: page.pct(cpu.usage_percent)
                samples: history.cpu || []
                detail: "APU " + (sensors.apu_ppt_w == null ? "—" : sensors.apu_ppt_w.toFixed(1) + " W") + "  ·  睿频" + (snap.cpu_boost == null ? "未知" : snap.cpu_boost ? "开" : "关")
            }
            Meter {
                label: "内存"; symbol: "memory"; accent: "#9470d9"
                thermal: page.temp("ram", sensors.ram_temp_c)
                reading: page.pct(mem.used_percent)
                samples: history.memory || []
                detail: (mem.used_gb ?? "—") + " / " + (mem.total_gb ?? "—") + " GiB"
            }
            Meter {
                label: "核显"; symbol: "video-display"; accent: "#15aa95"
                thermal: page.temp("igpu", sensors.igpu_temp_c)
                reading: page.pct(igpu.usage_percent)
                samples: history.igpu || []
                detail: "显存 " + (igpu.vram_used_mb ?? "—") + " / " + (igpu.vram_total_mb ?? "—") + " MiB"
            }
            Meter {
                label: "独显"; symbol: "video-display"; accent: "#d98d32"
                discrete: true
                thermal: dgpu.sleeping ? "—" : page.temp("dgpu_ec", sensors.uniwill_gpu_temp_c)
                reading: page.gpuState
                samples: history.dgpu || []
                detail: dgpu.sleeping ? "休眠中，暂停采样" : ((dgpu.power_w != null ? Number(dgpu.power_w).toFixed(1) + " W  ·  " : "") + (page.gpuSample ? page.outputName : "占用未知"))
            }
        }
        Flow {
            Layout.fillWidth: true
            spacing: 16
            Detail { text: "风扇  " + (sensors.fan_main_rpm ?? "—") + " / " + (sensors.fan_secondary_rpm ?? "—") + " RPM" }
            Detail { text: "固态  " + page.temp("nvme", sensors.nvme_temp_c) }
            Detail { text: "主板  " + page.temp("acpi", sensors.acpi_temp_c) }
            Detail { text: "网卡  " + page.temp("wifi", sensors.wifi_temp_c) }
            Detail { text: "交换空间  " + (mem.swap_used_gb ?? "—") + " / " + (mem.swap_total_gb ?? "—") + " GiB" }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: page.width < 850 ? 1 : 2
            columnSpacing: 12
            rowSpacing: 12
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.preferredWidth: 480
                Layout.minimumWidth: 0
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 7
                    RowLayout {
                        Layout.fillWidth: true
                        Kirigami.Heading { level: 3; text: page.procTab === "gpu" ? "独显应用" : "应用 TOP 5"; Layout.fillWidth: true }
                        Repeater {
                            model: ["memory", "cpu", "gpu"]
                            delegate: ChoiceButton {
                                required property string modelData
                                required property int index
                                text: ["内存", "CPU", "独显"][index]
                                checked: page.procTab === modelData
                                onClicked: page.procTab = modelData
                            }
                        }
                    }
                    Detail {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        text: page.procTab === "gpu" ? (dgpu.sleeping ? "独显休眠中" : "列出持有独显设备句柄的应用，可能处于空闲状态。")
                            : page.procTab === "cpu" ? "启动以来的平均 CPU 用量，单核满载为 100%" : "按应用汇总 RSS，共享内存可能重复计算"
                    }
                    Controls.Label { visible: !page.rows.length && !(page.procTab === "gpu" && dgpu.sleeping); text: "暂无数据"; opacity: 0.7 }
                    Repeater {
                        model: page.rows
                        delegate: RowLayout {
                            id: appRow
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 8
                            Kirigami.Icon {
                                source: appRow.modelData.icon || "utilities-terminal"
                                fallback: "application-x-executable"
                                implicitWidth: 24; implicitHeight: 24
                            }
                            Controls.Label {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                                text: appRow.modelData.name || "未知"
                            }
                            Detail { text: (appRow.modelData.count || 1) + " 进程" }
                            Controls.Label {
                                visible: page.procTab !== "gpu"
                                font.weight: Font.DemiBold
                                horizontalAlignment: Text.AlignRight
                                Layout.preferredWidth: 82
                                text: page.procTab === "cpu" ? (appRow.modelData.cpu_percent ?? 0) + "%" : page.rss(appRow.modelData.rss_mb || 0)
                            }
                            Controls.ToolButton {
                                icon.name: "view-more-symbolic"
                                display: Controls.AbstractButton.IconOnly
                                objectName: "processDetails"
                                text: "查看进程"
                                Controls.ToolTip.visible: hovered
                                Controls.ToolTip.text: text
                                onClicked: {
                                    processDialog.group = appRow.modelData
                                    processDialog.open()
                                }
                            }
                        }
                    }
                }
            }
            // Storage
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                Layout.preferredWidth: 390
                Layout.fillHeight: page.procTab !== "gpu" && page.width >= 850
                Layout.minimumWidth: 0
                contentItem: ColumnLayout {
                    spacing: 16
                    RowLayout {
                        Layout.fillWidth: true
                        Kirigami.Heading { level: 3; text: "磁盘空间" }
                        Item { Layout.fillWidth: true }
                        Controls.Button {
                            text: "清理空间"
                            icon.name: "edit-clear-history"
                            onClicked: {
                                managerBridge.scanCleanup()
                                cleanupDialog.open()
                            }
                        }
                    }

                    Controls.Label {
                        visible: !(page.disks && page.disks.length > 0)
                        opacity: 0.65
                        text: "暂未检测到挂载磁盘"
                    }

                    Repeater {
                        model: page.disks || []
                        delegate: ColumnLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Controls.Label {
                                    text: page.diskTitle(modelData.mountpoint)
                                    Layout.maximumWidth: 128
                                    elide: Text.ElideRight
                                    font.bold: true
                                }
                                Controls.Label {
                                    text: modelData.mountpoint
                                    opacity: 0.55
                                    font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Controls.Label {
                                    text: "剩 " + page.formatShortSize(modelData.free_gb, modelData.free_mb)
                                    font.bold: true
                                }
                                Controls.Label {
                                    text: Math.round(modelData.used_percent || 0) + "%"
                                    opacity: 0.68
                                    color: page.diskColor(modelData.used_percent || 0)
                                }
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                height: 7
                                radius: 5
                                color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)

                                Rectangle {
                                    height: parent.height
                                    radius: 5
                                    color: page.diskColor(modelData.used_percent || 0)
                                    width: Math.max(
                                        6,
                                        parent.width * Math.max(0.02, Math.min(1.0, (modelData.used_percent || 0) / 100))
                                    )
                                    Behavior on width {
                                        NumberAnimation { duration: 280; easing.type: Easing.OutCubic }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 10

                RowLayout {
                    Layout.fillWidth: true
                    Kirigami.Heading { level: 3; text: "快捷设置" }
                    Controls.Label {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignRight
                        elide: Text.ElideRight
                        opacity: 0.65
                        font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                        text: [disp.mode, disp.brightness_percent != null ? "亮度 " + disp.brightness_percent + "%" : ""].filter(Boolean).join(" · ")
                    }
                }

                // Scene presets
                Flow {
                    Layout.fillWidth: true
                    spacing: 8

                    Controls.Button {
                        text: "外出省电"
                        icon.name: "battery-low"
                        onClicked: managerBridge.applyScenePreset("battery_saver")
                    }
                    Controls.Button {
                        text: "插电均衡"
                        icon.name: "preferences-system-power-management"
                        onClicked: managerBridge.applyScenePreset("balanced_ac")
                    }
                    Controls.Button {
                        text: "狂暴性能"
                        icon.name: "speedometer"
                        onClicked: managerBridge.applyScenePreset("turbo_perf")
                    }
                    ChoiceButton {
                        text: "60 Hz"
                        checked: Boolean(disp.mode && disp.mode.indexOf("@60") !== -1)
                        onClicked: managerBridge.setRefreshRate(60)
                    }
                    ChoiceButton {
                        text: "240 Hz"
                        checked: Boolean(disp.mode && disp.mode.indexOf("@240") !== -1)
                        onClicked: managerBridge.setRefreshRate(240)
                    }

                    Controls.Button {
                        text: snap.cpu_boost === true ? "关闭睿频" : "开启睿频"
                        onClicked: managerBridge.setCpuBoost(!(snap.cpu_boost === true))
                    }
                }

                // Battery health & charge limit row
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    visible: Boolean(rm.available && rm.battery_info)

                    Controls.Label {
                        opacity: 0.72
                        height: 30
                        verticalAlignment: Text.AlignVCenter
                        text: {
                            var bi = rm.battery_info || ({})
                            var h = bi.health_percent !== undefined ? ("健康 " + bi.health_percent + "%") : ""
                            var c = bi.cycle_count !== undefined ? (" · 循环 " + bi.cycle_count + " 次") : ""
                            var l = bi.limit_up !== undefined ? (" · 上限 " + bi.limit_up + "%") : ""
                            return "电池养护：" + h + c + l
                        }
                    }

                    ChoiceButton {
                        text: "充满 100%"
                        checked: Boolean(rm.battery_info && rm.battery_info.limit_mode === 0)
                        onClicked: managerBridge.setBatteryLimit(0)
                    }
                    ChoiceButton {
                        text: "养护 80%"
                        checked: Boolean(rm.battery_info && rm.battery_info.limit_mode === 1)
                        onClicked: managerBridge.setBatteryLimit(1)
                    }
                    ChoiceButton {
                        text: "长效 60%"
                        checked: Boolean(rm.battery_info && rm.battery_info.limit_mode === 2)
                        onClicked: managerBridge.setBatteryLimit(2)
                    }
                }

            }
        }
        Detail {
            Layout.fillWidth: true
            readonly property var hw: page.snap.hardware || ({})
            text: [hw.cpu_model, hw.dgpu_model, hw.nvme_model, hw.os_name].filter(Boolean).join("   ·   ")
            visible: text.length > 0
            wrapMode: Text.Wrap
        }
    }

    Controls.Dialog {
        id: processDialog
        objectName: "processDialog"
        property var group: null
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        title: (group?.name || "应用") + " · 进程"
        width: Math.min(470, page.width - 24)
        height: Math.min(page.height - 24, 132 + processList.count * 42)
        standardButtons: Controls.Dialog.Close
        contentItem: ListView {
            id: processList
            objectName: "processList"
            clip: true
            model: processDialog.group?.members || []
            Controls.ScrollBar.vertical: Controls.ScrollBar {}
            delegate: RowLayout {
                required property var modelData
                width: processList.width - 14
                height: 42
                Controls.Label { text: modelData.name; textFormat: Text.PlainText; Layout.fillWidth: true; elide: Text.ElideRight }
                Detail { visible: modelData.rss_mb != null; text: page.rss(modelData.rss_mb || 0) }
                Detail { text: "PID " + modelData.pid }
                Controls.Button {
                    text: "结束…"
                    onClicked: {
                        page.pendingKill = modelData
                        processDialog.close()
                        killDialog.open()
                    }
                }
            }
        }
    }

    // Confirm reboot to Windows dialog
    Controls.Dialog {
        id: winRebootDialog
        objectName: "winRebootDialog"
        implicitHeight: 205
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        title: "重启进入 Windows？"
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        width: Math.min(420, page.width - 24)
        onAccepted: managerBridge.rebootToWindows()
        contentItem: Controls.Label {
            wrapMode: Text.WordWrap
            text: "将临时设置下次启动项为 " + (page.winBoot ? (page.winBoot.label + " (Boot" + page.winBoot.boot_num + ")") : "Windows") + " 并立即重启电脑。请先保存未完成的工作。"
        }
    }

    // Confirm terminate process dialog
    Controls.Dialog {
        id: killDialog
        implicitHeight: 205
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        title: "结束进程确认"
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        width: Math.min(400, page.width - 24)
        onAccepted: {
            if (page.pendingKill && page.pendingKill.pid) {
                managerBridge.terminateProcess(page.pendingKill.pid)
            }
            page.pendingKill = null
        }
        onRejected: page.pendingKill = null
        contentItem: Controls.Label {
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: page.pendingKill
                ? ("确定向进程 " + page.pendingKill.name + " (PID " + page.pendingKill.pid + ") 发送温和结束信号 (SIGTERM) 吗？")
                : ""
        }
    }

    // Disk cleanup dialog
    Controls.Dialog {
        id: cleanupDialog
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        title: "安全空间清理"
        width: Math.min(520, page.width - 24)
        height: Math.min(520, page.height - 24)
        standardButtons: Controls.Dialog.Close

        contentItem: ColumnLayout {
            spacing: 10

            RowLayout {
                Layout.fillWidth: true
                Controls.BusyIndicator {
                    visible: Boolean(managerBridge && (managerBridge.scanningCleanup || managerBridge.runningCleanup))
                    running: visible
                    implicitWidth: 18
                    implicitHeight: 18
                }
                Controls.Label {
                    Layout.fillWidth: true
                    font.bold: true
                    text: (managerBridge && managerBridge.scanningCleanup)
                        ? "正在扫描可清理空间…"
                        : ("共扫描到可清理约 " + (page.cleanupData.total_mb || 0) + " MiB")
                }
                Controls.Button {
                    text: "一键清理所选项"
                    highlighted: true
                    enabled: Boolean(managerBridge && !managerBridge.scanningCleanup && !managerBridge.runningCleanup)
                    onClicked: {
                        var chosen = []
                        var map = page.selectedCleanupIds || ({})
                        for (var k in map) {
                            if (map[k]) chosen.push(k)
                        }
                        managerBridge.runCleanup(chosen)
                    }
                }
            }

            Repeater {
                model: page.cleanupData.items || []
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 8
                    Controls.CheckBox {
                        checked: Boolean(page.selectedCleanupIds[modelData.id])
                        onToggled: {
                            var next = Object.assign({}, page.selectedCleanupIds)
                            next[modelData.id] = checked
                            page.selectedCleanupIds = next
                        }
                        text: modelData.label
                    }
                    Controls.Label {
                        Layout.fillWidth: true
                        opacity: 0.6
                        font.pixelSize: 11
                        elide: Text.ElideRight
                        text: modelData.description || ""
                    }
                    Controls.Label {
                        font.bold: true
                        text: (modelData.size_mb || 0) + " MiB"
                    }
                }
            }

            Kirigami.Separator { Layout.fillWidth: true }

            Controls.Label {
                text: "主目录占用 Top 5（仅供参考，不会自动删除）"
                font.bold: true
                opacity: 0.78
            }

            Repeater {
                model: page.cleanupData.top_home_dirs || []
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    Controls.Label {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: modelData.name || modelData.path
                    }
                    Controls.Label {
                        opacity: 0.75
                        text: modelData.size_gb >= 1.0 ? (modelData.size_gb + " GiB") : (modelData.size_mb + " MiB")
                    }
                }
            }
        }
    }
}
