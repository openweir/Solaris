"""The glass on the home's map (DESIGN.md "玻璃"): it blurs what lies under it where Qt Quick
draws with shaders, is plain translucent glass where it draws without them, as the tests'
offscreen platform does, and is `surface` while the system reduces transparency."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF, QUrl
from PySide6.QtGui import QColor
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtQuick import QQuickItem
from pytestqt.qtbot import QtBot

from tests.support.appearance import SystemTransparency
from tests.support.window import Loaded, every_item, kind

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = ROOT / "src" / "openweir" / "ui" / "components"

# The glass over a white backdrop, with a black block whose edge runs under the glass 100 points
# from its left end; a holder places the glass, so its place on the backdrop adds up.
SCENE = """
import QtQuick
import OpenWeir
import "%s"

Item {
    id: root

    property Appearance appearance
    readonly property Item glass: glass
    readonly property Item block: block

    width: 400
    height: 200

    Binding {
        target: Theme
        property: "appearance"
        value: root.appearance
    }

    Rectangle {
        id: backdrop

        anchors.fill: parent
        color: "white"

        Rectangle {
            id: block

            width: 200
            height: 200
            color: "black"
        }
    }

    Item {
        x: 100
        y: 50
        width: 250
        height: 100

        Glass {
            id: glass

            anchors.fill: parent
            backdrop: backdrop
            radius: 14
        }
    }
}
"""

# Draws SCENE with Qt Quick's own renderer on the GPU and prints what it finds as JSON.
RENDER = """
import json
import sys

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest

from openweir.viewmodels import composition  # registers the OpenWeir module's types
from openweir.viewmodels.appearance import Appearance
from tests.support.appearance import SystemColorScheme, SystemTransparency

app = QGuiApplication(sys.argv[:1])
view = QQuickView()
view.setSource(QUrl.fromLocalFile(sys.argv[1]))
assert not view.errors(), [error.toString() for error in view.errors()]
root = view.rootObject()
transparency = SystemTransparency()
appearance = Appearance(hints=SystemColorScheme(), transparency=transparency)
root.setProperty("appearance", appearance)
glass = root.property("glass")
# Unshown, the window draws only when grabbed; a window shown on the offscreen platform has no
# surface for Metal to draw on.
view.grabWindow()
found = {"api": view.rendererInterface().graphicsApi().name, "blurs": glass.property("blurs")}
if found["blurs"]:
    loader = next(i for i in glass.childItems() if i.objectName() == "glassBlur")
    made = loader.property("item").childItems()
    (source,) = [i for i in made if i.property("sourceItem") == glass.property("backdrop")]
    (effect,) = [i for i in made if i.metaObject().className() == "QQuickMultiEffect"]
    rect = source.property("sourceRect")
    found["sourceRect"] = [rect.x(), rect.y(), rect.width(), rect.height()]
    found["live"] = source.property("live")
    found["effect"] = {
        name: effect.property(name)
        for name in (
            "blurEnabled", "blur", "blurMax", "blurMultiplier", "saturation", "maskEnabled"
        )
    }


def row(y, left, right):
    image = view.grabWindow()
    return [image.pixelColor(x, y).lightnessF() for x in range(left, right)]


def steepest(values):
    return max(abs(b - a) for a, b in zip(values, values[1:]))


found["under"] = steepest(row(100, 150, 250))
found["beside"] = steepest(row(20, 150, 250))
found["middle"] = row(100, 200, 201)[0]
root.property("block").setProperty("width", 260)
found["movedMiddle"] = row(100, 200, 201)[0]
transparency.switch(True)
QTest.qWait(0)
found["solidBlurs"] = glass.property("blurs")
found["solid"] = row(100, 120, 330)
print(json.dumps(found))
"""


@pytest.fixture
def home(qtbot: QtBot, loaded: Loaded) -> QQuickItem:
    qtbot.waitUntil(lambda: loaded.view_models.overview.property("connected"))
    loaded.next_frame()
    return loaded.item(lambda i: kind(i) == "HomePage")


def glasses(home: QQuickItem) -> dict[str, QQuickItem]:
    """The glass of the connection card and of the usage card, which the home always shows
    with the sample profiles, and of the map's label, shown only while a dot is hovered."""
    found: dict[str, QQuickItem] = {}
    for item in every_item(home):
        if kind(item) != "Glass":
            continue
        holders = set()
        holder = item.parentItem()
        while holder is not None:
            holders.add(kind(holder))
            holder = holder.parentItem()
        if "ConnectionCard" in holders:
            found["card"] = item
        elif "WorldMap" in holders:
            found["label"] = item
        else:
            found["usage"] = item
    return found


def part(glass: QQuickItem, name: str) -> QQuickItem:
    (found,) = [i for i in glass.childItems() if i.objectName() == name]
    return found


def tint(glass: QQuickItem) -> QColor:
    return part(glass, "glassTint").property("color")


def evaluate(item: QQuickItem, text: str) -> object:
    expression = QQmlExpression(QQmlEngine.contextForObject(item), item, text)
    value, _ = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return value


def theme(item: QQuickItem, role: str) -> QColor:
    value = evaluate(item, f"Theme.{role}")
    assert isinstance(value, QColor)
    return value


def blur(glass: QQuickItem) -> QQuickItem | None:
    """What the blur's Loader made; nothing while it does not blur."""
    (loader,) = [i for i in glass.childItems() if i.objectName() == "glassBlur"]
    return loader.property("item")


def test_each_glass_on_the_map_has_the_map_under_it(loaded: Loaded, home: QQuickItem) -> None:
    found = glasses(home)
    assert set(found) == {"card", "usage", "label"}
    map_ = loaded.item(lambda i: kind(i) == "WorldMap")
    for name in ("card", "usage"):
        glass = found[name]
        backdrop = glass.property("backdrop")
        assert backdrop.isAncestorOf(map_)
        # Where the glass lies on the backdrop, as Qt maps it.
        mapped = glass.mapRectToItem(backdrop, QRectF(0, 0, glass.width(), glass.height()))
        assert glass.property("area") == mapped
    # The map's label blurs the map's own drawing, which holds no glass.
    label = found["label"].property("backdrop")
    assert map_.isAncestorOf(label)
    assert not label.isAncestorOf(found["label"])


@pytest.mark.parametrize("appearance", ["light", "dark"], indirect=True)
def test_without_shaders_the_glass_is_translucent_only(loaded: Loaded, home: QQuickItem) -> None:
    """The offscreen platform draws with the software renderer, which runs no shaders."""
    for glass in glasses(home).values():
        assert not glass.property("blurs")
        assert blur(glass) is None
        assert tint(glass) == theme(glass, "glass")
        assert tint(glass).alphaF() < 1
    assert loaded.warnings == []


def test_while_the_system_reduces_transparency_the_glass_is_surface(
    qtbot: QtBot, loaded: Loaded, home: QQuickItem, transparency: SystemTransparency
) -> None:
    found = glasses(home).values()
    transparency.switch(True)
    for glass in found:
        assert glass.property("solid")
        assert not glass.property("blurs")
        assert tint(glass) == theme(glass, "surface")
        assert tint(glass).alphaF() == 1
    transparency.switch(False)
    for glass in found:
        assert tint(glass) == theme(glass, "glass")
    assert loaded.warnings == []


@pytest.mark.parametrize("appearance", ["light", "dark"], indirect=True)
def test_the_glass_has_two_edges_and_a_shadow(loaded: Loaded, home: QQuickItem) -> None:
    """As the boards draw glass: a 1px line inside, a 0.5px edge outside, and the glass's
    shadow under every piece of it (DESIGN.md "玻璃")."""
    for glass in glasses(home).values():
        line = part(glass, "glassTint")
        assert evaluate(line, "border.width") == 1
        assert evaluate(line, "border.color") == theme(glass, "glassLine")
        edge = part(glass, "glassEdge")
        assert evaluate(edge, "border.width") == 0.5
        assert evaluate(edge, "border.color") == theme(glass, "glassEdge")
        assert (edge.width(), edge.height()) == (glass.width() + 1, glass.height() + 1)
        siblings = glass.parentItem().childItems()
        shadow = siblings[siblings.index(glass) - 1]
        assert kind(shadow) == "OverlayShadow"
        assert shadow.property("color") == theme(glass, "shadowGlass")
    assert loaded.warnings == []


@pytest.mark.skipif(sys.platform != "darwin", reason="Metal draws offscreen on any Mac")
def test_with_shaders_the_glass_blurs_what_lies_under_it(tmp_path: Path) -> None:
    """Qt Quick's GPU renderer on the offscreen platform: the glass blurs the part of the
    backdrop under it, follows the backdrop as it changes, and is `surface`, unblurred, once
    the system reduces transparency."""
    scene = tmp_path / "scene.qml"
    scene.write_text(SCENE % QUrl.fromLocalFile(str(COMPONENTS)).toString(), encoding="utf-8")
    environment = os.environ | {"QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "rhi"}
    completed = subprocess.run(
        [sys.executable, "-c", RENDER, str(scene)],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    found = json.loads(completed.stdout.splitlines()[-1])
    assert found["api"] == "Metal"
    assert found["blurs"]
    assert found["sourceRect"] == [100, 50, 250, 100]
    assert found["live"]
    assert found["effect"] == {
        "blurEnabled": True,
        "blur": 1,
        "blurMax": 64,
        "blurMultiplier": pytest.approx(0.3),
        "saturation": pytest.approx(0.6),
        "maskEnabled": True,
    }
    # The block's edge: sharp beside the glass, a gentle slope under it, halfway between black
    # and white under the glass's tint right where it was.
    assert found["beside"] > 0.9
    assert found["under"] < 0.03
    assert found["middle"] == pytest.approx(0.66 + 0.34 * 0.5, abs=0.03)
    # The block reaches further under the glass, and the glass follows.
    assert found["movedMiddle"] < found["middle"] - 0.05
    assert not found["solidBlurs"]
    assert found["solid"] == [1.0] * 210
