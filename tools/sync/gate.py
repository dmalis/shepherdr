"""The sync PR's gates, its one merge route, the reviewer's inputs, main's checks and the run's completion command
(docs/specs/sync-pipeline.md, "Merge and finish").

- `review_inputs`: the reviewer's three diffs for the sync branch, written to files in the run's worktree's git dir;
  the head they cover becomes the state's expected head.
- `merge`: the only way a sync PR merges. Its gates (the pull request, the review round on the exact head, up to
  date, the release's ancestry, the head's checks, the trial) pass or the run is held; then a merge commit pinned to
  the head, verified after, and main's checks on it.
- `main_checks`: `fork-check` always, `check` when upstream's push trigger would run it, on the exact SHA, and the
  newest finished run on a later commit of main's first-parent line that contains it. A `check` run cancelled on the
  SHA (main's newer push cancels an older one) counts as never run: the newer run decides.
- `finish`: the exact `shepherdr-task ready` command for the run's outcome, after checking the branch is in a state that
  command accepts.

A failed ancestry check says only what it found, never a guess at why. Nothing here repairs main by force."""
import json
import os
import re
import shlex
import subprocess
import sys
import time

from . import channel as channel_mod, names, public, release, state
from .release import git, is_ancestor, rev
from .state import Refused

CHECKS = ("check", "fork-check")       # the check runs a sync PR's head needs
CHECKS_WAIT_S = 30 * 60                 # how long a gate waits on checks still running, from when it first saw them
CHECK_YML = ".github/workflows/check.yml"
WALK = 30                               # how far back main's checks look for the last commit whose `check` passed
REVIEW_DIR = "sync-review"
# Main's runs that ended without a verdict, by check: upstream's `check` shares one concurrency group per branch, so
# main's newer push cancels an older run. `fork-check` runs once per SHA on main and is never cancelled that way: a
# cancelled one stays a failure.
NO_VERDICT = {"check": ("cancelled",)}
NEWER = "waiting for the newer run"     # a needed check whose own run had no verdict, and no newer run finished yet
UNCOVERED = "not covered"               # a docs-only candidate's check: no same-code pass before it, nothing after it
UNREAD = "unread"
FETCH_S = 60                            # main's fetch while the gate polls, kept well inside one call's wait


def poll_s():
    """How often a gate reads a commit's checks while they run: once a minute, one GitHub call each time. A run takes
    minutes, and GitHub's request limit is shared by every task and install (a 3-second watch used it up)."""
    return float(os.environ.get("FORK_SYNC_POLL_S", "60"))


def call_wait_s():
    """How long one call waits before it hands back ("wait": call again): a shell call's limit is about 10 minutes."""
    return float(os.environ.get("FORK_SYNC_CALL_WAIT_S", str(9 * 60)))


# --- GitHub, always dmalis/shepherdr ---

def gh(*args, timeout=120):
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, "", type(e).__name__
    return r.returncode == 0, r.stdout.strip(), r.stderr.strip()


def gh_json(*args):
    ok, out, _ = gh(*args)
    if not ok:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


PR_FIELDS = "number,state,isDraft,baseRefName,headRefName,headRefOid,isCrossRepository,headRepository,mergeCommit"


def pr_view(pr):
    v = gh_json("pr", "view", str(pr), "-R", state.REPO, "--json", PR_FIELDS)
    if not isinstance(v, dict):
        raise Refused(f"pull request #{pr} can't be read", outcome="stop")
    return v


def check_runs(sha):
    """The check runs GitHub has for exactly this commit, or None when they can't be read."""
    v = gh_json("api", f"repos/{state.REPO}/commits/{sha}/check-runs?per_page=100")
    if not isinstance(v, dict) or not isinstance(v.get("check_runs"), list):
        return None
    return [r for r in v["check_runs"] if isinstance(r, dict)]


def cancelled(r):
    return r.get("status") == "completed" and r.get("conclusion") == "cancelled"


def later(o, r):
    """Whether run `o` came after run `r`: by GitHub's check run id, which grows with each run and is there while a
    run is still queued; without ids, by start time, a run not started yet (queued: no started_at) the later one."""
    if o is r:
        return False
    oi, ri = o.get("id"), r.get("id")
    if isinstance(oi, int) and isinstance(ri, int) and oi != ri:
        return oi > ri
    os_, rs = str(o.get("started_at") or ""), str(r.get("started_at") or "")
    if not os_ or not rs:
        return not os_ and bool(rs)
    return os_ > rs


def runs_state(runs, names, skip=()):
    """{name: "success" | "running" | "missing" | "failed: <conclusion>"} for each needed name. A run that ended with a
    conclusion in `skip` counts as never run; a name whose every run did is NEWER. A cancelled run that a later run of
    the same check on the same commit followed counts as never run too (#738): that later run decides, as for main. A
    cancelled run nothing followed stays a failure, whatever passed before it."""
    out = {}
    for n in names:
        every = [r for r in runs if r.get("name") == n]
        mine = [r for r in every if not (r.get("status") == "completed" and r.get("conclusion") in skip)]
        mine = [r for r in mine if not (cancelled(r) and any(later(o, r) for o in mine))]
        if not mine:
            out[n] = NEWER if every else "missing"
        elif any(r.get("status") == "completed" and r.get("conclusion") != "success" for r in mine):
            bad = next(r for r in mine if r.get("status") == "completed" and r.get("conclusion") != "success")
            out[n] = f"failed: {bad.get('conclusion') or 'no conclusion'}"
        elif any(r.get("status") != "completed" for r in mine):
            out[n] = "running"
        else:
            out[n] = "success"
    return out


def wait_checks(sha, names, first_seen, now=time.time, sleep=time.sleep, read=None):
    """Reads the commit's checks until they all passed, one failed, they waited CHECKS_WAIT_S since `first_seen`, or
    this call waited its share. Returns ("pass" | "failed" | "timeout" | "wait" | "unread", {name: state}). `read`
    stands in for reading the commit's own runs: {name: state}, or None when they can't be read."""
    began = now()
    while True:
        if read:
            got = read()
        else:
            runs = check_runs(sha)
            got = None if runs is None else runs_state(runs, names)
        if got is None:
            return "unread", {}
        if all(v == "success" for v in got.values()):
            return "pass", got
        if any(v.startswith("failed") for v in got.values()):
            return "failed", got
        if now() - first_seen >= CHECKS_WAIT_S:
            return "timeout", got
        if now() - began >= call_wait_s():
            return "wait", got
        sleep(max(0.0, poll_s()))


def first_wait(p, key, now=None):
    """When a gate first waited on `key`'s checks (recorded the first time)."""
    with state.locked(p) as st:
        w = st.setdefault("waits", {})
        if not w.get(key):
            w[key] = state.stamp(now)
        return state.parse_stamp(w[key])


def done_waiting(p, key):
    with state.locked(p) as st:
        (st.get("waits") or {}).pop(key, None)


def checks_words(got):
    return ", ".join(f"{n} {v}" for n, v in got.items())


# --- main's checks: upstream's push trigger and its paths-ignore ---

def push_paths_ignore(text):
    """The `paths-ignore` patterns of a workflow's `on: push:` trigger, read without a YAML library; [] when push
    has none; None when it can't be read for sure (no push trigger, a `paths:` filter, a shape this doesn't know).
    None means a run is expected, the safe side."""
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    on = next((i for i, ln in enumerate(lines) if re.match(r"^(?:on|\"on\"|'on'|true):\s*$", ln)), None)
    if on is None:
        return None
    push = None
    for i in range(on + 1, len(lines)):
        ln = lines[i]
        if ln and not ln[0].isspace() and not ln.lstrip().startswith("#"):
            break
        m = re.match(r"^(\s+)push:\s*(.*)$", ln)
        if m:
            push = (i, len(m.group(1)), m.group(2).strip())
            break
    if push is None:
        return None
    i, indent, rest = push
    if rest and not rest.startswith("#"):
        return None     # `push: {…}` or the like: not a shape read here
    pats, key = [], None
    for ln in lines[i + 1:]:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        ind = len(ln) - len(ln.lstrip())
        if ind <= indent:
            break
        m = re.match(r"^\s+([\w-]+):\s*(.*)$", ln)
        if m and not ln.lstrip().startswith("-"):
            key, val = m.group(1), m.group(2).strip()
            if key == "paths":
                return None
            if key == "paths-ignore" and val:
                if not (val.startswith("[") and val.endswith("]")):
                    return None
                pats += [unquote(x) for x in val[1:-1].split(",") if x.strip()]
            continue
        m = re.match(r"^\s+-\s*(.+?)\s*(?:#.*)?$", ln)
        if m and key == "paths-ignore":
            pats.append(unquote(m.group(1)))
    return pats


def unquote(s):
    s = s.strip()
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"" else s


def glob_rx(pat):
    """GitHub's path filter glob as a regex: `**` crosses folders, `*` and `?` don't. None for what isn't read here
    (a `!` negation, a character class): the caller then expects a run."""
    if pat.startswith("!") or "[" in pat or "{" in pat:
        return None
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pat.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pat[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pat[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pat[i]), i + 1
    return re.compile("^" + out + "$")


def ignored(path, patterns):
    """Whether a changed path matches the push trigger's paths-ignore; None when a pattern can't be read."""
    rxs = [glob_rx(p) for p in patterns]
    if any(r is None for r in rxs):
        return None
    return any(r.match(path) for r in rxs)


def only_ignored(repo, a, b, patterns):
    """Whether every file changed between a and b matches the patterns (False when it can't be told)."""
    ok, out, _ = git(repo, "diff", "--name-only", "--no-renames", a, b)
    if not ok:
        return False
    return all(ignored(f, patterns) is True for f in out.splitlines() if f)


def check_expected(repo, sha, old):
    """Whether upstream's `check` runs on a push of `sha` over `old`: any file changed outside its push trigger's
    paths-ignore (read from the candidate's own check.yml) means a run comes. Returns (expected, patterns)."""
    ok, text, _ = git(repo, "show", f"{sha}:{CHECK_YML}")
    pats = push_paths_ignore(text) if ok else None
    if pats is None or not old:
        return True, pats
    return not only_ignored(repo, old, sha, pats), pats


def no_verdict(name):
    return NO_VERDICT.get(name, ())


def newer_line(repo, sha):
    """main's first-parent commits after `sha` that contain it, newest first, read from origin/main fetched now (the
    ref already fetched when it can't be). [] when there are none."""
    if release.remote_repo(repo, "origin") == state.REPO:
        git(repo, "fetch", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main", timeout=FETCH_S)
    tip = rev(repo, "refs/remotes/origin/main")
    if not is_ancestor(repo, sha, tip):
        return []
    ok, out, _ = git(repo, "rev-list", "--first-parent", f"--max-count={WALK}", f"{sha}..{tip}")
    return [c for c in out.splitlines() if c and c != sha and is_ancestor(repo, sha, c)] if ok else []


def newer_verdict(line, name, runs_of):
    """The newest finished run of a check on `line` (newer commits that contain the candidate, newest first):
    "success", "failed: <conclusion> on <commit>", None when none has finished, or UNREAD."""
    for c in line:
        runs = runs_of(c)
        if runs is None:
            return UNREAD
        v = runs_state(runs, (name,), skip=no_verdict(name))[name]
        if v == "success":
            return v
        if v.startswith("failed"):
            return f"{v} on {c[:12]}"
    return None


def covered(own, newer):
    """A check's state from the candidate's own (`own`, from runs_state) and the newest finished run after it
    (`newer`): a failure on either holds, so a newer pass never clears the candidate's own failure and a newer
    failure counts over the candidate's own pass; own runs all cancelled (NEWER) take the newer verdict; own runs
    still to come keep their state."""
    if own.startswith("failed"):
        return own
    if newer and newer.startswith("failed"):
        return newer
    if own == NEWER:
        return newer or NEWER
    return own


def main_checks(p, repo, sha, old, known_passed=(), now=time.time, sleep=time.sleep):
    """Main's checks on a candidate (a sync's merge commit, or main's tip): "pass", or "wait" (call again), or a
    Refused hold (kind gate). `old` is main's tip before the candidate; `known_passed` are commits whose `check` is
    known to have passed (the sync PR's head). The newest finished run on a later commit of main's line that contains
    the candidate counts too (`covered`); a `check` run cancelled on the candidate counts as never run, and until a
    newer one finishes the gate waits for it."""
    expected, pats = check_expected(repo, sha, old)
    names = ("check", "fork-check")
    same = None
    if not expected:
        # no `check` run comes: the diff from the last commit whose `check` passed touches only ignored paths, or a
        # newer commit's run covers it (the older one was cancelled by that newer push)
        last = last_check_passed(repo, sha, known_passed)
        same = bool(last and only_ignored(repo, last, sha, pats))

    def read():
        cache = {}

        def runs_of(c):
            if c not in cache:
                cache[c] = check_runs(c)
            return cache[c]

        runs = runs_of(sha)
        if runs is None:
            return None
        line = newer_line(repo, sha)
        got = {}
        for n in names:
            if n == "check" and not expected:
                own = "success" if same else NEWER if line else UNCOVERED
            else:
                own = runs_state(runs, (n,), skip=no_verdict(n))[n]
            nv = newer_verdict(line, n, runs_of)
            if nv == UNREAD:
                return None
            got[n] = covered(own, nv)
        if got.get("check") == UNCOVERED and got.get("fork-check") == "success":
            raise Refused(f"no check run comes for {sha[:12]}, and its diff from the last commit whose check passed "
                          "isn't only the paths that check skips", outcome="held", kind="gate", gate="main-checks")
        return got

    key = f"main:{sha}"
    result, got = wait_checks(sha, names, first_wait(p, key), now=now, sleep=sleep, read=read)
    if result == "wait":
        return "wait", got
    if result != "pass":
        raise Refused(f"main's checks on {sha[:12]} " + {
            "unread": "can't be read", "failed": f"didn't pass ({checks_words(got)})",
            "timeout": f"didn't end within {CHECKS_WAIT_S // 60} minutes ({checks_words(got)})"}[result],
            outcome="held", kind="gate", gate="main-checks")
    done_waiting(p, key)
    with state.locked(p) as st:
        state.record_checks(st, sha)
    return "pass", got


def last_check_passed(repo, sha, known_passed=()):
    ok, out, _ = git(repo, "rev-list", "--first-parent", f"--max-count={WALK}", f"{sha}^")
    for c in list(known_passed) + (out.splitlines() if ok else []):
        runs = check_runs(c)
        if runs is not None and runs_state(runs, ("check",), skip=no_verdict("check"))["check"] == "success":
            return c
    return None


# --- the reviewer's inputs ---

def sync_merge(repo, main, head, release_sha):
    """The sync's merge commit: on the head's first-parent line since main, the merge that brought the release in."""
    ok, out, _ = git(repo, "rev-list", "--first-parent", "--merges", "--parents", f"{main}..{head}")
    for line in out.splitlines() if ok else []:
        c, *parents = line.split()
        if release_sha in parents[1:]:
            return c
    return None


def pushed_head(repo, branch):
    ok, out, _ = git(repo, "ls-remote", "origin", f"refs/heads/{branch}", timeout=120)
    sha = out.split("\t")[0] if ok and out else None
    return sha if sha and state.SHA.match(sha) else None


def review_inputs(p, run, folder, repo):
    with state.locked(p) as st:
        state.owns_lease(st, run, folder)
        rel, main, old, r = st.get("release"), st.get("main"), st.get("in_main"), st.get("run") or {}
        if r.get("key") != run or r.get("path") != "take" or not (rel and main and old):
            raise Refused("this run isn't taking a release (select first)", outcome="stop")
        if st.get("phase") not in ("selected", "branch-pushed"):
            raise Refused(f"the phase is {st.get('phase')}: the reviewer's inputs come before the trial", outcome="stop")
    ok, ver, _ = git(repo, "version")
    m = re.search(r"(\d+)\.(\d+)", ver or "")
    if not m or (int(m.group(1)), int(m.group(2))) < (2, 36):
        raise Refused("git 2.36 or later is needed for the conflict resolutions (--remerge-diff)", outcome="stop")
    branch = f"sync/{rel['tag']}"
    head = pushed_head(repo, branch)
    if not head:
        raise Refused(f"{branch} isn't on origin: push it first", outcome="stop")
    if rev(repo, "HEAD") != head:
        raise Refused(f"this worktree's HEAD isn't {branch}'s pushed head {head[:12]}: the rounds are recorded on the "
                      "run's own branch, which holds the same commits", outcome="stop")
    if not is_ancestor(repo, rel["sha"], head):
        raise Refused(f"{rel['sha']} is not an ancestor of {head}", outcome="held", kind="gate", gate="ancestry")
    merge = sync_merge(repo, main, head, rel["sha"])
    if not merge:
        raise Refused(f"no merge of {rel['sha'][:12]} on {branch} since {main[:12]}", outcome="stop")
    ok, gitdir, _ = git(repo, "rev-parse", "--absolute-git-dir")
    out = os.path.join(gitdir, REVIEW_DIR)
    os.makedirs(out, exist_ok=True)
    files = {
        "footprint": ("footprint.diff", [["diff", "--no-color", f"{rel['sha']}..{head}"]]),
        "patches": ("patches.range-diff", [["range-diff", "--no-color", f"{old['sha']}..{main}",
                                            f"{rel['sha']}..{head}"]]),
        "resolutions": ("resolutions.diff", [["show", "--no-color", "--remerge-diff", merge],
                                             ["log", "-p", "--no-color", f"{merge}..{head}"]]),
    }
    written = {}
    for what, (name, cmds) in files.items():
        path = os.path.join(out, name)
        parts = []
        for i, cmd in enumerate(cmds):
            part = path + (f".{i}" if len(cmds) > 1 else "")
            ok, err = release.git_to(repo, part, *cmd)
            if not ok:
                raise Refused(f"git {cmd[0]} failed for the {what} file", outcome="stop")
            parts.append(part)
        if len(parts) > 1:
            with open(path, "w", encoding="utf-8") as f:
                for part in parts:
                    with open(part, encoding="utf-8") as g:
                        f.write(g.read())
                    os.unlink(part)
        written[what] = p.show(path)
    with state.locked(p) as st:
        state.owns_lease(st, run, folder)
        if st.get("phase") not in ("selected", "branch-pushed"):
            raise Refused(f"the phase moved to {st.get('phase')} meanwhile", outcome="stop")
        # a fix round's new head replaces the old one: the trial and the checks are read for this head
        # and the run whose review rounds cover this head: a run that takes the lease over later reads them there
        st["sync"] = {"branch": branch, "head": head, "merge": merge, "run": run, "folder": folder,
                      "at": state.stamp()}
        state.set_phase(st, "branch-pushed")
    return {"branch": branch, "head": head, "merge": merge, "release": rel, "old_release": old, "old_main": main,
            "files": written}


# --- the one merge route ---

def review_round(run, folder):
    """The run's last recorded review round, from `shepherdr-task show --json`: {"head", "text"}, or {}."""
    try:
        r = subprocess.run([names.task(), "show", run, "--folder", folder, "--json"], capture_output=True, text=True,
                           timeout=60)
        v = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        v = None
    if not isinstance(v, dict):
        raise Refused(f"run {run} can't be read with shepherdr-task show", outcome="stop")
    return (v.get("review_rounds") or {}).get("last") or {}


TASKS_BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "mods", "tasks",
                         "bin")


def review_log():
    """Herdr's own reader of a reviewer's answer (shepherdr_task/review_log.py), from this checkout's task CLI."""
    import importlib
    if TASKS_BIN not in sys.path:
        sys.path.insert(0, TASKS_BIN)
    return importlib.import_module(names.package(TASKS_BIN) + ".review_log")


def review_words(text):
    """(verdict, risk) of a recorded round by Herdr's rules: verdict "must_fix", "clear" or None (no verdict line last:
    a round recorded with --report); risk "yes[: why]", "no", or "no risk line" (none just above the verdict)."""
    rl = review_log()
    verdict, r = rl.verdict(text), rl.risk(text)
    if r is None:
        return verdict, "no risk line"
    return verdict, ("yes" + (f": {r['why']}" if r.get("why") else "")) if r.get("risky") else "no"


def held(why, gate):
    return Refused(why, outcome="held", kind="gate", gate=gate)


def pr_gate(v, branch, head):
    if v.get("state") != "OPEN":
        raise held(f"pull request #{v.get('number')} is {str(v.get('state') or 'not open').lower()}", "pr")
    if v.get("isDraft"):
        raise held(f"pull request #{v.get('number')} is a draft", "pr")
    if v.get("baseRefName") != "main":
        raise held(f"pull request #{v.get('number')} goes into {v.get('baseRefName')}, not main", "pr")
    if v.get("headRefName") != branch or v.get("isCrossRepository"):
        raise held(f"pull request #{v.get('number')} isn't from {branch} in {state.REPO}", "pr")
    if v.get("headRefOid") != head:
        raise held(f"pull request #{v.get('number')}'s head is {str(v.get('headRefOid'))[:12]}, not the reviewed "
                   f"{head[:12]}", "pr")


def merge(p, run, folder, repo, pr, now=time.time, sleep=time.sleep):
    """`merge <pr>`: the gates, the merge, its verification and main's checks on the merge commit. Called again after
    a "wait" (checks still running) or a run that died mid-way, it picks up where the state says."""
    with state.locked(p) as st:
        state.owns_lease(st, run, folder)
        phase, sync, rel = st.get("phase"), dict(st.get("sync") or {}), st.get("release")
        r = st.get("run") or {}
        if r.get("key") != run or r.get("path") != "take" or not (sync.get("head") and rel):
            raise Refused("this run has no sync branch to merge (select, then review-inputs)", outcome="stop")
        if phase not in ("tried", "merged"):
            raise Refused(f"the phase is {phase}: a sync PR merges after its trial passed", outcome="stop")
        if sync.get("pr") not in (None, pr):
            raise Refused(f"this run's sync PR is #{sync['pr']}, not #{pr}", outcome="stop")
    head, branch = sync["head"], sync["branch"]
    if phase == "tried":
        v = pr_view(pr)
        if v.get("state") == "MERGED" and sync.get("main_before") and v.get("headRefOid") == head:
            pass        # merged by this route in a call that died before it was recorded: verified below
        else:
            reviewer = (sync.get("run") or run, sync.get("folder") or folder)
            waiting = gates(p, reviewer, repo, pr, v, branch, head, rel, now=now, sleep=sleep)
            if waiting:
                return {"merged": False, "wait": waiting}
            # gate 3 again, just before the merge: another merge may have moved main while the checks ran
            before = release.fetch_main(repo)
            if not is_ancestor(repo, before, head):
                raise held(f"{before} is not an ancestor of {head}", "up-to-date")
            with state.locked(p) as st:
                st["sync"] = dict(st.get("sync") or {}, pr=pr, main_before=before)
            sync.update(pr=pr, main_before=before)
            ok, _, _ = gh("pr", "merge", str(pr), "-R", state.REPO, "--merge", "--match-head-commit", head, timeout=300)
            if not ok:
                v = pr_view(pr)
                if v.get("state") != "MERGED":
                    raise held(f"gh pr merge didn't merge pull request #{pr}", "merge")
        mc = verify(p, repo, pr, head, sync["main_before"], rel["sha"])
        with state.locked(p) as st:
            st["candidate"] = mc
            st["release"] = dict(st.get("release") or {}, merged=True)
            st["sync"] = dict(st.get("sync") or {}, merge_commit=mc)
            st["run"] = dict(st.get("run") or {}, merged=True)
            state.set_phase(st, "merged")
    else:
        mc = sync.get("merge_commit")
        if not mc:
            raise Refused("the phase is merged but no merge commit is recorded", outcome="stop")
    result, got = main_checks(p, repo, mc, sync.get("main_before"), known_passed=(head,), now=now, sleep=sleep)
    with state.locked(p) as st:
        risk = (st.get("sync") or {}).get("risk")
    out = {"merged": True, "candidate": mc, "checks": got, **({"risk": risk} if risk else {})}
    if result == "wait":
        out["wait"] = f"main's checks on {mc[:12]} are still running ({checks_words(got)}): call merge again"
    return out


def gates(p, reviewer, repo, pr, v, branch, head, rel, now=time.time, sleep=time.sleep):
    """Gates 1 to 6 of the merge route: None when they all pass, a line when the head's checks still run (call
    again), else a Refused hold naming the gate. `reviewer` is the (run, folder) whose rounds cover the head."""
    pr_gate(v, branch, head)                                                    # 1
    round_ = review_round(*reviewer)                                            # 2
    last = round_.get("head")
    if last != head:
        raise held(f"the last review round is on {str(last)[:12] if last else 'no commit'}, not the head {head[:12]}",
                   "review")
    verdict, risk = review_words(round_.get("text"))
    if verdict == "must_fix":
        raise held(f"the last review round on {head[:12]} ends in must fix", "review")
    if verdict != "clear":
        # only a clear verdict line, last in the round, merges: a round with none holds like must fix (the review of
        # #733). A worker's --report keeps its lines (#739), so its verdict and risk lines read as written; one
        # recorded before, flattened to one line, still has none
        raise held(f"the last review round on {head[:12]} has no clear verdict (Verdict: nothing to fix)", "review")
    main = release.fetch_main(repo)                                             # 3
    if not is_ancestor(repo, main, head):
        raise held(f"{main} is not an ancestor of {head}", "up-to-date")
    if not is_ancestor(repo, rel["sha"], head):                                 # 4
        raise held(f"{rel['sha']} is not an ancestor of {head}", "ancestry")
    key = f"pr:{head}"                                                          # 5
    result, got = wait_checks(head, CHECKS, first_wait(p, key), now=now, sleep=sleep)
    if result == "wait":
        return f"the head's checks are still running ({checks_words(got)}): call merge again"
    if result != "pass":
        raise held(f"the head's checks " + {"unread": "can't be read", "failed": f"didn't pass ({checks_words(got)})",
                                           "timeout": f"didn't end within {CHECKS_WAIT_S // 60} minutes "
                                                      f"({checks_words(got)})"}[result], "checks")
    done_waiting(p, key)
    with state.locked(p) as st:                                                 # 6
        if not state.trial_passed(st, head):
            raise held(f"no trial pass is recorded for {head[:12]}", "trial")
        # the reviewer's risk line, for the run's summary: AGENTS.md merges a sync once its checks pass, risky or not
        st["sync"] = dict(st.get("sync") or {}, risk=risk)
    return None


def verify(p, repo, pr, head, before, release_sha):
    """After the merge: the PR's merge commit is on origin/main, its parents are the old tip and the head, its tree
    is the head's, and the release is its ancestor. Facts only."""
    v = pr_view(pr)
    mc = (v.get("mergeCommit") or {}).get("oid")
    if v.get("state") != "MERGED" or not mc:
        raise held(f"pull request #{pr} isn't merged", "verify")
    main = release.fetch_main(repo)
    if not is_ancestor(repo, mc, main):
        raise held(f"{mc} is not an ancestor of {main}", "verify")
    ok, out, _ = git(repo, "rev-list", "--parents", "-n", "1", mc)
    parents = out.split()[1:] if ok else []
    if parents != [before, head]:
        raise held(f"{mc}'s parents are {' '.join(x[:12] for x in parents) or 'unread'}, not {before[:12]} and "
                   f"{head[:12]}", "verify")
    if release.tree(repo, mc) != release.tree(repo, head):
        raise held(f"{mc}'s tree isn't {head}'s", "verify")
    if not is_ancestor(repo, release_sha, mc):
        raise held(f"{release_sha} is not an ancestor of {mc}", "verify")
    return mc


# --- finishing the run ---

def branch_problem(repo, start):
    """Why `ready --nothing` / `--told` would refuse this worktree, or None: a merge in progress, uncommitted
    changes, or commits origin/main (as fetched here) doesn't hold."""
    if git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD")[0]:
        raise Refused("a merge is in progress: git merge --abort, then reset to the run's start", outcome="stop")
    ok, out, _ = git(repo, "status", "--porcelain", "--untracked-files=no")
    if not ok or out:
        raise Refused("the worktree has uncommitted changes", outcome="stop")
    head = rev(repo, "HEAD")
    if not (head and (head == start or is_ancestor(repo, head, "refs/remotes/origin/main"))):
        raise Refused(f"the run's branch has commits origin/main doesn't hold: reset it to the run's start "
                      f"({(start or 'unknown')[:12]})", outcome="stop")


def ready_cmd(run, folder, told=None):
    base = [names.task(), "ready", run, "--folder", folder]
    return shlex.join(base + (["--told", told] if told is not None else ["--nothing"]))


def held_words(rec):
    rel = (rec.get("release") or {}).get("tag") or "the release"
    blocker = str(rec.get("blocker") or "")
    line = " ".join(str(rec.get("line") or "").split())
    if blocker.startswith(state.MAIN_BLOCKER):
        # a hold of Installing our own merges: main's tip waits, not a release
        what = f"our merged work ({str(rec.get('head') or '')[:12]})"
        if rec.get("kind") == "permission":
            return f"Held: {what} is ready to install."
        return f"Held: {what} waits on the {blocker[len(state.MAIN_BLOCKER):]} gate" + (f": {line}" if line else ".")
    if rec.get("kind") == "permission":
        return f"{rel.lstrip('v')} is ready to install"
    by = f"patch #{blocker}" if blocker.isdigit() else f"the {blocker} gate"
    return f"Held: {rel} waits on {by}" + (f": {line}" if line else ".")


WENT = ("take", "install-main", "install-merged", "promote", "back")   # paths whose phase select, settle, promote
                                                                         # or back set: the run acted
SYNCED = ("take", "install-main")                      # a release sync's paths (the issue cursor moves on theirs)


def rolled_back_words(q, candidate, base, channel=None, first=False, titles=None):
    """A rollback in the person's words. A channel's name the merged tasks (titles, as its rollback recorded them),
    never a commit, and what the person still has."""
    step = q.get("step") or "health"
    if channel and first:       # no release was ever healthy, as its rollback recorded it: nothing to be back on
        return channel_mod.first_failed_words(channel, titles, step)
    if channel:
        return channel_mod.rolled_back_words(channel, titles, step)
    titles = titles or {}       # a Stable rollback records them since layer 4a; an older one names the commit
    what = f"“{titles['from']}”" if titles.get("from") else str(q.get("sha") or candidate or "")[:12]
    back = f"“{titles['back']}”" if titles.get("back") else base.get("version") or "the last healthy install"
    return f"Rolled back: the install of {what} failed at {step}; back on {back}."


def earlier_round(snap, rnd, channel=None):
    """(outcome, words, path) of a round this run finished before it settled again (Installing our own merges)."""
    phase, held_by, path = rnd.get("phase"), rnd.get("held") or {}, rnd.get("path")
    if phase == "healthy":
        return "installed", None, path
    if phase == "rolled-back":
        return "rolled-back", rolled_back_words(rnd.get("quarantined") or {}, rnd.get("candidate"),
                                                rnd.get("baseline") or {}, channel, rnd.get("first"),
                                                rnd.get("titles")), path
    if phase == "held" and held_by.get("new"):
        # only a hold still recorded: a later healthy install that carries its release cleared it (passed), so it is
        # over and telling it would be stale
        rec = state.held_record(snap, held_by.get("blocker"))
        if rec:
            return "held", held_words(rec), path
    return "nothing", None, path


EARLIER_ROLLBACK = "An earlier try rolled back; the next install is healthy."


def told_words(rounds, says):
    """(outcome, --told words) of a run's rounds [(outcome, words, path)], oldest first. The last words follow what is
    installed now: a rollback before the run's last healthy install is over, so it is said at most once as
    EARLIER_ROLLBACK, after what's new, never as "Rolled back: … back on <the old version>". A rollback after that
    install still says where the run is back on, last. A hold still standing, from any round, goes before what's
    new: the install it didn't stop is what serves now."""
    kinds = [o for o, _, _ in rounds]
    last_install = max((i for i, o in enumerate(kinds) if o == "installed"), default=-1)
    over = [i for i, o in enumerate(kinds) if o == "rolled-back" and i < last_install]
    after = [w for i, (_, w, _) in enumerate(rounds) if w and i > last_install]
    if last_install >= 0:
        if not says:
            raise Refused("an install ends --told with what's new: finish --says \"<what's new>\"", outcome="stop")
        held = [w for o, w, _ in rounds if w and o == "held"]
        since = [w for i, (o, w, _) in enumerate(rounds) if w and o == "rolled-back" and i > last_install]
        note = [EARLIER_ROLLBACK] if over and not since else []
        return "installed", " ".join(held + [says] + since + note)
    if "rolled-back" in kinds:
        return "rolled-back", " ".join(after + ([says] if says else []))
    if "held" in kinds:
        return "held", " ".join(after)
    return "nothing", None


def finish(p, run, folder, repo, says=None, cfg_hostname=None, wait_ci=False):
    """The exact completion command for the run's outcome (Completion commands), after checking the branch is in
    a state it accepts. Lets go of the lease when the phase is final, unless merges are pending: then the run settles
    again first (Installing our own merges). A run that went more than once tells every round in one --told."""
    with state.locked(p) as st:
        lease = st.get("lease") or {}
        mine = (lease.get("run"), lease.get("folder")) == (run, folder)
        r = st.get("run") if (st.get("run") or {}).get("key") == run else None
        phase = st.get("phase")
        snap = json.loads(json.dumps(st))
    if not mine:
        # another run owns the lease (preflight ended this one --nothing), or none does
        branch_problem(repo, None)
        return {"outcome": "nothing", "before": [], "command": ready_cmd(run, folder)}
    # a channel's first rollback held on a failed release it can't see stopped (channel.first_rollback): its own words
    held = snap.get("unresolved") if phase in ("installed", "rolling-back") else None
    if phase in ("installing", "rolling-back", "broken") or held:
        # unknown: the lease and the phase stay, so the next run resumes (or, broken, waits for the person)
        what = "Rollback failed" if phase == "broken" else "Rollback held" if held else "Update outcome unknown"
        if phase == "broken" and (snap.get("install") or {}).get("broken") == "hooks":
            what = "An agent's hook file changed during the install"
        rel = ((snap.get("release") or {}).get("tag")) or "the candidate"
        # #739 review: why it broke, when the update's own outcome said it (fixed words, install.broken's `why`)
        why = (snap.get("rollback") or {}).get("why") if phase == "broken" else None
        title = ((snap.get("rollback") or {}).get("titles") or {}).get("from") if phase == "broken" else None
        named = f"“{title}”" if title else f"{rel} ({(snap.get('candidate') or '')[:12]})"     # the task, not its commit
        told = (f"{held}." if held else f"{what}: {named}" + (f"; {why}" if why else "")) + " Nothing installs until it is looked at."
        # the same checks as every --told: a merged branch fetched, the worktree in a state the command accepts
        if (r or {}).get("merged"):
            fetch_for_finish(repo)
        branch_problem(repo, (r or {}).get("start"))
        found = public.problems(told, cfg_hostname)
        if found:
            raise Refused(f"the --told words carry {public.words(found)}", outcome="stop")
        return {"outcome": "unknown", "told": told, "keeps_lease": True,
                "before": [shlex.join([names.task(), "alert", what, "--body", told])],
                "command": ready_cmd(run, folder, told)}
    if phase == "installed":
        raise Refused("the phase is installed: run health first", outcome="stop")
    r = r or {}
    path, held_by = r.get("path"), r.get("held")
    went = path in WENT          # select or settle set this run's phase; anything after it is this run's
    if phase == "held" and held_by:
        rec = state.held_record(snap, held_by.get("blocker"))
        if not rec:
            raise Refused("the phase is held but this run's held record is gone", outcome="stop")
        if rec.get("kind") == "draft" and pushed_head(repo, rec.get("branch")) != rec.get("head"):
            raise Refused(f"the draft {rec.get('branch')} isn't pushed at {str(rec.get('head'))[:12]}", outcome="stop")
        # the person hears of a held record once: the run that first holds it
        now = ("held", held_words(rec)) if held_by.get("new") else ("nothing", None)
    elif went and phase == "healthy":
        now = ("installed", None)
    elif went and phase == "rolled-back" and path == "back":
        from . import promote
        now = ("rolled-back", promote.back_words(snap))
    elif went and phase == "rolled-back":
        now = ("rolled-back", rolled_back_words((snap.get("quarantine") or [{}])[-1], snap.get("candidate"),
                                                snap.get("baseline") or {}, p.channel,
                                                (snap.get("rollback") or {}).get("first"),
                                                (snap.get("rollback") or {}).get("titles")))
    elif not went:
        now = ("nothing", None)
    else:
        raise Refused(f"the run took the {path} path and hasn't ended (phase {phase or 'none'})", outcome="stop")
    rounds = [earlier_round(snap, x, p.channel) for x in r.get("rounds") or []] + [(*now, path)]
    says = " ".join(says.split()) if says else None
    outcome, told = told_words(rounds, says)
    if r.get("merged") and outcome != "nothing":
        fetch_for_finish(repo)
    branch_problem(repo, r.get("start"))
    # CI on main after installs of our merges: a red or missing result already read and not told yet goes in these
    # words. Nothing is read from GitHub here: that is `ci`'s, with the lease let go, so a pending merge never waits
    from . import merged
    with state.locked(p) as st:
        ci_said = merged.ci_untold(st, mark=False)
    base, base_outcome = told, outcome
    told, outcome = merged.with_ci_words(base, base_outcome, [w for _, w in ci_said])
    if told is not None:
        found = public.problems(told, cfg_hostname)
        if found:
            raise Refused(f"the --told words carry {public.words(found)}", outcome="stop")
    with state.locked(p) as st:
        pending = st.get("pending")
        if pending and (st.get("lease") or {}).get("run") == run and not state.resume_point(st):
            # read under the same lock that lets go of the lease: a merge recorded meanwhile is never stranded
            raise Refused("merges came in while this run owned the lease: settle again and install them first",
                          outcome="again", pending=list(pending.get("titles") or []))
        if st.get("lease") and not state.resume_point(st):
            state.release_lease(st, run, folder)
        # told once per commit: another run's `ci` may have told one meanwhile (the words are a subset of the checked)
        kept = merged.still_untold(st, ci_said)
        merged.mark_told(st, [sha for sha, _ in kept])
        unread = merged.ci_unresolved(st)
        waits = [sha for sha in merged.run_installs(st, run) if sha in unread] if wait_ci else []
        failed = any(w for _, w in kept)
        # the recovery point's sentence is made when the words are final: `ci`'s, when it reads CI after this
        told, outcome = merged.with_ci_words(base, base_outcome, [w for _, w in kept],
                                             back=None if unread else merged.back_line(st.get("recovery"), failed))
        if unread and wait_ci:
            # installs of ours whose CI hasn't answered: `ci` reads it with the lease let go, waits for this run's
            # own, then gives the completion command with what it found. dmalis/shepherdr#230: only when asked
            # (--wait-ci); by default the run ends now, a later run's settle or select reads CI once, and
            # Shepherdr's main-red notice tells a red main
            st.setdefault("reports", {})[run] = {"folder": folder, "outcome": outcome, "told": told, "ci": waits,
                                                 "ci_said": failed, "at": state.stamp()}
        if (st.get("run") or {}).get("key") == run:
            st["run"] = dict(st["run"], finished=outcome)
            # the person's upstream issues are reported by a release sync's install words: the cursor moves to that
            # sync's start (its select) only then, so a run that told nothing never skips a reply (Patch inventory)
            synced_at = st["run"].get("synced_at") or (st["run"].get("at") if path in SYNCED else None)
            if outcome == "installed" and synced_at and any(o == "installed" and pth in SYNCED
                                                            for o, _, pth in rounds):
                st["issue_cursor"] = synced_at
    if unread and wait_ci:
        return {"outcome": outcome, "before": [], "next": "ci", "ci": waits, **({"told": told} if told else {})}
    return {"outcome": outcome, "before": [], "command": ready_cmd(run, folder, told),
            **({"told": told} if told else {})}


def fetch_for_finish(repo):
    """`git fetch origin main` in the run's worktree: its merged commits are then in origin/main, so `--told` takes
    the run as unchanged, the same way in every history (local main stale or not, own work recorded or not)."""
    ok, _, _ = git(repo, "fetch", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main", timeout=600)
    if not ok:
        raise Refused("origin's main can't be fetched", outcome="stop")
