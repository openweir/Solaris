"""A fake GitHub on a loopback port: the latest release's JSON and its assets
(docs/release.md §8). Every update test talks to this, never to GitHub."""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from openweir import __version__
from openweir.update.releases import (
    CHECKSUMS_NAME,
    Asset,
    Release,
    ReleaseSource,
    UpdateError,
    installer_name,
)
from openweir.update.updater import Updater

LATEST_PATH = "/repos/openweir/Solaris/releases/latest"


@dataclass
class FakeGitHub:
    base: str  # http://127.0.0.1:<port>
    tag: str = "v1.1.0"
    files: dict[str, bytes] = field(default_factory=dict)  # asset name to body
    declared: dict[str, int] = field(default_factory=dict)  # a size other than the body's
    status: int = 200  # of the release's JSON
    requests: list[tuple[str, dict[str, str]]] = field(default_factory=list)

    @property
    def latest_url(self) -> str:
        return self.base + LATEST_PATH

    def add(self, name: str, body: bytes) -> None:
        self.files[name] = body

    def add_checksums(self, *names: str, wrong: str = "") -> None:
        lines = []
        for name in names:
            digest = hashlib.sha256(self.files[name]).hexdigest()
            if name == wrong:
                digest = "0" * 64
            lines.append(f"{digest}  {name}\n")
        self.files[CHECKSUMS_NAME] = "".join(lines).encode()

    def asset(self, name: str) -> Asset:
        size = self.declared.get(name, len(self.files[name]))
        return Asset(name, size, f"{self.base}/download/{name}")

    def release_json(self) -> dict[str, object]:
        return {
            "tag_name": self.tag,
            "html_url": f"https://github.com/openweir/Solaris/releases/tag/{self.tag}",
            "draft": False,
            "prerelease": False,
            "assets": [
                {
                    "name": name,
                    "size": self.declared.get(name, len(body)),
                    "browser_download_url": f"{self.base}/download/{name}",
                }
                for name, body in self.files.items()
            ],
        }


def _handler(github: FakeGitHub) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            github.requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
            if self.path == LATEST_PATH:
                if github.status != 200:
                    self.send_error(github.status)
                    return
                self._send(json.dumps(github.release_json()).encode())
            elif self.path.startswith("/download/"):
                name = self.path.removeprefix("/download/")
                body = github.files.get(name)
                if body is None:
                    self.send_error(404)
                    return
                self._send(body)
            else:
                self.send_error(404)

        def _send(self, body: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


@contextmanager
def fake_github() -> Iterator[FakeGitHub]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    github = FakeGitHub(f"http://127.0.0.1:{server.server_address[1]}")
    server.RequestHandlerClass = _handler(github)
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    try:
        yield github
    finally:
        server.shutdown()
        server.server_close()


class FakeVerifier:
    """Accepts what it is told to; records what it saw. ``signed`` False stands for a build
    without a Windows signer."""

    def __init__(self, error: Exception | None = None, *, signed: bool = True) -> None:
        self.error = error
        self.signed = signed
        self.seen: list[Path] = []

    def verify(self, path: Path) -> None:
        self.seen.append(path)
        if self.error is not None:
            raise self.error


class FakeChecksumsVerifier(FakeVerifier):
    """A Linux build's: it checks the signature on SHA256SUMS, as the update key would, and the
    package only by its line there. ``checksums_error`` stands for a bad signature."""

    def __init__(self, checksums_error: Exception | None = None) -> None:
        super().__init__()
        self.checksums_error = checksums_error
        self.checked: list[tuple[bytes, bytes]] = []  # SHA256SUMS and its signature

    def verify_checksums(self, checksums: bytes, signature: bytes) -> None:
        self.checked.append((checksums, signature))
        if self.checksums_error is not None:
            raise self.checksums_error


class OfflineReleases(ReleaseSource):
    """For tests that build the whole UI: an automatic check must never reach GitHub."""

    def latest(self) -> Release:
        raise UpdateError("check_failed", "offline")


def offline_updater(directory: Path) -> Updater:
    return Updater(directory, OfflineReleases(), FakeVerifier())


@contextmanager
def sample_github(*, newer: bool) -> Iterator[FakeGitHub]:
    """For the preview: this machine's installer in a release that is newer, or the same
    version as this one."""
    with fake_github() as github:
        version = "9.0.0" if newer else __version__
        github.tag = f"v{version}"
        name = installer_name(version) or f"OpenWeir-{version}-macos-universal.dmg"
        github.add(name, b"sample installer " * 200_000)
        github.add_checksums(name)
        yield github
