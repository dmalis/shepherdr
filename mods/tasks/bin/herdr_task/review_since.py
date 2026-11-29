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

INLINE_MAX = 30000    # earlier rounds in the prompt itself; more goes in a file it names
ANSWER_MAX = 50000    # the worker's answer to a round, kept whole (a longer one goes in the file, never cut in it)
COMMITS_MAX = 30      # commits named in the prompt


def fork(wt, base, sha):
    """Where sha parted from the base branch: the newer of its merge-bases with the remote's base and the local one (a
    local base ahead of a remote not fetched lately, or the other way round), else the remote's."""
    got = []
    for b in (f"origin/{base}", base):
        ok, out, _ = git(wt, "merge-base", b, sha)
        if ok and out and out not in got:
            got.append(out)
    if len(got) == 2 and git(wt, "merge-base", "--is-ancestor", got[0], got[1])[0]:
        return got[1]
    return got[0] if got else None


def patch_map(wt, revs):
    """{commit: its stable patch id} for the commits revs lists (no merges): how git range-diff matches a commit to its
    rebased copy. Bytes from git to git (a file in another encoding than UTF-8 is no error); empty when git can't say."""
    try:
        log = subprocess.run(["git", "-C", wt, "log", "--no-merges", "--no-color", "--no-ext-diff", "-p",
                              "--format=commit %H", *revs], capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        if log.returncode != 0 or not log.stdout:
            return {}
        r = subprocess.run(["git", "-C", wt, "patch-id", "--stable"], input=log.stdout, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    pairs = [ln.split() for ln in r.stdout.decode("ascii", "replace").splitlines()] if r.returncode == 0 else []
    return {p[1]: p[0] for p in pairs if len(p) == 2}


def listed(rows):
    shown = rows[:COMMITS_MAX]
    return "\n".join(shown) + (f"\n(and {len(rows) - len(shown)} more)" if len(rows) > len(shown) else "")


def commits(wt, sha, old, old_fork, new_fork):
    """The task's own commits a later round covers, newest first, as "<sha12> <subject>": those of sha past its base and
    past the reviewed commit old (a merge too, marked: its conflict resolutions, or a fix made in it, are in the diff),
    less the rebased copies of commits old already had (the same patch id)."""
    ok, out, _ = git(wt, "log", "--format=%H %P|%s", sha, f"^{new_fork}", f"^{old}")
    rows = [ln.split("|", 1) for ln in out.splitlines() if "|" in ln] if ok else []
    if rows and old_fork and not git(wt, "merge-base", "--is-ancestor", old, sha)[0]:
        seen = set(patch_map(wt, [old, f"^{old_fork}"]).values())
        mine = patch_map(wt, [sha, f"^{new_fork}", f"^{old}"]) if seen else {}
        rows = [x for x in rows if mine.get(x[0].split()[0]) not in seen]
    return [x[0][:12] + " " + x[1] + (" (a merge)" if len(x[0].split()) > 2 else "") for x in rows]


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
    """The task's own commits a first round's diff (fork..sha) covers, newest first (a merge marked)."""
    ok, out, _ = git(wt, "log", "--format=%H %P|%s", sha, f"^{fork_sha}")
    rows = [x.split("|", 1) for x in out.splitlines() if "|" in x] if ok else []
    rows = [x[0][:12] + " " + x[1] + (" (a merge)" if len(x[0].split()) > 2 else "") for x in rows]
    return "\nIt covers the task's own commits, newest first:\n" + listed(rows) if rows else ""


VERDICTS = {"must_fix": "must fix", "clear": "nothing to fix"}
HEAD = ("The earlier rounds of this review, oldest first; check each finding (fixed, not fixed, or the fix broke what it "
        "touches):")


def round_words(r, whole=True):
    name = "The final check" if r.get("final") else f"Round {r['round']}" if r.get("round") else "A round"
    line = f"{name}, on commit {(r.get('head') or '')[:12]}, verdict: {VERDICTS.get(r.get('verdict'), 'none given')}."
    if not whole:
        return line
    who = "its reviewer's own words" if r.get("launch") else "as its worker recorded them"
    text = f"{line} Its findings ({who}):\n{r.get('text') or '(none recorded)'}"
    if r.get("answer"):   # given when the next round started (--answer); a note given while recording is no answer
        text += "\nYour worker's own words on them (what it changed, or why not):\n" + str(r["answer"])
    return text


def earlier_words(rounds, path=None):
    """The earlier rounds (oldest first) for a later round's prompt: each one's commit, verdict, findings (as recorded,
    never cut further) and what the worker says it changed for them. Longer than INLINE_MAX (a prompt is one argument
    of hc run): all of it in a file at path, which the prompt names, with the newest round in full beside it."""
    if not rounds:
        return ""
    whole = HEAD + "\n\n" + "\n\n".join(round_words(r) for r in rounds)
    if len(whole) <= INLINE_MAX:
        return whole
    if path:
        try:
            with open(path, "w") as f:
                f.write(whole + "\n")
        except OSError:
            path = None
    older = "\n".join(round_words(r, False) for r in rounds[:-1])
    newest = round_words(rounds[-1])
    if len(newest) > INLINE_MAX and not path:
        # #578: never a cut answer with nowhere to read the rest: refused before its reviewer starts
        from .base import Fail
        raise Fail(f"The last round's findings with your --answer come to {len(newest):,} characters, more than the "
                   f"{INLINE_MAX:,} that fit in your reviewer's prompt, and this task has no temp folder to keep them in "
                   "whole: answer each finding in fewer words and run the same command again. Nothing was started.")
    if len(newest) > INLINE_MAX:   # a very long answer: its start here, all of it in the file
        newest = newest[:INLINE_MAX] + "\n(cut here: the rest is in the file above)"
    if path:
        return (f"{HEAD}\n\nEvery earlier round, word for word with your worker's answers, is in {path}: read it all "
                f"before you judge them. In short:\n{older}\n\nThe newest:\n\n{newest}")
    return (f"{HEAD}\n\nThe older ones (their findings left out for length; Herdr had no temp folder to keep them in):\n"
            f"{older}\n\nThe newest:\n\n{newest}")
