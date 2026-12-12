from dataclasses import replace
from typing import Any, cast

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import (
    QAccessible,
    QAccessibleActionInterface,
    QAccessibleInterface,
    QFocusEvent,
    QGuiApplication,
)
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from openweir.host.base import ProxyGroup, Rule
from openweir.models.plans import default_plan
from openweir.models.routing import PlanRule
from tests.support.window import Loaded, accessible, find_all, kind


def top(item: QQuickItem) -> float:
    return item.mapToScene(QPointF()).y()


def offset(view: QQuickItem) -> float:
    return view.property("contentY") - view.property("originY")


@pytest.mark.parametrize("narrow", [False, True], ids=["default", "minimum"])
def test_profile_groups_and_rules_scroll_independently(
    qtbot: QtBot, loaded: Loaded, monkeypatch: pytest.MonkeyPatch, narrow: bool
) -> None:
    groups = [ProxyGroup(f"Group {i}", "Selector", "DIRECT", ()) for i in range(40)]
    rules = [Rule("DOMAIN", f"rule-{i:03d}.example", "DIRECT", "") for i in range(500)]
    models = loaded.view_models

    async def list_groups() -> list[ProxyGroup]:
        return groups

    async def list_rules() -> list[Rule]:
        return rules

    monkeypatch.setattr(models.host, "list_groups", list_groups)
    monkeypatch.setattr(models.host, "list_rules", list_rules)
    if narrow:
        loaded.window.setWidth(loaded.window.minimumWidth())
        loaded.window.setHeight(loaded.window.minimumHeight())
    qtbot.waitUntil(lambda: models.overview.property("connected"))
    models.shell.setPage("routing")
    qtbot.waitUntil(lambda: models.routing._profile_routes.property("running"))

    page = loaded.item(lambda item: kind(item) == "RoutingPage")
    group_list, rule_list = find_all(page, lambda item: kind(item) == "QQuickListView")
    qtbot.waitUntil(lambda: rule_list.property("count") == len(rules))
    qtbot.wait(50)
    search = loaded.item(lambda item: kind(item) == "SearchField")
    header = loaded.item(lambda item: item.property("text") == "匹配")
    assert loaded.on_screen(search)
    assert loaded.on_screen(header)
    # Side by side down to the narrowest window, which the rail leaves room for.
    assert top(group_list) + group_list.height() == pytest.approx(
        top(rule_list) + rule_list.height()
    )
    assert (
        group_list.mapToScene(QPointF(group_list.width(), 0)).x()
        < rule_list.mapToScene(QPointF()).x()
    )
    assert 0 < len(find_all(rule_list, lambda item: bool(item.property("match")))) < 40

    fixed = (top(search), top(header))
    loaded.wheel(qtbot, rule_list, 10)
    qtbot.waitUntil(lambda: not rule_list.property("moving"))
    assert offset(rule_list) > 0
    assert offset(group_list) == 0
    assert (top(search), top(header)) == fixed

    rule_offset = offset(rule_list)
    loaded.wheel(qtbot, group_list, 10)
    qtbot.waitUntil(lambda: not group_list.property("moving"))
    group_offset = offset(group_list)
    assert group_offset > 0
    assert offset(rule_list) == rule_offset
    assert (top(search), top(header)) == fixed

    table = rule_list.parentItem()
    assert table is not None
    assert table.activeFocusOnTab()
    table.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_PageDown)
    assert offset(rule_list) > rule_offset
    assert offset(group_list) == group_offset
    # Home and End go to the first and the last rule (DESIGN.md "只读规则表").
    loaded.key(qtbot, Qt.Key.Key_End)
    assert rule_list.property("atYEnd")
    assert find_all(rule_list, lambda item: item.property("match") == "DOMAIN,rule-499.example")
    loaded.key(qtbot, Qt.Key.Key_Home)
    assert offset(rule_list) == 0
    assert offset(group_list) == group_offset
    loaded.key(qtbot, Qt.Key.Key_PageDown)

    search.forceActiveFocus()
    loaded.type(qtbot, "rule-499")
    qtbot.waitUntil(lambda: rule_list.property("count") == 1)
    assert offset(rule_list) == 0
    assert offset(group_list) == group_offset
    loaded.type(qtbot, "-no-match")
    qtbot.waitUntil(lambda: rule_list.property("count") == 0)
    assert loaded.on_screen(loaded.item(lambda item: item.property("text") == "没有匹配的规则"))
    assert (top(search), top(header)) == fixed
    assert loaded.warnings == []


def test_reselecting_my_plan_cancels_automatic_recovery(qtbot: QtBot, loaded: Loaded) -> None:
    models = loaded.view_models
    qtbot.waitUntil(lambda: models.overview.property("connected"))
    done: list[bool] = []

    async def remove_all() -> bool:
        for profile in models.library.snapshot().profiles:
            await models.library.profiles.remove(profile.id)
        return True

    models.runner.submit(remove_all(), done.append)
    qtbot.waitUntil(lambda: bool(done))
    assert models.library.routing_snapshot().state.resume_profile
    models.routing.reload()
    models.shell.setPage("routing")
    qtbot.waitUntil(lambda: models.routing.property("mode") == "plan")
    control = loaded.item(lambda item: kind(item) == "SegmentedControl")
    (selected,) = find_all(control, lambda item: item.property("selected") is True)
    point = selected.mapToScene(QPointF(selected.width() / 2, selected.height() / 2)).toPoint()
    qtbot.mouseClick(loaded.window, Qt.MouseButton.LeftButton, pos=point)
    qtbot.waitUntil(lambda: not models.library.routing_snapshot().state.resume_profile)
    assert models.routing.property("mode") == "plan"
    assert not loaded.warnings


@pytest.mark.usefixtures("screen_reader")
def test_a_plan_of_hundreds_of_rules_makes_only_the_rows_near_the_view(
    qtbot: QtBot, loaded: Loaded
) -> None:
    """Converted from a large subscription, a plan has hundreds of rules; made all at once,
    their rows held the GUI thread for seconds on a slow machine."""
    models = loaded.view_models
    rules = tuple(
        PlanRule(f"r{n}", "domain", {"items": [f"site{n}.example"]}, "DIRECT") for n in range(400)
    )
    plan = replace(default_plan(name="大方案"), rules=rules)
    done: list[object] = []
    models.runner.submit(models.library.plans.put_plan(plan), done.append)
    qtbot.waitUntil(lambda: bool(done))
    models.routing.reload()
    models.shell.setPage("routing")
    with qtbot.waitSignal(models.routing.routingChanged):
        models.routing.setMode("plan")
    rows = models.routing.plan_rules()
    qtbot.waitUntil(lambda: len(rows.property("rows").rows) == len(rules))
    qtbot.wait(50)
    page = loaded.item(lambda item: kind(item) == "RoutingPage")

    def made() -> dict[str, QQuickItem]:
        """The rows' name buttons, by what they tell screen readers of the rule."""
        found = find_all(page, lambda i: accessible(i).name.startswith("编辑「"))
        return {accessible(i).description: i for i in found}

    shown = made()
    assert 0 < len(shown) < 100
    first = shown["site0.example。目标 直连"]
    assert loaded.on_screen(first)
    # The arrows go from row to row, and the page follows.
    first.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    for _ in range(30):
        loaded.key(qtbot, Qt.Key.Key_Down, wait=10)
    focused = loaded.focused()
    assert accessible(focused).description == "site30.example。目标 直连"
    qtbot.waitUntil(lambda: loaded.on_screen(focused))
    # Scrolled to the end, the last rows are made in their place, and only those.
    view = page.property("contentItem")
    view.setProperty("contentY", view.property("contentHeight") - view.height())
    qtbot.wait(50)
    shown = made()
    assert len(shown) < 100
    assert loaded.on_screen(shown["site399.example。目标 直连"])
    assert "site0.example。目标 直连" not in shown
    assert loaded.warnings == []


def big_plan(qtbot: QtBot, loaded: Loaded) -> QQuickItem:
    """The routing page showing a plan of 400 rules, at its top."""
    models = loaded.view_models
    rules = tuple(
        PlanRule(f"r{n}", "domain", {"items": [f"site{n}.example"]}, "DIRECT") for n in range(400)
    )
    done: list[object] = []
    models.runner.submit(
        models.library.plans.put_plan(replace(default_plan(name="大方案"), rules=rules)),
        done.append,
    )
    qtbot.waitUntil(lambda: bool(done))
    models.routing.reload()
    models.shell.setPage("routing")
    with qtbot.waitSignal(models.routing.routingChanged):
        models.routing.setMode("plan")
    rows = models.routing.plan_rules()
    qtbot.waitUntil(lambda: len(rows.property("rows").rows) == len(rules))
    qtbot.wait(50)
    return loaded.item(lambda item: kind(item) == "RoutingPage")


def rule_rows(page: QQuickItem) -> dict[str, QQuickItem]:
    """The rows by the rules they show, made or not."""
    return {row.property("ruleId"): row for row in find_all(page, lambda i: kind(i) == "RuleRow")}


def name_of(row: QQuickItem) -> QQuickItem | None:
    return row.property("nameButton")


def scroll_to_end(qtbot: QtBot, page: QQuickItem) -> None:
    view = page.property("contentItem")
    view.setProperty("contentY", view.property("contentHeight") - view.height())
    qtbot.wait(50)


@pytest.mark.usefixtures("screen_reader")
def test_rules_added_to_a_plan_on_screen_make_only_the_rows_near_the_view(
    qtbot: QtBot, loaded: Loaded
) -> None:
    models = loaded.view_models
    models.shell.setPage("routing")
    with qtbot.waitSignal(models.routing.routingChanged):
        models.routing.setMode("plan")
    qtbot.wait(50)
    page = loaded.item(lambda item: kind(item) == "RoutingPage")
    (repeater,) = [
        item
        for item in find_all(page, lambda i: kind(i) == "QQuickRepeater")
        if kind(item.parentItem()) == "QQuickColumn"
    ]
    made_as_added: list[bool] = []
    cast(Any, repeater).itemAdded.connect(
        lambda _index, row: made_as_added.append(name_of(row) is not None)
    )
    rules = tuple(
        PlanRule(f"r{n}", "domain", {"items": [f"site{n}.example"]}, "DIRECT") for n in range(400)
    )
    done: list[object] = []
    shown = models.routing.plan()
    assert shown is not None
    plan = replace(shown, rules=rules)
    models.runner.submit(models.library.plans.put_plan(plan), done.append)
    qtbot.waitUntil(lambda: bool(done))
    models.routing.reload()
    qtbot.waitUntil(lambda: len(made_as_added) == len(rules))
    assert 0 < sum(made_as_added) < 100
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_a_rule_dragged_while_the_page_scrolls_far_drops_there(
    qtbot: QtBot, loaded: Loaded
) -> None:
    """The wheel scrolls the page while the mouse holds a rule: the only way to drag it far."""
    page = big_plan(qtbot, loaded)
    row = rule_rows(page)["r0"]
    (grip,) = find_all(row, lambda i: i.property("name") == "grip")
    point = grip.mapToScene(QPointF(grip.width() / 2, grip.height() / 2)).toPoint()
    no = Qt.KeyboardModifier.NoModifier
    QTest.mousePress(loaded.window, Qt.MouseButton.LeftButton, no, point)
    QTest.mouseMove(loaded.window, point + QPoint(0, 30))
    view = page.property("contentItem")
    view.setProperty("contentY", view.property("contentY") + 200 * row.height())
    qtbot.wait(50)
    QTest.mouseMove(loaded.window, point + QPoint(0, 40))
    QTest.mouseRelease(loaded.window, Qt.MouseButton.LeftButton, no, point + QPoint(0, 40))
    qtbot.wait(50)
    order = [rule.id for rule in loaded.view_models.routing.plan_rules().property("rows").rows]
    assert order.index("r0") > 150
    assert all(row.opacity() == 1 for row in rule_rows(page).values())
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_a_rule_scrolled_away_keeps_the_focus_while_the_window_is_in_the_background(
    qtbot: QtBot, loaded: Loaded
) -> None:
    page = big_plan(qtbot, loaded)
    first = name_of(rule_rows(page)["r0"])
    assert first is not None
    first.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    scroll_to_end(qtbot, page)
    window = loaded.window
    reason = Qt.FocusReason.ActiveWindowFocusReason
    QGuiApplication.sendEvent(window, QFocusEvent(QEvent.Type.FocusOut, reason))
    qtbot.wait(50)
    QGuiApplication.sendEvent(window, QFocusEvent(QEvent.Type.FocusIn, reason))
    qtbot.wait(50)
    assert loaded.focused() is name_of(rule_rows(page)["r0"])


@pytest.mark.usefixtures("screen_reader")
def test_the_arrows_reach_a_rule_whose_row_is_not_made(qtbot: QtBot, loaded: Loaded) -> None:
    page = big_plan(qtbot, loaded)
    first = name_of(rule_rows(page)["r0"])
    assert first is not None
    first.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    scroll_to_end(qtbot, page)
    assert name_of(rule_rows(page)["r1"]) is None
    loaded.key(qtbot, Qt.Key.Key_Down, wait=50)
    assert loaded.focused() is name_of(rule_rows(page)["r1"])
    qtbot.waitUntil(lambda: loaded.on_screen(loaded.focused()))
    assert loaded.warnings == []


def menu_item(loaded: Loaded, text: str) -> QQuickItem:
    (item,) = loaded.overlay_items(
        lambda i: kind(i) == "AppMenuItem" and i.property("text") == text
    )
    return item


@pytest.mark.usefixtures("screen_reader")
def test_the_menu_moves_a_rule_scrolled_away_and_the_focus_goes_with_it(
    qtbot: QtBot, loaded: Loaded
) -> None:
    page = big_plan(qtbot, loaded)
    more = rule_rows(page)["r0"].property("moreButton")
    more.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    scroll_to_end(qtbot, page)
    loaded.key(qtbot, Qt.Key.Key_Space, wait=250)
    loaded.click(qtbot, menu_item(loaded, "下移"))
    qtbot.waitUntil(lambda: not loaded.overlay_items(lambda i: kind(i) == "AppMenuItem"))
    qtbot.wait(50)
    order = [rule.id for rule in loaded.view_models.routing.plan_rules().property("rows").rows]
    assert order[:2] == ["r1", "r0"]
    assert loaded.focused() is rule_rows(page)["r0"].property("moreButton")
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_the_menu_removes_a_rule_scrolled_away_and_the_next_takes_the_focus(
    qtbot: QtBot, loaded: Loaded
) -> None:
    page = big_plan(qtbot, loaded)
    more = rule_rows(page)["r0"].property("moreButton")
    more.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    scroll_to_end(qtbot, page)
    loaded.key(qtbot, Qt.Key.Key_Space, wait=250)
    loaded.click(qtbot, menu_item(loaded, "删除"))
    qtbot.waitUntil(lambda: not loaded.overlay_items(lambda i: kind(i) == "AppMenuItem"))
    qtbot.wait(50)
    assert "r0" not in rule_rows(page)
    assert loaded.focused() is name_of(rule_rows(page)["r1"])
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_a_screen_reader_finds_every_rule_and_can_go_to_one_far_off(
    qtbot: QtBot, loaded: Loaded
) -> None:
    page = big_plan(qtbot, loaded)
    (rule_list,) = find_all(page, lambda i: kind(i) == "RuleList")
    # Only what the screen reader is told is kept: an interface Qt deletes while Python
    # still holds it leaves PySide a wrapper that a later item at its address comes back as.
    told: dict[str, QAccessible.Role] = {}

    def walk(node: QAccessibleInterface) -> None:
        for index in range(node.childCount()):
            child = node.child(index)
            if child is None:
                continue
            description = child.text(QAccessible.Text.Description)
            if description.endswith("。目标 直连"):
                told[description] = child.role()
            else:
                walk(child)

    walk(QAccessible.queryAccessibleInterface(rule_list))
    assert len(told) == 400
    assert told["site399.example。目标 直连"] == QAccessible.Role.ListItem
    far = QAccessible.queryAccessibleInterface(rule_rows(page)["r399"])
    actions = far.actionInterface()
    assert actions is not None
    actions.doAction(QAccessibleActionInterface.pressAction())
    del far, actions
    qtbot.wait(50)
    assert loaded.focused() is name_of(rule_rows(page)["r399"])
    qtbot.waitUntil(lambda: loaded.on_screen(loaded.focused()))
    assert loaded.warnings == []


def test_the_groups_tab_has_two_columns_with_rows_of_two_lines(
    qtbot: QtBot, loaded: Loaded
) -> None:
    """As the boards draw it (docs/routing.md §4.3): built-in and region groups on the left,
    custom groups, mesh networks and chained exits on the right; a row with a caption is 8px
    above and below its two lines."""
    models = loaded.view_models
    qtbot.waitUntil(lambda: models.overview.property("connected"))
    models.shell.setPage("routing")
    with qtbot.waitSignal(models.routing.routingChanged):
        models.routing.setMode("plan")
    page = loaded.item(lambda i: i.metaObject().className().startswith("RoutingPage"))
    page.setProperty("tab", "groups")
    qtbot.wait(100)
    section = loaded.item(lambda i: kind(i) == "GroupsSection")
    assert section.property("columns") == 2

    def column(title: str) -> float:
        (label,) = [
            i
            for i in find_all(section, lambda i: kind(i) == "SectionLabel")
            if i.property("text") == title and i.isVisible()
        ]
        return label.mapToScene(QPointF()).x()

    left, right = column("内置"), column("自建")
    assert column("地区") == left
    assert right > left + section.width() / 3
    assert column("链式出口") == right
    rows = [
        r
        for r in find_all(section, lambda i: kind(i) == "GroupRow" and i.isVisible())
        if any(
            kind(t) == "UiText" and t.property("text") == "节点选择"
            for t in find_all(r, lambda _: True)
        )
    ]
    assert rows
    assert rows[0].height() >= 48  # DESIGN.md row-double
    assert not loaded.warnings
