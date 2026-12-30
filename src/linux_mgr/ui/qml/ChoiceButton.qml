import QtQuick
import QtQuick.Controls as Controls

Controls.AbstractButton {
    id: choice
    property color accent: palette.highlight
    property color foreground: palette.windowText
    implicitWidth: Math.max(60, label.implicitWidth + 24)
    implicitHeight: Math.max(32, label.implicitHeight + 10)
    contentItem: Controls.Label {
        id: label
        text: choice.text
        color: choice.foreground
        font.weight: choice.checked ? Font.DemiBold : Font.Normal
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle {
        color: choice.checked ? Qt.alpha(choice.accent, 0.19)
            : choice.hovered ? Qt.alpha(choice.foreground, 0.08) : "transparent"
        border.color: choice.visualFocus ? choice.accent : "transparent"
        radius: 7
        Rectangle {
            visible: choice.checked
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            width: 20; height: 3; radius: 1.5
            color: choice.accent
        }
    }
}
