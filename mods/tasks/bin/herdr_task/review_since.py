"""What a later review round reads (dmalis/shepherdr#578): the earlier rounds' findings, and only the task's own change
since the last reviewed commit.

A round after the first (a later round or the final check, review_records.prompt_for) gets every earlier round of this
run: the commit it reviewed, its verdict, its findings and what the worker says it changed for each (the --report it gave
when it started the next round, kept on that round's record as "answer"). Its diff is the task's own change since the
last reviewed commit, with what its base brought in by a rebase or a merge taken out: that commit's own change (against
where it parted from the base) is put onto the base the new commit stands on (git merge-tree --write-tree: a tree
object only, no ref, no working file), and the new commit is diffed against that tree. When that can't be done cleanly
(a conflict, a git older than 2.40), the plain diff of the two commits is given, saying what it may hold.
"""

import subprocess

from .base import git

ROUND_MAX = 6000      # an older round's findings, and each answer, cut; the newest round's findings get the whole limit
COMMITS_MAX = 30      # commits named in the prompt


def fork(wt, base, sha):
    """Where sha parted from the base branch (its remote's first, as review_records.fork_of)."""
    for b in (f"origin/{base}", base):
        ok, out, _ = git(wt, "merge-base", b, sha)
        if ok and out:
            return out
    return None


def patch_map(wt, revs):
    """{commit: its stable patch id} for the commits revs lists (no merges): how git range-diff matches a commit to its
    rebased copy. Empty when git can't say."""
    ok, log, _ = git(wt, "log", "--no-merges", "--no-color", "--no-ext-diff", "-p", "--format=commit %H", *revs)
    if not ok or not log:
        return {}
    try:
        r = subprocess.run(["git", "-C", wt, "patch-id", "--stable"], input=log + "\n", capture_output=True, text=True,
                           timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    pairs = [ln.split() for ln in r.stdout.splitlines()] if r.returncode == 0 else []
    return {p[1]: p[0] for p in pairs if len(p) == 2}


def listed(rows):
    shown = rows[:COMMITS_MAX]
    return "\n".join(shown) + (f"\n(and {len(rows) - len(shown)} more)" if len(rows) > len(shown) else "")


def commits(wt, sha, old, old_fork, new_fork):
    """The task's own commits a later round covers, newest first, as "<sha12> <subject>": those of sha past its base and
    past the reviewed commit old, less the rebased copies of commits old already had (the same patch id)."""
    ok, out, _ = git(wt, "log", "--no-merges", "--format=%H %s", sha, f"^{new_fork}", f"^{old}")
    rows = [ln for ln in out.splitlines() if ln.strip()] if ok else []
    if rows and old_fork and not git(wt, "merge-base", "--is-ancestor", old, sha)[0]:
        seen = set(patch_map(wt, [old, f"^{old_fork}"]).values())
        mine = patch_map(wt, [sha, f"^{new_fork}", f"^{old}"]) if seen else {}
        rows = [x for x in rows if mine.get(x.split()[0]) not in seen]
    return [x[:12] + x[40:] for x in rows]


def own_since(wt, base, old, sha):
    """What a round on sha diffs against after a round on old: {"from": a commit or a tree, "tree": True when it is the
    tree Herdr wrote, "moved": (old fork, new fork) when the base moved under the task, "rewritten": old is no longer in
    sha's history, "fallback": why the base's changes couldn't be taken out, "commits": the task's commits it covers}."""
    old_fork, new_fork = fork(wt, base, old), fork(wt, base, sha)
    rewritten = not git(wt, "merge-base", "--is-ancestor", old, sha)[0]
    got = {"from": old, "tree": False, "moved": None, "rewritten": rewritten, "fallback": None, "commits": []}
    if not new_fork or not old_fork:
        got["fallback"] = f"Herdr found no merge-base with {base}"
        return got
    if old_fork != new_fork:
        got["moved"] = (old_fork, new_fork)
        ok, out, _ = git(wt, "merge-tree", "--write-tree", f"--merge-base={old_fork}", new_fork, old)
        if ok and out.split():
            got.update({"from": out.split()[0], "tree": True})
        else:
            got["fallback"] = ("the last reviewed change doesn't go onto the new base cleanly" if out.split() else
                               "this git can't put the last reviewed change onto the new base (merge-tree --merge-base "
                               "needs git 2.40)")
    got["commits"] = commits(wt, sha, old, old_fork, new_fork)
    return got


def what_words(wt, base, last, sha, name):
    """The prompt's "what to review" words for a round after one on last (name: "round 1", "the final check"), and the
    two sides its --stat diffs."""
    got = own_since(wt, base, last, sha)
    if got["tree"]:
        cmd, sides = f"git -C {wt} diff {got['from']} {sha}", (got["from"], sha)
    else:
        cmd, sides = f"git -C {wt} diff {last}..{sha}", (f"{last}..{sha}",)
    words = (f"The last recorded round, {name}, was on {last[:12]}: review only the task's own change since, `{cmd}` (with "
             "any merge's conflict resolutions). Code an earlier round passed isn't reviewed again.")
    if got["tree"]:
        a, b = got["moved"]
        words += (f" {got['from'][:12]} is a tree Herdr wrote: {last[:12]}'s own change against {base} (from {a[:12]}), put "
                  f"onto {b[:12]}, the {base} this commit stands on. So what {base} brought in since (a rebase or a merge) "
                  "is taken out of this diff.")
    elif got["fallback"] and (got["moved"] or got["rewritten"]):
        words += (f" {base}'s own changes couldn't be taken out of this diff ({got['fallback']}), so it may also show what "
                  f"{base} brought in: `git -C {wt} range-diff {base} {last} {sha}` compares the two versions of the "
                  "task's own commits. Review only the task's own change.")
    elif got["rewritten"]:
        words += (f" {last[:12]} is no longer in this branch's history (an amend or a rebase on the same {base}): the "
                  "diff of the two commits is still only the task's own change.")
    if got["commits"]:
        words += "\nIt covers the task's own commits since that round, newest first (rebased copies of ones it read left out):\n" + listed(got["commits"])
    else:
        words += "\nNo commit of the task's own is new since that round (only a rebase, a merge or an amend)."
    return words, sides


def first_words(wt, fork_sha, sha):
    """The task's own commits a first round's diff (fork..sha) covers, newest first."""
    ok, out, _ = git(wt, "log", "--no-merges", "--format=%H %s", sha, f"^{fork_sha}")
    rows = [x[:12] + x[40:] for x in out.splitlines() if x.strip()] if ok else []
    return "\nIt covers the task's own commits, newest first:\n" + listed(rows) if rows else ""


def earlier_words(rounds, limit, cut):
    """The earlier rounds (oldest first) for a later round's prompt: each one's commit, verdict, findings and what the
    worker says it changed for them. The newest keeps up to limit; older ones up to ROUND_MAX each, within limit."""
    if not rounds:
        return ""
    verdicts = {"must_fix": "must fix", "clear": "nothing to fix"}
    left, parts = limit, []
    for i, r in enumerate(reversed(rounds)):
        name = "The final check" if r.get("final") else f"Round {r['round']}" if r.get("round") else "A round"
        who = "its reviewer's own words" if r.get("launch") else "as its worker recorded them"
        part = (f"{name}, on commit {(r.get('head') or '')[:12]}, verdict: {verdicts.get(r.get('verdict'), 'none given')}. "
                f"Its findings ({who}):\n" + cut(r.get("text") or "(none recorded)", max(500, min(left, limit if i == 0 else ROUND_MAX))))
        answer = r.get("answer")   # given when the next round started; a note given while recording is no answer
        if answer:
            part += "\nYour worker's own words on them (what it changed, or why not):\n" + cut(answer, ROUND_MAX)
        left -= len(part)
        parts.append(part)
        if left < 500 and i + 1 < len(rounds):
            parts.append(f"({len(rounds) - i - 1} older round(s) left out for length.)")
            break
    return ("The earlier rounds of this review, oldest first; check each finding (fixed, not fixed, or the fix broke what "
            "it touches):\n\n" + "\n\n".join(reversed(parts)))
