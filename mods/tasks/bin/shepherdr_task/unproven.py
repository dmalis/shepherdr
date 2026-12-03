"""VISION promise 7: what a hand-in leaves unproven, worked out here from the task's record, never left to its worker,
and kept as t["unproven"]: its review and proof at ready (keep), its checks at the hand-in and again once done, when
its pull request's checks are known (checks). Its card, the chat's merged line, its Assistant's done news and
`show --evidence` read that list; a worker's own words stay in its summary and details, beside it."""

import os

from . import pre_ready, proof_hold, review_without
from .merge_gate import in_base
from .review_ledger import artifact_rounds, COUNTED, outcome_of, rounds_this_run, speaks
from .settings import review_limits

CHECK = "Check not run: "


def review(s, t):
    wt, head = t.get("worktree") if t.get("mode") == "worktree" else None, t.get("head")
    # a round no reviewer judged (no verdict) reviewed nothing (#832)
    rounds = [r for r in rounds_this_run(t) if outcome_of(r) in COUNTED]
    if not rounds:
        if wt and artifact_rounds(t) and in_base(s, t):
            return None   # research: no commits of its own, its artifact had its round
        why = ("review was off" if not review_limits(s, t)[0] else
               "its reviewer was refused" if review_without.holds(t) else "no review round ran")
        return f"Not reviewed: {why}"
    if wt and head and os.path.isdir(wt) and not any(speaks(s, t, wt, r.get("head"), head) for r in rounds):
        return f"Not reviewed: the last fix (commit {head[:7]}) came after the last review round"


def keep(s, t):
    proof = None if t.get("proof") else f"No proof: {'none attached' if proof_hold.asked(s, t) else 'none was asked for'}"
    why = t.get(pre_ready.UNRUN)
    sized = f"Not checked before ready, only by GitHub: {why}" if why else None
    t["unproven"] = [x for x in (review(s, t), proof, sized) if x]


def checks(t, done=False):
    """Its check lines anew. Not done, a pull request's checks are still to come (its card shows them live)."""
    pr = t.get("pr") or {}
    runs = pr.get("runs") or []
    got = [] if pr.get("number") else ["no GitHub checks, as it has no pull request"]
    if done and pr.get("number"):
        got = [f"{r['n']} ({'skipped' if r['s'] == 'skipped' else 'not finished'})" for r in runs
               if r["s"] in ("skipped", "queued", "running")] if runs else ["no GitHub check was seen to finish"]
    t["unproven"] = [x for x in t.get("unproven") or [] if not x.startswith(CHECK)] + [CHECK + x for x in got]
