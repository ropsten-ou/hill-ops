import os
import subprocess
import sys
from datetime import date

import pytest

from hill_ops.work import Project, desk_projects, file_item, hill_project, open_items, slug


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
"""A stand-in for ~/projects/new-item: the next number, its template, committed and pushed."""
import os, subprocess, sys
repo, slug, title = sys.argv[1], sys.argv[2], sys.argv[4]
if os.environ.get("NEW_ITEM_FAILS"):
    sys.exit(repo + " has staged changes; commit or unstage them first")
numbers = [int(n[:3]) for n in os.listdir(os.path.join(repo, "work")) if n[:3].isdigit()]
name = "work/%03d-%s.md" % (max(numbers, default=0) + 1, slug)
with open(os.path.join(repo, name), "w") as f:
    f.write("---\\nstatus: open\\nsince: 2026-10-27\\ncreated: 2026-10-27\\n"
            "next: Write the Goal, the Notes and the plan, and the item's line in work/README.md.\\n---\\n"
            "# %s\\n\\n## Goal\\n\\n## Notes\\n- Filed 2026-10-27.\\n\\n## Done when\\n" % title)
for args in (["add", "--", name], ["commit", "-q", "-m", "filed", "--", name], ["push", "-q"]):
    subprocess.run(["git", "-C", repo, *args], check=True)
print("%s: pushed" % os.path.join(repo, name))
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
    demo = desk / "demo"
    project, = desk_projects()
    filed = file_item(project, "Dark map", "The map follows the theme.", "It does.", "palace", date(2026, 10, 27))
    assert filed.path == demo / "work" / "005-dark-map.md" and filed.note == "pushed"
    text = filed.path.read_text()
    assert "## Goal\nThe map follows the theme.\n" in text and "## Done when\nIt does.\n" in text
    assert "- Filed 2026-10-27.\n- 2026-10-27: filed from hill-ops's strip by Claude, on palace.\n" in text
    assert "next: Write the plan.\n" in text
    again = file_item(project, "Light map", "Goal.", "", "palace", date(2026, 10, 27), gist="They asked twice.")
    assert "- 2026-10-27: from the strip's conversation: They asked twice.\n\n## Done when" in again.path.read_text()
    assert "- [005](005-dark-map.md) open: Dark map\n" in (demo / "work" / "README.md").read_text()
    assert git(demo, "status", "--porcelain") == ""
    assert git(demo, "rev-parse", "HEAD") == git(demo, "rev-parse", "origin/main")  # both commits pushed


def test_a_list_with_other_changes_gets_the_line_but_is_not_committed(desk):
    demo = desk / "demo"
    readme = demo / "work" / "README.md"
    readme.write_text(readme.read_text() + "\nSomeone's change.\n")
    filed = file_item(desk_projects()[0], "Dark map", "The map follows the theme.", "", None)
    assert filed.note == "pushed; its line in work/README.md isn't committed: the file has other changes"
    assert "Someone's change." in readme.read_text() and "- [005](005-dark-map.md)" in readme.read_text()
    assert git(demo, "status", "--porcelain") == " M work/README.md\n"
    assert "Someone's change." not in git(demo, "show", "HEAD:work/README.md")


def test_new_item_failing_files_nothing(desk, monkeypatch):
    monkeypatch.setenv("NEW_ITEM_FAILS", "1")
    with pytest.raises(OSError, match="has staged changes"):
        file_item(desk_projects()[0], "Dark map", "Goal.", "", None)
    assert not list((desk / "demo" / "work").glob("005-*"))


def test_a_work_folder_two_projects_name_is_listed_once(tmp_path):
    from hill_ops.panel import _one_per_folder

    hill, palace, demo = Project("hill-ops", tmp_path / "w"), Project("palace", tmp_path / "w" / ".." / "w"), Project("demo", tmp_path / "d")
    assert _one_per_folder([hill, palace, demo]) == [hill, demo]
