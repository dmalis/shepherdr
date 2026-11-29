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
    """The task's issues, sorted: `ready --issue`'s when given, else its brief's Issues line, plus its Triage fix's."""
    from .triage_fix import linked
    given = t.get("issues")
    out = {n for n in given if isinstance(n, int) and n > 0} if isinstance(given, list) else brief_issues(t.get("prompt"), repo)
    link = linked(t, repo)
    if link:
        out.add(int(link["issue"]))
    return sorted(out)


def take(t, values):
    """`ready --issue` (repeatable; "12", "#12", "12,13"; "" names none): kept on the task, replacing what its brief
    said. None: not given, nothing changes."""
    if values is None:
        return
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


def ensure(task, repo, gh):
    """An open pull request of the task's (one ready kept or adopted, or took with --pr) gets the `Part of #n` lines its
    description lacks. Nothing is read when the task names no issue. A failed edit raises Fail: ready then says it isn't
    ready the way it meant (its pull request names no issue yet)."""
    pr = task.get("pr") or {}
    issues = issues_of(task, repo)
    if not pr.get("number") or not issues:
        return
    n, there = str(pr["number"]), pr.get("repo") or repo
    ok, body, err = gh("pr", "view", n, "--repo", there, "--json", "body", "-q", ".body")
    if ok and not lines_for(body, issues):
        return
    missing = lines_for(body if ok else "", issues)
    if ok:
        ok, _, err = gh("pr", "edit", n, "--repo", there, "--body", with_part_of(body, issues))
        if ok:
            from .merge_guard import edited  # e84d70ba69: a workflow that runs on `edited` starts again
            edited(task)
            return
    raise Fail(f"Couldn't add {', '.join(missing)} to pull request #{n}'s description ({err or 'gh failed'}). "
               "Run ready again.")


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
    request already open that names one passes (a person or its agent linked it)."""
    if not repo or not required(s, t) or issues_of(t, repo) or named_in(t.get("pr_body")):
        return None
    pr = t.get("pr") or {}
    if pr.get("number"):
        ok, body, _ = gh("pr", "view", str(pr["number"]), "--repo", pr.get("repo") or repo, "--json", "body", "-q", ".body")
        if ok and named_in(body):
            return None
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
