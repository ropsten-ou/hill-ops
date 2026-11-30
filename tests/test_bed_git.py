"""The bed's git helper works on the repo it is given, whatever git's
variables the shell has: run under `git bisect run`, GIT_DIR named hill's
worktree, the fixture's `git init --bare` set hill's core.bare and its
commit landed there (work/052, 2026-11-20 14:24)."""

import subprocess

from bed import git


def test_git_ignores_the_shells_git_variables(tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git" / "index"))

    origin = tmp_path / "origin.git"
    origin.mkdir()
    git(origin, "init", "-q", "--bare", "-b", "main")
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a").write_text("a")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "start")

    plain = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}
    read = lambda *args: subprocess.run(["git", *args], capture_output=True, text=True,
                                        env={k: v for k, v in __import__("os").environ.items() if k not in plain}).stdout.strip()
    assert read("-C", str(other), "config", "--get", "core.bare") == "false"  # not made bare
    assert read("-C", str(other), "rev-list", "--all") == ""  # nor committed to
    assert read("--git-dir", str(origin), "config", "--get", "core.bare") == "true"
    assert read("-C", str(repo), "log", "--format=%s %an") == "start bed"  # the bed's identity, not yours
