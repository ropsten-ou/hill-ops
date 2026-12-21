# The strip

Part of hill-ops's [README](../README.md).

The strip sits under the app, or under the panes it runs beside it: a
border row, then one line with the keys for the whole app of the app in
the pane with the focus (keys for one of its panes stay in the app, next
to that pane). Clicking a hint runs it in that app. With no app on the
channel, the strip offers hill-ops's own settings. Whatever the strip holds,
Esc, or a click back in a pane, shrinks it and gives the focus back to the
pane that had it, but the panel, which stays until Esc. Switching to
another window leaves the strip as it is.

While one pane shows at a time, on a narrow window such as a phone's, the
line starts with the tabs that move between the panes (see One pane at a
time in [Panes beside the app](panes.md#one-pane-at-a-time)); the app's keys
drop off its end before they do.

The strip's line ends with the time, so an app that fills the screen
doesn't hide it. Hill → Clock writes it in the locale's format (the
default), 12-hour, 24-hour, or turns it off; it changes on the minute. On a
narrow strip it goes before any of the app's keys does. The locale's format
is LC_TIME's: on macOS every locale writes the time 24-hour, whatever the
system's setting, so 12-hour is there for that.

**The panel** holds the settings on the left, and Claude on the right,
with its line for the app's commands and for Claude; both take the panel's
full height, so a long answer has room. Claude's side lines up under the
Claude pane, when the app runs one beside it (see Panes beside the app),
and follows it as its width changes; without one it takes half the panel.
Dragging the border between the sides gives Claude a share of the panel
of its own instead, snapped to 5% and kept as Layout → Claude's side,
which no longer follows the Claude pane; setting it back to aligned does.
Under 100 columns, Claude goes under the settings, across. It opens as hill-ops starts, once the app has said
hello (or after a few seconds, for an app that never does), but not while
one pane shows at a time, where it would cover the tabs; on its overview
or its first group, and the app keeps the focus: the panel is there to
read, and takes the focus as it does when you go back to it (below). An
overview that comes after it opened is its first tab, and shown, until the
panel has had the focus. Hill → Open at start off keeps the strip to its
one line until the panel is asked for. Opening the
settings, from the app or with a click, or the app's key for Claude, grows
the strip to the panel height (Layout → Panel height: a quarter, a third or
half of the window, at least 9 rows) and gives it the focus. The app gets
fewer rows and redraws, so a change shows as you make it. The settings open
on the group the app asked for, under a tab for each of every known app's
groups (the running app's first) and hill-ops's own, Layout and Hill (Hill →
Group tabs can put the tabs below them instead), with the selected setting's description right
under them, or at the top of Claude's side when that is beside them, with
room for all of it (hill work/182), each of its parts starting a row there (hill work/185). An app that sends an overview (see The channel) has it as the
panel's first tab, before the settings, and the panel opens on it unless
the app asks for a group: lines to pick from, such as palace's work items
that wait on you, kept current while the panel is open. ↑ from the first
row of settings or lines puts the cursor on the tabs (↓ from the last, with
the tabs below), where ←→ switch tab, and ↓ or Ret go back. In the
overview, ↑↓ move, and Ret,
or a click on the selected line, picks it: the app hears which, and the
panel stays open. A pick is all the app hears of a move: the cursor is
the panel's own, moving it tells the app nothing, and the app's selection
doesn't move it; the panel opens again where you left it (hill work/142).
An app may ask for a line (`overview.select`), as palace does once a
session has ended: the cursor goes there, waiting until 3 seconds after
your last key, click, scroll or mouse move in the overview, and not at all
if you moved or picked meanwhile (hill work/193).
A command sent from the line or the key tree carries the line the cursor
was last moved to, while it's still there, so the app can ask before
acting on its own selection (`command`'s `overview`, hill work/164). An
update to the overview redraws it in place, its selected line at the same
row; if that line went, nothing is selected until you move. While a key,
click, scroll or the mouse is in the overview, lines that would come, go
or move wait until you stop (3 seconds after the last key, click or
scroll, or 15 after the mouse's last move over it), and a click picks the
line it was pressed on. Claude's side ends with its tip line, which always has a
tip (see Claude in the strip), or says why not, such as a problem: a tip
keeps one row, cut to fit, and what the line says instead takes the rows
it needs, up to three, the third cut beyond them (work/060). Then the line for search, commands and
Claude: what you type after `:` is a command, and anything else searches,
then goes to Claude.
Your question and Claude's answer show above the tip.

The panel opens with the focus on the settings, or, from the app's key for
Claude, on the line to ask. ↓ from the last row of settings goes to the
line (through the tabs, when they're below), ↑ back, and a click on either
does too; beside the settings, → from a row's last tile, or in the
overview, goes to the line, and ← at its start back. On the line, Ret (Return)
asks what you typed, and Claude's answer shows as it comes; when what
Claude said last offers something, Ret on an empty line takes it, as does
a click on Ret's hint under the panel. A click on
the tip, or Alt-c, asks for another; a click on its offer (✓) takes it. A
click on a hint runs it only when the button went down on that hint too, so
a drag that selects text and ends on ✓ or on Ret's hint takes nothing.
PgUp and PgDn scroll a long answer. Alt-w copies all that's been said, your
questions and Claude's answers, with what has scrolled off, each after its
mark; the panel says it copied it. Text you select with the mouse in the
panel, such as Claude's answer (its words, not the marks), goes to the
clipboard as you let go of the button, as in palace's panes and in a pane whose program doesn't use the
mouse, such as a shell. It goes two ways: to the terminal as OSC 52, which
tmux passes on (`set-clipboard on`) and which reaches it over ssh too, and
to the system's clipboard command, which tmux copies with (`copy-command`:
pbcopy on macOS, wl-copy, xclip or xsel on Linux's desktop), for a
terminal that ignores OSC 52, such as Konsole or GNOME Terminal. The panel stays open while you go back
to the app: the app's key for the settings, for Claude or for its command
line gives it the focus again, as does moving the mouse over it, and the
help or a question open over it and go back to it. When the panel gets the
focus back, its line has it, so you can type a question at once, unless
you chose the settings since it last had it (the app's key for the
settings, ↑ from the line, or a click on a setting). A click anywhere on
Claude's side gives its line the focus too, such as after a pick in the
overview; a drag there selects text and a press on its scrollbar
scrolls, and both leave the focus where it was. While the strip has the focus,
the panel and the help are lighter, and their keys lit, as palace's pane
with the focus is. A problem, such as a profile that can't be read, shows
in the strip for a while.

**Search** is typing words on the panel's line. What holds them all, in
any order, shows above the line, in the place of Claude's answer: every
setting of every app hill-ops knows and of hill-ops itself, and every command, key
and help section of the apps, each with its app, what it is and what it
does. The app on the strip comes first, then what's named so before what
only says so. An app that isn't running is searched as it last said hello:
hill-ops keeps each app's hello in `~/.local/state/hill/apps/`. ↓ or Tab picks
the first match and ↑↓ another; Ret takes it: a setting shows selected in
its tab, a command of the app on the strip is typed on the line for you to
finish, a key on the strip runs as a click would, and a key or a section of
the help opens the help there. Ret with none picked asks Claude, so
searching and asking are one gesture: the matches are what's known, Claude
what isn't. As in Helix, nothing is documented twice: what's found is what
the apps declare.

**Help** grows the strip the same way, with a tab per section: the app's
keys, pane by pane, then its commands, then the strip's own keys. It opens
on the section the app asked for, such as the pane that had focus.

**The command line** is the panel's line, with `:` typed. Typing `:` on
the line lists the app's commands above it, in the place of Claude's
answer, narrowed as you type: Tab completes the highlighted one (and,
after a command's name, its argument's choices), ↑↓ pick one, and Ret sends
the line, without its `:`, to the app, which runs it. The app's key for its
command line (`:` in palace) opens the panel that way, or, if it's open,
types `:` on its line. A panel opened so keeps the focus, as the help
does, and closes once the command has run, or with a click in the app,
unless you asked Claude something meanwhile; one that was open stays,
saying what ran.

Three commands are hill-ops's own, after the app's, as Helix's are: `:set
SETTING VALUE` changes a setting, `:toggle SETTING` changes it to its
next value, round to the first, and `:close` ends the conversation with
Claude (see Claude in the strip). A setting is named by its group's id and
its key, by dots (`:set list.notes.sort modified`); a value as the panel
shows it or as JSON (`true`, `4`). Tab completes the setting, then its
value. The setting shows selected in the panel, and the line says what it
is now.

**The key tree** is the app's commands reached by short sequences of
keys, from a menu that shows the key for each entry, so reading the menu
is pressing the fast way's keys (after ExNovo, and Emacs's which-key). The
app declares the tree in its hello and opens it with a key of its own
(Space in palace's list); the strip grows, takes the focus and shows the
top level's entries in columns, each with its key, a group marked `+`,
and above them the app and the keys pressed so far (`Space t`). A key
goes down a group, or picks a command, which goes to the app as one
entered on the command line does, and the strip closes. Backspace goes up
a level, Esc closes, and a click on an entry is its key. An app-wide key
whose action is `hill.tree` names the key that opens the tree: the
sequences start with it, a click on its hint opens the tree, and the
command line's list and the help's Commands tab show each command's
sequence beside it (`Space t …` where a command is reached by several,
such as one for each of its choices). The tree's leaves must name the
app's commands and keys must not repeat at a level: what doesn't is left
out, and the strip says what was wrong. An app with no tree has none, so
micro's keys are as they were.

**A question** from the app, such as a new note's title, takes the strip's
line: Ret answers it, Esc cancels. When the strip is busy, what an app asks
for waits its turn.

**A tip from Claude** shows on the strip's line for a minute, and never
takes the focus from the app; the app's key for Claude, or a click, opens
the panel, with the tip on its tip line.

**When the strip crashes**, it comes back: an exception in the strip
used to close its pane and the channel with it, the app running on alone
until hill-ops restarted. Now the strip writes the traceback to a file of
its own in `crashes/` in the state folder (`~/.local/state/hill`, or
`$HILL_STATE_HOME`), which only you can read and which goes after 30 days
with the event logs, adds a `crash` line naming it to the event log, and
starts again; the app's hill-client connects again and says hello, as
after any drop. The panes beside the app keep running, and the strip that
comes back still knows them, where they go and which shows, and gives them
back to the app at its hello: the window stays as it was. The file is written even with the event log off. Three
crashes in a row, each within ten seconds of starting, and the strip
gives up, as before, its last `crash` line saying `gave_up` (work/054).
To read the newest:

```sh
cat "$(ls -t ~/.local/state/hill/crashes/*.txt | head -1)"
```
