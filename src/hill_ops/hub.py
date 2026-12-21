"""The channel's hub: a local socket where apps say hello, ask the strip for
their settings, their help, the command line, their key tree, an answer to
a question or Claude, report their errors, send an overview for the
panel's first tab and what they have selected in it, and hear back when a
setting changed, a hint was clicked, a command was entered, a question
answered, or a line of their overview picked or moved to.

The app in the pane with the focus owns the strip: the one whose own pane
it is, or the one hill-ops runs it for, beside it. Apps in the same pane form a
stack: the last one to say hello owns the strip, and when it leaves, the
one before it is back (palace once ran micro in its own pane, so micro's
keys showed while it ran). The hub never waits on an app.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from hill_client import line


@dataclass(eq=False)
class Peer:
    """An app on the channel."""

    writer: asyncio.StreamWriter
    app: str = ""
    profile: str | None = None
    keys: list[list] = field(default_factory=list)
    """App-wide keys for the strip, as [key, label, action] lists."""
    commands: list[list] = field(default_factory=list)
    """For the command line: [name, args, what it does, choices?] lists."""
    help: list[list] = field(default_factory=list)
    """For the help: [title, [[key, what it does], ...]] sections."""
    docs: str | None = None
    """The path to the app's README, for Claude."""
    tree: list[list] = field(default_factory=list)
    """Its key tree: [key, label, line] for a command, [key, label, [nodes]]
    for a group (keytree)."""
    pane: str | None = None
    """The tmux pane the app runs in, as it says in hello."""
    tabs: dict[str, str] = field(default_factory=dict)
    """What the app calls its tabs, by place (app, view, claude), as it says
    in hello, for one pane at a time."""
    version: str | None = None
    """The app's version, as it says in hello; the log keeps it only when it
    reads as one (events.version_words)."""
    side: set[str] = field(default_factory=set)
    """The panes hill-ops runs beside the app, for it."""
    overview: dict | None = None
    """The app's overview, for the panel's first tab, as it last sent it."""
    overview_selected: str = ""
    """The id of the overview's line the panel's cursor was last on, for
    the panel to open there again, and for each command sent to the app
    (hill work/164). The app's selection doesn't move it (work/142), but
    the app may ask for a line, `overview.select` (hill work/193)."""


REQUESTS = ("settings.open", "command.open", "help.open", "tree.open", "ask", "claude.open", "panes", "panes.end", "over", "overview",
            "overview.select", "tab.select", "tab.mark")
"""What an app can ask the strip for."""
REPORTS = ("error", "used", "setting")
"""What an app tells hill-ops for the event log alone."""
LINE_LIMIT = 16 * 1024 * 1024
"""The longest message the hub reads, in bytes. asyncio's default, 64 KiB,
was less than palace's Overview of ~120 work items: the hub dropped the
connection at each one, palace said hello again, and the Overview never
reached the panel (work/048)."""
REPLIES = ("settings.changed", "run", "command", "answer", "over.done", "overview.pick",
           "layout.mode")
"""What hill-ops tells apps."""


class Hub:
    def __init__(
        self,
        path: Path,
        on_hello: Callable[[Peer], None],
        on_change: Callable[[], None],
        on_request: Callable[[Peer, str, dict], None],
        on_leave: Callable[[Peer], None] = lambda peer: None,
        on_report: Callable[[Peer, str, dict], None] = lambda peer, method, params: None,
    ) -> None:
        self.path = path
        self.on_hello = on_hello
        self.on_change = on_change
        """The stack changed: an app said hello or left."""
        self.on_request = on_request
        """An app asked for one of REQUESTS."""
        self.on_leave = on_leave
        """An app that had said hello left."""
        self.on_report = on_report
        """An app told hill-ops one of REPORTS."""
        self.stack: list[Peer] = []
        self.server: asyncio.Server | None = None
        self.focused: str | None = None
        """The tmux pane with the focus, as the strip last heard."""

    @property
    def active(self) -> Peer | None:
        """The app that owns the strip: the last to say hello of those in
        the pane with the focus, or that hill-ops runs it for; else the last to
        say hello."""
        if self.focused is not None:
            for peer in reversed(self.stack):
                if self.focused == peer.pane or self.focused in peer.side:
                    return peer
        return self.stack[-1] if self.stack else None

    async def start(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path.unlink(missing_ok=True)  # left by a hill-ops that didn't clean up
        self.server = await asyncio.start_unix_server(self._serve, path=str(self.path), limit=LINE_LIMIT)
        os.chmod(self.path, 0o600)

    async def stop(self) -> None:
        for peer in self.stack:
            peer.writer.close()
        if self.server is not None:
            self.server.close()
        self.path.unlink(missing_ok=True)

    def send(self, app: str, method: str, **params) -> None:
        """Tell every connection of `app` something, without waiting."""
        for peer in self.stack:
            if peer.app == app:
                self.reply(peer, method, **params)

    def reply(self, peer: Peer, method: str, **params) -> None:
        """Tell one connection something, without waiting; nothing if it has gone."""
        if not peer.writer.is_closing():
            peer.writer.write(line(method, **params))

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = Peer(writer)
        try:
            while raw := await reader.readline():
                self._handle(peer, raw)
        except (OSError, ValueError):
            pass  # dropped, or a line too long
        finally:
            if peer in self.stack:
                self.stack.remove(peer)
                self.on_leave(peer)
                self.on_change()
            writer.close()

    def _handle(self, peer: Peer, raw: bytes) -> None:
        try:
            message = json.loads(raw)
            method, params = message["method"], message.get("params") or {}
        except (ValueError, KeyError, TypeError):
            return
        if method == "hello":
            peer.app = str(params.get("app") or "")
            peer.profile = params.get("profile")
            peer.keys = [k for k in params.get("keys") or [] if isinstance(k, list) and len(k) >= 2]
            peer.commands = [c for c in params.get("commands") or [] if isinstance(c, list) and c and isinstance(c[0], str)]
            peer.help = [
                s for s in params.get("help") or []
                if isinstance(s, list) and len(s) == 2 and isinstance(s[0], str) and isinstance(s[1], list)
            ]
            peer.tree = params["tree"] if isinstance(params.get("tree"), list) else []
            peer.docs = params["docs"] if isinstance(params.get("docs"), str) else None
            peer.pane = params["pane"] if isinstance(params.get("pane"), str) else None
            peer.version = params["version"] if isinstance(params.get("version"), str) else None
            tabs = params.get("tabs") if isinstance(params.get("tabs"), dict) else {}
            peer.tabs = {k: v for k, v in tabs.items() if k in ("app", "view", "claude") and isinstance(v, str) and v}
            if peer in self.stack:
                self.stack.remove(peer)
            self.stack.append(peer)
            self.on_hello(peer)
            self.on_change()
        elif method in REQUESTS and peer in self.stack:
            self.on_request(peer, method, params)
        elif method in REPORTS and peer in self.stack:
            self.on_report(peer, method, params)
