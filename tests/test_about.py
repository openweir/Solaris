"""The settings page's 关于 group: updates against a fake GitHub, the automatic checks, the
diagnostics archive and the license list (docs/release.md)."""

# The UI copy asserted here uses fullwidth punctuation, as the ViewModels write it.
# ruff: noqa: RUF001

from __future__ import annotations

import asyncio
import json
import threading
import zipfile
from collections.abc import Iterator
from dataclasses import fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QObject
from pytestqt.qtbot import QtBot

from openweir import __version__, diagnostics
from openweir.host.base import HostError, HostInfo, HostStatus, LogEntry
from openweir.models.credentials import KeyringCredentials, ProviderToken, ProviderTokens
from openweir.models.provider.store import ProviderStore
from openweir.models.routing import Plan, PlanRule, RoutingStore
from openweir.models.settings import Settings
from openweir.models.store import ProfileStore
from openweir.update.releases import ReleaseSource, UpdateError
from openweir.update.updater import Check, Downloaded, Updater
from openweir.viewmodels import about as about_module
from openweir.viewmodels.about import AboutViewModel
from openweir.viewmodels.composition import ViewModels, compose
from tests.support.releases import (
    FakeChecksumsVerifier,
    FakeGitHub,
    FakeVerifier,
    fake_github,
    offline_updater,
)
from tests.support.simulated import CORE_VERSION, SimulatedFetcher, SimulatedHost, seed_profiles

NOW = datetime(2026, 10, 30, 9).timestamp()
DMG = "OpenWeir-1.1.0-macos-universal.dmg"
EXE = "OpenWeir-1.1.0-windows-x64-setup.exe"
DEB = "OpenWeir-1.1.0-linux-x64.deb"
SECRET_OVERRIDE = "prepend-rules:\n  - DOMAIN,override-secret.example.net,DIRECT\n"
SECRET_RULE = "plan-secret.example.net"
SECRET_HOST = "provider-secret.example.com"


def prop(view_model: QObject, name: str) -> Any:
    return view_model.property(name)


@pytest.fixture
def github() -> Iterator[FakeGitHub]:
    with fake_github() as server:
        server.add(DMG, b"disk image " * 50_000)
        server.add(EXE, b"MZ" + b"installer " * 50_000)
        server.add(DEB, b"!<arch>\n" + b"package " * 50_000)
        server.add_checksums(DMG, EXE, DEB)
        server.add("SHA256SUMS.sig", bytes(64))  # FakeChecksumsVerifier takes it
        yield server


@pytest.fixture
def built(qtbot: QtBot, tmp_path: Path) -> Iterator[ViewModels]:
    store = ProfileStore(tmp_path)
    seed_profiles(store, NOW)
    view_models = compose(
        SimulatedHost(),
        store,
        SimulatedFetcher(),
        lambda: NOW,
        updater=offline_updater(tmp_path),
    )
    view_models.runner.start()
    yield view_models
    view_models.shutdown()


class Opened:
    def __init__(self, result: bool = True) -> None:
        self.paths: list[Path] = []
        self.result = result

    def __call__(self, path: Path) -> bool:
        self.paths.append(path)
        return self.result


def about_for(
    built: ViewModels,
    updater: Updater,
    opener: Opened | None = None,
    logs: list[LogEntry] | None = None,
    **options: Any,
) -> AboutViewModel:
    return AboutViewModel(
        updater,
        built.settings_store,
        built.host,
        built.library,
        built.runner,
        lambda: logs or [],
        clock=lambda: NOW,
        opener=opener or Opened(),
        **options,
    )


def updater_for(
    github: FakeGitHub,
    tmp_path: Path,
    verifier: FakeVerifier | None = None,
    *,
    current: str = "1.0.0",
    system: str = "darwin",
    machine: str = "arm64",
    package_format: str | None = None,
) -> Updater:
    return Updater(
        tmp_path / "data",
        ReleaseSource(github.latest_url),
        verifier or FakeVerifier(),
        current=current,
        system=system,
        machine=machine,
        package_format=package_format,
    )


def settle(qtbot: QtBot, about: AboutViewModel, *states: str) -> None:
    qtbot.waitUntil(lambda: prop(about, "updateState") in states, timeout=5000)


# -- update ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("system", "machine", "installer", "hint", "tunnel"),
    [
        # A disk image: OpenWeir quits as 退出 OpenWeir does, disconnecting first (D41).
        ("darwin", "arm64", DMG, "磁盘映像", "stopped"),
        # Windows' installer: the service keeps the tunnel through the upgrade.
        ("win32", "AMD64", EXE, "管理员权限", "running"),
    ],
)
def test_update_from_check_to_install(
    qtbot: QtBot,
    built: ViewModels,
    github: FakeGitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    system: str,
    machine: str,
    installer: str,
    hint: str,
    tunnel: str,
) -> None:
    opened = Opened()
    about = built.about
    monkeypatch.setattr(
        about, "_updater", updater_for(github, tmp_path, system=system, machine=machine)
    )
    monkeypatch.setattr(about, "_opener", opened)
    assert prop(about, "version") == "1.0.0"
    assert prop(about, "updateButton") == "检查更新"
    assert prop(about, "updateStatus") == ""

    about.runUpdateAction()
    assert prop(about, "updateButton") == "正在检查…"
    assert not prop(about, "updateButtonEnabled")
    settle(qtbot, about, "available")
    assert prop(about, "updateStatus") == "有新版本 1.1.0"
    assert prop(about, "updateButton") == "下载"
    assert prop(about, "releaseUrl").endswith("/releases/tag/v1.1.0")

    about.runUpdateAction()
    settle(qtbot, about, "ready")
    assert prop(about, "updateStatus") == "1.1.0 已下载并通过校验"
    assert prop(about, "updateButton") == "打开安装包…"

    with (
        qtbot.assertNotEmitted(built.desktop.quitRequested),
        qtbot.waitSignal(about.installRequested),
    ):
        about.runUpdateAction()
    assert opened.paths == []  # nothing opens before the user confirms
    assert prop(about, "installTitle") == "打开 OpenWeir 1.1.0 的安装包？"
    assert hint in prop(about, "installMessage")
    assert "退出" in prop(about, "installMessage")
    with qtbot.waitSignal(built.desktop.quitRequested):
        about.confirmInstall()
        assert not prop(about, "updateButtonEnabled")
        about.confirmInstall()
    assert opened.paths == [tmp_path / "data" / "updates" / installer]
    assert asyncio.run(built.host.get_status()).state == tunnel


def test_the_disk_image_opens_again_when_quitting_does_not_go_ahead(
    qtbot: QtBot,
    built: ViewModels,
    github: FakeGitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The disconnect before quitting fails and the user stays in OpenWeir."""
    about, desktop = built.about, built.desktop
    monkeypatch.setattr(about, "_updater", updater_for(github, tmp_path))
    monkeypatch.setattr(about, "_opener", Opened())

    async def refused() -> None:
        raise HostError("core_unresponsive", "the core did not answer")

    monkeypatch.setattr(built.host, "stop", refused)
    about.runUpdateAction()
    settle(qtbot, about, "available")
    about.runUpdateAction()
    settle(qtbot, about, "ready")
    with qtbot.waitSignal(desktop.quitFailed):
        about.confirmInstall()
    desktop.cancelQuit()
    assert asyncio.run(built.host.get_status()).state == "running"
    assert prop(about, "updateState") == "ready"
    assert prop(about, "updateButton") == "打开安装包…"
    assert prop(about, "updateButtonEnabled")


@pytest.mark.parametrize("signed", [True, False])
def test_windows_says_what_its_installer_does(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path, signed: bool
) -> None:
    verifier = FakeVerifier(signed=signed)
    update = updater_for(github, tmp_path, verifier, system="win32", machine="AMD64")
    about = about_for(built, update)
    about.checkForUpdates()
    settle(qtbot, about, "available")
    about.runUpdateAction()
    settle(qtbot, about, "ready")
    message = prop(about, "installMessage")
    assert "管理员权限" in message
    # An unsigned installer (a build without a signer) says so, and what Windows shows for it.
    assert ("安装包未签名" in message) is not signed
    assert ("未知发布者" in message) is not signed


def test_already_current(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path
) -> None:
    about = about_for(built, updater_for(github, tmp_path, current="1.1.0"))
    about.checkForUpdates()
    settle(qtbot, about, "latest")
    assert prop(about, "updateStatus") == "已是最新版本 · 刚刚检查"
    assert prop(about, "updateButton") == "检查更新"
    assert prop(about, "releaseUrl") == ""


def test_nothing_released_yet(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path
) -> None:
    github.status = 404
    about = about_for(built, updater_for(github, tmp_path))
    about.checkForUpdates()
    settle(qtbot, about, "latest")
    assert not prop(about, "updateFailed")


def test_no_installer_for_this_machine(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path
) -> None:
    about = about_for(built, updater_for(github, tmp_path, system="linux", machine="x86_64"))
    about.checkForUpdates()
    settle(qtbot, about, "unavailable")
    assert prop(about, "updateStatus") == "有新版本 1.1.0 · 这个版本没有适合本机的安装包"
    assert prop(about, "updateButton") == "检查更新"
    assert prop(about, "releaseUrl")  # the notes are still worth reading


@pytest.mark.parametrize(
    ("setup", "status"),
    [
        (lambda github: setattr(github, "status", 500), "检查更新失败：HTTP 500"),
        (lambda github: setattr(github, "tag", "nightly"), "发布的版本号无法识别"),
    ],
)
def test_check_failures(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path, setup: Any, status: str
) -> None:
    setup(github)
    about = about_for(built, updater_for(github, tmp_path))
    about.checkForUpdates()
    settle(qtbot, about, "failed")
    assert prop(about, "updateFailed")
    assert prop(about, "updateStatus") == status
    assert prop(about, "updateButton") == "检查更新"


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (
            UpdateError("signer_mismatch", "TeamIdentifier=X"),
            "安装包不是由 OpenWeir 的开发者签名的",
        ),
        (
            UpdateError("signature_invalid", "code object is not signed at all"),
            "安装包的签名无效：code object is not signed at all",
        ),
    ],
)
def test_rejected_signature(
    qtbot: QtBot,
    built: ViewModels,
    github: FakeGitHub,
    tmp_path: Path,
    error: UpdateError,
    status: str,
) -> None:
    update = updater_for(github, tmp_path, FakeVerifier(error))
    about = about_for(built, update)
    about.checkForUpdates()
    settle(qtbot, about, "available")
    about.runUpdateAction()
    settle(qtbot, about, "failed")
    assert prop(about, "updateStatus") == status
    assert list(update.directory.iterdir()) == []


def test_checksum_mismatch(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path
) -> None:
    github.add_checksums(DMG, wrong=DMG)
    about = about_for(built, updater_for(github, tmp_path))
    about.checkForUpdates()
    settle(qtbot, about, "available")
    about.runUpdateAction()
    settle(qtbot, about, "failed")
    assert prop(about, "updateStatus") == "下载的文件与校验和不符"


def test_a_swapped_installer_is_not_opened(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path
) -> None:
    opened = Opened()
    about = about_for(built, updater_for(github, tmp_path), opened)
    about.checkForUpdates()
    settle(qtbot, about, "available")
    about.runUpdateAction()
    settle(qtbot, about, "ready")
    (tmp_path / "data" / "updates" / DMG).write_bytes(b"something else")
    with qtbot.assertNotEmitted(about.installerOpened):
        about.confirmInstall()
        settle(qtbot, about, "failed")
    assert prop(about, "updateStatus") == "下载的文件与校验和不符"
    assert opened.paths == []


def test_the_system_cannot_open_it(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path
) -> None:
    about = about_for(built, updater_for(github, tmp_path), Opened(result=False))
    about.checkForUpdates()
    settle(qtbot, about, "available")
    about.runUpdateAction()
    settle(qtbot, about, "ready")
    with qtbot.assertNotEmitted(about.installerOpened):
        about.confirmInstall()
        settle(qtbot, about, "failed")
    assert prop(about, "updateStatus") == f"无法打开安装包：{DMG}"


class SlowDownload(Updater):
    """Waits in the download until it is cancelled."""

    started = threading.Event()

    def download(
        self, check: Check, progress: Any = None, cancelled: Any = None, verifying: Any = None
    ) -> Downloaded:
        progress(1, 100)
        self.started.set()
        cancelled.wait(5)
        raise UpdateError("cancelled")


def test_cancel_a_download(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path
) -> None:
    update = SlowDownload(
        tmp_path,
        ReleaseSource(github.latest_url),
        FakeVerifier(),
        current="1.0.0",
        system="darwin",
        machine="arm64",
    )
    about = about_for(built, update)
    about.checkForUpdates()
    settle(qtbot, about, "available")
    about.runUpdateAction()
    qtbot.waitUntil(lambda: prop(about, "updateStatus") == "正在下载 1%")
    assert prop(about, "updateButton") == "取消"
    about.runUpdateAction()
    settle(qtbot, about, "available")
    assert prop(about, "updateButton") == "下载"


def test_start_clears_old_downloads(qtbot: QtBot, built: ViewModels, tmp_path: Path) -> None:
    update = offline_updater(tmp_path / "data")
    update.directory.mkdir(parents=True)
    (update.directory / "OpenWeir-1.0.0-macos-universal.dmg").write_bytes(b"old")
    built.settings_store.update(update_check=False)
    about = about_for(built, update)
    about.start()
    qtbot.waitUntil(lambda: not any(update.directory.iterdir()))
    about.stop()


# -- Linux -------------------------------------------------------------------------------------


class Installs:
    """The service's install helper as the UI starts it (update/linux.py)."""

    def __init__(self, result: bool = True) -> None:
        self.started: list[tuple[Path, Path, Path]] = []
        self.result = result

    def __call__(self, package: Path, checksums: Path, signature: Path) -> bool:
        self.started.append((package, checksums, signature))
        return self.result


def linux_updater(github: FakeGitHub, tmp_path: Path) -> Updater:
    return updater_for(
        github,
        tmp_path,
        FakeChecksumsVerifier(),
        system="linux",
        machine="x86_64",
        package_format="deb",
    )


def test_linux_installs_through_the_services_helper(
    qtbot: QtBot,
    built: ViewModels,
    github: FakeGitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installs, opened = Installs(), Opened()
    about = built.about
    monkeypatch.setattr(about, "_updater", linux_updater(github, tmp_path))
    monkeypatch.setattr(about, "_install_package", installs)
    monkeypatch.setattr(about, "_opener", opened)
    about.runUpdateAction()
    settle(qtbot, about, "available")
    about.runUpdateAction()
    settle(qtbot, about, "ready")
    assert prop(about, "updateButton") == "打开安装包…"
    message = prop(about, "installMessage")
    assert "管理员授权" in message
    assert "重新打开" in message
    # The service keeps the tunnel through the upgrade, as with Windows' installer: OpenWeir
    # leaves without disconnecting.
    with qtbot.waitSignal(built.desktop.quitRequested):
        about.confirmInstall()
    updates = tmp_path / "data" / "updates"
    assert installs.started == [(updates / DEB, updates / "SHA256SUMS", updates / "SHA256SUMS.sig")]
    assert opened.paths == []
    assert asyncio.run(built.host.get_status()).state == "running"


def test_linux_says_so_when_the_install_cannot_start(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path
) -> None:
    about = about_for(built, linux_updater(github, tmp_path), install_package=Installs(False))
    about.checkForUpdates()
    settle(qtbot, about, "available")
    about.runUpdateAction()
    settle(qtbot, about, "ready")
    with qtbot.assertNotEmitted(about.installerOpened):
        about.confirmInstall()
        settle(qtbot, about, "failed")
    assert prop(about, "updateStatus") == f"无法打开安装包：{DEB}"


def test_a_build_without_the_update_key_opens_the_release_page(
    qtbot: QtBot,
    built: ViewModels,
    github: FakeGitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A Linux build without OPENWEIR_LINUX_UPDATE_KEY has no verifier (D62).
    monkeypatch.setattr("openweir.update.updater.default_verifier", lambda system: None)
    update = Updater(
        tmp_path / "data",
        ReleaseSource(github.latest_url),
        current="1.0.0",
        system="linux",
        machine="x86_64",
        package_format="deb",
    )
    browsed: list[str] = []
    about = about_for(built, update, browse=lambda url: browsed.append(url) or True)
    about.checkForUpdates()
    settle(qtbot, about, "manual")
    assert prop(about, "updateStatus") == "有新版本 1.1.0 · 请从发布页下载安装包"
    assert prop(about, "updateButton") == "打开下载页"
    assert prop(about, "releaseUrl") == ""  # the button opens the same page
    about.runUpdateAction()
    assert browsed == ["https://github.com/openweir/Solaris/releases/tag/v1.1.0"]
    assert prop(about, "updateState") == "manual"
    assert not (tmp_path / "data" / "updates").exists()


@pytest.mark.parametrize(
    ("code", "state", "status", "failed"),
    [
        (0, "updated", "已更新到 1.0.0", False),
        (126, "not_installed", "已取消授权，更新没有安装", False),  # the user declined
        (127, "not_installed", "没有取得管理员授权，更新没有安装", True),
        (3, "not_installed", "安装包没有通过校验，更新没有安装", True),
        (4, "not_installed", "系统的包管理器没能装上更新，详见系统日志", True),
        (1, "not_installed", "更新没有安装（退出码 1）", True),
        (137, "not_installed", "更新没有安装（退出码 137）", True),
    ],
)
def test_the_ui_started_after_the_helper_says_how_it_went(
    qtbot: QtBot,
    built: ViewModels,
    github: FakeGitHub,
    tmp_path: Path,
    code: int,
    state: str,
    status: str,
    failed: bool,
) -> None:
    about = about_for(built, updater_for(github, tmp_path), update_result=code)
    assert prop(about, "updateState") == state
    assert prop(about, "updateStatus") == status
    assert prop(about, "updateFailed") is failed
    assert prop(about, "updateButton") == "检查更新"
    # An automatic check goes ahead from here.
    about._check_automatically()
    settle(qtbot, about, "available")


def test_the_ui_started_after_the_helper_opens_on_the_settings(
    qtbot: QtBot, tmp_path: Path
) -> None:
    def shown(update_result: int | None) -> str:
        store = ProfileStore(tmp_path / str(update_result))
        view_models = compose(
            SimulatedHost(),
            store,
            SimulatedFetcher(),
            lambda: NOW,
            updater=offline_updater(tmp_path),
            update_result=update_result,
        )
        try:
            return prop(view_models.shell, "currentPage")
        finally:
            view_models.shutdown()
            store.close()

    assert shown(None) == "home"
    assert shown(3) == "settings"


# -- automatic checks --------------------------------------------------------------------------


def test_checks_at_startup_and_on_schedule(
    qtbot: QtBot,
    built: ViewModels,
    github: FakeGitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(about_module, "STARTUP_CHECK_MS", 50)
    monkeypatch.setattr(about_module, "HOUR_MS", 100)  # one "day" is 2.4 s
    about = about_for(built, updater_for(github, tmp_path))
    about.start()
    settle(qtbot, about, "available")
    first = len(github.requests)
    assert first >= 1
    qtbot.waitUntil(lambda: len(github.requests) > first, timeout=5000)
    about.stop()


def test_automatic_checks_follow_the_settings(
    qtbot: QtBot,
    built: ViewModels,
    github: FakeGitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(about_module, "STARTUP_CHECK_MS", 50)
    built.settings_store.update(update_check=False)
    about = about_for(built, updater_for(github, tmp_path))
    about.start()
    qtbot.wait(200)
    assert github.requests == []  # off: no check at startup
    assert not prop(about, "autoCheck")

    about.setAutoCheck(True)  # turning it on checks at once
    settle(qtbot, about, "available")
    assert built.settings_store.current.update_check

    assert [o["label"] for o in prop(about, "intervalOptions")] == ["每天", "每 3 天", "每周"]
    assert prop(about, "checkInterval") == "24"
    about.setCheckInterval("168")
    assert built.settings_store.current.update_check_hours == 168
    assert prop(about, "checkInterval") == "168"
    about.setCheckInterval("12")  # not a choice
    assert built.settings_store.current.update_check_hours == 168
    about.stop()


def test_an_automatic_check_leaves_a_download_alone(
    qtbot: QtBot, built: ViewModels, github: FakeGitHub, tmp_path: Path
) -> None:
    about = about_for(built, updater_for(github, tmp_path))
    about.checkForUpdates()
    settle(qtbot, about, "available")
    about.runUpdateAction()
    settle(qtbot, about, "ready")
    requests = len(github.requests)
    about._check_automatically()
    qtbot.wait(200)
    assert len(github.requests) == requests
    assert prop(about, "updateState") == "ready"


# -- diagnostics -------------------------------------------------------------------------------


def test_every_setting_is_classified() -> None:
    names = {item.name for item in fields(Settings)}
    assert names == diagnostics.SETTINGS_EXPORTED | diagnostics.SETTINGS_WITHHELD
    assert not diagnostics.SETTINGS_EXPORTED & diagnostics.SETTINGS_WITHHELD


def read_archive(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name).decode("utf-8") for name in archive.namelist()}


def test_crash_summary_and_raw_export_are_separate(
    qtbot: QtBot, built: ViewModels, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openweir import crashes

    directory = tmp_path / "crashes"
    directory.mkdir()
    report = directory / "ui-exception-1-1.log"
    report.write_text("private-crash-token")
    monkeypatch.setattr(crashes, "default_sources", lambda folder: [(folder, "ui")])
    about = about_for(built, offline_updater(tmp_path), crash_directory=directory)
    normal = tmp_path / "normal.zip"
    about.exportDiagnostics(normal.as_uri())
    qtbot.waitUntil(lambda: not prop(about, "exporting"))
    files = read_archive(normal)
    assert "private-crash-token" not in "\n".join(files.values())
    assert len(json.loads(files["crashes.json"])["reports"]) == 1
    raw = tmp_path / "raw.zip"
    about.exportCrashes(raw.as_uri())
    qtbot.waitUntil(lambda: not prop(about, "crashesBusy"))
    assert read_archive(raw)["01-ui.log"] == "private-crash-token"
    about.clearCrashes()
    qtbot.waitUntil(lambda: not prop(about, "crashesBusy"))
    assert not report.exists()


def test_crash_notices_give_way_to_the_report_count(
    qtbot: QtBot, built: ViewModels, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openweir import crashes

    directory = tmp_path / "crashes"
    directory.mkdir()
    (directory / "ui-exception-1-1.log").write_text("first")
    monkeypatch.setattr(crashes, "default_sources", lambda folder: [(folder, "ui")])
    about = about_for(built, offline_updater(tmp_path), crash_directory=directory)
    timer = about._crash_notice_timer
    about.refreshCrashes()
    qtbot.waitUntil(lambda: prop(about, "crashesStatus") == "1 份本地报告，不会自动上传")

    about.exportCrashes(str(tmp_path / "missing" / "raw.zip"))
    qtbot.waitUntil(lambda: not prop(about, "crashesBusy"))
    assert prop(about, "crashesFailed")
    assert prop(about, "crashesStatus").startswith("未能处理崩溃报告：")
    # A report found while the notice shows is counted once the notice has had its time.
    (directory / "ui-exception-2-1.log").write_text("second")
    about.refreshCrashes()
    qtbot.waitUntil(lambda: about._crash_count == 2)
    assert timer.isActive()
    timer.timeout.emit()
    assert not prop(about, "crashesFailed")
    assert prop(about, "crashesStatus") == "2 份本地报告，不会自动上传"

    about.clearCrashes()
    qtbot.waitUntil(lambda: not prop(about, "crashesBusy"))
    assert prop(about, "crashesStatus") == "已清除界面的崩溃日志，系统报告保留"
    assert timer.isActive()
    timer.timeout.emit()
    qtbot.waitUntil(lambda: prop(about, "crashesStatus") == "暂无可导出的崩溃报告")


def test_export_diagnostics(qtbot: QtBot, tmp_path: Path) -> None:
    store = ProfileStore(tmp_path)
    seed_profiles(store, NOW)
    store.write_override(None, SECRET_OVERRIDE)
    store.write_override("sample-b", SECRET_OVERRIDE)
    plan = Plan(
        "plan-1",
        "我的私人方案",
        "proxy",
        rules=(PlanRule("rule-1", "domain", {"domains": [SECRET_RULE]}, "proxy"),),
    )
    RoutingStore(store.database).put_plan(plan)
    built = compose(
        SimulatedHost(), store, SimulatedFetcher(), lambda: NOW, updater=offline_updater(tmp_path)
    )
    built.runner.start()
    logs = [
        LogEntry("info", "[TCP] 127.0.0.1:5000 --> www.example.com:443 using Proxy", 1_000),
        LogEntry("warning", "dial failed", 2_000),
        LogEntry("error", f'pull error: Get "https://{SECRET_HOST}/s?token=abc": EOF', 3_000),
    ]
    about = about_for(built, offline_updater(tmp_path), logs=logs)
    assert prop(about, "diagnosticsName") == "openweir-diagnostics-20261030-090000.zip"
    target = tmp_path / "out" / "diag.zip"
    target.parent.mkdir()
    about.exportDiagnostics(target.as_uri())
    assert prop(about, "exporting")
    qtbot.waitUntil(lambda: not prop(about, "exporting"), timeout=5000)
    assert prop(about, "diagnosticsStatus") == "已导出到 diag.zip"
    assert not prop(about, "diagnosticsFailed")

    files = read_archive(target)
    assert sorted(files) == [
        "about.json",
        "crashes.json",
        "host.json",
        "mihomo.log",
        "settings.json",
    ]
    assert json.loads(files["crashes.json"])["raw_included"] is False
    info = json.loads(files["about.json"])
    assert info["version"] == __version__
    assert info["language"] == "zh"
    assert info["exported_at"] == datetime.fromtimestamp(NOW, UTC).isoformat(timespec="seconds")
    host = json.loads(files["host.json"])
    assert host["info"]["core_version"] == CORE_VERSION  # the screens show only openweir-v1.0.2
    assert host["status"]["state"] == "running"
    assert files["mihomo.log"].startswith(diagnostics.LOG_NOTE)
    assert "www.example.com" not in files["mihomo.log"]  # info lines stay out
    assert "WARN  dial failed" in files["mihomo.log"]
    assert 'ERROR pull error: Get "https://<redacted>": EOF' in files["mihomo.log"]

    settings = json.loads(files["settings.json"])
    assert settings["settings"]["mixed_port"] == 9347
    assert [p["kind"] for p in settings["profiles"]] == ["subscription", "subscription", "file"]
    assert [p["has_override"] for p in settings["profiles"]] == [False, True, False]
    assert settings["profiles"][0]["active"]
    assert settings["global_override"] is True
    assert settings["routing"]["plans"] >= 1

    everything = "\n".join(files.values())
    for secret in (
        "sub.example.com",
        "token=sample",
        "nodes.example.org",
        "示例订阅",
        "本地配置",
        "config.yaml",
        str(tmp_path),
        "override-secret",
        SECRET_RULE,
        "我的私人方案",
        SECRET_HOST,
        "token=abc",
    ):
        assert secret not in everything, secret
    assert not (tmp_path / "out" / "diag.zip.part").exists()
    built.shutdown()


def test_exported_diagnostics_tell_of_provider_accounts(qtbot: QtBot, tmp_path: Path) -> None:
    """How many providers and whether each is signed in (docs/accounts.md §8), read from
    the database and the credential store the app uses; never who or where."""
    store = ProfileStore(tmp_path)
    seed_profiles(store, NOW)
    providers = ProviderStore(store.database)
    signed_in = providers.add("https://panel.example.com", "示例服务商", "user@example.com", "u1")
    providers.add("https://other.example.com", "另一个服务商", "other@example.com", "u2")
    ProviderTokens(KeyringCredentials()).save(signed_in.id, ProviderToken("secret-token", "u1"))
    built = compose(
        SimulatedHost(), store, SimulatedFetcher(), lambda: NOW, updater=offline_updater(tmp_path)
    )
    built.runner.start()
    try:
        about = built.about
        target = tmp_path / "diag.zip"
        about.exportDiagnostics(target.as_uri())
        qtbot.waitUntil(lambda: not prop(about, "exporting"), timeout=5000)
        assert not prop(about, "diagnosticsFailed")
        files = read_archive(target)
        settings = json.loads(files["settings.json"])
        assert settings["accounts"] == {
            "providers": 2,
            "states": ["signed_in", "sign_in_required"],
        }
        everything = "\n".join(files.values())
        for secret in ("example.com", "示例服务商", "user@example.com", "u1", "secret-token"):
            assert secret not in everything, secret
    finally:
        built.shutdown()


def test_the_core_log_keeps_warnings_and_errors_without_urls() -> None:
    def entry(level: str, message: str) -> LogEntry:
        return LogEntry(level, message, 1_000)

    text = diagnostics.log(
        [
            entry("debug", "[DNS] www.example.com --> 1.2.3.4"),
            entry("info", "[TCP] 127.0.0.1:5000 --> www.example.com:443 using 香港 01"),
            entry(
                "warning",
                "[Provider] 机场 pull error: Get "
                '"https://user:pass@sub.example.com/api/v1/client/subscribe?token=abc#frag": '
                "dial tcp: i/o timeout",
            ),
            entry("error", "parse vless://3f2a@node.example.org:443?security=reality#HK failed"),
            entry("warning", "see https://example.com/a?b=c. Then (http://h.example/p?t=s), ok"),
            entry("warning", "127.0.0.1:5000 --> blocked.example.net:443 dial failed"),
        ]
    )
    lines = text.splitlines()
    assert lines[0] == diagnostics.LOG_NOTE.strip()
    assert [line.split(" ", 2)[2] for line in lines[1:]] == [
        'WARN  [Provider] 机场 pull error: Get "https://<redacted>": dial tcp: i/o timeout',
        "ERROR parse vless://<redacted> failed",
        "WARN  see https://<redacted>. Then (http://<redacted>), ok",
        "WARN  127.0.0.1:5000 --> blocked.example.net:443 dial failed",
    ]
    for secret in ("token=abc", "user:pass", "sub.example.com", "3f2a@", "#HK", "#frag"):
        assert secret not in text, secret


def test_export_without_the_service(qtbot: QtBot, built: ViewModels, tmp_path: Path) -> None:
    class Down(SimulatedHost):
        async def get_info(self) -> HostInfo:
            raise HostError("service_unavailable", "no pipe")

        async def get_status(self) -> HostStatus:
            raise HostError("service_unavailable", "no pipe")

    about = about_for(built, offline_updater(tmp_path))
    about._host = Down()
    target = tmp_path / "diag.zip"
    about.exportDiagnostics(str(target))
    qtbot.waitUntil(lambda: not prop(about, "exporting"), timeout=5000)
    host = json.loads(read_archive(target)["host.json"])
    assert host == {
        "info": {"error": "service_unavailable", "message": "no pipe"},
        "status": {"error": "service_unavailable", "message": "no pipe"},
    }


def test_export_to_a_folder_that_is_not_there(
    qtbot: QtBot, built: ViewModels, tmp_path: Path
) -> None:
    about = about_for(built, offline_updater(tmp_path))
    about.exportDiagnostics(str(tmp_path / "missing" / "diag.zip"))
    qtbot.waitUntil(lambda: not prop(about, "exporting"), timeout=5000)
    assert prop(about, "diagnosticsFailed")
    assert prop(about, "diagnosticsStatus").startswith("导出失败：")


# -- licenses ----------------------------------------------------------------------------------


def test_lists_the_licenses(qtbot: QtBot, built: ViewModels, tmp_path: Path) -> None:
    opened = Opened()
    about = about_for(built, offline_updater(tmp_path), opened)
    model = prop(about, "components")
    about.setComponentQuery("")
    count = model.rowCount()
    assert count > 100
    assert prop(about, "componentsSummary") == f"{count} 个第三方组件"
    names = [row.name for row in model.rows]
    assert "github.com/openweir/mihomo" in names
    assert {row.category for row in model.rows} == {"Python 依赖", "Go 模块", "Qt", "字体"}

    about.setComponentQuery("MIHOMO")
    assert [row.name for row in model.rows] == ["github.com/openweir/mihomo"]
    about.setComponentQuery("ofl-1.1")
    assert {row.name for row in model.rows} == {
        "Inter",
        "JetBrains Mono",
        "Noto Sans SC",
        "Noto Sans Symbols 2",
        "Noto Color Emoji",
    }
    about.setComponentQuery("nothing like this")
    assert prop(about, "componentsEmpty")

    about.openNotices()
    assert [p.name for p in opened.paths] == ["THIRD_PARTY_NOTICES.txt"]


def test_no_manifest(qtbot: QtBot, built: ViewModels, tmp_path: Path) -> None:
    about = about_for(
        built,
        offline_updater(tmp_path),
        manifest=tmp_path / "none.json",
        notices=tmp_path / "none.txt",
    )
    about.setComponentQuery("")
    assert prop(about, "componentsEmpty")
    assert prop(about, "componentsSummary") == "0 个第三方组件"
