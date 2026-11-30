"""Join hill-ops's channel from a Python app.

hill-ops runs an app above a strip for its settings, help, command line and
questions. Over the channel the app says hello (its name, settings profile,
app-wide keys, commands, help, README and key tree), asks for any of those, reports
its errors for hill-ops's event log, and hears when a setting changed, a hint
was clicked, a command was entered or a question answered.
Messages are JSON-RPC notifications, one per line, over the local socket
whose path is in $HILL_SOCKET.

A program in hill-ops's window can also take the focus when the mouse moves
over it (`take_focus`), for focus that follows the mouse, lazily (`Hover`),
and put text in the system clipboard (`copy`).
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import subprocess
import time
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

__all__ = ["RELAYED", "SOCKET", "Client", "Hover", "connect", "copy", "line", "take_focus"]

SOCKET = "HILL_SOCKET"
"""The environment variable holding the channel's path, set for every
program started inside hill-ops."""

RELAYED = "HILL_RELAYED"
"""The environment variable hill-ops's relay sets for the program it runs,
to `$TMUX` and `$TMUX_PANE`: the relay asks for the focus as it reads each
mouse move, so `Hover.take_focus` doesn't ask again there (hill work/125).
Inherited by a program in another pane or another tmux, it doesn't match."""


def take_focus(pane: str | None = None, when: float | None = None) -> bool:
    """Give the focus in hill-ops's window to `pane`, the tmux pane this program
    runs in unless another is named, as a click on it would: for a program
    whose focus follows the mouse. Not while hill-ops's strip keeps the focus,
    which it does until you're done with the help, the command line or a
    question there; the panel lets it go. `when` is the `time.monotonic()`
    of the mouse move it's for, now unless given: not if a move made later
    took the focus elsewhere, since the mouse has left by then, so a move
    handled late, behind a busy program, never takes it back. Whether
    `pane` has the focus now; False outside tmux.

    Each call adds a `focus.take` line to hill-ops's event log while the
    log is on (the strip names it in the tmux option @hill-events): the
    pane, its size, whether `when` was given, the move's age and what came
    of it (and, from `Hover`, where the mouse was), so a jump of the focus
    can be traced to who asked."""
    return _take(pane, when)[0]


def _take(pane: str | None, when: float | None, at: tuple[int, int] | None = None) -> tuple[bool, bool]:
    """take_focus(): whether `pane` has the focus now, and whether a move
    made later than `when` took it elsewhere. `at` is where the mouse was
    in the pane, for the trace."""
    pane = pane or os.environ.get("TMUX_PANE")
    if not pane or not os.environ.get("TMUX"):
        return False, False
    made = int(1000 * (time.monotonic() if when is None else when))
    # One call: ":" is the active pane of the window, @hill-strip the
    # strip's, @hill-keep 0 while the strip lets the focus go, and
    # @hill-mouse-at when the move that took the focus last was made (ms,
    # time.monotonic(), the same clock for every program on the machine).
    # @hill-events, last as a path can hold spaces, is the event log's;
    # the line before is `pane`'s size, for the trace.
    last = "#{?@hill-mouse-at,#{@hill-mouse-at},0}"
    try:
        done = subprocess.run(
            ["tmux", "if", "-F", "-t", ":",
             f"#{{&&:#{{e|<:{last},{made}}},#{{||:#{{!=:#{{pane_id}},#{{@hill-strip}}}},#{{==:#{{@hill-keep}},0}}}}}}",
             f"select-pane -t {pane} ; set -g @hill-mouse-at {made}",
             ";", "display", "-p", "-t", pane, "#{pane_width} #{pane_height}",
             ";", "display", "-p", "-t", ":", f"#{{pane_id}} {last} #{{@hill-events}}"],
            capture_output=True, text=True, timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return False, False
    size, _, state = done.stdout.rstrip("\n").rpartition("\n")
    active, last_at, log = (state.split(" ", 2) + ["", ""])[:3]
    taken = active == pane
    beaten = not taken and last_at.isdigit() and int(last_at) >= made
    if log:
        cols, _, rows = size.partition(" ")
        _trace(log, {
            "pane": pane, "cols": int(cols) if cols.isdigit() else None, "rows": int(rows) if rows.isdigit() else None,
            **({"x": at[0], "y": at[1]} if at is not None else {}),
            "given": when is not None, "result": "granted" if taken else "beaten" if beaten else "refused",
        }, made)
    return taken, beaten


def _trace(log: str, fields: dict[str, Any], made: int) -> None:
    """A `focus.take` line in the event log at `log`, with `fields`, the
    time and the move's age: never a new file, so nothing is written once
    the log is off or gone."""
    now = int(1000 * time.monotonic())
    entry = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"), "event": "focus.take", "app": None,
        **fields, "ms": now, "age": now - made,
    }
    try:
        fd = os.open(log, os.O_WRONLY | os.O_APPEND)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass


def copy(text: str) -> bool:
    """Put `text` in the system clipboard with the command hill-ops's tmux
    copies with (copy-command: pbcopy, wl-copy, xclip or xsel), for a
    terminal that ignores OSC 52, such as Konsole or GNOME Terminal. Call
    it as well as writing OSC 52, which reaches the terminal over ssh.
    Whether it ran; False outside tmux, or where tmux has no such
    command."""
    if not os.environ.get("TMUX"):
        return False
    try:
        command = subprocess.run(
            ["tmux", "show", "-gv", "copy-command"], capture_output=True, text=True, timeout=2,
        ).stdout.strip()
        if not command:
            return False
        # The clipboard tool may stay behind to serve the clipboard (xclip,
        # wl-copy): nothing waits on its output.
        done = subprocess.run(
            command, shell=True, input=text.encode(), stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=2, start_new_session=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


class Hover:
    """Focus that follows the mouse, lazily: the part the mouse moves over
    takes the focus, but where the focus left from under the mouse, by a
    key say, a nudge doesn't take it back: the mouse has to move a few
    cells first. So a hand brushing the mouse or the trackpad while you
    type never sends your keys elsewhere. A part is whatever the program
    says it is: its pane as a whole, or a part of it, such as palace's list
    or calendar."""

    NUDGE = (2, 1)
    """How far the mouse may move, in columns and rows, from where it rested
    when the focus left from under it, without taking the focus back."""
    RETRY = 0.25
    """Seconds before asking hill-ops for the focus again after it said no,
    while its strip keeps the focus."""

    def __init__(self) -> None:
        self.seen: tuple[int, int] | None = None
        """Where the mouse was last seen, as (x, y) in the program's pane."""
        self.part: object = None
        """What it was over then; None for nothing that takes the focus."""
        self.resting = False
        """Whether the mouse rests where the focus left from under it."""
        self.rest: tuple[int, int] | None = None
        """Where it rests; None until it's seen."""
        self.refused = 0.0
        """When hill-ops last said no to taking the focus."""
        self.beaten = False
        """Whether take_focus() last said no for a move made before one
        that took the focus elsewhere: a move handled late."""

    def moved(self, at: tuple[int, int], part: object, focused: bool) -> bool:
        """The mouse moved to `at`, (x, y) such as a Textual event's
        `screen_offset`, over `part`, which has the focus or not: whether
        `part` should take it now."""
        self.seen, self.part = at, part
        if part is None:
            return False
        if focused:
            self.resting = False
            return False
        if self.resting:
            if self.rest is None:
                self.rest = at
            if abs(at[0] - self.rest[0]) <= self.NUDGE[0] and abs(at[1] - self.rest[1]) <= self.NUDGE[1]:
                return False
            self.resting = False
        return True

    def left(self, part: object) -> None:
        """The focus left `part`. If the mouse was over it, or hasn't been
        seen over anything since, it rests there until it moves away."""
        if self.part is None or part is self.part:
            self.resting = True
            self.rest = self.seen if self.part is not None else None

    def take_focus(self, when: float | None = None) -> bool:
        """Take hill-ops's focus for the pane this program runs in, for the
        move made at `when` (see `take_focus`); hill-ops says no while its
        strip keeps the focus, and isn't asked again for a moment. A no for
        a move handled late doesn't wait: the next may be newer.

        Behind hill-ops's relay (`RELAYED`) it doesn't ask, and says no: the
        relay asked as it read the move, and an ask stamped once the program
        got to it, later while it's busy, could beat a move made after it
        into another pane, and take the focus back from there."""
        if _relayed():
            self.beaten = False
            return False
        if time.monotonic() - self.refused < self.RETRY:
            return False
        taken, self.beaten = _take(None, when, self.seen)
        if taken:
            return True
        if not self.beaten:
            self.refused = time.monotonic()
        return False


def _relayed() -> bool:
    """Whether this program runs behind hill-ops's relay, in this pane."""
    tmux, pane = os.environ.get("TMUX"), os.environ.get("TMUX_PANE")
    return bool(tmux and pane) and os.environ.get(RELAYED) == f"{tmux} {pane}"


def line(method: str, **params: Any) -> bytes:
    """One message: a JSON-RPC notification on a line of its own."""
    return (json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n").encode()


async def connect(
    path: str, wait: float = 5.0, limit: int = 2**16,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Open the channel, retrying every 50 ms for up to `wait` seconds while
    hill-ops's strip starts. `limit` is the longest line the reader takes
    (asyncio's default): `readline()` raises ValueError past it."""
    loop = asyncio.get_running_loop()
    give_up = loop.time() + wait
    while True:
        try:
            return await asyncio.open_unix_connection(path, limit=limit)
        except (FileNotFoundError, ConnectionRefusedError):
            if loop.time() >= give_up:
                raise
            await asyncio.sleep(0.05)


def _tree(nodes: Iterable[tuple]) -> list[list]:
    """A key tree as lists: `[key, label, line]` for a command, `[key, label,
    [nodes...]]` for a group."""
    return [[key, label, line if isinstance(line, str) else _tree(line)] for key, label, line in nodes]


class Client:
    """A connection to hill-ops. It says hello once connected, and again after
    reconnecting if the strip restarts; messages sent while it isn't
    connected wait until it is. Handlers get each message's params."""

    def __init__(
        self,
        path: str,
        app: str,
        profile: str | None = None,
        keys: Iterable[tuple] = (),
        commands: Iterable[tuple] = (),
        help: Iterable[tuple] = (),
        docs: str | None = None,
        tree: Iterable[tuple] = (),
        version: str | None = None,
        tabs: dict[str, str] | None = None,
    ) -> None:
        self.path = path
        self.hello = {
            "app": app,
            "profile": profile,
            "keys": [list(k) for k in keys],
            "commands": [list(c) for c in commands],
            "help": [[title, [list(e) for e in entries]] for title, entries in help],
            "docs": docs,
            "tree": _tree(tree),
            "pane": os.environ.get("TMUX_PANE"),
        }
        if version:
            self.hello["version"] = version
        if tabs:
            self.hello["tabs"] = dict(tabs)
        self.handlers: dict[str, Callable[[dict], Any]] = {}
        self.hello_handlers: list[Callable[[], Any]] = []
        self._writer: asyncio.StreamWriter | None = None
        self._waiting: list[bytes] = []
        self._closed = False

    @classmethod
    def from_env(
        cls,
        app: str,
        profile: str | None = None,
        keys: Iterable[tuple] = (),
        commands: Iterable[tuple] = (),
        help: Iterable[tuple] = (),
        docs: str | None = None,
        tree: Iterable[tuple] = (),
        version: str | None = None,
        tabs: dict[str, str] | None = None,
    ) -> Client | None:
        """A client for the channel in $HILL_SOCKET, or None outside hill."""
        path = os.environ.get(SOCKET)
        return cls(path, app, profile, keys, commands, help, docs, tree, version, tabs) if path else None

    @property
    def connected(self) -> bool:
        return self._writer is not None

    def on(self, method: str, handler: Callable[[dict], Any]) -> None:
        """Call `handler(params)` for each `method` message from hill-ops."""
        self.handlers[method] = handler

    def on_hello(self, handler: Callable[[], Any]) -> None:
        """Call `handler()` each time the client says hello: once connected,
        and again after each reconnect. hill-ops starts a fresh peer at each
        hello, so this is where an app sends again what that peer should hold
        (palace's overview). What waited is sent first; a handler may be async."""
        self.hello_handlers.append(handler)

    def send(self, method: str, **params: Any) -> None:
        """Send a message now, or once connected. Never waits."""
        message = line(method, **params)
        if self._writer is not None:
            self._writer.write(message)
        else:
            self._waiting = [*self._waiting[-99:], message]

    async def run(self) -> None:
        """Stay connected until closed: say hello, pass on what hill-ops sends,
        and reconnect when the connection drops; at each hello, call the
        `on_hello` handlers."""
        delay = 0.05
        while not self._closed:
            try:
                reader, writer = await connect(self.path, wait=0)
            except OSError:
                await asyncio.sleep(delay)
                delay = min(delay * 2, 1.0)
                continue
            delay = 0.05
            self._writer = writer
            writer.write(line("hello", **self.hello))
            for message in self._waiting:
                writer.write(message)
            self._waiting = []
            for handler in self.hello_handlers:
                result = handler()
                if inspect.isawaitable(result):
                    await result
            try:
                while raw := await reader.readline():
                    await self._dispatch(raw)
            except (OSError, ValueError):
                pass  # dropped, or a line too long: connect again
            finally:
                self._writer = None
                writer.close()

    def close(self) -> None:
        """Stop `run()` and close the connection."""
        self._closed = True
        if self._writer is not None:
            self._writer.close()

    async def _dispatch(self, raw: bytes) -> None:
        try:
            message = json.loads(raw)
            handler = self.handlers.get(message["method"])
            params = message.get("params") or {}
        except (ValueError, KeyError, TypeError):
            return
        if handler is not None:
            result = handler(params)
            if inspect.isawaitable(result):
                await result
