import asyncio
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from textual import events
from textual.pilot import _get_mouse_message_arguments

from keyline import Keyline
from settings_panel import SettingsScreen
import hill_ops.panel
from hill_ops import claude
from hill_ops.events import EVENTS, SNAPSHOTS, TRACE, EventLog
from hill_ops.layout import ONE_PANE, PANEL_CLAUDE
from hill_ops.panel import Panel, SettingsApp
from hill_ops.screens import HelpScreen, PanelScreen
from hill_client import Client

# The help line shows a group's `where`, its file unless the profile says:
# under tmp_path that is long enough to wrap, by as many rows as the path
# is long, and move the rows the tests check (work/029).
PROFILE = """\
app = "demo"

[[groups]]
id = "list"
name = "List"
file = "${DEMO_HOME}/settings.json"
where = "demo/settings.json"

  [[groups.settings]]
  key = ["notes", "sort"]
  label = "Sort by"
  choices = ["title", "modified"]
  default = "title"

[[groups]]
id = "preview"
name = "Preview"
file = "${DEMO_HOME}/settings.json"
where = "demo/settings.json"

  [[groups.settings]]
  key = ["notes", "preview"]
  label = "Preview"
  choices = [false, true]
  default = true
"""


class FakeTmux:
    """Records tmux commands; the window is 30 rows, and the pane with the
    focus is the one last selected, the app's (%0) to start with. A new
    window's pane is %10, %11 and so on. What tmux's control mode reports
    comes from `report()`, and `signal()` ends a `wait()`. A pane's width is
    in `widths`, 30 if it isn't. A `; set -g @hill-mouse-at N` after a
    command is a command of its own: N goes in `stamps`, with the pane
    selected (hill work/125). The window is `window_width` wide, 200 unless
    a test makes it narrow."""

    def __init__(self):
        self.calls = []
        self.stamps = []
        self.widths = {}
        self.active = "%0"
        self.window_width = 200  # wider than Layout → One pane below
        self.next_pane = 10
        self.reports = asyncio.Queue()
        self.signals = {}

    def run(self, *args):
        if args[:2] == ("if", "-F") and args[3].startswith("select-pane -t "):
            # The panel's take for a mouse move: granted, as when no newer move took the focus.
            self.calls.append(args)
            words = args[3].split()
            self.active = words[2]
            self.stamps.append((words[2], int(words[-1])))
            return self.active
        if args[-5:-1] == (";", "set", "-g", "@hill-mouse-at"):
            args, stamp = args[:-5], args[-1]
            self.stamps.append((args[2] if args[:2] == ("select-pane", "-t") else None, int(stamp)))
        self.calls.append(args)
        if args[:2] == ("select-pane", "-t"):
            self.active = args[2]
        if args[:1] == ("new-window",):
            self.next_pane += 1
            return f"%{self.next_pane - 1}"
        if args[:3] == ("display", "-p", "-t") and args[4:] == ("#{pane_active}",):
            return "1" if args[3] == self.active else "0"
        if args[:3] == ("display", "-p", "-t") and args[4:] == ("#{window_id}",):
            return "@0"
        if args[:3] == ("display", "-p", "-t") and args[4:] == ("#{pane_id}",):
            return self.active
        if args[:3] == ("display", "-p", "-t") and args[4:] == ("#{pane_width}",):
            return str(self.widths.get(args[3], 30))
        if args[-1:] == ("#{@hill-status}",):
            return "0"
        if args[-1:] == ("#{window_width} #{window_height}",):
            return "80 30"
        if args[-1:] == ("#{window_width}",):
            return str(self.window_width)
        return "30" if args[:2] == ("display", "-p") else ""

    def report(self, name, *args):
        self.reports.put_nowait((name, list(args)))

    async def notifications(self):
        while True:
            yield await self.reports.get()

    def signal(self, channel):
        self.signals.setdefault(channel, asyncio.Event()).set()

    async def wait(self, channel):
        await self.signals.setdefault(channel, asyncio.Event()).wait()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HILL_CONFIG_HOME", str(tmp_path / "hill"))
    monkeypatch.setenv("DEMO_HOME", str(tmp_path / "demo"))
    monkeypatch.setenv("TMUX_PANE", "%1")
    (tmp_path / "demo.toml").write_text(PROFILE)
    # Unix socket paths are short (104 bytes on macOS); pytest's tmp_path isn't.
    folder = Path(tempfile.mkdtemp(prefix="wp", dir="/tmp"))
    yield SimpleNamespace(root=tmp_path, socket=str(folder / "c.sock"), profile=str(tmp_path / "demo.toml"))
    shutil.rmtree(folder)


async def until(condition, what="condition"):
    for _ in range(300):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


def run_panel(env, script, event_log=None, window_width=200):
    """Run `script(panel, pilot, tmux)` against a strip in a 80×1 terminal,
    in a window `window_width` wide."""
    async def go():
        tmux = FakeTmux()
        tmux.window_width = window_width
        panel = Panel(Path(env.socket), app_pane="%0", tmux=tmux, event_log=event_log)
        async with panel.run_test(size=(80, 1)) as pilot:
            await pilot.pause()
            return await script(panel, pilot, tmux)

    return asyncio.run(go())


def labels(panel):
    return [k.label for k in panel.query_one("#strip", Keyline).keys]


def test_the_strip_shows_the_keys_of_the_last_app_to_say_hello(env):
    async def script(panel, pilot, tmux):
        seen = [labels(panel)]
        palace = Client(env.socket, "demo", env.profile, [(",", "settings", "app.settings"), ("q", "quit", "app.quit")])
        tasks = [asyncio.create_task(palace.run())]
        await until(lambda: panel.hub.active is not None, "hello")
        seen.append(labels(panel))
        micro = Client(env.socket, "micro", None, [("Alt-,", "settings", "settings")])
        tasks.append(asyncio.create_task(micro.run()))
        await until(lambda: panel.hub.active.app == "micro", "micro")
        seen.append(labels(panel))
        micro.close()  # micro quits: palace's keys are back
        await until(lambda: panel.hub.active.app == "demo", "micro gone")
        seen.append(labels(panel))
        palace.close()
        await asyncio.gather(*tasks)
        return seen

    assert run_panel(env, script) == [["settings"], ["settings", "quit"], ["settings"], ["settings", "quit"]]


def test_settings_grow_the_strip_open_on_the_group_and_shrink_back(env):
    async def script(panel, pilot, tmux):
        heard, elsewhere = [], []
        other = Client(env.socket, "other")
        other.on("settings.changed", elsewhere.append)
        demo = Client(env.socket, "demo", env.profile)
        demo.on("settings.changed", heard.append)
        tasks = [asyncio.create_task(other.run())]
        await until(lambda: panel.hub.active is not None, "other")
        tasks.append(asyncio.create_task(demo.run()))
        await until(lambda: panel.hub.active.app == "demo", "demo")
        demo.send("settings.open", group="preview")
        await until(lambda: ("resize-pane", "-t", "%1", "-y", "10") in tmux.calls, "zoom")
        opened = list(tmux.calls)
        await pilot.resize_terminal(80, 10)  # what tmux does to the pane
        await until(lambda: isinstance(panel.screen, SettingsScreen), "settings")
        group = panel.screen.group.id
        await pilot.press("enter")  # Preview: on -> off
        await until(lambda: heard, "settings.changed")
        tmux.calls.clear()
        await pilot.press("escape")
        await pilot.pause()
        closed = list(tmux.calls)
        for client in (demo, other):
            client.close()
        await asyncio.gather(*tasks)
        return opened, group, heard, elsewhere, closed

    opened, group, heard, elsewhere, closed = run_panel(env, script)
    assert ("set", "-g", "@hill-height", "10") in opened  # 1/3 of 30 rows
    assert ("select-pane", "-t", "%1") in opened
    assert group == "preview"
    assert heard == [{"group": "preview", "key": ["notes", "preview"], "value": False}]
    assert elsewhere == []  # only the app whose setting it is hears of it
    saved = json.loads((Path(env.profile).parent / "demo" / "settings.json").read_text())
    assert saved == {"notes": {"preview": False}}
    assert closed == [("set", "-g", "@hill-height", "1"), ("resize-pane", "-t", "%1", "-y", "1"), ("select-pane", "-t", "%0")]


def test_an_apps_overview_is_the_panels_first_tab_and_a_pick_goes_back(env):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        picked = []
        demo = Client(env.socket, "demo", env.profile)
        demo.on("overview.pick", picked.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        lines = [
            {"id": "a/1.md", "text": [["● ", "red"], ["first item", ""]], "help": "waits for your go"},
            {"separator": True},
            {"id": "b/2.md", "text": "second item", "help": ""},
            {"separator": True, "label": "later"},
            {"id": "c/9.md", "text": "ninth item", "help": ""},
            "not a line",
        ]
        demo.send("overview", title="Overview", where="work items", verb="select", lines=lines)
        await until(lambda: panel.hub.active.overview is not None, "overview")
        demo.send("command.open")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, PanelScreen), "panel")
        await pilot.pause()
        screen = panel.screen
        tabs = [str(t.render()) for t in screen.query(".tab")]
        group = screen.group.id
        rows = [str(r.render()) for r in screen.query("#body .row") if not r.has_class("-separator")]
        rule, named = (r.render_line(0).text for r in screen.query("#body .row.-separator"))
        screen.set_focus(None)  # the settings, not the line
        await pilot.press("down", "enter")
        await until(lambda: picked, "overview.pick")
        demo.send("overview", lines=[{"id": "c/3.md", "text": "third item"}])
        await until(lambda: [str(r.render()) for r in screen.query("#body .row")] == ["third item"], "new lines")
        demo.close()
        await task
        return tabs, group, rows, rule, named, picked, isinstance(panel.screen, PanelScreen)

    tabs, group, rows, rule, named, picked, still_open = run_panel(env, script, log)
    assert tabs[0] == "1 Overview" and "2 List" in tabs
    assert group == "demo:overview"
    assert rows == ["● first item", "second item", "ninth item"]
    assert set(rule) == {"─"} and len(rule) > 60  # across the panel, at 80 columns
    assert named.startswith("── later ─") and len(named) == len(rule)  # its label names the group under it
    assert picked  # down stepped over the separator == [{"id": "b/2.md"}]
    assert still_open
    events = [json.loads(line) for line in (env.root / "events.jsonl").read_text().splitlines()]
    assert {"event": "overview.pick", "app": "demo"} in [{k: e[k] for k in ("event", "app")} for e in events]
    assert "b/2.md" not in (env.root / "events.jsonl").read_text()


def test_the_overviews_cursor_is_its_own(env):
    """The panel's cursor and the app's selection don't follow each other
    (work/142): a move in the Overview tells the app nothing, new lines leave
    the cursor, and a pick still goes."""
    async def script(panel, pilot, tmux):
        heard = []
        demo = Client(env.socket, "demo", env.profile)
        demo.on("overview.cursor", lambda params: heard.append(("cursor", params)))
        demo.on("overview.pick", lambda params: heard.append(("pick", params)))
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        lines = [{"id": "a/1.md", "text": "first"}, {"separator": True}, {"id": "b/2.md", "text": "second"},
                 {"id": "c/3.md", "text": "third"}]
        demo.send("overview", title="Overview", lines=lines)
        await until(lambda: panel.hub.active.overview is not None, "overview")
        demo.send("command.open")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, PanelScreen), "panel")
        await pilot.pause()
        screen = panel.screen
        seen = [screen.entry.id]
        screen.set_focus(None)
        await pilot.press("down")
        seen.append(screen.entry.id)
        demo.send("overview", title="Overview", lines=lines)
        await pilot.pause()
        await pilot.pause()
        seen.append(screen.entry.id)
        await pilot.press("enter")
        await until(lambda: heard, "pick")
        demo.close()
        await task
        return seen, heard

    seen, heard = run_panel(env, script)
    assert seen == ["a/1.md", "b/2.md", "b/2.md"]  # the cursor goes only where you move it
    assert heard == [("pick", {"id": "b/2.md"})]


def test_an_app_asks_for_a_line_of_its_overview(env, monkeypatch):
    """hill work/193: `overview.select` puts the cursor on a line, in a panel
    that opens later and in one open, and the next command carries it; a line
    there isn't is nothing, and the app hears of none of it."""
    monkeypatch.setattr(PanelScreen, "HOLD_SECONDS", 0.0)
    async def script(panel, pilot, tmux):
        heard = []
        demo = Client(env.socket, "demo", env.profile)
        for method in ("overview.cursor", "overview.pick", "command"):
            demo.on(method, lambda params, method=method: heard.append((method, params)))
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        lines = [{"id": "a/1.md", "text": "first"}, {"separator": True}, {"id": "b/2.md", "text": "second"},
                 {"id": "c/3.md", "text": "third"}]
        demo.send("overview", title="Overview", lines=lines)
        demo.send("overview.select", id="b/2.md")
        demo.send("overview.select", id="no/such.md")
        demo.send("command.open")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, PanelScreen), "panel")
        await pilot.pause()
        screen = panel.screen
        seen = [screen.entry.id]
        demo.send("overview", title="Overview", lines=[lines[0], lines[3]])  # the cursor's line goes
        demo.send("overview.select", id="c/3.md")
        await until(lambda: screen.entry is not None and screen.entry.id == "c/3.md", "the cursor on c")
        panel.send_command(panel.hub.active, "go")
        await until(lambda: heard, "command")
        demo.close()
        await task
        return seen, heard

    seen, heard = run_panel(env, script)
    assert seen == ["b/2.md"]
    assert heard == [("command", {"line": "go", "overview": "c/3.md"})]


@pytest.mark.parametrize("then, carried, opens", [
    (None, "b/2.md", "a/1.md"),  # it waits: the cursor is on b yet; closed meanwhile, the panel opens on a
    ("enter", "b/2.md", "b/2.md"),  # your pick dropped it
])
def test_a_command_carries_the_line_the_cursor_is_on_while_a_select_waits(env, then, carried, opens):
    """hill work/193's review: palace asks no question when the line a `:go` carries is its own
    selection, so one the cursor isn't on yet would skip it (hill work/164)."""
    async def script(panel, pilot, tmux):
        heard = []
        demo = Client(env.socket, "demo", env.profile)
        demo.on("command", heard.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("overview", title="Overview", lines=[{"id": "a/1.md", "text": "first"}, {"id": "b/2.md", "text": "second"}])
        await until(lambda: panel.hub.active.overview is not None, "overview")
        demo.send("command.open")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, PanelScreen), "panel")
        await pilot.pause()
        screen = panel.screen
        screen.set_focus(None)
        await pilot.press("down")  # on b, just now
        demo.send("overview.select", id="a/1.md")
        await until(lambda: screen._asked, "the select waiting")
        if then:
            await pilot.press(then)
        cursor = screen.entry.id
        panel.send_command(panel.hub.active, "go")
        await until(lambda: heard, "command")
        screen.dismiss()
        await until(lambda: not isinstance(panel.screen, PanelScreen), "closed")
        await pilot.pause()
        opens = panel.hub.active.overview_selected
        demo.close()
        await task
        return cursor, heard, opens

    cursor, heard, opened = run_panel(env, script)
    assert cursor == "b/2.md" and heard == [{"line": "go", "overview": carried}] and opened == opens


def test_a_click_in_the_overview_picks_and_a_later_overview_keeps_the_app(env):
    """The panel's own item_clicked takes the line a click was pressed on
    (work/142: its override missed the new argument, and a click on an
    overview line raised); the app stays on the channel through the
    overviews that come after, held while the click's hold lasts."""
    async def script(panel, pilot, tmux):
        heard = []
        demo = Client(env.socket, "demo", env.profile)
        demo.on("overview.pick", heard.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        lines = [{"id": f"x/{n}.md", "text": f"line {n}"} for n in range(6)]
        demo.send("overview", title="Overview", lines=lines)
        await until(lambda: panel.hub.active.overview is not None, "overview")
        demo.send("command.open")
        await pilot.resize_terminal(80, 20)
        await until(lambda: isinstance(panel.screen, PanelScreen), "panel")
        await pilot.pause()
        screen = panel.screen
        screen.set_focus(None)
        await pilot.click(screen.items()[2])
        await pilot.pause()
        await pilot.click(screen.items()[2])
        await until(lambda: heard, "pick")
        demo.send("overview", title="Overview", lines=[{"id": "y.md", "text": "new"}, *lines])
        await pilot.pause()
        held = [str(w.render()) for w in screen.items()][:2]
        screen._touched = 0.0  # the hold ends
        await until(lambda: str(screen.items()[0].render()) == "new", "released")
        alive = panel.hub.active is not None
        demo.close()
        await task
        return heard, held, alive, screen.entry.id

    heard, held, alive, selected = run_panel(env, script)
    assert heard == [{"id": "x/2.md"}]
    assert held == ["line 0", "line 1"]  # the click holds the lines a moment
    assert alive and selected == "x/2.md"


def test_a_pick_reaches_the_app_after_it_restarts_with_the_panel_open(env):
    """The panel stays open while the app quits and starts again: a line
    picked goes to the new connection, not the old one's closed writer
    (work/051); a move goes nowhere (work/142)."""
    async def script(panel, pilot, tmux):
        old_heard, new_heard = [], []
        old = Client(env.socket, "demo", env.profile)
        old.on("overview.pick", old_heard.append)
        old.on("overview.cursor", old_heard.append)
        task = asyncio.create_task(old.run())
        await until(lambda: panel.hub.active is not None, "hello")
        lines = [{"id": "a/1.md", "text": "first"}, {"id": "b/2.md", "text": "second"}]
        old.send("overview", title="Overview", lines=lines)
        await until(lambda: panel.hub.active.overview is not None, "overview")
        old.send("command.open")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, PanelScreen), "panel")
        await pilot.pause()
        old.close()
        await task
        await until(lambda: panel.hub.active is None, "bye")
        new = Client(env.socket, "demo", env.profile)
        new.on("overview.pick", lambda params: new_heard.append(("pick", params)))
        new.on("overview.cursor", lambda params: new_heard.append(("cursor", params)))
        task = asyncio.create_task(new.run())
        await until(lambda: panel.hub.active is not None, "hello again")
        new.send("overview", title="Overview", lines=lines)
        await until(lambda: panel.hub.active.overview is not None, "overview again")
        screen = panel.screen
        screen.set_focus(None)
        await pilot.press("down", "enter")
        await until(lambda: new_heard, "pick")
        await pilot.pause()
        new.close()
        await task
        return old_heard, new_heard, isinstance(panel.screen, PanelScreen)

    old_heard, new_heard, still_open = run_panel(env, script)
    assert still_open
    assert old_heard == []
    assert new_heard == [("pick", {"id": "b/2.md"})]


def test_a_click_on_a_hint_runs_it_in_the_app(env):
    async def script(panel, pilot, tmux):
        ran = []
        demo = Client(env.socket, "demo", env.profile, [(",", "settings", "app.settings")])
        demo.on("run", ran.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await pilot.pause()
        await pilot.click("#strip", offset=(3, 0))
        await until(lambda: ran, "run")
        demo.close()
        await task
        return ran

    assert run_panel(env, script) == [{"action": "app.settings"}]


def test_a_taller_panel_applies_while_open(env):
    async def script(panel, pilot, tmux):
        panel.open_panel("layout")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, SettingsScreen), "settings")
        panel.screen.select(2)  # Layout → Panel height, after the widths
        tmux.calls.clear()
        await pilot.press("enter")  # Panel height: 1/3 -> 1/2
        await pilot.pause()
        return tmux.calls

    assert ("resize-pane", "-t", "%1", "-y", "15") in run_panel(env, script)


def test_hello_logs_the_apps_version_when_it_is_a_version(env):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        for app, version in (("demo", "e97ff94-dirty"), ("other", "Secret plans"), ("third", "/home/x/notes"),
                             ("fourth", None)):
            client = Client(env.socket, app, env.profile, version=version)
            task = asyncio.create_task(client.run())
            await until(lambda: panel.hub.active is not None and panel.hub.active.app == app, f"{app}'s hello")
            client.close()
            await task

    run_panel(env, script, log)
    hellos = [e for e in events_of(log) if e["event"] == "hello"]
    assert [(e["app"], e.get("version")) for e in hellos] == [
        ("demo", "e97ff94-dirty"), ("other", None), ("third", None), ("fourth", None),
    ]


def test_a_profile_is_remembered_after_hello(env):
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.close()
        await task

    run_panel(env, script)
    link = Path(env.profile).parent / "hill" / "profiles" / "demo.toml"
    assert link.is_symlink()


def test_settings_on_their_own_open_on_a_group(env, monkeypatch):
    (Path(env.profile).parent / "hill" / "profiles").mkdir(parents=True)
    (Path(env.profile).parent / "hill" / "profiles" / "demo.toml").symlink_to(env.profile)

    async def go():
        app = SettingsApp("preview")
        async with app.run_test(size=(80, 20)) as pilot:
            await pilot.pause()
            return app.screen.group.id, [g.id for g in app.screen.groups]

    group, groups = asyncio.run(go())
    assert group == "preview"
    assert groups == ["list", "preview", "layout", "hill"]


COMMANDS = [
    ["new", "TITLE", "write a new note"],
    ["rename", "TITLE", "rename the selected note"],
    ["settings", "[GROUP]", "open the settings", ["list", "preview"]],
]
HELP = [["List", [["n", "new"], ["/", "search"]]], ["Map", [["g", "map from here"]]]]


def test_the_command_line_narrows_completes_and_runs(env):
    async def script(panel, pilot, tmux):
        lines = []
        demo = Client(env.socket, "demo", env.profile)
        demo.hello["commands"] = COMMANDS
        demo.on("command", lines.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("command.open")
        await until(lambda: ("resize-pane", "-t", "%1", "-y", "10") in tmux.calls, "grown to the panel")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, PanelScreen) and panel.screen.focused is not None, "the line")
        assert ("set", "-g", "@hill-keep", "1") in tmux.calls  # the mouse doesn't take the focus from it
        matches = panel.screen.query_one("#matches")
        shown = [panel.screen.query_one("Input").value, matches.option_count, matches.display]
        await pilot.press("r")
        shown.append(matches.option_count)  # just rename
        await pilot.press("backspace", "s", "tab")  # completes "settings "
        shown.append(panel.screen.query_one("Input").value)
        shown.append(matches.option_count)  # its choices: list, preview
        await pilot.press("p", "tab", "enter")
        await until(lambda: lines, "the command")
        await until(lambda: not isinstance(panel.screen, PanelScreen), "the panel closed")
        demo.close()
        await task
        return shown, lines

    shown, lines = run_panel(env, script)
    assert shown == [":", 6, True, 1, ":settings ", 2]  # hill-ops's :set, :toggle and :close too
    assert lines == [{"line": "settings preview"}]


def test_the_panels_line_runs_a_command_after_a_colon_and_stays_open(env, agent_log):
    async def script(panel, pilot, tmux):
        lines = []
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["commands"] = COMMANDS
        demo.on("command", lines.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        screen = panel.screen
        talk_hidden = []
        await pilot.press(":")
        talk_hidden.append(screen.has_class("-commanding"))
        await pilot.press("up", "up", "up", "up", "tab", "enter")  # settings, before hill-ops's :set, :toggle and :close
        await until(lambda: lines, "the command")
        said = [[(s.who, s.text) for s in panel.talk.said]]
        await pilot.press(*"hi", "enter")  # no colon: a question
        await until(lambda: panel.talk.said[0].who == "you" and not panel.talk.said[-1].waiting, "the answer")
        said.append([(s.who, s.text) for s in panel.talk.said])
        demo.close()
        await task
        return lines, said, panel.screen is screen, talk_hidden

    lines, said, still_open, talk_hidden = run_panel(env, script)
    assert lines == [{"line": "settings"}]
    assert said == [[("hill", "ran :settings")], [("you", "hi"), ("claude", "hi")]]
    assert still_open and talk_hidden == [True]


TREE = [
    ["s", "settings", [["l", "list", "settings list"], ["p", "preview", "settings preview"]]],
    ["n", "new note", "new"],
    ["x", "broken", "explode"],
]
TREE_KEYS = [(",", "settings", "app.settings"), ("Space", "keys", "hill.tree")]


def test_a_command_carries_the_overviews_cursor(env):
    """A command, entered on the line or picked in the key tree, carries
    the id of the Overview's line the cursor was last moved to, so the app
    can ask when that isn't its own selection (hill work/164); before any
    move, none."""
    async def script(panel, pilot, tmux):
        lines = []
        demo = Client(env.socket, "demo", env.profile, TREE_KEYS, COMMANDS, HELP, tree=TREE)
        demo.on("command", lines.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("overview", title="Overview", lines=[{"id": "a/1.md", "text": "first"}, {"id": "b/2.md", "text": "second"}])
        await until(lambda: panel.hub.active.overview is not None, "overview")
        panel.run_command("new before")  # no move yet
        await until(lambda: len(lines) == 1, "the first command")
        demo.send("command.open")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, PanelScreen), "panel")
        await pilot.pause()
        panel.screen.set_focus(None)
        await pilot.press("down")  # to b/2.md
        panel.run_command("new after")
        await until(lambda: len(lines) == 2, "the second command")
        await until(lambda: not isinstance(panel.screen, PanelScreen), "the panel closed")  # it opened as the command line
        demo.send("tree.open")
        await pilot.resize_terminal(80, 7)
        await until(lambda: type(panel.screen).__name__ == "TreeScreen", "the tree")
        await pilot.press("s", "p")
        await until(lambda: len(lines) == 3, "the tree's command")
        demo.send("overview", title="Overview", lines=[{"id": "a/1.md", "text": "first"}])  # b/2.md went
        await until(lambda: len(panel.hub.active.overview["lines"]) == 1, "the new overview")
        panel.run_command("new gone")
        await until(lambda: len(lines) == 4, "the command after it went")
        demo.close()
        await task
        return lines

    lines = run_panel(env, script)
    assert lines == [
        {"line": "new before"},
        {"line": "new after", "overview": "b/2.md"},
        {"line": "settings preview", "overview": "b/2.md"},
        {"line": "new gone"},  # its line went from the overview: the cursor is on none
    ]


def test_the_key_tree_goes_down_by_keys_and_sends_the_command_picked(env):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        lines = []
        demo = Client(env.socket, "demo", env.profile, TREE_KEYS, COMMANDS, HELP, tree=TREE)
        demo.on("command", lines.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        notes = list(panel.notes)
        demo.send("tree.open")
        await until(lambda: ("resize-pane", "-t", "%1", "-y", "7") in tmux.calls, "grown")
        await pilot.resize_terminal(80, 7)
        await until(lambda: type(panel.screen).__name__ == "TreeScreen", "the tree")
        screen = panel.screen
        shown = [[str(e.render()) for e in screen.query(".entry")]]
        await pilot.press("s")
        shown.append(str(screen.query_one("#path").render()))
        shown.append([str(e.render()) for e in screen.query(".entry")])
        await pilot.press("backspace", "s")
        await pilot.click(screen.query(".entry").last())  # preview
        await until(lambda: lines, "the command")
        await until(lambda: type(panel.screen).__name__ != "TreeScreen", "the tree closed")
        demo.send("help.open", section="commands")
        await until(lambda: type(panel.screen).__name__ == "HelpScreen", "the help")
        commands = dict(panel.screen.sections[2][1])
        demo.close()
        await task
        return notes, shown, lines, commands

    notes, shown, lines, commands = run_panel(env, script, event_log=log)
    assert notes == ["demo's key tree: key “x” runs “explode”, not a command"]
    assert shown == [["s  +settings", "n  new note"], "demo  Space s", ["l  list", "p  preview"]]
    assert lines == [{"line": "settings preview"}]
    assert commands["settings [GROUP]"] == "open the settings (Space s …)"
    assert commands["new TITLE"] == "write a new note (Space n)"
    events = [(e["event"], e.get("name"), e.get("choice")) for e in events_of(log) if e["event"].startswith("tree")]
    assert events == [("tree.open", None, None), ("tree", "settings", "preview")]


def test_the_command_line_shows_each_commands_keys_in_the_tree(env):
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, TREE_KEYS, COMMANDS, tree=TREE)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("command.open")
        await until(lambda: ("resize-pane", "-t", "%1", "-y", "10") in tmux.calls, "grown to the panel")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, PanelScreen) and panel.screen.focused is not None, "the line")
        matches = panel.screen.query_one("#matches")
        shown = [str(matches.get_option_at_index(i).prompt) for i in range(2)]
        demo.close()
        await task
        return shown

    assert run_panel(env, script) == [":new TITLE  Space n  write a new note", ":rename TITLE  rename the selected note"]


def test_a_question_is_answered_or_cancelled_on_the_line(env):
    async def script(panel, pilot, tmux):
        answers = []
        demo = Client(env.socket, "demo", env.profile)
        demo.on("answer", answers.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("ask", id=7, question="Rename “Root” to", value="Root")
        await until(lambda: type(panel.screen).__name__ == "QuestionScreen", "the question")
        value = panel.screen.query_one("Input").value
        await pilot.press("end", "backspace", "backspace", "backspace", "backspace", *"Home", "enter")
        await until(lambda: answers, "the answer")
        demo.send("ask", id=8, question="New note title")
        await until(lambda: type(panel.screen).__name__ == "QuestionScreen", "the second question")
        await pilot.press("escape")
        await until(lambda: len(answers) == 2, "the cancel")
        demo.close()
        await task
        return value, answers

    value, answers = run_panel(env, script)
    assert value == "Root"
    assert answers == [{"id": 7, "value": "Home"}, {"id": 8, "value": None}]


def test_a_long_question_leaves_the_line_room_to_type_and_is_read_as_written(env):
    """hill work/196: a question holds a note's own words, so a bracket in it is no markup
    (`[/notes]` took the strip down), and however long, what is typed after it stays in sight."""
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("ask", id=7, question="Answer [x] of [/notes] " + "and more " * 30, value="yes")
        await until(lambda: type(panel.screen).__name__ == "QuestionScreen", "the question")
        await pilot.pause()
        prompt, line = panel.screen.query_one("#prompt"), panel.screen.query_one("Input")
        got = str(prompt.render()), line.region.x, line.region.width, panel.size.width
        demo.close()
        await task
        return got

    said, x, width, cols = run_panel(env, script)
    assert said.startswith("Answer [x] of [/notes] and more")
    assert x + width <= cols and width >= cols // 4


def test_help_opens_on_the_section_asked_for(env):
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        demo.hello["help"] = HELP
        demo.hello["commands"] = COMMANDS
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("help.open", section="map")
        await until(lambda: ("resize-pane", "-t", "%1", "-y", "10") in tmux.calls, "grown")
        await pilot.resize_terminal(80, 10)
        await until(lambda: type(panel.screen).__name__ == "HelpScreen", "the help")
        titles = [title for title, _ in panel.screen.sections]
        opened_on = panel.screen.current
        await pilot.press("right")
        after = panel.screen.current
        await pilot.press("escape")
        await pilot.pause()
        demo.close()
        await task
        return titles, opened_on, after, type(panel.screen).__name__

    titles, opened_on, after, screen = run_panel(env, script)
    assert titles == ["List", "Map", "Commands", "Strip"]
    assert (opened_on, after) == (1, 2)
    assert screen != "HelpScreen"


def test_a_request_while_the_strip_is_busy_waits_its_turn(env):
    async def script(panel, pilot, tmux):
        answers = []
        demo = Client(env.socket, "demo", env.profile)
        demo.on("answer", answers.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("help.open")
        await until(lambda: type(panel.screen).__name__ == "HelpScreen", "the help")
        demo.send("ask", id=1, question="Sure?")
        await asyncio.sleep(0.2)
        first = type(panel.screen).__name__
        await pilot.press("escape")  # closes the help: the question comes next
        await until(lambda: type(panel.screen).__name__ == "QuestionScreen", "the question")
        await pilot.press("y", "enter")
        await until(lambda: answers, "the answer")
        demo.close()
        await task
        return first, answers

    assert run_panel(env, script) == ("HelpScreen", [{"id": 1, "value": "y"}])


def test_hills_own_hints_run_in_the_strip(env):
    async def script(panel, pilot, tmux):
        ran = []
        micro = Client(env.socket, "micro", None, [("", "help", "hill.help"), ("Ctrl-e", "command", "hill.command")])
        micro.hello["help"] = HELP
        micro.on("run", ran.append)
        task = asyncio.create_task(micro.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await pilot.pause()
        await pilot.click("#strip", offset=(2, 0))  # "help"
        await pilot.resize_terminal(80, 10)
        await until(lambda: type(panel.screen).__name__ == "HelpScreen", "the help")
        await pilot.press("escape")
        micro.close()
        await task
        return ran

    assert run_panel(env, script) == []  # hill-ops ran it; nothing went to the app


def typed(text):
    return ["space" if c == " " else c for c in text]


def test_the_strip_logs_what_it_does_but_not_your_text(env):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        def showing(name):
            return type(panel.screen).__name__ == name

        def typing_in(name):  # once the screen has its input, which may take a moment
            return showing(name) and any(line.has_focus for line in panel.screen.query("Input"))

        demo = Client(env.socket, "demo", env.profile, [(",", "settings", "app.settings")])
        demo.hello["commands"] = COMMANDS
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await pilot.pause()
        await pilot.click("#strip", offset=(3, 0))  # the settings hint, which the app runs
        demo.send("settings.open", group="preview")
        await until(lambda: ("resize-pane", "-t", "%1", "-y", "10") in tmux.calls, "zoom")
        await pilot.resize_terminal(80, 10)
        await until(lambda: showing("PanelScreen"), "settings")
        await pilot.press("enter", "escape")  # Preview: on -> off, and back
        await until(lambda: not showing("PanelScreen"), "the strip back")
        for keys in (["s", "tab", "l", "tab"], typed("rename rome trip")):
            demo.send("command.open")
            await until(lambda: typing_in("PanelScreen"), "the command line")
            await pilot.press(*keys, "enter")
            await until(lambda: not showing("PanelScreen"), "the command sent")
        demo.send("ask", id=1, question="Rename “Rome trip” to", value="Rome trip")
        await until(lambda: typing_in("QuestionScreen"), "the question")
        await pilot.press("escape")
        await until(lambda: not showing("QuestionScreen"), "the question gone")
        demo.close()
        await task
        await until(lambda: "bye" in log.path.read_text(), "bye")

    run_panel(env, script, log)
    text = log.path.read_text()
    # Claude doesn't run in tests, so the tip the panel asks for doesn't come.
    events = [e for e in map(json.loads, text.splitlines()) if e["event"] not in ("problem", *TRACE, *SNAPSHOTS)]
    assert {e["app"] for e in events} == {"demo"}
    assert [{k: v for k, v in e.items() if k not in ("time", "app")} for e in events] == [
        {"event": "hello"},
        {"event": "run", "action": "app.settings"},
        {"event": "settings.open", "group": "preview"},
        {"event": "settings.changed", "group": "preview", "key": ["notes", "preview"], "value": False},
        {"event": "close"},
        {"event": "command.open"},
        {"event": "command", "name": "settings", "choice": "list"},
        {"event": "close"},
        {"event": "command.open"},
        {"event": "command", "name": "rename"},
        {"event": "close"},
        {"event": "ask"},
        {"event": "answer", "answered": False},
        {"event": "close"},
        {"event": "bye"},
    ]
    assert "rome" not in text.lower()  # neither the title typed nor the one in the question
    assert {e["event"] for e in events} <= set(EVENTS)


def test_an_open_asked_for_while_the_panel_is_open_is_recorded(env):
    # The panel opens at start, so most opens come while it's open (work/057,
    # known-issues opens-unrecorded-with-panel-open).
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, [(",", "settings", "app.settings")])
        demo.hello["commands"] = COMMANDS
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("settings.open", group="preview")
        await until(lambda: type(panel.screen).__name__ == "PanelScreen" and panel.screen.query("Input"), "settings")
        await pilot.pause()
        demo.send("command.open")
        await until(lambda: log.path.read_text().count('"command.open"') == 1, "the command line, panel open")
        demo.send("settings.open", group="list")
        demo.send("claude.open")
        await until(lambda: '"claude.open"' in log.path.read_text(), "Claude's line, panel open")
        demo.close()
        await task

    run_panel(env, script, log)
    opens = [(e["event"], e.get("group")) for e in events_of(log) if e["event"].endswith(".open")]
    assert opens == [("settings.open", "preview"), ("command.open", None), ("settings.open", "list"), ("claude.open", None)]


def test_the_settings_in_force_are_logged_at_hello_and_at_start(env):
    # So the settings a session ran with can be read back (work/057).
    log = EventLog(env.root / "events.jsonl")
    (env.root / "demo").mkdir()
    (env.root / "demo" / "settings.json").write_text('{"notes": {"sort": "Secret plans", "preview": false}}')

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, [(",", "settings", "app.settings")])
        task = asyncio.create_task(demo.run())
        await until(lambda: log.path.exists() and '"settings", "app": "demo"' in log.path.read_text(), "the demo's settings")
        demo.close()
        await task

    run_panel(env, script, log)
    lines = [e for e in map(json.loads, log.path.read_text().splitlines()) if e["event"] in ("hello", "settings")]
    assert [(e["event"], e["app"]) for e in lines] == [("settings", "hill"), ("hello", "demo"), ("settings", "demo")]
    assert lines[2]["values"] == {"preview.notes.preview": False}  # the sort set by hand isn't a choice
    assert {"hill.events", "hill.open_at_start"} <= set(lines[0]["values"])
    assert "Secret" not in log.path.read_text()


def test_a_setting_the_app_changes_itself_is_logged_by_app(env):
    # palace's calendar, preview and frontmatter toggles write their own setting
    # (hill app.py's set_pref); the log heard nothing of them (work/057).
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, [(",", "settings", "app.settings")])
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("setting", group="preview", key=["notes", "preview"], value="~/Secret plans")  # not a choice
        demo.send("setting", group="preview", key=["notes", "folder"], value=False)  # no such setting
        demo.send("setting", group="list", key=["notes", "preview"], value=False)  # not in that group
        demo.send("setting", group="preview", key=["notes", "preview"], value=0)  # 0 isn't False
        demo.send("setting", group="list", key=["notes", "sort"], value="modified")
        await until(lambda: log.path.read_text().count('"settings.changed"') == 1, "the change logged")
        demo.close()
        await task

    run_panel(env, script, log)
    changed = [{k: v for k, v in e.items() if k != "time"} for e in events_of(log) if e["event"] == "settings.changed"]
    assert changed == [{"event": "settings.changed", "app": "demo", "group": "list", "key": ["notes", "sort"],
                        "value": "modified", "by": "app"}]
    assert "Secret" not in log.path.read_text()


def test_the_event_log_turns_off_in_hills_settings(env):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        panel.open_panel("hill")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, SettingsScreen), "settings")
        labels = [s.label for s in panel.screen.group.settings]
        panel.screen.select(labels.index("Event log"))
        await pilot.press("enter", "escape")  # on -> off
        await pilot.pause()
        return labels

    assert "Event log" in run_panel(env, script, log)
    events = [e["event"] for e in events_of(log)]
    assert [e for e in events if e != "problem"] == ["settings.open"]  # the tip asked for may come first
    assert json.loads((env.root / "hill" / "settings.json").read_text()) == {"open_at_start": False, "events": False}


def test_the_log_says_when_you_were_away_from_the_window_and_for_how_long(env):
    # tmux's client-focus-out and -in hooks set @hill-away, which the strip follows
    # through its control client (work/057): window-wide, not a move between panes.
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, [("q", "quit", "app.quit")])
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        tmux.report("%subscription-changed", "hill-away", "$0", "-", "-", "-", ":")  # as it subscribes: unset
        tmux.report("%subscription-changed", "hill-away", "$0", "-", "-", "-", ":", "0")  # not a return
        tmux.report("%subscription-changed", "hill-away", "$0", "-", "-", "-", ":", "1")
        tmux.report("%subscription-changed", "hill-away", "$0", "-", "-", "-", ":", "1")  # said again
        await until(lambda: '"away"' in log.path.read_text(), "away")
        await asyncio.sleep(1.2)
        tmux.report("%subscription-changed", "hill-away", "$0", "-", "-", "-", ":", "0")
        tmux.report("%subscription-changed", "other", "$0", "-", "-", "-", ":", "1")  # another subscription
        await until(lambda: '"back"' in log.path.read_text(), "back")
        demo.close()
        await task

    run_panel(env, script, log)
    lines = [{k: v for k, v in e.items() if k != "time"}
             for e in map(json.loads, log.path.read_text().splitlines()) if e["event"] in ("away", "back")]
    assert [(e["event"], e["app"]) for e in lines] == [("away", None), ("back", None)]
    away, back = lines
    assert back["seconds"] == round((back["ms"] - away["ms"]) / 1000) >= 1


def test_the_log_traces_each_move_of_the_focus_and_what_made_it(env):
    # hill work/125: the focus jumps from Claude's pane after a selection;
    # the trace says which pane got it, from which, and what moved it.
    log = EventLog(env.root / "events with a space.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, [("q", "quit", "app.quit")])
        demo.hello["pane"] = "%0"
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        named = [c for c in tmux.calls if "@hill-events" in c]
        view = {"name": "preview", "argv": ["demo", "preview"]}
        demo.send("panes", view=view, claude={"name": "Claude on hill", "argv": ["claude", "hill"]})
        await until(lambda: panel.layout.row == ["%10", "%11"], "the side panes")
        tmux.active = "%11"
        tmux.report("%window-pane-changed", "@0", "%11")  # the mouse took it into Claude's pane
        await until(lambda: panel.hub.focused == "%11", "Claude's pane focused")
        demo.send("panes", view=view, claude={"name": "Claude on projects", "argv": ["claude", "projects"]})
        await until(lambda: panel.layout.row == ["%10", "%12"], "the next item's Claude")
        tmux.active = "%0"
        tmux.report("%window-pane-changed", "@0", "%0")  # tmux gave the focus to the app
        await until(lambda: panel.hub.focused == "%0", "the app focused")
        panel.open_panel("hill")  # the strip takes the focus itself
        await pilot.pause()
        tmux.report("%window-pane-changed", "@0", "%1")  # the strip's own pane
        await until(lambda: log.path.read_text().count('"focus"') == 3, "three moves")
        (env.root / "hill").mkdir(exist_ok=True)
        (env.root / "hill" / "settings.json").write_text(json.dumps({"events": False}))  # as the panel writes it
        panel.hill_setting_changed(SimpleNamespace(id="hill"), hill_ops.panel.EVENT_LOG, False)
        named.append(next(c for c in reversed(tmux.calls) if "@hill-events" in c))
        demo.close()
        await task
        return named

    named = run_panel(env, script, log)
    assert named == [("set", "-g", "@hill-events", str(log.path)), ("set", "-gu", "@hill-events")]
    trace = [json.loads(line) for line in log.path.read_text().splitlines()]
    trace = [e for e in trace if e["event"] in TRACE]
    assert all(isinstance(e.pop("ms"), int) and e.pop("time") and e.pop("app") is None for e in trace)
    assert trace == [
        {"event": "focus", "pane": "%11", "name": "Claude on hill", "left": "%0", "left_name": "demo", "left_shown": True},
        {"event": "focus.hidden", "pane": "%11", "name": "Claude on hill", "how": "break"},
        {"event": "focus", "pane": "%0", "name": "demo", "left": "%11", "left_name": "Claude on hill", "left_shown": False},
        {"event": "focus.select", "pane": "%1", "name": "the strip", "why": "grow"},
        {"event": "focus", "pane": "%1", "name": "the strip", "left": "%0", "left_name": "demo", "left_shown": True},
    ]


def test_the_strips_own_moves_of_the_focus_stamp_when_they_were_made(env):
    # hill work/125: a move the preview handled 0.7 s late, made just before
    # the panel took the focus, was newer than the last stamp and won. Each
    # select-pane of the strip stamps @hill-mouse-at, so it can't.
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        before = int(1000 * time.monotonic())
        await open_panel(demo, panel, pilot, tmux, "settings.open")  # grows, takes the focus
        tmux.active = "%0"
        panel.post_message(events.AppBlur())
        await pilot.pause()
        await pilot.hover("#body", offset=(5, 1))
        await pilot.hover("#body", offset=(5, 4))  # into the panel: it takes the focus
        await pilot.pause()
        await pilot.press("escape")  # back to the app
        await until(lambda: not isinstance(panel.screen, PanelScreen), "the strip's line")
        demo.close()
        await task
        return before, int(1000 * time.monotonic()), tmux.stamps

    before, after, stamps = run_panel(env, script)
    assert [pane for pane, _ in stamps] == ["%1", "%1", "%0"]  # grow, the mouse, back
    assert all(before <= stamp <= after for _, stamp in stamps)


def test_a_move_the_panel_handles_late_takes_the_focus_only_if_none_newer_did(env, agent_log):
    # hill work/125: the strip lags while it arranges panes; a move into the
    # panel handled late took the focus from Claude's pane, stamped as new.
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux, "settings.open")
        tmux.active = "%0"  # the mouse went on into the app
        panel.post_message(events.AppBlur())
        await pilot.pause()
        await pilot.hover("#body", offset=(5, 0))  # rests here: the focus left from under it
        tmux.calls.clear()
        body = panel.screen.query_one("#body").region
        x, y = body.x + 5, body.y + 3
        late = events.MouseMove(None, x, y, 0, 0, 0, False, False, False, screen_x=x, screen_y=y)
        late.time -= 5.0  # read from the terminal 5 s ago, handled only now
        panel.post_message(late)
        await pilot.pause()
        demo.close()
        await task
        return [c for c in tmux.calls if "select-pane" in " ".join(c)], int(1000 * late.time)

    asked, made = run_panel(env, script)
    assert len(asked) == 1
    call = asked[0]
    # Only if no move made later took the focus (@hill-mouse-at), and stamped with its own time.
    assert call[:3] == ("if", "-F", f"#{{e|<:#{{?@hill-mouse-at,#{{@hill-mouse-at}},0}},{made}}}")
    assert call[3] == f"select-pane -t %1 ; set -g @hill-mouse-at {made}"


def test_an_apps_error_is_logged_not_shown(env):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, [("q", "quit", "app.quit")])
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("error", what="push failed")
        demo.send("error", what="x" * 500)
        await until(lambda: log.path.read_text().count('"error"') == 2, "the errors logged")
        shown = labels(panel)
        demo.close()
        await task
        return shown

    assert run_panel(env, script, log) == ["quit"]  # no note on the strip: the app shows its errors itself
    errors = [json.loads(line) for line in log.path.read_text().splitlines() if '"error"' in line]
    assert [(e["app"], e["what"]) for e in errors] == [("demo", "push failed"), ("demo", "x" * 200)]


def test_an_apps_keys_go_in_the_log_by_name_a_run_on_one_line(env, monkeypatch):
    monkeypatch.setattr(hill_ops.panel, "USED_SETTLE", 0.2)
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, [("q", "quit", "app.quit")],
                      help=[("List", [("z", "zoom")]), ("Map", [("g", "the map from here")])])
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        for _ in range(3):
            demo.send("used", action="cursor_down", by="key", part="List")
        demo.send("used", action="Secret plans", by="key", part="List")  # never a title
        demo.send("used", action="zoom", by="key", part="Dear diary")  # nor a part the help doesn't name
        demo.send("used", action="map_here", by="click", part="Map")
        await until(lambda: log.path.exists() and log.path.read_text().count('"used"') == 2, "the runs logged")
        demo.close()
        await task

    run_panel(env, script, log)
    used = [json.loads(line) for line in log.path.read_text().splitlines() if '"used"' in line]
    assert [(e["app"], e["action"], e["by"], e["part"], e["times"]) for e in used] == [
        ("demo", "cursor_down", "key", "List", 3), ("demo", "map_here", "click", "Map", 1),
    ]
    # The two refused leave a trace each: the field that failed, never its value (work/057).
    dropped = [json.loads(line) for line in log.path.read_text().splitlines() if '"used.dropped"' in line]
    assert [{k: v for k, v in e.items() if k not in ("time", "ms", "last_ms")} for e in dropped] == [
        {"event": "used.dropped", "app": "demo", "field": "action", "times": 1},
        {"event": "used.dropped", "app": "demo", "field": "part", "action": "zoom", "times": 1},
    ]
    assert "Secret" not in log.path.read_text() and "diary" not in log.path.read_text()


CLAUDE_KEYS = [(",", "settings", "app.settings"), ("Alt-c", "Claude", "hill.claude")]


def events_of(log):
    """The log's events, without the trace of the focus and the settings in
    force (TRACE and SNAPSHOTS, each tested on its own)."""
    return [e for e in map(json.loads, log.path.read_text().splitlines()) if e["event"] not in (*TRACE, *SNAPSHOTS)]


def tip_label(panel):
    """The tip, or what Claude has to say, on the strip's line."""
    return next((k for k in panel.query_one("#strip", Keyline).keys if k.label.startswith("✦")), None)


def prompts(agent_log):
    """The prompts Claude was sent; none where it never ran (no tip unasked, work/058)."""
    if not agent_log.exists():
        return []
    return [m["params"]["prompt"][0]["text"] for m in map(json.loads, agent_log.read_text().splitlines())
            if m.get("method") == "session/prompt"]


async def open_panel(demo, panel, pilot, tmux, method="claude.open", **params):
    """Alt-c in the app (or `method`, such as settings.open): the panel,
    grown to its height."""
    demo.send(method, **params)
    await until(lambda: ("resize-pane", "-t", "%1", "-y", "10") in tmux.calls, "grown")
    await pilot.resize_terminal(80, 10)
    await until(lambda: isinstance(panel.screen, PanelScreen), "the panel")


def keys_shown(panel):
    """The keys under the panel."""
    return [(k.key, k.label) for k in panel.screen.query_one("#settings-keys", Keyline).keys]


def tip_line(panel):
    return [(k.key, k.label) for k in panel.screen.query_one("#tip", Keyline).keys]


def rows(panel):
    """Where the panel's parts are: their first row and how many rows."""
    return {w.id: (w.region.y, w.region.height) for w in panel.screen.query("#body, #help, #tabs, #talk, #tip, #line")}


def tips_unasked(env):
    """Hill → Claude's tips at `once a session`, which the default no longer is (hill-ops work/058)."""
    (env.root / "hill" / "settings.json").write_text('{"open_at_start": false, "claude_tips": "once a session"}')


def test_by_default_no_tip_comes_unasked_and_alt_c_still_asks_one(env, agent_log, monkeypatch):
    """work/058: 2 of 143 tips offered unasked were taken, so by default (Hill → Claude's tips:
    on Alt-c) none comes on the strip's line, as the panel opens or as the window changes size;
    Alt-c asks one."""
    monkeypatch.setattr(hill_ops.panel, "TIP_AFTER", 0.2)
    monkeypatch.setattr(hill_ops.panel, "RESIZE_SETTLE", 0.1)
    monkeypatch.setenv("FAKE_TIP", '{"tip": "Press m for the map"}')
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None and panel.window_seen is not None, "hello, and the window")
        tmux.report("%layout-change", "@0", "abcd,200x60,0,0,0", "abcd,200x60,0,0,0", "*")  # another monitor
        await asyncio.sleep(1)  # past TIP_AFTER and the resize's settling
        await open_panel(demo, panel, pilot, tmux, "settings.open", group="preview")
        await asyncio.sleep(0.5)
        unasked = list(prompts(agent_log))
        await pilot.press("alt+c")
        await until(lambda: prompts(agent_log) and not panel.asking, "the tip asked")
        demo.close()
        await task
        return unasked, tip_line(panel)

    unasked, tip = run_panel(env, script, log)
    assert unasked == []
    assert tip == [("✦", "Press m for the map")]
    assert [e["event"] for e in events_of(log) if e["event"] in ("claude.open", "tip")] == ["claude.open", "tip"]
    assert hill_ops.panel.TIPS.default == "on Alt-c"


def test_claude_offers_a_tip_once_a_session_and_the_panel_takes_it(env, agent_log, monkeypatch):
    tips_unasked(env)
    monkeypatch.setattr(hill_ops.panel, "TIP_AFTER", 0.2)
    monkeypatch.setenv("FAKE_TIP", json.dumps(
        {"tip": "You turn the preview off: keep it off?", "setting": {"group": "preview", "key": ["notes", "preview"], "value": False}}
    ))
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        heard = []
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.on("settings.changed", heard.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: tip_label(panel) is not None, "the tip")
        shown = tip_label(panel)
        await open_panel(demo, panel, pilot, tmux)
        line = tip_label(panel)  # the tip has left the strip's line for the panel
        tip = tip_line(panel)
        offered = keys_shown(panel)[0]  # the focus is on the line to ask on
        await pilot.press("enter")
        await until(lambda: heard and panel.screen.group.id == "preview", "the setting changed and shown")
        await pilot.pause()
        after = keys_shown(panel)[0], tip_line(panel), panel.screen.setting.label, str(panel.screen.query_one("#help").render())
        await pilot.press("escape")
        await pilot.pause()
        demo.close()
        await task
        return shown, line, tip, offered, after, heard

    shown, line, tip, offered, after, heard = run_panel(env, script, log)
    assert (shown.key, shown.label) == ("Alt-c", "✦ You turn the preview off: keep it off?")
    assert line is None
    assert tip == [("✦", "You turn the preview off: keep it off?"), ("✓", "set Preview → Preview to off")]
    assert offered == ("Ret", "set Preview → Preview to off")
    keys, tip, label, help = after
    assert keys == ("Ret", "ask") and tip == [("✦", "You turn the preview off: keep it off?")]  # taken once
    assert label == "Preview" and "Saved." in help  # the panel shows what changed
    assert heard == [{"group": "preview", "key": ["notes", "preview"], "value": False}]
    assert [e["event"] for e in events_of(log)] == ["hello", "tip", "claude.open", "claude.take", "settings.changed", "close", "bye"]
    assert prompts(agent_log) == [prompts(agent_log)[0]] and prompts(agent_log)[0].startswith("Tip, unasked")


def test_the_panel_serves_a_tip_and_a_click_or_alt_c_gets_another(env, agent_log, monkeypatch):
    tips_unasked(env)  # this test is about a tip offered unasked
    monkeypatch.setenv("FAKE_TIP", '{"tip": "Press m for the map"}')
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux, "settings.open", group="preview")
        await until(lambda: tip_line(panel) == [("✦", "Press m for the map")], "the tip served")
        focused = panel.screen.focused  # the settings have the focus
        await pilot.click("#tip", offset=(2, 0))
        await until(lambda: len(prompts(agent_log)) == 2 and not panel.asking, "another tip")
        await pilot.press("alt+c")
        await until(lambda: len(prompts(agent_log)) == 3 and not panel.asking, "and another")
        await pilot.press("escape")
        await pilot.pause()
        await open_panel(demo, panel, pilot, tmux, "settings.open", group="list")
        again = tip_line(panel)
        demo.close()
        await task
        return focused, again

    focused, again = run_panel(env, script, log)
    assert focused is None
    assert again == [("✦", "Press m for the map")]  # it stays until another is asked for
    asked = prompts(agent_log)
    assert len(asked) == 3
    assert asked[0].startswith("Tip, for the panel as it opened, on Preview → Preview.")
    assert asked[1].startswith("Tip, asked in the panel, on Preview → Preview.") and asked[2].startswith("Tip, asked")
    assert [(e["event"], e.get("about")) for e in events_of(log) if e["event"] in ("claude.open", "tip")] == [
        ("tip", None), ("claude.open", "settings"), ("tip", None), ("claude.open", "settings"), ("tip", None),
    ]


def test_the_tip_line_says_so_while_claude_is_looking(env, agent_log, monkeypatch):
    tips_unasked(env)  # this test is about a tip offered unasked
    monkeypatch.setenv("FAKE_AGENT", "hang")  # no tip until the turn is cancelled

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux, "settings.open")
        await until(lambda: prompts(agent_log), "the tip asked for")
        looking = tip_line(panel)
        demo.close()
        await task
        return looking

    assert run_panel(env, script) == [("✦", "Claude is looking for a tip…")]


def test_a_question_in_the_panel_is_answered_above_the_tip_and_its_help_opens(env, agent_log, monkeypatch):
    tips_unasked(env)  # this test is about a tip offered unasked
    monkeypatch.setenv("FAKE_ANSWER", 'g shows the map from the selected note.\n{"help": "map"}')
    readme = env.root / "README.md"
    readme.write_text("# demo\n\nThe map shows how notes link.\n")
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS, docs=str(readme))
        demo.hello["help"] = HELP
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("how do I see links from rome?"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        said = [(s.who, s.text) for s in panel.talk.said]
        where = rows(panel)
        offered = keys_shown(panel)[0]
        await pilot.press("r")
        typing = keys_shown(panel)[0]  # Ret asks while something's typed
        await pilot.press("backspace", "enter")
        await until(lambda: isinstance(panel.screen, HelpScreen), "the help")
        section = panel.screen.section
        await pilot.press("escape")
        await until(lambda: isinstance(panel.screen, PanelScreen), "back to the panel")
        await pilot.pause()
        back = tmux.active, keys_shown(panel)[0], [(s.who, s.text) for s in panel.talk.said]
        await pilot.press("escape")
        await pilot.pause()
        gone = panel.talk.said
        demo.close()
        await task
        return said, where, offered, typing, section, back, gone

    said, where, offered, typing, section, back, gone = run_panel(env, script, log)
    assert said == [("you", "how do I see links from rome?"), ("claude", "g shows the map from the selected note.")]
    assert where["talk"] == (where["tip"][0] - 2, 2) and where["line"][0] == where["tip"][0] + 1  # above the tip
    assert where["help"][0] == where["body"][0] + where["body"][1]  # the description under the tiles
    assert offered == ("Ret", "open the help on Map")
    assert typing == ("Ret", "ask")
    assert section == "Map"
    assert back == ("%1", ("Ret", "ask"), said)  # still in the strip, the offer taken
    assert gone == []  # your question and its answer go with the panel
    assert [e["event"] for e in events_of(log)] == [
        "hello", "claude.open", "claude.ask", "claude.take", "help.open", "close", "close", "bye",
    ]
    assert "rome" not in log.path.read_text()  # neither the question nor the answer
    tip, question = prompts(agent_log)  # the panel asked for a tip as it opened
    assert question.startswith("Question.") and question.endswith("Their question: how do I see links from rome?")
    assert "The map shows how notes link." in tip  # the app's README, in the first message


def test_claude_offers_a_command_and_ret_runs_it(env, agent_log, monkeypatch):
    monkeypatch.setenv("FAKE_ANSWER", 'Show the preview settings:\n{"command": "settings preview"}')
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        lines = []
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["commands"] = COMMANDS
        demo.on("command", lines.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("where is the preview?"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        offered = keys_shown(panel)[0]
        await pilot.press("enter")
        await until(lambda: lines, "the command")
        said = [(s.who, s.text) for s in panel.talk.said]
        demo.close()
        await task
        return offered, lines, said, isinstance(panel.screen, PanelScreen)

    offered, lines, said, still_open = run_panel(env, script, log)
    assert offered == ("Ret", "run :settings preview")
    assert lines == [{"line": "settings preview"}]
    assert said[-1] == ("hill", "ran :settings preview") and still_open
    assert [e["event"] for e in events_of(log)][-3:] == ["claude.take", "command", "bye"]


def test_a_long_answer_leaves_the_settings_room(env, agent_log, monkeypatch):
    monkeypatch.setenv("FAKE_ANSWER", "\n".join(f"line {i}" for i in range(12)))

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press("h", "i", "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        where = rows(panel)
        keys = keys_shown(panel)
        demo.close()
        await task
        return where, keys

    where, keys = run_panel(env, script)
    assert where["body"] == (where["tabs"][0] + 1, 2)  # the tabs, then a row of tiles
    assert where["help"][0] == where["body"][0] + 2  # the description under them
    below = where["help"][0] + where["help"][1]
    assert where["talk"] == (below, where["tip"][0] - below)  # then the answer, down to the tip, which scrolls
    assert ("PgUp PgDn", "scroll") in keys


def test_an_answer_that_comes_after_the_panel_closed_is_announced_on_the_line(env, agent_log, monkeypatch):
    monkeypatch.setenv("FAKE_ANSWER", "Press , for the settings.")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        panel.ask_question("where are the settings?")
        panel.screen.dismiss(None)  # closed before Claude could answer
        await until(lambda: tip_label(panel) is not None, "the line")
        line = tip_label(panel)
        await open_panel(demo, panel, pilot, tmux)
        said = [(s.who, s.text) for s in panel.talk.said]
        demo.close()
        await task
        return line, said

    line, said = run_panel(env, script, EventLog(env.root / "events.jsonl"))
    assert (line.key, line.label) == ("Alt-c", "✦ Claude has answered")
    assert said == [("you", "where are the settings?"), ("claude", "Press , for the settings.")]


def test_alt_c_in_the_help_gives_a_tip_about_whats_shown(env, agent_log, monkeypatch):
    monkeypatch.setenv("FAKE_TIP", '{"tip": "g maps from the selected note"}')

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        demo.hello["help"] = HELP
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("help.open", section="map")
        await until(lambda: ("resize-pane", "-t", "%1", "-y", "10") in tmux.calls, "zoom")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, HelpScreen), "the help")
        await pilot.press("alt+c")
        await until(lambda: "g maps" in str(panel.screen.query_one("#note").render()), "the tip")
        demo.close()
        await task
        return panel.talk.tip.text

    assert run_panel(env, script, EventLog(env.root / "events.jsonl")) == "g maps from the selected note"  # the panel's too
    assert prompts(agent_log)[0].startswith("Tip, asked in the help, on Map.")


def test_tips_that_are_off_and_a_claude_that_cant_start_say_so(env, agent_log, monkeypatch):
    (env.root / "hill" / "settings.json").write_text('{"open_at_start": false, "claude_tips": "off"}')
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux, "settings.open", group="preview")
        await pilot.press("alt+c")
        off = tip_line(panel)
        await pilot.press("escape")
        await pilot.pause()
        monkeypatch.setenv("HILL_CLAUDE_AGENT", "no-such-agent-here")
        await open_panel(demo, panel, pilot, tmux)  # questions don't need tips
        await pilot.press("h", "i", "enter")
        await until(lambda: not panel.talk.said[-1].waiting, "the problem")
        said = panel.talk.said[-1]
        demo.close()
        await task
        return off, (said.who, said.text)

    off, said = run_panel(env, script, log)
    assert off == [("✦", "Claude's tips are off: Hill → Claude's tips")]
    assert said == ("hill", "Claude needs no-such-agent-here, which can't start")
    assert {"event": "problem", "text": said[1]} in [{k: e.get(k) for k in ("event", "text")} for e in events_of(log)]
    assert not agent_log.exists()  # no agent ran


def test_a_claude_found_nowhere_says_how_to_get_it(env, agent_log, monkeypatch):
    log = EventLog(env.root / "events.jsonl")
    monkeypatch.setattr(claude, "AGENT_PLACES", (str(env.root / "home" / ".local" / "bin"),))
    monkeypatch.setattr(socket, "gethostname", lambda: "homebox")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        monkeypatch.delenv("HILL_CLAUDE_AGENT")
        monkeypatch.setenv("PATH", "/usr/bin:/bin")  # a launch from a bare PATH: the phone's mosh
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press("h", "i", "enter")
        await until(lambda: not panel.talk.said[-1].waiting, "the problem")
        said = panel.talk.said[-1]
        demo.close()
        await task
        return said.who, said.text

    said = run_panel(env, script, log)
    assert said == ("hill", "Claude needs claude-agent-acp, not found on homebox: npm install -g @agentclientprotocol/claude-agent-acp")
    assert {"event": "problem", "text": said[1]} in [{k: e.get(k) for k in ("event", "text")} for e in events_of(log)]


def tip_rows(panel):
    """The tip line's rows as drawn, and its height."""
    tip = panel.screen.query_one("#tip", Keyline)
    return [row.rstrip() for row in tip.render().plain.split("\n")], tip.region.height


def test_a_problem_on_the_tip_line_wraps_onto_up_to_three_rows(env, agent_log, monkeypatch):
    """work/060's ruling: what the tip line says instead of a tip, such as a problem, shows
    whole on the rows it needs, up to 3, the last cut with "…" beyond them; a short one stays
    on one row, and the line to ask on stays on screen."""
    monkeypatch.setattr(claude, "AGENT_PLACES", (str(env.root / "home" / ".local" / "bin"),))
    monkeypatch.setattr(socket, "gethostname", lambda: "homebox")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        monkeypatch.delenv("HILL_CLAUDE_AGENT")
        monkeypatch.setenv("PATH", "/usr/bin:/bin")
        await open_panel(demo, panel, pilot, tmux, "settings.open", group="preview")
        await pilot.pause()
        short = tip_rows(panel)
        await pilot.press("alt+c")
        await until(lambda: panel.tip_problem is not None and not panel.asking, "the problem")
        await pilot.pause()
        wide, wide_parts = tip_rows(panel), rows(panel)
        await pilot.resize_terminal(40, 10)
        await pilot.pause()
        await pilot.pause()
        narrow, narrow_parts = tip_rows(panel), rows(panel)
        demo.close()
        await task
        return short, wide, wide_parts, narrow, narrow_parts

    short, wide, parts, narrow, narrow_parts = run_panel(env, script)
    assert short == (["  ✦  A tip from Claude: Alt-c, or a click here"], 1)
    words = "Claude needs claude-agent-acp, not found on homebox: npm install -g @agentclientprotocol/claude-agent-acp"
    (drawn, height) = wide
    assert height == 2 and " ".join(row.strip() for row in drawn).removeprefix("✦ ").strip() == words
    assert all(len(row) <= 78 for row in drawn) and drawn[1].startswith("     ")  # under the words, not the mark
    assert parts["line"][0] + parts["line"][1] <= 10  # the line to ask on stays on screen
    (drawn, height) = narrow
    assert height == 3 and drawn[2].endswith("…") and all(len(row) <= 38 for row in drawn)
    assert narrow_parts["line"][0] + narrow_parts["line"][1] <= 10


def test_down_and_up_move_between_the_settings_and_the_line(env):
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux, "settings.open", group="list")
        seen = [keys_shown(panel)[0]]
        await pilot.press("down")  # from the last row: the line
        seen.append(keys_shown(panel)[0])
        await pilot.press("v", "1", "space")  # typed, not the settings' keys
        typed_in = panel.screen.query_one("#input").value
        await pilot.press("up")  # back to the settings
        seen.append(keys_shown(panel)[0])
        await pilot.press("v")  # the list view
        seen.append(keys_shown(panel)[0])
        demo.close()
        await task
        return seen, typed_in, panel.screen.view, panel.screen.group.id

    seen, typed_in, view, group = run_panel(env, script)
    assert seen == [("←↑↓→", "move"), ("Ret", "ask"), ("←↑↓→", "move"), ("↑↓", "move")]
    assert (typed_in, view, group) == ("v1 ", "list", "list")


def test_up_from_the_first_row_reaches_the_tabs_where_arrows_switch_tab(env):
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux, "settings.open", group="list")
        screen = panel.screen
        await pilot.press("up")  # the first row: the tabs
        on_tabs = keys_shown(panel)[:2]
        await pilot.press("right")
        await pilot.pause()
        groups = [screen.group.id]
        await pilot.press("down", "down")  # the settings, then the line
        line = screen.focused is not None
        # Tabs below the settings: ↓ from the last row reaches them, ↓ again the line.
        panel.prefs.set(("tabs",), "bottom", "top")
        await screen.build_panel()
        await pilot.press("up")  # from the line: the tabs, just above it
        below = screen.on_tabs
        await pilot.press("left")
        await pilot.pause()
        groups.append(screen.group.id)
        await pilot.press("down")
        demo.close()
        await task
        return on_tabs, groups, line, below, screen.focused is not None

    on_tabs, groups, line, below, line_again = run_panel(env, script)
    assert on_tabs == [("←→", "group"), ("↓", "settings")]
    assert groups == ["preview", "list"]
    assert line and below and line_again


def test_the_panel_opens_at_start_the_app_keeping_the_focus_on_the_overview(env, monkeypatch):
    (env.root / "hill" / "settings.json").write_text("{}")  # Open at start: on, the default

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: ("resize-pane", "-t", "%1", "-y", "10") in tmux.calls, "grown at the hello")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, PanelScreen), "the panel")
        screen = panel.screen
        first = screen.group.id
        # The overview comes after the hello: it's the first tab, and shown.
        demo.send("overview", title="Overview", where="work items", lines=[{"id": "a/1.md", "text": "first item"}])
        await until(lambda: screen.group.id == "demo:overview", "the overview shown")
        tabs = [str(t.render()) for t in screen.query(".tab")]
        focus = (tmux.active, panel.app_focus)
        # Once the panel has had the focus, another overview doesn't take it over.
        panel.app_focus = True
        screen.select_group(1)
        await until(lambda: screen.group.id == "list", "the list")
        other = Client(env.socket, "other")
        task2 = asyncio.create_task(other.run())
        await until(lambda: panel.hub.active.app == "other", "another hello")
        other.send("overview", title="Theirs", lines=[{"id": "b/2.md", "text": "second item"}])
        await until(lambda: len(screen.query(".tab")) == len(tabs) + 1, "the other overview's tab")
        await pilot.pause()
        more = [str(t.render()) for t in screen.query(".tab")][:3]
        for client in (demo, other):
            client.close()
        await asyncio.gather(task, task2)
        return first, tabs, focus, more, screen.group.id

    first, tabs, focus, more, after = run_panel(env, script)
    assert first == "list"  # no overview yet: the app's first group
    assert tabs[0] == "1 Overview" and tabs[1] == "2 List"
    assert focus == ("%0", False)  # the app keeps the focus
    assert more == ["1 Overview", "2 Theirs", "3 List"]  # overviews first
    assert after == "list"


def test_the_panel_opens_at_start_once_only(env):
    (env.root / "hill" / "settings.json").write_text("{}")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: ("resize-pane", "-t", "%1", "-y", "10") in tmux.calls, "grown at the hello")
        await pilot.resize_terminal(80, 10)
        await until(lambda: isinstance(panel.screen, PanelScreen), "the panel")
        await pilot.press("escape")
        await pilot.pause()
        other = Client(env.socket, "other")
        task2 = asyncio.create_task(other.run())
        await until(lambda: panel.hub.active.app == "other", "another hello")
        await pilot.pause()
        panel.open_at_start()  # as the timer does
        await pilot.pause()
        for client in (demo, other):
            client.close()
        await asyncio.gather(task, task2)
        return panel.panel()

    assert run_panel(env, script) is None


def test_the_panel_stays_open_until_esc(env, agent_log):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        seen = []
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["help"] = HELP
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        seen.append(panel.screen.focused is not None)  # Alt-c: on the line to ask
        panel.post_message(events.AppBlur())  # the terminal lost the focus to another window
        await pilot.pause()
        tmux.active = "%0"  # a click in the app
        panel.post_message(events.AppBlur())
        await pilot.pause()
        seen.append(type(panel.screen).__name__)
        demo.send("settings.open", group="preview")  # , in the app: the focus back, on the settings
        await until(lambda: tmux.active == "%1" and panel.screen.group.id == "preview", "the focus back")
        seen.append(panel.screen.focused is not None)
        tmux.active = "%0"
        demo.send("claude.open")  # Alt-c in the app: back on the line
        await until(lambda: tmux.active == "%1" and panel.screen.focused is not None, "on the line")
        await pilot.press("escape")
        await pilot.pause()
        seen.append(type(panel.screen).__name__)
        demo.send("help.open", section="map")
        await until(lambda: isinstance(panel.screen, HelpScreen), "the help")
        tmux.active = "%0"
        panel.post_message(events.AppBlur())  # a click in the app closes the help
        await until(lambda: not isinstance(panel.screen, HelpScreen), "the help closed")
        demo.close()
        await task
        return seen

    assert run_panel(env, script, log) == [True, "PanelScreen", False, "Screen"]
    # The opens asked for while the panel was open are recorded too (work/057).
    assert [e["event"] for e in events_of(log)][:7] == [
        "hello", "claude.open", "settings.open", "claude.open", "close", "help.open", "close"]


def lit(panel):
    """How the strip shows whether it has the focus: the background of the
    panel's settings and Claude's part, or of the help, and whether its
    key line is lit."""
    screen = panel.screen
    parts = ["#panel", "#talk"] if isinstance(screen, PanelScreen) else ["#body"]
    backgrounds = {screen.query_one(part).background_colors[1].hex for part in parts}
    return backgrounds.pop() if len(backgrounds) == 1 else backgrounds, screen.query_one(hill_ops.panel.FOCUS_KEYS).has_class("-active")


def test_the_panel_shows_the_focus_and_takes_it_as_the_mouse_moves_over_it(env, agent_log):
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["help"] = HELP
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux, "settings.open")
        seen = [(lit(panel), panel.kept)]  # the panel lets the focus go
        tmux.active = "%0"  # the mouse moved over the app, which took the focus
        panel.post_message(events.AppBlur())
        await pilot.pause()
        seen.append(lit(panel))
        await pilot.hover("#body", offset=(5, 1))  # rests here: the focus left from under it
        seen.append(tmux.active)
        await pilot.hover("#body", offset=(5, 3))
        await pilot.pause()
        seen.append((tmux.active, lit(panel)))
        demo.send("help.open", section="map")
        await until(lambda: isinstance(panel.screen, HelpScreen), "the help over the panel")
        seen.append((lit(panel), panel.kept))  # the help keeps the focus
        await pilot.press("escape")
        await until(lambda: isinstance(panel.screen, PanelScreen), "the panel back")
        await pilot.press("escape")
        await until(lambda: not isinstance(panel.screen, PanelScreen), "the strip's line")
        await pilot.resize_terminal(80, 1)
        panel.post_message(events.AppBlur())
        await pilot.pause()
        tmux.calls.clear()
        await pilot.hover("#strip", offset=(5, 0))
        await pilot.hover("#strip", offset=(20, 0))
        seen.append([call for call in tmux.calls if call[0] == "select-pane"])  # the line never takes it
        demo.close()
        await task
        return seen

    assert run_panel(env, script) == [
        (("#272727", True), "0"),
        ("#121212", False),
        "%0",
        ("%1", ("#272727", True)),
        (("#272727", True), "1"),
        [],
    ]


def test_text_selected_in_the_panel_goes_to_the_clipboard(env, agent_log):
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux, "settings.open")
        await pilot.pause()
        described = str(panel.screen.query_one("#help").render())
        await pilot.mouse_down("#help", offset=(0, 0))
        await pilot.hover("#help", offset=(30, 0))
        await pilot.mouse_up("#help", offset=(30, 0))
        await pilot.pause()
        demo.close()
        await task
        return described, panel._clipboard

    described, copied = run_panel(env, script)
    assert len(copied) > 10 and copied in described


def test_the_line_takes_the_focus_with_the_panel_unless_you_chose_the_settings(env, agent_log):
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")

        async def away_and_back():
            panel.post_message(events.AppBlur())
            await pilot.pause()
            panel.post_message(events.AppFocus())
            await pilot.pause()
            return panel.screen.focused is panel.screen.query_one("Input")

        await open_panel(demo, panel, pilot, tmux, "settings.open")
        panel.post_message(events.AppFocus())  # tmux says so, a moment later
        await pilot.pause()
        seen = [panel.screen.focused is None]  # opened for the settings: they keep it
        seen.append(await away_and_back())  # back: you can type a question at once
        await pilot.press("h", "i")
        seen.append(panel.screen.query_one("Input").value)
        await pilot.press("up")  # you chose the settings...
        panel.post_message(events.AppFocus())
        await pilot.pause()
        seen.append(panel.screen.focused is None)  # ...and they keep it while it stays
        seen.append(await away_and_back())  # until the focus went and came back
        demo.close()
        await task
        return seen

    assert run_panel(env, script) == [True, True, "hi", True, True]


def test_what_opens_over_the_panel_goes_back_to_it(env, agent_log):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["commands"] = COMMANDS
        demo.hello["help"] = HELP
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press("h", "i", "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        tmux.active = "%0"  # back in the app, the panel open
        demo.send("help.open", section="map")  # not kept waiting for the panel to close
        await until(lambda: isinstance(panel.screen, HelpScreen), "the help over the panel")
        tmux.calls.clear()
        await pilot.press("escape")
        await until(lambda: isinstance(panel.screen, PanelScreen), "the panel back")
        closed = list(tmux.calls)
        demo.send("command.open", text="se")  # the panel's own line, with ":se" typed
        await until(lambda: panel.screen.query_one("Input").value == ":se", "the command on the panel's line")
        said = [(s.who, s.text) for s in panel.talk.said]
        await pilot.press("escape")
        await until(lambda: not isinstance(panel.screen, PanelScreen), "the panel closed")
        demo.close()
        await task
        return closed, said

    closed, said = run_panel(env, script, log)
    assert closed == [("display", "-p", "#{window_height}"), ("set", "-g", "@hill-height", "10"),
                      ("resize-pane", "-t", "%1", "-y", "10"), ("set", "-g", "@hill-keep", "0"),
                      ("select-pane", "-t", "%0")]
    assert said == [("you", "hi"), ("claude", "hi")]
    assert [e["event"] for e in events_of(log)][:8] == [
        "hello", "claude.open", "claude.ask", "help.open", "close", "command.open", "close", "bye",
    ]  # the command line on the open panel is recorded too (work/057)


def test_the_panel_follows_the_app_on_the_strip(env, agent_log):
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["commands"] = COMMANDS
        tasks = [asyncio.create_task(demo.run())]
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        placeholder = lambda: panel.screen.query_one("Input").placeholder
        seen = [placeholder()]
        micro = Client(env.socket, "micro", None, [("Alt-c", "Claude", "claude")])
        tasks.append(asyncio.create_task(micro.run()))  # micro, started from the app, with no commands
        await until(lambda: panel.screen.about == "micro", "micro")
        seen.append(placeholder())
        micro.close()
        await until(lambda: panel.screen.about == "demo", "demo again")
        seen.append(placeholder())
        demo.close()
        await asyncio.gather(*tasks)
        return seen

    assert run_panel(env, script) == ["Search, ask Claude, or : for demo's commands", "Search or ask Claude, : to set",
                                      "Search, ask Claude, or : for demo's commands"]


THEMED = PROFILE + """
[[groups]]
id = "look"
name = "Look"
file = "${DEMO_HOME}/settings.json"
where = "demo/settings.json"

  [[groups.settings]]
  key = ["theme"]
  label = "Theme"
  choices = "textual-themes"
  default = "textual-dark"
"""


def test_the_strip_follows_the_theme_of_the_app(env):
    Path(env.profile).write_text(THEMED)
    settings = env.root / "demo" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"theme": "rose-pine"}))

    async def script(panel, pilot, tmux):
        seen = [panel.theme]
        demo = Client(env.socket, "demo", env.profile)
        tasks = [asyncio.create_task(demo.run())]
        await until(lambda: panel.hub.active is not None, "hello")
        seen.append(panel.theme)
        micro = Client(env.socket, "micro", None)  # no theme of its own: the strip keeps demo's
        tasks.append(asyncio.create_task(micro.run()))
        await until(lambda: len(panel.hub.stack) == 2, "micro")
        seen.append(panel.theme)
        settings.write_text(json.dumps({"theme": "nord"}))  # as the panel writes it
        groups, _ = hill_ops.panel.settings_groups(panel.prefs, "demo", lambda: ["nord"], panel.setting_changed)
        look = next(g for g in groups if g.id == "look")
        look.on_change(look.settings[0], "nord")
        seen.append(panel.theme)
        demo.close()
        await until(lambda: len(panel.hub.stack) == 1, "demo gone")
        seen.append(panel.theme)
        micro.close()
        await asyncio.gather(*tasks)
        return seen

    assert run_panel(env, script) == ["textual-dark", "rose-pine", "rose-pine", "nord", "textual-dark"]


def test_an_app_runs_programs_beside_it_and_one_over_them(env):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        heard = []
        demo.on("over.done", heard.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("panes", view={"name": "preview", "argv": ["demo", "preview"], "cwd": "/v"},
                  claude={"name": "Claude", "argv": ["demo", "claude"]})
        await until(lambda: panel.layout.side.get("claude") is not None, "the side panes")
        started = [c for c in tmux.calls if c[0] == "new-window"]
        assert [c[c.index("--") + 1:] for c in started] == [(sys.executable, "-m", "hill_ops", "_side")] * 2  # through the relay
        assert [next(a for a in c if a.startswith("HILL_ARGV=")) for c in started] == [
            f"HILL_ARGV={json.dumps(['demo', 'preview'])}", f"HILL_ARGV={json.dumps(['demo', 'claude'])}"]
        assert ("-c", "/v") == started[0][5:7]
        assert panel.hub.active.side == {"%10", "%11"}
        demo.send("over", name="micro", argv=["micro", "a.md"])
        await until(lambda: panel.layout.over is not None, "micro over them")
        assert ("select-pane", "-t", "%12") in tmux.calls
        assert ("set", "-p", "-t", "%12", "window-style", "bg=#121212", ";",
                "set", "-p", "-t", "%12", "window-active-style", "bg=#272727") in tmux.calls  # as the panel
        tmux.signal("hill-over-12")  # micro has exited
        await until(lambda: heard, "the app told")
        assert panel.layout.over is None and ("kill-pane", "-t", "%12") in tmux.calls
        demo.close()
        await task
        return heard

    assert run_panel(env, script, log) == [{"status": 0}]
    events = events_of(log)
    assert [{k: v for k, v in e.items() if k not in ("time", "app")} for e in events if e["event"] != "hello"][:3] == [
        {"event": "panes", "view": "preview", "claude": "Claude"},
        {"event": "over", "name": "micro"},
        {"event": "over.done", "status": 0},
    ]
    assert "a.md" not in log.path.read_text()  # the program's name, not its arguments


def styled(pane, colors):
    """The tmux call that gives `pane` these backgrounds, or the terminal's for None."""
    if colors is None:
        return ("set", "-p", "-u", "-t", pane, "window-style", ";", "set", "-p", "-u", "-t", pane, "window-active-style")
    return ("set", "-p", "-t", pane, "window-style", colors[0], ";", "set", "-p", "-t", pane, "window-active-style", colors[1])


def test_claudes_pane_takes_the_apps_theme_background_and_follows_it(env):
    Path(env.profile).write_text(THEMED)
    settings = env.root / "demo" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"theme": "rose-pine"}))

    async def script(panel, pilot, tmux):
        def theme(name):
            settings.write_text(json.dumps({"theme": name}))  # as the panel writes it
            groups, _ = hill_ops.panel.settings_groups(panel.prefs, "demo", lambda: [name], panel.setting_changed)
            look = next(g for g in groups if g.id == "look")
            look.on_change(look.settings[0], name)

        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("panes", view={"name": "preview", "argv": ["demo", "preview"]},
                  claude={"name": "Claude", "argv": ["demo", "claude"]})
        await until(lambda: panel.layout.side.get("claude") is not None, "the side panes")
        view, claude = [c for c in tmux.calls if c[0] == "new-window"]
        assert "COLORFGBG=15;0" in claude and not any(a.startswith("COLORFGBG=") for a in view)
        dark = panel.pane_colors()
        assert styled("%11", dark) in tmux.calls  # Claude's, rose-pine's
        assert not [c for c in tmux.calls if c[:4] == ("set", "-p", "-t", "%10")]  # the view draws its own
        demo.send("over", name="micro", argv=["micro", "a.md"])
        await until(lambda: panel.layout.over is not None, "micro over them")
        assert styled("%12", dark) in tmux.calls
        theme("catppuccin-latte")
        light = panel.pane_colors()
        assert light != dark and styled("%11", light) in tmux.calls and styled("%12", light) in tmux.calls
        theme("ansi-dark")
        assert panel.pane_colors() is None
        assert styled("%11", None) in tmux.calls and styled("%12", None) in tmux.calls
        calls = len(tmux.calls)
        panel.follow_theme()  # the same theme again: nothing to change
        assert not [c for c in tmux.calls[calls:] if c[0] == "set"]
        demo.close()
        await task

    run_panel(env, script)


def test_claude_sits_beside_the_settings_under_the_claude_pane(env):
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("panes", view={"name": "preview", "argv": ["demo", "preview"]},
                  claude={"name": "Claude", "argv": ["demo", "claude"]})
        await until(lambda: panel.layout.row == ["%10", "%11"], "the side panes")
        tmux.widths["%11"] = 42
        await open_panel(demo, panel, pilot, tmux, "settings.open", group="list")
        screen = panel.screen
        side = lambda: (screen.is_beside, screen.query_one("#side").region.width)  # noqa: E731
        seen = {"narrow": side()}  # 80 columns: under the settings
        await pilot.resize_terminal(140, 10)
        await until(lambda: side() == (True, 42), "aligned under the Claude pane")
        seen["full height"] = screen.query_one("#side").region.height == screen.query_one("#panel").region.height
        tmux.widths["%11"] = 50  # the Claude pane's border dragged
        tmux.report("%layout-change", "@0", "b25d,140x30,0,0{35x30,0,0,0,104x30,36,0[104x20,36,0{53x20,36,0,10,50x20,90,0,11},104x10,36,21,1]}")
        await until(lambda: side() == (True, 50), "following the Claude pane")
        # Dragging the border between the sides: Claude takes a share of its own.
        divider = screen.query_one("#divider").region.x
        await pilot.mouse_down("#divider")
        await pilot.mouse_up(offset=(divider - 20, 3))
        await until(lambda: side() == (True, 70), "the share dragged to")
        seen["kept"] = panel.prefs.get(("layout", "panel_claude"))
        tmux.widths["%11"] = 42
        panel.apply_layout()
        await pilot.pause()
        seen["stays"] = side()
        panel.prefs.set(("layout", "panel_claude"), "aligned", "aligned")
        panel.hill_setting_changed(screen.groups[0], PANEL_CLAUDE, "aligned")
        await until(lambda: side() == (True, 42), "aligned again")
        # → from a row's last tile crosses to the line, ← at its start back.
        # The last tile ends a row however many a row holds: the columns
        # follow the new width only after a refresh (work/030).
        screen.select(screen.count() - 1)
        await pilot.press("right")
        seen["crossed"] = screen.focused is not None
        await pilot.press("left")
        seen["back"] = screen.focused is None
        await pilot.resize_terminal(90, 10)
        await until(lambda: not side()[0], "under the settings again")
        demo.close()
        await task
        return seen

    seen = run_panel(env, script)
    assert seen["narrow"][0] is False
    assert seen["full height"]
    assert seen["kept"] == "50%" and seen["stays"] == (True, 70)
    assert seen["crossed"] and seen["back"]


def test_the_strip_shows_the_keys_of_the_app_in_the_pane_with_the_focus(env):
    async def script(panel, pilot, tmux):
        palace = Client(env.socket, "demo", env.profile, [("q", "quit", "app.quit")])
        palace.hello["pane"] = "%0"
        tasks = [asyncio.create_task(palace.run())]
        await until(lambda: panel.hub.active is not None, "hello")
        palace.send("panes", view={"name": "preview", "argv": ["demo", "preview"]})
        await until(lambda: panel.layout.side.get("view") is not None, "the preview")
        micro = Client(env.socket, "micro", None, [("Alt-,", "settings", "settings")])
        micro.hello["pane"] = "%20"  # a pane of its own
        tasks.append(asyncio.create_task(micro.run()))
        await until(lambda: len(panel.hub.stack) == 2, "micro")
        seen = []
        for pane in ("%20", "%0", "%10"):  # micro's, the app's, the preview
            tmux.report("%window-pane-changed", "@0", pane)
            await until(lambda: panel.hub.focused == pane, pane)
            seen.append(labels(panel))
        tmux.report("%window-pane-changed", "@0", "%1")  # the strip's own
        await pilot.pause(0.1)
        seen.append(labels(panel))
        micro.close()
        palace.close()
        await asyncio.gather(*tasks)
        return seen, panel.back_to

    seen, back_to = run_panel(env, script)
    # The preview is the app's; the strip, focused, stays with the app it took the focus from.
    assert seen == [["settings"], ["quit"], ["quit"], ["quit"]]
    assert back_to == "%10"  # where the focus goes when the strip shrinks


def test_a_layout_tmux_reports_again_unchanged_is_not_a_change(env, monkeypatch):
    # settle sizes the panes, and tmux reports even a resize that changes
    # nothing: answered, it would settle again, a few times a second.
    monkeypatch.setattr(hill_ops.panel, "SETTLE", 0.05)
    settles = lambda tmux: sum(call[:2] == ("list-panes", "-a") for call in tmux.calls)  # noqa: E731

    async def script(panel, pilot, tmux):
        await until(lambda: panel.window == "@0", "the window")
        seen = []
        for layout in ["abcd,80x30,0,0,0", "abcd,80x30,0,0,0", "abce,90x30,0,0,0"]:
            tmux.report("%layout-change", "@0", layout, layout, "*")
            await pilot.pause(0.2)
            seen.append(settles(tmux))
        return seen

    assert run_panel(env, script) == [1, 1, 2]


def test_a_window_growing_while_the_layout_settles_is_not_a_dragged_border(env, monkeypatch):
    # The window grows from 100 to 140 columns while settle looks: tmux has
    # scaled the app to 35, 25% as before. Its size and the window's read
    # apart would make that 35% of a 100-wide window, a drag (work/021).
    monkeypatch.setattr(hill_ops.panel, "SETTLE", 0.05)

    class Growing(FakeTmux):
        def run(self, *args):
            if args[:1] == ("display",) and args[-1].startswith("#{window_width} #{window_height} #{window_zoomed_flag}"):
                self.calls.append(args)
                return "100 30 0 0"  # before
            if args[:2] == ("list-panes", "-a"):
                return "%0 %1 %10 %11"
            if args[:1] == ("list-panes",) and args[-1].startswith("#{pane_id} #{pane_width}"):
                self.calls.append(args)
                rows = [("%0", 35, 30), ("%10", 62, 29), ("%11", 42, 29)]  # after
                return "\n".join(f"{p} {w} {h}" + (" 140 30 0 0" if "#{window_width}" in args[-1] else "") for p, w, h in rows)
            return super().run(*args)

    async def go():
        tmux = Growing()
        panel = Panel(Path(env.socket), app_pane="%0", tmux=tmux)
        async with panel.run_test(size=(80, 1)) as pilot:
            await pilot.pause()
            demo = Client(env.socket, "demo", env.profile)
            task = asyncio.create_task(demo.run())
            await until(lambda: panel.hub.active is not None, "hello")
            demo.send("panes", view={"name": "preview", "argv": ["demo", "preview"]}, claude={"name": "Claude", "argv": ["demo", "claude"]})
            await until(lambda: panel.layout.row == ["%10", "%11"], "the side panes")
            tmux.report("%layout-change", "@0", "abcd,140x30,0,0,0", "abcd,140x30,0,0,0", "*")
            await until(lambda: any(c[:1] == ("list-panes",) and "#{pane_width}" in c[-1] for c in tmux.calls), "settled")
            await pilot.pause(0.1)
            demo.close()
            await task
            return panel.prefs.get(("layout", "app"))

    assert asyncio.run(go()) is None  # no width saved


def test_a_new_window_size_is_logged_and_claude_offers_a_tip_about_the_layout(env, agent_log, monkeypatch):
    tips_unasked(env)  # this test is about a tip offered unasked
    monkeypatch.setattr(hill_ops.panel, "RESIZE_SETTLE", 0.1)
    monkeypatch.setenv("FAKE_TIP", json.dumps(
        {"tip": "Wide window: a wider Claude pane?", "setting": {"group": "layout", "key": ["layout", "claude"], "value": "40%"}}
    ))
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None and panel.window_seen == (80, 30), "hello, and the window")
        tmux.report("%layout-change", "@0", "abcd,90x32,0,0,0", "abcd,90x32,0,0,0", "*")  # a little wider
        await until(lambda: "resize" in log.path.read_text(), "the size logged")
        tmux.report("%layout-change", "@0", "abcd,200x60,0,0,0", "abcd,200x60,0,0,0", "*")  # another monitor
        await until(lambda: tip_label(panel) is not None, "a tip on the strip's line")
        tmux.report("%layout-change", "@0", "abcd,80x30,0,0,0", "abcd,80x30,0,0,0", "*")  # and back, soon after
        await until(lambda: log.path.read_text().count('"resize"') == 3, "the size logged again")
        await pilot.pause(0.2)
        demo.close()
        await task
        return tip_label(panel)

    shown = run_panel(env, script, log)
    assert shown.label == "✦ Wide window: a wider Claude pane?"
    sizes = [(e["cols"], e["rows"]) for e in events_of(log) if e["event"] == "resize"]
    assert sizes == [(90, 32), (200, 60), (80, 30)]
    (asked,) = prompts(agent_log)  # one tip: a tenth wider isn't enough, and the next comes too soon
    assert asked.startswith("Tip, unasked, on the strip's line, after the window changed size from 80×30 to 200×60")


def test_words_on_the_line_find_settings_and_commands_and_ret_takes_one(env, agent_log):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["commands"] = COMMANDS
        demo.hello["help"] = HELP
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        screen = panel.screen
        matches = screen.query_one("#matches")
        await pilot.press(*"sort")
        seen = [(screen.has_class("-searching"), matches.option_count, screen.picked(), keys_shown(panel)[0])]
        await pilot.press("down")
        seen.append((screen.picked().name, keys_shown(panel)[0]))
        await pilot.press("enter")  # Sort by: shown selected in its tab, the focus on the settings
        await pilot.pause()
        seen.append((screen.focused, screen.group.id, screen.setting.label, screen.query_one("Input").value))
        screen.focus_line()
        await pilot.press(*"rename", "down", "enter")  # a command: typed on the line, to finish
        seen.append(screen.query_one("Input").value)
        screen.query_one("Input").value = ""
        await pilot.press(*"from here", "tab", "enter")  # a key from the help: the help, on its section
        await until(lambda: isinstance(panel.screen, HelpScreen), "the help")
        seen.append(panel.screen.section)
        await pilot.press("escape")
        await until(lambda: panel.screen is screen, "back to the panel")
        await pilot.press(*"zzz", "enter")  # nothing found: Claude is asked
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        seen.append([s.who for s in panel.talk.said])
        demo.close()
        await task
        return seen

    seen = run_panel(env, script, log)
    assert seen[0] == (True, 1, None, ("Ret", "ask"))  # none picked: Ret would ask
    assert seen[1] == ("Sort by", ("Ret", "show it"))
    assert seen[2] == (None, "list", "Sort by", "")
    assert seen[3] == ":rename "
    assert seen[4] == "Map"
    assert seen[5] == ["you", "claude"]
    searched = [e for e in events_of(log) if e["event"] == "search"]
    assert [e["kind"] for e in searched] == ["setting", "command", "key"]
    kept = "".join(line for line in log.path.read_text().splitlines(True) if '"event": "settings"' not in line)
    assert "sort" not in kept.casefold().replace('"notes", "sort"', "")  # what's typed isn't kept; the setting's own name is


def test_set_changes_a_setting_from_the_line(env):
    async def script(panel, pilot, tmux):
        heard = []
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.on("settings.changed", heard.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        screen = panel.screen
        await pilot.press(*":set list.n", "tab")  # completes the setting
        completed = screen.query_one("Input").value
        await pilot.press(*"mod", "tab", "enter")  # and its value
        await until(lambda: heard, "settings.changed")
        said = [panel.talk.said[-1].text]
        await pilot.press(*":set list.notes.sort sideways", "enter")
        said.append(panel.talk.said[-1].text)
        await pilot.press(*":tog", "tab", *"list.notes.s", "tab", "enter")  # round to the first
        await until(lambda: len(heard) == 2, "settings.changed, toggled")
        said.append(panel.talk.said[-1].text)
        await pilot.pause()
        demo.close()
        await task
        return completed, heard, said, screen.setting.label

    completed, heard, said, selected = run_panel(env, script)
    assert completed == ":set list.notes.sort "
    assert heard == [
        {"group": "list", "key": ["notes", "sort"], "value": "modified"},
        {"group": "list", "key": ["notes", "sort"], "value": "title"},
    ]
    assert said == [
        "List → Sort by is now modified",
        "List → Sort by takes one of title, modified",
        "List → Sort by is now title",
    ]
    assert selected == "Sort by"
    saved = json.loads((Path(env.profile).parent / "demo" / "settings.json").read_text())
    assert saved == {}  # back to its default, which isn't kept


def test_claude_files_a_work_item_in_a_project(env, agent_log, monkeypatch):
    work = env.root / "demo-work"
    work.mkdir()
    Path(env.profile).write_text('work = "${DEMO_HOME}-work"\n' + PROFILE)
    draft = {"project": "demo", "title": "Dark map", "goal": "The map follows the theme."}
    monkeypatch.setenv("FAKE_ANSWER", "demo can't yet.\n" + json.dumps({"work": draft}))
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("a dark map please"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        offered = keys_shown(panel)[0]
        await pilot.press("enter")
        await until(lambda: panel.talk.said[-1].who == "hill" and not panel.talk.said[-1].waiting, "filed")
        demo.close()
        await task
        return offered, panel.talk.said[-1].text

    offered, filed = run_panel(env, script, log)
    assert offered == ("Ret", "file a demo work item: Dark map")
    assert filed.startswith("Filed demo 001, Dark map:") and filed.endswith("not committed")
    assert "# Dark map" in (work / "001-dark-map.md").read_text()
    assert "- [001](001-dark-map.md) open: Dark map" in (work / "README.md").read_text()
    assert {"event": "work.filed", "project": "demo"} in [{k: e.get(k) for k in ("event", "project")} for e in events_of(log)]
    assert "Dark map" not in log.path.read_text()
    assert "Open work items of demo" in "\n".join(prompts(agent_log))


def test_an_offer_ret_cant_take_says_why_and_the_raw_reply_is_kept(env, agent_log, monkeypatch, tmp_path):
    tips_unasked(env)  # this test is about a tip offered unasked
    # work/042: offers were dropped with nothing said, and no reply was kept to see why.
    state = tmp_path / "state"
    monkeypatch.setenv("HILL_STATE_HOME", str(state))
    draft = {"project": "elsewhere", "title": "Dark map", "goal": "The map follows the theme."}
    reply = "demo can't yet.\n" + json.dumps({"work": draft}) + "\nRet files it in elsewhere."
    monkeypatch.setenv("FAKE_ANSWER", reply)
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("a dark map please"), "enter")
        await until(lambda: panel.talk.said and panel.talk.said[-1].who == "hill", "why it's dropped")
        await pilot.pause()
        said = [(s.who, s.text) for s in panel.talk.said]
        offered = keys_shown(panel)[0]
        demo.close()
        await task
        return said, offered

    said, offered = run_panel(env, script, log)
    assert said[1:] == [
        ("claude", "demo can't yet.\nRet files it in elsewhere."),
        ("hill", "Claude offered something Ret can't take: no project elsewhere to file in"),
    ]
    assert offered[1] != "file a elsewhere work item: Dark map"
    assert {"event": "offer.dropped", "kind": "work"} in [{k: e.get(k) for k in ("event", "kind")} for e in events_of(log)]
    assert "Dark map" not in log.path.read_text()
    rows = [json.loads(line) for line in (state / "claude-replies.jsonl").read_text().splitlines()]
    assert [(r["app"], r["kind"], r["question"], r["reply"]) for r in rows][-1] == ("demo", "question", "a dark map please", reply)
    assert {r["kind"] for r in rows} == {"tip", "question"}  # the tip the panel asked for on opening too


def test_file_and_work_on_it_hands_the_item_over_to_the_apps_work_command(env, agent_log, monkeypatch):
    work = env.root / "demo-work"
    work.mkdir()
    Path(env.profile).write_text('work = "${DEMO_HOME}-work"\n' + PROFILE)
    draft = {"project": "demo", "title": "Dark map", "goal": "The map follows the theme.",
             "gist": "They read at night; palace's theme is dark already.", "work_on": True}
    monkeypatch.setenv("FAKE_ANSWER", "demo can't yet.\n" + json.dumps({"work": draft}))
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        lines = []
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["commands"] = [*COMMANDS, ["work", "[ITEM]", "the item's session in Claude's pane"]]
        demo.on("command", lines.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("a dark map please"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        offered = keys_shown(panel)[0]
        await pilot.press("enter")
        await until(lambda: lines, "the work command")
        await until(lambda: panel.talk.said[-1].text.startswith("Filed"), "the filing said")
        await pilot.pause()
        ended = (panel.agent, [s.text for s in panel.talk.said], panel.panel() is not None)
        demo.close()
        await task
        return offered, lines, ended

    offered, lines, (agent, said, still_open) = run_panel(env, script, log)
    item = work / "001-dark-map.md"
    assert offered == ("Ret", "file a demo work item and work on it: Dark map")
    assert lines == [{"line": f"work {item}"}]
    assert "from the strip's conversation: They read at night; palace's theme is dark already." in item.read_text()
    # Live, 2026-10-27 (mac-maint 004): the hand-over closed the panel, which wasn't needed.
    assert agent is None and still_open
    assert said[0].startswith("Conversation with Claude closed") and said[1] == "Handed over to demo 001's session"
    assert said[2].startswith("Filed demo 001, Dark map")


def test_a_filed_item_is_offered_to_work_on_when_claude_didnt_say_so(env, agent_log, monkeypatch):
    # Live, 2026-10-27: Claude filed mac-maint 003 with a gist but no work_on, so no session started.
    work = env.root / "demo-work"
    work.mkdir()
    Path(env.profile).write_text('work = "${DEMO_HOME}-work"\n' + PROFILE)
    draft = {"project": "demo", "title": "Dark map", "goal": "The map follows the theme."}
    monkeypatch.setenv("FAKE_ANSWER", "Ret files it.\n" + json.dumps({"work": draft}))
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        lines = []
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["commands"] = [*COMMANDS, ["work", "[ITEM]", "the item's session in Claude's pane"]]
        demo.on("command", lines.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("a dark map please"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        await pilot.press("enter")
        await until(lambda: panel.talk.said[-1].who == "hill" and not panel.talk.said[-1].waiting, "filed")
        await pilot.pause()
        offered, sent_by_then = keys_shown(panel)[0], list(lines)
        await pilot.press("enter")
        await until(lambda: lines, "the work command")
        await until(lambda: panel.agent is None, "the conversation ended")
        await pilot.pause()
        agent, said, still_open = panel.agent, [s.text for s in panel.talk.said], panel.panel() is not None
        demo.close()
        await task
        return offered, sent_by_then, lines, (agent, said, still_open)

    offered, sent_by_then, lines, (agent, said, still_open) = run_panel(env, script, log)
    assert offered == ("Ret", "work on demo 001: its session in Claude's pane")
    assert sent_by_then == [] and lines == [{"line": f"work {work / '001-dark-map.md'}"}] and agent is None
    assert still_open and said[1:] == ["Handed over to demo 001's session"]


def test_close_offers_to_file_what_was_discussed_then_ends_the_conversation(env, agent_log, monkeypatch):
    work = env.root / "demo-work"
    work.mkdir()
    Path(env.profile).write_text('work = "${DEMO_HOME}-work"\n' + PROFILE)
    draft = {"project": "demo", "title": "Dark map", "goal": "The map follows the theme."}
    monkeypatch.setenv("FAKE_CLOSE", "The dark map isn't filed.\n" + json.dumps({"work": draft}))
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("a dark map please"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.press(*typed(":close"), "enter")
        await until(lambda: panel.talk.said[-1].text.startswith("The dark map") and not panel.talk.said[-1].waiting, "the offer")
        await pilot.pause()
        offered = keys_shown(panel)[0]
        await pilot.press("enter")
        await until(lambda: panel.talk.said[-1].who == "hill" and not panel.talk.said[-1].waiting, "filed")
        await pilot.press(*typed(":close"), "enter")  # once offered, :close again ends it
        await until(lambda: ended(panel), "closed")
        demo.close()
        await task
        return offered

    offered = run_panel(env, script, log)
    assert offered == ("Ret", "file a demo work item: Dark map")
    assert (work / "001-dark-map.md").exists()
    asked = [p.split("\n")[0] for p in prompts(agent_log)]
    assert asked.count("Closing.") == 1
    assert "claude.close" in [e["event"] for e in events_of(log)]


def test_a_filing_that_ends_after_the_panel_closed_says_so_on_the_strips_line(env, agent_log, monkeypatch):
    import time

    import hill_ops.panel

    work = env.root / "demo-work"
    work.mkdir()
    Path(env.profile).write_text('work = "${DEMO_HOME}-work"\n' + PROFILE)
    draft = {"project": "demo", "title": "Dark map", "goal": "The map follows the theme."}
    monkeypatch.setenv("FAKE_CLOSE", "The dark map isn't filed.\n" + json.dumps({"work": draft}))
    filing = hill_ops.panel.file_item

    def slow(*args):  # new-item fetching and pushing
        time.sleep(1.5)
        return filing(*args)

    monkeypatch.setattr(hill_ops.panel, "file_item", slow)
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("a dark map please"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.press(*typed(":close"), "enter")
        await until(lambda: panel.talk.said[-1].text.startswith("The dark map") and not panel.talk.said[-1].waiting, "the offer")
        await pilot.press("enter", *typed(":close"), "enter")  # closed while it files
        await until(lambda: ended(panel), "closed")
        filed_by_then = (work / "001-dark-map.md").exists()
        await until(lambda: panel.talk.said[-1].text.startswith("Filed demo 001"), "the filing said in the panel")
        await pilot.press("escape")
        await until(lambda: panel.panel() is None, "the panel closed")
        demo.close()
        await task
        return filed_by_then

    assert run_panel(env, script, log) is False  # the race: closed before the filing ended


def test_close_with_nothing_to_file_ends_on_claudes_answer(env, agent_log):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("where is the theme"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.press(*typed(":close"), "enter")
        await until(lambda: ended(panel), "closed")
        demo.close()
        await task

    run_panel(env, script, log)
    assert [p.split("\n")[0] for p in prompts(agent_log)].count("Closing.") == 1


def test_close_whose_offer_is_dropped_says_why_and_doesnt_end(env, agent_log, monkeypatch, tmp_path):
    # work/042: a closing answer whose offer Ret can't take must say why, not end the conversation unfiled.
    state = tmp_path / "state"
    monkeypatch.setenv("HILL_STATE_HOME", str(state))
    draft = {"project": "elsewhere", "title": "Dark map", "goal": "The map follows the theme."}
    monkeypatch.setenv("FAKE_CLOSE", "The dark map isn't filed.\n" + json.dumps({"work": draft}))
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("where is the theme"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.press(*typed(":close"), "enter")
        await until(lambda: panel.talk.said[-1].who == "hill", "why it's dropped")
        await pilot.pause()
        said = [(s.who, s.text) for s in panel.talk.said[-2:]]
        closed = ended(panel)
        demo.close()
        await task
        return said, closed

    said, closed = run_panel(env, script, log)
    assert not closed
    assert said == [
        ("claude", "The dark map isn't filed."),
        ("hill", "Claude offered something Ret can't take: no project elsewhere to file in"),
    ]
    assert {"event": "offer.dropped", "kind": "work"} in [{k: e.get(k) for k in ("event", "kind")} for e in events_of(log)]
    rows = [json.loads(line) for line in (state / "claude-replies.jsonl").read_text().splitlines()]
    assert rows[-1]["kind"] == "closing"


def test_close_with_an_offer_not_taken_says_so_without_asking_claude(env, agent_log, monkeypatch):
    # Live, 2026-10-27: Claude said "I'll file a test item", the offer wasn't taken, and :close ended it unfiled.
    work = env.root / "demo-work"
    work.mkdir()
    Path(env.profile).write_text('work = "${DEMO_HOME}-work"\n' + PROFILE)
    draft = {"project": "demo", "title": "Dark map", "goal": "The map follows the theme."}
    monkeypatch.setenv("FAKE_ANSWER", "I'll file it.\n" + json.dumps({"work": draft}))
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("file a dark map item"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.press(*typed(":close"), "enter")
        await until(lambda: panel.talk.said[-1].who == "hill", "the reminder")
        reminder, offer = panel.talk.said[-1].text, panel.talk.offer()
        await pilot.press(*typed(":close"), "enter")
        await until(lambda: ended(panel), "closed")
        demo.close()
        await task
        return reminder, offer

    reminder, offer = run_panel(env, script, log)
    assert reminder == "Not filed yet: Ret files demo's Dark map; :close again leaves it"
    assert offer == "file a demo work item: Dark map"
    assert not any(p.startswith("Closing") for p in prompts(agent_log))
    assert not (work / "001-dark-map.md").exists()


def test_close_with_nothing_asked_ends_at_once(env, agent_log):
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed(":close"), "enter")
        await until(lambda: ended(panel), "closed")
        demo.close()
        await task

    run_panel(env, script, log)
    assert not any(p.startswith("Closing") for p in prompts(agent_log))


def ended(panel):
    """The conversation ended, the panel still open and saying so."""
    said = panel.talk.said
    return (panel.panel() is not None and panel.agent is None and panel.talk.last is None
            and bool(said) and said[0].text == "Conversation with Claude closed: the next question starts a new one")
    assert [e for e in events_of(log) if e["event"] == "command"][-1].get("app") == "hill"


def test_claude_shows_where_a_setting_is(env, agent_log, monkeypatch):
    monkeypatch.setenv("FAKE_ANSWER", 'In List.\n{"show": {"group": "list", "key": ["notes", "sort"]}}')

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux, group="preview")
        await pilot.press(*typed("where is sorting"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        shown = [panel.screen.group.id, keys_shown(panel)[0]]
        await pilot.press("enter")
        await pilot.pause()
        shown.append((panel.screen.focused, panel.screen.group.id, panel.screen.setting.label))
        saved = (Path(env.profile).parent / "demo" / "settings.json").exists()
        demo.close()
        await task
        return shown, saved

    shown, saved = run_panel(env, script)
    assert shown == ["preview", ("Ret", "show List → Sort by"), (None, "list", "Sort by")]
    assert not saved  # shown, not changed


def test_the_strip_shows_the_time_as_its_setting_says(env):
    async def script(panel, pilot, tmux):
        strip = panel.query_one("#strip", Keyline)
        shown = [strip.right]
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        for form in ("24-hour", "12-hour", "off"):
            await pilot.press(*f":set hill.clock {form}", "enter")
            await pilot.pause()
            shown.append(strip.right)
        demo.close()
        await task
        return shown

    first, h24, h12, off = run_panel(env, script)
    assert first  # the locale's, by default
    assert re.fullmatch(r"\d\d:\d\d", h24)
    assert re.fullmatch(r"\d{1,2}:\d\d [AP]M", h12)
    assert off == ""


def test_a_minute_that_turns_after_the_strip_has_gone_does_nothing(env):
    # As the panel closes, the strip goes before the last timers run, and
    # the minute can turn in between (work/031).
    async def script(panel, pilot, tmux):
        await panel.query_one("#strip", Keyline).remove()
        timers = len(panel._timers)
        panel.tick()
        return len(panel._timers) - timers

    assert run_panel(env, script) == 0  # and no new tick either


def test_claude_makes_a_project_then_files_the_item_in_it(env, agent_log, monkeypatch, tmp_path):
    # Live, 2026-10-31: pc-toy had a work folder and no repo, so the strip couldn't file in it.
    import subprocess

    from test_work import NEW_ITEM, NEW_PROJECT

    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "test@example.org")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    root = tmp_path / "projects"
    (root / "toy" / "work").mkdir(parents=True)
    for script, text in (("new-item", NEW_ITEM), ("new-project", NEW_PROJECT)):
        (root / script).write_text(text.format(python=sys.executable))
        (root / script).chmod(0o755)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(tmp_path / "made")], check=True)
    monkeypatch.setenv("NEW_PROJECT_ORIGIN", str(tmp_path / "made"))
    item = {"title": "First thing", "goal": "Try PConfig with hPCN."}
    offer = {"project": {"name": "toy", "what": "a small test", "where": "both", "work": item}}
    monkeypatch.setenv("FAKE_ANSWER", "toy isn't a project yet.\n" + json.dumps(offer))
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("file a first thing in toy"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        offered = [keys_shown(panel)[0]]
        await pilot.press(*typed(":close"), "enter")  # not made yet: :close says so first
        await pilot.pause()
        nagged = panel.talk.said[-1].text
        await pilot.press("enter")
        await until(lambda: panel.talk.said[-1].who == "hill" and not panel.talk.said[-1].waiting, "made")
        await pilot.pause()
        made = panel.talk.said[-1].text
        offered.append(keys_shown(panel)[0])
        await pilot.press("enter")
        await until(lambda: panel.talk.said[-1].text.startswith(("Filed", "Not filed")), "filed")
        filed = panel.talk.said[-1].text
        demo.close()
        await task
        return offered, nagged, made, filed

    offered, nagged, made, filed = run_panel(env, script, log)
    assert offered == [("Ret", "make toy a project of ~/projects, then file in it: First thing"),
                       ("Ret", "file a toy work item: First thing")]
    assert nagged == "Not made yet: Ret makes toy a project; :close again leaves it"
    assert made == f"Made toy a project of ~/projects: {root / 'toy'}, pushed"
    assert filed.startswith("Filed toy 001, First thing:") and filed.endswith("pushed")
    assert (root / "made.log").read_text() == "toy|a small test|both\n"
    events = [{k: e.get(k) for k in ("event", "project")} for e in events_of(log)]
    assert {"event": "project.made", "project": "toy"} in events and {"event": "work.filed", "project": "toy"} in events
    assert "isn't a project yet" in "\n".join(prompts(agent_log))


def test_a_project_made_after_the_conversation_ended_says_its_item_isnt_filed(env, agent_log, monkeypatch, tmp_path):
    import time

    from hill_ops.work import Made

    root = tmp_path / "projects"
    root.mkdir()
    for script in ("new-item", "new-project"):
        (root / script).write_text("#!/bin/sh\n")

    def slow(name, what, where):  # new-project making a GitHub repo and pushing
        time.sleep(1.5)
        (root / name / "work").mkdir(parents=True)
        (root / name / ".git").mkdir()
        return Made(root / name, "pushed")

    monkeypatch.setattr(hill_ops.panel, "make_project", slow)
    offer = {"project": {"name": "toy", "what": "a small test", "work": {"title": "First thing", "goal": "Try it."}}}
    monkeypatch.setenv("FAKE_ANSWER", "toy doesn't exist.\n" + json.dumps(offer))

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press(*typed("file a first thing in toy"), "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.press(*typed(":close"), "enter")  # the nag
        await pilot.press("enter", *typed(":close"), "enter")  # made, and closed while it's made
        await until(lambda: ended(panel), "closed")
        await until(lambda: panel.talk.said[-1].text.startswith("Made toy"), "the making said")
        said, last = panel.talk.said[-1].text, panel.talk.last
        demo.close()
        await task
        return said, last

    said, last = run_panel(env, script)
    assert said.endswith("pushed; First thing isn't filed: the conversation ended") and last is None


async def mouse(panel, pilot, selector, start, end=None, y=0):
    """A press at `start` released at `end` (a click if the same), as the
    terminal sends it, through the app: Pilot's own mouse_up skips the app."""
    widget = panel.screen.query_one(selector)
    end = start if end is None else end
    for event, x in ((events.MouseDown, start), (events.MouseMove, end), (events.MouseUp, end)):
        panel.post_message(event(**_get_mouse_message_arguments(widget, (x, y), button=1)))
        await pilot.pause()


def test_a_click_on_claudes_side_puts_the_focus_on_its_line(env, agent_log, monkeypatch):
    # hill-ops work/039: after a pick in the overview, the settings have the focus.
    monkeypatch.setenv("FAKE_ANSWER", "\n".join(f"line {i}" for i in range(12)))

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        demo.send("panes", view={"name": "preview", "argv": ["demo", "preview"]},
                  claude={"name": "Claude", "argv": ["demo", "claude"]})
        await until(lambda: panel.layout.row == ["%10", "%11"], "the side panes")
        tmux.widths["%11"] = 42
        await open_panel(demo, panel, pilot, tmux, "settings.open")
        screen = panel.screen
        line = screen.query_one("Input")
        screen.focus_line()
        await pilot.press("h", "i", "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        seen = {}

        async def after_a_pick(selector, start, end=None, y=0):
            screen.focus_settings()  # as a pick in the overview leaves it
            await pilot.pause()
            await mouse(panel, pilot, selector, start, end, y)
            return screen.focused is line

        for layout in ("under", "beside"):
            if layout == "beside":
                await pilot.resize_terminal(140, 10)
                await until(lambda: screen.is_beside, "beside")
                await pilot.pause()
            for selector in ("#talk", "#tip", "#prompt", "#side"):
                seen[layout, selector] = await after_a_pick(selector, 1)
            talk = screen.query_one("#talk")
            seen[layout, "drag in the talk"] = await after_a_pick("#talk", 2, 7)
            seen[layout, "copied"] = panel._clipboard
            bar = talk.vertical_scrollbar.region.x - talk.region.x
            seen[layout, "scrollbar"] = (talk.show_vertical_scrollbar, await after_a_pick("#talk", bar, y=1))
        screen.focus_line()
        await pilot.pause()
        keys = screen.query_one("#settings-keys", Keyline)
        await mouse(panel, pilot, "#settings-keys", x_of(keys, "↑"))
        seen["↑ settings"] = screen.focused
        demo.close()
        await task
        return seen

    seen = run_panel(env, script)
    for layout in ("under", "beside"):
        for selector in ("#talk", "#tip", "#prompt", "#side"):
            assert seen[layout, selector], (layout, selector)
        assert not seen[layout, "drag in the talk"]  # selecting leaves the focus where it was
        assert seen[layout, "copied"]  # and copies
        assert seen[layout, "scrollbar"] == (True, False)  # a scroll too
    assert seen["↑ settings"] is None


def test_claudes_answer_selected_with_the_mouse_goes_to_the_clipboard(env, agent_log, monkeypatch):
    monkeypatch.setenv("FAKE_ANSWER", "g shows the map from the selected note.")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press("h", "i", "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        # From your question's text to the end of the answer's line.
        await pilot.mouse_down("#talk", offset=(3, 0))
        await pilot.hover("#talk", offset=(60, 1))
        await pilot.mouse_up("#talk", offset=(60, 1))
        await pilot.pause()
        demo.close()
        await task
        return panel._clipboard

    assert run_panel(env, script) == "hi\ng shows the map from the selected note."  # the words, not the marks


def test_alt_w_copies_the_whole_conversation_even_what_has_scrolled_off(env, agent_log, monkeypatch):
    monkeypatch.setenv("FAKE_ANSWER", "\n".join(f"line {i}" for i in range(12)))
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press("h", "i", "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        keys = keys_shown(panel)
        await pilot.press("alt+w")
        await pilot.pause()
        said = [(s.who, s.text) for s in panel.talk.said]
        demo.close()
        await task
        return keys, panel._clipboard, said

    keys, copied, said = run_panel(env, script, log)
    assert ("Alt-w", "copy") in keys
    assert copied == "› hi\n✦ line 0\n" + "\n".join(f"  line {i}" for i in range(1, 12))
    assert said[-1] == ("hill", "copied the conversation")
    assert "claude.copy" in [e["event"] for e in events_of(log)]
    assert "line 3" not in log.path.read_text()  # the log keeps no text


def x_of(keyline, key):
    """The first column of the hint whose key is `key`."""
    return next(x for x in range(keyline.size.width) if (k := keyline.key_at(x)) is not None and k.key == key)


def test_an_offer_is_taken_by_a_click_not_a_drag_and_the_log_says_how(env, agent_log, monkeypatch):
    tips_unasked(env)  # this test is about a tip offered unasked
    monkeypatch.setattr(hill_ops.panel, "TIP_AFTER", 0.2)
    monkeypatch.setenv("FAKE_TIP", json.dumps(
        {"tip": "You turn the preview off: keep it off?", "setting": {"group": "preview", "key": ["notes", "preview"], "value": False}}
    ))
    log = EventLog(env.root / "events.jsonl")

    async def drag(panel, pilot, selector, start, end):
        """A drag as the terminal sends it, through the app: Pilot's own
        mouse_up skips the app, which makes a click of a press and a release."""
        widget = panel.screen.query_one(selector)
        for event, x in ((events.MouseDown, start), (events.MouseMove, end), (events.MouseUp, end)):
            panel.post_message(event(**_get_mouse_message_arguments(widget, (x, 0), button=1)))
            await pilot.pause()

    async def script(panel, pilot, tmux):
        heard = []
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.on("settings.changed", heard.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: tip_label(panel) is not None, "the tip")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.pause()
        tip, keys = panel.screen.query_one("#tip", Keyline), panel.screen.query_one("#settings-keys", Keyline)
        await drag(panel, pilot, "#tip", 2, x_of(tip, "✓"))  # selecting the tip, ending on its offer
        await drag(panel, pilot, "#settings-keys", 0, x_of(keys, "Ret"))
        await pilot.pause()
        dragged = list(heard), keys_shown(panel)[0]
        await pilot.click("#settings-keys", offset=(x_of(keys, "Ret"), 0))
        await until(lambda: heard, "the setting changed")
        demo.close()
        await task
        return dragged

    dragged = run_panel(env, script, log)
    assert dragged == ([], ("Ret", "set Preview → Preview to off"))  # nothing taken
    assert [e.get("by") for e in events_of(log) if e["event"] == "claude.take"] == ["keys"]


def test_ret_and_the_tips_offer_say_how_they_took_it(env, agent_log, monkeypatch):
    tips_unasked(env)  # this test is about a tip offered unasked
    monkeypatch.setattr(hill_ops.panel, "TIP_AFTER", 0.2)
    monkeypatch.setenv("FAKE_TIP", '{"tip": "The preview has its settings", "command": "settings preview"}')
    log = EventLog(env.root / "events.jsonl")

    async def script(panel, pilot, tmux):
        heard = []
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["commands"] = COMMANDS
        demo.on("command", heard.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: tip_label(panel) is not None, "the tip")
        await open_panel(demo, panel, pilot, tmux)
        await pilot.press("enter")
        await until(lambda: len(heard) == 1, "taken by Ret")
        await pilot.press("alt+c")
        await until(lambda: len(prompts(agent_log)) == 2 and not panel.asking, "another tip")
        await pilot.click("#tip", offset=(x_of(panel.screen.query_one("#tip", Keyline), "✓"), 0))
        await until(lambda: len(heard) == 2, "taken by its ✓")
        demo.close()
        await task

    run_panel(env, script, log)
    assert [e.get("by") for e in events_of(log) if e["event"] == "claude.take"] == ["key", "tip"]


def test_a_narrow_window_shows_one_pane_at_a_time_with_tabs_on_the_strip(env):
    # work/047: on a phone's window, tabs on the strip's line move between the panes.
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, [("q", "quit", "app.quit")])
        demo.hello["tabs"] = {"app": "Notes", "view": "Preview"}
        heard = []
        demo.on("layout.mode", heard.append)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        tmux.window_width = 45
        panel.apply_layout()
        demo.send("panes", view={"name": "preview", "argv": ["demo", "preview"]},
                  claude={"name": "Claude on hill 127-android-one-pane-tabs", "argv": ["demo", "claude"]})
        await until(lambda: panel.layout.side.get("claude") is not None, "the side panes")
        await pilot.resize_terminal(45, 1)  # a phone's line
        await pilot.pause()
        drawn = panel.query_one("#strip", Keyline).render().plain
        assert "Notes" in drawn and "Preview" in drawn and "Claude" in drawn  # all three fit

        def tabs():
            return [(k.key, k.label) for k in panel.query_one("#strip", Keyline).keys][:3]

        seen = [tabs()]
        demo.send("tab.mark", tab="claude", mark="●")
        demo.send("tab.select", tab="view")
        await until(lambda: panel.layout.one == "%10", "the preview's tab")
        assert ("swap-pane", "-d", "-s", "%10", "-t", "%0") in tmux.calls  # in the app's place
        assert tmux.active == "%10"  # with the focus
        seen.append(tabs())
        await pilot.click("#strip", offset=(len(" Notes   Preview   ") + 2, 0))  # a tap on Claude's tab
        await until(lambda: panel.layout.one == "%11", "Claude's tab")
        panel.prefs.set(("layout", "one_below"), "off", "100")
        panel.hill_setting_changed(SimpleNamespace(id="layout"), ONE_PANE, "off")  # as the panel's setting does
        assert panel.layout.one is None  # side by side, however narrow
        panel.prefs.set(("layout", "one_below"), "100", "100")
        panel.hill_setting_changed(SimpleNamespace(id="layout"), ONE_PANE, "100")
        assert panel.layout.one is not None
        tmux.window_width = 200
        tmux.report("%layout-change", "@0", "abcd,200x30,0,0,0", "abcd,200x30,0,0,0", "*")
        await until(lambda: panel.layout.one is None, "side by side again")
        await until(lambda: heard and heard[-1] == {"mode": "columns"}, "told")
        demo.close()
        await task
        return seen, heard

    seen, heard = run_panel(env, script)
    assert seen == [
        [("Notes", ""), ("", "Preview"), ("", "Claude")],
        [("", "Notes"), ("Preview", ""), ("", "Claude ●")],
    ]
    assert heard[0] == {"mode": "columns"}  # at hello
    assert {"mode": "one", "tab": "app"} in heard and {"mode": "one", "tab": "view"} in heard
    assert {"mode": "one", "tab": "claude"} in heard


def test_on_a_narrow_window_the_overview_is_a_tab_and_opens_on_the_lower_half(env):
    # work/047: on a phone the panel's few rows hid the Overview, and Esc lost it;
    # then all but 4 rows hid the app, and Pierre asked for the lower half (2026-11-16).
    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, [("q", "quit", "app.quit")])
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        tmux.window_width = 45
        panel.apply_layout()
        demo.send("overview", title="Overview", where="work items", verb="select", lines=[{"id": "a/1.md", "text": "first"}])
        demo.send("panes", view={"name": "preview", "argv": ["demo", "preview"]}, claude=None)
        await until(lambda: panel.layout.side.get("view") is not None and panel.hub.active.overview, "panes, overview")
        await pilot.pause()
        tabs = [(k.key, k.label) for k in panel.query_one("#strip", Keyline).keys][:3]
        tmux.calls.clear()
        demo.send("tab.select", tab="overview")
        await until(lambda: isinstance(panel.screen, PanelScreen), "the panel")
        await pilot.pause()
        group = panel.screen.group.id
        grown = [c for c in tmux.calls if c[:3] == ("resize-pane", "-t", "%1")]
        demo.close()
        await task
        return tabs, group, grown

    tabs, group, grown = run_panel(env, script)
    assert tabs == [("demo", ""), ("", "Overview"), ("", "preview")]
    assert group == "demo:overview"
    assert grown and grown[-1] == ("resize-pane", "-t", "%1", "-y", "15")  # the lower half of the window's 30 rows


def test_one_pane_at_a_time_the_panel_doesnt_open_at_start(env):
    # Decided 2026-11-15 (Pierre): it covers the tabs, and nearly all of a phone's rows.
    (env.root / "hill" / "settings.json").write_text("{}")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile)
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await asyncio.sleep(0.3)
        panel.open_at_start()  # as the timer does
        await pilot.pause()
        demo.close()
        await task
        return panel.panel(), [c for c in tmux.calls if c[:3] == ("resize-pane", "-t", "%1") and c[-1] != "1"]

    assert run_panel(env, script, window_width=45) == (None, [])



def test_beside_the_description_stays_on_claudes_top_row_with_an_answer_or_matches(env, agent_log, monkeypatch):
    """hill work/182: beside the settings, the selected setting's description is on the top
    row of Claude's side, and stays there with nothing said, with an answer shown and with
    matches for words on the line; what's said or matched comes under it, the line at the
    bottom."""
    monkeypatch.setenv("FAKE_ANSWER", "g shows the map from the selected note.")

    async def script(panel, pilot, tmux):
        demo = Client(env.socket, "demo", env.profile, CLAUDE_KEYS)
        demo.hello["commands"] = COMMANDS
        demo.hello["help"] = HELP
        task = asyncio.create_task(demo.run())
        await until(lambda: panel.hub.active is not None, "hello")
        await open_panel(demo, panel, pilot, tmux, "settings.open")
        screen = panel.screen
        await pilot.resize_terminal(140, 10)
        await until(lambda: screen.is_beside, "beside")
        await pilot.pause()

        def where(state):
            shown = {w.id: tuple(w.region) for w in screen.query("#side, #aside, #talk, #matches, #line")
                     if w.display and w.region.height}
            return state, shown, str(screen.query_one("#aside").render())

        seen = [where("nothing said")]
        screen.focus_line()
        await pilot.press("h", "i", "enter")
        await until(lambda: panel.talk.said and not panel.talk.said[-1].waiting, "the answer")
        await pilot.pause()
        seen.append(where("an answer"))
        await pilot.press(*"sort")
        await pilot.pause()
        seen.append(where("matches"))
        demo.close()
        await task
        return seen, screen.setting.help

    seen, described = run_panel(env, script)
    for state, shown, text in seen:
        side, aside, line = shown["side"], shown.get("aside"), shown["line"]
        assert aside is not None and aside[1] == side[1], (state, shown)  # on the top row
        assert described[:20] in text, state
        for under in ("talk", "matches"):
            if under in shown:
                assert shown[under][1] >= aside[1] + aside[3], (state, shown)
        assert line[1] + line[3] == side[1] + side[3], (state, shown)  # the line at the bottom
    assert "talk" in seen[1][1] and "matches" in seen[2][1]


def test_an_overview_lines_help_may_be_spans_as_its_text_is():
    """hill work/185: a line's help is a string or `[text, style]` spans, read as its text is."""
    from hill_ops.panel import overview_entries
    entries = overview_entries({"lines": [
        {"id": "a", "text": "a", "help": [["Waits for your answer.", "bold"], ["\n", ""], ["Next: ", "bold"], ["the step", ""]]},
        {"id": "b", "text": "b", "help": "plain"},
        {"id": "c", "text": "c", "help": [["no such style", "not a style"], 7]},
    ]})
    first = entries[0].help
    assert first.plain == "Waits for your answer.\nNext: the step"
    assert [(first.plain[s.start:s.end], str(s.style)) for s in first.spans] == [("Waits for your answer.", "bold"), ("Next: ", "bold")]
    assert str(entries[1].help) == "plain"
    assert entries[2].help.plain == "no such style" and not entries[2].help.spans
