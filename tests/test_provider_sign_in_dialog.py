"""Signing in to a provider in place on the 账号 page (ProviderSignInSteps.qml, DESIGN.md
"服务商登录") in the main window, against a stand-in for api-edge on 127.0.0.1: where the focus
goes on each step, the keyboard alone, what screen readers are told, putting the steps away,
and where 从链接导入 and an openweir://provider link lead. The steps' logic is tested in
test_provider_sign_in.py."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QAccessible, QGuiApplication, QKeySequence
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from openweir.app import load_ui
from openweir.models.credentials import KeyringCredentials, ProviderToken, ProviderTokens
from openweir.models.provider.store import ProviderStore
from openweir.models.provider.types import PROVIDER_NOT_OPENWEIR, Probe, ProviderError
from openweir.models.store import ProfileStore
from openweir.viewmodels import provider_sign_in
from openweir.viewmodels.appearance import Appearance
from openweir.viewmodels.composition import compose
from tests.support.i18n import ui_language
from tests.support.provider_server import EMAIL, GIB, PASSWORD, FakeProvider
from tests.support.releases import offline_updater
from tests.support.simulated import (
    EXAMPLE_PROVIDERS,
    SAMPLE_CONFIG,
    SimulatedFetcher,
    SimulatedHost,
    SimulatedProviderList,
    seed_profiles,
)
from tests.support.window import Loaded, accessible, find, find_all, kind

Role = QAccessible.Role
COMMA = "，"  # noqa: RUF001  # between the parts of what a screen reader is told
WAIT = 10_000


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeProvider]:
    """A provider whose account has 专业版 (7), 畅享版 (8), the expired 基础版 (9) and
    加速版 (12). Request it before ``loaded``."""
    monkeypatch.setenv("no_proxy", "*")
    fake = FakeProvider()
    fake.config = SAMPLE_CONFIG.encode()
    fake.add_subscription("user-1", 8, planName="畅享版", upload=0, download=1 * GIB)
    fake.add_subscription("user-1", 12, planName="加速版", upload=0, download=50 * GIB)
    yield fake
    fake.close()


@pytest.fixture
def browser(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    opened: list[str] = []

    def open_url(url: QUrl) -> bool:
        opened.append(url.toString())
        return True

    monkeypatch.setattr(provider_sign_in.QDesktopServices, "openUrl", open_url)
    return opened


def page(qtbot: QtBot, loaded: Loaded) -> QQuickItem:
    """The 账号 page, shown; with no account yet, it is the steps."""
    loaded.view_models.shell.setPage("accounts")
    found = loaded.item(lambda i: kind(i) == "AccountsPage")
    qtbot.waitUntil(lambda: steps(loaded) is not None, timeout=WAIT)
    return found


def steps(loaded: Loaded) -> QQuickItem | None:
    return find(loaded.window.contentItem(), lambda i: kind(i) == "ProviderSignInSteps")


def shown(loaded: Loaded, test: Any) -> list[QQuickItem]:
    """What the steps show that passes ``test``."""
    found = steps(loaded)
    return find_all(found, test) if found is not None else []


def button(loaded: Loaded, text: str) -> QQuickItem:
    (found,) = shown(
        loaded, lambda i: kind(i) in ("AppButton", "ExternalButton") and i.property("text") == text
    )
    return found


def heading(loaded: Loaded) -> str:
    (found,) = shown(loaded, lambda i: kind(i) == "UiText" and accessible(i).role == Role.Heading)
    return found.property("text")


def drain(qtbot: QtBot, loaded: Loaded) -> None:
    """Wait until the answers the runner had on its way reached the Qt thread: one submitted
    later answers after them."""
    done: list[bool] = []

    async def nothing() -> None:
        return None

    loaded.view_models.runner.submit(nothing(), lambda _: done.append(True))
    qtbot.waitUntil(lambda: bool(done), timeout=WAIT)


def focused_field(loaded: Loaded) -> str:
    """The accessible name of the text field with the focus, "" for anything else. Qt tells
    screen readers no name for a password field, only that it is one: "password" here."""
    item = loaded.focused()
    if kind(item) != "AppTextField":
        return ""
    interface = QAccessible.queryAccessibleInterface(item)
    if interface is not None and interface.state().passwordEdit:
        return "password"
    return accessible(item).name


def to_sign_in(qtbot: QtBot, loaded: Loaded, provider: FakeProvider) -> None:
    """The address typed into the first step, and 验证服务商. These windows have no provider
    list, so the step offers the address field once the list has failed."""
    page(qtbot, loaded)
    qtbot.waitUntil(lambda: bool(shown(loaded, lambda i: kind(i) == "AppTextField")), timeout=WAIT)
    (field,) = shown(loaded, lambda i: kind(i) == "AppTextField")
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.type(qtbot, provider.base)
    loaded.key(qtbot, Qt.Key.Key_Return)  # 验证服务商
    vm = loaded.view_models.provider_sign_in
    qtbot.waitUntil(lambda: vm.property("step") == "sign_in", timeout=WAIT)


@pytest.mark.usefixtures("screen_reader")
def test_signing_in_and_picking_by_keyboard_alone(
    qtbot: QtBot, provider: FakeProvider, loaded: Loaded
) -> None:
    vm = loaded.view_models.provider_sign_in
    page(qtbot, loaded)
    assert heading(loaded) == "登录服务商"
    # No account: the steps are the page, with nothing to put them away with.
    assert not shown(loaded, lambda i: i.property("text") == "取消")
    to_sign_in(qtbot, loaded, provider)
    qtbot.waitUntil(lambda: focused_field(loaded) == "邮箱或用户名", timeout=WAIT)
    assert heading(loaded) == "登录「示例服务商」"
    methods = shown(loaded, lambda i: kind(i) == "SegmentedControl")
    assert [accessible(m).name for m in methods] == ["登录方式"]
    back = button(loaded, "上一步")
    cancel = button(loaded, "取消")
    sign_in = button(loaded, "登录")
    # 上一步 sits apart at the left end of the button row.
    assert (
        back.mapToScene(back.boundingRect().topLeft()).x()
        < cancel.mapToScene(cancel.boundingRect().topLeft()).x()
    )
    assert not sign_in.isEnabled()

    loaded.type(qtbot, EMAIL)
    loaded.key(qtbot, Qt.Key.Key_Tab)
    assert focused_field(loaded) == "password"
    loaded.type(qtbot, "wrong password")
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: vm.property("passwordError") != "", timeout=WAIT)
    # The error is under the field and in its description; the field has the focus back,
    # its text selected to be typed over.
    qtbot.waitUntil(lambda: focused_field(loaded) == "password", timeout=WAIT)
    error = vm.property("passwordError")
    assert accessible(loaded.focused()).description == error
    assert shown(loaded, lambda i: kind(i) == "AccessibleText" and i.property("text") == error)
    loaded.type(qtbot, PASSWORD)
    loaded.key(qtbot, Qt.Key.Key_Return)

    # Profiles are in use already: the subscriptions to pick from.
    qtbot.waitUntil(lambda: vm.property("step") == "pick", timeout=WAIT)
    assert heading(loaded) == "选择要使用的订阅"
    qtbot.waitUntil(lambda: accessible(loaded.focused()).role == Role.List, timeout=WAIT)
    picker = loaded.focused()
    assert accessible(picker).name == "订阅"
    assert loaded.focus_ring(picker) is not None
    assert vm.property("selected") == 8  # the most left
    rows = {
        accessible(r).name: r
        for r in shown(loaded, lambda i: accessible(i).role == Role.RadioButton)
    }
    assert sorted(rows) == ["专业版", "加速版", "基础版", "畅享版"]
    assert accessible(rows["畅享版"]).checked
    assert not rows["基础版"].isEnabled()
    assert accessible(rows["专业版"]).description.startswith("有效" + COMMA + "已用 10.0 / 100 GB")

    heard = loaded.announcements()
    loaded.key(qtbot, Qt.Key.Key_Up)
    assert vm.property("selected") == 7
    loaded.key(qtbot, Qt.Key.Key_Up)  # the first: it stays
    assert vm.property("selected") == 7
    loaded.key(qtbot, Qt.Key.Key_Down)
    loaded.key(qtbot, Qt.Key.Key_Down)  # past 基础版, which cannot be used
    assert vm.property("selected") == 12
    assert loaded.focused() is picker
    assert [h.split(COMMA)[0] for h in heard] == ["专业版", "畅享版", "加速版"]

    # The list, then each 续费 of what cannot be used, then the buttons.
    loaded.key(qtbot, Qt.Key.Key_Tab)
    renew = loaded.focused()
    assert kind(renew) == "ExternalButton"
    assert accessible(renew).name == "续费 基础版（在浏览器中打开）"  # noqa: RUF001
    assert loaded.focus_ring(renew) is not None
    loaded.key(qtbot, Qt.Key.Key_Tab)
    assert loaded.focused().property("text") == "稍后"
    loaded.key(qtbot, Qt.Key.Key_Tab)
    assert loaded.focused().property("text") == "使用"

    loaded.key(qtbot, Qt.Key.Key_Return)  # 使用
    qtbot.waitUntil(lambda: not vm.property("active"), timeout=WAIT)
    twelve = next(p for p in loaded.view_models.library.snapshot().profiles if p.remote_id == 12)
    assert loaded.view_models.library.snapshot().active == twelve.id

    # The account's section now, and 添加服务商 under it, which has the focus.
    qtbot.waitUntil(lambda: loaded.focused_text() == "添加服务商", timeout=WAIT)
    assert steps(loaded) is None
    add = loaded.focused()

    # 添加服务商 opens the steps under the section, now with 取消; Esc puts them away and
    # gives the focus back.
    loaded.key(qtbot, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: focused_field(loaded) == "服务商地址", timeout=WAIT)
    assert not add.isVisible()
    assert button(loaded, "取消").isVisible()
    loaded.key(qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: loaded.focused() is add, timeout=WAIT)
    assert steps(loaded) is None
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_esc_cancels_even_while_waiting(
    qtbot: QtBot, provider: FakeProvider, loaded: Loaded
) -> None:
    vm = loaded.view_models.provider_sign_in
    accounts = loaded.view_models.library.accounts
    real = accounts.sign_in_password
    finished = threading.Event()

    async def signing_in(*args: Any) -> Any:
        try:
            return await real(*args)
        finally:
            finished.set()

    accounts.sign_in_password = signing_in  # type: ignore[method-assign]
    to_sign_in(qtbot, loaded, provider)
    qtbot.waitUntil(lambda: focused_field(loaded) == "邮箱或用户名", timeout=WAIT)
    loaded.type(qtbot, EMAIL)
    loaded.key(qtbot, Qt.Key.Key_Tab)
    loaded.type(qtbot, PASSWORD)
    gate = provider.hold("sign_in_email")
    loaded.key(qtbot, Qt.Key.Key_Return)  # 登录
    qtbot.waitUntil(lambda: vm.property("busy"), timeout=WAIT)
    assert not button(loaded, "正在登录…").isEnabled()
    assert not any(f.isEnabled() for f in shown(loaded, lambda i: kind(i) == "AppTextField"))

    loaded.key(qtbot, Qt.Key.Key_Escape)
    assert not vm.property("active")
    # With no account, the steps start again at the address, which has the focus.
    qtbot.waitUntil(lambda: focused_field(loaded) == "服务商地址", timeout=WAIT)
    gate.set()
    qtbot.waitUntil(finished.is_set, timeout=WAIT)
    drain(qtbot, loaded)
    # The sign-in's answer was dropped: no account, nothing open again.
    assert not vm.property("active")
    assert vm.property("step") == "address"
    assert not loaded.view_models.account.property("hasAccounts")
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_a_provider_link_opens_the_steps_on_verify(
    qtbot: QtBot, provider: FakeProvider, loaded: Loaded
) -> None:
    loaded.view_models.shell.setPage("home")
    url = quote("https://example.com", safe="")
    loaded.view_models.open_link(f"openweir://provider?url={url}")
    assert loaded.view_models.shell.property("currentPage") == "accounts"
    assert loaded.view_models.provider_sign_in.property("address") == "https://example.com"
    qtbot.waitUntil(lambda: loaded.focused_text() == "验证服务商", timeout=WAIT)
    (field,) = shown(loaded, lambda i: kind(i) == "AppTextField")
    assert field.property("text") == "https://example.com"
    assert loaded.focus_ring(loaded.focused()) is None  # focused as the steps opened
    assert provider.requests == []  # nothing signs in by itself
    assert loaded.warnings == []


def test_link_import_for_a_provider_that_signs_in_on_the_web(
    qtbot: QtBot, provider: FakeProvider, loaded: Loaded
) -> None:
    provider.scenes = ["sign_in", "send_code"]
    provider.methods = [m for m in provider.methods if m["type"] == "email_otp"]
    vm = loaded.view_models.provider_sign_in
    to_sign_in(qtbot, loaded, provider)
    qtbot.waitUntil(lambda: loaded.focused_text() == "从链接导入", timeout=WAIT)
    assert shown(loaded, lambda i: i.property("text") == vm.property("unavailable"))
    assert not shown(loaded, lambda i: kind(i) == "AppTextField" and i.isVisible())
    assert not shown(loaded, lambda i: kind(i) == "SegmentedControl")

    loaded.key(qtbot, Qt.Key.Key_Return)  # 从链接导入
    # The subscriptions page's link form, its link field focused.
    qtbot.waitUntil(
        lambda: loaded.view_models.shell.property("currentPage") == "profiles", timeout=WAIT
    )
    assert not vm.property("active")
    qtbot.waitUntil(lambda: kind(loaded.focused()) == "AppTextField", timeout=WAIT)
    qtbot.wait(250)
    focused = loaded.focused()
    assert kind(focused) == "AppTextField"
    assert focused.property("text") == ""
    assert focused.property("placeholderText")
    assert loaded.item(lambda i: kind(i) == "ProfilesPage").property("importOpen")
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_no_subscriptions_offers_the_plans(
    qtbot: QtBot, provider: FakeProvider, loaded: Loaded, browser: list[str]
) -> None:
    provider.subscriptions = {
        k: v for k, v in provider.subscriptions.items() if v["userId"] != "user-1"
    }
    vm = loaded.view_models.provider_sign_in
    to_sign_in(qtbot, loaded, provider)
    vm.signInPassword(EMAIL, PASSWORD)
    qtbot.waitUntil(lambda: vm.property("step") == "empty", timeout=WAIT)
    qtbot.waitUntil(lambda: loaded.focused_text() == "完成", timeout=WAIT)
    assert heading(loaded) == "这个账户还没有订阅"
    plans = button(loaded, "选购套餐")
    assert kind(plans) == "ExternalButton"
    loaded.key(qtbot, Qt.Key.Key_Backtab)  # 完成 is last: 选购套餐 before it
    assert loaded.focused() is plans
    assert accessible(plans).name == "选购套餐（在浏览器中打开）"  # noqa: RUF001
    loaded.key(qtbot, Qt.Key.Key_Space)
    assert browser == [f"{provider.base}/plans"]
    loaded.key(qtbot, Qt.Key.Key_Tab)
    assert loaded.focused().property("text") == "完成"
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: not vm.property("active"), timeout=WAIT)
    qtbot.waitUntil(lambda: loaded.focused_text() == "添加服务商", timeout=WAIT)


@pytest.mark.parametrize("loaded", ["zh", "en"], indirect=True)
def test_every_step_fits_the_smallest_window(
    qtbot: QtBot, provider: FakeProvider, loaded: Loaded
) -> None:
    provider.users["user-1"].totp = "246810"
    window = loaded.window
    window.setWidth(window.minimumWidth())
    window.setHeight(window.minimumHeight())
    vm = loaded.view_models.provider_sign_in
    page(qtbot, loaded)

    # The page scrolls; nothing is cut short, or runs past the page's right edge.
    accounts = loaded.item(lambda i: kind(i) == "AccountsPage")
    right = accounts.mapRectToScene(QRectF(0, 0, accounts.width(), accounts.height())).right()

    def fits() -> None:
        qtbot.wait(100)
        for item in shown(loaded, lambda i: bool(i.property("text"))):
            if kind(item) == "AppTextField":
                continue
            edge = item.mapRectToScene(QRectF(0, 0, item.width(), item.height())).right()
            assert edge <= right, item.property("text")
            assert not item.property("truncated"), item.property("text")

    fits()
    vm.start()
    vm.submitAddress(provider.base)
    qtbot.waitUntil(lambda: vm.property("step") == "sign_in", timeout=WAIT)
    fits()
    vm.setMethod("email_code")
    fits()
    vm.setMethod("password")
    vm.signInPassword(EMAIL, PASSWORD)
    qtbot.waitUntil(lambda: vm.property("step") == "two_factor", timeout=WAIT)
    fits()
    vm.verify("246810")
    qtbot.waitUntil(lambda: vm.property("step") == "pick", timeout=WAIT)
    fits()
    vm.later()
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_the_code_takes_as_many_digits_as_the_provider_sends(
    qtbot: QtBot, provider: FakeProvider, loaded: Loaded
) -> None:
    """The provider says how long its email codes are (docs/accounts.md §7.1, ``otpLength``)."""
    provider.methods[2]["options"] = {"otpLength": 8}
    vm = loaded.view_models.provider_sign_in
    to_sign_in(qtbot, loaded, provider)
    vm.setMethod("email_code")
    vm.sendCode(EMAIL)
    qtbot.waitUntil(lambda: vm.property("codeSent"), timeout=WAIT)
    (field,) = shown(
        loaded,
        lambda i: kind(i) == "AppTextField" and accessible(i).name == "验证码" and i.isVisible(),
    )
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.type(qtbot, "1234567890")
    assert field.property("text") == "12345678"
    # Pasted from the email, with the spaces around it.
    clipboard = QGuiApplication.clipboard()
    original = clipboard.text()
    try:
        field.setProperty("text", "")
        clipboard.setText(" 87654321\t")
        QTest.keySequence(loaded.window, QKeySequence(QKeySequence.StandardKey.Paste))
        assert field.property("text").strip() == "87654321"
    finally:
        clipboard.setText(original)


# -- the built-in provider list ----------------------------------------------------------------
@pytest.fixture
def providers() -> SimulatedProviderList:
    return SimulatedProviderList()


@pytest.fixture
def added(request: pytest.FixtureRequest) -> bool:
    """Whether the list has 示例服务商 B, whose account is here already. Parametrize
    indirectly."""
    return getattr(request, "param", False)


# Refuses connections: the account's sync on start reaches no network.
ADDED = "https://127.0.0.1:1"


@pytest.fixture
def listing(
    qtbot: QtBot,
    tmp_path: Path,
    providers: SimulatedProviderList,
    added: bool,
    appearance: Appearance,
) -> Iterator[Loaded]:
    """The main window, in Chinese, with the example providers as the built-in list."""
    store = ProfileStore(tmp_path)
    seed_profiles(store, time.time())
    if added:
        listed = EXAMPLE_PROVIDERS["providers"]
        providers.document = {"providers": [*listed, {"name": "示例服务商 B", "url": ADDED}]}
        record = ProviderStore(store.database).add(ADDED, "示例服务商 B", EMAIL, "user-1")
        ProviderTokens(KeyringCredentials()).save(record.id, ProviderToken("token", "user-1"))
    with ui_language("zh"):
        view_models = compose(
            SimulatedHost(),
            store,
            SimulatedFetcher(),
            appearance=appearance,
            updater=offline_updater(tmp_path),
            provider_list=providers,
        )
        engine = QQmlApplicationEngine()
        warnings: list[str] = []
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        try:
            assert load_ui(engine, view_models)
            (window,) = engine.rootObjects()
            assert isinstance(window, QQuickWindow)
            view_models.start()
            yield Loaded(view_models, engine, window, warnings)
        finally:
            view_models.shutdown()
            for root in engine.rootObjects():
                root.deleteLater()
            del engine


class Probes:
    """Stands in for probing an address: records it and refuses it as no OpenWeir provider,
    so that a provider chosen from the list reaches no network."""

    def __init__(self) -> None:
        self.addresses: list[str] = []

    async def __call__(self, address: str) -> Probe:
        self.addresses.append(address)
        raise ProviderError(PROVIDER_NOT_OPENWEIR, "not OpenWeir")


def provider_list(loaded: Loaded) -> QQuickItem:
    (found,) = shown(loaded, lambda i: kind(i) == "ProviderList")
    return found


@pytest.mark.usefixtures("screen_reader")
@pytest.mark.parametrize("added", [True], indirect=True)
def test_the_list_by_keyboard_alone(
    qtbot: QtBot, listing: Loaded, providers: SimulatedProviderList
) -> None:
    loaded = listing
    vm = loaded.view_models.provider_sign_in
    probes = Probes()
    loaded.view_models.library.accounts.probe = probes  # type: ignore[method-assign]
    # An account is here: 添加服务商 opens the steps on the list, fetched now.
    loaded.view_models.shell.setPage("accounts")

    def add_button() -> QQuickItem | None:
        return find(
            loaded.window.contentItem(),
            lambda i: kind(i) == "AppButton" and i.property("text") == "添加服务商",
        )

    qtbot.waitUntil(lambda: add_button() is not None, timeout=WAIT)
    add = add_button()
    assert add is not None
    add.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.key(qtbot, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: vm.property("providersState") == "ready", timeout=WAIT)
    assert (
        providers.asked[0]
        == "https://raw.githubusercontent.com/openweir/assets/main/providers.json"
    )
    assert heading(loaded) == "登录服务商"
    # The list has the focus, on the first provider; the one with an account is dimmed,
    # 已添加, and skipped.
    qtbot.waitUntil(lambda: kind(loaded.focused()) == "ProviderList", timeout=WAIT)
    box = accessible(loaded.focused())
    assert (box.role, box.name) == (Role.List, "服务商")
    assert [row["added"] for row in vm.property("providers")] == [False, False, False, True]
    assert {"示例云", "panel.example.com", "示例服务商 B", "127.0.0.1:1", "已添加"} <= {
        i.property("text") for i in shown(loaded, lambda i: kind(i) in ("UiText", "Badge"))
    }
    dimmed = [i for i in shown(loaded, lambda i: accessible(i).description == "已添加")]
    assert len(dimmed) == 1
    assert not dimmed[0].isEnabled()
    heard = loaded.announcements()
    for _ in range(3):
        loaded.key(qtbot, Qt.Key.Key_Down)
    assert heard == [f"示例服务商 A{COMMA}a.example.net", f"Example Networks{COMMA}example.org"]
    loaded.key(qtbot, Qt.Key.Key_Up)
    loaded.key(qtbot, Qt.Key.Key_Up)
    assert heard[-1] == f"示例云{COMMA}panel.example.com"
    # Enter chooses it: its origin is probed, in the address field, which says why not.
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: probes.addresses == ["https://panel.example.com"], timeout=WAIT)
    qtbot.waitUntil(lambda: focused_field(loaded) == "服务商地址", timeout=WAIT)
    assert loaded.focused().property("text") == "https://panel.example.com"
    assert vm.property("addressError") != ""
    # 从服务商列表选择 goes back to it.
    (back,) = shown(
        loaded, lambda i: kind(i) == "LinkButton" and i.property("text") == "从服务商列表选择"
    )
    loaded.click(qtbot, back)
    qtbot.waitUntil(lambda: kind(loaded.focused()) == "ProviderList", timeout=WAIT)
    # The search narrows it; Enter there chooses the first match.
    search = loaded.item(lambda i: kind(i) == "SearchField" and i.isVisible())
    search.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    loaded.type(qtbot, "EXAMPLE.ORG")
    assert [row["name"] for row in vm.property("providers")] == ["Example Networks"]
    loaded.key(qtbot, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: probes.addresses[-1:] == ["https://example.org"], timeout=WAIT)
    # Esc puts the steps away.
    qtbot.waitUntil(lambda: focused_field(loaded) == "服务商地址", timeout=WAIT)
    loaded.key(qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not vm.property("active"), timeout=WAIT)
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_the_list_loading_and_typing_the_address_meanwhile(
    qtbot: QtBot, listing: Loaded, providers: SimulatedProviderList
) -> None:
    loaded = listing
    vm = loaded.view_models.provider_sign_in
    providers.ready.clear()
    page(qtbot, loaded)
    qtbot.waitUntil(lambda: bool(providers.asked), timeout=WAIT)
    assert vm.property("providersState") == "loading"
    # Placeholder rows after a moment, and what is going on under them; no search yet.
    box = provider_list(loaded)
    qtbot.waitUntil(
        lambda: any(
            kind(i) == "QQuickColumn" and i.property("opacity") == 1
            for i in find_all(box, lambda i: True)
        ),
        timeout=WAIT,
    )
    assert shown(loaded, lambda i: i.property("text") == "正在获取服务商列表…")
    (search,) = shown(loaded, lambda i: kind(i) == "SearchField")
    assert not search.isEnabled()
    # 手动输入服务商地址 needs no list.
    (manual,) = shown(
        loaded, lambda i: i.property("text") == "手动输入服务商地址" and kind(i) != "UiText"
    )
    loaded.click(qtbot, manual)
    assert vm.property("manual")
    qtbot.waitUntil(lambda: focused_field(loaded) == "服务商地址", timeout=WAIT)
    assert shown(loaded, lambda i: i.property("text") == "服务商的网站或面板地址")
    assert not shown(loaded, lambda i: kind(i) == "ProviderList")
    loaded.type(qtbot, "panel.example")
    # The list comes meanwhile: the field stays, with what was typed and the focus.
    providers.ready.set()
    qtbot.waitUntil(lambda: vm.property("providersState") == "ready", timeout=WAIT)
    qtbot.wait(100)
    assert focused_field(loaded) == "服务商地址"
    assert loaded.focused().property("text") == "panel.example"
    assert loaded.warnings == []


@pytest.mark.usefixtures("screen_reader")
def test_a_list_that_cannot_be_had_offers_the_address_and_a_retry(
    qtbot: QtBot, listing: Loaded, providers: SimulatedProviderList
) -> None:
    loaded = listing
    vm = loaded.view_models.provider_sign_in
    providers.error = OSError("offline")
    page(qtbot, loaded)
    qtbot.waitUntil(lambda: vm.property("providersState") == "failed", timeout=WAIT)
    assert len(providers.asked) == 6  # GitHub and the five CDNs
    # A warning, since the address field is the way on, with 重试; the field has the focus.
    (banner,) = shown(loaded, lambda i: kind(i) == "Banner")
    assert banner.property("tone") == "warning"
    assert accessible(banner).name == f"服务商列表暂时获取不到{COMMA}可以直接填写服务商地址"
    (field,) = shown(loaded, lambda i: kind(i) == "AppTextField")
    assert accessible(field).name == "服务商地址"
    assert not shown(loaded, lambda i: kind(i) in ("ProviderList", "SearchField"))
    assert button(loaded, "验证服务商")
    # 重试: loading, then the list.
    providers.error = None
    retry = button(loaded, "重试")
    loaded.click(qtbot, retry)
    qtbot.waitUntil(lambda: vm.property("providersState") == "ready", timeout=WAIT)
    qtbot.waitUntil(lambda: bool(shown(loaded, lambda i: kind(i) == "ProviderList")), timeout=WAIT)
    assert not shown(loaded, lambda i: kind(i) == "Banner")
    assert [row["name"] for row in vm.property("providers")] == [
        "示例云",
        "示例服务商 A",
        "Example Networks",
    ]
    # The example provider's logo shows once it is on disk.
    qtbot.waitUntil(lambda: vm.property("providers")[0]["logo"] != "", timeout=WAIT)
    assert loaded.warnings == []


def test_a_providers_mark_is_as_tall_as_its_name_and_host(
    qtbot: QtBot, listing: Loaded, providers: SimulatedProviderList
) -> None:
    """DESIGN.md "标题旁的标记与 Logo": as tall as a Chinese name over a Chinese host, which
    are the tallest two lines, and centred on shorter Latin ones; 8px above and below."""
    loaded = listing
    vm = loaded.view_models.provider_sign_in
    page(qtbot, loaded)
    qtbot.waitUntil(lambda: vm.property("providersState") == "ready", timeout=WAIT)
    box = provider_list(loaded)
    qtbot.waitUntil(
        lambda: bool(find_all(box, lambda i: i.objectName() == "providerMark")), timeout=WAIT
    )
    marks = find_all(box, lambda i: i.objectName() == "providerMark" and i.isVisible())
    assert marks
    for mark in marks:
        assert mark.height() == mark.width() == 35  # DESIGN.md mark-size
        assert mark.parentItem().parentItem().height() == 35 + 16
        lines = find(mark.parentItem(), lambda i: i.objectName() == "providerLines")
        assert lines is not None
        assert lines.height() <= mark.height()
        middle = mark.mapToScene(QPointF(0, mark.height() / 2)).y()
        assert abs(lines.mapToScene(QPointF(0, lines.height() / 2)).y() - middle) <= 0.5
    assert loaded.warnings == []
