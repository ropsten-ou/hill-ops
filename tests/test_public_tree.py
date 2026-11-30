"""The public export's check, run on this repo as it stands: a private name
fails here, in the session that wrote it, and not at the next week's publish.
The tree on GitHub has no export/, so there it skips."""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXPORT = ROOT / "export" / "export.py"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


@pytest.mark.skipif(not EXPORT.is_file(), reason="the export isn't part of the public tree")
def test_the_working_tree_can_go_public(tmp_path):
    spec = importlib.util.spec_from_file_location("export_check", EXPORT)
    export = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(export)
    # The export reads a commit. A copy of the files git would add, committed
    # in a repo of its own, has what isn't committed yet and leaves this .git alone.
    copy = tmp_path / "copy"
    copy.mkdir()
    for name in git(ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0"):
        if name and (ROOT / name).exists():
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, copy / name, follow_symlinks=False)
    git(copy, "init", "--quiet")
    git(copy, "add", "--all")
    git(copy, "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "--quiet", "--no-verify", "-m", "now")
    tree = tmp_path / "tree"
    tree.mkdir()
    export.build(copy, tree)
    assert export.check(tree) == []
