"""QML static validation and generated theme/accessibility constraints."""

import re
from fnmatch import fnmatchcase
from pathlib import Path

import PySide6
import pytest
from PySide6.QtQml import QQmlEngine, QQmlExpression

from scripts import build_app, build_linux, build_windows
from scripts.gen_theme import DESIGN_MD, THEME_QML, color_modes, frontmatter, render
from scripts.qmllint import check
from tests.support.window import Loaded, every_item, kind

TOKENS = frontmatter(DESIGN_MD.read_text(encoding="utf-8"))
LIGHT, DARK = color_modes(TOKENS["colors"])

# Where DESIGN.md puts each foreground, and the WCAG AA ratio it needs there: 4.5 for text,
# 3 for icons, marks and the text it lets go below 4.5 (placeholders, notes).
ROWS = ["background", "surface", "surface-subtle", "surface-selected"]
PAIRS = [
    *[
        (text, ROWS, 4.5)
        for text in [
            "text",
            "text-secondary",
            "text-muted",
            "link",
            "success-text",
            "warning-text",
            "danger-text",
            "info-text",
            "neutral-text",
        ]
    ],
    ("text-tertiary", ["background", "surface"], 3),  # placeholders, chevrons, notes
    (
        "text",
        ["sidebar", "sidebar-hover", "sidebar-current", "control-track", "control-thumb"],
        4.5,
    ),
    ("text-secondary", ["sidebar"], 4.5),  # the rail's labels
    ("accent", ["sidebar-current", "surface-selected"], 3),  # the rail's current icon, chips
    ("on-primary", ["primary", "primary-hover", "primary-pressed"], 4.5),
    ("focus", ["background", "surface"], 3),
    ("danger-text", ["control-track"], 4.5),  # 断开 and destructive buttons
]


def luminance(color: str) -> float:
    def channel(i: int) -> float:
        c = int(color[i : i + 2], 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5)


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_theme_qml_is_generated_from_design_md() -> None:
    assert THEME_QML.read_text(encoding="utf-8") == render(TOKENS)


def test_every_color_role_has_both_values() -> None:
    assert list(LIGHT) == list(DARK)


def test_a_role_without_a_dark_value_is_refused() -> None:
    colors = {"text": "#000000", "dark": {}}
    with pytest.raises(SystemExit, match=r"colors\.dark\.text"):
        color_modes(colors)


@pytest.mark.parametrize("palette", [LIGHT, DARK], ids=["light", "dark"])
def test_contrast_meets_design_md(palette: dict[str, str]) -> None:
    failures = [
        f"{fg} on {bg}: {contrast(palette[fg], palette[bg]):.2f} < {minimum}"
        for fg, backgrounds, minimum in PAIRS
        for bg in backgrounds
        if contrast(palette[fg], palette[bg]) < minimum
    ]
    assert failures == []


def over(top: str, ground: str) -> str:
    """``top``, CSS #RRGGBBAA, laid over the opaque ``ground``."""
    alpha = int(top[7:9], 16) / 255 if len(top) == 9 else 1.0
    mixed = (
        round(int(top[i : i + 2], 16) * alpha + int(ground[i : i + 2], 16) * (1 - alpha))
        for i in (1, 3, 5)
    )
    return "#" + "".join(f"{value:02X}" for value in mixed)


@pytest.mark.parametrize("palette", [LIGHT, DARK], ids=["light", "dark"])
def test_text_on_the_map_and_its_glass_reads_at_4_5(palette: dict[str, str]) -> None:
    """The search's placeholder, the status line on the map and the second lines on the glass
    are read, so they keep 4.5:1 where they sit (DESIGN.md "文字")."""
    grounds = {
        "search-placeholder": [palette["surface-subtle"], palette["background"]],
        "text-on-map": [palette["background"], palette["map-land"]],
        "text-on-glass": [
            over(palette["glass"], palette["background"]),
            over(palette["glass"], palette["map-land"]),
        ],
    }
    failures = [
        f"{role} on {ground}: {contrast(palette[role], ground):.2f}"
        for role, backgrounds in grounds.items()
        for ground in backgrounds
        if contrast(palette[role], ground) < 4.5
    ]
    assert failures == []


def test_dark_backgrounds_are_not_black_and_rise_with_elevation() -> None:
    layers = [
        "background",
        "sidebar",
        "surface",
        "surface-subtle",
        "control-track",
        "control-thumb",
    ]
    levels = [luminance(DARK[name]) for name in layers]
    assert levels == sorted(levels)
    assert all(DARK[name] != "#000000" for name in layers)


def test_qml_passes_qmllint() -> None:
    """Nothing beyond scripts/qmllint_exemptions.toml, and no exemption left unused."""
    unexpected, stale = check()
    assert [str(finding) for finding in unexpected] == []
    assert stale == []


def test_the_builds_ship_every_qml_module_the_ui_imports() -> None:
    """The builds take Qt's QML modules, less those they leave out; one the UI imports left out
    breaks the installed app only. Each module's directory, and its library as Qt names it on
    each platform, from the module's name."""
    ui = Path(__file__).resolve().parents[1] / "src/openweir/ui"
    imports = {
        module
        for path in ui.rglob("*.qml")
        for module in re.findall(r"^import ([A-Z][\w.]*)", path.read_text(encoding="utf-8"), re.M)
    }
    package = Path(PySide6.__file__).resolve().parent
    qml = package / "qml" if (package / "qml").is_dir() else package / "Qt" / "qml"
    modules = sorted(m for m in imports if (qml / m.replace(".", "/") / "qmldir").is_file())
    assert {"QtQuick", "QtQuick.Effects", "QtQuick.Shapes"} <= set(modules)
    for excluded in (build_app.EXCLUDED, build_windows.EXCLUDED, build_linux.EXCLUDED):
        for module in modules:
            directory = module.replace(".", "/")
            library = module.replace(".", "").removeprefix("Qt")
            paths = (
                f"PySide6/Qt/qml/{directory}/qmldir",
                f"PySide6/qml/{directory}/qmldir",
                f"PySide6/Qt/lib/Qt{library}.framework/Versions/A/Qt{library}",
                f"PySide6/Qt6{library}.dll",
                f"PySide6/Qt/lib/libQt6{library}.so.6",
            )
            left_out = [(path, p) for path in paths for p in excluded if fnmatchcase(path, p)]
            assert left_out == [], module


def test_components_see_their_own_search_field() -> None:
    """QtQuick.Controls has a SearchField of its own since Qt 6.10, which outranks the one
    beside a component that imports the module, unless the directory is imported after it
    (docs/ui.md §0). qmllint takes either."""
    components = Path(__file__).resolve().parents[1] / "src/openweir/ui/components"
    hidden = [
        path.name
        for path in sorted(components.glob("*.qml"))
        if re.search(r"^\s*SearchField \{", text := path.read_text(encoding="utf-8"), re.M)
        and "import QtQuick.Controls" in text
        and not re.search(r"^import QtQuick\.Controls.*^import \"\.\"$", text, re.M | re.S)
    ]
    assert hidden == []


# The longest path, in commands or points, that Qt Quick's curve renderer may fill.
CURVE_FILL_LIMIT = 500
# A shape's longest filled path if the curve renderer draws it, else 0.
CURVE_FILLED = """(function () {
    if (preferredRendererType !== Shape.CurveRenderer)
        return 0
    let longest = 0
    for (const shapePath of data) {
        if (shapePath.fillColor === undefined || shapePath.fillColor.a === 0)
            continue
        for (const element of shapePath.pathElements) {
            const path = element.path  // PathSvg's commands, or PathPolyline's points
            const steps = typeof path === "string" ? path.match(/[A-Za-z]/g) : path
            longest = Math.max(longest, steps?.length ?? 0)
        }
    }
    return longest
})()"""


def test_the_curve_renderer_fills_short_paths_only(loaded: Loaded) -> None:
    """The curve renderer works a fill out on the GUI thread as its shape first shows, in a
    time that grows far faster than the path: filling the home map's land took 40 seconds,
    and the window answered nothing meanwhile, not even the installer asking it to quit. The
    offscreen platform draws with the software scene graph, which never runs that renderer,
    so the paths it would fill are measured instead."""
    filled: dict[str, int] = {}
    for item in every_item(loaded.window.contentItem()):
        if not item.inherits("QQuickShape"):
            continue
        expression = QQmlExpression(QQmlEngine.contextForObject(item), item, CURVE_FILLED)
        longest, _ = expression.evaluate()
        assert not expression.hasError(), expression.error().toString()
        owner = item.parentItem()
        while owner is not None and kind(owner).startswith("QQuick"):
            owner = owner.parentItem()
        name = kind(owner) if owner is not None else ""
        filled[name] = max(filled.get(name, 0), int(longest))
    assert "Icon" in filled
    assert "WorldMap" in filled
    assert {name: n for name, n in filled.items() if n > CURVE_FILL_LIMIT} == {}
