"""A task's issues, carried into its pull request (dmalis/shepherdr#298, #347).

A task names the issues its work is part of: `ready --issue <n>` (explicit; replaces the rest, `--issue ""` names none),
else its brief's own `Issues: #a #b` line, plus the issue its Triage fix is linked to. Ready writes a `Part of #n` line
for each into its pull request's description: at the top of Shepherdr's own part, of an agent's `--pr-body`, or of an
open one a person or an agent wrote (only the lines it lacks: nothing is ever taken out). The top, so no code block can
hold it: GitHub, the fork check and the install read the same line. Nothing changes for a task that names no issue.

`tasks.issue_required: true` in the settings file (Everywhere, or the repo's own) makes ready refuse a pull request that
would name no issue, before anything is pushed: the install never has to find or open one after the merge (feedback
a76d11cd87). Ready never opens an issue itself: its agent checks for one already on it and names it, or opens one.
"""

import re

from .base import Fail
from . import ghbudget

BRIEF_LINE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?(?:\*\*)?issues?(?:\*\*)?[ \t]*:(?:\*\*)?(.*)$", re.I | re.M)


def brief_issues(prompt, repo):
    """The issues a brief names on its own `Issue:` / `Issues:` line(s): never a `#n` met anywhere else in its words
    (an example, another pull request)."""
    from .filing_gate import named
    out = set()
    for line in BRIEF_LINE.findall(str(prompt or "")):
        out |= named(line, repo)
    return out


def issues_of(t, repo=None):
    """The task's issues, sorted: `ready --issue`'s when given, else its brief's Issues line, plus its Triage fix's and
    the ones its agent's own --pr-body links (GitHub must show those too: ensure())."""
    from .triage_fix import linked
    given = t.get("issues")
    out = {n for n in given if isinstance(n, int) and n > 0} if isinstance(given, list) else brief_issues(t.get("prompt"), repo)
    link = linked(t, repo)
    if link:
        out.add(int(link["issue"]))
    out |= named_in(t.get("pr_body"))
    return sorted(out)


def take(t, values):
    """`ready --issue` (repeatable; "12", "#12", "12,13"; "" names none): kept on the task, replacing what its brief
    said. None: not given, nothing changes. Returns what puts the task's issues back as they were (a refused ready
    keeps none of what it was given: A4 round 2), or None."""
    if values is None:
        return None
    had, before = "issues" in t, t.get("issues")

    def undo():
        if had:
            t["issues"] = before
        else:
            t.pop("issues", None)
    out = []
    for v in values:
        for part in re.split(r"[\s,]+", str(v or "").strip()):
            if not part:
                continue
            m = re.fullmatch(r"#?(\d{1,7})", part)
            if not m or int(m.group(1)) <= 0:
                raise Fail(f"--issue takes an issue's number (like --issue 12), not \"{part}\".")
            if int(m.group(1)) not in out:
                out.append(int(m.group(1)))
    t["issues"] = out
    return undo


def named_in(body):
    """The issues a description names with `Part of #n`, outside its code (the install's and the fork check's rule)."""
    from .triage import part_of
    return part_of(body)


def lines_for(body, issues):
    """The `Part of #n` lines a description lacks, for these issues."""
    have = named_in(body)
    return [f"Part of #{n}" for n in issues if n not in have]


def with_part_of(body, issues):
    """The description with the lines it lacks on top, a blank line after them; as it was when it lacks none."""
    missing = lines_for(body, issues)
    if not missing:
        return body
    body = str(body or "")
    return "\n".join(missing) + ("\n\n" + body if body.strip() else "")


def inside_marks(body, issues, start):
    """Shepherdr's own description (it starts with its mark): the lines it lacks go first inside its marks."""
    missing = lines_for(body, issues)
    if not missing or not body.startswith(start):
        return with_part_of(body, issues)
    return start + "\n" + "\n".join(missing) + "\n\n" + body[len(start):].lstrip("\n")


class Unlinked(Fail):
    """Ready couldn't make its pull request's description show its `Part of #n` lines on GitHub (a read, the edit or the
    read-back failed): it isn't Ready, nothing of Herdr's merges or queues it, and its agent runs ready again. The task
    list keeps what ready did (its push, its pull request, its issues), so the merge guard still knows the lines."""
    save_store = True


class LinkRefused(Unlinked):
    """dmalis/shepherdr#635: GitHub refused the edit that adds its `Part of #n` lines (out of GitHub's merge queue first,
    as any Unlinked): ready keeps nothing of this hand-in (vision.unsaved), so its saved issues are the ones its pull
    request names, and its task stays as it was saved, its merge held."""
    refused_edit = True


def _out_of_queue(task, there):
    """A pull request already in GitHub's merge queue (or set to merge by itself) merges there without Herdr: out of it,
    with nothing recorded that puts it back. When GitHub couldn't say or take it out (its request limit), the dequeue is
    owed for that pull request (queue_owed.py, #576), never a merge. Words for the person when it couldn't, else ""."""
    from . import queue_owed
    return queue_owed.out_of_queue(task, (task.get("pr") or {}).get("number"), there)


def owed_dequeue(s, t, report):
    """The tick, for a task whose failed ready couldn't take its pull request out of GitHub's merge queue (A4 round 5):
    out once GitHub answers, then nothing more is owed (queue_owed.owed_pass). It never queues or merges anything."""
    from . import queue_owed
    queue_owed.owed_pass(s, t, report)


def ensure(task, repo, gh):
    """Ready, before it queues or merges anything: its open pull request's description gets the `Part of #n` lines it
    lacks, and is read back from GitHub. A failed read, edit or read-back raises Unlinked (out of GitHub's merge queue
    first). Nothing is read when the task names no issue. True when it edited."""
    pr = task.get("pr") or {}
    issues = issues_of(task, repo)
    if not issues or not pr.get("number"):
        return False
    n, there = str(pr["number"]), pr.get("repo") or repo
    from .github import body_now   # dmalis/shepherdr#581: read as written (gh's -q output loses leading spaces)
    view = lambda: body_now(n, there, gh)
    ok, body, err = view()
    seen = body if ok else ""   # the description as GitHub last showed it
    added = False
    if ok and lines_for(body, issues):
        ok, _, err = gh("pr", "edit", n, "--repo", there, "--body", with_part_of(body, issues))
        if not ok and not ghbudget.limited(err):
            # dmalis/shepherdr#635: GitHub refused the edit itself (never a request-limit hold, as before): nothing of
            # this hand-in is kept (vision.unsaved)
            raise unlinked(task, repo, err, LinkRefused, body)
        if ok:
            from .merge_guard import edited  # e84d70ba69: a workflow that runs on `edited` starts again
            edited(task)
            added = True
            ok, body, err = view()  # read back: what GitHub shows decides
            seen = body if ok else seen
            if ok and lines_for(body, issues):
                ok, err = False, "GitHub's description still lacks them after the edit"
    if ok:
        # linked; a dequeue a failed ready owed is still owed (#576): what the description says is no word on the queue,
        # and the merge guard settles it before ready queues or merges it (queue_owed.hold)
        return added
    raise unlinked(task, repo, err, body=seen)   # dmalis/shepherdr#635: naming only the lines GitHub last showed missing


def after_unsaid(task, repo, gh, refused):
    """#576: ready's pull request couldn't be made to say its follow-up (or no-review) line (github.Unsaid, refused):
    its Part of #n lines, which that refused edit carried too, are read on GitHub (read only: an edit of its own now would
    leave the failed hand-in queued with them). Missing or unconfirmed, it goes the way a failed link goes: out of
    GitHub's merge queue, or owed, and the task list kept. -> (what ready raises, its original refusal first; whether
    the link failed: commands.link_failed then)."""
    pr = task.get("pr") or {}
    issues = issues_of(task, repo)
    if not issues or not pr.get("number"):
        return refused, False
    from .github import body_now  # read as JSON, as ensure() reads it back (gh's -q output isn't kept whole)
    ok, body, err = body_now(str(pr["number"]), pr.get("repo") or repo, gh)
    if ok and not lines_for(body, issues):
        return refused, False
    e = unlinked(task, repo, (err or "").strip() if not ok else "GitHub refused the edit")
    both = type(refused)(f"{refused}\n{e}")
    both.save_store = True  # what it owes is kept, as Unlinked keeps it
    return both, True


def unlinked(task, repo, err, kind=None, body=""):
    """Ready's failure for a pull request whose lines GitHub doesn't show (or couldn't be asked: a request limit), out of
    GitHub's merge queue first."""
    pr = task.get("pr") or {}
    there = pr.get("repo") or repo
    missing = lines_for(body, issues_of(task, there)) or lines_for("", issues_of(task, there))   # #635: the ones it lacks
    return (kind or Unlinked)(f"Couldn't add {', '.join(missing)} to pull request #{pr.get('number')}'s description "
                              f"({err or 'gh failed'}), so it isn't Ready: nothing of Herdr's merges or queues it. Run "
                              f"ready again (the same command).{_out_of_queue(task, there)}")


LINK_WAIT = "Pull request #{n} doesn't name {lines} on GitHub: it merges once its description does (ready adds them)."
READ_WAIT = "Couldn't reach pull request #{n} on GitHub to read its issue lines ({lines}): it merges once they're there."
NONE_WAIT = ("Pull request #{n} names no issue on GitHub (Settings: tasks.issue_required): it merges once its "
             "description has a Part of #n line.")


def waits(err):
    """A merge held only for the issue link (merge_hold's words), or for a dequeue a failed ready owes (#576)."""
    from .queue_owed import waits as owed
    err = str(err or "")
    tail = tuple(w.split("}")[-1] for w in (LINK_WAIT, READ_WAIT, NONE_WAIT))
    return ("Part of #" in err and err.endswith(tail)) or owed(err)


def merge_hold(t, gh, need_one=False):
    """Herdr's own merge (ready's, the tick's, Accept's, `shepherdr-task merge`, a queue entry it makes), after the risk
    verdict and the checks: its description is read on GitHub, and a `Part of #n` line of the task's issues it lacks
    holds it, as a wait; need_one (the repo's tasks.issue_required, read by the merge guard at each merge): it also
    waits while it names none at all. Read only: ready adds them. None when nothing holds it."""
    pr = t.get("pr") or {}
    issues = issues_of(t, pr.get("repo"))
    if not (issues or need_one) or not pr.get("number"):
        return None
    ok, body, _ = gh("pr", "view", str(pr["number"]), "--repo", pr["repo"], "--json", "body", "-q", ".body")
    if not issues:
        if ok and named_in(body):
            return None
        return (NONE_WAIT if ok else READ_WAIT).format(n=pr["number"], lines="a Part of #n line")
    missing = lines_for(body if ok else "", issues)
    if not missing:
        return None
    return (LINK_WAIT if ok else READ_WAIT).format(n=pr["number"], lines=", ".join(missing))


# ---- a repo that requires it ------------------------------------------------------------------------------------

def required(s, t):
    """tasks.issue_required in the settings file for the task's space (Everywhere, then its repo), default off."""
    try:
        from .settings import settings_for
        return (settings_for(s, t.get("space")).get("tasks") or {}).get("issue_required") is True
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        return False


def refusal(s, t, repo, folder, gh):
    """Ready's refusal of a pull request that would name no issue, where the repo requires one; None to go on. A pull
    request already open passes when the description ready leaves it names one (a person or its agent linked it): its
    agent's own --pr-body replaces it, and Shepherdr's marked part is written again (github.pr_describe)."""
    if not repo or not required(s, t) or issues_of(t, repo):
        return None
    if t.get("pr_body"):
        return None if named_in(t["pr_body"]) else _words(repo, folder)
    pr = t.get("pr") or {}
    if pr.get("number"):
        ok, body, _ = gh("pr", "view", str(pr["number"]), "--repo", pr.get("repo") or repo, "--json", "body", "-q", ".body")
        if ok:
            from .github import described, pr_body
            new = None if pr.get("branch") else described(s, t, body, pr_body(s, t, t.get("summary"), repo))
            if named_in(body if new is None else new):
                return None
    return _words(repo, folder)


def _words(repo, folder):
    return (f"This repo's pull requests name their issue (Settings: tasks.issue_required), and this task names none. "
            f"Name it: run ready again with --issue <its number>. No issue yet? Look for one already open on {repo} "
            f"(`shepherdr-task triage gate --folder {folder} --title \"<what it fixes, one line>\"` reads them; one that names only "
            f"this task means none is open), else open one there, then ready --issue <its number>. Nothing was pushed.")


def brief_words(s, t):
    """The brief's sentence for a repo that requires it; "" elsewhere."""
    if t.get("mode") != "worktree" or not required(s, t):
        return ""
    return (" This repo's pull requests name their issue: before ready, make sure your task names it (its brief's "
            "`Issues:` line, or `ready --issue <n>`); ready refuses a pull request that names none.")
