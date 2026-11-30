"""hill work/143 on the test bed: palace started as `palace` starts, through
hill's shim, runs a live checkout of the last commits of hill and hill-ops,
so a half-done edit in hill's tree never reaches it, and a commit that
fails at start falls back to the checkout that ran.

palace runs from clones of hill and hill-ops under the bed's temp HOME,
side by side, with uv's own cache and Python and no network.
BED_HILL_REV=<commit> clones hill at that commit (default HEAD), to show
the scenario red on code from before the fix.
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from bed import HILL, HILL_OPS, Terminal, bed, until  # noqa: F401 (bed is the fixture)
from test_bed import alive, busy_turn, command, of, of_hook, palace_up, wait, work_on

pytestmark = pytest.mark.bed

BROKEN = '\nraise RuntimeError("a half-done edit")\n'


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=bed", "-c", "user.email=bed@example.org", *args],
                   check=True, capture_output=True)


def clone(bed):
    """hill and hill-ops cloned beside each other under the temp HOME."""
    clones = bed.home / "code"
    clones.mkdir()
    for repo in (HILL, HILL_OPS):
        subprocess.run(["git", "clone", "-q", "--shared", str(repo), str(clones / repo.name)], check=True)
    if rev := os.environ.get("BED_HILL_REV"):
        git(clones / "hill", "checkout", "-q", "--detach", rev)
    return clones


def start_through_the_shim(bed, clones, cols=120, rows=36):
    """`palace`, linked to the clone's shim in the temp HOME's bin, started."""
    bindir = bed.home / "bin"
    bindir.mkdir()
    (bindir / "palace").symlink_to(clones / "hill" / "bin" / "shim")
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("needs uv")
    bed.env.update(
        PATH=f"{bindir}{os.pathsep}{Path(uv).parent}{os.pathsep}/usr/bin:/bin",
        UV_CACHE_DIR=subprocess.run([uv, "cache", "dir"], capture_output=True, text=True).stdout.strip(),
        UV_PYTHON=os.path.realpath(sys.executable), UV_OFFLINE="1",
    )
    bed.terminal = Terminal([str(bindir / "palace")], bed.env, cols, rows)


def palace_dir(bed):
    """The folder the running palace (the newest `-m hill` process under
    the bed's HOME) runs its Python from."""
    rows = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout.splitlines()
    mine = [r.split(None, 1)[1] for r in rows if str(bed.home) in r and "-m hill" in r and "_loop" not in r
            and "hill_ops" not in r and "_preview" not in r]
    return mine[-1].split()[0] if mine else ""


def test_palace_starts_on_the_last_commit_past_a_half_done_edit(bed):
    clones = clone(bed)
    app_py = clones / "hill" / "src" / "hill" / "app.py"
    app_py.write_text(app_py.read_text() + BROKEN)  # uncommitted, as a session leaves it
    start_through_the_shim(bed, clones)
    palace_up(bed)
    assert str(bed.home / ".local" / "share" / "hill" / "live") in palace_dir(bed)


def test_a_commit_that_fails_at_start_falls_back_to_the_checkout_that_ran(bed):
    clones = clone(bed)
    start_through_the_shim(bed, clones)
    app, strip = palace_up(bed)
    first = palace_dir(bed)
    app_py = clones / "hill" / "src" / "hill" / "app.py"
    app_py.write_text(app_py.read_text() + BROKEN)
    git(clones / "hill", "commit", "-qam", "a commit that fails at start")
    # The top line's chip, *:restart pending*, cut to the pane's width.
    until(lambda: ":res" in bed.screen(app).splitlines()[0], "a restart pending on the commit")
    command(bed, app, strip, "restart")
    until(lambda: any("failed to start" in (row.get("what") or "") for row in of(bed, "error")),
          "the failed start in hill-ops's log", timeout=60)
    # palace back in its pane (the preview and Claude's pane stay open beside it).
    until(lambda: palace_dir(bed) == first and "garden" in bed.screen(app), "palace back on the checkout that ran")


def commit_file(repo, rel):
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text("a change\n")
    git(repo, "add", rel)
    git(repo, "commit", "-qm", f"a commit to {rel}")


def pending(bed, app):
    """The top line's chip, *:restart pending*, cut to the pane's width."""
    return ":res" in bed.screen(app).splitlines()[0]


def test_a_sessions_pane_stays_across_a_commit_and_a_restart(bed):
    """hill work/148: a session's pane starts through hill's shim, a command line that names
    no live checkout, so hill-ops keeps it when palace comes back on another one. A session
    mid-turn, a commit to hill's code, `:restart`: palace runs the new checkout, and the
    stand-in is the same process in the same pane, with no second start."""
    clones = clone(bed)
    start_through_the_shim(bed, clones)
    app, strip = palace_up(bed)
    first = palace_dir(bed)
    run = work_on(bed, app, strip, "garden 002")
    wait(bed, lambda: of_hook(bed, run, "Stop"), "its first answer")
    busy_turn(bed, run)
    panes, runs = set(bed.panes()), len(bed.runs())

    commit_file(clones / "hill", "src/hill/new.py")
    wait(bed, lambda: pending(bed, app), "a restart pending on the commit")
    hellos = len(of(bed, "hello"))
    command(bed, app, strip, "restart")
    wait(bed, lambda: len(of(bed, "hello")) > hellos and palace_dir(bed) not in ("", first) and "garden" in bed.screen(app),
         "palace back on the new checkout", timeout=60)

    # palace sends its panes again a moment after its hello, and hill-ops compares the session's
    # command line then: one that changed is killed at once. It logs no row when the names stay.
    settled = time.monotonic() + 8
    while time.monotonic() < settled:
        assert alive(run["pid"]), "the session's claude was stopped by the restart"
        time.sleep(0.5)
    assert len(bed.runs()) == runs, bed.runs()[runs:]
    assert panes <= set(bed.panes())


def test_a_commit_to_a_work_item_leaves_no_restart_pending_and_one_to_code_does(bed):
    """hill work/148: a claim or a write-back is nothing a pane runs, so the chip stays away
    (the watch looks every 2 s); the commit to code after it brings it."""
    clones = clone(bed)
    start_through_the_shim(bed, clones)
    app, strip = palace_up(bed)
    commit_file(clones / "hill", "work/900-an-item.md")
    commit_file(clones / "hill-ops", "tests/test_bed_new.py")
    time.sleep(6)
    assert not pending(bed, app), bed.screen(app).splitlines()[0]
    commit_file(clones / "hill", "src/hill/new.py")
    wait(bed, lambda: pending(bed, app), "a restart pending on the commit to code")
