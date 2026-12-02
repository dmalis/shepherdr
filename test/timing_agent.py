"""A stand-in coding agent for the timing harness (test/timing.py): run in a throwaway core's terminal under an agent's
name (`claude`), it writes down when each thing reached it, and does what the harness asks from inside that terminal.
It never calls a model.

    timing_agent.py <log dir> [the agent's own argv...]

- `--version` anywhere, or a first word that is a subcommand (`plugin list`): prints a version and ends (shepherdr-task's
  looks at an agent).
- It reports its status to herdr-core as Claude Code does (OSC 7501, app claude-code): idle once started, working
  while a turn runs, done after it. Shepherdr's news goes only to an agent at rest, so a stand-in that said nothing
  would never get any.
- At start: one line {"ev": "start", "at", "term", "argv"}: a brief comes as the last word of the argv, and starts a
  turn as a real agent's does.
- Each line typed into its terminal: {"ev": "input", "at", "term", "text"}: one agent turn.
- A lone Escape typed into its terminal (the person's Stop, `hc interrupt`): {"ev": "interrupt", "at", "term"}, its status
  idle, no message and no turn (a real agent drops its turn).
- Asks, one JSON line each, in <log dir>/do/<its terminal id> (looked at every 10 ms):
  {"run": [argv...], "id": "<the harness's>"}   runs it here, as this agent would (its terminal's environment):
                                                {"ev": "ran", "id", "at" (its end), "began", "code", "out", "err"}
  {"show": "<text>", "blocked": "<kind>"}      puts text on its screen (a prompt) and reports blocked, {"ev": "shown"}
  {"done": true, "say": "<words>"}             ends a turn held at its start, its answer the words (in its session
                                                log, below), {"ev": "done"}
  {"exit": 0}                                  ends, {"ev": "exit"}
- While <log dir>/hold exists, an agent that starts with a brief stays working on it until a "done" ask (a reviewer
  at its review).
Its log: <log dir>/<its terminal id>.jsonl, a line per event, appended whole.

With CLAUDE_CONFIG_DIR set, it also keeps a session log there as Claude Code does, so Shepherdr reads it as it reads
a real one (sessions.session_of, review_log.first_answer): <dir>/sessions/<pid>.json names its session, and
<dir>/projects/<its folder, as Claude Code names it>/<session>.jsonl has a user row for its brief and for each message
typed in, and an assistant row (stop_reason end_turn) for each answer it gives. The rig points it at a folder of its
own, never the account's ~/.claude."""
import datetime
import json
import os
import re
import select
import subprocess
import sys
import termios
import threading
import time
import uuid

TURN_S = 0.05   # how long a stand-in turn works before it is done
PASTE_IN, PASTE_OUT = b"\x1b[200~", b"\x1b[201~"


def message(typed):
    """The first whole message in what was typed (bytes) -> (its text, what is left), or (None, typed): a message ends
    at an Enter that is not inside a bracketed paste."""
    pos = 0
    while True:
        enter = typed.find(b"\r", pos)
        if enter < 0:
            return None, typed
        if typed.rfind(PASTE_IN, 0, enter) > typed.rfind(PASTE_OUT, 0, enter):   # a line break inside a paste
            pos = enter + 1
            continue
        text = typed[:enter].replace(PASTE_IN, b"").replace(PASTE_OUT, b"").decode(errors="replace")
        return text.replace("\r", "\n").strip(), typed[enter + 1:]


class Session:
    """Its Claude Code session log, when CLAUDE_CONFIG_DIR names a folder (else it keeps none)."""

    def __init__(self, in_terminal=True):
        self.path, self.n = None, 0
        home = os.environ.get("CLAUDE_CONFIG_DIR")
        if not home or not in_terminal:
            return
        self.sid, self.cwd = str(uuid.uuid4()), os.getcwd()
        os.makedirs(os.path.join(home, "sessions"), exist_ok=True)
        with open(os.path.join(home, "sessions", f"{os.getpid()}.json"), "w") as f:
            json.dump({"pid": os.getpid(), "sessionId": self.sid, "cwd": self.cwd}, f)
        folder = os.path.join(home, "projects", re.sub(r"[^A-Za-z0-9]", "-", self.cwd))
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, f"{self.sid}.jsonl")

    def row(self, kind, message):
        if not self.path:
            return
        d = {"type": kind, "message": message, "sessionId": self.sid, "cwd": self.cwd, "uuid": str(uuid.uuid4()),
             "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()}
        with open(self.path, "a") as f:
            f.write(json.dumps(d) + "\n")

    def user(self, text):
        self.row("user", {"role": "user", "content": text})

    def answer(self, text):
        self.n += 1
        self.row("assistant", {"id": f"msg_{self.sid[:8]}_{self.n}", "role": "assistant", "stop_reason": "end_turn",
                               "content": [{"type": "text", "text": text}]})


def status(state, **more):
    fields = ":".join(f"{k}={v}" for k, v in {"state": state, "app": "claude-code", **more}.items())
    sys.stdout.write(f"\x1b]7501;{fields}\x07")
    sys.stdout.flush()


def main():
    log_dir, argv = sys.argv[1], sys.argv[2:]
    if "--version" in argv or "-v" in argv or (argv and argv[0] in ("plugin", "mcp", "config", "doctor", "update")):
        print("2.1.0 (Claude Code)")
        return 0
    term = os.environ.get("HC_TERMINAL_ID") or f"pid{os.getpid()}"
    # its program's name is the agent's, as Claude Code's is: Shepherdr types news only into a terminal whose agent is
    # in front (agents.front: a program named otherwise, python3 here, is another program in front)
    try:
        with open("/proc/self/comm", "w") as f:
            f.write("claude")
    except OSError:
        pass
    os.makedirs(os.path.join(log_dir, "do"), exist_ok=True)
    out_path = os.path.join(log_dir, f"{term}.jsonl")
    lock = threading.Lock()

    def note(**ev):
        ev = {"at": time.time() * 1000, "term": term, **ev}
        with lock, open(out_path, "a") as f:
            f.write(json.dumps(ev) + "\n")

    def turn():
        status("working")
        time.sleep(TURN_S)
        status("done")

    # its input line is empty at rest, as Claude Code's box is: the terminal echoes nothing and hands over every byte
    # at once (no line editing, which cuts a line at 4096 bytes). Shepherdr holds news while an agent's input line
    # holds words (news.typing).
    try:
        mode = termios.tcgetattr(sys.stdin)
        mode[0] &= ~termios.ICRNL               # Enter stays \r, a pasted line break \n
        mode[3] &= ~(termios.ECHO | termios.ICANON)
        mode[6][termios.VMIN], mode[6][termios.VTIME] = 1, 0
        termios.tcsetattr(sys.stdin, termios.TCSANOW, mode)
    except (OSError, termios.error):   # stdin not a terminal
        pass
    note(ev="start", argv=argv)
    session = Session(in_terminal=bool(os.environ.get("HC_TERMINAL_ID")))   # a look from outside keeps none
    if argv:
        session.user(argv[-1])
    sys.stdout.write("\x1b[?2004h> ")   # bracketed paste on, as Claude Code asks for it
    if argv and os.path.exists(os.path.join(log_dir, "hold")):
        status("working")
    else:
        turn() if argv else status("idle")

    def run(ask):
        began = time.time() * 1000
        r = subprocess.run(ask["run"], capture_output=True, text=True)
        note(ev="ran", id=ask.get("id"), began=began, code=r.returncode, out=r.stdout[-4000:], err=r.stderr[-2000:])

    do_path, seen = os.path.join(log_dir, "do", term), 0
    typed, fd = b"", sys.stdin.fileno()
    while True:
        if select.select([fd], [], [], 0.01)[0]:
            got = os.read(fd, 65536)
            if not got:
                return 0
            if got == b"\x1b":    # a lone Escape: the person's Stop (hc interrupt), as Claude Code takes it, a turn dropped
                note(ev="interrupt")
                status("idle")
                continue
            typed += got
        # one message is what comes before an Enter (\r) outside a paste: hc send pastes it (bracketed), then Enter
        while True:
            msg, typed = message(typed)
            if msg is None:
                break
            note(ev="input", text=msg)
            session.user(msg)
            sys.stdout.write("\r\n> ")
            turn()
        try:
            with open(do_path) as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        for raw in lines[seen:]:
            ask = json.loads(raw)
            if "run" in ask:
                threading.Thread(target=run, args=(ask,), daemon=True).start()
            elif "show" in ask:
                sys.stdout.write("\x1b[2J\x1b[H" + ask["show"])
                status("blocked", kind=ask.get("blocked") or "permission", msg="trust this folder")
                note(ev="shown")
            elif "done" in ask:
                if ask.get("say"):
                    session.answer(ask["say"])
                status("done")
                note(ev="done")
            elif "exit" in ask:
                note(ev="exit")
                return ask["exit"]
        seen = len(lines)


if __name__ == "__main__":
    sys.exit(main())
