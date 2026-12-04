"""The reviewer's risk line holds an automatic merge (dmalis/shepherdr#266; docs/specs/review-risk-final-check.md).

Each reviewer Herdr starts (review_records.py) ends its answer with a risk line, then its verdict: "Risky change: yes,
<why>" when merging it with no person looking could do harm, else "Risky change: no". It is required: a record whose
prompt asked for it and has none counts as a yes. When Merge would merge on its own (on its own, after checks), a yes
on the record that speaks for the commit ready takes waits for the person instead, as Merge "ask me first" does, and
the card says why. The person's own Accept merges it. As proof_hold.py does for a missing proof.

Bound to the exact head: ready judges `t["head"]` (the commit it pushes) and keeps it (`risk_checked`); a merge call at
any other commit is held (merge_hold, in merge_guard.pr_merge), so a commit no record spoke for never merges on an older one's word.

Only tasks whose rounds are their reviewer's own records (review_records.on) with Review on; nothing else changes.
"""

import os

from .settings import review_limits

WHY = "Waits for you to merge it: its reviewer marked it a risky change"
NO_LINE = "Waits for you to merge it: its reviewer gave no risk line, which is required, so it counts as risky"
MOVED = ("Waits for you to merge it: its pull request is at another commit than the one its reviewer's risk line was "
         "read for at ready")
WAIVED = ("Waits for you to merge it: one of its reviewers was skipped on your word, so not every reviewer judged its "
          "risk")
TOLD = " It won't merge on its own: the person reads it and merges it from its card."
HELD = "Waits for your Accept: its reviewer's risk line holds a merge on its own"


def covered(s, t):
    """This task's merge reads its reviewer's risk line: reviewer records, Review on."""
    from . import review_records
    if not review_records.on(t):
        return False
    return bool(review_limits(s, t)[0])


def for_head(s, t, wt, head):
    """The reviewer record (this run's) that speaks for head's risk: the newest whose commit is head, Herdr's own
    restack of it or one that carries over to it; else this run's newest. Its risk line judges the task's whole change
    (the prompt says so), so a newer record replaces an older one's word (a re-review resets it), and a fix or a rewrite
    no round read never drops a yes: it holds until a reviewer says no for the whole change. A no vouches for nothing
    new, and nothing holds an unreviewed last fix after it either, as before (Final check is the way to have it read).
    None: no record."""
    from . import review_ledger
    from .review_records import records
    since = t.get("started") or 0
    recs = [r for r in records(t) if r.get("head") and (r.get("at") or 0) >= since]
    here = bool(wt) and os.path.isdir(wt)
    for r in reversed(recs):
        h = r["head"]
        if h == head or head in review_ledger.moved_reviewed(t, {h}) or (here and review_ledger.carried_over(s, t, wt, {h}, head)):
            return r
    return recs[-1] if recs else None


def hold_words(rec):
    """Why this record holds an automatic merge, or None. A record from before the risk line (its prompt never asked:
    no "risk" key) holds nothing. dmalis/shepherdr#730: a round with a reviewer skipped on the person's word holds."""
    if rec and rec.get("waived"):
        return WAIVED + "."
    if not rec or "risk" not in rec:
        return None
    r = rec["risk"]
    if not isinstance(r, dict):
        return NO_LINE + "."
    if r.get("risky"):
        return WHY + (f": {r['why']}" if r.get("why") else "") + "."
    return None


def policy(s, t, merge):
    """The merge policy ready goes by: "ask" where Merge would merge on its own ("auto", "checks") and the record for
    its head says risky (or gave no line); else Merge's own. Keeps t["risk_held"] ({head, why}) while it holds, and
    t["risk_checked"]: the head ready read the line for (merge_hold)."""
    if not covered(s, t) or not t.get("head"):
        for k in ("risk_held", "risk_checked"):
            t.pop(k, None)
        return merge
    head = t["head"]
    rec = for_head(s, t, t.get("worktree"), head)
    from .review_without import RISK, UNREVIEWED_HOLD, by_herdr, holds
    if holds(t, head) and not (rec and rec.get("head") == head):
        # dmalis/shepherdr#548: handed in without review: no reviewer judged its risk, so the person merges it
        t["risk_checked"] = head
        t["risk_held"] = {"head": head, "why": (UNREVIEWED_HOLD if by_herdr(holds(t)) else RISK) + "."}
        return "ask" if merge in ("auto", "checks") else merge
    from . import review_decide
    unread = review_decide.unread(t, head) if review_decide.covers(s, t, t.get("worktree"), head) else None
    if unread:
        # dmalis/shepherdr#558: a must-fix moved to a follow-up on a commit no reviewer read: the person merges it
        t["risk_checked"] = head
        t["risk_held"] = {"head": head, "why": unread}
        return "ask" if merge in ("auto", "checks") else merge
    from .review_slots import cli, skipped
    gone = skipped(t)
    if gone:
        # dmalis/shepherdr#730: a reviewer skipped on the person's word that hasn't judged the change since: later rounds
        # by the others never vouch for what it missed, so the person merges it
        t["risk_checked"] = head
        t["risk_held"] = {"head": head, "why": f"{WAIVED} ({' and '.join(cli(a) for a in gone)})."}
        return "ask" if merge in ("auto", "checks") else merge
    if not rec or "risk" not in rec:
        # no record asked for the line (one from before it, or none): nothing new holds it, here or at the merge
        for k in ("risk_held", "risk_checked"):
            t.pop(k, None)
        return merge
    t["risk_checked"] = head
    why = hold_words(rec)
    if not why:
        t.pop("risk_held", None)
        return merge
    # kept whatever Merge says: an Accept the person gave an earlier commit (merge_asked, dequeued) never takes it
    t["risk_held"] = {"head": head, "why": why}
    return "ask" if merge in ("auto", "checks") else merge


def merge_hold(t, head, accept=False):
    """At GitHub's merge call itself (merge_guard.pr_merge, the one merge guard): a merge Herdr makes on its own at
    another commit than the one ready read the risk line for is held, but Herdr's own restack of it (moved_heads, the
    same reviewed work on a new base). -> the wait's words, or None. The person's own Accept merges what they
    accepted. A risk ready held (risk_held) holds every merge Herdr makes on its own, whoever asks for it (a re-queue
    too), until the person's Accept."""
    if accept:
        accepted(t, head)
        return None
    if t.get("risk_held"):
        t.pop("auto_merge", None)
        t["waits_why"] = t["risk_held"].get("why") or WHY + "."
        return HELD
    checked = t.get("risk_checked")
    if not checked or not head or head == checked:
        return None
    from .review_ledger import moved_reviewed
    if head in moved_reviewed(t, {checked}):
        return None
    # parked, an explicit wait (merge_gate.merge_waits): its card says why; the person's Accept merges it
    t.pop("auto_merge", None)
    t["waits_why"] = MOVED + "."
    return HELD


def accepted(t, head=None):
    """The person's Accept (merge_gate._merge_now with accept, before anything can wait): theirs to merge, the risk
    taken. The commit they accepted becomes the one judged, so a later pass (checks done, a re-queue) merges that very
    commit, and nothing else."""
    if not t.get("risk_checked") and not t.get("risk_held"):
        return
    t.pop("risk_held", None)
    head = head or t.get("head")
    if head:
        t["risk_checked"] = head


def card_words(t):
    """The card's why while it holds, else None."""
    return (t.get("risk_held") or {}).get("why")
