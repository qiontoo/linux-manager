import QtQuick
import QtQuick.Effects
import QtQuick.Shapes
import org.kde.kirigami as Kirigami
import "appearance"

Item {
    id: decor
    z: -1
    clip: true
    enabled: false

    property bool syncRuntimeState: true

    readonly property var settings: AppearanceSettings
    readonly property bool hasCustomBackdrop: AppearanceSettings.hasCustomBackdrop
    readonly property bool hasCustomTheme: AppearanceSettings.hasCustomTheme
    readonly property bool hasCustomAccent: AppearanceSettings.hasCustomAccent
    readonly property bool hasCustomFont: AppearanceSettings.hasCustomFont
    readonly property bool isNativeDefault: AppearanceSettings.isNativeDefault
    readonly property bool isCustomized: !AppearanceSettings.isNativeDefault
    readonly property bool compactDensity: AppearanceSettings.isCompact
    readonly property int baseSpacing: compactDensity ? 4 : 8

    readonly property int blurRadius: AppearanceSettings.blur
    readonly property int cardOpacity: AppearanceSettings.cardOpacity
    readonly property int overlayOpacity: AppearanceSettings.overlayOpacity
    readonly property bool adaptiveOverlay: AppearanceSettings.adaptive

    readonly property bool blurSupported: GraphicsInfo.api !== GraphicsInfo.Unknown
        && GraphicsInfo.api !== GraphicsInfo.Software
    readonly property bool useBlurEffect: hasCustomBackdrop && blurSupported && blurRadius > 0

    readonly property string wallpaperSource: AppearanceSettings.resolvedWallpaperSource
    readonly property bool wallpaperReady: wallpaperImage.status === Image.Ready && wallpaperSource !== ""
    readonly property bool wallpaperLoading: wallpaperImage.status === Image.Loading && wallpaperSource !== ""
    readonly property string wallpaperError: AppearanceSettings.wallpaperError
    property real wallpaperBrightness: 0.5

    // The backdrop is disabled for input. Read active colors independently of its state.
    readonly property color nativeBackgroundColor: sysPalette.window
    readonly property color nativeAltBackgroundColor: sysPalette.alternateBase
    readonly property color nativeTextColor: sysPalette.windowText
    readonly property color nativeDisabledTextColor: disabledPalette.windowText
    readonly property color nativeHighlightColor: sysPalette.highlight
    readonly property color nativeHighlightedTextColor: sysPalette.highlightedText
    readonly property color nativeLinkColor: sysPalette.highlight
    readonly property string nativeFontFamily: nativeProbe.Kirigami.Theme.defaultFont.family

    readonly property bool systemDark: {
        if (Qt.styleHints && Qt.styleHints.colorScheme !== undefined) {
            if (Qt.styleHints.colorScheme === Qt.ColorScheme.Dark) {
                return true
            }
            if (Qt.styleHints.colorScheme === Qt.ColorScheme.Light) {
                return false
            }
        }
        var bg = decor.nativeBackgroundColor
        return (bg.r * 0.2126 + bg.g * 0.7152 + bg.b * 0.0722) < 0.5
    }

    readonly property bool effectiveDark: {
        if (AppearanceSettings.theme === "dark") {
            return true
        }
        if (AppearanceSettings.theme === "light") {
            return false
        }
        return systemDark
    }
    readonly property bool effectiveLight: !effectiveDark

    readonly property real cardAlpha: {
        var raw = Math.max(0.15, Math.min(0.80, AppearanceSettings.cardOpacity / 100.0))
        if (effectiveLight) {
            return Math.max(0.54, Math.min(0.86, raw + 0.26))
        }
        return raw
    }

    readonly property real effectiveOverlayAlpha: {
        var baseAlpha = Math.max(0.0, Math.min(0.60, AppearanceSettings.overlayOpacity / 100.0))
        var adjustment = 0.0
        if (AppearanceSettings.adaptive && decor.wallpaperReady) {
            var contrastMetric = decor.effectiveLight ? (1.0 - decor.wallpaperBrightness) : decor.wallpaperBrightness
            adjustment = Math.max(0.0, contrastMetric - 0.4) * 0.42
        }
        return Math.min(0.75, baseAlpha + adjustment)
    }

    readonly property color scrimColor: decor.effectiveLight
        ? Qt.rgba(1.0, 1.0, 1.0, decor.effectiveOverlayAlpha * 0.5)
        : Qt.rgba(0.0, 0.0, 0.0, decor.effectiveOverlayAlpha)

    readonly property color accentColor: {
        var hex = AppearanceSettings.accentColorFor(decor.effectiveLight)
        return hex ? Qt.color(hex) : decor.nativeHighlightColor
    }

    readonly property color accentSoftColor: Qt.rgba(
        decor.accentColor.r,
        decor.accentColor.g,
        decor.accentColor.b,
        decor.effectiveLight ? 0.14 : 0.22
    )

    readonly property color accentBorderColor: Qt.rgba(
        decor.accentColor.r,
        decor.accentColor.g,
        decor.accentColor.b,
        decor.effectiveLight ? 0.38 : 0.50
    )

    readonly property color highlightedTextColor: {
        if (!decor.hasCustomAccent) {
            return decor.nativeHighlightedTextColor
        }
        var lum = decor.accentColor.r * 0.2126 + decor.accentColor.g * 0.7152 + decor.accentColor.b * 0.0722
        return lum > 0.62 ? "#0f172a" : "#ffffff"
    }

    readonly property color textColor: {
        if (!decor.hasCustomTheme && !decor.hasCustomBackdrop) {
            return decor.nativeTextColor
        }
        return decor.effectiveDark ? Qt.rgba(1.0, 1.0, 1.0, 0.96) : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.95)
    }

    readonly property color secondaryTextColor: {
        if (!decor.hasCustomTheme && !decor.hasCustomBackdrop) {
            return decor.nativeDisabledTextColor
        }
        return decor.effectiveDark ? Qt.rgba(1.0, 1.0, 1.0, 0.72) : Qt.rgba(51 / 255, 65 / 255, 85 / 255, 0.78)
    }

    readonly property color windowBackgroundColor: {
        if (decor.hasCustomBackdrop) {
            return "transparent"
        }
        if (decor.hasCustomTheme) {
            return decor.effectiveDark ? "#12151e" : "#f4f6fa"
        }
        return decor.nativeBackgroundColor
    }

    readonly property color pageBackgroundColor: {
        if (decor.hasCustomBackdrop) {
            return decor.effectiveDark
                ? Qt.rgba(10 / 255, 12 / 255, 18 / 255, decor.cardAlpha * 0.45)
                : Qt.rgba(1.0, 1.0, 1.0, decor.cardAlpha * 0.52)
        }
        if (decor.hasCustomTheme) {
            return decor.effectiveDark ? "#161923" : "#f7f8fc"
        }
        return decor.nativeBackgroundColor
    }

    readonly property color surfaceColor: {
        if (decor.hasCustomBackdrop) {
            return decor.effectiveDark
                ? Qt.rgba(0.0, 0.0, 0.0, decor.cardAlpha)
                : Qt.rgba(1.0, 1.0, 1.0, decor.cardAlpha)
        }
        if (decor.hasCustomTheme) {
            return decor.effectiveDark ? "#1e2230" : "#ffffff"
        }
        return decor.nativeAltBackgroundColor
    }

    readonly property color sidebarColor: {
        if (decor.hasCustomBackdrop) {
            return decor.effectiveDark
                ? Qt.rgba(0.0, 0.0, 0.0, Math.min(0.68, decor.cardAlpha * 0.85))
                : Qt.rgba(1.0, 1.0, 1.0, Math.min(0.84, decor.cardAlpha * 0.90))
        }
        if (decor.hasCustomTheme) {
            return decor.effectiveDark ? Qt.rgba(1.0, 1.0, 1.0, 0.05) : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.05)
        }
        return Qt.rgba(decor.nativeTextColor.r, decor.nativeTextColor.g, decor.nativeTextColor.b, 0.04)
    }

    readonly property color borderColor: {
        if (!decor.hasCustomTheme && !decor.hasCustomBackdrop) {
            return Qt.rgba(decor.nativeTextColor.r, decor.nativeTextColor.g, decor.nativeTextColor.b, 0.10)
        }
        return decor.effectiveDark
            ? Qt.rgba(1.0, 1.0, 1.0, 0.14)
            : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.14)
    }

    readonly property string fontFamily: {
        if (AppearanceSettings.fontMode === "wenkai") {
            if (AppearanceSettings.fontInstalled("LXGW WenKai")) {
                return "LXGW WenKai"
            }
            if (AppearanceSettings.fontInstalled("LXGW WenKai Screen")) {
                return "LXGW WenKai Screen"
            }
            return "LXGW WenKai"
        }
        if (AppearanceSettings.fontMode === "sans") {
            if (AppearanceSettings.fontInstalled("Noto Sans CJK SC")) {
                return "Noto Sans CJK SC"
            }
            if (AppearanceSettings.fontInstalled("Noto Sans")) {
                return "Noto Sans"
            }
            return "Sans Serif"
        }
        return decor.nativeFontFamily
    }

    readonly property color paletteWindow: (decor.hasCustomTheme || decor.hasCustomBackdrop)
        ? (decor.effectiveDark ? "#161923" : "#f7f8fc")
        : sysPalette.window
    readonly property color paletteWindowText: (decor.hasCustomTheme || decor.hasCustomBackdrop)
        ? decor.textColor
        : sysPalette.windowText
    readonly property color paletteBase: (decor.hasCustomTheme || decor.hasCustomBackdrop)
        ? (decor.effectiveDark ? "#1c202c" : "#ffffff")
        : sysPalette.base
    readonly property color paletteText: (decor.hasCustomTheme || decor.hasCustomBackdrop)
        ? decor.textColor
        : sysPalette.text
    readonly property color paletteButton: (decor.hasCustomTheme || decor.hasCustomBackdrop)
        ? (decor.effectiveDark ? "#242938" : "#ebeff5")
        : sysPalette.button
    readonly property color paletteButtonText: (decor.hasCustomTheme || decor.hasCustomBackdrop)
        ? decor.textColor
        : sysPalette.buttonText
    readonly property color paletteHighlight: decor.hasCustomAccent
        ? decor.accentColor
        : sysPalette.highlight
    readonly property color paletteHighlightedText: decor.hasCustomAccent
        ? decor.highlightedTextColor
        : sysPalette.highlightedText

    function applyToPage(pageItem) {
        if (!pageItem) {
            return
        }
        pageItem.Kirigami.Theme.inherit = Qt.binding(function() {
            return !(decor.hasCustomTheme || decor.hasCustomBackdrop || decor.hasCustomAccent)
        })
        pageItem.Kirigami.Theme.backgroundColor = Qt.binding(function() {
            return decor.pageBackgroundColor
        })
        pageItem.Kirigami.Theme.alternateBackgroundColor = Qt.binding(function() {
            return decor.surfaceColor
        })
        pageItem.Kirigami.Theme.textColor = Qt.binding(function() {
            return decor.textColor
        })
        pageItem.Kirigami.Theme.disabledTextColor = Qt.binding(function() {
            return decor.secondaryTextColor
        })
        pageItem.Kirigami.Theme.highlightColor = Qt.binding(function() {
            return decor.accentColor
        })
        pageItem.Kirigami.Theme.highlightedTextColor = Qt.binding(function() {
            return decor.highlightedTextColor
        })
        pageItem.Kirigami.Theme.focusColor = Qt.binding(function() {
            return decor.accentColor
        })
        pageItem.Kirigami.Theme.hoverColor = Qt.binding(function() {
            return decor.accentColor
        })
        pageItem.Kirigami.Theme.linkColor = Qt.binding(function() {
            return decor.hasCustomAccent ? decor.accentColor : decor.nativeLinkColor
        })
    }

    function applyToWindow(win) {
        if (!win) {
            return
        }
        win.palette.window = Qt.binding(function() { return decor.paletteWindow })
        win.palette.windowText = Qt.binding(function() { return decor.paletteWindowText })
        win.palette.base = Qt.binding(function() { return decor.paletteBase })
        win.palette.text = Qt.binding(function() { return decor.paletteText })
        win.palette.button = Qt.binding(function() { return decor.paletteButton })
        win.palette.buttonText = Qt.binding(function() { return decor.paletteButtonText })
        win.palette.highlight = Qt.binding(function() { return decor.paletteHighlight })
        win.palette.highlightedText = Qt.binding(function() { return decor.paletteHighlightedText })
        win.font.family = Qt.binding(function() { return decor.fontFamily })
    }

    function _syncRuntime(ready, loading, errorText, brightnessValue) {
        if (!decor.syncRuntimeState) {
            return
        }
        AppearanceSettings.wallpaperReady = ready
        AppearanceSettings.wallpaperLoading = loading
        if (errorText !== undefined) {
            AppearanceSettings.wallpaperError = errorText
        }
        if (brightnessValue !== undefined) {
            AppearanceSettings.wallpaperBrightness = brightnessValue
        }
    }

    onWallpaperSourceChanged: {
        decor.wallpaperBrightness = 0.5
        if (!decor.wallpaperSource) {
            decor._syncRuntime(false, false, undefined, 0.5)
        } else if (wallpaperImage.status === Image.Ready) {
            decor._syncRuntime(true, false, "", undefined)
            brightnessSampler.sampleSource(decor.wallpaperSource)
        }
    }

    Item {
        id: nativeProbe
        visible: false
    }

    SystemPalette { id: disabledPalette; colorGroup: SystemPalette.Disabled }
    SystemPalette {
        id: sysPalette
        colorGroup: SystemPalette.Active
    }

    Item {
        id: backdropRoot
        anchors.fill: parent
        visible: decor.hasCustomBackdrop

        Item {
            id: backdropSource
            anchors.fill: parent
            visible: !decor.useBlurEffect
            layer.enabled: decor.useBlurEffect

            Shape {
                id: gradientBackdrop
                anchors.fill: parent
                ShapePath {
                    strokeWidth: 0
                    strokeColor: "transparent"
                    fillGradient: LinearGradient {
                        x1: 0
                        y1: 0
                        x2: gradientBackdrop.width
                        y2: gradientBackdrop.height
                        GradientStop { position: 0.0; color: AppearanceSettings.gradientStart }
                        GradientStop { position: 1.0; color: AppearanceSettings.gradientEnd }
                    }
                    PathLine { x: gradientBackdrop.width; y: 0 }
                    PathLine { x: gradientBackdrop.width; y: gradientBackdrop.height }
                    PathLine { x: 0; y: gradientBackdrop.height }
                    PathLine { x: 0; y: 0 }
                }
            }

            Item {
                id: wallpaperLayer
                anchors.fill: parent
                opacity: wallpaperImage.status === Image.Ready && decor.wallpaperSource !== "" ? 1.0 : 0.0

                Behavior on opacity {
                    NumberAnimation {
                        duration: 240
                        easing.type: Easing.OutCubic
                    }
                }

                Image {
                    id: wallpaperImage
                    anchors.fill: parent
                    source: decor.hasCustomBackdrop ? decor.wallpaperSource : ""
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    smooth: true
                    cache: AppearanceSettings.bgMode !== "api"

                    onStatusChanged: {
                        if (!decor.wallpaperSource) {
                            decor.wallpaperBrightness = 0.5
                            decor._syncRuntime(false, false, undefined, 0.5)
                            return
                        }
                        if (status === Image.Loading) {
                            decor._syncRuntime(false, true, "", undefined)
                        } else if (status === Image.Ready) {
                            decor._syncRuntime(true, false, "", undefined)
                            brightnessSampler.sampleSource(decor.wallpaperSource)
                        } else if (status === Image.Error) {
                            decor.wallpaperBrightness = 0.5
                            var msg = AppearanceSettings.bgMode === "local"
                                ? "本地壁纸加载失败，文件可能不存在或格式不受支持，已回退至氛围渐变"
                                : "壁纸加载失败，已回退至氛围渐变"
                            decor._syncRuntime(false, false, msg, 0.5)
                        }
                    }
                }
            }
        }

        MultiEffect {
            id: blurEffect
            anchors.fill: parent
            source: backdropSource
            visible: decor.useBlurEffect
            blurEnabled: decor.useBlurEffect
            blur: Math.min(1.0, decor.blurRadius / 24.0)
            blurMax: 48
            autoPaddingEnabled: false
        }

        Rectangle {
            id: overlayScrim
            anchors.fill: parent
            color: decor.scrimColor
        }
    }

    Canvas {
        id: brightnessSampler
        width: 16
        height: 16
        opacity: 0
        enabled: false
        renderStrategy: Canvas.Immediate
        property string pendingUrl: ""
        property bool useItemDraw: false

        Component.onDestruction: {
            pendingUrl = ""
            useItemDraw = false
        }

        function sampleSource(urlStr) {
            if (!urlStr) {
                pendingUrl = ""
                useItemDraw = false
                return
            }
            if (/^file:\/\//i.test(urlStr)) {
                useItemDraw = false
                pendingUrl = urlStr
                if (isImageLoaded(urlStr)) {
                    requestPaint()
                } else {
                    loadImage(urlStr)
                }
            } else if (decor.blurSupported) {
                useItemDraw = false
                wallpaperImage.grabToImage(function(result) {
                    if (!result || !result.url || decor.wallpaperSource !== urlStr) {
                        return
                    }
                    pendingUrl = result.url.toString()
                    if (isImageLoaded(pendingUrl)) {
                        requestPaint()
                    } else {
                        loadImage(pendingUrl)
                    }
                }, Qt.size(16, 16))
            } else {
                pendingUrl = ""
                useItemDraw = true
                requestPaint()
            }
        }

        onImageLoaded: {
            if (pendingUrl !== "" && isImageLoaded(pendingUrl)) {
                requestPaint()
            }
        }

        onPaint: {
            if (wallpaperImage.status !== Image.Ready || !decor.wallpaperSource) {
                return
            }
            var ctx = getContext("2d")
            if (!ctx) {
                return
            }
            try {
                ctx.clearRect(0, 0, 16, 16)
                if (pendingUrl !== "" && isImageLoaded(pendingUrl)) {
                    ctx.drawImage(pendingUrl, 0, 0, 16, 16)
                    var loadedUrl = pendingUrl
                    pendingUrl = ""
                    unloadImage(loadedUrl)
                } else if (useItemDraw) {
                    ctx.drawImage(wallpaperImage, 0, 0, 16, 16)
                    useItemDraw = false
                } else {
                    return
                }
                var pixels = ctx.getImageData(0, 0, 16, 16).data
                var alphaSum = 0
                var total = 0.0
                for (var idx = 0; idx < pixels.length; idx += 4) {
                    alphaSum += pixels[idx + 3]
                    total += pixels[idx] * 0.213 + pixels[idx + 1] * 0.715 + pixels[idx + 2] * 0.072
                }
                if (alphaSum === 0) {
                    return
                }
                var measured = total / (256 * 255)
                decor.wallpaperBrightness = measured
                decor._syncRuntime(true, false, undefined, measured)
            } catch (err) {
                decor.wallpaperBrightness = 0.5
                decor._syncRuntime(true, false, undefined, 0.5)
            }
        }
    }
}
