import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Page {
    property string pageTitle: "规划中"
    property string phaseLabel: "即将推出"
    property string summaryText: ""

    title: pageTitle

    Kirigami.PlaceholderMessage {
        anchors.centerIn: parent
        width: parent.width - Kirigami.Units.gridUnit * 4
        icon.name: "tools-wizard"
        text: pageTitle + "（" + phaseLabel + "）"
        explanation: summaryText
    }
}
