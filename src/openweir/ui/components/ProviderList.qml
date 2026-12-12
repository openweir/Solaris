pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// The built-in providers on the first sign-in step (DESIGN.md "服务商登录"): a row each, with the
// provider's logo or the first letter of its name, its name and host, in a bordered box that
// scrolls past five rows. A provider an account here has is dimmed, marked 已添加 and cannot be
// chosen. One Tab stop: ↑ ↓ move the highlight past those, Enter or Space chooses the
// highlighted row. The focus stays on the box, so screen readers are told the row the
// highlight moves to. While the list is on its way, placeholder rows, after a moment.
FocusScope {
    id: root

    // name, origin, host, logo (a file URL or ""), initial, added
    property var rows: []
    property bool loading
    property string emptyText
    signal chosen(string origin)

    readonly property bool choosable: !loading && rows.some(row => !row.added)
    // A row is its mark, as tall as the name and host beside it, and 8px above and below.
    readonly property int rowHeight: Theme.markSize + 2 * Theme.space2

    // Moves the highlight to the next row from it that can be chosen, `delta` rows at a time;
    // the row it moved to, if any.
    function step(delta: int): var {
        for (let i = list.currentIndex + delta; i >= 0 && i < rows.length; i += delta) {
            if (rows[i].added)
                continue
            list.currentIndex = i
            list.positionViewAtIndex(i, ListView.Contain)
            return rows[i]
        }
        return null
    }

    function announce(row: var) {
        if (row)
            ScreenReader.announce(root, ScreenReader.join([row.name, row.host]))
    }

    // The highlighted provider, as Enter in the search field picks the first match.
    function choose() {
        const row = rows[list.currentIndex]
        if (!loading && row && !row.added)
            chosen(row.origin)
    }

    implicitHeight: (loading ? 3 : Math.min(Math.max(rows.length, 1), 5)) * rowHeight + 2
    activeFocusOnTab: choosable
    Accessible.role: Accessible.List
    Accessible.name: qsTr("服务商")
    onRowsChanged: {
        list.currentIndex = -1
        step(1)
    }
    Keys.onUpPressed: announce(step(-1))
    Keys.onDownPressed: announce(step(1))
    Keys.onReturnPressed: choose()
    Keys.onEnterPressed: choose()
    Keys.onSpacePressed: choose()

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: Theme.surface
    }

    // Over the rows, whose backgrounds would hide its rounded corners.
    Rectangle {
        z: 1
        anchors.fill: parent
        radius: Theme.radiusSm
        color: "transparent"
        border.width: 1
        border.color: Theme.border

        FocusRing {
            targetRadius: Theme.radiusSm
            visible: root.activeFocus
        }
    }

    // Under 300 ms there is nothing to wait for (DESIGN.md "加载").
    Timer {
        id: waited

        interval: 300
        running: root.loading
        onRunningChanged: {
            if (running)
                placeholders.opacity = 0
        }
        onTriggered: placeholders.opacity = 1
    }

    Column {
        id: placeholders

        anchors.fill: parent
        anchors.margins: 1
        visible: root.loading
        opacity: 0
        Accessible.ignored: true

        Repeater {
            model: 3

            delegate: Item {
                id: placeholder

                required property int index

                width: placeholders.width
                height: root.rowHeight

                Rectangle {
                    visible: placeholder.index > 0
                    x: 14
                    width: parent.width - 28
                    height: 1
                    color: Theme.divider
                }

                Rectangle {
                    id: placeholderMark

                    x: 14
                    anchors.verticalCenter: parent.verticalCenter
                    width: Theme.markSize
                    height: Theme.markSize
                    radius: Theme.radiusSm
                    color: Theme.surfaceSubtle
                }

                Column {
                    anchors.left: placeholderMark.right
                    anchors.leftMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6

                    Rectangle {
                        width: 96 - placeholder.index * 12
                        height: 10
                        radius: 5
                        color: Theme.surfaceSubtle
                    }

                    Rectangle {
                        width: 140 - placeholder.index * 16
                        height: 8
                        radius: 4
                        color: Theme.surfaceSubtle
                    }
                }
            }
        }
    }

    ListView {
        id: list

        anchors.fill: parent
        anchors.margins: 1
        visible: !root.loading
        clip: true
        model: root.rows
        boundsBehavior: Flickable.StopAtBounds
        keyNavigationEnabled: false
        highlightMoveDuration: 0

        ScrollBar.vertical: ScrollBar {}

        delegate: AbstractButton {
            id: row

            required property var modelData
            required property int index
            readonly property bool added: modelData.added

            width: ListView.view.width
            height: root.rowHeight
            leftPadding: 14
            rightPadding: 14
            focusPolicy: Qt.NoFocus
            enabled: !added
            opacity: added ? Theme.disabledOpacity : 1
            Accessible.role: Accessible.Button
            Accessible.name: modelData.name
            Accessible.description: added ? qsTr("已添加") : modelData.host
            onClicked: {
                list.currentIndex = index
                root.chosen(modelData.origin)
            }

            contentItem: RowLayout {
                spacing: 10

                ProviderMark {
                    objectName: "providerMark"
                    logo: row.modelData.logo
                    initial: row.modelData.initial
                }

                ColumnLayout {
                    objectName: "providerLines"
                    Layout.fillWidth: true
                    spacing: 0

                    UiText {
                        Layout.fillWidth: true
                        text: row.modelData.name
                        role: Theme.type.bodyMdStrong
                        elide: Text.ElideRight
                    }

                    UiText {
                        Layout.fillWidth: true
                        text: row.modelData.host
                        role: Theme.type.caption
                        color: Theme.textMuted
                        elide: Text.ElideMiddle
                    }
                }

                Badge {
                    visible: row.added
                    tone: "secondary"
                    text: qsTr("已添加")
                }

                Icon {
                    visible: !row.added
                    name: "chevron"
                    size: 13
                    color: Theme.textTertiary
                }
            }

            background: Rectangle {
                color: row.ListView.isCurrentItem && root.activeFocus ? Theme.surfaceSelected
                    : row.hovered ? Theme.surfaceSubtle : Theme.surface

                Rectangle {
                    visible: row.index > 0
                    x: 14
                    width: parent.width - 28
                    height: 1
                    color: Theme.divider
                }
            }
        }
    }

    UiText {
        visible: !root.loading && root.rows.length === 0
        x: Theme.space3
        anchors.verticalCenter: parent.verticalCenter
        width: parent.width - 2 * Theme.space3
        text: root.emptyText
        role: Theme.type.bodySm
        color: Theme.textMuted
        wrapMode: Text.Wrap
    }

    // provider-mark: the provider's logo as it is, or the first letter of its name on a tile
    // until the logo is there, or when it has none or it cannot be drawn.
    component ProviderMark: Item {
        id: mark

        property string logo
        property string initial
        readonly property bool showsLogo: logo !== "" && image.status === Image.Ready

        implicitWidth: Theme.markSize
        implicitHeight: Theme.markSize
        Accessible.ignored: true

        Image {
            id: image

            anchors.fill: parent
            visible: mark.showsLogo
            source: mark.logo
            sourceSize: Qt.size(mark.width, mark.height)
            fillMode: Image.PreserveAspectFit
            smooth: true
            asynchronous: true
        }

        Rectangle {
            anchors.fill: parent
            visible: !mark.showsLogo
            radius: Theme.radiusSm
            color: Theme.tile

            UiText {
                anchors.centerIn: parent
                text: mark.initial
                role: Theme.type.labelSmStrong
            }
        }
    }
}
