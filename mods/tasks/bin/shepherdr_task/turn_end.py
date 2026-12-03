"""How an agent's last turn ended, read from its own session log (docs/specs/layers/6-agent-state.md, "Part 6c, as
built"): the harness port's "ended or could not work", and only a finished turn's last message as its result. One
rule over both logs (Claude Code's transcript, Codex's rollout), by the rows each writes; the table is
test/turn-end-cases.json. Local files only: nothing here types into an agent or answers its screens.

turn_end(rows) -> End(how, result, cause):
- ended: its turn finished with words of its own; result is that turn's last message, never its progress prose
  (#830: 5 of 305), read across the rows Claude Code logs one message in (a hook's final message that is only a
  thinking block has its text in the next row of the same message).
- could not work: it ended, but did no work it could stand behind: an error with or without a message (a provider
  refusal, a model not supported), an ending with no words, or every command it ran failed (a reviewer whose
  commands all failed and still gave a normal answer, #830: 10 transcripts); result keeps any words it gave.
- interrupted: its turn was aborted (Codex's turn_aborted).
- asks: it waits on a question in its own tool (Codex's request_user_input, no answer yet).
- not ended: no end of its last turn in the log: still running, or a log that stopped mid-turn; whether that is a
  stall is agent_word.stall()'s, from the time its log last grew.

A turn begins at someone's own message; a user item the CLI adds itself (Codex's environment context, AGENTS.md
instructions, a sub-agent notice: review_log.injected, #712) begins none. Nothing reads this yet: the sends and the
reviewer's record move onto it in layers 9 and 12 (their own switches), and review_log.first_answer and
provider.provider_cut keep their answers until then.
"""

import json
from collections import namedtuple

from .review_log import _user_words, injected

End = namedtuple("End", "how result cause", defaults=(None, None))
ENDED, COULD_NOT, INTERRUPTED, ASKS, NOT_ENDED = "ended", "could not work", "interrupted", "asks", "not ended"
NO_MESSAGE = "an error with no message"
NO_WORDS = "it ended with no words"
# Codex's own question tool: a question to the person, answered in its terminal
# the logs' own row and role word for the agent speaking (a CLI's log format, not one of Shepherdr's roles)
SPEAKER = "assistant"
QUESTION_TOOLS = ("request_user_input", "request_user_input_async")


def _texts(content, kinds=("text", "output_text")):
    return [str(x.get("text") or "") for x in content or [] if isinstance(x, dict) and x.get("type") in kinds]


def _last_turn(rows):
    """The rows of the log's last turn: after the last message someone typed (or Codex's task_started)."""
    start = 0
    for i, d in enumerate(rows):
        p = d.get("payload") or {}
        words = _user_words(d)
        if (words and words.strip() and not injected(words)) or (d.get("type") == "event_msg" and p.get("type") == "task_started"):
            start = i + 1
    return rows[start:]


def turn_end(rows):
    """How the last turn in these log rows (dicts, oldest first) ended: an End."""
    rows = [d for d in rows if isinstance(d, dict)]
    turn = _last_turn(rows)
    said, last_id = [], None         # the last message's words (Claude Code: every row of one message id)
    ended_id = None                  # Claude Code: the message marked end_turn
    asked, error = {}, None          # Codex's open question calls; an error that ended it
    tools, failed = set(), set()     # Claude Code's commands, and those whose result is an error
    for d in turn:
        p = d.get("payload") or {}
        kind = d.get("type")
        if kind == "event_msg":
            t = p.get("type")
            if t == "turn_aborted":
                return End(INTERRUPTED, None, str(p.get("reason") or "interrupted"))
            if t == "task_complete":
                err = p.get("error") if isinstance(p.get("error"), dict) else None
                words = str(p.get("last_agent_message") or "").strip() or "\n".join(said).strip()
                if err is not None:
                    return End(COULD_NOT, words or None, str(err.get("message") or "").strip() or NO_MESSAGE)
                return End(ENDED, words) if words else End(COULD_NOT, None, NO_WORDS)
            if t in ("error", "stream_error"):
                error = str(p.get("message") or "").strip() or NO_MESSAGE
            continue
        if kind == "response_item":
            if p.get("type") in ("function_call", "custom_tool_call") and p.get("name") in QUESTION_TOOLS:
                asked[str(p.get("call_id") or p.get("id"))] = True
            elif p.get("type") in ("function_call_output", "custom_tool_call_output"):
                asked.pop(str(p.get("call_id")), None)
            elif p.get("type") == "message" and p.get("role") == SPEAKER:
                words = "\n".join(x for x in _texts(p.get("content")) if x).strip()
                if words:
                    said, error = [words], None
            continue
        if d.get("isSidechain"):
            continue
        msg = d.get("message") or {}
        content = msg.get("content") if isinstance(msg.get("content"), list) else []
        if kind == "user":
            for x in content:
                if isinstance(x, dict) and x.get("type") == "tool_result":
                    (failed.add if x.get("is_error") else failed.discard)(x.get("tool_use_id"))
            continue
        if kind != SPEAKER:
            continue
        if d.get("isApiErrorMessage"):
            error = "\n".join(_texts(content)).strip() or NO_MESSAGE
            continue
        error = None
        tools |= {x.get("id") for x in content if isinstance(x, dict) and x.get("type") == "tool_use"}
        words = "\n".join(x for x in _texts(content) if x).strip()
        mid = msg.get("id")
        if words:
            said = said + [words] if mid and mid == last_id else [words]
            last_id = mid
        if msg.get("stop_reason") == "end_turn":
            ended_id = mid or ended_id or True
    if error:
        return End(COULD_NOT, None, error)
    if asked:
        return End(ASKS, None, "a question in its own tool")
    if ended_id is None:
        return End(NOT_ENDED)
    words = "\n".join(said).strip() if (ended_id is True or last_id == ended_id) else ""
    if tools and tools <= failed:
        return End(COULD_NOT, words or None, f"every command it ran failed ({len(tools)})")
    return End(ENDED, words) if words else End(COULD_NOT, None, NO_WORDS)


def turn_end_of(path):
    """turn_end() of a session log file; not ended when it can't be read."""
    try:
        with open(path, errors="replace") as f:
            rows = []
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return End(NOT_ENDED, None, "its log can't be read")
    return turn_end(rows)
