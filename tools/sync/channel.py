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
- **Rollback:** the installer already points `current` back at the last release that passed doctor when activation
  fails; the step checks out the baseline and asks again, which re-points a release already whole. With no baseline
  recorded, it asks the installer's own last_healthy (healthy_now): a release only activated, even one the run's
  installer finished itself, is never gone back to (Codex's review of #901). When no release passed doctor there is
  nothing to go back to: rollback quarantines the candidate and leaves the channel as its runner left it, stopped
  when the install itself failed (channel_run.start_safe).
- **The record:** the channel's `installed.json` is the one record of what it runs. A healthy release its own installer
  marked, other than the stored baseline, is taken (adopted, and said) only when a recorded install run of the
  channel activated it and passed doctor on it, and neither the quarantine nor the broken record says it failed
  (passed_by_a_run); else held, saying what was found (held_words), never a guess that it was installed by hand. A
  release that failed or is quarantined is never the baseline, recorded or not (failed_words).
- **Passed and failed, in the record:** a release the pipeline's doctor passed is listed in the record's `passed`
  (passed), the only releases the installer's way back takes. A release whose update, health or doctor failed, or
  that is quarantined, loses its healthy mark and record at once, whatever happens next, and `failed` lists it
  (unmark), so the installer's way back and its next run's recover never run it again. Each baseline step brings the
  record in line with the pipeline's state (settle_record). A first baseline is taken only once doctor passed on
  it (first_words).
- **The words:** the merged tasks' titles, never a commit ("Insiders still runs: <title>")."""
import json
import os
import re
import shutil
import sys
import tempfile

from . import names, public, state
from .health import Check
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
    rec = root(s.p).record()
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


def root(p):
    """The channel's root as its installer reads it (channel_install.Root): its record, releases and marks have one
    owner, asked, never a copy."""
    from .install import tasks_module
    return tasks_module("channel_install").Root(p.croot, p.home)


def last_healthy(s, but):
    """The newest release that is whole, marked healthy and passed doctor (the record's `passed`), other than `but`,
    or None: the installer's own decision (Root.last_healthy, the one its activation points `current` back at). A
    release that failed has no mark (unmark), so it is never this one."""
    return root(s.p).last_healthy(but=but)


def own_healthy(s, seen):
    """Whether a baseline read_baseline saw is a healthy release the channel's own installer recorded: its record
    names the channel's checkout as its source, and its commit is found there. Such a release is what the channel
    runs, whatever the pipeline recorded before (a first install's empty baseline, or a run whose installer finished
    an earlier release itself: channel_install.recover)."""
    from .install import same_path
    return bool(seen.get("sha")) and same_path(root(s.p).record().get("source"), s.folder)


def healthy_now(s, cand):
    """Insiders' own record read again at rollback, with no baseline recorded: the release its installer's way back
    takes (last_healthy: whole, healthy and passed doctor), other than the candidate. Else None: nothing to go back
    to. A release only activated, even one the run's installer finished itself (recover), is never this one (Codex's
    review of #901, the Assistant's call on #848)."""
    from .install import same_path
    rec = root(s.p).record()
    if not same_path(rec.get("source"), s.folder):
        return None                 # not a record the channel's own installer wrote from its checkout
    rid = last_healthy(s, but=release_of(cand))
    back = seen_release(s, rid, rec) if rid else None
    return back if back and back.get("sha") and back["sha"] != cand else None


def title(s, sha):
    """A commit's merged task title (its subject without the pull request's number), for the person's words; None
    when the checkout doesn't have it, or when it isn't public (the words name the commit then, as they always did)."""
    from .merged import name, subject
    said = name(subject(s.folder, sha)) if sha and os.path.isdir(s.folder) else None
    return None if said and public.problems(said) else said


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


def note(p, rid, failed):
    """Insiders' record (installed.json, through its installer's Root.record and Root.save: one owner of its shape and
    its write) told that a release failed, or passed doctor: listed in `failed` or `passed`, out of the other, its
    `healthy` dropped when it failed. Each list keeps only releases still on disk, this one last; #901 wrote `failed`
    as one id. A failed release never passes again (the quarantine is never lifted)."""
    r = root(p)
    if not os.path.isfile(r.record_path):
        return      # no record: nothing installed yet
    rec = r.record()

    def ids(key):
        was = rec.get(key) or []
        return [was] if isinstance(was, str) else was

    def kept(key, add):
        # `passed` keeps the releases still on disk; `failed` keeps every id, a short string: a pruned failed release
        # is never installed again by its id (#846's must-keep 2)
        return [x for x in ids(key) if x != rid and (key == "failed" or os.path.isdir(r.release(x)))] \
            + ([rid] if add else [])
    if not failed and rid in ids("failed"):
        return
    new = dict(rec, failed=kept("failed", failed), passed=kept("passed", not failed))
    if failed and new.get("healthy") == rid:
        new.pop("healthy")
    if new != rec:
        r.save(new)
    for bad in new["failed"]:       # a failed release is marked where the unit's boot condition reads it (#846)
        if os.path.isdir(r.release(bad)):
            open(os.path.join(r.release(bad), ".failed"), "w").close()


def unmark(p, sha):
    """A release that failed (its update, health or doctor, or quarantined) stops being healthy at once, whatever
    happens next (dmalis/shepherdr#848): its mark goes, its record stops naming it healthy or passed, and the record's
    `failed` lists it. So the installer's way back (channel_install.Root.way_back) never falls back to it, its next
    run's recover never finishes (starts) it again, and the baseline step never reads it as what the channel runs. A
    channel's only; nothing for Stable."""
    rid = release_of(sha)
    if not p.channel or not rid or not os.path.isdir(os.path.join(p.croot, "releases", rid)):
        return      # no such release (never installed, or pruned): nothing to run or fall back to
    try:
        os.remove(os.path.join(p.croot, "releases", rid, HEALTHY))
    except OSError:
        pass
    note(p, rid, failed=True)


def passed(p, st, sha):
    """A release the pipeline's doctor passed (its health, a rollback's or a recover's health on it): listed in the
    record's `passed`, so the installer's way back may take it (Root.last_healthy takes only these: the Assistant's
    call on #848). Never one the quarantine or the broken record says failed."""
    rid = release_of(sha)
    if p.channel and rid and os.path.isdir(os.path.join(p.croot, "releases", rid)) and not failed_at(st, sha):
        note(p, rid, failed=False)


def settle_record(p, st):
    """Insiders' record brought in line with the pipeline's state, at each baseline step: every quarantined release
    unmarked (a mark from before #848's fix, or a run that died in between, never outlives it), and every recorded
    install whose doctor passed listed as passed (the installs from before `passed` existed among them)."""
    for q in st.get("quarantine") or []:
        unmark(p, q.get("sha"))
    ins = st.get("install") or {}
    for sha in [i.get("sha") for i in st.get("installs") or []] + ([ins.get("sha")] if ins.get("passed") else []):
        passed(p, st, sha)


def first_words(p, s, seen):
    """A baseline, first or saved (an older pipeline saved one at activation alone), is taken only once doctor passed
    on the release it names (Codex's reviews): one the record lists as passed, or the one `current` names whose doctor
    passes now (then listed). A doctor that ran here and failed fails the release as an install's health does (unmark:
    never run, taken or gone back to again); when `current` names another release (a switch cut short), doctor can't
    be run on it, and the step only holds, recording nothing (Codex's third review). -> None to take it, or why the
    step holds."""
    rid = seen.get("release")
    if not seen.get("sha") or rid in (root(p).record().get("passed") or []):
        return None
    name = f"{s.p.channel.capitalize()}'s record names {title(s, seen['sha']) or f'the release {rid}'}"
    if current_id(s) != rid:
        return (f"{name}, which no install run passed doctor on, while current names another release: held until it "
                "is settled, never taken as the baseline")
    ok = not doctor(s)
    with state.locked(p) as st:
        passed(p, st, seen["sha"]) if ok else unmark(p, seen["sha"])
    return None if ok else (f"{name}, which no install run passed doctor on, and its doctor doesn't pass now: it is "
                            "failed, held until it is settled, never taken as the baseline")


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
    if cur and cur in (root(s.p).record().get("failed") or []):     # its doctor failed at an earlier baseline step
        return (f"{s.p.channel.capitalize()} runs {title(s, seen_release(s, cur, {}).get('sha')) or f'the release {cur}'}"
                ", whose doctor failed: held until it is settled, never taken as the baseline")
    return None


def off_unhealthy(s, task=None, folder=None):
    """Before a rollback's or recover's update: `current` moved off a release that isn't healthy (the failed
    candidate, whose mark unmark took) onto the installer's own way back (Root.way_back). The update runs the
    baseline's installer, which may be older than #848's fix: its recover, blind to the record's `failed`, would
    finish (start and mark) a release current names that isn't healthy (Codex's review). Only the link moves: the
    update itself stops and starts both. -> None, or why nothing may be asked: current names a release that isn't
    healthy and there is no way back, so the older installer would still find it there (Codex's second review).

    `current` moves only after a confirmed stop (#846's must-keep 1): a release the record lists failed is stopped
    first, by the installing runner's --status (stop_failed), never by its own, possibly older, runner (must-keep 5);
    one that can't be seen stopped holds the rollback with the runner's words, current where it was."""
    from .install import tasks_module
    r = root(s.p)
    cur = r.current_id()
    if not cur or r.healthy(cur):
        return None
    if task:
        _, _, still = stop_failed(s, task, folder)
        if still:
            return still
        cur = r.current_id()        # the runner may have moved it back already
        if not cur or r.healthy(cur):
            return None
    back, no = r.way_back(cur)
    if back:
        tasks_module("channel_install").point(r, back)
        return None
    return (f"{s.p.channel.capitalize()} still names {title(s, seen_release(s, cur, {}).get('sha')) or f'the release {cur}'}"
            f", which isn't healthy, and has no release that passed doctor to go back to first{f' ({no})' if no else ''}"
            ": the baseline's installer could start it again, so nothing was asked; held for the person")


def adopted_words(s, seen):
    return (f"{s.p.channel.capitalize()}'s own record names a healthy release its installer marked: "
            f"{title(s, seen.get('sha')) or 'its last healthy release'}. Taken as the baseline.")


def before_checks(s, st, repo, sha, run_key, folder, ours=False):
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


def update_status(s, task, folder, code=None):
    from .install import json_line
    rc, out, _ = call(s, task, folder, "--status", code=code, timeout=60)
    v = json_line(out) if rc == 0 else None
    return v if isinstance(v, dict) else None


def own_code():
    """The checkout this pipeline runs from: its runner is the installing one, with this fix's stop."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def stop_failed(s, task, folder):
    """A release the record lists failed, still at `current`, stopped by the installing runner's --status
    (channel_run.settle_failed: stopped and seen stopped, or moved back to a release that passed doctor). Never the
    failed release's own runner, nor the channel checkout's (a rollback moves it to the baseline): an older runner can
    say it stopped, or start it (the Assistant's check of 0786f21). Asked even with no rollback (Codex's third review).
    -> (stopped: True when it was stopped here, the runner's outcome or None, None or why it may still run)."""
    cur = current_id(s)
    if not cur or cur not in (root(s.p).record().get("failed") or []):
        return False, None, None
    u = update_status(s, task, folder, code=own_code())
    said = [str(w) for w in (u or {}).get("started") or []]
    if current_id(s) != cur or (said and said[0].startswith("nothing started")):
        return current_id(s) == cur, u, None
    who = title(s, seen_release(s, cur, {}).get("sha")) or f"the release {cur}"
    told = re.sub(r"(pins every session's socket) to [^:;]*", r"\1", "; ".join(w.replace(cur, who) for w in said))   # never its value
    if told and (public.problems(told) or re.search(r"[/\\]|\.sock\b", told)):     # a path or socket of any kind: fixed words
        told = "its runner's words can't be shown here"
    return False, u, f"{who} failed and may still run: " + (told or "its runner didn't say it stopped")


def unresolved(p, why):
    """A rollback held, its phase still moving (installed or rolling-back): its words kept in the state until the phase
    moves (state.set_phase) or its ask goes on (install.ask_once), so finish tells them (gate.finish). -> why."""
    with state.locked(p) as st:
        st["unresolved"] = why
    return why


def settle_failed(p, dry_run=False, live=True, env=None, procs=None):
    """The person's only, as allow-stable is (caller.agent_caller): Insiders' `current` names a release the pipeline
    failed (the record's `failed`) and quarantined, with no run and no installer run under way, so every baseline step
    holds on it, and neither rollback nor recover settles it without starting something (the 2026-12-04 incident: the
    rollback's update failed too, nothing was swapped). The service's unit is disabled, so no boot starts what
    `current` moves to (the next install's activation enables it again); then `current` moves, the link alone, onto
    the installer's own way back (whole, marked healthy, listed passed: Root.way_back), once both are seen stopped
    (channel_install.point, #846's must-keep 1); Insiders' record names it healthy and the pipeline takes it as the
    baseline. Nothing is started; the failed release stays failed and the quarantine stays. Its plan is saved before
    anything moves (st["settling"]), so a call cut short is finished by the next. dry_run: says it, changes nothing."""
    from .install import site, tasks_module
    why = tasks_module("caller").agent_caller(env, procs, live)
    if why:
        raise Refused("only the developer can settle a failed release, from a terminal of their own outside Herdr (a "
                      f"plain terminal or ssh): {why}. Nothing was changed.", outcome="stop", kind="permission")
    if not p.channel or not os.path.isfile(p.state) or not os.path.isfile(p.lock):
        raise Refused("only a channel's pipeline state is settled (--channel insiders), and it has none yet: nothing "
                      "was changed", outcome="stop")
    s, r, installer = site(p, live), root(p), tasks_module("channel_install")
    runner, stops = tasks_module("channel_run"), (installer.Refused, tasks_module("layout").RootRefused, OSError)
    with state.locked(p) as st:     # held throughout: no run takes the lease between the checks and the move
        plan = settle_plan(s, r, runner, st)
        out = {"dry_run": dry_run, "from": plan["from"], "to": plan["to"], "baseline": plan["baseline"]}
        if dry_run:
            return dict(out, says=f"would disable the service's unit, move current from {plan['from']} to "
                                  f"{plan['to']} once both are seen stopped, name it healthy and take it as the "
                                  "baseline; nothing would be started")
        try:    # both seen stopped before anything is written (point checks it again before the link moves)
            still = r.real and runner.stop_both(r.root, confirm=True)
        except stops as e:
            still = f"it can't be seen stopped ({e})"
        if still:
            raise Refused(f"{still}: current stays on {r.current_id()}, nothing written or started", outcome="stop")
        if r.real and installer.systemctl("disable", r.ch["unit"]).returncode != 0:
            raise Refused("its unit couldn't be disabled: nothing written or started", outcome="stop")
        st["settling"] = {k: plan[k] for k in ("from", "to")}
        state.save(p, st)       # the plan on disk before the link moves: a call cut short is finished by the next
        try:
            if r.current_id() != plan["to"]:
                installer.point(r, plan["to"])
        except stops as e:
            if r.current_id() == plan["from"]:      # nothing moved: as it was, the unit enabled again
                st.pop("settling", None)
                state.save(p, st)
                r.real and installer.systemctl("enable", r.ch["unit"])
            raise Refused(f"{e}: current stays on {r.current_id()}, nothing started", outcome="stop")
        r.save(dict(r.record(), healthy=plan["to"]))
        st["baseline"] = dict(plan["baseline"], captured=state.stamp(), adopted=True, settled_from=plan["from"])
        st.pop("settling", None)
    return dict(out, says=f"current moved from {plan['from']} to {plan['to']}, named healthy and taken as the "
                          "baseline, its unit disabled; nothing was started: the next install starts and enables it")


def settle_plan(s, r, runner, st):
    """settle_failed's checks: {from, to, baseline}, or refused with nothing written. A saved plan (st["settling"])
    is finished while current names either end of it; else current must be a failed, quarantined release."""
    try:
        with open(runner.outcome_path(r.root)) as f:
            u = json.load(f)
    except FileNotFoundError:
        u = {}
    except (OSError, ValueError):
        u = {"state": "running"}    # an outcome that can't be read may be a run's: never taken as none
    lease, u = (st.get("lease") or {}).get("run"), u if isinstance(u, dict) else {"state": "running"}
    if lease or st.get("phase") is not None or u.get("state") == "running":
        raise Refused(f"run {lease} holds the lease" if lease else f"the phase is {st['phase']}, not none" if
                      st.get("phase") is not None else "Insiders' installer run may still be under way", outcome="stop")
    was, cur, rec = st.get("settling") or {}, r.current_id(), r.record()
    if was and cur in (was.get("from"), was.get("to")):
        fro, back, no = was["from"], was["to"], None
        if not (r.complete(back) and r.healthy(back) and back in (rec.get("passed") or [])):
            back, no = None, f"{back} isn't whole, healthy and passed any more"
    else:
        sha = seen_release(s, cur, {}).get("sha") if cur else None
        if not cur or cur not in (rec.get("failed") or []) or not sha or not state.quarantined(st, sha):
            raise Refused(f"current names {cur or 'no release'}, which isn't a release that failed and is "
                          "quarantined: nothing moved", outcome="stop")
        fro, (back, no) = cur, r.way_back(cur)
    seen = seen_release(s, back, rec) if back else {}
    if not back or not seen.get("sha") or failed_at(st, seen["sha"]):
        raise Refused(f"{s.p.channel.capitalize()} has no release that passed doctor to go back to"
                      f"{f' ({no})' if no else ''}: nothing moved", outcome="stop")
    return {"from": fro, "to": back, "baseline": seen}

def held_stopping(s, task, folder, why):
    """A hold's words once a failed release at current was asked to stop (stop_failed), even though nothing else
    moves: said stopped, or why it may still run (Codex's third review)."""
    stopped, _, still = stop_failed(s, task, folder)
    if still and still in why:      # off_unhealthy already said it
        return why
    return why + ("; it is stopped" if stopped else f"; {still}" if still else "")


def checks(s, sha, update, candidate=True):
    """A channel's checks, in order (health.health runs them): the runner's outcome (on the candidate), current naming
    the commit's release marked healthy by its activation (the runner waited for its service on the channel's port: its
    own deadline, channel_install.answers), then doctor."""
    out = []
    if candidate:
        out.append(Check("update", lambda: None if (update or {}).get("state") == "ok" else
                         f"the runner said {(update or {}).get('state') or 'nothing'}"))
    out += [Check("release", lambda: release_problem(s, sha)), Check("doctor", lambda: doctor(s))]
    return out


def release_problem(s, sha):
    """Why current doesn't name the commit's whole, activated release; None when it does."""
    rid, cur = release_of(sha), current_id(s)
    if cur != rid:
        return f"current names {cur or 'no release'}, not {rid}"
    if not marked(s, rid, COMPLETE):
        return f"the release {rid} isn't whole"
    if not marked(s, rid, HEALTHY):
        return f"the release {rid} never passed its activation (its service on the channel's port)"
    return None


def doctor(s):
    from .install import run
    cli = os.path.join(s.p.croot, "bin", "shepherdr")
    code, _, _ = run([cli, "doctor"], env=env(s), timeout=600)
    return None if code == 0 else "shepherdr doctor didn't pass"


def version(s, sha):
    from .install import version_at
    return version_at(s.folder, sha)


def first_rollback(p, s, cand, ins):
    """A failed install with no release that passed doctor to go back to (healthy_now found none). The candidate is
    quarantined (unmark lists it failed), then stopped (stop_failed: a first install whose doctor failed after its
    runner started it; Codex's second review). One that can't be seen stopped leaves the rollback unresolved, held
    with the runner's words (Codex's third review); a retry asks again. The channel then stays stopped, which the
    words say from the runner's own words (nothing started: channel_run.start_safe), with the last good release's
    title when the record lists one passed that can't be gone back to (its data's layout is newer, or its mark is
    gone)."""
    from .install import quarantine
    with state.locked(p) as st:
        step = (st.get("install") or {}).get("failed") or "health"
        quarantine(p, st, cand, step)
    ask = (ins or {}).get("ask") or {}
    _, u, why = stop_failed(s, ask.get("task"), ask.get("folder"))
    if why:     # the phase stays installed: finish tells these words, and a retry asks again
        raise Refused(unresolved(p, f"The {s.p.channel.capitalize()} install of {title(s, cand) or MERGED} failed "
                                    f"at {step}, with nothing to go back to, but {why}: held for the person"),
                      outcome="held", kind="pipeline", gate="rollback")
    started = (u or (ins or {}).get("update") or {}).get("started") or []
    good = [x for x in root(p).record().get("passed") or [] if x != release_of(cand)]
    titles = {"from": title(s, cand), "stopped": any(str(w).startswith("nothing started") for w in started),
              "good": title(s, seen_release(s, good[-1], {}).get("sha")) if good else None}
    with state.locked(p) as st:
        st["rollback"] = {"sha": None, "from": cand, "at": state.stamp(), "first": True, "titles": titles}
        state.set_phase(st, "rolling-back")      # the phases' one way to rolled-back
        state.set_phase(st, "rolled-back")
    return {"outcome": "rolled-back", "baseline": None, "quarantined": cand, "lines": [],
            "report": first_failed_words(p.channel, titles, step) + " It is quarantined; the next merge installs again."}


MERGED = "the latest merged work"           # a title the checkout can't say
LAST_HEALTHY = "its last healthy release"


def first_failed_words(channel_, titles, step):
    """What a failed install with nothing to go back to says, here and in the run's completion words
    (gate.rolled_back_words): the merged task's title, never a commit; that the channel stays stopped when its runner
    left it so (channel_run.start_safe), and its last good release by title when there is one it can't go back to."""
    t, ch = titles or {}, channel_.capitalize()
    good = f" ({t['good']}, its last good release, can't be gone back to)" if t.get("good") else ""
    return (f"The {ch} install of {t.get('from') or MERGED} failed at {step}: there was nothing to go back to, no "
            f"release that passed doctor{good}" + (f". {ch} stays stopped until a merge installs and passes." if
                                                   t.get("stopped") else "."))


def rolled_back_words(channel_, titles, step):
    """What a channel's rollback to its last healthy release says: the merged tasks' titles, and what the person
    still has ("Insiders still runs: <title>"), never a commit."""
    titles = titles or {}
    return (f"Rolled back: the install of {titles.get('from') or MERGED} failed at {step}. "
            f"{channel_.capitalize()} still runs: {titles.get('back') or LAST_HEALTHY}.")
