"""The event log: what happens in a session, kept for Claude, which reads it
in the strip to help with settings, keys and commands.

It holds what apps report over the channel and what the strip does for
them, one JSON object per line, and never the text on screen or what you
type: a command keeps its name, and its argument only when that's one of the
choices the command lists; a question from the app keeps neither its
wording, which can hold a note's title, nor its answer; a question you ask
Claude keeps neither, nor Claude's answer.

An app's own keys and clicks come as `used`, by the name of the action in its
code, never what it acted on; the same key pressed again and again, such as
↓ held down, is one line with how many `times`, and the `ms` of its first and
`last_ms` of its last, so the gap between two runs can be read (hill
work/173).

Each session writes a file of its own in state_home()/events, named for when
it started; a session removes the files older than KEEP_DAYS when it starts.
Hill → Event log turns it off.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .paths import config_home, state_home

EVENTS = (
    "start", "hello", "bye", "run", "settings.open", "settings.changed", "help.open", "command.open",
    "command", "ask", "answer", "claude.open", "claude.ask", "claude.take", "claude.copy", "tip", "close", "problem",
    "error", "used", "used.dropped", "panes", "panes.end", "over", "over.done", "overview.pick", "search", "work.filed", "project.made", "resize",
    "end", "focus", "focus.take", "focus.select", "focus.hidden", "crash",
    "tree.open", "tree", "tab", "offer.dropped", "claude.close", "settings", "away", "back",
)
"""What the log records."""
TRACE = ("focus", "focus.take", "focus.select", "focus.hidden")
"""The trace of the focus (hill work/125): which pane got it and what moved
it, each line with `ms`, the time.monotonic() in milliseconds that tmux's
@hill-mouse-at keeps too. For a session reading the log after a jump of the
focus; Claude in the strip doesn't get them."""
SNAPSHOTS = ("settings",)
"""What was in force, for a session reading the log back, such as a change's
check (work/057); Claude in the strip gets the settings themselves."""
PRESENCE = ("away", "back")
"""When the terminal's window lost the focus and got it back (work/057), so a
time measure can leave out the minutes nobody was there; Claude in the strip
doesn't get them."""
USED_ACTION = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)?(\(-?\d+(, ?-?\d+)*\))?")
"""An action's name as code writes it, with numbers for arguments at most:
`toggle_map`, `app.cursor_down`, `move(-7)`; never words or a path."""
USED_LENGTH = 40
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,39}")
"""What `hello`'s `version` must look like to be logged: a git describe
(`e97ff94-dirty`) or a package's version (`0.3.1`), never a space or a
slash, so never a title or a path."""
USED_BY = ("key", "click", "wheel", "idle")
USED_CONTEXT = {
    "line": ("item", "project", "folder", "note"),
    "turn": ("yours", "other"),
    "overview": ("top", "quiet", "no"),
    "fold": ("open", "close"),
    "zoomed": ("yes", "no"),
    "outcome": ("done", "noop"),
    "on": ("blank", "header", "text", "border", "mark"),
}
"""The context words a use may carry, each from a fixed set, so it says what
kind of line a pick or a fold was on, never which: palace's list (hill
work/113). `lines`, how long the list was, is a count, under USED_LINES.
`outcome` says whether the use did anything (`noop`: `t` with no project
under the cursor), and `on` what a click that hit nothing, the action
`nothing`, was on (work/057)."""
USED_LINES = 100_000
KEEP_DAYS = 30
SETTING = "events"
"""The key of Hill → Event log in hill-ops's settings.json."""


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _ms() -> int:
    """Now, in milliseconds of time.monotonic(), as the trace's `ms` (TRACE)."""
    return int(1000 * time.monotonic())


def log_dir() -> Path:
    return state_home() / "events"


def is_on() -> bool:
    """Hill → Event log: on unless it's been turned off. Read from the file,
    since the host doesn't load the settings panel."""
    try:
        return json.loads((config_home() / "settings.json").read_text()).get(SETTING) is not False
    except (OSError, ValueError, AttributeError):
        return True


def prune(days: int = KEEP_DAYS) -> None:
    """Remove the logs of sessions that ended more than `days` ago, and the
    strip's crash files (strip.py) as old."""
    cutoff = time.time() - days * 86400
    for path in [*log_dir().glob("*.jsonl"), *(state_home() / "crashes").glob("*.txt")]:
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass


def command_words(line: str, commands: list[list]) -> dict[str, Any]:
    """What the log keeps of a command line: the command's name, or None if
    the app has no such command, and its argument as `choice` when it's one
    of the command's choices. The rest, such as a title or a path, is yours."""
    name, _, rest = line.strip().partition(" ")
    rest = rest.strip()
    for command in commands:
        if command[0] == name:
            choices = command[3] if len(command) > 3 and isinstance(command[3], list) else []
            return {"name": name, "choice": rest} if rest and rest in map(str, choices) else {"name": name}
    return {"name": None}


def used_words(params: dict, sections: list[str]) -> dict[str, Any] | None:
    """What the log keeps of an app's `used`: the action's name, `by` a key,
    a click, the wheel or `idle` (the app acting on its own once you've been
    away, as palace's restart when idle, work/053), and the `part` of the app, one of its help's `sections`; or
    None when any of them is something else, which might be yours. Then each
    context word in its fixed set (USED_CONTEXT) and `lines`, a count; any
    other word, or one out of its set, is dropped and the use kept."""
    action, by, part = params.get("action"), params.get("by"), params.get("part")
    if not (isinstance(action, str) and len(action) <= USED_LENGTH and USED_ACTION.fullmatch(action)):
        return None
    if by not in USED_BY or not isinstance(part, str) or part not in sections:
        return None
    words: dict[str, Any] = {"action": action, "by": by, "part": part}
    for key, allowed in USED_CONTEXT.items():
        if isinstance(value := params.get(key), str) and value in allowed:
            words[key] = value
    if type(lines := params.get("lines")) is int and 0 <= lines < USED_LINES:
        words["lines"] = lines
    return words


def used_refused(params: dict, sections: list[str]) -> dict[str, str] | None:
    """What the log keeps of a `used` that `used_words` refuses, for a
    `used.dropped` line (work/057): the field that failed, `action`, `by` or
    `part`, never what it held, and the action's name when that passed, since
    it's code; None when the use is kept."""
    if used_words(params, sections) is not None:
        return None
    action, by = params.get("action"), params.get("by")
    if not (isinstance(action, str) and len(action) <= USED_LENGTH and USED_ACTION.fullmatch(action)):
        return {"field": "action"}
    return {"field": "by" if by not in USED_BY else "part", "action": action}


def settings_words(groups: list) -> dict[str, Any]:
    """What the log keeps of the settings in force (`settings`, work/057):
    each one's value, named as `:set` names it (its group's id and its key,
    by dots), when the value is one of its choices; one set by hand to
    anything else, which might be a path or a title, is left out."""
    words: dict[str, Any] = {}
    for group in groups:
        for setting in group.settings:
            value = group.value(setting)
            if _among(value, setting.options()):
                words[".".join((group.id, *setting.key))] = value
    return words


def _among(value: Any, choices: list) -> bool:
    """`value` is one of `choices`, and of its type: 1 isn't True."""
    return any(value == choice and type(value) is type(choice) for choice in choices)


def setting_words(params: dict, groups: list) -> dict[str, Any] | None:
    """What the log keeps of an app's `setting`, a change it made itself
    (work/057): its `group`, `key` and `value` when the group is one of the
    app's, the key one of its settings and the value one of that setting's
    choices; else None. A setting the app's profile lacks shows in the
    `settings` line at its hello, read from the same profile."""
    group_id, key, value = params.get("group"), params.get("key"), params.get("value")
    if not isinstance(key, list):
        return None
    for group in groups:
        for setting in group.settings if group.id == group_id else ():
            if list(setting.key) == key and _among(value, setting.options()):
                return {"group": group_id, "key": key, "value": value}
    return None


def version_words(version: str | None) -> dict[str, str]:
    """What the log keeps of an app's version in `hello`: `{"version": ...}`
    when it reads as one (VERSION), else nothing."""
    return {"version": version} if isinstance(version, str) and VERSION.fullmatch(version) else {}


_RUN_KEYS = ("time", "event", "app", "times", "ms", "last_ms")
"""A run's own fields, beside the use's words."""


class EventLog:
    """A session's log, at `path` (None records nothing). Each event goes on
    a line of its own as it happens, while the log is on; a log that can't
    be written is skipped, so it never gets in the way. A `use` waits for the
    next, to fold a run of the same one into a line: `flush` writes it."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.run: dict[str, Any] | None = None
        """The run of uses going on, not written yet."""

    @classmethod
    def new(cls) -> EventLog:
        """A log for a session starting now."""
        return cls(log_dir() / f"{datetime.now().astimezone():%Y-%m-%dT%H-%M-%S}-{os.getpid()}.jsonl")

    def record(self, event: str, app: str | None = None, **details: Any) -> None:
        """Add an event, with the app it concerns and its own fields, after
        the run of uses before it."""
        self.flush()
        self.write({"time": now(), "event": event, "app": app} | details)

    def use(self, app: str, event: str = "used", **words: Any) -> None:
        """An app's key or click, as `used_words` keeps it, or one refused,
        `used.dropped` as `used_refused` keeps it: one more of the run going
        on, when its event and words are the same, or the first of a new one,
        once that run is written. The run keeps `ms`, its first use's
        time.monotonic() in ms, and `last_ms`, its last's (hill work/173)."""
        ms = _ms()
        if self.run is not None and self.run["app"] == app and self.run["event"] == event and \
                {k: v for k, v in self.run.items() if k not in _RUN_KEYS} == words:
            self.run["times"] += 1
            self.run["last_ms"] = ms
            return
        self.flush()
        self.run = {"time": now(), "event": event, "app": app} | words | {"times": 1, "ms": ms, "last_ms": ms}

    def flush(self) -> None:
        """Write the run of uses going on, if there is one."""
        run, self.run = self.run, None
        if run is not None:
            self.write(run)

    def write(self, entry: dict[str, Any]) -> None:
        if self.path is None or not is_on():
            return
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass
