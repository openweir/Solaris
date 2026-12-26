"""Build the ViewModel graph once, for the app, the preview and the tests."""

from __future__ import annotations

import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from solaris.desktop import links
from solaris.desktop.login import LoginItem, UnavailableLoginItem
from solaris.host.base import TunnelHost
from solaris.models.backup import Backups
from solaris.models.backup_auto import BackupTargets, Changes
from solaris.models.backup_google import GoogleDriveProvider
from solaris.models.backup_icloud import ICloudProvider
from solaris.models.credentials import CredentialStore
from solaris.models.geodata import GeoDownloader, GeoUpdates
from solaris.models.library import ProfileLibrary
from solaris.models.settings import DatabaseSettingsStore, Settings, SettingsStore
from solaris.models.store import ProfileStore
from solaris.models.subscription import Fetcher
from solaris.update.updater import Updater
from solaris.viewmodels.about import AboutViewModel
from solaris.viewmodels.appearance import Appearance
from solaris.viewmodels.backup import BackupViewModel
from solaris.viewmodels.common.async_runner import AsyncRunner
from solaris.viewmodels.connections import ConnectionsViewModel
from solaris.viewmodels.desktop import DesktopViewModel
from solaris.viewmodels.logs import LogsViewModel
from solaris.viewmodels.overview import OverviewViewModel
from solaris.viewmodels.profiles import ProfilesViewModel
from solaris.viewmodels.proxies import ProxiesViewModel
from solaris.viewmodels.routing import RoutingViewModel
from solaris.viewmodels.settings import SettingsViewModel
from solaris.viewmodels.shell import ShellViewModel
from solaris.viewmodels.system_extension import SystemExtensionViewModel


@dataclass
class ViewModels:
    runner: AsyncRunner
    host: TunnelHost
    library: ProfileLibrary
    settings_store: SettingsStore
    shell: ShellViewModel
    overview: OverviewViewModel
    proxies: ProxiesViewModel
    profiles: ProfilesViewModel
    routing: RoutingViewModel
    connections: ConnectionsViewModel
    logs: LogsViewModel
    settings: SettingsViewModel
    desktop: DesktopViewModel
    appearance: Appearance
    about: AboutViewModel
    backup: BackupViewModel
    system_extension: SystemExtensionViewModel
    geo_updates: GeoUpdates

    def initial_properties(self) -> dict[str, object]:
        """Main.qml's required properties."""
        return {
            "shellViewModel": self.shell,
            "overviewViewModel": self.overview,
            "proxiesViewModel": self.proxies,
            "profilesViewModel": self.profiles,
            "routingViewModel": self.routing,
            "connectionsViewModel": self.connections,
            "logsViewModel": self.logs,
            "appearance": self.appearance,
            "settingsViewModel": self.settings,
            "desktopViewModel": self.desktop,
            "aboutViewModel": self.about,
            "backupViewModel": self.backup,
            "systemExtensionViewModel": self.system_extension,
        }

    def start(self) -> None:
        self.runner.start()
        self.runner.submit(self.geo_updates.run())
        self.shell.start()
        self.overview.start()
        self.proxies.refresh()
        self.profiles.start()
        self.routing.refresh()
        self.logs.start()
        self.settings.start()
        self.desktop.start()
        self.about.start()
        self.backup.start()

    def retranslate(self) -> None:
        """Re-read every text the ViewModels make, after the UI language changed."""
        self.shell.retranslate()
        self.overview.retranslate()
        self.proxies.retranslate()
        self.profiles.retranslate()
        self.routing.retranslate()
        self.connections.retranslate()
        self.logs.retranslate()
        self.settings.retranslate()
        self.about.retranslate()
        self.backup.retranslate()
        self.system_extension.retranslate()

    def open_link(self, link: str) -> None:
        """An install link arrived (docs/release.md §7): show the window and the import form
        with its subscription filled in; the user imports from there."""
        self.desktop.showWindow()
        self.shell.setPage("profiles")
        parsed = links.parse(link)
        if parsed is None:
            self.profiles.rejectLink()
        else:
            self.profiles.prefillImport(parsed.url, parsed.name)

    def shutdown(self) -> None:
        self.shell.stop()
        self.overview.stop()
        self.profiles.stop()
        self.connections.stop()
        self.logs.stop()
        self.desktop.stop()
        self.about.stop()
        self.backup.stop()
        self.runner.shutdown(finalize=self.host.close)


def compose(
    host: TunnelHost,
    store: ProfileStore,
    fetcher: Fetcher,
    clock: Callable[[], float] = time.time,
    *,
    settings: SettingsStore | None = None,
    login_item: LoginItem | None = None,
    tray_available: bool = False,
    start_hidden: bool = False,
    windows_login: bool = False,
    appearance: Appearance | None = None,
    updater: Updater | None = None,
    credentials: CredentialStore | None = None,
    icloud: ICloudProvider | None = None,
    google: GoogleDriveProvider | None = None,
    take_over: Callable[[], Coroutine[Any, Any, None]] | None = None,
) -> ViewModels:
    """``clock`` dates profile updates and subscription expiry. The settings live in the
    profiles' database unless given. ``tray_available`` and ``start_hidden``: see DesktopViewModel.
    ``windows_login`` also requires an enabled scheduled task before connecting on open.
    ``appearance`` defaults to the stored choice; the settings page changes it from then on.
    ``updater`` defaults to GitHub's releases, downloaded into the profiles' directory.
    ``credentials`` keeps the WARP account; the system's credential store by default.
    ``icloud`` is the iCloud backup of a packaged macOS app, ``google`` the Google Drive backup
    of a build with a Google OAuth client; automatic backup runs with either. ``take_over``
    is an administrator's take-over of another user's tunnel (OverviewViewModel)."""
    runner = AsyncRunner()
    settings_store = settings or DatabaseSettingsStore(store.database)
    library = ProfileLibrary(
        store,
        host,
        fetcher,
        clock,
        settings=lambda: settings_store.current,
        credentials=credentials,
    )
    shell = ShellViewModel(host, runner)
    overview = OverviewViewModel(
        host,
        library,
        runner,
        settings_store,
        take_over=take_over,
        login_item=(login_item or UnavailableLoginItem()) if windows_login else None,
    )
    system_extension = SystemExtensionViewModel(
        host,
        library,
        runner,
        lambda: not overview.property("busy") and not overview.property("connectionChanging"),
    )
    system_extension.busyChanged.connect(overview.setMaintenanceBusy)
    system_extension.finished.connect(overview.refreshGroups)
    system_extension.finished.connect(shell.refreshService)
    overview.changed.connect(
        lambda: system_extension.tunnel_changed(bool(overview.property("connected")))
    )
    proxies = ProxiesViewModel(host, runner, settings_store)
    profiles = ProfilesViewModel(library, runner, clock)
    routing = RoutingViewModel(library, runner, settings_store)
    connections = ConnectionsViewModel(host, runner)
    logs = LogsViewModel(host, runner)
    settings_page = SettingsViewModel(
        settings_store, library, host, runner, login_item or UnavailableLoginItem()
    )
    desktop = DesktopViewModel(
        settings_store,
        tray_available=tray_available,
        start_hidden=start_hidden,
        disconnect=overview.disconnect_to_quit,
    )
    about = AboutViewModel(
        updater or Updater(store.directory),
        settings_store,
        host,
        library,
        runner,
        logs.held,
        crash_directory=store.directory / "crashes",
    )
    about.installerOpened.connect(desktop.leave)
    backup = BackupViewModel(
        Backups(store.database),
        library,
        settings_store,
        runner,
        clock=clock,
        targets=BackupTargets(store.database),
        changes=Changes(store.database),
        icloud=icloud,
        google=google,
    )

    def page_shown() -> None:
        if shell.currentPage == "proxies":
            proxies.refresh()
        elif shell.currentPage == "routing":
            routing.refresh()
        elif shell.currentPage == "settings":
            settings_page.refreshInfo()
            settings_page.refreshLoginItem()
            backup.refreshCloud()
        connections.setActive(shell.currentPage == "connections")

    def profiles_applied() -> None:
        # The routing page lists the rules the core runs; shown later, it reads them then.
        if shell.currentPage == "routing":
            routing.refresh()

    shell.currentPageChanged.connect(page_shown)
    proxies.selectionApplied.connect(overview.refreshGroups)
    profiles.applied.connect(overview.refreshGroups)
    profiles.applied.connect(proxies.refresh)
    profiles.applied.connect(profiles_applied)
    # One page's change of the pool or the routing shows on the other (routing.md §4.2).
    profiles.routingChanged.connect(routing.reload)
    profiles.routingRequested.connect(lambda: shell.setPage("routing"))
    routing.routingChanged.connect(profiles.reload)
    routing.applied.connect(overview.refreshGroups)
    routing.applied.connect(proxies.refresh)
    # A restored backup changes the profiles and the routing under every page.
    backup.restored.connect(profiles.reload)
    backup.restored.connect(routing.reload)
    backup.restored.connect(overview.refreshGroups)
    backup.restored.connect(proxies.refresh)
    # The WARP exit registers once the tunnel runs (docs/exits.md §2).
    overview.changed.connect(lambda: routing.tunnel_running(bool(overview.property("connected"))))
    # The proxies page lists the running core's groups: it shows while the connection switch
    # is on and settled, not while it connects, disconnects or recovers (D27).
    overview.changed.connect(
        lambda: shell.tunnel_running(
            bool(overview.property("connected")) and not overview.property("connectionChanging")
        )
    )

    def routing_shown() -> None:
        proxies.set_pool(*routing.pool_sources())
        connections.set_entry_names(routing.entry_names())

    routing.changed.connect(routing_shown)
    routing_shown()
    appearance = appearance or Appearance(settings_store.current.appearance)

    def appearance_stored(before: Settings, after: Settings) -> None:
        if after.appearance != before.appearance:
            appearance.setMode(after.appearance)

    settings_store.subscribe(appearance_stored)
    return ViewModels(
        runner,
        host,
        library,
        settings_store,
        shell,
        overview,
        proxies,
        profiles,
        routing,
        connections,
        logs,
        settings_page,
        desktop,
        appearance,
        about,
        backup,
        system_extension,
        GeoUpdates(host, GeoDownloader(store.directory / "geodata-cache")),
    )
