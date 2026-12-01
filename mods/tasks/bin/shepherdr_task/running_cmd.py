"""A command its worker runs is work (dmalis/shepherdr#756, "The signals the person reads are true").

A test run or a build can take longer than the quiet limit (news.QUIET_MS) with nothing in the agent's log or
status: its terminal still runs that command, so the task is at work, "Running <command> since <time>", not a
stall. Past the command's own limit (CMD_MAX_MS, as a background job's, agents.BG_MAX_MS) it is a stall, with that
cause.

Read from the process tree only: hc's `foreground.pid` (the agent's process) and one `ps`, as agents.codex_working()
does. Nothing reads or drives the agent's own screen. A command is a shell the agent started to run one (Claude
Code's Bash tool and Codex both run commands as `<shell> -c <command>`), later than the agent's own start: its tool
servers start with it and are no command (#946). Under Codex's code-mode host, its commands count the same.
"""
import os
import re
import shlex

from .base import SHELLS, now, run
from .agents import BG_MAX_MS, CODEX_HOST, CODEX_STARTUP_S, _ps_started, detail

CMD_MAX_MS = BG_MAX_MS
WORDS = 80  # a command's words, as the task's row shows them


def command_of(args):
    """The command a shell runs (`zsh -c ... && eval '<cmd>' ...`, `bash -lc <cmd>`), in one line; None when args
    are no shell running a command. args as ps prints them: the words joined by spaces, unquoted."""
    words = args.split(" ")
    if len(words) < 3 or os.path.basename(words[0]).lstrip("-") not in SHELLS:
        return None
    flag = next((i for i, a in enumerate(words[1:3], 1) if a.startswith("-") and "c" in a[1:]), None)
    if flag is None:
        return None
    cmd = " ".join(words[flag + 1:])
    # Claude Code's Bash tool: its shell snapshot first, then the command itself as eval's one quoted word
    at = cmd.rfind(" eval ")
    if at >= 0:
        try:
            cmd = shlex.split(cmd[at + 6:])[0]
        except (ValueError, IndexError):
            pass
    return label(cmd)


def label(cmd):
    """A command's safe words for the row and the Assistant: its program and the plain words after it, stopping at
    the first that could carry a secret (an `X=...` setting, a quoted or spaced word, a long run of letters and
    digits like a key or token) or at the shell's next step (|, ;, &&). Its first step that isn't a `cd`, and leading
    settings (`API_KEY=... bun test`) dropped. A command's arguments never leave the machine whole."""
    try:
        words = shlex.split(cmd)
    except ValueError:
        words = cmd.split()
    steps, step = [], []
    for w in words + [";"]:
        if w in STEPS:
            if step:
                steps.append(step)
            step = []
        else:
            step.append(w)
    words = next((s for s in steps if s[0] != "cd"), steps[0] if steps else [])
    while words and "=" in words[0] and not words[0].startswith("-"):
        words.pop(0)  # FOO=bar before the program
    out = []
    for w in words[:LABEL_WORDS]:
        if not SAFE_WORD.fullmatch(w) or "=" in w or _keylike(w):
            break
        out.append(w)
    text = " ".join(out)
    return (text[:WORDS - 1] + "…" if len(text) > WORDS else text) or None


LABEL_WORDS = 6
STEPS = {"&&", "||", ";", "|", "&"}
SAFE_WORD = re.compile(r"[A-Za-z0-9._/:@+,~-]+")


def _keylike(w):
    """a word that could be a key or token: 20 or more characters with letters and digits, no path in it"""
    return len(w) >= 20 and "/" not in w and any(c.isdigit() for c in w) and any(c.isalpha() for c in w)


def running(live):
    """The oldest command its agents run now: {"cmd", "since" (ms), "address"}, or None."""
    found = []
    for k in live:
        fg = k.get("foreground") or {}
        if not fg.get("pid") and k.get("address"):
            fg = detail(k).get("foreground") or {}
        if fg.get("pid"):
            found += _commands(str(fg["pid"]), k.get("address"))
    return min(found, key=lambda x: x["since"]) if found else None


def _commands(root, address):
    out = run(["ps", "-axo", "pid=,ppid=,lstart=,args="], env=dict(os.environ, LC_ALL="C", LANG="C")).stdout or ""
    children, started = {}, {}
    for line in out.splitlines():
        parts = line.split(None, 7)  # pid, ppid, the five words of lstart, args
        if len(parts) >= 7 and parts[1].isdigit():
            started[parts[0]] = _ps_started(" ".join(parts[2:7]))
            children.setdefault(parts[1], []).append((parts[0], parts[7] if len(parts) > 7 else ""))
    born, me = started.get(root), str(os.getpid())
    todo, seen, found = [root], set(), []
    while todo:
        for pid, args in children.get(todo.pop(), []):
            if pid in seen or pid == me:
                continue
            seen.add(pid)
            if CODEX_HOST in args:
                todo.append(pid)
                continue
            at = started.get(pid)
            if at is None or (born is not None and at - born <= CODEX_STARTUP_S):
                continue  # started with the agent: a tool server (and all under it)
            cmd = command_of(args)
            if cmd and "shepherdr-task" not in cmd:
                found.append({"cmd": cmd, "since": int(at * 1000), "address": address})
    return found


def stall(found):
    """(mark, words) once a command runs past its limit, else None (it is work)."""
    gone = now() - found["since"]
    if gone < CMD_MAX_MS:
        return None
    return f"command:{found['since']}", f"is running `{found['cmd']}` for {gone // 60000} min, past its limit of {CMD_MAX_MS // 3600_000} h"
