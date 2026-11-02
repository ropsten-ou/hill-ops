"""Work items, for Claude in the strip: the open ones of each project it can
file in, and a new one filed when what you want doesn't exist yet.

A project is hill-ops itself, an app whose profile names a work folder
(`work = "~/projects/hill/work"`), or, where `~/projects/new-item` exists,
each repo in `~/projects` with a `work/` folder. An item is a Markdown file
there, `NNN-slug.md`, with `status:`, `since:` and `created:` frontmatter, a
title and the sections Goal, Notes and Done when; the folder's README lists
the open ones, a line each. In a repo of `~/projects`, `new-item` claims the
number, commits the item and pushes it at once; hill-ops then writes the
Goal, Notes and Done when and the README's line, commits them and pushes
them too. Elsewhere hill-ops writes the item and its line, and never
commits: the item's own session, or you, does.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

CLOSED = ("done", "dropped")
"""The statuses of items that are over."""
GOAL_LENGTH = 200
"""How much of an item's Goal Claude reads."""
TITLE_LENGTH = 80
GIT_WAIT = 120
"""How long a git command, a push included, may take."""
NEW_ITEM_WAIT = 480
"""How long new-item may take: a fetch, then up to three rounds of push
and fetch when origin moves on, at 60 seconds each (~/projects/sync's
NET_TIMEOUT)."""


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
    """Each repo in ~/projects with a `work/` folder, by name; none without
    ~/projects/new-item, which claims their numbers."""
    root = projects_dir()
    if not (root / "new-item").is_file():
        return []
    return [
        Project(d.name, d / "work", d, brief=True)
        for d in sorted(root.iterdir()) if (d / "work").is_dir() and (d / ".git").exists()
    ]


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
    goal = re.search(r"^## Goal\n(.+?)(?:\n## |\Z)", text, re.M | re.S)
    goal_text = " ".join(goal.group(1).split()) if goal else ""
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
    Notes. Raises OSError if no item was made; once new-item made one, what
    went wrong after is in the note. Blocks while new-item fetches and
    pushes."""
    today = today or date.today()
    where = f"on {app}" if app else "with no app on the channel"
    talk = f"- {today}: from the strip's conversation: {gist}\n" if gist else ""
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
    """new-item claims the number and commits and pushes the bare item; then
    its Goal, Notes, Done when and README line, committed, and pushed when
    the item was. The README's line stays uncommitted when the file holds
    other changes, which aren't ours to commit."""
    repo = project.repo
    assert repo is not None
    try:
        done = subprocess.run(
            [str(new_item), str(repo), slug(title), "--title", title],
            capture_output=True, text=True, timeout=NEW_ITEM_WAIT,
        )
    except subprocess.TimeoutExpired:
        raise OSError(f"new-item took too long; look in {project.folder} for an item it may have made") from None
    said = done.stdout.strip().splitlines()[-1:] or [""]
    path, _, note = said[0].partition(": ")
    if done.returncode or not path:
        raise OSError((done.stderr or done.stdout).strip() or f"new-item ended with {done.returncode}")
    path = Path(path)
    readme = project.folder / "README.md"
    try:
        text = path.read_text(encoding="utf-8")
        text = re.sub(r"^next: .*$", "next: Write the plan.", text, count=1, flags=re.M)
        text = text.replace("## Goal\n", f"## Goal\n{goal}\n", 1)
        text = re.sub(r"(## Notes\n(?:- .*\n)*)", lambda m: f"{m.group(1)}- {today}: filed from hill-ops's strip by Claude, {where}.\n{talk}", text, count=1)
        text = text.replace("## Done when\n", f"## Done when\n{done_when or 'To decide.'}\n", 1)
        path.write_text(text, encoding="utf-8")
        listed = _git(repo, "diff", "--quiet", "--", str(readme)).returncode == 0
        _list(readme, f"- [{path.name[:3]}]({path.name}) open: {title}")
        files = [str(path), *([str(readme)] if listed else [])]
        if _git(repo, "add", "--", *files).returncode or _git(
            repo, "commit", "-q", "-m", f"work/{path.name[:3]}: its Goal and Done when, filed from hill-ops's strip", "--", *files,
        ).returncode:
            return Filed(path, f"{note}; its Goal is written, not committed")
    except (OSError, subprocess.TimeoutExpired) as e:
        return Filed(path, f"{note}; its Goal isn't written: {e}")
    if not listed:
        note += "; its line in work/README.md isn't committed: the file has other changes"
    if note.startswith("pushed"):
        try:
            pushed = _git(repo, "push", "-q").returncode == 0
        except subprocess.TimeoutExpired:
            pushed = False
        if not pushed:
            note += "; its Goal isn't pushed yet"
    return Filed(path, note)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=GIT_WAIT)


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
