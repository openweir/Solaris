"""Profiles ViewModel: the subscription list (docs/routing.md §4.2), imports, updates, the node
pool, and the profile in use that the overview shows."""

from __future__ import annotations

import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QmlElement, QmlUncreatable

from solaris.models import format as fmt
from solaris.models.library import (
    DEFAULT_AUTO_UPDATE_HOURS,
    ProfileLibrary,
    Removal,
    Routing,
    Updated,
)
from solaris.models.profiles import Profile, ProfileError, ProfileList
from solaris.models.routing import MODE_PLAN, MODE_PROFILE
from solaris.models.subscription import web_link
from solaris.viewmodels.common.async_runner import AsyncRunner
from solaris.viewmodels.common.keyed_list import KeyedListModel
from solaris.viewmodels.feedback import failure_text

QML_IMPORT_NAME = "Solaris"
QML_IMPORT_MAJOR_VERSION = 1

# Checks which subscriptions are due and keeps "2 小时前" current.
TICK_MS = 60_000


@dataclass(frozen=True)
class ProfileRow:
    """One row of the profile table, as text."""

    id: str
    name: str
    source: str
    active: bool
    usage: str
    hasQuota: bool
    usedFraction: float
    expiry: str
    expired: bool
    updated: str
    updateFailed: bool
    updating: bool
    refreshLabel: str
    isSubscription: bool
    canUpdate: bool
    autoUpdate: bool
    autoUpdateLabel: str
    hasOverride: bool
    note: str  # 规则使用中 or 不加入节点池, after the source in the caption
    warning: str  # 更新失败, in the warning colour (DESIGN.md "分组与行"); empty otherwise
    inPool: bool
    hasRules: bool  # it brings rules, or has not been read yet

    @property
    def profileId(self) -> str:  # QML reserves ``id``
        return self.id


ROLES = (*(f.name for f in fields(ProfileRow) if f.name != "id"), "profileId")


def _origin(profile: Profile) -> str:
    """Where the profile comes from: the subscription's host or the file's name."""
    if profile.is_subscription:
        return urlsplit(profile.url).hostname or profile.url
    return Path(profile.path).name if profile.path else ""


# Module-level text is translated in the ViewModel's context, as self.tr() would.
def _source(profile: Profile) -> str:
    if profile.is_subscription:
        kind = QCoreApplication.translate("ProfilesViewModel", "订阅")
    elif profile.path:
        kind = QCoreApplication.translate("ProfilesViewModel", "本地文件")
    else:
        kind = QCoreApplication.translate("ProfilesViewModel", "节点链接")
    parts = [kind, _origin(profile)]
    if profile.proxy_count:
        count = profile.proxy_count
        parts.append(QCoreApplication.translate("ProfilesViewModel", "%n 个节点", None, count))
    if profile.has_override:
        parts.append(QCoreApplication.translate("ProfilesViewModel", "已覆写"))
    return " · ".join(part for part in parts if part)


def _usage(profile: Profile) -> tuple[str, float | None]:
    """The usage text, and the used fraction when the subscription has a quota."""
    usage = profile.usage
    if usage is None:
        return "—", None
    if not usage.total:
        return fmt.size(usage.used), None
    return fmt.usage(usage.used, usage.total), min(usage.used / usage.total, 1.0)


def _removal_text(removal: Removal) -> str:
    """The consequences of a removal, stated in its confirmation (routing.md §5.1)."""
    if removal.profile.has_override:
        deleted = QCoreApplication.translate(
            "ProfilesViewModel", "订阅和它的覆写会从本机删除，无法恢复。"
        )
    else:
        deleted = QCoreApplication.translate("ProfilesViewModel", "订阅会从本机删除，无法恢复。")
    # Whole sentences, so that a translation can put a space between them.
    if removal.active and removal.successor is not None:
        text = QCoreApplication.translate(
            "ProfilesViewModel",
            "这是正在使用规则的订阅，删除后改用「{successor}」的规则。{deleted}",
        )
        return text.format(successor=removal.successor.name, deleted=deleted)
    if removal.active:
        text = QCoreApplication.translate(
            "ProfilesViewModel", "这是正在使用规则的订阅，删除后改用我的方案。{deleted}"
        )
        return text.format(deleted=deleted)
    if removal.pool_nodes:
        text = QCoreApplication.translate(
            "ProfilesViewModel", "节点池会少 %n 个节点。{deleted}", None, removal.pool_nodes
        )
        return text.format(deleted=deleted)
    return deleted


def _expiry(profile: Profile, now: float) -> tuple[str, bool]:
    """The expiry date, and whether it has passed."""
    if profile.usage is None or not profile.usage.expire:
        return "—", False
    if profile.usage.expire <= now:
        return QCoreApplication.translate("ProfilesViewModel", "已过期"), True
    return fmt.date(profile.usage.expire), False


@QmlElement
@QmlUncreatable("ProfilesViewModel is created in Python and injected into the view.")  # pyright: ignore[reportCallIssue]
class ProfilesViewModel(QObject):
    changed = Signal()
    applied = Signal()  # the tunnel may run another config now; groups need a refresh
    imported = Signal()  # an import succeeded; the view closes its form
    removalRequested = Signal()  # a removal awaits confirmation; the view asks
    overrideOpened = Signal()  # an override was read; the view opens its editor
    overrideSaved = Signal()  # the host accepted the override and it is stored
    routingChanged = Signal()  # the pool or the profile in use may have changed
    routingRequested = Signal()  # 使用它的规则: the view goes to the routing page
    installRequested = Signal()
    installFinished = Signal(str)
    importPrefilled = Signal()  # edit a failed import in the full form
    editOpened = Signal()
    editSaved = Signal()

    def __init__(
        self,
        library: ProfileLibrary,
        runner: AsyncRunner,
        clock: Callable[[], float] = time.time,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._library = library
        self._runner = runner
        self._clock = clock
        self._list: ProfileList = library.snapshot()
        self._routing: Routing = library.routing_snapshot()
        self._updating: set[str] = set()
        self._importing = False
        self._import_error = ""
        self._install: tuple[str, str, str] | None = None
        self._install_error = ""
        self._prefill_url = ""
        self._prefill_name = ""
        self._edit_target = ""
        self._edit_saving = False
        self._edit_error = ""
        self._checking = False
        self._error = ""
        self._removal: Removal | None = None  # the last one asked about; its text stays
        self._removal_pending = False  # while the dialog closes
        self._override_target: str | None = None  # the profile id; None is the global one
        self._override_name = ""
        self._override_text = ""
        self._override_saving = False
        self._override_error = ""
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.checkUpdates)
        # Rows update in place, so the table keeps its delegates and the keyboard focus.
        self._model = KeyedListModel(ROLES, self)
        self.changed.connect(self._sync_rows)
        self._sync_rows()

    def start(self) -> None:
        self.checkUpdates()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def retranslate(self) -> None:
        """Re-read the text properties in the language just installed."""
        self.changed.emit()

    def _loaded(self, profiles: ProfileList) -> None:
        self._list = profiles
        self.changed.emit()

    def _run(
        self,
        action: Coroutine[Any, Any, ProfileList],
        done: Callable[[], None] | None = None,
        *,
        reloads: bool = False,
    ) -> None:
        """Submit a library action; its result replaces the list, its failure the status."""
        self._error = ""
        self.changed.emit()

        def succeeded(profiles: ProfileList) -> None:
            if done is not None:
                done()
            self._error = ""
            self._loaded(profiles)
            self._routing_touched()
            if reloads:
                self.applied.emit()

        def failed(error: BaseException) -> None:
            if done is not None:
                done()
            self._failed(error)

        self._runner.submit(action, succeeded, failed)

    def _failed(self, error: BaseException) -> None:
        self._error = failure_text(error)
        self.changed.emit()
        # A failed update still marks its profile; fetch the list that says so.
        self._runner.submit(self._library.current(), self._loaded)

    def _updated(self, update: Updated) -> None:
        """Show what an update brought. A new text changes what the routing page shows of
        the profile; one in use reached the tunnel, whose groups and rules the pages read
        again."""
        self._loaded(update.profiles)
        if update.changed:
            self._routing_touched()
        if update.applied:
            self.applied.emit()

    def _routing_touched(self) -> None:
        """Read the routing again after a change to the profiles, and let the routing page
        know."""
        self._runner.submit(self._library.routing(), self._routing_loaded)
        self.routingChanged.emit()

    def _routing_loaded(self, routing: Routing) -> None:
        self._routing = routing
        self.changed.emit()

    @Slot()
    def reload(self) -> None:
        """Take up what the routing page changed."""

        async def read() -> tuple[ProfileList, Routing]:
            return await self._library.current(), await self._library.routing()

        def done(result: tuple[ProfileList, Routing]) -> None:
            self._list, self._routing = result
            self.changed.emit()

        self._runner.submit(read(), done)

    @Slot()
    def inspect(self) -> None:
        """Read the profiles not read yet, to know which bring rules."""
        self._runner.submit(self._library.inspect_all(), self._routing_loaded)

    # -- list --------------------------------------------------------------------------------
    @Property(str, notify=changed)
    def summary(self) -> str:
        if self._error:
            return self._error
        count = self.tr("%n 份订阅", "", len(self._list.profiles))
        nodes = self._pool_nodes()
        if self._routing.mode != MODE_PLAN or nodes is None:
            return count
        pool = self.tr("节点池 %n 个节点", "", nodes)
        return self.tr("{count} · {pool}").format(count=count, pool=pool)

    def _pool_nodes(self) -> int | None:
        report = self._routing.report
        if report is not None:
            return len(report.nodes)
        total = 0
        for profile in self._list.profiles:
            if not profile.in_pool:
                continue
            inspection = self._routing.inspections.get(profile.id)
            if inspection is None:
                return None
            total += inspection.node_count
        return total

    @Property(bool, notify=changed)
    def hasError(self) -> bool:
        return bool(self._error)

    @Property(QObject, constant=True)
    def model(self) -> KeyedListModel:
        """The profiles as ProfileRow items."""
        return self._model

    def _sync_rows(self) -> None:
        now = self._clock()
        self._model.sync([self._row(profile, now) for profile in self._list.profiles])

    def _row(self, profile: Profile, now: float) -> ProfileRow:
        usage, fraction = _usage(profile)
        expiry, expired = _expiry(profile, now)
        updating = profile.id in self._updating
        if updating:
            updated = self.tr("正在更新")
        elif profile.id in self._list.update_failed:
            updated = self.tr("更新失败")
        else:
            updated = fmt.ago(profile.updated_at, now)
        return ProfileRow(
            id=profile.id,
            name=profile.name,
            source=_source(profile),
            active=profile.id == self._list.active,
            usage=usage,
            hasQuota=fraction is not None,
            usedFraction=fraction or 0.0,
            expiry=expiry,
            expired=expired,
            updated=updated,
            updateFailed=profile.id in self._list.update_failed and not updating,
            updating=updating,
            refreshLabel=self._refresh_label(profile),
            isSubscription=profile.is_subscription,
            canUpdate=profile.can_update,
            autoUpdate=profile.auto_update_hours > 0,
            autoUpdateLabel=self.tr(
                "每 %n 小时自动更新", "", profile.auto_update_interval or DEFAULT_AUTO_UPDATE_HOURS
            ),
            hasOverride=profile.has_override,
            note=self._note(profile),
            warning=self.tr("更新失败")
            if profile.id in self._list.update_failed and not updating
            else "",
            inPool=profile.in_pool,
            hasRules=self._routing.has_rules(profile) is not False,
        )

    def _note(self, profile: Profile) -> str:
        if profile.unread:
            return self.tr("连接后读取")
        if self._routing.mode == MODE_PROFILE and profile.id == self._list.active:
            return self.tr("规则使用中")
        if self._routing.mode == MODE_PLAN and not profile.in_pool:
            return self.tr("不加入节点池")
        return ""

    @Property(int, constant=True)
    def defaultAutoUpdateHours(self) -> int:
        return DEFAULT_AUTO_UPDATE_HOURS

    def _refresh_label(self, profile: Profile) -> str:
        return self.tr("更新") if profile.is_subscription else self.tr("重新读取")

    @Slot(str)
    def useRules(self, profile_id: str) -> None:
        """使用它的规则: route with this profile's own rules, as the routing page would, and
        go there."""
        self.routingRequested.emit()
        if profile_id != self._list.active or self._routing.mode != MODE_PROFILE:
            self._run(self._library.profiles.activate(profile_id), reloads=True)

    @Slot(str, bool)
    def setInPool(self, profile_id: str, in_pool: bool) -> None:
        reloads = self._routing.mode == MODE_PLAN
        self._run(self._library.profiles.set_in_pool(profile_id, in_pool), reloads=reloads)

    @Slot(str)
    def updateProfile(self, profile_id: str) -> None:
        if profile_id in self._updating:
            return
        self._updating.add(profile_id)
        self._error = ""
        self.changed.emit()

        def updated(update: Updated) -> None:
            self._updating.discard(profile_id)
            self._error = ""
            self._updated(update)

        def failed(error: BaseException) -> None:
            self._updating.discard(profile_id)
            self._failed(error)

        self._runner.submit(self._library.profiles.update(profile_id), updated, failed)

    @Slot(str, bool)
    def setAutoUpdate(self, profile_id: str, enabled: bool) -> None:
        self._run(self._library.profiles.set_auto_update(profile_id, enabled))

    @Slot(str)
    def editProfile(self, profile_id: str) -> None:
        if self._edit_saving:
            return
        self._edit_target = profile_id
        self._edit_error = ""
        self.changed.emit()
        self.editOpened.emit()

    @Property("QVariantMap", notify=changed)  # pyright: ignore[reportArgumentType]
    def editDetails(self) -> dict[str, Any]:
        profile = next((p for p in self._list.profiles if p.id == self._edit_target), None)
        if profile is None:
            return {}
        return {
            "name": profile.name,
            "url": profile.url,
            "subscription": profile.is_subscription,
            "autoUpdate": profile.auto_update_hours > 0,
            "website": web_link(profile.website),
            "support": web_link(profile.support),
            "autoUpdateHours": profile.auto_update_interval,  # also kept while off
        }

    @Property(bool, notify=changed)
    def editSaving(self) -> bool:
        return self._edit_saving

    @Property(str, notify=changed)
    def editError(self) -> str:
        return self._edit_error

    @Slot(str, str, bool, int)
    def saveProfile(
        self, name: str, url: str, auto_update: bool, interval_hours: int | None = None
    ) -> None:
        if self._edit_saving:
            return
        self._edit_saving = True
        self._edit_error = ""
        self.changed.emit()

        def saved(profiles: ProfileList) -> None:
            self._edit_saving = False
            self._loaded(profiles)
            self._routing_touched()
            self.applied.emit()
            self.editSaved.emit()

        def failed(error: BaseException) -> None:
            self._edit_saving = False
            self._edit_error = failure_text(error)
            self._loaded(self._library.snapshot())

        self._runner.submit(
            self._library.profiles.edit(
                self._edit_target, name, url, auto_update, interval_hours=interval_hours
            ),
            saved,
            failed,
        )

    # -- removal -----------------------------------------------------------------------------
    @Slot(str)
    def requestRemove(self, profile_id: str) -> None:
        """Work out what removing the profile does, then ask the view to confirm it. The
        profile in use while the tunnel runs is refused without asking."""
        self._error = ""
        self.changed.emit()

        def ready(removal: Removal) -> None:
            self._removal = removal
            self._removal_pending = True
            self.changed.emit()
            self.removalRequested.emit()

        def failed(error: BaseException) -> None:
            self._error = failure_text(error)
            self.changed.emit()

        self._runner.submit(self._library.profiles.removal(profile_id), ready, failed)

    @Property(str, notify=changed)
    def removalTitle(self) -> str:
        if self._removal is None:
            return ""
        return self.tr("删除「{name}」？").format(name=self._removal.profile.name)

    @Property(str, notify=changed)
    def removalText(self) -> str:
        return _removal_text(self._removal) if self._removal else ""

    @Slot()
    def confirmRemove(self) -> None:
        if self._removal is not None and self._removal_pending:
            self._removal_pending = False
            removal = self._removal
            reloads = removal.active or bool(removal.pool_nodes)
            self._run(self._library.profiles.remove(removal.profile.id), reloads=reloads)

    @Slot()
    def cancelRemove(self) -> None:
        self._removal_pending = False

    @Slot(str)
    def copyLink(self, profile_id: str) -> None:
        profile = next((p for p in self._list.profiles if p.id == profile_id), None)
        if profile is not None and profile.url:
            QGuiApplication.clipboard().setText(profile.url)

    @Slot()
    def checkUpdates(self) -> None:
        """Update the subscriptions that are due; also refreshes the relative times."""
        if self._checking:
            self.changed.emit()
            return
        self._checking = True

        def checked(update: Updated) -> None:
            self._checking = False
            self._updated(update)

        def failed(error: BaseException) -> None:
            self._checking = False
            self._error = failure_text(error)
            self.changed.emit()

        self._runner.submit(self._library.profiles.update_due(), checked, failed)

    # -- overrides ---------------------------------------------------------------------------
    @Property(bool, notify=changed)
    def hasGlobalOverride(self) -> bool:
        return self._list.has_global_override

    @Property(str, notify=changed)
    def globalOverrideDetail(self) -> str:
        if self._list.has_global_override:
            return self.tr("两种分流方式都生效 · 已设置")
        return self.tr("两种分流方式都生效 · 未设置")

    @Property(bool, notify=changed)
    def canEditGlobalOverride(self) -> bool:
        """The global override is checked with the routing in use, so there must be one."""
        return self._routing.mode == MODE_PLAN or self._list.active is not None

    @Property(str, notify=changed)
    def overrideScope(self) -> str:
        """Where the override being edited applies (routing.md §5.6)."""
        if self._override_target is None:
            return self.tr("对“订阅自带”和“我的方案”都生效。")
        if self._routing.mode == MODE_PROFILE and self._override_target == self._list.active:
            return self.tr("使用这份订阅的规则时生效，当前生效。")
        return self.tr("使用这份订阅的规则时生效，当前未生效。")

    @Slot(str)
    def editOverride(self, profile_id: str) -> None:
        profile = next((p for p in self._list.profiles if p.id == profile_id), None)
        if profile is not None:
            self._open_override(profile_id, profile.name)

    @Slot()
    def editGlobalOverride(self) -> None:
        self._open_override(None, "")

    def _open_override(self, profile_id: str | None, name: str) -> None:
        """Read the stored text, then let the view open the editor on it."""
        self._error = ""

        def read(text: str) -> None:
            self._override_target, self._override_name = profile_id, name
            self._override_text = text
            self._override_error = ""
            self._override_saving = False
            self.changed.emit()
            self.overrideOpened.emit()

        def failed(error: BaseException) -> None:
            self._error = failure_text(error)
            self.changed.emit()

        self._runner.submit(self._library.profiles.read_override(profile_id), read, failed)

    @Property(str, notify=changed)
    def overrideTitle(self) -> str:
        if self._override_target is None:
            return self.tr("编辑全局覆写")
        return self.tr("编辑「{name}」的覆写").format(name=self._override_name)

    @Property(str, notify=changed)
    def overrideText(self) -> str:
        """The stored text when the editor opened."""
        return self._override_text

    @Property(bool, notify=changed)
    def overrideSaving(self) -> bool:
        return self._override_saving

    @Property(str, notify=changed)
    def overrideError(self) -> str:
        return self._override_error

    @Slot(str)
    def saveOverride(self, text: str) -> None:
        """Validate and store the editor's text. A rejection stays in the editor; success
        closes it, and refreshes the groups when the tunnel runs the profile affected."""
        if self._override_saving:
            return
        target = self._override_target
        reloads = target is None or (
            target == self._list.active and self._routing.mode == MODE_PROFILE
        )
        self._override_saving = True
        self._override_error = ""
        self.changed.emit()

        def saved(profiles: ProfileList) -> None:
            self._override_saving = False
            self._override_text = text
            self._loaded(profiles)
            self.overrideSaved.emit()
            if reloads:
                self.applied.emit()

        def failed(error: BaseException) -> None:
            self._override_saving = False
            self._override_error = failure_text(error)
            self.changed.emit()

        self._runner.submit(self._library.profiles.save_override(target, text), saved, failed)

    # -- import ------------------------------------------------------------------------------
    @Property(bool, notify=changed)
    def importing(self) -> bool:
        return self._importing

    @Property(str, notify=changed)
    def importError(self) -> str:
        return self._import_error

    @Slot()
    def clearImportError(self) -> None:
        if self._import_error:
            self._import_error = ""
            self.changed.emit()

    def _import(self, action: Coroutine[Any, Any, ProfileList], *, from_link: bool) -> None:
        """Link imports report failures in their form; file imports in the page header."""
        if self._importing:
            action.close()
            return
        self._importing = True
        self._import_error = ""
        self._error = ""
        self.changed.emit()

        def imported(profiles: ProfileList) -> None:
            self._importing = False
            self._loaded(profiles)
            self._routing_touched()
            self.applied.emit()
            self.imported.emit()

        def failed(error: BaseException) -> None:
            self._importing = False
            if from_link:
                self._import_error = failure_text(error)
            else:
                self._error = failure_text(error)
            self.changed.emit()

        self._runner.submit(action, imported, failed)

    def requestInstall(self, url: str, name: str) -> None:
        """Never replace the target of a confirmation already on screen."""
        if self._importing or self._install is not None:
            return
        existing = next(
            (p for p in self._list.profiles if p.is_subscription and p.url == url), None
        )
        self._install = (url, existing.name if existing else name, existing.id if existing else "")
        self._install_error = self._error = ""
        self.changed.emit()
        self.installRequested.emit()

    @Property("QVariantMap", notify=changed)  # pyright: ignore[reportArgumentType]
    def installDetails(self) -> dict[str, Any]:
        if self._install is None:
            return {}
        url, name, profile_id = self._install
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode("ascii")
        if ":" in host:
            host = f"[{host}]"
        port = f":{parts.port}" if parts.port else ""
        return {
            "origin": f"{parts.scheme}://{host}{port}",
            "name": name,
            "update": bool(profile_id),
            "busy": self._importing or profile_id in self._updating,
            "error": self._install_error,
        }

    @Slot()
    def closeInstall(self) -> None:
        """The confirmation closed. A download under way goes on, as with the import form, and
        the page header reports how it ended."""
        self._install = None
        self._install_error = ""
        self.changed.emit()

    @Slot()
    def editInstall(self) -> None:
        if self._install is None or self._importing:
            return
        url, name, profile_id = self._install
        self.closeInstall()
        if profile_id:
            self.editProfile(profile_id)
        else:
            self.prefillImport(url, name)

    @Slot()
    def confirmInstall(self) -> None:
        if self._install is None or self._importing:
            return
        url, name, profile_id = self._install
        if profile_id in self._updating:
            return
        self._importing = True
        if profile_id:
            self._updating.add(profile_id)  # its row, once the confirmation is closed
        self._install_error = self._error = ""
        self.changed.emit()

        async def install() -> Updated:
            if profile_id:
                current = await self._library.current()
                if current.get(profile_id).url != url:
                    raise ProfileError("unknown_profile", "subscription changed")
                return await self._library.profiles.update(profile_id)
            profiles = await self._library.profiles.import_url(url, name)
            return Updated(profiles, True, True)

        def done(update: Updated) -> None:
            self._importing = False
            self._updating.discard(profile_id)
            self._install = None
            self._updated(update)
            profile = next((p for p in update.profiles.profiles if p.url == url), None)
            if profile is not None and profile.unread:
                message = self.tr("已保存，连接时校验")
            else:
                message = self.tr("订阅已更新") if profile_id else self.tr("订阅已添加")
            self.installFinished.emit(message)

        def failed(error: BaseException) -> None:
            self._importing = False
            self._updating.discard(profile_id)
            # The transport error can contain the path and query of the subscription.
            if isinstance(error, ProfileError) and error.code == "download_failed":
                error = ProfileError(error.code, "")
            if self._install is None:
                self._error = failure_text(error)  # the confirmation was closed meanwhile
            else:
                self._install_error = failure_text(error)
            self.changed.emit()
            if profile_id:
                self._runner.submit(self._library.current(), self._loaded)

        self._runner.submit(install(), done, failed)

    @Property(str, notify=changed)
    def prefillUrl(self) -> str:
        return self._prefill_url

    @Property(str, notify=changed)
    def prefillName(self) -> str:
        return self._prefill_name

    @Slot(str, str)
    def prefillImport(self, url: str, name: str) -> None:
        """Open the editable form after an unsuccessful link import."""
        if self._importing:
            return
        self._prefill_url, self._prefill_name = url, name
        self._import_error = self._error = ""
        self.changed.emit()
        self.importPrefilled.emit()

    @Slot()
    def rejectLink(self) -> None:
        """An install link that names no subscription; the page header says so."""
        self._error = self.tr("无法识别的导入链接")
        self.changed.emit()

    @Slot(str, str, bool, int, bool)
    def importUrl(
        self,
        url: str,
        name: str,
        auto_update: bool,
        interval_hours: int | None = None,
        suggested: bool = False,
    ) -> None:
        self._import(
            self._library.profiles.import_url(
                url, name, auto_update, interval_hours=None if suggested else interval_hours
            ),
            from_link=True,
        )

    @Slot(str)
    def importFile(self, file_url: str) -> None:
        """Import the file a FileDialog chose; it passes a file:// URL."""
        path = QUrl(file_url).toLocalFile() or file_url
        self._import(self._library.profiles.import_file(Path(path)), from_link=False)

    @Slot(str, str)
    def importNodeLinks(self, text: str, name: str) -> None:
        self._import(
            self._library.profiles.import_links(text, name.strip() or self.tr("节点链接")),
            from_link=True,
        )

    # -- active profile ----------------------------------------------------------------------
    def _active(self) -> Profile | None:
        return self._list.active_profile()

    @Property(bool, notify=changed)
    def hasActive(self) -> bool:
        return self._active() is not None

    @Property(str, notify=changed)
    def activeName(self) -> str:
        active = self._active()
        return active.name if active else ""

    @Property(str, notify=changed)
    def activeDetail(self) -> str:
        """Where the profile in use comes from and when it was updated; a failed update is
        ``activeWarning``, shown in the warning colour after it (DESIGN.md "分组与行")."""
        active = self._active()
        if active is None:
            return ""
        if active.id in self._updating:
            return self.tr("{origin} · 正在更新").format(origin=_origin(active))
        if active.id in self._list.update_failed:
            return _origin(active)
        ago = fmt.ago(active.updated_at, self._clock())
        return self.tr("{origin} · {ago}更新").format(origin=_origin(active), ago=ago)

    @Property(str, notify=changed)
    def activeWarning(self) -> str:
        active = self._active()
        if active is None or active.id in self._updating:
            return ""
        return self.tr("更新失败") if active.id in self._list.update_failed else ""

    @Property(bool, notify=changed)
    def activeUpdating(self) -> bool:
        active = self._active()
        return active is not None and active.id in self._updating

    @Property(str, notify=changed)
    def activeUsage(self) -> str:
        active = self._active()
        return _usage(active)[0] if active else ""

    @Property(str, notify=changed)
    def activeExpiry(self) -> str:
        active = self._active()
        if active is None:
            return ""
        text, expired = _expiry(active, self._clock())
        if text == "—":
            return ""
        return text if expired else self.tr("{date} 到期").format(date=text)
