import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Flickable {
    id: viewport
    default property alias items: column.data
    property alias spacing: column.spacing
    anchors.fill: parent
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    contentWidth: width
    contentHeight: Math.max(height, column.implicitHeight)
    Controls.ScrollBar.vertical: Controls.ScrollBar { id: scrollBar }

    property ColumnLayout layout: ColumnLayout {
        id: column
        parent: viewport.contentItem
        width: Math.max(0, viewport.width - scrollBar.implicitWidth - Kirigami.Units.smallSpacing)
        height: viewport.contentHeight
    }
}
