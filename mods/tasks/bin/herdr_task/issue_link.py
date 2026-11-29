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

from .base import Fail, now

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


PENDING = "link_missing"  # task[PENDING]: the Part of #n lines GitHub hasn't shown on its pull request yet


def pending(task, repo):
    """Ready is about to push: the task's lines count as missing until GitHub shows them (ensure()) or ready writes them
    into a pull request it opens (opened()). A read or an edit that fails, a request limit, anything that stops ready
    before then, leaves them missing, and the merge guard holds every merge of it (merge_hold())."""
    issues = issues_of(task, repo)
    if issues:
        task[PENDING] = lines_for("", issues)
    else:
        task.pop(PENDING, None)


def opened(task):
    """Ready just opened its pull request with them in its description (github.pr_body())."""
    task.pop(PENDING, None)


def _owed(task, repo):
    """The issues its description must show: the task's now, and the lines the last ready that went through asked for
    and GitHub hasn't shown yet (A4 round 2: a refused ready's `--issue ""` or a new --pr-body never drops them; only a
    ready that goes through sets them again, pending())."""
    owed = {int(n) for line in task.get(PENDING) or [] for n in re.findall(r"#(\d+)", str(line))}
    return sorted(set(issues_of(task, repo)) | owed)


LINK_FAILED = "Couldn't add Part of #"  # ensure()'s words, kept as a failed ready's attention


def _confirmed(task):
    """GitHub shows every line: nothing owed, and the attention a ready that couldn't add them left goes (round 3: it
    kept the tick from merging a pull request already accepted)."""
    task.pop(PENDING, None)
    if str(task.get("attention") or "").startswith(LINK_FAILED):
        task.pop("attention", None)
        task.pop("attention_at", None)


def out_of_queue(task, repo=None):
    """A4 rounds 2 and 3: GitHub merges a pull request in its merge queue (or set to merge by itself) without asking
    Herdr again, whoever put it there (Herdr, an agent's gh pr merge, GitHub's button), so one whose link isn't
    confirmed leaves it until it is. Only a merge Herdr made itself (an Accept, Merge on its own: merge_queued) comes
    back, as a push's dequeue does (#1215's `dequeued`, which ready's merge policy reads), and never past a risk hold;
    one queued from outside Herdr is never made an automatic merge of Herdr's (round 4). (ok, words for the person
    when it couldn't)."""
    pr = task.get("pr") or {}
    if not pr.get("number") or not (pr.get("repo") or repo):
        return True, None
    from .github import queue_entry, unqueue
    q = queue_entry({**task, "pr": {**pr, "repo": pr.get("repo") or repo}})
    if q is None:
        return False, "GitHub couldn't say whether it is in its merge queue"
    if q.get("in") or q.get("auto"):
        ok, err = unqueue(q)
        if not ok:
            return False, f"taking it out of GitHub's merge queue failed: {err}"
        if task.get("merge_queued"):
            task["dequeued"] = now()
            if not task.get("risk_held"):
                task["auto_merge"] = task.get("auto_merge") or "checks"
    task.pop("merge_queued", None)
    return True, None


def try_ensure(task, repo, gh):
    """Ready (round 4): a link GitHub won't take just now never fails ready, so its merge policy and its reviewer's
    risk hold apply as always; the line stays owed (task[PENDING]) and the merge guard holds every merge until GitHub
    shows it."""
    try:
        return ensure(task, repo, gh)
    except Fail:
        return False


def ready_words(task):
    """What ready adds while a line is owed."""
    left = task.get(PENDING)
    if not left:
        return ""
    return (f" GitHub doesn't show {', '.join(left)} on its pull request yet (GitHub refused the edit or couldn't be "
            "reached just now): it merges only once it does, and Herdr adds it on its own.")


def link_pass(t, gh):
    """The tick, for an open pull request whose link isn't confirmed: looked for, and added, first; still missing, it
    leaves GitHub's merge queue, asked on every pass (round 3: one queued from outside Herdr; ensure()'s failure does
    it). True while it is held (the tick's queue passes then leave it alone)."""
    return bool(t.get(PENDING)) and bool(merge_hold(t, gh)[0])


def ensure(task, repo, gh):
    """An open pull request of the task's (one ready kept or adopted, or took with --pr) gets the `Part of #n` lines its
    description lacks; True when it edited. Nothing is read when the task names no issue. What GitHub shows decides:
    a failed read or edit raises Fail and keeps task[PENDING], so the merge guard holds every merge of it
    (merge_guard.pr_merge: ready's own, the tick's, Accept's, the queue's) and tries again first."""
    pr = task.get("pr") or {}
    issues = _owed(task, repo)
    if not issues:
        task.pop(PENDING, None)
        return False
    if not pr.get("number"):
        return False
    n, there = str(pr["number"]), pr.get("repo") or repo
    ok, body, err = gh("pr", "view", n, "--repo", there, "--json", "body", "-q", ".body")
    if ok and not lines_for(body, issues):
        _confirmed(task)
        return False
    missing = lines_for(body if ok else "", issues)
    if ok:
        ok, _, err = gh("pr", "edit", n, "--repo", there, "--body", with_part_of(body, issues))
        if ok:
            from .merge_guard import edited  # e84d70ba69: a workflow that runs on `edited` starts again
            edited(task)
            _confirmed(task)
            return True
    task[PENDING] = missing
    out, why = out_of_queue(task, there)
    queue = "" if out else f" It may still be in GitHub's merge queue ({why}): Herdr tries again on its own."
    raise Fail(f"Couldn't add {', '.join(missing)} to pull request #{n}'s description "
               f"({err or 'gh failed'}); it doesn't merge until they're there. Herdr tries again on its own, or run ready "
               f"again.{queue}")


LINK_WAIT = "Couldn't reach pull request #{n} on GitHub to add {lines} to its description: it merges once they're there."


def waits(err):
    """A merge held only for the issue link (merge_hold's words)."""
    return str(err or "").endswith(LINK_WAIT.split("}")[-1]) and "to add Part of #" in str(err or "")


def merge_hold(t, gh):
    """(What holds a merge of task t for its issue link or None, whether it just edited its description): lines not
    confirmed on GitHub are looked for, and added, first. Its words start with "Couldn't reach", so every merge path
    waits and tries again (merge_guard.checks_wait)."""
    if not t.get(PENDING):
        return None, False
    pr = t.get("pr") or {}
    try:
        added = ensure(t, pr.get("repo"), gh)
    except Fail:
        added = False
    left = t.get(PENDING)
    return (LINK_WAIT.format(n=pr.get("number"), lines=", ".join(left)), False) if left else (None, added)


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
            f"(`herdr-task triage gate --folder {folder} --title \"<what it fixes, one line>\"` reads them; one that names only "
            f"this task means none is open), else open one there, then ready --issue <its number>. Nothing was pushed.")


def brief_words(s, t):
    """The brief's sentence for a repo that requires it; "" elsewhere."""
    if t.get("mode") != "worktree" or not required(s, t):
        return ""
    return (" This repo's pull requests name their issue: before ready, make sure your task names it (its brief's "
            "`Issues:` line, or `ready --issue <n>`); ready refuses a pull request that names none.")
