"""Receipts (task "Delivered once the agent acts", VISION promise 2): what shepherdr-task types into an agent's terminal
turns Delivered once that agent's own session log shows it took it in, and acted after it.

A task's brief (task_conversation.typed) and an answer typed into its worker (ask_outbox.answers_typed) were kept typed
(Not yet confirmed) for good: the only evidence anything looked for was cited (a worker's `wait-for` returning the
answer), and a worker that got the answer as a message, or simply started on its brief, never cites it. The app's own
sends get their receipt from box-watch (service/box-watch.ts); this is the same receipt for shepherdr-task's.

Interface:
  receipt_pass(report)       the tick's pass: each mark still typed (outbox.typed_open, the last day) whose terminal is
                             live is checked against that terminal's session log (its shepherdr.resume label); taken
                             through outbox.confirm on in-log evidence when the log has a message to the agent holding
                             its words (`logged_as`) and anything the agent did after it (a call, words, a thought).
  took(lines, words)         the rule, pure: the parsed log lines hold a message with these words, acted on after.

Turned down: confirming on the agent's turn alone (a later turn proves nothing of this message: evidence.py), and
reading a log only while someone's page shows it (the app's readers do that; this pass needs no page).
A mark no log confirms stays Not yet confirmed; past its limit the page says since when, and "cause unknown"
(web/shared/marks.ts lateOf)."""
import json
import os

from . import durable, outbox
from .agents import from_person, log_lines, said
from .base import hc_json, now

KEEP_MS = 24 * 3600_000   # a mark typed longer ago than this isn't looked at again
TAIL = 4 * 1024 * 1024    # how much of a log's end is read for one (an answer is recent)
HEAD = 2 * 1024 * 1024    # and of its start (a brief is its session's first message)
# what an agent did in its log: Claude Code's assistant lines, Codex's response items and its own events
_CODEX_ACTS = {"function_call", "custom_tool_call", "local_shell_call", "web_search_call", "reasoning"}


def _flat(text):
    return " ".join(str(text or "").split())


def words_of(text, n=200):
    """The words a message is known by in its recipient's log: its first n characters, whitespace aside."""
    return _flat(text)[:n]


def _to_agent(d):
    """A message to the agent on this log line, as its words, else None: someone writing (agents.from_person), or one
    Claude Code took in mid-turn (its queued_command)."""
    a = d.get("attachment") if d.get("type") == "attachment" else None
    # (a job's end the agent read mid-turn comes the same way: no message to it)
    if isinstance(a, dict) and a.get("type") == "queued_command" and a.get("commandMode") != "task-notification":
        return str(a.get("prompt") or "")
    return from_person(d)


def _acted(d):
    """The agent did something on this line: words, a call or a thought of its own."""
    # its words or calls (agents.said: Claude Code's own lines, Codex's own message; a call-only line has no words)
    if said(d) is not None:
        return True
    p = d.get("payload") or {}
    if d.get("type") == "response_item":
        return p.get("type") in _CODEX_ACTS
    return d.get("type") == "event_msg" and p.get("type") in ("agent_message", "agent_reasoning")


def took(lines, words):
    """Whether these parsed log lines hold a message to the agent with `words` in it (whitespace aside), and anything
    the agent did after it. The newest such message counts."""
    want = _flat(words)
    if not want:
        return False
    for i in range(len(lines) - 1, -1, -1):
        text = _to_agent(lines[i])
        if text is not None and want in _flat(text):
            return any(_acted(d) for d in lines[i + 1:])
    return False


def _parsed(raw):
    out = []
    for x in raw:
        try:
            d = json.loads(x)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def _head(log, size=HEAD):
    try:
        with open(log, "rb") as f:
            lines = f.read(size).decode("utf-8", "replace").split("\n")
    except OSError:
        return []
    return lines[:-1] if len(lines) > 1 else lines


def log_of(address):
    """A live terminal's session log (its shepherdr.resume label), else None."""
    k = hc_json("get", address)
    if not k or k.get("state") != "live":
        return None
    try:
        return json.loads(((k.get("labels") or {}).get("shepherdr.resume")) or "{}").get("log") or None
    except (ValueError, AttributeError):
        return None


_looked = {}   # (log, words) -> the log's size when it last didn't show them: read again only once it grew


def in_log(log, words):
    """Its log shows a message with these words, acted on after: read from its end, else from its start."""
    try:
        size = os.path.getsize(log) if log else None
    except OSError:
        size = None
    if size is None or _looked.get((log, words)) == size:
        return False
    if took(_parsed(log_lines(log, TAIL)), words) or (size > TAIL and took(_parsed(_head(log)), words)):
        _looked.pop((log, words), None)
        return True
    if len(_looked) > 2000:
        _looked.clear()
    _looked[(log, words)] = size
    return False


def receipt_pass(report, storage=None, log_for=log_of):
    """The tick's pass (module doc). The store switched off: nothing."""
    if not outbox.on():
        return
    logs, taken = {}, []
    for mid, to, ev in outbox.typed_open(now() - KEEP_MS, storage):
        where = ev["to"]
        if where not in logs:
            logs[where] = log_for(where)
        if not in_log(logs[where], ev["logged_as"]):
            continue
        seen = {"log": {"session": None, "file": None, "size": 0, "from": 0, "whole": False, "holds": True},
                "rested": False, "cited": False}
        try:
            outbox.confirm(mid, to, seen, storage=storage)
            taken.append(mid)
        except (outbox.Refused, durable.NotSaved):
            continue
    if taken:
        report.setdefault("delivered", []).extend(taken)
