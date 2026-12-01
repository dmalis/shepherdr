"""The "Install each merge" schedule's check (dmalis/shepherdr#469): whether a run has anything to do, before an agent
starts. Exit 0 with what it found (work), 1 with one line why not (nothing to do: no task, no agent), anything else
on an error (shepherdr-task's schedule gate says a failed check once and starts the run anyway). fork/bin/install-check.

It decides what `settle` would, read only, from the same state and the same rules (fork/sync/merged.py):
- **nothing:** main's tip is installed (an ancestor of the baseline), quarantined, or already held on a gate; or every
  path changed since the baseline installs nothing (the skip list).
- **pending:** another run holds the install's lease and is still open, its worker not gone (state.gone): this merge
  is recorded for it, as `preflight --pending` records it, and the lease's owner installs it (its `finish` says
  `again`). Nothing to do here. An owner whose worker is gone but whose schedule can't be read (state.UNSURE) is
  recorded the same way, and is work: a run starts that reads it again, so one failed read never drops the merge.
  The pipeline `broken` records it the same way: nothing installs until the person
  clears it.
- **work:** anything else. No baseline yet, an unfinished phase whose run is gone (the next run resumes it), main's
  tip not installed, a red or missing CI verdict nobody was told of yet (one shared read of main's runs, as every
  later run's `settle` does: its words go in that run's `--told`), a Feedback post waiting for its handoff
  (`fork/bin/found due`: the run's step 7.2 sends it), or the lease changing while the check read it. An error is
  work too (fork/bin/install-check).

It never takes the lease, never moves the install folder and writes nothing but the pending merge. It never reads an
agent's state, usage or settings: git, the sync state, `shepherdr-task show` for the lease's owner, shepherdr-task's own
Feedback record, and the one read of main's CI runs that `settle` makes anyway."""
import json
import os
import subprocess
import sys

from . import merged, release, state
from .release import is_ancestor
from .state import Refused

NOTHING, WORK = 1, 0
FOUND = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bin", "found")
TITLES = 5     # merged tasks named in the run's brief


def titles(repo, base, tip):
    """The merged tasks' titles since the baseline, newest first: the commit subjects on main's first-parent line."""
    return merged.install_titles(repo, tip, base)


def found_due(p, repo):
    """How many Feedback handoffs `fork/bin/found`'s sweep would make or send now (read only), or None unreadable:
    then nothing waits on it here (the next run's sweep, or the release sync's twice a day, sends them)."""
    try:
        r = subprocess.run([sys.executable, FOUND, "due", "--root", p.home], capture_output=True, text=True, cwd=repo,
                           timeout=60)
        n = json.loads((r.stdout.strip().splitlines() or ["{}"])[-1]).get("due")
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return None
    return n if isinstance(n, int) and not isinstance(n, bool) else None


def check(p, repo, owner=state.task_state, glance=merged.ci_glance, due=found_due):
    """(exit code, lines) for the schedule's check."""
    with state.locked(p) as st:
        baseline = (st.get("baseline") or {}).get("sha")
        phase = st.get("phase")
        lease = dict(st.get("lease") or {})
        resume = state.resume_point(st)
    if not (baseline and state.SHA.match(baseline)):
        return WORK, ["No install is recorded yet: the run captures the baseline first."]
    if phase == "broken":
        return pending(p, repo, "the last rollback failed (phase broken): only the person clears it", lease, phase)
    if lease.get("run"):
        seen = owner(lease.get("run"), lease.get("folder"))
        # a gone owner (#739: open, its worker dead) is over: its pending merges stay recorded, and this run takes
        # the lease over and installs them; left to it, they waited for a run that never comes back
        if seen == state.UNSURE:
            # its worker is gone but its schedule couldn't be read (final check): never "nothing", which drops the
            # trigger for good under --fold; the merge is recorded, and a run starts that reads it again (preflight)
            code, said = pending(p, repo, "", lease, phase)
            if code == WORK:
                return code, said
            return WORK, [f"Run {lease.get('run')} holds the install's lease and its agent is gone, but whether its "
                          "schedule is paused can't be read just now: this run reads it again (the merge is recorded)."]
        if seen not in state.OVER:
            return pending(p, repo, f"run {lease.get('run')} holds the install's lease: it installs this merge",
                           lease, phase)
        if resume:
            return WORK, [f"An earlier run stopped at phase {phase}: this run resumes it."]
    tip = release.fetch_main(repo)
    with state.locked(p) as st:
        if is_ancestor(repo, tip, baseline):
            why = "main is installed"
        elif merged.quarantined_like(st, repo, tip):
            why = f"main's tip {tip[:12]} is quarantined, or ships the same files as a quarantined commit"
        elif merged.held_at(st, tip):
            why = f"main's tip {tip[:12]} is held already ({merged.held_at(st, tip)['blocker']})"
        else:
            changed = merged.changed_paths(repo, baseline, tip)
            if changed is None:
                raise Refused(f"the paths changed since the baseline {baseline[:12]} can't be listed")
            why = ("every path changed since the install installs nothing"
                   if all(merged.installs_nothing(f) for f in changed) else None)
    if why is None:
        named = titles(repo, baseline, tip)
        lines = [f"main's tip {tip[:12]} isn't installed yet: {len(named)} merge(s) since the install."]
        lines += [f"- {t}" for t in named[:TITLES]] + ([f"- and {len(named) - TITLES} more"] if len(named) > TITLES else [])
        return WORK, lines
    glance(p, repo)     # the last installs' CI, read once, as settle reads it (no waiting)
    with state.locked(p) as st:
        untold = [w for _, w in merged.ci_untold(st, mark=False) if w]
    if untold:
        return WORK, [f"Nothing to install ({why}), but CI on main has a result nobody was told of yet:"] + untold
    # the run's step 7.2 (fork/bin/found) hands each new Feedback post to the Assistant on every run: one waiting
    # is work, so a merge that installs nothing never holds a handoff back
    n = due(p, repo)
    if n:
        return WORK, [f"Nothing to install ({why}), but {n} Feedback post(s) wait to be handed to the Assistant."]
    return NOTHING, [f"Nothing to install: {why}."]


def pending(p, repo, why, lease, phase):
    """Records the merge for the lease's owner (preflight --pending's record), by the tip's title: nothing to do here.
    The lease (and the phase) read before are read again under the lock that writes `pending`, the lock `finish`
    lets go of the lease under: an owner that finished meanwhile can't strand the merge, since then a run starts."""
    try:
        title = merged.subject(repo, release.fetch_main(repo))
    except Refused:
        title = None    # a title is a nicety: "a merged task" stands in
    cfg_hostname = None
    try:
        cfg_hostname = state.config(p)["hostname"]
    except Refused:
        pass
    with state.locked(p) as st:
        if dict(st.get("lease") or {}) != lease or st.get("phase") != phase:
            return WORK, ["The install's lease changed while the check read it: this run looks again."]
        merged.record_pending(st, title or "a merged task", cfg_hostname=cfg_hostname)
    return NOTHING, [f"Nothing to do now: {why}; the merge is recorded for it."]
