# The channel

Part of hill-ops's [README](../README.md).

Apps talk to hill-ops over a local socket whose path is in `$HILL_SOCKET`.
Every program started inside hill-ops inherits it, so micro started from palace
joins too. Messages are JSON-RPC notifications, one per line, of up to
16 MiB (a longer one drops the connection):

| From | Message | Meaning |
|---|---|---|
| app | `hello {app, profile, keys, commands, help, docs, tree, pane, tabs, version}` | I'm running: my name, my profile's path, my app-wide keys as `[key, label, action]`, my commands as `[name, args, what it does, choices?]`, my help as `[title, [[key, what it does], ...]]` sections, my README's path, for Claude, who reads the text files it links in its folder too, my key tree, its nodes `[key, label, line]` for a command (`line` is what `command` sends back) or `[key, label, [nodes...]]` for a group, the tmux pane I run in (`$TMUX_PANE`), and, optionally, what to call my tabs while one pane shows at a time, `{app, view, claude}` (Notes, Preview, Claude), else my name and my programs', and, optionally, my version, such as a `git describe` (`e97ff94-dirty`), which the event log keeps |
| app | `settings.open {group}` | Show the settings in the panel, on this group |
| app | `help.open {section}` | Show my help, on this section |
| app | `command.open {text}` | Open the command line, the panel's line with `:` and this text typed |
| app | `tree.open {}` | Show my key tree |
| app | `ask {id, question, value}` | Ask this on the strip's line, with this answer typed |
| app | `claude.open {group}` | My key for Claude was pressed: open the panel on this group, on the line to ask Claude |
| app | `error {what}` | This went wrong, for the event log: a short phrase in my own words |
| app | `used {action, by, part}` | One of my own keys was pressed, something clicked or the mouse wheel turned, or I acted on my own after you'd been away, for the event log: the action's name in my code, `by` `key`, `click`, `wheel` or `idle`, and the section of my help it's in; optional words from fixed sets say more (see The event log): `outcome` `noop` for a use that did nothing, and a click that hit nothing is the action `nothing` with `on`, what kind of thing it was on |
| app | `setting {group, key, value}` | I changed one of my settings myself, such as with a key, for the event log: the group's id and the key as my profile has them, and the value, one of the setting's choices; anything else isn't logged |
| app | `panes {view, claude}` | Run these beside me (see Panes beside the app), each `{name, argv, cwd}`, or null for none; one already running stays, one that changed starts again, one of another name takes the place and the one there keeps running out of sight |
| app | `panes.end {names}` | Stop the programs of these names that run beside me, out of sight or shown |
| app | `over {name, argv, cwd}` | Run this over my side panes until it exits, such as an editor |
| app | `overview {title, where, verb, empty, lines, focus}` | My overview, for the panel's first tab, replacing the last one, and sent again after each `hello` since a new connection starts with none: its tab's name (`Overview`), what the lines are, what picking one does (`open`), what shows while there are none, what the user is focused on, for Claude only (optional: palace's zoomed projects), and its lines as `{id, text, help}`, the text a string or `[text, style]` spans in Rich's styles, the help a string or spans as the text is, with line breaks between its parts, each a row beside Claude and run on under the lines, and plain for Claude (hill work/185); a line `{separator: true}` is a rule across the panel instead, which the cursor steps over and Claude doesn't see; with `label: "your go"` it names the group under it, `── your go ────` |
| app | `overview.select {id}` | Put the panel's cursor on this line of my overview, as palace does once a session has ended: at once, or once the user has stopped using the overview for 3 seconds, unless they moved or picked meanwhile; a closed panel opens there. Nothing for a line there isn't, and you don't hear of it back |
| app | `tab.select {tab}` | While one pane shows at a time, show this tab, `app`, `view`, `claude` or `over`, or open the panel on my overview for `overview`, and give it the focus; nothing for a tab there isn't, or while the panes show side by side |
| app | `tab.mark {tab, mark}` | Show this mark beside this tab's name, its first 3 characters, such as my Claude session's; an empty or no mark takes it off |
| hill | `settings.changed {group, key, value}` | One of your settings changed: apply it |
| hill | `run {action}` | One of your hints was clicked: run its action |
| hill | `command {line, overview}` | This was entered on the command line, or picked in the key tree: run it; `overview` is the id of your overview's line the panel's cursor was last moved to, if it was, which may not be your own selection (optional: an app may ask before acting on its selection while they differ) |
| hill | `answer {id, value}` | The answer to your question, or null if it was cancelled |
| hill | `over.done {status}` | What you ran over your side panes has exited, with this status |
| hill | `overview.pick {id}` | This line of your overview was picked; it goes to your app's connection at the time of the pick, so an app that restarted while the panel stayed open hears it, and if your app has gone the strip says so |
| hill | `layout.mode {mode, tab}` | How the window shows your panes, at hello and whenever it changes: `mode` `columns`, side by side, or `one`, one at a time (see One pane at a time in Panes beside the app), with the `tab` shown |

An app shows its own errors, so the strip only logs an `error`. Its `what`
is the app's words, such as "push failed", with nothing of yours in it: not
a note's title, a path or another program's message, which may name either.

An app's keys don't reach the strip, so an app tells it what they did with
`used`, for what the log can't see otherwise: not a hint clicked, a command
or the key tree, which the strip logs itself. The `action` is a name as code
writes it, such as `toggle_map` or `move(-7)`, with numbers at most for
arguments, and the `part` one of the sections of the app's help; a `used`
with anything else, which might be a title or what you typed, is logged only
as `used.dropped`, with the field that failed and never what it held.

A setting an app changes itself, such as palace's `:calendar`, never goes
through the panel, so the app tells the strip with `setting`, which logs it
as `settings.changed` with `by: app`.

What an app sends counts once it has said hello. The app in the pane with
the focus owns the strip: the one whose pane it is, or that runs it beside
it. Apps in the same pane form a stack: the last to say hello owns the
strip, and when it leaves, the one before it is back. `settings.changed`
goes only to the app whose profile holds the group. A hint whose action is `hill.settings`,
`hill.help`, `hill.command`, `hill.tree` or `hill.claude` opens that in the strip without
going through the app. Python apps can use [hill-client](../packages/hill-client/README.md).

An app that can't open a socket, such as a micro plugin written in Lua,
starts `hill-ops connect` and writes and reads the same lines on its stdin and
stdout. If the strip restarts, the bridge connects again and repeats the
app's last hello; it exits when its stdin closes, so it never outlives the
app.
