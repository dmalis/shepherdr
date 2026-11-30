"""dmalis/shepherdr#639: a worker's typed ask (`herdr-task ask`, Stalls 2d: fork/specs/typed-asks.md) stays open until
it is answered, and one that still closes unanswered is never silent.

- **Herdr's own notices are no one writing.** Herdr tells a worker some things in plain words, never in a tag: a
  heads-up (its base moved and now conflicts: heads_up.py; a stacked task's base moved: stack.py) and its notices about
  its reviewer or helper (reviewers.py, reviewer_start.py, agent_menu.py). someone_wrote() read them as someone writing,
  so a heads-up closed the task's open ask as moved-on 15 s after it asked. Each begins the way its sender writes it
  (NOTICES: its own first words, not just "Herdr: ", so a reply that happens to start "Herdr: " is still someone
  writing), alone or in the `<hc from="…">` wrapper hc send puts round a message sent from a terminal (a restack an
  Assistant's command made), and someone_wrote() drops those lines as it drops <herdr-news>: an ask outlives them as it
  outlives news and job notices.
- **A close before its answer is told.** An ask that closes unanswered because someone wrote to its agent after it
  asked (wait_record: the person, its Assistant in plain chat, another terminal) or because its worker asked a newer
  question (asks.cmd_ask) leaves a notice on its task (`ask_closed`). Each news pass that writes the task's list makes
  sure its Assistant's line is in the outbox (the question as news, even when it was told before: a duplicate is
  cheap, a lost question isn't), and the notice stays on the task until the news state says an Assistant in front of
  its terminal took that line (sent()): a failed save, a lost outbox line or an Assistant that exited (never into the
  six-hour held queue: can_send()) only means it is told again later. Its worker gets one Herdr line at its next rest,
  held as news, never into a turn (a newer question's own `ask` says it at once instead). Both lines are tagged
  <herdr-news>, so neither is someone writing. An answer, `--settled`, the task ending, or the person's Stop (which
  pauses it, to come back under the same wait) end it as before, with nothing more said.
"""

import re

# How Herdr's plain notices to an agent begin, each as its sender writes it (pinned by
# AskStaysOpenUntilAnswered.test_herdr_s_plain_notices_start_with_its_opener)
NOTICES = (
    # heads_up.words, stack.words
    r"Heads-up from Herdr: ",
    # reviewers.message, reviewer_start.message and moved_on
    r"Herdr: your reviewer \S+ (?:ended in an error|never started|hasn't begun|froze before|has begun now)",
    # agent_menu.note
    r"Herdr: [^\n]{1,120}? waits on [^\n]{1,60}?'s own ",
)
OWN = re.compile(r'(?m)^[ \t]*(?:<hc from="[^"\n]*">)?(?:' + "|".join(NOTICES) + r")[^\n]*$")
EVENT = "ask-closed"
TOLD = "ask_closed_told"  # news state: "<task key>|<wait id>" -> when an Assistant took its line
KEEP_MS = 14 * 86400000  # an outbox line or told mark this old goes (the notice on its task makes the line again)
WAIT = re.compile(r'<herdr-news [^>]*\bevent="' + EVENT + r'" wait="([^"]+)"')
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


def tell(s, t, live, key, outbox, state):
    """The news pass, on a list it writes, for task t (key: its news key): a notice an Assistant took (state's TOLD)
    leaves the task; for each other one its worker's line is held once for its agent's next rest (live: its running
    agents; none, kept for the agent that restarts the task). Returns its Assistant's lines not already in the outbox."""
    told = state.setdefault(TOLD, {})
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
    lines = []
    for n in left:
        if n.get("how") == "moved-on" and not n.get("worker"):
            from .news import hold
            hold(live[-1]["address"] if live else f"task:{s.key(t)}", worker_line(s.ref(t), n), "news", task=s.key(t))
            n["worker"] = True
            s.dirty = True
        line = assistant_line(s, t, n)
        if not any(x.get("key") == key and x.get("text") == line for x in outbox):
            lines.append(line)
    return lines


def can_send(x, k):
    """Whether outbox line x goes in this batch to the Assistant terminal k (its hc get): an ask-closed line waits while
    no agent is in front there, never into the six-hour held queue a plain shell's news goes to (news_send)."""
    from .agents import front
    return x.get("event") != EVENT or front(k) != "shell"


def sent(state, batch, now):
    """An Assistant took batch: its ask-closed lines are marked told (TOLD), so the next pass drops their notices."""
    told = state.setdefault(TOLD, {})
    for x in batch:
        m = WAIT.match(x.get("text") or "") if x.get("event") == EVENT else None
        if m:
            told[f"{x['key']}|{m.group(1)}"] = now
    for m in [m for m, at in told.items() if now - at >= KEEP_MS]:
        told.pop(m)


def kept(x, now, keep_ms):
    """An outbox line still worth sending (news_pass): an ask-closed line until KEEP_MS, every other one keep_ms."""
    return now - x["at"] < (KEEP_MS if x.get("event") == EVENT else keep_ms)
