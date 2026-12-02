"""A channel's install, for install.py's steps (dmalis/shepherdr#848; docs/specs/channels.md, "How Insiders installs
every merge"). `tools/pipeline --channel insiders` (and install-merged, install-check) run the same steps, phases,
lease, quarantine and tags as Stable's install, on the channel's own state (state.Paths(channel=…)). What differs is
here, each piece called from the one place in install.py that does Stable's:

- **Where:** the candidate checkout is `<root>/source` (a clone of the fork, made by the first install), the install
  record `<root>/installed.json` and the install is whatever `<root>/current` names. Stable's install folder,
  checkout, record and unit are never read or written.
- **The ask:** the candidate's own runner, `python3 <source>/mods/tasks/bin/shepherdr-task update-shepherdr <run>
  --channel <name> --source <source>` from the run's terminal (channel_run.py): `--check` before anything moves,
  `--no-wait` to start, `--status` to read how it went.
- **The checks before it:** the permission (the runner's own check) and the quarantine. Stable's others guard
  Stable's install folder and its agents' files, which a channel's install never touches.
- **Health:** the runner's outcome, `current` naming the candidate's release marked healthy (the installer's own
  activation: its service answered as the channel on its port), and the channel's `shepherdr doctor`.
- **Rollback:** the installer already points `current` back at the last healthy release when activation fails; the
  step checks out the baseline and asks again, which re-points a release already whole. A first install has no
  baseline: rollback quarantines the candidate and leaves the channel as its installer left it."""
import os
import shutil
import sys
import tempfile

from . import state
from .state import Refused

RUNNER = os.path.join("mods", "tasks", "bin", "shepherdr-task")
STABLE_TAG = "ours"         # Stable's install tags: ours-<version>-<n>


def reports_to_stable(channel):
    """Whether a run that installs this channel also does the steps that report to Stable: the "Live since" comments,
    Triage's closes and the device checks (`sync issues`), what the Feedback page learns this machine carries
    (`found installed`) and the sweep that hands each new Feedback post to Stable's Assistant (`found`). Never a
    channel's: those say what Stable has, and Stable's issues close only once Stable receives the fix
    (docs/specs/channels.md, "Insiders reports nothing to Stable")."""
    return not channel


def tag_prefix(channel):
    """The install tags' prefix: Stable's `ours`, a channel's own name (`insiders-<version>-<n>`), so a channel never
    takes a number from Stable's sequence and a Stable tag never names a channel's install."""
    return channel or STABLE_TAG
RECORD = "installed.json"   # channel_install.RECORD
HEALTHY = ".healthy"        # channel_install's marks of a release
COMPLETE = ".complete"


def places(p):
    """(the install's folder, its record, the candidate checkout) for the channel's root."""
    return os.path.join(p.croot, "current"), os.path.join(p.croot, RECORD), os.path.join(p.croot, "source")


def env(s, base=None):
    """The runner's and doctor's environment: the channel's root named, the guard and Stable's root variable gone."""
    e = dict(os.environ if base is None else base)
    e["SHEPHERDR_ROOT"] = s.p.croot
    return e


def current_id(s):
    try:
        return os.path.basename(os.readlink(os.path.join(s.p.croot, "current")).rstrip("/"))
    except OSError:
        return None


def release_of(sha):
    return (sha or "")[:12]   # channel_install.release_id of a clean checkout


def marked(s, rid, mark):
    return bool(rid) and os.path.isfile(os.path.join(s.p.croot, "releases", rid, mark))


def read_baseline(s):
    """What the channel runs: the commit of the healthy release `current` names (its record's), or the first install
    (sha None) while no release is healthy. Never a hold: the channel's own record is the truth."""
    from .install import git, record, version_at
    rec = record(s) or {}
    rid = rec.get("healthy")
    if not rid or not marked(s, rid, HEALTHY):
        return {"sha": None, "first": True, "channel": s.p.channel}
    ok, sha, _ = git(s.folder, "rev-parse", "--verify", f"{rid}^{{commit}}") if os.path.isdir(s.folder) else (False, "", "")
    sha = sha.strip() if ok else None
    return {"sha": sha, "release": rid, "version": version_at(s.folder, sha) if sha else None,
            "channel": s.p.channel, "at": rec.get("at")}


def before_checks(s, st, repo, sha, run_key, folder, env_=None, ours=False):
    """The channel's checks before anything moves: the quarantine, then (live) the runner says this run may ask."""
    q = state.quarantined(st, sha)
    if not q and ours:
        from . import merged
        q = merged.quarantined_like(st, repo, sha)
    if q:
        like = f" ships the same files as {q['like'][:12]}, which" if q.get("like") else ""
        raise Refused(f"{sha[:12]}{like} is quarantined (it failed at {q.get('step')})", outcome="held",
                      kind="install", gate="quarantine")
    if s.live or os.environ.get("FORK_SYNC_CHANNEL_RUNNER"):
        why = may_ask(s, run_key, folder, repo, sha)
        if why:
            raise Refused(why, outcome="held", kind="permission", gate="permission")
    return {"record": None}


def resume_checks(s, ins, repo, run_key, folder):
    """A run that died before its ask resumes on the channel's own checks: its checkout clean, and (live) the
    candidate's runner still lets this run ask. None, or why not. Stable's updater, hook files and folder aren't
    the channel's."""
    from .install import fetch_candidate, folder_head
    if os.path.isdir(s.folder) and not folder_head(s)[2]:
        return f"the channel's checkout {s.folder} has changes"
    if s.live or os.environ.get("FORK_SYNC_CHANNEL_RUNNER"):
        why = may_ask(s, run_key, folder, repo, ins.get("sha"))
        if why:
            return why
    try:
        fetch_candidate(s, ins.get("sha"))   # the run may have died before its fetch: it moves nothing, so again
    except Refused as e:
        return e.why
    return None


def runner(s, code=None):
    """The runner's argv start: the checkout's own (the candidate's while it is checked out there); a test names
    another in FORK_SYNC_CHANNEL_RUNNER."""
    fake = os.environ.get("FORK_SYNC_CHANNEL_RUNNER")
    return [sys.executable, fake or os.path.join(code or s.folder, RUNNER)]


def call(s, run_key, folder, *more, code=None, timeout=120):
    """The runner's update-shepherdr, from `code` (default the channel's checkout), which is also the source it
    checks: the first --check runs before <root>/source exists, so it names the candidate's worktree."""
    from .install import run
    argv = runner(s, code) + ["update-shepherdr", run_key, "--channel", s.p.channel, "--source", code or s.folder,
                              "--folder", folder, *more, "--json"]
    return run(argv, env=env(s), timeout=timeout)


def may_ask(s, run_key, folder, repo, sha):
    """None, or why the candidate's runner refuses this run (its terminal, an allowed schedule, still open). Asked of
    the candidate's code read from the run's worktree, before the checkout moves."""
    from .install import git, json_line
    tmp = tempfile.mkdtemp(prefix="fork-sync-runner-")
    try:
        ok, _, _ = git(repo, "worktree", "add", "--detach", "--quiet", tmp, sha)
        if not ok:
            return f"the candidate {sha[:12]}'s runner can't be read"
        code, out, err = call(s, run_key, folder, "--check", code=tmp, timeout=60)
    finally:
        git(repo, "worktree", "remove", "--force", tmp)
        shutil.rmtree(tmp, ignore_errors=True)
    if code == 0:
        return None
    last = (err or "").strip().splitlines()
    return (json_line(out) or {}).get("error") or (last[-1] if last else f"the runner refused run {run_key}")


def ensure_source(s):
    """<root>/source: a clone of the fork the first time (its remote `fork`), as the install folder is for Stable."""
    if os.path.isdir(os.path.join(s.folder, ".git")):
        return
    from .install import run
    os.makedirs(os.path.dirname(s.folder), exist_ok=True)
    code, _, _ = run(["git", "clone", "--quiet", "--origin", "fork",
                      f"https://github.com/{state.REPO}.git", s.folder], timeout=900)
    if code != 0:
        raise Refused(f"the channel's checkout can't be cloned from {state.REPO}", outcome="held", kind="install",
                      gate="folder")


def ask_update(s, run_key, folder):
    call(s, run_key, folder, "--no-wait")


def update_status(s, task, folder):
    from .install import json_line
    code, out, _ = call(s, task, folder, "--status", timeout=60)
    v = json_line(out) if code == 0 else None
    return v if isinstance(v, dict) else None


def health_lines(s, sha, update, candidate=True):
    """[(line, ok, why)]: the runner's outcome (on the candidate), current naming the commit's release marked healthy
    by its activation, then doctor; it stops at the first that fails."""
    out = []

    def line(name, why):
        out.append((name, why is None, why))
        return why is None

    if candidate and not line("update", None if (update or {}).get("state") == "ok" else
                              f"the runner said {(update or {}).get('state') or 'nothing'}"):
        return out
    rid, cur = release_of(sha), current_id(s)
    why = None
    if cur != rid:
        why = f"current names {cur or 'no release'}, not {rid}"
    elif not marked(s, rid, COMPLETE):
        why = f"the release {rid} isn't whole"
    elif not marked(s, rid, HEALTHY):
        why = f"the release {rid} never passed its activation (its service on the channel's port)"
    if not line("release", why):
        return out
    line("doctor", doctor(s))
    return out


def doctor(s):
    from .install import run
    cli = os.path.join(s.p.croot, "bin", "shepherdr")
    code, _, _ = run([cli, "doctor"], env=env(s), timeout=600)
    return None if code == 0 else "shepherdr doctor didn't pass"


def version(s, sha):
    from .install import version_at
    return version_at(s.folder, sha)


def first_rollback(p, cand, ins):
    """A first install that failed: nothing to go back to. The candidate is quarantined; the channel stays as its
    installer left it (no `current`, or one never marked healthy, which nothing promotes)."""
    with state.locked(p) as st:
        step = (st.get("install") or {}).get("failed") or "health"
        state.quarantine(st, cand, step)
        st["rollback"] = {"sha": None, "from": cand, "at": state.stamp(), "first": True}
        state.set_phase(st, "rolling-back")      # the phases' one way to rolled-back
        state.set_phase(st, "rolled-back")
    return {"outcome": "rolled-back", "baseline": None, "quarantined": cand, "lines": [],
            "report": first_failed_words(p.channel, cand, step) + " It is quarantined; the next merge installs again."}


def first_failed_words(channel_, sha, step):
    """What a failed first install says, here and in the run's completion words (gate.rolled_back_words)."""
    return f"The first {channel_.capitalize()} install of {str(sha or '')[:12]} failed at {step}: there was nothing to go back to."
