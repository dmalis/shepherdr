"""Each inferred wait, kept where it happens (dmalis/shepherdr "Needs you 6a: wait lifecycle"; the design:
docs/specs/needs-you.md).

An inferred wait is a task waiting on its space's Shepherdr first: it went quiet waiting for a reply, its checks failed
or it conflicts (attention), it ran out of review rounds, or it stopped on an error. Herdr keeps one record of it on the
task (`task["wait"]`), written by news_pass inside the tick lock and the task list's own lock (and its hand-up, `up`, by shepherdr-task alert
--task in that same lock: hand_up.py), so changes to a wait never race:

    {"id": "<16 hex, minted here>", "gen": 3, "kind": "reply" | "attention" | "stopped", "why": "<its words>",
     "mark": "<what makes it this question>", "first": <ms, first confirmed>, "deadline": <ms>,
     "outcome": {"how": "moved-on" | "paused" | "person" | "gone", "at": <ms>,  # once it closed
                 "via": "answer" | "message" | "work" | "ready", "from": "<terminal>"},  # moved-on: how (moved_on())
     "prev": {"id": "<the wait before>", "how": "replaced" | <its outcome's how>, "at": <ms>, "answer": {...}},
     "statement": true,  # Stalls 4b: its words ask nothing (statement()): its deadline never hands it to the person
     "up": {...}}  # Shepherdr handed it up to the person (hand_up.py); a new question starts without it

- **id** is minted here, at the source, so it never depends on a task ref or a machine's alias; the service's open
  action is `wait:<id>` (web/shared/attention.ts).
- **gen** counts the task's waits. A new question in the same status (its mark changed) is a new generation, with a
  new id, a new first and a new deadline: nothing of the old one carries over.
- **first** is when Herdr first confirmed it, and **deadline** first + "Late after" (tasks.ask_after, minutes; 5
  until its setting row comes). A restart, a reply from Shepherdr or a held send never moves either.
- **began** ("One wait, one since"): when the task's run of waits began, what its header, row and Needs say "since".
  A new wait that follows the one before with no real work between (that one still open, or closed less than
  CARRY_MS ago by an answer, a message or a short turn) keeps its began: a retry, a "keep holding" from Shepherdr or a
  restart never makes it look new. Its first and deadline are its own, so lateness is still counted per question.
  The person's Stop, a prompt that was theirs, the task leaving Working, or a long turn of work starts a new run.
- **outcome**: confirmed progress past it, a replacement, the person's Stop, a prompt only the person can answer (it
  is theirs then), or the task gone. Only a fresh read of herdr-core closes or replaces one: when hc can't be read,
  every record stays as it was.
- **typed** (Stalls 2d, docs/specs/typed-asks.md): the worker asked with `shepherdr-task ask`. Its id is the ask's, its
  mark `ask:<id>`, and it stays open while its worker works: only `shepherdr-task answer`, a newer ask, its ready, the
  person's Stop or the task ending closes it. `answer` settles a reply wait (typed or inferred) with a settled `up`.
  Another wait that takes the record (a conflict, failing checks, a stop) only hides the ask (`ask.hidden`, feedback
  5e26511521): `answer` still takes its id, news tells it beside that wait, words written meanwhile were about that
  wait and never end it, and its wait comes back under its id once that one is over (`ask.since`: from then on a
  message ends it, as before).
- **standing** (dmalis/shepherdr#882): a landing decision request (landing.py's typed wait to the task's Assistant)
  stays open in Working and Ready alike, the same wait, whatever is written to its worker: only `answer --land`, its
  withdrawal (landing.withdraw_stale: it was for another commit or base than now's) or a newer request closes it.
"""

import re
import secrets

from . import ask_closed
from .base import now

CARRY_MS = 10 * 60_000     # "One wait, one since": a wait closed this recently, the next one keeps its began (began_of)
ASK_AFTER_MIN = 5          # "Late after"'s default (its row: Settings › Notifications, and a repo's Tasks page)
REOPEN_MS = 60_000         # closed this recently and back with the same mark: the same wait (a status flicker), even
                           # past its deadline
KINDS = ("reply", "attention", "stopped")
REPLY = KINDS[0]   # the one kind an answer settles (settlement.migrate)
# a reply wait's words that say nothing of which question it is (agents.py REASONS["reply"], OUT_OF_ROUNDS, and news'
# plain form)
STOCK = ("Waits for your reply", "Waits for a reply", "Out of review rounds")


def ask_after_ms(settings):
    """tasks.ask_after as ms: minutes, or 0 for right away ("now", "right away", 0). Anything else: the default."""
    v = ((settings or {}).get("tasks") or {}).get("ask_after")
    if isinstance(v, str) and v.strip().lower().replace("_", " ") in ("now", "right away", "0"):
        return 0
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 24 * 60:
        return int(v * 60_000)
    return ASK_AFTER_MIN * 60_000


def inferred(v):
    """The kind of the inferred wait this view says (reply, attention, stopped), else None: a prompt on its agent's own
    screen (asks) is the person's, and a task the person stopped is no one's."""
    if v.get("status") != "needs" or v.get("needs") not in KINDS:
        return None
    return None if v.get("stopped_by") == "you" else v["needs"]


def mark_of(t, v, live, kind, began=lambda: None):
    """What makes this wait this one question, from the task's own facts. reply: its question or its agent's own words
    for why it waits, so the same question asked again after a reply from Shepherdr is the same wait (a reply never
    moves its deadline); with only the stock words, when someone last wrote to its agent (its log, so a herdr-core
    restart keeps it), else its agent's terminal and turn. attention: when Herdr found the problem. stopped: when it
    stopped, else when its last agent started. began(): when someone last wrote to its agent (read only when needed)."""
    if kind == "attention":
        return f"attention:{t.get('attention_at') or 0}"
    if kind == "stopped":
        last = (t.get("agents") or [{}])[-1] or {}
        return f"stopped:{t.get('stopped_at') or last.get('at') or 0}"
    typed = typed_mark(t)
    if typed:
        return typed
    why = " ".join(str(v.get("why") or "").split())
    if why and why not in STOCK:
        return f"words:{why.lower()}"
    when = began()
    if t.get("review_out"):
        return f"rounds:{when or ''}"
    if when:
        return f"reply:{when}"
    k = next((k for k in live if (k.get("labels") or {}).get("shepherdr.role") != "reviewer"), None)
    return f"reply:{k.get('address')}:{k.get('turn') or 0}" if k else "reply:"


def open_wait(t):
    """The task's open wait record, else None."""
    w = t.get("wait")
    return w if isinstance(w, dict) and w.get("id") and not w.get("outcome") else None


# How a wait its agent moved past closed, kept on its outcome ("via"), whichever way the answer reached its agent
# (Answered waits close themselves): its answer (`shepherdr-task answer`, a <shepherdr-answer> for it), someone's message
# (the person typing into its chat, its Assistant's hc send or tell: "from" is the sending terminal), its worker at
# work past it with nothing written (a background turn, a prompt answered), or its ready.
VIA = ("answer", "message", "work", "ready")


def via_of(who):
    """`via` (and `from`) of a wait closed by what was written to its agent (agents.writer_since's {"from", "words"}, or a
    bare True from an older caller)."""
    if not isinstance(who, dict):
        return {"via": VIA[1]}
    return {"via": VIA[0] if "<shepherdr-answer" in str(who.get("words") or "") else VIA[1],
            **({"from": who["from"]} if who.get("from") else {})}


def moved_on(w, at, how):
    """Wait w closes as moved-on at `at`, recorded with how (via_of(), or {"via": "work" | "ready"})."""
    w["outcome"] = {"how": "moved-on", "at": at, **how}


# ---- typed asks (Stalls 2d: docs/specs/typed-asks.md) ------------------------------------------------------------

def open_ask(t):
    """The worker's typed ask (shepherdr-task ask) still waiting on its answer, else None."""
    a = t.get("ask")
    return a if isinstance(a, dict) and a.get("id") and not a.get("outcome") else None


def typed_mark(t):
    """`ask:<id>` while the task's ask holds its reply wait: the ask still open, or answered while the wait it opened is
    still open (its worker hasn't moved on yet, so it never reads as a new question in between); else None."""
    a = t.get("ask")
    if not isinstance(a, dict) or not a.get("id"):
        return None
    if not a.get("outcome"):
        return f"ask:{a['id']}"
    w = open_wait(t)
    if w and w["id"] == a["id"] and (a["outcome"] or {}).get("how") in ("answered", "settled"):
        return f"ask:{a['id']}"
    return None


def shown_since(a):
    """Since when the ask's own wait is the one its task shows (its ask, or its return after another wait hid it):
    only words written to its agent since then end it (feedback 5e26511521: a message about a conflict that hid the
    question never answers it)."""
    return a.get("since") or a.get("at") or 0


# the task states a landing decision request stays open in (standing): a lookup, never a raw compare (test_repo.ClosedSets)
STANDS_IN = {"running": True, "ready": True}


def standing(a, t=None):
    """dmalis/shepherdr#882: an unanswered landing decision request (landing.request: its Assistant's typed wait about
    one commit's landing, `a["landing"]` that commit), of task t in Working or Ready when t is given. Only its answer,
    its withdrawal (withdraw: no longer its task's commit's or base's) or a newer request closes it: it stays open in
    Working and Ready alike, the same wait, whatever is written to its worker (a word in plain chat lands nothing). The
    person's Stop pauses it, as any typed ask's; the task ending ends it."""
    return bool(isinstance(a, dict) and a.get("landing") and not a.get("outcome")
                and (t is None or STANDS_IN.get(t.get("state"))))


def withdraw(t, a, at, how="withdrawn", into=None):
    """dmalis/shepherdr#882: landing.withdraw_stale: open decision request a no longer speaks for its task's commit and
    base (how: withdrawn; retargeted: its pull request merges into branch `into` now). It and its wait close so, its
    Assistant told (ask_closed), never left open to answer."""
    ask_closed.closed(t, a, how, at, **({"into": into} if into else {}))
    if (w := open_wait(t)) and w["id"] == a["id"]:
        w["outcome"] = {"how": how, "at": at}


def hide(t, at):
    """Another wait (a conflict, failing checks, a stop) takes the task's one wait record while its ask is open and
    unanswered: the ask stays open, hidden, until that wait is over or `shepherdr-task answer` answers it by its id
    (feedback 5e26511521). Returns whether the ask changed."""
    a = open_ask(t)
    if not a or a.get("hidden"):
        return False
    a["hidden"] = at
    return True


def unhide(a, at):
    """The ask's wait is shown again: only words written from now on end it."""
    if a.pop("hidden", None) is not None:
        a["since"] = at


def holds_typed(t, v, wrote=lambda at: False):
    """An open typed wait its worker's work doesn't close: its ask unanswered, the task running, not stopped by the
    person, no prompt of its agent's own on screen (that is the person's, as for any wait), and nobody wrote to its
    agent since it asked (wrote(at): agents.written_since; Herdr's own news and job notices don't count). A message
    after the ask (an Assistant that still answers in plain chat, the person) closes it as any wait closes: the chat
    moved on, as before typed asks."""
    w, a = open_wait(t), t.get("ask") if isinstance(t.get("ask"), dict) else None
    kept = standing(a, t)   # dmalis/shepherdr#882: a landing decision request, open in Ready too, whatever was written
    if not (w and a and w.get("typed") and w["id"] == a.get("id") and (t.get("state") == "running" or kept)
            and v.get("stopped_by") != "you" and not (v.get("status") == "needs" and v.get("needs") == "asks")):
        return False
    if not a.get("outcome"):
        return kept or not wrote(shown_since(a))
    # answered (shepherdr-task answer): quiet until the answer, or anyone's words after it, reached its agent (a background
    # turn before that is no moving on, so it never reads as a new question in between)
    ans = answered(w)
    return bool(ans and (a["outcome"] or {}).get("how") in ("answered", "settled") and not wrote(ans["at"]))


def open_typed(t, ask, settings=lambda: None):
    """`shepherdr-task ask`: the task's reply wait opened at once under the ask's own id (its question, first now, its
    deadline from Late after, as an inferred wait's). An open wait it replaces is closed as replaced. Returns the id of
    the wait it replaced, or None."""
    w = t.get("wait") if isinstance(t.get("wait"), dict) else None
    superseded = open_wait(t)["id"] if open_wait(t) else None
    at = now()
    t["wait"] = {"id": ask["id"], "gen": (int(w.get("gen") or 0) if w else 0) + 1, "kind": "reply", "typed": True,
                 "why": str(ask.get("q") or "")[:200], "mark": f"ask:{ask['id']}", "first": at,
                 "began": began_of(w, at, at), "deadline": at + ask_after_ms(settings()),
                 **({"prev": prev_of(w, at)} if w and w.get("id") else {})}
    ask["first"], ask["deadline"] = at, t["wait"]["deadline"]  # kept: the wait comes back with them after another one
    return superseded


def began_of(w, at, first):
    """"One wait, one since": a new wait's `began`, which replaces wait w (or None) at `at`, its own first `first`: w's
    began (or first) when w was still open or closed less than CARRY_MS ago with its agent moved on, else `first`. A
    wait closed by the person's Stop, a prompt that was theirs, the task ending or its ready starts a new run."""
    if not isinstance(w, dict) or not w.get("id"):
        return first
    start = w.get("began") or w.get("first") or first
    out = w.get("outcome")
    if isinstance(out, dict) and (out.get("how") != "moved-on" or out.get("via") == VIA[3]
                                  or at - (out.get("at") or 0) >= CARRY_MS):
        return first
    return min(start, first)


def prev_of(w, at=None):
    """A new wait's `prev`: the wait it replaces, its id and how it ended (replaced at `at` when it was still open), so a
    late tap on it can say so; and its answer when it had one (dmalis/shepherdr#591: an answer still held for its worker
    goes once the next wait took the record, answer_first.saved)."""
    out = w.get("outcome") or ({"how": "replaced", "at": at} if at else {})
    # dmalis/shepherdr#1174: a question read from its worker's words keeps its mark (all its words), so an answer to it
    # that raced the new wait can carry over when that one asks the same (successor)
    words = w.get("kind") == REPLY and not w.get("typed") and str(w.get("mark") or "").startswith("words:")
    return {"id": w["id"], **out, **({"answer": w["answer"]} if answered(w) else {}),
            **({"mark": w["mark"]} if words else {})}


ASK_SAME = ("q", "choices", "context", "until")   # what makes two typed asks the same question (same_ask)


def same_ask(a, b):
    """dmalis/shepherdr#1174: typed asks a and b ask the same: question, choices, context and condition all equal."""
    return all(a.get(k) == b.get(k) for k in ASK_SAME) and bool(str(a.get("q") or "").strip())


def successor(t, wid):
    """dmalis/shepherdr#1174: an answer to wait wid that raced a new wait: the task's open reply wait that replaced wid
    while asking the same question, else None. A question read from words: all its words the same (its mark, never
    only the stock words); a typed ask: the newer ask the same in every part (same_ask, kept as `by` on its closed
    notice). Never a landing decision request (bound to its commit and base: landing.py) nor a wait of another kind.
    The answer goes to it; one that asks something else is refused, as before."""
    w = open_wait(t)
    prev = (w or {}).get("prev") if isinstance((w or {}).get("prev"), dict) else {}
    if not w or w.get("kind") != REPLY or w["id"] == wid or prev.get("id") != wid or answered(w):
        return None
    a = t.get("ask") if isinstance(t.get("ask"), dict) else None
    if w.get("typed"):
        if not a or a.get("id") != w["id"] or standing(a, t):
            return None
        same = any(isinstance(n, dict) and n.get("id") == wid and n.get("by") == w["id"] for n in t.get("ask_closed") or [])
        return w if same else None
    return w if prev.get("mark") and prev["mark"] == w.get("mark") else None


# dmalis/shepherdr#1174: a hold stays quiet until something changes. A reply wait its Assistant settled or parked
# (`answer --settled`, `answer --waits-on`: a settled `up`) stays open while its worker rests; a worker that only
# rewords its status ("Parked: waits on owner", "Still holding") makes a new mark, so a new wait, which was told again
# and went late every few minutes. The new wait keeps the hold (its settled up, whose step it is, and its condition)
# when nothing changed: the one it replaces was still open (nobody wrote to its worker, it never worked past it), its
# condition hasn't held, and its new words still say it holds and ask nothing (holds_still). Anything else is a new
# wait, told. Turned down: reading the worker's last message (agents.last_question), which is still the question that
# was settled; and "no ?" alone, which hid "Need your approval before I can continue".
HOLDING = re.compile(r"\b(hold|holds|holding|held|park|parks|parked|paused|blocked|still waiting|waits? on|waiting on|"
                     r"waits? for|waiting for|until)\b", re.I)
# words that ask someone for something, a "?" or not ("Need your approval before I can continue"). Not REQUEST (Stalls
# 4b, below): that one counts the holding words themselves ("waits", "holding") as an ask, a wide net on purpose for a
# wait's first telling; this tells a hold said again from a request (as web/shared/plain-ask.ts reads plain asks)
ASKS_YOU = re.compile(r"\?|\b(needs?|wants?|waits? (on|for)|waiting (on|for)) (your|you)\b|\byour (approval|ok|okay|"
                     r"go-ahead|go ahead|call|decision|choice|answer|reply|input|word|review|permission|say-so)\b|"
                     r"\b(please|kindly|let me know|should i|shall i|can you|could you|would you|may i|confirm|approve|"
                     r"decide|choose|pick one|up to you|over to you)\b", re.I)


def holds_still(mark):
    """A rested worker's words (its wait's mark) that only say it still holds: the stock words (nothing new), or words
    of holding that ask nothing (HOLDING, never ASKS_YOU)."""
    m = str(mark or "")
    if not m.startswith("words:"):
        return not m.startswith("ask:")
    words = m[len("words:"):]
    return bool(HOLDING.search(words)) and not ASKS_YOU.search(words)


def carry_hold(w, mark):
    """The hold a new reply wait (its mark `mark`) takes from open wait w, which it replaces: {"up", "on"?, "held"},
    else None."""
    up = w.get("up") if isinstance(w.get("up"), dict) else None
    if w.get("kind") != REPLY or w.get("outcome") or not (up and up.get("settled")) or not holds_still(mark):
        return None
    on = w.get("on") if isinstance(w.get("on"), dict) else None
    if on and isinstance(on.get("until"), dict) and on["until"].get("cleared"):
        return None   # what it waited for happened: that is a change
    return {"up": dict(up), **({"on": dict(on, **({"until": dict(on["until"])} if isinstance(on.get("until"), dict) else {}))}
                               if on else {}), "held": w.get("held") or w["id"]}


def quiet_news(w):
    """dmalis/shepherdr#1174: an open reply wait its Assistant isn't told of as a new wait: it keeps a settled hold
    (carry_hold), or it has only the stock words right after its answered wait (nothing to answer yet: told once its
    worker's own words come, news.py)."""
    if not w or w.get("kind") != REPLY:
        return False
    if w.get("held"):
        return True
    why = " ".join(str(w.get("why") or "").split())
    return why in STOCK and bool(((w.get("prev") or {}) if isinstance(w.get("prev"), dict) else {}).get("answer"))


def new_ask(t, ask):
    """Task t's ask is now `ask` (shepherdr-task ask, Herdr's review wait, an inferred wait made answerable). An answered
    ask it replaces leaves its answer on the new one's `prev` (dmalis/shepherdr#591: an answer to it still held for its
    worker goes once the next ask took the record, answer_first.saved)."""
    old = t.get("ask") if isinstance(t.get("ask"), dict) else None
    out = (old or {}).get("outcome")
    if old and old.get("id") and old["id"] != ask.get("id") and isinstance(out, dict) \
            and out.get("how") in ("answered", "settled"):
        ask["prev"] = {"id": old["id"], "outcome": out}
    t["ask"] = ask


def answered(w):
    """The Assistant's accepted answer to this wait (shepherdr-task answer), else None: one per wait."""
    a = (w or {}).get("answer")
    return a if isinstance(a, dict) and a.get("at") else None


# Tasks grouped by who's up: whose step an answered wait now waits on (`shepherdr-task answer --waits-on`), kept on the
# record as {"on": {"whose", "what", "at"}} until its worker moves on. The words are layer 13's hold.whose
# (protocol/schemas/common.schema.json) where they meet: developer, a step only the person can take (theirs: Needs you,
# as a hand-up, web/shared/attention.ts); task or project, another task's or project's change; shepherdr, a Shepherdr
# fix being installed; parked, the developer parked it on purpose (the words: what resumes it), quiet until they do.
# Turned down: reading it from the worker's own words ("Parked: waits on owner"), a guess.
WAITS_ON = ("developer", "task", "project", "shepherdr", "parked")
WAITS_ON_WORDS = {"developer": "the developer", "task": "another task", "project": "another project", "shepherdr": "a Shepherdr fix",
                  "parked": "the developer's resume (parked by them)"}


def waits_on(w, whose, what, at=None, until=None):
    """Record whose step this open wait waits on now, and what it is, in a few words; until: a condition Shepherdr
    re-checks (parse_until), kept as `on.until`."""
    if whose not in WAITS_ON:
        raise ValueError(whose)
    at = at or now()
    w["on"] = {"whose": whose, "what": " ".join(str(what or "").split())[:300] or until_words(until), "at": at}
    if until:
        if UNTIL_KINDS[until["kind"]] != whose:
            raise ValueError(f"{until['kind']} waits on {UNTIL_KINDS[until['kind']]}, not {whose}")
        w["on"]["until"] = {"id": secrets.token_hex(8), "kind": until["kind"], "ref": until["ref"], "at": at,
                            "deadline": at + UNTIL_LATE_MS, **({"by": until["by"]} if until.get("by") else {})}


# Waits wake when they clear (dmalis/shepherdr#1121): a typed condition on an open wait, `on.until`, which Shepherdr
# re-checks each news pass (wait_until.py) and on its matching event (an install, a task done, a request answered),
# and which wakes the waiting agent once, with what changed, when it holds:
#
#     "until": {"id": "<16 hex>", "kind": "install" | "task" | "request", "ref": "<commit>" | "<task key>" | "<space>/<id>",
#               "by": "assistant" | "worker", "at": <ms>, "deadline": <ms: late from then, re-checked first>,
#               "checked": <ms, its last check>, "seen": "<what that check found>",
#               "cleared": {"at": <ms>, "what": "<what changed>", "token": "<its held wake's>"}}  # once it held
#
# Its owner is whose step it is (UNTIL_KINDS: Shepherdr's install, another task, another project) and its age is from
# `at`. It is the wait's, and moves to the next wait of the same task while it is open (carry_until): a worker told to
# wait rests again, which makes a new wait, and the condition must not be lost with the old one (the stall sweep's
# "Fix the uninstall call flood": its wait lived only in chat). Turned down: a record of its own on the task (a
# second record of what a task waits on beside its wait's `on`).
UNTIL_KINDS = {"install": "shepherdr", "task": "task", "request": "project"}
UNTIL_LATE_MS = 60 * 60_000   # an open condition's late ping: an hour after it was recorded (an install can take that)
COMMIT = re.compile(r"[0-9a-fA-F]{7,40}")
TASK_KEY = re.compile(r"[A-Za-z]+[0-9]*-[0-9]+")
REQUEST_REF = re.compile(r"([\w.~-]+(?:/[\w.~-]+)?)/([\w.-]{1,64})")
UNTIL_REFS = {"install": (COMMIT, str.lower), "task": (TASK_KEY, str.upper), "request": (REQUEST_REF, str)}
UNTIL_WORDS = {"install": lambda ref: f"Shepherdr at or after {ref[:12]} installed",
               "task": lambda ref: f"task {ref} done",
               "request": lambda ref: f"project {ref.rpartition('/')[0]} answers request {ref.rpartition('/')[2]}"}


def parse_until(text, by=None):
    """`install:<commit>`, `task:<key>` or `request:<space>/<id>` -> {"kind", "ref"(, "by")}; else ValueError, its words
    saying what is wrong."""
    kind, _, ref = str(text or "").strip().partition(":")
    kind, ref = kind.strip().lower(), ref.strip()
    shape, norm = UNTIL_REFS.get(kind, (None, None))
    if shape and shape.fullmatch(ref):
        ref = norm(ref)
    else:
        raise ValueError("--until is install:<commit> (Shepherdr at or after it installed), task:<key> (that task done) or "
                         "request:<space>/<id> (that project answers that request)")
    return {"kind": kind, "ref": ref, **({"by": by} if by else {})}


def until_words(u):
    """The condition in a few words."""
    return UNTIL_WORDS[u["kind"]](u["ref"]) if u else ""


def open_until(w):
    """The open wait's condition still waiting to hold, else None."""
    u = ((w or {}).get("on") or {}).get("until") if isinstance((w or {}).get("on"), dict) else None
    return u if isinstance(u, dict) and u.get("kind") in UNTIL_KINDS and not u.get("cleared") else None


def carry_until(w):
    """The `on` a new wait takes from the wait it replaces: its condition while it is still open, else None."""
    return dict(w["on"], until=dict(w["on"]["until"])) if open_until(w) else None


def clear_until(w, at, what, token):
    """The condition held: kept as cleared, with what changed and its wake's token (answer_first.answers_to)."""
    w["on"]["until"]["cleared"] = {"at": at, "what": " ".join(str(what or "").split())[:300], "token": token}


def until_answers(t, w, at, token):
    """dmalis/shepherdr#1121, wait_until.wake: a condition that held answers its wait when nothing had (a worker's own
    `ask --until`), as `shepherdr-task answer` would, so the wait and its ask are no longer pending once its worker is
    woken. Turned down: through the answer command and settle (settlement.py), which decide an agent's or the
    person's answer; this one is Shepherdr's own fact, recorded by the wait's own module."""
    if w.get("kind") != REPLY or answered(w):
        return
    settle_answered(w, "answered", at, token)
    a = t.get("ask") if isinstance(t.get("ask"), dict) else None
    if a and a.get("id") == w["id"] and not a.get("outcome"):
        a["outcome"] = {"how": "answered", "at": at, "token": token}


def settle_answered(w, how="answered", at=None, token=None):
    """`shepherdr-task answer`: the wait is Shepherdr's, quiet, with no deadline left (a settled hand-up, as `alert
    --settled` leaves one: web/shared/attention.ts reads it so), and its answer is recorded (answered(): one per wait).
    It stays open until its worker moves on. A hand-up standing on it is left as it is: its card is the person's until
    they choose on it or `alert --settled` settles it, which also settles every task it holds (one question over
    several tasks: settling only this one would hide its siblings' card). token: the held entry that carries this
    answer to its worker (dmalis/shepherdr#591, answer_first.stage): it goes only once this save holds that token."""
    at = at or now()
    w["answer"] = {"at": at, "how": how, **({"token": token} if token else {})}
    up = w.get("up") if isinstance(w.get("up"), dict) else None
    if up and up.get("what") and up.get("lead"):
        return
    w["up"] = {"at": at, "what": " ".join(str(w.get("why") or "Answered by Shepherdr").split())[:120] or "Answered by Shepherdr",
               "lead": w["id"], "settled": at, "by": "answer"}


# Stalls 4b: words that ask someone for something without a "?" ("Waiting for your go on the merge", "Needs your
# sign-in", "Holding: waiting on your read"): an ask all the same
REQUEST = re.compile(r"\b(you|your|yours|wait|waits|waiting|need|needs|needed|holding|approv\w*|confirm\w*|decid\w*|"
                     r"decision|go-ahead|okay|ok to|sign[- ]?in|log[- ]?in|permission|access)\b", re.I)


def statement(mark, asked=lambda: True):
    """Stalls 4b (docs/specs/never-stalls.md, "What we build now", step 4): a reply wait read only from its worker's own
    words (its last sentence or its status line) that ask nothing: no "?" in them, no words asking someone for something
    (REQUEST), and its last message asks nothing (asked(): agents.last_question, read only when needed). It records no
    action only the person can take, so it stays its Shepherdr's, quiet, with no deadline that makes it late
    (web/shared/attention.ts): a typed ask, a prompt on the agent's own screen or a hand-up is how a worker reaches the
    person. A stock or a typed wait is never one."""
    m = str(mark or "")
    return m.startswith("words:") and "?" not in m and not REQUEST.search(m[6:]) and not asked()


def classify(w, mark, asked):
    """Stalls 4b: an open reply wait's class read fresh each pass, from the same words its mark is. Returns "new" when a
    statement asks now (its last message asks something): a new wait, told again, with its deadline. A wait that asks
    nothing now is marked a statement in place (one kept before this, or one whose question was answered), its id,
    first, deadline and hand-up kept. Returns whether the record changed otherwise."""
    if w.get("kind") != "reply" or w.get("typed"):
        return False
    st = statement(mark, asked)
    if w.get("statement") and not st:
        return "new"
    if st and not w.get("statement"):
        w["statement"] = True
        return True
    return False


def remark(t, v, live, began=lambda: None, asked=lambda: True):
    """Stalls 4b: the open wait's mark and class read again from v, after the news pass swapped this view's words (an
    answered ask's question for its worker's latest words): the next pass then reads the same wait, never a new one
    told twice."""
    w = open_wait(t)
    if not w or w.get("kind") != "reply" or w.get("typed"):
        return False
    mark = mark_of(t, v, live, "reply", began)
    if w.get("mark") == mark:
        return False
    w["mark"] = mark
    w.pop("statement", None)
    if statement(mark, asked):
        w["statement"] = True
    return True


def leave_working(t, at):
    """The task left Working (ready, done) with its ask hidden under another wait (failing checks): the ask ends there,
    and never comes back with that wait still open (Stalls 2d, feedback 5e26511521). Returns whether it ended."""
    a, w = open_ask(t), t.get("wait") if isinstance(t.get("wait"), dict) else None
    if not a or (w and w.get("id") == a["id"]) or standing(a, t):   # dmalis/shepherdr#882: Ready keeps a landing request
        return False
    a["outcome"] = {"how": "gone", "at": at}
    return True


def adopt(t):
    """A record from before hidden asks (feedback 5e26511521): its open ask under another wait's id was hidden by that
    wait (an ask opens its own wait, and only a later wait takes the record). Marked hidden from that wait's start, so
    words written since never end it. Returns whether the ask changed."""
    a, w = open_ask(t), t.get("wait") if isinstance(t.get("wait"), dict) else None
    if not a or a.get("hidden") or not w or not w.get("id") or w["id"] == a["id"]:
        return False
    a["hidden"] = w.get("first") or now()
    return True


def track(t, v, live, settings=lambda: None, read_ok=True, began=lambda: None, wrote=lambda at: False,
          asked=lambda: True):
    """Keep the task's wait record in step with what news_pass just read. Returns (changed, superseded id or None):
    changed when the record was written; the id of an open wait this replaced (its queued news goes unsaid).
    settings(): the task's settings (read only for a new wait). read_ok: herdr-core answered this pass; when it didn't,
    nothing changes (unknown keeps the deadline). asked(): whether its agent's last message asks something (read only
    for a new reply wait from its words: statement())."""
    if not read_ok:
        return False, None
    ended = t.get("state") != "running" and leave_working(t, now())
    adopted = adopt(t)
    changed, superseded = _track(t, v, live, settings, began, wrote, asked)
    return changed or adopted or ended, superseded


def _track(t, v, live, settings, began, wrote, asked):
    w = t.get("wait") if isinstance(t.get("wait"), dict) else None
    # dmalis/shepherdr#706: a queued task that can't start (queue_stall.py) waits on the person as an attention does
    gone = t.get("archived") or t.get("state") in ("done", "gone") or (
        t.get("state") not in ("running", "ready") and not (t.get("state") == "queued" and t.get("attention")))
    kind = None if gone else inferred(v)
    at = now()
    if not kind:
        if not open_wait(t):
            a = open_ask(t)
            kept = standing(a, t)   # dmalis/shepherdr#882: in Ready too
            if a and t.get("state") != "running" and not kept:
                # Stalls 2d: an ask whose wait was paused (the person's Stop) ends with the task's Working: ready, done
                a["outcome"] = {"how": "gone", "at": at}
                return True, None
            if a and (v.get("status") == "working" or kept and not v.get("needs")) and v.get("stopped_by") != "you":
                # Stalls 2d: its prompt answered, or the wait in between over, and its worker works on: someone who
                # wrote since the ask ended it; else the ask's wait is back under its id, first and deadline. Words
                # written while another wait hid it were about that wait (feedback 5e26511521): it comes back.
                who = None if a.get("hidden") or standing(a, t) else wrote(shown_since(a))
                if who:
                    # dmalis/shepherdr#639: told, never silent; #833: its own Assistant's reply answers it
                    ask_closed.written(t, a, who, at)
                elif w and w.get("id") == a["id"]:
                    w.pop("outcome", None)
                    unhide(a, at)
                else:
                    unhide(a, at)
                    t["wait"] = {"id": a["id"], "gen": (int(w.get("gen") or 0) if w else 0) + 1, "kind": "reply",
                                 "typed": True, "why": str(a.get("q") or "")[:200], "mark": f"ask:{a['id']}",
                                 "first": a.get("first") or a.get("at") or at,
                                 "began": began_of(w, at, a.get("first") or a.get("at") or at),
                                 "deadline": a.get("deadline") or at + ask_after_ms(settings()),
                                 **({"prev": prev_of(w)} if w and w.get("id") else {})}
                return True, None
            return False, None
        if not gone and holds_typed(t, v, wrote):
            return False, None  # Stalls 2d: a typed ask waits on its answer while its worker works on
        up = w.get("up") if isinstance(w.get("up"), dict) else None
        if not gone and v.get("stopped_by") == "you" and up and not up.get("settled"):
            return False, None  # dmalis/shepherdr#756: handed up before the person's Stop: it stays theirs while paused
        how = ("gone" if gone else "paused" if v.get("stopped_by") == "you"
               else "person" if v.get("status") == "needs" and v.get("needs") == "asks" else "moved-on")
        a = open_ask(t)
        if a and a["id"] == w["id"] and how in ("gone", "moved-on"):
            # Stalls 2d: its wait is over (ready, a message to its agent, the task ended): its ask too. A prompt of the
            # agent's own or the person's Stop only pauses it: the same wait comes back under its id.
            if how == "moved-on" and t.get("state") == "running":
                # dmalis/shepherdr#639: a message closed it (holds_typed): told, never silent; #833: its own Assistant's
                # reply answers it
                ask_closed.written(t, a, wrote(shown_since(a)), at)
            else:
                a["outcome"] = {"how": how, "at": at}
        elif a and (gone or t.get("state") != "running" and not standing(a, t)):
            # Stalls 2d: paused under another wait (failing checks) when the task left Working: it never comes back
            a["outcome"] = {"how": "gone", "at": at}
        if how == "moved-on":
            # what moved it on: what was written since it opened (its answer, a message), else its worker's work or ready
            ans = answered(w)
            who = wrote(ans["at"] if ans else (shown_since(t["ask"]) if w.get("typed") and isinstance(t.get("ask"), dict)
                                               else w.get("first") or 0))
            moved_on(w, at, via_of(who) if who else {"via": VIA[3] if t.get("state") != "running" else VIA[2]})
        else:
            w["outcome"] = {"how": how, "at": at}
        return True, None
    a = open_ask(t)
    closed = False
    who = wrote(shown_since(a)) if kind == "reply" and a and not a.get("hidden") and not standing(a, t) else None
    if who:
        # Stalls 2d: someone wrote to its agent after it asked (a plain answer, the person), and it rests again before
        # this pass: its ask is over as a message closes any wait; what it waits on now is a new wait, inferred. Not
        # while another wait hides it: what was written then was about that wait (feedback 5e26511521)
        ask_closed.written(t, a, who, at)  # dmalis/shepherdr#639: told, never silent; #833: or answered by chat
        if open_wait(t) and w["id"] == a["id"]:
            moved_on(w, at, via_of(who))
            closed = True
    ow, ask0 = open_wait(t), t.get("ask") if isinstance(t.get("ask"), dict) else {}
    landed = (wrote(answered(ow)["at"]) if kind == "reply" and not a and ow and ow.get("typed") and answered(ow)
              and ow["id"] == ask0.get("id") else None)
    if landed:
        # Stalls 2d: its answer reached it and it rests again before this pass: that wait is over; what it waits on now
        # is a new one
        moved_on(ow, at, via_of(landed))
        closed = True
    mark = mark_of(t, v, live, kind, began)
    typed = str(mark).startswith("ask:")
    why = str((t["ask"].get("q") if typed else v.get("why")) or "")[:200]
    from .agents import fit
    if closed and not typed and why and ask0.get("q") and why in (ask0["q"][:200], fit(" ".join(str(ask0["q"]).split()))):
        why = STOCK[0]  # this pass's view still read the ask's question: the new wait's own words come next pass
    # Stalls 4b: its class read fresh (classify()): a statement that asks now is a new wait
    fresh = classify(w, mark, asked) if w and w.get("kind") == kind and w.get("mark") == mark else False
    if w and w.get("kind") == kind and w.get("mark") == mark and fresh != "new":
        out = w.get("outcome")
        if not out:
            if w.get("why") != why and why:
                w["why"] = why  # the same question, its words read better now
                return True, None
            return bool(fresh), None
        # a typed ask's wait is the same wait whenever it comes back (after its agent's own prompt, the person's Stop):
        # its id is the ask's
        if not answered(w) and (out.get("how") in ("moved-on", "person") and (at - (out.get("at") or 0) < REOPEN_MS or at < (w.get("deadline") or 0))
                or typed and out.get("how") in ("moved-on", "person", "paused")):
            # (an answered wait never comes back: the same words after its answer are a new question, Stalls 2d)
            # back with the same question, within a moment or before its deadline (a reply from Shepherdr that didn't
            # settle it): the same wait, its first and deadline kept
            w.pop("outcome")
            return True, None
    superseded = open_wait(t)["id"] if open_wait(t) else (w["id"] if closed else None)
    gen = (int(w.get("gen") or 0) if w else 0) + 1
    ask = t.get("ask") if typed else None
    # a typed ask's wait back after another one in between (attention) keeps its first time and deadline
    first = (ask.get("first") or ask.get("at") or at) if typed else at
    if t.get("state") == "queued" and t.get("attention_at"):
        first = min(first, t["attention_at"])  # dmalis/shepherdr#706: its age from when it was first held up
    deadline = (ask.get("deadline") or at + ask_after_ms(settings())) if typed else at + ask_after_ms(settings())
    if typed:
        unhide(ask, at)
    else:
        hide(t, at)  # feedback 5e26511521: an open ask outlives the wait that takes its place, hidden, never closed
    t["wait"] = {"id": mark[4:] if typed else secrets.token_hex(8), "gen": gen, "kind": kind, **({"typed": True} if typed else {}),
                 "why": why, "mark": mark,
                 "first": first, "began": began_of(w, at, first), "deadline": deadline,
                 **({"statement": True} if kind == "reply" and not typed and statement(mark, asked) else {}),
                 # the one before and how it ended, so a late tap on it can say so
                 **({"prev": prev_of(w, at)} if w and w.get("id") else {})}
    # dmalis/shepherdr#1121: its worker rests again while what it waits for hasn't happened: the same condition, kept
    # (a new question, typed, or a wait of another kind, is about something else)
    carried = carry_until(w) if w and kind == REPLY and not typed else None
    if carried:
        t["wait"]["on"] = carried
    # dmalis/shepherdr#1174: its worker only reworded while it rests on a settled or parked hold: the hold, kept
    hold = carry_hold(w, mark) if w and kind == REPLY and not typed else None
    if hold:
        t["wait"].update(hold, up=dict(hold["up"], lead=t["wait"]["id"]))
    return True, superseded
