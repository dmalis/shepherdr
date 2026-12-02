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
  step checks out the baseline and asks again, which re-points a release already whole. With no baseline recorded,
  it reads the channel's own record again first (healthy_now): the run's installer may have finished an earlier
  release itself, which is then the baseline. Only when no release was ever healthy is there nothing to go back to:
  rollback quarantines the candidate and leaves the channel as its installer left it.
- **The record:** the channel's `installed.json` is the one record of what it runs. A healthy release its own installer
  marked, other than the stored baseline, is taken (adopted, and said) only when a recorded install run of the
  channel activated it and passed doctor on it, and neither the quarantine nor the broken record says it failed
  (passed_by_a_run); else held, saying what was found (held_words), never a guess that it was installed by hand. A
  release that failed or is quarantined is never the baseline, recorded or not (failed_words).
- **A failure unmarks at once:** a release whose update, health or doctor failed, or that is quarantined, loses its
  healthy mark and record at once, whatever happens next (unmark; unmark_quarantined at each baseline), so the
  installer's own way back and its next run's recover never run it again.
- **The words:** the merged tasks' titles, never a commit ("Insiders still runs: <title>")."""
import json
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
    from .install import record
    rec = record(s) or {}
    rid = rec.get("healthy")
    if not rid or not marked(s, rid, HEALTHY):
        return {"sha": None, "first": True, "channel": s.p.channel}
    return seen_release(s, rid, rec)


def seen_release(s, rid, rec):
    """A healthy release as a baseline: its commit (and VERSION) when the channel's checkout has it."""
    from .install import git, version_at
    ok, sha, _ = git(s.folder, "rev-parse", "--verify", f"{rid}^{{commit}}") if os.path.isdir(s.folder) else (False, "", "")
    sha = sha.strip() if ok else None
    return {"sha": sha, "release": rid, "version": version_at(s.folder, sha) if sha else None,
            "channel": s.p.channel, "at": rec.get("at")}


def last_healthy(s, but):
    """The newest release the channel's installer marked whole and healthy, other than `but`, or None: the
    installer's own decision (channel_install's Root.last_healthy, the one its activation points `current` back at),
    asked, never a copy. A release that failed has no mark (unmark), so it is never this one."""
    from .install import tasks_module
    return tasks_module("channel_install").Root(s.p.croot, s.p.home).last_healthy(but=but)


def own_healthy(s, seen):
    """Whether a baseline read_baseline saw is a healthy release the channel's own installer recorded: its record
    names the channel's checkout as its source, and its commit is found there. Such a release is what the channel
    runs, whatever the pipeline recorded before (a first install's empty baseline, or a run whose installer finished
    an earlier release itself: channel_install.recover)."""
    from .install import record, same_path
    return bool(seen.get("sha")) and same_path((record(s) or {}).get("source"), s.folder)


def healthy_now(s, cand):
    """Insiders' own record read again at rollback: the healthy release it names (read_baseline's), when its own
    installer marked one that isn't the candidate. When it names the candidate (it passed its activation, then a
    later check failed), the last healthy release before it, as its activation would go back to. Else None: no
    release other than the candidate was ever healthy, nothing to go back to. The candidate's own failure took it out
    of the record (unmark), so a record naming no healthy release still looks for the one before it."""
    from .install import record, same_path
    rec = record(s) or {}
    if not same_path(rec.get("source"), s.folder):
        return None                 # not a record the channel's own installer wrote from its checkout
    seen = read_baseline(s)
    if seen.get("sha") and seen["sha"] != cand:
        return seen
    rid = last_healthy(s, but=release_of(cand))
    back = seen_release(s, rid, rec) if rid else None
    return back if back and back.get("sha") and back["sha"] != cand else None


def title(s, sha):
    """A commit's merged task title (its subject without the pull request's number), for the person's words; None
    when the channel's checkout doesn't have it."""
    from .merged import subject
    return subject(s.folder, sha) if sha and os.path.isdir(s.folder) else None


def failed_at(st, sha):
    """The step a release failed at, when the quarantine or the broken record names it (both stay after the person
    clears broken), else None."""
    q = state.quarantined(st, sha) if sha else None
    if q:
        return q.get("step") or "an earlier step"
    ins, rb = st.get("install") or {}, st.get("rollback") or {}
    if sha and ins.get("sha") == sha and (ins.get("broken") or rb.get("failed")):
        return ins.get("failed") or rb.get("failed")
    return None


def passed_by_a_run(st, seen):
    """Whether a recorded install run of this channel activated the release read_baseline saw and passed doctor on it
    (the pipeline's installs, or its latest install with health passed), and nothing since says it failed: the only
    release the baseline step takes (the Assistant's audit on #848)."""
    sha, ins = seen.get("sha"), st.get("install") or {}
    ran = sha in [i.get("sha") for i in st.get("installs") or []] or (ins.get("sha") == sha and ins.get("passed"))
    return bool(sha) and ran and not failed_at(st, sha)


def held_words(s, st, seen):
    """Why the baseline step holds a channel, from what was found, never a guess at who installed it: the release it
    runs failed (its record named it healthy anyway), or no recorded run passed doctor on it; None: no healthy
    release is seen and the latest install didn't fail (install.mismatch's words)."""
    ins = st.get("install") or {}
    sha = seen.get("sha") or (None if seen.get("release") else ins.get("sha"))
    step = failed_at(st, sha)
    rid = seen.get("release")
    what = title(s, sha) or (f"the release {rid}" if rid else MERGED)
    if step:
        return (f"{s.p.channel.capitalize()} still runs {what}, which failed at {step} and is quarantined: held until it "
                "is settled, never taken as the baseline")
    if seen.get("sha") or rid:
        return (f"{s.p.channel.capitalize()} runs {what}, which no recorded install run activated and passed doctor, "
                "not the recorded baseline: held until it is settled")
    return None


def unmark(p, sha):
    """A release that failed (its update, health or doctor, or quarantined) stops being healthy at once, whatever
    happens next (dmalis/shepherdr#848): its mark goes, its record stops naming it healthy, and the record's `failed`
    lists it. So the installer's way back (channel_install.Root.way_back) never falls back to it, its next run's
    recover never finishes (starts) it again, and the baseline step never reads it as what the channel runs. A
    channel's only; nothing for Stable."""
    rid = release_of(sha)
    if not p.channel or not rid or not os.path.isdir(os.path.join(p.croot, "releases", rid)):
        return      # no such release (never installed, or pruned): nothing to run or fall back to
    try:
        os.remove(os.path.join(p.croot, "releases", rid, HEALTHY))
    except OSError:
        pass
    path = os.path.join(p.croot, RECORD)
    try:
        with open(path) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return
    if not isinstance(rec, dict):
        return
    was = rec.get("failed") or []
    was = [was] if isinstance(was, str) else was    # #901 wrote one id
    # the ids whose release is still there, this one last: the list ends with the releases themselves
    failed = [x for x in was if x != rid and os.path.isdir(os.path.join(p.croot, "releases", x))] + [rid]
    if rec.get("healthy") != rid and rec.get("failed") == failed:
        return
    rec.update(failed=failed)
    if rec.get("healthy") == rid:
        rec.pop("healthy")
    tmp = path + f".tmp-{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(rec, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def unmark_quarantined(p, st):
    """Every quarantined release unmarked (unmark): the quarantine is the one record of what failed, so a mark it
    missed (a quarantine from before #848's fix, a run that died in between) never outlives it."""
    for q in st.get("quarantine") or []:
        unmark(p, q.get("sha"))


def failed_words(s, st, seen, have):
    """The baseline step's hold when a release the channel runs failed (quarantined, or the broken record names it):
    the one its record names healthy, or the one `current` names, which the first hold's unmark took out of the record
    but which still runs, so every call holds alike (Codex's review). Recorded as the baseline or not, it is never
    taken (held_words' words); None when neither failed. After a failed first install (`have`, the recorded baseline,
    is the empty first one) current names the failed release by design and the next merge installs over it
    (first_rollback): only a record naming a failed release healthy holds then."""
    cur = None if (have or {}).get("first") else current_id(s)
    for b in (seen, seen_release(s, cur, {}) if cur else {}):
        if failed_at(st, b.get("sha")):
            return held_words(s, st, b)
    return None


def off_unhealthy(s):
    """Before a rollback's or recover's update: `current` moved off a release that isn't healthy (the failed
    candidate, whose mark unmark took) onto the installer's own way back (Root.way_back). The update runs the
    baseline's installer, which may be older than #848's fix: its recover, blind to the record's `failed`, would
    finish (start and mark) a release current names that isn't healthy (Codex's review). Only the link moves: the
    update itself stops and starts both."""
    from .install import tasks_module
    ci = tasks_module("channel_install")
    r = ci.Root(s.p.croot, s.p.home)
    cur = r.current_id()
    back = cur and not r.healthy(cur) and r.way_back(cur)[0]
    if back:
        ci.point(r, back)


def adopted_words(s, seen):
    return (f"{s.p.channel.capitalize()}'s own record names a healthy release its installer marked: "
            f"{title(s, seen.get('sha')) or 'its last healthy release'}. Taken as the baseline.")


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


def first_rollback(p, s, cand, ins):
    """A failed install with no release ever healthy (healthy_now found none): nothing to go back to. The candidate is
    quarantined; the channel stays as its installer left it (no `current`, or one never marked healthy, which nothing
    promotes)."""
    from .install import quarantine
    titles = {"from": title(s, cand)}
    with state.locked(p) as st:
        step = (st.get("install") or {}).get("failed") or "health"
        quarantine(p, st, cand, step)
        st["rollback"] = {"sha": None, "from": cand, "at": state.stamp(), "first": True, "titles": titles}
        state.set_phase(st, "rolling-back")      # the phases' one way to rolled-back
        state.set_phase(st, "rolled-back")
    return {"outcome": "rolled-back", "baseline": None, "quarantined": cand, "lines": [],
            "report": first_failed_words(p.channel, titles, step) + " It is quarantined; the next merge installs again."}


MERGED = "the latest merged work"           # a title the checkout can't say
LAST_HEALTHY = "its last healthy release"


def first_failed_words(channel_, titles, step):
    """What a failed install with nothing to go back to says, here and in the run's completion words
    (gate.rolled_back_words): the merged task's title, never a commit."""
    return (f"The first {channel_.capitalize()} install of {(titles or {}).get('from') or MERGED} failed at {step}: "
            "there was nothing to go back to.")


def rolled_back_words(channel_, titles, step):
    """What a channel's rollback to its last healthy release says: the merged tasks' titles, and what the person
    still has ("Insiders still runs: <title>"), never a commit."""
    titles = titles or {}
    return (f"Rolled back: the install of {titles.get('from') or MERGED} failed at {step}. "
            f"{channel_.capitalize()} still runs: {titles.get('back') or LAST_HEALTHY}.")
