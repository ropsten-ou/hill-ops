import asyncio
import json

import pytest
from rich.text import Text
from textual.app import App, ComposeResult
from textual.widgets import Input, Static

from settings_panel import OFF_ON, Entry, Group, JsonStore, Listing, Setting, SettingsScreen, TomlStore, panel_settings

TOML = """\
# Tool configuration.

[list]
default_view = "grid"

[backup]
# kept as is
auto_push = false
"""


@pytest.fixture(autouse=True)
def no_hold(monkeypatch):
    """A Listing's lines move at once in tests, unless one holds them
    (work/142's hold, tested on its own)."""
    monkeypatch.setattr(SettingsScreen, "HOLD_SECONDS", 0.0, raising=False)
    monkeypatch.setattr(SettingsScreen, "HOVER_SECONDS", 0.0, raising=False)


@pytest.fixture
def files(tmp_path):
    (tmp_path / "editor.json").write_text(json.dumps({"ft:markdown": {"softwrap": True}}))
    (tmp_path / "tool.toml").write_text(TOML)
    return tmp_path


class Demo(App):
    def __init__(self, files, full=False, start=None, screen=SettingsScreen):
        super().__init__()
        self.prefs = JsonStore(files / "prefs.json")
        self.changes = []
        editor = JsonStore(files / "editor.json")
        tool = TomlStore(files / "tool.toml")
        self.groups = [
            Group("editor", "Editor", "editor.json", editor, [
                Setting(("keymenu",), "Key menu", "Show the key menu.", OFF_ON, False),
                Setting(("softwrap",), "Wrap", "Wrap lines.", OFF_ON, False),
                Setting(("wordwrap",), "At spaces", "Wrap at spaces.", OFF_ON, False),
                Setting(("ft:markdown", "softwrap"), "Wrap notes", "Wrap Markdown.", OFF_ON, False),
                Setting(("ruler",), "Numbers", "Line numbers.", OFF_ON, True),
                Setting(("mouse",), "Mouse", "Mouse.", OFF_ON, True),
                Setting(("scrollbar",), "Scroll bar", "Scroll bar.", OFF_ON, False),
            ]),
            Group("tool", "Tool", "tool.toml", tool, [
                Setting(("list", "default_view"), "Layout", "Layout.", ["grid", "tree"], "grid"),
                Setting(("backup", "auto_backup_interval"), "Every", "Timer.", [None, 15, 30], None, {None: "off"}),
            ], on_change=lambda s, v: self.changes.append((s.key, v))),
            Group("panel", "Panel", "prefs.json", self.prefs, panel_settings()),
        ]
        self.full = full
        self.start = start
        self.screen_class = screen

    def compose(self) -> ComposeResult:
        yield Static("text behind the panel")

    def on_mount(self) -> None:
        self.push_screen(self.screen_class(self.groups, self.prefs, full=self.full, close_keys=("comma",), start=self.start))


class WithInput(SettingsScreen):
    """A panel with an input under the settings, as a subclass adds one."""

    def compose_under(self) -> ComposeResult:
        yield Input(id="ask")


def drive(files, *keys, size=(100, 36), full=False, start=None, screen=SettingsScreen):
    """Run the panel, press `keys` ("focus" gives the focus to the input of
    WithInput), and report what it shows."""
    result = {}

    async def go():
        app = Demo(files, full, start, screen)
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            for key in keys:
                if key == "focus":
                    app.screen.query_one("#ask").focus()
                else:
                    await pilot.press(key)
                await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            result["open"] = isinstance(app.screen, SettingsScreen)
            if result["open"]:
                panel = app.screen.query_one("#panel")
                result["panel_height"] = panel.outer_size.height
                result["panel_order"] = [child.id for child in panel.children]
                result["help"] = str(app.screen.query_one("#help").render())
                result["group"] = app.screen.group.id
                result["view"] = app.screen.view
                result["rows"] = {w.id: (w.region.y, w.region.height) for w in app.screen.query("#body, #help, #tabs, #ask, #settings-keys")}
                result["typed"] = next((w.value for w in app.screen.query("#ask")), None)
            result["screenshot"] = app.export_screenshot()
            result["changes"] = app.changes

    asyncio.run(go())
    return result


def editor(files):
    return json.loads((files / "editor.json").read_text())


def test_change_and_back_to_default(files):
    drive(files, "enter")  # first tile: Key menu
    assert editor(files) == {"keymenu": True, "ft:markdown": {"softwrap": True}}
    drive(files, "backspace")  # back to the default, so the file drops it
    assert editor(files) == {"ft:markdown": {"softwrap": True}}


def test_nested_key_is_removed_with_its_empty_parent(files):
    drive(files, "right", "right", "right", "backspace")  # Wrap notes: on -> off (default)
    assert editor(files) == {}


def test_tiles_move_in_two_dimensions(files):
    # 100 columns fit 4 tiles a row: right, right, down lands on tile 6.
    drive(files, "right", "right", "down", "enter")
    assert editor(files)["scrollbar"] is True


def test_list_view_is_remembered(files):
    drive(files, "v")
    assert json.loads((files / "prefs.json").read_text()) == {"views": {"editor": "list"}}
    drive(files, "down", "down", "right")  # the list: third setting, changed
    assert editor(files)["wordwrap"] is True


def test_toml_keeps_comments_and_none_removes(files):
    result = drive(files, "2", "enter")  # Tool group: Layout -> tree
    text = (files / "tool.toml").read_text()
    assert 'default_view = "tree"' in text and "# kept as is" in text and "# Tool configuration." in text
    assert result["changes"] == [(("list", "default_view"), "tree")]
    drive(files, "2", "right", "enter")
    assert "auto_backup_interval = 15" in (files / "tool.toml").read_text()
    drive(files, "2", "right", "backspace")
    assert "auto_backup_interval" not in (files / "tool.toml").read_text()


def test_panel_settings_apply_right_away(files):
    assert drive(files)["panel_order"] == ["tabs", "body", "help"]
    assert drive(files, "3", "enter")["panel_height"] == 18  # 1/3 -> 1/2 of 36
    assert drive(files, "3", "right", "enter")["panel_order"] == ["body", "help", "tabs"]


def test_screen_behind_stays_visible(files):
    assert "text&#160;behind&#160;the&#160;panel" in drive(files)["screenshot"]


def test_full_panel_fills_the_screen(files):
    assert drive(files, full=True, size=(80, 24))["panel_height"] == 23


def test_the_description_sits_right_under_the_tiles(files):
    rows = drive(files)["rows"]  # 7 settings in 4 columns: two rows of tiles
    assert rows["body"][1] == 5 and rows["help"][0] == rows["body"][0] + 5
    assert rows["body"][0] == rows["tabs"][0] + 1  # the tabs above the settings
    rows = drive(files, "3", "right", "enter")["rows"]  # Group tabs: below them
    assert rows["tabs"][0] == rows["settings-keys"][0] - 1  # at the bottom, the description still under the tiles
    assert rows["help"][0] == rows["body"][0] + rows["body"][1]
    rows = drive(files, "2")["rows"]  # Tool: one row
    assert rows["body"][1] == 2 and rows["help"][0] == rows["body"][0] + 2
    rows = drive(files, "2", "v")["rows"]  # as a list
    assert rows["body"][1] == 2 and rows["help"][0] == rows["body"][0] + 2
    rows = drive(files, full=True, size=(100, 7))["rows"]  # too few rows: the tiles scroll, the description stays
    assert rows["body"][1] == 3 and rows["help"][0] == rows["body"][0] + 3


def test_a_subclass_adds_widgets_under_the_settings(files):
    result = drive(files, "focus", "v", "1", "space", "enter", "down", full=True, size=(80, 24), screen=WithInput)
    assert result["rows"]["ask"] == (20, 3) and result["panel_height"] == 20  # above the keys, the panel above it
    assert (result["typed"], result["view"], result["group"]) == ("v1 ", "tiles", "editor")  # the input's keys
    assert editor(files) == {"ft:markdown": {"softwrap": True}}  # nothing changed


class Beside(WithInput):
    """WithInput, the input beside the settings, 40 columns wide; → past
    the settings goes to it."""

    AUTO_FOCUS = ""

    def on_mount(self) -> None:
        self.beside(40)

    def beyond(self, direction: str) -> None:
        if direction in ("down", "right"):
            self.query_one("#ask").focus()


def lay_out(files, size, *keys, then=None):
    """Run Beside at `size`, press `keys`, then `then(pilot)`, and report
    where the settings, the input and the border are, and what has the focus."""
    result = {}

    async def go():
        app = Demo(files, True, None, Beside)
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            for key in keys:
                await pilot.press(key)
                await pilot.pause()
            if then is not None:
                await then(pilot)
            await app.workers.wait_for_complete()
            await pilot.pause()
            screen = app.screen
            result["beside"] = screen.is_beside
            result["regions"] = {w.id: tuple(w.region) for w in screen.query("#panel, #side, #divider, #ask")}
            result["focused"] = screen.focused.id if screen.focused is not None else None
            result["cols"] = screen.cols
            result["side_columns"] = screen.side_columns

    asyncio.run(go())
    return result


def test_beside_puts_the_widgets_on_the_right_at_full_height(files):
    result = lay_out(files, (120, 24))
    assert result["beside"]
    panel, side, divider = (result["regions"][k] for k in ("panel", "side", "divider"))
    assert side[2] == 40 and side[0] == 120 - 40  # the right 40 columns
    assert divider[0] == 120 - 41 and divider[2] == 1  # the border just left of them
    assert panel[0] == 0 and panel[2] == 120 - 41  # the settings take the rest
    assert side[3] == panel[3] == 22  # both at the panel's full height, over the keys
    assert result["regions"]["ask"][1] + result["regions"]["ask"][3] == 23  # the input at the bottom
    assert result["cols"] == (120 - 41 - 2) // 22  # the tiles fit the narrower settings


def test_under_100_columns_the_widgets_go_under_the_settings(files):
    result = lay_out(files, (99, 24))
    assert not result["beside"] and result["side_columns"] == 40
    panel, side = result["regions"]["panel"], result["regions"]["side"]
    assert side[1] >= panel[1] + panel[3] and side[2] == 99  # under them, across
    assert result["regions"]["divider"][2] == 0  # no border


def test_right_from_a_rows_last_tile_crosses_beside(files):
    assert lay_out(files, (120, 24), "right")["focused"] is None  # a tile to its right: it moves there
    assert lay_out(files, (120, 24), "right", "right", "right")["focused"] == "ask"  # 3 a row: the last crosses
    assert lay_out(files, (99, 24), "right", "right", "right", "right")["focused"] is None  # under: no crossing


def test_dragging_the_border_sets_the_width(files):
    async def drag(pilot):
        await pilot.mouse_down("#divider")
        await pilot.hover(offset=(69, 5))
        await pilot.mouse_up(offset=(69, 5))

    result = lay_out(files, (120, 24), then=drag)
    assert result["side_columns"] == 50 and result["regions"]["side"][2] == 50
    assert result["regions"]["divider"][0] == 69

    async def too_far(pilot):
        await pilot.mouse_down("#divider")
        await pilot.mouse_up(offset=(5, 5))

    assert lay_out(files, (120, 24), then=too_far)["regions"]["side"][2] == 120 - 1 - 24  # the settings keep their room


def test_close_keys(files):
    assert drive(files)["open"]
    assert not drive(files, "escape")["open"]
    assert not drive(files, "comma")["open"]


def test_unreadable_file_is_left_alone(files):
    (files / "editor.json").write_text("{ not json")
    result = drive(files, "enter")
    assert (files / "editor.json").read_text() == "{ not json"
    assert "Not saved" in result["help"]


def test_keep_defaults_writes_them_out(tmp_path):
    store = JsonStore(tmp_path / "s.json", keep_defaults=True)
    store.set(("keymenu",), True, False)
    store.set(("keymenu",), False, False)
    store.set(("ft:markdown", "softwrap"), False, False)
    assert json.loads((tmp_path / "s.json").read_text()) == {"keymenu": False, "ft:markdown": {"softwrap": False}}


def test_opens_on_the_start_group(files):
    assert drive(files)["group"] == "editor"
    assert drive(files, start="tool")["group"] == "tool"
    assert drive(files, start="no such group")["group"] == "editor"


class WithListing(App):
    """A Listing of lines to pick from, then a group of settings."""

    def __init__(self, files, entries, selected=""):
        super().__init__()
        self.prefs = JsonStore(files / "prefs.json")
        self.picked, self.moved = [], []
        self.listing = Listing("due", "Due", "work items due", entries, self.picked.append, verb="select", empty="Nothing due.",
                               on_move=self.moved.append, selected=selected)
        self.groups = [self.listing, Group("panel", "Panel", "prefs.json", self.prefs, panel_settings())]

    def on_mount(self) -> None:
        self.push_screen(SettingsScreen(self.groups, self.prefs))


def pick(files, entries, *keys, then=None, selected=""):
    """Run a panel with a Listing, press `keys`, call `then(screen)` if
    given, and report what it shows and what was picked."""
    result = {}

    async def go():
        app = WithListing(files, entries, selected)
        async with app.run_test(size=(100, 36)) as pilot:
            await pilot.pause()
            for key in keys:
                await pilot.press(key)
                await pilot.pause()
            if then is not None:
                then(app.screen)
                await app.workers.wait_for_complete()
                await pilot.pause()
            result["picked"] = [e.id for e in app.picked]
            result["moved"] = [e.id for e in app.moved]
            result["help"] = str(app.screen.query_one("#help").render())
            result["keys"] = str(app.screen.query_one("#settings-keys").render())
            result["rows"] = [str(w.render()) for w in app.screen.query("#body .row")]
            result["view"] = app.screen.view
            result["selected"] = app.screen.entry.id if app.screen.entry else None

    asyncio.run(go())
    return result


LINES = [Entry("first line", "about the first", "a"), Entry("second line", "", "b"), Entry("third line", "about the third", "c")]


def test_the_description_keeps_its_parts_on_rows_beside_and_runs_them_on_under(files):
    """hill work/185: a line's help may come in parts, a line break between them. Beside
    (`#aside`) each part starts a row; under the settings (`#help`, three rows) they run on,
    a space between. A setting's where and default are a part of their own: a row beside, two
    spaces on under, as before."""
    seen = {}

    async def go():
        app = WithListing(files, [Entry("first line", "How it stands.\nNext: the step", "a")])
        async with app.run_test(size=(100, 36)) as pilot:
            await pilot.pause()
            screen = app.screen
            seen["line"] = [str(screen.query_one(place).render()) for place in ("#help", "#aside")]
            await screen.action_select_group(1)
            await pilot.pause()
            setting = screen.setting
            seen["parts"] = setting.help, f"{screen.group.where} · default {setting.show(setting.default)}"
            seen["setting"] = [str(screen.query_one(place).render()) for place in ("#help", "#aside")]
            screen.show_help("Saved.")
            seen["noted"] = [str(screen.query_one(place).render()) for place in ("#help", "#aside")]

    asyncio.run(go())
    assert seen["line"] == ["How it stands. Next: the step", "How it stands.\nNext: the step"]
    help, where = seen["parts"]
    assert help and seen["setting"] == [f"{help}  {where}", f"{help}\n{where}"]
    assert seen["noted"] == [f"{help}  Saved.", f"{help}\nSaved."]


def test_a_lines_help_in_rich_text_keeps_its_styles_beside_and_under(files):
    """hill work/185: an Entry's help may be Rich Text, its parts in bold where the app wants
    them read first; both places keep the styles, beside a row each, under run on."""
    seen = {}

    async def go():
        help = Text.assemble(("Waits for your answer.", "bold"), "\n", ("Next: ", "bold"), "the step")
        app = WithListing(files, [Entry("first line", help, "a")])
        async with app.run_test(size=(100, 36)) as pilot:
            await pilot.pause()
            for place in ("#help", "#aside"):
                shown = app.screen.query_one(place).content
                seen[place] = shown.plain, [(shown.plain[s.start:s.end], str(s.style)) for s in shown.spans]

    asyncio.run(go())
    assert seen["#aside"] == ("Waits for your answer.\nNext: the step", [("Waits for your answer.", "bold"), ("Next: ", "bold")])
    assert seen["#help"] == ("Waits for your answer. Next: the step", [("Waits for your answer.", "bold"), ("Next: ", "bold")])


def test_a_listing_picks_its_lines(files):
    result = pick(files, LINES, "down", "enter")
    assert result["picked"] == ["b"]
    assert result["rows"] == ["first line", "second line", "third line"]
    assert result["view"] == "list"
    assert "Ret  select" in result["keys"]
    assert "work items due" in result["help"]  # a line without help says what the lines are
    assert pick(files, LINES)["help"].startswith("about the first")


def test_a_listing_ignores_the_settings_keys(files):
    result = pick(files, LINES, "right", "backspace", "v")
    assert result["picked"] == []
    assert result["view"] == "list"
    assert not (files / "prefs.json").exists()


def test_an_empty_listing_says_so(files):
    result = pick(files, [], "enter")
    assert result["picked"] == []
    assert result["rows"] == ["Nothing due."]


def test_moving_in_a_listing_calls_on_move_but_select_entry_does_not(files):
    found = []

    def move(screen):
        screen.item_clicked(0)  # a click on another line moves there
        found.append(screen.select_entry("due", "b"))
        found.append(screen.select_entry("due", "no such line"))

    result = pick(files, LINES, "down", "down", "up", then=move)
    assert result["moved"] == ["b", "c", "b", "a"]
    assert result["picked"] == []
    assert result["selected"] == "b"  # select_entry moved it, unheard
    assert found == [True, False]


def test_a_listing_starts_on_its_selected_line(files):
    assert pick(files, LINES, selected="c")["selected"] == "c"
    assert pick(files, LINES, selected="gone")["selected"] == "a"


def test_a_labelled_separator_names_the_group_under_it_and_is_never_selected(files):
    lines = [LINES[0], Entry("", separator=True, label="replica"), LINES[1]]
    result = {}

    async def go():
        app = WithListing(files, lines)
        async with app.run_test(size=(100, 36)) as pilot:
            await pilot.pause()
            item = app.screen.query("#body .row")[1]
            result["rule"] = item.render_line(0).text
            result["width"] = app.screen.query_one("#body").content_region.width
            await pilot.press("down")
            result["down"] = app.screen.entry.id

    asyncio.run(go())
    rule, width = result["rule"], result["width"]
    assert rule.startswith("── replica ─") and len(rule) == width and set(rule[len("── replica "):]) == {"─"}
    assert result["down"] == "b"  # stepped over it


def test_new_lines_keep_the_selected_one(files):
    def update(screen):
        screen.show_entries("due", [Entry("new", "", "z"), *LINES])

    result = pick(files, LINES, "down", "down", then=update)
    assert result["rows"][0] == "new"
    assert result["selected"] == "c"


def test_a_separator_draws_across_the_list_and_is_never_selected(files):
    lines = [LINES[0], Entry("", separator=True), LINES[1], Entry("", separator=True)]
    result = {}

    def rule(app):
        item = app.screen.query("#body .row")[1]
        return item.render_line(0).text, app.screen.query_one("#body").content_region.width

    async def go():
        app = WithListing(files, lines)
        async with app.run_test(size=(100, 36)) as pilot:
            await pilot.pause()
            result["wide"] = rule(app)
            await pilot.press("down")
            result["down"] = app.screen.entry.id
            await pilot.press("down")
            result["past"] = app.screen.entry.id  # nothing to pick under it
            await pilot.click("#body .row", offset=(5, 1))  # nothing on a separator
            await pilot.pause()
            result["clicked"] = app.screen.entry.id
            await pilot.press("up")
            result["up"] = app.screen.entry.id
            await pilot.resize_terminal(60, 36)
            await pilot.pause()
            result["narrow"] = rule(app)
            app.screen.show_entries("due", [Entry("", separator=True), LINES[2]])
            await app.workers.wait_for_complete()
            await pilot.pause()
            result["first"] = app.screen.entry  # its line went: nothing selected
            await pilot.press("down")
            await pilot.press("enter")
            result["picked"] = [e.id for e in app.picked]

    asyncio.run(go())
    for text, width in (result["wide"], result["narrow"]):
        assert text == "─" * width
    assert result["narrow"][1] < result["wide"][1]
    assert (result["down"], result["past"], result["clicked"], result["up"]) == ("b", "b", "b", "a")
    assert result["first"] is None and result["picked"] == ["c"]


def test_up_from_the_first_row_goes_to_the_tabs_where_arrows_switch_group(files):
    result = drive(files, "up", "right")
    assert result["group"] == "tool"
    assert not editor(files).get("keymenu")  # nothing changed on the way
    assert drive(files, "up", "left")["group"] == "panel"  # around from the first
    # ↓ goes back to the settings, where ←→ move again.
    result = drive(files, "up", "right", "down", "enter")
    assert result["group"] == "tool"
    assert "tree" in (files / "tool.toml").read_text()


def test_up_only_from_the_first_row(files):
    # Second row of tiles: ↑ goes to the first row, not the tabs.
    drive(files, "right", "down", "up", "enter")
    assert editor(files)["softwrap"] is True


def test_in_a_list_up_from_the_first_setting_goes_to_the_tabs(files):
    drive(files, "v")  # the editor group as a list
    result = drive(files, "down", "up", "up", "right")
    assert result["group"] == "tool"


def test_ret_on_the_tabs_goes_to_the_settings(files):
    result = drive(files, "up", "enter", "enter")
    assert result["group"] == "editor"
    assert editor(files)["keymenu"] is True  # the second Ret changed it


def test_tabs_below_are_reached_from_the_last_row(files):
    (files / "prefs.json").write_text(json.dumps({"tabs": "bottom"}))
    assert drive(files, "up", "right")["group"] == "editor"  # nothing above
    assert drive(files, "down", "down", "right")["group"] == "tool"  # 4 tiles a row: 7 make two rows


def test_a_listing_reaches_the_tabs_from_its_first_line(files):
    result = pick(files, LINES, "down", "up", "up", "right")
    assert result["picked"] == []
    assert "←→  group" in result["keys"]


def test_a_group_added_while_open(files):
    def add(screen):
        screen.add_group(Listing("late", "Late", "came late", LINES, lambda e: None))

    result = pick(files, LINES, then=add)
    assert result["rows"] == ["first line", "second line", "third line"]  # the group shown stays

    result = {}

    async def go():
        app = WithListing(files, LINES)
        async with app.run_test(size=(100, 36)) as pilot:
            await pilot.pause()
            app.screen.add_group(Listing("late", "Late", "came late", [Entry("late line")], lambda e: None), show=True)
            await app.workers.wait_for_complete()
            await pilot.pause()
            result["group"] = app.screen.group.id
            result["tabs"] = [str(t.render()) for t in app.screen.query(".tab")]

    asyncio.run(go())
    assert result["group"] == "late"
    assert result["tabs"] == ["1 Late", "2 Due", "3 Panel"]


# -- work/142: a Listing's updates redraw it in place, hold still while you
# use it, and a click acts on the line it was pressed on.

MANY = [Entry(f"line {n}", "", f"e{n}") for n in range(40)]


def _listing(files, entries, body, selected=""):
    """Run a panel with a Listing and `await body(app, pilot)` in it."""
    async def go():
        app = WithListing(files, entries, selected)
        async with app.run_test(size=(100, 36)) as pilot:
            await pilot.pause()
            await body(app, pilot)

    asyncio.run(go())


def _rows(app):
    return [str(w.render()) for w in app.screen.items()]


def test_an_update_with_the_same_lines_redraws_the_rows_it_has(files):
    seen = {}

    async def body(app, pilot):
        before = app.screen.items()
        app.screen.show_entries("due", [Entry(f"{e.text} now", e.help, e.id) for e in LINES])
        await pilot.pause()
        seen["same"] = app.screen.items() == before
        seen["rows"] = _rows(app)

    _listing(files, LINES, body)
    assert seen["same"]  # no row taken down and mounted again
    assert seen["rows"] == ["first line now", "second line now", "third line now"]


def test_lines_added_above_keep_the_cursors_line_where_it_is_on_screen(files):
    seen = {}

    def at(app):
        return next(w.region.y for w in app.screen.items() if w.has_class("-selected"))

    async def body(app, pilot):
        for key in ("up", "up", "up"):  # from e19, at the view's foot, to e16, mid-view
            await pilot.press(key)
        await pilot.pause()
        seen["before"] = at(app)
        seen["shown"] = app.screen.query_one("#body").region.contains(0 + app.screen.query_one("#body").region.x, seen["before"])
        app.screen.show_entries("due", [Entry("new 1", "", "n1"), Entry("new 2", "", "n2"), *MANY])
        await app.workers.wait_for_complete()
        await pilot.pause()
        await pilot.pause()
        seen["after"] = at(app)
        seen["selected"] = app.screen.entry.id

    _listing(files, MANY, body, selected="e19")
    assert seen["shown"] and seen["selected"] == "e16"
    assert seen["after"] == seen["before"]


def test_a_line_gone_from_under_the_cursor_leaves_nothing_selected(files):
    seen = {}

    async def body(app, pilot):
        await pilot.press("down")  # on b
        app.screen.show_entries("due", [LINES[0], LINES[2]])
        await app.workers.wait_for_complete()
        await pilot.pause()
        seen["entry"] = app.screen.entry
        seen["marked"] = [w.has_class("-selected") for w in app.screen.items()]
        await pilot.press("enter")
        seen["picked"] = [e.id for e in app.picked]
        await pilot.press("down")  # to the line now in its place
        seen["down"] = app.screen.entry.id

    _listing(files, LINES, body)
    assert seen["entry"] is None and seen["marked"] == [False, False]
    assert seen["picked"] == []  # Ret picks nothing it didn't aim at
    assert seen["down"] == "c"


def test_lines_that_move_wait_while_the_listing_is_held(files, monkeypatch):
    monkeypatch.setattr(SettingsScreen, "HOLD_SECONDS", 60.0, raising=False)
    seen = {}

    async def body(app, pilot):
        await pilot.press("down")  # a key in the listing holds it
        app.screen.show_entries("due", [Entry("new", "", "z"), *LINES])
        await app.workers.wait_for_complete()
        await pilot.pause()
        seen["held"] = _rows(app)
        seen["selected"] = app.screen.entry.id
        # Text alone shows at once, and stands for the latest lines.
        app.screen.show_entries("due", [Entry("first, changed", "", "a"), *LINES[1:]])
        await pilot.pause()
        seen["text"] = _rows(app)
        app.screen.show_entries("due", [Entry("new", "", "z"), *LINES])
        await pilot.pause()
        monkeypatch.setattr(SettingsScreen, "HOLD_SECONDS", 0.0)  # the hold ends
        await pilot.pause(SettingsScreen.HOLD_CHECK * 3)
        await app.workers.wait_for_complete()
        await pilot.pause()
        seen["after"] = _rows(app)
        seen["after_selected"] = app.screen.entry.id

    _listing(files, LINES, body)
    assert seen["held"] == ["first line", "second line", "third line"] and seen["selected"] == "b"
    assert seen["text"] == ["first, changed", "second line", "third line"]
    assert seen["after"] == ["new", "first line", "second line", "third line"] and seen["after_selected"] == "b"


def test_a_mouse_over_the_listing_holds_it(files, monkeypatch):
    monkeypatch.setattr(SettingsScreen, "HOVER_SECONDS", 60.0, raising=False)
    seen = {}

    async def body(app, pilot):
        await pilot.hover("#body .row", offset=(2, 2))
        await pilot.pause()
        app.screen.show_entries("due", [Entry("new", "", "z"), *LINES])
        await app.workers.wait_for_complete()
        await pilot.pause()
        seen["rows"] = _rows(app)

    _listing(files, LINES, body)
    assert seen["rows"] == ["first line", "second line", "third line"]


def test_a_click_acts_on_the_line_it_was_pressed_on(files):
    seen = {}

    async def body(app, pilot):
        row = app.screen.items()[1]  # shows b
        row.on_mouse_down(None)
        app.screen.show_entries("due", [Entry("new", "", "z"), *LINES])  # b moves down a row
        await app.workers.wait_for_complete()
        await pilot.pause()
        row.on_click()
        seen["selected"] = app.screen.entry.id
        seen["moved"] = [e.id for e in app.moved]

    _listing(files, LINES, body)
    assert seen["selected"] == "b" and seen["moved"] == ["b"]


# -- hill work/193: select_entry, asked for while the lines are held, lost or scrolled away.


def test_select_entry_puts_the_cursor_back_once_its_line_had_gone(files):
    seen = {}

    async def body(app, pilot):
        await pilot.press("down")  # on b
        app.screen.show_entries("due", [LINES[0], LINES[2]])  # b goes; its index is c's now
        await app.workers.wait_for_complete()
        await pilot.pause()
        seen["found"] = app.screen.select_entry("due", "c")
        await pilot.pause()
        seen["entry"] = app.screen.entry and app.screen.entry.id
        seen["marked"] = [w.has_class("-selected") for w in app.screen.items()]

    _listing(files, LINES, body)
    assert seen == {"found": True, "entry": "c", "marked": [False, True]}


def test_select_entry_shows_its_line_among_lines_just_come(files):
    seen = {}

    async def body(app, pilot):
        app.screen.show_entries("due", [*MANY, Entry("the last", "", "last")])
        app.screen.select_entry("due", "last")  # at once, its row not laid out yet
        await app.workers.wait_for_complete()
        await pilot.pause()
        await pilot.pause()
        row = next(w for w in app.screen.items() if w.has_class("-selected"))
        seen["row"] = str(row.render())
        seen["in view"] = row.region.height > 0 and app.screen.query_one("#body").region.contains_region(row.region)

    _listing(files, MANY, body)
    assert seen == {"row": "the last", "in view": True}


def test_select_entry_waits_while_you_use_the_listing_then_shows_the_lines_held(files, monkeypatch):
    monkeypatch.setattr(SettingsScreen, "HOLD_SECONDS", 60.0)
    seen = {}

    async def body(app, pilot):
        await pilot.press("down")  # on b, a key in the listing
        app.screen.show_entries("due", [Entry("new", "", "z"), *LINES])
        seen["found"] = app.screen.select_entry("due", "z")  # a line that's held back
        await pilot.pause(SettingsScreen.HOLD_CHECK * 2)
        seen["using"] = app.screen.entry.id, _rows(app)[0]
        monkeypatch.setattr(SettingsScreen, "HOLD_SECONDS", 0.0)  # you stopped
        await pilot.pause(SettingsScreen.HOLD_CHECK * 3)
        await app.workers.wait_for_complete()
        await pilot.pause()
        seen["after"] = app.screen.entry.id, _rows(app)[0]
        seen["moved"] = [e.id for e in app.moved]

    _listing(files, LINES, body)
    assert seen == {"found": True, "using": ("b", "first line"), "after": ("z", "new"), "moved": ["b"]}


def test_a_mouse_left_over_the_listing_doesnt_keep_select_entry_waiting(files, monkeypatch):
    # A terminal never says the mouse left, so it holds the lines for a while; not a select.
    monkeypatch.setattr(SettingsScreen, "HOVER_SECONDS", 60.0)
    seen = {}

    async def body(app, pilot):
        await pilot.hover("#body .row", offset=(2, 2))
        await pilot.pause()
        app.screen.show_entries("due", [Entry("new", "", "z"), *LINES])
        seen["held"] = _rows(app)[0]
        app.screen.select_entry("due", "z")
        await app.workers.wait_for_complete()
        await pilot.pause()
        seen["after"] = app.screen.entry.id, _rows(app)[0]

    _listing(files, LINES, body)
    assert seen == {"held": "first line", "after": ("z", "new")}


@pytest.mark.parametrize("key, stays", [("down", "c"), ("enter", "b")])
def test_a_move_or_a_pick_of_yours_drops_a_select_that_waits(files, monkeypatch, key, stays):
    monkeypatch.setattr(SettingsScreen, "HOLD_SECONDS", 60.0)
    seen = {}

    async def body(app, pilot):
        await pilot.press("down")  # on b
        app.screen.select_entry("due", "a")
        await pilot.press(key)
        monkeypatch.setattr(SettingsScreen, "HOLD_SECONDS", 0.0)
        await pilot.pause(SettingsScreen.HOLD_CHECK * 3)
        seen["entry"] = app.screen.entry.id

    _listing(files, LINES, body)
    assert seen["entry"] == stays


def described_at(files, size, *keys):
    """Run Beside at `size`, press `keys`, and report the selected setting's
    help and each widget showing it: its id, region, and whether it is in
    what's beside the settings."""
    result = {}

    async def go():
        app = Demo(files, True, None, Beside)
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            for key in keys:
                await pilot.press(key)
                await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            screen = app.screen
            side = screen.query_one("#side")
            result["help"] = screen.setting.help
            result["shown"] = [
                (w.id, tuple(w.region), side in w.ancestors)
                for w in screen.query(Static)
                if w.region.height and screen.setting.help and screen.setting.help[:20] in str(w.render())
            ]
            result["ask"] = tuple(screen.query_one("#ask").region)
            result["side"] = tuple(side.region)

    asyncio.run(go())
    return result


def test_beside_the_description_goes_atop_whats_beside(files):
    """Beside, the selected setting's help shows once, on the top row of what's
    beside the settings, however little is under it (hill work/182); under,
    once, under the settings as before."""
    result = described_at(files, (120, 24))
    assert result["help"]
    [(_, region, in_side)] = result["shown"]
    assert in_side and region[0] == 120 - 40 and region[1] == result["side"][1] < result["ask"][1]
    result = described_at(files, (99, 24))
    [(name, region, in_side)] = result["shown"]
    assert name == "help" and not in_side and region[1] < result["ask"][1]


def test_beside_the_description_follows_the_selection(files):
    first = described_at(files, (120, 24))["help"]
    moved = described_at(files, (120, 24), "right")
    assert moved["help"] != first and [s[2] for s in moved["shown"]] == [True]
