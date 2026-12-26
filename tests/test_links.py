"""Install links (docs/release.md §7): parsing every scheme, the ways a link arrives, and the
confirmation before downloading."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import pytest
from PySide6.QtCore import QCoreApplication, Qt, QUrl
from PySide6.QtGui import QFileOpenEvent
from pytestqt.qtbot import QtBot

from solaris.desktop.instance import ACTIVATE, SingleInstance, message
from solaris.desktop.links import (
    SCHEMES,
    InstallLink,
    LinkReceiver,
    from_arguments,
    is_link,
    parse,
)
from solaris.models.profiles import ProfileError
from solaris.models.store import ProfileStore
from solaris.models.subscription import Download
from solaris.viewmodels.composition import ViewModels, compose
from tests.support.releases import offline_updater
from tests.support.simulated import SimulatedFetcher, SimulatedHost, seed_profiles
from tests.support.window import Loaded, find, kind

SUBSCRIPTION = "https://sub.example.com/api/v1/client/subscribe?token=abc&flag=clash"
ENCODED = quote(SUBSCRIPTION, safe="")


@pytest.mark.parametrize(
    ("link", "parsed"),
    [
        (f"solaris://install-config?url={ENCODED}&name=%E6%9C%BA%E5%9C%BA", ("机场",)),
        (f"clash://install-config?url={ENCODED}", ("",)),
        (f"CLASH://Install-Config/?url={ENCODED}&name=Hi", ("Hi",)),
        # Clash Party's, and Clash Meta for Android's, FlClash's and Remnawave's (D45).
        (f"mihomo://install-config?url={ENCODED}&name=Party", ("Party",)),
        (f"clashmeta://install-config?url={ENCODED}&name=%E6%9C%BA%E5%9C%BA", ("机场",)),
        (f"MiHoMo://INSTALL-CONFIG/?url={ENCODED}", ("",)),
        (f"ClashMeta://install-config/?name=Meta&url={ENCODED}", ("Meta",)),
        (f"solaris://install-config?name=+%20Spaced%20+&url={ENCODED}", ("Spaced",)),
        (f"solaris://install-config?url={ENCODED}&name=a%0Ab%09c", ("abc",)),
        (f"solaris://install-config?url={ENCODED}&name={'x' * 150}", ("x" * 100,)),
    ],
)
def test_parse(link: str, parsed: tuple[str]) -> None:
    assert parse(link) == InstallLink(SUBSCRIPTION, parsed[0])


@pytest.mark.parametrize(
    "link",
    [
        f"https://install-config?url={ENCODED}",  # another scheme
        f"solaris://import?url={ENCODED}",  # another action
        f"solaris://install-config/more?url={ENCODED}",
        "solaris://install-config?name=only",
        "solaris://install-config?url=https://[bad",
        "solaris://install-config?url=https://example.org:99999/sub",
        "solaris://install-config?url=https://user@example.org/sub",
        "solaris://install-config?url=https://example.org%5Csub",
        "solaris://install-config?url=https://host%2540example.org/sub",
        "solaris://[invalid",
        f"solaris://install-config?url={ENCODED}&url={ENCODED}",  # two
        "solaris://install-config?url=file%3A%2F%2F%2Fetc%2Fpasswd",
        "solaris://install-config?url=javascript%3Aalert(1)",
        "clash://install-config?url=ftp%3A%2F%2Fexample.com%2Fsub",
        "mihomo://install-config?name=only",
        "clashmeta://install-config",
        "clashmeta://install-config/",
        f"mihomo://install-config/more?url={ENCODED}",
        f"clashmeta://import?url={ENCODED}",
        f"meta://install-config?url={ENCODED}",  # schemes Solaris does not take
        f"clash-meta://install-config?url={ENCODED}",
        f"clashmetax://install-config?url={ENCODED}",
        "clashmeta:",
        f"solaris://install-config?url={ENCODED}&name={'x' * 9000}",  # too long
        "solaris:",
        "",
    ],
)
def test_parse_refuses(link: str) -> None:
    assert parse(link) is None


def test_unencoded_ampersands_cut_the_link() -> None:
    # As in other clients: the provider must encode the subscription link.
    parsed = parse(f"clash://install-config?url={SUBSCRIPTION}")
    assert parsed is not None
    assert parsed.url == "https://sub.example.com/api/v1/client/subscribe?token=abc"


def test_every_scheme_in_any_case_is_a_link() -> None:
    assert SCHEMES == ("solaris", "clash", "mihomo", "clashmeta")
    for scheme in SCHEMES:
        for spelling in (scheme, scheme.upper(), scheme.capitalize()):
            link = f"{spelling}://install-config?url={ENCODED}"
            assert is_link(link)
            assert parse(link) == InstallLink(SUBSCRIPTION, "")
    assert not is_link(f"install-config?url={ENCODED}")


def test_link_from_the_command_line() -> None:
    link = f"solaris://install-config?url={ENCODED}"
    assert from_arguments(["--background", link, "clash://other"]) == link
    assert from_arguments(["--background"]) is None
    assert from_arguments(["solaris" + "x" * 9000 + ":"]) is None


@pytest.mark.parametrize("scheme", ["mihomo", "clashmeta", "MIHOMO", "ClashMeta"])
def test_the_command_line_takes_the_other_clients_schemes(scheme: str) -> None:
    # As Windows starts Solaris for a link: the registered command's "%1".
    link = f"{scheme}://install-config?url={ENCODED}&name=Mine"
    assert from_arguments(["--background", link]) == link
    assert from_arguments([f"{scheme}x://install-config?url={ENCODED}"]) is None


def test_the_message_a_later_ui_sends() -> None:
    assert message(None) == ACTIVATE
    assert message("solaris://install-config?url=x") == b"open solaris://install-config?url=x\n"
    assert message("solaris://a\r\nactivate") == b"open solaris://aactivate\n"


# A second UI started with a link, in a process of its own: see test_desktop.py.
SECOND_UI = """
import sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from solaris.desktop.instance import SingleInstance
app = QCoreApplication(sys.argv)
sys.exit(1 if SingleInstance(Path(sys.argv[1])).claim(sys.argv[2]) else 0)
"""


def test_a_second_ui_hands_over_its_link(qtbot: QtBot, tmp_path: Path) -> None:
    first = SingleInstance(tmp_path)
    assert first.claim()
    link = f"solaris://install-config?url={ENCODED}&name=%E6%9C%BA%E5%9C%BA"
    second = subprocess.Popen([sys.executable, "-c", SECOND_UI, str(tmp_path), link])
    try:
        with qtbot.waitSignal(first.received, timeout=8000) as received:
            pass
        assert received.args == [link]
        assert second.wait(timeout=10) == 0
    finally:
        second.kill()
        second.wait()
        first.release()


def test_the_system_opens_a_link(qtbot: QtBot) -> None:
    app = QCoreApplication.instance()
    assert app is not None
    receiver = LinkReceiver(app)
    seen: list[str] = []
    receiver.received.connect(seen.append)
    link = f"solaris://install-config?url={ENCODED}"
    # Before the UI is ready the link waits, as on a launch that a link started.
    QCoreApplication.sendEvent(app, QFileOpenEvent(QUrl(link)))
    QCoreApplication.sendEvent(app, QFileOpenEvent(QUrl.fromLocalFile("/tmp/a.yaml")))
    assert seen == []
    receiver.ready()
    assert len(seen) == 1
    assert parse(seen[0]) == InstallLink(SUBSCRIPTION, "")
    receiver.deliver("clash://install-config?url=x")
    assert seen[1] == "clash://install-config?url=x"
    app.removeEventFilter(receiver)


@pytest.mark.parametrize("scheme", ["mihomo", "clashmeta"])
def test_the_system_opens_the_other_clients_links(qtbot: QtBot, scheme: str) -> None:
    # macOS: on a launch that the link started, and to the UI already running.
    app = QCoreApplication.instance()
    assert app is not None
    receiver = LinkReceiver(app)
    seen: list[str] = []
    receiver.received.connect(seen.append)
    link = f"{scheme}://install-config?url={ENCODED}&name=Mine"
    QCoreApplication.sendEvent(app, QFileOpenEvent(QUrl(link)))
    assert seen == []
    receiver.ready()
    QCoreApplication.sendEvent(
        app, QFileOpenEvent(QUrl(f"{scheme.upper()}://install-config?url=x"))
    )
    assert len(seen) == 2
    assert parse(seen[0]) == InstallLink(SUBSCRIPTION, "Mine")
    assert seen[1].lower() == f"{scheme}://install-config?url=x"
    app.removeEventFilter(receiver)


@pytest.fixture
def built(qtbot: QtBot, tmp_path: Path) -> Iterator[ViewModels]:
    store = ProfileStore(tmp_path)
    seed_profiles(store, time.time())
    view_models = compose(
        SimulatedHost(), store, SimulatedFetcher(), updater=offline_updater(tmp_path)
    )
    view_models.runner.start()
    yield view_models
    view_models.shutdown()


@pytest.mark.parametrize("scheme", SCHEMES)
def test_a_link_requires_confirmation(qtbot: QtBot, built: ViewModels, scheme: str) -> None:
    shown: list[bool] = []
    built.desktop.showWindowRequested.connect(lambda: shown.append(True))
    with qtbot.waitSignal(built.profiles.installRequested):
        built.open_link(f"{scheme}://install-config?url={ENCODED}&name=%E6%9C%BA%E5%9C%BA")
    assert shown == [True]
    assert built.shell.currentPage == "profiles"
    details = built.profiles.property("installDetails")
    assert (details["origin"], details["name"]) == ("https://sub.example.com", "机场")
    assert "token" not in str(details)
    assert not built.profiles.property("hasError")


def test_an_unknown_link_says_so(qtbot: QtBot, built: ViewModels) -> None:
    built.open_link("solaris://something-else")
    assert built.shell.currentPage == "profiles"
    assert built.profiles.property("summary") == "无法识别的导入链接"
    assert built.profiles.property("hasError")


def test_confirmation_adds_once_and_repeated_links_update(qtbot: QtBot, loaded: Loaded) -> None:
    vm = loaded.view_models
    fetcher = vm.library.profiles._fetcher
    assert isinstance(fetcher, SimulatedFetcher)
    link = f"clash://install-config?url={ENCODED}&name=Mine"
    vm.open_link(link)
    qtbot.waitUntil(lambda: loaded.focused_text() == "确认添加")
    assert loaded.overlay_items(lambda i: i.property("text") == "https://sub.example.com")
    assert not loaded.overlay_items(lambda i: i.property("text") == SUBSCRIPTION)
    vm.open_link("solaris://install-config?url=https://different.example/")
    assert not fetcher.requests
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: not vm.profiles.property("installDetails"))
    assert len(vm.library.snapshot().profiles) == 4
    profile = vm.library.snapshot().profiles[-1]
    assert (profile.name, profile.url) == ("Mine", SUBSCRIPTION)
    assert fetcher.requests == [SUBSCRIPTION]
    assert loaded.item(lambda i: i.property("text") == "订阅已添加")
    vm.open_link(link.replace("Mine", "Changed"))
    qtbot.waitUntil(lambda: loaded.focused_text() == "确认更新")
    assert vm.profiles.property("installDetails")["name"] == "Mine"
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: not vm.profiles.property("importing"))
    assert len(vm.library.snapshot().profiles) == 4
    assert vm.library.snapshot().get(profile.id).name == "Mine"
    assert fetcher.requests == [SUBSCRIPTION, SUBSCRIPTION]
    assert loaded.item(lambda i: i.property("text") == "订阅已更新")
    assert not loaded.warnings


def test_cancel_keeps_manual_draft_and_makes_no_request(qtbot: QtBot, loaded: Loaded) -> None:
    vm = loaded.view_models
    vm.shell.setPage("profiles")
    vm.profiles.prefillImport("https://draft.example", "draft")
    vm.open_link(f"solaris://install-config?url={ENCODED}")
    qtbot.waitUntil(lambda: loaded.focused_text() == "确认添加")
    loaded.key(qtbot, Qt.Key.Key_Escape)
    assert not vm.profiles.property("installDetails")
    assert loaded.item(lambda i: i.property("text") == "https://draft.example" and i.isVisible())
    fetcher = vm.library.profiles._fetcher
    assert isinstance(fetcher, SimulatedFetcher)
    assert not fetcher.requests


@pytest.mark.parametrize("edit", [True, False])
def test_import_failure_keeps_retry_and_edit(qtbot: QtBot, loaded: Loaded, edit: bool) -> None:
    vm = loaded.view_models
    fetcher = vm.library.profiles._fetcher
    assert isinstance(fetcher, SimulatedFetcher)
    fetcher.error = (
        ProfileError("http_error", "HTTP 403")
        if edit
        else ProfileError("download_failed", "/subscribe?token=secret")
    )
    vm.open_link(f"mihomo://install-config?url={ENCODED}&name=Mine")
    qtbot.waitUntil(lambda: loaded.focused_text() == "确认添加")
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: bool(vm.profiles.property("installDetails")["error"]))
    message = vm.profiles.property("installDetails")["error"]
    assert "403" in message if edit else message == "下载失败"
    assert len(vm.library.snapshot().profiles) == 3
    fetcher.error = None
    text = "编辑" if edit else "重试"
    (retry,) = loaded.overlay_items(
        lambda i: kind(i) == "AppButton" and i.property("text") == "重试" and i.isVisible()
    )
    button = find(
        retry.parentItem(), lambda i: kind(i) == "AppButton" and i.property("text") == text
    )
    assert button is not None
    loaded.click(qtbot, button)
    if edit:
        qtbot.waitUntil(lambda: loaded.focused_text() == SUBSCRIPTION)
        assert find(
            loaded.window.contentItem(),
            lambda i: kind(i) == "AppTextField" and i.property("text") == "Mine",
        )
    else:
        qtbot.waitUntil(lambda: not vm.profiles.property("installDetails"))
        assert len(vm.library.snapshot().profiles) == 4
    assert not loaded.warnings


def hold_downloads(monkeypatch: pytest.MonkeyPatch, fetcher: SimulatedFetcher) -> threading.Event:
    """Downloads wait until the event is set."""
    release = threading.Event()
    fetch = fetcher.fetch

    async def held(url: str) -> Download:
        await asyncio.to_thread(release.wait, 10)
        return await fetch(url)

    monkeypatch.setattr(fetcher, "fetch", held)
    return release


@pytest.mark.parametrize("fails", [False, True])
def test_closing_during_the_download_reports_in_the_header(
    qtbot: QtBot, loaded: Loaded, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    vm = loaded.view_models
    fetcher = vm.library.profiles._fetcher
    assert isinstance(fetcher, SimulatedFetcher)
    if fails:
        fetcher.error = ProfileError("download_failed", "/subscribe?token=secret")
    release = hold_downloads(monkeypatch, fetcher)
    vm.open_link(f"solaris://install-config?url={ENCODED}&name=Mine")
    qtbot.waitUntil(lambda: loaded.focused_text() == "确认添加")
    loaded.key(qtbot, Qt.Key.Key_Return)
    assert vm.profiles.property("importing")
    loaded.key(qtbot, Qt.Key.Key_Escape)
    assert loaded.focused_text() == "从链接导入"  # closed; the page has the focus again
    assert vm.profiles.property("importing")

    release.set()
    qtbot.waitUntil(lambda: not vm.profiles.property("importing"))
    assert not vm.profiles.property("installDetails")
    assert vm.profiles.property("hasError") == fails
    message = "下载失败" if fails else "订阅已添加"
    assert loaded.item(lambda i: i.property("text") == message and i.isVisible())
    assert len(vm.library.snapshot().profiles) == (3 if fails else 4)
    assert not loaded.warnings


def test_closing_during_an_update_keeps_the_row_updating(
    qtbot: QtBot, loaded: Loaded, monkeypatch: pytest.MonkeyPatch
) -> None:
    vm = loaded.view_models
    fetcher = vm.library.profiles._fetcher
    assert isinstance(fetcher, SimulatedFetcher)
    release = hold_downloads(monkeypatch, fetcher)
    profile = vm.library.snapshot().profiles[0]
    vm.open_link(f"solaris://install-config?url={quote(profile.url, safe='')}")
    qtbot.waitUntil(lambda: loaded.focused_text() == "确认更新")
    loaded.key(qtbot, Qt.Key.Key_Return)
    (close,) = loaded.overlay_items(
        lambda i: kind(i) == "AppButton" and i.property("text") == "关闭" and i.isVisible()
    )
    loaded.click(qtbot, close)
    assert not vm.profiles.property("installDetails")
    vm.profiles.updateProfile(profile.id)  # the row's own update waits for this one

    release.set()
    qtbot.waitUntil(lambda: not vm.profiles.property("importing"))
    assert fetcher.requests == [profile.url]
    assert loaded.item(lambda i: i.property("text") == "订阅已更新" and i.isVisible())
    vm.profiles.updateProfile(profile.id)  # and is available again
    qtbot.waitUntil(lambda: len(fetcher.requests) == 2)
    assert not loaded.warnings
