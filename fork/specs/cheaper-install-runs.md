# Cheaper install runs

dmalis/shepherdr#469. "Install each merge" started a full agent run for about every merge on main: 131 runs in 36
hours, 1072 agent-minutes. This spec makes it cheap and keeps every guarantee: tried before installed (the rehearsal
for the pipeline's own code), health check and rollback, "Live since" comments, closing Triage-fixed issues, the
Feedback page told, and one told summary to the person.

Upstream checked: v3.2.25, main a265172d; related: none (no schedule checks, gaps or scripted installs; upstream has
no install-each-merge pipeline).

## What it cost

From this space's own task list (36 hours, read only):

- 131 runs started, 130 finished, 1072 agent-minutes, median 3.5 minutes a run.
- 44 ended `--nothing` (median 0.4 minutes): main already installed by a run before, or the lease held by another run.
- 24 ended "Installed" (median 3.6 minutes); the rest told a hold, a rollback or CI words, many of them long from the
  CI waits [fewer-runs.md](fewer-runs.md) took away since.
- 177 merges, 139 of them shipping something. The gap between merges: median 7.9 minutes; 27 under 2 minutes, 63
  under 5, 113 under 10, 138 under 15.

## What we build

1. **The schedule's check, `fork/bin/install-check`** (`fork/sync/precheck.py`). The schedule's `--check` (the
   systemd `ExecCondition` pattern, already in shepherdr-task): exit 0 when settle would install, 1 when it would say
   nothing or skip. It reads what settle reads, the same way: main's tip against the baseline, the skip list, the
   quarantine and the held records. A run holding the lease gets the merge in `pending` (as preflight `--pending`
   does), so its finish says `again` and installs it; the lease is read again under the lock that writes `pending`,
   so an owner that finished meanwhile can't strand the merge. A red CI result nobody was told of starts a run, since
   only a run tells it, and so does a Feedback post waiting for its handoff (`fork/bin/found due`, read only), since
   every run's step 7.2 sends those. Any error is work (exit 0), never a failed check: the gate starts a run for a
   check's first failure only, so a second failing merge would wait unseen. A test checks that it says nothing
   exactly where settle does.
2. **A gap between runs, `--gap <minutes>`** (shepherdr-task's `schedule_gate.py`, for any schedule). At most one run
   starts per gap; merges inside it wait, kept with their reasons, and start one run when it ends. A merge after a
   quiet stretch starts at once: a throttle (GitHub Actions' concurrency group, a rate limit), not a quiet period
   (Jenkins, Renovate), which delays every run, a lone merge too. It is the person's setting.
3. **The mechanical path as a script, `fork/bin/install-merged`** (`fork/sync/walk.py`). It calls the same
   `fork/bin/sync` steps the skill names, in its order, and reads their lines the way the skill says. The agent
   runs it and the `command` it ends with. It hands the agent only judgement: a hold, a rehearsal, a rolled-back
   report for the pipeline issue, an unlinked pull request's issue, a resumed release sync, or a step that refused.
   It writes the told summary itself, from the merged tasks' own ready summaries (plain words already written for
   the person), by the pull request number in each merge's subject; three in full, the rest by title, then a count,
   within 2,400 characters (`ready --told` takes 4,000, and finish adds its own words). A fix waiting on a device
   check is never told from its summary: "“<title>” is in, not seen on a device yet: please check …". A call ends
   within 7 minutes and says `again` with the exact next call. Its place is kept in the worktree's git dir, written
   before each step after a healthy install, and an install of this run found healthy but not yet told goes through
   the issues and Feedback steps first; a call after the end gives the same completion line again.

The install itself still needs an agent's run: `shepherdr-task update-shepherdr` asks for the update only from a
schedule run's own task terminal, and an automatic run must be Claude or Codex. So the check can't install, and a
run with the script stays a short agent run, not a script schedule.

## The replay

Today's 36 hours of merges, replayed through each policy (a run takes 3.6 minutes when it installs, 0.5 when it
finds nothing; a merge during a run folds into one run after it):

| Policy | Agent runs | Agent-minutes | Median wait | Longest wait |
|---|---|---|---|---|
| Today (fold) | 165 | 486 | 3.6 | 7.0 |
| Check | 130 | 468 | 3.6 | 7.0 |
| Check, one run per 10 min | 107 | 385 | 6.7 | 13.6 |
| Check, one run per 15 min | 88 | 317 | 9.9 | 18.5 |
| Check, one run per 20 min | 75 | 270 | 12.7 | 23.5 |
| Check, one run per 30 min | 57 | 205 | 15.4 | 33.5 |
| Check, quiet 5 min, at most 20 | 95 | 342 | 8.6 | 23.2 |

The replay counts more runs for today's fold than really started (165 against 131): it lets every merge on main set
off a run, where some set off none (a sync's own merge, for one). Compare the policies with each other, not with the
real count. The check alone takes away the runs that find nothing; the gap takes away most of the rest.

**Recommended: the check, and a gap of 15 minutes.** 15 is where the merge pattern bends: 138 of the 176 gaps are
under it, so most bursts become one run, while a merge still installs within about 10 minutes (18 at most). A 30-
minute gap saves 30 more runs but doubles the wait.

The script's own saving is in each run, not in how many: the agent reads one section and runs a command or two, in
place of a dozen steps with their tables. A cheaper model fits that: Sonnet, medium effort (the person's setting).

## Changes

- `fork/sync/precheck.py`, `fork/bin/install-check`, `fork/tests/test_install_check.py`.
- `mods/tasks/bin/shepherdr_task/schedule_gate.py`, `automations.py`, `cli.py`, `docs/settings.md`,
  `test/test_shepherdr_task.py` (`ScheduleGap`); patch file `fork/patches/469.json`.
- `fork/sync/walk.py`, `fork/bin/install-merged`, `fork/tests/test_install_merged.py`; `fork/bin/found due` and the
  device checks' pull requests in `fork/sync/issues.py`'s line (their tests in test_found and test_issues).
- The upstream-sync skill's "Install merged" leads with the script; its "Schedules" names the check and the gap.

## The person's setting

After the install, on the person's yes: `shepherdr-task auto edit <Install each merge> --check fork/bin/install-check
--gap 15`, and optionally its agent and model. Nothing here changes a schedule.

## Ban check

Nothing new reads an agent's usage, sign-in, config or interface. The check reads git, the sync state and shepherdr-task's
own task list; the script runs `fork/bin/sync` and `fork/bin/found` as the agent did. The install still goes only
through `shepherdr-task update-shepherdr`, from the run's own terminal.
