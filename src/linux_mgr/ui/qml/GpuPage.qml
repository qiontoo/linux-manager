import QtQuick
import QtQuick.Controls as C
import QtQuick.Layouts
import org.kde.kirigami as K

K.ScrollablePage {
    id: page
    title: "显卡模式"
    property bool narrow: page.width < 620
    property var snap: managerBridge ? managerBridge.powerData : ({})
    property var policy: snap.gpu_policy || ({})
    property var routes: policy.routes || ({})
    property var restarts: policy.restart || ({})
    property var choices: []
    property var builtinApps: ["plasma", "steam", "giligili", "ardia", "chatgpt"]
    // Keep the selection stable across hardware monitoring updates.
    readonly property string exceptionData: JSON.stringify(policy.exceptions || [])
    property var exceptions: JSON.parse(exceptionData).filter(function(item) {
        return page.builtinApps.indexOf(item.key) < 0
    })
    property var routeModes: ["auto", "amd", "nvidia", "system"]
    property var routeLabels: ["自动", "核显", "独显", "系统默认"]
    property var exceptionModes: ["amd", "nvidia", "system"]
    property var exceptionLabels: ["核显", "独显", "系统默认"]
    property var addableChoices: (page.choices || []).filter(function(item) {
        return page.builtinApps.indexOf(item.key) < 0 &&
               item.name.toLowerCase().indexOf(filterBox.text.trim().toLowerCase()) >= 0 &&
               !page.exceptions.some(function(extra) { return extra.key === item.key })
    })
    property string requestedApp: ""

    C.Dialog {
        id: confirmRestart
        anchors.centerIn: parent
        modal: true
        width: Math.min(410, page.width - 32)
        implicitHeight: Math.max(210, messageLabel.implicitHeight + 130)
        title: "允许自动重启？"
        standardButtons: C.Dialog.Ok | C.Dialog.Cancel
        contentItem: C.Label {
            id: messageLabel
            wrapMode: Text.Wrap
            text: "切换显卡会尝试关闭并重新打开 " + ((page.policy.labels || {})[page.requestedApp] || "") +
                  "，可能中断任务或丢失未保存的内容。应用拒绝退出时不会强制关闭。" +
                  (page.requestedApp === "steam" ? "检测到游戏运行时会跳过。" : "")
        }
        onAccepted: managerBridge.gpuPolicy("restart_" + page.requestedApp, true)
    }
    property var rm: snap.rmechrevo || ({})

    function label(key) {
        return ({"amd":"核显 · Radeon 610M","nvidia":"独显 · RTX 5070 Ti","offline":"桌面未运行","system":"系统默认"})[key] || "读取中"
    }
    function appName(key) {
        return (page.policy.labels || {})[key] || key
    }
    function routeMode(key) {
        return (page.routes || {})[key] || "auto"
    }
    function modeIndex(mode) {
        var index = page.routeModes.indexOf(mode)
        return index < 0 ? 0 : index
    }
    function exceptionModeIndex(mode) {
        var index = page.exceptionModes.indexOf(mode)
        return index < 0 ? 1 : index
    }
    function exceptionModeFor(key) {
        var item = (page.exceptions || []).find(function(extra) { return extra.key === key })
        return item ? item.mode : "nvidia"
    }

    ColumnLayout {
        spacing: K.Units.mediumSpacing
        K.Heading { level: 1; text: "显卡模式"; font.weight: Font.DemiBold; font.pointSize: 16 }
        MuxCard {
            objectName: "muxCard"
            Layout.fillWidth: true
            rm: page.rm
        }
        K.InlineMessage {
            Layout.fillWidth: true
            visible: !!page.policy.blocked
            type: K.MessageType.Warning
            text: "桌面重载检查失败，本次登录已退回系统默认。"
        }
        K.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    K.Heading { level: 3; text: "应用选卡"; Layout.fillWidth: true }
                    C.Button {
                        id: advanced
                        objectName: "gpuAdvanced"
                        text: checked ? "收起" : "应用策略与例外"
                        icon.name: checked ? "arrow-up" : "arrow-down"
                        checkable: true
                        onClicked: if (checked && !page.choices.length && managerBridge.gpuChoices)
                            page.choices = managerBridge.gpuChoices() || []
                    }
                }
                C.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: page.rm.gpu_mode_code === "hybrid"
                        ? "混合输出下，新应用按供电和机身模式选卡。当前目标为" + page.label(page.policy.target) + "。"
                        : page.rm.gpu_mode_code === "direct" ? "内屏由独显驱动。切回混合输出后，应用才会按供电和机身模式自动选卡。"
                        : "自动选卡需要混合输出。已保存的应用规则会保留。"
                }
                C.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    opacity: 0.75
                    text: "桌面启动策略 · " + page.label(page.policy.plasma) + "      独显供电 · " + ((page.snap.dgpu || {}).power_state || "未知")
                        + (page.snap.dgpu?.usage_percent != null ? "      独显占用 · " + page.snap.dgpu.usage_percent + "%" : "")
                }
            }
        }
        K.AbstractCard {
            Layout.fillWidth: true
            visible: !advanced.checked
            contentItem: ColumnLayout {
                spacing: 10
                K.Heading { level: 3; text: "正在使用独显的应用" }
                C.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    opacity: 0.75
                    text: (page.snap.dgpu || {}).sleeping ? "独显已休眠" : (page.snap.dgpu_apps || []).length
                        ? "以下应用持有设备句柄，可能处于空闲状态。可在电源与监控页查看各进程。" : "未检测到应用持有独显设备句柄。"
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 2 : (page.width > 860 ? 4 : 3)
                    uniformCellWidths: true
                    columnSpacing: 16
                    rowSpacing: 12
                    Repeater {
                        model: page.snap.dgpu_apps || []
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            K.Icon { source: modelData.icon || "utilities-terminal"; fallback: "application-x-executable"; implicitWidth: 22; implicitHeight: 22 }
                            C.Label {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: modelData.name
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                            }
                            C.Label { visible: modelData.count > 1; text: "× " + modelData.count; opacity: 0.7 }
                        }
                    }
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            visible: advanced.checked
            spacing: K.Units.mediumSpacing
            K.Heading { text: "全局默认"; level: 3 }
            C.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: "混合输出下，插电并处于均衡、狂暴或自定义模式时优先用独显。拔电或切到办公模式时优先用核显。"
            }

            K.Card {
                Layout.fillWidth: true
                contentItem: ColumnLayout {
                    spacing: K.Units.smallSpacing
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: K.Units.smallSpacing
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            C.Label {
                                Layout.fillWidth: true
                                text: "新启动的 KDE 应用和 Bash 终端"
                                font.bold: true
                                wrapMode: Text.Wrap
                            }
                            C.Label {
                                Layout.fillWidth: true
                                text: page.policy.global_enabled
                                      ? "默认使用 " + page.label(page.policy.global_target)
                                      : "未启用，只按下面五项原有策略调度"
                                wrapMode: Text.Wrap
                                opacity: 0.8
                            }
                        }
                        C.Switch {
                            id: globalSwitch
                            Accessible.name: "全局默认显卡调度"
                            checked: !!page.policy.global_enabled
                            onClicked: managerBridge.gpuPolicy("global", checked)
                        }
                    }
                    C.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        opacity: 0.8
                        text: "后台服务、已运行的应用和自行选卡的程序可能不跟随。关闭全局调度后，下面的应用设置仍然有效。"
                    }
                }
            }

            K.Heading { text: "应用策略与例外"; level: 3 }
            C.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: page.policy.global_enabled
                      ? "「自动」表示跟随上面的全局默认。例外按应用菜单入口生效。"
                      : "全局已关闭。下面五项仍按原有策略调度，其他例外继续生效。"
            }

            K.Card {
                Layout.fillWidth: true
                contentItem: ColumnLayout {
                    spacing: K.Units.smallSpacing
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: K.Units.smallSpacing
                        C.Label { text: "应用"; Layout.fillWidth: true }
                        C.Label { text: "显卡策略"; Layout.preferredWidth: 128; horizontalAlignment: Text.AlignHCenter }
                        C.Label { text: "自动重启"; Layout.preferredWidth: 84; horizontalAlignment: Text.AlignHCenter }
                    }

                    Repeater {
                        model: page.builtinApps
                        delegate: RowLayout {
                            id: row
                            required property string modelData
                            Layout.fillWidth: true
                            spacing: K.Units.smallSpacing
                            property string label: page.appName(modelData)
                            property string mode: page.routeMode(modelData)
                            C.Label { Layout.fillWidth: true; text: row.label; wrapMode: Text.Wrap }
                            C.ComboBox {
                                id: routePicker
                                Layout.preferredWidth: 128
                                Accessible.name: row.label + "显卡策略"
                                model: page.routeLabels
                                currentIndex: page.modeIndex(row.mode)
                                onActivated: function(index) {
                                    managerBridge.gpuRoute(row.modelData, page.routeModes[index])
                                    routePicker.currentIndex = Qt.binding(function() {
                                        return page.modeIndex(page.routeMode(row.modelData))
                                    })
                                }
                            }
                            Item {
                                Layout.preferredWidth: 84
                                implicitHeight: autoSwitch.implicitHeight
                                C.Label {
                                    anchors.centerIn: parent
                                    visible: row.modelData === "plasma"
                                    text: "随桌面重载"
                                    opacity: 0.7
                                }
                                C.Switch {
                                    id: autoSwitch
                                    anchors.centerIn: parent
                                    visible: row.modelData !== "plasma"
                                    enabled: row.mode === "auto"
                                    Accessible.name: row.label + "自动重启"
                                    checked: enabled && !!page.restarts[row.modelData]
                                    objectName: "restart_" + row.modelData
                                    onClicked: {
                                        if (checked && row.modelData !== "giligili") {
                                            checked = Qt.binding(function() { return autoSwitch.enabled && !!page.restarts[row.modelData] })
                                            page.requestedApp = row.modelData
                                            confirmRestart.open()
                                        } else {
                                            managerBridge.gpuPolicy("restart_" + row.modelData, checked)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    K.Separator { Layout.fillWidth: true }
                    C.Label {
                        Layout.fillWidth: true
                        text: "其他应用的例外名单"
                        font.bold: true
                        wrapMode: Text.Wrap
                    }
                    C.Label {
                        Layout.fillWidth: true
                        visible: page.exceptions.length === 0
                        text: "还没有为其他应用指定显卡。"
                        wrapMode: Text.Wrap
                        opacity: 0.75
                    }
                    Repeater {
                        model: page.exceptions
                        delegate: RowLayout {
                            id: exceptionRow
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: K.Units.smallSpacing
                            C.Label {
                                Layout.fillWidth: true
                                text: exceptionRow.modelData.name || page.appName(exceptionRow.modelData.key)
                                wrapMode: Text.Wrap
                            }
                            C.ComboBox {
                                id: exceptionPicker
                                Layout.preferredWidth: 128
                                Accessible.name: (exceptionRow.modelData.name || exceptionRow.modelData.key) + "显卡策略"
                                model: page.exceptionLabels
                                currentIndex: page.exceptionModeIndex(exceptionRow.modelData.mode)
                                onActivated: function(index) {
                                    managerBridge.gpuRoute(exceptionRow.modelData.key, page.exceptionModes[index])
                                    exceptionPicker.currentIndex = Qt.binding(function() {
                                        return page.exceptionModeIndex(page.exceptionModeFor(exceptionRow.modelData.key))
                                    })
                                }
                            }
                            C.Button {
                                Layout.preferredWidth: 84
                                text: "移除"
                                Accessible.name: "移除" + (exceptionRow.modelData.name || exceptionRow.modelData.key)
                                onClicked: managerBridge.gpuRoute(exceptionRow.modelData.key, "auto")
                            }
                        }
                    }

                    K.Separator { Layout.fillWidth: true }
                    C.Label {
                        Layout.fillWidth: true
                        text: "添加例外"
                        font.bold: true
                        wrapMode: Text.Wrap
                    }
                    C.Label {
                        Layout.fillWidth: true
                        text: "从 KDE 菜单或软件管理页启动应用时生效。"
                        wrapMode: Text.Wrap
                        opacity: 0.75
                    }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: page.narrow ? 1 : 4
                        columnSpacing: K.Units.smallSpacing
                        rowSpacing: K.Units.smallSpacing
                        C.TextField {
                            id: filterBox
                            Layout.fillWidth: page.narrow
                            Layout.preferredWidth: 128
                            placeholderText: "搜索应用"
                            onTextChanged: appPicker.currentIndex = -1
                        }
                        C.ComboBox {
                            id: appPicker
                            Layout.fillWidth: true
                            Layout.preferredWidth: 240
                            Layout.minimumWidth: page.narrow ? 0 : 150
                            Accessible.name: "选择要添加的应用"
                            enabled: page.addableChoices.length > 0
                            model: page.addableChoices
                            textRole: "name"
                            currentIndex: -1
                            displayText: currentIndex >= 0 && currentText.length > 0
                                         ? currentText
                                         : (page.addableChoices.length > 0 ? "选择应用…" : "没有可添加的应用")
                        }
                        C.ComboBox {
                            id: modePicker
                            Layout.fillWidth: page.narrow
                            Layout.preferredWidth: 116
                            Accessible.name: "新例外的显卡策略"
                            model: page.exceptionLabels
                            currentIndex: 1
                        }
                        C.Button {
                            Layout.fillWidth: page.narrow
                            Layout.preferredWidth: 72
                            text: "添加"
                            enabled: appPicker.currentIndex >= 0 && page.addableChoices.length > 0
                            onClicked: {
                                var item = page.addableChoices[appPicker.currentIndex]
                                if (!item)
                                    return
                                managerBridge.gpuRoute(item.key, page.exceptionModes[modePicker.currentIndex])
                                filterBox.clear()
                                appPicker.currentIndex = -1
                            }
                        }
                    }
                }
            }

            C.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                visible: page.routeMode("giligili") === "auto"
                text: "办公或拔电时，GiliGili 只可访问核显。自动重启时会尝试恢复上次会话，直播和无痕播放可能无法续播。"
            }
            C.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: "仅「自动」跟随的应用可开启自动重启，并且只在目标显卡改变时重启。固定为核显、独显或系统默认时不会自动重启。未开启自动重启的应用下次启动时生效。任务栏和壁纸会短暂重载，频繁切换时最多等待约一分钟。"
            }
            C.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                visible: !!page.policy.restart_note
                text: page.policy.restart_note || ""
            }
            C.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: "也可在终端使用    lm gpu run 程序名"
                opacity: 0.75
            }
        }
    }
}
