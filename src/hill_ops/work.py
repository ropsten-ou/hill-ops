"""Work items, for Claude in the strip: the open ones of each project it can
file in, and a new one filed when what you want doesn't exist yet.

A project is hill-ops itself, an app whose profile names a work folder
(`work = "~/projects/hill/work"`), or, where `~/projects/new-item` exists,
each repo in `~/projects` with a `work/` folder. Where `~/projects/new-project`
exists too, a folder there with `work/` and no repo is listed as not a project
yet, never filed in, and `make_project` runs new-project, which makes it one
(or a new one): its repo, its GitHub repo and its row in the projects table,
pushed. hill-ops never makes a project by itself. An item is a Markdown file
there, `NNN-slug.md`, with `status:`, `since:` and `created:` frontmatter, a
title and the sections Goal, Notes and Done when; the folder's README lists
the open ones, a line each. In a repo of `~/projects`, `new-item` claims the
number, writes the item and its README line, commits them and pushes them
at once, in one commit; the Goal and Done when the strip's Claude proposed,
and the conversation's gist, go in its Notes through `--notes`, as facts,
and hill-ops never edits the item after: its Goal and plan are its own
session's (work/056). Elsewhere hill-ops writes
the item, with its Goal and Done when, and its line, and never commits:
the item's own session, or you, does.

An item filed through new-item adds a row to `~/projects/goes/<host>.jsonl`,
`{at, kind: "filed", item}`, `item` its path from ~/projects, beside
palace's go rows: filing is your input (you take Claude's offer), credited
by its item (hill work/129). ~/projects/sync commits that file.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

CLOSED = ("done", "dropped")
"""The statuses of items that are over."""
GOAL_LENGTH = 200
"""How much of an item's Goal Claude reads."""
TITLE_LENGTH = 80
DRAFTED = "- Goal, as the strip's conversation put it: "
"""The Notes line of the Goal the strip's Claude drafted, filed through
new-item; Claude reads it as the Goal until the item's session writes one."""
NEW_ITEM_WAIT = 480
"""How long new-item may take: a fetch, then up to three rounds of push
and fetch when origin moves on, at 60 seconds each (~/projects/sync's
NET_TIMEOUT)."""
NEW_PROJECT_WAIT = 600
"""How long new-project may take: gh makes the GitHub repo, git pushes the
project, then the projects repo is fetched, brought up to origin and pushed."""
PROJECT_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MACHINE = re.compile(r"[a-z]+")  # new-project's --where: both, or one machine's name
"""A project's folder, as new-project takes it: lowercase words joined by -."""


@dataclass(frozen=True)
class Project:
    """A project hill-ops can file work items in: its name and its work folder."""

    name: str
    folder: Path
    repo: Path | None = None
    """The repo `new-item` files in, for a project of `~/projects`."""
    brief: bool = False
    """Claude hears only the number, status and title of its items, so
    that its first message stays short with every project's."""
    made: bool = True
    """False for a folder of `~/projects` with `work/` and no repo: not a
    project yet, never filed in until new-project makes it one."""


@dataclass(frozen=True)
class Made:
    """A project new-project made, or finished: its folder, and what it said
    became of it ("pushed", "no GitHub repo: …", "not in the table: …")."""

    folder: Path
    note: str


@dataclass(frozen=True)
class Filed:
    """A work item filed: its file, and what became of it in git."""

    path: Path
    note: str
    """new-item's ("pushed", "not pushed: …"), and what went wrong after;
    "not committed" where hill-ops wrote it alone."""


@dataclass(frozen=True)
class Item:
    """A work item, as Claude reads it: its number, file, status, title
    and the start of its Goal."""

    number: str
    file: str
    status: str
    title: str
    goal: str


def hill_project() -> Project | None:
    """hill-ops's own work folder: $HILL_WORK_DIR, else its repo's, when
    hill-ops runs from its repo."""
    env = os.environ.get("HILL_WORK_DIR")
    folder = Path(env) if env else Path(__file__).resolve().parents[2] / "work"
    return Project("hill-ops", folder) if folder.is_dir() else None


def projects_dir() -> Path:
    """Where the projects are: $HILL_PROJECTS_DIR, else ~/projects."""
    return Path(os.environ.get("HILL_PROJECTS_DIR") or Path.home() / "projects")


def desk_projects() -> list[Project]:
    """Each repo in ~/projects with a `work/` folder, by name, and, where
    ~/projects/new-project can make them projects, each folder with `work/`
    and no repo, not `made`; none without ~/projects/new-item, which claims
    their numbers."""
    root = projects_dir()
    if not (root / "new-item").is_file():
        return []
    unmade = can_make_projects()
    found = []
    for d in sorted(root.iterdir()):
        if not (d / "work").is_dir():
            continue
        if (d / ".git").exists():
            found.append(Project(d.name, d / "work", d, brief=True))
        elif unmade:
            found.append(Project(d.name, d / "work", None, brief=True, made=False))
    return found


def can_make_projects() -> bool:
    """Whether ~/projects/new-project is there to make projects with."""
    return (projects_dir() / "new-project").is_file()


def make_project(name: str, what: str, where: str = "both") -> Made:
    """Make `name` a project of ~/projects, or finish one half made, with
    new-project: `what` it is, for its row in the table, and `where`, both
    or one machine. Its last line says what became of it; that line is the
    OSError's when it refused or failed (exit 2 or 1), and the note when it
    made the project, pushed or not. Blocks while it pushes."""
    try:
        done = subprocess.run(
            [str(projects_dir() / "new-project"), name, "--what", what, "--where", where],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=NEW_PROJECT_WAIT,
        )
    except subprocess.TimeoutExpired:
        raise OSError(f"new-project took too long; run it again to finish {name}") from None
    said = done.stdout.strip().splitlines()[-1:] or [""]
    folder, _, note = said[0].partition(": ")
    if done.returncode or not note:
        raise OSError(note or done.stderr.strip() or f"new-project ended with {done.returncode}")
    return Made(Path(folder), note)


def open_items(project: Project) -> list[Item]:
    """The project's items that aren't done or dropped, by number; a file
    that can't be read is skipped."""
    items = []
    for path in sorted(project.folder.glob("[0-9][0-9][0-9]-*.md")):
        try:
            item = read_item(path)
        except OSError:
            continue
        if item.status not in CLOSED:
            items.append(item)
    return items


def read_item(path: Path) -> Item:
    text = path.read_text(encoding="utf-8", errors="replace")
    status = re.search(r"^status:\s*(\S+)", text, re.M)
    title = re.search(r"^# (.+)$", text, re.M)
    goal = re.search(r"^## Goal\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    goal_text = " ".join(goal.group(1).split()) if goal else ""
    if not goal_text and (drafted := re.search(rf"^{re.escape(DRAFTED)}(.+)$", text, re.M)):
        goal_text = drafted.group(1).strip()  # filed from the strip, its Goal not written yet (work/056)
    if len(goal_text) > GOAL_LENGTH:
        goal_text = goal_text[:GOAL_LENGTH - 1].rstrip() + "…"
    return Item(path.name[:3], path.name, status.group(1) if status else "", title.group(1).strip() if title else "", goal_text)


def slug(title: str) -> str:
    """A file name's words from a title: lower case, letters and digits, by hyphens, at most six words."""
    words = re.findall(r"[a-z0-9]+", title.casefold())
    return "-".join(words[:6]) or "item"


def file_item(
    project: Project, title: str, goal: str, done_when: str, app: str | None, today: date | None = None, gist: str = "",
) -> Filed:
    """File a new open item and its line in the folder's README: through
    new-item in a project of ~/projects, else numbered after the last and
    not committed. The `gist` of the conversation, if any, is a line in its
    Notes. Raises OSError if no item was made; once new-item made one, its
    note says what became of it in git ("pushed", "not pushed: …"). Blocks
    while new-item fetches and pushes."""
    if not project.made:
        raise OSError(f"{project.name} isn't a project yet: make it one first")
    today = today or date.today()
    where = f"on {app}" if app else "with no app on the channel"
    talk = f"- {today}: from the strip's conversation: {' '.join(gist.split())}\n" if gist.strip() else ""
    if project.repo is not None and (new_item := projects_dir() / "new-item").is_file():
        return _claim(new_item, project, title, goal, done_when, where, today, talk)
    numbers = [int(p.name[:3]) for p in project.folder.glob("[0-9][0-9][0-9]-*") if p.name[:3].isdigit()]
    number = f"{max(numbers, default=0) + 1:03d}"
    path = project.folder / f"{number}-{slug(title)}.md"
    text = (
        f"---\nstatus: open\nsince: {today}\ncreated: {today}\n---\n# {title}\n\n"
        f"## Goal\n{goal}\n\n"
        f"## Notes\n- {today}: filed from hill-ops's strip by Claude, {where}; not committed yet.\n{talk}\n"
        f"## Done when\n{done_when or 'To decide.'}\n"
    )
    with open(path, "x", encoding="utf-8") as f:
        f.write(text)
    _list(project.folder / "README.md", f"- [{number}]({path.name}) open: {title}")
    return Filed(path, "not committed")


def _claim(
    new_item: Path, project: Project, title: str, goal: str, done_when: str, where: str, today: date, talk: str,
) -> Filed:
    """new-item claims the number, writes the item and its README line, and
    commits and pushes them, in one commit; what the strip knows goes in
    through `--notes`, as facts in the Notes: where it was filed, the Goal
    and Done when its Claude proposed, the conversation's gist. The Goal and
    the plan are the item's own session's (work/056), so
    hill-ops never edits the item after new-item filed it."""
    repo = project.repo
    assert repo is not None
    lines = [f"- {today}: filed from hill-ops's strip by Claude, {where}."]
    lines.append(f"{DRAFTED}{' '.join(goal.split())}")
    if done_when.strip():
        lines.append(f"- Done when, as it put it: {' '.join(done_when.split())}")
    with tempfile.TemporaryDirectory() as folder:
        notes = Path(folder) / "notes.md"
        notes.write_text("\n".join(lines) + "\n" + talk, encoding="utf-8")
        try:
            done = subprocess.run(
                [str(new_item), str(repo), slug(title), "--title", title, "--notes", str(notes)],
                capture_output=True, text=True, timeout=NEW_ITEM_WAIT,
            )
        except subprocess.TimeoutExpired:
            raise OSError(f"new-item took too long; look in {project.folder} for an item it may have made") from None
    said = done.stdout.strip().splitlines()[-1:] or [""]
    path, _, note = said[0].partition(": ")
    if done.returncode or not path:
        raise OSError((done.stderr or done.stdout).strip() or f"new-item ended with {done.returncode}")
    path = Path(path)
    _record_filed(path)
    return Filed(path, note)


def _this_host() -> str:
    """This machine's name as ~/projects's scripts write it: `mac` on macOS,
    else the host's short name (palace's go.this_host)."""
    return "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]


def _record_filed(path: Path) -> None:
    """Add `{at, kind: "filed", item}` to ~/projects/goes/<host>.jsonl for
    an item new-item filed at `path`; nothing for a path that isn't
    `<project>/work/<file>` under ~/projects, nor where the row can't be
    written, which never stops the filing."""
    root = projects_dir()
    try:
        item = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return
    parts = item.split("/")
    if len(parts) != 3 or parts[1] != "work":
        return
    row = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": "filed", "item": item}
    try:
        (root / "goes").mkdir(exist_ok=True)
        with (root / "goes" / f"{_this_host()}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


def _list(readme: Path, line: str) -> None:
    """Add the item's line to the README's open list, the part before its first
    `## ` heading (`## Recurring` and the like come after it): after the list's
    last item and that item's indented lines, or, with no item yet, before the
    heading, or at the end."""
    try:
        lines = readme.read_text(encoding="utf-8").split("\n")
    except FileNotFoundError:
        lines = ["# Work items", "", "Open items, one per file in this folder.", ""]
    end = next((i for i, text in enumerate(lines) if text.startswith("## ")), len(lines))
    last = max((i for i, text in enumerate(lines[:end]) if text.startswith("- [")), default=None)
    if last is not None:
        while last + 1 < end and lines[last + 1][:1].isspace():
            last += 1
        lines.insert(last + 1, line)
    elif end < len(lines):
        start = end
        while start and not lines[start - 1].strip():
            start -= 1
        lines[start:end] = ["", line, ""]
    else:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", line, ""]
    readme.write_text("\n".join(lines), encoding="utf-8")


def clean_title(title: str) -> str:
    title = " ".join(title.split()).rstrip(".")
    return title if len(title) <= TITLE_LENGTH else title[:TITLE_LENGTH - 1].rstrip() + "…"
