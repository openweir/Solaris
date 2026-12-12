import QtQuick

// search-field: a capsule with a search glyph before the text. Esc clears what was typed.
AppTextField {
    id: field

    property string accessibleName: placeholderText
    // Wide enough to show the whole placeholder; pages size the field from it.
    readonly property real placeholderWidth: Math.ceil(placeholderMetrics.advanceWidth) + leftPadding + rightPadding

    leftPadding: 10 + 13 + 6
    font.pixelSize: Theme.type.bodySm.fontSize
    placeholderTextColor: Theme.searchPlaceholder
    Accessible.name: accessibleName
    Keys.onEscapePressed: event => {
        event.accepted = text !== ""
        if (event.accepted) {
            clear()
            textEdited()
        }
    }

    TextMetrics {
        id: placeholderMetrics

        font: field.font
        text: field.placeholderText
    }

    background: Rectangle {
        implicitWidth: 160
        radius: height / 2
        color: Theme.surfaceSubtle
        border.width: field.activeFocus || field.editMenuOpen ? 1 : 0.5
        border.color: field.activeFocus || field.editMenuOpen ? Theme.focus : Theme.border

        FocusRing {
            anchors.margins: -3
            radius: height / 2
            border.width: 3
            border.color: Qt.alpha(Theme.focus, 0.28)
            visible: field.activeFocus || field.editMenuOpen
        }
    }

    Icon {
        x: 10
        anchors.verticalCenter: parent.verticalCenter
        name: "search"
        size: 13
        color: Theme.searchPlaceholder
    }
}
