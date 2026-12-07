import json
import socket

import pytest
from acp_client import AgentError
from settings_panel import OFF_ON, Group, JsonStore, Setting

from hill_ops import claude
from hill_ops.claude import (
    DOCS_LENGTH, EVENTS, SESSIONS, Context, command, meta, problem, parse_answer, parse_tip, question_prompt, read_docs,
    read_sessions, shown, tip_prompt,
)
from hill_ops.events import log_dir
from hill_ops.hub import Peer


def groups(tmp_path):
    store = JsonStore(tmp_path / "demo.json")
    sort = Setting(("notes", "sort"), "Sort by", "Order of the notes list.", ["title", "modified"], "title",
                   names={"modified": "newest first"})
    preview = Setting(("preview",), "Preview", "Show the preview.", OFF_ON, True)
    return [Group("list", "List", "demo", store, [sort, preview])]


def test_a_tip_can_offer_one_of_the_settings_own_choices(tmp_path):
    g = groups(tmp_path)
    answer = '```json\n{"tip": "Newest notes first?", "setting": {"group": "list", "key": ["notes", "sort"], "value": "modified"}}\n```'
    tip = parse_tip(answer, g, ["List"])
    assert tip.text == "Newest notes first?"
    group, setting, value = tip.setting
    assert (group.id, setting.key, value) == ("list", ("notes", "sort"), "modified")
    assert tip.offer == "set List → Sort by to newest first"


def test_a_setting_that_isnt_offered_is_dropped_but_the_tip_stays(tmp_path):
    g = groups(tmp_path)
    for setting in (
        {"group": "list", "key": ["notes", "sort"], "value": "size"},  # not a choice
        {"group": "list", "key": ["notes", "sort"], "value": "title"},  # already so
        {"group": "list", "key": ["preview"], "value": 0},  # 0 isn't False here
        {"group": "map", "key": ["notes", "sort"], "value": "modified"},  # no such group
        "sort",
    ):
        tip = parse_tip(json.dumps({"tip": "Try this", "setting": setting}), g, [])
        assert tip.text == "Try this" and tip.setting is None and tip.offer is None


def test_help_must_be_one_of_the_sections(tmp_path):
    assert parse_tip('{"tip": "See the map", "help": "map"}', [], ["List", "Map"]).help == "Map"
    assert parse_tip('{"tip": "See the map", "help": "Atlas"}', [], ["List", "Map"]).help is None


def test_no_tip_and_bad_answers_give_none(tmp_path):
    for answer in ('{"tip": null}', '{"tip": "  "}', "Here's a tip: use keys", '{"tip": ', ""):
        assert parse_tip(answer, [], []) is None


def test_a_long_tip_is_cut(tmp_path):
    tip = parse_tip(json.dumps({"tip": "word " * 40}), [], [])
    assert len(tip.text) == 80 and tip.text.endswith("…")


def test_an_answer_ends_with_what_it_offers(tmp_path):
    g = groups(tmp_path)
    offer = '{"setting": {"group": "list", "key": ["notes", "sort"], "value": "modified"}}'
    for reply in (
        f"Sort by modified puts new notes first.\nPress , to change it.\n{offer}",
        f"Sort by modified puts new notes first.\nPress , to change it.\n```json\n{offer}\n```\n",
        "Sort by modified puts new notes first.\nPress , to change it.\n" + json.dumps(json.loads(offer), indent=2),
    ):
        answer = parse_answer(reply, g, ["List"])
        assert answer.text == "Sort by modified puts new notes first.\nPress , to change it."
        assert answer.offer == "set List → Sort by to newest first"
    help = parse_answer('The map shows links.\n{"help": "map"}', g, ["List", "Map"])
    assert (help.text, help.help, help.offer) == ("The map shows links.", "Map", "open the help on Map")


def test_a_command_is_offered_only_if_its_one_of_the_apps(tmp_path):
    g = groups(tmp_path)
    commands = [["status", "[STATUS]", "work items", ["open", "ready"]], ["map", "", "the links map"]]
    answer = parse_answer('Only the ready items.\n{"command": ":status  ready"}', g, [], commands)
    assert (answer.text, answer.command, answer.offer) == ("Only the ready items.", "status ready", "run :status ready")
    assert parse_answer('Gone.\n{"command": "delete everything"}', g, [], commands).command is None
    assert parse_answer('No commands.\n{"command": "map"}', g, []).command is None
    tip = parse_tip('{"tip": "The map shows links", "command": "map"}', g, [], commands)
    assert (tip.command, tip.offer) == ("map", "run :map")
    setting = '{"setting": {"group": "list", "key": ["notes", "sort"], "value": "modified"}, "command": "map"}'
    assert parse_answer(f"Both.\n{setting}", g, [], commands).command is None  # one offer, the setting first


def test_an_answer_without_an_offer_or_with_a_bad_one_is_all_text(tmp_path):
    g = groups(tmp_path)
    assert parse_answer("  Press n for a new note.\n", g, []).text == "Press n for a new note."
    bad = parse_answer('Keep it.\n{"setting": {"group": "list", "key": ["notes", "sort"], "value": "title"}}', g, [])
    assert (bad.text, bad.setting) == ("Keep it.", None)  # the value it has now: nothing to offer
    only = parse_answer('{"help": "List"}', g, ["List"])
    assert only.text == "Open the help on List?"


def test_an_answer_shows_without_its_offer_while_it_comes():
    assert shown("Press , to see the settings.\n") == "Press , to see the settings."
    assert shown('Press , for them.\n{"setting": {"gro') == "Press , for them."
    assert shown("Press , for them.\n```") == "Press , for them."


def test_an_offer_with_a_line_or_two_after_it_is_still_offered(tmp_path):
    # work/042: Claude said what Ret does after the JSON, and the offer was gone.
    from hill_ops.work import Project

    projects = [Project("demo", tmp_path)]
    work = json.dumps({"work": {"project": "demo", "title": "Dark map", "goal": "The map follows the theme."}})
    for reply in (
        f"demo can't yet.\n{work}\nRet files it in demo.",
        f"demo can't yet.\n```json\n{work}\n```\nRet files it in demo.\n",
        f"demo can't yet.\n{json.dumps(json.loads(work), indent=2)}\n\nRet files it in demo.\nNothing happens until then.",
    ):
        answer = parse_answer(reply, groups(tmp_path), [], None, projects)
        assert answer.work is not None and answer.work.title == "Dark map", reply
        assert answer.text.startswith("demo can't yet.") and "Ret files it in demo." in answer.text
        assert "{" not in answer.text and "```" not in answer.text and answer.dropped is None


def test_json_mentioned_in_an_answer_is_no_offer(tmp_path):
    # Mentions, not offers: the matcher must not fire on these.
    from hill_ops.work import Project

    projects = [Project("demo", tmp_path)]
    work = json.dumps({"work": {"project": "demo", "title": "Dark map", "goal": "The map follows the theme."}})
    for reply in (
        f"An offer looks like this:\n```json\n{work}\n```\nhill-ops reads it from the end of my answer.\n"
        "Then Ret files it.\nNothing happens before.",  # an example, more prose after it
        f"An offer looks like this: {work}, on its own line.",  # in prose
        "Settings are a {group, key, value} triple.\nThat's all.",  # a brace in prose
        "Use braces:\n{like this}\nand that.",  # a { line that isn't JSON, prose after
    ):
        answer = parse_answer(reply, groups(tmp_path), [], None, projects)
        assert answer.work is None and answer.offer is None, reply
        assert answer.text == reply.strip() and answer.dropped is None, reply


def test_an_offer_hill_ops_cant_take_says_why(tmp_path):
    # work/042: a dropped offer said nothing; Ret just read "ask".
    from hill_ops.work import Project

    g = groups(tmp_path)
    projects = [Project("demo", tmp_path), Project("fresh", tmp_path / "fresh", made=False)]
    work = {"project": "demo", "title": "Dark map", "goal": "The map follows the theme."}
    cases = [
        ({"work": {**work, "project": "elsewhere"}}, "work", "no project elsewhere to file in"),
        ({"work": {**work, "project": "fresh"}}, "work", "no project fresh to file in"),
        ({"work": {**work, "title": " "}}, "work", "no title or no goal"),
        ({"work": "Dark map"}, "work", "no title or no goal"),
        ({"command": "delete everything"}, "command", "delete isn't one of the app's commands"),
        ({"help": "Nowhere"}, "help", "the help has no section Nowhere"),
        ({"setting": {"group": "list", "key": ["nope"], "value": 1}}, "setting", "no such setting, or no change to one of its choices"),
        ({"show": {"group": "list", "key": ["nope"]}}, "show", "no such setting"),
        ({"tip": "A tip, in an answer"}, "unknown", "it names no offer hill-ops knows"),
    ]
    for offer, kind, why in cases:
        answer = parse_answer(f"Here.\n{json.dumps(offer)}", g, ["List"], [["map", "", "the map"]], projects)
        assert answer.offer is None and answer.dropped == (kind, why), offer
        assert answer.text == "Here."
    # A setting at its value now is nothing to offer, and no drop either.
    same = parse_answer('Keep it.\n{"setting": {"group": "list", "key": ["notes", "sort"], "value": "title"}}', g, [])
    assert same.dropped == ("setting", "no such setting, or no change to one of its choices")
    # The JSON it ends with doesn't parse.
    broken = parse_answer('Here.\n{"work": {"project": "demo", "title": "Dark map",}}', g, [], None, projects)
    assert broken.offer is None and broken.dropped == ("unreadable", "its JSON doesn't parse")
    assert parse_answer("Just text.", g, []).dropped is None


def test_claudes_raw_replies_are_kept_private_and_bounded(tmp_path):
    from hill_ops.claude import REPLIES_KEPT, keep_reply

    path = tmp_path / "state" / "claude-replies.jsonl"
    for i in range(REPLIES_KEPT + 5):
        keep_reply(path, "demo", "question", f"q{i}", f"reply {i}\n{{\"work\": {{}}}}\nRet files it.")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(rows) == REPLIES_KEPT and rows[-1]["reply"].endswith("Ret files it.") and rows[0]["question"] == "q5"
    assert {"time", "app", "kind", "question", "reply"} <= rows[-1].keys()
    assert path.stat().st_mode & 0o777 == 0o600


def test_claude_runs_with_no_tools_and_none_of_your_settings():
    options = meta("haiku")["claudeCode"]["options"]
    assert options == {
        "tools": [], "settingSources": [], "model": "haiku", "persistSession": False,
        "extraArgs": {"name": "hill-ops/strip"},
    }
    system = meta("haiku")["systemPrompt"]
    assert '"Tip"' in system and '"Question"' in system and "JSON" in system
    assert "Asked what's next" in system and '"select <project> <number>"' in system


PEER = dict(app="palace", keys=[[",", "settings", "app.settings"]],
            commands=[["search", "[TEXT]", "search titles"]], help=[["List", [["n", "a new note"]]]])


def test_the_first_message_holds_the_apps_hello_and_readme_the_settings_and_the_log(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text("# palace\n\nA notes screen.\n")
    log_dir().mkdir(parents=True)
    (log_dir() / "2026-09-30T10-00-00-1.jsonl").write_text(json.dumps(
        {"time": "2026-09-30T10:00:05+02:00", "event": "settings.changed", "app": "palace", "group": "list", "key": ["notes", "sort"], "value": "modified"}
    ) + "\n")
    current = tmp_path / "current.jsonl"
    current.write_text(json.dumps({"time": "2026-10-01T09:00:00+02:00", "event": "hello", "app": "palace"}) + "\n")
    peer = Peer(writer=None, docs=str(readme), **PEER)
    prompt = tip_prompt("asked in the help, on Map", Context().news(peer, groups(tmp_path), current, fresh=True))
    assert prompt.startswith("Tip, asked in the help, on Map.")
    for part in (", settings", "- search [TEXT]: search titles", "- n: a new note", "A notes screen.",
                 'Settings group "list" (List)', 'key ["notes", "sort"] "Sort by" is "title"; choices "title", "modified"',
                 "# Session 2026-09-30T10-00-00-1", '10:00:05 settings.changed palace group="list" key=["notes", "sort"] value="modified"',
                 "# Session current", "09:00:00 hello palace"):
        assert part in prompt
    assert tip_prompt(None, []).startswith("Tip, unasked")


def test_later_messages_hold_only_whats_new(tmp_path):
    g = groups(tmp_path)
    current = tmp_path / "current.jsonl"
    current.write_text(json.dumps({"event": "hello", "app": "palace"}) + "\n")
    context = Context()
    peer = Peer(writer=None, **PEER)
    context.news(peer, g, current, fresh=True)
    assert context.news(peer, g, current, fresh=False) == []
    assert question_prompt("Why?", []) == "Question.\n\nTheir question: Why?"
    g[0].store.set(("notes", "sort"), "modified", "title")
    with current.open("a") as f:
        f.write(json.dumps({"time": "2026-10-01T09:01:00+02:00", "event": "settings.changed", "app": "palace"}) + "\n")
    micro = Peer(writer=None, app="micro", keys=[["Ctrl-e", "command", "hill.command"]])
    news = "\n".join(context.news(micro, g, current, fresh=False))
    assert news.startswith("Since your last message:")
    assert "The app on the strip: micro" in news and "Ctrl-e command" in news
    assert '"Sort by" is now "modified"' in news and "Preview" not in news
    assert "New in the event log:\n09:01:00 settings.changed palace" in news and "hello" not in news
    back = context.news(peer, g, current, fresh=False)
    assert back == ["Since your last message:", "\nThe app on the strip: palace again."]
    again = "\n".join(context.news(peer, g, current, fresh=True))  # a new session hears it all
    assert "- search [TEXT]" in again and '"Sort by" is "modified"; choices' in again and "hello palace" in again


def test_claude_reads_the_last_sessions_and_the_latest_events(tmp_path):
    log_dir().mkdir(parents=True)
    for n in range(SESSIONS + 2):
        lines = [json.dumps({"event": "hello", "n": n, "i": i}) for i in range(100)]
        (log_dir() / f"2026-09-{n + 10}T10-00-00-1.jsonl").write_text("\n".join([*lines, "not json"]) + "\n")
    current = tmp_path / "current.jsonl"
    trace = [{"event": e, "app": None, "pane": "%3", "ms": 1} for e in ("focus", "focus.take", "focus.select", "focus.hidden")]
    current.write_text("".join(json.dumps(e) + "\n" for e in [{"event": "start"}, *trace]))  # the focus's trace: not Claude's
    sessions = read_sessions(current)
    assert sessions[-1] == ("current", [{"event": "start"}])
    assert sum(len(events) for _, events in sessions) == EVENTS
    assert [name for name, _ in sessions][:-1] == [f"2026-09-{n + 10}T10-00-00-1" for n in range(3, SESSIONS + 2)]


def test_a_readme_is_read_only_if_its_text_and_up_to_a_length(tmp_path):
    (tmp_path / "README.md").write_text("x" * (DOCS_LENGTH + 10))
    (tmp_path / "id_rsa").write_text("secret")
    assert read_docs(str(tmp_path / "README.md")).endswith("x\n(cut here)")
    assert len(read_docs(str(tmp_path / "README.md"))) == DOCS_LENGTH + len("\n(cut here)")
    assert read_docs(str(tmp_path / "id_rsa")) is None
    assert read_docs(str(tmp_path / "gone.md")) is None
    assert read_docs(None) is None


def test_the_docs_a_readme_links_are_read_after_it_once_each_in_link_order(tmp_path):
    app = tmp_path / "app"
    (app / "docs").mkdir(parents=True)
    (app / "docs" / "zoom.md").write_text("Zoom on a project with z.\n[back](../README.md) [marks](marks.md)\n")
    (app / "docs" / "marks.md").write_text("Mark a note with m.\n")
    (app / "docs" / "secret").write_text("no suffix")
    (app / "docs" / "fenced.md").write_text("only in a code block")
    (app / "docs" / "spanned.md").write_text("only in a code span")
    (tmp_path / "outside.md").write_text("outside the app's folder")
    (app / "README.md").write_text(
        "# app\n\nSee [zoom](docs/zoom.md), [zoom again](docs/zoom.md#keys), [marks](./docs/marks.md),\n"
        "[outside](../outside.md), [web](https://example.com/x.md), [mail](mailto:a@b.md), [secret](docs/secret),\n"
        "[gone](docs/gone.md), ![shot](docs/shot.svg) and [itself](README.md).\n"
        "`[spanned](docs/spanned.md)`\n```\n[fenced](docs/fenced.md)\n```\n"
    )
    docs = read_docs(str(app / "README.md"))
    assert docs.startswith("# app\n")
    assert "Zoom on a project with z." in docs and "Mark a note with m." in docs
    assert docs.index("Zoom on a project") < docs.index("Mark a note")
    assert docs.count("Zoom on a project") == 1 and docs.count("Mark a note") == 1
    assert "(Linked from the README: docs/zoom.md)" in docs and "(Linked from the README: docs/marks.md)" in docs
    for absent in ("outside the app's folder", "no suffix", "only in a code block", "only in a code span"):
        assert absent not in docs
    assert docs.count("# app\n") == 1


def test_the_cap_covers_the_readme_and_its_linked_docs_together(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("a" * (DOCS_LENGTH // 2))
    (tmp_path / "docs" / "b.md").write_text("b" * DOCS_LENGTH)
    (tmp_path / "README.md").write_text("[a](docs/a.md) [b](docs/b.md)\n")
    docs = read_docs(str(tmp_path / "README.md"))
    assert docs.endswith("b\n(cut here)")
    assert len(docs) == DOCS_LENGTH + len("\n(cut here)")
    assert "a" * (DOCS_LENGTH // 2) in docs


def test_claudes_first_message_holds_the_docs_the_readme_links(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "zoom.md").write_text("Zoom narrows the list to one project.\n")
    readme = tmp_path / "README.md"
    readme.write_text("# palace\n\n[Zoom](docs/zoom.md) has its own page.\n")
    current = tmp_path / "current.jsonl"
    current.write_text(json.dumps({"time": "2026-10-01T09:00:00+02:00", "event": "hello", "app": "palace"}) + "\n")
    peer = Peer(writer=None, docs=str(readme), **PEER)
    prompt = tip_prompt(None, Context().news(peer, groups(tmp_path), current, fresh=True))
    assert "[Zoom](docs/zoom.md) has its own page." in prompt
    assert "Zoom narrows the list to one project." in prompt


def test_claude_hears_the_apps_overview_and_again_when_it_changes(tmp_path):
    current = tmp_path / "current.jsonl"
    current.write_text("")
    context = Context()
    overview = {"title": "Overview", "where": "work items; last scan 16:43", "focus": "zoomed on palace", "lines": [
        {"id": "palace/work/020-x.md", "text": [["● ", "red"], ["palace 020 ", "dim"], ["Commands", ""]],
         "help": [["Waits for your go.", "bold"], ["\n", ""], ["Next: ", "bold"], ["build it", ""]]},  # spans (hill work/185)
        {"text": "no id, not a line"},
        {"id": "rule", "separator": True},
    ]}
    peer = Peer(writer=None, overview=overview, **PEER)
    news = "\n".join(context.news(peer, [], current, fresh=True))
    assert "palace's Overview, the panel's first tab, as it is now (work items; last scan 16:43):" in news
    assert "Their focus: zoomed on palace" in news
    assert '- id "palace/work/020-x.md": ● palace 020 Commands (Waits for your go. Next: build it)' in news  # one row
    assert "no id" not in news and "rule" not in news
    assert context.news(peer, [], current, fresh=False) == []
    peer.overview = {"lines": [], "empty": "Nothing waits."}
    assert context.news(peer, [], current, fresh=False)[-1] == "- nothing: Nothing waits."


def test_an_answer_can_show_a_setting_or_file_a_work_item(tmp_path):
    from hill_ops.work import Project

    g = groups(tmp_path)
    shown_ = parse_answer('It\'s in List.\n{"show": {"group": "list", "key": ["notes", "sort"]}}', g, [])
    assert shown_.show == (g[0], g[0].settings[0]) and shown_.offer == "show List → Sort by"
    assert parse_answer('{"show": {"group": "list", "key": ["nope"]}}', g, []).show is None
    projects = [Project("palace", tmp_path)]
    work = '{"work": {"project": "palace", "title": "Dark map.", "goal": "The map follows the theme.", "done_when": "It does."}}'
    answer = parse_answer(f"palace can't yet.\n{work}", g, [], None, projects)
    assert answer.work.project == projects[0] and answer.work.title == "Dark map" and answer.work.done_when == "It does."
    assert answer.offer == "file a palace work item: Dark map"
    assert parse_answer(f"No.\n{work.replace('palace', 'elsewhere')}", g, [], None, projects).work is None
    assert parse_answer(f"Untitled.\n{work.replace('Dark map.', ' ')}", g, [], None, projects).work is None
    assert parse_tip('{"tip": "x", ' + work[1:], g, []).work is None  # a tip never files one
    # "File and work on it": kept only when the app has a work command to start the item's session.
    handed = work[:-2] + ', "gist": "They want the map dark.", "work_on": true}}'
    answer = parse_answer(f"Filed and started.\n{handed}", g, [], [["work", "[ITEM]", "start its session"]], projects)
    assert answer.work.work_on and answer.work.gist == "They want the map dark."
    assert answer.offer == "file a palace work item and work on it: Dark map"
    assert not parse_answer(f"No work command.\n{handed}", g, [], [], projects).work.work_on


def test_claude_hears_the_other_apps_and_the_open_work_items_and_again_when_they_change(tmp_path):
    from hill_ops.index import AppDocs
    from hill_ops.work import Project

    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "012-dark-map.md").write_text("---\nstatus: waiting\n---\n# Dark map\n\n## Goal\nThe map follows the theme.\n")
    (folder / "013-old.md").write_text("---\nstatus: done\n---\n# Old\n")
    peer = Peer(writer=None, **PEER)
    micro = AppDocs("micro", [["Alt-,", "settings", "settings"]], [["claude", "", "ask Claude"]], [["Editor", [["Ctrl-s", "save"]]]])
    context, projects = Context(), [Project("palace", folder)]
    first = "\n".join(context.news(peer, [], None, True, [micro, AppDocs("palace")], projects))
    for part in ("Another app hill-ops knows, not on the strip now: micro", "claude (ask Claude)", "Its help, Editor: Ctrl-s save",
                 "Open work items of palace", "- palace 012 (waiting): Dark map. The map follows the theme."):
        assert part in first
    assert "Old" not in first and "not on the strip now: palace" not in first
    assert context.news(peer, [], None, False, [micro], projects) == []
    (folder / "014-new.md").write_text("---\nstatus: open\n---\n# New\n\n## Goal\nIt.\n")
    again = context.news(peer, [], None, False, [micro], projects)
    assert again[0] == "Since your last message:" and "- palace 014 (open): New. It." in again
    # A project of ~/projects with nothing to do with the app: titles only, to keep the first message short.
    brief = Context().news(peer, [], None, True, [], [Project("arc", folder, tmp_path, brief=True)])
    assert "- arc 012 (waiting): Dark map" in brief and "The map follows the theme." not in "\n".join(brief)


def new_project(tmp_path):
    """~/projects with a new-project to make projects with (conftest points HILL_PROJECTS_DIR there)."""
    from hill_ops.work import projects_dir

    projects_dir().mkdir(exist_ok=True)
    (projects_dir() / "new-project").write_text("#!/bin/sh\n")
    return projects_dir()


def test_an_answer_can_make_a_project_then_file_in_it(tmp_path):
    from hill_ops.work import Project

    g = groups(tmp_path)
    toy = Project("toy", tmp_path / "toy" / "work", None, brief=True, made=False)
    demo = Project("demo", tmp_path / "demo" / "work", tmp_path / "demo", brief=True)
    item = {"title": "First thing.", "goal": "Try PConfig.", "gist": "They asked from palace."}
    offer = {"project": {"name": "toy", "what": "a toy\nfor the PC", "where": "mac", "work": item}}
    text = "toy isn't a project yet.\n" + json.dumps(offer)
    assert parse_answer(text, g, [], None, [toy, demo]).project is None  # no new-project to make it with
    root = new_project(tmp_path)
    answer = parse_answer(text, g, [], None, [toy, demo])
    making = answer.project
    assert (making.name, making.what, making.where) == ("toy", "a toy for the PC", "mac")
    assert making.work.title == "First thing" and making.work.gist == "They asked from palace."
    assert making.work.project == Project("toy", root / "toy" / "work", root / "toy", brief=True)
    assert answer.offer == "make toy a project of ~/projects, then file in it: First thing"
    bare = parse_answer('Make it.\n{"project": {"name": "fresh", "what": "new"}}', g, [], None, [demo])
    assert (bare.project.where, bare.project.work) == ("both", None) and bare.offer == "make fresh a project of ~/projects"
    for wrong in ({"name": "demo", "what": "x"},  # a project already: file in it instead
                  {"name": "Foo_bar", "what": "x"}, {"name": "../x", "what": "x"}, {"name": "x", "what": " "},
                  # one lowercase word or nothing: it goes on new-project's command line
                  {"name": "x", "what": "y", "where": "two words"}, {"name": "x", "what": "y", "where": "--public"},
                  {"name": "x", "what": "y", "where": "Laptop"}, {"name": "x", "what": "y", "where": "laptop\n"},
                  {"name": "x", "what": "y", "where": ""}, {"name": "x", "what": "y", "where": 3}):
        assert parse_answer(json.dumps({"project": wrong}), g, [], None, [demo]).project is None, wrong
    # Which machines there are is new-project's to say: it refuses one it doesn't know, and the strip shows that.
    named = parse_answer('{"project": {"name": "fresh", "what": "new", "where": "laptop"}}', g, [], None, [demo])
    assert named.project.where == "laptop"
    assert parse_tip('{"tip": "x", ' + json.dumps(offer)[1:], g, []).project is None  # a tip never makes one


def test_a_folder_that_isnt_a_project_yet_is_never_filed_in(tmp_path):
    from hill_ops.work import Project

    new_project(tmp_path)
    toy = Project("toy", tmp_path / "toy" / "work", None, brief=True, made=False)
    work = '{"work": {"project": "toy", "title": "Dark map", "goal": "The map follows the theme."}}'
    assert parse_answer(work, groups(tmp_path), [], None, [toy]).work is None


def test_claude_hears_it_can_make_projects_and_which_folders_arent_ones_yet(tmp_path):
    from hill_ops.work import Project

    peer = Peer(writer=None, **PEER)
    folder = tmp_path / "toy" / "work"
    folder.mkdir(parents=True)
    toy = Project("toy", folder, None, brief=True, made=False)
    assert "new-project" not in "\n".join(Context().news(peer, [], None, True, [], []))
    new_project(tmp_path)
    context = Context()
    first = "\n".join(context.news(peer, [], None, True, [], [toy]))
    assert "hill-ops can make a project of ~/projects with new-project" in first
    assert "toy, a folder of ~/projects with a work folder, isn't a project yet" in first
    assert "Open work items of toy" not in first
    assert context.news(peer, [], None, False, [], [toy]) == []
    made = Project("toy", folder, tmp_path / "toy", brief=True)
    again = context.news(peer, [], None, False, [], [made])  # it became one: Claude hears its items
    assert "Open work items of toy, which you can file in, as they are now:" in "\n".join(again)


def installed(folder, name="claude-agent-acp"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text("#!/bin/sh\n")
    (folder / name).chmod(0o755)
    return str(folder / name)


@pytest.fixture
def bare(tmp_path, monkeypatch):
    """A launch from a bare PATH, as the phone's mosh is, under a home of
    the test's; no $HILL_CLAUDE_AGENT, and none of the fixed places."""
    monkeypatch.delenv("HILL_CLAUDE_AGENT")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(claude, "AGENT_PLACES", tuple(p for p in claude.AGENT_PLACES if p.startswith("~")))
    return tmp_path / "home"


def test_the_agent_on_the_path_is_run_by_its_name(bare, monkeypatch, tmp_path):
    installed(bare / ".local" / "bin")
    monkeypatch.setenv("PATH", f"{installed(tmp_path / 'bin') and tmp_path / 'bin'}:/usr/bin:/bin")
    assert command() == ["claude-agent-acp"]


def test_from_a_bare_path_the_agent_is_found_where_npm_put_it(bare):
    agent = installed(bare / ".local" / "bin")
    assert command() == [agent]


def test_from_a_bare_path_the_agent_is_found_in_the_newest_node_of_nvm(bare):
    installed(bare / ".nvm" / "versions" / "node" / "v9.11.2" / "bin")
    newest = installed(bare / ".nvm" / "versions" / "node" / "v22.23.5" / "bin")
    installed(bare / ".nvm" / "versions" / "node" / "v23.0.0" / "bin", "node")  # a node without the agent
    assert command() == [newest]


def test_an_agent_found_nowhere_is_named_and_says_how_to_get_it(bare, monkeypatch):
    installed(bare / ".local" / "bin", "claude-agent-acp-old")  # a longer name is not it
    assert command() == ["claude-agent-acp"]
    monkeypatch.setattr(socket, "gethostname", lambda: "homebox.local")
    error = AgentError("Claude needs claude-agent-acp, which can't start")
    error.__cause__ = FileNotFoundError(2, "No such file", "claude-agent-acp")
    assert problem(error) == "Claude needs claude-agent-acp, not found on homebox: npm install -g @agentclientprotocol/claude-agent-acp"


def test_other_problems_keep_the_clients_words(bare, monkeypatch):
    stopped = AgentError("Claude's agent stopped")
    assert problem(stopped) == "Claude's agent stopped"
    monkeypatch.setenv("HILL_CLAUDE_AGENT", "no-such-agent-here")  # one of your own: its name is yours to check
    error = AgentError("Claude needs no-such-agent-here, which can't start")
    error.__cause__ = FileNotFoundError(2, "No such file", "no-such-agent-here")
    assert problem(error) == "Claude needs no-such-agent-here, which can't start"
    assert command() == ["no-such-agent-here"]
