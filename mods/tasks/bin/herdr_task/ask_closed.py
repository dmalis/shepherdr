"""dmalis/shepherdr#639: a worker's typed ask (`herdr-task ask`, Stalls 2d: fork/specs/typed-asks.md) stays open until
it is answered, and one that still closes unanswered is never silent.

- **Herdr's own heads-ups are no one writing.** A heads-up to a task (its base moved and now conflicts: heads_up.py; a
  stacked task's base moved: stack.py) goes as plain words, never in a tag, so someone_wrote() read it as someone
  writing and closed the task's open ask as moved-on 15 s after it asked. Every heads-up starts with LEAD, and
  someone_wrote() drops those lines as it drops <herdr-news>: an ask outlives them as it outlives news and job notices.
- **A close by a message is told.** An ask a message still closes unanswered (wait_record: the person, its Assistant
  or another terminal wrote to its agent after it asked; `moved_on()` marks it `untold`) is told once, by the next
  news pass: its worker gets one Herdr line at its next rest (held, as news: never into a turn) saying its question
  closed and why, and its Assistant gets the question as news, even when it was told before (a duplicate is cheap, a
  lost question isn't). Both lines are tagged <herdr-news>, so neither is someone writing. An answer, `--settled`, a
  newer ask, the person's Stop or the task ending close it as before, with nothing more said.
"""

import re

LEAD = "Heads-up from Herdr: "  # how every heads-up to a task's agent starts (heads_up.words, stack.words)
OWN = re.compile(r"(?m)^[ \t]*" + re.escape(LEAD) + r"[^\n]*$")
EVENT = "ask-closed"
WHY = {"moved-on": "a message reached you after you asked, which Herdr counts as the chat moving on"}


def herdr_own(text):
    """text without Herdr's heads-up lines (LEAD): what is left is someone writing."""
    return OWN.sub("", str(text or ""))


def moved_on(a, at):
    """The ask closes unanswered because someone wrote to its agent after it asked: told once (tell())."""
    a["outcome"] = {"how": "moved-on", "at": at, "untold": True}


def untold(t):
    """The task's ask that closed unanswered and wasn't told yet, else None (a record from before #639 is never told)."""
    a = t.get("ask")
    out = a.get("outcome") if isinstance(a, dict) and a.get("id") else None
    return a if isinstance(out, dict) and out.get("untold") else None


def _attr(x):
    return str(x).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def _esc(x):
    return str(x).replace("<", "‹").replace(">", "›")


def worker_line(ref, a):
    """What its worker is told: its question closed, and why."""
    how = (a.get("outcome") or {}).get("how")
    q = " ".join(str(a.get("q") or "").split())
    text = (f"Your question to your Assistant closed without an answer: {WHY.get(how, how)}. The question was: {q} "
            "If you still need its answer, ask again with herdr-task ask; else carry on.")
    return f'<herdr-news task="{_attr(ref)}" event="{EVENT}" wait="{_attr(a["id"])}">{_esc(text)}</herdr-news>'


def assistant_line(s, t, a):
    """What its Assistant is told: the question, and that it closed without an answer."""
    how = (a.get("outcome") or {}).get("how")
    why = {"moved-on": "a message reached its worker after it asked"}.get(how, how)
    q = " ".join(str(a.get("q") or "").split())
    text = (f"{s.name(t)}'s question closed without an answer ({why}): {q} · Its worker was told; if it still needs "
            "an answer, send it to its worker, or it asks again.")
    return f'<herdr-news task="{_attr(s.ref(t))}" event="{EVENT}" wait="{_attr(a["id"])}">{_esc(text)}</herdr-news>'


def tell(s, t, live):
    """The news pass, on a list it writes: an ask that closed untold is told now. Its worker's line is held for its
    agent's next rest (live: its running agents; none, kept for the agent that restarts the task); returns its
    Assistant's line, or None when there is nothing to tell."""
    a = untold(t)
    if not a:
        return None
    from .news import hold
    addr = live[-1]["address"] if live else f"task:{s.key(t)}"
    hold(addr, worker_line(s.ref(t), a), "news", task=s.key(t))
    a["outcome"].pop("untold", None)
    a["outcome"]["told"] = True
    s.dirty = True
    return assistant_line(s, t, a)
