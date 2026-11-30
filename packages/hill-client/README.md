# hill-client

Join hill-ops's channel from a Python app. hill-ops runs an app above a strip for its
settings, help, command line and questions; over the channel the app says
hello, asks for any of those, hears back what happened there, and reports
its errors for hill-ops's event log.

```python
from hill_client import Client

client = Client.from_env("palace", profile="/path/to/hill.toml",
                         keys=[(",", "settings", "app.settings")],
                         commands=[("new", "[TITLE]", "write a new note")],
                         help=[("List", [("n", "a new note")])],
                         docs="/path/to/README.md",
                         tree=[("s", "scripts", [("s", "sync", "sync")]), ("w", "work", "work")])
if client is not None:                       # None outside hill-ops
    client.on("settings.changed", apply)     # apply({"group", "key", "value"})
    client.on("run", lambda p: run_action(p["action"]))
    client.on("command", lambda p: run_command(p["line"]))
    client.on("answer", lambda p: answered(p["id"], p["value"]))
    asyncio.create_task(client.run())        # stays connected until closed
    client.send("settings.open", group="list")
    client.send("tree.open")                  # the key tree, in the strip
    client.send("ask", id=1, question="New note title", value="")
    client.send("error", what="push failed")  # your words, never a title or a path
    client.send("panes", view={"name": "preview", "argv": ["palace", "_preview"]}, claude=None)
```

- **Messages** are JSON-RPC notifications, one per line; `line(method,
  **params)` makes one. The channel's path is in `$HILL_SOCKET` (`SOCKET`
  names the variable), which every program started inside hill-ops inherits.
- **RELAYED** names `$HILL_RELAYED`, which hill-ops's relay sets for the
  program it runs, to `$TMUX` and `$TMUX_PANE`. The relay asks for the focus
  as it reads each mouse move, so `Hover.take_focus` doesn't ask again
  there; inherited by a program in another pane or another tmux, it doesn't
  match.
- **Client(path, app, profile=None, keys=(), commands=(), help=(),
  docs=None, tree=(), version=None, tabs=None)** says hello once connected (`connected` says whether it is),
  and again after reconnecting if the strip restarts. Hello carries the
  app's name, its settings profile, its app-wide keys as `(key, label,
  action)`, its commands as `(name, args, what it does[, choices])`, its
  help as `(title, [(key, what it does), ...])` sections, and `docs`, the
  path to its README, which Claude reads in the strip, with the text files it links
  in its folder, to answer questions
  about the app; its key tree, nodes `(key, label, line)` for a
  command, `line` being what the strip sends back in `command`, or `(key,
  label, [nodes...])` for a group (see The key tree in hill-ops's README); and
  the tmux pane it runs in, from `$TMUX_PANE`, so the
  strip shows its keys while that pane has the focus; and `version`, when
  given, such as a `git describe` of its checkout, which hill-ops's event
  log keeps in `hello`, so a count can be split where the app changed;
  and `tabs`, when given, what to call its tabs while hill-ops shows one
  pane at a time, as `{app, view, claude}` (palace's `Notes`, `Preview`,
  `Claude`), else the strip names them.
  `Client.from_env(...)`
  gives one for `$HILL_SOCKET`, or None outside hill-ops. The messages
  themselves are listed in hill-ops's README.
- **send(method, **params)** never waits: what's sent while not connected
  goes out after the next hello.
- **on(method, handler)** calls `handler(params)` for each message of that
  kind from hill-ops; a handler may be async.
- **on_hello(handler)** calls `handler()` each time the client says hello:
  once connected, and again after each reconnect, after what waited has
  gone out. hill-ops starts a fresh peer at each hello, knowing nothing the
  app sent before, so this is where an app sends again what that peer
  should hold, such as palace's overview (hill work/128); a handler may be
  async.
- **run()** keeps the client connected until **close()**.
- **connect(path, wait=5.0, limit=2\*\*16)** opens the channel, retrying every
  50 ms while hill-ops's strip starts, for apps that handle the stream
  themselves. `limit` is the longest line its reader takes, asyncio's
  default: past it, `readline()` raises ValueError. A program that's sent
  whole notes, as palace's preview is, passes a larger one.
- **take_focus(pane=None, when=None)** gives the focus in hill-ops's window
  to the tmux pane the program runs in (`$TMUX_PANE`), or to `pane`, as a
  click on it would: for focus that follows the mouse, call it when the
  mouse moves over the program while it doesn't have the focus. It never
  takes the focus from hill-ops's strip while the strip keeps it, for the
  help, the command line or a question, which close when it goes: a click
  or Esc gives it back. The panel lets it go, and stays open. `when` is
  the `time.monotonic()` of the move it's for, now if not given. In a
  Textual app, that's the `time` of the move the App reads, in its
  `on_event` while `is_forwarded` is False: the copy `on_mouse_move` gets
  is stamped as it's made, once the app gets to it. tmux keeps when the move that took the focus last was
  made (`@hill-mouse-at`; hill-ops's strip sets it too, to now, when it moves the focus itself), and an older move doesn't take it: the mouse
  had gone on elsewhere by then. So a program busy drawing, which handles
  the moves made as the mouse crossed it once the mouse has left, never
  takes the focus back. It returns whether the pane has the focus now, and
  False outside tmux. It needs no channel, so programs an app runs beside
  it can use it too. While hill-ops's event log is on, each call adds a
  `focus.take` line to it (the strip names the log in the tmux option
  `@hill-events`): the pane and its size, whether `when` was given, the
  move's age in ms and whether the focus was `granted`, `refused` (the
  strip keeps it) or `beaten` (a newer move took it), so a jump of the
  focus can be traced to who asked. `Hover.take_focus` adds where the
  mouse was in the pane, as `moved` last saw it: a move at the pane's
  edge may be a brush on the way past. It never makes the file.
- **Hover()** makes that lazy, as palace's panes and hill-ops's panel are:
  where the focus left from under the mouse, by a key say, a nudge doesn't
  take it back, so a hand brushing the mouse while you type never sends
  your keys elsewhere. Call **moved(at, part, focused)** for each move of
  the mouse, with where it is as `(x, y)`, the part of the program it's
  over (a pane, or a part of one; None for nothing that takes the focus)
  and whether that part has the focus: it says whether the part should
  take it now. Call **left(part)** when the focus leaves a part.
  **take_focus(when=None)** asks hill-ops for the focus with `take_focus()`,
  for the move made at `when`, and after a no doesn't ask again for
  `Hover.RETRY` seconds (0.25); not after a no for a move older than the
  one that took the focus elsewhere, when **beaten** is True, since the
  next move may be newer. The mouse must move more than `Hover.NUDGE` (2
  columns or 1 row) from where it rested. Behind hill-ops's relay
  (`RELAYED`) it doesn't ask and says no: the relay asked as it read the
  move, and an ask stamped once the program got to it, later while the
  program is busy, could beat a move made after it into another pane and
  take the focus back from there (hill work/125).

```python
hover = Hover()

async def on_event(event):                   # in a Textual app
    if isinstance(event, events.MouseMove) and not event.is_forwarded:
        made = event.time                    # as the move was read
    ...

def on_mouse_move(event):
    if hover.moved(event.screen_offset, part_under(event), has_focus) and hover.take_focus(made):
        give_focus(part_under(event))
```

- **copy(text)** puts `text` in the system clipboard with the command
  hill-ops's tmux copies with (its `copy-command`: pbcopy on macOS,
  wl-copy, xclip or xsel on Linux's desktop), and returns whether it ran:
  False outside tmux, or where there is no such command, such as over
  ssh. Call it as well as writing OSC 52 (Textual's `copy_to_clipboard`),
  which reaches a terminal over ssh but not one that ignores it, such as
  Konsole or GNOME Terminal. It needs no channel either.
