"""The stand-in for the `claude` command line (fake_claude.py) sends what
Claude Code sends palace's hooks, so the bed's palace sessions stand as
real ones do (work/052). No tmux: it runs in a pty, as in a pane."""

import json
import os
import re
import sys
import uuid
from pathlib import Path

from bed import Terminal, until

HERE = Path(__file__).resolve().parent

REAL = {
    # The keys of each hook's JSON from Claude Code 2.1.329, captured from a real `claude -p` on
    # 2026-11-20 (work/052's Notes); Stop's `effort` left out, which palace doesn't read.
    "SessionStart": {"session_id", "transcript_path", "cwd", "hook_event_name", "source"},
    "UserPromptSubmit": {"session_id", "transcript_path", "cwd", "prompt_id", "permission_mode", "hook_event_name", "prompt"},
    "Stop": {"session_id", "transcript_path", "cwd", "prompt_id", "permission_mode", "hook_event_name",
             "stop_hook_active", "last_assistant_message", "background_tasks", "session_crons"},
    "SessionEnd": {"session_id", "transcript_path", "cwd", "prompt_id", "hook_event_name", "reason"},
}
# A made-up session id, in the shape Claude gives one. Spelled as a number: a UUID written
# out reads as a real session's to the public tree's check (tests/test_public_tree.py).
ID = str(uuid.UUID(int=0x0D6C2A52111142228333444455556666))


def start(tmp_path, monkeypatch, *args, hook="cat >> {events}"):
    events = tmp_path / "events.jsonl"
    settings = tmp_path / "settings.json"
    command = hook.replace("{events}", str(events)) + "; echo >> " + str(events)
    settings.write_text(json.dumps({"hooks": {name: [{"hooks": [{"type": "command", "command": command}]}]
                                              for name in ("SessionStart", "UserPromptSubmit", "Stop", "Notification", "SessionEnd")}}))
    cwd = tmp_path / "item"
    cwd.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_", "CLAUDE"))}
    env.update(HOME=str(tmp_path), FAKE_CLAUDE_LOG=str(tmp_path / "log.jsonl"))
    monkeypatch.chdir(cwd)
    terminal = Terminal([sys.executable, str(HERE / "fake_claude.py"), "--name", "garden/002", "--settings", str(settings),
                         "--plugin-dir", "/nowhere", *args], env, 80, 24)

    def seen():
        return [json.loads(line) for line in events.read_text().splitlines() if line.strip()] if events.exists() else []

    return terminal, seen, cwd


def screen(terminal):
    return terminal.output.decode(errors="replace")


def test_a_session_sends_the_hooks_claude_sends_and_keeps_a_transcript_palace_resumes(tmp_path, monkeypatch):
    terminal, seen, cwd = start(tmp_path, monkeypatch, "--session-id", ID, "first question")
    until(lambda: [e["hook_event_name"] for e in seen()] == ["SessionStart", "UserPromptSubmit", "Stop"], "the first turn")
    assert "\x1b[?1003h" in screen(terminal)  # the mouse on, as fullscreen claude has it
    os.write(terminal.fd, b"\x1b[<35;10;5Msecond\r")  # a mouse report before the line: not part of it
    until(lambda: len(seen()) == 5, "the second turn")
    os.write(terminal.fd, b"/exit\r")
    assert terminal.wait() == 0
    events = seen()
    assert [e["hook_event_name"] for e in events] == ["SessionStart", "UserPromptSubmit", "Stop", "UserPromptSubmit", "Stop", "SessionEnd"]
    for event in events:
        assert set(event) == REAL[event["hook_event_name"]], event["hook_event_name"]
        assert event["session_id"] == ID
    assert events[0]["source"] == "startup" and events[-1]["reason"] == "prompt_input_exit"
    assert [e["prompt"] for e in events if "prompt" in e] == ["first question", "second"]
    assert events[2]["background_tasks"] == [] and events[2]["session_crons"] == []
    transcript = Path(events[0]["transcript_path"])
    assert transcript == tmp_path / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd.resolve())) / f"{ID}.jsonl"  # palace's transcript()
    replies = [json.loads(line) for line in transcript.read_text().splitlines() if '"usage"' in line]
    assert len(replies) == 2 and replies[-1]["message"]["usage"]["cache_read_input_tokens"] == 998


def test_busy_holds_the_turn_until_escape_with_no_stop_and_queues_lines(tmp_path, monkeypatch):
    terminal, seen, _ = start(tmp_path, monkeypatch, "--resume", ID)
    until(lambda: seen(), "the start")
    assert seen()[0]["source"] == "resume"
    os.write(terminal.fd, b"busy for a while\r")
    until(lambda: "answering" in screen(terminal), "the turn")
    os.write(terminal.fd, b"queued\r")
    os.write(terminal.fd, b"\x1b")
    until(lambda: "Interrupted" in screen(terminal), "the interrupt")
    until(lambda: [e.get("prompt") for e in seen() if e["hook_event_name"] == "UserPromptSubmit"] == ["busy for a while", "queued"],
          "the queued line asked once the turn stopped")
    until(lambda: [e["hook_event_name"] for e in seen()][-1] == "Stop", "its answer")
    assert [e["hook_event_name"] for e in seen()] == ["SessionStart", "UserPromptSubmit", "UserPromptSubmit", "Stop"]  # no Stop for the busy one
    os.write(terminal.fd, b"\x04")
    assert terminal.wait() == 0
    assert seen()[-1]["hook_event_name"] == "SessionEnd"


def test_ask_notifies_a_permission_and_host_names_a_running_shell(tmp_path, monkeypatch):
    terminal, seen, _ = start(tmp_path, monkeypatch, "--session-id", ID)
    until(lambda: seen(), "the start")
    os.write(terminal.fd, b"ask me\r")
    until(lambda: seen()[-1]["hook_event_name"] == "Notification", "the permission asked")
    assert seen()[-1]["notification_type"] == "permission_prompt"
    os.write(terminal.fd, b"yes\r")
    until(lambda: seen()[-1]["hook_event_name"] == "Stop", "the answer")
    os.write(terminal.fd, b"host a shell\r")
    until(lambda: len([e for e in seen() if e["hook_event_name"] == "Stop"]) == 2, "the second answer")
    assert [t["status"] for t in seen()[-1]["background_tasks"]] == ["running"]
    os.write(terminal.fd, b"/exit\r")
    assert terminal.wait() == 0


def test_a_blocked_question_is_shown_and_never_answered(tmp_path, monkeypatch):
    block = "cat >> {events}; echo >> {events}; echo '{\"decision\": \"block\", \"reason\": \"Go given.\"}'"
    terminal, seen, _ = start(tmp_path, monkeypatch, "--session-id", ID, "go", hook=block)
    until(lambda: "Go given." in screen(terminal), "the reason shown")
    assert [e["hook_event_name"] for e in seen()] == ["SessionStart", "UserPromptSubmit"]
    os.write(terminal.fd, b"/exit\r")
    assert terminal.wait() == 0
