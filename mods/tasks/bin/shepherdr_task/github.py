"""GitHub and merging: pull requests, checks, and finishing a merged task."""

import contextlib
import json
import os
import re
import shutil
import time

from .base import Fail, GH, git, hc_json, lsof_path, now, run, STORE
from .agents import agent_running, detail, fit, live_agents, live_helpers, mid_turn_agents
from .after_accept import start as after_accept
from . import issue_link, rebased_push
from . import ghbudget
from .agent_word import rests_clean


# ---- GitHub ---------------------------------------------------------------------------------

def gh(*args, cwd=None):
    # dmalis/shepherdr#201: GitHub said the hour's request limit ran out: nothing that spends it goes out till it resets
    until = ghbudget.held(args)
    if until:
        return False, "", ghbudget.held_err(until)
    # gh not installed (or not on this caller's PATH, as a background service's): it doesn't work here, said plainly
    try:
        r = run([GH, *args], cwd=cwd or STORE)
    except FileNotFoundError:
        return False, "", "gh isn't installed here (GitHub CLI)"
    err = (r.stderr or r.stdout).strip()
    if r.returncode != 0 and ghbudget.limited(err):
        err = ghbudget.refused(args, err)  # dmalis/shepherdr#1166: gh signed out here says so, never a limit's wait
    return r.returncode == 0, r.stdout.strip(), err


# #1490: what the scheduler asked GitHub with the task list's lock let go (tick.prefetch()), each answer used once by
# the call below that would ask it again under the lock; cleared after its list's turn.
_ANSWERS = {}
_ASK = object()


@contextlib.contextmanager
def answered(found):
    _ANSWERS.clear()
    _ANSWERS.update(found or {})
    try:
        yield
    finally:
        _ANSWERS.clear()


def answer(*key):
    """An answer asked ahead (answered()), else _ASK."""
    return _ANSWERS.pop(key, _ASK)


def github(s):
    """The repo on GitHub ("owner/name") when it has a GitHub remote and gh works there; asked
    again after an hour. None: tasks merge locally. gh failing on a repo whose remote is on GitHub
    (a network blip, its sign-in lapsed) is never remembered as "not on GitHub" (#988: that hour of
    None merged a task locally while its pull request stayed open): None, with why in
    github_unreachable(s)."""
    if s.loc["kind"] != "repo" or not shutil.which(GH):
        return None
    g = s.data.get("github") or {}
    # dmalis/shepherdr#352: the repo of the remote ready pushes to, named; an answer kept from another remote's (every one
    # from before: gh's own pick, the parent in a fork's clone) is asked again
    mine = pushed_repo(s.loc["folder"])
    # one from before #352 (no "from") that named this same repo stands: only gh's other pick, a fork's parent, is asked again
    same = g.get("from") == mine or ("from" not in g and bool(mine) and str(g.get("repo") or "").lower() == mine.lower())
    if g and now() - g.get("at", 0) < 3600000 and same:
        return g.get("repo")
    archived = None
    if mine:
        ok, out, err = gh("repo", "view", mine, "--json", "nameWithOwner,isArchived", cwd=s.loc["folder"])
        try:
            got = json.loads(out) if ok and out else {}
        except ValueError:
            got = {}
        ok, out = ok and bool((got or {}).get("nameWithOwner")), str((got or {}).get("nameWithOwner") or "")
        if ok and got.get("isArchived"):
            # dmalis/shepherdr#385: GitHub keeps it read-only (no push, pull request or merge there): its tasks merge here
            archived, out = out, ""
    else:
        ok, out, err = gh("repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner", cwd=s.loc["folder"])
    if not ok and g.get("repo") and same and ghbudget.limited(err):
        return g["repo"]  # dmalis/shepherdr#201: GitHub's request limit, not a new answer: the repo it said, asked again later
    if not (ok and (out or archived)) and not settled(err) and on_github(s.loc["folder"]):
        s.github_error = err or "gh couldn't read the repo"
        return None
    s.data["github"] = {"repo": out if ok and out else None, "at": now(), "from": mine,
                        **({"archived": archived} if archived else {})}
    s.dirty = True
    return s.data["github"]["repo"]


def archived(s):
    """dmalis/shepherdr#385: the GitHub repo its remote names, when GitHub says it is archived (github() then None), else None."""
    return (s.data.get("github") or {}).get("archived") if github(s) is None else None


def pushed_repo(folder):
    """dmalis/shepherdr#352: "owner/name" of the github.com repo the folder's remote (remote_of) pushes to, from its URL as
    configured (its pushurl first; never rewritten by insteadOf), else None (another host, no remote)."""
    remote = remote_of(folder)
    for key in (f"remote.{remote}.pushurl", f"remote.{remote}.url"):
        ok, url, _ = git(folder, "config", "--get", key)
        if ok and url:
            m = re.search(r"github\.com[:/]+([\w.-]+/[\w.-]+?)(?:\.git)?/*$", url.strip())
            return m.group(1) if m else None
    return None


# gh's answers that say for sure it won't work here (never signed in, no such repo or no access): tasks
# merge locally, as before; anything else (the network, GitHub's own errors) may pass.
SETTLED = ("auth login", "not logged in", "could not resolve to a repository", "none of the git remotes",
           "no git remotes", "not a git repository", "isn't installed")


def settled(err):
    # dmalis/shepherdr#1166: gh signed out only where it ran (a task's sandbox) is never "not on GitHub"
    return not ghbudget.signed_out(err) and any(x in (err or "").lower() for x in SETTLED)


def on_github(folder):
    """A remote of the repo at folder points at github.com."""
    ok, out, _ = git(folder, "remote", "-v")
    return ok and bool(re.search(r"github\.com[:/]", out))


def github_unreachable(s):
    """Why GitHub couldn't be asked about a repo whose remote is there (github() said None), else None."""
    return getattr(s, "github_error", None) if s.loc["kind"] == "repo" and shutil.which(GH) else None


def released(s):
    """The task list's lock let go around slow git work (Store.released(), #1007); a no-op elsewhere."""
    let_go = getattr(s, "released", None)
    return let_go() if let_go else contextlib.nullcontext()


def remote_of(main):
    names = git(main, "remote")[1].split()
    return "origin" if "origin" in names else (names[0] if names else "origin")


class Unpublished(Fail):
    """dmalis/shepherdr#260: its branch holds commits of its base that aren't on the remote: nothing was pushed."""


class Unsaid(Fail):
    """dmalis/shepherdr#548 (review round 3): handed in without review, its pull request's description couldn't be made to
    say so: never Ready (nor Accept) until it does."""


class VisionUnsaid(Unsaid):
    """dmalis/shepherdr#581: its pull request's description couldn't be given this hand-in's vision answers: nothing of this
    hand-in is kept (vision.unsaved, from cmd_ready), so the task's answers still match what the description says."""


class Refused(Unsaid):
    """dmalis/shepherdr#635: GitHub refused one of this hand-in's edits of its pull request (its title, its description,
    a line or part of it): nothing of the hand-in is kept and its merge is held (vision.unsaved, from cmd_ready)."""
    refused_edit = True


class VisionRefused(Refused, VisionUnsaid):
    """dmalis/shepherdr#635: the edit that carried this hand-in's vision answers, refused."""


class TitleUnsent(Refused):
    """dmalis/shepherdr#635 (review round 3): its description unread, a new title wasn't sent alone, since the Part of #n
    lines it may lack would need an edit of their own after it: nothing of the hand-in kept, as for a refused edit (no
    edit of it reached GitHub), and ready runs again."""


class Superseded(Fail):
    """dmalis/shepherdr#635: another ready saved its own hand-in of this task while this one had the list let go: this
    one stops, nothing of it saved (no save_store), and the newer one's pin, pull request and state stay its own."""


def superseded(task, mine):
    """Raises Superseded when the task's hand-in mark (cmd_ready's ready_try) is no longer this command's (mine)."""
    if task.get("ready_try") != mine:
        raise Superseded("A newer ready of this task was saved while this one pushed: this hand-in wasn't saved, and "
                         "the newer one stands (its words, its commit and its pull request).")


def unsaid_says(task):
    """What its pull request's description must say before it is Ready (dmalis/shepherdr#548: handed in without review;
    #558: a must-fix moved to a follow-up), or None when it needn't say anything of the kind."""
    from .review_without import holds
    from .review_decide import moved
    if holds(task):
        return "no review ran"
    return f"its must-fix moved to {moved(task)['issue']}" if moved(task) else None


def again_words(err):
    """When to run ready again after GitHub refused: after its request limit resets, else now."""
    until = ghbudget.reset_at() if ghbudget.limited(err) else None
    return f"run ready again after {ghbudget.clock(until)}." if until else "run ready again."


class Held(list):
    """unpublished()'s answer: the held commits, newest first; absent: its base isn't on the remote at all."""
    absent = False

    def __bool__(self):
        return self.absent or len(self) > 0


def remote_bases(s, wt, remote, base):
    """dmalis/shepherdr#260: the remote's base tip at each place its push goes (a pushurl of its own, when the remote has
    one, else its url, fetched fresh): a sha each, "" where that branch isn't, None where it can't be read just now."""
    fetch_url = git(wt, "remote", "get-url", remote)[1].strip()
    ok, out, _ = git(wt, "remote", "get-url", "--push", "--all", remote)
    urls = [u for u in out.split() if u] if ok else []
    missing = lambda err: "couldn't find remote ref" in (err or "").lower()  # noqa: E731
    if not urls or urls == [fetch_url]:
        with released(s):
            ok, _, err = git(wt, "fetch", "-q", "--no-tags", remote, f"+refs/heads/{base}:refs/remotes/{remote}/{base}")
        if not ok and missing(err):
            return [""]
        # unreadable just now: where ready's own fetch (collision()) saw it moments ago
        return [git(wt, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{base}^{{commit}}")[1].strip() or None]
    tips = []
    for url in urls:
        with released(s):
            ok, _, err = git(wt, "fetch", "-q", "--no-tags", url, f"refs/heads/{base}")
        tips.append(git(wt, "rev-parse", "--verify", "--quiet", "FETCH_HEAD^{commit}")[1].strip() or None if ok
                    else ("" if missing(err) else None))
    return tips


def unpublished(s, task):
    """dmalis/shepherdr#260: the commits of its base branch its push would publish: on its branch, in its base here (or
    where it started), not on the remote's base (where its push goes), and no change the remote's base already has
    (patch-equal: the person pushed them rebased); merge commits too. Also its own commits that replay one of those under
    another id (a rebase, a cherry-pick). Held, newest first, [sha, short, subject] each; absent when the remote has no
    such base (its pull request couldn't open there, and the push would publish the base with it). Empty when none, or
    when the remote can't be read just now (its push can't go either)."""
    main, br, base = s.loc["folder"], task.get("branch"), task.get("base") or "main"
    wt = task.get("worktree") if task.get("worktree") and os.path.isdir(task["worktree"]) else main
    held = Held()
    if not br or commit_base(task):
        return held
    ok, tip, _ = git(wt, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}")
    if not (ok and tip):
        return held
    remote = remote_of(main)
    theres = remote_bases(s, wt, remote, base)
    if "" in theres:
        # a stacked task's parent not pushed yet: its branch (and what it holds, the person's commits too) is that task's
        # ready to publish. One merged and gone from GitHub is the restack's (stack.py); any other base GitHub lacks, its
        # pull request can't open there either, as GitHub then says
        if any(o is not task and o.get("branch") == base and o.get("state") != "done" for o in s.data.get("tasks") or []):
            held.absent = True
        return held
    start = task.get("start")
    began = bool(start) and git(wt, "merge-base", "--is-ancestor", start, tip)[0]
    known = bool(start) and git(wt, "cat-file", "-e", f"{start}^{{commit}}")[0]
    here = f"refs/heads/{base}" if git(wt, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}")[0] else None
    points = git(wt, "merge-base", "--all", tip, here)[1].split() if here else []
    # never "its own" by place: a branch rebased onto the person's main has their commits on its own line too. A main
    # the person moved onto its work is refused as well (theirs to push).
    points = list(dict.fromkeys(points + ([start] if began else [])))
    found = {}
    fmt = "--format=%m%x09%H%x09%h%x09%ct%x09%s"
    for there in [t for t in theres if t]:
        for p in points:
            ok, log, _ = git(wt, "log", "--cherry-pick", "--right-only", fmt, f"{there}...{p}")
            for line in log.splitlines() if ok else []:
                parts = line.split("\t", 4)
                if len(parts) == 5 and parts[1]:
                    found[parts[1]] = (parts[3], parts[1:3] + parts[4:])
        # its own commits that are one of those replayed: patch-equal to a commit of the base here (or where it began)
        # that isn't on the branch, nor on the remote
        for p in [x for x in (here, start if known else None) if x]:
            ok, log, _ = git(wt, "log", "--left-only", "--cherry-mark", "--no-merges", fmt, f"{tip}...{p}", f"^{there}")
            for line in log.splitlines() if ok else []:
                parts = line.split("\t", 4)
                if len(parts) == 5 and parts[0] == "=" and parts[1]:
                    found[parts[1]] = (parts[3], parts[1:3] + parts[4:])
    held += [x for _, x in sorted(found.values(), key=lambda v: v[0], reverse=True)]
    return held


def unpublished_words(s, task, held):
    """What ready says to the agent for unpublished(): which commits, why nothing went out, and how to move only its own
    work onto the remote's base (a rebase that leaves every held commit out, when one does); a stacked task's base, its
    parent's commits, is that task's ready to push."""
    br, base, remote = task.get("branch"), task.get("base") or "main", remote_of(s.loc["folder"])
    wt = task.get("worktree") or s.loc["folder"]
    parent = next((o for o in s.data.get("tasks") or [] if o is not task and o.get("branch") == base and o.get("state") != "done"), None)
    if getattr(held, "absent", False):
        words = (f"{base} isn't on {remote}: its pull request would have no base there, and pushing {br} would publish "
                 f"{base}'s commits with it. Nothing was pushed. ")
        if parent:
            return words + f"{base} is the task {s.name(parent)}'s branch: its own ready pushes it. Run ready again once it has."
        return words + f"Pushing {base} is the person's to do, never yours; then ready again passes."
    n = len(held)
    listed = "; ".join(f"{short} {subject}" for _, short, subject in held[:5]) + (f"; and {n - 5} more" if n > 5 else "")
    words = (f"{br} holds {n} commit{'s' if n > 1 else ''} of {base} that {'aren' if n > 1 else 'isn'}'t on {remote} yet "
             f"({listed}): its pull request would publish and merge {'them' if n > 1 else 'it'} too. Nothing was pushed. ")
    if parent:
        return words + (f"{base} is the task {s.name(parent)}'s branch: its own ready pushes them. Run ready again once it has.")
    start = task.get("start")
    tip = git(wt, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}")[1]
    began = bool(start and tip) and git(wt, "merge-base", "--is-ancestor", start, tip)[0]
    here = f"refs/heads/{base}"
    places = ([start] if began else []) + (git(wt, "merge-base", "--all", tip, here)[1].split() if tip else []) + [here]
    # the first place every held commit is under: the rebase replays only what came after it, none of them
    point = next((p for p in dict.fromkeys(places)
                  if all(git(wt, "merge-base", "--is-ancestor", sha, p)[0] for sha, _, _ in held)), None) if tip else None
    point = git(wt, "rev-parse", "--verify", "--quiet", f"{point}^{{commit}}")[1].strip() if point else ""
    if point:
        move = (f"move only your own commits onto {remote}/{base}: `git rebase --onto {remote}/{base} {point[:12]}` (it "
                f"replays the commits after {point[:9]}, none of those; check `git log {remote}/{base}..` after), then run "
                "ready again.")
    else:
        move = (f"rebuild your branch on {remote}/{base} with only your own commits (a new branch from {remote}/{base}, "
                "then `git cherry-pick` each of yours), then run ready again.")
    them, they = ("them", "They aren't") if n > 1 else ("it", "It isn't")
    return words + (f"{they} this task's to publish: {move} If the person wants {them} published, pushing {base} is "
                    "theirs to do, never yours; then ready again passes.")


def pr_push(s, task, repo):
    """Push the task's branch, or the branch of a PR it explicitly took, under a branch-specific lease."""
    wt, br = task["worktree"], task["branch"]
    remote = remote_of(s.loc["folder"])
    pr = task.get("pr") or {}
    to = pr.get("branch") or br
    base = task.get("base") or "main"
    if to == base or pr.get("from_base") or (to != br and not pr.get("taken")):
        raise Fail(f"Can't push this task to {to}. Use the task's own branch or explicitly take its pull request.")
    # dmalis/shepherdr#260: before anything goes out (a push, taking it out of GitHub's merge queue)
    held = unpublished(s, task)
    if held:
        raise Unpublished(unpublished_words(s, task, held))
    ref = f"refs/heads/{to}"
    has, tip, _ = git(wt, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}")
    seen, there, err = git(wt, "ls-remote", remote, ref)
    if not seen:  # dmalis/shepherdr#97: never a lease on the tracking ref alone, which a fetch moves to someone else's push
        seen, there, err = rebased_push.look_again(wt, remote, ref)
        if not seen:
            raise Fail(f"Couldn't read {to} on GitHub to push {br}, twice, a few seconds apart; nothing was pushed. "
                       "Run ready again in a minute.\n" + push_error("", err))
    if has and tip and seen and there.split()[:1] == [tip]:
        if (task.get("pushed") or {}).get("sha") != tip:  # dmalis/shepherdr#74: its merge is pinned to it (merge_wait)
            task["pushed"] = {"sha": tip, "at": now()}
        if to != br:
            pr["lease"] = tip
        return
    # #1215: GitHub locks a branch while its pull request sits in the merge queue (its push is refused):
    # out of the queue first; ready puts it back once its checks pass (finalize()).
    q = queue_entry(task) if pr.get("number") and pr.get("repo") else None
    if q and q["in"]:
        ok, err = unqueue(q)
        if not ok:
            raise Fail(f"Couldn't take pull request #{pr['number']} out of GitHub's merge queue to push {br}: {err}")
        task["dequeued"] = now()
        task.pop("merge_queued", None)
    # #1497: its branch gone on the remote (GitHub deletes it once its pull request merged): the lease is "not there",
    # never the stale tracking ref (git refuses that as "stale info"). A merged pull request's branch takes no more.
    gone = seen and not there.strip()
    if gone and to == br:
        done = pr_merged(task, repo) if repo else None
        if done:
            raise Fail(f"Pull request #{done['number']} for {br} is already merged (GitHub deleted its branch), and {br} has "
                       f"commits since. Put them on a new branch (a new task) rather than a second pull request.")
    tracking = git(wt, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{to}")[1]
    expected = (pr.get("lease") or tracking) if to != br else ("" if gone else tracking)
    # dmalis/shepherdr#97: the commit there when the task had it (a stale tracking ref, a taken PR with no saved tip), else
    # one git refuses; never the tracking ref alone, which a fetch moves to someone else's push
    if seen and there.strip():
        saved = [pr.get("lease"), (task.get("pushed") or {}).get("sha")]
        expected = rebased_push.lease(wt, br, there.split()[0], saved)
    # Older taken PRs may have no saved tip and no tracking ref. Git can still push a fast-forward.
    lease = [f"--force-with-lease={ref}:{expected}"] if to == br or expected else []
    mine = task.get("ready_try")
    with released(s):
        ok, out, err, again = rebased_push.push(wt, remote, ref, br, tip, [*lease, *(["-u"] if to == br else []), remote,
                                                                       f"refs/heads/{br}:{ref}"])
    superseded(task, mine)   # dmalis/shepherdr#635: before its pin (pushed) or its pull request is touched
    if not ok:
        raise Fail(f"Couldn't push {br}" + (f" to {to}" if to != br else "") + f": {rebased_push.said(out, err, again, push_error)}")
    task["pushed"] = {"sha": tip, "at": now()}
    current = task.get("pr") or {}
    if to != br and current.get("branch") == to and current.get("number") == pr.get("number"):
        current["lease"] = tip


def pr_open(s, task, repo, summary=None):
    """Pushes the task's branch and opens its pull request (or keeps the open one, also one opened
    by hand or by its agent for the branch: SHEP-13's "already exists"). Its description follows
    each ready (#1004) when Herdr wrote it."""
    br = task["branch"]
    pr_push(s, task, repo)
    pr = task.get("pr") or {}
    if pr.get("number"):
        # its own repo: one kept from before #352 may be another than the remote ready pushes to now
        look = lambda: gh("pr", "view", str(pr["number"]), "--repo", pr.get("repo") or repo, "--json", "state", "-q", ".state")
        ok, out, err = look()
        says = unsaid_says(task)
        if not ok and says and not ghbudget.limited(err):
            # dmalis/shepherdr#548: a one-off refusal (a 503) is asked once more a few seconds later, as a push's look is
            time.sleep(rebased_push.RETRY_S)
            ok, out, err = look()
        if not ok and says:
            # dmalis/shepherdr#548 (review round 4): GitHub didn't say whether it is open (a limit, an outage): handed in
            # without review, it isn't Ready (nor Accepted) until its description is known to say so; #558's final
            # check: a must-fix moved to a follow-up, the same
            raise Unsaid(f"Couldn't read pull request #{pr['number']} on GitHub, so it isn't known to say {says}: "
                         f"its work is pushed, but it isn't Ready until it does; {again_words(err)}")
        if ok and out == "OPEN":
            pr_describe(s, task, summary)
            linked_then_noted(task, repo, pr.get("repo") or repo, summary)  # dmalis/shepherdr#298, #635
            return pr
        if ok and pr.get("taken"):
            # --pr (#1155): the pull request it took is closed: said, never a new one of its own instead.
            raise Fail(f"Pull request #{pr['number']}, which this task took, is {out.lower() or 'not open'}. Reopen it, take "
                       f"another (ready --pr <n>), or let it go (ready --pr \"\") for a pull request of its own.")
        if pr.get("branch"):
            # The other branch's pull request it continued was closed or merged: its own branch from here.
            task.pop("pr")
            return pr_open(s, task, repo, summary)
    if pr_adopt(task, repo):
        pr_describe(s, task, summary)
        linked_then_noted(task, repo, repo, summary)  # dmalis/shepherdr#298, #635
        return task["pr"]
    # SHEP-59: never a second pull request for a branch that already had one merged (one at its tip
    # is done before this: already_merged()); commits made since go on a new branch.
    done = pr_merged(task, repo)
    if done:
        raise Fail(f"Pull request #{done['number']} for {br} is already merged, and {br} has commits since. "
                   f"Put them on a new branch (a new task) rather than a second pull request.")
    if commit_base(task):
        raise Fail(f"This task's base is a commit ({task['base'][:9]}), not a branch: its folder was on a detached commit "
                   f"when it started. Give it a branch to merge into (shepherdr-task edit <task> --base <branch>), then ready again.")
    ok, out, err = gh("pr", "create", "--repo", repo, "--head", br, "--base", task.get("base") or "main",
                      "--title", pr_title(s, task), "--body", pr_body(s, task, summary, repo),
                      *(["--draft"] if task.get("pr_draft") else []))
    task.pop("pr_title_new", None)
    task.pop("pr_body_new", None)
    if not ok or not out:
        raise Fail(f"Couldn't open a pull request: {err}")
    url = out.split()[-1]
    task["pr"] = {"number": int(url.rstrip("/").split("/")[-1]), "url": url, "repo": repo}
    issue_link.ensure(task, repo, gh)  # dmalis/shepherdr#298: pr_body() wrote them; read back from GitHub
    if summary and summary.strip():
        task["pr_note"] = {"number": task["pr"]["number"], "said": summary.strip()}  # its body says it already
    return task["pr"]


def push_error(out, err, lines=15):
    """What a failed push said, for ready's refusal (#963): a pre-push hook's own words (what failed,
    where its log is) often go to stdout, which git leaves there; both, its last lines only."""
    said = [x for x in (out + "\n" + err).splitlines() if x.strip()]
    return "\n".join(said[-lines:]) or "git push failed"


def linked_then_noted(task, repo, there, summary):
    """dmalis/shepherdr#298: its open pull request's Part of #n lines, read back (else ready fails); then ready's summary
    comment (pr_note). dmalis/shepherdr#635: never this hand-in's summary on a pull request whose edit GitHub refused,
    since nothing of that hand-in is kept."""
    try:
        issue_link.ensure(task, repo, gh)
    except issue_link.Unlinked as e:
        if summary and not getattr(e, "refused_edit", False):
            pr_note(task, there, summary)   # a failed read keeps its hand-in (Unlinked saves it): said there too, as before
        raise
    if summary:
        pr_note(task, there, summary)


def pr_note(task, repo, summary):
    """Ready's summary on the task's open pull request: one comment, edited in place on a later ready, and
    nothing when it says the same as last time (#1058: each ready posted another copy under the person's
    name). task["pr_note"] = {number, id (the comment's), said}, for the pull request it was on."""
    summary = (summary or "").strip()
    number = task["pr"]["number"]
    note = task.get("pr_note") or {}
    if note.get("number") != number:
        note = {"number": number}
    if not summary or note.get("said") == summary:
        return
    if note.get("id"):
        ok, _, _ = gh("api", "-X", "PATCH", f"repos/{repo}/issues/comments/{note['id']}", "-f", f"body={summary}")
        if ok:
            task["pr_note"] = {**note, "said": summary}
            return
    # none yet, or it was deleted: a new one, its id (gh prints the comment's link, …#issuecomment-<id>) kept
    ok, out, _ = gh("pr", "comment", str(number), "--repo", repo, "--body", summary)
    if ok:
        m = re.search(r"#issuecomment-(\d+)", out or "")
        task["pr_note"] = {"number": number, "id": int(m.group(1)) if m else None, "said": summary}


# #1208: Shepherdr's part of a pull request's description, between these marks: a later ready rewrites only that part,
# and keeps what a person or an agent added around it (gh pr edit).
MARK_START, MARK_END = "<!-- shepherdr -->", "<!-- /shepherdr -->"
OWN_SECTIONS = {"Summary", "Details", "Proof"}


def described(s, task, body, want):
    """The description a ready makes of the one there now (body), or None to leave it as it is: Shepherdr's marked part
    replaced; an older unmarked one of Herdr's ("Task: SHEP-n" first, before SHEP-322) only while it holds nothing but its own sections;
    anything else is a person's or an agent's."""
    body = body or ""
    a, b = body.find(MARK_START), body.find(MARK_END)
    if a >= 0 and b > a:
        new = body[:a] + want + body[b + len(MARK_END):]
    elif body.strip().splitlines()[:1] == [f"Task: {s.ref(task)}"] and \
            all(h in OWN_SECTIONS for h in re.findall(r"^## (.+?)\s*$", body, flags=re.M)):
        new = want
    else:
        return None
    return new if new.strip() != body.strip() else None


def body_now(n, repo, run=None):
    """(ok, an open pull request's description exactly as written, err): read as JSON, since gh's -q output (and gh()'s
    strip) loses a leading indented block's spaces; a reply that isn't that JSON is taken as it came."""
    ok, out, err = (run or gh)("pr", "view", n, "--repo", repo, "--json", "body")
    if ok:
        try:
            got = json.loads(out)
            if isinstance(got, dict) and isinstance(got.get("body"), str):
                return True, got["body"], err
        except ValueError:
            pass
    return ok, out, err


def pr_describe(s, task, summary=None):
    """Its description as below, then its vision part brought up to this hand-in's, whoever wrote the rest
    (dmalis/shepherdr#581: vision.pr_sync, after every way the description is or isn't updated). GitHub refusing that
    edit is said, never Ready with an earlier hand-in's answers there. dmalis/shepherdr#635: a new title (ready
    --pr-title) goes in the same edit as its description, never one taken and the other refused; alone, last, when its
    description needs no edit."""
    pr = task.get("pr") or {}
    title = ["--title", fit_title(task["pr_title"])] if pr.get("number") and task.get("pr_title_new") and \
        task.get("pr_title") else []

    def edit(*a):
        if title and a[:2] == ("pr", "edit"):
            a = (*a, *title)
        ok, out, err = gh(*a)
        if ok and title and a[:2] == ("pr", "edit"):
            title.clear()
            task.pop("pr_title_new", None)
        return ok, out, err
    from . import vision
    if not _describe(s, task, summary, edit):
        err = vision.pr_sync(s, task, body_now, edit)
        if err is not None:
            # dmalis/shepherdr#635: its edit refused, or its description unread (VisionUnsaid alone)
            raise (VisionRefused if getattr(err, "refused", False) else VisionUnsaid)(
                f"GitHub didn't take this hand-in's vision answers in pull request #{pr['number']}'s description ({err}).")
    # else its description read and written in full, vision part and all: read no more (a failed second read would undo
    # a hand-in GitHub already shows)
    if title:
        # its Part of #n lines its description lacks go in this same edit (dmalis/shepherdr#635: never its title taken
        # and then the edit for its lines refused); unread, its title alone only when it links no issue
        read, body, rerr = body_now(str(pr["number"]), pr["repo"])
        if not read and issue_link.issues_of(task, pr["repo"]):
            if ghbudget.limited(rerr):
                return   # a request limit: its title offered again on the next ready, as before
            # review round 3: never its title sent alone and then the edit for its lines refused; nothing sent yet
            raise TitleUnsent(f"Couldn't read pull request #{pr['number']}'s description to send this hand-in's title "
                              f"with its Part of #n lines ({' '.join((rerr or 'gh failed').split())}).")
        linked = vision.linked(task, body) if read else body
        ok, _, err = edit("pr", "edit", str(pr["number"]), "--repo", pr["repo"],
                          *(["--body", linked] if read and linked != body else []))
        if ok:
            from .merge_guard import edited  # e84d70ba69: a workflow that runs on `edited` starts again
            edited(task)
        elif not ghbudget.limited(err):   # a request limit: offered again on the next ready, as before
            if read and linked != body:
                body_refused(task, pr["repo"], pr["number"], err, body)   # it carried its issue lines: a refused link
            raise Refused(f"GitHub refused this hand-in's title for pull request #{pr['number']} ({err or 'gh failed'}).")


def _describe(s, task, summary=None, edit=None):
    """#1004: an open pull request whose description Herdr wrote (pr_body()) gets the one this ready says (its summary,
    details and proof), only its own part (#1208); one written by a person or an agent, or another branch's it continues
    (#828), is left as it is. #1087: a description its agent gave (ready --pr-body) replaces the open one's, once per
    time it is given. edit: gh, with this hand-in's new title on its first `pr edit` (pr_describe)."""
    edit = edit or gh
    pr = task.get("pr") or {}
    if not pr.get("number"):
        return
    n, repo = str(pr["number"]), pr["repo"]
    from .merge_guard import edited  # e84d70ba69: a workflow that runs on `edited` starts again; its old red run waits
    from .review_without import holds, note, with_note
    from . import review_decide   # dmalis/shepherdr#558: a must-fix moved to a follow-up is named the same way
    held = holds(task) or review_decide.moved(task)

    def unsaid(why, err, refused=False):
        # review round 2: handed in without review, its pull request must say so: ready fails until it does, and its
        # agent's --pr-body is offered again then; dmalis/shepherdr#635: an edit refused is Refused
        what = "no-review line" if holds(task) else "follow-up line"
        raise (Refused if refused else Unsaid)(
            f"Couldn't add the {what} to pull request #{n} ({why}): its work is pushed, but it isn't "
            f"Ready until its description says {unsaid_says(task)}; {again_words(err)}")
    if task.pop("pr_body_new", None) and task.get("pr_body"):
        # #548: with its no-review line; dmalis/shepherdr#298: as written, its Part of #n lines on top
        ok, _, err = edit("pr", "edit", n, "--repo", repo, "--body", pr_body(s, task, summary, repo))
        if ok:
            edited(task)
            return ok   # dmalis/shepherdr#581: pr_body() wrote its vision part too
        task["pr_body_new"] = True   # offered again on the next ready
        refused = not ghbudget.limited(err)   # a request limit (dmalis/shepherdr#201) keeps its path as before
        if held:
            unsaid("GitHub refused the edit", err, refused=refused)
        if refused:
            # dmalis/shepherdr#635: never on to the vision-only edit, whose success would say this hand-in went through;
            # what GitHub's description says now decides whether its issue lines are missing (unread: taken as missing)
            read, body, _ = body_now(n, repo)
            body_refused(task, repo, n, err, body if read else "")
    if (pr.get("branch") or task.get("pr_body")) and not held:
        return
    ok, body, err = body_now(n, repo)   # dmalis/shepherdr#581: as written (gh's -q output loses its leading spaces)
    if not ok:
        if held:
            unsaid("GitHub didn't give its description", err)
        return
    # one Herdr wrote gets this ready's; its agent's own, a person's (an adopted one) or another branch's is left as it is
    own = not (pr.get("branch") or task.get("pr_body"))
    new = described(s, task, body, pr_body(s, task, summary, repo)) if own else None  # dmalis/shepherdr#298: its issues
    lines = [x for x in (note(task), review_decide.note(task)) if x]
    line = next((x for x in lines if x not in (new if new is not None else body or "")), None)
    if line:
        # dmalis/shepherdr#548: handed in without review: whoever wrote its description, this hand-in's line is added
        # to what it says, once, its text kept (an older "No review ran" of another commit is no reason to skip it);
        # #558: a must-fix moved to a follow-up, the same way
        # dmalis/shepherdr#581: added after it, every character of the author's text kept (never trimmed)
        base = new if new is not None else body or ""
        new = appended(base, [x for x in lines if x not in base])
    from . import vision   # dmalis/shepherdr#581: this hand-in's vision part in the same one edit
    have = new if new is not None else body or ""
    seen = vision.with_note(s, task, have, bullet=False)
    if seen != have:
        new = vision.linked(task, seen)   # and its Part of #n lines it lacks, in that one edit (ensure reads them back)
    if new is not None:
        # dmalis/shepherdr#635: with its Part of #n lines it lacks, in this one edit: never an edit of this hand-in on
        # GitHub before a second one, for its issue lines, is refused (issue_link.ensure then only reads them back)
        new = vision.linked(task, new)
        ok, _, err = edit("pr", "edit", n, "--repo", repo, "--body", new)
        refused = not ok and not ghbudget.limited(err)   # a request limit (dmalis/shepherdr#201) keeps its path as before
        if ok:
            edited(task)
        elif any(x not in (body or "") for x in lines):
            # #548 (its review): judged by what GitHub's description says now, never by the one it refused (a description
            # Herdr wrote gets the line inside its new text, so the line was never "missing" from that)
            unsaid("GitHub refused the edit", err, refused=refused)
        elif seen != have:
            raise (VisionRefused if refused else VisionUnsaid)(
                f"GitHub didn't take this hand-in's vision answers in pull request #{n}'s description "
                f"({err or 'it refused the edit'}).")
        elif refused:
            # dmalis/shepherdr#635: Herdr's own description (this hand-in's summary, details, proof, Part of #n lines)
            body_refused(task, repo, n, err, body or "")
    # dmalis/shepherdr#581: read, and its vision part written in this one edit; a request limit held that edit: on to
    # pr_sync as before (it reads again, and an unread description is VisionUnsaid)
    return True if new is None else ok


def body_refused(task, repo, n, err, body):
    """dmalis/shepherdr#635: GitHub refused this hand-in's description (its agent's --pr-body or Herdr's own): an edit that
    carried Part of #n lines the description lacks (body: what it says now) fails as a refused link does
    (issue_link.LinkRefused: out of GitHub's merge queue first); any other, as Refused."""
    from . import issue_link
    if issue_link.lines_for(body, issue_link.issues_of(task, repo)):
        raise issue_link.unlinked(task, repo, err, issue_link.LinkRefused, body)
    raise Refused(f"GitHub refused this hand-in's description for pull request #{n} ({err or 'gh failed'}).")


def appended(text, parts):
    """dmalis/shepherdr#581: text with each part added as a paragraph after it, every character of text kept."""
    for p in parts:
        text = p if not text.strip() else (
            text + ("" if text.endswith("\n\n") else "\n" if text.endswith("\n") else "\n\n") + p)
    return text


def pr_title(s, task):
    """The task's title (SHEP-322: no task number; a squash merge's commit then reads "Fix login (#945)"). An older
    title that starts with its key keeps only the rest. Its agent's own (--pr-title, #1087) when given; one kept from
    before ready refused a title past PR_TITLE_MAX is fitted too, so the retry never meets GitHub's refusal again."""
    if task.get("pr_title"):
        return fit_title(task["pr_title"])
    ref = s.ref(task)
    title = " ".join(str(task.get("title") or "").split())
    return fit_title(re.sub(rf"^{re.escape(ref)}\b[:\s-]*", "", title, flags=re.I) or title or "Task")


# GitHub refuses a pull request title past this many characters ("Title is too long, maximum is 256 characters").
PR_TITLE_MAX = 256


def fit_title(title):
    """#261, #443: a task's title can be its brief's whole first paragraph, past what GitHub takes: then its first
    sentence when that fits, else its words cut at PR_TITLE_MAX ("…")."""
    if len(title) <= PR_TITLE_MAX:
        return title
    first = re.match(r"(.{20,}?[.!?])\s", title)
    if first and len(first.group(1)) <= PR_TITLE_MAX:
        return first.group(1).rstrip(".")
    return fit(title, PR_TITLE_MAX)


def pr_body(s, task, summary=None, repo=None):
    """Short: what ready said (summary), the details and its proof's title (SHEP-322: no task key; its marks find it). Never the
    brief: that stays with the task in Shepherdr. Between its marks (#1208), so a later ready keeps what was added around
    it. Its agent's own (--pr-body, #1087) instead, as written, when given."""
    from .review_without import with_note   # dmalis/shepherdr#548: no review ran, said plainly
    from . import review_decide   # dmalis/shepherdr#558: a must-fix moved to a follow-up, named
    issues = issue_link.issues_of(task, repo or (task.get("pr") or {}).get("repo"))  # dmalis/shepherdr#298
    if task.get("pr_body"):
        from . import vision   # dmalis/shepherdr#581: its vision answers and who checked them, in its own description too
        return issue_link.with_part_of(vision.with_note(s, task, review_decide.with_note(
            with_note(task["pr_body"], task, bullet=False), task, bullet=False), bullet=False), issues)
    lines = [MARK_START, *issue_link.lines_for("", issues), *([""] if issues else [])]
    if summary and summary.strip():
        lines += ["## Summary", "", summary.strip()]
    details = review_decide.with_note(with_note(task.get("details"), task), task)
    from . import vision   # dmalis/shepherdr#581: its vision lines as their own marked part, not the card's bullets
    if task.get("vision_note") and details:
        details = details.replace(task["vision_note"], "").rstrip()
    part = vision.with_note(s, task, "", bullet=False)
    if (details or "").strip():
        lines += ["", "## Details", "", details.strip()]
    if part:
        lines += ["", part]
    proof = (task.get("proof") or {}).get("title")
    if proof:
        proof = re.sub(rf"^{re.escape(s.ref(task))}\b[:\s-]*", "", proof, flags=re.I) or proof
        lines += ["", "## Proof", "", f"Shepherdr's proof artifact: {proof}"]
    return "\n".join(lines + [MARK_END])


def commit_base(task):
    """#1533: its base is a commit, not a branch (started while its folder was on a detached commit)."""
    return bool(re.fullmatch(r"[0-9a-f]{7,40}", task.get("base") or ""))


def pr_adopt(task, repo):
    """The open pull request for the task's branch, opened by hand or by its agent, recorded on the
    task; None when there is none (SHEP-13: ready failed with "already exists"). Only one from this
    repo (never a fork's branch of the same name), into the task's base, at the branch's tip here."""
    ok, out, _ = gh("pr", "list", "--repo", repo, "--head", task["branch"], "--state", "open",
                    "--json", "number,url,isCrossRepository,baseRefName,headRefOid")
    tip_ok, tip, _ = git(task["worktree"], "rev-parse", task["branch"])
    loose = commit_base(task)
    try:
        found = next((p for p in json.loads(out) if not p.get("isCrossRepository")
                      and (loose or p.get("baseRefName") == (task.get("base") or "main"))
                      and tip_ok and tip and p.get("headRefOid") == tip), None) if ok and out else None
    except (ValueError, TypeError, AttributeError):
        found = None
    if found:
        task["pr"] = {"number": found["number"], "url": found["url"], "repo": repo}
        if loose and found.get("baseRefName"):
            task["base"] = found["baseRefName"]  # #1533: its pull request's base, a real branch
    return task.get("pr") if found else None


def pr_for_branch(task, repo, strict=False, anywhere=False):
    """The open pull request from this repo for the task's branch into its base, whatever its head
    (opened by its agent, ready never knowing: #988), as gh lists it, or None. strict: GitHub not answering (its
    request limit, a blip) raises Fail instead of the same None as "none" (dmalis/shepherdr#201). anywhere: else one
    into another branch (#882: Accept's, so its card names where it would land)."""
    ok, out, err = gh("pr", "list", "--repo", repo, "--head", task["branch"], "--state", "open",
                      "--json", "number,url,isCrossRepository,baseRefName,headRefOid")
    if strict and not ok:
        raise Fail(f"Couldn't ask GitHub whether {task.get('branch')} has a pull request ({err or 'gh failed'}); "
                   "nothing merged. Try again" + (f" after {ghbudget.clock(ghbudget.reset_at())}." if ghbudget.reset_at() else "."))
    try:
        mine = [p for p in json.loads(out) if not p.get("isCrossRepository")] if ok and out else []
        return next((p for p in mine if p.get("baseRefName") == (task.get("base") or "main")), None) or (
            mine[0] if mine and anywhere else None)
    except (ValueError, TypeError, AttributeError):
        return None


def pr_merged(task, repo, any_base=False):
    """The merged pull request for the task's branch (from this repo, into its base), or None (SHEP-59: a squash
    merge leaves the branch's commits out of the base). any_base: else one into another branch (#1157: a parent
    pull request's branch), its work merged all the same (the callers then check it merged at its tip)."""
    ok, out, _ = gh("pr", "list", "--repo", repo, "--head", task["branch"], "--state", "merged",
                    "--json", "number,url,isCrossRepository,baseRefName,headRefOid,mergeCommit")
    try:
        mine = [p for p in json.loads(out) if not p.get("isCrossRepository")] if ok and out else []
    except (ValueError, TypeError, AttributeError):
        return None
    return next((p for p in mine if p.get("baseRefName") == (task.get("base") or "main")), None) \
        or (mine[0] if mine and any_base else None)


def landed(s, task):
    """Its own work is in its base branch, though not as its commits (squash-merged, SHEP-59):
    merging its tip into the base, here or on its remote, would change nothing. Only a branch with
    work of its own (own_work()): one that just caught up with its base is never merged."""
    if not own_work(s, task):
        return False
    main, base = s.loc["folder"], task.get("base") or "main"
    tip = last_tip(s, task)
    for ref in (base, f"refs/remotes/{remote_of(main)}/{base}"):
        ok, tree, _ = git(main, "merge-tree", "--write-tree", ref, tip)
        has, have, _ = git(main, "rev-parse", "--verify", "--quiet", f"{ref}^{{tree}}")
        if ok and has and tree and tree.split()[0] == have:
            return True
    return False


def last_tip(s, task):
    """The task branch's last commit: its branch here, else the one it said ready at, else its own work last seen
    (#1426: its branch deleted after a merge, and a reopened task's head is gone too); None when none is known."""
    ok, tip, _ = git(s.loc["folder"], "rev-parse", "--verify", "--quiet", f"refs/heads/{task.get('branch')}")
    return (tip if ok and tip else None) or task.get("head") or task.get("own") or None


def already_merged(s, task):
    """SHEP-59: its work is already in its base (its pull request merged, squash too, or nothing left
    to merge): ready and the tick mark it done instead of opening a pull request. Returns the merged
    pull request ({} when merged without one), or None. Its pull request is recorded on the task."""
    if merged_here(s, task):
        return {}
    repo = github(s)
    if repo:
        main = s.loc["folder"]
        git(main, "fetch", "--quiet", remote_of(main), task.get("base") or "main")
        tip = last_tip(s, task)
        if task.get("pr"):
            v = pr_view(task)
            if v and v.get("state") == "MERGED" and v.get("headRefOid") == tip:
                return {**task["pr"], "mergeCommit": v.get("mergeCommit")}
        found = pr_merged(task, repo, any_base=True)
        if found and found.get("headRefOid") == tip:
            task["pr"] = {"number": found["number"], "url": found["url"], "repo": repo}
            return {**task["pr"], "mergeCommit": found.get("mergeCommit")}
    return {} if landed(s, task) else None


BAD = {"FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE"}
PENDING = {"QUEUED", "IN_PROGRESS", "PENDING", "WAITING", "REQUESTED", "EXPECTED"}


# updatedAt: #201's comments gate; baseRefName: dmalis/shepherdr#730 (landing.view_hold); baseRefOid: SD-576
VIEW = "state,mergeable,headRefOid,baseRefName,baseRefOid,mergeCommit,mergedAt,reviewDecision,mergeStateStatus,updatedAt"
# SHEP-179: a token that may read a pull request but not its checks (a fine-grained one without Checks: read, as
# the exe.dev GitHub integration's) gets GitHub's "Resource not accessible" for them: a permission, never a blip.
DENIED = ("resource not accessible", "http 403", "must have", "not have permission", "insufficient scope")
CANT_READ_CHECKS = "Can't read GitHub checks here: check them on GitHub."


def denied(err):
    # a 403 for the request limit is no permission (dmalis/shepherdr#201): it waits for the reset
    return any(x in (err or "").lower() for x in DENIED) and not ghbudget.limited(err)


def pr_view(task):
    """The pull request as GitHub has it (gh pr view's fields), or None when GitHub couldn't be asked. Its checks
    (statusCheckRollup) unreadable here (SHEP-179): the rest still read, the checks asked another way (check_rows());
    neither works: "checks_unknown" set, never a wait for checks nobody can see."""
    pr = task["pr"]
    view = lambda fields: gh("pr", "view", str(pr["number"]), "--repo", pr["repo"], "--json", fields)
    ok, out, err = view(VIEW + ",statusCheckRollup")
    rest = not ok and denied(err)
    if rest:
        ok, out, _ = view(VIEW)
    try:
        v = json.loads(out) if ok else None
    except ValueError:
        return None
    if not isinstance(v, dict):
        return v
    if rest:
        rows, whole = check_rows(pr["repo"], v.get("headRefOid"))
        v["statusCheckRollup"] = rows
        if not whole:
            v["checks_unknown"] = True
    if v.get("statusCheckRollup"):
        v["statusCheckRollup"] = latest_checks(v["statusCheckRollup"])
    if v.get("state") == "OPEN" and not pr_pending(v):
        pending = runs_pending(pr["repo"], v.get("headRefOid"))
        if pending:
            # #1044: a workflow run at its head not finished, its jobs not all shown as checks yet (a job
            # that waits on another's needs, a run waiting for a runner): its checks still run.
            v["runs_pending"] = True
        elif pending is False:
            v["runs_none"] = True  # dmalis/shepherdr: Actions said no run is on its way (checks_missing()); unreadable: unset
    return v


def runs_pending(repo, sha):
    """GitHub Actions has a run at commit sha not finished yet (queued, waiting, in progress). False
    when none; None when GitHub couldn't say (dmalis/shepherdr: falsy as before, told apart by checks_missing())."""
    if not sha:
        return None
    ok, out, _ = gh("api", f"repos/{repo}/actions/runs?head_sha={sha}&per_page=50", "-q", "[.workflow_runs[].status]")
    if not ok:
        return None
    try:
        states = json.loads(out)
    except ValueError:
        return None
    return any(st != "completed" for st in states if isinstance(st, str))


def check_rows(repo, sha):
    """A commit's checks from GitHub's REST API (check runs and commit statuses), as statusCheckRollup's rows:
    (rows, whole). whole: both could be read. A token with one permission but not the other still sees part."""
    rows, whole = [], bool(sha)
    if not sha:
        return rows, False
    ok, out, _ = gh("api", f"repos/{repo}/commits/{sha}/check-runs?per_page=100")
    try:
        for c in json.loads(out).get("check_runs") or [] if ok else []:
            rows.append({"name": c.get("name"), "status": (c.get("status") or "").upper(),
                         "conclusion": (c.get("conclusion") or "").upper(), "startedAt": c.get("started_at") or "",
                         "completedAt": c.get("completed_at") or "",
                         "workflowName": ((c.get("app") or {}).get("slug") or "")})
    except (ValueError, AttributeError):
        ok = False
    whole = whole and ok
    ok, out, _ = gh("api", f"repos/{repo}/commits/{sha}/status")
    try:
        for c in json.loads(out).get("statuses") or [] if ok else []:
            rows.append({"context": c.get("context"), "state": (c.get("state") or "").upper(),
                         "startedAt": c.get("updated_at") or c.get("created_at") or ""})
    except (ValueError, AttributeError):
        ok = False
    return rows, whole and ok


def note_checks(s, task, v):
    """Remembers on the folder's task list whether its GitHub checks could be read (`shepherdr doctor` warns while
    they can't), and on the task's pull request (the Accept card says so)."""
    pr = task.get("pr") or {}
    if v.get("checks_unknown"):
        if not pr.get("checks_unknown"):
            pr["checks_unknown"] = True
        s.data["github_checks"] = {"repo": pr.get("repo"), "at": now(), "denied": True}
        s.dirty = True
    else:
        if pr.pop("checks_unknown", None) or (s.data.get("github_checks") or {}).get("repo") == pr.get("repo"):
            s.data.pop("github_checks", None)
            s.dirty = True


def latest_checks(rows):
    """Each check by its newest run (#781): a run that a newer run of the same check superseded (a
    workflow's cancel-in-progress leaves it CANCELLED beside the one that passed) is left out."""
    newest = {}
    for i, c in enumerate(rows):
        name = c.get("name") or c.get("context")
        key = (c.get("workflowName") or "", name) if name else i
        when = c.get("startedAt") or c.get("completedAt") or ""
        if not_started(c):
            when = "9"  # dmalis/shepherdr: a run GitHub queued but hasn't started (0001-01-01) is the newest of its check
        else:
            when = "" if when.startswith("0001") else when
        # dmalis/shepherdr: two Actions jobs of a check are ordered by job id (GitHub gives a rerun's new job a higher
        # one), so an older run still queued never hides a newer one's result
        job = re.search(r"/actions/runs/\d+/job/(\d+)", c.get("detailsUrl") or "")
        job = int(job.group(1)) if job else None
        if key in newest:
            o_when, o_job, _ = newest[key]
            newer = job > o_job if job is not None and o_job is not None and job != o_job else when >= o_when
            if not newer:
                continue
        newest[key] = (when, job, c)
    return [c for _, _, c in newest.values()]


def not_started(c):
    """A check run GitHub has queued and not started: pending, no conclusion, no start time."""
    st = (c.get("status") or c.get("state") or "").upper()
    start = str(c.get("startedAt") or "")
    return st in PENDING and not c.get("conclusion") and (not start or start.startswith("0001"))


CUT_OFF = " (cut off at its time limit)"


# An older task's attention from before dmalis/shepherdr#1062 (tick clears it): a branch behind is the Merge gate's to bring
# up to date now (land_line.bring_up), never a problem for its agent
BEHIND = "It is behind its base branch, which must be up to date to merge."


# #1106: closed on GitHub (often on purpose): the person's Accept then closes the task, nothing merged.
PR_CLOSED = "The pull request was closed. Accept closes the task without merging, or reopen it on GitHub."


def pr_problem(v):
    """What keeps a pull request from merging, for the person; None when nothing does."""
    if v.get("state") == "CLOSED":
        return PR_CLOSED
    if v.get("mergeable") == "CONFLICTING":
        return "It conflicts with the base branch."
    checks = v.get("statusCheckRollup") or []
    bad = [(c.get("name") or c.get("context") or "a check") + (CUT_OFF if c.get("cut_off") else "") for c in checks
           if (c.get("conclusion") or c.get("state") or "").upper() in BAD]
    if bad:
        return "Checks failing: " + ", ".join(bad[:3]) + (" and more." if len(bad) > 3 else ".")
    # #743's BEHIND (the base requires it up to date) is no problem: the Merge gate brings it up to date (#1062)
    return None


REQUIRED_QUERY = """query($owner: String!, $name: String!, $n: Int!) { repository(owner: $owner, name: $name) {
  pullRequest(number: $n) { commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
    __typename ... on CheckRun { name isRequired(pullRequestNumber: $n) }
    ... on StatusContext { context isRequired(pullRequestNumber: $n) } } } } } } } } } }"""


def required_checks(task):
    """The names of its pull request's checks that its base branch requires (GitHub marks them: branch protection,
    rulesets), or None when GitHub couldn't say."""
    pr = task.get("pr") or {}
    owner, _, name = (pr.get("repo") or "").partition("/")
    if not (owner and name and pr.get("number")):
        return None
    found = answer("required", pr["repo"], pr["number"])
    if found is not _ASK:
        return found
    ok, out, _ = gh("api", "graphql", "-f", f"query={REQUIRED_QUERY}", "-f", f"owner={owner}", "-f", f"name={name}",
                    "-F", f"n={pr['number']}")
    try:
        nodes = json.loads(out)["data"]["repository"]["pullRequest"]["commits"]["nodes"] if ok else None
        rows = ((nodes[-1]["commit"]["statusCheckRollup"] or {}).get("contexts") or {}).get("nodes") or [] if nodes else []
    except (ValueError, TypeError, KeyError, IndexError):
        return None
    if not ok:
        return None
    return {c.get("name") or c.get("context") for c in rows if isinstance(c, dict) and c.get("isRequired")}


def _unsettled(c):
    return (c.get("conclusion") or c.get("state") or "").upper() in BAD or \
        ((c.get("status") or c.get("state") or "").upper() in PENDING and not (c.get("conclusion") or ""))


def merge_checks(task, v, now_=False):
    """GitHub #1221: what a merge waits on is its base branch's required checks: v with only those, once one isn't
    passed (a red or running optional check never stops a merge, nor its queueing). The base requires none: merge
    "on its own" (now_) waits on nothing (the person wants it fast; main going red is a fix-forward task's), "after
    checks" on every check, as its name says. GitHub couldn't say: every check. A running optional one left out while
    GitHub still blocks the merge (a required check it doesn't show yet): runs_pending, so it waits.
    dmalis/shepherdr#327: a red check is never left out, required or not, nor one red at this head before that runs
    again (merge_guard.known_red()): a merge never lands on a check known red at the commit it merges. Only a running
    optional check that was never red there is left to the setting, as above."""
    rows = v.get("statusCheckRollup") or []
    if not any(_unsettled(c) for c in rows):
        return v
    from .merge_guard import known_red
    names = required_checks(task)
    req = [c for c in rows if (c.get("name") or c.get("context")) in (names or ())]
    if names is None or (not req and not now_):
        return v
    red = [id(c) for c in sum(known_red(task, v), [])]
    keep = [c for c in rows if c in req or id(c) in red]
    if len(keep) == len(rows):
        return v
    out = {**v, "statusCheckRollup": keep, "optional_checks": [c.get("name") or c.get("context") for c in rows if c not in keep],
           "all_checks": rows}   # dmalis/shepherdr#730: landing.view_hold() waits on all of them for a blind decision
    # dmalis/shepherdr#74: a running one, never a red one (that block is merge_wait's to bound, or to say)
    if v.get("mergeStateStatus") == "BLOCKED" and not needs_approval(v) and any(
            pr_pending({"statusCheckRollup": [c]}) for c in rows if c not in keep):
        out["runs_pending"] = True
    return out


def pr_pending(v):
    if v.get("runs_pending"):
        return True
    return any((c.get("status") or c.get("state") or "").upper() in PENDING and not (c.get("conclusion") or "")
               for c in v.get("statusCheckRollup") or [])


def checks_state(v, missing=False):
    """SHEP-348: its pull request's checks in one word for its row's mark: "failed" (one failed), "running" (some still
    run, or will come), "passed" (all green), or None (none, or they can't be read here)."""
    rows = v.get("statusCheckRollup") or []
    word = lambda c: (c.get("conclusion") or c.get("state") or "").upper()
    if any(word(c) in BAD for c in rows):
        return "failed"
    if pr_pending(v) or missing:
        return "running"
    if rows and all(word(c) in ("SUCCESS", "NEUTRAL", "SKIPPED") for c in rows):
        return "passed"
    return None


def needs_approval(v):
    """#743: the base requires an approving review that hasn't landed (or changes were asked for):
    a merge can't go through yet, and that is nobody's problem to fix here; it waits calmly."""
    return v.get("reviewDecision") in ("REVIEW_REQUIRED", "CHANGES_REQUESTED")


QUEUE_QUERY = """query($owner: String!, $name: String!, $n: Int!) { repository(owner: $owner, name: $name) {
  pullRequest(number: $n) { id state mergeable isInMergeQueue autoMergeRequest { enabledAt }
    timelineItems(last: 1, itemTypes: [REMOVED_FROM_MERGE_QUEUE_EVENT]) { nodes { ... on RemovedFromMergeQueueEvent { reason } } } } } }"""


def queue_entry(task):
    """Its pull request in GitHub's merge queue (#802): {"in": in the queue, "auto": set to merge by
    itself (it joins the queue once its checks pass), "reason": why the queue last removed it}, or
    None when GitHub couldn't say."""
    pr = task["pr"]
    owner, _, name = pr["repo"].partition("/")
    ok, out, _ = gh("api", "graphql", "-f", f"query={QUEUE_QUERY}", "-f", f"owner={owner}", "-f", f"name={name}",
                    "-F", f"n={pr['number']}")
    try:
        p = json.loads(out)["data"]["repository"]["pullRequest"] if ok else None
    except (ValueError, TypeError, KeyError):
        p = None
    if not isinstance(p, dict):
        return None
    removed = ((p.get("timelineItems") or {}).get("nodes") or [{}])[-1] or {}
    return {"in": bool(p.get("isInMergeQueue")), "auto": bool(p.get("autoMergeRequest")),
            "reason": removed.get("reason"), "state": p.get("state"), "id": p.get("id"), "mergeable": p.get("mergeable")}


DEQUEUE = "mutation($id: ID!) { dequeuePullRequest(input: {id: $id}) { clientMutationId } }"
NO_AUTO = "mutation($id: ID!) { disablePullRequestAutoMerge(input: {pullRequestId: $id}) { clientMutationId } }"


def unqueue(q):
    """Takes a pull request (q: queue_entry()) out of GitHub's merge queue, and off merging by itself
    (it would join the queue again once its checks pass). (ok, err)."""
    if not (q and q.get("id")):
        return False, "GitHub didn't say which pull request"
    for query, on in ((DEQUEUE, q.get("in")), (NO_AUTO, q.get("auto") and not q.get("in"))):
        if on:
            ok, _, err = gh("api", "graphql", "-f", f"query={query}", "-f", f"id={q['id']}")
            if not ok:
                return False, err or "GitHub refused"
    return True, None


def queue_dropped_why(why):
    """#1174: the merge queue's reason for removing a pull request says its merge group (it with the
    base's newest commits) failed or conflicted: queued again as it is, it fails again."""
    w = (why or "").lower().replace(" ", "_")
    return "fail" in w or "conflict" in w


def queue_refusal(task, v):
    """#1174: why its pull request (v: pr_view's answer, or queue_entry's) must not go into GitHub's
    merge queue as it is, or None: it conflicts with its base, or the queue dropped it at this very
    commit because its merge group failed (queue_out, kept by the tick). Its agent merges the base
    in first; each try costs every pull request behind it in the queue a new merge group."""
    if (v.get("mergeable") or "") == "CONFLICTING":
        return "It conflicts with its base branch."
    out, head = task.get("queue_out") or {}, v.get("headRefOid") or v.get("head")
    if out.get("head") and out["head"] == head:
        return (f"GitHub's merge queue dropped it at this same commit ({out.get('why') or 'its merge group failed'}): "
                f"its agent merges {task.get('base') or 'main'} in and fixes what broke first.")
    return None


def drop_branch(s, task):
    """After GitHub's merge queue merged it: its branch on GitHub goes, as --delete-branch would have
    (gh refuses that flag on a queue, #801). Already gone (the repo deletes merged branches): fine."""
    if task.get("branch"):
        main = s.loc["folder"]
        # --no-verify: a pre-push hook (a typecheck) checks what is pushed; a deletion has nothing to
        # check, and the hook would hold the task list's lock for minutes (#1007).
        git(main, "push", "--quiet", "--no-verify", remote_of(main), "--delete", task["branch"])


def merge_method(repo):
    """The first enabled merge method in the repository's settings. dmalis/shepherdr#201: from GitHub's GraphQL
    (its own hourly budget, apart from REST's) and kept an hour (ghbatch.merge_method()); REST as before otherwise."""
    from . import ghbatch
    flag = ghbatch.merge_method(repo)
    if flag:
        return flag
    ok, out, err = gh("api", f"repos/{repo}")
    if not ok:
        raise Fail(f"Couldn't read merge methods for {repo}: {err or 'no answer'}")
    try:
        settings = json.loads(out)
    except ValueError:
        settings = None
    if not isinstance(settings, dict):
        raise Fail(f"Couldn't read merge methods for {repo}: unreadable answer")
    for key, flag in (("allow_squash_merge", "--squash"), ("allow_merge_commit", "--merge"),
                      ("allow_rebase_merge", "--rebase")):
        if settings.get(key) is True:
            return flag
    raise Fail(f"{repo} doesn't allow squash, merge commits or rebase. Enable a merge method in GitHub's repository settings.")


def queue_merge(task, head, v=None, s=None):
    """Asks GitHub to merge its pull request (squash) at exactly head: merged now, or queued in its
    merge queue. Never --delete-branch (#1045: drop_branch() once it merged). (ok, err). dmalis/shepherdr#411: through
    the one merge guard (merge_guard.pr_merge(): Triage's holds, a check known red at head); v: the view its caller
    just read at head (None: read there, fresh)."""
    from .merge_guard import pr_merge
    ok, err, _ = pr_merge(task, head, "--squash", v, s)
    return ok, err


# #1044, #1018: a pull request just pushed shows no checks until GitHub starts them, which can take
# minutes. No checks yet is never "none set up" while its repo says some will come: its workflows at
# its head run on pull requests, or GitHub blocks the merge with none there (a required check).
NO_CHECKS_MS = 30000  # no workflow of its own: this long for checks from elsewhere (another CI's statuses)
MAYBE_CHECKS_MS = 5 * 60000  # a workflow whose filters (paths, branches, a push) may leave it out: this long
CHECKS_START_MS = 20 * 60000  # one that runs on it: this long, then "they never started" (no merge by itself)
# SHEP-179: checks that can't be read here, while GitHub blocks the merge: Working this long at most, then Ready.
UNKNOWN_CHECKS_MS = 20 * 60000
CHECKS_RUNNING, GITHUB_LOOKS, BACK_TO_AGENT = "Checks running", "Waiting for GitHub", "Back to its agent to fix"
CHECKS_NEVER = "Its checks never started on GitHub."
MERGES_NOW = ("CLEAN", "UNSTABLE", "HAS_HOOKS")  # GitHub's mergeStateStatus when nothing it requires holds the merge
WORKFLOWS = ".github/workflows"
PR_EVENTS = ("pull_request", "pull_request_target")


def _block(lines, i):
    """The lines nested under lines[i] (more indented), and where they end."""
    ind = len(lines[i]) - len(lines[i].lstrip())
    j = i + 1
    while j < len(lines) and len(lines[j]) - len(lines[j].lstrip()) > ind:
        j += 1
    return lines[i + 1:j], j


def _key(line):
    k, colon, rest = line.strip().partition(":")
    return (k.strip().strip("'\""), rest.strip()) if colon else (None, line.strip())


def workflow_checks(text, base="main"):
    """One workflow file's say on a task's pull request into base: "yes" (it runs on pull requests,
    unfiltered or for base), "maybe" (only on a push, or filtered by paths or other branches), or None
    (never on one). Its "on:" read by indentation (no YAML parser here)."""
    lines = [ln.split(" #")[0].rstrip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
    for i, ln in enumerate(lines):
        if ln[:1].isspace() or _key(ln)[0] not in ("on", "true"):
            continue
        inline = _key(ln)[1]
        words = set(re.findall(r"[\w-]+", inline))
        if inline:
            return "yes" if words & set(PR_EVENTS) else "maybe" if "push" in words else None
        body, _ = _block(lines, i)
        say = None
        j = 0
        while j < len(body):
            k, rest = _key(body[j].lstrip("- ").rstrip()) if body[j].lstrip().startswith("-") else _key(body[j])
            sub, end = _block(body, j)
            j = end if end > j else j + 1
            if k in PR_EVENTS or rest in PR_EVENTS:
                keys = {}
                m = 0
                while m < len(sub):
                    sk, sv = _key(sub[m])
                    inner, e = _block(sub, m)
                    keys[sk] = sv + " " + " ".join(x.strip() for x in inner)
                    m = e
                if keys.keys() & {"paths", "paths-ignore", "branches-ignore"}:
                    say = say or "maybe"
                elif "branches" in keys and not re.search(rf"(?<![\w/.-]){re.escape(base)}(?![\w/.-])|\*", keys["branches"]):
                    say = say or "maybe"
                else:
                    return "yes"
            elif k == "push" or rest == "push":
                say = say or "maybe"
        return say
    return None


# #1558: workflows switched off on GitHub (disabled_manually, disabled_inactivity) never run: their files don't
# count. One lookup per repo, kept this long; None (couldn't ask) keeps every file, as before.
WORKFLOW_STATES_MS = 5 * 60000
_WORKFLOW_STATES = {}


def workflow_states(repo):
    """{".github/workflows/<file>": its state on GitHub ("active", "disabled_manually", ...)} for repo, or None."""
    if not repo:
        return None
    at, found = _WORKFLOW_STATES.get(repo, (0, None))
    if now() - at < WORKFLOW_STATES_MS:
        return found
    ok, out, _ = gh("api", "--paginate", f"repos/{repo}/actions/workflows?per_page=100", "--jq",
                    ".workflows[] | [.path, .state] | @tsv")
    found = dict(ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln) if ok else None
    _WORKFLOW_STATES[repo] = (now(), found)
    return found


# layer 8 (#832): Actions turned off for a whole repo runs no workflow, whatever their own states say. Kept as long.
_ACTIONS_ON = {}


def actions_on(repo):
    """Whether GitHub Actions is on for repo (its Actions permissions' `enabled`): True, False, or None when GitHub
    couldn't say (read as on)."""
    if not repo:
        return None
    at, found = _ACTIONS_ON.get(repo, (0, None))
    if now() - at < WORKFLOW_STATES_MS:
        return found
    ok, out, _ = gh("api", f"repos/{repo}/actions/permissions")
    try:
        got = json.loads(out).get("enabled") if ok else None
    except (ValueError, AttributeError):
        got = None
    found = got if isinstance(got, bool) else None
    _ACTIONS_ON[repo] = (now(), found)
    return found


def no_checks(repo):
    """dmalis/shepherdr#1171: why repo has no GitHub checks at all, from GitHub's own documented answers (its Actions
    permissions' `enabled`, its workflows list and their states), in a few words; None when it has an active workflow,
    or GitHub couldn't say (a read it didn't answer is never "no checks"). Checks another service posts are no Actions
    workflow: a caller that saw some on a pull request believes those."""
    if actions_on(repo) is False:
        return "GitHub Actions is off for it"
    states = workflow_states(repo)
    if states is None:
        return None
    if not states:
        # an empty list is GitHub's no only with its own count of none (an answer with no body is no answer)
        ok, out, _ = gh("api", f"repos/{repo}/actions/workflows?per_page=1", "--jq", ".total_count")
        return "it has no GitHub Actions workflows" if ok and out.strip() == "0" else None
    return None if any(st == "active" for st in states.values()) else "every workflow of it is switched off"


def ci_turned_off(repo, folder, base, oid, fetched=None):
    """Layer 8 (#832): True only when GitHub says no workflow can run on pushes to base at commit oid: Actions off for
    the repo, no workflow listed, every one switched off, or none of the active ones there runs on pushes to it. False
    whenever GitHub couldn't say (a read it didn't answer is never "CI off")."""
    if actions_on(repo) is False:
        return True
    states = workflow_states(repo)
    if states is None:
        return False
    active = {p for p, st in states.items() if st == "active"}
    if not active:
        return True
    from .skipped_push import push_ci
    return push_ci(folder, base, oid, fetched, only=active) is False


def expected_checks(s, task, sha):
    """Whether checks will come for its pull request at commit sha, from its repo's workflows there:
    "yes", "maybe" or None (workflow_checks()). Kept on the pull request per commit."""
    pr = task.get("pr") or {}
    seen = pr.get("expects") or {}
    if sha and seen.get("sha") == sha:
        return seen.get("is")
    main = s.loc["folder"]
    ref = sha if sha and git(main, "cat-file", "-e", f"{sha}^{{commit}}")[0] else (task.get("branch") or task.get("head"))
    ok, out, _ = git(main, "ls-tree", "--name-only", f"{ref}:{WORKFLOWS}") if ref else (False, "", "")
    found = None
    states = workflow_states(pr.get("repo")) if ok else None
    if ok and actions_on(pr.get("repo")) is False:
        out = ""   # layer 8 (#832): Actions off for the repo: none of its workflows runs
    for name in out.split() if ok else []:
        if states and states.get(f"{WORKFLOWS}/{name}", "active") != "active":
            continue
        if name.endswith((".yml", ".yaml")):
            said = workflow_checks(git(main, "show", f"{ref}:{WORKFLOWS}/{name}")[1], task.get("base") or "main")
            found = "yes" if "yes" in (found, said) else said or found
    if sha:
        pr["expects"] = {"sha": sha, "is": found}
        s.dirty = True
    return found


def checks_since(s, task, v):
    """Since when its pull request's head has been what it is (ms): when it said ready, or when a newer
    commit was first seen there (#1018: a push after ready, its checks start again)."""
    pr = task.get("pr") or {}
    sha = v.get("headRefOid")
    if sha and pr.get("head_sha") != sha:
        pr["head_at"] = now() if pr.get("head_sha") else (task.get("ready_at") or now())
        pr["head_sha"] = sha
        s.dirty = True
    return max(task.get("ready_at") or 0, pr.get("head_at") or 0)


def none_coming_merges(t):
    """checks_missing()'s now_ for a task's merge: Merge on its own or when checks pass, or a merge the person asked for
    (shepherdr-task merge, Accept: merge_asked), whatever Merge says (dmalis/shepherdr#357: the Assistant's merge said
    "Checks are still running" for minutes on a pull request with none coming; #1062: a pull request with no checks at
    all, none on their way, counts as passed for "when checks pass" too). Only the no-checks rule: merge_checks() keeps
    its own."""
    return t.get("auto_merge") in ("auto", "checks") or bool(t.get("merge_asked"))


def checks_missing(v, since, expect=None, now_=False):
    """No checks on its pull request yet (#1044): None when it has some or none are coming; "waiting"
    while they may still start; "never" when they should have and didn't (CHECKS_START_MS). now_: Merge on its own,
    which waits only on what its base requires (merge_checks())."""
    if v.get("statusCheckRollup") or v.get("optional_checks"):
        return None  # optional ones it has don't count (merge_checks()): none are missing
    gone = now() - (since or 0)
    if v.get("checks_unknown"):
        # Checks that can't be read here (SHEP-179): a moment for GitHub, then pr_wait() decides.
        return "waiting" if gone < NO_CHECKS_MS else None
    if now_ and gone >= NO_CHECKS_MS and v.get("runs_none") and v.get("mergeStateStatus") in MERGES_NOW:
        # dmalis/shepherdr (Needs you only when it's yours): GitHub says it can merge, nothing it requires is missing,
        # and Actions said no run is on its way (its workflows off for the repo, [skip ci]): none will come to wait
        # for. Never while Actions couldn't be read (no runs_none), nor in GitHub's first moment after a push.
        return None
    blocked = v.get("mergeStateStatus") == "BLOCKED" and not needs_approval(v)
    if expect == "yes" or blocked:
        return "waiting" if gone < CHECKS_START_MS else "never"
    return "waiting" if gone < (MAYBE_CHECKS_MS if expect == "maybe" else NO_CHECKS_MS) else None


# #1151: GitHub says mergeable UNKNOWN for a moment each time the base branch moves: a head it already called
# MERGEABLE stays Ready through it, and a fresh one waits this long at most.
UNKNOWN_MERGEABLE_MS = 5 * 60000


def pr_wait(v, since, expect=None, mergeable_head=None, now_=False):
    """SHEP-175: what a Ready task's pull request (v: pr_view's answer) still waits on before the
    person has anything to do, in a few words, or None once its checks are done and GitHub knows it
    can merge. A problem (pr_problem()) goes back to its agent: Working still, never Ready first.
    expect: expected_checks(); since: checks_since(); mergeable_head: the head GitHub last called MERGEABLE."""
    if v.get("state") != "OPEN":
        return None
    if pr_problem(v):
        return BACK_TO_AGENT
    if pr_pending(v):
        return CHECKS_RUNNING
    mergeable = (v.get("mergeable") or "").upper()
    if mergeable != "MERGEABLE":
        # #1049: anything short of a clear answer (UNKNOWN, or none: a conflict went back above) is asked again each
        # look and waits UNKNOWN_MERGEABLE_MS at most, never parks the task as Working for good.
        seen = mergeable_head and mergeable_head == v.get("headRefOid")
        if not (seen or now() - (since or 0) >= UNKNOWN_MERGEABLE_MS):
            return GITHUB_LOOKS
    if checks_missing(v, since, expect, now_) == "waiting":
        return CHECKS_RUNNING
    if v.get("checks_unknown") and v.get("mergeStateStatus") == "BLOCKED" and not needs_approval(v) \
            and now() - (since or 0) < UNKNOWN_CHECKS_MS:
        # SHEP-179: its checks can't be read here, but GitHub blocks the merge (a required check not passed yet):
        # Working for a while, then Ready anyway (the Accept card says the checks couldn't be read; GitHub still
        # refuses a merge its checks block). CLEAN: GitHub says they passed.
        return CHECKS_RUNNING
    return None


def update_main(s, task):
    """After a merge on GitHub: the base branch here catches up when it's checked out and clean."""
    main, base = s.loc["folder"], task.get("base") or "main"
    remote = remote_of(main)
    git(main, "fetch", remote, base)
    ok, cur, _ = git(main, "symbolic-ref", "--short", "HEAD")
    if ok and cur == base and not git(main, "status", "--porcelain", "--untracked-files=no")[1]:
        git(main, "merge", "--ff-only", f"{remote}/{base}")
    elif not (ok and cur == base):
        # A base not checked out here (a task's own --base): its branch fast-forwards (git refuses
        # anything else, and a branch checked out in another worktree).
        git(main, "fetch", remote, f"{base}:{base}")


MAIN_WATCH_MS = 3 * 3600000  # how long main is watched after a task merges through its pull request


def watch_main(s, task, sha=None):
    """A task just merged through its pull request: its base branch on GitHub is watched for a few
    hours (ghnews.main_pass), so the Assistant hears once if it goes red (as Shepherdr)."""
    if not task.get("pr"):
        return
    base = task.get("base") or "main"
    w = s.data.setdefault("main_watch", {}).setdefault(base, {})
    w.update(repo=task["pr"]["repo"], until=now() + MAIN_WATCH_MS, space=task.get("space") or w.get("space"))
    merged = [m for m in w.get("merged") or [] if now() - (m.get("at") or 0) < 24 * 3600000]
    merged.append({"ref": s.ref(task), "title": task["title"], "pr": task["pr"]["number"], "at": now(), **({"sha": sha} if sha else {})})
    w["merged"] = merged[-30:]
    task.pop("base_wait", None)
    task.pop("base_wait_from", None)   # dmalis/shepherdr#730 slice 4: merged; its landing record has kept how long it waited
    task.pop("unqueue_failed", None)
    from .main_breaks import forget
    forget(s, base)   # dmalis/shepherdr#730: a new newest commit there: the next merge decision reads it again
    s.dirty = True


def merged_here(s, task):
    """Its own work is in the base branch here (merged by anyone, without a PR): the newest commit
    its branch held that the base didn't (own_work()) is in the base now. A branch that only caught
    up with its base (SHEP-23: `git merge --ff-only main` mid-work, its tip the base's) has no work
    of its own, so it never counts as merged."""
    own = own_work(s, task)
    return bool(own) and git(s.loc["folder"], "merge-base", "--is-ancestor", own, task["base"])[0]


def own_work(s, task):
    """The newest commit of the task's own seen on its branch, or None: its tip whenever the branch
    holds commits its base branch doesn't, here or on its remote (kept on the task as "own"; the
    tick and ready look), else the last one kept."""
    main, br, base, start = s.loc["folder"], task.get("branch"), task.get("base"), task.get("start")
    if not (br and base and start):
        return None
    ok, tip, _ = git(main, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}")
    tip = tip if ok and tip else task.get("head")
    if tip and tip != start and tip != task.get("own") and not any(
            git(main, "merge-base", "--is-ancestor", tip, ref)[0] for ref in (base, f"refs/remotes/{remote_of(main)}/{base}")):
        task["own"] = tip
        s.dirty = True
    return task.get("own")


# ---- a branch that collides with its base (SHEP-320) ----------------------------------------
# Tasks run in parallel by default, also on the same files: a collision at merge is the price, so its fix
# round must be quick. Whoever tells the agent names the files and the base's commits (and the tasks that
# merged them) that collided, and the card says it in one line.

TASK_REF = re.compile(r"^([A-Z][A-Z0-9]*-\d+)\b")


def base_tip_ref(s, task, fetch=False):
    """The ref its base branch is newest at: the remote's (fetched first when fetch), else the local one;
    the local one when it is ahead (a repo merging here). None when neither is there."""
    main, base = s.loc["folder"], task.get("base") or "main"
    remote = remote_of(main)
    if fetch and git(main, "remote")[1].split():
        with released(s):
            git(main, "fetch", "-q", remote, base)
    there, here = f"refs/remotes/{remote}/{base}", f"refs/heads/{base}"
    has = [r for r in (there, here) if git(main, "rev-parse", "--verify", "--quiet", r)[0]]
    if there in has and here in has and git(main, "merge-base", "--is-ancestor", there, here)[0]:
        return here
    return has[0] if has else None


def merged_by(s, subject):
    """The task a base commit merged, by its title in quotes (SHEP-322: never its key): its subject's key in front (an
    older merge's "SHEP-4: ..."), else its pull request's number at the end ("Fix login (#945)"); None: no task's."""
    from .store import quoted
    m, pr = TASK_REF.match(subject), re.search(r"\(#(\d+)\)\s*$", subject)
    for t in s.data.get("tasks") or []:
        if (m and s.ref(t) == m.group(1)) or (pr and str((t.get("pr") or {}).get("number")) == pr.group(1)):
            return quoted(t.get("title"))
    return None


def collision(s, task, fetch=False):
    """Its branch's committed work against its base's newest: None when it merges cleanly (or can't be
    told: no branch, an old git), else {base, ref, files, commits: [[sha, subject]], by: [the merged tasks' titles, quoted]}."""
    main, br = s.loc["folder"], task.get("branch")
    ref = base_tip_ref(s, task, fetch) if br else None
    if not ref:
        return None
    ok, tip, _ = git(main, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}")
    if not (ok and tip) or git(main, "merge-base", "--is-ancestor", ref, tip)[0]:
        return None
    r = run(["git", "-C", main, "merge-tree", "--write-tree", "--name-only", "--no-messages", ref, tip])
    if r.returncode != 1:  # 0: merges cleanly; anything else: this git can't say (merge-tree --write-tree is 2.38+)
        return None
    files = list(dict.fromkeys(f for f in r.stdout.splitlines()[1:] if f.strip()))
    if not files:
        return None
    return _where(s, task, main, ref, tip, git(main, "merge-base", ref, tip)[1], files)


def _where(s, task, main, ref, tip, mb, files):
    """What a heads-up names of files its base changed since its branch started: the base's commits there, the
    tasks that merged them, its newest commit, and the branch's tip it was read at (layer 10d part 6: one word per
    branch state)."""
    log = git(main, "log", "--format=%h%x09%s", f"{mb}..{ref}", "--", *files[:50])[1] if mb else ""
    commits = [line.split("\t", 1) for line in log.splitlines() if "\t" in line][:10]
    by = list(dict.fromkeys(x for _, subject in commits if (x := merged_by(s, subject))))
    short = ref.replace("refs/remotes/", "").replace("refs/heads/", "")
    return {"base": task.get("base") or "main", "ref": short, "sha": git(main, "rev-parse", ref)[1], "files": files,
            "commits": commits, "by": by, "tip": tip,
            "newest": git(main, "log", "-1", "--format=%h %s", ref)[1]}  # dmalis/shepherdr#533: the heads-up names it


def overlap(s, task):
    """Layer 10d part 6 (Feedback d298e729b5): its branch still merges cleanly with its base's newest (as last
    fetched), but the base changed files its branch changes too -> collision()'s shape for those files, else None (no
    overlap, the base already in its branch, or git couldn't tell). The early word to rebase before the final checks."""
    main, br = s.loc["folder"], task.get("branch")
    ref = base_tip_ref(s, task, False) if br else None
    if not ref:
        return None
    ok, tip, _ = git(main, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}")
    if not (ok and tip) or git(main, "merge-base", "--is-ancestor", ref, tip)[0]:
        return None
    ok, mb, _ = git(main, "merge-base", ref, tip)
    if not (ok and mb):
        return None
    ok1, mine, _ = git(main, "diff", "--name-only", f"{mb}..{tip}")
    ok2, theirs, _ = git(main, "diff", "--name-only", f"{mb}..{ref}")
    ok3, apart, _ = git(main, "diff", "--name-only", ref, tip)   # a file the branch already has as the base has it: nothing to rebase
    if not (ok1 and ok2 and ok3):
        return None
    both = set(f for f in mine.splitlines() if f.strip()) & set(apart.splitlines())
    files = list(dict.fromkeys(f for f in theirs.splitlines() if f in both))
    return _where(s, task, main, ref, tip, mb, files) if files else None


def merges_cleanly(s, task):
    """Its branch's committed work confirmed to merge cleanly with its base's newest as fetched (no fetch here): True
    only when git said so (its base already in its branch, or merge-tree's clean exit). Anything git couldn't tell (no
    branch or base, a failed read, an old git): False, never taken as clean (10d part 5's review: collision()'s None
    means clean or can't be told)."""
    main, br = s.loc["folder"], task.get("branch")
    ref = base_tip_ref(s, task, False) if br else None
    if not ref:
        return False
    ok, tip, _ = git(main, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}")
    if not (ok and tip):
        return False
    if git(main, "merge-base", "--is-ancestor", ref, tip)[0]:
        return True
    r = run(["git", "-C", main, "merge-tree", "--write-tree", "--name-only", "--no-messages", ref, tip])
    return r.returncode == 0


def collision_words(c, s=None, task=None):
    """What its agent is told: the files and the base's commits there, and how to fix it; with its task, what the
    rebase does to its review round (dmalis/shepherdr#398, review_rebase.ask_words)."""
    from .review_rebase import ask_words
    files = ", ".join(c["files"][:12]) + (f" and {len(c['files']) - 12} more" if len(c["files"]) > 12 else "")
    words = f"Files that collide with {c['ref']}: {files}."
    if c["commits"]:
        words += f" {c['base']}'s commits there since your branch started: " + "; ".join(f"{sha} {subject}" for sha, subject in c["commits"][:6]) + "."
    return words + (f" Fetch, rebase onto {c['ref']} (git fetch, then git rebase {c['ref']}), keep both sides' intent, run the "
                    "checks; your own branch may be force-pushed with lease, never the base.") + ask_words(s, task)


def collision_reason(c, told=True):
    """The card's one line (merge_failed, in red). told: its agent was asked to rebase (#1357: only then said)."""
    tail = ": its agent is rebasing" if told else ""
    if c and c["by"]:
        return f"Conflicts with {c['base']} after {', '.join(c['by'][:3])} merged" + tail
    if c:
        return f"Conflicts with {c['base']} in {c['files'][0]}" + (f" and {len(c['files']) - 1} more" if len(c["files"]) > 1 else "") + tail
    return None


def base_moved(s, task):
    """SHEP-320: it merged into its base: the others on that base look at once whether they now collide with it,
    rather than at their own merge. A Ready one's pull request is read at the next tick (GitHub says whether it
    conflicts, and pr_news tells its agent); a Working one is checked here (tick.heads_up)."""
    base = task.get("base") or "main"
    for o in (getattr(s, "data", None) or {}).get("tasks") or []:
        if o is task or o.get("mode") != "worktree" or (o.get("base") or "main") != base:
            continue
        if o["state"] == "ready" and o.get("pr"):
            o["pr"]["checked"] = 0
        elif o["state"] == "running" and o.get("branch"):
            o["base_moved"] = now()


def mid_turn(s, task):
    """Its agent, or a helper of its own, is mid-turn (working, or asking): its folder stays until the
    turn ends (SHEP-188). Even when the merge came from Herdr itself (even_if_busy)."""
    key = s.key(task)
    helpers = live_helpers(key)
    if mid_turn_agents(live_agents(key) + helpers, detail):
        return True
    # dmalis/shepherdr#544 (review round 2): a reviewer Herdr started counts until it says it is at rest or its agent
    # has exited: on a start screen it has no status yet (the person's to answer), and its folder is what it reads
    if not task.get("review_launches"):
        return False
    from .tick import at_rest_reviewer
    for k in helpers:
        if rests_clean(k):
            continue
        d = detail(k)   # hc ls has no labels
        if (d.get("labels") or {}).get("shepherdr.review") and not at_rest_reviewer(task, d) and agent_running(d):
            return True
    return False


def finish(s, task, even_if_busy=False, quiet=False):
    """Done, its branch merged: removes the worktree and branch when nothing is left uncommitted
    there and no agent still works in it: none mid-turn (mid_turn()), and (unless the person merged
    from Herdr) none running at all. Else tidy_done() removes them once its agents ended."""
    task["state"], task["done_at"] = "done", now()
    for k in ("attention", "merge_requested", "queue", "queued_at", "merge_queued", "kept_open", "base_hold", "queue_fail",
              "queue_out", "queue_refused", "dequeued", "merge_failed", "merge_failed_at", "merge_asked", "stopped_by", "stopped_why", "stopped_at",
              "stopped_turns"):
        task.pop(k, None)
    s.dirty = True
    later = False
    if "unproven" in task:
        from .unproven import checks
        checks(task, done=True, s=s)
    if task.get("merged"):
        base_moved(s, task)
        from .after_merge import note_merged, record, unsaved
        note_merged(s, task)  # dmalis/shepherdr#48: what comes after it on its branch is work after the merge
        record(s, task, force=True)  # ... said (offered, or Already on main) before its branch can go
        later = unsaved(s, task)  # ... kept: its branch is all that holds it (tidy_done looks again)
    elif task.get("closed_unmerged") and task.get("branch"):
        # dmalis/shepherdr#326: closed unmerged, a commit only its branch holds (made after its last push) keeps the
        # worktree and branch (tidy_done looks again, and keeps them while that commit is newer than its own)
        # (final check) and its worktree mid rebase or merge, or at a commit only its HEAD holds: kept, and Accept says why
        from .keep_work import head_only_here, only_here
        n = only_here(s.loc["folder"], task["branch"], task.get("base") or "main")
        wt = task.get("worktree")
        why = (f"its branch has {n} commit{'s' if n != 1 else ''} not pushed or merged" if n else
               head_only_here(wt) if wt and os.path.isdir(wt) else "")
        if why:
            task["kept_why"] = why
        later = bool(why)
    # The space's "When a task is accepted" command, in the background (after_accept.py): never waited on.
    # quiet: a schedule's run that ended with nothing to review (ready --nothing / --told): nothing was accepted.
    if not quiet:
        after_accept(s, task)
    if not task.get("worktree") or later or mid_turn(s, task) or (not even_if_busy and any(agent_running(k) for k in live_agents(s.key(task)))):
        return
    remove_worktree(s, task)


def remove_worktree(s, task):
    """A finished task's worktree removed when nothing is uncommitted there, then its branch. True
    once the worktree is gone. #1127: what still runs there (a dev server outliving its task) is stopped
    first, and the folder must really be gone: a server writing on made git drop its record while files
    stayed. A folder left over that way is removed on a later try; one that won't go is noted
    (worktree_left) for the health check to say why."""
    from .launch import registered_worktree
    wt, br, main = task.get("worktree"), task.get("branch"), s.loc["folder"]
    if os.path.isdir(wt):
        if os.path.realpath(wt) == os.path.realpath(main):
            return False
        reg = registered_worktree(main, wt)
        if reg:
            # dmalis/shepherdr#326: new files not committed are work too (a notes file): kept, the leftovers check says so
            ok, out, _ = git(wt, "status", "--porcelain", "--untracked-files=normal")  # whatever showUntrackedFiles says
            if not ok or out:
                return False
            from .keep_work import head_only_here
            if head_only_here(wt):  # ... and a commit only its HEAD holds, or a rebase or merge under way (final check)
                return False
        elif not (task.get("worktree_removing") or removal_leftover(wt)):
            return False  # a folder git doesn't list, not one of our own removals: never ours to delete
        # dmalis/shepherdr#1176: what this task didn't start (the person's e2e stack, an emulator) or kept for the
        # person keeps the folder, logs and all: left running, said (worktree_left), looked at again by the tidy pass
        from . import leftovers
        others = leftovers.not_its_own([p for p, _ in procs_in(wt)], s.key(task), wt)
        if others:
            names = dict(procs_in(wt))
            task["worktree_left"] = {"at": now(), "running": [f"{names.get(p, '?')} (pid {p})" for p in others][:5],
                                     "stopped": [], "not_its_own": True}
            s.dirty = True
            return False
        task["worktree_removing"] = True
        s.dirty = True
        stopped = stop_in(wt)
        if reg:
            git(main, "worktree", "remove", "--force", wt)
        for _ in range(2):
            if not os.path.isdir(wt):
                break
            shutil.rmtree(wt, ignore_errors=True)
            if os.path.isdir(wt):
                stopped += stop_in(wt)
        git(main, "worktree", "prune")
        if os.path.isdir(wt):
            left = procs_in(wt)
            task["worktree_left"] = {"at": now(), "running": [f"{n} (pid {p})" for p, n in left][:5],
                                     "stopped": stopped[:5]}
            return False
        task.pop("worktree_removing", None)
        task.pop("worktree_left", None)
        if stopped:
            task["worktree_stopped"] = stopped[:5]
    task.pop("worktree_own", None)   # #1029: the grant goes with the checkout
    if br:
        git(main, "branch", "-D", br)
    return True


def removal_leftover(wt):
    """Whether wt looks like what a removal left (#1127): no .git there, or one naming a worktree git has dropped."""
    dot = os.path.join(wt, ".git")
    if not os.path.lexists(dot):
        return True
    if os.path.isfile(dot):
        try:
            with open(dot) as f:
                m = re.match(r"gitdir:\s*(.+)", f.read().strip())
        except OSError:
            return False
        return bool(m) and not os.path.isdir(m.group(1))
    return False


# ---- what still runs in a worktree (#1127) ---------------------------------------------------
# A task's dev server (next dev, vite) outlives its agent and keeps writing into the worktree, so its removal
# left part of the folder behind, and the server holding GBs ran on for hours. Before a removal everything whose
# folder is inside it is stopped, but never a terminal's own program (its shell or agent: a child of
# herdr-core), Herdr itself, an agent CLI, shepherdr-task itself or what started it.
# #1170: nor what stands between herdr-core and an agent or a terminal's program in front (the execution boundary's
# sandbox and the person's shell inside it): stopping that shell ended the sandbox with exit 137, which herdr-core
# typed into the Assistant as "exited (exit 137)" on every Done task, like a crash. The agent ends with its task
# (tick.end_done), asked as its parent, so no note is typed.
KEEP_NAMES = re.compile(r"(?:herdr|shepherdr|hc$|claude$|codex$|pi$|opencode$)")
STOP_WAIT = 5.0


def _cwds():
    """[(pid, parent pid, name, folder, front)] of every process whose folder can be read: /proc on Linux, else lsof
    and ps (macOS). front: it is its terminal's program in front (its process group's leader, and that group is the
    terminal's foreground); always False on macOS, where no sandbox stands between herdr-core and the shell."""
    out = []
    if os.path.isdir("/proc/self"):
        for n in os.listdir("/proc"):
            if not n.isdigit():
                continue
            try:
                cwd = os.readlink(f"/proc/{n}/cwd")
                with open(f"/proc/{n}/stat") as f:
                    st = f.read()
            except OSError:
                continue
            name = st[st.index("(") + 1:st.rindex(")")]
            f = st[st.rindex(")") + 2:].split()   # state ppid pgrp session tty_nr tpgid ...
            out.append((int(n), int(f[1]), name, cwd, f[5] == n))
        return out
    if not (lsof := lsof_path()):
        return out
    parent = {}
    for line in run(["ps", "-axo", "pid=,ppid=,comm="]).stdout.splitlines():
        w = line.split(None, 2)
        if len(w) == 3 and w[0].isdigit() and w[1].isdigit():
            parent[int(w[0])] = (int(w[1]), os.path.basename(w[2]))
    pid = None
    for line in run([lsof, "-w", "-d", "cwd", "-Fpn"]).stdout.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("n") and pid in parent:
            out.append((pid, parent[pid][0], parent[pid][1], line[1:], False))
    return out


def procs_in(folder, table=None):
    """[(pid, name)] of what runs with its folder inside `folder` and may be stopped (see KEEP_NAMES)."""
    table = _cwds() if table is None else table
    real = os.path.realpath(folder) + os.sep
    by = {p: (pp, n) for p, pp, n, _, _ in table}
    mine, p = set(), os.getpid()
    while p and p not in mine:
        mine.add(p)
        p = by.get(p, (0,))[0]
    # a terminal's own line (#1170): an agent CLI or the program in front, and every process up to herdr-core
    own = set()
    for pid, _, name, _, front in table:
        p = pid if KEEP_NAMES.match(name) or front else None
        while p in by and p not in own and not by[p][1].startswith("herdr-core"):
            own.add(p)
            p = by[p][0]
    # ... and a terminal's program (herdr-core's child) with what runs right under its sandbox (bwrap, its pid 1, the
    # shell it runs), found from the top: a shell detached from the terminal (bwrap --new-session) is in no one's front
    kids = {}
    for pid, ppid, _, _, _ in table:
        kids.setdefault(ppid, []).append(pid)
    top = [pid for pid, (ppid, _) in by.items() if by.get(ppid, (0, ""))[1].startswith("herdr-core")]
    while top:
        p = top.pop()
        own.add(p)
        if by[p][1] == "bwrap":
            top += [c for c in kids.get(p, []) if c not in own]
    out = []
    for pid, _, name, cwd, _ in table:
        if not (os.path.realpath(cwd) + os.sep).startswith(real) or pid in mine or pid in own:
            continue
        if KEEP_NAMES.match(name):
            continue
        out.append((pid, name))
    return out


def stop_in(folder):
    """Stops what runs in folder (procs_in): a TERM, then a KILL for what is still there after STOP_WAIT. The
    stopped as ["name (pid N)"]."""
    import signal
    import time
    found = procs_in(folder)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid, _ in found:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        end = time.time() + (STOP_WAIT if sig == signal.SIGTERM else 2)
        while time.time() < end and any(_alive(p) for p, _ in found):
            time.sleep(0.1)
        if not any(_alive(p) for p, _ in found):
            break
    return [f"{n} (pid {p})" for p, n in found]


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"  # a zombie is gone, only not yet reaped
    except OSError:
        return True


# A Done task's worktree left on disk (its agent was still open when it finished, SHEP-161): removed
# as finish() would have, once nothing runs in it; one that can't go yet (uncommitted work, a
# terminal there) is looked at again after TIDY_AGAIN_MS. Old leftovers go the same way on the next
# pass. A task made Done by hand with its work unmerged keeps its worktree (the person's to remove).
TIDY_AGAIN_MS = 3600000


def tidy_due(t):
    """A Done task, merged or with nothing to merge, whose worktree is still on disk and may be looked at now."""
    wt = t.get("worktree")
    return bool(t.get("state") == "done" and t.get("mode") == "worktree" and wt and (t.get("merged") or t.get("nothing_to_merge"))
                and now() - (t.get("worktree_kept") or 0) >= TIDY_AGAIN_MS and os.path.isdir(wt))


def tidy_done(s, t, report=None):
    """Removes a Done task's leftover worktree and branch (remove_worktree()) when no terminal is
    live in it (neither the task's own nor any other with its folder there) and its branch has
    nothing new since its work merged. True when removed."""
    if not tidy_due(t):
        return False
    wt, br, main = t["worktree"], t.get("branch"), s.loc["folder"]
    terms = hc_json("ls")
    real = os.path.realpath(wt)
    inside = lambda p: bool(p) and (os.path.realpath(p) + os.sep).startswith(real + os.sep)
    busy = terms is None or live_agents(s.key(t)) or live_helpers(s.key(t)) or any(
        k.get("state") == "live" and inside(k.get("cwd")) for k in terms.get("terminals") or [])
    ok, tip, _ = git(main, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}") if br else (False, "", "")
    base = t.get("base") or "main"
    # dmalis/shepherdr#216: once the commit it merged at is known (GitHub's head for its pull request), only what came
    # after it counts (unsaved()): a squash merge's tip is never on the base, and "own" may predate its last push
    newer = ok and tip and not t.get("merged_head") and tip != t.get("own") and not any(
        git(main, "merge-base", "--is-ancestor", tip, ref)[0] for ref in (base, f"refs/remotes/{remote_of(main)}/{base}"))
    if not newer and not busy:
        from .after_merge import unsaved
        newer = unsaved(s, t)  # dmalis/shepherdr#48: commits after its merge that only its branch holds
    if busy or newer or not remove_worktree(s, t):
        t["worktree_kept"] = now()
        s.dirty = True
        return False
    t.pop("worktree_kept", None)
    t["worktree_removed_at"] = now()
    from .task_tmp import remove as remove_tmp
    remove_tmp(s, t)  # dmalis/shepherdr#216: its temp folder goes with its worktree
    s.dirty = True
    if report is not None:
        report.setdefault("worktrees_removed", []).append({"task": s.ref(t), "path": wt})
    return True
