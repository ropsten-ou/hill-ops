"""The strip's process (`hill-ops _strip`): a crash in the strip leaves its
traceback and the strip comes back, the app saying hello again (work/054)."""

import asyncio
import json
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from textual.app import App

import hill_ops.panel
from hill_ops import cli
from hill_ops.events import EventLog
from hill_ops.panel import Panel
from hill_client import Client
from test_panel import FakeTmux, until


class Crashy(App):
    """A stand-in for the Panel: the first raises in a handler, as 142's
    TypeError on a click in the Overview did; the next ends cleanly."""

    made: list["Crashy"] = []

    def __init__(self, *args, **kwargs):
        super().__init__()
        Crashy.made.append(self)

    def run(self, **kwargs):
        return super().run(headless=True)

    def on_mount(self) -> None:
        if len(Crashy.made) == 1:
            raise TypeError("an override took one argument too many")
        self.exit()


def crash_lines(log: Path) -> list[dict]:
    return [e for e in map(json.loads, log.read_text().splitlines()) if e["event"] == "crash"]


def test_a_crash_in_the_strip_leaves_its_traceback_and_the_strip_comes_back(monkeypatch, tmp_path, state_home):
    Crashy.made = []
    monkeypatch.setattr(hill_ops.panel, "Panel", Crashy)
    log = state_home / "events" / "s.jsonl"
    monkeypatch.setenv("HILL_EVENTS", str(log))
    monkeypatch.setenv("HILL_SOCKET", str(tmp_path / "c.sock"))
    monkeypatch.setattr(sys, "argv", ["hill-ops", "_strip"])
    try:
        cli.main()
    except SystemExit as e:
        assert e.code in (0, None)
    assert len(Crashy.made) == 2  # the strip came back
    [crash] = crash_lines(log)
    assert crash["error"] == "TypeError" and crash["restarts"] == 1
    traceback = (state_home / "crashes" / crash["file"]).read_text()
    assert traceback.startswith("Traceback") and "TypeError: an override took one argument too many" in traceback
    assert "on_mount" in traceback  # where it raised, for the session that reads it
    assert "argument too many" not in log.read_text()  # the message stays in the file: it can hold your text


def test_crashing_as_it_starts_again_and_again_gives_up(state_home):
    import hill_ops.strip

    class Always(App):
        def on_mount(self):
            raise ValueError("at once")

    made = []
    log = EventLog(state_home / "events" / "s.jsonl")
    assert hill_ops.strip.run(lambda after: made.append(Always()) or made[-1], log, headless=True) == 1
    assert len(made) == hill_ops.strip.QUICK_CRASHES
    crashes = crash_lines(log.path)
    assert [c["restarts"] for c in crashes] == list(range(1, hill_ops.strip.QUICK_CRASHES + 1))
    assert crashes[-1]["gave_up"] is True and not any(c.get("gave_up") for c in crashes[:-1])
    assert len(list((state_home / "crashes").iterdir())) == hill_ops.strip.QUICK_CRASHES


def test_after_a_crash_the_app_says_hello_to_the_new_strip(state_home):
    import hill_ops.strip

    # A real Panel, the app a real hill-client: the one the crash closed
    # connects again to the strip that came back (Client reconnects).
    folder = Path(tempfile.mkdtemp(prefix="ws", dir="/tmp"))  # socket paths are short
    socket = folder / "c.sock"
    panels: list[Panel] = []

    def make(after):
        panels.append(Panel(socket, app_pane="%0", tmux=FakeTmux(), event_log=log, after=after))
        return panels[-1]

    def boom():
        raise TypeError("a click in the Overview")

    status = []
    log = EventLog(state_home / "events" / "s.jsonl")
    strip = threading.Thread(target=lambda: status.append(hill_ops.strip.run(make, log, headless=True)))

    async def go():
        client = Client(socket, "demo")
        hellos = []
        client.on_hello(lambda: hellos.append(len(panels)))
        task = asyncio.create_task(client.run())
        await until(lambda: panels and panels[0].hub.stack, "the first hello")
        panels[0].call_from_thread(panels[0].call_later, boom)
        await until(lambda: len(panels) == 2 and panels[1].hub.stack, "the hello to the strip that came back")
        assert [p.app for p in panels[1].hub.stack] == ["demo"]
        assert len(hellos) == 2
        assert panels[1].layout is panels[0].layout  # the panes the first ran still run: the second knows them
        panels[1].call_from_thread(panels[1].exit)
        client.close()
        task.cancel()

    strip.start()
    try:
        asyncio.run(go())
        strip.join(10)
    finally:
        shutil.rmtree(folder)
    assert status == [0]
    [crash] = crash_lines(state_home / "events" / "s.jsonl")
    assert crash["error"] == "TypeError"
