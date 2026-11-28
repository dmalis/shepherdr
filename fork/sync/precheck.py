"""The "Install each merge" schedule's check (dmalis/shepherdr#469): whether a run has anything to do, before an agent
starts. Exit 0 with what it found (work), 1 with one line why not (nothing to do: no task, no agent), anything else
on an error (herdr-task's schedule gate says a failed check once and starts the run anyway). fork/bin/install-check.

It decides what `settle` would, read only, from the same state and the same rules (fork/sync/merged.py):
- **nothing:** main's tip is installed (an ancestor of the baseline), quarantined, or already held on a gate; or every
  path changed since the baseline installs nothing (the skip list).
- **pending:** another run holds the install's lease and is still open: this merge is recorded for it, as
  `preflight --pending` records it, and the lease's owner installs it (its `finish` says `again`). Nothing to do here.
  The pipeline `broken` records it the same way: nothing installs until the person clears it.
- **work:** anything else. No baseline yet, an unfinished phase whose run is gone (the next run resumes it), main's
  tip not installed, or a red or missing CI verdict nobody was told of yet (one shared read of main's runs, as every
  later run's `settle` does: its words go in that run's `--told`).

It never takes the lease, never moves the install folder and writes nothing but the pending merge. It never reads an
agent's state, usage or settings: git, the sync state, `herdr-task show` for the lease's owner, and the one read of
main's CI runs that `settle` makes anyway."""
from . import merged, release, state
from .release import is_ancestor
from .state import Refused

NOTHING, WORK = 1, 0
TITLES = 5     # merged tasks named in the run's brief


def titles(repo, base, tip):
    """The merged tasks' titles since the baseline, newest first: the commit subjects on main's first-parent line."""
    return merged.install_titles(repo, tip, base)


def check(p, repo, owner=state.task_state, glance=merged.ci_glance):
    """(exit code, lines) for the schedule's check."""
    with state.locked(p) as st:
        baseline = (st.get("baseline") or {}).get("sha")
        phase = st.get("phase")
        lease = dict(st.get("lease") or {})
        resume = state.resume_point(st)
    if not (baseline and state.SHA.match(baseline)):
        return WORK, ["No install is recorded yet: the run captures the baseline first."]
    if phase == "broken":
        return pending(p, repo, "the last rollback failed (phase broken): only the person clears it")
    if lease.get("run"):
        seen = owner(lease.get("run"), lease.get("folder"))
        if seen not in ("done", "missing"):
            return pending(p, repo, f"run {lease.get('run')} holds the install's lease: it installs this merge")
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
    return NOTHING, [f"Nothing to install: {why}."]


def pending(p, repo, why):
    """Records the merge for the lease's owner (preflight --pending's record), by the tip's title: nothing to do here."""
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
        merged.record_pending(st, title or "a merged task", cfg_hostname=cfg_hostname)
    return NOTHING, [f"Nothing to do now: {why}; the merge is recorded for it."]
