"""A reviewer's own answer, read from its own session log (dmalis/shepherdr#4, docs/specs/reviewer-owns-verdict.md).

The round's findings are the reviewer's words, never its worker's retelling: the answer to the prompt Herdr launched it
with (its first turn), from the log of exactly that launch. Local files only: nothing here contacts a provider,
types into the reviewer or answers its screens (docs/agents-and-terms.md, "Transcript, context and token estimates").

A turn counts only by the log's own word that it ended: Codex's task_complete (without an error) for that turn, or
Claude Code's assistant message whose stop_reason is end_turn and that has words of its own, read across all its rows
(one message id: Claude Code may log its thinking and its text as separate rows, each marked end_turn). Anything else
(cut off, an API error, thinking only, still writing) is no answer.
"""

import json
import re

from .agents import said

TEXT_MAX = 8000  # what a record keeps of it (kept(): its head and its end); its verdict is read from all of it


def kept(words):
    """What a record keeps of an answer: all of it up to TEXT_MAX, else its start and its end (where its verdict is)."""
    words = str(words or "")
    if len(words) <= TEXT_MAX:
        return words
    tail = 2000
    return words[:TEXT_MAX - tail] + "\n\n(… cut: the whole answer is in its log …)\n\n" + words[-tail:]


REPORT_MAX = 2000  # what a round a worker records itself (`reviewed --report`) keeps of its words


def report_kept(words):
    """What a worker's own round (`reviewed --report`) keeps: its lines, each with its spaces tidied and blank ones
    dropped, so its risk and verdict lines, last, read as written (dmalis/shepherdr#739). Flattened to one line, as
    rounds were before, a verdict in it could never be read. Past REPORT_MAX its start is cut, never its last two
    lines (the risk and verdict lines), unless those alone are longer."""
    lines = [" ".join(x.split()) for x in str(words or "").splitlines()]
    text = "\n".join(x for x in lines if x)
    if len(text) <= REPORT_MAX:
        return text
    end = "\n".join(text.split("\n")[-2:])
    if len(end) >= REPORT_MAX - 2:
        return text[-REPORT_MAX:]
    return text[:REPORT_MAX - len(end) - 2] + "…\n" + end
# The verdict line the prompt asks for, last in the reviewer's answer. Only these words count; code never judges
# the findings themselves, it reads the reviewer's own decision. dmalis/shepherdr#1069: "couldn't run" is a reviewer
# that read nothing (its sandbox failed to start, say): no verdict on the change, and no round (review_records.collect).
VERDICT = re.compile(r"^[\s*_`>#-]*verdict\s*[:：]\s*[*_`]*\s*(?:(must[\s-]*fix|nothing[\s-]+to[\s-]+fix)\b[\s*_`.!]*"
                     r"|(could(?:n['’]?t|\s+not)[\s-]+run)\b[\s*_`.!]*(?:[-—–:,(]\s*(.*?))?[\s*_`.!]*)$", re.I)


def _rows(path):
    try:
        with open(path, errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    yield d
    except OSError:
        return


def _user_words(d):
    """A user message's words (Claude Code's user entry, Codex's user message item), else None. Tool results and
    meta entries are none."""
    p = d.get("payload") or {}
    if d.get("type") == "response_item" and p.get("role") == "user":
        return "\n".join(str(x.get("text") or "") for x in p.get("content") or [] if isinstance(x, dict))
    if d.get("type") == "user" and not d.get("isSidechain") and not d.get("isMeta"):
        c = (d.get("message") or {}).get("content")
        if isinstance(c, str):
            return c
        if isinstance(c, list) and not any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c):
            return "\n".join(str(x.get("text") or "") for x in c if isinstance(x, dict) and x.get("type") == "text")
    return None


def injected(words):
    """A user item the CLI itself adds, never someone's message: Codex's <environment_context> and its "# AGENTS.md
    instructions for <folder>" (Codex 0.172 logs it as a user message before the prompt), a hook's or task's notice."""
    w = str(words or "").lstrip()
    return w.startswith("<") or w.startswith("# AGENTS.md instructions for ")


def _typed(words):
    """Someone's own message (the launch prompt, or a next turn)."""
    return bool(words and words.strip()) and not injected(words)


def first_answer(path, launch, resumed=False):
    """(words, None) of the reviewer's first turn in its log: its last message of the turn that answered the launch
    prompt; resumed (dmalis/shepherdr#1149: a later round that continued its reviewer's session): that turn is the one
    whose message names the launch id, after the earlier rounds' turns in the same log. (None, why) when there is none: "not this launch" (its first message doesn't name the launch id), "cut off"
    (its turn was aborted), "an error" (an error ended it), "no words" (it ended with nothing to say), "no answer yet"
    (no end of that turn in the log, or a later turn began before one)."""
    named = re.compile(rf"(?<![\w-]){re.escape(launch)}(?![\w-])")
    started, texts, last_id = False, [], None
    # Claude Code: the id of the message marked end_turn. Its rows (Claude Code 2.1.333 logs each block of a message
    # as a row of its own, every one already marked end_turn: its thinking, then its text) are all read, up to the
    # next message or the log's end, before its words are its answer: a thinking-only one has none.
    ended = None

    def answer():
        if texts and last_id == ended:
            return "\n".join(texts).strip(), None
        return None, "no words"

    for d in _rows(path):
        p = d.get("payload") or {}
        words = _user_words(d)
        if not started:
            if _typed(words):
                if named.search(words):
                    started = True
                elif not resumed:
                    return None, "not this launch"
            continue
        typed = _typed(words) and not (d.get("type") == "response_item" and named.search(words))
        if ended and (typed or (d.get("type") == "assistant" and not d.get("isSidechain")
                                and (d.get("message") or {}).get("id") != ended)):
            return answer()   # its last message is whole: someone typed after it, or another message began
        if typed:
            return None, "no answer yet"  # someone typed to it before its first turn ended: never the record
        if d.get("type") == "event_msg":
            if p.get("type") == "turn_aborted":
                return None, "cut off"
            if p.get("type") == "task_complete":
                if isinstance(p.get("error"), dict):
                    return None, "an error"
                got = str(p.get("last_agent_message") or "").strip() or "\n".join(texts).strip()
                return (got, None) if got else (None, "no words")
            continue
        if d.get("type") == "assistant" and not d.get("isSidechain") and d.get("isApiErrorMessage"):
            return None, "an error"
        text = said(d)
        if text is None:
            continue
        msg = (d.get("message") or {}) if d.get("type") == "assistant" else {}
        mid = msg.get("id")
        if text:
            if mid and mid == last_id:
                texts.append(text)
            else:
                texts, last_id = [text], mid
        if msg.get("stop_reason") == "end_turn" and not ended:
            if not mid:   # no message id: no rows of its own to read (as before)
                return None, "no words"
            ended = mid   # answer() takes only this message's words, never an earlier one's
    if resumed and not started:
        return None, "not this launch"
    return answer() if ended else (None, "no answer yet")


def last_words(path):
    """dmalis/shepherdr#775: the last words a reviewer's log holds (its own text, or the error that ended its turn), for
    an empty end's record when its screen can't be read; "" when there are none. Only reads the log."""
    out = ""
    for d in _rows(path):
        p = d.get("payload") or {}
        got = None
        if d.get("type") == "event_msg":
            err = p.get("error") if isinstance(p.get("error"), dict) else None
            got = (err or {}).get("message") or (p.get("message") if p.get("type") in ("error", "stream_error") else None)
        elif d.get("type") == "response_item" and p.get("role") == "assistant":
            got = "\n".join(str(x.get("text") or "") for x in p.get("content") or [] if isinstance(x, dict))
        elif d.get("type") == "assistant" and not d.get("isSidechain"):
            c = (d.get("message") or {}).get("content")
            # Claude Code's API error entry (said() leaves it out): its text is the error
            got = ("\n".join(str(x.get("text") or "") for x in c if isinstance(x, dict)) if d.get("isApiErrorMessage")
                   and isinstance(c, list) else said(d))
        if isinstance(got, str) and got.strip():
            out = got
    return out


# dmalis/shepherdr#266: the risk line the prompt asks for just before the verdict: whether merging this change with no
# person looking could do harm. Its reason after a dash, colon or comma. Code reads the reviewer's word, never judges.
RISK = re.compile(r"^[\s*_`>#-]*risky[\s-]+change\s*[:：]\s*[*_`]*\s*(yes|no)\b[*_`]*\s*(?:[-—–:,(]\s*)?(.*?)[\s*_`)]*$", re.I)


def risk(words):
    """{"risky": True, "why": "…"} or {"risky": False} from the line right above the answer's verdict line (its last),
    as the prompt asks; else None: no such line there, or no verdict line (so a finding that quotes the format, with
    the real line forgotten, never counts as a no). Read from the whole answer, never the kept cut."""
    lines = [x for x in str(words or "").splitlines() if x.strip()]
    m = RISK.match(lines[-2]) if len(lines) >= 2 and VERDICT.match(lines[-1]) else None
    if not m:
        return None
    if m.group(1).lower() == "no":
        # a plain no only: "no idea whether…" or a no with doubts after it is no decision, which holds as none given
        return {"risky": False} if not m.group(2).strip(" .!") else None
    return {"risky": True, "why": " ".join(m.group(2).split())[:300]}


def verdict(words):
    """"must_fix", "clear" or "couldnt_run" from the answer's last non-empty line, else None (no verdict line)."""
    lines = [x for x in str(words or "").splitlines() if x.strip()]
    m = VERDICT.match(lines[-1]) if lines else None
    if not m:
        return None
    if m.group(2):
        return "couldnt_run"
    return "must_fix" if m.group(1).lower().startswith("must") else "clear"


def couldnt_run_why(words):
    """Why a reviewer couldn't run, in its own words after its verdict (dash, colon or comma), else ""."""
    lines = [x for x in str(words or "").splitlines() if x.strip()]
    m = VERDICT.match(lines[-1]) if lines else None
    return " ".join((m.group(3) or "").split())[:300] if m and m.group(2) else ""
