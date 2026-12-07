import json
import os
import stat
import time

import re
from pathlib import Path

import hill_ops.events

from hill_ops.events import (
    EVENTS, EventLog, command_words, log_dir, prune, settings_words, used_refused, used_words,
)
from settings_panel.model import Group, Setting
from hill_ops.paths import state_home


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_each_event_goes_on_a_line_of_its_own(state_home):
    log = EventLog.new()
    log.record("start", command="palace")
    log.record("settings.changed", "palace", group="list", key=["notes", "sort"], value="modified")
    first, second = lines(log.path)
    assert log.path.parent == state_home / "events" and log.path.suffix == ".jsonl"
    assert first["event"] == "start" and first["app"] is None and first["command"] == "palace"
    assert second | {"time": ""} == {
        "time": "", "event": "settings.changed", "app": "palace", "group": "list", "key": ["notes", "sort"], "value": "modified",
    }
    assert time.strptime(second["time"][:19], "%Y-%m-%dT%H:%M:%S")
    assert stat.S_IMODE(log.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(log.path.parent.stat().st_mode) == 0o700


def test_hill_settings_turn_the_log_off(tmp_path):
    (tmp_path / "hill" / "settings.json").write_text('{"open_at_start": false, "events": false}')
    log = EventLog.new()
    log.record("hello", "palace")
    assert not log.path.exists()


def test_a_log_that_cant_be_written_is_skipped(tmp_path):
    (tmp_path / "file").write_text("")
    EventLog(tmp_path / "file" / "events.jsonl").record("hello", "palace")  # no error
    EventLog(None).record("hello", "palace")


def test_logs_older_than_a_month_are_removed(state_home):
    log_dir().mkdir(parents=True)
    old, recent, other = log_dir() / "old.jsonl", log_dir() / "recent.jsonl", log_dir() / "notes.txt"
    for path in (old, recent, other):
        path.write_text("{}\n")
    month_ago = time.time() - 31 * 86400
    for path in (old, other):
        os.utime(path, (month_ago, month_ago))
    crashes = state_home / "crashes"  # the strip's tracebacks (work/054), as old go too
    crashes.mkdir()
    for name in ("old.txt", "recent.txt"):
        (crashes / name).write_text("Traceback\n")
    os.utime(crashes / "old.txt", (month_ago, month_ago))
    prune()
    assert sorted(p.name for p in log_dir().iterdir()) == ["notes.txt", "recent.jsonl"]
    assert [p.name for p in crashes.iterdir()] == ["recent.txt"]


COMMANDS = [["rename", "TITLE", "rename the note"], ["settings", "[GROUP]", "the settings", ["list", "sync"]]]


def test_a_command_keeps_only_the_apps_own_words():
    assert command_words("settings sync", COMMANDS) == {"name": "settings", "choice": "sync"}
    assert command_words("  settings  ", COMMANDS) == {"name": "settings"}
    assert command_words("rename Secret plans", COMMANDS) == {"name": "rename"}
    assert command_words("settings my folder", COMMANDS) == {"name": "settings"}
    assert command_words("Dear diary", COMMANDS) == {"name": None}


SECTIONS = ["List", "Map", "Preview"]


def test_a_use_keeps_only_the_apps_own_words():
    assert used_words({"action": "toggle_map", "by": "key", "part": "List"}, SECTIONS) == {
        "action": "toggle_map", "by": "key", "part": "List",
    }
    assert used_words({"action": "move(-7)", "by": "click", "part": "Map"}, SECTIONS)["action"] == "move(-7)"
    assert used_words({"action": "app.cursor_down", "by": "key", "part": "Map"}, SECTIONS)["action"] == "app.cursor_down"
    assert used_words({"action": "scroll_down", "by": "wheel", "part": "Preview"}, SECTIONS)["by"] == "wheel"
    # The app acting on its own once you've been away (hill-ops work/053: palace's restart when idle).
    assert used_words({"action": "restart", "by": "idle", "part": "List"}, SECTIONS)["by"] == "idle"
    # Never a title, a path, typed text, nor a part the app's help doesn't name.
    for bad in (
        {"action": "Pause and resume", "by": "key", "part": "List"},
        {"action": "work/085-palace-records-its-keys.md", "by": "key", "part": "List"},
        {"action": "search('secret plans')", "by": "key", "part": "List"},
        {"action": "rename(Dear diary)", "by": "key", "part": "List"},
        {"action": "x" * 41, "by": "key", "part": "List"},
        {"action": "search", "by": "voice", "part": "List"},
        {"action": "search", "by": "key", "part": "Dear diary"},
        {"action": "search", "by": "key"},
        {"action": ["search"], "by": "key", "part": "List"},
    ):
        assert used_words(bad, SECTIONS) is None, bad


def test_a_use_keeps_a_few_fixed_words_of_context_and_drops_the_rest():
    # palace's list says what kind of line a pick or a fold was on, never which (hill work/113).
    words = {"line": "item", "turn": "yours", "overview": "quiet", "fold": "open", "zoomed": "yes", "lines": 212}
    assert used_words({"action": "select_cursor", "by": "click", "part": "List"} | words, SECTIONS) == {
        "action": "select_cursor", "by": "click", "part": "List"} | words
    # A word out of its set, or one the log doesn't know, is dropped; the use is kept.
    for bad in ({"line": "hill/work"}, {"fold": "sideways"}, {"turn": "Pierre"}, {"overview": "yes"}, {"zoomed": True},
                {"lines": "212"}, {"lines": -1}, {"lines": 10**6}, {"lines": True}, {"title": "Secret plans"}):
        assert used_words({"action": "toggle_node", "by": "key", "part": "List"} | bad, SECTIONS) == {
            "action": "toggle_node", "by": "key", "part": "List"}, bad


def test_a_refused_use_keeps_the_field_that_failed_never_its_value():
    # A word palace sends before hill-ops knows it leaves a trace (work/057), with the
    # action's name when that passed, since it's code, never what the field held.
    assert used_refused({"action": "Secret plans", "by": "key", "part": "List"}, SECTIONS) == {"field": "action"}
    assert used_refused({"action": ["search"], "by": "key", "part": "List"}, SECTIONS) == {"field": "action"}
    assert used_refused({"action": "zoom", "by": "voice", "part": "List"}, SECTIONS) == {"field": "by", "action": "zoom"}
    assert used_refused({"action": "zoom", "by": "key", "part": "Dear diary"}, SECTIONS) == {"field": "part", "action": "zoom"}
    assert used_refused({"action": "zoom", "by": "key"}, SECTIONS) == {"field": "part", "action": "zoom"}
    # A use the log keeps isn't refused, a dropped context word included.
    assert used_refused({"action": "zoom", "by": "key", "part": "List", "title": "Secret"}, SECTIONS) is None


def test_refused_uses_fold_into_a_run_of_their_own(state_home):
    log = EventLog.new()
    log.use("palace", action="zoom", by="key", part="List")
    log.use("palace", event="used.dropped", field="by", action="zoom")
    log.use("palace", event="used.dropped", field="by", action="zoom")
    log.flush()
    assert [(e["event"], e["times"]) for e in lines(log.path)] == [("used", 1), ("used.dropped", 2)]


def test_every_event_recorded_is_in_the_contract():
    # Read from the calls themselves: a `record("x"` or `trace("x"` with the event as its
    # first argument, not the word anywhere (a docstring, a comment, a test).
    src = Path(__file__).parents[1] / "src" / "hill_ops"
    call = re.compile(r"""(?:\.|\b)(?:record|trace|use)\(\s*(?:"([a-z.]+)"|[^)]*\bevent="([a-z.]+)")""")
    recorded = {a or b for path in src.glob("*.py") for a, b in call.findall(path.read_text())}
    assert {"start", "tree.open", "used.dropped"} <= recorded  # the reader finds them
    assert sorted(recorded - set(EVENTS)) == []


def test_the_contract_reader_skips_mentions():
    call = re.compile(r"""(?:\.|\b)(?:record|trace|use)\(\s*(?:"([a-z.]+)"|[^)]*\bevent="([a-z.]+)")""")
    mention = '''# the panel will record("nope") one day
    x = 'self.record' + '("nada")'
    recorded_ok = True
    '''
    assert [a or b for a, b in call.findall(mention)] == ["nope"]  # a comment's call reads as one: the cautious error


def test_a_use_says_whether_it_did_anything_and_where_a_click_that_hit_nothing_landed():
    # work/057: `outcome` done or noop; a click that hit nothing is the action `nothing`,
    # with `on` the kind of thing under it, never which.
    assert used_words({"action": "tick", "by": "key", "part": "List", "outcome": "noop"}, SECTIONS)["outcome"] == "noop"
    assert used_words({"action": "tick", "by": "key", "part": "List", "outcome": "done"}, SECTIONS)["outcome"] == "done"
    for on in ("blank", "header", "text", "border", "mark"):
        assert used_words({"action": "nothing", "by": "click", "part": "Preview", "on": on}, SECTIONS)["on"] == on
    for bad in ({"outcome": "failed"}, {"outcome": True}, {"on": "Secret plans"}, {"on": "the title"}):
        assert used_words({"action": "nothing", "by": "click", "part": "List"} | bad, SECTIONS) == {
            "action": "nothing", "by": "click", "part": "List"}, bad


class Store:
    def __init__(self, data):
        self.data = data

    def get(self, key):
        return self.data.get(key)


def test_the_settings_in_force_keep_only_values_among_their_choices():
    # The settings a session ran with (work/057), named as `:set` names them; a value
    # set by hand that isn't one of the choices, which might be a path, is left out.
    store = Store({("notes", "sort"): "modified", ("notes", "folder"): "~/Secret plans", ("theme",): "nord"})
    group = Group("list", "List", "demo", store, [
        Setting(("notes", "sort"), "Sort by", "", ["title", "modified"], "title"),
        Setting(("notes", "preview"), "Preview", "", [False, True], True),  # unset: its default
        Setting(("notes", "folder"), "Folder", "", ["~/notes"], "~/notes"),
        Setting(("weeks",), "Weeks", "", [4, 8, 12], 8),
        Setting(("theme",), "Theme", "", lambda: ["nord", "textual-dark"], "textual-dark"),
    ])
    assert settings_words([group]) == {
        "list.notes.sort": "modified", "list.notes.preview": True, "list.weeks": 8, "list.theme": "nord",
    }


def test_a_run_of_uses_folds_only_with_the_same_words(state_home):
    log = EventLog.new()
    log.use("palace", action="scroll_down", by="wheel", part="List")
    log.use("palace", action="scroll_down", by="wheel", part="List", zoomed="yes")  # a word the run lacks
    log.use("palace", action="scroll_down", by="wheel", part="List", zoomed="yes")
    log.use("palace", action="scroll_down", by="wheel", part="List")  # the run has one this lacks
    log.flush()
    assert [(e.get("zoomed"), e["times"]) for e in lines(log.path)] == [(None, 1), ("yes", 2), (None, 1)]


def test_uses_of_one_key_in_a_row_fold_into_one_line(state_home):
    log = EventLog.new()
    for _ in range(3):
        log.use("palace", action="cursor_down", by="key", part="List")
    log.use("palace", action="cursor_down", by="key", part="Map")
    log.use("palace", action="cursor_down", by="key", part="Map")
    log.record("bye", "palace")  # anything else ends the run first, so the log keeps the order
    log.use("palace", action="zoom", by="key", part="List")
    assert [e["event"] for e in lines(log.path)] == ["used", "used", "bye"]
    log.flush()
    log.flush()  # nothing left to write
    used = [(e["app"], e["action"], e["part"], e["times"]) for e in lines(log.path) if e["event"] == "used"]
    assert used == [("palace", "cursor_down", "List", 3), ("palace", "cursor_down", "Map", 2), ("palace", "zoom", "List", 1)]
    assert lines(log.path)[0]["by"] == "key"


def test_a_run_keeps_the_ms_of_its_first_use_and_of_its_last(state_home, monkeypatch):
    # hill work/173: a run of wheel notches is one line, so the gap between a run and the
    # one that undoes it needs when each began and ended, in ms of time.monotonic() as the
    # trace's `ms`; the `time` in whole seconds at the first can't tell it.
    clock = iter([1000, 1080, 1150, 2400, 2500])
    monkeypatch.setattr(hill_ops.events, "_ms", lambda: next(clock), raising=False)
    log = EventLog.new()
    for _ in range(3):
        log.use("palace", action="scroll_down", by="wheel", part="List")
    log.use("palace", action="scroll_up", by="wheel", part="List")
    log.use("palace", event="used.dropped", field="by", action="zoom")  # runs as `used` does
    log.flush()
    assert [(e["action"], e["times"], e["ms"], e["last_ms"]) for e in lines(log.path)] == [
        ("scroll_down", 3, 1000, 1150), ("scroll_up", 1, 2400, 2400), ("zoom", 1, 2500, 2500)]


def test_a_run_is_kept_only_while_the_log_is_on(tmp_path):
    (tmp_path / "hill" / "settings.json").write_text('{"events": false}')
    log = EventLog.new()
    log.use("palace", action="zoom", by="key", part="List")
    log.flush()
    assert not log.path.exists()
    EventLog(None).use("palace", action="zoom", by="key", part="List")


def test_the_state_folder_follows_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("HILL_STATE_HOME", str(tmp_path / "a"))
    assert state_home() == tmp_path / "a"
    monkeypatch.delenv("HILL_STATE_HOME")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "b"))
    assert state_home() == tmp_path / "b" / "hill"
    monkeypatch.delenv("XDG_STATE_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "c"))
    assert state_home() == tmp_path / "c" / ".local" / "state" / "hill"
