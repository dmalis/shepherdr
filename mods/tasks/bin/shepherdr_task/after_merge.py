"""Work after a merge (dmalis/shepherdr#48). A task whose change merged is done, and stays done: a message to it reaches
its agent, and what that agent commits on the branch afterwards never turns it back into Working (a second pull request
for a merged one is refused, GitHub's #1497). Those commits are offered instead: the task keeps them as after_merge
({n, commits, tip, on_main, follow_up}), its card says "1 change after the merge", and `shepherdr-task follow-up` adds and
starts a new task from its base with them cherry-picked on top, titled from them. Main already holding the same
change (git cherry's patch-ids, or merging them would change nothing) is "Already on main", and nothing is offered.

ready never guesses (dmalis/shepherdr#630): "already on main" and "nothing to land" are said only once landed() proves
the work's changes are on the base's tip now (a revert there since, or a fast-forward then a revert, is work left), and
a git check it needs that fails, or one it can't make (its base gone here), is said as "can't tell" with the command to
look, never "End your turn". A change a follow-up already carried isn't offered again, a reset and rename after too.

A task stuck before this (reopened after its merge, its ready refused for a second pull request: Working again for
good) is done again at the next tick (unstick())."""

import os
import re
import shlex
import shutil
import tempfile

from .base import Fail, git, now
from .agents import fit

LOOK_EVERY = 20000          # a Done task's branch looked at again at most this often (only its tip and base read)
ASK_EVERY = 10 * 60000      # GitHub asked again for the commit that merged, at most this often
MOST = 20                   # commits kept on the task (the count is all of them)
TITLE_MAX = 60
# the refusal of a second pull request for a merged one (github.pr_push): the stuck task's attention
STUCK = "is already merged (GitHub deleted its branch)"


def _rev(folder, ref):
    ok, out, _ = git(folder, "rev-parse", "--verify", "--quiet", ref)
    return out if ok and out else None


def _in(folder, a, b):
    return git(folder, "merge-base", "--is-ancestor", a, b)[0]


def upstream(s, t):
    """Its base as the remote has it (what merged went there), else the local branch."""
    from .github import remote_of
    main, base = s.loc["folder"], t.get("base") or "main"
    theirs = f"refs/remotes/{remote_of(main)}/{base}"
    return theirs if _rev(main, theirs) else base


# ---- dmalis/shepherdr#630: "nothing to land" only when it is proven, never a guess --------------------------------------

def base_gone(s, t):
    """Its base found neither as a branch here nor in the remote-tracking refs (deleted since): why ready can't compare,
    or None."""
    from .github import remote_of
    main, base = s.loc["folder"], t.get("base") or "main"
    if _rev(main, f"{upstream(s, t)}^{{commit}}"):
        return None
    return f"its base {base} is gone here (neither {base} nor {remote_of(main)}/{base} is left to compare it with)"


def _unsure(tip, why):
    """left_after's answer when a git check it needs couldn't be made: nothing counted, why said."""
    return {"n": 0, "commits": [], "tip": tip, "on_main": False, "unsure": why}


def _put(folder, base, onto, tip):
    """tip's changes since base put onto `onto` (git merge-tree; with a base, trees are enough): (tree, clean), or
    (None, None) when git couldn't."""
    ok, out, err = git(folder, "merge-tree", "--write-tree", "--no-messages", *([f"--merge-base={base}"] if base else []),
                       onto, tip)
    if base and not ok and "merge-base" in err and "usage:" in err:
        # #923's must-keep 5 (layer 8): git 2.38 and 2.39 have merge-tree --write-tree but no --merge-base. The same
        # three-way merge through throwaway commits whose one merge base holds base's tree: `onto` and `tip` as its
        # two children (unreferenced objects, which gc drops). Turned down: a temporary index's read-tree, which only
        # merges whole files.
        who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "Shepherdr"),
                                                                                ("EMAIL", "shepherdr@localhost"))}
        def made(x, *parent):
            ok, sha, _ = git(folder, "commit-tree", *parent, "-m", "replay", f"{x}^{{tree}}", env=who)
            return sha if ok else None
        root = made(base)
        sides = root and [made(x, "-p", root) for x in (onto, tip)]
        if not (sides and all(sides)):
            return None, None
        ok, out, _ = git(folder, "merge-tree", "--write-tree", "--no-messages", *sides)
    tree = (out.split() or [""])[0]
    return (tree, ok) if re.fullmatch(r"[0-9a-f]{40,64}", tree) else (None, None)


def proof(main, t, tip, up, along=(), since=None):
    """#630: whether all a checkout's work since its merge is on its base's tip `up` now: (sure, files, why), as landed()
    plus why when it can't tell. Its work starts at `since`, else its merged head when that is under tip. Rewritten
    after its merge (a rebase), its own commits are those its base doesn't have; the commits it took from its base on
    the way can't be told from its own pushed there, so when only those differ it can't tell, never guesses. Under its
    base (fast-forwarded there) with a merged head known, all since that head counts."""
    if _tree(main, tip) and _tree(main, tip) == _tree(main, up):
        return True, [], None
    couldnt = f"git couldn't put what it changed onto {up} to compare"
    head = t.get("merged_head")
    head = head if head and _rev(main, f"{head}^{{commit}}") else None
    if since or (head and _in(main, head, tip)):
        sure, files = landed(main, up, since or head, tip, along)
        return sure, files, couldnt if sure is None else None

    def met(a):
        ok, out, _ = git(main, "merge-base", a, tip)
        return out if ok and out else None
    own = None if _in(main, tip, up) else met(up)
    wide = met(head) if head else None
    if own:
        sure, files = landed(main, up, own, tip, along)
        if sure is not True or (wide and wide == own):
            return sure, files, couldnt if sure is None else None
        if not wide:
            return None, [], (f"its own commits are on {up}, but no merged head is here to tell which earlier ones "
                              f"are its own, and its tree still differs from {up}")
    elif not wide:
        return None, [], f"its tip is under {up} and no merged head is known here to tell its own commits by"
    sure, files = landed(main, up, wide, tip, along)
    if sure is None:
        return None, [], couldnt
    if sure or not own:
        return sure, files, None
    return None, files, (f"its own commits are on {up}, but some it took from {up} when it was rewritten (a rebase) "
                         f"aren't there now ({', '.join(files[:3]) or 'some files'}), and Herdr can't tell those from its own")


def has(main, onto, sha):
    """Whether sha's own change (from its first parent) is on `onto` exactly: putting it there changes nothing. git
    cherry's patch-ids only find candidates (they ignore whitespace, an indent moved in Python, say). None when git
    couldn't say."""
    parent = _rev(main, f"{sha}^")
    if not parent:
        return False
    tree, clean = _put(main, parent, onto, sha)
    have = _tree(main, onto)
    if not tree or not have:
        return None
    return bool(clean and tree == have)


def follow_branches(main, t, s=None):
    """The tips of its follow-ups' own branches that are here now (#630): each follow-up's, as it recorded it, else as
    its task says. Never the tip they were cut from: that holds the commits, not proof a follow-up has them."""
    names = list(t.get("after_merge_carries") or [])
    if s is not None:
        names.append(branch_of(s, ((t.get("after_merge") or {}).get("follow_up") or {}).get("id")))
    tips = []
    for br in names:
        sha = _rev(main, f"refs/heads/{br}^{{commit}}") if br else None
        if sha and sha not in tips:
            tips.append(sha)
    return tips


def branch_of(s, tid):
    """The branch of the task with this id, while that task is here, else None."""
    return next((x.get("branch") for x in s.data.get("tasks", []) if tid and x.get("id") == tid), None)


def _keep_carrier(s, t, follow):
    """dmalis/shepherdr#649: the follow-up its after_merge names, kept in after_merge_carries when a refresh drops that
    record's link (a task saved before #630 has it only there). Only one that picked its commits cleanly, as
    cmd_follow_up keeps them: one that didn't starts from its base alone, which proves nothing carried."""
    if not follow or follow.get("picked") is False:
        return
    br = branch_of(s, follow.get("id"))
    have = t.get("after_merge_carries") or []
    if br and br not in have:
        t["after_merge_carries"] = [*have, br]


def _carried(main, along, sha):
    """sha's own change is on one of its follow-ups' branches exactly, now."""
    return any(has(main, b, sha) is True for b in along)


def landed(main, up, since, tip, along=()):
    """Whether everything tip changed since `since` is on its base's tip `up` now: (True, []) proven (the same tree, or
    putting those changes onto it changes nothing); (False, files) not (a commit reverted there, say), with the files
    they'd still change; (None, []) git couldn't tell. along: its follow-ups' branch tips: what they have counts as
    landed too."""
    if _tree(main, tip) and _tree(main, tip) == _tree(main, up):
        return True, []
    onto = up
    for b in along or ():
        if not _in(main, b, tip):
            met = git(main, "merge-base", up, b)[1]
            both, clean = _put(main, met or None, onto, b)
            onto = both if both and clean else onto
    have = _tree(main, onto)
    if not since or not have:
        return None, []
    tree, clean = _put(main, since, onto, tip)
    if not tree:
        return None, []
    if clean and tree == have:
        return True, []
    ok, out, _ = git(main, "diff", "--name-only", "-z", have, tree)  # -z: a name as it is, never C-quoted
    return False, [f for f in out.split("\0") if f.strip()] if ok else []


def _tree(folder, ref):
    return _rev(folder, f"{ref}^{{tree}}")


def note_merged(s, t):
    """At finish: the commit that merged (its branch's tip then), so what comes after it on the branch is known."""
    if t.get("merged") and not t.get("merged_head"):
        from .github import last_tip
        tip = last_tip(s, t)
        if tip:
            t["merged_head"] = tip


def merged_head(s, t, ask=False):
    """The commit its change merged at: GitHub's word for its pull request, else the tip kept when it finished."""
    pr = t.get("pr") or {}
    if t.get("merged_head") and (t.get("merged_head_by") == "github" or not pr.get("number")):
        return t["merged_head"]
    if ask and pr.get("number") and pr.get("repo") and now() - (t.get("merged_head_asked") or 0) >= ASK_EVERY:
        from .github import pr_view
        t["merged_head_asked"] = now()
        s.dirty = True
        v = pr_view(t)
        if v and v.get("state") == "MERGED" and v.get("headRefOid"):
            t["merged_head"], t["merged_head_by"] = v["headRefOid"], "github"
            t.pop("merged_head_asked", None)
    return t.get("merged_head")


def left_after(s, t, ask=False, most=MOST, tip=None):
    """The commits on its branch after its change merged: {n, commits: [{sha, s}], tip, on_main}, or None (none, no
    branch, or the merged commit unknown for a pull request: a squash merge leaves nothing else to tell by). tip: another
    commit's instead of its branch's (dmalis/shepherdr#401: ready's words on its checkout, its branch renamed)."""
    main, br = s.loc["folder"], t.get("branch")
    if t.get("mode") != "worktree" or not br:
        return None
    tip = tip or _rev(main, f"refs/heads/{br}")
    if not tip:
        return None
    gone = base_gone(s, t)
    if gone:
        return _unsure(tip, gone)  # #630: nothing to compare with, so never "nothing came after"
    up = upstream(s, t)
    head = merged_head(s, t, ask)
    # #630: what its follow-ups' own branches have now; a commit whose change one has is carried, each checked
    along = follow_branches(main, t, s)
    if head:
        if tip == head or _in(main, tip, head):
            return None
        # its branch rebased since (onto its base, say): what isn't in the base is what came after
        since = head if _in(main, head, tip) else up
    elif (t.get("pr") or {}).get("number"):
        return None
    else:
        since = up  # merged here, its own commits in the base: whatever isn't came after
    if since != up and _in(main, tip, up):
        # its base took these very commits (fast-forwarded to them): already on main, unless reverted there since
        ok, out, _ = git(main, "log", "--format=%H %s", f"{since}..{tip}")
        if not ok:
            return _unsure(tip, f"git couldn't list its commits since {since[:9]}")
        rows = [["-"] + ln.split(" ", 1) for ln in out.splitlines()]
    else:
        ok, out, _ = git(main, "cherry", "-v", up, tip, since)
        if not ok:
            return _unsure(tip, f"git couldn't compare its commits with {up}")
        rows = [ln.split(" ", 2) for ln in out.splitlines() if ln[:2] in ("+ ", "- ")]
        if since != up:
            # #630: git cherry leaves out commits its base holds by history (merged there): "-" too, checked below
            ok, out, _ = git(main, "log", "--reverse", "--no-merges", "--format=%H %s", f"{since}..{tip}")
            if not ok:
                return _unsure(tip, f"git couldn't list its commits since {since[:9]}")
            listed = {r[1] for r in rows}
            rows += [["-"] + ln.split(" ", 1) for ln in out.splitlines()
                     if ln and ln.split(" ", 1)[0] not in listed and has(main, up, ln.split(" ", 1)[0]) is not True]
    if along:
        rows = [r for r in rows if not _carried(main, along, r[1])]  # a follow-up's branch has this very change
    if not rows:
        return None
    every = [{"sha": r[1], "s": r[2] if len(r) > 2 else ""} for r in rows]
    # #630: on its base by history or by patch (git cherry's "-") is said only once their changes are proven to be there
    # now, as a whole (a revert there since, or a merge that kept the base's side, isn't)
    sure, _, why = proof(main, t, tip, up, along, since if since != up else None)
    if sure:
        return {"n": len(every), "commits": every[:most] if most else every, "tip": tip, "on_main": True}
    # not proven: each commit whose own change isn't on its base now (git cherry's "+", or a "-" reverted there since),
    # oldest first
    new = [c for r, c in zip(rows, every) if r[0] == "+" or has(main, up, r[1]) is not True]
    order = git(main, "rev-list", "--reverse", f"{since}..{tip}")[1].split()
    new.sort(key=lambda c: order.index(c["sha"]) if c["sha"] in order else len(order))
    if new:
        return {"n": len(new), "commits": new[:most] if most else new, "tip": tip, "on_main": False}
    return _unsure(tip, f"each of its commits is on {up} by itself, yet together they don't leave {up} as they would"
                   if sure is False else why)


def _merges_to_nothing(main, up, tip):
    """Merging its tip into the base would change nothing (its later commits squash-merged by another task)."""
    ok, tree, _ = git(main, "merge-tree", "--write-tree", up, tip)
    have = _rev(main, f"{up}^{{tree}}")
    return bool(ok and tree and have and tree.split()[0] == have)


def record(s, t, ask=False, force=False):
    """Keeps after_merge on a merged Done task up to date (cheap: only its tip and base are read while neither
    moved). Returns it, or None."""
    if not t.get("merged") or t.get("state") != "done":
        return None
    main = s.loc["folder"]
    br = t.get("branch")
    tip = _rev(main, f"refs/heads/{br}") if br else None
    # #630's "3:": a key from before its proof is read again; a follow-up's branch moved reads it again too
    key = f"3:{tip}:{_rev(main, upstream(s, t)) if tip else ''}:{','.join(follow_branches(main, t, s))}"
    had = t.get("after_merge")
    if not force and (t.get("after_merge_key") == key):
        return had
    follow = (had or {}).get("follow_up")
    if not tip and follow:
        # dmalis/shepherdr#401: its branch name gone (renamed, deleted): nothing to read it by, so the follow-up that
        # carries its commits stays said, never dropped (a second one would carry them again)
        t["after_merge_key"] = key
        s.dirty = True
        return had
    got = left_after(s, t, ask)
    if got and got.get("unsure"):
        return got  # #630: what it had stays, and it is read again next time
    kept = got is None and bool(follow)
    if kept:
        # carried by its follow-up: still said, its branch reset back too (#630: never offered a second time)
        got = {k: had[k] for k in ("n", "commits", "tip", "on_main") if k in had}
    if got is not None and follow and (kept or (follow.get("tip") == tip and follow.get("picked") is False)):
        got["follow_up"] = follow  # the follow-up has (or, not picked cleanly, carries by hand) exactly these
    if follow and not (got or {}).get("follow_up"):
        _keep_carrier(s, t, follow)  # #649: the record that names it is replaced
    if got != had:
        if got is None:
            t.pop("after_merge", None)
        else:
            t["after_merge"] = got
    t["after_merge_key"] = key
    s.dirty = True
    return got


def unsaved(s, t):
    """Commits after its merge that only its branch holds (none on its base, no follow-up has them): its worktree and
    branch are kept (github.tidy_done)."""
    got = left_after(s, t)
    # a merge commit's own edits keep it too, even when its ordinary commits are on main; one it can't tell is kept
    return bool(got and (got.get("unsure") or not got["on_main"])) or _merge_edits(s, t) or \
        (got is None and not _gone_everywhere(s, t))


def _gone_everywhere(s, t):
    """#630: no commit left to name is safe to tidy only once proven: what its branch changed since its merge is on
    its base or a follow-up's branch now (a commit its base took, then reverted, may be on no other tip)."""
    main, br = s.loc["folder"], t.get("branch")
    tip = _rev(main, f"refs/heads/{br}") if br and t.get("mode") == "worktree" else None
    head = t.get("merged_head")
    head = head if head and _rev(main, f"{head}^{{commit}}") else None
    if not tip or base_gone(s, t) or (head and (tip == head or _in(main, tip, head))):
        return True  # nothing after its merge (base gone: left_after said so already)
    if not head and (t.get("pr") or {}).get("number"):
        return True  # as left_after: a squash merge leaves nothing to tell its own commits by
    return proof(main, t, tip, upstream(s, t), follow_branches(main, t, s))[0] is True


def _merge_edits(s, t):
    """Its branch has merge commits after its merge (git cherry leaves them out) and merging its tip into its base
    would still change something: kept, never offered (a merge's own edits are conflict resolutions, not new work)."""
    main, br = s.loc["folder"], t.get("branch")
    tip = _rev(main, f"refs/heads/{br}") if br and t.get("mode") == "worktree" else None
    head = t.get("merged_head")
    if not tip or not head or tip == head or not _in(main, head, tip):
        return False
    merges = git(main, "rev-list", "--merges", f"{head}..{tip}")[1]
    return bool(merges.strip()) and not _merges_to_nothing(main, upstream(s, t), tip)


def watch(s, t, report):
    """The tick: a merged Done task whose worktree is still there, its branch looked at (its agent may commit there
    after a message)."""
    if t.get("state") != "done" or not t.get("merged") or t.get("archived") or t.get("mode") != "worktree":
        return
    wt = t.get("worktree")
    if not wt or not os.path.isdir(wt) or now() - (t.get("after_merge_looked") or 0) < LOOK_EVERY:
        return
    t["after_merge_looked"] = now()
    had = t.get("after_merge")
    got = record(s, t, ask=True)
    if got and got != had and not got.get("on_main") and not got.get("follow_up") and not got.get("unsure"):
        report.setdefault("after_merge", []).append({"task": s.ref(t), "commits": got["n"]})


def close(s, t):
    """Done again, merged (its pull request merged before): never Working again. Its worktree stays while its agent
    runs or its later commits are only there (tidy_done)."""
    t["merged"] = True
    t["state"], t["done_at"] = "done", now()
    for k in ("attention", "attention_at", "attention_head", "merge_requested", "queue", "queued_at", "merge_queued",
              "kept_open", "merge_failed", "merge_failed_at", "merge_asked", "auto_merge", "ready_turns", "back",
              "progress", "handed_at", "fix_requested", "review_out", "waits_why", "nothing_to_merge", "stopped_by",
              "stopped_why", "stopped_at", "stopped_turns", "after_merge_key"):
        t.pop(k, None)
    s.dirty = True
    return record(s, t, ask=True, force=True)


def merged_before(s, t):
    """At ready: its own pull request merged already and its branch has commits since (ready would push a second one,
    refused): done again, its later commits offered. Returns after_merge ({} when none is left), or None."""
    from .github import github, pr_merged, pr_view
    pr = t.get("pr") or {}
    if pr.get("number") and pr.get("repo"):
        v = pr_view(t)
    else:
        # one its agent opened itself (ready never took it): found by its branch, as the refusal finds it
        repo = github(s) if t.get("branch") else None
        found = pr_merged(t, repo) if repo else None
        if not found:
            return None
        v = {"state": "MERGED", "headRefOid": found.get("headRefOid")}
    head = (v or {}).get("headRefOid")
    if not v or v.get("state") != "MERGED" or not head:
        return None
    main, br = s.loc["folder"], t.get("branch")
    tip = _rev(main, f"refs/heads/{br}") if br else None
    if not tip or tip == head or _in(main, tip, head):
        return None  # nothing since: merged at its tip (ready finishes it as any merged task)
    if not (pr.get("number") and pr.get("repo")):
        # found by its branch name: only this task's own work (a reused name's old pull request is someone else's)
        if not t.get("start") or not _in(main, t["start"], head) or not _in(main, head, tip):
            return None
        t["pr"] = {**pr, "number": found["number"], "url": found.get("url"), "repo": repo}
    from .merged_sweep import note
    note(t, v)   # dmalis/shepherdr#1120: its merged head, and when GitHub merged it
    return close(s, t) or {}


def unstick(s, t, report):
    """The tick: a task left Working again by a refused second pull request (before #48) is done again."""
    if t.get("state") not in ("running", "ready") or STUCK not in str(t.get("attention") or ""):
        return
    if now() - (t.get("unstick_looked") or 0) < ASK_EVERY:
        return
    t["unstick_looked"] = now()
    s.dirty = True
    if merged_before(s, t) is not None:
        t.pop("unstick_looked", None)
        report["done"].append(t["id"])


def counted(n):
    return f"{n} {'change' if n == 1 else 'changes'}"


def follow_up_command(s, t):
    from .launch import own_path
    return f"`{own_path()} follow-up {s.ref(t)} --folder {shlex.quote(s.loc['folder'])}`"


def ready_words(s, t, got, number=None):
    """What ready says to an agent whose task merged already, its later commits now offered. number: ready's --pr, when
    it names another pull request (dmalis/shepherdr#401: handed in as a task of its own, pr_elsewhere.py)."""
    from . import pr_elsewhere
    pr = t.get("pr") or {}
    lead = (f"Pull request #{pr['number']} already merged, so {s.name(t)} is done and stays done"
            if pr.get("number") else f"{s.name(t)}'s change already merged: it is done and stays done")
    number = str(number or "").strip().lstrip("#")
    gone = pr_elsewhere.gone(s, t)
    if number and number != str(pr.get("number") or "") or gone:
        # #401: its checkout is what ready speaks for, so ready's own checks on it come first
        wt = t.get("worktree") if t.get("mode") == "worktree" else None
        held = pr_elsewhere.held_back(s, t, wt)
        if held:
            return held
        said = pr_elsewhere.words(s, t, number, wt, f"{lead}: ready never takes another pull request for it.") \
            if number and number != str(pr.get("number") or "") else None
        if said:
            return said
    base = t.get("base") or "main"
    # its branch renamed in its worktree: only these words read that checkout (its record, follow-up and tidy-up read
    # its branch, as before)
    tip = _rev(gone[0], "HEAD") if gone else None
    whose = f"this checkout ({gone[1]}; its branch {t.get('branch')} is gone here)" if tip else "its branch"
    Whose = whose[0].upper() + whose[1:]

    def by_pr(n):
        it = "it" if n == 1 else "them"
        return (f"put {it} on a new branch, push it, open its pull request, and run ready again with --pr <its number>: "
                "it gives the commands that hand it in as a task of its own.")

    main = s.loc["folder"]
    where, ref = (gone[0], "HEAD") if gone else (main, t.get("branch"))

    def cant_tell(why):
        """#630: a check it needs failed or can't be made: said, with the command that lists its commits since the
        merge, never "End your turn"."""
        head = t.get("merged_head")
        head = head if head and _rev(main, f"{head}^{{commit}}") else None
        look = (f"git -C {shlex.quote(where)} log --oneline {shlex.quote(ref or 'HEAD')}"
                + (f" --not {head}" if head else " -n 20"))
        why = re.sub(r"\brefs/(?:remotes|heads)/", "", why)  # origin/main, as people write it
        return (f". Herdr can't tell what's left to land on {whose}: {why}. Look at its commits since the merge with "
                f"`{look}`; to hand in what isn't on {base} yet, {by_pr(2)}")

    def proven(since=None):
        """#630: before "nothing to land": None once it is proven (landed()), else the words that say what's left or
        that it can't tell."""
        tip_now = _rev(where, ref) if ref else None
        if not tip_now:
            return None
        why = base_gone(s, t)
        if why:
            return cant_tell(why)
        up = upstream(s, t)
        if since and not _in(main, since, tip_now):
            since = None
        sure, files, why = proof(main, t, tip_now, up, follow_branches(main, t, s), since)
        if sure:
            return None
        short = up.split("/", 2)[-1] if up.startswith("refs/") else up  # origin/main, as people write it
        if sure is None:
            return cant_tell(why.replace(up, short))
        head = t.get("merged_head") or ""
        how = (f" was rewritten after it merged ({head[:9]} isn't under it any more, a rebase, say), and" if head and
               _rev(main, f"{head}^{{commit}}") and not _in(main, head, tip_now) else
               f" has work {short} doesn't have now (a commit reverted there, say):")
        n = len(files)
        named = (", ".join(files[:3]) + (f" and {n - 3} more" if n > 3 else "")) if files else "some files"
        look = (f"git -C {shlex.quote(where)} diff {shlex.quote(short)} {shlex.quote(ref)}"
                + (" -- " + " ".join(shlex.quote(f) for f in files) if 0 < n <= 20 else ""))
        return (f". {Whose}{how} putting what it changed onto {short} still changes {n or 'some'} "
                f"{'file' if n == 1 else 'files'} ({named}). Look with `{look}`; to hand in what isn't on {short} yet, "
                f"{by_pr(2)}")

    follow = (got or {}).get("follow_up")
    if tip and not follow:
        got = left_after(s, t, tip=tip)
    if got and got.get("unsure"):
        return lead + cant_tell(got["unsure"])
    edits = own_merges(s, t, tip)
    also = ""
    if edits:
        one = len(edits) == 1
        merges = (f"{'a merge commit' if one else 'merge commits'} after it with edits of {'its' if one else 'their'} "
                  f"own that {base} doesn't have ({_subjects(edits)})")
        hand = f"to hand {'it' if one else 'them'} in, {by_pr(len(edits))}"
        also = f" {Whose} also has {merges}, which a follow-up leaves out (it cherry-picks ordinary commits): {hand}"
    if not got:
        # a rebased checkout no longer has its merged head to count from: its commits read against its base instead
        loose = _rows(main, tip, t.get("merged_head"), upstream(s, t), follow_branches(main, t, s)) if tip else []
        if loose is None:
            return lead + cant_tell(f"git couldn't list its commits against {upstream(s, t)}")
        if loose:
            return (lead + f", never a second pull request. {Whose} has {counted(len(loose))} that {base} doesn't have "
                    f"({_subjects(loose)}): to hand {'it' if len(loose) == 1 else 'them'} in, {by_pr(len(loose))}"
                    + (f" It also has {merges}, which that pull request carries too." if edits else ""))
        if edits:
            return lead + f". {Whose} has {merges}: {hand}"
        return lead + (proven() or f". Nothing on {whose} came after it. End your turn.")
    if follow:
        # #630: each commit since its merge checked against its follow-ups' branches as they are now
        newer = _rows(main, tip, t.get("merged_head"), upstream(s, t), follow_branches(main, t, s)) if tip else []
        if newer is None:
            return lead + cant_tell(f"git couldn't list its commits against {upstream(s, t)}")
        said = lead + f". Its follow-up task {fit(follow.get('title'), TITLE_MAX)} carries its later commits"
        ftip = follow.get("tip") or ""
        lost = [r for r in (newer or []) if ftip and _in(main, r[0], ftip)]
        if lost and follow.get("picked") is not False:
            # #630: commits it carried that its branch doesn't have any more (reset, reverted): offered again
            one = len(newer) == 1
            return (lead + f". Its follow-up task {fit(follow.get('title'), TITLE_MAX)} doesn't have "
                    f"{counted(len(lost))} it carried any more, and {whose} has {counted(len(newer))} no branch here "
                    f"carries ({_subjects(newer)}): to hand {'it' if one else 'them'} in, {by_pr(len(newer))}" + also)
        if newer:
            said += (f" up to {str(follow.get('tip') or '')[:9]}. {Whose} has {counted(len(newer))} since then that it doesn't carry "
                     f"({_subjects(newer)}): to hand {'it' if len(newer) == 1 else 'them'} in, {by_pr(len(newer))}")
            return said + also
        if also:
            return said + "." + also
        return said + (proven() or ". End your turn.")
    if got["on_main"]:
        # proven by left_after (#630): their changes are on its base now
        return lead + (f". Its {counted(got['n'])} since {'is' if got['n'] == 1 else 'are'} already on {base}: nothing "
                       "to carry." + (also or " End your turn."))
    subjects = "; ".join(f"\"{c['s']}\"" for c in got["commits"][:3]) + (" and more" if got["n"] > 3 else "")
    them = "it" if got["n"] == 1 else "them"
    if tip:
        return (lead + f", never a second pull request. {Whose} has {counted(got['n'])} since that {base} doesn't have "
                f"({subjects}). A follow-up reads only its branch {t.get('branch')}, so either give this checkout that "
                f"name back (`git -C {shlex.quote(gone[0])} branch -m {shlex.quote(t.get('branch'))}`), then start a "
                f"follow-up task that carries {them} from {base}: {follow_up_command(s, t)}; or, for a pull request of "
                f"its own, {by_pr(got['n'])}{also}")
    return (lead + f", never a second pull request. {Whose} has {counted(got['n'])} since that "
            f"{base} doesn't have ({subjects}). Start a follow-up task that carries {them} "
            f"from {base}: {follow_up_command(s, t)}. Its card offers the same to the person.{also}")


def _subjects(rows):
    return "; ".join(f"\"{r[1]}\"" for r in rows[:3]) + (" and more" if len(rows) > 3 else "")


def _rows(folder, tip, before, up, along=()):
    """Ordinary commits on tip after before (when known here) whose change up doesn't have now, oldest first:
    [(sha, subject)]. git cherry's patch-ids find those cherry-picked onto up, and each is checked to be there exactly
    (#630: reverted since, it's still left); nor one whose change a follow-up's branch has now (the same change
    committed again after a reset isn't offered twice). With before under tip, those up holds by history (merged there,
    then reverted) are checked too. None when git couldn't list them."""
    before = before if before and _rev(folder, f"{before}^{{commit}}") else None
    whole = bool(before and _in(folder, before, tip))
    ok, out, _ = git(folder, "log", "--reverse", "--no-merges", "--format=%H %s", tip,
                     *(f"^{x}" for x in ((before,) if whole else (up, before)) if x))
    if not ok:
        return None
    rows = [tuple((ln.split(" ", 1) + [""])[:2]) for ln in out.splitlines() if ln.strip()]
    rows = [r for r in rows if has(folder, up, r[0]) is not True]  # its change on up exactly, by patch or by history
    if rows and along:
        rows = [r for r in rows if not _carried(folder, along, r[0])]
    return rows


def own_merges(s, t, tip=None):
    """Merge commits after its merge with edits of their own (a conflict resolved, a change made in the merge) that its
    base still lacks: [(sha, subject)] (dmalis/shepherdr#401: ready's words; a clean merge has none). tip: another
    commit's instead of its branch's."""
    from .pr_elsewhere import _own_edits
    main, br = s.loc["folder"], t.get("branch")
    tip = tip or (_rev(main, f"refs/heads/{br}") if br and t.get("mode") == "worktree" else None)
    head = t.get("merged_head")
    if not tip or tip == head:
        return []
    up = upstream(s, t)
    # read against its base (a rebased checkout no longer has its merged head), its merged head left out when there
    nots = [x for x in (up, head) if x and _rev(main, f"{x}^{{commit}}")]
    ok, out, _ = git(main, "log", "--merges", "--reverse", "--format=%H %s", tip, "--not", *nots)
    rows = [tuple((ln.split(" ", 1) + [""])[:2]) for ln in out.splitlines() if ln.strip()] if ok else []
    return [r for r in rows if _own_edits(main, r[0], onto=up)]


def reply_note(s, t):
    """Said to a merged Done task's agent under the person's message: the task stays done."""
    return (f"(Herdr: {s.name(t)} is done, its change merged, and it stays done. Commits you make on its branch now are "
            f"offered to the person as a follow-up task; to start it yourself once they're committed: {follow_up_command(s, t)}.)")


def follow_title(got):
    first = fit(got["commits"][0]["s"] or "Follow-up", TITLE_MAX)
    return first if got["n"] == 1 else fit(f"{first} and {got['n'] - 1} more", TITLE_MAX)


def follow_prompt(s, t, got, base, picked, conflict):
    lines = "\n".join(f"- {c['sha'][:9]} {c['s']}" for c in got["commits"])
    ref = s.ref(t)
    how = (f"This task's branch starts from {base}'s newest with {'it' if got['n'] == 1 else 'them'} cherry-picked on top."
           if picked else
           f"Herdr couldn't cherry-pick {'it' if got['n'] == 1 else 'them'} onto {base}'s newest"
           + (f" (conflicts in {', '.join(conflict[:8])})" if conflict else "") +
           f", so this branch starts from {base} alone: carry them over yourself with `git cherry-pick "
           f"{' '.join(c['sha'] for c in got['commits'])}`, resolving what collides.")
    return (f"A follow-up to {s.name(t)} ({ref}): its pull request merged, and its branch {t.get('branch')} got "
            f"{counted(got['n'])} after that, not on {base} yet:\n{lines}\n\n{how} Check that they still fit {base} as it "
            f"is now, run the tests for what they touch, and hand it in as usual.")


def carry(main, start, shas, branch):
    """Makes `branch` at `start` with `shas` cherry-picked on top, in a scratch worktree of its own (the task's own
    worktree is made at its start, as any task's, so its setup runs there). Returns (picked, conflicting files)."""
    tmp = tempfile.mkdtemp(prefix="shepherdr-follow-up-")
    path = os.path.join(tmp, "w")
    try:
        ok, _, err = git(main, "worktree", "add", "--quiet", "--no-track", "-b", branch, path, start)
        if not ok:
            raise Fail(f"Couldn't make the follow-up's branch {branch}: {err}")
        ok, _, _ = git(path, "cherry-pick", "--allow-empty", *shas)
        if ok:
            return True, []
        files = git(path, "diff", "--name-only", "--diff-filter=U")[1].split()
        git(path, "cherry-pick", "--abort")
        git(path, "reset", "--quiet", "--hard", start)
        return False, files
    finally:
        git(main, "worktree", "remove", "--force", path)
        shutil.rmtree(tmp, ignore_errors=True)
        git(main, "worktree", "prune")


def cmd_follow_up(args):
    """A merged task's commits after its merge, as a new task from its base (above): added and started (or queued, as
    start would)."""
    from .start_gate import begin
    from .launch_gate import added, caller, intend
    from .launch import branch_for, default_space, fresh_start
    from .output import say, view
    from .queues import queue_reason
    from .settings import check_automatic_agent, worker_argv, worktrees_on
    from .store import open_store
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] != "done" or not t.get("merged"):
            raise Fail(f"{s.name(t)} hasn't merged yet: what's on its branch goes in with its own ready.")
        main, base = s.loc["folder"], t.get("base") or "main"
        space = t.get("space") or default_space()
        if not worktrees_on(s, space):
            raise Fail(f"Worktrees are off here, and a follow-up needs a branch of its own (it carries {s.name(t)}'s commits "
                       f"on one): turn worktrees on in Settings, or cherry-pick them by hand.")
        # its base fetched first (as any start's), so what's on main is judged against main as it is now
        start = fresh_start(main, base)
        got = record(s, t, ask=True, force=True)
        if not got:
            raise Fail(f"Nothing on {s.name(t)}'s branch came after its merge.")
        if got.get("unsure"):
            raise Fail(f"Herdr can't tell what's left to land on {s.name(t)}'s branch: {got['unsure']}. Look with `git -C "
                       f"{shlex.quote(main)} log --oneline {shlex.quote(t.get('branch') or 'HEAD')}`, then cherry-pick "
                       "what isn't on its base yet by hand.")
        if got.get("follow_up"):
            raise Fail(f"Its follow-up {got['follow_up'].get('title')} ({got['follow_up'].get('ref')}) has them already.")
        if got["on_main"]:
            raise Fail(f"Already on {t.get('base') or 'main'}: {s.name(t)}'s {counted(got['n'])} after its merge {'is' if got['n'] == 1 else 'are'} there. Nothing to carry.")
        title = follow_title(got)
        n = s.new(title, "", "worktree")
        added(n, caller(args))  # layer 3d: added and started (below) in this one write, by its caller
        intend(n, "now", args=args)
        if t.get("space"):
            n["space"] = t["space"]
        if t.get("base_set"):
            n["base"], n["base_set"], n["base_by"] = t["base"], True, t.get("base_by") or "task"
        else:
            n["base"] = base
        n["follows"] = s.ref(t)
        n["start"] = _rev(main, start)
        branch = branch_for(s, n)
        n["branch"] = branch
        every = left_after(s, t, most=None)
        every = every if every and every["commits"] and not every.get("unsure") else got
        picked, conflict = carry(main, n["start"], [c["sha"] for c in every["commits"]], branch)
        n["prompt"] = follow_prompt(s, t, every, base, picked, conflict)
        t["after_merge"]["follow_up"] = {"id": n["id"], "ref": s.ref(n), "title": title, "tip": every["tip"], "at": now(),
                                          **({} if picked else {"picked": False})}
        if picked:
            # carried: newer commits on its branch are offered again; not picked cleanly, its branch stays its own
            # until main has them (unsaved())
            t["after_merge_carried"] = every["tip"]  # the very tip whose commits were picked
            # #630: where they are now, each follow-up's, to check a change against
            t["after_merge_carries"] = [*(t.get("after_merge_carries") or []), branch]
        s.dirty = True
        argv = worker_argv(s, n, space)
        check_automatic_agent(argv)
        reason = queue_reason(s, n)
        if reason:
            n["state"], n["queued_at"] = "queued", now()
            n["queue"] = {"argv": argv, "space": space, "parent": None}
        else:
            begin(s, n, argv, space)
        v = view(s, n)
    words = (f"Follow-up {s.name(n)} added (its key, for commands only: {s.ref(n)}), from {base} with "
             f"{counted(got['n'])} of {s.name(t)}" + (" cherry-picked" if picked else ": they didn't cherry-pick cleanly, its agent carries them")
             + (f"; queued ({reason})." if reason else "; started."))
    say(args, {**v, "follows": s.ref(t), "picked": picked, **({"conflict": conflict} if conflict else {})}, words)
