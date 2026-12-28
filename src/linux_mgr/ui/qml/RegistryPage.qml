import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: "配置与备份"
    property string sectionKey: "scripts"
    readonly property bool scripts: sectionKey === "scripts"
    readonly property bool backups: sectionKey === "backups"
    property string errorText: ""

    function reload() {
        errorText = ""
        entries.model = registryBridge.load(sectionKey)
    }

    Component.onCompleted: reload()

    Connections {
        target: registryBridge
        function onFailed(message) { page.errorText = message }
        function onChanged() { page.reload() }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            Repeater {
                model: [
                    { key: "scripts", label: "脚本" },
                    { key: "services", label: "服务" },
                    { key: "backups", label: "快照" }
                ]
                delegate: Controls.Button {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: modelData.label
                    highlighted: page.sectionKey === modelData.key
                    onClicked: {
                        page.sectionKey = modelData.key
                        page.reload()
                        entries.positionViewAtBeginning()
                    }
                }
            }
            Controls.ToolButton {
                text: "刷新列表"
                icon.name: "view-refresh"
                display: Controls.AbstractButton.IconOnly
                Controls.ToolTip.visible: hovered
                Controls.ToolTip.text: text
                onClicked: page.reload()
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Kirigami.Heading {
                level: 3
                Layout.fillWidth: true
                text: (page.backups ? "快照列表" : page.scripts ? "脚本与规则" : "系统服务") + " · " + entries.count
            }
            Controls.Button {
                visible: !page.backups
                text: "新增"
                icon.name: "list-add"
                onClicked: editor.edit({})
            }
        }

        Controls.Label {
            Layout.fillWidth: true
            visible: text.length > 0 && !editor.visible
            text: page.errorText
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
            color: Kirigami.Theme.negativeTextColor
        }

        ListView {
            id: entries
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: Kirigami.Units.smallSpacing
            boundsBehavior: Flickable.StopAtBounds
            Controls.ScrollBar.vertical: Controls.ScrollBar { id: bar }

            delegate: Kirigami.Card {
                id: card
                required property var modelData
                width: Math.max(0, entries.width - bar.implicitWidth)
                contentItem: RowLayout {
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 2
                        Controls.Label {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            font.bold: true
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            text: page.backups ? (card.modelData.source_path || "").split("/").pop()
                                               : card.modelData.name || card.modelData.id || ""
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            opacity: 0.7
                            textFormat: Text.PlainText
                            elide: Text.ElideMiddle
                            text: page.backups ? (card.modelData.created_at || "") : card.modelData.id || ""
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            opacity: 0.7
                            textFormat: Text.PlainText
                            elide: Text.ElideMiddle
                            text: (page.backups ? card.modelData.reason : page.scripts ? card.modelData.path
                                                                                     : card.modelData.unit) || ""
                        }
                    }
                    Controls.Button {
                        visible: !page.backups
                        text: "编辑"
                        onClicked: editor.edit(card.modelData)
                    }
                    Controls.Button {
                        text: page.backups ? "回滚" : "移除"
                        onClicked: confirmation.request(card.modelData)
                    }
                }
            }
        }
    }

    component PageDialog: Controls.Dialog {
        parent: Controls.Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: Math.min(500, parent ? parent.width - 24 : 0)
        height: Math.min(implicitHeight, parent ? parent.height - 24 : 0)
        closePolicy: Controls.Popup.CloseOnEscape
    }

    PageDialog {
        id: confirmation
        property string itemId
        property string targetPath
        function request(item) {
            itemId = item.id
            targetPath = item.source_path || ""
            open()
        }
        title: page.backups ? "确认回滚" : "确认移除"
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        contentItem: Controls.Label {
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
            text: (page.backups ? confirmation.targetPath :
                   page.scripts ? "从清单中移除纳管项（不删原文件）" : "移除纳管服务（不影响实际 systemd 服务）")
                  + "\n" + confirmation.itemId
        }
        onAccepted: {
            if (page.backups)
                registryBridge.rollback(itemId)
            else
                registryBridge.remove(page.sectionKey, itemId)
        }
    }

    PageDialog {
        id: editor
        property string originalId
        title: originalId ? "编辑" : "新增"

        function edit(item) {
            page.errorText = ""
            originalId = item.id || ""
            identifier.text = originalId
            itemName.text = item.name || ""
            group.text = item.group || ""
            description.text = item.description || ""
            kind.currentIndex = kind.find(item.kind || "script")
            path.text = item.path || ""
            tags.text = (item.tags || []).join(", ")
            tags.modified = false
            unit.text = item.unit || ""
            scope.currentIndex = scope.find(item.scope || "user")
            form.contentItem.contentY = 0
            open()
        }

        function save() {
            let fields = { id: identifier.text, name: itemName.text, group: group.text,
                           description: description.text, unit: unit.text, scope: scope.currentText }
            if (page.scripts) {
                fields.kind = kind.currentText
                fields.path = path.text
                if (tags.modified)
                    fields.tags = tags.text
            }
            if (registryBridge.save(page.sectionKey, originalId, fields))
                accept()
        }

        contentItem: Controls.ScrollView {
            id: form
            clip: true
            contentWidth: availableWidth
            GridLayout {
                columns: 2
                Controls.Label { text: "ID *" }
                Field { id: identifier; readOnly: editor.originalId !== "" }
                Controls.Label { text: "名称 *" }
                Field { id: itemName }
                Controls.Label { text: "分组" }
                Field { id: group; placeholderText: "其他" }
                Controls.Label { text: "类型"; visible: page.scripts }
                Controls.ComboBox {
                    id: kind
                    Layout.fillWidth: true
                    visible: page.scripts
                    model: ["script", "udev", "systemd", "config"]
                }
                Controls.Label { text: "路径 *"; visible: page.scripts }
                Field { id: path; visible: page.scripts }
                Controls.Label { text: "标签"; visible: page.scripts }
                Field {
                    id: tags
                    visible: page.scripts
                    property bool modified: false
                    onTextEdited: modified = true
                }
                Controls.Label { text: page.scripts ? "unit" : "unit *" }
                Field { id: unit; placeholderText: "systemd" }
                Controls.Label { text: "scope" }
                Controls.ComboBox {
                    id: scope
                    Layout.fillWidth: true
                    enabled: unit.text.trim() !== ""
                    model: ["user", "system"]
                }
                Controls.Label { text: "描述" }
                Field { id: description }
            }
        }

        footer: ColumnLayout {
            Controls.Label {
                Layout.fillWidth: true
                Layout.leftMargin: Kirigami.Units.largeSpacing
                visible: text.length > 0
                text: page.errorText
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
                color: Kirigami.Theme.negativeTextColor
            }
            Controls.DialogButtonBox {
                Layout.fillWidth: true
                standardButtons: Controls.Dialog.Save | Controls.Dialog.Cancel
                onAccepted: editor.save()
                onRejected: editor.reject()
            }
        }
        onRejected: page.errorText = ""
    }

    component Field: Controls.TextField {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
    }
}
