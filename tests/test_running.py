"""`hill-ops running APP REPO COMMIT`: whether the running hill-ops, or the
app in it, holds a commit, read from the version its event log keeps
(work/052): a live check reads "restarted onto the fix" instead of being
told."""

import json
import subprocess
import sys

from hill_ops.events import log_dir
from hill_ops.running import running


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def repo_with_two_commits(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    for name in ("a", "b"):
        (repo / name).write_text(name)
        git(repo, "add", name)
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", name)
    return repo, git(repo, "rev-parse", "--short", "HEAD~1"), git(repo, "rev-parse", "--short", "HEAD")


def log(name, *rows):
    log_dir().mkdir(parents=True, exist_ok=True)
    (log_dir() / f"{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))


def start(version=None):
    return {"event": "start", "app": None, "command": "palace"} | ({"version": version} if version else {})


def hello(version):
    return {"event": "hello", "app": "palace", "version": version}


def test_the_running_palace_holds_a_commit_its_version_descends_from(tmp_path):
    repo, a, b = repo_with_two_commits(tmp_path)
    log("2026-11-20T10-00-00-1", start("0000000"), hello(b))
    code, said = running("palace", repo, a)
    assert code == 0 and b in said and a in said
    assert running("palace", repo, b)[0] == 0


def test_an_older_version_is_not_yet(tmp_path):
    repo, a, b = repo_with_two_commits(tmp_path)
    log("2026-11-20T10-00-00-1", start(), hello(a))
    code, said = running("palace", repo, b)
    assert code == 2 and "not yet" in said


def test_dirty_is_stripped_since_a_checkout_nearly_always_has_session_lines(tmp_path):
    repo, a, b = repo_with_two_commits(tmp_path)
    log("2026-11-20T10-00-00-1", start(), hello(f"{b}-dirty"))
    assert running("palace", repo, b)[0] == 0


def test_the_last_hello_after_the_last_start_counts(tmp_path):
    repo, a, b = repo_with_two_commits(tmp_path)
    log("2026-11-20T10-00-00-1", start(), hello(b), {"event": "bye", "app": "palace"}, hello(a))  # palace restarted alone
    assert running("palace", repo, b)[0] == 2


def test_only_a_hill_ops_still_running_counts_the_newest(tmp_path):
    repo, a, b = repo_with_two_commits(tmp_path)
    log("2026-11-20T10-00-00-1", start(), hello(b))
    log("2026-11-20T11-00-00-2", start(), hello(a))
    assert running("palace", repo, b)[0] == 2  # the newest, though an older one held it
    log("2026-11-20T11-00-00-2", start(), hello(a), {"event": "end", "app": None, "status": 0})
    assert running("palace", repo, b)[0] == 0  # that one ended: the older still runs
    log("2026-11-20T10-00-00-1", start(), hello(b), {"event": "end", "app": None, "status": 0})
    code, said = running("palace", repo, b)
    assert code == 2 and "no hill-ops running" in said


def test_hill_ops_itself_is_read_from_its_start(tmp_path):
    repo, a, b = repo_with_two_commits(tmp_path)
    log("2026-11-20T10-00-00-1", start(b), hello("0000000"))
    assert running("hill-ops", repo, a)[0] == 0
    log("2026-11-20T10-00-00-1", start(a))
    assert running("hill-ops", repo, b)[0] == 2


def test_no_version_or_one_the_repo_lacks_cannot_be_read(tmp_path):
    repo, a, b = repo_with_two_commits(tmp_path)
    log("2026-11-20T10-00-00-1", start())
    code, said = running("palace", repo, a)
    assert code == 3 and "no version" in said
    log("2026-11-20T10-00-00-1", start(), hello("0.3.1"))  # an installed package's version
    code, said = running("palace", repo, a)
    assert code == 3 and "0.3.1" in said
    assert running("palace", repo, "deadbee")[0] == 3


def test_the_command_prints_one_line_and_exits_with_the_code(tmp_path):
    repo, a, b = repo_with_two_commits(tmp_path)
    log("2026-11-20T10-00-00-1", start(), hello(b))
    done = subprocess.run([sys.executable, "-m", "hill_ops", "running", "palace", str(repo), a], capture_output=True, text=True)
    assert done.returncode == 0 and len(done.stdout.splitlines()) == 1
    done = subprocess.run([sys.executable, "-m", "hill_ops", "running", "palace"], capture_output=True, text=True)
    assert done.returncode == 3 and "usage" in done.stderr  # not 2, which a check reads as not yet
