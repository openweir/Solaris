pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import OpenWeir
import "../../components"

// The card floating on the map (DESIGN.md "连接卡片"), on glass as the router's map panel is:
// this connection's traffic, the mode, and one full-width button that connects, cancels or
// disconnects. The nodes are the server panel's; the exit is the state's, above. Connecting
// and disconnecting ask nothing: the change itself is the feedback.
Item {
    id: card

    required property OverviewViewModel overview
    // The subscription in use, whose provider may say it runs out or stopped.
    required property ProfilesViewModel profiles
    // What lies under the card, which its glass blurs.
    property Item backdrop
    readonly property alias connectButton: connect
    signal takeOverRequested

    implicitWidth: Theme.connectionCardWidth
    implicitHeight: column.implicitHeight + 2 * 14
    Accessible.role: Accessible.Grouping
    Accessible.name: qsTr("连接")

    OverlayShadow {
        anchors.fill: parent
        radius: Theme.radiusXl
        blur: Theme.glassShadowBlur
        offsetY: Theme.glassShadowY
        color: Theme.shadowGlass
    }

    Glass {
        anchors.fill: parent
        backdrop: card.backdrop
        radius: Theme.radiusXl
    }

    ColumnLayout {
        id: column

        anchors.fill: parent
        anchors.margins: 14
        spacing: Theme.space3

        // This connection's traffic: 本次 5.2 GB, then down and up.
        ColumnLayout {
            objectName: "sessionTraffic"
            Layout.fillWidth: true
            visible: card.overview.connected
            spacing: 1

            AccessibleText {
                Layout.fillWidth: true
                text: qsTr("本次 %1").arg(card.overview.sessionTotal)
                role: Theme.type.title
                tabular: true
                elide: Text.ElideRight
            }

            AccessibleText {
                Layout.fillWidth: true
                text: "↓ " + card.overview.downTotal + " · ↑ " + card.overview.upTotal
                role: Theme.type.caption
                color: Theme.textOnGlass
                tabular: true
                elide: Text.ElideRight
            }
        }

        // What stands in the way: the network extension to allow, or another user's tunnel.
        Banner {
            Layout.fillWidth: true
            visible: card.overview.extensionSetup !== "" || card.overview.canTakeOver
            tone: card.overview.extensionSetup !== "" ? "warning" : "neutral"
            title: card.overview.homeTitle
            text: card.overview.extensionSetup !== "" ? card.overview.connectionDetail : card.overview.statusDetail
            actionText: card.overview.extensionSetup !== "" ? qsTr("安装指引…") : qsTr("接管…")
            enabled: !card.overview.busy
            onActionTriggered: {
                if (card.overview.extensionSetup !== "")
                    card.overview.showExtensionSetup()
                else
                    card.takeOverRequested()
            }
        }

        // The provider's word on the subscription in use: it runs out or stopped. 续费 goes to
        // its account on the 账号 page; another subscription of the account is offered, never
        // switched to unasked (D57).
        Banner {
            Layout.fillWidth: true
            visible: card.profiles.activeNotice !== "" && !(card.overview.extensionSetup !== "" || card.overview.canTakeOver)
            tone: card.profiles.activeNoticeDanger ? "danger" : "warning"
            text: card.profiles.activeNotice
            actionText: card.profiles.suggestedName !== "" ? qsTr("改用「%1」").arg(card.profiles.suggestedName) : card.profiles.canRenewActive ? qsTr("续费") : ""
            onActionTriggered: {
                if (card.profiles.suggestedName !== "")
                    card.profiles.useSuggested()
                else
                    card.profiles.renewActive()
            }
        }

        SegmentedControl {
            Layout.fillWidth: true
            fill: true
            color: Theme.glassFill
            options: card.overview.modeOptions
            current: card.overview.mode
            accessibleName: qsTr("模式")
            enabled: card.overview.connected
            onPicked: value => card.overview.setMode(value)
        }

        // Quick connect while unprotected, cancel while connecting, disconnect while protected
        // (DESIGN.md "连接卡片"); screen readers hear the state with the action.
        AbstractButton {
            id: connect

            objectName: "connectButton"
            readonly property string homeState: card.overview.homeState
            readonly property bool primary: homeState === "unprotected" || homeState === "failed"

            Layout.fillWidth: true
            implicitHeight: Theme.controlXl
            enabled: card.overview.canToggleConnection
            opacity: enabled || homeState === "connecting" ? 1 : Theme.disabledOpacity
            // Connecting and disconnecting run to their end; coming back after sleep can be
            // called off, while it waits for the system or the network too.
            text: {
                if (card.overview.recovering)
                    return qsTr("取消")
                if (homeState === "connecting" && !enabled)
                    return card.overview.connectionOn ? qsTr("连接中…") : qsTr("正在断开…")
                if (homeState === "connecting")
                    return qsTr("取消")
                if (card.overview.connectionOn)
                    return qsTr("断开")
                return homeState === "failed" ? qsTr("重试") : qsTr("快速连接")
            }
            Accessible.role: Accessible.Button
            Accessible.name: {
                if (homeState === "connecting")
                    return qsTr("正在连接，%1，取消").arg(card.overview.exitPlace || card.overview.nodeName)
                if (homeState === "protected")
                    return qsTr("已连接，%1，断开").arg(card.overview.exitPlace || card.overview.nodeName)
                return text
            }
            onClicked: card.overview.toggleConnection()

            contentItem: RowLayout {
                spacing: Theme.space2

                Item {
                    Layout.fillWidth: true
                }

                BusyIndicator {
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                    visible: connect.homeState === "connecting"
                    running: visible && !Motion.reduced
                    palette.dark: Theme.text
                }

                Icon {
                    visible: connect.homeState !== "connecting"
                    name: "power"
                    size: 16
                    stroke: 2.2
                    color: connect.primary ? Theme.textOnPrimary : card.overview.connectionOn ? Theme.dangerText : Theme.text
                }

                UiText {
                    text: connect.text
                    role: Theme.type.headline
                    color: connect.primary ? Theme.textOnPrimary : card.overview.connectionOn ? Theme.dangerText : Theme.text
                }

                Item {
                    Layout.fillWidth: true
                }
            }

            background: Rectangle {
                radius: height / 2
                color: connect.primary
                    ? (connect.down ? Theme.primaryPressed : connect.hovered ? Theme.primaryHover : Theme.primary)
                    : Shade.press(Theme.glassFill, connect.down ? 2 : connect.hovered ? 1 : 0)

                Behavior on color {
                    ColorAnimation {
                        duration: Motion.reduced ? 0 : 300
                    }
                }

                FocusRing {
                    targetRadius: height / 2
                    visible: connect.visualFocus
                }
            }
        }
    }
}
