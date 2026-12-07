"""Claude in the strip: what it's told, the tips it offers, and its answers
to your questions.

Claude gets what the event log holds (see events.py), what the app said in
hello, its README and the docs it links included, its overview and the settings, never the text on
screen; and
the questions you ask it, which the log leaves out. It runs with no tools of
its own and none of your Claude Code settings, hooks or CLAUDE.md. One
session holds both tips and answers, so you can ask about a tip; its first
message tells Claude everything, and each one after only what's new.

A tip is one short line, for the panel's tip line or the strip's line; an
answer is a few lines, which the panel shows above the tip. Either may offer
one setting to change, to one of that setting's own choices, one setting to
show without changing it, one of the app's commands to run, or one section
of the help to open; an answer may instead offer a work item to file, in a
project hill-ops can file in (see work.py), for what doesn't exist yet, or,
where ~/projects/new-project is there, a project of ~/projects to make, with
the item to file in it once made.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from acp_client import AgentError
from settings_panel import Group, Setting, StoreError

from .events import PRESENCE, SNAPSHOTS, TRACE, log_dir
from .paths import state_home
from .hub import Peer
from .index import AppDocs
from .work import MACHINE, PROJECT_NAME, Item, Project, can_make_projects, clean_title, open_items, projects_dir

COMMAND = "claude-agent-acp"
"""Claude's agent, found on the PATH, else in AGENT_PLACES; $HILL_CLAUDE_AGENT
names another."""
AGENT_PLACES = ("~/.local/bin", "~/.nvm/versions/node/*/bin", "/opt/homebrew/bin", "/usr/local/bin")
"""Where npm puts the agent, looked in when the PATH lacks it, as a launch
from a bare PATH has (the phone's mosh, systemd: work/060): npm's prefix in
~/.local, nvm's nodes newest first, Homebrew's."""
INSTALL = "npm install -g @agentclientprotocol/claude-agent-acp"
NAME = "hill-ops/strip"
"""The session's name, as other Claude sessions' ListAgents shows it."""
SESSIONS = 5
"""How many sessions of the log Claude reads first, this one included."""
EVENTS = 400
"""At most this many events at a time, the latest."""
TIP_LENGTH = 80
"""A longer tip is cut."""
DOCS_LENGTH = 120_000
"""How much of an app's README and the docs it links Claude reads, at most,
all together."""
OFFER_LINES = 12
"""The JSON object an answer ends with spans at most this many lines."""
AFTER_OFFER = 2
"""At most this many lines of text may follow it, such as what Ret does."""
REPLIES_KEPT = 50
"""Claude's raw replies kept for audit, the latest (keep_reply)."""
DOCS_SUFFIXES = (".md", ".markdown", ".txt")
"""What a README, or a doc it links, can be: hill-ops reads text files only."""
_CODE = re.compile(r"^(```|~~~).*?^\1[^\n]*$|`[^`\n]*`", re.MULTILINE | re.DOTALL)
"""Code blocks and spans, where a link is shown, not made."""
_LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(\s*<?([^)\s<>#]+)")
"""A Markdown link's target, up to its #fragment; an image's is left out."""

SYSTEM = """\
You are Claude in hill-ops's strip, the line under a terminal app such as palace \
(a notes screen) or micro (an editor): the support desk for hill-ops and the \
apps on it. You help someone get more out of the app, and steer it for \
them: you offer tips, you answer what they ask, you say where a setting, \
key, command or help section is and take them there, and you offer the \
app's commands and settings that do what they want. When what they want \
doesn't exist yet, you say so, look for it among the open work items, and \
else offer to file one. The strip \
grows into a panel with the app's settings on the left and you on the right, \
under the Claude pane when there is one (under the settings in a narrow strip): \
your tip, on a line of its own, and under it one line for both commands and you: what \
they type after ":" is one of the app's commands, which the app runs; \
anything else comes to you. Your answer shows above the tip. An app may run panes beside it, in columns: a \
view in the middle, such as palace's preview, and a Claude pane on the right, \
with the strip under those two; hill-ops's Layout settings set their widths.

hill-ops tells you the app's keys, commands and help, and its README, then the docs it links, when it has \
one; the keys, commands and help of the other apps it knows, as they last \
ran; the open work items of the projects you can file in (hill-ops, apps \
whose profile names a work folder, and each project in ~/projects with a work \
folder), each with its number, status and title, and the start of its Goal \
for hill-ops's and the apps'; the lines of its overview, the panel's first tab, when it sends one \
(palace's: the work items that want something, then, below a rule, those \
in progress, each with its id and, in its help, why it's there and its next \
step), and their focus when the app says one (palace's: the projects it's \
zoomed on); every \
setting, with its value and choices; and an event log of their \
last few sessions: what they did through the strip (settings, help, the \
command line, hints they clicked, questions they asked you, borders they \
dragged), the questions the app asked them, errors, the programs the app ran \
beside it, and the window's size as it changed (resize). The log never holds their own text: no \
titles, paths or what they typed; the overview and the README may. Your \
first message has all of it, and each message after that only what's new.

A message that starts with "Tip" asks for a tip, and says where it shows. \
Offer at most one, and only one that fits what they actually did, such as:
- a key for something they reach by clicking a hint or a longer way round,
- a setting that suits what they keep changing,
- help on something they look up again and again,
- a way round an error that keeps coming back,
- after the window changed size (another monitor, or maximized), a layout \
that suits it: Layout's widths, the Claude pane off or back, the panel's \
height; mind how many columns each pane has left.
- a command for something they do the long way round.
Don't repeat a tip you gave or one in the log (its tip events), and don't \
tell them what they already do.
Answer with one JSON object and nothing else:
{"tip": "the tip: at most 70 characters, plain and friendly", \
"setting": {"group": "<group id>", "key": ["<key>", ...], "value": <one of its choices>}, \
"command": "<one of the app's commands, with its arguments, without the colon>", \
"help": "<the title of a section of the app's help>"}
"setting" is a change they can accept with one key, "command" a command \
they can run with one key, "help" a section of the help to open; give one \
of them at most, or none. With nothing worth \
saying, answer {"tip": null}.

A message that starts with "Question" ends with what they typed: a \
question, or a request, about the app or not. Answer it in a few short \
lines of plain text, without Markdown, since it shows in a few rows of the \
panel, and name keys as the app's help does. Answer from what hill-ops tells \
you, and say so when that doesn't cover it. Act as a support desk: find \
what they're after and take them there; when it takes several steps, list \
them briefly and offer the first. Asked where something is, say where (the \
group and setting, the key and its pane, the command) and offer to show it. \
When what they ask for doesn't exist in the app or in hill-ops, say so plainly; \
if an open work item already covers it, name it (\"palace 012, waiting on \
your decision\") rather than filing another; else offer to file one, in \
the project it belongs to: the app's own when it's about the app, hill-ops's \
when it's about the strip, the panel, the layout or you. You have no tools: you can't \
read or change their files, and real work on what's in the app, such as \
writing a note or working on a work item, is for the Claude the app runs \
beside it, if any; say so, and offer what gets them there. Asked what's \
next, or what to work on, weigh the overview's lines: what asks them or \
waits on them first (Claude asking in a session, a dead job, a wait that's \
over, a decision), then what's in progress, then what's open. When the overview says their \
focus, pick only within it, from the overview and the open work items \
alike; if nothing there is worth picking up, say so. Name one \
item, two at most, each with why in a line, from its next step, and offer \
the app's command that selects it, with the item as its help says (in \
palace, "select <project> <number>"), if the app lists one; say that the \
work happens in the item's own session, which the app starts (in palace, \
w). When one of the \
app's commands, one setting changed or one section of the help would do \
what they want, end with a line holding just a JSON object, \
{"command": "<the command, with its arguments, without the colon>"}, \
{"setting": {"group": "<group id>", "key": ["<key>", ...], "value": <one of \
its choices>}}, {"show": {"group": "<group id>", "key": ["<key>", ...]}} (a \
setting to show them, unchanged), {"help": "<the title of a section of the \
app's help>"} or {"work": {"project": "<a project you can file in>", \
"title": "<what's wanted, in a few words>", "goal": "<what it should do, a \
few plain sentences>", "done_when": "<how to tell it's done, a sentence>"}}: \
hill-ops offers it, and they take it with one key: Ret. Nothing happens until \
they do, so never say you did it or will do it ("I'll file…", "Filed"): say \
what Ret does ("Ret files it in mac-maint"). A work item can go in any \
project you can file in, the one it belongs to, whatever the app; in a \
project of ~/projects, hill-ops claims its number, commits it and pushes it at \
once, elsewhere it writes it to the project's work folder, not committed; \
offer one only for something that doesn't exist and isn't an open item already. \
Add "gist": what the conversation found that the item's session should know, \
a few plain sentences for its Notes, whenever there's more than the Goal. \
When they want to work on it now, and the app lists a "work" command (palace \
does), add "work_on": true: hill-ops files it, the app starts the item's own \
session, which goes on from the item's file, and this conversation ends; so \
put in the gist all it needs. Offer only commands the app \
lists, with arguments as its help describes them, and never a setting's \
value now.

Where hill-ops says it can make projects, you can offer to make one: when \
they want to file in a folder it lists as not a project yet, or in a project \
of ~/projects that doesn't exist, end with {"project": {"name": "<its folder: \
lowercase words joined by ->", "what": "<what it is, a line for the projects \
table>", "where": "<both, unless they name one machine: then its name, one \
lowercase word>", "work": {<the work item to file in it, as above, without \
"project">}}}. Ret runs ~/projects/new-project, which makes it a repo, a \
private GitHub repo and a row in the projects table, and pushes; hill-ops \
then offers the item, which a second Ret files. Ask what the project is for \
if you can't tell, and offer one only when they want to file in it.

A message that starts with "Closing" says they're ending the conversation \
(:close); your session ends with it. If something you discussed doesn't \
exist yet, isn't an open item and wasn't filed (the log's work.filed events \
say what was; an item you offered isn't filed until they take it), say so in \
a line and end with its {"work": …} offer, as for a \
question; they take it with one key, or :close again to leave it. Else \
answer just "Closed."."""


def command() -> list[str]:
    """The agent's command line: $HILL_CLAUDE_AGENT, else claude-agent-acp,
    by its name when the PATH has it, else by its path in the first of
    AGENT_PLACES that holds it; acp-client then puts that folder first on
    the agent's PATH, so it finds the node beside it. Found nowhere, its
    name, which can't start: problem() says how to get it."""
    if own := os.environ.get("HILL_CLAUDE_AGENT"):
        return shlex.split(own)
    if shutil.which(COMMAND):
        return [COMMAND]
    for place in AGENT_PLACES:
        folders = sorted(Path("/").glob(str(Path(place).expanduser()).lstrip("/")), key=_version, reverse=True)
        for folder in folders:
            if os.access(folder / COMMAND, os.X_OK) and (folder / COMMAND).is_file():
                return [str(folder / COMMAND)]
    return [COMMAND]


def _version(folder: Path) -> tuple[int, ...]:
    """An nvm node's version, from its folder (v22.23.5/bin), to put the newest first."""
    return tuple(int(n) for n in re.findall(r"\d+", folder.parent.name)[:3])


def problem(error: AgentError) -> str:
    """What the strip says when Claude can't answer: the client's words,
    or, for claude-agent-acp found nowhere, which machine lacks it and how
    to get it. Never a path: it goes to the event log."""
    if isinstance(error.__cause__, FileNotFoundError) and command() == [COMMAND]:
        return f"Claude needs {COMMAND}, not found on {socket.gethostname().split('.')[0]}: {INSTALL}"
    return str(error)


def meta(model: str) -> dict[str, Any]:
    """session/new's _meta for claude-agent-acp: Claude's system prompt and
    `model`, with no tools, none of your Claude Code settings, and nothing
    saved among your Claude Code sessions. It runs as `claude --name
    hill-ops/strip`, so other Claude sessions list it as the strip's."""
    options = {
        "tools": [], "settingSources": [], "model": model, "persistSession": False,
        "extraArgs": {"name": NAME},
    }
    return {"systemPrompt": SYSTEM, "claudeCode": {"options": options}}


@dataclass(eq=False)
class Answer:
    """What Claude said, a tip or an answer to a question, and what it
    offers: a setting to change, a command to run, or a section of the help
    to open."""

    text: str
    setting: tuple[Group, Setting, Any] | None = None
    """A change to offer: the group, the setting and its new value."""
    help: str | None = None
    """A section of the app's help to open."""
    command: str | None = None
    """One of the app's commands to run, as typed after ":"."""
    show: tuple[Group, Setting] | None = None
    """A setting to show in the panel, unchanged."""
    work: Draft | None = None
    """A work item to file."""
    project: Making | None = None
    """A project of ~/projects to make, then a work item to file in it."""
    handover: tuple[str, Path] | None = None
    """A work item just filed, to work on: its name ("demo 001") and file,
    for the app's `work` command."""
    dropped: tuple[str, str] | None = None
    """An offer Claude made that hill-ops can't take: its kind (the offer's
    key, "unknown" or "unreadable") and why, in words."""

    @property
    def offer(self) -> str | None:
        """What it offers, in words: "set List → Sort by to newest first"."""
        if self.setting is not None:
            group, setting, value = self.setting
            return f"set {group.name} → {setting.label} to {setting.show(value)}"
        if self.command is not None:
            return f"run :{self.command}"
        if self.help is not None:
            return f"open the help on {self.help}"
        if self.show is not None:
            group, setting = self.show
            return f"show {group.name} → {setting.label}"
        if self.work is not None:
            then = " and work on it" if self.work.work_on else ""
            return f"file a {self.work.project.name} work item{then}: {self.work.title}"
        if self.project is not None:
            then = f", then file in it: {self.project.work.title}" if self.project.work else ""
            return f"make {self.project.name} a project of ~/projects{then}"
        if self.handover is not None:
            return f"work on {self.handover[0]}: its session in Claude's pane"
        return None


@dataclass(frozen=True)
class Draft:
    """A work item Claude offers to file: where, and what it says."""

    project: Project
    title: str
    goal: str
    done_when: str = ""
    gist: str = ""
    """What the conversation found, for the item's Notes."""
    work_on: bool = False
    """Hand it over once filed: the app's `work` command starts its session."""


@dataclass(frozen=True)
class Making:
    """A project of ~/projects Claude offers to make with new-project: its
    folder's name, what it is and where, and the item to file in it once made."""

    name: str
    what: str
    where: str = "both"
    work: Draft | None = None


def read_sessions(current: Path | None) -> list[tuple[str, list[dict]]]:
    """The events of the last SESSIONS sessions, oldest first, as (name,
    events): the logs in log_dir(), then `current`, this session's; at most
    EVENTS of them, the latest."""
    earlier = [p for p in sorted(log_dir().glob("*.jsonl")) if p != current][-(SESSIONS - 1):]
    sessions = []
    for path in [*earlier, *([current] if current is not None else [])]:
        events = _read_log(path)
        if events is not None:
            sessions.append((path.stem, events))
    kept, room = [], EVENTS
    for name, events in reversed(sessions):
        if room <= 0:
            break
        events = events[-room:]
        kept.append((name, events))
        room -= len(events)
    return kept[::-1]


def _read_log(path: Path) -> list[dict] | None:
    """A session's events, or None if its log can't be read."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    events = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event") not in (*TRACE, *SNAPSHOTS, *PRESENCE):  # for sessions reading the log
            events.append(event)
    return events


def read_docs(path: str | None) -> str | None:
    """An app's README, as its hello names it, then each text file it links
    in its own folder or below, once, in the order it links them: at most
    DOCS_LENGTH characters in all, or None. Only the README's links are
    followed, not those of the docs it links, and not links in code."""
    if not path or Path(path).suffix.lower() not in DOCS_SUFFIXES:
        return None
    readme = Path(path).expanduser()
    text = _read_text(readme, DOCS_LENGTH + 1)
    if text is None:
        return None
    folder = readme.resolve().parent
    seen = {readme.resolve()}
    for target in _LINK.findall(_CODE.sub("", text)):
        if len(text) > DOCS_LENGTH:
            break
        if ":" in target or target.startswith(("/", "~")) or Path(target).suffix.lower() not in DOCS_SUFFIXES:
            continue
        doc = (folder / target).resolve()
        if doc in seen or not doc.is_relative_to(folder):
            continue
        seen.add(doc)
        part = _read_text(doc, DOCS_LENGTH + 1 - len(text))
        if part is not None:
            text += f"\n\n(Linked from the README: {doc.relative_to(folder)})\n{part}"
    return text if len(text) <= DOCS_LENGTH else text[:DOCS_LENGTH] + "\n(cut here)"


def _read_text(path: Path, length: int) -> str | None:
    """At most `length` characters of a file, or None if it can't be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(length)
    except OSError:
        return None


class Context:
    """What Claude has been told in its session, so that each message tells
    it only what's new: the app on the strip (its hello and README), the
    settings, and the event log."""

    def __init__(self) -> None:
        self.hellos: set[str] = set()
        """The hellos told, each as JSON."""
        self.app: str | None = None
        """The app on the strip, as Claude last heard."""
        self.settings: dict[tuple, str] = {}
        """Each setting's value as told, as JSON, by (group, key)."""
        self.events = 0
        """How many of this session's events Claude has had."""
        self.overviews: dict[str, str] = {}
        """Each app's overview as told, as JSON, by the app."""
        self.others: dict[str, str] = {}
        """Each other app's keys, commands and help as told, as JSON."""
        self.work: dict[str, str] = {}
        """Each project's open work items as told, as JSON."""

    def news(
        self, peer: Peer | None, groups: list[Group], current: Path | None, fresh: bool,
        others: list[AppDocs] | None = None, projects: list[Project] | None = None,
    ) -> list[str]:
        """What to tell Claude: everything if its session is `fresh`, else
        what's changed since its last message. `peer` is the app on the
        strip, `current` this session's event log, `others` the other apps
        hill-ops knows and `projects` those Claude can file work items in."""
        if fresh:
            self.__init__()
        lines = [
            *self._app(peer), *self._others(peer, others or []), *self._overview(peer), *self._work(projects or []),
            *self._settings(groups), *self._events(current, fresh),
        ]
        return lines if fresh or not lines else ["Since your last message:", *lines]

    def _app(self, peer: Peer | None) -> list[str]:
        if peer is None:
            return []
        hello = json.dumps([peer.app, peer.keys, peer.commands, peer.help, peer.docs], default=str)
        if hello in self.hellos:
            lines = [] if peer.app == self.app else [f"\nThe app on the strip: {peer.app} again."]
        else:
            self.hellos.add(hello)
            lines = _hello(peer)
        self.app = peer.app
        return lines

    def _others(self, peer: Peer | None, others: list[AppDocs]) -> list[str]:
        lines = []
        for docs in others:
            if peer is not None and docs.app == peer.app:
                continue
            told = json.dumps([docs.keys, docs.commands, docs.help], default=str)
            if self.others.get(docs.app) == told:
                continue
            self.others[docs.app] = told
            lines += _docs_lines(docs)
        return lines

    def _work(self, projects: list[Project]) -> list[str]:
        lines = self._making(projects)
        for project in projects:
            if not project.made:
                continue
            items = open_items(project)
            told = json.dumps([[i.number, i.status, i.title, i.goal] for i in items])
            if self.work.get(project.name) == told:
                continue
            self.work[project.name] = told
            lines += _work_lines(project, items)
        return lines

    def _making(self, projects: list[Project]) -> list[str]:
        """That hill-ops can make projects, once, and each folder that isn't
        one yet, once until it is one."""
        if not can_make_projects():
            return []
        lines = []
        if self.work.get("") is None:
            self.work[""] = "told"
            lines.append(
                "\nhill-ops can make a project of ~/projects with new-project: offer {\"project\": …} when they "
                "want to file in a folder that isn't a project yet or in a project that doesn't exist."
            )
        for project in projects:
            if project.made or self.work.get(project.name) == "unmade":
                continue
            self.work[project.name] = "unmade"
            lines.append(
                f"- {project.name}, a folder of ~/projects with a work folder, isn't a project yet (no repo): "
                "nothing can be filed in it until it is one."
            )
        return lines

    def _overview(self, peer: Peer | None) -> list[str]:
        if peer is None or peer.overview is None:
            return []
        told = json.dumps(peer.overview, sort_keys=True, default=str)
        if self.overviews.get(peer.app) == told:
            return []
        self.overviews[peer.app] = told
        return _overview_lines(peer.app, peer.overview)

    def _settings(self, groups: list[Group]) -> list[str]:
        lines = []
        for group in groups:
            rows = []
            for setting in group.settings:
                value, told = _value(group, setting), self.settings.get((group.id, setting.key))
                if value == told:
                    continue
                self.settings[(group.id, setting.key)] = value
                if told is None:
                    choices = ", ".join(json.dumps(c, default=str) for c in setting.options())
                    rows.append(f'- key {json.dumps(list(setting.key))} "{setting.label}" is {value}; choices {choices}: {setting.help}')
                else:
                    rows.append(f'- key {json.dumps(list(setting.key))} "{setting.label}" is now {value}')
            if rows:
                lines += [f'\nSettings group "{group.id}" ({group.name}):', *rows]
        return lines

    def _events(self, current: Path | None, fresh: bool) -> list[str]:
        mine = (_read_log(current) or []) if current is not None else []
        if fresh:
            self.events = len(mine)
            sessions = [(name, events) for name, events in read_sessions(current) if events]
            if not sessions:
                return ["\nThe event log: nothing yet."]
            lines = ["\nThe event log (time, event, app, details), oldest session first:"]
            for name, events in sessions:
                lines.append(f"# Session {name}")
                lines += [_event_line(e) for e in events]
            return lines
        new, self.events = mine[self.events:], len(mine)
        return ["\nNew in the event log:", *[_event_line(e) for e in new[-EVENTS:]]] if new else []


def _hello(peer: Peer) -> list[str]:
    """What the app said in hello, and its README."""
    lines = [f"\nThe app on the strip: {peer.app}"]
    if peer.keys:
        lines.append("Its keys for the whole app: " + "; ".join(f"{k[0]} {k[1]}".strip() for k in peer.keys))
    if peer.commands:
        lines.append("Its commands:")
        lines += [f"- {c[0]} {c[1] if len(c) > 1 else ''}: {c[2] if len(c) > 2 else ''}" for c in peer.commands]
    for title, entries in peer.help:
        lines.append(f"Its help, {title}:")
        lines += [f"- {e[0]}: {e[1]}" for e in entries if isinstance(e, list) and len(e) >= 2]
    if docs := read_docs(peer.docs):
        lines += ["Its README, then the docs it links, up to (end of the README):", docs.rstrip(), "(end of the README)"]
    return lines


def _docs_lines(docs: AppDocs) -> list[str]:
    """Another app's keys, commands and help, as it last said hello: what
    Claude needs to say where something is, though it's not on the strip."""
    lines = [f"\nAnother app hill-ops knows, not on the strip now: {docs.app}"]
    if docs.keys:
        lines.append("Its keys for the whole app: " + "; ".join(f"{k[0]} {k[1]}".strip() for k in docs.keys if len(k) > 1))
    if docs.commands:
        lines.append("Its commands: " + "; ".join(
            f"{c[0]} {c[1] if len(c) > 1 else ''}".strip() + (f" ({c[2]})" if len(c) > 2 and c[2] else "") for c in docs.commands if c
        ))
    for section in docs.help:
        if len(section) > 1 and isinstance(section[1], list):
            lines.append(f"Its help, {section[0]}: " + "; ".join(f"{e[0]} {e[1]}" for e in section[1] if isinstance(e, list) and len(e) >= 2))
    return lines


def _work_lines(project: Project, items: list[Item]) -> list[str]:
    """A project's open work items, as Claude reads them: with the start of
    their Goal, or for a brief project their title alone."""
    lines = [f"\nOpen work items of {project.name}, which you can file in, as they are now:"]
    lines += [
        f"- {project.name} {i.number} ({i.status}): {i.title}" if project.brief
        else f"- {project.name} {i.number} ({i.status}): {i.title}. {i.goal}".rstrip()
        for i in items
    ]
    if not items:
        lines.append("- none")
    return lines


def _overview_lines(app: str, overview: dict) -> list[str]:
    """An app's overview as Claude reads it: a line each, with its id."""
    title = str(overview.get("title") or "Overview")
    lines = [f"\n{app}'s {title}, the panel's first tab, as it is now ({overview.get('where') or ''}):"]
    if overview.get("focus"):
        lines.append(f"Their focus: {' '.join(str(overview['focus']).split())}")
    for line in overview.get("lines") or []:
        if not isinstance(line, dict) or not line.get("id") or line.get("separator"):
            continue
        text = line.get("text")
        if isinstance(text, list):
            text = "".join(str(span[0]) for span in text if isinstance(span, list) and span)
        help = line.get("help")
        if isinstance(help, list):  # spans, as a text is (hill work/185)
            help = "".join(str(span[0]) for span in help if isinstance(span, list) and span)
        help = f" ({' '.join(str(help).split())})" if help else ""  # its parts on one row
        lines.append(f"- id {json.dumps(str(line['id']))}: {' '.join(str(text or '').split())}{help}")
    if len(lines) == 1:
        lines.append(f"- nothing: {overview.get('empty') or 'no lines'}")
    return lines


def _value(group: Group, setting: Setting) -> str:
    try:
        return json.dumps(group.value(setting), default=str)
    except (StoreError, OSError):
        return "unreadable"


def _event_line(event: dict) -> str:
    details = " ".join(
        f"{k}={json.dumps(v, ensure_ascii=False, default=str)}"
        for k, v in event.items() if k not in ("time", "event", "app") and v is not None
    )
    parts = (str(event.get("time") or "")[11:19], str(event.get("event") or ""), str(event.get("app") or ""), details)
    return " ".join(p for p in parts if p)


def tip_prompt(why: str | None, news: list[str]) -> str:
    """A message asking Claude for a tip, with what's new (Context.news):
    `why` says who asked and where, such as "asked in the help, on Map";
    None for the tip offered once a session on the strip's line."""
    first = f"Tip, {why}." if why else "Tip, unasked: the one offered once a session on the strip's line, a while after it starts."
    return "\n".join([first, *(news or ["Nothing new since your last message."])])


def question_prompt(question: str, news: list[str]) -> str:
    """A message with your question, after what's new (Context.news)."""
    return "\n".join(["Question.", *news, "", f"Their question: {question}"])


def closing_prompt(news: list[str]) -> str:
    """A message saying they're closing the conversation, after what's new."""
    return "\n".join(["Closing.", *news])


def parse_tip(text: str, groups: list[Group], sections: list[str], commands: list | None = None) -> Answer | None:
    """The tip in Claude's answer, or None. A setting is kept only if it's
    one of `groups`' with one of its own choices, other than its value now;
    a command only if it's one of `commands` (the app's, as in hello); a
    help section only if it's one of `sections`."""
    start, end = text.find("{"), text.rfind("}")
    try:
        answer = json.loads(text[start:end + 1]) if 0 <= start < end else None
    except ValueError:
        return None
    if not isinstance(answer, dict) or not isinstance(answer.get("tip"), str) or not answer["tip"].strip():
        return None
    tip = " ".join(answer["tip"].split())
    if len(tip) > TIP_LENGTH:
        tip = tip[:TIP_LENGTH - 1].rstrip() + "…"
    return Answer(tip, *_offer(answer, groups, sections, commands, [], making=False))


def parse_answer(
    text: str, groups: list[Group], sections: list[str], commands: list | None = None, projects: list[Project] | None = None,
) -> Answer:
    """Claude's answer to a question, and what it offers, from the JSON
    object it may end with: a setting, a command, a section of the help or a
    setting to show, kept as parse_tip keeps them, a work item to file in
    one of `projects`, or a project to make (never one of them already). An
    offer it can't take is `dropped`, with why."""
    body, offer, unreadable = _split(text)
    projects = projects or []
    answer = Answer(body, *_offer(offer or {}, groups, sections, commands, projects))
    if answer.offer is None and offer is not None:
        answer.dropped = _dropped(offer, sections, commands or [], projects)
    elif answer.offer is None and unreadable:
        answer.dropped = ("unreadable", "its JSON doesn't parse")
    if not answer.text and answer.offer:
        answer.text = answer.offer[:1].upper() + answer.offer[1:] + "?"
    return answer


def shown(text: str) -> str:
    """An answer as it shows while it comes: what may be the start of the
    JSON object it ends with, or of a code fence around it, stays out."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("{", "```")):
            return "\n".join(lines[:i]).strip()
    return text.strip()


def _split(text: str) -> tuple[str, dict | None, bool]:
    """An answer's text, the JSON object it ends with, if any, and whether a
    line that starts one ({") near the end doesn't parse. The object is on a
    line of its own or over at most OFFER_LINES, in a code fence or not, and
    at most AFTER_OFFER lines of text without braces may follow it ("Ret
    files it in demo."), which stay in the text. Anything else, such as an
    example with more said after it, is text."""
    lines = text.rstrip().split("\n")
    unreadable = False
    for start in range(len(lines) - 1, max(len(lines) - OFFER_LINES - AFTER_OFFER - 6, -1), -1):
        line = lines[start].lstrip()
        if not line.startswith("{"):
            continue
        rest = "\n".join(lines[start:]).lstrip()
        try:
            found, end = json.JSONDecoder().raw_decode(rest)
        except ValueError:
            unreadable = unreadable or line.startswith('{"')
            continue
        after = [a.strip() for a in rest[end:].split("\n")]
        after = [a for a in after[1:] if not a.startswith("```")] if not after[0] else None
        said = [a for a in after or [] if a]
        if (
            not isinstance(found, dict) or after is None or len(said) > AFTER_OFFER
            or any("{" in a or "}" in a for a in said) or rest[:end].count("\n") >= OFFER_LINES
        ):
            continue
        while start and lines[start - 1].strip().startswith("```"):
            start -= 1
        body = "\n".join(lines[:start]).strip()
        return "\n".join(p for p in (body, "\n".join(said)) if p), found, False
    return text.strip(), None, unreadable


def _offer(
    found: dict, groups: list[Group], sections: list[str], commands: list | None, projects: list[Project],
    making: bool = True,
) -> tuple[Any, ...]:
    """The one offer in what Claude answered, as (setting, help, command,
    show, work, project): a setting first, then a command, a section of the
    help, a setting to show, a work item, and, if `making`, a project to make."""
    if (setting := _setting(found.get("setting"), groups)) is not None:
        return setting, None, None, None, None, None
    if (line := _command(found.get("command"), commands or [])) is not None:
        return None, None, line, None, None, None
    if (section := _section(found.get("help"), sections)) is not None:
        return None, section, None, None, None, None
    if (show := _shown_setting(found.get("show"), groups)) is not None:
        return None, None, None, show, None, None
    if (draft := _draft(found.get("work"), projects, commands or [])) is not None:
        return None, None, None, None, draft, None
    return None, None, None, None, None, _making(found.get("project"), projects, commands or []) if making else None


def _dropped(found: dict, sections: list[str], commands: list, projects: list[Project]) -> tuple[str, str]:
    """Why hill-ops can't take what Claude offered, in _offer's order: the
    first key it names, and why, in words; "unknown" if it names none."""
    if "setting" in found:
        return "setting", "no such setting, or no change to one of its choices"
    if "command" in found:
        word = str(found["command"]).strip().removeprefix(":").partition(" ")[0] or "it"
        return "command", f"{word} isn't one of the app's commands"
    if "help" in found:
        return "help", f"the help has no section {found['help']}"
    if "show" in found:
        return "show", "no such setting"
    if "work" in found:
        proposed = found["work"]
        name = proposed.get("project") if isinstance(proposed, dict) else None
        if isinstance(proposed, dict) and not any(p.made and p.name == name for p in projects):
            return "work", f"no project {name} to file in"
        return "work", "no title or no goal"
    if "project" in found:
        proposed = found["project"]
        name = proposed.get("name") if isinstance(proposed, dict) else None
        if not can_make_projects():
            return "project", "new-project isn't there to make it"
        if any(p.made and p.name == name for p in projects):
            return "project", f"{name} is a project already"
        return "project", "not a name new-project takes, or it doesn't say what it is"
    return "unknown", "it names no offer hill-ops knows"


def replies_path() -> Path:
    """Where keep_reply keeps Claude's raw replies: in the state folder,
    apart from the event log, which Claude reads and keeps no question."""
    return state_home() / "claude-replies.jsonl"


def keep_reply(path: Path, app: str | None, kind: str, question: str | None, reply: str) -> None:
    """Keep one of Claude's raw replies, as it came, for audit: a JSON line
    with its time, app, kind ("question", "closing", "tip"), your question
    and the reply, in a file only you can read, the latest REPLIES_KEPT."""
    from datetime import datetime, timezone

    row = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "app": app, "kind": kind,
           "question": question, "reply": reply}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    lines = [*lines, json.dumps(row, ensure_ascii=False)][-REPLIES_KEPT:]
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(f"{path.name}.{os.getpid()}.new")
    fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(fresh, path)


def _shown_setting(proposed: Any, groups: list[Group]) -> tuple[Group, Setting] | None:
    if not isinstance(proposed, dict):
        return None
    key = proposed.get("key")
    key = [key] if isinstance(key, str) else key
    for group in groups:
        for setting in group.settings if group.id == proposed.get("group") else []:
            if list(setting.key) == key:
                return group, setting
    return None


def _draft(proposed: Any, projects: list[Project], commands: list) -> Draft | None:
    """A work item Claude offers, if it names a project hill-ops can file in,
    with a title and a goal; to work on at once only if the app has a
    `work` command among `commands`."""
    if not isinstance(proposed, dict):
        return None
    project = next((p for p in projects if p.made and p.name == proposed.get("project")), None)
    title, goal, done, gist = (proposed.get(k) for k in ("title", "goal", "done_when", "gist"))
    if project is None or not isinstance(title, str) or not title.strip() or not isinstance(goal, str) or not goal.strip():
        return None
    work_on = proposed.get("work_on") is True and any(c and c[0] == "work" for c in commands)
    return Draft(
        project, clean_title(title), goal.strip(), done.strip() if isinstance(done, str) else "",
        " ".join(gist.split()) if isinstance(gist, str) else "", work_on,
    )


def _making(proposed: Any, projects: list[Project], commands: list) -> Making | None:
    """A project Claude offers to make, if new-project is there to make it,
    its name is one new-project takes and no project has, and it says what
    it is; with the work item to file in it, if it drafted one. `where` only
    has to be a word: new-project knows the machines, and refuses any other."""
    if not isinstance(proposed, dict) or not can_make_projects():
        return None
    name, what, where = proposed.get("name"), proposed.get("what"), proposed.get("where", "both")
    if not isinstance(name, str) or not PROJECT_NAME.match(name) or any(p.made and p.name == name for p in projects):
        return None
    if not isinstance(what, str) or not what.strip() or not isinstance(where, str) or not MACHINE.fullmatch(where):
        return None
    folder = projects_dir() / name
    item = proposed.get("work")
    draft = _draft({**item, "project": name}, [Project(name, folder / "work", folder, brief=True)], commands) if isinstance(item, dict) else None
    return Making(name, " ".join(what.split()), where, draft)


def _command(proposed: Any, commands: list) -> str | None:
    """A command line Claude offers, if its first word names one of
    `commands`; without a leading ":", and on one line."""
    if not isinstance(proposed, str):
        return None
    line = " ".join(proposed.strip().removeprefix(":").split())
    names = {c[0] for c in commands if isinstance(c, (list, tuple)) and c and isinstance(c[0], str)}
    return line if line.partition(" ")[0] in names else None


def _setting(proposed: Any, groups: list[Group]) -> tuple[Group, Setting, Any] | None:
    if not isinstance(proposed, dict):
        return None
    key, value = proposed.get("key"), proposed.get("value")
    key = [key] if isinstance(key, str) else key
    for group in groups:
        for setting in group.settings if group.id == proposed.get("group") else []:
            if list(setting.key) != key:
                continue
            try:
                current = group.value(setting)
            except (StoreError, OSError):
                return None
            # True == 1 in Python: a value must be one of the choices, type and all.
            offered = any(type(c) is type(value) and c == value for c in setting.options())
            return (group, setting, value) if offered and value != current else None
    return None


def _section(title: Any, sections: list[str]) -> str | None:
    if not isinstance(title, str):
        return None
    return next((s for s in sections if s.casefold() == title.strip().casefold()), None)
