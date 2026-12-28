"""Scenarios on the test bed (bed.py): real palace in real hill-ops, on a
fixture ~/projects. Each stands for a live check that was a hand-run
restart and a few keys."""

import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

from bed import DESK, HILL as BED_HILL, HILL_PYTHON, bed, git, item, missing, until  # noqa: F401 (bed is the fixture)

pytestmark = pytest.mark.bed

HUNG_SYNC = '#!/bin/sh\nsleep 20 &\necho $! > "{pid}"\nwait\n'
"""A sync that hangs, as hill work/109's did. A child holds its output, as git and ssh hold real sync's."""


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.fixture
def hung(bed):
    """The fixture's sync replaced by HUNG_SYNC, committed so that quitting
    has nothing of its own to commit. The file named here holds its child's pid."""
    pidfile = bed.home / "sync.pid"
    (bed.projects / "sync").write_text(HUNG_SYNC.format(pid=pidfile))
    git(bed.projects, "commit", "-qam", "a sync that hangs")
    yield pidfile
    if pidfile.exists():  # the scenario failed with it running, in a session of its own
        try:
            os.kill(int(pidfile.read_text()), signal.SIGKILL)
        except (ProcessLookupError, ValueError):
            pass


def events(bed):
    """Every row of every session's log: a restart of it all starts a new file."""
    return [json.loads(line) for path in sorted(Path(bed.env["HILL_STATE_HOME"], "events").glob("*.jsonl"))
            for line in path.read_text().splitlines()]


def of(bed, name):
    return [row for row in events(bed) if row["event"] == name]


def palace_up(bed):
    app, strip = until(lambda: bed.panes(2), "palace and the strip")
    until(lambda: "garden" in bed.screen(app), "the notes")
    return app, strip


def command(bed, app, strip, line):
    """Type `line` on the command line; returns the moment Enter was sent. It waits for the
    strip back on its row first: typed while the last command's panel closed, the keys went
    to the Overview's picker (work/052)."""
    until(lambda: (bed.panes() or {}).get(strip, (0,) * 5)[3] == 1, "the strip on its row")
    bed.tmux("send-keys", "-t", app, ":")
    until(lambda: bed.panes()[strip][4] == 1 and "rename" in bed.screen(strip), "the command line, with palace's commands")
    asked = time.monotonic()
    bed.tmux("send-keys", "-t", strip, line, "Enter")
    return asked


def start_hung_sync(bed, app, strip, hung):
    """:sync on the hung stand-in: its child's pid, once it runs and palace has the focus back."""
    hung.unlink(missing_ok=True)
    command(bed, app, strip, "sync")
    pid = int(until(lambda: hung.exists() and hung.read_text().strip(), "the sync running"))
    assert alive(pid)
    until(lambda: bed.panes()[app][4] == 1, "palace focused")
    return pid


def test_an_item_filed_from_the_strip_is_listed_with_the_open_ones_not_under_recurring(bed):
    """work/037: garden's work/README.md has an open item running over two
    lines, then `## Recurring`. The item filed from the strip, through the
    real new-item, gets its line after the open ones, once (work/056): one
    commit, new-item's, with the proposed Goal in its Notes."""
    draft = {"project": "garden", "title": "Frost covers", "goal": "The beds are covered on frosty nights."}
    bed.env["FAKE_ANSWER"] = "garden can't yet.\n" + json.dumps({"work": draft})
    bed.start()

    app, strip = until(lambda: bed.panes(2), "palace and the strip")
    until(lambda: "garden" in bed.screen(app), "the notes")
    bed.tmux("send-keys", "-t", app, "M-c")  # palace's key for Claude: the panel, on its line
    until(lambda: (bed.panes().get(strip) or (0,) * 5)[3:] > (1, 0) and "ask Claude" in bed.screen(strip),
          "the panel open on Claude's line, focused")
    bed.tmux("send-keys", "-t", strip, "frost covers please", "Enter")
    until(lambda: "file a garden work item" in bed.screen(strip), "Claude's offer")
    bed.tmux("send-keys", "-t", strip, "Enter")

    garden = bed.projects / "garden"
    readme = garden / "work" / "README.md"
    before = int(git(garden, "rev-list", "--count", "HEAD"))
    # rev-parse and show take no lock: polling `git status`, which takes index.lock to
    # refresh the index, failed a commit made meanwhile (work/056, step 1)
    until(lambda: "004-frost-covers.md" in git(garden, "show", "HEAD:work/README.md"), "the line committed", timeout=30)
    until(lambda: git(garden, "rev-parse", "HEAD") == git(garden, "rev-parse", "origin/main"), "and pushed")
    time.sleep(1)  # work/056: what hill-ops did after new-item, a second write, came within this
    assert git(garden, "status", "--porcelain") == ""
    assert int(git(garden, "rev-list", "--count", "HEAD")) == before + 1  # one commit, new-item's
    assert readme.read_text() == (
        "# Work items\n\n"
        "- [001](001-beds.md) open: Raised beds\n"
        "  along the south wall\n"
        "- [002](002-compost.md) doing: Compost bins\n"
        "- [004](004-frost-covers.md) open: Frost covers\n"
        "\n## Recurring\n\n"
        "- [003](003-watering.md) waiting: Watering rounds (weekly; re-armed by its reading)\n"
    )
    item = (garden / "work" / "004-frost-covers.md").read_text()
    assert "# Frost covers" in item
    assert "- Goal, as the strip's conversation put it: The beds are covered on frosty nights.\n" in item

    bed.tmux("send-keys", "-t", strip, "Escape")
    until(lambda: bed.panes()[app][4] == 1, "palace focused")
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_a_status_set_and_an_item_filed_each_add_a_row_with_its_item_to_goes(bed):
    """hill work/129: Pierre's inputs, credited by their item in ~/projects/goes/<host>.jsonl.
    palace's :set-status adds a status row (where the folder has scan: a stub here), and an
    item filed from the strip, through the real new-item, a filed row."""
    scan = bed.projects / "scan"
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    draft = {"project": "orchard", "title": "Grafting", "goal": "The young trees are grafted in spring."}
    bed.env["FAKE_ANSWER"] = "orchard can't yet.\n" + json.dumps({"work": draft})
    bed.start()
    goes = bed.projects / "goes"
    rows = lambda: [json.loads(line) for path in sorted(goes.glob("*.jsonl")) for line in path.read_text().splitlines()]

    app, strip = until(lambda: bed.panes(2), "palace and the strip")
    until(lambda: "garden" in bed.screen(app), "the notes")
    command(bed, app, strip, "set-status doing garden 001")
    until(lambda: "status: doing" in (bed.projects / "garden" / "work" / "001-beds.md").read_text(), "the status written")
    until(lambda: bed.panes()[app][4] == 1, "palace focused")

    bed.tmux("send-keys", "-t", app, "M-c")
    until(lambda: (bed.panes().get(strip) or (0,) * 5)[3:] > (1, 0) and "ask Claude" in bed.screen(strip),
          "the panel open on Claude's line, focused")
    bed.tmux("send-keys", "-t", strip, "grafting please", "Enter")
    until(lambda: "file a orchard work item" in bed.screen(strip), "Claude's offer")
    bed.tmux("send-keys", "-t", strip, "Enter")
    until(lambda: (bed.projects / "orchard" / "work" / "002-grafting.md").exists(), "the item filed", timeout=30)
    until(lambda: goes.is_dir() and len(rows()) == 2, "two rows in goes/", timeout=30)
    assert [(r["kind"], r["item"], r.get("status")) for r in rows()] == [
        ("status", "garden/work/001-beds.md", "doing"), ("filed", "orchard/work/002-grafting.md", None)]

    bed.tmux("send-keys", "-t", strip, "Escape")
    until(lambda: bed.panes()[app][4] == 1, "palace focused")
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_restart_all_and_quit_end_palace_at_once_while_a_sync_hangs(bed, hung):
    """hill work/109: `:restart all` with a hung `:sync` ends hill-ops with
    status 76 at once, says so in the event log and stops the script's
    children; palace comes back, and `q` does the same with status 0.
    hill work/174: the line says what the sync may have left undone, and the
    palace that comes back says it once more, as the strip that heard it went."""
    restarted = "sync stopped: palace restarted, before it finished: some repos may not be pulled or pushed"
    bed.start()
    app, strip = palace_up(bed)
    pid = start_hung_sync(bed, app, strip, hung)

    asked = command(bed, app, strip, "restart all")
    end = until(lambda: of(bed, "end"), "hill-ops's end", timeout=30)[0]
    took = time.monotonic() - asked
    assert end["status"] == 76
    assert took < 3, f"hill-ops ended {took:.1f} s after :restart all"
    assert [row.get("what") for row in of(bed, "error")].count(restarted) == 1
    until(lambda: not alive(pid), "the sync's child gone", timeout=2)

    until(lambda: len(of(bed, "start")) == 2, "hill-ops started again")
    app, strip = palace_up(bed)
    until(lambda: [row.get("what") for row in of(bed, "error")].count(restarted) == 2,
          "the palace that came back says it once")
    pid = start_hung_sync(bed, app, strip, hung)

    asked = time.monotonic()
    bed.tmux("send-keys", "-t", app, "q")
    end = until(lambda: of(bed, "end")[1:], "hill-ops's end after q", timeout=30)[0]
    took = time.monotonic() - asked
    assert end["status"] == 0
    assert took < 3, f"hill-ops ended {took:.1f} s after q"
    assert "sync stopped: palace quit, before it finished: some repos may not be pulled or pushed" \
        in [row.get("what") for row in of(bed, "error")]
    assert [row.get("what") for row in of(bed, "error")].count(restarted) == 2  # said once, not again
    until(lambda: not alive(pid), "the sync's child gone", timeout=2)
    assert bed.terminal.wait(5) == 0


def test_on_a_phones_window_palace_shows_one_pane_at_a_time_with_tabs(bed):
    # work/047: real palace in real hill-ops, 45 columns wide, then wide again.
    bed.start(cols=45, rows=20)
    panes = until(lambda: bed.panes(2), "palace alone over the strip")
    (app, strip) = sorted(panes, key=lambda p: panes[p][1])  # top, then bottom
    assert panes[app][:3] == (0, 0, 45) and panes[strip][2] == 45
    # hill work/127: the tabs take palace's names, and palace's list has the
    # window, without its calendar (whose weekdays read Mon, Wed, Fri).
    line = until(lambda: next((l for l in bed.screen(strip).splitlines() if "Preview" in l and "Overview" in l), None),
                 "the tabs on the strip, named by palace, the Overview's after the list's")
    assert line.lstrip().startswith("Notes") and line.index("Notes") < line.index("Overview") < line.index("Preview")
    until(lambda: "garden" in bed.screen(app) and "Wed" not in bed.screen(app), "palace's list, without its calendar")
    # Ret on a note shows the Preview tab in palace's place. palace starts on
    # the project's line, garden/, then work/, then 001-beds.
    bed.tmux("send-keys", "-t", app, "Down", "Down", "Enter")  # palace reads them in order
    until(lambda: (top := bed.panes(2)) and min(top, key=lambda p: top[p][1]) != app, "the preview's tab shown")
    bed.terminal.resize(120, 36)
    until(lambda: bed.panes(3), "palace and its preview side by side again")
    until(lambda: "Wed" in bed.screen(app), "the calendar back under the list")


CONTRACT = {  # as ~/projects/scan writes it (desk work/190)
    "trigger": {"mark": "✗", "why": "doing: no wait the scan can read"},
    "prompt": {"mark": "?", "why": "no reach: what next: needs is in its prose"},
    "check": {"mark": "✗", "why": "no check:"},
    "stop": {"mark": "✗", "why": "no check: a run judges Done when itself; cap 5 runs"},
    "missing": ["trigger", "prompt", "check", "stop"],
}


def test_the_preview_shows_what_a_work_item_hands_a_run(bed):
    """hill work/132, 183: the scan's `contract` of an item shows in the
    preview under its next step; why each part that isn't ✓ falls short
    follows only for an item the runner is meant to take (a go:, a loop:,
    running): garden 003, made running, has the lines, garden 002, doing,
    the contract line alone. palace reads the scan's file only where
    ~/projects has `scan`: this one leaves the file as written. Stands
    for 183's live check."""
    work = bed.projects / "garden" / "work"
    watering = work / "003-watering.md"
    watering.write_text(watering.read_text().replace("status: waiting", "status: running"))
    git(work.parent, "commit", "-qam", "garden 003: running")
    git(work.parent, "push", "-q")
    scan = bed.projects / "scan"
    scan.write_text("#!/bin/sh\n:\n")
    scan.chmod(0o755)
    bed.scan({"garden/work/002-compost.md": {"contract": CONTRACT},
              "garden/work/003-watering.md": {"contract": CONTRACT}})
    bed.start()
    panes = until(lambda: bed.panes(3), "palace, its preview and the strip")
    app = next(p for p, (left, top, *_) in panes.items() if left == 0 and top == 0)

    line = "contract trigger ✗  prompt ?  check ✗  stop ✗"

    def preview():
        """The preview's screen while it shows a contract, else ''."""
        return next((screen for p in bed.panes() if p != app and line in (screen := bed.screen(p))), "")

    until(lambda: "garden" in bed.screen(app), "the notes")

    def title(screen):
        return next((row for row in screen.splitlines() if row.strip()), "")

    seen = {}
    for name in ("002-compost", "003-watering"):  # down the list; the preview follows each move a moment later
        for _ in range(20):
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline and name not in title(screen := preview()):
                time.sleep(0.2)
            if name in title(screen):
                seen[name] = screen
                break
            bed.tmux("send-keys", "-t", app, "Down")
    assert set(seen) == {"002-compost", "003-watering"}, seen
    assert "trigger  doing: no wait" not in seen["002-compost"]  # doing: the line alone
    assert "trigger  doing: no wait the scan can read" in seen["003-watering"] \
        and "prompt   no reach" in seen["003-watering"]
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_the_preview_says_a_work_items_status_in_words(bed):
    """hill work/149: the preview's next-step line starts with the item's
    status in words, which the list says only in colour."""
    bed.start()
    panes = until(lambda: bed.panes(3), "palace, its preview and the strip")
    app = next(p for p, (left, top, *_) in panes.items() if left == 0 and top == 0)
    until(lambda: "garden" in bed.screen(app), "the notes")
    wanted = "doing · next  Next."
    screen = ""
    for _ in range(20):  # down the list to garden's 002; the preview follows each move a moment later
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and wanted not in (screen := "\n".join(bed.screen(p) for p in bed.panes())):
            time.sleep(0.2)
        if wanted in screen:
            break
        bed.tmux("send-keys", "-t", app, "Down")
    assert wanted in screen, screen
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_the_preview_names_a_shared_title_by_its_folder(bed):
    """hill work/161: the fixture has a README in each project and each
    work/ folder; the preview's `linked from` names one by its
    folder-relative path, as the map shows its folder, not as README."""
    bed.start()
    panes = until(lambda: bed.panes(3), "palace, its preview and the strip")
    app = next(p for p, (left, top, *_) in panes.items() if left == 0 and top == 0)
    until(lambda: "garden" in bed.screen(app), "the notes")
    screen = ""
    for _ in range(20):  # down the list to the first note linked from another, garden's desk
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and "linked from " not in (screen := "\n".join(bed.screen(p) for p in bed.panes())):
            time.sleep(0.2)
        if "linked from " in screen:
            break
        bed.tmux("send-keys", "-t", app, "Down")
    line = next((l.strip() for l in screen.splitlines() if "linked from " in l), "")
    assert line == "linked from garden/README", screen  # garden's README links to its desk; was `README`
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def underlined(line, words):
    """Whether `words`, in a `capture-pane -e` line, are drawn underlined: the
    SGR state where they start (4 or 4:n on, 24, 4:0 or 0 off)."""
    on, at = False, 0
    for sgr in re.finditer(r"\x1b\[([0-9;:]*)m|[^\x1b]+|\x1b", line):
        if sgr.group(1) is not None:
            params = sgr.group(1).split(";") if sgr.group(1) else ["0"]
            for param in params:
                if param in ("0", "24", "4:0"):
                    on = False
                elif param == "4" or param.startswith("4:"):
                    on = True
        elif words in sgr.group(0):
            return on
    return False


def test_the_preview_underlines_its_next_step_on_its_chip(bed):
    """hill work/153: what a click acts on, the preview's next step among it,
    is underlined on its chip, so it stands off the pane at 3:1 in any theme
    (the chip alone was 1.4:1)."""
    bed.start()
    panes = until(lambda: bed.panes(3), "palace, its preview and the strip")
    app = next(p for p, (left, top, *_) in panes.items() if left == 0 and top == 0)
    until(lambda: "garden" in bed.screen(app), "the notes")
    wanted = "doing · next  Next."
    screen = ""
    for _ in range(20):  # down the list to garden's 002, as the status scenario does
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and wanted not in (screen := "\n".join(bed.screen(p) for p in bed.panes())):
            time.sleep(0.2)
        if wanted in screen:
            break
        bed.tmux("send-keys", "-t", app, "Down")
    assert wanted in screen, screen
    lines = [l for p in bed.panes() for l in bed.tmux("capture-pane", "-p", "-e", "-t", p).split("\n")
             if "next" in re.sub(r"\x1b\[[0-9;:]*m", "", l) and "Next." in l]
    assert lines and all(underlined(l, "Next.") for l in lines), lines
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


# -- palace's sessions, on the stand-in `claude` (fake_claude.py, work/052) --

def wait(bed, check, what, timeout=15):
    """until(), and on a timeout every pane's screen in the failure, to read what palace did."""
    try:
        return until(check, what, timeout)
    except AssertionError as e:
        shown = "\n".join(f"--- {pane}\n{bed.screen(pane).rstrip()}" for pane in bed.panes() or {})
        raise AssertionError(f"{e}\n{shown}") from None

def work_on(bed, app, strip, spec):
    """`:work` on an item, once its pane offers the session: typed earlier, palace's go
    is lost (hill known-issues, work-go-lost-before-the-offer). Returns the stand-in's run."""
    count = len(bed.runs())
    command(bed, app, strip, f"select {spec}")
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "the item's session offered", timeout=20)
    command(bed, app, strip, f"work {spec}")
    return started(bed, count, "palace's claude started")


def started(bed, count, what):
    """The stand-in's run after the first `count`, once palace has started it. A go palace
    typed before the pane's offer read it is lost (hill known-issues,
    work-go-lost-before-the-offer: `go` echoed on the pane's top line, the offer waiting):
    then Ret in that pane, that issue's workaround, so the scenario reads what comes after."""
    try:
        return until(lambda: bed.runs()[count:], what, timeout=6)[0]
    except AssertionError:
        stuck = [p for p in bed.panes() if bed.screen(p).startswith("go\n") and "Type a question" in bed.screen(p)]
        for pane in stuck:
            bed.tmux("send-keys", "-t", pane, "Enter")
        return wait(bed, lambda: bed.runs()[count:], f"{what} (Ret in {stuck or 'no pane'})", timeout=15)[0]


def click_project(bed, app, name, over):
    """A click on a project's line in the list: its arrow (`over` 0) or its box (2)."""
    rows = bed.screen(app).splitlines()
    y, row = next((y, row) for y, row in enumerate(rows) if f"☐ {name}/" in row or f"☑ {name}/" in row)
    x = next(x for x, char in enumerate(row) if char in "▶▼")
    left, top = bed.panes()[app][:2]
    bed.click(left + x + over, top + y)


def line_of(bed, app, name):
    return next((l for l in bed.screen(app).splitlines() if name in l), "")


def asked(bed, run, prompt):
    """Whether the stand-in run `run` was asked something starting with `prompt`."""
    return any((r.get("event") or {}).get("prompt", "").startswith(prompt)
               for r in bed.claude_log(run["pid"]) if r.get("hook") == "UserPromptSubmit")


def answer_yes(bed, strip, question):
    wait(bed, lambda: question in bed.screen(strip), f"palace's question: {question}")
    bed.tmux("send-keys", "-t", strip, "Enter")


def busy_turn(bed, run):
    """A question the stand-in holds until Escape, typed into its pane."""
    pane = wait(bed, lambda: next((p for p in bed.panes() if f"{run['argv'][run['argv'].index('--name') + 1]} " in bed.screen(p)), None),
                 "the session's pane")
    bed.tmux("send-keys", "-t", pane, "-l", "busy now")
    bed.tmux("send-keys", "-t", pane, "Enter")
    wait(bed, lambda: asked(bed, run, "busy now"), "the turn running")


def session_of(run):
    argv = run["argv"]
    return argv[argv.index("--resume") + 1] if "--resume" in argv else argv[argv.index("--session-id") + 1]


def test_pause_parks_a_session_go_all_resumes_it_and_resume_all_brings_back_one_cut_off(bed):
    """hill work/121: `:pause` has a session on a `doing` item write it back and parks it
    (`=`), and `:go all` resumes it after a start; a `:restart all` while it answers cuts
    it off (`!`), and `:resume all` brings it back, its first question [palace: cut off]."""
    bed.start()
    app, strip = palace_up(bed)
    first = work_on(bed, app, strip, "garden 002")
    session = session_of(first)
    assert first["argv"][-1] == "go" and "--session-id" in first["argv"]
    wait(bed, lambda: of_hook(bed, first, "Stop"), "its first answer")

    command(bed, app, strip, "pause")
    wait(bed, lambda: asked(bed, first, "[palace: pause]"), "the write-back asked")
    assert bed.terminal.wait(40) == 0  # parked, synced and quit

    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: "=" in line_of(bed, app, "002-compost").split("002-compost")[0], "the session parked, its =")
    command(bed, app, strip, "go all")
    answer_yes(bed, strip, "Resume 1 parked")
    second = started(bed, 1, "the parked session resumed")
    assert second["argv"][second["argv"].index("--resume") + 1] == session

    busy_turn(bed, second)
    command(bed, app, strip, "select orchard 001")  # not garden 002's pane at the start (hill known-issues, resume-all-takes-the-new-pane)
    time.sleep(1)
    command(bed, app, strip, "restart all")
    wait(bed, lambda: len(of(bed, "start")) == 3, "hill-ops started again", timeout=30)
    app, strip = palace_up(bed)
    click_project(bed, app, "garden", 0)  # one project open at a time (hill work/113); the pane stays on orchard's
    wait(bed, lambda: "!" in line_of(bed, app, "002-compost").split("002-compost")[0], "the session cut off, its !")
    command(bed, app, strip, "resume all")
    answer_yes(bed, strip, "Resume 1 session cut off")
    third = started(bed, 2, "the cut-off session brought back")
    assert third["argv"][third["argv"].index("--resume") + 1] == session
    assert third["argv"][-1].startswith("[palace: cut off]")
    wait(bed, lambda: asked(bed, third, "[palace: cut off]"), "its first question asked")

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


@pytest.mark.xfail(strict=True, reason="hill known-issues resume-all-takes-the-new-pane: programs_on counts the "
                   "pane palace has just started on the item as the cut-off session's old program")
def test_resume_all_brings_back_a_cut_off_session_whose_item_is_selected_at_the_start(bed):
    """As above, but garden 002 stays selected through the `:restart all`, so palace starts
    its pane at once on the next start; and `:resume all` waits past palace's next minute,
    when it looks for cut-off sessions' old programs again (look_cut) and finds that pane's."""
    bed.start()
    app, strip = palace_up(bed)
    run = work_on(bed, app, strip, "garden 002")
    wait(bed, lambda: of_hook(bed, run, "Stop"), "its first answer")
    busy_turn(bed, run)
    command(bed, app, strip, "restart all")
    wait(bed, lambda: len(of(bed, "start")) == 2, "hill-ops started again", timeout=30)
    app, strip = palace_up(bed)
    wait(bed, lambda: "!" in line_of(bed, app, "002-compost").split("002-compost")[0], "the session cut off, its !")
    minute = int(time.time() // 60)
    wait(bed, lambda: int(time.time() // 60) > minute, "palace's next minute", timeout=65)
    time.sleep(3)
    command(bed, app, strip, "resume all")
    answer_yes(bed, strip, "Resume 1 session cut off")


def of_hook(bed, run, name):
    return [r for r in bed.claude_log(run["pid"]) if r.get("hook") == name]


def test_n_at_a_desks_offer_starts_a_new_session_instead_of_resuming(bed):
    """hill work/147: at an offer that would resume, `n` and Ret starts a new session. garden's
    desk gets a session, which ends warm; the offer that follows says `n` starts a new one, and
    `n` starts the stand-in with --session-id, a new id, not --resume, and no question."""
    bed.start()
    app, strip = palace_up(bed)
    command(bed, app, strip, "select garden/work/README.md")

    def joined(pane):  # Claude's pane is narrow: its lines wrap
        return bed.tmux("capture-pane", "-p", "-J", "-t", pane)

    def offered(what):
        return wait(bed, lambda: next((p for p in bed.panes() if "Claude on garden  " in joined(p)
                                       and what in joined(p)), None), f"garden's desk offered: {what}", timeout=20)

    pane = offered("Type a question")
    count = len(bed.runs())
    bed.tmux("send-keys", "-t", pane, "-l", "hello")
    bed.tmux("send-keys", "-t", pane, "Enter")
    first = started(bed, count, "the desk's first session")
    assert "--session-id" in first["argv"] and first["argv"][first["argv"].index("--name") + 1] == "garden/desk"
    wait(bed, lambda: of_hook(bed, first, "Stop"), "its answer")
    bed.tmux("send-keys", "-t", pane, "-l", "/exit")
    bed.tmux("send-keys", "-t", pane, "Enter")
    wait(bed, lambda: of_hook(bed, first, "SessionEnd"), "the session ended")
    wait(bed, lambda: "a key carries on" in joined(pane), "the pane says it ended")
    bed.tmux("send-keys", "-t", pane, "Enter")

    offered("n and Ret starts a new session instead")
    assert f"carries on session {session_of(first)[:8]}" in joined(pane)
    count = len(bed.runs())
    bed.tmux("send-keys", "-t", pane, "-l", "n")
    bed.tmux("send-keys", "-t", pane, "Enter")
    second = started(bed, count, "the desk's new session")
    assert "--resume" not in second["argv"] and second["argv"][-2] == "--session-id"
    assert session_of(second) != session_of(first)

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_an_items_session_is_named_at_its_first_question_and_one_left_unasked_leaves_it_alone(bed):
    """hill work/168: palace wrote an item's `session:` when its session started, so one opened
    and left named an empty session over the item's last. garden 001 has no session: Ret alone
    starts one that asks nothing and /exit ends it, and the item's file is as it was; a question
    at the next offer starts another, whose UserPromptSubmit names it in the item."""
    path = bed.projects / "garden" / "work" / "001-beds.md"
    before = path.read_text()
    bed.start()
    app, strip = palace_up(bed)
    command(bed, app, strip, "select garden/work/001-beds.md")

    def joined(pane):  # Claude's pane is narrow: its lines wrap
        return bed.tmux("capture-pane", "-p", "-J", "-t", pane)

    def offered():
        return wait(bed, lambda: next((p for p in bed.panes() if "Claude on garden 001" in joined(p)
                                       and "Type a question" in joined(p)), None), "001's offer", timeout=20)

    pane = offered()
    count = len(bed.runs())
    bed.tmux("send-keys", "-t", pane, "Enter")  # Ret alone: a session, no question
    left = started(bed, count, "the session left unasked")
    assert "--session-id" in left["argv"] and left["argv"][-2] == "--session-id"
    wait(bed, lambda: of_hook(bed, left, "SessionStart"), "its start")
    bed.tmux("send-keys", "-t", pane, "-l", "/exit")
    bed.tmux("send-keys", "-t", pane, "Enter")
    wait(bed, lambda: of_hook(bed, left, "SessionEnd"), "the session ended")
    assert path.read_text() == before  # no `session:` naming a session that did nothing
    wait(bed, lambda: "a key carries on" in joined(pane) or "Type a question" in joined(pane), "the pane after it")
    if "a key carries on" in joined(pane):
        bed.tmux("send-keys", "-t", pane, "Enter")

    pane = offered()
    count = len(bed.runs())
    bed.tmux("send-keys", "-t", pane, "-l", "what now")
    bed.tmux("send-keys", "-t", pane, "Enter")
    asking = started(bed, count, "the session that asks")
    wait(bed, lambda: of_hook(bed, asking, "Stop"), "its answer")
    assert f"session: {session_of(asking)}" in path.read_text()
    assert path.read_text().replace(f"session: {session_of(asking)}\n", "") == before  # nothing else changes

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_a_crash_in_the_strip_leaves_its_traceback_and_the_strip_comes_back_with_palaces_panes(bed):
    """work/054: an exception in the strip (hill 142's TypeError on an Overview click) closed
    its pane and the channel with it, silently. Now the traceback goes to crashes/, the log
    gets a `crash` line, the strip comes back in the same pane, palace says hello to it, and
    the strip still knows palace's panes, which kept running: the window stays as it was, and
    `p` hides the preview and shows one again, not a second beside a pane it forgot. The
    crash comes from tests/bed_crash/sitecustomize.py, on demand: no hook in hill-ops."""
    trigger = bed.home / "crash-now"
    bed.env["PYTHONPATH"] = os.pathsep.join([str(Path(__file__).with_name("bed_crash")), *filter(None, [bed.env.get("PYTHONPATH")])])
    bed.env["BED_CRASH_FILE"] = str(trigger)
    bed.start()
    app, strip = palace_up(bed)
    hellos = lambda: [row for row in of(bed, "hello") if row["app"] == "palace"]
    # Settled: palace, its preview, the Claude pane it opens on the project selected, the strip.
    before = until(lambda: bed.panes(4) if any(row.get("claude") for row in of(bed, "panes")) else None, "palace's panes")
    line = lambda: bed.screen(strip).rsplit(" ", 1)[0].strip()  # less the clock
    until(lambda: line(), "palace's keys on the strip")
    keys = line()

    trigger.touch()
    [crash] = until(lambda: of(bed, "crash"), "the crash line")
    assert crash["error"] == "TypeError" and crash["restarts"] == 1 and not crash.get("gave_up")
    traceback = Path(bed.env["HILL_STATE_HOME"], "crashes", crash["file"]).read_text()
    assert traceback.startswith("Traceback") and "TypeError: the bed's crash on demand" in traceback
    until(lambda: len(hellos()) == 2, "palace's hello to the strip that came back")
    until(lambda: line() == keys, "palace's keys on the strip again")
    time.sleep(1)  # the new strip has laid the window out
    assert {pane: geometry[:4] for pane, geometry in bed.panes().items()} == \
        {pane: geometry[:4] for pane, geometry in before.items()}  # the same panes, where they were

    bed.tmux("send-keys", "-t", app, "p")
    until(lambda: bed.panes(3), "the preview hidden by the strip that came back")
    bed.tmux("send-keys", "-t", app, "p")
    until(lambda: bed.panes(4), "one preview again")
    time.sleep(1)
    assert len(bed.panes()) == 4  # not a second preview beside one the strip forgot

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_go_marks_a_ready_item_of_yours_a_click_selects_it_and_starts_nothing_and_it_stays_beside_an_idle_session(bed):
    """hill work/115: a `ready` item the scan says waits for Pierre's go reads *go* at the end of
    its line; a click on it selects the item and its pane offers the session, starting nothing
    (aab2a73). An idle session on it keeps *go* beside its `*`, and *go* goes while Claude
    answers (61ab10d). Not checked: *go* back after an Escape, since Claude sends no hook on an
    interrupt, so palace reads the session as answering until its next turn."""
    work = bed.projects / "garden" / "work"
    item(work, "001-beds.md", "ready", "Raised beds")
    git(work.parent, "commit", "-qam", "001 ready")
    git(work.parent, "push", "-q")
    scan = bed.projects / "scan"  # palace shows the scan's marks only where the folder has one
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    where = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    bed.scan({"garden/work/001-beds.md": {"status": "ready", "due": True,
                                         "turn": {"who": "pierre", "why": "ready: waits for your go", "where": where}}})
    bed.start()
    app, strip = palace_up(bed)
    beds = lambda: line_of(bed, app, "001-beds")
    wait(bed, lambda: beds().rstrip().endswith("go"), "go at the end of 001's line")
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")

    rows = bed.screen(app).splitlines()
    y = next(i for i, row in enumerate(rows) if "001-beds" in row)
    left = bed.panes()[app][0]
    bed.click(left + rows[y].rstrip().rindex("go"), y)
    pane = wait(bed, lambda: next((p for p in bed.panes() if "Claude on garden 001" in bed.screen(p)
                                   and "Type a question" in bed.screen(p)), None), "001's session offered", timeout=20)
    time.sleep(2)
    assert bed.runs() == []  # the click sends nothing

    bed.tmux("send-keys", "-t", pane, "-l", "hello")
    bed.tmux("send-keys", "-t", pane, "Enter")
    run = wait(bed, lambda: bed.runs()[:1], "a session started unclaimed", timeout=20)[0]
    wait(bed, lambda: of_hook(bed, run, "Stop"), "its answer")
    assert "go:" not in (work / "001-beds.md").read_text() and "status: ready" in (work / "001-beds.md").read_text()
    idle = lambda: re.search("[*✦]", beds().split("001-beds")[0])  # the session's mark, ✦ before hill d4875e9
    wait(bed, lambda: idle() and beds().rstrip().endswith("go"), "go beside the idle *")
    busy_turn(bed, run)
    wait(bed, lambda: not beds().rstrip().endswith("go"), "no go while Claude answers")

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_a_go_typed_into_a_running_session_says_it_claimed_the_item(bed):
    """hill work/145: a go typed into a session already running claims the item before Claude
    answers, and its UserPromptSubmit hook says so in one line, letting the go through:
    *Claimed: doing, pushed.*, or, where origin can't be reached, *Claimed here, not pushed
    (<why>): ./sync --pull pushes it.* garden 001 is ready, its session started unclaimed by a
    question; orchard 001 is open, whose question starts at once, with its origin moved away."""
    work = bed.projects / "garden" / "work"
    item(work, "001-beds.md", "ready", "Raised beds")
    git(work.parent, "commit", "-qam", "001 ready")
    git(work.parent, "push", "-q")
    scan = bed.projects / "scan"  # a go adds its row to goes/ where the folder has one
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    where = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    bed.scan({"garden/work/001-beds.md": {"status": "ready", "due": True,
                                         "turn": {"who": "pierre", "why": "ready: waits for your go", "where": where}}})
    origins = bed.projects.parent.parent / "origins"
    (origins / "orchard.git").rename(origins / "orchard-gone.git")  # offline, as far as git can tell
    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")

    def go_in(spec, title):
        command(bed, app, strip, f"select {spec}")
        pane = wait(bed, lambda: next((p for p in bed.panes() if f"Claude on {title}" in bed.screen(p)
                                       and "Type a question" in bed.screen(p)), None), f"{spec}'s session offered", timeout=20)
        count = len(bed.runs())
        bed.tmux("send-keys", "-t", pane, "-l", "hello")
        bed.tmux("send-keys", "-t", pane, "Enter")
        run = wait(bed, lambda: bed.runs()[count:], f"{spec}'s session started unclaimed", timeout=20)[0]
        wait(bed, lambda: of_hook(bed, run, "Stop"), f"{spec}'s answer")
        bed.tmux("send-keys", "-t", pane, "-l", "go")
        bed.tmux("send-keys", "-t", pane, "Enter")
        hooked = wait(bed, lambda: [r for r in of_hook(bed, run, "UserPromptSubmit")
                                    if r["event"].get("prompt") == "go"], f"the go typed into {spec}'s session", timeout=60)[0]
        wait(bed, lambda: len(of_hook(bed, run, "Stop")) >= 2, f"{spec}'s go answered: let through")
        return json.loads(hooked.get("out") or "null")

    assert go_in("garden 001", "garden 001") == {"systemMessage": "Claimed: doing, pushed."}
    assert "status: doing" in git(origins / "garden.git", "show", "main:work/001-beds.md")

    said = go_in("orchard 001", "orchard 001")
    assert said is not None and "decision" not in said, said
    assert said["systemMessage"].startswith("Claimed here, not pushed (")
    assert said["systemMessage"].endswith("): ./sync --pull pushes it.")
    assert "status: doing" in git(bed.projects / "orchard", "show", "HEAD:work/001-pruning.md")

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_a_command_with_a_key_names_it_until_the_key_is_taken_twice(bed):
    """hill work/146: `:zoom` shows palace's toast "Also z: zoom on the ticked projects", which
    fades; after `z` twice, the 3rd `:zoom`, which would show it again, doesn't. The toast wraps
    in palace's narrow pane, so its first words stand for it."""
    hint = "Also z:"
    bed.start()
    app, strip = palace_up(bed)
    command(bed, app, strip, "zoom")
    wait(bed, lambda: hint in bed.screen(app), "the hint after the 1st :zoom")
    wait(bed, lambda: hint not in bed.screen(app), "the hint faded", timeout=20)
    until(lambda: (bed.panes() or {}).get(strip, (0,) * 5)[3] == 1, "the strip on its row")
    for _ in range(2):
        bed.tmux("send-keys", "-t", app, "z")
        time.sleep(0.5)
    command(bed, app, strip, "zoom")  # the 2nd, never shown
    command(bed, app, strip, "zoom")  # the 3rd, shown but for the key taken twice
    counts = bed.home / ".local" / "state" / "palace" / "hints.json"
    zoom = until(lambda: (json.loads(counts.read_text()).get("zoom on the ticked projects") or {}).get("long") == 3
                 and json.loads(counts.read_text())["zoom on the ticked projects"], "the 3rd :zoom counted")
    assert zoom == {"long": 3, "shown": 1, "short": 2}  # both z's counted, the 3rd :zoom shown none
    assert hint not in bed.screen(app)
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_a_machines_turn_reads_its_word_and_a_loops_ready_never_reads_go(bed):
    """hill work/114: the scan's `turn` sets the mark at the end of a line. A `running` item
    with a `check:` that ./checks hasn't judged yet reads *check⏳* (hill 087 after its gate);
    a loop's `ready` with its timer armed reads *loop⏳*, and with it stopped, Pierre's,
    *due⏳*, never *go* (quantum-circuits 002 with `loop:` and `driver:`, from hill 115); a
    plain `ready` of Pierre's reads *go*, so the last is no accident. Stands for 114's look
    at the real scan (Pierre, 2026-11-23: its windows moved or closed)."""
    work = bed.projects / "garden" / "work"
    head = "---\nstatus: {}\nsince: 2026-11-01\ncreated: 2026-11-01\n{}next: Next.\n---\n# {}\n\n## Goal\nGoal.\n"
    (work / "001-beds.md").write_text(head.format("running", "host: box\ncheck: work/001/check\n", "Raised beds"))
    (work / "002-compost.md").write_text(head.format("ready", "loop: 002\ndriver: box:systemd:qc-loop.timer\n", "Compost bins"))
    (work / "003-watering.md").write_text(head.format("ready", "loop: 003\ndriver: box:systemd:w-loop.timer\n", "Watering rounds"))
    orchard = bed.projects / "orchard" / "work"
    item(orchard, "001-pruning.md", "ready", "Winter pruning")
    for repo in (work.parent, orchard.parent):
        git(repo, "commit", "-qam", "the states")
        git(repo, "push", "-q")
    scan = bed.projects / "scan"  # palace shows the scan's marks only where the folder has one
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    where = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    bed.scan({
        "garden/work/001-beds.md": {"status": "running", "due": True,
                                    "turn": {"who": "checks", "why": "check: no verdict yet", "where": "box"}},
        "garden/work/002-compost.md": {"status": "ready", "due": False,
                                       "turn": {"who": "loop", "why": "loop: qc-loop.timer armed", "where": "box"}},
        "garden/work/003-watering.md": {"status": "ready", "due": True,
                                        "turn": {"who": "pierre", "why": "loop: w-loop.timer stopped", "where": where}},
        "orchard/work/001-pruning.md": {"status": "ready", "due": True,
                                        "turn": {"who": "pierre", "why": "ready: waits for your go", "where": where}},
    })
    bed.start()
    app, strip = palace_up(bed)
    ends = {"001-beds": "check⏳", "002-compost": "loop⏳", "003-watering": "due⏳"}
    shown = lambda: {name: line_of(bed, app, name).rstrip() for name in ends}
    wait(bed, lambda: all(line.endswith(ends[name]) for name, line in shown().items()), f"the marks {ends}")
    assert not shown()["003-watering"].endswith("go") and not shown()["002-compost"].endswith("go")
    command(bed, app, strip, "select orchard 001")  # one project open at a time (hill work/113)
    wait(bed, lambda: line_of(bed, app, "001-pruning").rstrip().endswith("go"), "a plain ready's go")
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def focus_rounds(bed, swap_wait):
    """hill work/125's rounds: select an item with a click, wait `swap_wait` seconds, move the
    mouse across the preview into Claude's pane (a move each 10 ms), and watch the focus: it
    must land there within 1 s and stay 1.5 s. 10 rounds over three items, each with a live
    session (the stand-in uses the mouse as claude does). Returns the rounds where it didn't."""
    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")
    names = ["001-beds", "002-compost", "003-watering"]  # one project's, as one is open at a time (hill work/113)
    for spec in ("garden 001", "garden 002", "garden 003"):  # a live session in each, using the mouse as claude does
        run = work_on(bed, app, strip, spec)
        wait(bed, lambda: of_hook(bed, run, "SessionStart"), f"{spec}'s session up")  # no first answer after started()'s Ret
    jumps = []
    for round in range(10):
        name = names[round % len(names)]
        rows = bed.screen(app).splitlines()
        y = next(i for i, row in enumerate(rows) if name in row)
        bed.click(bed.panes()[app][0] + rows[y].index(name), y)
        time.sleep(swap_wait)
        panes = bed.panes()
        claude = max(panes, key=lambda p: panes[p][0])  # Claude's pane is the rightmost
        right = panes[claude][0] + 12  # a few moves inside it: Hover lets a first one pass as a nudge
        for x in range(panes[app][0] + 20, right + 1, 3):  # across the preview, a move each 10 ms
            bed.mouse(x, 10)
            time.sleep(0.01)
        def active():
            found = bed.panes() or {}
            rightmost = max(found, key=lambda p: found[p][0])
            return next((p for p, v in found.items() if v[4] == 1), None), rightmost
        took = time.time() + 1
        while time.time() < took and len(set(active())) != 1:
            time.sleep(0.05)
        if len(set(active())) != 1:
            jumps.append((round, name, "never took", active()[0]))
        else:
            end = time.time() + 1.5
            while time.time() < end:
                now, rightmost = active()
                if now != rightmost:
                    jumps.append((round, name, "left for", now))
                    break
                time.sleep(0.05)
        panes = bed.panes()
        bed.mouse(panes[app][0] + 5, 10)  # back over the list for the next selection
        time.sleep(0.3)
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0
    return jumps


def test_after_a_selection_the_focus_stays_in_claudes_pane_once_the_mouse_is_there(bed):
    """hill work/125: with the selection's pane in place (1.5 s), the focus the mouse gives
    Claude's pane stays, 10 rounds of 10. The jump 84271ae fixed, the preview's own Hover asking
    late behind the relay, wasn't seen here: green on hill-ops 84271ae^ too, 5 runs of 5, so this
    is a guard, not that fix's proof."""
    jumps = focus_rounds(bed, 1.5)
    assert not jumps, f"the focus left Claude's pane in rounds {jumps}"


@pytest.mark.xfail(strict=True, reason="hill work/125's swap window: a move made straight after a selection "
                   "reaches the old Claude pane, palace swaps the item's in 0.3 s later, and the focus goes "
                   "to the preview (rounds 'left for' it) or never comes (seen 3 runs of 3, 2026-11-20)")
def test_moving_straight_after_a_selection_the_focus_stays_in_claudes_pane(bed):
    jumps = focus_rounds(bed, 0)
    assert not jumps, f"the focus left Claude's pane in rounds {jumps}"


def test_go_all_with_a_project_ticked_gives_the_go_only_in_it(bed):
    """hill work/152: garden 001 and orchard 001 both wait on your go; with orchard ticked,
    the go line and the Overview's *your go* count and show orchard's alone, garden's nowhere in
    the Overview (hill work/194, whose live check this stands for; its look is look-your-go.ans),
    and `:go all` asks for the one in the ticked projects, naming the other it leaves, and claims
    only orchard's: garden 001 stays ready, unclaimed.
    The session's start is not checked here: hill known-issues go-pane-ended-before-start."""
    where = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    for project, name, title in (("garden", "001-beds.md", "Raised beds"), ("orchard", "001-pruning.md", "Winter pruning")):
        work = bed.projects / project / "work"
        item(work, name, "ready", title)
        git(work.parent, "commit", "-qam", f"{project} 001 ready")
        git(work.parent, "push", "-q")
    scan = bed.projects / "scan"  # palace shows the scan's marks only where the folder has one
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    turn = {"who": "pierre", "why": "ready: waits for your go", "where": where}
    bed.scan({"garden/work/001-beds.md": {"status": "ready", "due": True, "turn": turn},
              "orchard/work/001-pruning.md": {"status": "ready", "due": True, "turn": turn}})
    bed.start(cols=200)  # the list wide enough for the whole go line
    app, strip = palace_up(bed)
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")
    command(bed, app, strip, "tick orchard")
    wait(bed, lambda: "☑ orchard/" in bed.screen(app), "orchard ticked")
    bed.tmux("send-keys", "-t", app, "M-c")  # the panel, on its line
    wait(bed, lambda: (bed.panes().get(strip) or (0,) * 5)[3:] > (1, 0) and "Overview" in bed.screen(strip),
         "the panel open, focused")
    for key in ("Up", "BTab"):  # up to the settings, and the group before them: the Overview
        bed.tmux("send-keys", "-t", strip, key)
        time.sleep(0.3)
    wait(bed, lambda: "your go" in bed.screen(strip) and "001-pruning" in bed.screen(strip), "the Overview shown")
    bed.look("look-your-go")
    assert "go: 1 here (1 ready) · :go all" in bed.screen(app)  # the list's go line
    assert "go: 1 here (1 ready) · :go all" in bed.screen(strip)  # the group's heading
    assert "001-beds" not in bed.screen(strip)
    bed.tmux("send-keys", "-t", strip, "Escape")
    command(bed, app, strip, "go all")
    answer_yes(bed, strip, "in the ticked projects on")
    assert "(1 more in the others)" in bed.screen(strip)
    origins = bed.projects.parent.parent / "origins"
    wait(bed, lambda: "status: doing" in git(origins / "orchard.git", "show", "main:work/001-pruning.md"), "orchard 001 claimed")
    time.sleep(2)
    assert "status: ready" in git(origins / "garden.git", "show", "main:work/001-beds.md")  # garden's left
    assert "status: ready" in (bed.projects / "garden" / "work" / "001-beds.md").read_text()

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def instances_started(bed):
    """The instance of each hill-ops start, oldest first, from the event logs."""
    return [row["instance"] for row in sorted(of(bed, "start"), key=lambda row: row["time"])]


def test_a_tick_in_one_palace_shows_in_one_beside_it_and_in_one_resumed_after(bed):
    """hill work/188: two palaces at once on one machine, in two hill-ops instances, show one
    tick set. orchard ticked in the first shows ticked in the second; garden ticked in the
    second, after a selection there wrote its session, keeps orchard in both. The second
    quits, the first unticks orchard, and the second, started again on its own instance,
    shows garden alone: what 12-07's restart did, an instance that kept old ticks."""
    bed.start()
    app, strip = palace_up(bed)
    other = bed.beside()
    other.start()
    other_app, other_strip = palace_up(other)
    first, second = until(lambda: len(set(found := instances_started(bed))) == 2 and found, "two instances")

    command(bed, app, strip, "tick orchard")
    wait(bed, lambda: "☑ orchard/" in bed.screen(app), "orchard ticked in the first")
    wait(other, lambda: "☑ orchard/" in other.screen(other_app), "orchard ticked in the second, beside it", timeout=10)

    command(other, other_app, other_strip, "select garden 002")
    command(other, other_app, other_strip, "tick garden")
    for which, pane in ((other, other_app), (bed, app)):
        wait(which, lambda: all(f"☑ {p}/" in which.screen(pane) for p in ("garden", "orchard")),
             f"garden and orchard ticked in the {'second' if which is other else 'first'}", timeout=10)

    other.tmux("send-keys", "-t", other_app, "q")
    assert other.terminal.wait(20) == 0
    command(bed, app, strip, "tick orchard")
    wait(bed, lambda: "☐ orchard/" in bed.screen(app), "orchard unticked in the first")
    other.start()
    other_app, other_strip = palace_up(other)
    assert instances_started(bed)[2] == second  # the second's own instance, resumed
    wait(other, lambda: "☑ garden/" in other.screen(other_app) and "☐ orchard/" in other.screen(other_app),
         "garden alone ticked in the second, started again", timeout=10)

    for which, pane in ((other, other_app), (bed, app)):
        which.tmux("send-keys", "-t", pane, "q")
        assert which.terminal.wait(20) == 0


def claude_stays_on(bed, title):
    """Claude's pane stays on `title`'s session once a go shows it: hill's
    go-pane-ended-before-start was the list's rebuild for the go highlighting
    the note it was on after the go's, whose pane came back 0.3 s later and
    ended the new one (10 runs in 12 on 2026-12-04, hill work/186)."""
    time.sleep(1)  # past CLAUDE_AFTER (0.3 s), when that pane came back
    shown = [row.get("claude") for row in of(bed, "panes")]
    assert title in shown and shown[-1] == title, shown


@pytest.mark.xfail(strict=False, reason="hill known-issues work-go-lost-before-the-offer: the go typed before the "
                   "offer is lost and started() presses Ret, so the session starts without `go` (1 run in 12 on "
                   "2026-12-04); go-pane-ended-before-start, its xfail until then, fixed by hill work/186")
def test_go_all_starts_the_session_of_the_item_it_claims(bed):
    """hill work/118: `:go all` claims a ready item `doing` and starts its session. Seen in
    hill work/152's scenario, on the code before it too: orchard 001's pane opens, a second
    later palace is back on garden and the pane is ended, so no session starts."""
    where = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    work = bed.projects / "orchard" / "work"
    item(work, "001-pruning.md", "ready", "Winter pruning")
    git(work.parent, "commit", "-qam", "orchard 001 ready")
    git(work.parent, "push", "-q")
    scan = bed.projects / "scan"  # palace shows the scan's marks only where the folder has one
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    bed.scan({"orchard/work/001-pruning.md": {"status": "ready", "due": True, "turn": {
        "who": "pierre", "why": "ready: waits for your go", "where": where}}})
    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")
    command(bed, app, strip, "go all")
    answer_yes(bed, strip, "Give the go to 1 item")
    run = started(bed, 0, "orchard's session started")
    claude_stays_on(bed, "Claude on orchard 001-pruning")
    assert run["argv"][-1] == "go"

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def ask_go(bed, item, by="bed:phone"):
    """A go asked of palace from outside its screen (hill work/186), written as a caller
    such as parker's cards writes it, by the file format hill's docs/goes-asked.md gives:
    under a hidden name, renamed in. Returns where palace's answer goes."""
    folder = bed.home / ".local" / "state" / "palace" / "goes-asked"
    folder.mkdir(parents=True, exist_ok=True)
    now = time.gmtime()
    rid = time.strftime("%Y%m%dT%H%M%S", now) + ".000000Z-bed001"
    tmp = folder / f".{rid}.tmp"
    tmp.write_text(json.dumps({"item": item, "by": by, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", now)}))
    tmp.rename(folder / f"{rid}.json")
    return folder / f"{rid}.answer"


def last_answer(path):
    """palace's answer at `path` once it is one of its last (given, refused, lapsed, failed)."""
    try:
        got = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return got if got.get("state") in ("given", "refused", "lapsed", "failed") else None


def ready_orchard(bed, runner=False):
    """orchard 001 ready and yours, pushed; the scan names this machine the runner's with `runner`."""
    where = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    work = bed.projects / "orchard" / "work"
    item(work, "001-pruning.md", "ready", "Winter pruning")
    git(work.parent, "commit", "-qam", "orchard 001 ready")
    git(work.parent, "push", "-q")
    scan = bed.projects / "scan"  # palace shows the scan's marks only where the folder has one
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    bed.scan({"orchard/work/001-pruning.md": {"status": "ready", "due": True, "turn": {
        "who": "pierre", "why": "ready: waits for your go", "where": where}}})
    if runner:
        state = bed.home / ".local" / "state" / "work-scan.json"
        state.write_text(json.dumps({**json.loads(state.read_text()), "runner_host": where}))
    return work


def test_a_go_asked_from_outside_starts_its_session_and_answers_how(bed):
    """hill work/186: a request file in palace's state folder is a go, given as `:go ITEM`
    gives one, asking nothing; off the runner's machine it is claimed `doing`, the commit
    says who asked, its session starts with "go", and the answer beside the request says
    given, by a session, with the id its hook gave, and Claude's pane stays on it. Before
    hill work/186's fix, 3 runs in 7: claimed and committed, the pane ended within the second
    (go-pane-ended-before-start), and after 60 s the answer said failed."""
    work = ready_orchard(bed)
    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")
    answer = ask_go(bed, "orchard/work/001-pruning.md")
    wait(bed, lambda: "go asked by bed:phone from" in git(work.parent, "log", "-1", "--format=%s"), "the claim committed")
    assert "status: doing" in (work / "001-pruning.md").read_text()
    got = wait(bed, lambda: last_answer(answer), "palace's answer to the request", timeout=80)
    claude_stays_on(bed, "Claude on orchard 001-pruning")
    assert (got["state"], got["how"]) == ("given", "session"), got
    assert got.get("session") == session_of(bed.runs()[0])

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_a_go_asked_on_the_runners_machine_writes_go_for_the_runner_and_answers_how(bed):
    """hill work/186: on the runner's machine a request for a ready item writes `go:` today,
    as `:go` does there, starts no session, and the answer says given, for the runner."""
    work = ready_orchard(bed, runner=True)
    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")
    answer = ask_go(bed, str(work / "001-pruning.md"))
    got = wait(bed, lambda: last_answer(answer), "palace's answer to the request", timeout=30)
    assert (got["state"], got["how"]) == ("given", "runner"), got
    assert re.search(r"^go: \d{4}-\d\d-\d\d$", (work / "001-pruning.md").read_text(), re.M)
    assert bed.runs() == []

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_how_each_go_asked_ended_is_logged_one_asked_while_palace_was_closed_too(bed):
    """hill work/201: a go asked two hours before palace opened is given to nobody, and one
    asked by `palace go` is given to the runner; each leaves one `go-ended` row in
    goes/<host>.jsonl, with who asked and how it ended, and nobody waiting for the answer."""
    work = ready_orchard(bed, runner=True)
    old = ask_go(bed, "orchard/work/001-pruning.md", by="bed:closed")
    request = old.with_suffix(".json")
    request.write_text(json.dumps({**json.loads(request.read_text()), "at": "2026-12-04T14:27:00Z"}))
    ended = lambda: [r for p in (bed.projects / "goes").glob("*.jsonl") for r in map(json.loads, p.read_text().splitlines())
                     if r["kind"] == "go-ended"]
    bed.start()
    app, strip = palace_up(bed)
    [row] = wait(bed, ended, "the go asked while palace was closed, logged", timeout=30)
    assert (row["state"], row["by"], row["item"]) == ("lapsed", "bed:closed", "orchard/work/001-pruning.md"), row
    assert "go:" not in (work / "001-pruning.md").read_text()

    src = os.environ.get("BED_HILL") or str(BED_HILL / "src")
    asked = subprocess.run([str(HILL_PYTHON), "-m", "hill", "go", "orchard/work/001-pruning.md", "--by", "bed:phone", "--no-wait"],
                           env={"HOME": str(bed.home), "PATH": os.environ["PATH"], "PYTHONPATH": src, "PALACE_VAULT": str(bed.projects)},
                           capture_output=True, text=True, timeout=30)
    assert asked.returncode == 0, asked.stdout + asked.stderr
    rows = wait(bed, lambda: len(ended()) == 2 and ended(), "the go given, logged", timeout=30)
    assert (rows[1]["id"], rows[1]["state"], rows[1]["how"], rows[1]["by"]) == (
        json.loads(asked.stdout)["id"], "given", "runner", "bed:phone"), rows

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def test_a_look_holds_each_pane_where_it_sits_with_its_colours(bed, tmp_path, monkeypatch):
    """work/053, part 3: `look` writes the whole window, palace, its preview
    and the strip, as ANSI text, each pane's text at its place and in its
    colours, the temp HOME written ~; to $BED_LOOKS when it names a folder."""
    from rich.cells import cell_len
    looks = tmp_path / "looks"
    looks.mkdir()
    monkeypatch.setenv("BED_LOOKS", str(looks))
    bed.start()
    panes = until(lambda: bed.panes(3), "palace, its preview and the strip")
    app = next(p for p, (left, top, *_) in panes.items() if left == 0 and top == 0)
    until(lambda: "garden" in bed.screen(app), "the notes")
    def screens():
        return {pane: (place, bed.screen(pane)) for pane, place in bed.panes().items()}

    for _ in range(10):  # the screens it is checked against are the ones it took
        before = screens()
        path = bed.look("start")
        if screens() == before:
            break
    assert path == looks / "start.ans"
    text = path.read_text()
    assert "\x1b[" in text, "no colours"
    rows = ESCAPE.sub("", text).split("\n")
    home = str(bed.home)
    assert home not in text and bed.env["HILL_RUNTIME_DIR"] not in text
    for pane, ((left, top, width, height, _), screen) in before.items():
        for i, line in enumerate(screen.split("\n")[:height]):
            line = line.replace(home, "~").rstrip()
            if line:
                row = rows[top + i]
                at = row.find(line)
                assert at >= 0 and cell_len(row[:at]) == left, (pane, i, line, row)
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_the_top_line_says_a_go_is_claiming_while_its_push_takes_seconds(bed):
    """hill work/154: a go's claim (a fetch, a commit, a push) takes 5-11 s on most goes; while
    it is in flight the list's top line says *claiming garden 001…* (the list is narrow),
    and once it lands the line goes. garden's origin holds each push 6 s, as a slow network does.
    The session's start is not checked here: hill known-issues go-pane-ended-before-start."""
    where = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    work = bed.projects / "garden" / "work"
    item(work, "001-beds.md", "ready", "Raised beds")
    git(work.parent, "commit", "-qam", "garden 001 ready")
    git(work.parent, "push", "-q")
    origin = bed.projects.parent.parent / "origins" / "garden.git"
    hook = origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\ncat >/dev/null\nsleep 6\n")
    hook.chmod(0o755)
    scan = bed.projects / "scan"  # palace shows the scan's marks only where the folder has one
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    bed.scan({"garden/work/001-beds.md": {"status": "ready", "due": True,
                                          "turn": {"who": "pierre", "why": "ready: waits for your go", "where": where}}})
    bed.start(cols=200)  # the list ~50 columns; at 120 it is ~30 and cuts *claiming garden 001…*
    app, strip = palace_up(bed)
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")
    command(bed, app, strip, "go garden 001")
    wait(bed, lambda: "claiming garden 001…" in bed.screen(app), "the top line: claiming garden 001")
    assert "status: ready" in git(origin, "show", "main:work/001-beds.md")  # said while the push is held
    wait(bed, lambda: "status: doing" in git(origin, "show", "main:work/001-beds.md"), "garden 001 claimed", timeout=30)
    wait(bed, lambda: "claiming garden 001" not in bed.screen(app), "the line gone once the claim landed")

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_a_go_typed_at_the_offer_says_ctrl_c_waits_and_a_ctrl_c_leaves_the_claim_whole(bed):
    """hill work/172: "go" typed at the offer of an item waiting for its go claims it, and
    its line says *Ctrl-C waits*; a Ctrl-C while garden's origin holds the push (6 s) says
    *Still claiming*, and the claim lands all the same."""
    where = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    work = bed.projects / "garden" / "work"
    item(work, "001-beds.md", "ready", "Raised beds")
    git(work.parent, "commit", "-qam", "garden 001 ready")
    git(work.parent, "push", "-q")
    origin = bed.projects.parent.parent / "origins" / "garden.git"
    hook = origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\ncat >/dev/null\nsleep 6\n")
    hook.chmod(0o755)
    scan = bed.projects / "scan"
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    bed.scan({"garden/work/001-beds.md": {"status": "ready", "due": True,
                                          "turn": {"who": "pierre", "why": "ready: waits for your go", "where": where}}})
    bed.start()
    app, strip = palace_up(bed)
    command(bed, app, strip, "select garden/work/001-beds.md")

    def joined(pane):  # Claude's pane is narrow: its lines wrap
        return bed.tmux("capture-pane", "-p", "-J", "-t", pane)

    pane = wait(bed, lambda: next((p for p in bed.panes() if "Claude on garden 001" in joined(p)
                                   and "Type a question" in joined(p)), None), "001's offer", timeout=20)
    bed.tmux("send-keys", "-t", pane, "-l", "go")
    bed.tmux("send-keys", "-t", pane, "Enter")
    wait(bed, lambda: "Ctrl-C waits" in joined(pane), "the claim's line says Ctrl-C waits")
    assert "status: ready" in git(origin, "show", "main:work/001-beds.md")  # said while the push is held
    bed.tmux("send-keys", "-t", pane, "C-c")
    wait(bed, lambda: "Still claiming" in joined(pane), "a Ctrl-C answered")
    wait(bed, lambda: "status: doing" in git(origin, "show", "main:work/001-beds.md"), "garden 001 claimed", timeout=30)

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_the_top_line_counts_the_done_items_hidden_and_a_click_shows_them(bed):
    """hill work/165: with List → Hide done items at now, garden's done item leaves the list
    and the top line says *1 done hidden*; a click on the words shows just it, as a filter.
    Pushed, as an item still to push stays in the list."""
    work = bed.projects / "garden" / "work"
    item(work, "004-fence.md", "done", "Fence")
    git(work.parent, "add", ".")
    git(work.parent, "commit", "-qm", "garden 004 done")
    git(work.parent, "push", "-q")
    palace = bed.home / ".config" / "palace"
    palace.mkdir(parents=True)
    (palace / "settings.json").write_text('{"notes": {"hide_done": "now"}}')
    bed.start(cols=200)  # room on the top line past the fixture's long path
    app, strip = palace_up(bed)
    wait(bed, lambda: "1 done hidden" in bed.screen(app), "the top line: 1 done hidden")
    assert "004-fence" not in bed.screen(app)
    left, top = bed.panes()[app][:2]
    rows = bed.screen(app).splitlines()
    y = next(i for i, row in enumerate(rows) if "1 done hidden" in row)
    bed.click(left + rows[y].index("1 done hidden") + 2, top + y)
    # The list is ~50 columns, so the top line is cut before it says *hidden done items*;
    # Esc on the key line says a filter is on.
    wait(bed, lambda: "004-fence" in bed.screen(app) and "Esc  all notes" in bed.screen(app),
         "the click: the hidden item, under a filter")
    assert "001-beds" not in bed.screen(app) and "1 done hidden" not in bed.screen(app)  # just the hidden ones
    used = wait(bed, lambda: [r for r in of(bed, "used") if r["action"] == "show_hidden"], "the click in the log")
    assert [(r["by"], r["part"]) for r in used] == [("click", "List")]

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_a_look_saved_in_an_items_folder_shows_in_palaces_list_and_preview(bed, monkeypatch):
    """work/053, part 3: a look saved to an item's work/NNN/ is in palace's
    list, and selected, the preview pane shows the screen it holds."""
    folder = bed.projects / "garden" / "work" / "002"
    folder.mkdir()
    monkeypatch.setenv("BED_LOOKS", str(folder))
    bed.start()
    panes = until(lambda: bed.panes(3), "palace, its preview and the strip")
    app = next(p for p, (left, top, *_) in panes.items() if left == 0 and top == 0)
    until(lambda: "garden" in bed.screen(app), "the notes")
    bed.look("look-start")
    # Its folder comes into the list with it, closed as any folder that comes from outside
    # (hill work/181): a click on the folder's line opens it.
    until(lambda: "002/" in bed.screen(app), "the look's folder in the list")
    assert "look-start" not in bed.screen(app)
    left, top = bed.panes()[app][:2]
    rows = bed.screen(app).splitlines()
    y = next(i for i, row in enumerate(rows) if "002/" in row)
    bed.click(left + rows[y].index("002/") + 1, top + y)
    until(lambda: "look-start" in bed.screen(app), "the look in the list")

    def beside():
        return "\n".join(bed.screen(p) for p in bed.panes() if p != app)

    shown = ""
    for key in ["Up"] * 12 + ["Down"] * 20:  # palace starts on an item, below the look or above it
        deadline = time.monotonic() + 1.5  # the preview follows each move a moment later
        while time.monotonic() < deadline and "palace · ~/projects" not in (shown := beside()):
            time.sleep(0.2)
        if "palace · ~/projects" in shown:
            break
        bed.tmux("send-keys", "-t", app, key)
    assert "palace · ~/projects" in shown and "■ ■ ■" in shown, shown  # palace's header and calendar, as the look took them
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_the_log_says_when_the_window_lost_the_focus_and_got_it_back(bed):
    # work/057: the terminal tells tmux its window lost the focus and got it back
    # (focus-events), tmux's hooks set @hill-away, and the strip logs `away` and
    # `back`, how long in seconds; real tmux, real palace, the terminal's own reports.
    bed.start()
    palace_up(bed)
    os.write(bed.terminal.fd, b"\x1b[O")
    away = until(lambda: of(bed, "away"), "away")[0]
    time.sleep(1.5)
    os.write(bed.terminal.fd, b"\x1b[I")
    back = until(lambda: of(bed, "back"), "back")[0]
    assert away["app"] is None and back["app"] is None
    assert back["seconds"] == round((back["ms"] - away["ms"]) / 1000) >= 1


def test_the_log_has_the_settings_a_toggle_by_app_a_link_clicked_a_tick_that_did_nothing_and_a_click_on_nothing(bed):
    # work/057, real palace in real hill-ops: the settings in force at the start, a
    # toggle palace made itself (`by: app`), a link in the preview clicked (a click, not a
    # key: the restart chip's way too, ChipClicks), `t` on Home.md, in no project (noop),
    # and a click below the list's lines (`nothing`, on blank).
    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: [r["app"] for r in of(bed, "settings")] == ["hill", "palace"], "the settings at start and hello")
    command(bed, app, strip, "calendar")
    wait(bed, lambda: [r for r in of(bed, "settings.changed") if r.get("by") == "app"], "the toggle, by app")
    command(bed, app, strip, "select Home")
    wait(bed, lambda: "Home" in bed.screen(app) and len(bed.panes()) >= 3, "Home selected, its preview beside")
    bed.tmux("send-keys", "-t", app, "t")
    wait(bed, lambda: [r for r in of(bed, "used") if r["action"] == "tick"], "the tick", timeout=10)
    preview = next(p for p in bed.panes() if p not in (app, strip) and "garden" in bed.screen(p) and "Home" in bed.screen(p))
    left, top = bed.panes()[preview][:2]
    rows = bed.screen(preview).splitlines()
    y = next(i for i, row in enumerate(rows) if "garden" in row and "Home" not in row)
    bed.click(left + rows[y].index("garden") + 1, top + y)
    wait(bed, lambda: [r for r in of(bed, "used") if r["action"] == "link"], "the link clicked")
    left, top = bed.panes()[app][:2]
    rows = bed.screen(app).splitlines()
    last = max(i for i, row in enumerate(rows) if "Home" in row or "orchard" in row or "garden" in row)
    bed.click(left + 6, top + last + 2)
    wait(bed, lambda: [r for r in of(bed, "used") if r["action"] == "nothing"], "the click on nothing")

    toggle = next(r for r in of(bed, "settings.changed") if r.get("by") == "app")
    assert (toggle["app"], toggle["group"], toggle["key"]) == ("palace", "calendar", ["notes", "calendar"])
    tick = next(r for r in of(bed, "used") if r["action"] == "tick")
    assert (tick["by"], tick["part"], tick.get("outcome")) == ("key", "List", "noop")
    link = next(r for r in of(bed, "used") if r["action"] == "link")
    assert (link["by"], link["part"]) == ("click", "Preview")
    nothing = next(r for r in of(bed, "used") if r["action"] == "nothing")
    assert (nothing["by"], nothing["part"], nothing.get("on")) == ("click", "List", "blank")
    assert of(bed, "used.dropped") == []


def test_a_desk_draws_parkers_cards_for_its_project(bed):
    """hill work/191: garden's desk, its work/README.md, starts its preview with parker's cards for
    garden, from the draw.json parker writes (or sync's copy of it): a Decide, a turn, an item a live
    session holds, a candidate, under when they were drawn, orchard's card not among them, which orchard's
    own desk counts in the list, not shown yet. The files replica left draw nothing, there or in the
    Overview. Stands for 191's live check."""
    scan = bed.projects / "scan"
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    bed.scan({})
    state = bed.home / ".local" / "state"
    card = lambda kind, name, **more: {"kind": kind, "path": f"garden/work/{name}.md", "project": "garden", "id": name, **more}
    draw = {"at": "2026-12-15T09:10:33Z", "scanned": "2026-12-15T09:09:25Z", "cards": [
        card("decide", "003-watering", question="Which hose waters the beds?"),
        card("turn", "001-beds", why="ready: waits for your go", next="Dig"),
        {"kind": "turn", "path": "orchard/work/001-pruning.md", "project": "orchard", "id": "o", "why": "orchard's own turn"},
        {"kind": "sweep", "path": None, "project": "garden", "id": "s", "rows": [{"slug": "a-rain-barrel", "what": "Keep the rain"}]}],
        "live_items": [{"path": "garden/work/002-compost.md", "project": "garden", "title": "Compost bins", "holder": {"name": "Moss"}}]}
    (state / "parker").mkdir(parents=True)
    (state / "parker" / "draw.json").write_text(json.dumps(draw))
    (state / "replica").mkdir(parents=True)
    (state / "replica" / "desk.json").write_text(json.dumps({"at": "2026-12-14T06:00:00Z", "brief": "b", "projects": {
        "garden": {"rows": [{"kind": "close", "path": "garden/work/001-beds.md", "why": "replica's frozen row"}]}}}))
    (state / "replica" / "reports.jsonl").write_text(json.dumps(
        {"id": "r-20261214T100000Z", "items": [{"path": "garden/work/001-beds.md", "why": "replica's frozen report"}]}) + "\n")
    (state / "palace").mkdir(parents=True, exist_ok=True)
    (state / "palace" / "replica.json").write_text(json.dumps({"read": "r-20261130T000000Z"}))
    (bed.home / ".config" / "hill" / "settings.json").write_text('{"open_at_start": true}')  # on the Overview
    bed.start(cols=240)  # wide enough that no row of the desk is cut before what it says
    app, strip = palace_up(bed)
    everything = lambda: "\n".join(bed.screen(p) for p in bed.panes())
    until(lambda: "garden" in bed.screen(app), "the notes")
    for _ in range(20):  # down the list to garden's desk; the preview follows each move a moment later
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and "◇ desk" not in (screen := everything()):
            time.sleep(0.2)
        if "◇ desk" in screen:
            break
        bed.tmux("send-keys", "-t", app, "Down")
    # the preview's words, in palace's pane after the list's edge or, once it has joined, in its own, joined as they wrap
    words = lambda: " ".join(" ".join(line.split("│")[-1] for line in everything().splitlines()).split())
    for row in ("❓ 003 Which hose waters the beds?", "⏳ 001 ready: waits for your go",
                "& 002 Compost bins, in session Moss", "✚ a-rain-barrel Keep the rain"):
        until(lambda: row in words(), f"the row {row}")
    day = datetime.fromisoformat("2026-12-15T09:09:25+00:00").astimezone()
    until(lambda: f"◇ desk {day:%Y-%m-%d %H:%M}" in words(), "when the cards were drawn")
    assert "orchard's own turn" not in words() and "replica's frozen" not in words()
    desks = lambda: re.findall(r"── +desk\b *(\d+◇)?", bed.screen(app))  # each desk's line in the list, its count
    until(lambda: desks() == [""], "garden's rows seen")
    bed.tmux("send-keys", "-t", app, *["Down"] * 5, "Enter")  # past garden's items and README to orchard/, which opens and folds garden (hill work/113)
    until(lambda: desks() == ["1◇"], "orchard's one still counted at its desk's line")
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_a_desk_counts_a_row_as_new_until_it_was_drawn_and_stayed_on(bed):
    """hill work/195: garden's desk has 15 rows. The cursor passing over it marks none; staying on it
    marks the 12 it draws, and *+3 more, 3 new* counts the rest, as its line in the list does; a click
    on that draws them and takes the count off. goes/ gets the rows drawn, once each time. Stands for
    195's live check."""
    scan = bed.projects / "scan"
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    bed.scan({})
    parker = bed.home / ".local" / "state" / "parker"
    parker.mkdir(parents=True)
    ideas = [{"slug": f"idea-{n:02}", "what": f"thought {n:02}"} for n in range(14)]
    bed.start(cols=240)
    app, strip = palace_up(bed)
    new = lambda: re.search(r"── +desk\b *(\d+◇)?", bed.screen(app))
    command(bed, app, strip, "select garden 001")
    until(lambda: "ready" not in bed.screen(app) and new(), "the list, off the desk")
    time.sleep(1)
    (parker / "draw.json").write_text(json.dumps({"at": "2026-12-21T09:10:33Z", "scanned": "2026-12-21T09:09:25Z", "live_items": [], "cards": [
        {"kind": "turn", "path": "garden/work/001-beds.md", "project": "garden", "id": "t", "why": "ready: waits for your go"},
        {"kind": "sweep", "path": None, "project": "garden", "id": "s", "rows": ideas}]}))
    # the cards come once the cursor is off the desk, where palace may have started
    bed.tmux("send-keys", "-t", app, *["Up"] * 8)  # past the desk, which is above the items
    time.sleep(2)
    assert new()[1] == "15◇", "the cursor passing over the desk marked its rows seen"
    command(bed, app, strip, "select garden/work/README.md")
    until(lambda: new()[1] == "3◇", "the 12 rows drawn seen, the rest still counted")
    chip = "+3 more, 3 new"
    pane = until(lambda: next((p for p in bed.panes() if chip in bed.screen(p)), None), "the rest's chip")
    assert "idea-10" in bed.screen(pane) and "idea-11" not in bed.screen(pane)
    left, top = bed.panes()[pane][:2]
    rows = bed.screen(pane).splitlines()
    y = next(i for i, row in enumerate(rows) if chip in row)
    bed.click(left + rows[y].index(chip) + 2, top + y)
    until(lambda: "idea-13" in bed.screen(pane) and "more" not in bed.screen(pane), "the rest of the rows")
    until(lambda: new()[1] is None, "no row new")
    reads = [json.loads(line) for file in (bed.projects / "goes").glob("*.jsonl") for line in file.read_text().splitlines()]
    assert [(row["how"], len(row["rows"])) for row in reads if row["kind"] == "report-read"] == [("desk", 12), ("desk", 15)]
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0
    assert [(r["by"], r["part"]) for r in of(bed, "used") if r["action"] == "desk_more"] == [("click", "Preview")]


def test_no_tip_comes_unasked_as_the_panel_opens_and_alt_c_asks_one(bed):
    """hill-ops work/058: with Hill → Claude's tips at its default, only when asked, the panel
    opening at start asks Claude for nothing and its tip line offers one on Alt-c; Alt-c in the
    panel asks the stand-in for Claude, whose tip shows. Stands for 058's live check."""
    bed.env["FAKE_TIP"] = '{"tip": "Press m for the map"}'
    (bed.home / ".config" / "hill" / "settings.json").write_text('{"open_at_start": true}')  # the panel at start
    bed.start()
    app, strip = palace_up(bed)
    until(lambda: (bed.panes().get(strip) or (0,) * 5)[3] > 1 and "Overview" in bed.screen(strip), "the panel open")
    time.sleep(3)  # as long as a served tip took to be asked
    asked = lambda: [json.loads(line) for line in bed.agent_log.read_text().splitlines()] if bed.agent_log.exists() else []
    prompts = lambda: [m["params"]["prompt"][0]["text"] for m in asked() if m.get("method") == "session/prompt"]
    assert prompts() == []
    until(lambda: "A tip from Claude" in bed.screen(strip), "the tip line's offer")
    bed.tmux("send-keys", "-t", strip, "M-c")
    until(lambda: "Press m for the map" in bed.screen(strip), "the tip asked and shown", timeout=30)
    assert len(prompts()) == 1 and prompts()[0].startswith("Tip, asked")
    bed.tmux("send-keys", "-t", strip, "Escape")
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


GLYPHS = {"open": "○", "ready": "▶", "waiting": "□", "running": "◐", "to commit": "✚", "to push": "↑", "done": "✓"}
"""Each status's glyph, as palace draws it (hill work/162)."""


@pytest.mark.parametrize("theme", ["textual-dark", "textual-light"])
def test_each_status_draws_a_glyph_of_its_own_in_the_list_and_the_overview(bed, theme):
    """hill work/162: a work item's status reads from its glyph's shape, in its colour,
    not a dot's colour alone, in palace's list and in the Overview, and a sample's is
    ◌. garden holds an item of each status; done ones by git: one pushed, one committed
    not pushed, one changed not committed. Stands for 162's live check; with BED_LOOKS
    set, the window's look is saved as look-glyphs.ans. hill work/170: the same in
    textual-light, whose look is look-light-palette.ans, for Pierre's eyes on its shades."""
    today = time.strftime("%Y-%m-%d")
    work = bed.projects / "garden" / "work"
    for name, status, title in [("004-seed.md", "ready", "Seed order"), ("005-rain.md", "running", "Rain gauge"),
                                ("006-shed.md", "done", "Shed roof"), ("007-path.md", "done", "Gravel path"),
                                ("009-beds-sample.md", "waiting", "Sample beds")]:
        item(work, name, status, title)
    for name in ("006-shed.md", "007-path.md"):  # hidden once done a while: done today
        path = work / name
        path.write_text(path.read_text().replace("since: 2026-11-01", f"since: {today}"))
    garden = bed.projects / "garden"
    git(garden, "add", "work")
    git(garden, "commit", "-qm", "more items")
    git(garden, "push", "-q")
    item(work, "008-gate.md", "done", "Garden gate")  # to commit: not committed
    (work / "008-gate.md").write_text((work / "008-gate.md").read_text().replace("since: 2026-11-01", f"since: {today}"))
    path = work / "007-path.md"  # to push: committed, not pushed
    path.write_text(path.read_text() + "More.\n")
    git(garden, "commit", "-qam", "more on the path")
    (bed.home / ".config" / "hill" / "settings.json").write_text('{"open_at_start": true}')  # on the Overview
    if theme != "textual-dark":
        (bed.home / ".config" / "palace").mkdir(parents=True, exist_ok=True)
        (bed.home / ".config" / "palace" / "settings.json").write_text(json.dumps({"theme": theme}))
    bed.start()
    app, strip = palace_up(bed)
    wanted = {"001-beds": "open", "003-watering": "waiting", "004-seed": "ready", "005-rain": "running",
              "008-gate": "to commit", "007-path": "to push", "006-shed": "done"}

    def drawn(screen, name):
        """The glyph before `name` on its line of `screen`, or None."""
        line = next((l for l in screen.splitlines() if name in l), "")
        found = re.search(rf"(\S) +(?:garden \d+ )?{re.escape(name)}", line)
        return found.group(1) if found else None

    glyphs = {name: GLYPHS[status] for name, status in wanted.items()} | {"009-beds-sample": "◌"}

    def glyphs_listed():
        return {name: drawn(bed.screen(app), name) for name in glyphs} == glyphs

    try:  # for every glyph, not every name: the list can be caught mid-draw
        until(glyphs_listed, "every glyph in the list")
    except AssertionError:  # say which one is wrong
        listed = bed.screen(app)
        assert {name: drawn(listed, name) for name in glyphs} == glyphs, listed
        raise
    shown = until(lambda: all(n in (s := bed.screen(strip)) for n in ("001-beds", "004-seed", "005-rain")) and s,
                  "the items in the Overview")
    for name in ("001-beds", "003-watering", "004-seed", "005-rain"):  # what's in progress
        assert drawn(shown, name) == GLYPHS[wanted[name]], shown
    if theme != "textual-dark":  # hill work/170: the preview of a waiting item, the list focused, its cursor on it
        bed.tmux("send-keys", "-t", strip, "Escape")
        command(bed, app, strip, "select garden/work/003-watering.md")
        until(lambda: "waiting · next" in "".join(bed.screen(p) for p in bed.panes()), "the preview's waiting · next")
        bed.tmux("select-pane", "-t", app)
        until(lambda: bed.panes()[app][4] == 1, "the list focused")
        time.sleep(0.5)
    if os.environ.get("BED_LOOKS"):
        bed.look("look-glyphs" if theme == "textual-dark" else "look-light-palette")
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_go_asks_while_the_overviews_cursor_is_on_another_item(bed):
    """hill work/164: garden 001 and orchard 001 both wait on your go; the list's selection is
    orchard 001, and the Overview's cursor is moved to garden 001. `:go` asks, naming both
    (hill-ops's `command` carries the cursor's line); Esc gives no go, and Ret gives it to the
    list's item, orchard's, garden's left ready. Stands for 164's live check."""
    where = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    for project, name, title in (("garden", "001-beds.md", "Raised beds"), ("orchard", "001-pruning.md", "Winter pruning")):
        work = bed.projects / project / "work"
        item(work, name, "ready", title)
        git(work.parent, "commit", "-qam", f"{project} 001 ready")
        git(work.parent, "push", "-q")
    scan = bed.projects / "scan"  # palace shows the scan's marks only where the folder has one
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    turn = {"who": "pierre", "why": "ready: waits for your go", "where": where}
    bed.scan({"garden/work/001-beds.md": {"status": "ready", "due": True, "turn": turn},
              "orchard/work/001-pruning.md": {"status": "ready", "due": True, "turn": turn}})
    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")
    command(bed, app, strip, "select orchard 001")
    wait(bed, lambda: "Claude on orchard 001" in "\n".join(bed.screen(p) for p in bed.panes()), "orchard 001 selected")

    bed.tmux("send-keys", "-t", app, "M-c")  # the panel, on its line
    wait(bed, lambda: (bed.panes().get(strip) or (0,) * 5)[3:] > (1, 0) and "Overview" in bed.screen(strip),
         "the panel open, focused")
    for key in ("Up", "BTab"):  # up to the settings, and the group before them: the Overview
        bed.tmux("send-keys", "-t", strip, key)
        time.sleep(0.3)
    wait(bed, lambda: "001-beds" in bed.screen(strip) and "001-pruning" in bed.screen(strip), "the Overview shown")
    rows = [row for row in bed.screen(strip).splitlines()[1:] if re.search(r":go all|\d{3}-\w", row)]
    steps = next(n for n, row in enumerate(rows) if "001-beds" in row)  # the go line, then the items
    for key in ["Down", "Up"] if steps == 0 else ["Down"] * steps:
        bed.tmux("send-keys", "-t", strip, key)
        time.sleep(0.3)
    bed.tmux("send-keys", "-t", strip, "Escape")

    question = "Give the go to 001-pruning, the list's? The Overview is on 001-beds."
    command(bed, app, strip, "go")
    wait(bed, lambda: question in bed.screen(strip), "palace's question, naming both")
    bed.tmux("send-keys", "-t", strip, "Escape")
    time.sleep(2)
    origins = bed.projects.parent.parent / "origins"
    for project, name in (("garden", "001-beds.md"), ("orchard", "001-pruning.md")):  # Esc: no go
        assert "status: ready" in git(origins / f"{project}.git", "show", f"main:work/{name}")

    command(bed, app, strip, "go")
    answer_yes(bed, strip, question)
    wait(bed, lambda: "status: doing" in git(origins / "orchard.git", "show", "main:work/001-pruning.md"), "orchard 001 claimed")
    assert "status: ready" in git(origins / "garden.git", "show", "main:work/001-beds.md")  # garden's left

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_an_overview_pick_shows_the_session_keeps_the_focus_and_a_second_ret_starts_nothing(bed):
    """hill work/163: garden 001 waits on your go. In the Overview, Ret on its line shows its
    session in Claude's pane and the focus stays in the panel, so a second Ret only picks the
    line again: no stand-in starts. Both Rets go to the terminal, to whichever pane is active,
    as a real key does. Then a click on the list's *go* takes the focus to Claude's pane, as
    before. Stands for 163's live check."""
    where = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    work = bed.projects / "garden" / "work"
    item(work, "001-beds.md", "ready", "Raised beds")
    git(work.parent, "commit", "-qam", "001 ready")
    git(work.parent, "push", "-q")
    scan = bed.projects / "scan"  # palace shows the scan's marks only where the folder has one
    scan.write_text("#!/bin/sh\n")
    scan.chmod(0o755)
    bed.scan({"garden/work/001-beds.md": {"status": "ready", "due": True,
                                         "turn": {"who": "pierre", "why": "ready: waits for your go", "where": where}}})
    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: line_of(bed, app, "001-beds").rstrip().endswith("go"), "go at the end of 001's line")
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")

    bed.tmux("send-keys", "-t", app, "M-c")  # the panel, on its line
    wait(bed, lambda: (bed.panes().get(strip) or (0,) * 5)[3:] > (1, 0) and "Overview" in bed.screen(strip),
         "the panel open, focused")
    for key in ("Up", "BTab"):  # up to the settings, and the group before them: the Overview
        bed.tmux("send-keys", "-t", strip, key)
        time.sleep(0.3)
    wait(bed, lambda: "001-beds" in bed.screen(strip), "the Overview shown")
    rows = [row for row in bed.screen(strip).splitlines()[1:] if re.search(r":go all|\d{3}-\w", row)]
    steps = next(n for n, row in enumerate(rows) if "001-beds" in row)
    for key in ["Down", "Up"] if steps == 0 else ["Down"] * steps:
        bed.tmux("send-keys", "-t", strip, key)
        time.sleep(0.3)

    os.write(bed.terminal.fd, b"\r")  # the pick
    pane = wait(bed, lambda: next((p for p in bed.panes() if "Claude on garden 001" in bed.screen(p)
                                   and "Type a question" in bed.screen(p)), None), "001's session shown", timeout=20)
    time.sleep(2)  # past the pane saying where it runs, when the focus moved before the fix
    assert bed.panes()[pane][4] == 0 and bed.panes()[strip][4] == 1  # the focus stayed in the panel
    os.write(bed.terminal.fd, b"\r")  # the second Ret
    time.sleep(3)
    assert bed.runs() == []  # it started no Claude
    assert "status: ready" in (work / "001-beds.md").read_text()

    bed.tmux("send-keys", "-t", strip, "Escape")
    wait(bed, lambda: bed.panes()[app][4] == 1 or bed.panes()[strip][3] == 1, "the panel closed")
    rows = bed.screen(app).splitlines()
    y = next(i for i, row in enumerate(rows) if "001-beds" in row)
    bed.click(bed.panes()[app][0] + rows[y].rstrip().rindex("go"), y)
    wait(bed, lambda: bed.panes()[pane][4] == 1, "the click took the focus to Claude's pane")
    time.sleep(2)
    assert bed.runs() == []  # and sent nothing

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0



def test_a_session_that_ends_moves_the_overviews_cursor_to_the_longest_wait(bed):
    """hill work/193: garden 002's session has waited longest, orchard 001's is the one you're on,
    and the panel is open on the Overview, its cursor on orchard 001. /exit in orchard's session:
    the list goes to garden 002 (work/110), and so does the Overview's cursor, its help saying
    garden's `next:`, where it stayed on orchard's line before. Stands for 193's live check."""
    steps = {"garden/work/002-compost.md": "Turn the heap.", "orchard/work/001-pruning.md": "Sharpen the saw."}
    for path, step in steps.items():
        path = bed.projects / path
        path.write_text(path.read_text().replace("next: Next.", f"next: {step}").replace("status: open", "status: doing"))
        assert step in path.read_text()
        git(path.parent.parent, "commit", "-qam", "its next step")
        git(path.parent.parent, "push", "-q")
    bed.start(cols=200, rows=60)
    app, strip = palace_up(bed)
    for spec in ("garden 002", "orchard 001"):  # garden's first, so it waits longest
        run = work_on(bed, app, strip, spec)
        wait(bed, lambda: of_hook(bed, run, "Stop"), f"{spec}'s first answer")
        time.sleep(1.5)
    pane = wait(bed, lambda: next((p for p in bed.panes() if p not in (app, strip) and "orchard 001 " in bed.screen(p)), None),
                "orchard's session shown")

    bed.tmux("send-keys", "-t", app, "M-c")  # the panel, on its line
    wait(bed, lambda: (bed.panes().get(strip) or (0,) * 5)[3:] > (1, 0) and "Overview" in bed.screen(strip),
         "the panel open, focused")
    for key in ("Up", "1"):  # up to the settings, then the first tab: the Overview
        bed.tmux("send-keys", "-t", strip, key)
        time.sleep(0.3)
    for _ in range(8):
        if "Sharpen the saw" in bed.screen(strip):
            break
        bed.tmux("send-keys", "-t", strip, "Down")
        time.sleep(0.4)
    wait(bed, lambda: "Sharpen the saw" in bed.screen(strip), "the Overview's cursor on orchard 001")
    assert "Turn the heap" not in bed.screen(strip)  # the help is the cursor's line's alone

    bed.tmux("send-keys", "-t", pane, "-l", "/exit")
    bed.tmux("send-keys", "-t", pane, "Enter")
    wait(bed, lambda: any("garden 002 " in bed.screen(p) for p in bed.panes() if p not in (app, strip)),
         "the list, and Claude's pane, on garden 002 (work/110)")
    wait(bed, lambda: "Turn the heap" in bed.screen(strip) and "Sharpen the saw" not in bed.screen(strip),
         "the Overview's cursor on garden 002")

    bed.tmux("send-keys", "-t", strip, "Escape")
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_a_select_in_a_sessions_command_file_selects_its_item_and_leaves_claudes_pane(bed):
    """hill work/166: a click on the ❓N in Claude's band writes `select` to its session's
    command file; palace selects that session's item, the preview follows, Claude's pane
    stays where it is, and hill-ops's log has it as a click in Claude's pane. garden 001's
    session runs (the stand-in, which loads no mod, so the line is written here as the mod
    writes it); the list is on orchard 001, its session shown. Stands for palace's side of
    166's live check."""
    work = bed.projects / "garden" / "work"
    item(work, "001-beds.md", "waiting", "Raised beds")
    git(work.parent, "commit", "-qam", "001 waiting")
    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")

    command(bed, app, strip, "select garden 001")
    pane = wait(bed, lambda: next((p for p in bed.panes() if "Claude on garden 001" in bed.screen(p)
                                   and "Type a question" in bed.screen(p)), None), "001's session offered", timeout=20)
    count = len(bed.runs())
    bed.tmux("send-keys", "-t", pane, "-l", "hello")
    bed.tmux("send-keys", "-t", pane, "Enter")
    wait(bed, lambda: bed.runs()[count:], "001's session started", timeout=20)
    def session_state(path):  # a session's own file has its pane; shown.json names a key too
        entry = json.loads(path.read_text())
        return "pane" in entry and entry.get("key", "").endswith("garden/work/001-beds.md")

    state = wait(bed, lambda: next((p for p in Path(bed.env["HILL_RUNTIME_DIR"]).rglob("*.json")  # $HILL_RUN
                                    if session_state(p)), None), "001's session's state file")

    command(bed, app, strip, "select orchard 001")
    wait(bed, lambda: any("Claude on orchard 001" in bed.screen(p) for p in bed.panes()), "orchard 001's session shown", timeout=20)
    wait(bed, lambda: "Winter pruning" in "\n".join(bed.screen(p) for p in bed.panes()), "orchard 001 previewed")

    state.with_suffix(".command").write_text("select\n")  # as the band's ❓N writes it
    wait(bed, lambda: "Raised beds" in "\n".join(bed.screen(p) for p in bed.panes()), "garden 001 previewed")
    assert not state.with_suffix(".command").exists()  # read once
    time.sleep(2)  # past CLAUDE_AFTER, when Claude's pane would follow the note selected
    assert any("Claude on orchard 001" in bed.screen(p) for p in bed.panes())  # it stayed

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0
    # A run of uses is written once the next event comes: read after quitting.
    assert [(r["action"], r["by"], r["part"]) for r in of(bed, "used") if r["action"] == "select"] == [
        ("select", "click", "Claude")]


SEAL = """Reveal arm: grades
Prediction of Pierre's pick: (a) 60%, (b) 40%.
Recommendation: (b). Why: It drains. It costs more.

Grades:
- cost: (a) 4, (b) 2
- drainage: (a) 1, (b) 5
- upkeep: (a) 2, (b) 4
"""


def real_script(bed, name, **more):
    """The folder's real `name`, a writer that palace runs, on the fixture: its guard and its
    rows under the bed's HOME, and a `gh` that calls every repo private. Returns the state folder."""
    if not (DESK / name).exists():
        missing(f"needs the folder's {name} script: {DESK / name}")
    gh, state = bed.home / "gh", bed.home / ".local" / "state"
    gh.write_text("#!/bin/sh\necho PRIVATE\n")
    gh.chmod(0o755)
    (bed.home / "sessions").mkdir()
    (bed.home / "public").write_text("someone/public\n")
    seams = {"ANSWER_PYTHON": HILL_PYTHON, "ANSWER_ROOT": bed.projects, "ANSWER_RUNNER": DESK / "runner",
             "ANSWER_GUARD": Path.home() / ".claude" / "hooks" / "guard-live-item-session.py",
             "ANSWER_ROWS": state / "answers.jsonl", "ANSWER_CARD_ROWS": state / "cards.jsonl", "SCAN_ROOT": bed.projects,
             "ITEM_GUARD_ROOT": bed.projects, "ITEM_GUARD_STATE": state, "ITEM_GUARD_SESSIONS": bed.home / "sessions",
             "SESSION_STAMP_PUBLIC": bed.home / "public", "SYNC_GH": gh, **more}
    script = bed.projects / name
    script.write_text("#!/bin/sh\n" + "".join(f"export {k}='{v}'\n" for k, v in seams.items()) + f"exec '{DESK / name}' \"$@\"\n")
    script.chmod(0o755)
    git(bed.projects, "add", name)
    git(bed.projects, "commit", "-qm", name)
    return state


@pytest.fixture
def answer(bed):
    """The folder's real `answer`, on the fixture; gives the file its rows go to."""
    return real_script(bed, "answer") / "answers.jsonl"


JUDGED = {"path": "garden/work/003-watering.md", "pct": 62, "why": "Both are weekly rounds.", "sha": "s", "status": "waiting", "wait": "2026-12-30"}


@pytest.fixture
def take(bed):
    """The folder's real `take`, on the fixture, a promote filed by the real `new-item`; gives
    the file its rows go to. The judge is a stand-in for the two modules `take` reads its offers
    with: it offers turn-the-heap a weak merge into 003."""
    judge, state = bed.home / "judge", bed.home / ".local" / "state"
    judge.mkdir()
    (judge / "offers").write_text(f"def candidate_rows(*args, **kw):\n    return [{{'slug': 'turn-the-heap', 'merge': {JUDGED!r}}}]\n")
    (judge / "mergers").write_text("class askers:\n    read_rows = staticmethod(lambda path: [])\nLOG, fresh, latest = '', None, lambda rows: rows\n")
    state.mkdir(parents=True, exist_ok=True)
    (state / "work-scan.json").write_text("{}")
    (bed.projects / "scan").symlink_to(DESK / "scan")  # new-item reads the register with it
    git(bed.projects, "add", "scan")
    real_script(bed, "take", TAKE_PYTHON=HILL_PYTHON, NEW_ITEM_PYTHON=HILL_PYTHON, NEW_ITEM_ROOT=bed.projects, TAKE_PARKER=judge,
                TAKE_NEW_ITEM=bed.projects / "new-item", ITEM_ROWS=state / "items.jsonl")
    return state / "items.jsonl"


def test_an_items_open_decides_are_answered_from_the_preview_by_the_folders_answer(bed, answer):
    """hill work/196: garden 003's Before holds four Decides; its preview has a chip per option.
    A click and a yes answer one with an option, one in words, a timed one with its own, and a
    blind one after its reveal; each is the folder's `answer`'s line, committed and on origin,
    and palace wrote none. Stands for 196's live check, and 179's (a timed one, by click)."""
    work, today = bed.projects / "garden" / "work", time.strftime("%Y-%m-%d")
    sealed = hashlib.sha256(SEAL.encode()).hexdigest()[:16]
    (work / "003-paths.md").write_text(
        "---\nstatus: waiting\nsince: 2026-11-01\ncreated: 2026-11-01\nnext: Lay the paths.\n---\n# Paths\n\n"
        "## Goal\nPaths between the beds.\n\n## Before\n"
        "- [ ] Decide: How wide? (a) 60 cm, a barrow passes. (b) 90 cm, two people pass. Recommended: (a).\n"
        "- [ ] Decide: Who digs? Recommended: hire someone.\n"
        "- [ ] Decide: (auto-pick at 2099-01-01T00:00Z: gravel) Gravel or bark?\n"
        f"- [ ] Decide: Which edging? (sealed {sealed}) (a) Timber, from the shed. (b) Brick, laid dry.\n\n"
        "## Notes\n\n## Done when\n")
    (work / "003").mkdir()
    (work / "003" / "sealed-1.txt").write_text(SEAL)
    git(work.parent, "add", ".")
    git(work.parent, "commit", "-qm", "garden 003: four Decides")
    git(work.parent, "push", "-q")
    bed.start(cols=200, rows=50)
    app, strip = palace_up(bed)
    command(bed, app, strip, "select garden 003")
    preview = wait(bed, lambda: next((p for p in bed.panes() if "Paths between the beds" in bed.screen(p)), None), "garden 003 previewed")
    time.sleep(1.5)  # past the read of its Decides, on code that reads them
    bed.look("look-answers")

    def click(chip, below):
        """A click on a chip on the first line that has it, under the line with `below`."""
        def place():
            rows = bed.screen(preview).splitlines()
            start = next((i for i, row in enumerate(rows) if below in row), None)
            return start is not None and next(((i, row.index(chip)) for i, row in enumerate(rows) if i >= start and chip in row), None)
        y, x = wait(bed, place, f"the chip {chip} under {below}")
        left, top = bed.panes()[preview][:2]
        bed.click(left + x + 1, top + y)

    origin = bed.projects.parent.parent / "origins" / "garden.git"
    at_origin = lambda line: wait(bed, lambda: line in git(origin, "show", "main:work/003-paths.md"), f"on origin: {line}", timeout=30)

    click("(b)", "❓ How wide?")
    answer_yes(bed, strip, "Answer (b) to “How wide?”?")
    at_origin(f"- [x] Decided {today}: (b) 90 cm, two people pass (Pierre, in palace: picked (b); recommended: (a)). How wide?")
    wait(bed, lambda: "❓ How wide?" not in bed.screen(preview), "the answered one gone from the preview")

    click("words…", "❓ Who digs?")
    wait(bed, lambda: "In words, to “Who digs?”" in bed.screen(strip), "asked for the words")
    bed.tmux("send-keys", "-t", strip, "-l", "I do, in March")
    bed.tmux("send-keys", "-t", strip, "Enter")
    at_origin(f'- [x] Decided {today}: I do, in March (Pierre, in palace: "I do, in March"; recommended: hire someone). Who digs?')
    wait(bed, lambda: "❓ Who digs?" not in bed.screen(preview), "the second gone")

    click("gravel", "❓ Gravel or bark?")
    answer_yes(bed, strip, "Answer gravel to “Gravel or bark?”?")
    at_origin(f"- [x] Decided {today}: gravel (Pierre, in palace: picked gravel; recommended: gravel). Gravel or bark?")
    wait(bed, lambda: "❓ Gravel or bark?" not in bed.screen(preview), "the third gone")

    assert "It drains" not in bed.screen(preview)  # nothing of the seal before the pick
    click("(a)", "❓ Which edging?")
    answer_yes(bed, strip, "Take (a) for “Which edging?”?")
    wait(bed, lambda: "It drains" in bed.screen(preview) and "keep (a)" in bed.screen(preview), "the reveal")
    assert "- [ ] Decide: Which edging?" in (work / "003-paths.md").read_text()
    bed.look("look-answers-reveal")
    click("keep (a)", "❓ Which edging?")
    answer_yes(bed, strip, "Keep (a) for “Which edging?”?")
    at_origin(f"  - trial: predicted (a) 60%; blind (a); reveal grades; final (a); sealed {sealed}")

    text = (work / "003-paths.md").read_text()
    assert "- [ ]" not in text and "status: waiting" in text  # the item's own fields are its session's
    assert [row["where"] for row in map(json.loads, answer.read_text().splitlines())] == ["in palace"] * 5
    assert git(work.parent, "status", "--porcelain").strip() == ""

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0
    # A run of uses is written once the next event comes: read after quitting.
    assert {(r["action"], r["by"], r["part"]) for r in of(bed, "used") if r["action"].startswith("decide_")} == {
        ("decide_pick", "click", "Preview"), ("decide_words", "click", "Preview")}


def test_a_projects_candidates_are_taken_from_its_registers_preview_by_the_folders_take(bed, take):
    """hill work/197: garden has four open candidates. A click on one's ✚ row on garden's desk
    selects the register, its preview open on that candidate, with a chip per thing to do; a click
    and a yes drop it, keep the next with words, merge one into the judge's item, whose weakness
    the question says, and promote the last, each on origin by the folder's `take`, and palace
    wrote none. Stands for 197's live check."""
    work, today = bed.projects / "garden" / "work", time.strftime("%Y-%m-%d")
    whats = {"mend-the-hose": "Mend the hose by the shed", "label-the-beds": "A label on each bed",
             "turn-the-heap": "Turn the heap each month", "a-second-gate": "A gate on the north side"}
    (work / "candidates.md").write_text("# Candidates\n\n" + "".join(
        f"- 2026-11-{20 - n} {slug}: {what} | from: 001-beds.md | why: it was asked twice\n" for n, (slug, what) in enumerate(whats.items())))
    git(work.parent, "add", ".")
    git(work.parent, "commit", "-qm", "garden: four candidates")
    git(work.parent, "push", "-q")
    parker = bed.home / ".local" / "state" / "parker"
    parker.mkdir(parents=True)
    (parker / "draw.json").write_text(json.dumps({"at": "2026-12-21T09:10:33Z", "scanned": "2026-12-21T09:09:25Z", "live_items": [], "cards": [
        {"kind": "sweep", "project": "garden", "rows": [{"slug": slug, "what": what} for slug, what in whats.items()]}]}))
    bed.start(cols=200, rows=50)
    app, strip = palace_up(bed)
    command(bed, app, strip, "select garden/work/README.md")
    preview = wait(bed, lambda: next((p for p in bed.panes() if p != app and "✚ turn-the-heap" in bed.screen(p)), None), "garden's desk previewed")

    def click(chip):
        """A click on the first line of the preview that has `chip`, once it holds still: the
        panes move as a selection's session pane opens."""
        def place():
            spot = next(((i, row.index(chip)) for i, row in enumerate(bed.screen(preview).splitlines()) if chip in row), None)
            return spot and (*spot, *bed.panes()[preview][:2])
        y, x, left, top = wait(bed, lambda: (spot := place()) and (time.sleep(0.4) or place()) == spot and spot, f"{chip} in the preview")
        bed.click(left + x + 1, top + y)

    origin = bed.projects.parent.parent / "origins" / "garden.git"
    at_origin = lambda line: wait(bed, lambda: line in git(origin, "show", "main:work/candidates.md"), f"on origin: {line}", timeout=30)
    count = lambda n: wait(bed, lambda: re.search(rf"✚ {n} open candidates?\s*$", bed.screen(preview), re.M), f"{n} left in the preview", timeout=30)

    click("✚ turn-the-heap")
    wait(bed, lambda: "asked twice" in bed.screen(preview), "the register previewed")
    time.sleep(1.5)  # past the read of its candidates, on code that reads them
    bed.look("look-candidates")
    count(4)
    rows = [row.strip() for row in bed.screen(preview).splitlines() if row.strip().startswith("✚ ")]
    assert rows[1] == "✚ turn-the-heap" and rows[2].startswith("✚ mend-the-hose Mend"), rows  # the desk's row first, open

    click("merge 003…")
    wait(bed, lambda: "003 is waiting: merge turn-the-heap into which item?" in bed.screen(strip), "asked, with what is weak")
    bed.tmux("send-keys", "-t", strip, "Enter")
    at_origin(f"- {today} turn-the-heap: merged into work/003\n")
    count(3)

    click(" drop ")  # the next one opened by itself
    answer_yes(bed, strip, "Drop mend-the-hose?")
    at_origin(f"- {today} mend-the-hose: dropped (Pierre, in palace)\n")
    count(2)

    click(" keep")
    wait(bed, lambda: "Keep label-the-beds?" in bed.screen(strip), "asked before it is kept")
    bed.tmux("send-keys", "-t", strip, "C-u")
    bed.tmux("send-keys", "-t", strip, "-l", "yes, in spring")
    bed.tmux("send-keys", "-t", strip, "Enter")
    at_origin(f'- {today} label-the-beds: kept (Pierre, in palace: "yes, in spring")\n')

    wait(bed, lambda: re.search(r"✚ a-second-gate\s*$", bed.screen(preview), re.M), "the last one open")
    click(" promote ")
    answer_yes(bed, strip, "Promote a-second-gate?")
    at_origin(f"- {today} a-second-gate: promoted to work/004")
    assert "A gate on the north side" in git(origin, "show", "main:work/004-a-second-gate.md")
    count(1)
    bed.look("look-candidates-after")

    said = [json.loads(line) for line in take.read_text().splitlines()]
    assert [(row["take"].partition(" ")[0], row["where"]) for row in said if row["event"] == "take"] == [
        (verb, "in palace") for verb in ("merge", "drop", "keep", "promote")]
    assert git(work.parent, "status", "--porcelain").strip() == ""
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0
    assert {(r["action"], r["by"], r["part"]) for r in of(bed, "used") if r["action"].startswith("candidate_")} == {
        ("candidate_take", "click", "Preview")}


def test_a_click_on_a_stuck_repos_chip_and_a_yes_merge_origin_in_and_push_it(bed):
    """hill work/169: sync's state file says garden has been stuck 5 runs (`1 to pull`, its clone
    a commit apart from its origin both ways); palace's top line starts with *⚠ garden stuck ×5*,
    a click asks, and Ret runs the real integrate, then the push: origin holds
    the clone's commit and the clone origin's. Stands for 169's live check."""
    garden = bed.projects / "garden"
    origin = bed.projects.parent.parent / "origins" / "garden.git"
    other = bed.home / "other"
    git(bed.home, "clone", "-q", str(origin), str(other))
    (other / "from-origin.md").write_text("from the other machine\n")
    git(other, "add", ".")
    git(other, "commit", "-qm", "from origin")
    git(other, "push", "-q")
    (garden / "from-here.md").write_text("from this machine\n")
    git(garden, "add", "from-here.md")
    git(garden, "commit", "-qm", "from here")
    python = bed.home / ".pyenv" / "versions" / "3.13.7" / "bin"  # integrate's interpreter, named
    python.mkdir(parents=True)
    (python / "python3").symlink_to(sys.executable)
    host = "mac" if sys.platform == "darwin" else socket.gethostname().split(".")[0]
    state = bed.home / ".local" / "state"
    state.mkdir(parents=True, exist_ok=True)
    (state / "projects-sync.json").write_text(json.dumps({
        "synced": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()), "host": host, "pull": True,
        "notes": [], "stuck": [{"repo": "garden", "note": "1 to pull", "ticks": 5,
                                "since": "2026-12-01T09:00Z", "host": host}]}))
    bed.start()
    app, strip = palace_up(bed)
    chip = "⚠ garden stuck ×5"
    first = lambda: bed.screen(app).splitlines()[0].strip()
    try:
        wait(bed, lambda: first().startswith(chip), "the stuck chip first in palace's top line")
    except AssertionError:  # the red run: its look is the old line's, then the assert fails
        pass
    bed.look("look-stuck-chip")
    assert first().startswith(chip), first()
    left, top = bed.panes()[app][:2]
    rows = bed.screen(app).splitlines()
    y = 0
    bed.click(left + rows[y].index(chip) + 2, top + y)
    answer_yes(bed, strip, f"Merge origin into garden on {host} and push?")
    wait(bed, lambda: "from here" in git(origin, "log", "--format=%s", "main"), "the clone's commit pushed",
         timeout=30)
    assert (garden / "from-origin.md").is_file()

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0
    assert [r["by"] for r in of(bed, "used") if r["action"] == "sync_fix(0)"] == ["click"]


def test_a_folder_made_outside_palace_comes_into_the_list_closed(bed):
    """hill work/181 (Pierre, 2026-12-02): a change made outside palace moves one line of the
    list, not a folder's worth. A folder that comes after palace's first read arrives closed,
    its notes and folders out of sight; a note added to a folder already open shows at once."""
    bed.start()
    app, strip = palace_up(bed)
    wait(bed, lambda: "001-beds" in bed.screen(app), "the list: garden's items")
    garden = bed.projects / "garden"
    (garden / "plans" / "later").mkdir(parents=True)
    (garden / "plans" / "Zinnia.md").write_text("# Zinnia\n")
    (garden / "plans" / "later" / "Quince.md").write_text("# Quince\n")
    (garden / "Yarrow.md").write_text("# Yarrow\n")
    wait(bed, lambda: "plans/" in bed.screen(app) and "Yarrow" in bed.screen(app),
         "the folder and the note made outside, in the list")
    screen = bed.screen(app)
    assert "Zinnia" not in screen and "Quince" not in screen and "later/" not in screen  # closed
    assert "001-beds" in screen  # garden/ and its work/ stay open, as they were

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_opening_a_project_folds_the_one_open(bed):
    """hill work/113, (d) of 2026-12-22: the list has one project open. A click on another's
    arrow or box, or a selection in it, opens it and folds the one open, on the line clicked."""
    bed.start()
    app, strip = palace_up(bed)

    def shown():
        rows = bed.screen(app).splitlines()
        return tuple(name for name in ("garden", "orchard") if any(f"▼ {box} {name}/" in row for row in rows for box in "☐☑"))

    wait(bed, lambda: shown() == ("garden",), "the first project open, the other folded")
    click_project(bed, app, "orchard", 0)
    wait(bed, lambda: shown() == ("orchard",), "orchard open by its arrow, garden folded")
    click_project(bed, app, "garden", 2)
    wait(bed, lambda: shown() == ("garden",) and "☑ garden/" in bed.screen(app), "garden ticked and open, orchard folded")
    command(bed, app, strip, "select orchard/README.md")
    wait(bed, lambda: shown() == ("orchard",), "orchard open by a selection in it")

    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def _bold_at(row, words):
    """Whether `words` in a `capture-pane -e` row are drawn bold: the SGR codes before them, in order."""
    bold = False
    for params in re.findall(r"\x1b\[([0-9;:]*)m", row[:row.index(words)]):
        codes = (params or "0").split(";")
        while codes:
            code = codes.pop(0)
            if code in ("38", "48", "58"):  # a colour's own numbers follow: 5;n or 2;r;g;b
                del codes[:{"5": 2, "2": 4}.get(codes[0] if codes else "", 0)]
            else:
                bold = True if code == "1" else False if code in ("0", "22", "") else bold
    return bold


def test_beside_the_overview_lines_help_shows_whole_atop_claudes_side(bed):
    """hill work/182: with Claude beside the panel's settings (a window 200 by 60, Pierre's
    height, so the strip, right of palace's list, is past 100 columns, and half of Claude's
    side holds the help), the selected Overview line's help shows on the
    top row of Claude's side, above its tip line, and whole: garden 002's `next:`, as long as the
    median open item's help (about 345 characters), ends in "turn it again", which the three
    rows under the lines cut. Stands for 182's live check; with BED_LOOKS set, the window's look
    is look-overview-help.ans.

    hill work/185: the help reads in parts, a row each: how the item stands (*In progress.*) on
    the top row, and *Next:* starting the row under it, both in bold (the second pass, after
    Pierre's "a bit flat"). Stands for 185's live check too, its look look-help-bold.ans."""
    work = bed.projects / "garden" / "work"
    path = work / "002-compost.md"
    path.write_text(path.read_text().replace(
        "next: Next.", "next: Build the second bin from the pallets by the shed, three sides and a front of loose "
        "boards, turn the first one over with the fork from the top down so the dry edges go in the middle, water it "
        "where it is dry, cover it, and write down how warm it gets in the middle after a week and after two, so "
        "that the next round knows when to turn it again."))
    git(work.parent, "commit", "-qam", "002's next step")
    git(work.parent, "push", "-q")
    bed.start(cols=200, rows=60)
    app, strip = palace_up(bed)
    wait(bed, lambda: any("Type a question" in bed.screen(p) for p in bed.panes()), "palace settled: its start note's session offered")

    bed.tmux("send-keys", "-t", app, "M-c")  # the panel, on its line
    wait(bed, lambda: (bed.panes().get(strip) or (0,) * 5)[3:] > (1, 0) and "Overview" in bed.screen(strip),
         "the panel open, focused")
    for key in ("Up", "BTab"):  # up to the settings, and the group before them: the Overview
        bed.tmux("send-keys", "-t", strip, key)
        time.sleep(0.3)
    wait(bed, lambda: "002-compost" in bed.screen(strip), "the Overview shown")
    for _ in range(8):  # down to garden 002's line, whose help starts with what it is
        if "the pallets" in bed.screen(strip):
            break
        bed.tmux("send-keys", "-t", strip, "Down")
        time.sleep(0.4)
    wait(bed, lambda: "the pallets" in bed.screen(strip), "002's help shown")
    time.sleep(0.5)
    if os.environ.get("BED_LOOKS"):
        bed.look("look-overview-help")
        bed.look("look-help-bold")
    rows = bed.screen(strip).splitlines()
    assert bed.panes()[strip][2] >= 100  # the panel's BESIDE_MIN: what puts Claude beside
    half = bed.panes()[strip][2] // 2
    helped = [y for y, row in enumerate(rows) if "the pallets" in row or "again." in row]
    tip = next(y for y, row in enumerate(rows) if "✦" in row)
    side = " ".join(" ".join(row[half:].strip(" │") for row in rows).split())  # Claude's side, its rows run on
    assert "to turn it again." in side, "\n".join(rows)  # whole, not cut
    assert all(rows[y].index("the pallets" if "the pallets" in rows[y] else "again.") >= half for y in helped), \
        "\n".join(rows)  # on Claude's side
    assert max(helped) < tip, "\n".join(rows)  # above its tip line
    assert "In progress." in rows[1], "\n".join(rows)  # on the top row, under the panel's border
    # In parts (hill work/185): Next: starts the row under how the item stands, at the side's left.
    assert "Next:" not in rows[1] and "Next: Build the second bin" in rows[2], "\n".join(rows)
    assert rows[2][:rows[2].index("Next: Build")].rstrip().endswith("│"), "\n".join(rows)
    styled = bed.tmux("capture-pane", "-p", "-e", "-t", strip).splitlines()
    assert _bold_at(styled[1], "In progress.") and _bold_at(styled[2], "Next:"), "\n".join(rows)  # read first
    assert not _bold_at(styled[2], "Build the second bin"), "\n".join(rows)  # the step itself plain

    bed.tmux("send-keys", "-t", strip, "Escape")
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_on_a_phone_from_a_bare_path_claude_is_found_where_npm_put_it(bed):
    """hill-ops work/060: palace launched as the phone's mosh launched it on 2026-11-16, 61
    columns wide and from a bare PATH, without ~/.local/bin, where npm put claude-agent-acp:
    `,` then Alt-c asks the agent hill-ops found there, whose tip shows. Before, it said
    "Claude needs claude-agent-acp, which can't start". Stands for 060's live check."""
    import shutil
    from bed import HILL_PYTHON
    folders = [str(HILL_PYTHON.parent), *{str(Path(shutil.which(c)).parent) for c in ("tmux", "git")}, "/usr/bin", "/bin"]
    if any(os.access(Path(f) / "claude-agent-acp", os.X_OK) for f in folders):
        pytest.skip("claude-agent-acp is in a folder this PATH needs")
    agent = bed.home / ".local" / "bin" / "claude-agent-acp"  # the stand-in, where npm's prefix puts it
    agent.parent.mkdir(parents=True)
    agent.write_text(f"#!/bin/sh\nexec {sys.executable} {Path(__file__).with_name('fake_agent.py')}\n")
    agent.chmod(0o755)
    bed.env.pop("HILL_CLAUDE_AGENT")
    bed.env["PATH"] = os.pathsep.join(dict.fromkeys(folders))
    bed.env["FAKE_TIP"] = '{"tip": "Press m for the map"}'
    bed.start(cols=61, rows=29)
    app, strip = palace_up(bed)
    bed.tmux("send-keys", "-t", app, ",")  # the settings, as the phone opened them on 2026-11-16
    until(lambda: "A tip from Claude" in bed.screen(strip), "the panel's tip line")
    bed.tmux("send-keys", "-t", strip, "M-c")
    until(lambda: "Press m for the map" in bed.screen(strip) or "Claude needs" in bed.screen(strip), "the tip, or a problem", timeout=30)
    bed.look("claude-found-bare-path-61")
    assert "Press m for the map" in bed.screen(strip)
    bed.tmux("send-keys", "-t", strip, "Escape")
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


def test_on_a_phone_from_a_bare_path_a_claude_found_nowhere_says_how_to_get_it(bed):
    """hill-ops work/060: palace launched as the phone's mosh launches it, 61 columns wide and
    from a bare PATH, with claude-agent-acp in none of the places hill-ops looks: Alt-c's tip
    line says which machine lacks it and the npm line that gets it, whole, on the rows it
    needs (060's ruling: a problem on the tip line wraps, up to 3 rows); and at the desk's
    308, beside the settings, too. Before, the line cut it on one row at both widths."""
    import shutil
    from bed import HILL_PYTHON
    folders = [str(HILL_PYTHON.parent), *{str(Path(shutil.which(c)).parent) for c in ("tmux", "git")}, "/usr/bin", "/bin"]
    if any(os.access(Path(f) / "claude-agent-acp", os.X_OK) for f in [*folders, "/opt/homebrew/bin", "/usr/local/bin"]):
        pytest.skip("claude-agent-acp is in a folder this PATH needs, or one hill-ops always looks in")
    bed.env.pop("HILL_CLAUDE_AGENT")
    bed.env["PATH"] = os.pathsep.join(dict.fromkeys(folders))
    bed.start(cols=61, rows=29)
    app, strip = palace_up(bed)
    bed.tmux("send-keys", "-t", app, ",")  # the settings, as the phone opened them on 2026-11-16
    until(lambda: "A tip from Claude" in bed.screen(strip), "the panel's tip line")
    bed.tmux("send-keys", "-t", strip, "M-c")
    host = socket.gethostname().split(".")[0]
    until(lambda: "not found on" in bed.screen(strip), "the problem on the tip line", timeout=30)
    bed.look("claude-found-nowhere-61")
    flat = " ".join(bed.screen(strip).split())
    assert f"Claude needs claude-agent-acp, not found on {host}: npm install -g @agentclientprotocol/claude-agent-acp" in flat
    bed.terminal.resize(308, 29)
    until(lambda: (panes := bed.panes()) and any(w == 308 for _, _, w, _, _ in panes.values()), "the desk's width")
    until(lambda: "@agentclientprotocol/claude-agent-acp" in bed.screen(strip), "the words, beside the settings")
    bed.look("claude-found-nowhere-308")
    assert "@agentclientprotocol/claude-agent-acp" in bed.screen(strip)  # whole: the side is a column of its own
