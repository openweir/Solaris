pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import OpenWeir
import "../components"
import "home"

// The home (DESIGN.md "首页"): the server panel on the left, which follows the mode, the map
// on the right with the state's glow, the state and the exit at its top left, this period's
// usage at its top right, and the connection card floating at its foot. It fills the window
// and never scrolls; only the panel's list does.
Item {
    id: page

    required property OverviewViewModel overview
    required property ProxiesViewModel proxies
    required property FlagsViewModel flags
    required property ProfilesViewModel profiles
    required property RoutingViewModel routing
    readonly property alias connectionControl: card.connectButton
    readonly property string homeState: overview.homeState
    // The panel narrows before the map would be narrower than map-min-width.
    readonly property real panelWidth: Math.max(Theme.serverPanelMinWidth, Math.min(Theme.serverPanelWidth, width - Theme.mapMinWidth))

    RowLayout {
        anchors.fill: parent
        spacing: 0

        ServerPanel {
            id: panel

            Layout.fillHeight: true
            Layout.preferredWidth: page.panelWidth
            proxies: page.proxies
            flags: page.flags
            profiles: page.profiles
            routing: page.routing
            running: page.overview.connected
        }

        Item {
            id: mapArea

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true

            // What the glass on the map blurs.
            Item {
                id: mapBackdrop

                anchors.fill: parent

                WorldMap {
                    anchors.fill: parent
                    homeLon: page.overview.mapHome.lon
                    homeLat: page.overview.mapHome.lat
                    markVisible: page.overview.exitRegion !== ""
                    markColor: Status.stateColor(page.homeState)
                    places: page.proxies.mapPlaces
                    spots: page.proxies.mapSpots
                }

                // The state's glow, the only gradient in the app (DESIGN.md "状态光带").
                Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    height: Theme.glowHeight
                    gradient: Gradient {
                        GradientStop {
                            position: 0
                            color: Qt.alpha(Status.stateColor(page.homeState), Theme.glowOpacity)
                        }
                        GradientStop {
                            position: 1
                            color: Qt.alpha(Status.stateColor(page.homeState), 0)
                        }
                    }
                }
            }

            // The state, where traffic goes, and how long and how fast; its empty parts move
            // the window, as the title band does.
            TitleBandArea {
                anchors.left: parent.left
                anchors.right: usage.left
                anchors.top: parent.top
                height: Theme.titlebarHeight
            }

            ColumnLayout {
                id: status

                objectName: "homeStatus"
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.right: usage.visible ? usage.left : parent.right
                anchors.leftMargin: Theme.space6
                anchors.topMargin: 22
                anchors.rightMargin: Theme.space4
                spacing: 6
                Accessible.role: Accessible.StatusBar
                Accessible.name: ScreenReader.join([title.text, detail.text])

                RowLayout {
                    spacing: 10

                    Icon {
                        name: page.homeState === "protected" ? "shieldCheck" : page.homeState === "unprotected" || page.homeState === "failed" ? "shieldOff" : "shieldDash"
                        size: 26
                        stroke: 2
                        color: Status.stateTextColor(page.homeState)
                    }

                    UiText {
                        id: title

                        text: page.overview.homeTitle
                        role: Theme.type.display
                        color: Status.stateTextColor(page.homeState)
                        Accessible.role: Accessible.Heading
                        Accessible.name: text
                    }
                }

                AccessibleText {
                    id: detail

                    Layout.fillWidth: true
                    visible: text !== ""
                    text: page.overview.homeDetail
                    tabular: true
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }

                RowLayout {
                    visible: page.overview.connected
                    spacing: 14

                    UiText {
                        text: page.overview.uptime
                        role: Theme.type.bodySm
                        color: Theme.textOnMap
                        tabular: true
                    }

                    UiText {
                        text: "↓ " + page.overview.downRate
                        role: Theme.type.bodySm
                        color: Theme.textOnMap
                        tabular: true
                    }

                    UiText {
                        text: "↑ " + page.overview.upRate
                        role: Theme.type.bodySm
                        color: Theme.textOnMap
                        tabular: true
                    }
                }
            }

            // This period's usage of the subscription in use, on glass.
            Item {
                id: usage

                anchors.right: parent.right
                anchors.top: parent.top
                anchors.rightMargin: 18
                anchors.topMargin: 22
                visible: page.profiles.activeUsage !== "" && page.profiles.activeUsedFraction >= 0
                width: Theme.usageCardWidth
                implicitHeight: usageColumn.implicitHeight + 18
                Accessible.role: Accessible.Grouping
                Accessible.name: qsTr("本期流量")

                OverlayShadow {
                    anchors.fill: parent
                    radius: Theme.radiusLg
                    blur: Theme.glassShadowBlur
                    offsetY: Theme.glassShadowY
                    color: Theme.shadowGlass
                }

                Glass {
                    anchors.fill: parent
                    backdrop: mapBackdrop
                    radius: Theme.radiusLg
                }

                ColumnLayout {
                    id: usageColumn

                    anchors.fill: parent
                    anchors.leftMargin: Theme.space3
                    anchors.rightMargin: Theme.space3
                    anchors.topMargin: 9
                    anchors.bottomMargin: 9
                    spacing: 6

                    RowLayout {
                        Layout.fillWidth: true

                        UiText {
                            text: qsTr("本期流量")
                            role: Theme.type.bodySm
                            color: Theme.textOnGlass
                        }

                        UiText {
                            Layout.fillWidth: true
                            horizontalAlignment: Text.AlignRight
                            text: page.profiles.activeUsage
                            role: Theme.type.labelSm
                            tabular: true
                            elide: Text.ElideLeft
                        }
                    }

                    UsageBar {
                        Layout.fillWidth: true
                        implicitHeight: 4
                        fraction: page.profiles.activeUsedFraction
                        color: Theme.glassFill
                        Accessible.name: qsTr("本期流量 %1").arg(page.profiles.activeUsage)
                    }
                }
            }

            ConnectionCard {
                id: card

                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 22
                width: Math.min(Theme.connectionCardWidth, parent.width - 2 * Theme.space6)
                overview: page.overview
                profiles: page.profiles
                backdrop: mapBackdrop
                onTakeOverRequested: takeOverDialog.show(card.connectButton)
            }
        }
    }

    // An administrator may stop another user's tunnel and use it instead (D5b).
    ConfirmDialog {
        id: takeOverDialog

        title: qsTr("接管其他用户的隧道？")
        message: qsTr("另一位用户的连接会断开，隧道改由你使用。需要管理员权限。")
        confirmText: qsTr("接管")
        destructive: true
        onAccepted: page.overview.takeOver()
    }
}
