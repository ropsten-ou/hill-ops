"""`hill-ops running APP REPO COMMIT`: whether the running hill-ops, or the
app in it, holds COMMIT, read from the version its event log keeps (work/052).
A live check reads it, so "restarted onto the fix" is read, not reported.

The log read is the newest one with a `start` and no `end` after it: the
hill-ops running now (one that crashed leaves no `end`, and counts until a
newer one starts). APP `hill-ops` reads the version of that `start`; any
other app the last `hello` from it after the start, so a restart of the app
alone counts. The version is a `git describe --always --dirty`: `-dirty` is
dropped, since a checkout nearly always holds a work item's `session:` line,
and COMMIT is held when it is an ancestor of the version in REPO.

Exit 0 held, 2 not yet (no hill-ops running, or a version without COMMIT),
3 can't read (no version, or one REPO doesn't know), as ./fix-live's; one
line of output either way, the evidence a live check quotes."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .events import log_dir

HELD, NOT_YET, UNREADABLE = 0, 2, 3


def _rows(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _current() -> tuple[Path, list[dict]] | None:
    """The newest log whose last `start` has no `end` after it, and its rows from that start."""
    for path in sorted(log_dir().glob("*.jsonl"), reverse=True):
        rows = _rows(path)
        starts = [i for i, row in enumerate(rows) if row.get("event") == "start"]
        if starts and not any(row.get("event") == "end" for row in rows[starts[-1]:]):
            return path, rows[starts[-1]:]
    return None


def running(app: str, repo: str | Path, commit: str) -> tuple[int, str]:
    """(exit code, the line it says) for `hill-ops running APP REPO COMMIT`."""
    found = _current()
    if found is None:
        return NOT_YET, f"not yet: no hill-ops running (no event log in {log_dir()} with a start and no end)"
    path, rows = found
    if app == "hill-ops":
        version, where = rows[0].get("version"), f"its start at {rows[0].get('time', '?')}"
    else:
        hellos = [row for row in rows if row.get("event") == "hello" and row.get("app") == app]
        version = hellos[-1].get("version") if hellos else None
        where = f"its hello at {hellos[-1].get('time', '?')}" if hellos else "no hello"
    if not isinstance(version, str) or not version:
        return UNREADABLE, f"can't read: {path.name} has no version for {app} ({where})"
    rev = version.removesuffix("-dirty")
    known = subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{rev}^{{commit}}"], capture_output=True)
    wanted = subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{commit}^{{commit}}"], capture_output=True)
    if known.returncode or wanted.returncode:
        lacking = version if known.returncode else commit
        return UNREADABLE, f"can't read: {repo} has no commit {lacking} ({app} runs {version}, {path.name})"
    held = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", commit, rev], capture_output=True)
    if held.returncode == 0:
        return HELD, f"held: {app} runs {version}, which holds {commit} ({path.name}, {where})"
    return NOT_YET, f"not yet: {app} runs {version}, which lacks {commit} ({path.name}, {where})"


def main(argv: list[str]) -> int:
    code, said = running(*argv)
    print(said)
    return code
