import QtQuick
import QtQuick.Layouts

// One row inside a Group: a label on the left, a value or control on the right. It is at least
// rowHeight, and 8px above and below what it holds, so a title with a caption makes a
// row-double row (DESIGN.md "行高").
Item {
    id: row

    property bool divider: true
    property int rowHeight: Theme.rowSingle
    property int verticalPadding: Theme.space2
    default property alias content: inner.data

    Layout.fillWidth: true
    implicitHeight: Math.max(rowHeight, inner.implicitHeight + 2 * verticalPadding)

    Rectangle {
        visible: row.divider
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        anchors.top: parent.top
        height: 1
        color: Theme.divider
    }

    RowLayout {
        id: inner
        anchors.fill: parent
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        anchors.topMargin: row.verticalPadding
        anchors.bottomMargin: row.verticalPadding
        spacing: 10
    }
}
