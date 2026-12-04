"""Handing in unreviewed after a reviewer its provider refused (dmalis/shepherdr#548).

When a task's reviewer ends in an error before its findings (which can be its provider refusing it: a limit, a sign-in,
a content filter), Herdr never starts it again on its own nor moves the review to the other CLI (docs/agents-and-terms.md,
"A reviewer its provider refused"): its worker asks the person. The person may say to try again (`reviewed --go-ahead
"<their own words>"`, their own command in their own terminal since #750; since #578 a dispute's --report never counts) or to hand it in without review. That second answer had no path: ready refused a final commit with
no round, and the Assistant switched Review off for the task by hand.

Now the refused launch is recorded as refused (its row: `refused`), and `reviewed --without "<the person's words>"`
records the person's choice on the task (`review_without`): ready then takes the final commit with no round, its pull
request's description and its card's details say plainly that no review ran and why, and it never merges on its own
(no reviewer judged its risk: the person merges it from its card). Only after a refused launch, so it is never a way
around a review that could run; a reviewer's own must-fix verdict on the final commit still refuses ready.

No provider contact: nothing starts, nothing is retried."""

from .base import Fail, now

MARK = "No review ran"
RISK = "Waits for you to merge it: no review ran (its reviewer was refused), so no reviewer judged its risk"
# dmalis/shepherdr#920: Herdr's own record, when no reviewer could run on it (review_fallback): said as that, never
# as the person's word
UNREVIEWED = "Not reviewed"
HERDR = "shepherdr"   # review_without["by"] when it is Herdr's own record, never the person's word
UNREVIEWED_HOLD = "Waits for you to merge it: not reviewed, since no reviewer could run on it"


def refused(t):
    """The newest code-round launch, when it ended in an error (maybe its provider refusing it), else None."""
    from .review_records import launches
    last = next((x for x in reversed(launches(t)) if not x.get("design")), None)
    if last and last.get("round_id"):
        return None   # dmalis/shepherdr#730: one of several reviewers: its round keeps it (review_slots.py)
    if last and last.get("passing"):
        return None   # dmalis/shepherdr#920: an error known not to be a refusal: Herdr's own next step (review_fallback)
    # dmalis/shepherdr#741: a start hc never confirmed may have begun and been refused: the person's too
    return last if last and last.get("state") == "failed" and last.get("why") in ("an error", "unconfirmed") else None


def unreviewed(s, t, row, why):
    """dmalis/shepherdr#920: no reviewer is left to try on row's commit (review_fallback.ended): Herdr's own record of
    handing it in unreviewed, with why. Nothing waits for a go-ahead; its merge stays the person's (risk_hold)."""
    t["review_without"] = {"at": now(), "head": row.get("sha"), "by": HERDR, "why": why, "launch": row.get("id")}
    s.dirty = True


def holds(t, head=None):
    """The person's hand-in without review for this run of the task, or None. head: the commit it would hand in; Herdr's
    own "Not reviewed" record (dmalis/shepherdr#920) holds only for the commit no reviewer could run on."""
    w = t.get("review_without")
    mine = isinstance(w, dict) and (w.get("at") or 0) >= (t.get("started") or 0)
    return w if mine and not (head and by_herdr(w) and w.get("head") != head) else None


def by_herdr(w):
    """Whether a hand-in without review is Herdr's own "Not reviewed" record (#920), not the person's word."""
    return isinstance(w, dict) and w.get("by") == HERDR


def hand_in(s, t, head, words, out):
    """`reviewed --without "<the person's words>"`: records it. -> the words for the worker. Fail when no reviewer was
    refused (nothing to hand in around) or no words were given."""
    words = " ".join(str(words or "").split())   # the person's words, kept whole (dmalis/shepherdr#598)
    if not words:
        raise Fail("--without takes the person's own words, as they said to hand it in without review "
                   "(e.g. --without \"Ready without review\").")
    row = refused(t)
    if not row:
        raise Fail(f"{s.name(t)}'s reviewer wasn't refused (its last start didn't end in an error), so there's no review to "
                   "hand in without: run reviewed to have it reviewed. Only the person turns Review off for a task.")
    t["review_without"] = {"at": now(), "head": head, "words": words, "launch": row.get("id"), "agent": row.get("agent"),
                           "sha": row.get("sha")}
    s.dirty = True
    out.update(without=True, head=head)
    return (f"{s.name(t)}: recorded the person's word to hand it in without review (\"{words}\"), after your reviewer "
            f"{row.get('name')} ended in an error on {str(row.get('sha') or '')[:7]}. It uses no round. Say ready: its card "
            "and its pull request's description say that no review ran and why, and it waits for the person to merge it.")


def note(t):
    """The plain line for its card's details and its pull request's description, or None."""
    w = holds(t)
    if not w:
        return None
    if by_herdr(w):
        return f"{UNREVIEWED}: {w.get('why')} on commit {str(w.get('head') or '')[:7]}."
    if w.get("slots"):
        # dmalis/shepherdr#730: several reviewers, none of which gave its findings: each one's own outcome, the commit
        # they were started on, and a risk an earlier round of this run found
        return (f"{MARK}: none of its reviewers gave its findings on commit {str(w.get('sha') or '')[:7]} ({w['slots']}), "
                f"and the person said to hand it in without review: “{w.get('words')}”."
                + (f" An earlier round said it is risky: {w['risk']}." if w.get("risk") else ""))
    cli = {"codex": "Codex", "claude": "Claude Code"}.get(w.get("agent"))
    who = f"its {cli} reviewer" if cli else "its reviewer"
    return (f"{MARK}: {who} ended in an error before its findings (which can be its provider refusing it), and the "
            f"person said to hand it in without review: “{w.get('words')}”.")


def with_note(text, t, bullet=True):
    """text with the no-review line added once (as a details bullet, or a paragraph); dmalis/shepherdr#730: and each
    reviewer's outcome, when the task had several (review_slots.note)."""
    from .review_slots import note as slots_note
    text = stale_out(text, t)
    for line in (note(t), slots_note(t)):
        text = _add(text, line, bullet)
    return text


def refresh(s, t):
    """Review round 3: a task with several reviewers keeps its card's details current as each `reviewed` changes its
    rounds, so the card (the service shows the details as kept) never says an older round's pass beside a newer
    round's refusal, or "No review ran" after a round ran. The final check's finding: a first review too, on a card
    with no details yet, gets each reviewer's outcome (ready's --details replaces them, with the line added again)."""
    from .review_slots import several
    if not several(t):
        return
    d = t.get("details") or ""
    new = with_note(d, t) or None
    if new == (d or None):
        return
    if new:
        t["details"] = new
    else:
        t.pop("details", None)
    s.dirty = True


def stale_out(text, t):
    """dmalis/shepherdr#730: text without Herdr's own review lines from an earlier hand-in (its "No review ran" line
    once a round was recorded since, an older "Reviewers (round …" line): each hand-in says what holds now."""
    from .review_slots import note as slots_note, several
    if not text or not several(t):
        return text   # one reviewer: as before
    keep = {note(t), slots_note(t)}
    out = []
    for line in str(text).split("\n"):
        bare = line[2:] if line.startswith("- ") else line
        if bare not in keep and (bare.startswith(MARK + ":") or bare.startswith(UNREVIEWED + ":") or bare.startswith("Reviewers (round ")):
            continue
        out.append(line)
    return "\n".join(out)


def _add(text, line, bullet):
    if not line or line in str(text or ""):   # review round 2: this hand-in's own line, not any "No review ran"
        return text
    text = str(text or "").rstrip()
    if bullet:
        return f"{text}\n- {line}" if text else f"- {line}"
    return f"{text}\n\n{line}" if text else line
