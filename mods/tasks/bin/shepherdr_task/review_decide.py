"""When a task's review is used up: its one wait, and a must-fix moved to a follow-up (dmalis/shepherdr#558).

The final check (#5, review_records.py) runs at most FINAL_MAX times per task: after a final check's must-fix, the
worker's next `reviewed` has its fix checked once more, only what changed. Once that bound is reached and the review
still holds ready (a must-fix, no verdict, or a commit changed after the last check), Herdr opens the task's wait
itself, once per unanswered decision, with the findings in it (`wait`): a typed ask (its question, choices and
findings), answered as any typed ask (`shepherdr-task answer`). Who decides (#551, `route()`): the person (the default)
has it handed up at once (hand_up.py), a Needs you card with the findings and the three choices; the Assistant has it
as its typed wait, answered by it or handed up as it judges.

The deciding side (the person, in their own shell or through the Assistant) may move the must-fix to a follow-up issue:
`shepherdr-task answer <task> --wait <id> --follow-up <issue> ["<words>"]` records it on the task (`review_follow_up`), bound
to the task's commit then. Ready then takes that commit as it is (a restack or a clean merge of the base too), and its
card's details and its pull request's description name the follow-up (never the answer's words: those are the
worker's). A commit no reviewer read (a fix after the last final check) never merges on its own: the person's Accept
does (`unread`, review_risk.policy). A later commit needs a review, or a new decision: a new wait.

Nothing here starts, types into or reads an agent: it writes the task list (AGENTS.md "Nothing that risks a ban")."""

import re
import secrets

from .base import Fail, git, now

FINAL_MAX = 2          # final checks per task, ever (#558): the first, and one of its fix
FINDINGS_MAX = 1500    # of the findings in the wait's question (the whole of them: shepherdr-task show)
CHOICES = ("Add a review round", "Move it to a follow-up issue", "Turn Final check off for it")
# an issue as people write one: #548, 548, owner/repo#548, or its GitHub link
ISSUE = re.compile(r"^(?:#?\d+|[\w.-]+/[\w.-]+#\d+|https://github\.com/[\w.-]+/[\w.-]+/(?:issues|pull)/\d+)$")
MARK = "Must-fix moved to a follow-up"


# ---- the final check's bound ------------------------------------------------------------------------------------

def finals_used(t):
    from .review_records import finals
    return len(finals(t))


def final_left(t):
    """Whether one more final check may run on this task (#558: at most FINAL_MAX, ever)."""
    return finals_used(t) < FINAL_MAX


def nth(n):
    """"1 of 2", "2 of 2, the last": which final check this is."""
    return f"{n} of {FINAL_MAX}" + (", the last" if n >= FINAL_MAX else "")


# ---- the one wait -----------------------------------------------------------------------------------------------

def wait(s, t, what, findings=None, choices=None, person=False):
    """Review is used up and still holds ready: the task's wait, opened once per newest record (a second refusal of
    the same thing never opens another). what: why, in a few words ("the last final check found a must-fix on
    abc1234"). dmalis/shepherdr#730 (landing.py, When review isn't fully green: Ask me): choices (Merge anyway in
    place of Final check) and person (handed up to the person whoever decides). -> the ask (its id is the wait's)."""
    choices = tuple(choices or CHOICES)
    from .review_records import records
    from . import wait_record
    recs = records(t)
    key = (recs[-1].get("launch") if recs else None) or "none"
    a = t.get("ask") if isinstance(t.get("ask"), dict) else None
    w = wait_record.open_wait(t)
    if a and a.get("review") == key and w and w.get("id") == a.get("id") and not wait_record.answered(w):
        return a   # the same unanswered decision: quiet, the same wait
    # else a new one: none yet, or that one was answered or closed and the review still holds ready (a commit after
    # a follow-up, say): a decision the deciding side can reach, never a closed wait's id
    from .settings import review_limits
    from .review_ledger import rounds_used
    rounds = review_limits(s, t)[1]
    text = " ".join(str(findings if findings is not None else (recs[-1].get("text") if recs else "") or "").split())
    if len(text) > FINDINGS_MAX:
        text = text[:FINDINGS_MAX] + " (cut; all of them: shepherdr-task show " + s.ref(t) + ")"
    wid = secrets.token_hex(8)
    last = (f"merge it anyway (answer --wait {wid} --land merge)" if "Merge anyway" in choices else
            f"turn Final check off for it (answer --wait {wid} --final-check off \"<what to fix>\")")
    used = (f"{rounds_used(t)} of {rounds} rounds" if "Merge anyway" in choices else
            f"{rounds_used(t)} of {rounds} rounds and {finals_used(t)} of {FINAL_MAX} final checks")
    q = (f"Review is used up ({used}) and "
         f"{what}. Add a review round (answer --wait {wid} --review-more \"<what to fix>\"), move it to a follow-up issue "
         f"(answer --wait {wid} --follow-up <issue>), or {last}? One answer command each: the worker gets your words "
         "first, with the change." +
         (f" Its findings: {text}" if text else ""))
    theirs = person or route(s, t) == "person"
    ask = {"id": wid, "q": q, "choices": list(choices), "at": now(), "by": "herdr", "review": key,
           **({"person": True} if theirs else {})}   # dmalis/shepherdr#730: only the person's own answer lands it
    had = wait_record.open_ask(t)
    if had:
        had["outcome"] = {"how": "replaced", "at": ask["at"], "by": ask["id"]}
    wait_record.new_ask(t, ask)  # dmalis/shepherdr#591: an answered ask it replaces keeps its answer

    def settings():
        from .settings import settings_for
        return settings_for(s, t.get("space"))
    wait_record.open_typed(t, ask, settings=settings)
    # who decides (#551): the person has it handed up at once, its card the findings and the three choices; the
    # Assistant has it as its typed wait (its settings note: answer it, hand up what it can't settle)
    if theirs:
        from . import hand_up
        hand_up.mark([t], secrets.token_hex(4), f"Review is used up: {what}"[:120], why=text, choices=choices,
                     wait=ask["id"])
        from .overrides import bind_acts   # dmalis/shepherdr#617: its card's choices act on this wait
        bind_acts(t, ask["id"])
    s.dirty = True
    return ask


def route(s, t):
    """Who decides a used-up review: the task's Who decides (#551, what its brief said): "person" (the default) has
    it handed up at once; "assistant" leaves it the Assistant's typed wait, which its settings note says to answer
    itself, handing up only what it can't settle."""
    from .overrides import routes   # dmalis/shepherdr#617: the person's change while it runs counts at once
    return routes(s, t)


def asked_words(ask):
    """What the worker hears of the wait Herdr opened for it."""
    return (f" Herdr has handed it, with the findings, to whoever decides for this task (wait {ask['id']}): their answer "
            f"comes as a <shepherdr-answer wait=\"{ask['id']}\"> message (a round added, the must-fix moved to a follow-up "
            "issue, or Final check off). Don't ask for a round yourself.")


# ---- a must-fix moved to a follow-up ----------------------------------------------------------------------------

def follow_up(s, t, issue, words, by):
    """`answer --follow-up <issue>`: records the deciding side's choice on the task, bound to its commit now.
    -> the words for its worker. Fail when the task has no must-fix to move or no commit here."""
    issue = " ".join(str(issue or "").split())
    if not ISSUE.match(issue):
        raise Fail(f"--follow-up takes the issue the must-fix moves to: 548, '#548' (quoted: a shell drops a bare #548), "
                   f"owner/repo#548 or its GitHub link (got \"{issue}\"). Nothing was answered.")
    from . import review_records
    from .review_ledger import rounds_this_run
    if not review_records.on(t):
        raise Fail(f"{s.name(t)}'s rounds aren't recorded by Herdr, so ready never holds it for a must-fix: answer "
                   "without --follow-up. Nothing was answered.")
    fix = next((r for r in reversed(rounds_this_run(t)) if r.get("launch") and r.get("verdict") == "must_fix"), None)
    if not fix:
        raise Fail(f"{s.name(t)}'s reviewer found nothing that must be fixed in this run, so there is nothing to move to "
                   "a follow-up: answer without --follow-up. Nothing was answered.")
    wt = t.get("worktree")
    ok, head, _ = git(wt, "rev-parse", "HEAD") if wt else (False, "", "")
    if not ok or not head:
        raise Fail(f"{s.name(t)}'s worktree isn't here, so Herdr can't say which commit ready may take. Nothing was "
                   "answered.")
    words = " ".join(str(words or "").split())   # kept whole (dmalis/shepherdr#598)
    t["review_follow_up"] = {"issue": issue, "head": head, "on": fix.get("head"), "launch": fix.get("launch"),
                             "words": words, "by": by, "at": now()}
    t.pop("review_out", None)
    s.dirty = True
    return (f"{words + ' ' if words else ''}(Herdr recorded it: the must-fix its reviewer found on "
            f"{str(fix.get('head') or '')[:7]} moves to follow-up {issue}, so ready takes commit {head[:7]} as it is. Say "
            f"ready, naming {issue} in --details; a newer commit needs its own review.)")


def moved(t):
    """The follow-up recorded in this run, or None."""
    f = t.get("review_follow_up")
    return f if isinstance(f, dict) and f.get("head") and (f.get("at") or 0) >= (t.get("started") or 0) else None


def covers(s, t, wt, head, carried=None):
    """The deciding side moved the must-fix to a follow-up on head, on a commit Herdr's restack made it from, or on one
    that carries over to it (a clean merge of the base)."""
    f = moved(t)
    if not f or not head:
        return False
    from . import review_ledger
    if head == f["head"] or head in review_ledger.moved_reviewed(t, {f["head"]}):
        return True
    import os
    return bool(wt) and os.path.isdir(wt) and bool((carried or review_ledger.carried_over)(s, t, wt, {f["head"]}, head))


def note(t):
    """The plain line for its card's details and its pull request's description, or None."""
    f = moved(t)
    if not f:
        return None
    who = {"assistant": "its Assistant", "person": "the person"}.get(f.get("by"), "the deciding side")
    # public (a pull request's description): the issue, the commit and who, never the answer's own words, which
    # stay with the task and its worker
    return f"{MARK}: {f['issue']}. Its reviewer's must-fix on {str(f.get('on') or '')[:7]} was moved there by {who}."


# #558: a follow-up hands in a commit a reviewer never read (a fix after the last final check): its risk is no one's
UNREAD = ("Waits for you to merge it: its must-fix was moved to a follow-up ({issue}), and the commit it hands in has "
          "changes no reviewer read")


def unread(t, head):
    """The merge hold's words when the follow-up covers head but its commit isn't the one the reviewer read, else
    None (review_risk.policy)."""
    f = moved(t)
    if not f or not f.get("on") or f["head"] == f["on"]:
        return None
    from . import review_ledger
    if f["head"] in review_ledger.moved_reviewed(t, {f["on"]}):
        return None
    return UNREAD.format(issue=f["issue"]) + "."


def with_note(text, t, bullet=True):
    """text with the follow-up line added once (as a details bullet, or a paragraph)."""
    line = note(t)
    if not line or line in str(text or ""):
        return text
    text = str(text or "").rstrip()
    if bullet:
        return f"{text}\n- {line}" if text else f"- {line}"
    return f"{text}\n\n{line}" if text else line
