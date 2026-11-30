"""A stand-in for the `claude` command line, in the test bed's palace
sessions (work/052), as tests/fake_agent.py stands in for the strip's ACP
agent. palace runs it in a session's pane as it runs `claude`:

    fake_claude.py --name P/NNN --settings S --plugin-dir D (--session-id ID | --resume ID) [first question]

and learns how it stands only from the hooks in S, which it runs with the
JSON Claude Code 2.1.329 sends (captured from a real `claude -p` on
2026-11-20; background tasks as hill's tests copy them): SessionStart,
UserPromptSubmit, Stop, Notification, SessionEnd.

It turns the mouse on, as `claude` does in its fullscreen mode, so that
hill-ops's relay follows the mouse onto its pane, and reads the keys
itself: a typed line is a question, Escape stops a turn (with no Stop, as
Claude skips it on an interrupt), `/exit` or Ctrl-d ends it (SessionEnd).
A question's first word says what the turn does:

- `busy` holds the turn until Escape;
- `ask` asks a permission (Notification `permission_prompt`), then answers
  once a line is typed;
- `host` answers, its Stop naming a running background shell;
- anything else answers at once.

A UserPromptSubmit hook that answers `{"decision": "block", "reason": R}`
stops the question there, R shown, as Claude does with palace's go.
Lines typed while a turn runs wait for its end, as Claude queues them.

Each answer adds a reply with its `usage` to the transcript, where palace
reads whether the session resumes ($HOME/.claude/projects/<cwd as
-s>/<ID>.jsonl): $FAKE_CLAUDE_TOKENS tokens in the context (default 1000),
and $FAKE_CLAUDE_AGE seconds old (default 0; 3600 or more reads cold).

Everything it gets and does goes to $FAKE_CLAUDE_LOG, one JSON object a
line: {"argv": [...], "pid": N} at the start, {"hook": NAME, "event": {...},
"out": "..."} for each hook, {"line": "..."} for each line typed,
{"key": "escape"} for an Escape and {"end": "..."} at the end.
"""

import datetime as dt
import json
import os
import re
import select
import subprocess
import sys
import termios
import tty
import uuid
from pathlib import Path

VALUED = ("--name", "--settings", "--plugin-dir", "--resume", "--session-id", "--model")
SHELL = {"id": "bo2b9qp7s", "type": "shell", "status": "running", "description": "Sleep", "command": "sleep 25"}
MOUSE_ON, MOUSE_OFF = "\x1b[?1003h\x1b[?1006h", "\x1b[?1003l\x1b[?1006l"
SEQUENCE = re.compile(rb"\x1b\[[0-?]*[ -/]*[@-~]|\x1bO.")
CUT = re.compile(rb"\x1b(\[[0-?]*[ -/]*|O)?$")


def parse(argv):
    flags, rest = {}, []
    i = 0
    while i < len(argv):
        if argv[i] in VALUED and i + 1 < len(argv):
            flags[argv[i]] = argv[i + 1]
            i += 2
        else:
            rest.append(argv[i])
            i += 1
    return flags, (rest[-1] if rest else None)


def log(**row):
    if path := os.environ.get("FAKE_CLAUDE_LOG"):
        with open(path, "a") as f:
            f.write(json.dumps(row) + "\n")


def say(text):
    sys.stdout.write(text.replace("\n", "\r\n") + "\r\n")
    sys.stdout.flush()


class Session:
    def __init__(self, argv):
        self.flags, self.first = parse(argv)
        self.id = self.flags.get("--resume") or self.flags.get("--session-id") or str(uuid.uuid4())
        self.name = self.flags.get("--name", "?")
        self.cwd = os.getcwd()
        base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        self.transcript = base / "projects" / re.sub(r"[^A-Za-z0-9]", "-", self.cwd) / f"{self.id}.jsonl"
        try:
            self.hooks = json.loads(Path(self.flags["--settings"]).read_text()).get("hooks", {})
        except (KeyError, OSError, ValueError):
            self.hooks = {}
        self.prompt_id = None
        self.queue = []
        self.pending = b""

    # -- what palace sees --

    def hook(self, name, **fields):
        """Run NAME's hooks with Claude Code's JSON; the last one's stdout."""
        event = {"session_id": self.id, "transcript_path": str(self.transcript), "cwd": self.cwd}
        if name in ("UserPromptSubmit", "Stop", "SessionEnd") and self.prompt_id:
            event["prompt_id"] = self.prompt_id
        if name in ("UserPromptSubmit", "Stop"):
            event["permission_mode"] = "auto"
        event["hook_event_name"] = name
        event.update(fields)
        out = ""
        for group in self.hooks.get(name, []):
            for hook in group.get("hooks", []):
                if hook.get("type") == "command":
                    done = subprocess.run(hook["command"], shell=True, input=json.dumps(event),
                                          capture_output=True, text=True, timeout=hook.get("timeout", 60))
                    out = done.stdout
        log(hook=name, event=event, out=out)
        return out

    def show(self, state):
        say(f"fake claude {self.name} {self.id[:8]} {state}")

    def write(self, *rows):
        self.transcript.parent.mkdir(parents=True, exist_ok=True)
        with self.transcript.open("a") as f:
            for row in rows:
                f.write(json.dumps(row) + "\n")

    def reply(self, question, answer):
        age = float(os.environ.get("FAKE_CLAUDE_AGE") or 0)
        now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=age)
        stamp = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"
        tokens = int(os.environ.get("FAKE_CLAUDE_TOKENS") or 1000)
        usage = {"input_tokens": 2, "cache_creation_input_tokens": 0, "cache_read_input_tokens": tokens - 2,
                 "output_tokens": 4, "cache_creation": {"ephemeral_1h_input_tokens": 0, "ephemeral_5m_input_tokens": 0}}
        self.write({"type": "user", "timestamp": stamp, "sessionId": self.id, "cwd": self.cwd,
                    "message": {"role": "user", "content": question}},
                   {"type": "assistant", "timestamp": stamp, "sessionId": self.id, "cwd": self.cwd,
                    "message": {"role": "assistant", "content": [{"type": "text", "text": answer}], "usage": usage}})

    # -- keys --

    def key(self):
        """('line', text), ('escape', None) or ('eof', None). An Escape drops
        a line half typed, as Claude's input does."""
        line = b""
        while True:
            if not self.pending:
                data = os.read(0, 4096)
                if not data:
                    return ("eof", None)
                while CUT.search(data) and select.select([0], [], [], 0.05)[0]:
                    data += os.read(0, 4096)  # a sequence cut at the read; alone, ESC is the Escape key
                self.pending = SEQUENCE.sub(b"", data)  # mouse reports, arrows
            data, self.pending = self.pending, b""
            for i, byte in enumerate(data):
                if byte in (0x1b, 0x0d, 0x0a) or (byte == 0x04 and not line):
                    self.pending = data[i + 1:]
                    if byte == 0x1b:
                        return ("escape", None)
                    if byte == 0x04:
                        return ("eof", None)
                    return ("line", line.decode(errors="replace"))
                if byte == 0x7f:
                    line = line[:-1]
                elif byte >= 0x20:
                    line += bytes([byte])

    # -- turns --

    def turn(self, question):
        """One question: False once the session should end."""
        self.prompt_id = str(uuid.uuid4())
        out = self.hook("UserPromptSubmit", prompt=question)
        try:
            decision = json.loads(out) if out.strip() else {}
        except ValueError:
            decision = {}
        if isinstance(decision, dict) and decision.get("decision") == "block":
            say(str(decision.get("reason", "")))
            self.show("idle")
            return True
        word = question.split()[0] if question.split() else ""
        self.show("answering")
        if word == "busy":
            while True:
                got = self.key()
                if got[0] == "eof":
                    return False
                if got[0] == "escape":
                    log(key="escape")
                    say("Interrupted")
                    self.show("idle")
                    return True
                self.queue.append(got[1])
                log(line=got[1])
        if word == "ask":
            self.hook("Notification", message="Claude needs your permission to use Bash",
                      notification_type="permission_prompt")
            self.show("asks")
            got = self.key()
            if got[0] == "eof":
                return False
            if got[0] == "line":
                log(line=got[1])
            else:
                log(key="escape")
                self.show("idle")
                return True
        answer = f"answered: {question[:40]}"
        self.reply(question, answer)
        say(answer)
        self.hook("Stop", stop_hook_active=False, last_assistant_message=answer,
                  background_tasks=[SHELL] if word == "host" else [], session_crons=[])
        self.show("idle")
        return True

    def run(self):
        log(argv=sys.argv[1:], pid=os.getpid())
        sys.stdout.write(MOUSE_ON)
        if "--resume" not in self.flags:
            self.write({"type": "session-owner", "sessionId": self.id})
        self.hook("SessionStart", source="resume" if "--resume" in self.flags else "startup")
        self.show("idle")
        reason = "prompt_input_exit"
        going = self.turn(self.first) if self.first else True
        while going:
            if self.queue:
                going = self.turn(self.queue.pop(0))
                continue
            got = self.key()
            if got[0] == "eof":
                break
            if got[0] == "escape":
                log(key="escape")
                continue
            log(line=got[1])
            if got[1].strip() == "/exit":
                break
            if got[1].strip():
                going = self.turn(got[1])
        self.hook("SessionEnd", reason=reason)
        log(end=reason)
        sys.stdout.write(MOUSE_OFF)
        sys.stdout.flush()


def main():
    saved = None
    try:
        saved = termios.tcgetattr(0)
        tty.setcbreak(0)
        attrs = termios.tcgetattr(0)
        attrs[3] &= ~termios.ECHO
        termios.tcsetattr(0, termios.TCSANOW, attrs)
    except termios.error:
        pass
    try:
        Session(sys.argv[1:]).run()
    finally:
        if saved is not None:
            termios.tcsetattr(0, termios.TCSANOW, saved)


if __name__ == "__main__":
    main()
