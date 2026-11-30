"""dmalis/shepherdr#639: a worker's typed ask (`herdr-task ask`, Stalls 2d: fork/specs/typed-asks.md) stays open until
it is answered, and one that still closes unanswered is never silent.

- **Herdr's own notices are no one writing.** Herdr tells a worker some things in plain words, never in a tag: a
  heads-up (its base moved and now conflicts: heads_up.py; a stacked task's base moved: stack.py) and its notices about
  its reviewer or helper (reviewers.py, reviewer_start.py, agent_menu.py). someone_wrote() read them as someone writing,
  so a heads-up closed the task's open ask as moved-on 15 s after it asked. Each builder is marked at its sender
  (@notice): each line it builds ends with Herdr's tag MARK, which goes with it on every way it is delivered, and
  someone_wrote() drops a line that ends with it, alone or in the `<hc from="…">` wrapper hc send puts round a message
  sent from a terminal (a restack an Assistant's command made). Anything else counts, a reply that starts with a
  notice's own words too. Its words are unchanged; the chat hides the tag. Notices already held when this came in are
  marked once by their first words (upgrade()).
- **A close before its answer is told.** An ask that closes unanswered because someone wrote to its agent after it
  asked (wait_record: the person, its Assistant in plain chat, another terminal) or because its worker asked a newer
  question (asks.cmd_ask) leaves a notice on its task (`ask_closed`). Each news pass that writes the task's list, its
  task archived or not, makes sure its Assistant's line is in the outbox (the question as news, even when it was told
  before: a duplicate is cheap, a lost question isn't). The notice stays on the task until the news state says hc
  delivered that line to an Assistant whose agent was in front (sent()): a failed save, a lost or expired outbox line,
  or an Assistant that exited (its line is never put in the six-hour held queue: can_send(), and a send that held it
  is no delivery) only means it is told again later. Its worker gets one Herdr line at its next rest, held as news,
  never into a turn (a newer question's own `ask` says it at once instead). Both lines are tagged <herdr-news>, so
  neither is someone writing. An answer, `--settled`, the task ending, or the person's Stop (which pauses it, to come
  back under the same wait) end it as before, with nothing more said.
"""

import functools
import hashlib
import os
import re

EVENT = "ask-closed"
TOLD = "ask_closed_told"  # news state: "<task key>|<wait id>" -> when an Assistant took its line
KEEP_MS = 14 * 86400000  # an outbox line or told mark this old goes (a notice on its task makes its line again)
WAIT = re.compile(r'<herdr-news [^>]*\bevent="' + EVENT + r'"[^>]*\bwait="([^"]+)"')
WRAP = re.compile(r'^<hc from="[^"\n]*">|</hc>$')  # hc send's wrapper round a message sent from a terminal
WORKER_WHY = {"moved-on": "a message reached you after you asked, which Herdr counts as the chat moving on"}
ASSISTANT_WHY = {"moved-on": "a message reached its worker after it asked", "replaced": "its worker asked a newer question"}


# Ends each line of Herdr's own plain notices, with the hash of that line's words (so words before or after it are not
# Herdr's): the chat hides it (core/chat-log.js hides Herdr's own tags), someone_wrote() skips the line
MARK = '<herdr-notice h="{}"/>'
MARKED = re.compile(r'^(.*?)\s*<herdr-notice h="([0-9a-f]{12})"/>$')
# How Herdr's plain notices began before #639 marked them: only for those already in the held queue at the upgrade
LEGACY = re.compile(r"^(?:Heads-up from Herdr: |Herdr: your reviewer \S+ (?:ended in an error|never started|hasn't begun|"
                    r"froze before|has begun now)|Herdr: [^\n]{1,120}? waits on [^\n]{1,60}?'s own )")


def _hash(words):
    return hashlib.sha1(" ".join(words.split()).encode()).hexdigest()[:12]


def _own(line):
    """Whether line is one Herdr marked: its words, alone or in hc's wrapper, and the MARK that hashes them."""
    m = MARKED.match(WRAP.sub("", line.strip()).strip())
    return bool(m and m.group(1).strip() and _hash(m.group(1)) == m.group(2))


def marked(text):
    """text with each of its lines marked as Herdr's own (MARK)."""
    return "\n".join(f"{x} {MARK.format(_hash(x))}" if x.strip() and not _own(x) else x for x in str(text).split("\n"))


def notice(build):
    """Marks a builder of one of Herdr's plain notices to an agent: each line it builds ends with MARK, which goes with
    the notice on every way it is delivered (hc send, the held queue, a stopped task's kept messages), so it is never
    lost. Its words are unchanged."""
    @functools.wraps(build)
    def built(*a, **kw):
        text = build(*a, **kw)
        return marked(text) if text else text
    return built


def upgrade(held):
    """Once, the first time the held queue (news.HELD) is opened after #639 came in: Herdr's plain notices already held
    then were built unmarked, so their lines that begin as Herdr's did (LEGACY) get their MARK. Never again after (its
    flag file), so never a line held since."""
    from .base import STORE
    flag = os.path.join(STORE, ".herdr-notices-marked")
    if os.path.exists(flag):
        return
    for items in held.values() if isinstance(held, dict) else []:
        for x in items if isinstance(items, list) else []:
            if isinstance(x, dict) and isinstance(x.get("text"), str):
                x["text"] = "\n".join(marked(y) if LEGACY.match(y.strip()) else y for y in x["text"].split("\n"))
    try:
        with open(flag, "w"):
            pass
    except OSError:
        pass


def herdr_own(text):
    """text without the lines Herdr built as its own plain notices (_own()): what is left is someone writing."""
    return "\n".join(x for x in str(text or "").split("\n") if not _own(x))


def closed(t, a, how, at, **more):
    """Task t's ask `a` closes unanswered (how: moved-on, replaced): its outcome, and a notice kept on the task until an
    Assistant took its line (tell(), sent())."""
    a["outcome"] = {"how": how, "at": at, **more}
    t.setdefault("ask_closed", []).append({"id": a["id"], "q": str(a.get("q") or ""), "how": how, "at": at})


def _attr(x):
    return str(x).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def _esc(x):
    return str(x).replace("<", "‹").replace(">", "›")


def _q(n):
    return " ".join(str(n.get("q") or "").split())


def worker_line(ref, n):
    """What its worker is told of notice n: its question closed, and why."""
    text = (f"Your question to your Assistant closed without an answer: {WORKER_WHY.get(n['how'], n['how'])}. The question "
            f"was: {_q(n)} If you still need its answer, ask again with herdr-task ask; else carry on.")
    return f'<herdr-news task="{_attr(ref)}" event="{EVENT}" wait="{_attr(n["id"])}">{_esc(text)}</herdr-news>'


def assistant_line(s, t, n):
    """What its Assistant is told of notice n: the question, and that it closed without an answer."""
    text = (f"{s.name(t)}'s question closed without an answer ({ASSISTANT_WHY.get(n['how'], n['how'])}): {_q(n)} · "
            + ("Its newer question comes as its own line." if n["how"] == "replaced" else
               "Its worker was told; if it still needs an answer, send it to its worker, or it asks again."))
    return f'<herdr-news task="{_attr(s.ref(t))}" event="{EVENT}" wait="{_attr(n["id"])}">{_esc(text)}</herdr-news>'


def _wait(x):
    """The wait an outbox line tells of, when it is an ask-closed line (its tag may carry urgent's mark too)."""
    m = WAIT.match(x.get("text") or "") if x.get("event") == EVENT else None
    return m.group(1) if m else None


def tell(s, t, live, outbox, state, entry):
    """The news pass, on a list it writes, for task t, archived or not: a notice an Assistant took (state's TOLD) leaves
    the task; for each other one its worker's line is held once for its agent's next rest (live: its running agents;
    none, kept for the agent that restarts the task), and its Assistant's line is queued unless the outbox has one for
    that wait already. entry: the outbox fields news_pass gives a line of this task (key, space, folder, status, urgent)."""
    from .base import now
    key, told = entry["key"], state.setdefault(TOLD, {})
    notes = [n for n in t.get("ask_closed") or [] if isinstance(n, dict) and n.get("id")]
    ids = {n["id"] for n in notes}
    for m in [m for m in told if m.split("|", 1)[0] == key and m.split("|", 1)[1] not in ids]:
        told.pop(m)  # its notice is gone from the task: the mark did its work
    left = [n for n in notes if f"{key}|{n['id']}" not in told]
    if left != (t.get("ask_closed") or []):
        if left:
            t["ask_closed"] = left
        else:
            t.pop("ask_closed", None)
        s.dirty = True
    queued = {_wait(x) for x in outbox if x.get("key") == key}
    for n in left:
        if n.get("how") == "moved-on" and not n.get("worker"):
            from .news import hold
            hold(live[-1]["address"] if live else f"task:{s.key(t)}", worker_line(s.ref(t), n), "news", task=s.key(t))
            n["worker"] = True
            s.dirty = True
        if n["id"] not in queued:
            outbox.append({**entry, "event": EVENT, "stall": None, "text": assistant_line(s, t, n), "at": now()})


def can_send(x, k):
    """Whether outbox line x goes in this batch to the Assistant terminal k (its hc get): an ask-closed line waits while
    no agent is in front there, never into the six-hour held queue a plain shell's news goes to (news_send)."""
    from .agents import front
    return x.get("event") != EVENT or front(k) != "shell"


def sent(state, batch, got, now):
    """news_send took batch (got: what it returned): only when hc delivered it to the agent itself (True, not "held"
    for a shell found in front meanwhile) are its ask-closed lines marked told (TOLD), so the next pass drops their
    notices; else they are told again."""
    told = state.setdefault(TOLD, {})
    for x in batch if got is True else []:
        if _wait(x):
            told[f"{x['key']}|{_wait(x)}"] = now
    for m in [m for m, at in told.items() if now - at >= KEEP_MS]:
        told.pop(m)


def kept(x, now, keep_ms):
    """An outbox line still worth sending (news_pass): an ask-closed line until KEEP_MS, every other one keep_ms."""
    return now - x["at"] < (KEEP_MS if x.get("event") == EVENT else keep_ms)
