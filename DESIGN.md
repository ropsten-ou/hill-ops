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

**2026-11-07 · Live checks run as scenarios on a test bed.** An item
used to wait in `doing` until Pierre restarted palace and tried the fix
by hand. `tests/bed.py` now starts real palace inside real hill-ops in
a pseudo-terminal, on a fixture `~/projects` under a temp HOME, sends
keys and reads panes and files back. The fixture uses git repos with
local bare origins and the real `new-item` and `sync`, so filing runs
the path it runs for real, with no network and no real configs. The
strip's Claude is the stand-in agent, because what's being tested is
hill-ops and not Claude's answers. A passing scenario counts as an
item's live check once the running palace has restarted since the fix
(desk item 142). Anything that goes through the terminal emulator,
tmux config or clipboard is still checked by hand (work item 043).

**2026-11-07 · Claude's raw replies are kept, and a dropped offer says
why.** Work offers from the strip stopped filing on 2026-11-05 with
nothing to show why: Ret read "ask", the strip's agent keeps no session,
and the event log keeps no question. hill-ops now keeps Claude's last 50
raw replies, with your question, in a private file in the state folder,
apart from the event log, which Claude reads. An offer it can't take says
why under the answer and logs `offer.dropped` with its kind. And up to
two lines may follow the JSON object: the prompt asks Claude to say what
Ret does, and a line saying it after the object lost the offer, the
likely cause, still to be seen in a kept reply (work item 042).

**2026-11-12 · The focus leaves a trace in the event log.** The focus
jumped from Claude's pane after a selection in palace, and nothing said
what moved it: the event log had no focus events. Now each move is a
line: `focus` when tmux reports a new active pane (in the control mode
the strip already follows, rather than a tmux hook that would start a
process per move), `focus.select` for the strip's own moves, with why,
`focus.hidden` when the layout hides the pane that has it, and
`focus.take` for each program's `take_focus()`, written by hill-client
itself to the log the strip names in `@hill-events` while the log is on.
Each carries milliseconds on the clock tmux's `@hill-mouse-at` uses,
since `time` is in seconds and the moves come within a second. The trace
stays, so the next jump can be read without new code; Claude in the strip
doesn't read it, to keep its 400 events for what you did (hill work/125).

**2026-11-12 · The strip's own moves of the focus count as moves.** The
trace showed the preview, 0.7 s behind, take the focus back from the
panel with a move made 12 ms before the panel took it: the panel's
select-pane left `@hill-mouse-at` at the last mouse move, so the late
move looked newer. Every select-pane the strip or the layout makes now
sets `@hill-mouse-at` to now in the same tmux call; the panel's own
hover takes the focus as hill-client's take_focus() does, only if no
newer move took it, stamped with the move's own time, since the strip
lags while it arranges panes. A click and an app's own select-pane still
don't stamp; tmux's click binding has no clock in ms (hill work/125).

**2026-11-15 · One pane at a time below a width, with tabs in the strip.**
On a phone held upright, 45-60 columns, three columns leave the app about
12. Below Layout → One pane below, one pane shows at the full width and
tabs move between them. The tabs are hints at the start of the strip's
line, not tmux's status line (off in hill-ops): the strip already stays
under whatever shows and follows the focus, and it can sit in only one
window. The tab shown takes the app's place by a swap, so the app's pane
stays the anchor the side-by-side layout joins to, and the strip is never
alone in the window. The tabs take taps and the app's own keys
(`tab.select`), not keys of the strip's: its line never has the focus.
Chosen over a browser app, since tmux runs on Termux, where an extra-keys
row gives Esc, Alt and Ctrl (Pierre, hill work/127; work/047).

**2026-11-15 · No panel at start one pane at a time.** Hill → Open at start
opened the panel over the strip's line as hill-ops started, and one pane at
a time it takes all but the app's few rows: on a phone the tabs were hidden
until Esc. It no longer opens at start there; the Overview's tab opens it
(Pierre, work/047). Tab and Shift-Tab to step between the tabs, built
too, were left out: at one row a click on the strip never selects it
(tmux.conf's MouseDown1Pane), so the line never has the focus to take
them; keys for the tabs are the app's own, through `tab.select`.

**2026-11-15 · The app never runs without its strip.** Termux started
hill-ops at 129x2, tmux refused to split off the strip in two rows, and
palace ran alone, with no keys, panel or tabs. The detached session now
starts at 20x10 at least, which attaching resizes to the terminal anyway,
and a strip tmux won't make stops hill-ops with tmux's reason rather than
leaving the app on its own: without the strip nothing in hill-ops works,
and the app alone looks as though it does (work/049).

**2026-11-16 · One pane at a time, the panel takes the lower half.** It took
all but the app's few rows, so the Overview read as a page of its own and
picking from it meant switching between the two. On the phone Pierre asked
for the lower half, the app keeping the top, to switch less; at least 9
rows still, as side by side (work/047).

**2026-11-16 · ssh from the phone, not mosh.** Over mosh no tap reached
hill-ops from Termux: mosh 1.4 sends only the last mouse mode tmux asked
for, any-motion (1003), and Termux takes only 1000 and 1002. Asking for
less than 1003 under mosh would take hover from every pane, and writing
1002 to the client behind tmux's back is fragile; ssh works and needs
nothing built. The root is Termux's, which could treat 1003 as 1002,
worth taking upstream if mosh's roaming comes to matter (Pierre,
work/050).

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
