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
    property var hw: snap.hardware || ({})
    property var sensors: snap.sensors || ({})
    property var cpu: snap.cpu || ({})
    property var mem: snap.memory || ({})
    property var igpu: snap.igpu || ({})
    property var disks: snap.disks || []
    property var supply: snap.supply || ({})
    property var dgpu: snap.dgpu || ({})
    property var disp: snap.display || ({})
    property var procs: snap.processes || ({ by_memory: [], by_cpu: [] })
    property var dgpuProcs: snap.dgpu_processes || []
    property var winBoot: snap.windows_boot || null
    property var cleanupData: (managerBridge && managerBridge.cleanupData) ? managerBridge.cleanupData : ({ items: [], total_mb: 0, top_home_dirs: [] })
    property string procTab: "memory"
    property var pendingKill: null
    property var selectedCleanupIds: ({ apt_cache: true, journal_logs: true, thumbnails: true, trash: false })

    function loadColor(pct) {
        if (pct >= 85) {
            return "#d94343"
        }
        if (pct >= 65) {
            return "#e08a1e"
        }
        if (pct < 40) {
            return "#2eb860"
        }
        return "#3daee9"
    }

    function loadWord(pct) {
        if (pct === undefined || pct === null) {
            return "--"
        }
        if (pct >= 80) {
            return "高载"
        }
        if (pct >= 45) {
            return "中载"
        }
        return "轻载"
    }

    function tempColor(t) {
        if (t >= 78) {
            return "#d94343"
        }
        if (t >= 62) {
            return "#e08a1e"
        }
        if (t >= 45) {
            return "#2eb860"
        }
        return "#2ea3d6"
    }

    function tempWord(t) {
        if (t === undefined || t === null) {
            return "--"
        }
        if (t >= 78) {
            return "过热"
        }
        if (t >= 62) {
            return "偏热"
        }
        if (t >= 45) {
            return "正常"
        }
        return "凉爽"
    }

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

    function shortTempLabel(item) {
        var id = item.id || ""
        if (id === "cpu") return "CPU"
        if (id === "igpu") return "核显"
        if (id === "dgpu_ec") return "独显传感"
        if (id === "nvme") return "NVMe 固态"
        if (id === "ram") return "DDR5 内存"
        if (id === "wifi") return "Wi-Fi 网卡"
        if (id === "acpi") return "主板 ACPI"
        return item.label || id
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

    function healthSummary() {
        var parts = []
        var ct = sensors.cpu_temp_c
        if (ct !== undefined && ct !== null) {
            if (ct >= 78) parts.push("整机偏烫")
            else if (ct >= 62) parts.push("温度略高")
            else if (ct >= 45) parts.push("温度舒适")
            else parts.push("整机凉爽")
        }
        var cu = cpu.usage_percent
        if (cu !== undefined && cu !== null) {
            if (cu >= 80) parts.push("负载很高")
            else if (cu >= 45) parts.push("中等负载")
            else parts.push("负载很轻")
        }
        if (dgpu.power_state) {
            parts.push(dgpu.sleeping ? "独显休眠省电" : "独显已唤醒")
        }
        return parts.length > 0 ? parts.join(" · ") : "正在采集设备状态…"
    }

    function modeShortLabel() {
        if (!rm.available) return "rmechrevo 离线"
        if (rm.mode === "office") return "办公静音"
        if (rm.mode === "balanced") return "均衡模式"
        if (rm.mode === "turbo") return "狂暴模式"
        return rm.mode_label || "未知"
    }

    component StatusPill: Rectangle {
        property string pillText: ""
        property string dotColor: "#2eb860"
        property bool tinted: false

        radius: 12
        color: tinted
            ? Qt.rgba(Qt.color(dotColor).r, Qt.color(dotColor).g, Qt.color(dotColor).b, 0.14)
            : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.06)
        border.width: 1
        border.color: tinted
            ? Qt.rgba(Qt.color(dotColor).r, Qt.color(dotColor).g, Qt.color(dotColor).b, 0.42)
            : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.12)
        implicitHeight: 28
        implicitWidth: pillRow.implicitWidth + 20

        RowLayout {
            id: pillRow
            anchors.centerIn: parent
            spacing: 6
            Rectangle {
                width: 8
                height: 8
                radius: 4
                color: dotColor
            }
            Controls.Label {
                text: pillText
                font.bold: tinted
                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 0.5)
                color: tinted ? dotColor : Kirigami.Theme.textColor
            }
        }
    }

    component SpecChip: Rectangle {
        property string label: ""
        property string value: ""
        visible: value.length > 0
        radius: 8
        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.045)
        border.width: 1
        border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.09)
        implicitHeight: 26
        implicitWidth: chipRow.implicitWidth + 18

        RowLayout {
            id: chipRow
            anchors.centerIn: parent
            spacing: 6
            Controls.Label {
                text: label
                opacity: 0.58
                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
            }
            Controls.Label {
                text: value
                font.bold: true
                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
            }
        }
    }

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        // Top hero banner
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 10

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 2
                    columnSpacing: Kirigami.Units.largeSpacing
                    rowSpacing: Kirigami.Units.smallSpacing

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Kirigami.Heading {
                            level: 2
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: hw.product_name || ((rm.hardware_info && rm.hardware_info.product_name)
                                ? rm.hardware_info.product_name
                                : "机械革命蛟龙")
                        }
                        Controls.Label {
                            opacity: 0.78
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: page.healthSummary()
                        }
                    }

                    Flow {
                        Layout.alignment: page.narrow ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
                        Layout.fillWidth: page.narrow
                        spacing: 8

                        StatusPill {
                            dotColor: supply.ac_online ? "#2eb860" : ((supply.battery_capacity ?? 100) <= 20 ? "#d94343" : "#3daee9")
                            pillText: (supply.battery_capacity ?? "--") + "% " + (supply.ac_online ? "已插电" : "电池")
                        }

                        StatusPill {
                            dotColor: rm.mode === "turbo" ? "#e08a1e" : (rm.mode === "balanced" ? "#3daee9" : "#2eb860")
                            pillText: page.modeShortLabel()
                        }

                        StatusPill {
                            tinted: true
                            dotColor: dgpu.sleeping ? "#2eb860" : "#e08a1e"
                            pillText: dgpu.sleeping ? "独显休眠" : "独显唤醒"
                        }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    height: 1
                    visible: Boolean(hw.cpu_model || hw.dgpu_model || hw.nvme_model || hw.os_name)
                    color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.08)
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    visible: Boolean(hw.cpu_model || hw.dgpu_model || hw.nvme_model || hw.os_name)

                    SpecChip { label: "CPU"; value: hw.cpu_model || "" }
                    SpecChip { label: "独显"; value: hw.dgpu_model || "" }
                    SpecChip { label: "固态"; value: hw.nvme_model || "" }
                    SpecChip { label: "系统"; value: hw.os_name || "" }
                }
            }
        }

        // Core 4 visual ring gauges with rolling sparklines
        GridLayout {
            Layout.fillWidth: true
            columns: page.width < 520 ? 1 : (page.width < 880 ? 2 : 4)
            rowSpacing: Kirigami.Units.largeSpacing
            columnSpacing: Kirigami.Units.largeSpacing

            // CPU
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                contentItem: ColumnLayout {
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        Controls.Label { text: "CPU"; font.bold: true }
                        Item { Layout.fillWidth: true }
                        Controls.Label {
                            text: page.loadWord(cpu.usage_percent)
                            font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                            color: page.loadColor(cpu.usage_percent || 0)
                            font.bold: true
                        }
                    }

                    RingGauge {
                        Layout.alignment: Qt.AlignHCenter
                        value: (cpu.usage_percent !== undefined && cpu.usage_percent !== null) ? cpu.usage_percent : 0
                        maxValue: 100
                        accentColor: page.loadColor(cpu.usage_percent || 0)
                        centerText: (cpu.usage_percent !== undefined && cpu.usage_percent !== null)
                            ? (Math.round(cpu.usage_percent) + "%")
                            : "--"
                        unitText: "占用"
                        ringSize: 104
                    }

                    Sparkline {
                        Layout.fillWidth: true
                        values: history.cpu || []
                        maxValue: 100
                        lineColor: page.loadColor(cpu.usage_percent || 0)
                    }

                    Controls.Label {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        opacity: 0.72
                        font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                        text: "睿频 " + (snap.cpu_boost === true ? "开" : (snap.cpu_boost === false ? "关" : "--"))
                            + " · " + (cpu.cores || "--") + " 核"
                    }
                }
            }

            // Memory
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                contentItem: ColumnLayout {
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        Controls.Label { text: "内存"; font.bold: true }
                        Item { Layout.fillWidth: true }
                        Controls.Label {
                            text: (mem.used_gb !== undefined && mem.used_gb !== null) ? ("已用 " + mem.used_gb + "G") : "--"
                            font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                            opacity: 0.72
                        }
                    }

                    RingGauge {
                        Layout.alignment: Qt.AlignHCenter
                        value: (mem.used_percent !== undefined && mem.used_percent !== null) ? mem.used_percent : 0
                        maxValue: 100
                        accentColor: page.loadColor(mem.used_percent || 0)
                        centerText: (mem.used_percent !== undefined && mem.used_percent !== null)
                            ? (Math.round(mem.used_percent) + "%")
                            : "--"
                        unitText: "已用"
                        ringSize: 104
                    }

                    Sparkline {
                        Layout.fillWidth: true
                        values: history.memory || []
                        maxValue: 100
                        lineColor: page.loadColor(mem.used_percent || 0)
                    }

                    Controls.Label {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        opacity: 0.72
                        font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                        text: "共 " + (mem.total_gb ?? "--") + "G · Swap " + (mem.swap_used_gb ?? "--") + "G"
                    }
                }
            }

            // GPU (iGPU + dGPU sleep state)
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                contentItem: ColumnLayout {
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        Controls.Label { text: "核显"; font.bold: true }
                        Item { Layout.fillWidth: true }
                        RowLayout {
                            spacing: 4
                            Rectangle {
                                width: 7
                                height: 7
                                radius: 3.5
                                color: dgpu.sleeping ? "#2eb860" : "#e08a1e"
                            }
                            Controls.Label {
                                text: dgpu.sleeping ? "独显休眠" : "独显唤醒"
                                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                                color: dgpu.sleeping ? "#2eb860" : "#e08a1e"
                                font.bold: true
                            }
                        }
                    }

                    RingGauge {
                        Layout.alignment: Qt.AlignHCenter
                        value: (igpu.usage_percent !== undefined && igpu.usage_percent !== null) ? igpu.usage_percent : 0
                        maxValue: 100
                        accentColor: page.loadColor(igpu.usage_percent || 0)
                        centerText: (igpu.usage_percent !== undefined && igpu.usage_percent !== null)
                            ? (Math.round(igpu.usage_percent) + "%")
                            : "--"
                        unitText: "负载"
                        ringSize: 104
                    }

                    Sparkline {
                        Layout.fillWidth: true
                        values: history.igpu || []
                        maxValue: 100
                        lineColor: page.loadColor(igpu.usage_percent || 0)
                    }

                    Controls.Label {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        opacity: 0.72
                        font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                        text: "显存 " + (igpu.vram_percent !== undefined && igpu.vram_percent !== null ? Math.round(igpu.vram_percent) : "--")
                            + "% (" + (igpu.vram_used_mb ?? "--") + "M)"
                    }
                }
            }

            // APU Power & Thermal Trend
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                contentItem: ColumnLayout {
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        Controls.Label { text: "功耗"; font.bold: true }
                        Item { Layout.fillWidth: true }
                        Controls.Label {
                            text: (sensors.cpu_temp_c !== undefined && sensors.cpu_temp_c !== null)
                                ? (Math.round(sensors.cpu_temp_c) + "°C")
                                : "--°C"
                            font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                            color: page.tempColor(sensors.cpu_temp_c || 0)
                            font.bold: true
                        }
                    }

                    RingGauge {
                        Layout.alignment: Qt.AlignHCenter
                        value: (sensors.apu_ppt_w !== undefined && sensors.apu_ppt_w !== null) ? sensors.apu_ppt_w : 0
                        maxValue: 100
                        accentColor: page.tempColor(sensors.cpu_temp_c || 0)
                        centerText: (sensors.apu_ppt_w !== undefined && sensors.apu_ppt_w !== null)
                            ? (Math.round(sensors.apu_ppt_w) + "W")
                            : "--"
                        unitText: "APU"
                        ringSize: 104
                    }

                    Sparkline {
                        Layout.fillWidth: true
                        values: history.temp || []
                        maxValue: 100
                        lineColor: page.tempColor(sensors.cpu_temp_c || 0)
                    }

                    Controls.Label {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        opacity: 0.72
                        font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                        text: "双风扇 " + (sensors.fan_main_rpm ?? "--") + " / " + (sensors.fan_secondary_rpm ?? "--") + " RPM"
                    }
                }
            }
        }

        // Visual detail row: Thermal heat bars & Disk capacity bars
        GridLayout {
            Layout.fillWidth: true
            columns: page.narrow ? 1 : 2
            rowSpacing: Kirigami.Units.largeSpacing
            columnSpacing: Kirigami.Units.largeSpacing

            // Left: Temperatures heat bar card
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 12
                    Kirigami.Heading { level: 3; text: "各部位温度" }

                    Controls.Label {
                        visible: !(sensors.temperatures && sensors.temperatures.length > 0)
                        opacity: 0.65
                        text: "暂未读取到温度传感器"
                    }

                    Repeater {
                        model: sensors.temperatures || []
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 10

                            Controls.Label {
                                Layout.preferredWidth: 74
                                text: page.shortTempLabel(modelData)
                                opacity: 0.85
                                elide: Text.ElideRight
                            }

                            Rectangle {
                                id: heatTrack
                                Layout.fillWidth: true
                                Layout.minimumWidth: 60
                                height: 10
                                radius: 5
                                color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.10)

                                Rectangle {
                                    height: parent.height
                                    radius: 5
                                    color: page.tempColor(modelData.temp_c)
                                    width: Math.max(
                                        8,
                                        parent.width * Math.max(0.08, Math.min(1.0, ((modelData.temp_c || 0) - 20) / 75))
                                    )
                                    Behavior on width {
                                        NumberAnimation { duration: 280; easing.type: Easing.OutCubic }
                                    }
                                }
                            }

                            Controls.Label {
                                Layout.preferredWidth: 82
                                horizontalAlignment: Text.AlignRight
                                font.bold: true
                                color: page.tempColor(modelData.temp_c)
                                text: Math.round(modelData.temp_c) + "°C · " + page.tempWord(modelData.temp_c)
                            }
                        }
                    }
                }
            }

            // Right: Disk capacity visual bars card
            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 14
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
                                height: 10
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

        // Process monitor ("内鬼进程") card
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 10

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 2
                    columnSpacing: Kirigami.Units.largeSpacing
                    rowSpacing: 6

                    Kirigami.Heading { level: 3; text: "进程与独显占用" }

                    Flow {
                        Layout.alignment: page.narrow ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
                        spacing: 6

                        Controls.Button {
                            text: "内存 Top 5"
                            highlighted: page.procTab === "memory"
                            onClicked: page.procTab = "memory"
                        }
                        Controls.Button {
                            text: "CPU Top 5"
                            highlighted: page.procTab === "cpu"
                            onClicked: page.procTab = "cpu"
                        }
                        Controls.Button {
                            text: "独显占用 (" + page.dgpuProcs.length + ")"
                            highlighted: page.procTab === "dgpu"
                            onClicked: page.procTab = "dgpu"
                        }
                    }
                }

                // Memory / CPU rows
                Repeater {
                    model: page.procTab === "memory" ? (page.procs.by_memory || [])
                        : (page.procTab === "cpu" ? (page.procs.by_cpu || []) : [])
                    delegate: RowLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 10

                        Controls.Label {
                            Layout.preferredWidth: page.narrow ? 110 : 160
                            elide: Text.ElideRight
                            font.bold: true
                            text: modelData.name || "?"
                        }
                        Controls.Label {
                            Layout.preferredWidth: 66
                            opacity: 0.55
                            font.pixelSize: 11
                            text: "PID " + modelData.pid
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 50
                            height: 8
                            radius: 4
                            color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.09)
                            Rectangle {
                                height: parent.height
                                radius: 4
                                color: page.procTab === "cpu" ? page.loadColor(modelData.cpu_percent || 0) : "#3daee9"
                                width: Math.max(
                                    6,
                                    parent.width * Math.max(0.03, Math.min(1.0,
                                        page.procTab === "cpu"
                                            ? ((modelData.cpu_percent || 0) / 100)
                                            : ((modelData.rss_mb || 0) / Math.max(512, (mem.total_gb || 16) * 1024 * 0.25))
                                    ))
                                )
                            }
                        }
                        Controls.Label {
                            Layout.preferredWidth: 74
                            horizontalAlignment: Text.AlignRight
                            font.bold: true
                            text: page.procTab === "cpu"
                                ? ((modelData.cpu_percent ?? 0) + "%")
                                : (modelData.rss_mb >= 1024 ? ((modelData.rss_mb / 1024).toFixed(1) + "G") : (Math.round(modelData.rss_mb || 0) + "M"))
                        }
                        Controls.ToolButton {
                            text: "结束"
                            onClicked: {
                                page.pendingKill = modelData
                                killDialog.open()
                            }
                        }
                    }
                }

                // dGPU processes list
                Controls.Label {
                    visible: page.procTab === "dgpu" && page.dgpuProcs.length === 0
                    opacity: 0.72
                    wrapMode: Text.WordWrap
                    text: dgpu.sleeping
                        ? "当前独显处于 D3cold 深度休眠状态，没有进程占用独显。"
                        : "未检测到当前用户进程直接持有 /dev/nvidia* 设备句柄（可能是系统服务或内核维持 D0）。"
                }

                Repeater {
                    model: page.procTab === "dgpu" ? page.dgpuProcs : []
                    delegate: RowLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 10
                        Rectangle { width: 8; height: 8; radius: 4; color: "#e08a1e" }
                        Controls.Label {
                            Layout.fillWidth: true
                            font.bold: true
                            elide: Text.ElideRight
                            text: modelData.name || "?"
                        }
                        Controls.Label {
                            opacity: 0.65
                            text: "PID " + modelData.pid
                        }
                        Controls.ToolButton {
                            text: "结束"
                            onClicked: {
                                page.pendingKill = modelData
                                killDialog.open()
                            }
                        }
                    }
                }
            }
        }

        // Bottom compact controls card
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 10

                RowLayout {
                    Layout.fillWidth: true
                    Kirigami.Heading { level: 3; text: "场景模式与快捷切换" }
                    Item { Layout.fillWidth: true }
                    Controls.Label {
                        opacity: 0.65
                        font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                        text: (disp.mode || "") + (disp.brightness_percent !== undefined && disp.brightness_percent !== null ? (" · 亮度 " + disp.brightness_percent + "%") : "")
                    }
                }

                // Scene presets + Windows reboot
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
                    Controls.Button {
                        visible: Boolean(page.winBoot && page.winBoot.boot_num)
                        text: "重启进 Windows"
                        icon.name: "system-reboot"
                        onClicked: winRebootDialog.open()
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    height: 1
                    color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.08)
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 8

                    Controls.Button {
                        text: "办公静音"
                        highlighted: rm.mode === "office"
                        onClicked: managerBridge.setChassisMode("office")
                    }
                    Controls.Button {
                        text: "均衡"
                        highlighted: rm.mode === "balanced"
                        onClicked: managerBridge.setChassisMode("balanced")
                    }
                    Controls.Button {
                        text: "狂暴"
                        highlighted: rm.mode === "turbo"
                        onClicked: managerBridge.setChassisMode("turbo")
                    }

                    Controls.Button {
                        text: "自定义"
                        highlighted: rm.mode === "custom"
                        onClicked: managerBridge.setChassisMode("custom")
                    }
                    Controls.Button {
                        text: "60 Hz"
                        highlighted: Boolean(disp.mode && disp.mode.indexOf("@60") !== -1)
                        onClicked: managerBridge.setRefreshRate(60)
                    }
                    Controls.Button {
                        text: "240 Hz"
                        highlighted: Boolean(disp.mode && disp.mode.indexOf("@240") !== -1)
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

                    Controls.Button {
                        text: "充满 100%"
                        highlighted: Boolean(rm.battery_info && rm.battery_info.limit_mode === 0)
                        onClicked: managerBridge.setBatteryLimit(0)
                    }
                    Controls.Button {
                        text: "养护 80%"
                        highlighted: Boolean(rm.battery_info && rm.battery_info.limit_mode === 1)
                        onClicked: managerBridge.setBatteryLimit(1)
                    }
                    Controls.Button {
                        text: "长效 60%"
                        highlighted: Boolean(rm.battery_info && rm.battery_info.limit_mode === 2)
                        onClicked: managerBridge.setBatteryLimit(2)
                    }
                }

                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    opacity: 0.58
                    font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                    text: "仅通过 sysfs / /proc 读取独显状态与占用，绝不调用 nvidia-smi 唤醒独显"
                }
            }
        }
    }

    // Confirm reboot to Windows dialog
    Controls.Dialog {
        id: winRebootDialog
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
