"""The repo's own pre-ready checks (dmalis/shepherdr#897): the checks its pull request must pass on GitHub anyway, run by
ready first, so a failure is told to the agent while its task is still Working, never after the hand-in.

A repo that has them keeps one executable, `tools/pre-ready`, which is the one list of those checks, and its workflow runs
the same file. Ready gives it what GitHub's run will read: the base branch, head branch and title of the open pull request
(its own, or the one this branch's push goes to, asked through the GitHub port), else the task's, which ready opens one
with; the base's newest commit, fetched from where ready pushes; and the branch merged with it in a clean scratch tree,
where the list runs by its own path (`tools/pre-ready --base <commit> --branch <head> --title <title>`). Only then does a
non-zero exit refuse the hand-in, with the end of what it printed. Where ready can't tell what GitHub's run would say
(GitHub or the base unreadable, a title this hand-in changes only after its push, the merged tree not made, the list not
runnable, DEADLINE passed, any error of its own) it goes on and says why in one line: GitHub's run is the gate, and a
hand-in it would pass is never refused here. A repo without the list, or without a remote, is as it was. Turned down
(#897): warning instead of refusing, and editing the pull request's title before the push (it could push commits that
aren't the task's).

**At the merge too** (dmalis/shepherdr#934, layer 8): two pull requests that each passed against their own base can go
over together (main went red on the code-size ceiling). Each run is kept on the task (KEY: the commit it checked and the
base commit it was merged with), and the Merge gate's hold (hold()) lets a merge go only when the run is of the commit
being merged on the base's newest commit, read from the branch. Else the merge waits (AGAIN) and the scheduler runs the list again on
the base's newest commit, the task list's lock let go (run_owed()); a failure there goes to its worker as any failed
check, with what the list printed."""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

FILE = "tools/pre-ready"
KEY = "pre_ready"          # the last run: {head, base, failed?: the end of what it printed}
OWED = "pre_ready_owed"    # a merge waits for a run on {head, base}: run_owed() runs it
UNRUN = "pre_ready_unrun"  # why this hand-in's ready didn't run them, one line (unproven.py names it)
AGAIN = "Waits: its pre-ready checks run again on its base's newest commit"
DEADLINE = 600             # seconds for the whole check: the fetch, the merged tree and the list


class Unrun(Exception):
    """Ready can't tell what GitHub's run would say: why, in a few words."""


def _step(argv, cwd, until):
    """(exit code, the end of its words) of one command of the check, in a process group of its own, writing to a file (a
    child it leaves behind never holds ready on a pipe). Past `until` the group is stopped: asked first, so the list stops
    its own commands, then killed."""
    left = until - time.monotonic()
    with tempfile.TemporaryFile() as out:
        try:
            p = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            raise Unrun(f"couldn't run {os.path.basename(argv[0])}: {e.strerror}")
        try:
            code = p.wait(timeout=max(left, 0))
        except subprocess.TimeoutExpired:
            raise Unrun(f"it didn't finish within {DEADLINE} seconds and was stopped")
        finally:
            if p.poll() is None:
                for sig in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(p.pid, sig)
                        p.wait(timeout=5)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
        out.seek(max(out.seek(0, os.SEEK_END) - 20000, 0))
        return code, out.read().decode("utf-8", "replace").strip()


def _inputs(s, t, repo, forge, pushing):
    """(base branch, head branch, title) as GitHub's run for this pull request reads them: an open one's own, as GitHub
    has them; else the task's, which ready opens one with. pushing: ready's, whose own new title is edited in after the
    push, so the run that push starts still reads the old one."""
    from .github import commit_base, fit_title, pr_title
    pr, base, branch = t.get("pr") or {}, t.get("base") or "main", t.get("branch") or ""
    got = forge.pr_for_push(repo, branch, pr.get("number"), None if commit_base(t) else base) if repo else {}
    if got is None:
        raise Unrun("GitHub couldn't be asked about its pull request")
    if not got:
        return base, branch, pr_title(s, t)
    if pushing and t.get("pr_title_new") and t.get("pr_title") and fit_title(t["pr_title"]) != got["title"]:
        raise Unrun("this hand-in changes the pull request's title only after its push, and GitHub's run reads the old one")
    return got["baseRefName"], got["headRefName"], got["title"]


def _run(s, t, wt, repo, forge, pushing, until):
    """None (no list, no remote), else (base commit, the commit checked, the list's exit code, its words)."""
    from .github import git, remote_of
    if not (wt and git(wt, "remote")[1]):
        return None
    remote = remote_of(s.loc["folder"])
    # where ready pushes is where its pull request and its base are: a push URL of its own is fetched from
    url, push = (git(wt, "remote", "get-url", *how, remote)[1] for how in ((), ("--push",)))
    source = push if push and push != url else remote
    head = git(wt, "rev-parse", "HEAD")[1]   # the commit checked, pinned before the run (layer 8 review)
    listed = lambda ref: git(wt, "cat-file", "-e", f"{ref}:{FILE}")[0]

    def fetch(branch):
        code, out = _step(["git", "fetch", "-q", source, branch], wt, until)
        return (None, " ".join(out.split())[:200]) if code else (git(wt, "rev-parse", "FETCH_HEAD")[1], "")
    base = t.get("base") or "main"
    sha, err = fetch(base)
    # with no list of its own and none on its base (or no base to look for one in), the repo has nothing to check here
    if not listed(head) and not (sha and listed(sha)):
        return None
    into, branch, title = _inputs(s, t, repo, forge, pushing)
    if into != base:
        sha, err = fetch(into)
    if not sha:
        raise Unrun(f"couldn't fetch {into} from GitHub ({err})")
    tree = tempfile.mkdtemp(prefix="pre-ready-")
    try:
        merge = [] if git(wt, "merge-base", "--is-ancestor", sha, head)[0] else [(["merge", "-q", "--no-edit", sha], tree)]
        for args, cwd in [(["worktree", "add", "-q", "--detach", tree, head], wt), *merge]:
            code, out = _step(["git", "-c", "user.name=pre-ready", "-c", "user.email=pre-ready@localhost",
                               "-c", "commit.gpgsign=false", *args], cwd, until)
            if code:
                raise Unrun(f"couldn't make the merged tree GitHub checks ({' '.join(out.split())[:200]})")
        script = os.path.join(tree, FILE)
        if not os.path.exists(script):
            return None
        code, out = _step([script, "--base", sha, "--branch", branch, "--title", title], tree, until)
        if code and merge:
            out += f"\n(checked on this branch merged with {into}, in a clean copy, as GitHub does)"
        return sha, head, code, out
    finally:
        git(wt, "worktree", "remove", "--force", tree)
        shutil.rmtree(tree, ignore_errors=True)


def _try(s, t, wt, repo, forge, pushing):
    """_run()'s answer, or the one line why it couldn't be had: no error of the check's own stops ready."""
    try:
        return _run(s, t, wt, repo, forge, pushing, time.monotonic() + DEADLINE)
    except Unrun as e:
        why = str(e)
    except Exception as e:   # decoding, a full disk, a broken pipe
        why = f"the check hit an error ({e})"
    return " ".join(why.split())


def _keep(t, wt, got):
    """The run's record on the task: the commit checked (a commit made meanwhile is never given its answer), the base
    commit, and a failure's words (a failure with nothing printed still fails)."""
    from .github import git
    sha, head, code, out = got
    if sha and head and git(wt, "rev-parse", "HEAD")[1] == head:
        t[KEY] = {"head": head, "base": sha,
                  **({"failed": out[-6000:] or f"(it exited {code}, printing nothing)"} if code else {})}


def refusal(s, t, wt, forge=None):
    """The words that refuse ready, or None: no list, it passed, or it couldn't be run as GitHub will (said on stderr).
    The task list's lock is let go while it runs."""
    from .github import github, git, released
    from .github_port import GhCli
    repo = (t.get("pr") or {}).get("repo") or github(s)
    unreachable = not repo and getattr(s, "github_error", None)
    with released(s):
        got = _try(s, t, wt, repo, forge or GhCli(), True)
    if unreachable and got is not None:
        got = "GitHub couldn't be asked about this repo"
    t.pop(UNRUN, None)
    if got is None:
        return None
    if isinstance(got, str):
        t[UNRUN] = got
        if t.get(KEY):   # an earlier run's answer isn't this hand-in's: the merge waits for one of its own
            t[KEY] = {"head": git(wt, "rev-parse", "HEAD")[1], "base": ""}
        print(f"{s.ref(t)}: ready didn't run the repo's checks ({FILE}): {got}. GitHub's run checks it.", file=sys.stderr, flush=True)
        return None
    _keep(t, wt, got)
    _, _, code, out = got
    return f"The repo's pre-ready checks ({FILE}), which GitHub runs too, failed:\n\n{out[-6000:]}\n\nFix what they say, commit, and run ready again. Nothing was handed in." if code else None


def hold(t, head, on):
    """The Merge gate's hold: None when the last run checked head on `on`, its base's newest commit read from the branch
    (layer 8: never a view's baseRefOid, which lags), and passed, or when there is no run to compare (a repo without the
    list). AGAIN, a wait, while a run on them is owed (OWED, for run_owed()); its worker's words when it failed;
    land_line.UNREAD while GitHub can't show the base's newest commit."""
    rec = t.get(KEY)
    if not isinstance(rec, dict) or not head:
        return None
    if not on:
        from .land_line import UNREAD
        return UNREAD
    if rec.get("head") != head or rec.get("base") != on:
        if t.get(OWED) != {"head": head, "base": on}:
            t[OWED] = {"head": head, "base": on}
        return AGAIN
    t.pop(OWED, None)
    if rec.get("failed"):
        base = t.get("base") or "main"
        return (f"The repo's pre-ready checks ({FILE}) fail on this branch merged with {base}'s newest commit "
                f"({on[:7]}):\n\n{rec['failed']}\n\nRebase onto {base}, fix what they say, commit, and run ready again.")
    return None


def waits(err):
    """A merge that waits only for a run of the checks on its base's newest commit: tried again once it ran."""
    return str(err or "").startswith(AGAIN)


def run_owed(s, most=2, forge=None):
    """The scheduler, before its turn (tick.tick_store): each run a merge waits for (OWED) whose task is still Ready to
    merge at that commit, at most `most` a pass, the lock let go (never inside a loop over the tasks: only the tasks
    gathered first). Its record is what the next merge's hold() reads."""
    from .github import git, released
    from .store import TaskState
    owed = []
    for t in s.data.get("tasks") or []:
        o, wt = t.get(OWED), t.get("worktree")
        if not o:
            continue
        if t.get("state") == TaskState.READY and t.get("pr") and wt and (t.get("auto_merge") or t.get("merge_asked")) \
                and git(wt, "rev-parse", "HEAD")[1] == o.get("head") and len(owed) < most:
            owed.append(t)
        elif t.get("state") != TaskState.READY or not t.get("pr"):
            t.pop(OWED)
            s.dirty = True
    if not owed:
        return
    from .github_port import GhCli
    forge = forge or GhCli()
    with released(s):
        got = [(t, _try(s, t, t["worktree"], t["pr"].get("repo"), forge, False)) for t in owed]
    for t, r in got:
        if isinstance(r, str):
            continue   # not now: still owed, tried again next pass
        if r:
            _keep(t, t["worktree"], r)
        else:
            t.pop(KEY, None)   # no list any more: nothing to wait for
        t.pop(OWED, None)
        s.dirty = True
