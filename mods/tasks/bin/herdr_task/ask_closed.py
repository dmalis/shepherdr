"""dmalis/shepherdr#639: a worker's typed ask (`herdr-task ask`, Stalls 2d: fork/specs/typed-asks.md) stays open until
it is answered, and one that still closes unanswered is never silent.

- **Herdr's own notices are no one writing.** Herdr tells a worker some things in plain words, never in a tag: a
  heads-up (its base moved and now conflicts: heads_up.py; a stacked task's base moved: stack.py) and its notices about
  its reviewer or helper (reviewers.py, reviewer_start.py, agent_menu.py). someone_wrote() read them as someone writing,
  so a heads-up closed the task's open ask as moved-on 15 s after it asked. Each starts with one of OPENERS, alone or in
  the `<hc from="…">` wrapper hc send puts round a message sent from a terminal (a restack an Assistant's command made),
  and someone_wrote() drops those lines as it drops <herdr-news>: an ask outlives them as it outlives news and job
  notices.
- **A close before its answer is told.** An ask that closes unanswered because someone wrote to its agent after it
  asked (wait_record: the person, its Assistant in plain chat, another terminal) or because its worker asked a newer
  question (asks.cmd_ask) leaves a notice on its task (`ask_closed`). The next news pass that writes the task's list
  tells it: its Assistant gets the question as news, even when it was told before (a duplicate is cheap, a lost
  question isn't), kept in the outbox until it gets it (KEEP_MS at most); its worker gets one Herdr line at its next
  rest, held as news, never into a turn (a newer question's own `ask` says it at once instead). Both lines are tagged
  <herdr-news>, so neither is someone writing. An answer, `--settled`, the person's Stop or the task ending close it as
  before, with nothing more said.
"""

import re

OPENERS = ("Heads-up from Herdr: ", "Herdr: ")  # how Herdr's plain notices to an agent start
OWN = re.compile(r'(?m)^[ \t]*(?:<hc from="[^"\n]*">)?(?:' + "|".join(map(re.escape, OPENERS)) + r")[^\n]*$")
EVENT = "ask-closed"
KEEP_MS = 14 * 86400000  # its Assistant's line waits this long at most for an Assistant to take it (a typed ask's own)
WORKER_WHY = {"moved-on": "a message reached you after you asked, which Herdr counts as the chat moving on"}
ASSISTANT_WHY = {"moved-on": "a message reached its worker after it asked", "replaced": "its worker asked a newer question"}


def herdr_own(text):
    """text without Herdr's own plain notices (OPENERS): what is left is someone writing."""
    return OWN.sub("", str(text or ""))


def closed(t, a, how, at, **more):
    """Task t's ask `a` closes unanswered (how: moved-on, replaced): its outcome, and a notice kept on the task until a
    news pass tells it (tell())."""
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


def tell(s, t, live):
    """The news pass, on a list it writes: the task's asks that closed untold are told now. A worker's line is held for
    its agent's next rest (live: its running agents; none, kept for the agent that restarts the task). Returns its
    Assistant's lines ([] when there is nothing to tell)."""
    notes = [n for n in t.pop("ask_closed", None) or [] if isinstance(n, dict) and n.get("id")]
    if not notes:
        return []
    s.dirty = True
    from .news import hold
    for n in notes:
        if n.get("how") == "moved-on":
            hold(live[-1]["address"] if live else f"task:{s.key(t)}", worker_line(s.ref(t), n), "news", task=s.key(t))
    return [assistant_line(s, t, n) for n in notes]


def kept(x, now, keep_ms):
    """An outbox line still worth sending (news_pass): an ask-closed line until KEEP_MS, every other one keep_ms."""
    return now - x["at"] < (KEEP_MS if x.get("event") == EVENT else keep_ms)
