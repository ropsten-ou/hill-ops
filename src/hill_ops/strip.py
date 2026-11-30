"""The strip's process, `hill-ops _strip`: it runs the Panel, and when the
Panel crashes, keeps its traceback and runs a new one (work/054).

The hub lives in the strip, so a crash used to close the channel with it:
the app ran on alone, with no Overview and no panes following it, and the
traceback went with the pane. Now the traceback goes to a file of its own in
state_home()/crashes, and the event log gets a `crash` line naming it, its
exception's class in `error`. The message stays in the file, since it can
hold your text. The new Panel opens the channel again, and the app's
hill-client connects and says hello again, as it does after any drop.
The process outlives the crash, so the new Panel takes over the old one's
Layout: the panes beside the app still run, and the strip still knows them,
where they go and which shows, and gives them back to the app at its hello.

A Panel that crashes again and again as it starts would restart forever, so
after QUICK_CRASHES in a row, each within QUICK seconds of its start, the
strip gives up, as before, its last `crash` line saying `gave_up`.
"""

from __future__ import annotations

import os
import time
import traceback
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from textual.app import App

from .events import EventLog
from .paths import state_home

QUICK = 10.0
"""Seconds: a crash this soon after the Panel started counts as quick."""
QUICK_CRASHES = 3
"""Quick crashes in a row after which the strip gives up."""


def crash_dir() -> Path:
    return state_home() / "crashes"


def run(make: Callable[[App | None], App], log: EventLog, headless: bool = False) -> int:
    """Run the app `make(None)` gives, then `make(the one that crashed)`
    after each crash, and return the exit status: 0 once one ends without
    crashing, 1 once it gave up. The Panel takes over the layout of the one
    before it, whose panes still run."""
    restarts = quick = 0
    app: App | None = None
    while True:
        started = time.monotonic()
        app = make(app)
        app.run(headless=headless)
        if app.return_code != 1:
            return app.return_code or 0
        restarts += 1
        quick = quick + 1 if time.monotonic() - started < QUICK else 0
        error = getattr(app, "_exception", None)  # Textual keeps the first exception it handled
        gave_up = quick >= QUICK_CRASHES
        log.record("crash", None, error=type(error).__name__ if error else None,
                   file=_keep(error, restarts), restarts=restarts, **({"gave_up": True} if gave_up else {}))
        log.flush()
        if gave_up:
            return 1


def _keep(error: BaseException | None, restarts: int) -> str | None:
    """Write the traceback of `error` to a file in crash_dir() and return its
    name; None when there is none, or it can't be written."""
    if error is None:
        return None
    name = f"{datetime.now().astimezone():%Y-%m-%dT%H-%M-%S}-{os.getpid()}-{restarts}.txt"
    try:
        crash_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(crash_dir() / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(traceback.format_exception(error)))
    except OSError:
        return None
    return name
