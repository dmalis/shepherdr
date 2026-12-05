"""A chat yes is the developer's answer: their own chat message, answering a question with a yes, counts as their
answer on its card. Two questions take one:
- a Ready task's Accept (merge_gate.cmd_accept, `accept <task> --chat-yes <message id>`): their message to its
  project's Assistant since it said Ready;
- an agent's request to change one of a task's settings (overrides.confirm, `override <task> --request <id>
  --chat-yes <message id>`, "One ask for a setting change"): their message to its project's Assistant, or in the
  task's own chat (its worker), since the request was made.

The message is the one the page sent and the service recorded in Delivery's store as the developer's (the service's
`chat-mark`, which no agent's terminal may run: cli.main). Shepherdr checks it, never the agent that names it:
- the caller is that task's project's Assistant (caller.caller(), from what it can't forge) or the developer;
- the id is a `chat` message from the developer to one of the chats the question takes (`to`), in this machine's store;
- it was recorded after the question was put (`since`: ready_at, or the request's own time): an older yes was for
  another question.
The words are kept with the answer (accepted_chat; the override's record), so the record says what the developer said.

Chosen: the Assistant passes the message's id (it never sees one in its terminal, so `--chat-yes` with no id is
refused and lists the developer's messages since the question, each with its id). Turned down: taking the newest
message on its own (the id pins which words were the yes) and typing a hidden id line into every message (every send
changes).
A chat yes passes Merge = Ask me first and the person's own review holds; it never passes the vision file's hold (that
pull request is accepted on its card: AGENTS.md) nor an Assistant's own On hold (lifted by the Assistant, or Merge
anyway on its card).

Interface:
  since_ready(t, storage)        the developer's chat messages to t's Assistant since it said Ready, oldest first
  check(t, mid, storage, who, question)
                                 the message as kept ({id, words, at}), or Fail with why (and, with no or a wrong id,
                                 the messages it could be). question: Question(...) for anything but a Ready's Accept
  Question(since, chats, did, put, flag)
                                 what a yes answers: since when, in which chats beside its Assistant's, the words of
                                 its refusals ("accepted", "it said Ready") and the flag that names the message
"""
from collections import namedtuple

from .base import Fail
from .protocol_gen import Kind, Position

LISTED = 5   # the newest this many are listed in a refusal

# since: ms; chats: more addresses beside its Assistant's (a task's worker: worker:<ref>); did: "accepted",
# "changed"; put: when it was asked, in words; flag: the option that names the message
Question = namedtuple("Question", "since chats did put flag")


def ready_question(t):
    return Question(t.get("ready_at") or 0, (), "accepted", "it said Ready", "--chat-yes")


def _assistant(t):
    from .settlement import space_of
    sp = space_of(t)
    return f"{Position.ASSISTANT.value}:{sp}" if sp else None


def _mine(rec, to):
    env = (rec or {}).get("envelope") or {}
    # the sender it was recorded under: the developer's only through the service's chat-mark
    return (env.get("kind") == Kind.CHAT.value and (rec or {}).get("sender") == Position.DEVELOPER.value
            and any(x in (env.get("to") or []) for x in to))


def _chats(t, q):
    a = _assistant(t)
    return [a, *q.chats] if a else []


def since(t, q, storage=None):
    """[{id, words, at}] of the developer's chat messages to the chats question q takes since it was put, oldest
    first."""
    from . import outbox
    rows = [r for to in _chats(t, q) for r in outbox.developer_chats(to, q.since, storage)]
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: r["at"]):
        if r["id"] not in seen:
            seen.add(r["id"])
            out.append(r)
    return out


def since_ready(t, storage=None):
    """[{id, words, at}] of the developer's chat messages to its project's Assistant since t said Ready."""
    return since(t, ready_question(t), storage)


def _listed(t, q, storage):
    rows = since(t, q, storage)[-LISTED:]
    where = "its Assistant" if not q.chats else "its Assistant or in its own chat"
    if not rows:
        return (f" No message of the developer's to {where} since {q.put} is in this machine's message store: "
                "their answer is on its card.")
    return f" The developer's messages to {where} since {q.put}: " + "; ".join(
        f"{r['id']} \"{' '.join(r['words'].split())[:80]}\"" for r in rows) + "."


def check(t, mid, storage=None, who=None, question=None):
    """The developer's chat yes to question (default: Ready task t's Accept), by its message id -> {id, words, at};
    else Fail with why."""
    from . import outbox
    from .caller import DEVELOPER, caller
    q = question or ready_question(t)
    to = _assistant(t)
    nothing = f"nothing {q.did}."
    if not to:
        raise Fail(f"It has no project, so no Assistant's chat holds a yes for it: {nothing}")
    who = who if who is not None else caller()
    if who not in (to, DEVELOPER):
        raise Fail(f"Only its project's Assistant names the developer's chat yes, never {who}: {nothing}")
    if not mid:
        raise Fail(f"Which message was the developer's yes? Pass {q.flag} <its id>: {nothing}" + _listed(t, q, storage))
    mid = mid if mid.startswith("chat:") else f"chat:{mid}"
    rec = outbox.state(mid, storage)
    if not _mine(rec, _chats(t, q)):
        where = "its Assistant's chat" if not q.chats else "its Assistant's chat or its own"
        raise Fail(f"{mid} isn't the developer's own message in {where}: {nothing}" + _listed(t, q, storage))
    if rec["at"] <= (q.since or 0):
        raise Fail(f"{mid} came before {q.put}, so it answers an earlier question: {nothing}" + _listed(t, q, storage))
    return {"id": mid, "words": rec["envelope"].get("body", "")[:2000], "at": rec["at"]}
