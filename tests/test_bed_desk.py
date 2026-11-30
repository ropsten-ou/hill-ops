"""hill work/141 on the test bed: a project's work/README.md is its desk,
first in work/ and labelled desk, and its preview starts with replica's rows
for the project, from replica's desk.json; another project's rows stay off it."""

import json
import time

import pytest

from bed import bed, until  # noqa: F401 (bed is the fixture)

pytestmark = pytest.mark.bed

DESK = {"at": "2026-11-20T06:00:00Z", "brief": "r-20261120T060000Z-b", "projects": {
    "garden": {"rows": [{"kind": "close", "path": "garden/work/001-beds.md", "why": "(read) Live check: look at the beds"}],
               "log": [{"kind": "decided", "text": "compost before beds"}]},
    "orchard": {"rows": [{"kind": "stalled", "path": "orchard/work/001-pruning.md", "why": "count flat: shears"}]},
}}


def test_a_projects_desk_is_listed_first_and_its_preview_shows_replicas_rows(bed):
    state = bed.home / ".local" / "state" / "replica"
    state.mkdir(parents=True)
    (state / "desk.json").write_text(json.dumps(DESK))
    bed.start()
    panes = until(lambda: bed.panes(3), "palace, its preview and the strip")
    app = next(p for p, (left, top, *_) in panes.items() if left == 0 and top == 0)

    def shown():
        return "\n".join(bed.screen(p) for p in bed.panes())

    until(lambda: "garden" in bed.screen(app), "the notes")
    wanted = "◎ 001 (read) Live check: look at the beds"
    screen = ""
    for _ in range(12):  # down the list to garden's desk; the preview follows each move a moment later
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and wanted not in (screen := shown()):
            time.sleep(0.2)
        if wanted in screen:
            break
        bed.tmux("send-keys", "-t", app, "Down")
    assert wanted in screen, screen
    assert "◇ desk" in screen and "decided compost before beds" in screen
    assert "shears" not in screen  # orchard's row, on orchard's desk only
    lines = bed.screen(app).splitlines()
    work = next(i for i, line in enumerate(lines) if "work/" in line)
    assert "desk" in lines[work + 1], lines  # first in garden's work/, labelled desk
    assert "◇" not in lines[work + 1], lines  # its preview showed the rows: the brief is read
    bed.tmux("send-keys", "-t", app, "q")
    assert bed.terminal.wait(20) == 0
