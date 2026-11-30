"""A `check:` reads pytest's exit status, and a skip exits 0: with BED_REQUIRED set,
the bed's missing prerequisites fail instead (desk item 142, work item 043).

The child pytest gets a PATH with no tmux, so the fixture stops at its first test,
before it starts anything."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def child(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if k != "BED_REQUIRED"}
    env.update(PATH=str(tmp_path), **extra)  # an empty folder: no tmux on it
    return subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_bed.py", "-m", "bed", "-q",
         "-k", "restart_all", "-p", "no:cacheprovider", f"--basetemp={tmp_path}/t"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)


def test_without_the_flag_a_missing_prerequisite_skips(tmp_path):
    done = child(tmp_path)
    assert done.returncode == 0, done.stdout
    assert "1 skipped" in done.stdout


def test_with_the_flag_a_missing_prerequisite_is_not_a_pass(tmp_path):
    done = child(tmp_path, BED_REQUIRED="1")
    assert done.returncode != 0, done.stdout
    assert "skipped" not in done.stdout
    assert "needs tmux" in done.stdout
