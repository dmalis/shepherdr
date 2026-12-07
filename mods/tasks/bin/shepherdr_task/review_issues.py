"""What a reviewer can't fetch itself: the task's issues and its planned pull request description (dmalis/shepherdr#543).

A reviewer's sandbox can't reach GitHub (Codex's network proxy allows no domain; Claude's sandbox the same), so a
reviewer of a task built from an issue reviewed against the brief alone. Like the socket checks its worker runs for it
(#517, `reviewed --context`), Herdr fetches what it can't, once, when a round starts: each issue the task names (its
brief's and its planned description's `Part of #n` first, then the brief's other `#n`), with title, state, body and
comments, bounded, and the description the pull request will open with. They go into one file in the task's temp folder,
which every reviewer may read (review_sandbox.py), and its prompt says to check the change against them.

Only GitHub's documented `gh issue view --json`, with the person's own gh sign-in, as Herdr's other reads; none while
GitHub's request limit is spent (ghbudget.held), each call bounded, all of them within BUDGET_S."""

import json
import os
import re
import subprocess
import time

from .base import GH, run

MAX_ISSUES = 6          # issues fetched for one round, Part of first
BODY_MAX = 8000         # characters of an issue's body
COMMENTS = 10           # its newest comments
COMMENT_MAX = 2000      # characters of each
DESCRIPTION_MAX = 12000  # characters of the planned description
TOTAL_MAX = 60000       # the whole file
GH_S = 15               # one gh call
BUDGET_S = 30           # every gh call of one round together (they run under the task list's lock)
MENTION = re.compile(r"(?<![\w/&#-])#(\d{1,6})\b")


def numbers(brief, body):
    """The issues to fetch, in order: `Part of #n` in the planned description, then in the brief, then the brief's other
    `#n` (outside code), at most MAX_ISSUES. -> [(number, part_of)]."""
    from .triage import CODE, part_of
    out, seen = [], set()
    for n in sorted(part_of(body)) + sorted(part_of(brief)):
        if n not in seen:
            seen.add(n)
            out.append((n, True))
    for line in str(brief or "").split("\n"):
        for m in MENTION.finditer(CODE.sub(" ", line)):
            n = int(m.group(1))
            if n and n not in seen:
                seen.add(n)
                out.append((n, False))
    return out[:MAX_ISSUES]


def cut(text, limit):
    text = str(text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "\n(cut)"


def fetch(repo, n, timeout):
    """(issue dict, None) or (None, why)."""
    from . import ghbudget
    args = ["issue", "view", str(n), "--repo", repo, "--json", "number,title,state,url,body,comments"]
    until = ghbudget.held(args)
    if until:
        return None, "GitHub's request limit is spent for now"
    try:
        r = run([GH, *args], timeout=timeout)
    except FileNotFoundError:
        return None, "gh isn't installed here"
    except subprocess.TimeoutExpired:
        return None, "GitHub didn't answer in time"
    if r.returncode != 0:
        err = (r.stderr or r.stdout or "").strip()
        if ghbudget.limited(err):
            err = ghbudget.refused(args, err)  # dmalis/shepherdr#1166: gh signed out here says so
        return None, err if ghbudget.signed_out(err) else (err.splitlines() or ["gh failed"])[0][:200]  # #1166: its fix whole
    try:
        d = json.loads(r.stdout or "")
    except ValueError:
        return None, "GitHub's answer couldn't be read"
    return (d, None) if isinstance(d, dict) else (None, "GitHub's answer couldn't be read")


def issue_text(n, part, d, why, room=TOTAL_MAX):
    head = f"## #{n}" + (" (Part of)" if part else " (named in the brief)")
    if d is None:
        return f"{head}\n\nHerdr couldn't read it: {why}."
    lines = [f"{head}: {d.get('title') or ''}".rstrip(),
             f"State: {str(d.get('state') or '').lower() or 'unknown'}" + (f" · {d['url']}" if d.get("url") else ""),
             "", cut(d.get("body"), min(BODY_MAX, max(200, room // 2))) or "(no body)"]
    comments = [c for c in d.get("comments") or [] if isinstance(c, dict)]
    if comments:
        older = len(comments) - COMMENTS
        lines += ["", f"### Comments ({len(comments)}" + (f", the newest {COMMENTS}" if older > 0 else "") + ")"]
        newest = comments[-COMMENTS:]
        # final check: what the body left is shared by its comments, so a long body never cuts every one of them
        each = max(100, (room - len("\n".join(lines))) // len(newest) - 40)
        for c in newest:
            who = ((c.get("author") or {}).get("login") or "someone")
            lines += ["", f"{who}, {str(c.get('createdAt') or '')[:10]}:", cut(c.get("body"), min(COMMENT_MAX, each))]
    return "\n".join(lines)


def planned_description(s, t):
    """(text, whose): the description its pull request opens with (its worker's --pr-body, else the one Herdr writes from
    ready's summary and details), or (None, why) while there is none yet."""
    if (t.get("pr_body") or "").strip():
        return t["pr_body"].strip(), "your worker's own (--pr-body)"
    if (t.get("details") or "").strip() or (t.get("summary") or "").strip():
        from .github import pr_body
        return pr_body(s, t, t.get("summary")), "Herdr's, from the last ready's summary and details"
    return None, ("none yet: ready writes it from its summary and details, unless your worker gives its own "
                  "(`reviewed --pr-body` or `ready --pr-body`)")


def given(s, t):
    """The copy of the planned description a round's file holds, exactly as its reviewer reads it (cut at
    DESCRIPTION_MAX), or None while there is none (dmalis/shepherdr#623: the vision answers it saw are read from it)."""
    body = planned_description(s, t)[0]
    return cut(body, DESCRIPTION_MAX) if body else None


def write(s, t, wt, launch, clock=time.monotonic):
    """Writes the round's file into the task's temp folder. -> (path, words for the prompt), or (None, None) when
    there's no temp folder or no repo on GitHub (nothing to hand over)."""
    tmp = t.get("tmp")
    if not tmp or not os.path.isdir(tmp):
        return None, None
    from .store import remote_repo
    repo = (t.get("pr") or {}).get("repo") or remote_repo(wt or s.loc.get("folder"))
    body, whose = planned_description(s, t)
    copy = cut(body, DESCRIPTION_MAX) if body else None   # given(): the same copy, read for its vision answers
    wanted = numbers(t.get("prompt") or t.get("title") or "", body or "")
    parts = [f"# What your reviewer can't fetch itself, as GitHub had it when round {launch} started",
             "Your sandbox can't reach GitHub, so Herdr read these for you. Check the change against them: what each "
             "Part of issue asks for (its body and its comments), and that the planned description says what the change "
             "does and names its issues."]
    parts.append("## The planned pull request description\n\n"
                 + (f"{whose[0].upper()}{whose[1:]}.\n\n{copy}" if body else f"There is {whose}."))
    if not repo:
        parts.append("## Issues\n\nThis repo has no GitHub remote, so Herdr read no issues.")
    elif not wanted:
        parts.append("## Issues\n\nThe brief and the planned description name none (no `Part of #n`, no `#n`).")
    else:
        end = clock() + BUDGET_S
        # review round 1: each issue gets its own share of the room left, so a long one never pushes a later one out
        # (final check: never past TOTAL_MAX, its cut notes counted in)
        share = (TOTAL_MAX - len("\n\n".join(parts)) - 1) // len(wanted) - 2
        for n, part in wanted:
            left = end - clock()
            d, why = fetch(repo, n, min(GH_S, max(1, int(left)))) if left >= 1 else (None, "Herdr's time for reading GitHub ran out")
            text = issue_text(n, part, d, why, share)
            if len(text) > share:
                mark = f"\n(cut here: the rest of #{n} is longer than this file has room for)"
                text = text[:max(0, share - len(mark))].rstrip() + mark
            parts.append(text)
    text = "\n\n".join(parts) + "\n"
    path = os.path.join(tmp, f"review-{launch}-issues.md")
    try:
        with open(path, "w") as f:
            f.write(text)
    except OSError:
        return None, None
    named = ", ".join(f"#{n}" for n, _ in wanted)
    return path, (f"What your sandbox can't fetch from GitHub, read for you when this round started: {path} (the planned "
                  "pull request description" + (f" and the issues the task names: {named}" if named else "") + "). Read it "
                  "and check the change against it too: a Part of issue's ask the change misses or gets wrong is a "
                  "finding, as is a description that says what the change doesn't do.")
