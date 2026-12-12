pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Templates as T
import OpenWeir
import "../components"

// The 账号 page (DESIGN.md "账号页", docs/accounts.md §7.4): a section for each provider account,
// read-only but for 自动续费, with its subscriptions and their menus; then 添加服务商, which
// opens the sign-in steps in place. With no account, the steps are all the page shows. What
// buys or changes an account is an external-link button: it opens the provider's user center
// in the browser, and the account syncs as the window comes back.
ScrollView {
    id: page

    required property AccountViewModel account
    required property ProviderSignInViewModel signIn
    required property ProfilesViewModel profiles
    readonly property bool stepsShown: signIn.active || (account.loaded && !account.hasAccounts)
    // What asked to sign out last (a section's more menu, or its 退出登录), which gets the
    // focus back when the confirmation closes.
    property Item signOutTrigger
    property int signOutFocusReason: Qt.OtherFocusReason
    // What the sign-in steps were opened from, a control of this page or the trigger of its
    // menu, which gets the focus back when they go; 添加服务商 when there is none.
    property Item stepsTrigger
    property int stepsFocusReason: Qt.OtherFocusReason
    // The menu whose item opened the steps, while it closes: it gives the focus back to its
    // trigger first, so the steps take it once it has gone.
    property AppMenu stepsMenu

    function toneColor(tone: string): color {
        return tone === "danger" ? Theme.dangerText : tone === "warning" ? Theme.warningText : Theme.textMuted
    }

    function requestSignOut(providerId: string, trigger: Item, reason: int) {
        signOutTrigger = trigger
        signOutFocusReason = reason
        page.account.requestSignOut(providerId)
    }

    // The steps start, or take another address, asked from `focused`.
    function openSteps(focused: Item) {
        const menu = (focused as T.MenuItem)?.menu as AppMenu
        const from = menu?.trigger ?? focused
        stepsTrigger = Focus.within(from, page) ? from : null
        stepsFocusReason = menu?.trigger ? menu.triggerFocusReason : Focus.reasonAfter(from)
        stepsMenu = menu?.visible ? menu : null
        steps.open()
    }

    // 添加服务商: the steps, under the sections.
    function addProvider() {
        page.signIn.start()
        openSteps(addButton)
    }

    // A section went, such as one signed out of: the focus it held moves to the next
    // section's more button, else the one before, else to the sign-in steps that show when no
    // account is left. A confirmation still closing hands its focus there instead.
    function sectionRemoved(index: int, section: Item) {
        const focused = page.Window.activeFocusItem
        // A confirmation may have closed onto its trigger while it was off (busy), which
        // takes the focus once it is on again.
        const held = Focus.within(focused, section) || Focus.within(signOutDialog.pendingReturn, section)
        if (!held && !signOutDialog.visible && !subscriptionDialogs.returnsInto(section))
            return
        const reason = Focus.reasonAfter(focused)
        Qt.callLater(() => {
            const next = sections.count > 0 ? (sections.itemAt(Math.min(index, sections.count - 1)) as AccountSection).moreButton : null
            // The steps hand it on to their step's control once it is there: the list may come
            // or fail meanwhile.
            const target = next ?? steps
            if (signOutDialog.visible)
                signOutDialog.returnFocusTo = target
            else if (subscriptionDialogs.handFocus(target))
                return
            else if (next)
                next.forceActiveFocus(reason)
            else
                steps.focusStep()
        })
    }

    contentWidth: availableWidth
    clip: true
    Component.onCompleted: {
        if (signIn.active)
            steps.open()
    }

    ScrollToFocus {
        flickable: page.contentItem as Flickable
    }

    Connections {
        target: page.account

        function onSignOutRequested() {
            signOutDialog.showFor(page.signOutTrigger, page.signOutFocusReason)
        }
    }

    Connections {
        target: page.stepsMenu

        function onClosed() {
            page.stepsMenu = null
            steps.focusStep()
        }
    }

    Connections {
        target: page.signIn

        // 重新登录… or an openweir://provider link: the shell shows this page; the steps take
        // the address and the focus.
        function onOpenRequested() {
            page.openSteps(page.Window.activeFocusItem)
        }

        // The steps went with the focus in them: it goes back to what opened them, else to
        // 添加服务商, or, with no account, to the first step, which stays.
        function onCloseRequested() {
            if (!Focus.within(page.Window.activeFocusItem, steps))
                return
            Qt.callLater(() => {
                const from = page.stepsTrigger
                if (from && from.visible && from.enabled)
                    from.forceActiveFocus(page.stepsFocusReason)
                else if (addButton.visible)
                    addButton.forceActiveFocus(page.stepsFocusReason)
                else
                    steps.open()
            })
        }
    }

    ColumnLayout {
        width: page.availableWidth
        spacing: Theme.space5

        PageHeader {
            Layout.fillWidth: true
            Layout.topMargin: Theme.titlebarPageTop
            Layout.leftMargin: Theme.pageX
            Layout.rightMargin: Theme.pageX
            title: qsTr("账号")
            detail: page.account.error !== "" ? page.account.error : page.account.loaded ? "" : qsTr("正在读取…")
            detailColor: page.account.error !== "" ? Theme.dangerText : Theme.textMuted
        }

        Repeater {
            id: sections

            model: page.account.accounts
            delegate: AccountSection {}
            onItemRemoved: (index, item) => page.sectionRemoved(index, item)
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Theme.pageX
            Layout.rightMargin: Theme.pageX
            Layout.bottomMargin: Theme.pageBottom
            spacing: Theme.space5

            // Another provider, or another account of one (DESIGN.md "账号页").
            AppButton {
                id: addButton

                visible: page.account.hasAccounts && !page.signIn.active
                text: qsTr("添加服务商")
                onClicked: page.addProvider()
            }

            ProviderSignInSteps {
                id: steps

                Layout.fillWidth: true
                Layout.maximumWidth: Theme.dialogWidthWide
                visible: page.stepsShown
                signIn: page.signIn
                cancellable: page.account.hasAccounts
            }
        }
    }

    // A provider account: its site, the account and how it stands, with 刷新, 在用户中心打开
    // and 退出登录 in its more menu; then its 当前订阅, its subscriptions and 账户与安全, in two
    // columns where they fit (DESIGN.md "分组").
    component AccountSection: ColumnLayout {
        id: section

        required property int index
        required property string providerId
        required property string siteName
        required property string status
        required property string statusTone
        required property bool needsSignIn
        required property string signInText
        required property bool signInDanger
        required property bool hasSubscriptions
        required property string currentName
        required property string currentStatus
        required property string currentTone
        required property string currentUsage
        required property bool currentHasQuota
        required property real currentUsedFraction
        required property string currentReset
        required property string currentExpiry
        required property string currentDevices
        required property bool autoRenew
        required property bool canSetAutoRenew
        required property string autoRenewError
        required property bool busy
        readonly property alias moreButton: moreButton

        Layout.fillWidth: true
        Layout.leftMargin: Theme.pageX
        Layout.rightMargin: Theme.pageX
        Layout.topMargin: index > 0 ? Theme.space3 : 0
        spacing: Theme.space3

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            UiText {
                Layout.fillWidth: true
                Layout.maximumWidth: Math.ceil(implicitWidth)
                leftPadding: 4
                text: section.siteName
                role: Theme.type.headline
                elide: Text.ElideRight
                Accessible.role: Accessible.Heading
                Accessible.name: text
            }

            AccessibleText {
                Layout.fillWidth: true
                text: section.status
                role: Theme.type.caption
                color: page.toneColor(section.statusTone)
                elide: Text.ElideRight
            }

            IconButton {
                id: moreButton

                small: true
                iconName: "more"
                accessibleName: qsTr("%1 的更多操作").arg(section.siteName)
                onClicked: accountMenu.openFor(section, moreButton)
            }
        }

        GridLayout {
            id: grid

            readonly property real columnWidth: (width - (columns - 1) * columnSpacing) / columns

            Layout.fillWidth: true
            columns: width >= 2 * Theme.groupColumnMin + Theme.space6 ? 2 : 1
            columnSpacing: Theme.space6
            rowSpacing: Theme.space5

            ColumnLayout {
                Layout.preferredWidth: grid.columnWidth
                Layout.alignment: Qt.AlignTop
                spacing: Theme.space2

                SectionLabel {
                    Layout.fillWidth: true
                    text: qsTr("当前订阅")
                }

                Group {
                    Layout.fillWidth: true

                    // Signed out: the last synced data stays, and the way back in comes
                    // first (DESIGN.md "账号页").
                    GroupRow {
                        visible: section.needsSignIn
                        divider: false

                        AccessibleText {
                            Layout.fillWidth: true
                            text: section.signInText
                            role: Theme.type.bodySm
                            color: section.signInDanger ? Theme.dangerText : Theme.warningText
                            wrapMode: Text.Wrap
                        }

                        AppButton {
                            text: qsTr("重新登录…")
                            variant: "compact"
                            onClicked: page.account.signInAgain(section.providerId)
                        }
                    }

                    GroupRow {
                        visible: !section.hasSubscriptions
                        divider: section.needsSignIn

                        AccessibleText {
                            Layout.fillWidth: true
                            text: qsTr("这个账户还没有订阅")
                            role: Theme.type.bodySm
                            color: Theme.textMuted
                            wrapMode: Text.Wrap
                        }

                        ExternalButton {
                            text: qsTr("选购套餐")
                            variant: "compact"
                            onClicked: page.account.openPlans(section.providerId)
                        }
                    }

                    // The plan and how it stands.
                    GroupRow {
                        visible: section.hasSubscriptions
                        divider: section.needsSignIn

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0

                            AccessibleText {
                                Layout.fillWidth: true
                                text: section.currentName
                                role: Theme.type.bodyMdStrong
                                elide: Text.ElideRight
                            }

                            AccessibleText {
                                Layout.fillWidth: true
                                text: section.currentStatus
                                role: Theme.type.caption
                                color: page.toneColor(section.currentTone)
                                elide: Text.ElideRight
                            }
                        }
                    }

                    GroupRow {
                        visible: section.hasSubscriptions
                        rowHeight: 0
                        verticalPadding: Theme.space3

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space3

                                UiText {
                                    Layout.fillWidth: true
                                    text: qsTr("本期流量")
                                    role: Theme.type.bodyMdMedium
                                }

                                AccessibleText {
                                    text: section.currentUsage
                                    role: Theme.type.bodyMd
                                    tabular: true
                                    color: Theme.textSecondary
                                    Accessible.name: qsTr("%1：%2").arg(qsTr("本期流量")).arg(text)
                                }
                            }

                            UsageBar {
                                Layout.fillWidth: true
                                visible: section.currentHasQuota
                                fraction: section.currentUsedFraction
                            }
                        }
                    }

                    ValueRow {
                        visible: section.hasSubscriptions
                        label: qsTr("下次重置")
                        value: section.currentReset
                    }

                    ValueRow {
                        visible: section.hasSubscriptions
                        label: qsTr("到期")
                        value: section.currentExpiry
                    }

                    ValueRow {
                        visible: section.hasSubscriptions
                        label: qsTr("设备")
                        value: section.currentDevices
                    }

                    // The one thing the app changes in billing (D58): it takes effect at
                    // once, and goes back with the reason when the provider refuses.
                    GroupRow {
                        visible: section.hasSubscriptions

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0

                            UiText {
                                Layout.fillWidth: true
                                text: qsTr("自动续费")
                                role: Theme.type.bodyMdMedium
                            }

                            AccessibleText {
                                Layout.fillWidth: true
                                visible: text !== ""
                                text: section.autoRenewError
                                role: Theme.type.caption
                                color: Theme.dangerText
                                wrapMode: Text.Wrap
                            }
                        }

                        AppSwitch {
                            value: section.autoRenew
                            enabled: section.canSetAutoRenew
                            Accessible.name: qsTr("自动续费")
                            Accessible.description: section.autoRenewError
                            onRequested: on => page.account.setAutoRenew(section.providerId, on)
                        }
                    }

                    GroupRow {
                        visible: section.hasSubscriptions
                        rowHeight: Theme.rowSingle

                        ExternalButton {
                            text: qsTr("续费")
                            variant: "compact"
                            onClicked: page.account.renew(section.providerId)
                        }

                        ExternalButton {
                            Layout.leftMargin: -Theme.space1
                            text: qsTr("更换套餐")
                            variant: "compact"
                            onClicked: page.account.openPlans(section.providerId)
                        }

                        Item {
                            Layout.fillWidth: true
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.preferredWidth: grid.columnWidth
                Layout.alignment: Qt.AlignTop
                spacing: Theme.space5

                // Its subscriptions, with what can be done with each (DESIGN.md "服务商的订阅行").
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: subscriptionList.count > 0
                    spacing: Theme.space2

                    SectionLabel {
                        Layout.fillWidth: true
                        text: qsTr("此账户的订阅（%1）").arg(subscriptionList.count)
                    }

                    SubscriptionList {
                        id: subscriptionList

                        Layout.fillWidth: true
                        profiles: page.profiles
                        dialogs: subscriptionDialogs
                        model: page.profiles.providerRows(section.providerId)
                        accessibleName: qsTr("此账户的订阅")
                        fallbackFocus: moreButton
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    SectionLabel {
                        Layout.fillWidth: true
                        text: qsTr("账户与安全")
                    }

                    Group {
                        Layout.fillWidth: true

                        // Nothing is bought in the app, as in the OpenWrt plugin: plans,
                        // top-ups and orders are in the user center.
                        GroupRow {
                            divider: false

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0

                                UiText {
                                    Layout.fillWidth: true
                                    text: qsTr("用户中心")
                                    role: Theme.type.bodyMdMedium
                                }

                                AccessibleText {
                                    Layout.fillWidth: true
                                    text: qsTr("购买套餐、充值和订单都在服务商的用户中心")
                                    role: Theme.type.caption
                                    color: Theme.textMuted
                                    wrapMode: Text.Wrap
                                }
                            }

                            ExternalButton {
                                text: qsTr("打开")
                                accessibleName: qsTr("打开用户中心")
                                variant: "compact"
                                onClicked: page.account.openUserCenter(section.providerId)
                            }
                        }

                        GroupRow {
                            rowHeight: Theme.rowSingle

                            ExternalButton {
                                text: qsTr("密码与两步验证")
                                variant: "compact"
                                onClicked: page.account.openSecurity(section.providerId)
                            }

                            ExternalButton {
                                Layout.leftMargin: -Theme.space1
                                text: qsTr("登录设备")
                                variant: "compact"
                                onClicked: page.account.openDevices(section.providerId)
                            }

                            Item {
                                Layout.fillWidth: true
                            }
                        }

                        // A single maintenance action, so a plain compact button rather than a
                        // more menu; it asks first (DESIGN.md "账号页").
                        GroupRow {

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0

                                UiText {
                                    Layout.fillWidth: true
                                    text: qsTr("退出登录")
                                    role: Theme.type.bodyMdMedium
                                }

                                AccessibleText {
                                    Layout.fillWidth: true
                                    text: qsTr("这个账户的订阅会从本机移除")
                                    role: Theme.type.caption
                                    color: Theme.textMuted
                                    wrapMode: Text.Wrap
                                }
                            }

                            AppButton {
                                id: signOutButton

                                enabled: !section.busy
                                text: qsTr("退出登录")
                                variant: "compact"
                                onClicked: page.requestSignOut(section.providerId, signOutButton, Focus.reasonAfter(signOutButton))
                            }
                        }
                    }
                }
            }
        }
    }

    AppMenu {
        id: accountMenu

        // The section the items act on, copied when the menu opens.
        property string providerId
        property bool busy

        function openFor(section: AccountSection, anchor: Item) {
            providerId = section.providerId
            busy = section.busy
            openBelow(anchor)
        }

        AppMenuItem {
            text: qsTr("刷新")
            enabled: !accountMenu.busy
            onTriggered: page.account.refresh(accountMenu.providerId)
        }

        // The menu says in words that it opens the browser, as items have no icons
        // (DESIGN.md "外链按钮").
        AppMenuItem {
            text: qsTr("在用户中心打开")
            onTriggered: page.account.openUserCenter(accountMenu.providerId)
        }

        // It asks first, so it has no "…" (DESIGN.md "菜单").
        AppMenuItem {
            text: qsTr("退出登录")
            separatorBefore: true
            destructive: true
            enabled: !accountMenu.busy
            onTriggered: page.requestSignOut(accountMenu.providerId, accountMenu.trigger, accountMenu.triggerFocusReason)
        }
    }

    SubscriptionDialogs {
        id: subscriptionDialogs

        profiles: page.profiles
        current: page.visible
    }

    ConfirmDialog {
        id: signOutDialog

        title: page.account.signOutTitle
        message: page.account.signOutText
        confirmText: qsTr("退出登录")
        destructive: true
        onAccepted: page.account.confirmSignOut()
        onRejected: page.account.cancelSignOut()
    }

    // A label and its value, such as 到期 and its date.
    component ValueRow: GroupRow {
        id: valueRow

        property string label
        property string value

        rowHeight: Theme.rowSingle

        UiText {
            Layout.fillWidth: true
            text: valueRow.label
            role: Theme.type.bodyMdMedium
        }

        AccessibleText {
            text: valueRow.value
            role: Theme.type.bodySm
            color: Theme.textSecondary
            Accessible.name: qsTr("%1：%2").arg(valueRow.label).arg(valueRow.value)
        }
    }
}
