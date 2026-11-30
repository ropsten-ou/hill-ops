"""Scenarios on the test bed (bed.py): real palace in real hill-ops, on a
fixture ~/projects. Each stands for a live check that was a hand-run
restart and a few keys."""

import json
import os
import re
import signal
import socket
import sys
import time
from pathlib import Path

import pytest

from bed import bed, git, item, until  # noqa: F401 (bed is the fixture)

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
    children; palace comes back, and `q` does the same with status 0."""
    bed.start()
    app, strip = palace_up(bed)
    pid = start_hung_sync(bed, app, strip, hung)

    asked = command(bed, app, strip, "restart all")
    end = until(lambda: of(bed, "end"), "hill-ops's end", timeout=30)[0]
    took = time.monotonic() - asked
    assert end["status"] == 76
    assert took < 3, f"hill-ops ended {took:.1f} s after :restart all"
    assert "sync stopped: palace restarted" in [row.get("what") for row in of(bed, "error")]
    until(lambda: not alive(pid), "the sync's child gone", timeout=2)

    until(lambda: len(of(bed, "start")) == 2, "hill-ops started again")
    app, strip = palace_up(bed)
    pid = start_hung_sync(bed, app, strip, hung)

    asked = time.monotonic()
    bed.tmux("send-keys", "-t", app, "q")
    end = until(lambda: of(bed, "end")[1:], "hill-ops's end after q", timeout=30)[0]
    took = time.monotonic() - asked
    assert end["status"] == 0
    assert took < 3, f"hill-ops ended {took:.1f} s after q"
    assert "sync stopped: palace quit" in [row.get("what") for row in of(bed, "error")]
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
    """hill work/132: the scan's `contract` of an item shows in the preview,
    under its next step, with why for each part that isn't ✓. palace reads
    the scan's file only where ~/projects has `scan`: this one leaves the
    file as written."""
    scan = bed.projects / "scan"
    scan.write_text("#!/bin/sh\n:\n")
    scan.chmod(0o755)
    bed.scan({"garden/work/002-compost.md": {"contract": CONTRACT}})
    bed.start()
    panes = until(lambda: bed.panes(3), "palace, its preview and the strip")
    app = next(p for p, (left, top, *_) in panes.items() if left == 0 and top == 0)

    def shown():
        return "\n".join(bed.screen(p) for p in bed.panes())

    until(lambda: "garden" in bed.screen(app), "the notes")
    wanted = "contract trigger ✗  prompt ?  check ✗  stop ✗"
    screen = ""
    for _ in range(20):  # down the list to garden's 002; the preview follows each move a moment later
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and wanted not in (screen := shown()):
            time.sleep(0.2)
        if wanted in screen:
            break
        bed.tmux("send-keys", "-t", app, "Down")
    assert wanted in screen, screen
    assert "trigger  doing: no wait the scan can read" in screen and "prompt   no reach" in screen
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
    ends = {"001-beds": "check⏳", "002-compost": "loop⏳", "003-watering": "due⏳", "001-pruning": "go"}
    shown = lambda: {name: line_of(bed, app, name).rstrip() for name in ends}
    wait(bed, lambda: all(line.endswith(ends[name]) for name, line in shown().items()), f"the marks {ends}")
    assert not shown()["003-watering"].endswith("go") and not shown()["002-compost"].endswith("go")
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
    names = ["001-beds", "002-compost", "001-pruning"]
    for spec in ("garden 001", "garden 002", "orchard 001"):  # a live session in each, using the mouse as claude does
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
    the go line says `:go all` takes 1, and `:go all` asks for the one in the ticked projects,
    naming the other it leaves, and claims only orchard's: garden 001 stays ready, unclaimed.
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
    wait(bed, lambda: ":go all 1" in bed.screen(app), "the go line: :go all takes 1")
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


@pytest.mark.xfail(strict=True, reason="hill known-issues go-pane-ended-before-start: the go's session opens, then "
                   "palace selects the note it was on and ends that session's pane")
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
    assert run["argv"][-1] == "go"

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


def test_the_overview_draws_an_unread_digests_reset_rows_first(bed):
    """hill work/158: replica's newest digest carries a `reset` field (replica 036); while it's
    unread, palace's Overview draws a row for each, first in the digest's group: PRESS while a
    planned Fable press is due, with the heading starting `PRESS ·`, and a held reset near its
    expiry. Stands for 158's live check."""
    (bed.projects / "scan").write_text("#!/bin/sh\n")  # palace reads replica only where the folder has one
    (bed.projects / "scan").chmod(0o755)
    bed.scan({})
    state = bed.home / ".local" / "state"
    (state / "replica").mkdir(parents=True)
    digest = {"id": "r-20261127T093251Z-d", "at": "2026-11-27T09:32:51Z", "kind": "digest",
              "lines": [{"id": "r-20261127T093251Z-d:0", "list": "pierre", "path": "garden/work/003-watering.md",
                         "where": "mac", "why": "an open Decide"}],
              "reset": [{"kind": "plan", "reset": "fable", "phase": "due", "at": "2026-11-27T06:00:00Z", "pct": 92,
                         "reading": "2026-11-27T08:46:37Z", "h": -3, "behind": None, "giveback": 41},
                        {"kind": "held", "reset": "weekly", "n": 1, "expires": "2026-12-10T22:00:00Z", "days": 13,
                         "pct": 36, "reading": "2026-11-27T08:46:37Z"}]}
    (state / "replica" / "reports.jsonl").write_text(json.dumps(digest) + "\n")
    (state / "palace").mkdir(parents=True, exist_ok=True)
    (state / "palace" / "replica.json").write_text(json.dumps({"read": "r-20261126T000000Z"}))  # the digest unread
    (bed.home / ".config" / "hill" / "settings.json").write_text('{"open_at_start": true}')  # on the Overview
    bed.start()
    app, strip = palace_up(bed)
    screen = until(lambda: "PRESS the fable reset now" in (s := bed.screen(strip)) and s,
                   "the reset rows in the Overview")
    lines = screen.splitlines()
    heading = next(n for n, line in enumerate(lines) if "◇ digest" in line)
    assert "PRESS · pierre 1" in lines[heading]
    assert "⚡ reset PRESS the fable reset now: Fable 92%" in lines[heading + 1]
    assert "↻ reset weekly (1 held) expires 2026-12-10, in 13 d" in lines[heading + 2]
    assert "an open Decide" in lines[heading + 3]
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0


GLYPHS = {"open": "○", "ready": "▶", "waiting": "□", "running": "◐", "to commit": "✚", "to push": "↑", "done": "✓"}
"""Each status's glyph, as palace draws it (hill work/162)."""


def test_each_status_draws_a_glyph_of_its_own_in_the_list_and_the_overview(bed):
    """hill work/162: a work item's status reads from its glyph's shape, in its colour,
    not a dot's colour alone, in palace's list and in the Overview, and a sample's is
    ◌. garden holds an item of each status; done ones by git: one pushed, one committed
    not pushed, one changed not committed. Stands for 162's live check; with BED_LOOKS
    set, the window's look is saved as look-glyphs.ans."""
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
    bed.start()
    app, strip = palace_up(bed)
    wanted = {"001-beds": "open", "003-watering": "waiting", "004-seed": "ready", "005-rain": "running",
              "008-gate": "to commit", "007-path": "to push", "006-shed": "done"}

    def drawn(screen, name):
        """The glyph before `name` on its line of `screen`, or None."""
        line = next((l for l in screen.splitlines() if name in l), "")
        found = re.search(rf"(\S) +(?:garden \d+ )?{re.escape(name)}", line)
        return found.group(1) if found else None

    listed = until(lambda: all(n in (s := bed.screen(app)) for n in wanted) and s, "every item in the list")
    assert {name: drawn(listed, name) for name in wanted} == {name: GLYPHS[s] for name, s in wanted.items()}, listed
    assert drawn(listed, "009-beds-sample") == "◌", listed
    shown = until(lambda: all(n in (s := bed.screen(strip)) for n in ("001-beds", "004-seed", "005-rain")) and s,
                  "the items in the Overview")
    for name in ("001-beds", "003-watering", "004-seed", "005-rain"):  # what's in progress
        assert drawn(shown, name) == GLYPHS[wanted[name]], shown
    if os.environ.get("BED_LOOKS"):
        bed.look("look-glyphs")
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
