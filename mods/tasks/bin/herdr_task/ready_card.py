"""A hand-in its review didn't clear, said plainly on its Ready card, with Review again (dmalis/shepherdr#673).

Two cases, one path:
- **Not reviewed:** its reviewer ended in an error before its findings (which can be its provider refusing it) and the
  person said to hand it in without review (review_without.py, #548).
- **A must-fix still open:** its rounds (and final checks) are used up, and its reviewer's newest verdict is must fix
  on a commit before the one it hands in: no reviewer read the fix.

Either way it never merges on its own, whatever Merge says (the person's call: with Review on they expect the reviews
to pass, and a hand-in they didn't pass is theirs to merge). Ready keeps it as the merge hold review_risk.policy writes
(`risk_held`: its why, the line the card shows, and `again`: which case), so the card's words come from the task's own
record, never guessed in the page.

**Review again** is the person's alone (`review-again`, from Shepherdr's app or their own shell, never an agent's
terminal): it adds one round through #617's person-only path (commands.add_round) when the rounds are used up, takes
the task back to work and tells its worker to have it reviewed, with the task's own reviewer setting. Never another
CLI after a refusal (AGENTS.md "Nothing that risks a ban"): the worker's `reviewed --go-ahead` starts the same reviewer.
The Assistant's `review-more` on a must-fix card takes the same path, only as #617's rules let it add a round itself
(Rounds the Assistant may add, its rounds used, it decides the task's questions: assistant_grant), one per hand-in; never
on an unreviewed one, whose reviewer's retry after an error is the person's alone (assistant_may).
Nothing here starts, types into or reads an agent itself."""

import re
import shlex

from .base import Fail

FINDING_MAX = 110   # the card's line stays under the service's 200 characters (service/next.ts waitsWhy)
RISK_MAX = 70
UNREVIEWED, MUST_FIX = "unreviewed", "must_fix"
WORDS = "Review again"   # the card's button: the person's words, as review_decide.CHOICES are
# "Must fix:" as reviewer.md asks for it (a heading, a bold label), never the verdict line ("Verdict: must fix")
MUST = re.compile(r"^[\s*_`>#-]*must[\s-]*fix\s*[*_`]*\s*:?\s*[*_`]*\s*(.*)$", re.I)
END = re.compile(r"^[\s*_`>#-]*(follow[\s-]*ups?|verdict|risky[\s-]+change)\b", re.I)
ITEM = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(.*\S)")
NONE = re.compile(r"^(none|nothing|no findings?)\b", re.I)


def one_line(text, n):
    """Plain words in one line, markdown marks dropped, at most n characters."""
    text = re.sub(r"[*_`]+", "", " ".join(str(text or "").split())).strip(" -:.")
    return text if len(text) <= n else text[:n - 1].rstrip(" ,;:") + "…"


def must_fix(text):
    """The reviewer's "Must fix:" list: its items, in order (none found: [])."""
    out, inside = [], False
    for line in str(text or "").splitlines():
        m = MUST.match(line)
        if not inside and m and not re.match(r"^[\s*_`>#-]*verdict", line, re.I):
            inside = True
            rest = m.group(1).strip()
            if rest and not NONE.match(one_line(rest, 40)):
                out.append(rest)
            continue
        if not inside:
            continue
        if END.match(line):
            break
        i = ITEM.match(line)
        if i and not NONE.match(one_line(i.group(1), 40)):
            out.append(i.group(1))
    return out


def this_run(t):
    from .review_records import records
    since = t.get("started") or 0
    return [r for r in records(t) if (r.get("at") or 0) >= since]


def flagged(recs):
    """The newest risk a record of this run flagged, in one line, or None."""
    for r in reversed(recs):
        risk = r.get("risk")
        if isinstance(risk, dict) and risk.get("risky"):
            return one_line(risk.get("why") or "a risky change", RISK_MAX)
    return None


def hold(s, t, head, rec):
    """At ready (review_risk.policy): {"why": the card's line, "again": which case} when head is handed in unreviewed or
    with a must-fix still open, else None. rec: the record that speaks for head (review_risk.for_head)."""
    from . import review_without
    recs = this_run(t)
    risk = flagged(recs)
    tail = f" An earlier review flagged a risk: {risk}." if risk else ""
    w = review_without.holds(t)
    if w and not (rec and rec.get("head") == head):
        sha = str(w.get("sha") or head or "")[:7]
        return {"why": f"Not reviewed: its reviewer stopped with an error on {sha}.{tail}", "again": UNREVIEWED}
    last = recs[-1] if recs else None
    if not last or last.get("verdict") != "must_fix" or not head or last.get("head") == head:
        return None
    from . import review_decide
    if review_decide.covers(s, t, t.get("worktree"), head):
        return None   # #558: moved to a follow-up, said by its own line
    found = must_fix(last.get("text"))
    n = len(recs)
    times = "once" if n == 1 else "twice" if n == 2 else f"{n} times"
    open_ = (f"{len(found)} must-fix{'es' if len(found) > 1 else ''} still open: {one_line(found[0], FINDING_MAX)}"
             if found else "its last review's must-fix still open")
    return {"why": f"Reviewed {times}, {open_}.{tail}", "again": MUST_FIX}


def again_of(t):
    """Which case the task's Ready card offers Review again for, or None."""
    h = t.get("risk_held")
    return h.get("again") if t.get("state") == "ready" and isinstance(h, dict) and h.get("again") in (UNREVIEWED, MUST_FIX) else None


def upgrade(s, t):
    """A Ready card held before #673 (its risk_held has no "again": #548's words only): its line and Review again,
    worked out once from the same record, at the tick (tick_turn), so a hand-in already waiting gets them too."""
    h = t.get("risk_held")
    if t.get("state") != "ready" or not isinstance(h, dict) or "again" in h or not t.get("head") or h.get("head") != t["head"]:
        return
    from . import review_risk
    held = hold(s, t, t["head"], review_risk.for_head(s, t, t.get("worktree"), t["head"])) if review_risk.covered(s, t) else None
    if held:
        t["risk_held"] = {"head": t["head"], **held}
        t["waits_why"] = held["why"]
    else:
        t["risk_held"] = {**h, "again": None}   # nothing to offer: looked at once
    s.dirty = True


def worker_note(s, t, case, added, rounds, by="person"):
    from .launch import own_path
    cmd = f"{own_path()} reviewed {s.ref(t)} --folder {shlex.quote(s.loc['folder'])}"
    more = f" It added one review round: {rounds + 1} in all." if added else ""
    who = "The person pressed Review again on" if by == "person" else "Your Assistant asked for another review of"
    if case == UNREVIEWED:
        return (f"{who} {s.name(t)}'s card: they want it reviewed after all.{more} Run "
                f"`{cmd} --go-ahead \"{WORDS}\"`: Herdr starts your reviewer once more, the same one (never the other "
                "CLI), on your final commit. Wait for it, run reviewed again to record its findings, then run ready again. "
                "If it ends in an error again, ask the person with your question tool, saying what failed.")
    return (f"{who} {s.name(t)}'s card: its last review's must-fix is still open, and no "
            f"reviewer read your fix.{more} Run `{cmd}`: Herdr starts your reviewer on your final commit (what changed "
            "since the last reviewed commit, with that round's findings); wait for it, run reviewed again to record its "
            "findings, fix what it finds, then run ready again.")


def assistant_grant(s, t, labels):
    """The Assistant's review-more on a Ready card held with Review again: the round its settings let it add, by #617's
    own rules (overrides: its rounds are used, it decides the task's questions, within Rounds the Assistant may add),
    one per hand-in. -> the grant to keep. Fail, nothing changed: the card's Review again stays the person's."""
    from .commands import review_limits, rounds_used
    from .overrides import allowance, assistant_grants, grants
    from .review_decide import route
    from .base import now
    theirs = f"its Ready card waits for the person, who can press {WORDS} there. Nothing was added."
    _, rounds = review_limits(s, t)
    used = rounds_used(t)
    if used < rounds:
        raise Fail(f"{s.name(t)} has used {used} of {rounds} review rounds, so there is no round to add: {theirs}")
    if route(s, t) == "person":
        raise Fail(f"{s.name(t)}'s questions are the person's (its Who decides), so you add no round to it: {theirs}")
    n, _ = allowance(s, t)
    mine = len(assistant_grants(t))
    if mine >= n:
        raise Fail(f"The settings let you add {'no' if n == 0 else f'at most {n}'} review round{'' if n == 1 else 's'} "
                   f"to a task ({mine} added to {s.name(t)}): {theirs}")
    held = f"ready:{(t.get('risk_held') or {}).get('head') or t.get('head')}"
    if any(g.get("for") == held for g in grants(t)):
        raise Fail(f"{s.name(t)} already has a round added for this hand-in: {theirs}")
    return {"by": "assistant", "n": mine + 1, "of": n, "for": held, "at": now()}


def for_task(address, text, key):
    """The message send_or_hold just held for address, now held for task key too (news.hold's task=): it outlives its
    terminal and goes to the agent that restarts the task. Already sent (held_pass got there first): nothing to do."""
    from .news import held_messages
    with held_messages() as held:
        for x in held.get(address, []):
            if x.get("text") == text and not x.get("task"):
                x["task"] = key


def assistant_may(s, t, case):
    """Fail when the Assistant may not take this card's Review again at all: an unreviewed hand-in's reviewer ended in an
    error (maybe its provider refusing it), and starting it again is the person's alone (docs/agents-and-terms.md,
    review_records' --go-ahead): #617's rounds allow more review, never a retry after an error."""
    if case == UNREVIEWED:
        raise Fail(f"{s.name(t)}'s reviewer ended in an error, which can be its provider refusing it: only the person starts "
                   f"it again, with {WORDS} on its card. Nothing was added.")


def takes_more(args, labels):
    """review-more from the Assistant on a Ready card held with Review again: the card's own path (again), within
    its settings. -> True when it took it (False: review-more's own path, as before)."""
    from .overrides import kind
    from .store import open_store
    if kind(labels) != "assistant":
        return False
    with open_store(args, write=False) as s:
        if not again_of(s.find(args.id)):
            return False
    again(args, labels, by="assistant")
    return True


def cmd_review_again(args):
    """The person's Review again, on a Ready card that holds an unreviewed hand-in or an open must-fix."""
    from .launch import caller_labels
    from .overrides import kind
    labels = caller_labels()
    if kind(labels) != "person":
        raise Fail("Only the person asks for another review, with Review again on the task's card: say why in your chat "
                   "and end your turn.")
    again(args, labels)


def again(args, labels, by="person"):
    """Review again: one round through #617's paths when the rounds are used up (the person's own, or the Assistant's
    within its settings: assistant_grant), back to work, its worker told."""
    from .commands import add_round, back_to_work, review_limits, rounds_used, workers
    from .output import say, view
    from .store import open_store
    with open_store(args) as s:
        t = s.find(args.id)
        case = again_of(t)
        if not case:
            raise Fail(f"{s.name(t)} isn't waiting for you with an unreviewed hand-in or an open must-fix, so there is "
                       "nothing to review again. Nothing was changed.")
        on, rounds = review_limits(s, t)
        if by == "assistant":
            assistant_may(s, t, case)
        grant = assistant_grant(s, t, labels) if by == "assistant" else None
        added = False
        if rounds_used(t) >= rounds:
            # #617's person-only path when labels say it is the person (overrides.plan "direct"), else the Assistant's
            add_round(s, t, labels, why=WORDS, grant=grant)
            added = True
        if case == UNREVIEWED:
            t.pop("review_without", None)   # the person's hand-in without review is taken back by this
        # risk_held and risk_checked stay: the merge hold stands until ready judges the next hand-in again (policy)
        # or the person accepts it; asking for a review never lets the same unreviewed commit merge on its own
        back_to_work(s, t, "the person asked for another review" if by == "person" else "Shepherdr added a review round",
                     "Review again")
        note = worker_note(s, t, case, added, rounds, by)
        live = workers(s, t)
        told, kept, held = None, False, False
        from .news import hold, NO_AGENT, send_or_hold
        # never lost: held by the task's key (it outlives its terminal), and kept the same way when it can't go now
        r = send_or_hold(live[-1]["address"], note) if live else NO_AGENT
        if r == "sent":
            told = live[-1]["address"]
        elif r == "held":
            held = True
            for_task(live[-1]["address"], note, s.key(t))
        else:
            # its agent stopped, or hc refused the send: kept for its agent, or the one that restarts the task
            # (news.take_kept), as ask_closed keeps one
            hold(live[-1]["address"] if live else f"task:{s.key(t)}", note, "send", task=s.key(t))
            kept = True
        s.dirty = True
        v = view(s, t)
    end = (f"; told {told}." if told else
           "; its agent's input holds unsent words, so the message waits: it goes once they're sent or cleared, or to the "
           "agent that restarts the task." if held else
           "; its agent had stopped: the message goes to it once it is restarted." if r == NO_AGENT else
           "; its agent didn't take it just now: the message is kept and goes to it, or to the agent that restarts "
           "the task.")
    mine = f", added by you ({grant['n']} of {grant['of']})" if grant else ""
    say(args, {**v, "again": case, "added": added, "told": told, "delivered": "sent" if told else "queued",
               **({"by": by} if grant else {})},
        f"{s.name(t)} goes back for another review" + (f" ({rounds + 1} rounds now{mine})" if added else "") + end)
