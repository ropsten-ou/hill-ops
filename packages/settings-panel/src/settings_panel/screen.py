"""A settings panel that rises over the bottom of the screen, like a game's
options menu: numbered group tabs, and each group as tiles or as a list,
with the selected setting's description right under them. A tab can hold
a list of lines to pick from instead (a Listing)."""

from __future__ import annotations

import time

from rich.rule import Rule
from rich.table import Table
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from keyline import Key, Keyline

from .model import Entry, Group, JsonStore, Listing, Setting, StoreError

TILE_WIDTH = 22  # columns per tile, gutter included
PANEL_FRACTIONS = {"1/4": 1 / 4, "1/3": 1 / 3, "1/2": 1 / 2}
PANEL_KEYS = {"panel_height", "tabs"}
BESIDE_MIN = 100
"""Columns the panel needs to put what's beside the settings beside them;
narrower, it goes under them."""
SIDE_MIN = 24
"""Columns each side keeps, the settings and what's beside them."""

TILES_KEYS = [
    Key("←↑↓→", "move"),
    Key("Ret", "change", "change(1)"),
    Key("⌫", "back", "change(-1)"),
    Key("Tab", "group", "next_group(1)"),
    Key("v", "list", "toggle_view"),
    Key("Esc", "close", "close"),
]
LIST_KEYS = [
    Key("↑↓", "move"),
    Key("←→", "change", "change(1)"),
    Key("Tab", "group", "next_group(1)"),
    Key("v", "tiles", "toggle_view"),
    Key("Esc", "close", "close"),
]
TABS_KEYS = [
    Key("←→", "group", "move('right')"),
    Key("Ret", "settings", "change(1)"),
    Key("Esc", "close", "close"),
]
"""The keys while the tab row has the cursor."""


def listing_keys(verb: str) -> list[Key]:
    """The keys of a Listing, whose Ret does `verb`."""
    return [
        Key("↑↓", "move"),
        Key("Ret", verb, "change(1)"),
        Key("Tab", "group", "next_group(1)"),
        Key("Esc", "close", "close"),
    ]


def _start(group: Group | Listing) -> int:
    """Where a group's cursor starts: on a Listing's `selected` line."""
    if isinstance(group, Listing) and group.selected:
        return next((i for i, e in enumerate(group.entries) if e.id == group.selected and not e.separator), 0)
    return 0


TILE_ACTIONS = {"move", "change", "toggle_view", "select_group"}
"""The panel's actions on the tiles: their keys go to a widget with the
focus instead, such as an input a subclass adds."""


class Tab(Static):
    def __init__(self, index: int, name: str) -> None:
        super().__init__(Text.assemble((str(index + 1), "bold"), f" {name}"), classes="tab")
        self.index = index

    def on_click(self) -> None:
        self.screen.select_group(self.index)


class Item(Static):
    """A setting, as a tile or a list row. Clicking selects it; clicking it
    again changes it, like tapping a button in a game's menu. A Listing's
    line acts on the line it was pressed on, by its id, even if the lines
    moved before the button came up."""

    def __init__(self, index: int, kind: str) -> None:
        super().__init__(classes=kind)
        self.index = index
        self._pressed: str | None = None
        """The id of the Listing line shown when the button went down."""

    def on_mouse_down(self, _event: events.MouseDown | None) -> None:
        screen = self.screen
        group = screen.group if isinstance(screen, SettingsScreen) else None
        if isinstance(group, Listing) and self.index < len(group.entries):
            self._pressed = group.entries[self.index].id or None

    def on_click(self) -> None:
        pressed, self._pressed = self._pressed, None
        self.screen.item_clicked(self.index, pressed)


class _Divider(Static):
    """The border between the settings and what's beside them: dragging it
    sets how wide that is."""

    def render(self) -> str:
        return "\n".join("│" * self.size.height)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self.capture_mouse()
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self.app.mouse_captured is self and isinstance(self.screen, SettingsScreen):
            self.screen._size_side(self.screen.size.width - event.screen_x - 1)

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if self.app.mouse_captured is self:
            self.release_mouse()
            if isinstance(self.screen, SettingsScreen):
                self.screen.side_dragged(self.screen.size.width - event.screen_x - 1)
        event.stop()


def _shape(entries: list[Entry]) -> list[tuple[str, bool, str]]:
    """What of a Listing's lines makes them stay put or move: their ids,
    separators and separators' labels, not their text."""
    return [(e.id, e.separator, e.label if e.separator else "") for e in entries]


class SettingsScreen(ModalScreen[None]):
    """Settings over the bottom of whatever screen is below.

    `groups` are Groups of settings, and Listings, lines to pick from.
    `prefs` is a JSON store for the panel's own state: its height and tab
    position (see `panel_settings`) and whether each group shows as tiles or
    a list. `start` names the group to open on, e.g. the one for the part of
    the app that had focus. With `full=True` the panel fills the screen, for
    running it on its own.

    A subclass can add widgets under the settings, above their keys, with
    `compose_under()`, and keys of its own with `panel_keys()`. While one of
    its widgets has the focus, such as an input, the keys that act on the
    tiles are that widget's. `beside(columns)` puts those widgets beside the
    settings instead, on the right, with a border between that you can drag;
    there the description of the selected setting or line goes atop them,
    up to half their height, where under the settings it has three rows.
    """

    DEFAULT_CSS = """
    SettingsScreen { background: transparent; }
    SettingsScreen #bottom { dock: bottom; height: auto; }
    SettingsScreen.-full #bottom { height: 100%; }
    SettingsScreen #split { height: auto; background: $surface; }
    SettingsScreen.-full #split { height: 1fr; }
    SettingsScreen #panel { height: 12; background: $surface; border-top: solid $accent; }
    SettingsScreen.-full #panel { height: 1fr; }
    SettingsScreen #side { height: auto; }
    SettingsScreen #divider { display: none; width: 1; height: 1fr; color: $accent; }
    SettingsScreen #divider:hover { color: $text; }
    SettingsScreen #split.-beside { layout: horizontal; border-top: solid $accent; }
    SettingsScreen #split.-beside #panel { width: 1fr; height: 1fr; border-top: none; }
    SettingsScreen #split.-beside #divider { display: block; }
    SettingsScreen #split.-beside #side { height: 1fr; align: left bottom; }
    SettingsScreen #tabs { height: 1; background: $panel; }
    SettingsScreen #tabs.-bottom { dock: bottom; }
    SettingsScreen .tab { width: auto; padding: 0 1; }
    SettingsScreen .tab.-current { background: $accent; color: $text; text-style: bold; }
    SettingsScreen.-on-tabs .tab.-current { text-style: bold reverse; }
    SettingsScreen.-on-tabs Item.-selected { background: $accent 20%; }
    SettingsScreen #body { height: 1fr; padding: 0 1; }
    SettingsScreen #tiles { layout: grid; grid-size: 1; grid-gutter: 1 1; grid-rows: 2; height: auto; }
    SettingsScreen .tile { height: 2; padding: 0 1; background: $boost; }
    SettingsScreen .row { height: 1; padding: 0 1; max-width: 60; }
    SettingsScreen .row.-entry { max-width: 100%; }
    SettingsScreen .row.-empty { color: $text-muted; }
    SettingsScreen .row.-separator { padding: 0; }
    SettingsScreen Item.-selected { background: $accent 50%; }
    SettingsScreen #help { height: auto; max-height: 3; padding: 0 1; }
    SettingsScreen #aside { display: none; height: auto; max-height: 50%; padding: 0 1; }
    SettingsScreen.-beside #aside { display: block; dock: top; }
    SettingsScreen.-beside #help { display: none; }
    """

    HOLD_SECONDS = 3.0
    """How long a key, click, scroll or mouse move in a Listing holds its
    lines still: an update that adds, removes or moves lines waits."""
    HOVER_SECONDS = 15.0
    """How long the mouse resting over a Listing holds it, after the last
    mouse event there: a terminal never says the mouse left it."""
    HOLD_CHECK = 0.5
    """How often a held update looks whether the hold has ended."""

    BINDINGS = [
        Binding("escape", "close", priority=True),
        Binding("up", "move('up')", priority=True),
        Binding("down", "move('down')", priority=True),
        Binding("left", "move('left')", priority=True),
        Binding("right", "move('right')", priority=True),
        Binding("enter,space", "change(1)", priority=True),
        Binding("backspace", "change(-1)", priority=True),
        Binding("tab", "next_group(1)", priority=True),
        Binding("shift+tab", "next_group(-1)", priority=True),
        Binding("v", "toggle_view", priority=True),
        *[Binding(str(n), f"select_group({n - 1})", priority=True) for n in range(1, 10)],
    ]

    def __init__(
        self,
        groups: list[Group | Listing],
        prefs: JsonStore,
        *,
        full: bool = False,
        close_keys: tuple[str, ...] = (),
        start: str | None = None,
    ) -> None:
        super().__init__(classes="-full" if full else None)
        self.groups = groups
        self.prefs = prefs
        self.full = full
        self.close_keys = close_keys
        self.group_index = next((i for i, g in enumerate(groups) if g.id == start), 0)
        self.selected = {group.id: _start(group) for group in groups}
        self.cols = 1
        self.on_tabs = False
        """Whether the tab row has the cursor, where ←→ switch group."""
        self.side_columns: int | None = None
        """How wide what `compose_under()` yields is asked to be, beside the
        settings; None for under them."""
        self.is_beside = False
        """Whether it's beside the settings now: asked to be, with room."""
        self.lost: set[str] = set()
        """The Listings whose selected line an update took away: nothing is
        selected there until you move."""
        self._touched = 0.0
        """When a key, click, scroll or mouse move was last in a Listing
        (time.monotonic), for the hold."""
        self._moused = 0.0
        """When the last mouse event was over a Listing's lines."""
        self.held: dict[str, list[Entry]] = {}
        """The latest lines of each Listing an update holds back while it's
        held (show_entries)."""
        self._asked: dict[str, tuple[str, Callable[[], None] | None]] = {}
        """The line of each Listing a select_entry waits to put the cursor on
        while you use it, by its `id`, and what to call once it's there."""
        self._hold_timer = None

    # -- the panel's own state, read fresh so changes apply right away --

    def pref(self, name: str, default: str) -> str:
        try:
            value = self.prefs.get((name,))
        except StoreError:
            value = None
        return value if isinstance(value, str) else default

    @property
    def group(self) -> Group | Listing:
        """The group shown."""
        return self.groups[self.group_index]

    @property
    def setting(self) -> Setting:
        """The group's selected setting; a Listing has none."""
        assert isinstance(self.group, Group)
        return self.group.settings[self.selected[self.group.id]]

    @property
    def entry(self) -> Entry | None:
        """A Listing's selected line, if it's shown and has lines."""
        group = self.group
        if not isinstance(group, Listing) or not group.entries or group.id in self.lost:
            return None
        entry = group.entries[min(self.selected[group.id], len(group.entries) - 1)]
        return None if entry.separator else entry

    def _pickable(self, index: int, step: int) -> int | None:
        """The first line of a Listing from `index` on, going by `step`,
        that isn't a separator; None past the end."""
        entries = self.group.entries if isinstance(self.group, Listing) else []
        while 0 <= index < len(entries) and entries[index].separator:
            index += step
        return index if 0 <= index < len(entries) else None

    def count(self) -> int:
        """How many settings, or lines, the group shown has."""
        group = self.group
        return len(group.entries if isinstance(group, Listing) else group.settings)

    @property
    def view(self) -> str:
        if isinstance(self.group, Listing):
            return "list"
        try:
            view = self.prefs.get(("views", self.group.id))
        except StoreError:
            view = None
        return view if view in ("tiles", "list") else "tiles"

    # -- layout --

    def compose(self) -> ComposeResult:
        # Nothing may sit above the panel: any widget there, even a
        # transparent one, would blank out the screen behind it.
        with Vertical(id="bottom"):
            with Container(id="split"):
                yield Vertical(id="panel")
                yield _Divider(id="divider")
                with Vertical(id="side"):
                    # Beside the settings, their description shows here,
                    # docked on the top row of what's beside them, which
                    # stays at the bottom, with the room it needs.
                    yield Static(id="aside")
                    yield from self.compose_under()
            yield Keyline(*TILES_KEYS, id="settings-keys", classes="-active")

    def compose_under(self) -> ComposeResult:
        """Widgets under the settings, above their keys, or beside them (see
        `beside`): none here, for a subclass to add its own."""
        yield from ()

    def beside(self, columns: int | None) -> None:
        """Put what `compose_under()` yields beside the settings, on the
        right, `columns` wide, with a border between them; None puts it under
        them again. Under `BESIDE_MIN` columns it goes under them anyway, and
        each side keeps `SIDE_MIN`."""
        self.side_columns = columns
        if self.is_mounted:
            self._lay_side()

    def side_dragged(self, columns: int) -> None:
        """The border beside the settings was dragged and let go, for what's
        beside them to be `columns` wide: it stays so. A subclass can keep
        the width, or another."""
        self.beside(columns)

    def _lay_side(self) -> None:
        width = self.size.width
        on = self.side_columns is not None and width >= BESIDE_MIN
        changed = on != self.is_beside
        self.is_beside = on
        self.query_one("#split").set_class(on, "-beside")
        self.set_class(on, "-beside")
        self._size_side(self.side_columns if on else None)
        if changed:
            self.size_panel()
        if self.view == "tiles":
            self.call_after_refresh(self.set_columns)  # once the settings have their new width

    def _size_side(self, columns: int | None) -> None:
        """What's beside the settings `columns` wide, within bounds; None
        for under them, across."""
        side = self.query_one("#side")
        if columns is None or not self.is_beside:
            side.styles.width = None
            return
        width = self.size.width
        side.styles.width = max(SIDE_MIN, min(columns, width - 1 - SIDE_MIN))

    async def on_mount(self) -> None:
        self._lay_side()
        await self.build_panel()

    def on_click(self, event: events.Click) -> None:
        # A click above the panel lands on the screen itself.
        if event.widget is self:
            self.dismiss()

    def on_key(self, event: events.Key) -> None:
        if event.key in self.close_keys:
            event.stop()
            self.dismiss()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # The keys for the tiles go to a widget with the focus, if any.
        return not (action in TILE_ACTIONS and self.focused is not None)

    async def build_panel(self) -> None:
        panel = self.query_one("#panel")
        await panel.remove_children()
        tabs = Horizontal(*[Tab(i, g.name) for i, g in enumerate(self.groups)], id="tabs")
        body = VerticalScroll(id="body", can_focus=False)
        help_line = Static(id="help")
        top = self.pref("tabs", "top") == "top"
        # Tabs below the settings stay at the bottom, under the description,
        # which sits right under the tiles.
        tabs.set_class(not top, "-bottom")
        await panel.mount_all([tabs, body, help_line] if top else [body, help_line, tabs])
        self.size_panel()
        await self.show_group()

    def size_panel(self) -> None:
        if self.full:
            return  # the panel takes the screen, but what's under it
        fraction = PANEL_FRACTIONS.get(self.pref("panel_height", "1/3"), 1 / 3)
        rows = max(9, round(self.size.height * fraction))
        # Side by side, both take the panel's height; else what's under the
        # settings adds its own rows.
        self.query_one("#split").styles.height = rows if self.is_beside else None
        self.query_one("#panel").styles.height = None if self.is_beside else rows

    def on_resize(self, event: events.Resize) -> None:
        self._lay_side()
        self.size_panel()
        if self.view == "tiles":
            self.set_columns()

    def set_columns(self) -> None:
        width = self.query_one("#body").size.width or self.size.width
        self.cols = max(1, width // TILE_WIDTH)
        for grid in self.query("#tiles"):
            grid.styles.grid_size_columns = self.cols
        self._fit_body()

    def _fit_body(self) -> None:
        """The tiles, or the list, take the rows they need and no more, so the
        description sits right under them; with less room they scroll."""
        count = max(1, self.count())
        rows = -(-count // self.cols) * 3 - 1 if self.view == "tiles" else count
        body = self.query_one("#body")
        body.styles.max_height = max(1, rows)
        body.styles.min_height = max(1, min(2, rows))

    async def show_group(self) -> None:
        for tab in self.query(Tab):
            tab.set_class(tab.index == self.group_index, "-current")
        body = self.query_one("#body", VerticalScroll)
        await body.remove_children()
        listing = isinstance(self.group, Listing)
        kind = "tile" if self.view == "tiles" else "row -entry" if listing else "row"
        items = [Item(i, kind) for i in range(self.count())]
        if listing and not items:
            await body.mount(Static(self.group.empty, classes="row -empty"))
            self._fit_body()
        elif kind == "tile":
            await body.mount(Container(*items, id="tiles"))
            self.set_columns()
        else:
            await body.mount_all(items)
            self._fit_body()
        self.show_keys()
        for item in items:
            self.render_item(item)
        if items and self.group.id not in self.lost:
            self.select(self.selected[self.group.id])
        else:
            self.show_help()

    def panel_keys(self) -> list[Key]:
        """The keys shown under the panel: the tab row's, the tiles' or the
        list's; a subclass can add its own."""
        if self.on_tabs:
            into = "↓" if self.tabs_on_top else "↑"
            return [TABS_KEYS[0], Key(into, "settings", "change(1)"), *TABS_KEYS[1:]]
        if isinstance(self.group, Listing):
            return listing_keys(self.group.verb)
        return TILES_KEYS if self.view == "tiles" else LIST_KEYS

    def show_keys(self) -> None:
        """Show `panel_keys()` under the panel, e.g. once what has the focus
        has changed."""
        self.query_one("#settings-keys", Keyline).set_keys(*self.panel_keys())

    # -- items --

    def render_item(self, item: Item) -> None:
        if isinstance(self.group, Listing):
            entry = self.group.entries[item.index]
            item.set_class(entry.separator, "-separator")
            if entry.separator:
                # A Rule takes the width it's drawn at, so it follows a resize.
                item.update(Rule(title=f"── {entry.label}", align="left", style="") if entry.label else Rule(style=""))
                return
            text = entry.text
            item.update(text if isinstance(text, Text) else Text(str(text)))
            return
        group, setting = self.group, self.group.settings[item.index]
        try:
            value = group.value(setting)
        except StoreError:
            item.update(Text(setting.label, style="dim"))
            return
        shown = setting.show(value)
        style = "bold" if value != setting.default else ""
        if item.has_class("tile"):
            item.update(Text.assemble((setting.label, "bold"), "\n", (shown, style)))
            return
        if item.index == self.selected[group.id]:
            shown = f"◀ {shown} ▶"
        row = Table.grid(expand=True)
        row.add_column(ratio=1)
        row.add_column(justify="right")
        row.add_row(setting.label, Text(shown, style=style))
        item.update(row)

    def items(self) -> list[Item]:
        """The rows or tiles shown, in order; not those on their way out."""
        return [item for item in self.query(Item) if not item.has_class("-gone")]

    def select(self, index: int, scroll: bool = True) -> None:
        items = self.items()
        if not items:
            return
        index = max(0, min(index, len(items) - 1))
        if isinstance(self.group, Listing):
            index = next((i for i in (self._pickable(index, 1), self._pickable(index, -1)) if i is not None), index)
        self.lost.discard(self.group.id)
        previous = self.selected[self.group.id]
        self.selected[self.group.id] = index
        for item in items:
            item.set_class(item.index == index, "-selected")
        if items[0].has_class("row") and not items[0].has_class("-entry"):
            for i in {previous, index}:
                if i < len(items):
                    self.render_item(items[i])
        if scroll:
            self.query_one("#body", VerticalScroll).scroll_to_widget(items[index], animate=False)
        self.show_help()

    def show_help(self, note: str | None = None, error: bool = False) -> None:
        """The selected setting's help, then `note`, or where the group is
        saved and the default; `error` shows the note as a problem. In a
        Listing: the selected line's help, or what the lines are."""
        if isinstance(self.group, Listing):
            entry = self.entry
            help = entry.help if entry is not None else ""
            text = help.copy() if isinstance(help, Text) else Text(help or "")
            if not text:
                text.append(self.group.where, style="dim")
            self._describe(text, Text(note, style="bold red" if error else "dim") if note else None)
            return
        setting = self.setting
        if error:
            said = Text(note or "", style="bold red")
        else:
            said = Text(note or f"{self.group.where} · default {setting.show(setting.default)}", style="dim")
        self._describe(Text(setting.help or ""), said)

    def _describe(self, text: Text, note: Text | None = None) -> None:
        # Both places hold it; the layout shows one (`-beside`), so a resize
        # moves it with no redraw. Beside, each part of the text (a line break
        # between them) starts a row and the note has a row of its own; under,
        # in three rows, the parts run on and the note follows two spaces.
        parts = [part for part in (text, note) if part is not None and part.plain]
        under = Text("  ").join(Text(" ").join(part.split("\n")) for part in parts)
        beside = Text("\n").join(parts)
        for place in self.query("#help"):
            place.update(under)
        for place in self.query("#aside"):
            place.update(beside)

    def item_clicked(self, index: int, id: str | None = None) -> None:
        """A click on row or tile `index`; in a Listing, on the line with
        `id` if given (the one the button went down on), wherever it is now,
        and nothing if it has gone."""
        if isinstance(self.group, Listing):
            self._touched = time.monotonic()
            entries = self.group.entries
            if id is not None and not (index < len(entries) and entries[index].id == id):
                index = next((i for i, e in enumerate(entries) if e.id == id and not e.separator), -1)
            if not 0 <= index < len(entries) or entries[index].separator:
                return
        if self.on_tabs:
            self.set_tabs(False)
        if index == self.selected[self.group.id] and self.group.id not in self.lost:
            self.action_change(1)
        else:
            self.select(index)
            self._moved()

    def _moved(self) -> None:
        """Tell a Listing's `on_move` the line the cursor moved to; a
        select_entry that waits is dropped, your move being the later."""
        group = self.group
        self._asked.pop(group.id, None)
        if isinstance(group, Listing) and group.on_move is not None and (entry := self.entry) is not None:
            group.on_move(entry)

    # -- actions --

    def action_close(self) -> None:
        self.dismiss()

    @property
    def tabs_on_top(self) -> bool:
        return self.pref("tabs", "top") == "top"

    def set_tabs(self, on: bool) -> None:
        """Put the cursor on the tab row (`on`), or back on the settings."""
        self.on_tabs = on
        self.set_class(on, "-on-tabs")
        self.show_keys()

    def at_edge(self, direction: str) -> bool:
        """Whether ↑ or ↓ (`direction`) would go past the group's first or
        last row of settings or lines."""
        index, count = self.selected[self.group.id], self.count()
        step = 1 if direction == "down" else -1
        if count == 0:
            return True
        if isinstance(self.group, Listing):
            start = index if step > 0 and self.group.id in self.lost else index + step
            return self._pickable(start, step) is None
        if self.view == "list":
            return not 0 <= index + step < count
        cols = self.cols
        return index < cols if step < 0 else index // cols == (count - 1) // cols

    def _at_right(self, index: int, count: int) -> bool:
        """Whether → has nothing to do on setting `index`: in a Listing, or
        on a row's last tile; in a list, ←→ change the value."""
        if isinstance(self.group, Listing):
            return True
        if self.view == "list":
            return False
        return count == 0 or (index + 1) % self.cols == 0 or index + 1 >= count

    def beyond(self, direction: str) -> None:
        """↑ or ↓ past the settings and the tab row, or → past them while
        something is beside them: nothing here, for a subclass with more
        under or beside the settings to go there."""

    def action_move(self, direction: str) -> None:
        # The tab row sits above the settings, or below them: ↑ from the
        # first row, or ↓ from the last, goes to it, and there ←→ switch group.
        toward_tabs = "up" if self.tabs_on_top else "down"
        if self.on_tabs:
            if direction in ("left", "right"):
                self.select_group((self.group_index + (1 if direction == "right" else -1)) % len(self.groups))
            elif direction == toward_tabs:
                self.beyond(direction)
            else:
                self.set_tabs(False)
            return
        if direction in ("up", "down") and self.at_edge(direction):
            if direction == toward_tabs:
                self.set_tabs(True)
            else:
                self.beyond(direction)
            return
        index, count = self.selected[self.group.id], self.count()
        # Side by side, → where it has nothing else to do crosses to what's
        # beside the settings: in a Listing, and from a row's last tile.
        if direction == "right" and self.is_beside and self._at_right(index, count):
            self.beyond("right")
            return
        if isinstance(self.group, Listing):
            self._touched = time.monotonic()
            step = 1 if direction == "down" else -1
            # From a line that went, ↓ goes to the line now in its place.
            start = index if step > 0 and self.group.id in self.lost else index + step
            if direction in ("up", "down") and (to := self._pickable(start, step)) is not None:
                self.select(to)
                self._moved()
            return
        if self.view == "list":
            if direction in ("left", "right"):
                self.action_change(1 if direction == "right" else -1)
                return
            self.select(index + (1 if direction == "down" else -1))
            return
        cols = self.cols
        if direction == "left" and index % cols:
            index -= 1
        elif direction == "right" and (index + 1) % cols and index + 1 < count:
            index += 1
        elif direction == "up" and index >= cols:
            index -= cols
        elif direction == "down" and index // cols < (count - 1) // cols:
            index = min(index + cols, count - 1)
        self.select(index)

    def action_change(self, delta: int) -> None:
        if self.on_tabs:
            if delta > 0:
                self.set_tabs(False)
            return
        group = self.group
        if isinstance(group, Listing):
            self._touched = time.monotonic()
            self._asked.pop(group.id, None)  # your pick is the later
            if delta > 0 and (entry := self.entry) is not None and group.on_pick is not None:
                group.on_pick(entry)
            return
        setting = group.settings[self.selected[group.id]]
        try:
            group.change(setting, delta)
        except (StoreError, OSError) as e:
            self.show_help(f"Not saved: {e}", error=True)
            return
        self.render_item(self.items()[self.selected[group.id]])
        self.show_help(f"Saved. {group.where}")
        if group.store is self.prefs and setting.key[0] in PANEL_KEYS:
            if setting.key[0] == "tabs":
                self.run_worker(self.build_panel(), exclusive=True)
            else:
                self.size_panel()

    async def action_next_group(self, delta: int) -> None:
        await self.action_select_group((self.group_index + delta) % len(self.groups))

    async def action_select_group(self, index: int) -> None:
        if 0 <= index < len(self.groups) and index != self.group_index:
            self.group_index = index
            await self.show_group()

    def select_group(self, index: int) -> None:
        self.run_worker(self.action_select_group(index), exclusive=True)

    async def action_toggle_view(self) -> None:
        if isinstance(self.group, Listing):
            return  # always a list
        new = "list" if self.view == "tiles" else "tiles"
        try:
            self.prefs.set(("views", self.group.id), new, "tiles")
        except (StoreError, OSError) as e:
            self.show_help(f"Not saved: {e}", error=True)
            return
        await self.show_group()

    def add_group(self, group: Group | Listing, index: int = 0, show: bool = False) -> None:
        """Add a tab for `group` at `index`, such as a Listing that came
        after the panel opened; the group shown stays, unless `show`."""
        index = max(0, min(index, len(self.groups)))
        self.groups.insert(index, group)
        self.selected.setdefault(group.id, _start(group))
        if show or index <= self.group_index:
            self.group_index = index if show else self.group_index + 1
        self.run_worker(self.build_panel(), exclusive=True)

    def show_entries(self, listing: str, entries: list[Entry]) -> None:
        """Give the Listing with the id `listing` new lines, and show them if
        it's shown, in place: the rows it has are redrawn, and only those
        that come or go are mounted or removed. The selected line stays
        selected, by its `id`, at the same row on screen; if it has gone,
        nothing is selected until you move.

        While the Listing is held (a key, click, scroll or mouse move in it
        under `HOLD_SECONDS` ago, or the mouse resting over it, under
        `HOVER_SECONDS` since its last event there), lines that differ
        only in their text show at once, and lines that come, go or move
        wait, the latest kept, until the hold ends."""
        group = next((g for g in self.groups if isinstance(g, Listing) and g.id == listing), None)
        if group is None:
            return
        self.held.pop(listing, None)
        shown = self.group is group and self.is_mounted
        if shown and _shape(entries) != _shape(group.entries) and self.holding():
            self.held[listing] = entries
            self._watch_hold()
            return
        self._show_entries(group, entries, shown)

    def holding(self) -> bool:
        """Whether the Listing shown is held: lines that would move wait."""
        now = time.monotonic()
        if now - self._touched < self.HOLD_SECONDS:
            return True
        if now - self._moused < self.HOVER_SECONDS:
            body = self.query("#body")
            return bool(body) and body.first().is_mouse_over
        return False

    def _in_use(self) -> bool:
        """Whether a key, click, scroll or mouse move was in the Listing
        shown just now: a mouse only resting over it isn't use."""
        return time.monotonic() - max(self._touched, self._moused) < self.HOLD_SECONDS

    def _watch_hold(self) -> None:
        if self._hold_timer is None:
            self._hold_timer = self.set_interval(self.HOLD_CHECK, self._release)

    def _release(self) -> None:
        """The timer while updates are held or a select_entry waits: once
        you've stopped, the cursor goes there, and once the hold ends, the
        lines show."""
        if self._asked and not self._in_use():
            asked, self._asked = self._asked, {}
            for listing, (id, then) in asked.items():
                self.select_entry(listing, id, then)
        if self.held and not (self.holding() and self.held.keys() <= {self.group.id}):
            held, self.held = self.held, {}
            for listing, entries in held.items():
                self.show_entries(listing, entries)
        if not self.held and not self._asked and self._hold_timer is not None:
            self._hold_timer.stop()
            self._hold_timer = None

    def _show_entries(self, group: Listing, entries: list[Entry], shown: bool) -> None:
        listing = group.id
        old = self.entry if self.group is group else None
        was = self.selected[listing]
        group.entries = entries
        at = next((i for i, e in enumerate(entries) if old is not None and old.id and e.id == old.id), None)
        if at is not None:
            self.selected[listing] = at
        else:
            self.selected[listing] = min(was, max(0, len(entries) - 1))
            if old is not None:
                self.lost.add(listing)
        if not shown:
            return
        items = self.items()
        if not entries or not items or not items[0].has_class("-entry"):
            self.run_worker(self.show_group(), exclusive=True)
            return
        body = self.query_one("#body", VerticalScroll)
        scroll = body.scroll_y
        for item in items[len(entries):]:
            item.add_class("-gone")
            item.display = False
            item.remove()
        new = [Item(i, "row -entry") for i in range(len(items), len(entries))]
        if new:
            body.mount_all(new)
        for item in self.items():
            self.render_item(item)
        self._fit_body()
        if listing in self.lost:
            for item in self.items():
                item.remove_class("-selected")
            self.show_help()
            return
        self.select(self.selected[listing], scroll=False)
        if at is not None and at != was:
            # The selected line keeps its row on screen: the lines scroll by
            # as many rows as it moved, once they are laid out.
            self.call_after_refresh(self._keep_row, scroll + at - was)

    def _keep_row(self, y: float) -> None:
        body = self.query_one("#body", VerticalScroll)
        body.scroll_to(y=y, animate=False)
        items = self.items()
        if (at := self.selected[self.group.id]) < len(items):
            body.scroll_to_widget(items[at], animate=False)

    def on_mouse_move(self, event: events.MouseMove) -> None:
        self._mouse_in_listing(event)

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        self._mouse_in_listing(event, touch=True)

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        self._mouse_in_listing(event, touch=True)

    def _mouse_in_listing(self, event: events.MouseEvent, touch: bool = False) -> None:
        """A mouse event over a Listing's lines: it holds them (holding)."""
        if not isinstance(self.group, Listing) or event.widget is None:
            return
        body = self.query("#body")
        if body and body.first() in event.widget.ancestors_with_self:
            self._moused = time.monotonic()
            if touch:
                self._touched = self._moused

    def on_unmount(self) -> None:
        # The panel closed while a select_entry waited: you didn't move since,
        # so it's where the cursor is to be when it opens again.
        asked, self._asked = self._asked, {}
        for _, then in asked.values():
            if then is not None:
                then()

    def select_entry(self, listing: str, id: str, then: Callable[[], None] | None = None) -> bool:
        """Put the cursor of the Listing with the id `listing` on its line
        with `id`, unless it's on one already, and in view, without telling
        `on_move`; False if it has no such line.

        While you use the Listing (a key, click, scroll or mouse move in it
        under `HOLD_SECONDS` ago) it waits until you stop, and a move or a
        pick of yours meanwhile drops it. `then` is called once the cursor is
        there, or the panel closes while it waits; not if it's dropped. Lines an update holds back show
        first, the mouse only resting there or not: the line may be one of
        them."""
        group = next((g for g in self.groups if isinstance(g, Listing) and g.id == listing), None)
        if group is None or not id:
            return False
        if not any(e.id == id and not e.separator for e in self.held.get(listing, group.entries)):
            return False
        shown = self.group is group and self.is_mounted
        if shown and self._in_use():
            self._asked[listing] = id, then
            self._watch_hold()
            return True
        self._asked.pop(listing, None)
        if (held := self.held.pop(listing, None)) is not None:
            self._show_entries(group, held, shown)
        lines = [i for i, e in enumerate(group.entries) if e.id == id and not e.separator]
        at = self.selected[listing]
        if at not in lines or listing in self.lost:
            at = lines[0]
        if shown and len(self.items()) == len(group.entries):
            self.select(at)
            self.call_after_refresh(self._show_selected, listing)  # a row just come isn't laid out yet
        else:
            self.selected[listing] = at
            self.lost.discard(listing)
        if then is not None:
            then()
        return True

    def _show_selected(self, listing: str) -> None:
        items = self.items()
        if self.group.id == listing and listing not in self.lost and (at := self.selected[listing]) < len(items):
            self.query_one("#body", VerticalScroll).scroll_to_widget(items[at], animate=False)
