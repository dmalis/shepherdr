"""A chat yes is the Accept: the developer's own chat message to a project's Assistant, answering a Ready task with a
yes, counts as their Accept of it (merge_gate.cmd_accept, `accept <task> --chat-yes <message id>`).

The message is the one the page sent and the service recorded in Delivery's store as the developer's (page_send.record,
`chat-mark`, which no agent's terminal may run: cli.main). Shepherdr checks it, never the agent that names it:
- the caller is that task's project's Assistant (caller.caller(), from what it can't forge) or the developer;
- the id is a `chat` message from the developer to that Assistant, in this machine's store;
- it was recorded after the task said Ready (ready_at): an older yes was for another hand-in.
The words are kept on the task (accepted_chat), so the record says what the developer said.

Chosen: the Assistant passes the message's id (it never sees one in its terminal, so `--chat-yes` with no id is
refused and lists the developer's messages since the Ready, each with its id). Turned down: taking the newest message
on its own (the id pins which words were the yes) and typing a hidden id line into every message (every send changes).
A chat yes passes Merge = Ask me first and the person's own review holds; it never passes the vision file's hold (that
pull request is accepted on its card: AGENTS.md) nor an Assistant's own On hold (lifted by the Assistant, or Merge
anyway on its card).

Interface:
  since_ready(t, storage)        the developer's chat messages to t's Assistant since it said Ready, oldest first
  check(t, mid, storage, who)    the message as kept on the task ({id, words, at}), or Fail with why (and, with no or
                                 a wrong id, the messages it could be)
"""
from .base import Fail
from .protocol_gen import Kind, Position

LISTED = 5   # the newest this many are listed in a refusal


def _assistant(t):
    from .settlement import space_of
    sp = space_of(t)
    return f"{Position.ASSISTANT.value}:{sp}" if sp else None


def _mine(rec, to):
    env = (rec or {}).get("envelope") or {}
    # the sender it was recorded under: the developer's only through page_send.record (the service's chat-mark)
    return (env.get("kind") == Kind.CHAT.value and (rec or {}).get("sender") == Position.DEVELOPER.value
            and to in (env.get("to") or []))


def since_ready(t, storage=None):
    """[{id, words, at}] of the developer's chat messages to its project's Assistant since t said Ready."""
    from . import outbox
    to, since = _assistant(t), t.get("ready_at") or 0
    if not to:
        return []
    out = []
    for mid, env, _ in outbox.of_kind(Kind.CHAT.value, storage):
        rec = outbox.state(mid, storage)
        if _mine(rec, to) and rec["at"] > since:
            out.append({"id": mid, "words": env.get("body", ""), "at": rec["at"]})
    return out


def _listed(t, storage):
    rows = since_ready(t, storage)[-LISTED:]
    if not rows:
        return (" No message of the developer's to its Assistant since it said Ready is in this machine's message store: "
                "their Accept is on its card.")
    return " The developer's messages to its Assistant since it said Ready: " + "; ".join(
        f"{r['id']} \"{' '.join(r['words'].split())[:80]}\"" for r in rows) + "."


def check(t, mid, storage=None, who=None):
    """The developer's chat yes for Ready task t, by its message id -> {id, words, at}; else Fail with why."""
    from . import outbox
    from .caller import DEVELOPER, caller
    to = _assistant(t)
    if not to:
        raise Fail("It has no project, so no Assistant's chat holds a yes for it: nothing accepted.")
    who = who if who is not None else caller()
    if who not in (to, DEVELOPER):
        raise Fail(f"Only its project's Assistant names the developer's chat yes, never {who}: nothing accepted.")
    if not mid:
        raise Fail("Which message was the developer's yes? Pass --chat-yes <its id>: nothing accepted." + _listed(t, storage))
    mid = mid if mid.startswith("chat:") else f"chat:{mid}"
    rec = outbox.state(mid, storage)
    if not _mine(rec, to):
        raise Fail(f"{mid} isn't the developer's own message in its Assistant's chat: nothing accepted." + _listed(t, storage))
    if rec["at"] <= (t.get("ready_at") or 0):
        raise Fail(f"{mid} came before it said Ready, so it answers an earlier hand-in: nothing accepted." + _listed(t, storage))
    return {"id": mid, "words": rec["envelope"].get("body", "")[:2000], "at": rec["at"]}
