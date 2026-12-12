pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import OpenWeir
import "../../components"

// The home's server panel (DESIGN.md "服务器面板"): the subscription in use, a search and region
// chips, then a list that follows the mode, as the router's panel does: in 智能 the policy
// groups, each opening onto its automatic member, its nodes by region and its other members;
// in 全局 the GLOBAL group's members; in 直连 a note. Only the list scrolls; it makes only the
// rows in sight, since a group can hold hundreds of nodes.
Rectangle {
    id: panel

    required property ProxiesViewModel proxies
    required property FlagsViewModel flags
    required property ProfilesViewModel profiles
    required property RoutingViewModel routing
    required property bool running
    readonly property alias search: searchField
    // Whether the panel lists anything to choose: connected, and not in 直连.
    readonly property bool lists: running && proxies.panelMode !== "direct"
    // Tab stops at every row only where the platform tabs to buttons (DESIGN.md "焦点与键盘").
    readonly property bool tabsToRows: Application.styleHints.tabFocusBehavior === Qt.TabFocusAllControls

    // The keys move by index, since a row out of sight may not be made yet.
    function focusRow(index: int, reason: int) {
        const row = Math.max(0, Math.min(index, list.count - 1))
        list.positionViewAtIndex(row, ListView.Contain)
        list.itemAtIndex(row)?.forceActiveFocus(reason)
    }

    // Tab goes on to the next row, and past the last one to the controls after the list;
    // Shift+Tab likewise backwards. Whether it handled the key.
    function tabFrom(row: Item, index: int, forward: bool): bool {
        if (!tabsToRows)
            return false
        const reason = forward ? Qt.TabFocusReason : Qt.BacktabFocusReason
        const next = index + (forward ? 1 : -1)
        if (next >= 0 && next < list.count) {
            focusRow(next, reason)
            return true
        }
        let item = row.nextItemInFocusChain(forward)
        while (item && item !== row && Focus.within(item, list))
            item = item.nextItemInFocusChain(forward)
        item?.forceActiveFocus(reason)
        return true
    }

    // Focus that arrives in the list by Tab moves on to its first or last row (docs/ui.md §0).
    function enter() {
        const row = list.Window.activeFocusItem as AbstractButton
        if (!row)
            return
        let first = null
        let last = null
        for (const item of list.contentItem.children) {
            if (item.visible && item.activeFocusOnTab) {
                first = first ?? item
                last = item
            }
        }
        if (row.focusReason === Qt.TabFocusReason && row === first)
            focusRow(0, Qt.TabFocusReason)
        else if (row.focusReason === Qt.BacktabFocusReason && row === last)
            focusRow(list.count - 1, Qt.BacktabFocusReason)
    }

    color: Theme.background

    // The panel's right edge.
    Rectangle {
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: 1
        color: Theme.border
    }

    ScrollToFocus {
        flickable: list
        horizontal: false
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.rightMargin: 1
        spacing: 0

        // Its top moves the window, as the title band does.
        Item {
            Layout.fillWidth: true
            implicitHeight: heading.implicitHeight + 14

            TitleBandArea {
                anchors.fill: parent
            }

            ColumnLayout {
                id: heading

                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.leftMargin: 14
                anchors.rightMargin: 14
                spacing: 10

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    // The OpenWeir mark, bare and as tall as the two lines beside it. The mark
                    // fills 16.5 of the icon grid's 24 units.
                    Item {
                        objectName: "subscriptionMark"
                        implicitWidth: Theme.markSize
                        implicitHeight: Theme.markSize

                        Icon {
                            anchors.centerIn: parent
                            name: "mark"
                            size: parent.height * 24 / 16.53
                            color: Theme.text
                        }
                    }

                    // The subscription in use, and what the list holds.
                    ColumnLayout {
                        objectName: "subscriptionLines"
                        Layout.fillWidth: true
                        spacing: 0

                        AccessibleText {
                            Layout.fillWidth: true
                            text: panel.routing.mode === "plan" ? panel.routing.sidebarLabel : (panel.profiles.activeName || panel.routing.sidebarLabel)
                            role: Theme.type.bodyMdStrong
                            elide: Text.ElideMiddle
                        }

                        AccessibleText {
                            Layout.fillWidth: true
                            text: panel.running ? panel.proxies.panelSummary : panel.routing.panelNodes || qsTr("连接后可以选择节点")
                            role: Theme.type.caption
                            color: Theme.textSecondary
                            tabular: true
                            elide: Text.ElideRight
                        }
                    }

                    // Every group the list shows: the policy groups in 智能, GLOBAL in 全局.
                    IconButton {
                        iconName: "gauge"
                        accessibleName: panel.proxies.testing ? qsTr("测速中…") : qsTr("全部测速")
                        enabled: panel.lists && !panel.proxies.testing
                        onClicked: panel.proxies.testPanel()
                    }
                }

                SearchField {
                    id: searchField

                    Layout.fillWidth: true
                    visible: !panel.running || panel.lists
                    placeholderText: qsTr("搜索国家、城市或节点")
                    text: panel.proxies.serverQuery
                    enabled: panel.running
                    onTextEdited: panel.proxies.setServerQuery(text)
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 5
                    visible: panel.lists && panel.proxies.regionChips.length > 2
                    Accessible.role: Accessible.Grouping
                    Accessible.name: qsTr("地区")

                    Repeater {
                        model: panel.proxies.regionChips

                        Chip {
                            required property var modelData

                            text: modelData.label
                            selected: modelData.value === panel.proxies.regionFilter
                            onClicked: panel.proxies.setRegionFilter(modelData.value)
                        }
                    }
                }
            }
        }

        ListView {
            id: list

            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: Theme.space2
            leftMargin: Theme.space2
            rightMargin: Theme.space2
            clip: true
            visible: panel.lists
            model: panel.proxies.servers
            boundsBehavior: Flickable.StopAtBounds
            reuseItems: true
            activeFocusOnTab: false
            Accessible.role: Accessible.List
            Accessible.name: qsTr("节点")
            onActiveFocusChanged: if (activeFocus) panel.enter()

            ScrollBar.vertical: ScrollBar {}

            delegate: ServerRowItem {
                width: list.width - list.leftMargin - list.rightMargin
            }
        }

        // While nothing runs, the core cannot list the groups (D27); in 直连 nothing is chosen.
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !panel.lists
            spacing: Theme.space2

            Item {
                Layout.fillHeight: true
            }

            AccessibleText {
                objectName: "panelNote"
                Layout.fillWidth: true
                Layout.leftMargin: Theme.space6
                Layout.rightMargin: Theme.space6
                horizontalAlignment: Text.AlignHCenter
                text: panel.running ? qsTr("直连模式下所有流量不经过代理") : qsTr("连接后显示这份订阅的节点")
                role: Theme.type.bodySm
                color: Theme.textSecondary
                wrapMode: Text.Wrap
            }

            Item {
                Layout.fillHeight: true
            }
        }

        // The latency colours, as a legend.
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: legend.implicitHeight + 20
            color: "transparent"
            visible: panel.lists

            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                height: 1
                color: Theme.divider
            }

            RowLayout {
                id: legend

                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 14
                spacing: Theme.space3
                Accessible.ignored: true

                UiText {
                    text: qsTr("延迟")
                    role: Theme.type.caption
                    color: Theme.textSecondary
                }

                UiText {
                    text: "<100"
                    role: Theme.type.caption
                    color: Theme.successText
                }

                UiText {
                    text: "100–300"
                    role: Theme.type.caption
                    color: Theme.warningText
                }

                UiText {
                    text: qsTr(">300 / 超时")
                    role: Theme.type.caption
                    color: Theme.dangerText
                }
            }
        }
    }

    // A filter chip: a capsule, tinted when chosen.
    component Chip: AbstractButton {
        id: chip

        property bool selected

        implicitHeight: Theme.chipHeight
        leftPadding: 9
        rightPadding: 9
        Accessible.role: Accessible.RadioButton
        Accessible.name: text
        checked: selected

        contentItem: UiText {
            text: chip.text
            role: Theme.type.labelSm
            color: chip.selected ? Theme.accent : Theme.text
            verticalAlignment: Text.AlignVCenter
        }

        background: Rectangle {
            radius: height / 2
            color: chip.selected ? Theme.surfaceSelected : Shade.press(Theme.surfaceSubtle, chip.hovered ? 1 : 0)
            border.width: chip.selected ? 1 : 0.5
            border.color: chip.selected ? Qt.alpha(Theme.primary, 0.45) : Theme.border

            FocusRing {
                targetRadius: height / 2
                visible: chip.visualFocus
            }
        }
    }

    // A row of the list, one tab stop each: a policy group, which opens and closes; a group's
    // automatic member, a switch; a region's header, which opens and closes; or a node or
    // another member, which a click chooses in its group.
    component ServerRowItem: AbstractButton {
        id: row

        required property int index
        required property string id
        required property string kind
        required property string group
        required property string region
        required property string label
        required property string detail
        required property string delay
        required property string level
        required property bool selected
        required property bool expanded
        required property bool nested
        required property bool selectable
        readonly property bool header: kind === "group" || kind === "region"
        readonly property bool member: kind === "node" || kind === "other"
        readonly property int indent: nested ? 12 : 0

        implicitHeight: kind === "auto" ? Theme.rowDouble : Theme.rowSingle
        leftPadding: (member ? 22 : 10) + indent
        rightPadding: 10
        activeFocusOnTab: true
        checked: !header && selected
        Accessible.role: header ? Accessible.Button : kind === "auto" ? Accessible.Switch : Accessible.RadioButton
        Accessible.name: label
        Accessible.description: ScreenReader.join([detail, delay])
        Keys.onUpPressed: panel.focusRow(index - 1, Qt.TabFocusReason)
        Keys.onDownPressed: panel.focusRow(index + 1, Qt.TabFocusReason)
        Keys.onTabPressed: event => event.accepted = panel.tabFrom(row, index, true)
        Keys.onBacktabPressed: event => event.accepted = panel.tabFrom(row, index, false)
        onClicked: {
            if (kind === "group")
                panel.proxies.toggleGroup(group)
            else if (kind === "region")
                panel.proxies.toggleRegion(group, region)
            else if (kind === "auto")
                panel.proxies.setAuto(group, !selected)
            else
                panel.proxies.selectNode(group, label)
        }

        contentItem: Item {
            implicitHeight: row.kind === "auto" ? autoLine.implicitHeight : Theme.rowSingle

            // A group: its name, then the node it uses now, its flag and latency. The name
            // keeps up to name-min-width; the node has the rest (DESIGN.md "长名称").
            RowLayout {
                id: groupLine

                // The room the two names share, in whole pixels as the layout places them: the
                // row less the chevron, the flag, the latency and the gaps between them.
                readonly property int room: Math.floor(width - chevron.implicitWidth - (groupDelay.visible ? Math.ceil(groupDelay.implicitWidth) : 0) - (groupDelay.visible ? 4 : 3) * spacing - (groupTile.visible ? groupTile.implicitWidth + 6 : 0))

                anchors.fill: parent
                visible: row.kind === "group"
                spacing: 10

                Icon {
                    id: chevron

                    name: "chevronDown"
                    size: 13
                    color: Theme.textTertiary
                    rotation: row.expanded ? 0 : -90
                }

                UiText {
                    id: groupName

                    Layout.preferredWidth: Math.min(Math.ceil(implicitWidth), Math.max(Math.min(Math.ceil(implicitWidth), Theme.nameMinWidth), groupLine.room - Math.ceil(groupNode.implicitWidth)), groupLine.room)
                    text: row.label
                    role: Theme.type.bodyMdStrong
                    elide: Text.ElideRight
                }

                Item {
                    Layout.fillWidth: true
                }

                RowLayout {
                    spacing: 6

                    RegionTile {
                        id: groupTile

                        flags: panel.flags
                        code: row.kind === "group" ? row.region : ""
                    }

                    UiText {
                        id: groupNode

                        Layout.preferredWidth: Math.max(0, Math.min(Math.ceil(implicitWidth), groupLine.room - groupName.Layout.preferredWidth))
                        text: row.detail
                        role: Theme.type.bodySm
                        color: Theme.textSecondary
                        elide: Text.ElideRight
                    }
                }

                UiText {
                    id: groupDelay

                    visible: row.delay !== ""
                    text: row.delay
                    role: Theme.type.labelSm
                    tabular: true
                    color: Status.latencyColor(row.level)
                }
            }

            // A group's automatic member: on, the core picks the node.
            RowLayout {
                id: autoLine

                anchors.fill: parent
                visible: row.kind === "auto"
                spacing: 10

                // As tall as the two lines beside it.
                Rectangle {
                    objectName: "autoMark"
                    implicitWidth: Theme.markSize
                    implicitHeight: Theme.markSize
                    radius: Theme.radiusMd
                    color: Theme.primary

                    Icon {
                        anchors.centerIn: parent
                        name: "bolt"
                        size: 18
                        color: Theme.textOnPrimary
                    }
                }

                ColumnLayout {
                    objectName: "autoLines"
                    Layout.fillWidth: true
                    spacing: 0

                    UiText {
                        Layout.fillWidth: true
                        text: row.label
                        role: Theme.type.bodyMdStrong
                        elide: Text.ElideRight
                    }

                    UiText {
                        Layout.fillWidth: true
                        text: row.detail
                        role: Theme.type.caption
                        color: Theme.textSecondary
                        elide: Text.ElideRight
                    }
                }

                // The row is the switch's one tab stop; the switch only shows its state.
                AppSwitch {
                    value: row.selected
                    enabled: row.selectable
                    focusPolicy: Qt.NoFocus
                    Accessible.ignored: true
                    onRequested: on => panel.proxies.setAuto(row.group, on)
                }
            }

            // A region: its flag, name and node count, and its lowest latency.
            RowLayout {
                anchors.fill: parent
                visible: row.kind === "region"
                spacing: 10

                Icon {
                    name: "chevronDown"
                    size: 13
                    color: Theme.textTertiary
                    rotation: row.expanded ? 0 : -90
                }

                RegionTile {
                    flags: panel.flags
                    code: row.kind === "region" ? row.region : ""
                }

                UiText {
                    text: row.label
                    role: Theme.type.bodyMdStrong
                    elide: Text.ElideRight
                }

                UiText {
                    Layout.fillWidth: true
                    text: row.detail
                    role: Theme.type.caption
                    color: Theme.textSecondary
                    elide: Text.ElideRight
                }

                UiText {
                    visible: row.delay !== ""
                    text: row.delay
                    role: Theme.type.labelSm
                    tabular: true
                    color: Status.latencyColor(row.level)
                }
            }

            // A node or another member: the check of the chosen one, its name and protocol or
            // the node it uses, and its latency.
            RowLayout {
                anchors.fill: parent
                visible: row.member
                spacing: 10

                Item {
                    implicitWidth: 16
                    implicitHeight: 16

                    Icon {
                        anchors.centerIn: parent
                        visible: row.selected
                        name: "check"
                        size: 15
                        stroke: 2.4
                        color: Theme.accent
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0

                    UiText {
                        Layout.fillWidth: true
                        text: row.label
                        role: row.selected ? Theme.type.bodyMdStrong : Theme.type.bodyMdMedium
                        elide: Text.ElideRight
                    }

                    UiText {
                        Layout.fillWidth: true
                        visible: text !== ""
                        text: row.detail
                        role: Theme.type.caption
                        color: Theme.textSecondary
                        elide: Text.ElideRight
                    }
                }

                UiText {
                    visible: row.delay !== ""
                    text: row.delay
                    role: Theme.type.labelSm
                    tabular: true
                    color: Status.latencyColor(row.level)
                }
            }
        }

        background: Rectangle {
            radius: Theme.radiusRow
            color: {
                if (row.kind === "auto")
                    return Shade.press(Theme.surfaceSubtle, row.hovered && row.selectable ? 1 : 0)
                if (row.member && row.selected)
                    return Theme.surfaceSelected
                return row.hovered && (row.header || row.selectable) ? Theme.surfaceSubtle : "transparent"
            }

            // The groups' rows part the list into its groups.
            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                height: 1
                visible: row.kind === "group" && row.index > 0
                color: Theme.divider
            }

            FocusRing {
                targetRadius: Theme.radiusRow
                visible: row.visualFocus
            }
        }
    }
}
