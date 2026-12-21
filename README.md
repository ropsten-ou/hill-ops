# hill-ops

Terminal apps each grow their own settings screen, key hints, help and command
line. hill-ops takes those out of the app and gives them one place, a thin
strip under it, and puts Claude there to answer questions about the app. It
runs any terminal program as it is; an app that talks to it gets more.

Runs a terminal app above a thin strip that holds what isn't the app's own
work: its settings, its help, a command line, its questions, and Claude,
which offers tips, answers what you ask and offers the app's commands and
settings that do it. The app and the
strip talk over a channel, so opening settings in the app zooms the strip,
and a setting changed in the strip applies in the app at once. An app can
also run programs of its own beside it, such as palace's preview and its
Claude pane, with the strip under them.

![palace above hill-ops's strip, with its preview and Claude's pane beside it](docs/screenshot.svg)

## Getting started

Its name on PyPI, and the command you type, are `hill-ops` too.

### What it needs

- [uv](https://docs.astral.sh/uv/), which installs hill-ops and the Python
  it runs on (3.11 or later).
- [tmux](https://github.com/tmux/tmux): hill-ops runs a tmux server of its
  own, so your tmux and its settings stay out of it.
- For Claude in the strip:
  [`claude-agent-acp`](https://www.npmjs.com/package/@agentclientprotocol/claude-agent-acp),
  from npm, with [Claude Code](https://claude.com/claude-code) signed in.

On macOS, with Homebrew:

```bash
brew install uv tmux
npm install -g @agentclientprotocol/claude-agent-acp
```

On Debian or Ubuntu, `sudo apt install tmux`, and uv from its
[installer](https://docs.astral.sh/uv/getting-started/installation/).

### Quickstart

1. Install what it needs, above.
2. `uv tool install hill-ops`.
3. `hill-ops micro notes.md`, or any program that runs in a terminal:
   it runs above the strip, whose line ends with the time.
4. Click *settings* on the strip: it grows to the panel, with hill-ops's
   own settings, and a line under them to search them or to ask Claude
   about the app. Esc closes it.
5. An app that talks to hill-ops gets more: its settings, keys, help and
   commands in the strip. [palace](https://github.com/ropsten-ou/hill/blob/main/README.md), a
   notes screen, is one (`uv tool install hill`, then `hill`); The
   channel and Profiles, below, say how to make another.

What follows is the reference.

## Running it

```bash
hill-ops palace              # palace above the strip, in its last instance
hill-ops -- micro notes.md   # -- when the command could be taken for one of hill-ops's
hill-ops --resume palace     # pick which instance from a list (see Instances)
hill-ops --new palace        # in a new instance
hill-ops settings [GROUP]    # the settings on their own, filling the terminal
hill-ops docs [APP]          # APP's reference, generated from what it declares
hill-ops connect             # the channel over stdin and stdout (see The channel)
hill-ops running palace ~/projects/hill f2cd7f4   # does the running palace hold f2cd7f4?
```

`hill-ops running APP REPO COMMIT` says whether the hill-ops running now
holds a commit of REPO (APP `hill-ops`), or the app in it does, from the
version its event log keeps: hill-ops's `start` carries its own, an app's
`hello` its own. It reads the newest log with a start and no end, and the
last hello after that start, so an app restarted alone counts. `-dirty` is
dropped, since a checkout nearly always holds a work item's `session:`
line. It prints one line and exits 0 when COMMIT is an ancestor of the
version, 2 when not yet (or no hill-ops runs) and 3 when it can't read one,
so a script can tell whether a fix is running yet.

On PyPI it's `hill-ops`, and so is its command: `hill` is palace, the
notes screen, which runs inside it (`uv tool install hill` brings
hill-ops along). The import is `hill_ops`.

Inside hill-ops, `hill-ops COMMAND` just runs COMMAND, so an app can start itself
in hill-ops without looping; so does hill-ops without a terminal or without tmux.

hill-ops starts its tmux at least 20x10, since a terminal can report a few
rows as it opens (Termux did, at 129x2), too few for the strip; attaching
then sizes it to the terminal. If tmux still can't split off the strip,
hill-ops says why and exits 1: the app never runs without its strip.

hill-ops was called wrap until 2026-10-06, and hill until 2026-10-07,
when its command, folder, repo and import became `hill-ops` (`hill_ops`).
Its settings and state stay in `~/.config/hill` and `~/.local/state/hill`,
and its variables, messages and profiles keep `hill` too (`$HILL_*`,
`hill.tree`, `hill.toml`).

## How it runs

hill-ops starts a tmux server of its own, with its own configuration
(`src/hill_ops/tmux.conf`), so your tmux and `~/.tmux.conf` stay out of it, and
hill-ops works inside your tmux too. The app runs in the top pane and the strip
in the pane below, or, when the app runs programs beside it, the app on the
left and the strip under those programs (see Panes beside the app);
tmux's prefix key, status line, right-click menus,
Ctrl-click, which swaps panes, and selecting a word or a line with a double
or triple click are off. When the app exits, hill-ops exits with its exit
status and reprints what the app left on screen, such as a report or an
error, then stops its tmux server and removes the socket file tmux would
leave behind.

Its panes find `hill-ops` on PATH: hill-ops adds the folder of its own
commands at the end of PATH, for an app such as micro that runs `hill-ops
connect` when `uv tool install hill` put only palace's commands there.

Every pane in hill-ops's tmux has `COLORTERM=truecolor`, so the app, the strip
and the panes beside the app draw a theme in its own colours, over ssh
too, where `COLORTERM` doesn't come along and apps would otherwise round
their colours to the nearest of 256. tmux converts them down for a
terminal that can't show true colour.

## Instances

Each hill-ops runs in an instance, which keeps the layout it had from one run
to the next: Layout's widths and the panel's height, and what an app keeps
there, such as palace's place and the panes it shows. It's a folder in
`~/.local/state/hill/instances/` (`$HILL_STATE_HOME`), which hill-ops gives its
apps and their panes as `$HILL_INSTANCE`. So two hill-ops running at once each
keep their own: a border dragged in one doesn't move the other's.

- `hill-ops COMMAND` resumes the most recently used instance of the same
  program that isn't running, as Claude resumes a session, or starts a new
  one. Two hill-ops started again one after the other each take up one of
  their own.
- `hill-ops --resume COMMAND` lists them in the terminal first, newest first,
  each with its label and when it was last used, to pick one or a new one:

  ```
  Resume palace:
    1  notes · palace · hill  just now
    2  recipes                2 h ago
    n  a new one
  ```

  An app labels its instance by writing a few words to `label.json` in
  it, as a JSON list; palace writes its last active projects. Without a
  label, the line shows the folder hill-ops ran in.
- `hill-ops --new COMMAND` starts a new one, and `hill-ops --as ID COMMAND` takes
  instance ID, or makes it, for an app that starts hill-ops again and wants
  the same one; it refuses one that's running.

What's in the folder is written as it changes, so a crash or a reboot
keeps it. hill-ops writes `instance.json`: the program, hill-ops's process and
tmux server, and when it ended; an instance runs while both do. A change to
a setting kept per instance goes to the shared settings file too, so a new
instance starts from the last change in any of them. The five most recently
used ended instances of each program are kept, older ones removed.

## The strip

The strip's line under the app, and the panel it grows into: the settings,
Claude's side, search, help, the command line, the key tree, the app's
questions and Claude's tips. In [docs/strip.md](docs/strip.md).

## Panes beside the app

The programs an app runs beside it (the view, the Claude pane), their
widths, a program over the side panes, their theme, how the focus and
the strip follow the mouse, and, on a narrow window such as a phone's, one
pane at a time with tabs in the strip. In [docs/panes.md](docs/panes.md).

## The channel

The local socket apps talk to hill-ops over, and the messages each way. In
[docs/channel.md](docs/channel.md).

## Profiles

An app describes its settings in a TOML profile, and names it when it says
hello. hill-ops keeps a link to each profile in `~/.config/hill/profiles/`
(`$HILL_CONFIG_HOME`), so an app's settings stay reachable while it isn't
running; a profile that has gone or can't be read is skipped, with a note.

```toml
app = "palace"

[[groups]]
id = "list"                      # the group an app asks for
name = "List"                    # its tab
where = "palace · applies right away"
file = "${PALACE_CONFIG_HOME:-${XDG_CONFIG_HOME:-~/.config}/palace}/settings.json"

  [[groups.settings]]
  key = ["notes", "sort"]        # where the value sits in the file
  label = "Sort by"
  help = "Order of the notes list."
  choices = ["title", "modified"]
  default = "title"
  names = [["modified", "newest first"]]   # for values that aren't clear on their own
```

- `file` is JSON unless it ends in `.toml` (or the group says `format =
  "toml"`). `${NAME}` and `${NAME:-default}` in it come from the
  environment, and a leading `~` is the home folder. A JSON file keeps only
  values that differ from the default, unless the group has `keep_defaults
  = true`.
- `where` says where the settings go and when they apply; it defaults to the
  file's path.
- `instance = true` on a setting keeps it per instance, inside hill-ops: in
  `APP.json` in the instance's folder (see Instances), and in `file` too,
  where a new instance takes it from. palace's Calendar and Preview are.
- `choices = "textual-themes"` offers Textual's themes. The first such
  setting is the app's theme, and hill-ops takes it too: the strip, the panel,
  the help and the command line are in the theme of the app that owns the
  strip, as it says hello, takes the focus or changes the setting in the
  panel. An app with none, such as micro, leaves the theme of the last app
  that has one; with none at all, hill-ops is in Textual's own (`textual-dark`).
- `work = "work"` names the app's work folder, where Claude in the strip
  can file work items (see Claude in the strip). A relative path is taken
  from the profile's real folder, the one its link in the profiles folder
  points to, so a profile in a clone names the clone's `work/` on anyone's
  machine; `~` and variables work as in `file`. A folder that isn't there
  is no work folder: an installed app whose items aren't with it names
  none. hill-ops's own is its repo's `work/` (`$HILL_WORK_DIR`), when it runs
  from its repo. A folder is listed once, under the first project with it,
  hill-ops's own first.

## The reference

`hill-ops docs APP` prints APP's reference in Markdown, generated from what it
declares, as Helix's book pages are generated from its code: its settings
by group, each with its `:set` name, help, choices and default, from its
profile; its commands, each with its keys in the key tree, and its keys on the strip and in each section of
its help, from its last hello (an app that never said hello has only its
settings). `hill-ops docs` alone prints hill-ops's own: Layout and Hill, `:set`,
`:toggle` and `:close`, and the strip's keys. It's what the panel's line searches,
so what's documented is what can be found, and nothing is written twice.

What isn't documented, a setting with no `help`, a command that doesn't
say what it does or a key with no label, is listed on stderr. hill-ops
commits its own as [docs/reference.md](docs/reference.md), and a test
fails when it's out of date or something in it is undocumented; an app
can do the same.

## The event log

What hill-ops records of each session for Claude, the events and their
fields, where the files are and how long they're kept. In
[docs/event-log.md](docs/event-log.md).

## Claude in the strip

Claude as the support desk for hill-ops and its apps: what it reads, its
tips, questions and offers, the work items it files, and the agent it runs.
In [docs/claude.md](docs/claude.md).

## Parts

hill-ops is built from small packages in `packages/`, each usable on its own:

| Package | What it is |
|---|---|
| `keyline` | A one-line, clickable key hint strip for Textual apps |
| `settings-panel` | The game-style settings panel, with JSON and TOML stores |
| `hill-client` | Joins hill-ops's channel from a Python app |
| `acp-client` | Talks to an ACP agent, such as Claude's, from asyncio |

keyline and settings-panel came from palace, with their history.

## Developing

```bash
uv run pytest     # hill-ops and all packages
ln -s "$PWD/bin/shim" ~/.local/bin/hill-ops   # run it from this checkout
```

`bin/shim` runs the command its link is named after from hill-ops's own
`.venv`, after `uv sync` has brought `.venv` in line with `uv.lock`, so a
changed dependency is installed at the next start. It finds uv on PATH, else
in `~/.local/bin` or `/opt/homebrew/bin`, so the sync runs also where PATH
lacks them: over non-interactive ssh, in a tmux server started from it, under
systemd.

`HILL_CONFIG_HOME` (hill-ops's settings and profiles), `HILL_STATE_HOME` (the
event log), `HILL_RUNTIME_DIR` (each session's socket) and `HILL_TMUX_NAME`
(the tmux server's name) point hill-ops elsewhere; the tests use them so they
never touch your configs, your event log or your tmux. `HILL_CLAUDE_AGENT`
runs another agent for Claude in the strip, such as the tests' stand-in,
`tests/fake_agent.py`. The end-to-end test runs hill-ops for real in a pseudo-terminal, with a
stand-in app, and the layout's tests lay out a tmux server of their own;
both need tmux.

This README, the files in `docs/` it links, and the packages' own say what
hill-ops does, and change in the same commit as the code. `tests/test_docs.py`
fails when they miss one of hill-ops's commands, a message on the channel, an
event in the log, or part of a package's API: a name it exports, or an option or
method of one of its classes. It checks names only. Why hill-ops is built this way is in
[DESIGN.md](DESIGN.md).

Work in progress is in [work items](work/README.md), one file each.

## Licence

MIT.
