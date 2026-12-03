"""VISION promise 7: what a hand-in leaves unproven, worked out here from the task's record, never left to its worker,
and kept as t["unproven"]: its review and proof at ready (keep), its checks at the hand-in and again once done, when
its pull request's checks are known (checks). Its card, the chat's merged line, its Assistant's done news and
`show --evidence` read that list; a worker's own words stay in its summary and details, beside it."""

import os

from . import proof_hold, review_ledger, review_without
from .merge_gate import in_base
from .settings import review_limits

CHECK = "Check not run: "


def review(s, t):
    wt = t.get("worktree") if t.get("mode") == "worktree" else None
    if not review_ledger.rounds_this_run(t):
        if wt and review_ledger.artifact_rounds(t) and in_base(s, t):
            return None   # research: no commits of its own, its artifact had its round
        why = ("Review is off" if not review_limits(s, t)[0] else
               "its reviewer was refused" if review_without.holds(t) else "no review round ran")
        return f"Not reviewed: {why}"
    head = t.get("head")
    if wt and head and os.path.isdir(wt) and not review_ledger.covered(s, t, wt, head):
        return f"Not reviewed: the last fix (commit {head[:7]}) came after the last review round"


def keep(s, t):
    proof = None if t.get("proof") else f"No proof: {'none attached' if proof_hold.asked(s, t) else 'Proof is off'}"
    t["unproven"] = [x for x in (review(s, t), proof) if x]


def checks(t, done=False):
    """Its check lines anew. Not done, a pull request's checks are still to come (its card shows them live)."""
    pr = t.get("pr") or {}
    runs = pr.get("runs") or []
    if not pr.get("number"):
        got = ["no GitHub checks, as it has no pull request"]
    elif not done:
        got = []
    else:
        got = [f"{r['n']} ({'skipped' if r['s'] == 'skipped' else 'not finished'})" for r in runs
               if r["s"] in ("skipped", "queued", "running")]
        if not got and pr.get("checks") != "passed" and not any(r["s"] in ("passed", "failed") for r in runs):
            got = ["no GitHub check was seen to finish"]
    t["unproven"] = [x for x in t.get("unproven") or [] if not x.startswith(CHECK)] + [CHECK + x for x in got]
