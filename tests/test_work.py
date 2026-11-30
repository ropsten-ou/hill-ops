import os
import subprocess
import sys
from datetime import date

import pytest

from hill_ops.work import Made, Project, desk_projects, file_item, hill_project, make_project, open_items, slug


def item(folder, name, status, title, goal="Do it."):
    (folder / name).write_text(f"---\nstatus: {status}\nsince: 2026-10-01\n---\n# {title}\n\n## Goal\n{goal}\n\n## Notes\n- x\n")


def test_open_items_skip_what_is_over(tmp_path):
    item(tmp_path, "001-a.md", "done", "Finished")
    item(tmp_path, "002-b.md", "waiting", "Search the strip", "Find   every\nsetting.")
    item(tmp_path, "003-c.md", "dropped", "Gone")
    (tmp_path / "README.md").write_text("# Work items\n")
    found = open_items(Project("demo", tmp_path))
    assert [(i.number, i.status, i.title, i.goal) for i in found] == [("002", "waiting", "Search the strip", "Find every setting.")]


def test_a_filed_item_is_numbered_after_the_last_and_listed(tmp_path):
    item(tmp_path, "007-a.md", "open", "Earlier")
    (tmp_path / "README.md").write_text("# Work items\n\nOpen items.\n\n- [007](007-a.md) open: Earlier\n")
    project = Project("demo", tmp_path)
    filed = file_item(project, "Dark theme for the map", "The map follows the theme.", "", "palace", date(2026, 10, 6))
    path = filed.path
    assert filed.note == "not committed"
    assert path.name == "008-dark-theme-for-the-map.md"
    text = path.read_text()
    assert text.startswith("---\nstatus: open\nsince: 2026-10-06\ncreated: 2026-10-06\n---\n# Dark theme for the map\n")
    assert "## Goal\nThe map follows the theme.\n" in text and "on palace" in text and "## Done when\nTo decide.\n" in text
    assert (tmp_path / "README.md").read_text() == (
        "# Work items\n\nOpen items.\n\n- [007](007-a.md) open: Earlier\n- [008](008-dark-theme-for-the-map.md) open: Dark theme for the map\n"
    )
    assert [i.title for i in open_items(project)] == ["Earlier", "Dark theme for the map"]


def test_a_first_item_starts_the_list(tmp_path):
    path = file_item(Project("demo", tmp_path), "First", "Goal.", "When it works.", None, gist="Asked on the strip.").path
    assert path.name == "001-first.md" and "## Done when\nWhen it works.\n" in path.read_text()
    assert "not committed yet.\n- " in path.read_text() and "from the strip's conversation: Asked on the strip.\n" in path.read_text()
    assert "- [001](001-first.md) open: First" in (tmp_path / "README.md").read_text()


RECURRING = "\n## Recurring\n\n- [002](002-watch.md) running: Watch the timer\n"


@pytest.mark.parametrize("open_list, listed", [
    ("- [001](001-a.md) open: Earlier\n  in two lines\n",
     "- [001](001-a.md) open: Earlier\n  in two lines\n- [003](003-new.md) open: New\n"),
    ("", "- [003](003-new.md) open: New\n"),
])
def test_a_filed_item_is_listed_with_the_open_ones_not_under_recurring(tmp_path, open_list, listed):
    item(tmp_path, "002-watch.md", "running", "Watch the timer")
    head = "# Work items\n\nOpen items.\n\n"
    (tmp_path / "README.md").write_text(head + open_list + RECURRING)
    file_item(Project("demo", tmp_path), "New", "Goal.", "", None)
    assert (tmp_path / "README.md").read_text() == head + listed + RECURRING


def test_slugs_and_hills_own_folder(tmp_path, monkeypatch):
    assert slug("Search: every setting, key & help section (soon)") == "search-every-setting-key-help-section"
    assert slug("!!!") == "item"
    assert hill_project() is None  # the tests' folder doesn't exist
    monkeypatch.setenv("HILL_WORK_DIR", str(tmp_path))
    assert hill_project() == Project("hill-ops", tmp_path)


NEW_ITEM = '''#!{python}
"""A stand-in for ~/projects/new-item: the next number, its template with the --notes
file's text in its Notes, and its line in work/README.md, in one commit, pushed; the
README left alone when it has changes, as the real one does."""
import os, subprocess, sys
args = sys.argv[1:]
title = args[args.index("--title") + 1]
notes = open(args[args.index("--notes") + 1]).read().strip("\\n") if "--notes" in args else ""
repo, slug = args[0], args[1]
if os.environ.get("NEW_ITEM_FAILS"):
    sys.exit(repo + " has staged changes; commit or unstage them first")
numbers = [int(n[:3]) for n in os.listdir(os.path.join(repo, "work")) if n[:3].isdigit()]
number = max(numbers, default=0) + 1
name = "work/%03d-%s.md" % (number, slug)
with open(os.path.join(repo, name), "w") as f:
    f.write("---\\nstatus: open\\nsince: 2026-10-27\\ncreated: 2026-10-27\\n"
            "next: Write the Goal and the plan, and rewrite the item's line in work/README.md with them.\\n---\\n"
            "# %s\\n\\n## Goal\\n\\n## Notes\\n- Filed 2026-10-27.%s\\n\\n## Done when\\n" % (title, "\\n" + notes if notes else ""))
readme = "work/README.md"
listed = not subprocess.run(["git", "-C", repo, "status", "--porcelain", "--", readme],
                            capture_output=True, text=True).stdout.strip()
if listed:
    with open(os.path.join(repo, readme), "a") as f:
        f.write("- [%03d](%03d-%s.md) open: %s\\n" % (number, number, slug, title))
paths = [name] + ([readme] if listed else [])
for git in (["add", "--", *paths], ["commit", "-q", "-m", "filed", "--", *paths], ["push", "-q"]):
    subprocess.run(["git", "-C", repo, *git], check=True)
note = "pushed" + ("" if listed else "; its line in work/README.md isn't written: the file has uncommitted changes")
print("%s: %s" % (os.path.join(repo, name), note))
'''


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """~/projects in a temporary folder: a stand-in new-item, and a project
    demo with two items, its work/README.md and an origin to push to."""
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "test@example.org")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setenv("HILL_PROJECTS_DIR", str(root))
    (root / "new-item").write_text(NEW_ITEM.format(python=sys.executable))
    (root / "new-item").chmod(0o755)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(tmp_path / "origin")], check=True)
    demo = root / "demo"
    (demo / "work").mkdir(parents=True)
    (root / "plain").mkdir()  # no work folder: not a project to file in
    git(demo, "init", "-q", "-b", "main")
    item(demo / "work", "004-a.md", "open", "Earlier")
    (demo / "work" / "README.md").write_text("# Work items\n\n- [004](004-a.md) open: Earlier\n")
    git(demo, "add", ".")
    git(demo, "commit", "-q", "-m", "start")
    git(demo, "remote", "add", "origin", str(tmp_path / "origin"))
    git(demo, "push", "-q", "-u", "origin", "main")
    return root


def test_every_project_with_a_work_folder_is_one_to_file_in(desk, tmp_path, monkeypatch):
    assert desk_projects() == [Project("demo", desk / "demo" / "work", desk / "demo", brief=True)]
    (desk / "new-item").unlink()  # someone else's machine: filing stays in the profiles' folders
    assert desk_projects() == []


def test_an_item_filed_in_a_project_claims_its_number_with_new_item_and_is_pushed(desk):
    # work/056: one commit, new-item's; what the strip knows goes in through --notes, as
    # facts in the Notes, and the Goal, the plan and the README line are new-item's and
    # the item's session's: hill-ops never edits the item after it was filed.
    demo = desk / "demo"
    project, = desk_projects()
    before = int(git(demo, "rev-list", "--count", "HEAD"))
    filed = file_item(project, "Dark map", "The map follows\n the theme.", "It\ndoes.", "palace", date(2026, 10, 27))
    assert filed.path == demo / "work" / "005-dark-map.md" and filed.note == "pushed"
    text = filed.path.read_text()
    assert "## Goal\n\n## Notes\n- Filed 2026-10-27.\n- 2026-10-27: filed from hill-ops's strip by Claude, on palace.\n" in text
    assert "- Goal, as the strip's conversation put it: The map follows the theme.\n" in text
    assert "- Done when, as it put it: It does.\n\n## Done when\n" in text
    assert "next: Write the Goal and the plan" in text
    again = file_item(project, "Light map", "Goal.", "", "palace", date(2026, 10, 27), gist="They asked twice.")
    text = again.path.read_text()
    assert "- Goal, as the strip's conversation put it: Goal.\n- 2026-10-27: from the strip's conversation: They asked twice.\n\n## Done when" in text
    assert "Done when, as it put it" not in text
    readme = (demo / "work" / "README.md").read_text()
    assert readme.count("005-dark-map.md") == 1 and readme.count("006-light-map.md") == 1
    assert git(demo, "status", "--porcelain") == ""
    assert int(git(demo, "rev-list", "--count", "HEAD")) == before + 2  # one commit per filing
    assert git(demo, "rev-parse", "HEAD") == git(demo, "rev-parse", "origin/main")


def test_an_item_filed_from_the_strip_lists_its_drafted_goal_until_its_session_writes_one(desk):
    # work/056: palace's and hill-ops's own folders are filed in through new-item and
    # aren't brief, so the strip's Claude reads their Goals; a fresh item's Goal is
    # empty until its session writes one, so the Goal its Claude drafted stands in.
    project = Project("demo", desk / "demo" / "work", desk / "demo")
    filed = file_item(project, "Dark map", "The map follows the theme.", "", "palace", date(2026, 10, 27))
    assert [i.goal for i in open_items(project) if i.file == filed.path.name] == ["The map follows the theme."]
    filed.path.write_text(filed.path.read_text().replace("## Goal\n", "## Goal\nIts session's own.\n", 1))
    assert [i.goal for i in open_items(project) if i.file == filed.path.name] == ["Its session's own."]


def test_a_list_with_other_changes_is_left_alone_and_the_note_says_so(desk):
    demo = desk / "demo"
    readme = demo / "work" / "README.md"
    readme.write_text(readme.read_text() + "\nSomeone's change.\n")
    filed = file_item(desk_projects()[0], "Dark map", "The map follows the theme.", "", None)
    assert filed.note == "pushed; its line in work/README.md isn't written: the file has uncommitted changes"
    assert "Someone's change." in readme.read_text() and "005-dark-map.md" not in readme.read_text()
    assert git(demo, "status", "--porcelain") == " M work/README.md\n"


def test_new_item_failing_files_nothing(desk, monkeypatch):
    monkeypatch.setenv("NEW_ITEM_FAILS", "1")
    with pytest.raises(OSError, match="has staged changes"):
        file_item(desk_projects()[0], "Dark map", "Goal.", "", None)
    assert not list((desk / "demo" / "work").glob("005-*"))


def test_an_item_filed_adds_a_row_with_its_item_to_goes(desk, monkeypatch):
    # hill work/129: filing from the strip is Pierre's input (he takes Claude's offer),
    # credited by its item in ~/projects/goes/<host>.jsonl, beside palace's go rows;
    # kind filed, so neither ./scan (single) nor replica's go_rows (single, all) counts it.
    import json

    import hill_ops.work
    monkeypatch.setattr(hill_ops.work, "_this_host", lambda: "mac", raising=False)
    file_item(desk_projects()[0], "Dark map", "Goal.", "", "palace")
    rows = [json.loads(line) for line in (desk / "goes" / "mac.jsonl").read_text().splitlines()]
    assert [(r["kind"], r["item"]) for r in rows] == [("filed", "demo/work/005-dark-map.md")]
    assert set(rows[0]) == {"at", "kind", "item"} and rows[0]["at"].endswith("Z")
    assert git(desk / "demo", "status", "--porcelain") == ""  # goes/ is ~/projects's, not the project's


def test_no_row_for_an_item_not_filed_or_filed_outside_projects(desk, tmp_path, monkeypatch):
    monkeypatch.setenv("NEW_ITEM_FAILS", "1")
    with pytest.raises(OSError):
        file_item(desk_projects()[0], "Dark map", "Goal.", "", None)
    monkeypatch.delenv("NEW_ITEM_FAILS")
    elsewhere = tmp_path / "w"
    elsewhere.mkdir()
    file_item(Project("hill-ops", elsewhere), "Dark map", "Goal.", "", None)  # a profile's folder: no new-item
    assert not (desk / "goes").exists()


def test_a_work_folder_two_projects_name_is_listed_once(tmp_path):
    from hill_ops.panel import _one_per_folder

    hill, palace, demo = Project("hill-ops", tmp_path / "w"), Project("palace", tmp_path / "w" / ".." / "w"), Project("demo", tmp_path / "d")
    assert _one_per_folder([hill, palace, demo]) == [hill, demo]


NEW_PROJECT = '''#!{python}
"""A stand-in for ~/projects/new-project: a repo with work/, its last line `<folder>: <note>`."""
import os, subprocess, sys
root = os.path.dirname(os.path.abspath(__file__))
name, what, where = sys.argv[1], sys.argv[3], sys.argv[5]
folder = os.path.join(root, name)
with open(os.path.join(root, "made.log"), "a") as f:
    f.write("%s|%s|%s\\n" % (name, what, where))
if os.environ.get("NEW_PROJECT_REFUSES"):
    print("warning: noise on stderr", file=sys.stderr)
    print("progress on stdout")
    print("%s: refused: %s has a row already, its Git none" % (folder, name))
    sys.exit(2)
os.makedirs(os.path.join(folder, "work"), exist_ok=True)
if not os.path.isdir(os.path.join(folder, ".git")):
    subprocess.run(["git", "init", "-q", "-b", "main", folder], check=True)
with open(os.path.join(folder, "work", "README.md"), "w") as f:
    f.write("# Work\\n\\nOpen items, one line each.\\n")
for args in (["add", "."], ["commit", "-q", "-m", "new-project"], ["remote", "add", "origin", os.environ["NEW_PROJECT_ORIGIN"]],
             ["push", "-q", "-u", "origin", "main"]):
    subprocess.run(["git", "-C", folder, *args], check=True)
print("%s: %s" % (folder, os.environ.get("NEW_PROJECT_NOTE", "pushed")))
'''


@pytest.fixture
def maker(desk, tmp_path, monkeypatch):
    """The desk with a stand-in new-project, and an empty origin for what it makes."""
    (desk / "new-project").write_text(NEW_PROJECT.format(python=sys.executable))
    (desk / "new-project").chmod(0o755)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(tmp_path / "made")], check=True)
    monkeypatch.setenv("NEW_PROJECT_ORIGIN", str(tmp_path / "made"))
    return desk


def test_a_work_folder_that_isnt_a_repo_is_listed_as_not_a_project_yet(maker):
    # Live, 2026-10-31: pc-toy had work/ and no .git, and the strip's Claude never heard of it.
    (maker / "toy" / "work").mkdir(parents=True)
    assert desk_projects() == [
        Project("demo", maker / "demo" / "work", maker / "demo", brief=True),
        Project("toy", maker / "toy" / "work", None, brief=True, made=False),
    ]
    with pytest.raises(OSError, match="isn't a project yet"):  # never numbered uncommitted, nor new-item in a folder with no repo
        file_item(desk_projects()[1], "Dark map", "Goal.", "", None)
    assert not list((maker / "toy" / "work").glob("*.md"))
    (maker / "new-project").unlink()  # nothing to make it one with: not listed
    assert [p.name for p in desk_projects()] == ["demo"]


def test_make_project_runs_new_project_and_the_project_takes_items(maker):
    (maker / "toy" / "work").mkdir(parents=True)
    made = make_project("toy", "a toy for the PC", "mac")
    assert made == Made(maker / "toy", "pushed")
    assert (maker / "made.log").read_text() == "toy|a toy for the PC|mac\n"
    toy = next(p for p in desk_projects() if p.name == "toy")
    assert toy.made and toy.repo == maker / "toy"
    filed = file_item(toy, "First thing", "Goal.", "", "palace", date(2026, 11, 2))
    assert filed.path == maker / "toy" / "work" / "001-first-thing.md" and filed.note == "pushed"


def test_make_project_keeps_what_did_not_happen_and_raises_on_a_refusal(maker, monkeypatch):
    monkeypatch.setenv("NEW_PROJECT_NOTE", "no GitHub repo: gh failed")
    assert make_project("fresh", "new").note == "no GitHub repo: gh failed"  # exit 0: a repo with work/ all the same
    monkeypatch.setenv("NEW_PROJECT_REFUSES", "1")
    with pytest.raises(OSError) as refused:
        make_project("demo", "again")
    assert str(refused.value) == "refused: demo has a row already, its Git none"  # its last line, not stderr's noise
