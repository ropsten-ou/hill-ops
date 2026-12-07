# The event log

Part of hill-ops's [README](../README.md).

hill-ops keeps a log of each session for Claude, which reads it in the strip
to help with settings, keys and commands. It holds what apps report and
what the strip does for them, never the text on screen or what you type: a
command keeps its name, and its argument only when that's one of the
choices the command lists; a question from the app keeps neither its
wording, which can hold a note's title, nor its answer; a question you ask
Claude keeps neither, nor Claude's answer; an app's own key keeps the name
of what it did, never what on.

Each line is a JSON object with the `time`, the `event`, the `app` it
concerns, if any, and the event's own fields:

| Event | Fields | When |
|---|---|---|
| `start` | `command`, `cols`, `rows`, `instance`, `version` | hill-ops started a program: its name, not its arguments (`python -m hill` is hill), in a window this size, in this instance; `version` is hill-ops's own, `git describe --always --dirty` of its checkout, else its package's version, so a live check reads which hill-ops code runs, as `hello`'s does for the app (work/052) |
| `hello`, `bye` | `version` | an app joined the channel, or left it; `hello` has the app's `version` when it said one that reads as a version (letters, digits, `. _ + -`, up to 40, so never a title or a path) |
| `run` | `action` | a hint on the strip was clicked |
| `settings` | `values` | the settings in force: for the app as it says `hello`, for hill-ops (`app` `hill`) as the strip starts; `values` names each as `:set` does (`list.notes.sort`) with its value, when that is one of its choices, so one set by hand to a path or a title is left out (work/057). Claude in the strip doesn't get them, since it gets the settings themselves |
| `settings.open` | `group`, `at_start` | the panel opened on the settings, on this group, or got the focus when it was open already; `at_start` when it opened as hill-ops started (Hill → Open at start) |
| `settings.changed` | `group`, `key`, `value`, `by` | a setting changed; `app` is the app whose setting it is, or `hill` (hill-ops's own); `by` is `drag` when you dragged a border to change it, `app` when the app changed it itself and said so (`setting`, see The channel; work/057) |
| `help.open` | `section` | the help opened, on this section |
| `command.open` | | the panel opened as the command line, or its line got the focus with `:` typed when the panel was open already |
| `tree.open` | | the key tree opened |
| `tree` | `name`, `choice` | a command was picked in the key tree, kept as `command` keeps it |
| `command` | `name`, `choice` | a command was entered, or Claude's offer of one taken (after `claude.take`): its name, or null if the app has no such command, and `choice` when its argument is one of the command's choices |
| `ask`, `answer` | `answered` | the app asked a question, then it was answered or cancelled |
| `claude.open` | `about`, `group` | the panel opened on the line to ask Claude (`about` null), on this group, or its line got the focus when it was open already; or you asked Claude for a tip, in the panel (`settings`) or in the help (`help`) |
| `claude.close` | | `:close` ended the conversation with Claude |
| `claude.ask` | | you asked Claude a question in the panel: never what, nor its answer |
| `claude.take` | `by` | you took what Claude offered, `by` Ret (`key`), a click on Ret's hint (`keys`) or on the tip's offer (`tip`): the setting changed or the help opened is next |
| `offer.dropped` | `kind` | Claude's answer offered something Ret can't take, and the strip said why: the offer's kind (`work`, `command`, `setting`, `help`, `show`, `project`), `unknown` for none hill-ops knows, or `unreadable` for JSON that doesn't parse; never its text |
| `claude.copy` | | Alt-w copied the panel's conversation: never its text |
| `tip` | `text`, `setting`, `command`, `help` | Claude offered a tip, with a setting to change, a command to run or a section of the help to open |
| `close` | | what the strip showed closed, back to its line or to the panel |
| `problem` | `text` | the strip showed a problem, such as a profile it can't read |
| `error` | `what` | the app reported an error (see The channel) |
| `used` | `action`, `by`, `part`, `times`, `ms`, `last_ms`; any of `line`, `turn`, `overview`, `fold`, `zoomed`, `lines`, `outcome`, `on` | one of the app's own keys was pressed (`by` `key`), something in it clicked (`click`) or the mouse wheel turned over it (`wheel`), or the app acted on its own after you'd been away (`idle`: palace's restart when idle, work/053), `times` times in a row, in this section of its help; with what kind of line it was on, never which, each word from a fixed set: `line` `item`, `project`, `folder` or `note`, `turn` `yours` or `other`, `overview` `top`, `quiet` or `no` (where the app's overview lists it: with what wants you, below its rule, or not), `fold` `open` or `close`, `zoomed` `yes` or `no`, and `lines`, how many lines the list had (hill work/113); `outcome` `done` or `noop`, whether the use did anything (palace sends `noop` for one that showed a warning or an error instead of acting, and nothing otherwise, since most actions can't tell), and for a click that hit nothing, the action `nothing`, `on` `blank`, `header`, `text`, `border` or `mark`, what kind of thing was under it (work/057); a use with other words is a new run; written when another event or use comes, 2 seconds after the last, or as the strip ends, with the time of the first (see The channel); `ms` is the first use's time.monotonic() in milliseconds, as the trace's (below), and `last_ms` the last's, so the gap from one run to the next, such as a wheel's turn and the one that undoes it, can be read (hill work/173) |
| `used.dropped` | `field`, `action`, `times`, `ms`, `last_ms` | the app sent a `used` the log can't keep: `field` says which failed, `action`, `by` or `part`, never what it held, and `action` is the action's name when that one passed, so a word the app sends before hill-ops knows it shows (work/057); runs as `used` does |
| `panes` | `view`, `claude` | the app runs programs beside it: their names, or null |
| `panes.end` | `names` | the app stops programs it ran beside it: their names |
| `over` | `name` | the app runs a program over its side panes: its name, not its arguments |
| `over.done` | `status` | that program exited, with this status |
| `tab` | `tab` | while one pane shows at a time, a tab was tapped or the app asked for one: `app`, `view`, `claude` or `over` |
| `overview.pick` | | a line of the app's overview was picked: never which |
| `search` | `kind` | a match was taken on the panel's line: a `setting`, `command`, `key` or `help` section, and `app` is whose; never what was typed |
| `work.filed` | `project` | a work item Claude offered was filed, in this project: never its title |
| `project.made` | `project` | a project of `~/projects` Claude offered was made, with this name: never what it is |
| `away`, `back` | `ms`, `seconds` | the terminal's window lost the focus, or got it back, `seconds` after (work/057): tmux hears it from the terminal, so a move between panes isn't one; `app` is null, and `ms` is as the trace's (below). A terminal that doesn't report its focus never writes them. Claude in the strip doesn't get them |
| `resize` | `cols`, `rows` | the window changed size, and kept it for two seconds, such as on another monitor |
| `end` | `status` | the app exited, with this status |
| `crash` | `error`, `file`, `restarts`, `gave_up` | the strip crashed and came back (work/054): `error` the exception's class, `file` the name of its traceback in `crashes/` in the state folder, `restarts` how many so far this session; `gave_up` when it crashed too soon after starting too often, and didn't come back. The message stays in the file, since it can hold your text |
| `focus` | `pane`, `name`, `left`, `left_name`, `left_shown`, `ms` | tmux gave the focus to this pane, holding `name` (the app's, a side program's, `the strip`), from the pane `left`; `left_shown` is false when that one had left the window, hidden or ended (the trace, below) |
| `focus.take` | `pane`, `cols`, `rows`, `x`, `y`, `given`, `age`, `result`, `ms` | a program asked for the focus as the mouse moved over it (hill-client's `take_focus()`): the pane's size, where the mouse was in it (`x`, `y`, from `Hover`, as the program saw it: hill-ops's relay counts from 1, a Textual app from 0), `given` whether it said when the move was made, `age` how long ago in ms, `result` `granted`, `refused` (the strip keeps the focus) or `beaten` (a newer move took it). A program behind the relay doesn't ask on its own (hill-client's `RELAYED`, hill work/125), so a side pane's takes are the relay's, `given` false |
| `focus.select` | `pane`, `name`, `why`, `age`, `result`, `ms` | the strip gave the focus to a pane itself: `grow` (it grew for the panel, the help or a question), `panel`, `back` (it shrank), `mouse` (into the panel), `over` (a program over the side panes started), `over.done` (it exited), `tab` (a tab shown, while one pane shows at a time); each also sets `@hill-mouse-at` to now, so a move made before it can't take the focus back; for `mouse`, only if no newer move took the focus, stamped with the move's own time, `age` its age in ms and `result` `granted` or `beaten` |
| `focus.hidden` | `pane`, `name`, `how`, `ms` | the pane with the focus left the window, `how` `swap` (the one swapped in gets the focus) or `break` (tmux gives it to another pane) |

```json
{"time": "2026-09-30T16:05:12+02:00", "event": "settings.changed", "app": "palace", "group": "list", "key": ["notes", "sort"], "value": "modified"}
```

The last four are the trace of the focus (hill work/125): read them when
the focus jumps to a pane on its own. Each has `ms`, the time in
milliseconds on the clock every program on the machine shares
(`time.monotonic()`, as tmux's `@hill-mouse-at` keeps it), since `time`
is in seconds and lines can be written out of order; their `app` is null.
The `ms` of `focus.take`, `focus.select` and `focus.hidden` is when it
happened; a `focus` line's is when the strip read tmux's report, which
can be later, while the strip is busy arranging panes: read the cause
from the fields (`left_shown`, `result`, `why`), not from the order alone.
Claude in the strip doesn't read them. A `focus` with no `focus.take` or
`focus.select` just before it was a click, a program's own `select-pane`
(palace's `:work`, say) or tmux handing the focus on. To read the newest
session's trace:

```sh
grep '"focus' "$(ls -t ~/.local/state/hill/events/*.jsonl | head -1)"
```

Each session writes a file of its own in `~/.local/state/hill/events/`
(`$HILL_STATE_HOME`, else `$XDG_STATE_HOME/hill`), named for when it
started, such as `2026-09-30T16-05-02-4242.jsonl`. A session starting
removes the logs of sessions that ended more than 30 days ago. Hill → Event
log turns the log off; the files already there stay until then, or until
you delete them.
