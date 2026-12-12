"""The home (DESIGN.md "首页"): the server panel follows the mode, the policy groups in 智能
each opening onto its nodes by region, GLOBAL's members in 全局, a note in 直连, and scrolls
alone; the regions show their flags once cached; the map rests on the exit and glides back
after a drag; the connection card holds the traffic, the mode and the button on glass; and
the page fills the window at every size without scrolling."""

from pathlib import Path

import pytest
from PySide6.QtCore import Q_ARG, Q_RETURN_ARG, QMetaObject, QPointF, Qt, QUrl
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from openweir.host.base import Proxy, ProxyGroup
from openweir.models.flags import VERSION
from openweir.viewmodels.proxies import ServerRow
from tests.support.window import Loaded, find, find_all, kind, texts

NODES = (
    Proxy("自动选择", "URLTest", 40),
    *(Proxy(f"香港 {n:02d}", "Vless", 30 + n) for n in range(1, 4)),
    *(Proxy(f"日本 东京 {n:02d}", "Hysteria2", 60 + n) for n in range(1, 3)),
    Proxy("🇺🇸 US 01", "Trojan", 0),
    Proxy("实验节点", "Vmess", None),
    Proxy("DIRECT", "Direct", None),
)
MANY = 400
FLAG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><circle cx="256" cy="256" r="256" fill="#d80027"/></svg>'  # noqa: E501
# The rows of 智能 as the window opens: the group traffic mostly takes, open on its automatic
# member and the region of its node; then the other groups, closed.
SMART = [
    "节点选择",
    "自动选择",
    "香港",
    "香港 01",
    "香港 02",
    "香港 03",
    "日本",
    "美国",
    "其他地区",
    "DIRECT",
    "自动选择",
    "视频服务",
]


def groups(nodes: tuple[Proxy, ...] = NODES, now: str = "香港 01") -> list[ProxyGroup]:
    """节点选择, the automatic member in it, a group that goes through 节点选择 by default, and
    GLOBAL last, as the core lists them."""
    auto = ProxyGroup(
        "自动选择", "URLTest", "香港 02", tuple(p for p in nodes if p.type != "URLTest")
    )
    video = ProxyGroup(
        "视频服务",
        "Selector",
        "节点选择",
        (Proxy("节点选择", "Selector", 31), nodes[4], Proxy("DIRECT", "Direct", None)),
    )
    members = (
        Proxy("DIRECT", "Direct", None),
        Proxy("节点选择", "Selector", 31),
        Proxy("自动选择", "URLTest", 32),
        Proxy("视频服务", "Selector", 31),
        *(p for p in nodes if p.type not in ("URLTest", "Direct")),
    )
    world = ProxyGroup("GLOBAL", "Selector", "节点选择", members)
    return [ProxyGroup("节点选择", "Selector", now, nodes), auto, video, world]


@pytest.fixture
def chosen(loaded: Loaded, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The core's groups as ``groups`` makes them; what was chosen, in which group."""
    view_models = loaded.view_models
    state = {"groups": groups()}
    picks: list[tuple[str, str]] = []

    async def list_groups() -> list[ProxyGroup]:
        return state["groups"]

    async def select_proxy(group: str, name: str) -> None:
        picks.append((group, name))
        state["groups"] = [
            ProxyGroup(g.name, g.type, name if g.name == group else g.now, g.proxies)
            for g in state["groups"]
        ]

    monkeypatch.setattr(view_models.host, "list_groups", list_groups)
    monkeypatch.setattr(view_models.host, "select_proxy", select_proxy)
    return picks


@pytest.fixture
def home(qtbot: QtBot, loaded: Loaded, chosen: list[tuple[str, str]]) -> QQuickItem:
    view_models = loaded.view_models
    qtbot.waitUntil(lambda: view_models.overview.property("connected"))
    view_models.proxies.refresh()
    regions = ["全部", "香港", "日本", "美国", "其他地区"]
    qtbot.waitUntil(
        lambda: [c["label"] for c in view_models.proxies.property("regionChips")] == regions
    )
    qtbot.wait(100)
    return loaded.item(lambda i: kind(i) == "HomePage")


def rows(home: QQuickItem) -> list[QQuickItem]:
    """The rows the server panel's list has made and shows, top to bottom. The list reuses its
    rows: one it put back in its pool stays in the tree with what it showed last, so a row
    counts while the list has it at its index."""
    view = find(home, lambda i: kind(i) == "QQuickListView")
    assert view is not None

    def shown(item: QQuickItem) -> bool:
        at = QMetaObject.invokeMethod(
            view, "itemAtIndex", Q_RETURN_ARG("QQuickItem*"), Q_ARG(int, item.property("index"))
        )
        return at is item

    found = find_all(view, lambda i: kind(i) == "ServerRowItem" and shown(i))
    return sorted(found, key=lambda i: i.mapToScene(QPointF(0, 0)).y())


def labels(home: QQuickItem) -> list[str]:
    return [row.property("label") for row in rows(home)]


def row(home: QQuickItem, kind_: str, label: str, group: str = "") -> QQuickItem:
    """The row of ``kind_`` labelled ``label``, in ``group`` when given."""
    return next(
        r
        for r in rows(home)
        if r.property("kind") == kind_
        and r.property("label") == label
        and group in ("", r.property("group"))
    )


def model_rows(loaded: Loaded) -> list[ServerRow]:
    return list(loaded.view_models.proxies.property("servers").rows)


def test_smart_lists_the_groups_with_the_node_each_uses(qtbot: QtBot, home: QQuickItem) -> None:
    # In configuration order, GLOBAL left out; 节点选择, which traffic mostly takes, open on
    # its automatic member, its regions (the one holding its node, and the first, open) and
    # DIRECT after them.
    assert labels(home) == SMART
    kinds = [r.property("kind") for r in rows(home)]
    assert (
        kinds
        == ["group", "auto", "region", *["node"] * 3, *["region"] * 3, "other"] + ["group"] * 2
    )
    main = row(home, "group", "节点选择")
    assert (main.property("detail"), main.property("region"), main.property("delay")) == (
        "香港 01",
        "HK",
        "31 ms",
    )
    assert main.property("expanded")
    # 视频服务 goes through 节点选择: the node it uses is 节点选择's.
    video = row(home, "group", "视频服务")
    assert (video.property("detail"), video.property("region")) == ("香港 01", "HK")
    assert not video.property("expanded")
    hong_kong = row(home, "region", "香港")
    assert hong_kong.property("detail") == "3 个节点"
    assert hong_kong.property("delay") == "31 ms"  # the region's best
    picked = [r.property("label") for r in rows(home) if r.property("selected")]
    assert picked == ["香港", "香港 01"]  # the region holding the choice, and the choice


def test_a_node_is_chosen_in_its_group(
    qtbot: QtBot, loaded: Loaded, home: QQuickItem, chosen: list[tuple[str, str]]
) -> None:
    loaded.click(qtbot, row(home, "region", "日本"))
    qtbot.waitUntil(lambda: "日本 东京 01" in labels(home))
    loaded.click(qtbot, row(home, "node", "日本 东京 02"))
    overview = loaded.view_models.overview
    qtbot.waitUntil(lambda: overview.property("exitPlace") == "日本 · 日本 东京 02")
    assert chosen == [("节点选择", "日本 东京 02")]
    assert overview.property("exitRegion") == "JP"
    # The exit shows in the state at the map's top left; the card names no node.
    status = loaded.item(lambda i: i.objectName() == "homeStatus")
    assert "日本 · 日本 东京 02" in texts(status)
    card = loaded.item(lambda i: kind(i) == "ConnectionCard")
    assert "日本 · 日本 东京 02" not in texts(card)

    # Another group's node is chosen in that group, which 视频服务's row then shows.
    loaded.click(qtbot, row(home, "group", "节点选择"))
    loaded.click(qtbot, row(home, "group", "视频服务"))
    qtbot.waitUntil(
        lambda: (
            labels(home)
            == ["节点选择", "自动选择", "视频服务", "日本", "日本 东京 01", "节点选择", "DIRECT"]
        )
    )
    loaded.click(qtbot, row(home, "node", "日本 东京 01", "视频服务"))
    qtbot.waitUntil(lambda: row(home, "group", "视频服务").property("detail") == "日本 东京 01")
    assert chosen[-1] == ("视频服务", "日本 东京 01")
    assert row(home, "group", "视频服务").property("region") == "JP"
    assert row(home, "group", "节点选择").property("detail") == "日本 东京 02"


def test_groups_open_and_close_and_stay_so(qtbot: QtBot, loaded: Loaded, home: QQuickItem) -> None:
    proxies = loaded.view_models.proxies
    loaded.click(qtbot, row(home, "group", "节点选择"))
    qtbot.waitUntil(lambda: labels(home) == ["节点选择", "自动选择", "视频服务"])
    loaded.click(qtbot, row(home, "group", "自动选择"))
    qtbot.waitUntil(lambda: len(labels(home)) > 3)
    assert [r.label for r in model_rows(loaded) if r.kind == "group" and r.expanded] == ["自动选择"]
    # The core's groups read again keep what the user opened and closed.
    proxies.refresh()
    qtbot.wait(200)
    assert [r.label for r in model_rows(loaded) if r.kind == "group" and r.expanded] == ["自动选择"]
    # Space opens a group from the keyboard, as a click does.
    video = row(home, "group", "视频服务")
    video.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: row(home, "group", "视频服务").property("expanded"))


def test_search_and_region_chips_filter_across_groups(
    qtbot: QtBot, loaded: Loaded, home: QQuickItem
) -> None:
    proxies = loaded.view_models.proxies
    # The groups with matches open, closed ones too; the others go.
    proxies.setServerQuery("02")
    matches = ["香港", "香港 02", "日本", "日本 东京 02"]
    qtbot.waitUntil(lambda: labels(home) == ["节点选择", *matches, "自动选择", *matches])
    proxies.toggleGroup("节点选择")  # a search keeps them open
    assert labels(home) == ["节点选择", *matches, "自动选择", *matches]
    # A group whose name matches shows all its members.
    proxies.setServerQuery("视频")
    qtbot.waitUntil(
        lambda: labels(home) == ["视频服务", "日本", "日本 东京 01", "节点选择", "DIRECT"]
    )
    proxies.setServerQuery("")
    proxies.setRegionFilter("JP")
    japan = ["日本", "日本 东京 01", "日本 东京 02"]
    qtbot.waitUntil(
        lambda: labels(home) == ["节点选择", *japan, "自动选择", *japan, "视频服务", *japan[:2]]
    )
    assert proxies.property("regionFilter") == "JP"
    chips = [c["label"] for c in proxies.property("regionChips")]
    assert chips == ["全部", "香港", "日本", "美国", "其他地区"]
    proxies.setRegionFilter("")
    qtbot.waitUntil(lambda: labels(home) == SMART)


def test_the_automatic_member_is_a_switch_in_its_group(
    qtbot: QtBot, loaded: Loaded, home: QQuickItem
) -> None:
    proxies = loaded.view_models.proxies
    switch = row(home, "auto", "自动选择")
    assert switch.property("group") == "节点选择"
    assert switch.property("detail") == "延迟最低 · 当前 香港 02"
    assert not switch.property("selected")
    loaded.click(qtbot, switch)
    qtbot.waitUntil(lambda: row(home, "auto", "自动选择").property("selected"))
    # Off again, the node it picked is kept.
    proxies.setAuto("节点选择", False)
    qtbot.waitUntil(lambda: not row(home, "auto", "自动选择").property("selected"))
    nodes = [r for r in rows(home) if r.property("kind") == "node"]
    assert [r.property("label") for r in nodes if r.property("selected")] == ["香港 02"]


def test_the_panel_follows_the_mode(
    qtbot: QtBot, loaded: Loaded, home: QQuickItem, chosen: list[tuple[str, str]]
) -> None:
    overview, proxies = loaded.view_models.overview, loaded.view_models.proxies
    assert proxies.property("panelSummary") == "3 个策略组 · 7 个节点"
    # 全局: GLOBAL's members, as one list, and the line under the name says so.
    overview.setMode("global")
    qtbot.waitUntil(lambda: proxies.property("panelMode") == "global")
    qtbot.waitUntil(
        lambda: (
            labels(home)
            == [
                "自动选择",
                "香港",
                "香港 01",
                "香港 02",
                "香港 03",
                "日本",
                "美国",
                "其他地区",
                "DIRECT",
                "节点选择",
                "视频服务",
            ]
        )
    )
    assert {r.property("group") for r in rows(home)} == {"GLOBAL"}
    assert proxies.property("panelSummary") == "GLOBAL · 7 个节点"
    loaded.click(qtbot, row(home, "node", "香港 02"))
    qtbot.waitUntil(lambda: chosen == [("GLOBAL", "香港 02")])

    # 直连: nothing to choose; a note, and no search or chips.
    overview.setMode("direct")
    qtbot.waitUntil(lambda: proxies.property("panelMode") == "direct")
    qtbot.waitUntil(lambda: proxies.property("servers").rowCount() == 0)
    panel = loaded.item(lambda i: kind(i) == "ServerPanel")
    note = loaded.item(lambda i: i.objectName() == "panelNote")
    assert note.property("text") == "直连模式下所有流量不经过代理"
    assert find(panel, lambda i: kind(i) in ("SearchField", "QQuickListView", "Chip")) is None

    overview.setMode("rule")
    qtbot.waitUntil(lambda: proxies.property("panelMode") == "rule")
    qtbot.waitUntil(lambda: labels(home) == SMART)
    assert loaded.warnings == []


def test_the_list_scrolls_alone_and_makes_only_the_rows_in_sight(
    qtbot: QtBot, loaded: Loaded, monkeypatch: pytest.MonkeyPatch
) -> None:
    view_models = loaded.view_models
    nodes = tuple(Proxy(f"香港 {n:03d}", "Vless", 40 + n) for n in range(MANY))

    async def list_groups() -> list[ProxyGroup]:
        return [ProxyGroup("节点选择", "Selector", nodes[0].name, nodes)]

    monkeypatch.setattr(view_models.host, "list_groups", list_groups)
    qtbot.waitUntil(lambda: view_models.overview.property("connected"))
    view_models.proxies.refresh()
    # The group, its region and the nodes.
    qtbot.waitUntil(lambda: view_models.proxies.property("servers").rowCount() == MANY + 2)
    qtbot.wait(100)
    home = loaded.item(lambda i: kind(i) == "HomePage")
    card = loaded.item(lambda i: kind(i) == "ConnectionCard")
    card_top = card.mapToScene(QPointF(0, 0)).y()
    assert 0 < len(rows(home)) < 40
    servers = find(home, lambda i: kind(i) == "QQuickListView")
    assert servers is not None
    servers.setProperty("contentY", 4000)
    qtbot.wait(50)
    # The card and the map stay where they were.
    assert card.mapToScene(QPointF(0, 0)).y() == card_top


@pytest.mark.parametrize("size", ["default", "minimum"])
def test_the_home_fills_the_window_without_scrolling(
    qtbot: QtBot, loaded: Loaded, home: QQuickItem, size: str
) -> None:
    window = loaded.window
    if size == "minimum":
        window.setWidth(window.minimumWidth())
        window.setHeight(window.minimumHeight())
        qtbot.wait(100)
    # Windows has its title row above the pages.
    title_row = find(window.contentItem(), lambda i: kind(i) == "WindowsTitleRow")
    assert home.height() == pytest.approx(
        window.height() - (0 if title_row is None else title_row.height())
    )
    # No Flickable on the page but the panel's list.
    flickables = find_all(home, lambda i: i.inherits("QQuickFlickable"))
    assert [kind(f) for f in flickables] == ["QQuickListView"]
    card = loaded.item(lambda i: kind(i) == "ConnectionCard")
    status = loaded.item(lambda i: i.property("objectName") == "homeStatus")
    card_rect = card.mapRectToScene(card.boundingRect())
    status_rect = status.mapRectToScene(status.boundingRect())
    assert card_rect.top() > status_rect.bottom()
    assert card_rect.bottom() <= window.height()
    map_item = loaded.item(lambda i: kind(i) == "WorldMap")
    assert map_item.width() >= 480 or size == "default"


def test_the_map_rests_on_the_exit_and_glides_back(
    qtbot: QtBot, loaded: Loaded, home: QQuickItem
) -> None:
    world = loaded.item(lambda i: kind(i) == "WorldMap")
    assert world.property("homeLon") == pytest.approx(114.17)
    assert world.property("centerLon") == pytest.approx(114.17)
    # A grey dot for each region with nodes, a faint one for each other.
    dots = find_all(world, lambda i: i.objectName() == "mapDot" and i.isVisible())
    assert len(dots) >= 2
    # Dragged eastward by the pointer, it shows the land to the west.
    window = loaded.window
    start = world.mapToScene(QPointF(world.width() / 2, world.height() / 2)).toPoint()
    no = Qt.KeyboardModifier.NoModifier
    QTest.mousePress(window, Qt.MouseButton.LeftButton, no, start)
    for step in range(1, 11):
        QTest.mouseMove(window, start + QPointF(15 * step, 0).toPoint())
        qtbot.wait(10)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, no, start + QPointF(150, 0).toPoint())
    assert world.property("centerLon") < 114.17 - 10
    # Five seconds after, it glides back; here at once.
    QMetaObject.invokeMethod(world, "goHome")
    qtbot.waitUntil(lambda: world.property("centerLon") == pytest.approx(114.17), timeout=3000)


def test_the_connection_card_follows_the_state(
    qtbot: QtBot, loaded: Loaded, home: QQuickItem
) -> None:
    overview = loaded.view_models.overview
    button = loaded.item(lambda i: i.objectName() == "connectButton")
    assert overview.property("homeState") == "protected"
    assert overview.property("homeTitle") == "已保护"
    assert button.property("text") == "断开"
    overview.setConnected(False)
    qtbot.waitUntil(lambda: overview.property("homeState") == "unprotected")
    assert overview.property("homeTitle") == "未保护"
    assert overview.property("homeDetail") == "流量没有经过代理"
    assert button.property("text") == "快速连接"


def shown_texts(item: QQuickItem) -> set[str]:
    """The texts shown under ``item``, leaving out those of hidden items."""
    return {
        text
        for i in find_all(item, lambda i: isinstance(i.property("text"), str))
        if (text := i.property("text"))
    }


def test_the_connection_card_holds_no_node(qtbot: QtBot, loaded: Loaded, home: QQuickItem) -> None:
    overview = loaded.view_models.overview
    card = loaded.item(lambda i: kind(i) == "ConnectionCard")
    traffic = loaded.item(lambda i: i.objectName() == "sessionTraffic")
    # This connection's traffic, then the mode and the button.
    qtbot.waitUntil(lambda: f"本次 {overview.property('sessionTotal')}" in shown_texts(card))
    down, up = overview.property("downTotal"), overview.property("upTotal")
    qtbot.waitUntil(lambda: f"↓ {down} · ↑ {up}" in shown_texts(card), timeout=3000)
    assert {"智能", "全局", "直连", "断开"} <= shown_texts(card)
    # No exit, node, group or 更换: the panel holds the nodes, the state above the exit.
    exit_ = {overview.property("exitPlace"), overview.property("nodeName"), "节点选择", "更换"}
    assert not shown_texts(card) & exit_
    assert find(card, lambda i: kind(i) == "RegionTile") is None
    # On glass (test_glass.py).
    assert find(card, lambda i: kind(i) == "Glass") is not None
    overview.setConnected(False)
    qtbot.waitUntil(lambda: not traffic.isVisible())
    assert loaded.warnings == []


@pytest.fixture
def hong_kong_flag(tmp_path: Path) -> Path:
    """Hong Kong's flag as a run before cached it; request it before ``loaded``."""
    path = tmp_path / "flags" / f"circle-flags-{VERSION}" / "hk.svg"
    path.parent.mkdir(parents=True)
    path.write_bytes(FLAG)
    return path


def test_a_region_shows_its_flag_once_cached_and_its_code_until_then(
    qtbot: QtBot, hong_kong_flag: Path, loaded: Loaded, home: QQuickItem
) -> None:
    def tile(item: QQuickItem) -> QQuickItem:
        found = find(item, lambda i: kind(i) == "RegionTile")
        assert found is not None
        return found

    hong_kong = tile(row(home, "region", "香港"))
    qtbot.waitUntil(lambda: hong_kong.property("showsFlag"))
    assert hong_kong.property("flag") == QUrl.fromLocalFile(str(hong_kong_flag)).toString()
    assert (hong_kong.width(), hong_kong.height()) == (18, 18)
    # The group's row shows the flag of the node it uses.
    assert tile(row(home, "group", "节点选择")).property("showsFlag")
    # Nothing fetches here: Japan keeps its code.
    japan = tile(row(home, "region", "日本"))
    assert not japan.property("showsFlag")
    assert "JP" in shown_texts(japan)
    assert (japan.width(), japan.height()) == (28, 20)
    assert loaded.warnings == []


def assert_as_tall_as(mark: QQuickItem, lines: QQuickItem) -> None:
    """DESIGN.md "标题旁的标记与 Logo": a mark beside a title and its description is as tall
    as the two lines, its top at the title's and its bottom at the description's."""
    top, bottom = mark.mapToScene(QPointF(0, 0)), mark.mapToScene(QPointF(0, mark.height()))
    first = lines.mapToScene(QPointF(0, 0))
    last = lines.mapToScene(QPointF(0, lines.height()))
    assert mark.width() == mark.height()
    assert abs(top.y() - first.y()) <= 0.5
    assert abs(bottom.y() - last.y()) <= 0.5


def test_marks_are_as_tall_as_the_lines_beside_them(loaded: Loaded, home: QQuickItem) -> None:
    mark = loaded.item(lambda i: i.objectName() == "subscriptionMark")
    assert mark.height() == 35  # DESIGN.md mark-size
    assert_as_tall_as(mark, loaded.item(lambda i: i.objectName() == "subscriptionLines"))
    auto = row(home, "auto", "自动选择")
    tile = find(auto, lambda i: i.objectName() == "autoMark")
    lines = find(auto, lambda i: i.objectName() == "autoLines")
    assert tile is not None
    assert lines is not None
    assert_as_tall_as(tile, lines)
