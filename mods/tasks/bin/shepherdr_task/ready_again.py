"""A Ready task whose agent pushed a fix is told to say ready again (dmalis/shepherdr: Needs you only when it's yours).

A Ready task's failed checks go to its agent (ghnews.pr_news()), and that turn takes it back to Working
(tick.back_pass()). The agent fixes them, pushes its branch itself and ends its turn without running ready: the task
stayed Working with a quiet agent (tick.settle_back() takes it back to Ready only at the commit it said ready on), a
wait under Needs you with its agent's last line, until someone told it to say ready again. Now its agent hears it from
Herdr, once per commit, as GitHub news: ready then hands it in with every check it makes (review rounds, proof), and
Merge does the rest. Nothing is said to the person."""

import os

from .agents import last_question
from .base import git, now
from .news import news_send


def due(s, t, v):
    """The new commit its agent pushed while it was back at work from Ready, when it should say ready again now:
    its agent rests and asked nothing, its worktree is clean at that commit, and GitHub shows it as the pull
    request's head. Else None."""
    pr = t.get("pr") or {}
    if t.get("state") != "running" or not (t.get("back") or {}).get("auto") or t.get("stopped_by") or t.get("kept_open"):
        return None
    from .wait_record import open_ask
    if open_ask(t):
        return None  # Stalls 2d: it asked its Assistant (shepherdr-task ask) and waits on that answer, not on its ready
    head = (v or {}).get("headRefOid") or ""
    if (v or {}).get("state") != "OPEN" or not head or head == t.get("head") or pr.get("again_told") == head:
        return None
    wt = t.get("worktree") if t.get("mode") == "worktree" else None
    if not wt or not os.path.isdir(wt):
        return None
    ok, here, _ = git(wt, "rev-parse", "HEAD")
    if not ok or here != head or git(wt, "status", "--porcelain", "--untracked-files=no")[1]:
        return None
    return head


def green(s, t, v, word, pr=None):
    """Stalls 2d (docs/specs/typed-asks.md, item 4): a Working task whose open pull request is green at a commit its
    worker hasn't said ready on, its worktree clean there, and whose only wait is one Shepherdr inferred from its quiet
    worker (no typed ask): the incident's shape, where the pull request waited hours on prose. The commit, else None.
    Once per commit (pr.green_told), and never where due() speaks (a task back from Ready by itself). pr: one its
    worker opened itself before ready (pr_seen), else the task's own."""
    from . import wait_record
    pr = pr or t.get("pr") or {}
    if t.get("state") != "running" or t.get("stopped_by") or t.get("kept_open") or word != "passed":
        return None
    head = (v or {}).get("headRefOid") or ""
    if (v or {}).get("state") != "OPEN" or not head or head == t.get("head") or head in (pr.get("green_told"), pr.get("again_told")):
        return None
    w = wait_record.open_wait(t)
    if not w or w.get("kind") != "reply" or w.get("typed") or wait_record.open_ask(t) or t.get("own_work"):
        return None  # own_work: a background job of its own runs (news_pass keeps it): Working, not waiting
    wt = t.get("worktree") if t.get("mode") == "worktree" else None
    if not wt or not os.path.isdir(wt):
        return None
    ok, here, _ = git(wt, "rev-parse", "HEAD")
    if not ok or here != head:
        return None
    ok, dirty, _ = git(wt, "status", "--porcelain", "--untracked-files=no")
    if not ok or dirty:
        return None  # a status git couldn't read is no clean worktree
    return head


def green_nudge(s, t, v, report, word, problem=None, pr=None):
    """Tells its resting worker once per commit (green()) that its pull request is green and waits on its ready, or on a
    typed ask: prose becomes one typed command. True when told. Never merges anything itself: only its ready does."""
    if problem:
        return False
    head = green(s, t, v, word, pr)
    if not head:
        return False
    from .ghnews import attr, esc, resting
    k = resting(s, t)
    if not k or last_question(t, k.get("address")):
        return False  # a question in plain words keeps today's path: its Assistant answers it (shepherdr-task answer)
    pr = pr or t["pr"]
    text = (f"GitHub news on pull request #{pr.get('number')} ({pr.get('url') or ''}): every check passed at your commit "
            f"{head[:9]}, but the task is still Working and merges only after you run your ready command. If your "
            f"work is done, run it now with your summary. If you need an answer first, ask it with your shepherdr-task ask "
            f"command and end your turn. If you are still on it, carry on.")
    if not news_send(k["address"], f'<shepherdr-github task="{attr(s.ref(t))}" pr="{pr.get("number")}">{esc(text)}</shepherdr-github>'):
        return False
    pr["green_told"] = head
    t["handed_at"] = now()
    s.dirty = True
    report.setdefault("github", []).append({"task": s.ref(t), "green": head[:9], "to": k["address"]})
    return True


def green_seen(s, t, report):
    """Stalls 2d: green() for a pull request its worker opened itself and hasn't said ready on (pr_seen, tick.seen_pr()):
    read only while its worker rests on a wait Shepherdr inferred, at most once a PR_EVERY. True when told."""
    from . import wait_record
    from .base import PR_EVERY
    from .github import checks_state, pr_view
    seen, w = t.get("pr_seen"), wait_record.open_wait(t)
    if (t.get("pr") or not seen or t.get("state") != "running" or not w or w.get("kind") != "reply" or w.get("typed")
            or wait_record.open_ask(t) or t.get("own_work") or now() - (seen.get("checked") or 0) < PR_EVERY):
        return False
    seen["checked"] = now()
    s.dirty = True
    v = pr_view({"pr": seen})
    if not v:
        return False
    # no checks yet is never green here: whether some will still come is read for its own pull request only
    return green_nudge(s, t, v, report, checks_state(v, not v.get("statusCheckRollup")), pr=seen)


def failed_checks(v):
    """Its failing checks as news lines ("- Check "x" failed: url"), cut off ones said so (cutoff.read())."""
    from . import cutoff
    from .github import BAD
    lines = []
    for c in (v or {}).get("statusCheckRollup") or []:
        if (c.get("conclusion") or c.get("state") or "").upper() in BAD - {"CANCELLED"}:  # a cancel as pr_news()
            name, url = c.get("name") or c.get("context") or "A check", c.get("detailsUrl") or c.get("targetUrl") or ""
            lines.append(f"- Check \"{name}\" {cutoff.said(c)}: {url}")
    return lines


def nudge(s, t, v, report, problem=None):
    """Tells its resting agent once (due()) to run its ready command again. True when told. problem (pr_problem()):
    a failed check on its new commit is told with it, to fix first (a Working task's news isn't passed on otherwise:
    ghnews.pr_news()); any other problem is not its agent's to hear here."""
    head = due(s, t, v)
    if not head:
        return False
    failed = failed_checks(v) if problem else []
    if problem and not failed:
        return False
    from .ghnews import attr, esc, resting
    k = resting(s, t)
    if not k or last_question(t, k.get("address")):
        return False
    pr = t["pr"]
    if failed:
        text = (f"GitHub news on pull request #{pr.get('number')} ({pr.get('url') or ''}): your new commit {head[:9]} "
                "is on it, and a check failed there:\n" + "\n".join(failed) + "\nThe task is still Working since you "
                "went back to work. Fix it if your change caused it (say so in one line if it is outside your change), "
                "push, then run your ready command again: the task merges only after that.")
    else:
        text = (f"GitHub news on pull request #{pr.get('number')} ({pr.get('url') or ''}): your new commit {head[:9]} "
                "is on it, but the task is still Working since you went back to work, and it merges only after you run "
                "your ready command again. If your fix is done, run it now with your summary (ready waits for the "
                "checks itself). If you are still on it, carry on.")
    if not news_send(k["address"], f'<shepherdr-github task="{attr(s.ref(t))}" pr="{pr.get("number")}">{esc(text)}</shepherdr-github>'):
        return False
    pr["again_told"] = head
    t["handed_at"] = now()
    s.dirty = True
    report.setdefault("github", []).append({"task": s.ref(t), "ready_again": head[:9], "to": k["address"]})
    return True
