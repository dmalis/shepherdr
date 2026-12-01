---
name: upstream-sync
description: Take upstream Shepherdr's newest release into this fork, adapt our patches, try it and install it; and install our own merged work right away. Use for the "Upstream sync" and "Install each merge" schedules' runs, when asked to sync or update from upstream, or when a sync is held.
---

# Upstream sync

The procedure for one run. FORK.md's rules apply throughout; `fork/specs/sync-pipeline.md` is the reference for why
each check exists. You decide, and `fork/bin/sync` checks: every step that reads or writes the sync's state, git refs
or GitHub goes through one of its subcommands. The run ends in exactly one outcome: **nothing new**, **installed**,
**held**, **rolled back** or **unknown**.

## Calling fork/bin/sync

- Run it from this run's worktree. Every subcommand except `public-check` and `held` takes `--run <this task's key>
  --folder <this space's folder>`; the steps below leave those out.
- It prints one JSON line. `ok: true` (exit 0) means the step passed. Otherwise `why` says what it found and
  `outcome` says what to do:

| `outcome` | Do |
|---|---|
| `wait` | Call the same step again at once. One call waits at most 9 minutes; the state keeps the clock. The step reads GitHub itself, once a minute: never poll or watch GitHub by hand in between. |

**Every wait on GitHub is gentle.** GitHub's request limit is one budget for every task and install on the
account. A wait on GitHub is either `fork/bin/sync`'s own loop (the gates: one call a minute) or, where no step
waits for you, one `gh run watch <run id> --interval 60`. `gh run watch`'s default reads every 3 seconds, which
alone ran the limit out. Never `gh run watch` without `--interval 60`, `gh pr checks --watch`, or a loop of
`gh run list` or `gh api` of your own.
| `held` | The run is **held** at the gate it names (`kind`, `gate`): [Held](#held). |
| `failed` (install) | The update failed: run the step `next` names (`health` anyway, which leads to the rollback, or `rollback`). |
| `rollback` (health) | Run `rollback`. |
| `unknown`, `broken` | Stop moving anything: go to step 7. The lease stays, so the next run resumes or the person looks. |
| `nothing` | Another run owns the lease and is open: go to step 7. |
| `again` (finish) | Merges came in while this run owned the lease: [Install merged](#install-merged)'s step 3 (`settle`), whatever this run's path was. |
| `refused` (public-check) | Rewrite the text in fixed words, without the problems it names, and check again. |
| `stop` | A step came out of order or a fact is missing. Do what `why` names first. If this run can't, go to step 7. |

- Text for GitHub (pull request bodies, issues, comments) is written to a file in your scratch folder, never the repo,
  and passes `fork/bin/sync public-check <file>` before `gh … --body-file <file>`. Outcomes are told in fixed words
  from the JSON fields: never paste installer output, log lines, paths or host names.
- Name the repo on every `gh` call: `-R dmalis/shepherdr` (the upstream search in step 3 is the one read-only
  exception).

## 1. Preflight

1. Note the worktree's HEAD before you change anything: it is the run's **start**, which held runs reset to.
2. `fork/bin/sync preflight`. It checks the repo and the machine and takes the run's lease.
3. `resume` set: an earlier run stopped mid-way. `resuming` names its `path`, `release`, `candidate` and `sync`
   branch. Carry on from its phase, never from the top:

| `resume` | Carry on with |
|---|---|
| `selected`, `branch-pushed` | Step 2 (select again). If `sync/<tag>` is already on origin, reset this worktree to it in step 3 instead of merging again; its review starts over in this run. |
| `tried` | Path `take`: step 5 with the sync's `pr`. When it is null, find it with `gh pr list -R dmalis/shepherdr --head <sync branch> --state all --json number,state` (a merge that died before it was recorded leaves it merged: `merge` verifies that). Path `install-main`: step 6. |
| `merged` | Step 5: `merge <sync's pr>` again reads main's checks. Then step 6. |
| `settled` | [Install merged](#install-merged)'s step 3: `settle` pins main's tip again. |
| `installing` | Step 6's `install <candidate>`: it reads the outcome of the update already asked for, and never asks twice. |
| `installed` | Step 6's `health <candidate>`. |
| `rolling-back` | Step 6's `rollback`. |

From `tried` on, the state already holds the selection: run `select` only where the table says.

## 2. Decide

1. `fork/bin/sync baseline`. The first run of all is refused with "no baseline is recorded yet": run `baseline
   --capture` once. A `held` here means the install folder moved since the last install (someone installed by hand):
   [Before a release is selected](#before-a-release-is-selected). When the person installed it themselves (ask the
   Assistant), `baseline --adopt <the SHA the held line names>` takes their install as the baseline: it must be on
   the fork's main and the build installed.json names, whole and clean, and its shepherdr-task must answer.
2. `fork/bin/sync select`. It reads upstream's newest stable release from the `upstream` remote, pinned by SHA, and
   picks the `path`:

| `path` | Do |
|---|---|
| `nothing` | **Nothing new.** Go to step 7. |
| `install-main` | Our merged patches await delivery: step 4's trial on `candidate` (origin/main's tip), then step 6. |
| `take` | Step 3. |

`held` in its line lists the blockers already holding this release: read them with `fork/bin/sync held` and carry
on from their records ([Held](#held)).

## 3. Take the release

`release` (tag and SHA) and `main` come from `select`'s line. Use the SHAs, never the names.

1. `git reset --hard <main>`, then `git merge --no-ff <release sha> -m "Take upstream <tag>"`. This run's own branch
   holds the sync's commits, so review rounds record on them.
2. Resolve each conflict upstream-first, then put our intent back on top. The resolving-merge-conflicts skill helps,
   and each patch's issue says what its patch must keep doing. A conflict you can't resolve in this run: **held**
   (kind `conflict`).
3. Our patches are the patch list at the merge, one file per patch in `fork/patches/<n>.json` (`fork/bin/sync
   patch-list`), never the open issue list. For each one:
   - read what upstream changed in its files (`git log -p <old release>..<release sha> -- <its files>`) and adapt it
     as the fork-patch skill's step 4 says;
   - where upstream's change meets a screen one of our patches redesigned: keep every function of both sides first
     (their new buttons and info show in our design). Hold the sync only for a missing or broken function, never for
     looks. Attach demo shots of that screen (`bun web/demo/shots.ts`, 390 px and desktop) as a record, and list what
     only looks off in the PR as left for later (the person, 2026-11-30);
   - upstream now does the same thing: take theirs. Drop the patch and its file, comment on its issue (open or
     closed) and label it `fixed-upstream`; step 7 says so on it after the install without it is healthy. Keep ours
     only where it is clearly better for the person, cut down to a small addition on top of theirs, with why on its
     issue (upstream-issue skill: "Upstream already has it");
   - one you can't adapt in this run: **held** (kind `draft`, blocker its issue number).
4. Run each patch's `tests` (`fork/bin/sync patch-tests`), `python3 -m unittest discover -s fork/tests` and `bin/sync-shared --check`. Patches that
   touch the web app also: `bun install && bun web/build-plugins.ts && bunx tsc`. Never the whole suite: CI runs it.
5. Push: `git push origin HEAD:refs/heads/sync/<tag>`. Open the **sync PR**: `gh pr create -R dmalis/shepherdr --base
   main --head sync/<tag> --title "Take upstream <tag>" --body-file <file>`. Its body:
   - the new versions' CHANGELOG lines, shortened;
   - each patch: kept as is, adapted (how), or dropped (why);
   - the person's upstream issues closed or answered since the `issue_cursor` in `preflight`'s and `select`'s lines: `gh search issues -R
     eliasstravik/shepherdr --author @me --updated ">=<issue_cursor>"` (no `--state`, so both come; a null cursor,
     the first run, leaves `--updated` out). A closed one counts as
     fixed only when its closing pull request's merge commit is an ancestor of the release SHA. Write them "upstream
     issue 1556": no `#`, no link.

## 4. Review and trial

1. `fork/bin/sync review-inputs` writes the reviewer's three files (`files` in its line): our footprint on the release,
   how our patches moved, and the conflict resolutions. It records the pushed head they cover.
2. Review as your Settings block says, with a prompt that names those three files. The reviewer reviews only our side,
   never upstream's own commits. Record each round on the head with `shepherdr-task reviewed … --commit <head>`.
3. Fixes: commit, push to `sync/<tag>` again, run `review-inputs` again (the new head), then review what changed.
4. A sync merges only with a round on its exact head. Rounds used up without one, or a reviewer stopped at a trust or
   sign-in prompt (never answer it for the person): **held** (kind `gate`, blocker `review`).
5. `fork/bin/trial <head>` (path `install-main`: `<candidate>`). It takes minutes, so run it in the background and
   read its last line: `PASS` records itself in the state; `FAIL: <step>: <why>` is **held** (kind `trial`).
6. The head changed `fork/bin` or `fork/sync` (`git diff --quiet <old main> <head> -- fork/bin fork/sync` fails): the
   install wants a rehearsal of that pipeline code too. With the head checked out and clean, `fork/bin/rehearse <head>
   --own-code` (background; read its last line; it takes minutes). `PASS` records itself; `FAIL: <step>: <why>` is
   **held** (kind `trial`).

## 5. Merge (path take)

`fork/bin/sync merge <pr>` is the only way a sync PR merges: never shepherdr-task's own merge (it squashes, which drops
upstream's history and makes every later sync conflict), never `gh pr merge` by hand. It checks the pull request, the
review round, the head's checks and the trial, merges with a merge commit, verifies it, then reads main's checks on
the merge commit. `wait` while checks run; its `candidate` is the merge commit. A failed ancestry check says only what
it found: report that, never a guess at why, and never repair `main` by force.

## 6. Install

1. `fork/bin/sync install <candidate>`. It checks everything before the install folder moves, holds the sync to
   other machines, moves the folder and asks for the update through `shepherdr-task update-shepherdr`. Never run
   `shepherdr update` or touch the install folder yourself. A `held` with kind `permission` is the schedule not yet
   allowed to update: hold it ([Held](#held)); finish then tells the person the version is ready to install.
   It also sets the install's watchdog timer (`timer` in the state): if this run dies or stalls with the install
   open, the timer acts on it 20 minutes on with these same steps while this run is open, and alerts the person
   (`watchdog` in the state says what it did). Never set, start or remove that timer yourself; it removes itself once no install is open.
   The install's line says whether it was set (`timer`); `failed: …` goes in the run's report: a stall then waits
   for the schedule's next run. A step refused with `wait` because "another install step holds the install" is the
   watchdog finishing it: call the step again a few minutes on, and go on from the phase it left. Once it reaches a
   final phase it lets go of this run's lease, so a step then refused with "doesn't own the lease" while `watchdog`
   in the state names this run means the watchdog finished the install: report what it did and finish. Merges that
   came in meanwhile keep the lease with this run: finish then says `again`, and you install them as usual. A
   `rolled-back` whose rollback record says `untouched` moved nothing and quarantined nothing: the candidate may be
   installed by the next run.
2. `fork/bin/sync health <candidate>`. Pass: **installed**: the candidate is the new baseline, its `ours-*` tag is
   pushed, and the held records its release carries are over (`held_over`).
3. `rollback` (health said so): back to the baseline, verified by health on it. `rolled-back`: the failed commit is
   quarantined; comment `report` (after `public-check`) on the open `pipeline` issue, or open one. Its `mcp`, when
   there (a rollback across upstream's rename), names each MCP registration the update changed (agent, scope, name),
   which the rollback leaves as it is, with its state and what to do (present: nothing; missing: add it back from
   the backup; unsure: compare with the backup). Give the person those lines and the owner-only file `mcp_file`
   names, in their chat only. Never open that file to paste from it: no command, argument or value of a registration
   goes into chat, a log or GitHub, since they can hold keys.

## 7. Finish and report

1. After a healthy install: `fork/bin/sync issues <candidate>`. It reads our open issues and merged pull requests
   once and writes only what is still missing; it never rewrites an issue's body. Never comment "live", close an
   issue or edit a pull request's `Part of #n` by hand: a pass it got wrong is a bug in `fork/sync/issues.py`, fixed
   there with a test. What it does, so you can read its line:
   - **Live:** an open issue whose own pull request this install brought gets one comment, "Live since `<tag>`
     (#m)", with a hidden mark so the next install doesn't say it again.
   - **Closes only a linked fix:** an issue closes as completed only when Triage's fix linked to it (`.triage.json`
     in shepherdr-task's store) runs at the candidate. It is read again first: one reopened or edited after that merge,
     or waiting on a device check, is left open (`left` in the line, with why). Nothing closes because the patch list
     names it; the person closes the rest. `triage_links: "unreadable"`: Triage's record couldn't be read, so
     nothing closed.
   - **Fixed upstream:** an open `fixed-upstream` issue the install no longer carries gets "Fixed upstream in
     `vX.Y.Z`; ours was dropped", once per release, and stays open for the person. A rollback changes nothing:
     this step runs only after a healthy install.
   - **Which issue a fix is part of:** its pull request's `Part of #n`, else the patch files its merge commit
     changed (`fork/patches/<n>.json`, plus the `umbrella` a patch file names), else its owner: the one carried patch
     whose line lists every Shepherdr file it changed (`inferred` in the step's line; a file no patch lists, or files
     that leave more than one patch, infer nothing). A pull request whose body lacked the line gets it added (`linked`
     in the step's line). Sync pull requests (`sync/*`) are left out. The fork check
     fails a pull request that changes a patch file without its `Part of #n`, so these are rare.
   - **A fix only a device can confirm** (its issue has a "Device check:" line, fork-patch skill: "Done means"): the
     step labels it `device-check`, its line says "not seen on a device yet", and `device_checks` in its line lists
     each one's check. Put each in `--says`, never calling it fixed: "not seen on a device yet: please check <that
     check>". When `finish` says `again`, keep these lines: the last healthy round's `--says` carries every round's.
     Only the person's confirmation takes `device-check` off; no install does.
   - **`unlinked` in its line:** a pull request that changes Shepherdr (any file outside `FORK.md`, `fork/`,
     `.agents/`, `.claude/skills/` and the issue forms) and has no issue: none in its body, by a patch file or by a
     single owner. It gets one now (fork-patch skill, step 1),
     labelled `patch`, its body "What it does: … Try it: …" from the pull request,
     and the issue's link commented on the pull request. It stays open until a `fork/patches/<n>.json` names it.
   - **`outcome: wait`:** GitHub refused a read or a write: call it again; it writes only what is still different.
     `--dry-run` writes nothing and shows each comment (`comments`), to check a pass before it runs.
   - **The Feedback page learns what this machine carries:** `fork/bin/found installed <candidate>`. It reads the
     patch list at the candidate, takes each issue's "Device check:" line as its Try it words, and tells shepherdr-task
     (`shepherdr-task feedback --installed <candidate> --issues …`), so each problem filed on one of those issues says
     On this machine. `said.ignored` in its line: the install recorded another build, or none; nothing changed, and
     the run carries on. A `false` `ok` is noted in `--says`'s words only as "the Feedback page wasn't told".
2. Every run, whatever its outcome: `fork/bin/found`. Each new issue the Feedback page (or a chat yes) posted on
   our repo is handed to this space's Assistant once, and one not taken yet is sent again (FORK.md: "Every post
   becomes work here, once"). Its line's `pending` ones wait for the next run; nothing more to do here.
3. `fork/bin/sync finish` (an install adds `--says "<what's new, plain words>"`, with the upstream issues from step 3,
   or searched the same way on path `install-main`). Only an install moves the issue cursor, to this run's start. It checks the worktree, fetches
   origin's main when this run merged, and lets go of the lease when the phase is final.
4. `outcome: again`: go to [Install merged](#install-merged)'s step 3. No run waits for CI after its install
   (an open run would hold back the next install): `finish` gives the `command` at once. Never read or watch
   GitHub's runs yourself (`gh run list`, `gh run watch`, `gh api`). `fork/bin/sync ci` and `finish --wait-ci`
   stay for a person who asks to wait on one, and no step calls them.
5. Run each command in its `before` (an alert for an unknown outcome), then its `command` exactly as printed: a
   `shepherdr-task ready … --nothing` or `--told "…"`. Never `ready --summary` or `--pr`: the sync PR isn't this task's,
   and ready refuses both for a sync run, naming the sync's PR.

The `--told` words go to the person, who doesn't code: what's new for them and what of ours was adapted or dropped;
what waits and why; or what failed. Name the sync PR and each issue by what it is, its link after: "the install
step's terminal check (#25)". A held record the person already heard of ends `--nothing`.

## Install merged

The "Install each merge" schedule's run: a task merged in this space, and our main installs right away. No release is
taken, no trial runs, and nothing waits for CI; the rest is the steps above.

**The script walks it.** From this run's worktree: `fork/bin/install-merged --run <this task's key> --folder <this
space's folder> --title "<the merged task's title, from Set off by>"`. It calls the steps below in their order, with
step 6 and step 7 (issues, `fork/bin/found installed`, `fork/bin/found`, finish), and writes `--says` from the merged
tasks' own summaries, a fix waiting on a device check as "not seen on a device yet". It prints one JSON line, by
`outcome`:

| `outcome` | Do |
|---|---|
| `done` | Run each command in `before`, then `command` exactly as printed (step 7.5). The run is over. |
| `again` | Run `command` at once (a step waits, or a call ends after 7 minutes; the state keeps the place). |
| `agent` | The step `at` needs you: `line` is that step's own JSON line, `do` says what to do, from the steps below. Then do as `then` says: call the script again, or with `--from finish`. |

Only an `agent` outcome needs the steps below; a run that ends `done` needs nothing else. Never move on from an
`agent` outcome without its `do`. The steps, as the script calls them:

1. `fork/bin/sync preflight --pending "<the merged task's title, from Set off by>"`. `nothing` (or `broken`) with
   `pending: true`: the merge waits for the lease's owner, who installs it. Go to step 7 (it ends `--nothing`).
   `resume` set: carry on as in step 1's table (`settled`: this section's step 3).
2. `fork/bin/sync baseline`, as in step 2.
3. `fork/bin/sync settle`. It pins origin/main's tip now, with no waiting:

| `path` | Do |
|---|---|
| `nothing` | main is installed, or its tip is quarantined or already held (`why`). Step 7. |
| `skip` | Only files that install nothing changed. Step 7. |
| `install-merged` | Step 4. |

4. `rehearse: true` in its line: the tip changed the pipeline's own code. In this worktree, `git checkout --detach
   <candidate>`, then `fork/bin/rehearse <candidate> --own-code` (background; read its last line; it takes minutes).
   `PASS` records itself. `FAIL`: **held** (`--blocker main-rehearsal`, below). Then go back with
   `git checkout -`.
5. Step 6 with the `candidate`: `install`, `health`, `rollback`. No trial and no main's checks: `install` takes
   them as this path's.
6. Step 7. `finish` says `again` when merges came in meanwhile: back to this section's step 3. A healthy install
   with `--says`: what's new for the person, from the merged tasks.

A hold of this path: `--blocker main-<the gate it names>` (`main-rehearsal`, `main-hooks`, `main-permission`, ...),
`--tag`/`--sha` the `release` in settle's line, `--kind` as the line says, and `--head <candidate>`. No `sync-blocked`
issue and no 24-hour question: the next merge is the fix. A gate that is the pipeline's own (`main-rehearsal`) goes on
the open `pipeline` issue.

**CI after the install.** Nothing waits for it. Shepherdr itself watches main after each merge, and tells this
space's Assistant once when it goes red, with the failing check, to open a fix task. A later run's `settle` and
`select` read main's runs once (no waiting) for the installs without a verdict: a pass moves the recovery point
(the last install CI passed), and a red one or one that never ran is told once in that run's `--told` words
(Shepherdr's notice may have told a red one first: nothing here can see that it did). Never roll back on red CI. Go back to the recovery point only
when the person asks, with `fork/bin/sync recover --run <key> --folder <space>` from an open run's own terminal
(after its finish too; a free lease is taken and let go): it checks first and moves nothing on a refusal (a done
run is refused: the schedule's next run recovers), holds the sync, asks the update from the run's terminal and runs
health on the recovery point; `rolled-back` makes it the baseline and quarantines the install it left,
`broken` is as for rollback. Post the words `finish` gives as they are: never add commit hashes, waits or verdicts of
your own.

## Held

1. Record it: `fork/bin/sync hold --blocker <the patch's issue number, else the line's gate> --tag <tag> --sha
   <release sha> --kind <kind> --line "<one sanitized line>"`, plus by kind:
   - `conflict`: `--files <the conflicted paths>` (`git diff --name-only --diff-filter=U`). Nothing is committed or
     pushed; then `git merge --abort`.
   - `draft`: commit what you have, push it to `sync/<tag>`, open or update the sync PR as a draft (`gh pr ready <pr>
     -R dmalis/shepherdr --undo`), and add `--branch sync/<tag> --pr <pr> --head <its SHA>`.
   - `trial`, `gate` and the rest, once a sync PR is open: turn it to a draft and add the same three.
   - `hooks`: the line says the update would change an agent's hook file, so the person reads what the new hook
     does and runs `shepherdr update` once themselves. A yes in the chat isn't enough: the run never writes an
     agent's config.
2. Open or update the `sync-blocked` issue in plain words: which patch or gate, what broke, what you tried. Add
   `--issue <n>` to the hold the first time.
3. `git reset --hard <start>`, then step 7.

A later run held by the same record carries on from it: a `draft` from its pushed head
(`git fetch origin sync/<tag>`, then `git reset --hard <head>`), a `conflict` by redoing the same merge with the
issue's notes. Turn its draft back with `gh pr ready <pr> -R dmalis/shepherdr` before step 5. A newer release held
by the same blocker moves the record there.

**The 24-hour question.** `fork/bin/sync held` marks a record `due` when it has held for more than 24 hours with no
answer. Then, once per blocker:
1. `fork/bin/sync hold --blocker <it> --asked`, before you ask.
2. Ask with your question tool: "Wait for the fix", or "Install `<tag>` without `<patch>` for now". Stay open for the
   answer.
3. `fork/bin/sync hold --blocker <it> --answer "<their answer>"`.
4. Without the patch: revert it on the sync branch and remove its `fork/patches/<n>.json`; its issue says "paused
   since `<tag>`"; carry on from step 4. The hold patch (`test_hold_patch.py` in `fork/patches/19.json`) never goes:
   install refuses a candidate without it.

### Before a release is selected

`preflight`, `baseline` and `select` can be held before there is a release to record. Nothing was written, so there
is no hold: tell the person with `shepherdr-task alert "<what, a few words>" --body "<why>"`, add it to the open
`pipeline` issue in fixed words unless it already says so, then step 7.

## Schedules

- "Upstream sync" runs at 06:00 and 18:00. A sync of an upstream release merges into `main` once its checks pass.
- "Install each merge" runs each time a task in this space is merged: our own merges merge right away, without
  waiting for CI, and install right away; CI on main reports after, and no run waits for it (CI after the install).
  Merges that land during an install fold into one run after it, not one each (the schedule's `--fold`); a run whose
  agent has been gone 30 minutes no longer holds them, and the next run's brief names it (#739). Its health
  check also reads the web app and shepherdr-task. Its `--check fork/bin/install-check` ends a merge with nothing to
  install before an agent starts (main installed, only files that install nothing, a tip quarantined or held, a run
  holding the lease, which gets the merge in `pending`); a red CI result nobody was told of still starts a run. A
  `--gap <minutes>` (the person's setting) lets one run start at most that often, the merges between in one run.
