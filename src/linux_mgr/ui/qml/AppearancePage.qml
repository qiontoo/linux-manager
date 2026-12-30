import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import QtQuick.Shapes
import org.kde.kirigami as Kirigami
import "appearance"

Kirigami.ScrollablePage {
    id: page
    title: "外观与壁纸"

    property bool narrow: page.width < 680
    property string urlDraft: AppearanceSettings.customUrl
    property string apiDraft: AppearanceSettings.apiUrl
    property string gradStartDraft: AppearanceSettings.gradientStart
    property string gradEndDraft: AppearanceSettings.gradientEnd
    property string customAccentDraft: AppearanceSettings.customAccentColor
    property string colorDialogTarget: ""
    property string localInputError: ""

    readonly property bool wenkaiInstalled: AppearanceSettings.fontInstalled("LXGW WenKai")
        || AppearanceSettings.fontInstalled("LXGW WenKai Screen")
    readonly property bool previewDark: {
        if (AppearanceSettings.theme === "dark") {
            return true
        }
        if (AppearanceSettings.theme === "light") {
            return false
        }
        var bg = Kirigami.Theme.backgroundColor
        return (bg.r * 0.2126 + bg.g * 0.7152 + bg.b * 0.0722) < 0.5
    }
    readonly property color previewAccent: {
        var hex = AppearanceSettings.accentColorFor(!page.previewDark)
        return hex ? Qt.color(hex) : Kirigami.Theme.highlightColor
    }
    readonly property string modeSummary: {
        var labels = {
            "native": "原生 KDE",
            "gradient": "氛围渐变",
            "local": "本地图片",
            "url": "图片 URL",
            "api": "随机壁纸"
        }
        return labels[AppearanceSettings.bgMode] || "原生 KDE"
    }
    readonly property string wallpaperStateText: {
        if (AppearanceSettings.bgMode === "native") {
            return "原生外观，未联网"
        }
        if (AppearanceSettings.bgMode === "gradient") {
            return "氛围渐变背景"
        }
        if (AppearanceSettings.wallpaperError) {
            return "加载失败，已回退渐变"
        }
        if (AppearanceSettings.wallpaperLoading) {
            return "正在加载壁纸…"
        }
        if (AppearanceSettings.wallpaperReady) {
            var pct = Math.round(AppearanceSettings.wallpaperBrightness * 100)
            return "壁纸已就绪 · 亮度 " + pct + "%"
        }
        if (AppearanceSettings.bgMode === "local" && !AppearanceSettings.localImageUrl) {
            return "尚未选择本地图片"
        }
        if (AppearanceSettings.bgMode === "url" && !AppearanceSettings.customUrl) {
            return "尚未填入图片链接"
        }
        return "等待渲染"
    }

    actions: [
        Kirigami.Action {
            text: "恢复原生默认"
            icon.name: "edit-undo"
            enabled: !AppearanceSettings.isNativeDefault
            onTriggered: page.resetDefaults()
        }
    ]

    function syncDrafts() {
        page.urlDraft = AppearanceSettings.customUrl
        page.apiDraft = AppearanceSettings.apiUrl
        page.gradStartDraft = AppearanceSettings.gradientStart
        page.gradEndDraft = AppearanceSettings.gradientEnd
        page.customAccentDraft = AppearanceSettings.customAccentColor
        page.localInputError = ""
    }

    function resetDefaults() {
        AppearanceSettings.resetToNative()
        page.syncDrafts()
    }

    function openColorPicker(targetName, initialHex) {
        page.colorDialogTarget = targetName
        colorDialog.selectedColor = Qt.color(initialHex)
        colorDialog.open()
    }

    function applyGradientDrafts() {
        if (!AppearanceSettings.setGradientColors(page.gradStartDraft, page.gradEndDraft)) {
            page.localInputError = "渐变色值格式需为 #RRGGBB，例如 #2b1b3d"
            return false
        }
        page.localInputError = ""
        page.gradStartDraft = AppearanceSettings.gradientStart
        page.gradEndDraft = AppearanceSettings.gradientEnd
        return true
    }

    function applyCustomAccentDraft() {
        if (!AppearanceSettings.setCustomAccent(page.customAccentDraft)) {
            page.localInputError = "自定义强调色格式需为 #RRGGBB，例如 #3daee9"
            return false
        }
        page.localInputError = ""
        page.customAccentDraft = AppearanceSettings.customAccentColor
        return true
    }

    function applyUrlDraft() {
        page.localInputError = ""
        if (!AppearanceSettings.applyCustomUrl(page.urlDraft)) {
            return false
        }
        page.urlDraft = AppearanceSettings.customUrl
        return true
    }

    function applyApiRefresh() {
        page.localInputError = ""
        if (!AppearanceSettings.refreshRandomWallpaper(page.apiDraft)) {
            return false
        }
        page.apiDraft = AppearanceSettings.apiUrl
        return true
    }

    Connections {
        target: AppearanceSettings
        function onGradientStartChanged() { page.gradStartDraft = AppearanceSettings.gradientStart }
        function onGradientEndChanged() { page.gradEndDraft = AppearanceSettings.gradientEnd }
        function onCustomAccentColorChanged() { page.customAccentDraft = AppearanceSettings.customAccentColor }
    }

    FileDialog {
        id: localFileDialog
        title: "选择本地壁纸图片"
        fileMode: FileDialog.OpenFile
        nameFilters: [
            "图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.svg)",
            "所有文件 (*)"
        ]
        onAccepted: {
            page.localInputError = ""
            AppearanceSettings.applyLocalImage(localFileDialog.selectedFile.toString())
        }
    }

    ColorDialog {
        id: colorDialog
        title: "选择颜色"
        onAccepted: {
            var hex = colorDialog.selectedColor.toString()
            if (hex.length === 9 && hex.indexOf("#") === 0) {
                hex = "#" + hex.slice(3)
            }
            if (page.colorDialogTarget === "gradStart") {
                page.gradStartDraft = hex
                page.applyGradientDrafts()
            } else if (page.colorDialogTarget === "gradEnd") {
                page.gradEndDraft = hex
                page.applyGradientDrafts()
            } else if (page.colorDialogTarget === "accent") {
                page.customAccentDraft = hex
                page.applyCustomAccentDraft()
            }
        }
    }

    component SectionCard: Rectangle {
        id: cardRoot
        default property alias body: innerCol.data
        property string heading: ""
        property string subtitle: ""

        Layout.fillWidth: true
        radius: 10
        color: Qt.rgba(Kirigami.Theme.backgroundColor.r, Kirigami.Theme.backgroundColor.g, Kirigami.Theme.backgroundColor.b, 0.72)
        border.width: 1
        border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.12)
        implicitHeight: innerCol.implicitHeight + (AppearanceSettings.isCompact ? 20 : 28)

        ColumnLayout {
            id: innerCol
            anchors.fill: parent
            anchors.margins: AppearanceSettings.isCompact ? 10 : 14
            spacing: AppearanceSettings.isCompact ? 8 : 11

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                visible: cardRoot.heading !== ""

                Controls.Label {
                    text: cardRoot.heading
                    font.bold: true
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
                Controls.Label {
                    visible: cardRoot.subtitle !== ""
                    text: cardRoot.subtitle
                    opacity: 0.72
                    wrapMode: Text.WordWrap
                    font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                    Layout.fillWidth: true
                }
            }
        }
    }

    component OptionButton: Controls.Button {
        property bool active: false
        property string swatchHex: ""

        Layout.fillWidth: true
        Layout.minimumWidth: 0
        checkable: true
        checked: active
        highlighted: active

        contentItem: RowLayout {
            spacing: 6
            Item { Layout.fillWidth: true }
            Rectangle {
                visible: parent.parent.swatchHex !== ""
                width: 10
                height: 10
                radius: 5
                color: parent.parent.swatchHex || "transparent"
                border.width: 1
                border.color: Qt.rgba(1, 1, 1, 0.4)
            }
            Controls.Label {
                text: parent.parent.text
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignHCenter
                color: parent.parent.active ? Kirigami.Theme.highlightedTextColor : Kirigami.Theme.textColor
            }
            Item { Layout.fillWidth: true }
        }
    }

    ColumnLayout {
        width: parent.width
        spacing: AppearanceSettings.isCompact ? 8 : 12

        SectionCard {
            heading: "当前外观概览"
            subtitle: AppearanceSettings.isNativeDefault
                ? "当前使用原生 KDE Plasma 外观，不主动访问网络或加载外部图片。"
                : "已启用自定义外观，修改会立即生效并保存到本地配置。"

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Rectangle {
                    radius: 10
                    color: Qt.rgba(page.previewAccent.r, page.previewAccent.g, page.previewAccent.b, 0.16)
                    border.width: 1
                    border.color: Qt.rgba(page.previewAccent.r, page.previewAccent.g, page.previewAccent.b, 0.42)
                    implicitHeight: badgeRow.implicitHeight + 8
                    implicitWidth: badgeRow.implicitWidth + 16

                    RowLayout {
                        id: badgeRow
                        anchors.centerIn: parent
                        spacing: 6
                        Rectangle {
                            width: 8
                            height: 8
                            radius: 4
                            color: page.previewAccent
                        }
                        Controls.Label {
                            text: AppearanceSettings.isNativeDefault ? "原生 KDE 默认" : ("自定义 · " + page.modeSummary)
                            font.bold: true
                            font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 0.5)
                        }
                    }
                }

                Controls.Label {
                    text: page.wallpaperStateText
                    opacity: 0.78
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
            }

            Rectangle {
                id: previewBox
                Layout.fillWidth: true
                implicitHeight: page.narrow ? 88 : 104
                radius: 8
                clip: true
                color: AppearanceSettings.hasCustomBackdrop ? "transparent" : Kirigami.Theme.backgroundColor
                border.width: 1
                border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.16)

                Shape {
                    id: previewGrad
                    anchors.fill: parent
                    visible: AppearanceSettings.hasCustomBackdrop
                    ShapePath {
                        strokeWidth: 0
                        strokeColor: "transparent"
                        fillGradient: LinearGradient {
                            x1: 0
                            y1: 0
                            x2: previewGrad.width
                            y2: previewGrad.height
                            GradientStop { position: 0.0; color: AppearanceSettings.gradientStart }
                            GradientStop { position: 1.0; color: AppearanceSettings.gradientEnd }
                        }
                        PathLine { x: previewGrad.width; y: 0 }
                        PathLine { x: previewGrad.width; y: previewGrad.height }
                        PathLine { x: 0; y: previewGrad.height }
                        PathLine { x: 0; y: 0 }
                    }
                }

                Image {
                    anchors.fill: parent
                    visible: AppearanceSettings.bgMode === "local" && AppearanceSettings.localImageUrl !== ""
                    source: visible ? AppearanceSettings.localImageUrl : ""
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                }

                Rectangle {
                    anchors.fill: parent
                    visible: AppearanceSettings.hasCustomBackdrop
                    color: page.previewDark
                        ? Qt.rgba(0, 0, 0, AppearanceSettings.overlayOpacity / 100.0)
                        : Qt.rgba(1, 1, 1, (AppearanceSettings.overlayOpacity / 100.0) * 0.5)
                }

                Rectangle {
                    anchors.centerIn: parent
                    width: Math.min(parent.width - 24, 340)
                    height: parent.height - 24
                    radius: 8
                    color: {
                        if (!AppearanceSettings.hasCustomBackdrop) {
                            return Kirigami.Theme.alternateBackgroundColor
                        }
                        var alpha = AppearanceSettings.cardOpacity / 100.0
                        if (!page.previewDark) {
                            alpha = Math.max(0.54, Math.min(0.86, alpha + 0.26))
                            return Qt.rgba(1, 1, 1, alpha)
                        }
                        return Qt.rgba(0, 0, 0, alpha)
                    }
                    border.width: 1
                    border.color: Qt.rgba(page.previewAccent.r, page.previewAccent.g, page.previewAccent.b, 0.55)

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 10

                        Rectangle {
                            width: 10
                            Layout.fillHeight: true
                            radius: 5
                            color: page.previewAccent
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Controls.Label {
                                text: "Linux管理 · 卡片效果预览"
                                font.bold: true
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                                color: AppearanceSettings.hasCustomBackdrop
                                    ? (page.previewDark ? "#f5ffffff" : "#0f172a")
                                    : Kirigami.Theme.textColor
                            }
                            Controls.Label {
                                text: "模糊 " + AppearanceSettings.blur + "px · 卡片 "
                                    + AppearanceSettings.cardOpacity + "% · 遮罩 "
                                    + AppearanceSettings.overlayOpacity + "%"
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                                font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                                color: AppearanceSettings.hasCustomBackdrop
                                    ? (page.previewDark ? "#ccffffff" : "#334155")
                                    : Kirigami.Theme.disabledTextColor
                            }
                        }
                    }
                }
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: Boolean(AppearanceSettings.wallpaperError || AppearanceSettings.storageError || page.localInputError)
                type: Kirigami.MessageType.Warning
                text: page.localInputError || AppearanceSettings.wallpaperError || AppearanceSettings.storageError
            }
        }

        SectionCard {
            heading: "背景来源"
            subtitle: "默认保持原生 KDE 窗口背景，选择下方模式可启用渐变、本地图片、网络图片或随机壁纸接口。"

            GridLayout {
                Layout.fillWidth: true
                columns: page.narrow ? 2 : 5
                columnSpacing: 8
                rowSpacing: 8

                OptionButton {
                    id: modeNativeBtn
                    text: "原生 KDE"
                    active: AppearanceSettings.bgMode === "native"
                    onClicked: AppearanceSettings.setBgMode("native")
                }
                OptionButton {
                    id: modeGradientBtn
                    text: "氛围渐变"
                    active: AppearanceSettings.bgMode === "gradient"
                    onClicked: AppearanceSettings.setBgMode("gradient")
                }
                OptionButton {
                    id: modeLocalBtn
                    text: "本地图片"
                    active: AppearanceSettings.bgMode === "local"
                    onClicked: AppearanceSettings.setBgMode("local")
                }
                OptionButton {
                    id: modeUrlBtn
                    text: "图片 URL"
                    active: AppearanceSettings.bgMode === "url"
                    onClicked: AppearanceSettings.setBgMode("url")
                }
                OptionButton {
                    id: modeApiBtn
                    text: "随机壁纸"
                    active: AppearanceSettings.bgMode === "api"
                    onClicked: AppearanceSettings.setBgMode("api")
                }
            }

            Controls.Label {
                visible: AppearanceSettings.bgMode === "native"
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                opacity: 0.78
                text: "原生模式下不绘制自定义壁纸层，也不发起任何外部图片请求。"
            }

            ColumnLayout {
                visible: AppearanceSettings.bgMode === "gradient"
                Layout.fillWidth: true
                spacing: 10

                Controls.Label {
                    text: "预设氛围渐变"
                    font.bold: true
                    opacity: 0.85
                }

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 2 : 5
                    columnSpacing: 8
                    rowSpacing: 8

                    Repeater {
                        model: AppearanceSettings.presetGradients
                        delegate: Controls.AbstractButton {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 38
                            onClicked: AppearanceSettings.setGradientColors(modelData.start, modelData.end)

                            background: Rectangle {
                                radius: 8
                                clip: true
                                border.width: (AppearanceSettings.gradientStart === modelData.start
                                    && AppearanceSettings.gradientEnd === modelData.end) ? 2 : 1
                                border.color: (AppearanceSettings.gradientStart === modelData.start
                                    && AppearanceSettings.gradientEnd === modelData.end)
                                    ? page.previewAccent
                                    : Qt.rgba(1, 1, 1, 0.20)

                                Shape {
                                    id: chipGrad
                                    anchors.fill: parent
                                    ShapePath {
                                        strokeWidth: 0
                                        strokeColor: "transparent"
                                        fillGradient: LinearGradient {
                                            x1: 0
                                            y1: 0
                                            x2: chipGrad.width
                                            y2: chipGrad.height
                                            GradientStop { position: 0.0; color: modelData.start }
                                            GradientStop { position: 1.0; color: modelData.end }
                                        }
                                        PathLine { x: chipGrad.width; y: 0 }
                                        PathLine { x: chipGrad.width; y: chipGrad.height }
                                        PathLine { x: 0; y: chipGrad.height }
                                        PathLine { x: 0; y: 0 }
                                    }
                                }
                            }

                            contentItem: Controls.Label {
                                text: modelData.name
                                color: "#ffffff"
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                            }
                        }
                    }
                }

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 2
                    columnSpacing: 12
                    rowSpacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Controls.Label { text: "起始色" }
                        Controls.Button {
                            text: "选色"
                            onClicked: page.openColorPicker("gradStart", AppearanceSettings.gradientStart)
                            icon.name: "color-picker"
                        }
                        Rectangle {
                            width: 24
                            height: 24
                            radius: 6
                            color: AppearanceSettings.gradientStart
                            border.width: 1
                            border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.25)
                        }
                        Controls.TextField {
                            id: gradStartField
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: page.gradStartDraft
                            placeholderText: "#2b1b3d"
                            onTextEdited: page.gradStartDraft = text
                            onAccepted: page.applyGradientDrafts()
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Controls.Label { text: "结束色" }
                        Controls.Button {
                            text: "选色"
                            onClicked: page.openColorPicker("gradEnd", AppearanceSettings.gradientEnd)
                            icon.name: "color-picker"
                        }
                        Rectangle {
                            width: 24
                            height: 24
                            radius: 6
                            color: AppearanceSettings.gradientEnd
                            border.width: 1
                            border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.25)
                        }
                        Controls.TextField {
                            id: gradEndField
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: page.gradEndDraft
                            placeholderText: "#0f172a"
                            onTextEdited: page.gradEndDraft = text
                            onAccepted: page.applyGradientDrafts()
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Item { Layout.fillWidth: true }
                    Controls.Button {
                        text: "应用渐变色值"
                        onClicked: page.applyGradientDrafts()
                    }
                }
            }

            ColumnLayout {
                visible: AppearanceSettings.bgMode === "local"
                Layout.fillWidth: true
                spacing: 8

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Controls.Button {
                        id: pickLocalBtn
                        text: AppearanceSettings.localImageUrl ? "更换本地图片…" : "选择本地图片…"
                        icon.name: "document-open"
                        onClicked: localFileDialog.open()
                    }
                    Controls.Button {
                        text: "清除图片"
                        icon.name: "edit-clear"
                        enabled: AppearanceSettings.localImageUrl !== ""
                        onClicked: AppearanceSettings.clearLocalImage()
                    }
                    Item { Layout.fillWidth: true }
                }

                Controls.Label {
                    Layout.fillWidth: true
                    elide: Text.ElideMiddle
                    opacity: 0.78
                    text: AppearanceSettings.localImageUrl
                        ? ("当前图片：" + AppearanceSettings.displayLocalPath(AppearanceSettings.localImageUrl))
                        : "尚未选择本地图片，支持 PNG、JPG、WebP、BMP、SVG 等格式。"
                }
            }

            ColumnLayout {
                visible: AppearanceSettings.bgMode === "url"
                Layout.fillWidth: true
                spacing: 8

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 3
                    columnSpacing: 8
                    rowSpacing: 8

                    Controls.TextField {
                        id: customUrlField
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: page.urlDraft
                        placeholderText: "https://example.com/wallpaper.jpg"
                        onTextEdited: page.urlDraft = text
                        onAccepted: page.applyUrlDraft()
                    }
                    Controls.Button {
                        id: applyUrlBtn
                        text: "应用链接"
                        icon.name: "dialog-ok-apply"
                        onClicked: page.applyUrlDraft()
                    }
                    Controls.Button {
                        text: "清除"
                        icon.name: "edit-clear"
                        enabled: page.urlDraft !== "" || AppearanceSettings.customUrl !== ""
                        onClicked: {
                            page.urlDraft = ""
                            AppearanceSettings.applyCustomUrl("")
                        }
                    }
                }

                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    opacity: 0.72
                    font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                    text: "仅在填写有效 http/https 链接并点击应用后才会加载外部图片；加载失败时自动回退至氛围渐变。"
                }
            }

            ColumnLayout {
                visible: AppearanceSettings.bgMode === "api"
                Layout.fillWidth: true
                spacing: 8

                GridLayout {
                    Layout.fillWidth: true
                    columns: page.narrow ? 1 : 3
                    columnSpacing: 8
                    rowSpacing: 8

                    Controls.TextField {
                        id: apiUrlField
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: page.apiDraft
                        placeholderText: AppearanceSettings.defaultApiUrl
                        onTextEdited: page.apiDraft = text
                        onAccepted: page.applyApiRefresh()
                    }
                    Controls.Button {
                        id: refreshRandomBtn
                        text: "换一张"
                        icon.name: "view-refresh"
                        onClicked: page.applyApiRefresh()
                    }
                    Controls.Button {
                        text: "默认接口"
                        enabled: page.apiDraft !== AppearanceSettings.defaultApiUrl
                            || AppearanceSettings.apiUrl !== AppearanceSettings.defaultApiUrl
                        onClicked: {
                            page.apiDraft = AppearanceSettings.defaultApiUrl
                            AppearanceSettings.setApiUrl(AppearanceSettings.defaultApiUrl)
                        }
                    }
                }

                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    opacity: 0.72
                    font.pointSize: Math.max(8, Kirigami.Theme.defaultFont.pointSize - 1)
                    text: "仅在切换到随机壁纸模式或点击「换一张」时请求接口，请求自动附带时间戳防缓存。"
                }
            }
        }

        SectionCard {
            heading: "主题质感与强调色"
            subtitle: "默认跟随原生 KDE 配色；可切换暗色烟熏、浅色磨砂及樱花粉、晴空青、鸢尾紫或自定义强调色。"

            Controls.Label {
                text: "玻璃主题"
                font.bold: true
                opacity: 0.85
            }

            GridLayout {
                Layout.fillWidth: true
                columns: page.narrow ? 2 : 4
                columnSpacing: 8
                rowSpacing: 8

                OptionButton {
                    text: "原生 KDE"
                    active: AppearanceSettings.theme === "native"
                    onClicked: AppearanceSettings.setTheme("native")
                }
                OptionButton {
                    text: "跟随系统"
                    active: AppearanceSettings.theme === "system"
                    onClicked: AppearanceSettings.setTheme("system")
                }
                OptionButton {
                    text: "暗色烟熏"
                    active: AppearanceSettings.theme === "dark"
                    onClicked: AppearanceSettings.setTheme("dark")
                }
                OptionButton {
                    text: "浅色磨砂"
                    active: AppearanceSettings.theme === "light"
                    onClicked: AppearanceSettings.setTheme("light")
                }
            }

            Controls.Label {
                text: "主题强调色"
                font.bold: true
                opacity: 0.85
                Layout.topMargin: 4
            }

            GridLayout {
                Layout.fillWidth: true
                columns: page.narrow ? 2 : 5
                columnSpacing: 8
                rowSpacing: 8

                OptionButton {
                    text: "原生 KDE"
                    active: AppearanceSettings.accent === "native"
                    onClicked: AppearanceSettings.setAccent("native")
                }
                OptionButton {
                    text: "樱花粉"
                    swatchHex: "#f472b6"
                    active: AppearanceSettings.accent === "sakura"
                    onClicked: AppearanceSettings.setAccent("sakura")
                }
                OptionButton {
                    text: "晴空青"
                    swatchHex: "#38bdf8"
                    active: AppearanceSettings.accent === "cyan"
                    onClicked: AppearanceSettings.setAccent("cyan")
                }
                OptionButton {
                    text: "鸢尾紫"
                    swatchHex: "#c0adff"
                    active: AppearanceSettings.accent === "iris"
                    onClicked: AppearanceSettings.setAccent("iris")
                }
                OptionButton {
                    text: "自定义"
                    swatchHex: AppearanceSettings.customAccentColor
                    active: AppearanceSettings.accent === "custom"
                    onClicked: AppearanceSettings.setAccent("custom")
                }
            }

            RowLayout {
                visible: AppearanceSettings.accent === "custom"
                Layout.fillWidth: true
                spacing: 8

                Controls.Button {
                    text: "取色…"
                    icon.name: "color-picker"
                    onClicked: page.openColorPicker("accent", AppearanceSettings.customAccentColor)
                }
                Rectangle {
                    width: 24
                    height: 24
                    radius: 6
                    color: AppearanceSettings.customAccentColor
                    border.width: 1
                    border.color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.25)
                }
                Controls.TextField {
                    id: customAccentField
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: page.customAccentDraft
                    placeholderText: "#3daee9"
                    onTextEdited: page.customAccentDraft = text
                    onAccepted: page.applyCustomAccentDraft()
                }
                Controls.Button {
                    text: "应用"
                    onClicked: page.applyCustomAccentDraft()
                }
            }
        }

        SectionCard {
            heading: "模糊与透明度"
            subtitle: AppearanceSettings.hasCustomBackdrop
                ? "调节背景模糊强度、卡片不透明度与壁纸遮罩，实时平衡观感与文字清晰度。"
                : "参数会预先保存，在切换到氛围渐变或壁纸模式后立即生效。"

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4

                RowLayout {
                    Layout.fillWidth: true
                    Controls.Label { text: "背景模糊度"; Layout.fillWidth: true }
                    Controls.Label { text: AppearanceSettings.blur + " px"; font.bold: true }
                }
                Controls.Slider {
                    id: blurSlider
                    Layout.fillWidth: true
                    from: 0
                    to: 24
                    stepSize: 1
                    snapMode: Controls.Slider.SnapAlways
                    value: AppearanceSettings.blur
                    onMoved: AppearanceSettings.setBlur(Math.round(value))
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4

                RowLayout {
                    Layout.fillWidth: true
                    Controls.Label { text: "卡片不透明度"; Layout.fillWidth: true }
                    Controls.Label { text: AppearanceSettings.cardOpacity + "%"; font.bold: true }
                }
                Controls.Slider {
                    id: cardOpacitySlider
                    Layout.fillWidth: true
                    from: 15
                    to: 80
                    stepSize: 1
                    snapMode: Controls.Slider.SnapAlways
                    value: AppearanceSettings.cardOpacity
                    onMoved: AppearanceSettings.setCardOpacity(Math.round(value))
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4

                RowLayout {
                    Layout.fillWidth: true
                    Controls.Label { text: "壁纸遮罩"; Layout.fillWidth: true }
                    Controls.Label { text: AppearanceSettings.overlayOpacity + "%"; font.bold: true }
                }
                Controls.Slider {
                    id: overlaySlider
                    Layout.fillWidth: true
                    from: 0
                    to: 60
                    stepSize: 1
                    snapMode: Controls.Slider.SnapAlways
                    value: AppearanceSettings.overlayOpacity
                    onMoved: AppearanceSettings.setOverlayOpacity(Math.round(value))
                }
            }

            Controls.CheckBox {
                id: adaptiveCheck
                Layout.fillWidth: true
                text: "根据壁纸亮度增强对比度"
                checked: AppearanceSettings.adaptive
                onToggled: AppearanceSettings.setAdaptive(checked)
            }
        }

        SectionCard {
            heading: "字体与布局密度"
            subtitle: "默认保留 KDE 系统字体与标准间距，可按需切换到无衬线、霞鹜文楷或紧凑布局。"

            Controls.Label {
                text: "界面字体"
                font.bold: true
                opacity: 0.85
            }

            GridLayout {
                Layout.fillWidth: true
                columns: page.narrow ? 1 : 3
                columnSpacing: 8
                rowSpacing: 8

                OptionButton {
                    text: "原生 KDE 字体"
                    active: AppearanceSettings.fontMode === "native"
                    onClicked: AppearanceSettings.setFontMode("native")
                }
                OptionButton {
                    text: "系统无衬线"
                    active: AppearanceSettings.fontMode === "sans"
                    onClicked: AppearanceSettings.setFontMode("sans")
                }
                OptionButton {
                    text: page.wenkaiInstalled ? "霞鹜文楷" : "霞鹜文楷（未安装将回退）"
                    active: AppearanceSettings.fontMode === "wenkai"
                    onClicked: AppearanceSettings.setFontMode("wenkai")
                }
            }

            Controls.Label {
                text: "布局密度"
                font.bold: true
                opacity: 0.85
                Layout.topMargin: 4
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 8
                rowSpacing: 8

                OptionButton {
                    text: "标准"
                    active: AppearanceSettings.density === "regular"
                    onClicked: AppearanceSettings.setDensity("regular")
                }
                OptionButton {
                    text: "紧凑"
                    active: AppearanceSettings.density === "compact"
                    onClicked: AppearanceSettings.setDensity("compact")
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 6
                Item { Layout.fillWidth: true }
                Controls.Button {
                    id: resetBtn
                    text: "恢复原生 KDE 默认"
                    icon.name: "edit-undo"
                    enabled: !AppearanceSettings.isNativeDefault
                    onClicked: page.resetDefaults()
                }
            }
        }
    }
}
