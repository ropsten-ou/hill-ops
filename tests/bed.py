"""The test bed: real hill-ops, and real palace in it, in a pseudo-terminal
with their own tmux server, driven by keys and mouse events and read back
from the panes and files.

`Terminal` and `until` serve test_e2e.py, which runs hill-ops on the
stand-in app. The `bed` fixture runs palace from hill's checkout beside
this one (`../hill`, skipped when it isn't there) inside this checkout's
hill-ops, on a fixture `~/projects` under a temp HOME: two git repos with
work items and local bare origins, and the real `new-item`, `sync` and
`integrate` copied from the folder this checkout is in. The strip's Claude is the
stand-in agent (tests/fake_agent.py), and palace's sessions run the
stand-in for the `claude` command line (tests/fake_claude.py), which logs
what it gets to `claude_log()` (work/052). Nothing reaches the network,
your tmux, your configs or ~/projects.

Scenarios are marked `bed` (`pytest -m bed`). Run them serially, after
`~/.claude/hooks/load-guard.py --busy`: palace, tmux and their panes are
several processes. BED_HILL_OPS=<a src folder> runs another hill-ops
under the same palace, and BED_HILL=<a src folder> another palace under the
same hill-ops (PYTHONPATH beats hill's editable install), to show a
scenario red on code from before a fix; the packages in that checkout's
`packages/` come with it, such as settings-panel (hill work/182).

`beside()` gives a second palace on the same fixture, HOME and state, in a
hill-ops of its own (hill work/188).

`look(name)` saves the whole window as ANSI text, for what only eyes judge
(work/053): palace previews a `.ans` file as the screen it holds. It writes
beside the temp HOME, or in the folder BED_LOOKS names, an item's
`work/NNN/` when its live check is the look. A red run, BED_HILL or
BED_HILL_OPS naming another folder than this checkout's own, saves it as
`<name>-before.ans`, beside the green run's `<name>.ans`, so the look is
judged beside the one it replaces (work/059). A scenario takes its look before
the asserts its red run fails, or that run saves none.

A `check:` that runs a scenario sets BED_REQUIRED=1, so a missing
prerequisite fails: a skip exits 0, and ./checks would read it as a pass.
"""

import copy
import fcntl
import json
import os
import pty
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
HILL_OPS = HERE.parent
HILL = HILL_OPS.parent / "hill"  # palace's checkout, next to this one
HILL_PYTHON = HILL / ".venv" / "bin" / "python"
DESK = HILL_OPS.parent  # ~/projects, where new-item and sync are
_OTHERS = (("hill_ops", "BED_HILL_OPS", HILL_OPS / "src"), ("hill", "BED_HILL", HILL / "src"))
"""Each module the bed's palace imports, the knob that points it at other code, and this checkout's own."""


def _before():
    """Whether this run is on older code, a knob naming another folder than this
    checkout's own src: a red run, whose look is the one before (work/059)."""
    return any(os.environ.get(knob) and Path(os.environ[knob]).resolve() != own.resolve()
               for _, knob, own in _OTHERS)


class Terminal:
    """A command in a pseudo-terminal of a given size, its output drained."""

    def __init__(self, argv, env, cols, rows):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.execvpe(argv[0], argv, env)
        self.resize(cols, rows)
        self.output = bytearray()
        threading.Thread(target=self._drain, daemon=True).start()

    def resize(self, cols, rows):
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def _drain(self):
        while True:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                return
            if not data:
                return
            self.output.extend(data)

    def wait(self, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                time.sleep(0.2)  # the last output
                return os.waitstatus_to_exitcode(status)
            time.sleep(0.05)
        os.kill(self.pid, 9)
        raise AssertionError("hill-ops didn't exit")


def until(check, what, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if result := check():
            return result
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


BED_GIT = dict(
    GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
    GIT_AUTHOR_NAME="bed", GIT_AUTHOR_EMAIL="bed@example.org",
    GIT_COMMITTER_NAME="bed", GIT_COMMITTER_EMAIL="bed@example.org",
)
"""git's own variables for the fixture: not your config, the bed's identity."""


def _git_env():
    """The environment, less the shell's GIT_ variables, such as the GIT_DIR `git bisect
    run` sets, which made a fixture's `git init --bare` reinit hill's repo as bare (work/052)."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | BED_GIT


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                          env=_git_env()).stdout


def item(work, name, status, title, goal="Goal."):
    (work / name).write_text(
        f"---\nstatus: {status}\nsince: 2026-11-01\ncreated: 2026-11-01\nnext: Next.\n---\n"
        f"# {title}\n\n## Goal\n{goal}\n\n## Notes\n\n## Done when\n"
    )


GARDEN_README = """\
# Work items

- [001](001-beds.md) open: Raised beds
  along the south wall
- [002](002-compost.md) doing: Compost bins

## Recurring

- [003](003-watering.md) waiting: Watering rounds (weekly; re-armed by its reading)
"""

ORCHARD_README = "# Work items\n\n- [001](001-pruning.md) open: Winter pruning\n"

# Inherited from the shell, they would point palace, hill-ops, git or Claude past the temp HOME.
_DROPPED = ("TMUX", "TMUX_PANE", "PYTHONPATH", "VIRTUAL_ENV")
_DROPPED_PREFIXES = ("HILL_", "PALACE_", "XDG_", "CLAUDE", "GIT_", "FAKE_", "MICRO_")


_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
"""A CSI sequence (colours, SGR) or an OSC one (a hyperlink), as capture-pane -e writes them."""


class Bed:
    """A fixture ~/projects, and palace started in hill-ops on it."""

    def __init__(self, root, name, run_dir):
        root = root.resolve()  # Claude names a transcript by its cwd resolved; palace looks by the path it has
        self.root, self.home = root, root / "h"
        self.projects = self.home / "projects"
        self.name, self.run_dir = name, run_dir
        self.agent_log = root / "agent.jsonl"
        self.claude_log_path = root / "claude.jsonl"
        self.terminal = None
        self.others = []
        """The palaces started beside this one (beside()), closed with it."""
        self.env = {k: v for k, v in os.environ.items()
                    if k not in _DROPPED and not k.startswith(_DROPPED_PREFIXES)}
        self.env.update(
            HOME=str(self.home), TERM="xterm-256color",
            PATH=f"{HILL_PYTHON.parent}{os.pathsep}{os.environ['PATH']}",
            PALACE_VAULT=str(self.projects), PALACE_CLAUDE_AGENT=f"{sys.executable} {HERE / 'fake_claude.py'}",
            FAKE_CLAUDE_LOG=str(self.claude_log_path),
            HILL_CONFIG_HOME=str(self.home / ".config" / "hill"), HILL_STATE_HOME=str(root / "state"),
            HILL_RUNTIME_DIR=str(run_dir), HILL_TMUX_NAME=name, HILL_PROJECTS_DIR=str(self.projects),
            HILL_CLAUDE_AGENT=f"{sys.executable} {HERE / 'fake_agent.py'}", FAKE_AGENT_LOG=str(self.agent_log),
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="bed", GIT_AUTHOR_EMAIL="bed@example.org",
            GIT_COMMITTER_NAME="bed", GIT_COMMITTER_EMAIL="bed@example.org",
        )
        if others := [str(src) for _, knob, _ in reversed(_OTHERS) if os.environ.get(knob)
                      for src in _with_packages(Path(os.environ[knob]))]:
            self.env["PYTHONPATH"] = os.pathsep.join(others)
        self._make(root / "origins")

    def _make(self, origins):
        hill_config = self.home / ".config" / "hill"
        hill_config.mkdir(parents=True)
        (hill_config / "settings.json").write_text('{"open_at_start": false}')  # the strip as its one row
        self.projects.mkdir()
        for script in ("sync", "integrate"):
            shutil.copy2(DESK / script, self.projects / script)
        # a link: new-item finds its code beside itself, and files in the folder it's called in
        (self.projects / "new-item").symlink_to(DESK / "new-item")
        (self.projects / "Home.md").write_text("# Home\n\n- [garden](garden/README.md)\n- [orchard](orchard/README.md)\n")
        self._repo(origins, "garden", GARDEN_README, [
            ("001-beds.md", "open", "Raised beds"), ("002-compost.md", "doing", "Compost bins"),
            ("003-watering.md", "waiting", "Watering rounds"),
        ])
        self._repo(origins, "orchard", ORCHARD_README, [("001-pruning.md", "open", "Winter pruning")])
        # ~/projects is a repo of its own that ignores the projects in it, as the real one does.
        (self.projects / ".gitignore").write_text("/*/\n")
        git(self.projects, "init", "-q", "-b", "main")
        git(self.projects, "add", ".")
        git(self.projects, "commit", "-q", "-m", "start")

    def _repo(self, origins, name, readme, items):
        repo = self.projects / name
        (repo / "work").mkdir(parents=True)
        (repo / "README.md").write_text(f"# {name}\n\nIts [work items](work/README.md).\n")
        (repo / "work" / "README.md").write_text(readme)
        for found in items:
            item(repo / "work", *found)
        origin = origins / f"{name}.git"
        origin.mkdir(parents=True)
        git(origin, "init", "-q", "--bare", "-b", "main")
        git(repo, "init", "-q", "-b", "main")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "start")
        git(repo, "remote", "add", "origin", str(origin))
        git(repo, "push", "-q", "-u", "origin", "main")

    def tmux(self, *args):
        return subprocess.run(["tmux", "-L", self.name, *args], capture_output=True, text=True, env=self.env).stdout

    def screen(self, pane):
        return self.tmux("capture-pane", "-p", "-t", pane)

    def panes(self, count=None):
        """{pane: (left, top, width, height, active)}, or None until there are `count`."""
        rows = self.tmux("list-panes", "-t", "hill", "-F", "#{pane_id} #{pane_left} #{pane_top} #{pane_width} #{pane_height} #{pane_active}")
        found = {pane: tuple(map(int, rest)) for pane, *rest in (line.split() for line in rows.splitlines())}
        return found if count is None or len(found) == count else None

    def look(self, name):
        """The whole window as ANSI text, for what only eyes judge (work/053):
        each pane's `capture-pane -e` at its place by `list-panes`, padded to its
        width in cells, the temp HOME and runtime folder written `~` and `$RUN`.
        Pane borders, the cursor and a hover's highlight are left out (spaces).
        It waits for the window to hold still: two captures alike, 0.5 s apart.
        To `$BED_LOOKS/<name>.ans` when BED_LOOKS names a folder, else beside the
        temp HOME, so an ordinary run writes in no checkout; `<name>-before.ans`
        on a red run, on older code (BED_HILL, BED_HILL_OPS; work/059), leaving the
        green run's alone. Returns the path."""
        from rich.cells import cell_len

        def capture():
            panes = self.panes()
            return panes, {pane: self.tmux("capture-pane", "-p", "-e", "-t", pane) for pane in panes}

        shot = until(lambda: (first := capture()) == (time.sleep(0.5) or capture()) and first, "the window to hold still")
        panes, screens = shot
        height = max(top + h for _, top, _, h, _ in panes.values())
        rows = [[] for _ in range(height)]
        for pane, (left, top, width, h, _) in panes.items():
            lines = screens[pane].split("\n")
            for i in range(h):
                line = lines[i] if i < len(lines) else ""
                line = line.replace(str(self.home), "~").replace(self.env["HILL_RUNTIME_DIR"], "$RUN")
                rows[top + i].append((left, width, line))
        out = []
        for row in rows:
            text, col = "", 0
            for left, width, line in sorted(row):
                shown = cell_len(_ESCAPE.sub("", line))
                text += " " * (left - col) + line + "\x1b[0m" + " " * max(width - shown, 0)
                col = left + max(width, shown)
            out.append(text)
        folder = Path(os.environ.get("BED_LOOKS") or self.root)
        path = folder / f"{name}{'-before' if _before() else ''}.ans"
        path.write_text("\n".join(out) + "\n")
        return path

    def claude_log(self, pid=None):
        """What the stand-in `claude`s got and did, one row a line (fake_claude.py), oldest
        first; with `pid`, one run's rows only."""
        if not self.claude_log_path.exists():
            return []
        rows, run = [], None
        for line in self.claude_log_path.read_text().splitlines():
            row = json.loads(line)
            run = row.get("pid", run) if "argv" in row else run
            rows.append(row | {"run": run})
        return [row for row in rows if pid is None or row["run"] == pid]

    def runs(self):
        """Each start of a stand-in `claude`: {"argv": [...], "pid": N}, oldest first."""
        return [row for row in self.claude_log() if "argv" in row]

    def mouse(self, x, y, button=35, release=False):
        """A mouse report to the terminal, at column x, row y (from 0): 35 a move with no
        button, 0 a press of the left one (`release` for its release)."""
        os.write(self.terminal.fd, f"\x1b[<{button};{x + 1};{y + 1}{'m' if release else 'M'}".encode())

    def click(self, x, y):
        self.mouse(x, y, 0)
        self.mouse(x, y, 0, release=True)

    def scan(self, items):
        """~/.local/state/work-scan.json, as ./scan writes it, with these {path: fields} items
        (`turn`, `due`...), paths relative to ~/projects."""
        state = self.home / ".local" / "state"
        state.mkdir(parents=True, exist_ok=True)
        rows = [{"path": path, **fields} for path, fields in items.items()]
        (state / "work-scan.json").write_text(json.dumps({"items": rows}))

    def python(self, code):
        """What the bed's palace Python says to `code`: which hill-ops it imports, say."""
        return subprocess.run([str(HILL_PYTHON), "-c", code], capture_output=True, text=True, env=self.env).stdout.strip()

    def start(self, cols=120, rows=36):
        """palace, as `palace` starts: inside hill-ops, found next to its Python."""
        self.terminal = Terminal([str(HILL_PYTHON), "-m", "hill"], self.env, cols, rows)
        return self.terminal

    def beside(self):
        """A second palace on the same fixture, HOME and state, in a hill-ops of its own: its
        own tmux server and terminal, so its own instance while this one runs (hill work/188).
        Closed with this one."""
        other = copy.copy(self)
        other.name = f"{self.name}-{len(self.others) + 2}"
        other.env = self.env | {"HILL_TMUX_NAME": other.name}
        other.terminal, other.others = None, []
        self.others.append(other)
        return other

    def close(self):
        for other in self.others:
            other.close()
        self.tmux("kill-server")
        if self.terminal is not None:
            try:
                os.kill(self.terminal.pid, 9)
                os.waitpid(self.terminal.pid, 0)
            except (ProcessLookupError, ChildProcessError):
                pass
        tmp = Path(os.environ.get("TMUX_TMPDIR") or "/tmp") / f"tmux-{os.getuid()}" / self.name
        tmp.unlink(missing_ok=True)
        shutil.rmtree(self.run_dir, ignore_errors=True)


def missing(what):
    """Skip the scenario, or fail it where a skip would read as a pass (BED_REQUIRED)."""
    if os.environ.get("BED_REQUIRED"):
        pytest.fail(what, pytrace=False)
    pytest.skip(what)


def _with_packages(src):
    """`src`, then the src folder of each package in its checkout's `packages/`,
    so a red run on older code takes its packages too, such as hill-ops's
    settings-panel (hill work/182): their editable installs are this checkout's."""
    return [src, *sorted((src.parent / "packages").glob("*/src"))]


@pytest.fixture
def bed(tmp_path):
    if shutil.which("tmux") is None:
        missing("needs tmux")
    if not HILL_PYTHON.exists():
        missing(f"needs palace's checkout with its venv: {HILL_PYTHON}")
    if not all((DESK / script).is_file() for script in ("new-item", "sync", "integrate")):
        missing(f"needs new-item, sync and integrate in {DESK}")
    run_dir = Path(tempfile.mkdtemp(prefix="wb", dir="/tmp"))  # socket paths must be short
    found = Bed(tmp_path, f"hill-bed-{os.getpid()}", run_dir)
    for module, knob, default in _OTHERS:
        used = found.python(f"import {module}; print({module}.__file__)")
        wanted = Path(os.environ.get(knob) or default).resolve()
        assert Path(used).resolve().is_relative_to(wanted), f"palace's Python imports {used}, not {wanted}"
    if os.environ.get("BED_HILL_OPS"):
        used = found.python("import settings_panel; print(settings_panel.__file__)")
        wanted = (Path(os.environ["BED_HILL_OPS"]).parent / "packages").resolve()
        assert Path(used).resolve().is_relative_to(wanted), f"palace's Python imports {used}, not from {wanted}"
    yield found
    found.close()
