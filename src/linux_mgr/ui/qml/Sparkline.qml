import QtQuick
import org.kde.kirigami as Kirigami

Item {
    id: spark

    property var values: []
    property real maxValue: 100
    property string lineColor: "#3daee9"

    implicitWidth: 120
    implicitHeight: 34

    onValuesChanged: canvas.requestPaint()
    onMaxValueChanged: canvas.requestPaint()
    onLineColorChanged: canvas.requestPaint()
    onWidthChanged: canvas.requestPaint()
    onHeightChanged: canvas.requestPaint()
    Component.onCompleted: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors.fill: parent
        antialiasing: true

        function hexToRgba(hex, alpha) {
            var clean = (hex || "#3daee9").replace("#", "")
            if (clean.length === 3) {
                clean = clean[0] + clean[0] + clean[1] + clean[1] + clean[2] + clean[2]
            }
            var num = parseInt(clean, 16)
            var r = (num >> 16) & 255
            var g = (num >> 8) & 255
            var b = num & 255
            return "rgba(" + r + "," + g + "," + b + "," + alpha + ")"
        }

        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()

            var w = width
            var h = height
            if (w <= 2 || h <= 2) {
                return
            }

            var padTop = 3
            var padBottom = 3
            var plotH = Math.max(2, h - padTop - padBottom)
            var data = spark.values || []

            var tc = Kirigami.Theme.textColor
            var baselineColor = "rgba(" + Math.round(tc.r * 255) + ","
                + Math.round(tc.g * 255) + ","
                + Math.round(tc.b * 255) + ",0.10)"

            // Subtle baseline
            ctx.beginPath()
            ctx.moveTo(0, h - padBottom)
            ctx.lineTo(w, h - padBottom)
            ctx.lineWidth = 1
            ctx.strokeStyle = baselineColor
            ctx.stroke()

            if (data.length < 2) {
                return
            }

            var maxV = spark.maxValue > 0 ? spark.maxValue : 100
            var stepX = w / (data.length - 1)
            var pts = []
            for (var i = 0; i < data.length; i++) {
                var raw = Number(data[i])
                if (isNaN(raw)) {
                    raw = 0
                }
                var ratio = Math.max(0, Math.min(1, raw / maxV))
                pts.push({ x: i * stepX, y: padTop + plotH * (1 - ratio) })
            }

            // Fill gradient under curve
            var grad = ctx.createLinearGradient(0, padTop, 0, h - padBottom)
            grad.addColorStop(0, hexToRgba(spark.lineColor, 0.24))
            grad.addColorStop(1, hexToRgba(spark.lineColor, 0.0))

            ctx.beginPath()
            ctx.moveTo(pts[0].x, h - padBottom)
            ctx.lineTo(pts[0].x, pts[0].y)
            for (var j = 1; j < pts.length; j++) {
                var prev = pts[j - 1]
                var curr = pts[j]
                var midX = (prev.x + curr.x) / 2
                ctx.bezierCurveTo(midX, prev.y, midX, curr.y, curr.x, curr.y)
            }
            ctx.lineTo(pts[pts.length - 1].x, h - padBottom)
            ctx.closePath()
            ctx.fillStyle = grad
            ctx.fill()

            // Crisp top stroke
            ctx.beginPath()
            ctx.moveTo(pts[0].x, pts[0].y)
            for (var k = 1; k < pts.length; k++) {
                var p = pts[k - 1]
                var c = pts[k]
                var mx = (p.x + c.x) / 2
                ctx.bezierCurveTo(mx, p.y, mx, c.y, c.x, c.y)
            }
            ctx.lineWidth = 2
            ctx.lineCap = "round"
            ctx.lineJoin = "round"
            ctx.strokeStyle = spark.lineColor
            ctx.stroke()
        }
    }
}
