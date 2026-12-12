pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import OpenWeir

// Subscriptions in a group, a row each (DESIGN.md "订阅行"), with what can be done with one in
// its more menu: the subscriptions page lists the external ones, the 账号 page each provider
// account's under it (DESIGN.md "服务商的订阅行"), whose menus have the account's items. The
// menu button is a row's Tab stop, and the arrows move between the rows' buttons. The dialogs
// the menu opens are the page's (SubscriptionDialogs), which outlive the list.
Group {
    id: list

    required property ProfilesViewModel profiles
    required property SubscriptionDialogs dialogs
    // ProfileRow items, as ProfilesViewModel's `external` or `providerRows(id)` gives them.
    required property var model
    property string accessibleName
    property string emptyText
    // Where the focus goes when the last row went, such as the page's 添加.
    property Item fallbackFocus
    readonly property int count: repeater.count
    // The profiles whose removal, or whose account's sign-out, was confirmed.
    property var removingIds: []

    // A removal ("remove") or a sign-out ("signOut") this list's menu asked for was confirmed:
    // its rows go.
    function confirmed(what: string) {
        removingIds = what === "remove" ? [profileMenu.profileId] : list.profiles.signOutProfiles
    }

    // Ask the page's dialogs for `what`, from the menu.
    function ask(what: string) {
        list.dialogs.ask(what, list, profileMenu.trigger, profileMenu.triggerFocusReason)
    }

    function rowAt(index: int): ProfileRow {
        return repeater.itemAt(Math.max(0, Math.min(index, repeater.count - 1))) as ProfileRow
    }

    // The row that takes the place of one at `index` that went: the first after it that
    // stays, else the last before it; null when none stays.
    function survivor(index: int): ProfileRow {
        for (let i = index; i < repeater.count; i++) {
            const row = repeater.itemAt(i) as ProfileRow
            if (!removingIds.includes(row.profileId))
                return row
        }
        for (let i = Math.min(index, repeater.count) - 1; i >= 0; i--) {
            const row = repeater.itemAt(i) as ProfileRow
            if (!removingIds.includes(row.profileId))
                return row
        }
        return null
    }

    // A removed row takes the focus with it, so the focus moves to the row that takes its
    // place, or the one above when it was the last; with no rows left, to `fallbackFocus`.
    // Signing out removes several rows at once: the focus skips those that go too. While the
    // confirmation is still closing, it hands its focus there instead.
    function rowRemoved(index: int, row: ProfileRow) {
        if (!removingIds.includes(row.profileId))
            return
        removingIds = removingIds.filter(id => id !== row.profileId)
        const next = survivor(index)?.moreButton ?? fallbackFocus
        if (!list.dialogs.handFocus(next) && next && row.moreButton.activeFocus)
            next.forceActiveFocus(Focus.reasonAfter(row.moreButton))
    }

    Accessible.role: Accessible.List
    Accessible.name: accessibleName

    Repeater {
        id: repeater

        model: list.model
        delegate: ProfileRow {}
        onItemRemoved: (index, item) => list.rowRemoved(index, item as ProfileRow)
    }

    GroupRow {
        divider: false
        visible: repeater.count === 0 && list.emptyText !== ""

        AccessibleText {
            Layout.fillWidth: true
            text: list.emptyText
            role: Theme.type.bodySm
            color: Theme.textSecondary
        }
    }

    // One subscription: its name and where it comes from, with its state in the caption
    // (docs/routing.md §4.2); its menu holds what can be done with it.
    component ProfileRow: Item {
        id: profileRow

        required property int index
        required property string profileId
        required property string name
        required property bool active
        required property string source
        required property string note
        required property string leftOut
        required property string usage
        required property bool hasQuota
        required property real usedFraction
        required property string expiry
        required property bool expired
        required property string updated
        required property bool updateFailed
        required property bool updating
        required property string refreshLabel
        required property bool isSubscription
        required property bool isFile
        required property bool canUpdate
        required property bool autoUpdate
        required property string autoUpdateLabel
        required property bool inPool
        required property bool hasRules
        required property bool canAutoUpdate
        required property bool isProvider
        required property string status
        required property bool statusDanger
        required property bool canRemove
        required property bool canRenew
        required property bool needsSignIn
        required property string providerName
        readonly property alias moreButton: moreButton
        // The caption as it reads: where it comes from, then its note and status.
        readonly property string caption: [source, note, status].filter(part => part !== "").join(qsTr(" · "))

        Layout.fillWidth: true
        implicitHeight: Math.max(Theme.rowDouble, content.implicitHeight + 2 * Theme.space2)
        Accessible.role: Accessible.ListItem
        Accessible.name: name
        Accessible.description: [caption, profileRow.usage !== "—" ? qsTr("用量 %1").arg(profileRow.usage) : "", profileRow.expiry !== "—" ? qsTr("到期 %1").arg(profileRow.expiry) : "", qsTr("更新 %1").arg(profileRow.updated)].filter(part => part !== "").join(qsTr("，"))
        // A right-click opens its menu at the pointer (DESIGN.md "右键菜单").
        ContextMenu.onRequested: position => profileMenu.openContext(profileRow.moreButton, profileRow, position)

        Rectangle {
            anchors.fill: parent
            topLeftRadius: profileRow.index === 0 ? Theme.radiusLg - 1 : 0
            topRightRadius: topLeftRadius
            bottomLeftRadius: profileRow.index === repeater.count - 1 ? Theme.radiusLg - 1 : 0
            bottomRightRadius: bottomLeftRadius
            color: hover.hovered ? Theme.surfaceSubtle : "transparent"

            Rectangle {
                visible: profileRow.index > 0
                x: 14
                width: parent.width - 28
                height: 1
                color: Theme.divider
            }
        }

        HoverHandler {
            id: hover
        }

        // Its name and state, the usage meter, then what it is: DESIGN.md "订阅行".
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 14
            anchors.rightMargin: 14
            spacing: 10

            ColumnLayout {
                id: content

                Layout.fillWidth: true
                spacing: 4

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    UiText {
                        Layout.fillWidth: true
                        Layout.maximumWidth: Math.ceil(implicitWidth)
                        text: profileRow.name
                        role: Theme.type.bodyMdMedium
                        elide: Text.ElideRight
                    }

                    Badge {
                        visible: profileRow.active
                        tone: "info"
                        text: qsTr("使用中")
                    }

                    Badge {
                        visible: profileRow.isFile
                        tone: "secondary"
                        text: qsTr("文件")
                    }

                    // What the account says of a provider's subscription (DESIGN.md "服务商的
                    // 订阅行"): danger when the provider stopped it.
                    Badge {
                        visible: profileRow.status !== ""
                        tone: profileRow.statusDanger ? "danger" : "warning"
                        text: profileRow.status
                    }

                    Badge {
                        visible: profileRow.updateFailed && profileRow.status === ""
                        tone: "warning"
                        text: qsTr("更新失败")
                    }

                    Item {
                        Layout.fillWidth: true
                    }
                }

                UsageBar {
                    Layout.fillWidth: true
                    Layout.topMargin: 2
                    visible: profileRow.hasQuota
                    fraction: profileRow.usedFraction
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 0

                    UiText {
                        Layout.fillWidth: true
                        // The expiry, or 已过期; when it was updated, unless it is updating, its
                        // update failed (the badge says so) or it has no config yet.
                        text: [profileRow.usage !== "—" ? profileRow.usage : "", profileRow.expiry === "—" || profileRow.expiry === "" ? "" : profileRow.expired ? profileRow.expiry : qsTr("%1 到期").arg(profileRow.expiry), profileRow.updating ? profileRow.updated : profileRow.updateFailed || profileRow.updated === "—" || profileRow.updated === "" ? "" : qsTr("%1更新").arg(profileRow.updated), profileRow.source, profileRow.note].filter(part => part !== "").join(qsTr(" · "))
                        role: Theme.type.caption
                        color: Theme.textSecondary
                        tabular: true
                        elide: Text.ElideRight
                    }

                    // What the core left out reading it (D54), in the warning colour.
                    UiText {
                        visible: profileRow.leftOut !== ""
                        text: qsTr(" · %1").arg(profileRow.leftOut)
                        role: Theme.type.caption
                        color: Theme.warningText
                    }
                }
            }

            IconButton {
                id: moreButton

                small: true
                iconName: "more"
                accessibleName: qsTr("%1 的更多操作").arg(profileRow.name)
                onClicked: profileMenu.openFor(profileRow, moreButton)
                Keys.onUpPressed: list.rowAt(profileRow.index - 1).moreButton.forceActiveFocus(Qt.TabFocusReason)
                Keys.onDownPressed: list.rowAt(profileRow.index + 1).moreButton.forceActiveFocus(Qt.TabFocusReason)
            }
        }
    }

    // A provider's subscription has the account's name, no link, and goes with the account,
    // so its menu has neither 编辑信息… nor 复制订阅链接 nor 删除, unless the account no
    // longer has it; it has the account's pages and sign-in instead (docs/accounts.md §7.2).
    AppMenu {
        id: profileMenu

        // What the items act on, copied when the menu opens: the row may go meanwhile.
        property string profileId
        property bool isSubscription
        property bool canUpdate
        property bool canAutoUpdate
        property bool updating
        property string refreshLabel
        property bool inPool
        property bool hasRules
        property string autoUpdateLabel
        property bool isProvider
        property bool canRemove
        property bool canRenew
        property bool needsSignIn
        property string providerName

        function openFor(row: ProfileRow, anchor: Item) {
            profileId = row.profileId
            isSubscription = row.isSubscription
            canUpdate = row.canUpdate
            canAutoUpdate = row.canAutoUpdate
            updating = row.updating
            refreshLabel = row.refreshLabel
            inPool = row.inPool
            hasRules = row.hasRules
            // Triggering toggles `checked` itself, so it is set here rather than bound.
            autoUpdateItem.checked = row.autoUpdate
            autoUpdateLabel = row.autoUpdateLabel
            isProvider = row.isProvider
            canRemove = row.canRemove
            canRenew = row.canRenew
            needsSignIn = row.needsSignIn
            providerName = row.providerName
            openBelow(anchor)
        }

        AppMenuItem {
            visible: !profileMenu.isProvider
            text: qsTr("编辑信息…")
            onTriggered: {
                list.ask("edit")
                list.profiles.editProfile(profileMenu.profileId)
            }
        }

        AppMenuItem {
            text: profileMenu.refreshLabel
            enabled: profileMenu.canUpdate && !profileMenu.updating
            onTriggered: list.profiles.updateProfile(profileMenu.profileId)
        }

        AppMenuItem {
            id: autoUpdateItem

            text: profileMenu.autoUpdateLabel
            checkable: true
            enabled: profileMenu.canAutoUpdate
            onTriggered: list.profiles.setAutoUpdate(profileMenu.profileId, checked)
        }

        AppMenuItem {
            visible: !profileMenu.isProvider
            text: qsTr("复制订阅链接")
            enabled: profileMenu.isSubscription
            onTriggered: list.profiles.copyLink(profileMenu.profileId)
        }

        AppMenuItem {
            text: qsTr("编辑覆写…")
            onTriggered: {
                list.ask("override")
                list.profiles.editOverride(profileMenu.profileId)
            }
        }

        // A link item: it goes to the routing page (DESIGN.md "链接型菜单项").
        AppMenuItem {
            text: qsTr("使用它的规则")
            enabled: profileMenu.hasRules
            onTriggered: list.profiles.useRules(profileMenu.profileId)
        }

        AppMenuItem {
            text: profileMenu.inPool ? qsTr("不加入节点池") : qsTr("加入节点池")
            onTriggered: list.profiles.setInPool(profileMenu.profileId, !profileMenu.inPool)
        }

        // The user center in the browser, where renewing happens (D58); the menu says so in
        // words, as items have no icons (DESIGN.md "外链按钮").
        AppMenuItem {
            id: renewItem

            visible: profileMenu.isProvider && profileMenu.canRenew
            separatorBefore: true
            text: qsTr("在网页上续费")
            onTriggered: list.profiles.renew(profileMenu.profileId)
        }

        // The sign-in steps, on the 账号 page, with the provider's address filled in.
        AppMenuItem {
            visible: profileMenu.isProvider && profileMenu.needsSignIn
            separatorBefore: !renewItem.visible
            text: qsTr("重新登录…")
            onTriggered: list.profiles.signInAgain(profileMenu.profileId)
        }

        AppMenuItem {
            id: removeItem

            visible: profileMenu.canRemove
            separatorBefore: true
            text: qsTr("删除")
            destructive: true
            onTriggered: {
                list.ask("remove")
                list.profiles.requestRemove(profileMenu.profileId)
            }
        }

        // It asks first, so it has no "…" (DESIGN.md "菜单"). It waits for the account to be
        // read, which names the site.
        AppMenuItem {
            visible: profileMenu.isProvider && profileMenu.providerName !== ""
            separatorBefore: !removeItem.visible
            text: qsTr("退出「%1」").arg(profileMenu.providerName)
            destructive: true
            onTriggered: {
                list.ask("signOut")
                list.profiles.requestSignOut(profileMenu.profileId)
            }
        }
    }
}
