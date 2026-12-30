pragma Singleton
import QtQuick
import QtCore

QtObject {
    id: store

    readonly property string defaultApiUrl: "https://t.alcy.cc/moez"
    readonly property string defaultGradientStart: "#2b1b3d"
    readonly property string defaultGradientEnd: "#0f172a"
    readonly property string defaultCustomAccent: "#3daee9"

    readonly property var validBgModes: ["native", "gradient", "local", "url", "api"]
    readonly property var validThemes: ["native", "system", "dark", "light"]
    readonly property var validAccents: ["native", "sakura", "cyan", "iris", "custom"]
    readonly property var validFonts: ["native", "sans", "wenkai"]
    readonly property var validDensities: ["regular", "compact"]

    readonly property var presetGradients: [
        { name: "夜樱暮色", start: "#2b1b3d", end: "#0f172a" },
        { name: "深海青岚", start: "#0e3a4d", end: "#0b1120" },
        { name: "雾紫星尘", start: "#3b1d5e", end: "#13182b" },
        { name: "霞光暖暮", start: "#4c1d3d", end: "#181828" },
        { name: "极简深空", start: "#1e293b", end: "#090d16" }
    ]

    readonly property var accentPresets: [
        { id: "native", label: "原生 KDE", dark: "", light: "" },
        { id: "sakura", label: "樱花粉", dark: "#f472b6", light: "#af105b" },
        { id: "cyan", label: "晴空青", dark: "#38bdf8", light: "#006493" },
        { id: "iris", label: "鸢尾紫", dark: "#c0adff", light: "#5634ae" },
        { id: "custom", label: "自定义", dark: "", light: "" }
    ]

    property string bgMode: "native"
    property string apiUrl: defaultApiUrl
    property double apiSeed: 0
    property string customUrl: ""
    property string localImageUrl: ""
    property string gradientStart: defaultGradientStart
    property string gradientEnd: defaultGradientEnd
    property string theme: "native"
    property string accent: "native"
    property string customAccentColor: defaultCustomAccent
    property string fontMode: "native"
    property string density: "regular"
    property int blur: 10
    property int cardOpacity: 34
    property int overlayOpacity: 16
    property bool adaptive: true

    property real wallpaperBrightness: 0.5
    property bool wallpaperReady: false
    property bool wallpaperLoading: false
    property string wallpaperError: ""
    property string storageError: ""

    property bool _loading: false

    readonly property bool hasCustomBackdrop: bgMode !== "native"
    readonly property bool hasCustomTheme: theme !== "native"
    readonly property bool hasCustomAccent: accent !== "native"
    readonly property bool hasCustomFont: fontMode !== "native"
    readonly property bool isCompact: density === "compact"
    readonly property bool isNativeDefault: !hasCustomBackdrop
        && !hasCustomTheme
        && !hasCustomAccent
        && !hasCustomFont
        && !isCompact

    readonly property string resolvedWallpaperSource: {
        if (bgMode === "native" || bgMode === "gradient") {
            return ""
        }
        if (bgMode === "local") {
            return normalizeLocalImageUrl(localImageUrl)
        }
        if (bgMode === "url") {
            var trimmedUrl = (customUrl || "").trim()
            return isValidHttpUrl(trimmedUrl) ? trimmedUrl : ""
        }
        if (bgMode === "api") {
            return buildApiImageUrl(apiUrl, apiSeed)
        }
        return ""
    }

    property Settings _storage: Settings {
        id: storage
        location: StandardPaths.writableLocation(StandardPaths.GenericConfigLocation)
            + "/linux-manager/appearance.ini"
        category: "appearance"
    }

    function clampInt(value, minValue, maxValue, fallback) {
        var parsed = parseInt(value, 10)
        if (isNaN(parsed)) {
            return fallback
        }
        return Math.max(minValue, Math.min(maxValue, parsed))
    }

    function parseBool(value, fallback) {
        if (value === true || value === "true" || value === 1 || value === "1") {
            return true
        }
        if (value === false || value === "false" || value === 0 || value === "0") {
            return false
        }
        return fallback
    }

    function pickOption(value, validList, fallback) {
        var text = String(value || "").trim()
        return validList.indexOf(text) >= 0 ? text : fallback
    }

    function isValidHexColor(value) {
        return /^#[0-9a-fA-F]{6}$/.test(String(value || "").trim())
    }

    function normalizeHexColor(value, fallback) {
        var text = String(value || "").trim()
        if (/^[0-9a-fA-F]{6}$/.test(text)) {
            text = "#" + text
        }
        return isValidHexColor(text) ? text.toLowerCase() : fallback
    }

    function isValidHttpUrl(value) {
        var text = String(value || "").trim()
        return /^https?:\/\/[^\s]+$/i.test(text)
    }

    function normalizeLocalImageUrl(value) {
        var text = String(value || "").trim()
        if (!text) {
            return ""
        }
        if (/^file:\/\//i.test(text)) {
            return text
        }
        if (text.indexOf("/") === 0) {
            return "file://" + encodeURI(text)
        }
        return ""
    }

    function displayLocalPath(value) {
        var text = String(value || "").trim()
        if (!text) {
            return ""
        }
        if (/^file:\/\//i.test(text)) {
            try {
                return decodeURIComponent(text.replace(/^file:\/\//i, ""))
            } catch (err) {
                return text.replace(/^file:\/\//i, "")
            }
        }
        return text
    }

    function buildApiImageUrl(baseUrl, seed) {
        var trimmed = String(baseUrl || "").trim()
        if (!trimmed) {
            trimmed = defaultApiUrl
        }
        if (!isValidHttpUrl(trimmed)) {
            return ""
        }
        var effectiveSeed = seed > 0 ? Math.floor(seed) : 1
        var separator = trimmed.indexOf("?") >= 0 ? "&" : "?"
        return trimmed + separator + "_t=" + effectiveSeed
    }

    function accentColorFor(lightMode) {
        if (accent === "sakura") {
            return lightMode ? "#af105b" : "#f472b6"
        }
        if (accent === "cyan") {
            return lightMode ? "#006493" : "#38bdf8"
        }
        if (accent === "iris") {
            return lightMode ? "#5634ae" : "#c0adff"
        }
        if (accent === "custom") {
            return normalizeHexColor(customAccentColor, defaultCustomAccent)
        }
        return ""
    }

    function fontInstalled(familyName) {
        var families = Qt.fontFamilies()
        for (var idx = 0; idx < families.length; idx++) {
            if (families[idx] === familyName) {
                return true
            }
        }
        return false
    }

    function loadFromStorage() {
        _loading = true
        try {
            bgMode = pickOption(storage.value("bgMode", "native"), validBgModes, "native")
            var savedApi = String(storage.value("apiUrl", defaultApiUrl) || "").trim()
            apiUrl = isValidHttpUrl(savedApi) ? savedApi : defaultApiUrl
            var savedSeed = Number(storage.value("apiSeed", 0))
            apiSeed = (!isNaN(savedSeed) && savedSeed >= 0) ? savedSeed : 0
            if (bgMode === "api" && apiSeed <= 0) {
                apiSeed = Date.now()
            }
            var savedCustomUrl = String(storage.value("customUrl", "") || "").trim()
            customUrl = isValidHttpUrl(savedCustomUrl) ? savedCustomUrl : ""
            localImageUrl = normalizeLocalImageUrl(storage.value("localImageUrl", ""))
            gradientStart = normalizeHexColor(storage.value("gradientStart", defaultGradientStart), defaultGradientStart)
            gradientEnd = normalizeHexColor(storage.value("gradientEnd", defaultGradientEnd), defaultGradientEnd)
            theme = pickOption(storage.value("theme", "native"), validThemes, "native")
            accent = pickOption(storage.value("accent", "native"), validAccents, "native")
            customAccentColor = normalizeHexColor(storage.value("customAccentColor", defaultCustomAccent), defaultCustomAccent)
            fontMode = pickOption(storage.value("fontMode", "native"), validFonts, "native")
            density = pickOption(storage.value("density", "regular"), validDensities, "regular")
            blur = clampInt(storage.value("blur", 10), 0, 24, 10)
            cardOpacity = clampInt(storage.value("cardOpacity", 34), 15, 80, 34)
            overlayOpacity = clampInt(storage.value("overlayOpacity", 16), 0, 60, 16)
            adaptive = parseBool(storage.value("adaptive", true), true)
            storageError = ""
        } catch (err) {
            storageError = "读取外观配置失败，已回退到原生 KDE 默认设置"
        } finally {
            _loading = false
        }
    }

    function saveNow() {
        if (_loading) {
            return
        }
        try {
            storage.setValue("bgMode", bgMode)
            storage.setValue("apiUrl", apiUrl)
            storage.setValue("apiSeed", apiSeed)
            storage.setValue("customUrl", customUrl)
            storage.setValue("localImageUrl", localImageUrl)
            storage.setValue("gradientStart", gradientStart)
            storage.setValue("gradientEnd", gradientEnd)
            storage.setValue("theme", theme)
            storage.setValue("accent", accent)
            storage.setValue("customAccentColor", customAccentColor)
            storage.setValue("fontMode", fontMode)
            storage.setValue("density", density)
            storage.setValue("blur", blur)
            storage.setValue("cardOpacity", cardOpacity)
            storage.setValue("overlayOpacity", overlayOpacity)
            storage.setValue("adaptive", adaptive)
            storage.sync()
            storageError = ""
        } catch (err) {
            storageError = "外观配置保存失败"
        }
    }

    function setBgMode(mode) {
        var nextMode = pickOption(mode, validBgModes, "native")
        wallpaperError = ""
        if (nextMode === "api" && apiSeed <= 0) {
            apiSeed = Date.now()
        }
        bgMode = nextMode
        saveNow()
    }

    function setTheme(nextTheme) {
        theme = pickOption(nextTheme, validThemes, "native")
        saveNow()
    }

    function setAccent(nextAccent) {
        accent = pickOption(nextAccent, validAccents, "native")
        saveNow()
    }

    function setCustomAccent(hexColor) {
        var normalized = normalizeHexColor(hexColor, "")
        if (!normalized) {
            return false
        }
        customAccentColor = normalized
        accent = "custom"
        saveNow()
        return true
    }

    function setFontMode(nextFont) {
        fontMode = pickOption(nextFont, validFonts, "native")
        saveNow()
    }

    function setDensity(nextDensity) {
        density = pickOption(nextDensity, validDensities, "regular")
        saveNow()
    }

    function setBlur(value) {
        blur = clampInt(value, 0, 24, 10)
        saveNow()
    }

    function setCardOpacity(value) {
        cardOpacity = clampInt(value, 15, 80, 34)
        saveNow()
    }

    function setOverlayOpacity(value) {
        overlayOpacity = clampInt(value, 0, 60, 16)
        saveNow()
    }

    function setAdaptive(enabled) {
        adaptive = Boolean(enabled)
        saveNow()
    }

    function setGradientColors(startHex, endHex) {
        var nextStart = normalizeHexColor(startHex, "")
        var nextEnd = normalizeHexColor(endHex, "")
        if (!nextStart || !nextEnd) {
            return false
        }
        gradientStart = nextStart
        gradientEnd = nextEnd
        if (bgMode !== "gradient") {
            bgMode = "gradient"
        }
        wallpaperError = ""
        saveNow()
        return true
    }

    function applyLocalImage(fileUrl) {
        var normalized = normalizeLocalImageUrl(fileUrl)
        if (!normalized) {
            wallpaperError = "本地图片路径无效，请重新选择图片文件"
            return false
        }
        localImageUrl = normalized
        bgMode = "local"
        wallpaperError = ""
        saveNow()
        return true
    }

    function clearLocalImage() {
        localImageUrl = ""
        wallpaperReady = false
        wallpaperBrightness = 0.5
        wallpaperError = ""
        saveNow()
    }

    function applyCustomUrl(rawUrl) {
        var trimmed = String(rawUrl || "").trim()
        if (!trimmed) {
            customUrl = ""
            wallpaperReady = false
            wallpaperBrightness = 0.5
            wallpaperError = ""
            saveNow()
            return true
        }
        if (!isValidHttpUrl(trimmed)) {
            wallpaperError = "请输入以 http:// 或 https:// 开头的图片链接"
            return false
        }
        customUrl = trimmed
        bgMode = "url"
        wallpaperError = ""
        saveNow()
        return true
    }

    function setApiUrl(rawUrl) {
        var trimmed = String(rawUrl || "").trim()
        if (!trimmed) {
            apiUrl = defaultApiUrl
            wallpaperError = ""
            saveNow()
            return true
        }
        if (!isValidHttpUrl(trimmed)) {
            wallpaperError = "随机壁纸接口必须以 http:// 或 https:// 开头"
            return false
        }
        apiUrl = trimmed
        wallpaperError = ""
        saveNow()
        return true
    }

    function refreshRandomWallpaper(rawUrl) {
        if (rawUrl !== undefined && rawUrl !== null && String(rawUrl).trim() !== "") {
            if (!setApiUrl(rawUrl)) {
                return false
            }
        } else if (!isValidHttpUrl(apiUrl)) {
            wallpaperError = "随机壁纸接口无效，请先修正链接"
            return false
        }
        apiSeed = Math.max(Date.now(), apiSeed + 1)
        bgMode = "api"
        wallpaperError = ""
        saveNow()
        return true
    }

    function resetToNative() {
        _loading = true
        try {
            bgMode = "native"
            apiUrl = defaultApiUrl
            apiSeed = 0
            customUrl = ""
            localImageUrl = ""
            gradientStart = defaultGradientStart
            gradientEnd = defaultGradientEnd
            theme = "native"
            accent = "native"
            customAccentColor = defaultCustomAccent
            fontMode = "native"
            density = "regular"
            blur = 10
            cardOpacity = 34
            overlayOpacity = 16
            adaptive = true
            wallpaperBrightness = 0.5
            wallpaperReady = false
            wallpaperLoading = false
            wallpaperError = ""
            storageError = ""
        } finally {
            _loading = false
        }
        saveNow()
    }

    Component.onCompleted: loadFromStorage()
}
