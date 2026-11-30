# Panes beside the app

Part of hill-ops's [README](../README.md).

An app can run programs of its own beside it, each in a pane: one in the
middle, the view (palace's preview), and one on the right, for Claude
(palace's Claude pane). The app then takes the left of the window, at its
full height, and the strip goes under the view and the Claude pane, so the
panel grows there and the app keeps its rows. palace's calendar, under its
list, stays where it is.

```
┌─────────┬──────────────┬───────────┐
│ app     │ view         │ Claude    │
│         │              │           │
│         ├──────────────┴───────────┤
│         │ strip                    │
└─────────┴──────────────────────────┘
```

The widths are hill-ops's Layout settings, each a share of the window's width:
Layout → App width (25% to start with) and Layout → Claude width (30%; off
hides the Claude pane, which keeps running); the view takes the rest. When
the window changes size, such as on another monitor, they apply again at
once, so the panes keep their shares. Dragging a border with the mouse
sets them too: once you let go, the width snaps to the nearest step (5% of
the window) and is kept, as if set in the panel. Dragging the top of the
open panel sets Layout → Panel height the same way, and the panel's
Claude, under the Claude pane, follows its width (see The strip). Each
instance keeps its own Layout (see Instances).

An app can run several programs for one place and show one at a time,
such as a Claude session for each of palace's work items. hill-ops knows them
by name: one of another name takes the place, and the one that was there
keeps running out of sight, at the size it had shown, so it never
rewraps its lines; asking for that name again brings it back as
it was. Asking for a name with another command line starts it again. The
app stops one with `panes.end`, out of sight or shown; one out of sight
that exits on its own is forgotten without a note.

An app can also run a program over its side panes until it exits, such as
palace's editor: it takes the view's and the Claude pane's place, and gets
the focus. They keep running out of sight, and come back as they were when
it exits; the app hears its exit status. It's told how wide the Claude pane
was (`$HILL_CLAUDE_COLUMNS`), so an editor can put a chat of its own there,
as micro-claude does.

The Claude pane, and a program over the side panes, have the theme's
background, the strip's, lighter while they have the focus, as the panel
is; they follow it when the theme changes. They are programs that leave
their background to the terminal, as Claude and micro's simple
colorscheme do. Claude, with its theme set to `auto` (palace's sessions
are), asks tmux for that background and is told when it changes, so it
takes a dark or a light theme with the app's, within about 2 seconds; it
starts with `COLORFGBG` saying which, for the moment before tmux answers.
An ansi theme leaves them the terminal's background.

## One pane at a time

Below a width, Layout → One pane below (100 columns to start with; off
never), such as Termux on a phone held upright, the panes don't show side
by side: one shows at a time, at the window's full width, with the strip
under it, and tabs at the start of the strip's line move between them.

```
┌──────────────────────┐
│ app, view or Claude  │
│                      │
├──────────────────────┤
│ Notes Overview …     │
└──────────────────────┘
```

There is a tab for the app, the view and the Claude pane (unless Layout →
Claude width is off), and one for the program over the side panes while it
runs, such as micro, which shows on its tab when it starts; once it exits,
the tab it came from shows again. A tap on a tab shows it and gives it the
focus; an app can do the same with its own keys (`tab.select`), since the
strip's line never has the focus to take keys (a click on it reaches it
without taking the focus), and Alt is two taps on a phone's keyboard. The
tab shown is in the keys' style. Each is named by the app's hello, else the
app's by its name, the Claude pane's `Claude` and the others by their
program's name, cut to 12 characters, and an app can set a mark beside a
tab's name, such as its Claude session's (`tab.mark`). An app that sends an
overview (palace's Overview) has a tab for it after its own, which opens the
panel on it. While one pane shows at a time, the panel, the help and the
other screens of the strip take the lower half of the window, at least 9
rows, the app keeping the top half, so the Overview has room and the app
stays in sight to pick from it; their line holds their own keys,
not the tabs, and Esc closes them and gives the tabs back. So the panel
doesn't open at start while one pane shows at a time (Hill → Open at
start): the Overview's tab opens it. The others run on out of sight, at the
window's width, so a tab shown again hasn't rewrapped. A tab whose program
exits gives the app's tab back. The window crossing the width, as when
it's resized, switches between one at a time and side by side, and the
app is told which it is and which tab shows (`layout.mode`), so it can
lay itself out for it.

From Termux, reach the machine by ssh, not mosh: taps don't get through
mosh. Textual's apps ask for any-motion mouse (mode 1003), and tmux asks
Termux for it with the modes under it (1000, 1002, 1003); mosh 1.4 keeps
only the last and sends 1003 alone, which Termux ignores, so Termux
reports no taps at all (work/050).

The strip follows the focus: it shows the keys of the app in the pane you
click, its own or one it runs beside it, and the panel and the help are
about that app. A side program that exits on its own leaves its place to
the others, with a note in the strip.

A program in the window can take the focus when the mouse moves over it,
for focus that follows the mouse, as palace's panes do, with hill-client's
`take_focus()`, and lazily with its `Hover`: where a key took the focus
away, a nudge of the mouse resting there doesn't take it back. The open
panel follows the mouse too, by the same rule: moving the mouse over it
gives it the focus, and moving on over such a program gives the focus to
that program, the panel staying open. So does a program that an app runs
beside it or over its side panes, if it uses the mouse, such as micro, or
`claude` in its fullscreen mode, though it doesn't know about hill-ops and
micro can't see the mouse move: hill-ops runs it on a terminal of its own and
asks tmux for the mouse's moves on its behalf, keeping to itself what the
program didn't ask for. One that doesn't use the mouse, such as a shell,
or `claude` otherwise, still takes the focus with a click, and keeps
tmux's own selection and scrolling. The strip's
line never takes the focus that way, and the help, a question and the
panel opened as the command line keep it while they're open, since they
close when it goes: a click elsewhere or Esc gives it back.
