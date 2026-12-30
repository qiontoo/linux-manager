import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page
    title: "自定义调优"
    property bool narrow: page.width < 760

    actions: [
        Kirigami.Action {
            text: "立即刷新"
            icon.name: "view-refresh"
            onTriggered: managerBridge.refreshPower()
        }
    ]

    property var snap: (managerBridge && managerBridge.powerData) ? managerBridge.powerData : ({})
    property var rm: snap.rmechrevo || ({})
    property var driver: rm.driver_status || ({})
    property var warnings: rm.sync_warnings || []

    property var appliedConfig: page.defaultConfig()
    property var draftConfig: page.defaultConfig()
    property var pendingSubmitted: null
    property bool draftSyncedOnce: false
    property bool highPowerUnlocked: false
    property bool savingPreset: false
    property string presetNameDraft: ""
    property string selectedPresetName: ""
    property string presetError: ""
    property var localPresets: []

    readonly property bool online: Boolean(rm.available)
    readonly property int currentModeId: page.hasValue(rm.mode_id) ? Number(rm.mode_id) : -1
    readonly property bool customModeActive: page.online && (page.currentModeId === 3 || Boolean(rm.custom_mode_enabled))
    readonly property bool isTurboMode: page.online && page.currentModeId === 0
    readonly property int turboSubMode: page.hasValue(rm.turbo_sub_mode) ? Number(rm.turbo_sub_mode) : 1
    readonly property bool silentTurbo: page.turboSubMode === 0
    readonly property bool hasBackendPresets: page.isListLike(rm.tuning_presets)
    readonly property var presetList: page.hasBackendPresets ? rm.tuning_presets : page.localPresets
    readonly property var presetNames: {
        var names = []
        for (var idx = 0; idx < page.presetList.length; idx++) {
            var entry = page.presetList[idx]
            if (entry && entry.name) {
                names.push(String(entry.name))
            }
        }
        return names
    }
    readonly property var changedKeysList: page.configDifferences(page.draftConfig, page.appliedConfig)
    readonly property bool hasDraftChanges: page.changedKeysList.length > 0
    readonly property string validationError: page.validateConfig(page.draftConfig, page.highPowerUnlocked)
    readonly property int pl1MaxLimit: page.highPowerUnlocked ? 140 : 120

    readonly property string noticeText: {
        if (!page.online) {
            return "rmechrevo 守护服务离线，当前无法读取或下发调优参数。"
        }
        var parts = []
        if (page.driver && page.driver.ready === false) {
            parts.push("驱动通道尚未就绪")
        }
        if (page.warnings.length > 0) {
            parts.push("同步提示：" + page.warnings.join("，"))
        }
        if (page.hasValue(rm.protocol_version) && Number(rm.protocol_version) < 2) {
            parts.push("守护协议低于 v2，自定义调优与回执可能受限")
        }
        return parts.join(" · ")
    }

    function hasValue(value) {
        return value !== undefined && value !== null
    }

    function isListLike(value) {
        return value !== undefined && value !== null
            && typeof value === "object"
            && typeof value.length === "number"
    }

    function toJsArray(value) {
        if (!page.isListLike(value)) {
            return null
        }
        var out = []
        for (var idx = 0; idx < value.length; idx++) {
            out.push(value[idx])
        }
        return out
    }

    function defaultConfig() {
        return {
            cpu_pl1: 80,
            cpu_pl2: 115,
            cpu_pl4: 180,
            gpu_core_offset: 0,
            gpu_mem_offset: 0,
            gpu_dynamic_boost: 25,
            fan_left_duty: 80,
            fan_right_duty: 80,
            fan_left_curve: null,
            fan_right_curve: null
        }
    }

    function cloneConfig(config) {
        var base = config || page.defaultConfig()
        return {
            cpu_pl1: Number(base.cpu_pl1),
            cpu_pl2: Number(base.cpu_pl2),
            cpu_pl4: Number(base.cpu_pl4),
            gpu_core_offset: Number(base.gpu_core_offset),
            gpu_mem_offset: Number(base.gpu_mem_offset),
            gpu_dynamic_boost: Number(base.gpu_dynamic_boost),
            fan_left_duty: Number(base.fan_left_duty),
            fan_right_duty: Number(base.fan_right_duty),
            fan_left_curve: page.isListLike(base.fan_left_curve) ? page.toJsArray(base.fan_left_curve) : null,
            fan_right_curve: page.isListLike(base.fan_right_curve) ? page.toJsArray(base.fan_right_curve) : null
        }
    }

    function normalizeCurve(rawCurve) {
        if (!page.isListLike(rawCurve) || rawCurve.length !== 10) {
            return null
        }
        var steps = []
        for (var idx = 0; idx < 10; idx++) {
            steps.push(Math.round(Number(rawCurve[idx])) | 0)
        }
        return steps
    }

    function normalizeConfig(raw) {
        var base = page.defaultConfig()
        if (!raw || typeof raw !== "object") {
            return base
        }
        var scalarKeys = [
            "cpu_pl1",
            "cpu_pl2",
            "cpu_pl4",
            "gpu_core_offset",
            "gpu_mem_offset",
            "gpu_dynamic_boost",
            "fan_left_duty",
            "fan_right_duty"
        ]
        for (var idx = 0; idx < scalarKeys.length; idx++) {
            var key = scalarKeys[idx]
            if (page.hasValue(raw[key]) && !isNaN(Number(raw[key]))) {
                base[key] = Math.round(Number(raw[key]))
            }
        }
        base.fan_left_curve = page.normalizeCurve(raw.fan_left_curve)
        base.fan_right_curve = page.normalizeCurve(raw.fan_right_curve)
        return base
    }

    function automaticCurve(duty) {
        var factors = [30, 35, 40, 50, 55, 60, 70, 80, 90, 100]
        var maximum = Math.round(Number(duty)) * 2
        var result = []
        for (var idx = 0; idx < factors.length; idx++) {
            var rawStep = Math.floor((maximum * factors[idx] + 50) / 100)
            result.push(Math.max(30, rawStep))
        }
        return result
    }

    function curvesEqual(first, second) {
        if (!page.isListLike(first) && !page.isListLike(second)) {
            return true
        }
        if (!page.isListLike(first) || !page.isListLike(second) || first.length !== second.length) {
            return false
        }
        for (var idx = 0; idx < first.length; idx++) {
            if (Number(first[idx]) !== Number(second[idx])) {
                return false
            }
        }
        return true
    }

    function configDifferences(first, second) {
        var left = first || page.defaultConfig()
        var right = second || page.defaultConfig()
        var diffs = []
        var scalarKeys = [
            "cpu_pl1",
            "cpu_pl2",
            "cpu_pl4",
            "gpu_core_offset",
            "gpu_mem_offset",
            "gpu_dynamic_boost",
            "fan_left_duty",
            "fan_right_duty"
        ]
        for (var idx = 0; idx < scalarKeys.length; idx++) {
            var key = scalarKeys[idx]
            if (Number(left[key]) !== Number(right[key])) {
                diffs.push(key)
            }
        }
        if (!page.curvesEqual(left.fan_left_curve, right.fan_left_curve)) {
            diffs.push("fan_left_curve")
        }
        if (!page.curvesEqual(left.fan_right_curve, right.fan_right_curve)) {
            diffs.push("fan_right_curve")
        }
        return diffs
    }

    function validateConfig(cfg, unlocked) {
        if (!cfg) {
            return "调优参数尚未就绪"
        }
        var pl1Max = unlocked ? 140 : 120
        var scalarKeys = [
            "cpu_pl1",
            "cpu_pl2",
            "cpu_pl4",
            "gpu_core_offset",
            "gpu_mem_offset",
            "gpu_dynamic_boost",
            "fan_left_duty",
            "fan_right_duty"
        ]
        for (var idx = 0; idx < scalarKeys.length; idx++) {
            var val = cfg[scalarKeys[idx]]
            if (typeof val !== "number" || !isFinite(val) || Math.floor(val) !== val) {
                return "请输入完整的整数参数"
            }
        }
        if (cfg.cpu_pl1 < 35 || cfg.cpu_pl1 > pl1Max) {
            return "持续功耗范围为 35 至 " + pl1Max + " W"
        }
        if (cfg.cpu_pl2 < cfg.cpu_pl1 || cfg.cpu_pl2 > 140) {
            return "短时功耗应在持续功耗与 140 W 之间"
        }
        if (cfg.cpu_pl4 < cfg.cpu_pl2 || cfg.cpu_pl4 > 215) {
            return "峰值功耗应在短时功耗与 215 W 之间"
        }
        if (cfg.gpu_dynamic_boost < 0 || cfg.gpu_dynamic_boost > 25) {
            return "Dynamic Boost 范围为 0 至 25 W"
        }
        if (cfg.gpu_core_offset < -500 || cfg.gpu_core_offset > 500) {
            return "核心偏移范围为 -500 至 500 MHz"
        }
        if (cfg.gpu_mem_offset < -1000 || cfg.gpu_mem_offset > 1500) {
            return "显存偏移范围为 -1000 至 1500 MHz"
        }
        var sides = [
            { limit: cfg.fan_left_duty, steps: cfg.fan_left_curve },
            { limit: cfg.fan_right_duty, steps: cfg.fan_right_curve }
        ]
        for (var sIdx = 0; sIdx < sides.length; sIdx++) {
            var limit = sides[sIdx].limit
            var steps = sides[sIdx].steps
            if (limit < 20 || limit > 100) {
                return "风扇上限应在 20% 至 100% 之间"
            }
            if (steps !== null && steps !== undefined) {
                if (!page.isListLike(steps) || steps.length !== 10 || Number(steps[9]) !== limit * 2) {
                    return "风扇各阶应从至少 15% 逐级递增，末阶与上限一致"
                }
                for (var stepIdx = 0; stepIdx < 10; stepIdx++) {
                    var stepVal = steps[stepIdx]
                    if (typeof stepVal !== "number" || !isFinite(stepVal) || Math.floor(stepVal) !== stepVal || stepVal < 30) {
                        return "风扇各阶应从至少 15% 逐级递增，末阶与上限一致"
                    }
                    if (stepIdx > 0 && stepVal < steps[stepIdx - 1]) {
                        return "风扇各阶应从至少 15% 逐级递增，末阶与上限一致"
                    }
                }
            }
        }
        return ""
    }

    function buildPayloadConfig() {
        var cfg = {
            "cpu_pl1": Math.round(Number(page.draftConfig.cpu_pl1)) | 0,
            "cpu_pl2": Math.round(Number(page.draftConfig.cpu_pl2)) | 0,
            "cpu_pl4": Math.round(Number(page.draftConfig.cpu_pl4)) | 0,
            "gpu_core_offset": Math.round(Number(page.draftConfig.gpu_core_offset)) | 0,
            "gpu_mem_offset": Math.round(Number(page.draftConfig.gpu_mem_offset)) | 0,
            "gpu_dynamic_boost": Math.round(Number(page.draftConfig.gpu_dynamic_boost)) | 0,
            "fan_left_duty": Math.round(Number(page.draftConfig.fan_left_duty)) | 0,
            "fan_right_duty": Math.round(Number(page.draftConfig.fan_right_duty)) | 0
        }
        if (page.isListLike(page.draftConfig.fan_left_curve)) {
            cfg["fan_left_curve"] = page.normalizeCurve(page.draftConfig.fan_left_curve)
        }
        if (page.isListLike(page.draftConfig.fan_right_curve)) {
            cfg["fan_right_curve"] = page.normalizeCurve(page.draftConfig.fan_right_curve)
        }
        return cfg
    }

    function updateDraftField(fieldKey, value) {
        var next = page.cloneConfig(page.draftConfig)
        next[fieldKey] = Math.round(Number(value))
        page.draftConfig = next
    }

    function updateFanDraft(side, duty, curve) {
        var next = page.cloneConfig(page.draftConfig)
        var cleanDuty = Math.round(Number(duty))
        var cleanCurve = page.isListLike(curve) ? page.toJsArray(curve) : null
        if (side === "left") {
            next.fan_left_duty = cleanDuty
            next.fan_left_curve = cleanCurve
        } else {
            next.fan_right_duty = cleanDuty
            next.fan_right_curve = cleanCurve
        }
        page.draftConfig = next
    }

    function setHighPowerUnlock(enabled) {
        page.highPowerUnlocked = Boolean(enabled)
        if (!page.highPowerUnlocked && page.draftConfig.cpu_pl1 > 120) {
            page.updateDraftField("cpu_pl1", 120)
        }
    }

    function restoreDraft(config) {
        var normalized = page.normalizeConfig(config)
        page.draftConfig = page.cloneConfig(normalized)
        page.highPowerUnlocked = normalized.cpu_pl1 > 120
    }

    function modeDisplayName() {
        if (!page.online) return "服务离线"
        if (page.currentModeId === 0) return page.silentTurbo ? "狂暴模式 · 静音 80%" : "狂暴模式 · 满血"
        if (page.currentModeId === 1) return "均衡模式"
        if (page.currentModeId === 2) return "办公静音"
        if (page.currentModeId === 3 || Boolean(rm.custom_mode_enabled)) return "自定义模式"
        return "模式未确认"
    }

    function syncFromBridge() {
        if (!rm || !rm.available) {
            return
        }
        var hasTuning = rm.tuning && typeof rm.tuning === "object" && Object.keys(rm.tuning).length > 0
        if (!hasTuning && page.draftSyncedOnce) {
            return
        }
        var nextApplied = page.normalizeConfig(rm.tuning)
        var hadChanges = page.draftSyncedOnce && page.configDifferences(page.draftConfig, page.appliedConfig).length > 0
        var matchedSubmitted = page.pendingSubmitted !== null
            && page.configDifferences(nextApplied, page.pendingSubmitted).length === 0

        page.appliedConfig = page.cloneConfig(nextApplied)
        if (!page.draftSyncedOnce || !hadChanges || matchedSubmitted) {
            page.draftConfig = page.cloneConfig(nextApplied)
            page.draftSyncedOnce = true
            if (matchedSubmitted) {
                page.pendingSubmitted = null
            }
            if (nextApplied.cpu_pl1 > 120) {
                page.highPowerUnlocked = true
            }
        }
    }

    function applyTuningDraft() {
        if (!page.online || page.validationError.length > 0) {
            return
        }
        var payloadConfig = page.buildPayloadConfig()
        page.pendingSubmitted = page.normalizeConfig(payloadConfig)
        managerBridge.hardwareAction("tuning_apply", {
            "config": payloadConfig,
            "unlock_high_pl1": page.highPowerUnlocked
        })
    }

    function loadPresetByName(presetName) {
        for (var idx = 0; idx < page.presetList.length; idx++) {
            var entry = page.presetList[idx]
            if (entry && entry.name === presetName && entry.config) {
                page.selectedPresetName = presetName
                page.presetError = ""
                page.restoreDraft(entry.config)
                return
            }
        }
    }

    function saveCurrentPreset() {
        var cleanName = String(page.presetNameDraft || "").trim()
        if (cleanName.length === 0) {
            page.presetError = "请输入预设名称"
            return
        }
        if (cleanName.length > 24) {
            page.presetError = "预设名称最多 24 个字符"
            return
        }
        for (var idx = 0; idx < page.presetList.length; idx++) {
            if (page.presetList[idx] && page.presetList[idx].name === cleanName) {
                page.presetError = "已有同名预设，请更换名称"
                return
            }
        }
        if (page.validationError.length > 0) {
            page.presetError = page.validationError
            return
        }
        var payloadConfig = page.buildPayloadConfig()
        page.presetError = ""
        page.savingPreset = false
        page.presetNameDraft = ""
        page.selectedPresetName = cleanName
        if (!page.hasBackendPresets) {
            var nextList = page.localPresets.slice()
            nextList.push({ name: cleanName, config: page.normalizeConfig(payloadConfig) })
            page.localPresets = nextList
        }
        managerBridge.hardwareAction("tuning_save_preset", {
            "name": cleanName,
            "config": payloadConfig
        })
    }

    function deleteSelectedPreset() {
        var targetName = String(page.selectedPresetName || "").trim()
        if (targetName.length === 0) {
            return
        }
        page.presetError = ""
        page.selectedPresetName = ""
        if (!page.hasBackendPresets) {
            var remaining = []
            for (var idx = 0; idx < page.localPresets.length; idx++) {
                if (page.localPresets[idx] && page.localPresets[idx].name !== targetName) {
                    remaining.push(page.localPresets[idx])
                }
            }
            page.localPresets = remaining
        }
        managerBridge.hardwareAction("tuning_delete_preset", {
            "name": targetName
        })
    }

    Component.onCompleted: page.syncFromBridge()

    Connections {
        target: managerBridge
        ignoreUnknownSignals: true
        function onPowerChanged() {
            page.syncFromBridge()
        }
    }

    component StatusPill: Rectangle {
        property string pillText: ""
        property string dotColor: "#8a8f98"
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

    component TuningParamRow: ColumnLayout {
        id: paramRow
        property string labelText: ""
        property string unitText: ""
        property int minValue: 0
        property int maxValue: 100
        property int stepValue: 1
        property int currentValue: 0
        property int appliedValue: 0
        property bool modified: currentValue !== appliedValue
        signal edited(int nextValue)

        Layout.fillWidth: true
        spacing: 4

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Controls.Label {
                text: paramRow.labelText
                font.bold: true
                Layout.fillWidth: true
                elide: Text.ElideRight
            }

            Controls.ToolButton {
                visible: paramRow.modified
                text: "原 " + paramRow.appliedValue
                icon.name: "edit-undo"
                onClicked: paramRow.edited(paramRow.appliedValue)
            }

            Controls.SpinBox {
                id: valueSpin
                from: paramRow.minValue
                to: paramRow.maxValue
                stepSize: paramRow.stepValue
                value: Math.max(paramRow.minValue, Math.min(paramRow.maxValue, paramRow.currentValue))
                editable: true
                onValueModified: paramRow.edited(value)
            }

            Controls.Label {
                text: paramRow.unitText
                opacity: 0.72
                Layout.preferredWidth: 32
            }
        }

        Controls.Slider {
            id: valueSlider
            Layout.fillWidth: true
            from: paramRow.minValue
            to: paramRow.maxValue
            stepSize: paramRow.stepValue
            value: Math.max(paramRow.minValue, Math.min(paramRow.maxValue, paramRow.currentValue))
            onMoved: paramRow.edited(Math.round(value))
        }

        RowLayout {
            Layout.fillWidth: true
            Controls.Label {
                text: paramRow.minValue + " " + paramRow.unitText
                opacity: 0.56
                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1.5)
            }
            Item { Layout.fillWidth: true }
            Controls.Label {
                text: paramRow.maxValue + " " + paramRow.unitText
                opacity: 0.56
                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1.5)
            }
        }
    }

    component FanCurveSection: Rectangle {
        id: fanBox
        property string fanTitle: ""
        property int duty: 80
        property var curve: null
        property int originalDuty: 80
        property var originalCurve: null
        property bool expanded: false
        signal edited(int nextDuty, var nextCurve)

        readonly property var effectiveSteps: page.isListLike(fanBox.curve)
            ? page.toJsArray(fanBox.curve)
            : page.automaticCurve(fanBox.duty)
        readonly property var originalSteps: page.isListLike(fanBox.originalCurve)
            ? page.toJsArray(fanBox.originalCurve)
            : page.automaticCurve(fanBox.originalDuty)
        readonly property bool fanChanged: fanBox.duty !== fanBox.originalDuty
            || !page.curvesEqual(fanBox.curve, fanBox.originalCurve)

        function handleLimitChange(newLimit) {
            var cleanLimit = Math.max(20, Math.min(100, Math.round(Number(newLimit))))
            if (!page.isListLike(fanBox.curve)) {
                fanBox.edited(cleanLimit, null)
                return
            }
            var maximum = cleanLimit * 2
            var adjusted = []
            for (var idx = 0; idx < 10; idx++) {
                if (idx === 9) {
                    adjusted.push(maximum)
                } else {
                    adjusted.push(Math.min(Number(fanBox.curve[idx]), maximum))
                }
            }
            fanBox.edited(cleanLimit, adjusted)
        }

        function handleStepChange(stepIndex, newRawStep) {
            var nextSteps = fanBox.effectiveSteps.slice()
            var cleanStep = Math.round(Number(newRawStep))
            if (stepIndex === 9) {
                cleanStep = Math.max(40, Math.min(200, Math.round(cleanStep / 2) * 2))
            } else {
                cleanStep = Math.max(30, Math.min(200, cleanStep))
            }
            nextSteps[stepIndex] = cleanStep
            fanBox.edited(Math.round(nextSteps[9] / 2), nextSteps)
        }

        Layout.fillWidth: true
        Layout.alignment: Qt.AlignTop
        implicitHeight: fanCol.implicitHeight + 24
        radius: 10
        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.04)
        border.width: 1
        border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.09)

        ColumnLayout {
            id: fanCol
            anchors.fill: parent
            anchors.margins: 12
            spacing: 10

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Controls.Label {
                    text: fanBox.fanTitle
                    font.bold: true
                    Layout.fillWidth: true
                }

                Controls.Label {
                    visible: fanBox.fanChanged
                    text: "原 " + fanBox.originalDuty + "%"
                    opacity: 0.65
                    font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                }

                Controls.Label {
                    text: fanBox.duty + "%"
                    font.bold: true
                    color: Kirigami.Theme.highlightColor
                }
            }

            Controls.Slider {
                Layout.fillWidth: true
                from: 20
                to: 100
                stepSize: 1
                value: Math.max(20, Math.min(100, fanBox.duty))
                onMoved: fanBox.handleLimitChange(value)
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 4

                Repeater {
                    model: 10
                    delegate: ColumnLayout {
                        required property int index
                        readonly property int stepRaw: Number(fanBox.effectiveSteps[index] || 30)
                        readonly property bool stepModified: stepRaw !== Number(fanBox.originalSteps[index] || 30)
                        Layout.fillWidth: true
                        spacing: 2

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 54
                            radius: 4
                            color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.08)

                            Rectangle {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                height: Math.max(4, Math.round(parent.height * Math.min(200, Math.max(0, stepRaw)) / 200))
                                radius: 4
                                color: stepModified ? Kirigami.Theme.highlightColor : "#3daee9"
                            }

                            Controls.ToolTip.visible: barHover.containsMouse
                            Controls.ToolTip.text: "第 " + (index + 1) + " 阶 · "
                                + (stepRaw % 2 === 0 ? String(stepRaw / 2) : (stepRaw / 2).toFixed(1)) + "%"
                                + " (EC " + stepRaw + ")"

                            MouseArea {
                                id: barHover
                                anchors.fill: parent
                                hoverEnabled: true
                                acceptedButtons: Qt.NoButton
                            }
                        }

                        Controls.Label {
                            Layout.alignment: Qt.AlignHCenter
                            text: String(index + 1)
                            opacity: 0.6
                            font.pointSize: Math.max(7.5, Kirigami.Theme.defaultFont.pointSize - 2)
                        }
                    }
                }
            }

            Flow {
                Layout.fillWidth: true
                spacing: 8

                Controls.Button {
                    text: (fanBox.expanded ? "收起十阶" : "编辑十阶") + " · " + (page.isListLike(fanBox.curve) ? "手动" : "自动")
                    flat: true
                    onClicked: fanBox.expanded = !fanBox.expanded
                }

                Controls.Button {
                    visible: page.isListLike(fanBox.curve)
                    text: "自动曲线"
                    flat: true
                    onClicked: fanBox.edited(fanBox.duty, null)
                }

                Controls.Button {
                    visible: fanBox.fanChanged
                    text: "撤销"
                    flat: true
                    onClicked: fanBox.edited(
                        fanBox.originalDuty,
                        page.isListLike(fanBox.originalCurve) ? page.toJsArray(fanBox.originalCurve) : null
                    )
                }
            }

            GridLayout {
                visible: fanBox.expanded
                Layout.fillWidth: true
                columns: page.narrow ? 2 : 5
                columnSpacing: 8
                rowSpacing: 8

                Repeater {
                    model: 10
                    delegate: ColumnLayout {
                        required property int index
                        readonly property int stepRaw: Number(fanBox.effectiveSteps[index] || 30)
                        Layout.fillWidth: true
                        spacing: 2

                        Controls.Label {
                            text: "第 " + (index + 1) + " 阶"
                            opacity: 0.72
                            font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1.5)
                        }

                        Controls.SpinBox {
                            Layout.fillWidth: true
                            from: index === 9 ? 40 : 30
                            to: 200
                            stepSize: index === 9 ? 2 : 1
                            value: Math.max(from, Math.min(to, stepRaw))
                            editable: true
                            textFromValue: function(val) {
                                return (val % 2 === 0 ? String(val / 2) : (val / 2).toFixed(1)) + "%"
                            }
                            valueFromText: function(text) {
                                var parsed = parseFloat(String(text).replace("%", "").trim())
                                if (isNaN(parsed)) {
                                    return value
                                }
                                var rawVal = Math.round(parsed * 2)
                                if (index === 9) {
                                    rawVal = Math.round(rawVal / 2) * 2
                                }
                                return Math.max(from, Math.min(to, rawVal))
                            }
                            onValueModified: fanBox.handleStepChange(index, value)
                        }
                    }
                }
            }
        }
    }

    ColumnLayout {
        width: parent.width
        spacing: Kirigami.Units.largeSpacing

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 12

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 2
                    columnSpacing: Kirigami.Units.largeSpacing
                    rowSpacing: Kirigami.Units.smallSpacing

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 3
                        Kirigami.Heading {
                            level: 2
                            text: "自定义性能调优"
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            opacity: 0.72
                            text: "配置 CPU 功耗墙、GPU 频率与 Dynamic Boost 以及双风扇 10 阶曲线"
                        }
                    }

                    Flow {
                        Layout.alignment: page.narrow ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
                        Layout.fillWidth: page.narrow
                        spacing: 8

                        StatusPill {
                            tinted: true
                            dotColor: page.online ? "#2eb860" : "#d94343"
                            pillText: page.online ? "守护服务在线" : "守护服务离线"
                        }

                        StatusPill {
                            tinted: page.customModeActive || page.isTurboMode
                            dotColor: page.customModeActive ? "#3daee9" : (page.isTurboMode ? "#e08a1e" : "#8a8f98")
                            pillText: page.modeDisplayName()
                        }

                        StatusPill {
                            visible: Boolean(page.driver && page.hasValue(page.driver.ready))
                            tinted: page.driver.ready === true
                            dotColor: page.driver.ready === true ? "#2eb860" : "#e08a1e"
                            pillText: page.driver.ready === true ? "驱动就绪" : "驱动未就绪"
                        }
                    }
                }

                Controls.Label {
                    visible: page.noticeText.length > 0
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#e08a1e"
                    text: page.noticeText
                }

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 2
                    columnSpacing: Kirigami.Units.largeSpacing
                    rowSpacing: Kirigami.Units.largeSpacing

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: customModeCol.implicitHeight + 20
                        radius: 8
                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.04)
                        border.width: 1
                        border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.09)

                        ColumnLayout {
                            id: customModeCol
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 8

                            RowLayout {
                                Layout.fillWidth: true
                                Controls.Label {
                                    text: "自定义模式开关"
                                    font.bold: true
                                    Layout.fillWidth: true
                                }
                                StatusPill {
                                    tinted: page.customModeActive
                                    dotColor: page.customModeActive ? "#3daee9" : "#8a8f98"
                                    pillText: page.customModeActive ? "已启用" : "未启用"
                                }
                            }

                            Controls.Label {
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                opacity: 0.72
                                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                                text: "启用后机身切换至自定义模式。关闭将恢复均衡模式并复位自定义功耗墙与 GPU 偏移。"
                            }

                            Controls.Button {
                                Layout.fillWidth: true
                                text: page.customModeActive ? "关闭自定义模式（切回均衡）" : "启用自定义模式"
                                highlighted: !page.customModeActive
                                enabled: page.online
                                onClicked: managerBridge.hardwareAction("tuning_set_custom_mode", {
                                    "enabled": !page.customModeActive
                                })
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: turboSubCol.implicitHeight + 20
                        radius: 8
                        color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.04)
                        border.width: 1
                        border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.09)

                        ColumnLayout {
                            id: turboSubCol
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 8

                            RowLayout {
                                Layout.fillWidth: true
                                Controls.Label {
                                    text: "狂暴子模式"
                                    font.bold: true
                                    Layout.fillWidth: true
                                }
                                StatusPill {
                                    tinted: page.isTurboMode
                                    dotColor: page.isTurboMode ? (page.silentTurbo ? "#3daee9" : "#e08a1e") : "#8a8f98"
                                    pillText: page.isTurboMode
                                        ? (page.silentTurbo ? "静音 80%" : "高能满血")
                                        : "仅狂暴模式可用"
                                }
                            }

                            Controls.Label {
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                opacity: 0.72
                                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                                text: page.isTurboMode
                                    ? "高能满血释放风扇与功耗上限，静音狂暴将风扇限制在 80% 降低啸叫。"
                                    : "请先切换至狂暴模式，再选择满血或静音 80% 子模式。"
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Controls.Button {
                                    Layout.fillWidth: true
                                    text: "高能满血"
                                    highlighted: page.isTurboMode && !page.silentTurbo
                                    enabled: page.isTurboMode && page.silentTurbo
                                    onClicked: managerBridge.hardwareAction("tuning_set_turbo_sub_mode", {
                                        "sub_mode": 1
                                    })
                                }

                                Controls.Button {
                                    Layout.fillWidth: true
                                    text: "静音 80%"
                                    highlighted: page.isTurboMode && page.silentTurbo
                                    enabled: page.isTurboMode && !page.silentTurbo
                                    onClicked: managerBridge.hardwareAction("tuning_set_turbo_sub_mode", {
                                        "sub_mode": 0
                                    })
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
                spacing: 8

                Flow {
                    Layout.fillWidth: true
                    spacing: 8

                    Controls.ComboBox {
                        id: presetCombo
                        implicitWidth: 190
                        enabled: page.presetNames.length > 0
                        model: page.presetNames
                        displayText: page.selectedPresetName.length > 0
                            ? page.selectedPresetName
                            : (page.presetNames.length > 0 ? "选择我的预设" : "暂无保存的预设")
                        onActivated: function(idx) {
                            if (idx >= 0 && idx < page.presetNames.length) {
                                page.loadPresetByName(page.presetNames[idx])
                            }
                        }
                    }

                    Controls.Button {
                        visible: page.selectedPresetName.length > 0
                        text: "重新载入"
                        onClicked: page.loadPresetByName(page.selectedPresetName)
                    }

                    Controls.Button {
                        visible: page.selectedPresetName.length > 0
                        text: "删除预设"
                        icon.name: "edit-delete"
                        onClicked: page.deleteSelectedPreset()
                    }

                    Controls.TextField {
                        visible: page.savingPreset
                        implicitWidth: 160
                        maximumLength: 24
                        placeholderText: "输入预设名称"
                        text: page.presetNameDraft
                        onTextEdited: page.presetNameDraft = text
                        onAccepted: page.saveCurrentPreset()
                    }

                    Controls.Button {
                        text: page.savingPreset ? "保存" : "另存预设"
                        icon.name: "document-save"
                        enabled: page.validationError.length === 0
                        onClicked: {
                            if (page.savingPreset) {
                                page.saveCurrentPreset()
                            } else {
                                page.presetError = ""
                                page.savingPreset = true
                            }
                        }
                    }

                    Controls.Button {
                        visible: page.savingPreset
                        text: "取消"
                        flat: true
                        onClicked: {
                            page.savingPreset = false
                            page.presetNameDraft = ""
                            page.presetError = ""
                        }
                    }

                    Controls.Button {
                        text: "恢复默认"
                        icon.name: "edit-clear"
                        flat: true
                        onClicked: {
                            page.selectedPresetName = ""
                            page.presetError = ""
                            page.restoreDraft(page.defaultConfig())
                        }
                    }
                }

                Controls.Label {
                    visible: page.presetError.length > 0
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#d94343"
                    text: page.presetError
                }
            }
        }

        GridLayout {
            Layout.fillWidth: true
            columns: page.narrow ? 1 : 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.largeSpacing

            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 12

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Kirigami.Heading {
                            level: 3
                            text: "CPU 功耗墙"
                        }
                        Item { Layout.fillWidth: true }

                        Controls.Button {
                            text: "120 W"
                            checkable: true
                            checked: !page.highPowerUnlocked
                            onClicked: page.setHighPowerUnlock(false)
                        }

                        Controls.Button {
                            text: "140 W"
                            checkable: true
                            checked: page.highPowerUnlocked
                            onClicked: page.setHighPowerUnlock(true)
                        }
                    }

                    TuningParamRow {
                        labelText: "SPL 持续功耗"
                        unitText: "W"
                        minValue: 35
                        maxValue: page.pl1MaxLimit
                        currentValue: page.draftConfig.cpu_pl1
                        appliedValue: page.appliedConfig.cpu_pl1
                        onEdited: function(nextValue) { page.updateDraftField("cpu_pl1", nextValue) }
                    }

                    TuningParamRow {
                        labelText: "sPPT 短时功耗"
                        unitText: "W"
                        minValue: 35
                        maxValue: 140
                        currentValue: page.draftConfig.cpu_pl2
                        appliedValue: page.appliedConfig.cpu_pl2
                        onEdited: function(nextValue) { page.updateDraftField("cpu_pl2", nextValue) }
                    }

                    TuningParamRow {
                        labelText: "fPPT 峰值功耗"
                        unitText: "W"
                        minValue: 35
                        maxValue: 215
                        currentValue: page.draftConfig.cpu_pl4
                        appliedValue: page.appliedConfig.cpu_pl4
                        onEdited: function(nextValue) { page.updateDraftField("cpu_pl4", nextValue) }
                    }

                    Controls.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        opacity: 0.68
                        font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                        text: "功耗墙须满足 SPL ≤ sPPT ≤ fPPT。高于 120 W 持续功耗需手动解锁 140 W 上限。"
                    }
                }
            }

            Kirigami.AbstractCard {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                contentItem: ColumnLayout {
                    spacing: 12

                    RowLayout {
                        Layout.fillWidth: true
                        Kirigami.Heading {
                            level: 3
                            text: "GPU 性能"
                        }
                    }

                    TuningParamRow {
                        labelText: "核心频率偏移"
                        unitText: "MHz"
                        minValue: -500
                        maxValue: 500
                        currentValue: page.draftConfig.gpu_core_offset
                        appliedValue: page.appliedConfig.gpu_core_offset
                        onEdited: function(nextValue) { page.updateDraftField("gpu_core_offset", nextValue) }
                    }

                    TuningParamRow {
                        labelText: "显存频率偏移"
                        unitText: "MHz"
                        minValue: -1000
                        maxValue: 1500
                        currentValue: page.draftConfig.gpu_mem_offset
                        appliedValue: page.appliedConfig.gpu_mem_offset
                        onEdited: function(nextValue) { page.updateDraftField("gpu_mem_offset", nextValue) }
                    }

                    TuningParamRow {
                        labelText: "Dynamic Boost"
                        unitText: "W"
                        minValue: 0
                        maxValue: 25
                        currentValue: page.draftConfig.gpu_dynamic_boost
                        appliedValue: page.appliedConfig.gpu_dynamic_boost
                        onEdited: function(nextValue) { page.updateDraftField("gpu_dynamic_boost", nextValue) }
                    }

                    Controls.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        opacity: 0.68
                        font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                        text: "GPU 频率偏移依赖 X11/Coolbits 驱动权限，Dynamic Boost 依赖系统 ctgp_offset 接口。"
                    }
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 12

                RowLayout {
                    Layout.fillWidth: true
                    Kirigami.Heading {
                        level: 3
                        text: "双风扇上限与 10 阶曲线"
                    }
                    Item { Layout.fillWidth: true }
                    Controls.Label {
                        text: "第 1 至 10 阶 · 步进 0.5%"
                        opacity: 0.68
                        font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                    }
                }

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 2
                    columnSpacing: Kirigami.Units.largeSpacing
                    rowSpacing: Kirigami.Units.largeSpacing

                    FanCurveSection {
                        fanTitle: "左风扇 · CPU"
                        duty: page.draftConfig.fan_left_duty
                        curve: page.draftConfig.fan_left_curve
                        originalDuty: page.appliedConfig.fan_left_duty
                        originalCurve: page.appliedConfig.fan_left_curve
                        onEdited: function(nextDuty, nextCurve) {
                            page.updateFanDraft("left", nextDuty, nextCurve)
                        }
                    }

                    FanCurveSection {
                        fanTitle: "右风扇 · GPU"
                        duty: page.draftConfig.fan_right_duty
                        curve: page.draftConfig.fan_right_curve
                        originalDuty: page.appliedConfig.fan_right_duty
                        originalCurve: page.appliedConfig.fan_right_curve
                        onEdited: function(nextDuty, nextCurve) {
                            page.updateFanDraft("right", nextDuty, nextCurve)
                        }
                    }
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: GridLayout {
                Layout.fillWidth: true
                columns: page.narrow ? 1 : 2
                columnSpacing: Kirigami.Units.largeSpacing
                rowSpacing: Kirigami.Units.smallSpacing

                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    font.bold: page.validationError.length > 0
                    color: page.validationError.length > 0 ? "#d94343" : Kirigami.Theme.textColor
                    text: !page.online
                        ? "等待 rmechrevo 守护服务连接"
                        : (page.validationError.length > 0
                            ? page.validationError
                            : (page.hasDraftChanges
                                ? (page.changedKeysList.length + " 项修改待应用")
                                : "参数已与设备同步"))
                }

                Flow {
                    Layout.alignment: page.narrow ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
                    Layout.fillWidth: page.narrow
                    spacing: 8

                    Controls.Button {
                        text: "放弃更改"
                        enabled: page.hasDraftChanges
                        onClicked: {
                            page.selectedPresetName = ""
                            page.restoreDraft(page.appliedConfig)
                        }
                    }

                    Controls.Button {
                        text: page.customModeActive ? "应用参数" : "应用并切入自定义"
                        highlighted: true
                        enabled: page.online && page.validationError.length === 0
                        onClicked: page.applyTuningDraft()
                    }
                }
            }
        }
    }
}
