"""A rebase onto the base that Herdr asked for, and the review round before it (dmalis/shepherdr#398).

Herdr tells a task's agent to rebase when its branch collides with its base's newest (SHEP-320). A rebase that only
replays the task's commits keeps their round (commands.carried_over: the same own changes against the base); a line
changed to resolve a conflict is new code nobody reviewed, so while rounds are left ready asks for a round. Before,
that round was a whole new review (the reviewed commit is off the branch, so ready gave no "since" range) and Herdr's
ask to rebase never said a round might follow. Now the ask says it, and ready's refusal names the range-diff of the
reviewed commits against the rebased ones: the round reviews just what the rebase changed."""

from .base import git

REVIEWED = ("report", "pass", "changes")  # as commands.REVIEWED (recorded rounds)


def rounds_left(s, t):
    """(rounds used, rounds left) when review is on for this task and its brief taught `reviewed`, else None."""
    from . import settings
    on, rounds = settings.review_limits(s, t)
    if not on or not t.get("review_gate"):
        return None
    used = sum(1 for r in t.get("reviews") or [] if r.get("result") in REVIEWED)
    return used, max(rounds - used, 0)


def ask_words(s, t):
    """What Herdr's ask to rebase adds for a task with a recorded round and a round left: what the rebase does to it."""
    got = rounds_left(s, t) if s is not None and t is not None else None
    if not got or not got[0] or not got[1]:
        return ""
    return (" A rebase that only replays your commits keeps your review round; a line you change to resolve a conflict "
            "is new code, so ready then asks for a round of just that (it names the git range-diff to review).")


def since_words(s, t, wt, rounds, head):
    """ready's refusal, when the newest round's commit is off the branch (rebased since): the range-diff that shows only
    what the rebase changed in the reviewed commits, else ""."""
    from .github import base_tip_ref
    last = next((r["head"] for r in reversed(rounds) if r.get("head")), None)
    if not (wt and head and last) or git(wt, "merge-base", "--is-ancestor", last, head)[0]:
        return ""
    ref = base_tip_ref(s, t)
    if not ref:
        return ""
    ok_old, old, _ = git(wt, "merge-base", last, ref)
    ok_new, new, _ = git(wt, "merge-base", head, ref)
    if not (ok_old and old and ok_new and new):
        return ""
    return (f" Since round on {last[:7]}, your branch was rebased: have only what the rebase changed reviewed (git range-diff "
            f"{old[:7]}..{last[:7]} {new[:7]}..{head[:7]}: your commits as reviewed, against them now, with any conflict "
            "resolutions), with that round's findings.")
