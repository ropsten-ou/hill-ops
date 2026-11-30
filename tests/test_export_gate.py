"""The pre-commit gate, `export/pre-commit` (work/055): a commit whose tree
fails the export check is refused, naming the lines and the override; one
of what the export leaves out at the top goes in; it degrades open. hill's
pre-commit runs this same gate, passing its own exceptions with --known.

Each test commits in a repo of its own under tmp_path, with a copy of
export/ in it and its own hooks path, never this repo's index or the global
hooks; a broken gate or export is a broken copy. The private name is built
at run time, so this file passes the check it tests. Skipped where there's
no export/, as on the public tree."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXPORT_DIR = ROOT / "export"
PRIVATE = "sim" + "one"  # the home machine, one of the names the check refuses

pytestmark = pytest.mark.skipif(not (EXPORT_DIR / "export.py").is_file(),
                                reason="the export isn't part of the public tree")


def _env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "EXPORT_GATE"}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    env.update(extra or {})
    return env


def git(repo: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=test",
                           "-c", "user.email=test@example.invalid", *args],
                          capture_output=True, text=True, env=_env(env))


def write(repo: Path, name: str, text: str) -> None:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text)


@pytest.fixture
def repo(tmp_path) -> Path:
    """A hill-ops-like repo whose tree passes the check, with a copy of
    export/ and the gate as its pre-commit."""
    repo = tmp_path / "hill-ops"
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=_env())
    for name in ("pre-commit", "gate.py", "export.py", "LICENSE"):
        if (EXPORT_DIR / name).is_file():  # the tests ran red without the gate
            write(repo, f"export/{name}", "")
            shutil.copy2(EXPORT_DIR / name, repo / "export" / name)
    hooks = repo / ".git" / "hooks"
    (hooks / "pre-commit").symlink_to("../../export/pre-commit")
    git(repo, "config", "core.hooksPath", str(hooks))
    write(repo, "README.md", "# hill-ops\n\nRuns an app above a strip.\n")
    write(repo, "src/hill_ops/cli.py", "print('hello')\n")
    write(repo, "public/work/README.md", "# Work\n\n- [001](001-a-sample.md)\n")
    write(repo, "public/work/001-a-sample.md", "# A sample\n")
    git(repo, "add", "-A")
    done = git(repo, "commit", "-q", "-m", "start")
    assert done.returncode == 0, done.stderr
    return repo


def test_a_staged_private_name_is_refused_naming_the_line_and_the_override(repo):
    write(repo, "src/hill_ops/cli.py", f"print('hello from {PRIVATE}')\n")
    git(repo, "add", "src/hill_ops/cli.py")
    done = git(repo, "commit", "-m", "a red one")
    assert done.returncode != 0
    assert "src/hill_ops/cli.py:1: the home machine" in done.stderr
    assert "EXPORT_GATE=off git commit" in done.stderr


def test_a_broken_link_is_refused(repo):
    write(repo, "README.md", "# hill-ops\n\nSee [the strip](docs/missing.md).\n")
    git(repo, "add", "README.md")
    done = git(repo, "commit", "-m", "a broken link")
    assert done.returncode != 0
    assert "README.md:3: a link to what the tree doesn't have: docs/missing.md" in done.stderr


def test_an_unstaged_red_file_beside_a_clean_staged_one_passes(repo):
    write(repo, "src/hill_ops/cli.py", f"print('{PRIVATE}')\n")  # another session's, uncommitted
    write(repo, "src/hill_ops/other.py", "x = 1\n")
    git(repo, "add", "src/hill_ops/other.py")
    done = git(repo, "commit", "-m", "a clean one")
    assert done.returncode == 0, done.stderr


def test_a_commit_of_named_paths_leaves_out_what_another_session_staged(repo):
    write(repo, "src/hill_ops/cli.py", f"print('{PRIVATE}')\n")
    git(repo, "add", "src/hill_ops/cli.py")  # staged by another session
    write(repo, "src/hill_ops/other.py", "x = 1\n")
    git(repo, "add", "src/hill_ops/other.py")
    done = git(repo, "commit", "-m", "mine only", "--", "src/hill_ops/other.py")
    assert done.returncode == 0, done.stderr


def test_a_red_head_refuses_shipped_paths_and_passes_work_alone(repo):
    write(repo, "src/hill_ops/cli.py", f"print('{PRIVATE}')\n")
    git(repo, "add", "src/hill_ops/cli.py")
    assert git(repo, "commit", "-q", "--no-verify", "-m", "red got in").returncode == 0
    write(repo, "src/hill_ops/other.py", "x = 1\n")
    git(repo, "add", "src/hill_ops/other.py")
    done = git(repo, "commit", "-m", "clean, over a red tree")
    assert done.returncode != 0
    assert "src/hill_ops/cli.py:1: the home machine" in done.stderr
    git(repo, "reset", "-q")
    write(repo, "work/056-next.md", f"# Next\n\nOn {PRIVATE}.\n")
    git(repo, "add", "work/056-next.md")
    done = git(repo, "commit", "-m", "an item, while red")
    assert done.returncode == 0, done.stderr


def test_a_change_to_public_is_checked(repo):
    """public/ is copied over the tree's root, so it can change the result."""
    write(repo, "public/work/README.md", f"# Work on {PRIVATE}\n\n- [001](001-a-sample.md)\n")
    git(repo, "add", "public/work/README.md")
    assert git(repo, "commit", "-m", "public").returncode != 0


def test_the_override_passes_and_says_so(repo):
    write(repo, "src/hill_ops/cli.py", f"print('{PRIVATE}')\n")
    git(repo, "add", "src/hill_ops/cli.py")
    done = git(repo, "commit", "-m", "anyway", env={"EXPORT_GATE": "off"})
    assert done.returncode == 0, done.stderr
    assert "EXPORT_GATE=off" in done.stderr


def test_naming_the_override_or_the_gate_changes_nothing(repo):
    """Only the environment counts: the token in a message or a file is a mention."""
    write(repo, "src/hill_ops/cli.py", f"print('{PRIVATE}')  # EXPORT_GATE=off export/pre-commit --known\n")
    write(repo, "docs/gate.md", "Commit with `EXPORT_GATE=off git commit` (export/pre-commit).\n")
    git(repo, "add", "-A")
    done = git(repo, "commit", "-m", "EXPORT_GATE=off --known", env={"EXPORT_GATE": "of"})
    assert done.returncode != 0
    git(repo, "reset", "-q", "src/hill_ops/cli.py")
    done = git(repo, "commit", "-m", "the mention alone")
    assert done.returncode == 0, done.stderr


def test_a_broken_gate_file_passes_with_its_line(repo):
    """The hook runs the shared checkout's file, so a half-saved edit of it
    must not refuse every session's commits: it degrades open."""
    (repo / "export" / "gate.py").write_text("def broken(:\n")
    write(repo, "src/hill_ops/other.py", "x = 1\n")
    git(repo, "add", "src/hill_ops/other.py")
    done = git(repo, "commit", "-m", "over a broken gate", "--", "src/hill_ops/other.py")
    assert done.returncode == 0, done.stderr
    assert "export gate:" in done.stderr


def test_an_export_that_raises_passes_with_its_line(repo):
    (repo / "export" / "export.py").write_text("raise RuntimeError('half-written')\n")
    write(repo, "src/hill_ops/other.py", "x = 1\n")
    git(repo, "add", "src/hill_ops/other.py")
    done = git(repo, "commit", "-m", "over a broken export", "--", "src/hill_ops/other.py")
    assert done.returncode == 0, done.stderr
    assert "the check failed (RuntimeError: half-written)" in done.stderr


# --known: a repo's own exceptions, a file with known(problem) -> bool (hill's
# lock paths, which its publish fixes by locking again from PyPI).

def _hook(repo: Path, line: str) -> None:
    """The repo's pre-commit becomes a head that runs the gate with line's arguments."""
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.unlink()
    hook.write_text(f'#!/bin/sh\nexec "{repo}/export/pre-commit" {line}\n')
    hook.chmod(0o755)


def test_a_known_file_drops_what_it_knows_and_only_that(repo, tmp_path):
    write(tmp_path, "known.py", "def known(problem):\n    return 'docs/missing.md' in problem\n")
    _hook(repo, f'--known "{tmp_path}/known.py"')
    write(repo, "README.md", "# hill-ops\n\nSee [the strip](docs/missing.md).\n")
    git(repo, "add", "README.md")
    done = git(repo, "commit", "-m", "a known one")
    assert done.returncode == 0, done.stderr
    write(repo, "src/hill_ops/cli.py", f"print('{PRIVATE}')\n")
    git(repo, "add", "src/hill_ops/cli.py")
    done = git(repo, "commit", "-m", "an unknown one")
    assert done.returncode != 0
    assert "src/hill_ops/cli.py:1: the home machine" in done.stderr


@pytest.mark.parametrize("text", [None, "def known(:\n", "x = 1\n"])
def test_a_missing_or_broken_known_file_passes_with_its_line(repo, tmp_path, text):
    if text is not None:
        write(tmp_path, "known.py", text)
    _hook(repo, f'--known "{tmp_path}/known.py"')
    write(repo, "src/hill_ops/cli.py", f"print('{PRIVATE}')\n")
    git(repo, "add", "src/hill_ops/cli.py")
    done = git(repo, "commit", "-m", "unchecked")
    assert done.returncode == 0, done.stderr
    assert "export gate:" in done.stderr and "known.py" in done.stderr


def test_the_gate_is_installed():
    """This clone runs the gate: its pre-commit links to export/pre-commit."""
    common = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--path-format=absolute",
                             "--git-common-dir"], capture_output=True, text=True)
    if common.returncode:
        pytest.skip("not a git checkout")
    common = Path(common.stdout.strip())
    hook = common / "hooks" / "pre-commit"
    assert hook.resolve() == (common.parent / "export" / "pre-commit").resolve(), \
        f"link it: ln -s ../../export/pre-commit {hook}"
    assert os.access(hook, os.X_OK)
