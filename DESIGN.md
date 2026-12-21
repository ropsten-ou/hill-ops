# Design

Why hill-ops is built the way it is. What it does is in the [README](README.md).

The idea: split what helps you use an app (settings, key hints, help, a
command line) from the app's main work, as nano and micro keep their key
menu and command bar at the bottom, and give it a place of its own: a strip
under the app, where Claude nudges and teaches while the work stays above.

## Principles

- **The app stays the app.** hill runs apps as they are, each in a terminal
  of its own, and never draws over them; when the strip grows, the app gets
  fewer rows and redraws.
- **Programs own their settings.** An app describes its settings in a
  profile; hill writes values straight into the program's own config file
  and tells the app, which applies them.
- **Keys by scope.** Keys for one pane stay in the app, next to what they
  act on; keys for the whole app, settings, help and the command line live
  in hill's strip.
- **A thin strip that zooms.** The strip is always there but small, and
  grows only while it's in use.
- **A small channel.** One JSON object per line over a local socket, whose
  path every program started inside hill inherits. An app that doesn't use
  it still runs, without the strip knowing what it does.
- **tmux underneath, out of sight.** hill runs its own tmux server with its
  own configuration; your tmux and `~/.tmux.conf` stay untouched.
- **Tips wait.** Claude's tips sit on the strip's line until you act on
  them or they go; nothing takes the focus from the app unless you ask.
- **Record events, not screens.** What hill keeps for Claude is what apps
  report and what the strip does for them (commands, settings changed, help
  opened, errors), never the text on screen or what you type.
- **Tests never touch real configs or your tmux.**
- **The docs change with the code.** A change updates the README that
  says what it does, in the same commit.

## Decisions

Oldest first; new ones go at the end. The older ones are in their own
files, so this one stays readable whole:

- [2026-09-30 to 2026-10-05](docs/decisions-2026-09-30-to-10-05.md): hill
  splits off palace's settings panel, tmux underneath, the strip, the
  event log, Claude in the strip, the panel, panes beside the app.
- [2026-10-06 to 2026-10-10](docs/decisions-2026-10-06-to-10-10.md): wrap
  becomes hill, themes and true colour, search, filing work items, the
  reference, the key tree, instances, PyPI names and the public repos.
- [2026-10-15 to 2026-10-27](docs/decisions-2026-10-15-to-10-27.md): the
  strip's Claude named hill-ops/strip, hidden panes keep their size, weekly
  public releases, filing through new-item, `:close`, handing a
  conversation over through its item, Claude's pane background.
- [2026-11-02 to 2026-11-05](docs/decisions-2026-11-02-to-11-05.md):
  projects made through new-project, copying never takes an offer, a click
  on Claude's side gives its line the focus, every document readable whole,
  Claude in the strip reads the docs a README links.
- [2026-11-07 to 2026-11-16](docs/decisions-2026-11-07-to-11-16.md): live
  checks as bed scenarios, Claude's raw replies kept, the focus in the event
  log, one pane at a time with tabs below a width, the app never without its
  strip, ssh from the phone rather than mosh.

**2026-11-17 · The overview tab is the app's, not one connection's.** The
tab's picks and cursor moves went to the connection that first sent the
overview, so after palace restarted with the panel open they went to a
closed writer and were dropped without a word. A pick now finds the app's
live connection when it happens, the last of that app to say hello, and the
strip says so if the app has gone. That also covers a pick in the moment
between the new hello and its first overview, which rebinding the tab when
an overview comes in would not (work/051).

**2026-11-18 · An app's version goes in its hello, and the log keeps it.**
palace's usability audit counts its keys over 30 days, and a change to a
screen would mix the counts from before it with those after; a session
started before the change still runs the old code. So `hello` takes an
optional `version`, a `git describe` or a package's version, and the log
writes it in the `hello` event, only when it reads as one (no space, no
slash), as the log promises never a title or a path (hill work/085).

**2026-11-19 · The overview's cursor is its own, and holds still while
you use it.** The panel's cursor and the app's selection followed each
other (2026-10-23, hill work/077): each move told the app, and palace
switched its list, preview and Claude's pane on every arrow key, while
each overview update took every row down and mounted it again, so a click
mid-update could land on another line. On a busy screen lines were hard
to pick and jumped. Now only a pick crosses: a move in the overview tells
the app nothing (`overview.cursor` and `overview.select` are gone), and
the panel opens where you left its cursor. A Listing's update redraws
the rows it has, keeps the selected line at its row on screen, selects
nothing when that line went, and, while a key, click, scroll or the
mouse is in it, holds back lines that come, go or move until you stop; a
click acts on the line it was pressed on. This rules out following the
app's selection in the overview (hill work/142).

**2026-11-19 · An item filed from the strip is credited in goes/, not in
the event log.** Taking Claude's offer to file is your input, and
replica credits an input by the item it made (hill work/129). The row
goes in `~/projects/goes/<host>.jsonl`, `{at, kind: "filed", item}`,
where palace writes its goes and status sets: that file is in git on both
machines and replica reads it by `kind`. The event log stays as it was,
an action's name and never what it acted on, so `work.filed` keeps the
project alone. A row that can't be written never stops the filing.

**2026-11-20 · The strip's process outlives a crash of the strip.** The
hub lives in the strip, so an exception in it (hill 142's TypeError on a
click in the Overview) closed the channel too, silently: palace ran on
with no Overview and no panes following it, and the traceback went with
the pane (work/054). `hill-ops _strip` now runs the Panel in a loop: on a
crash it writes the traceback to `crashes/` in the state folder, logs a
`crash` line with the exception's class and the file's name, never the
message, which can hold your text, and runs a new Panel; hill-client
already reconnects and says hello again, so the apps need no change.
The new Panel takes over the crashed one's Layout, kept in the same
process, since the panes beside the app still run: one that started from
nothing put the strip under the app alone and started a second preview
beside the one it forgot (the bed scenario's red), and killing the panes
it can't place would kill the Claude sessions in them. A
file, not the event log, holds the traceback, since Claude in the strip
reads the log and a traceback is for the session fixing it. Three quick
crashes in a row give up, so a Panel that can't start doesn't loop.


**2026-11-24 · One pre-commit gate, beside the export check it runs.** A
commit is refused while the tree it would make fails the weekly publish's
check, naming the lines and the override, `EXPORT_GATE=off git commit`
(work/055). Two commits went in over `tests/test_public_tree.py` red and
were found by a Monday's publish. hill built the gate first (hill work/151);
it moved here, as `export/pre-commit` and `export/gate.py`, and hill's
pre-commit became a head that runs it with hill's own exceptions (its
lock's paths into hill-ops, which the publish fixes over the network). One
copy, not one per repo: hill's fail-open fix would have had to be made in
each, and the copies drift. The gate judges with the checkout's check, not
the one being committed, as the publish does; a commit of `work/` alone
goes in while the tree is red; it fails open on its own faults, since the
publish keeps a check that fails closed. `tests/test_export_gate.py` holds
its rules, and a clone whose pre-commit isn't linked to it fails a test.

**2026-11-25 · The strip files through new-item in one commit.** Since
`~/projects/new-item` writes the item's README line and takes `--notes`,
the strip passes what it knows as notes: where
it was filed, the Goal and Done when its Claude drafted, the gist. It no
longer rewrites the item, commits it again, adds the README line or
pushes. Running `_list` after new-item had written the line twice
(work/056). new-item grows no `--goal` flag: its rule is that the Goal and
the plan are the item's own session's, and with a flag the filer would
write them. So the drafted Goal is a fact in the Notes, and new-item stays
the one placement rule for the line. The strip's Claude reads the Goals
of hill-ops's and the apps' items. Until an item's session writes its Goal,
it reads the drafted one from the Notes, so a fresh item is still
recognised as one that exists.
Where there is no new-item, hill-ops still writes the item and its line,
uncommitted, since nothing else does.

**2026-11-26 · Away is the window's, from tmux.** The event log says when
the terminal's window lost the focus and got it back (`away`, `back` with
how long), so a time measure can leave out the minutes nobody was there
(work/057; hill work/155 found half the focused time in stretches over five
minutes). tmux hears it from the terminal (focus-events), and its
`client-focus-out` and `client-focus-in` hooks set `@hill-away`, which the
strip's control client follows. Not palace's `AppBlur` nor the relay's
focus report: both also fire when the focus moves between panes inside
tmux, and each would cover only its own pane. With two clients attached,
the last one's report wins.

**2026-11-29 · A command carries the Overview's cursor; a move still
doesn't.** palace's `:go` gave its go to the list's item while the
Overview's cursor was on another (hill work/164, from the usability
audit's finding 2026-11-20-02), and a go claims and pushes. The strip
knows the line under the cursor, the app doesn't (work/142), so each
command from the line or the key tree carries it as `overview`, while
that line is still in the overview, and the app decides whether to ask.
A move alone still tells the app nothing, so palace doesn't follow the
cursor around; the line the panel opens on before any move isn't sent,
since nobody chose it.

**2026-12-01 · Claude's tips come when asked.** Hill → Claude's tips
defaulted to *always*: a tip on the strip's line two minutes into each
session, one served as the panel opened, one after the window changed
size. Over a month on both machines 143 were offered and 2 taken, no kind
twice, and each cost a call to Claude (hill-ops work/058, from hill's
audit). The default is now *only when asked*: Alt-c or a click on the
tip line. hill's hints already name a key when an action is taken the
long way, which is what most of the unasked tips offered. *Always* stays
a choice; a tip offered on a signal that one was wanted was weighed and
left, as it would copy hill's signal rules into hill-ops.

**2026-12-03 · Beside the settings, the description goes atop Claude's
side.** palace's Overview lines carry a help that says what the line is
and the item's next step, and the panel gave it three rows under the
lines: of the 77 open items across the projects on 2026-12-03, the help
of 41 is longer than three rows of a 105-column half (median about 345
characters), so it was cut. With Claude's side beside the settings (the
usual case: the home machine's window starts 308 columns wide), the side is the
panel's full height and mostly empty above the tip line, so the
description goes there, docked on its top row so it stays put whether
Claude has said anything, answered or found matches, and up to half its
height: whole, and where the eye goes for Claude (hill work/182, Pierre: "showing the help text from the
overview on top of hill-top claude"). It moves for every group, a
setting's help and its *Saved.* too, not the Overview alone, so the
description has one place in each layout and no second path to keep.
Under the settings nothing changes: it was already the row above Claude.

**2026-12-03 · hill-ops finds Claude's agent itself.** Claude in the
strip couldn't start from the phone's mosh (four times on the home machine,
2026-11-16): mosh-server runs `hill --new` from a bare PATH, without
`~/.local/bin` where npm put claude-agent-acp, and on the Mac the agent
is in nvm's bin, beside the node its `#!/usr/bin/env node` needs. hill-ops
looks where npm puts it when the PATH lacks it, and acp-client gives an
agent named by its path its own folder first on PATH, as hill's shim
finds uv. The launch setting PATH instead (mosh's server command, each
unit) or `$HILL_CLAUDE_AGENT` per machine would each be a second place to
keep in step, with each launcher and each node upgrade; one lookup in the
one program that needs it isn't (work/060).

**2026-12-03 · A description's parts are line breaks in its text.** A
line's help may hold line breaks: a row each beside Claude, run on under
the lines and for Claude. It may be spans, as a line's text is, read by
the same code, so an app can bold what to read first. Not a field per part in `overview`: the panel
would then know what an app's lines mean (hill's DESIGN, same day; hill
work/185).

**2026-12-07 · A problem on the tip line wraps, up to three rows.** The
not-found words (106 characters) were cut at every width tried, 61, 120
and 308 columns. Whatever the line says instead of a tip wraps, so every
long problem gains, with no rule for this one message; shorter words
pointing to the help would be a second place to keep in step. A tip keeps
one row and its offer. The wrap lives in the panel's own tip line, a
Keyline subclass, so keyline stays one row for palace (work/060).

**2026-12-15 · An app may ask for a line of its overview.** The cursor is
the panel's own since 2026-11-19, and stays so: no move in the app moves it.
But once a session ended, palace's list went to what's next and the
Overview's cursor stayed on the line just finished, or on none, so the next
pick was aimed by hand (Pierre: "when i exit a session in palace, the
overview should select the first session at the top"). `overview.select` is
back for that one use. It is a request, not a following: it waits while
you use the overview, and your own move or pick drops it. Having the panel
find the top line by itself was the other way; it would then know what an
app's lines mean (hill work/193).
