import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Item {
    id: gauge

    property real value: 0
    property real maxValue: 100
    property string accentColor: "#3daee9"
    property string centerText: "--"
    property string unitText: ""
    property real ringSize: 108
    property real strokeWidth: 9

    property real animatedValue: Math.max(0, Math.min(maxValue, value))
    Behavior on animatedValue {
        NumberAnimation {
            duration: 320
            easing.type: Easing.OutCubic
        }
    }

    implicitWidth: ringSize
    implicitHeight: ringSize

    onAnimatedValueChanged: canvas.requestPaint()
    onMaxValueChanged: canvas.requestPaint()
    onAccentColorChanged: canvas.requestPaint()
    onStrokeWidthChanged: canvas.requestPaint()
    onWidthChanged: canvas.requestPaint()
    onHeightChanged: canvas.requestPaint()
    Component.onCompleted: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors.fill: parent
        antialiasing: true

        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()

            var w = width
            var h = height
            if (w <= 0 || h <= 0) {
                return
            }

            var cx = w / 2
            var cy = h / 2
            var radius = Math.max(4, Math.min(w, h) / 2 - gauge.strokeWidth / 2 - 2)
            var startAngle = Math.PI * 0.75   // 135 deg
            var totalSweep = Math.PI * 1.5    // 270 deg
            var endTrack = startAngle + totalSweep

            // Background track
            var tc = Kirigami.Theme.textColor
            ctx.beginPath()
            ctx.arc(cx, cy, radius, startAngle, endTrack, false)
            ctx.lineWidth = gauge.strokeWidth
            ctx.lineCap = "round"
            ctx.strokeStyle = "rgba(" + Math.round(tc.r * 255) + ","
                + Math.round(tc.g * 255) + ","
                + Math.round(tc.b * 255) + ",0.12)"
            ctx.stroke()

            // Foreground arc
            var ratio = gauge.maxValue > 0 ? Math.max(0, Math.min(1, gauge.animatedValue / gauge.maxValue)) : 0
            if (ratio > 0.005) {
                ctx.beginPath()
                ctx.arc(cx, cy, radius, startAngle, startAngle + totalSweep * ratio, false)
                ctx.lineWidth = gauge.strokeWidth
                ctx.lineCap = "round"
                ctx.strokeStyle = gauge.accentColor
                ctx.stroke()
            }
        }
    }

    ColumnLayout {
        anchors.centerIn: parent
        spacing: 0

        Controls.Label {
            Layout.alignment: Qt.AlignHCenter
            text: gauge.centerText
            font.bold: true
            font.pixelSize: Math.max(15, Math.round(gauge.ringSize * 0.21))
            color: Kirigami.Theme.textColor
        }

        Controls.Label {
            Layout.alignment: Qt.AlignHCenter
            visible: gauge.unitText.length > 0
            text: gauge.unitText
            opacity: 0.65
            font.pixelSize: Math.max(9, Math.round(gauge.ringSize * 0.105))
        }
    }
}
