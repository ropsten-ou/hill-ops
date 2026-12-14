# Claude in the strip

Part of hill-ops's [README](../README.md).

Claude is the support desk for hill-ops and the apps on it, and steers the app
for you: it offers tips, answers what you ask, says where a setting, key,
command or help section is and takes you there, and offers the app's
commands and settings that do what you want. When what you want doesn't
exist yet, it says so, names the open work item that covers it if there is
one, and else offers to file one. It reads the event log of your last few
sessions, the running app's keys, commands, help and README with the docs it links, the keys,
commands and help of the other apps hill-ops knows, as they last said hello,
the lines of its overview with their ids (palace's work items that want
something, then those in progress, so Claude can offer a command on one),
the open work items of
the projects it can file in (number, status, title and the start of the
Goal), and every setting with its value and choices. It has no tools, so real work on what's in the app,
such as a note or a work item, is for the Claude the app runs beside it
(palace's Claude pane); Claude in the strip says so, and offers what gets
you there.

- **Questions:** the app's key for Claude (Alt-c in palace) opens the
  panel on its line. Type anything but a command (which starts with `:`):
  how to do something, what a setting is for, or something you want done,
  and Ret: Claude answers in a few lines, above the tip. The next
  question takes their place, and they go when the panel closes; close it
  before an answer comes, and the strip's line says when it has. The
  conversation lasts the session, so you can ask about an earlier answer,
  or a tip.
- **What's next:** asked what to work on, Claude weighs the overview's
  lines, what asks or waits on you before what's in progress, picks only
  within the overview's focus when it says one (palace's zoom), names an
  item, two at most, with why, and offers the app's command that selects
  it (`select palace 058` in palace). The work happens in that item's own
  session, which the app starts (`w` in palace), so a session keeps to
  one item.
- **Offers:** an answer or a tip may offer a setting to change, one of the
  app's commands to run, or a section of the help to open, and an answer a
  setting to show or a work item to file; Ret on an empty line takes it (a
  click on a tip's offer too). hill-ops keeps a setting only if it's one of
  that setting's own choices, and the panel shows it changed; a command
  only if it's one the app listed, and it runs as if typed after `:`, the
  panel staying open. A setting to show opens selected in the panel,
  unchanged, so "where is X" gets "here".
- **An offer Ret can't take** says why under the answer ("Claude offered
  something Ret can't take: no project elsewhere to file in"), and the log
  gets `offer.dropped` with its kind, never its text: a project it can't
  file in, a command the app doesn't list, JSON that doesn't parse.
- **Work items:** Claude can file in hill-ops, in each app whose profile
  names a work folder (see Profiles), and, where `~/projects/new-item`
  exists, in each repo in `~/projects` with a `work/` folder
  (`$HILL_PROJECTS_DIR` for another folder). It reads their open items
  first, the start of each Goal for hill-ops's and the apps', the title
  alone for the others, and offers one only for what doesn't exist and
  isn't an open item already, in the project it belongs to. Taken, in a
  repo of `~/projects`, `new-item` claims the number, writes the item and
  its line in the folder's `README.md`, commits them and pushes them at
  once, in one commit. What the strip knows goes in through new-item's
  `--notes`, as lines in the item's Notes: that it came from the strip,
  on which app, and the Goal and Done when Claude drafted, as facts. The
  item's Goal and plan are written by its own session, and hill-ops never
  edits the item after new-item filed it (work/056). Until the Goal is
  written, Claude reads the drafted one in its place. The line goes with
  the open items, the list before the file's first `## ` heading, never
  under `## Recurring`; a `README.md` with other changes is left alone.
  The panel says where the item is and what became of it in git, as
  `new-item` said it ("pushed", "not pushed: this repo holds commits
  waiting for a push by hand", "its line in work/README.md isn't
  written"). Filing runs off the strip's loop, since `new-item` fetches
  and pushes. Elsewhere, hill-ops writes `work/NNN-slug.md`, numbered
  after the last, with the Goal and Done when Claude drafted, and its
  line, and never commits: the item's own session, or you, does. Claude
  may add the gist of the conversation, a line in the item's Notes. An item `new-item`
  filed adds a row to `~/projects/goes/<host>.jsonl`, `{at, kind:
  "filed", item}`, beside palace's go rows: taking the offer is your
  input, credited by its item (hill work/129). The event log's
  `work.filed` keeps the project only.
- **Making a project:** where `~/projects/new-project` exists too, Claude
  hears that hill-ops can make projects, and which folders of
  `~/projects` have a `work/` folder and no repo: those aren't projects
  yet, and nothing is filed in them. When you want to file in one of them,
  or in a project that doesn't exist, Claude offers to "make <name> a
  project of ~/projects, then file in it", with what it is, the machines
  that have it (both unless you say) and the item. Taken, hill-ops runs
  `new-project`, off the strip's loop since it pushes; it makes the folder
  a repo, makes a private GitHub repo and adds the project's row to the
  projects table, and pushes. The panel says what `new-project` said
  ("pushed", "no GitHub repo: …", or why it refused), and offers the item,
  which a second Ret files in the new project; if the conversation ended
  while it was made, the item isn't filed, and the panel says so. hill-ops never makes a
  project by itself, and never a public one.
- **Handing over:** when you want to work on it now and the app has a
  `work` command (palace's `:work`), Claude offers to "file a work item and
  work on it". Taken, hill-ops files it, sends `work <the item's path>` to
  the app, which starts the item's own session in Claude's pane, and ends
  the strip's conversation (as `:close` does); the panel stays open and
  says what was filed and handed over. Any item filed while the app has a
  `work` command is offered to work on next, whatever Claude offered:
  Ret again hands it over the same way. The new session starts from the item's file, so the
  conversation is handed over through the gist in its Notes, not the chat.
- **Closing:** `:close` on the panel's line ends the conversation: Claude
  stops, so the next question starts a new session, and what was said
  goes; the panel stays, saying so. A work item Claude offered and you
  didn't take, hill-ops points at first ("Not filed yet: Ret files …");
  else, after a question, Claude first hears it's closing, and when
  something discussed wasn't filed it offers that work item. Either way
  Ret files it, or `:close` again leaves it. Esc still only closes the
  panel, and the conversation is there when it opens again. Claude never
  says it filed something: nothing is filed until you take its offer.
- **Tips** come from what you do: a key for something you reach by
  clicking, a setting that suits what you keep changing, help on something
  you look up again and again, a layout that suits the window's new size.
  By default a tip comes only when asked: Alt-c, or a click on the panel's
  tip line, about the setting selected, and it stays until you ask for
  another (work/058: 2 of 143 tips offered unasked, over a month on both
  machines, were taken). With Hill → Claude's tips at *always*, Claude
  serves one when the panel first opens, and offers one a session on its
  own, two minutes after the app starts,
  if there's none yet, on the strip's line, where it stays a minute and
  never takes the focus; and one about the layout after the window's
  width or height changed by a fifth or more, such as on another monitor
  or maximized (at most one every ten minutes), which may offer a Layout
  setting.
- In the strip's help, Alt-c asks for a tip about the section shown; it
  shows under it, and on the panel's tip line.
- Hill → Claude's tips offers them always, only when you ask (the
  default), or never; you can ask questions either way. Hill → Claude's model
  picks sonnet, haiku or opus. Tips need the event log (Hill → Event log);
  questions don't, though Claude knows less without it.

Claude runs as [`claude-agent-acp`](https://www.npmjs.com/package/@agentclientprotocol/claude-agent-acp),
over ACP as micro-claude does, on your Claude Code login, started for the
first tip or question and kept for the session. Its first message holds
all of the above, and each one after it only what's new: the events since,
the settings changed, an app that said hello, an overview that changed,
work items that changed. It
gets what the event log holds, what the apps said in hello, the README the
running one names and the text files that README links in its folder
(once each, in link order, not their own links nor links in code, at most
120,000 characters in all), the app's overview, the open work items and the
settings, never the text on screen; your questions go to Claude, never to the log. It
runs with no tools and none of your Claude Code settings, hooks or
CLAUDE.md, isn't saved among your Claude Code sessions, and hill-ops turns down
anything it asks for. Other Claude sessions on the machine list it as
`hill-ops/strip` (`claude --name`), so none takes it for a project's. A tip is a JSON object, and an answer's offer a JSON
object at its end, which hill-ops checks before offering anything; up to
two lines of text may follow it ("Ret files it in demo."), and stay in the
answer, but an example with more said after it is no offer. An
answer can take from a few seconds to half a minute; haiku is quicker.

Since Claude's session isn't saved, hill-ops keeps its raw replies to
read back when an answer goes wrong: the last 50, each with its time, app,
kind (`question`, `closing` or `tip`) and your question, one JSON line each
in `claude-replies.jsonl` in the state folder (`~/.local/state/hill`, or
`$HILL_STATE_HOME`), which only you can read. They stay out of the event
log, which Claude reads and which keeps no question.

hill-ops finds claude-agent-acp on the PATH, else where npm puts it:
`~/.local/bin`, nvm's nodes (`~/.nvm/versions/node/*/bin`, the newest
first), `/opt/homebrew/bin`, `/usr/local/bin`. So Claude starts from a
launch whose PATH has none of them, such as the phone's mosh or a
systemd unit, and finds the node beside it, nvm's (work/060).
`$HILL_CLAUDE_AGENT` names another command. Where it is in none of
them, the strip says which machine lacks it and how to get it: "Claude
needs claude-agent-acp, not found on homebox: npm install -g
@agentclientprotocol/claude-agent-acp". On the panel's tip line it
wraps onto the rows it needs, as any problem there does.

```bash
npm install -g @agentclientprotocol/claude-agent-acp
```
