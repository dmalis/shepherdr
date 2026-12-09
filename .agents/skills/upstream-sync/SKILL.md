---
name: upstream-sync
description: Install this fork's merged work on this machine, and handle an install that is held or rolled back. Use for the "Install each merge" schedule's runs, or when an install is held. Upstream's releases no longer come in; the upstream-releases skill reads them.
---

# Installing our merges

The procedure for one "Install each merge" run. The skill keeps its old name: it once also took upstream's
releases, which this fork stopped doing on 2026-12-01 (AGENTS.md: "The aim"); the numbered steps below keep their
numbers, since `tools/install-merged` names them. AGENTS.md's rules apply throughout; `docs/specs/sync-pipeline.md`
is the reference for why each check exists. You decide, and `tools/pipeline` checks: every step that reads or writes
the install's state, git refs or GitHub goes through one of its subcommands. The run ends in exactly one outcome:
**nothing new**, **installed**, **held**, **rolled back** or **unknown**.

**The script walks it.** From this run's worktree: `tools/install-merged --run <this task's key> --folder <this
space's folder> --title "<the merged task's title, from Set off by>" --channel insiders`. It calls the steps in their order
([Install merged](#install-merged)), and writes `--says` from the merged tasks' own summaries, a fix waiting on a
device check as "not seen on a device yet". It prints one JSON line, by `outcome`:

| `outcome` | Do |
|---|---|
| `done` | Run each command in `before`, then `command` exactly as printed (step 7.5). The run is over. |
| `again` | Run `command` at once (a step waits, or a call ends after 7 minutes; the state keeps the place). |
| `agent` | The step `at` needs you: `line` is that step's own JSON line, `do` says what to do, from the steps below. Then do as `then` says: call the script again, or with `--from finish`. |

Only an `agent` outcome needs the steps below; a run that ends `done` needs nothing else. Never move on from an
`agent` outcome without its `do`.

**Which Shepherdr it installs.** Since the switch-over (docs/specs/channels.md, "The switch-over") the schedule
installs only Insiders: its saved check is `tools/install-check --channel insiders`, every call above and below
takes `--channel insiders` (`tools/install-merged`, each `tools/pipeline` step), and the script carries it into the
commands it prints. Stable stays on its install tag and is never updated by a run. With `--channel insiders`:
- The state is Insiders' own, in its root: its baseline is the commit of its healthy release (none before its first
  install, which installs main's tip), and its holds, quarantine and tags are its own.
- `install` clones the fork into Insiders' root the first time, checks the candidate out there and asks the
  candidate's own runner (`update-shepherdr <run> --channel insiders --source <it>`). A `held` with kind
  `permission` means the person hasn't allowed this schedule for Insiders: they run it themselves, from a terminal of
  their own, with the candidate's own executable, never a bare `shepherdr` (it may be Stable's, which has no
  `insiders` command): `python3 <a checkout of main's tip>/bin/shepherdr insiders allow "Install each merge" --folder
  <this space's folder>`; hold it ([Held](#held)) and never run that command for them.
- `health` reads the runner's outcome, `current` naming the candidate's release that passed its activation (its
  service answered as Insiders on its port), and Insiders' `shepherdr doctor`.
- `rollback` asks again for the last healthy release (its installer already points `current` back when the
  activation fails). It reads Insiders' own record (`installed.json`) again first: a run whose installer finished an
  earlier release itself goes back to that one, and says "Insiders still runs: <its title>". Only when no release was
  ever healthy is there nothing to go back to: the candidate is quarantined and the next merge installs again.
- `baseline`: Insiders' own record is the one record of what it runs. A release its installer marked healthy, other than
  the recorded baseline, is taken (`adopted`, with `says`) only when a recorded install run of Insiders activated it
  and passed doctor on it, and it isn't quarantined or in the broken record (Insiders can mark it before the pipeline
  saves its baseline). Otherwise `held`, saying what was found: "Insiders still runs <title>, which failed at <step>
  and is quarantined", or "Insiders runs <title>, which no recorded install run activated and passed doctor". Find
  out where it came from before adopting it. The first, with no install of yours under way, is the person's to settle:
  tell them `tools/pipeline settle-failed --channel insiders` (`--dry-run` first); never run it yourself.
- Its scheduler runs through `current` and moves to a new release by itself; the activation's `scheduler --ensure`
  replaces one an older release started by its own path. Never restart it by hand.
- Its tags are `insiders-<version>-<n>`, counted among Insiders' own: a run never takes a number from Stable's
  `ours-*` sequence.
- **It reports nothing to Stable.** Step 7.1's `tools/pipeline issues` and `tools/found installed` and step 7.2's
  `tools/found` sweep say what Stable has and hand work to Stable's Assistant, so an Insiders run does none of
  them (the script skips them; `sync issues --channel insiders` says so and writes nothing; its check doesn't wait
  on a Feedback post). No "Live since" comment, no Triage close, no device check, no word to the Feedback page. A
  Stable issue closes only after Stable receives its fix. The run's `--told` words say "New on Shepherdr Insiders".
- Never stop, restart or reinstall Insiders by hand: `shepherdr-insiders` is a live session, as `shepherdr` is.

**The first Insiders install** is this same run, once, at the switch-over (docs/specs/channels.md, steps 3 and 4). The
person has allowed the schedule, from a terminal of their own, with the merged candidate's own executable (Stable's
installed `shepherdr` has no `insiders` command): `python3 <a checkout of main's tip>/bin/shepherdr insiders allow
"Install each merge" --folder <this space's folder>`. The Assistant then starts the schedule with "Run now", which
doesn't read the saved check; the check (`tools/install-check --channel insiders`) reads an empty record as work
("No install is recorded yet") for the scheduled runs after it. The run is:
1. `tools/install-merged --run <this task's key> --folder <this space's folder> --title "<title>" --channel
   insiders`. Preflight and `baseline` record the channel's empty baseline (no commit, nothing to roll back to);
   `settle` pins `origin/main`'s tip (no rehearsal) as the candidate.
2. `install` clones the fork into `<root>/source`, has the candidate's runner check this run (`--check`) and starts the
   install (`--no-wait`); `health` waits for the runner's outcome, then checks `current` names the candidate's
   release, which passed its activation (the service answered as Insiders on 127.0.0.1:7789, the scheduler and the
   core), and Insiders' `shepherdr doctor`. A pass pushes `insiders-<version>-1`.
3. A failed first install is quarantined with nothing to go back to: `rolled-back`, held for the next merge.
4. Step 7 without 7.1's issues and Feedback steps and without 7.2's sweep: `finish`, then the `ready --told` it
   prints.

## Calling tools/pipeline

- Run it from this run's worktree. Every subcommand except `public-check` and `held` takes `--run <this task's key>
  --folder <this space's folder>`; the steps below leave those out.
- It prints one JSON line. `ok: true` (exit 0) means the step passed. Otherwise `why` says what it found and
  `outcome` says what to do:

| `outcome` | Do |
|---|---|
| `wait` | Call the same step again at once. One call waits at most 9 minutes; the state keeps the clock. The step reads GitHub itself, once a minute: never poll or watch GitHub by hand in between. |
| `held` | The run is **held** at the gate it names (`kind`, `gate`): [Held](#held). |
| `failed` (install) | The update failed: run the step `next` names (`health` anyway, which leads to the rollback, or `rollback`). |
| `rollback` (health) | Run `rollback`. |
| `unknown`, `broken` | Stop moving anything: go to step 7. The lease stays, so the next run resumes or the person looks. |
| `nothing` | Another run owns the lease and is open: go to step 7. |
| `again` (finish) | Merges came in while this run owned the lease: [Install merged](#install-merged)'s step 3 (`settle`). |
| `refused` (public-check) | Rewrite the text in fixed words, without the problems it names, and check again. |
| `stop` | A step came out of order or a fact is missing. Do what `why` names first. If this run can't, go to step 7. |

**Every wait on GitHub is gentle.** GitHub's request limit is one budget for every task and install on the account.
A wait on GitHub is `tools/pipeline`'s own loop (one call a minute). Never `gh run watch` without `--interval 60`,
`gh pr checks --watch`, or a loop of `gh run list` or `gh api` of your own.

- Text for GitHub (issues, comments) is written to a file in your scratch folder, never the repo, and passes
  `tools/pipeline public-check <file>` before `gh … --body-file <file>`. Outcomes are told in fixed words from the JSON
  fields: never paste installer output, log lines, paths or host names.
- Name the repo on every `gh` call: `-R dmalis/shepherdr`.

## 1. Preflight

1. Note the worktree's HEAD before you change anything: it is the run's **start**, which held runs reset to.
2. `tools/pipeline preflight --pending "<the merged task's title, from Set off by>"`. It checks the repo and the
   machine and takes the run's lease. `nothing` (or `broken`) with `pending: true`: the merge waits for the lease's
   owner, who installs it. Go to step 7 (it ends `--nothing`).
3. `resume` set: an earlier run stopped mid-way. `resuming` names its `path`, `candidate` and phase. Carry on from its
   phase, never from the top:

| `resume` | Carry on with |
|---|---|
| `settled` | [Install merged](#install-merged)'s step 3: `settle` pins main's tip again. |
| `installing` | Step 6's `install <candidate>`: it reads the outcome of the update already asked for, and never asks twice. |
| `installed` | Step 6's `health <candidate>`. |
| `rolling-back` | Step 6's `rollback`. |
| `selected`, `branch-pushed`, `tried`, `merged` | A run of the retired "Upstream sync" stopped there. **Close it out:** leave its state as it is (no `finish`, which refuses these phases, and no other `tools/pipeline` step). Note its phase and release on the open `pipeline` issue (after `public-check`), alert the person with `shepherdr-task alert "A retired sync holds the install" --body "<its release and phase>"`, and end this run with `shepherdr-task ready <this run's key> --folder <this space> --told "<the same, in plain words>"`. Installs wait until the person or the Assistant clears that state. |

## 2. Decide

`tools/pipeline baseline`. The first run of all is refused with "no baseline is recorded yet": run `baseline
--capture` once. A `held` here means the install folder moved since the last install (someone installed by hand):
[Before a release is selected](#before-a-release-is-selected). When the person installed it themselves (ask the
Assistant), `baseline --adopt <the SHA the held line names>` takes their install as the baseline: it must be on the
fork's main and the build installed.json names, whole and clean, and its shepherdr-task must answer.

## 3–5. Taking a release (retired)

Upstream's releases no longer merge into main: `select`, `trial` and `merge` belong to the retired "Upstream sync"
schedule, and no run calls them. A new upstream release is read and filed as issues of ours (upstream-releases
skill).

## 6. Install

1. `tools/pipeline install <candidate>`. It checks everything before the install folder moves, and asks for the update
   through `shepherdr-task update-shepherdr`. Never run `shepherdr update` or touch the install folder yourself. A
   `held` with kind `permission` is the schedule not yet allowed to update: hold it ([Held](#held)); finish then tells
   the person the version is ready to install.
   It also sets the install's watchdog timer (`timer` in the state): if this run dies or stalls with the install
   open, the timer acts on it 20 minutes on with these same steps while this run is open, and alerts the person
   (`watchdog` in the state says what it did). Never set, start or remove that timer yourself; it removes itself once
   no install is open. The install's line says whether it was set (`timer`); `failed: …` goes in the run's report: a
   stall then waits for the schedule's next run. A step refused with `wait` because "another install step holds the
   install" is the watchdog finishing it: call the step again a few minutes on, and go on from the phase it left.
   Once it reaches a final phase it lets go of this run's lease, so a step then refused with "doesn't own the lease"
   while `watchdog` in the state names this run means the watchdog finished the install: report what it did and
   finish. Merges that came in meanwhile keep the lease with this run: finish then says `again`, and you install them
   as usual. A `rolled-back` whose rollback record says `untouched` moved nothing and quarantined nothing: the
   candidate may be installed by the next run.
2. `tools/pipeline health <candidate>`. Pass: **installed**: the candidate is the new baseline, its `ours-*` tag
   (Insiders: `insiders-*`) is pushed, and the held records it carries are over (`held_over`).
3. `rollback` (health said so): back to the baseline, verified by health on it. `rolled-back`: the failed commit is
   quarantined; comment `report` (after `public-check`) on the open `pipeline` issue, or open one. Its `mcp`, when
   there, names each MCP registration the update changed (agent, scope, name), which the rollback leaves as it is,
   with its state and what to do (present: nothing; missing: add it back from the backup; unsure: compare with the
   backup). Give the person those lines and the owner-only file `mcp_file` names, in their chat only. Never open that
   file to paste from it: no command, argument or value of a registration goes into chat, a log or GitHub, since they
   can hold keys.

## 7. Finish and report

1. After a healthy Stable install (never Insiders': "Which Shepherdr it installs" above):
   `tools/pipeline issues <candidate>`. It reads our open issues and merged pull requests
   once and writes only what is still missing; it never rewrites an issue's body. Never comment "live", close an
   issue or edit a pull request's `Part of #n` by hand: a pass it got wrong is a bug in `tools/sync/issues.py`, fixed
   there with a test. What it does, so you can read its line:
   - **Live:** an open issue whose own pull request this install brought gets one comment, "Live since `<tag>`
     (#m)", with a hidden mark so the next install doesn't say it again.
   - **Closes only a linked fix:** an issue closes as completed only when Triage's fix linked to it (`.triage.json`
     in shepherdr-task's store) runs at the candidate. It is read again first: one reopened or edited after that merge,
     or waiting on a device check, is left open (`left` in the line, with why). Nothing closes because the patch list
     names it; the person closes the rest. `triage_links: "unreadable"`: Triage's record couldn't be read, so
     nothing closed.
   - **Fixed upstream:** an open `fixed-upstream` issue from the sync days that the install no longer carries gets
     "Fixed upstream in `vX.Y.Z`; ours was dropped", once, and stays open for the person.
   - **Which issue a fix is part of:** its pull request's `Part of #n`, else the patch files its merge commit
     changed (`docs/specs/patches/<n>.json`, plus the `umbrella` a patch file names), else its owner: the one carried patch
     whose line lists every Shepherdr file it changed (`inferred` in the step's line; a file no patch lists, or files
     that leave more than one patch, infer nothing). A pull request whose body lacked the line gets it added (`linked`
     in the step's line). The fork check fails a pull request that changes a patch file without its `Part of #n`, so
     these are rare.
   - **A fix only a device can confirm** (its issue has a "Device check:" line, fork-patch skill: "Done means"): the
     step labels it `device-check`, its line says "not seen on a device yet", and `device_checks` in its line lists
     each one's check. Put each in `--says`, never calling it fixed: "not seen on a device yet: please check <that
     check>". When `finish` says `again`, keep these lines: the last healthy round's `--says` carries every round's.
     Only the person's confirmation takes `device-check` off; no install does.
   - **`unlinked` in its line:** a pull request that changes Shepherdr (any file outside `AGENTS.md`, `tools/`, `docs/specs/`,
     `.agents/`, `.claude/skills/` and the issue forms) and has no issue: none in its body, by a patch file or by a
     single owner. It gets one now (fork-patch skill, step 1), labelled `patch`, its body "What it does: … Try it: …"
     from the pull request, and the issue's link commented on the pull request. It stays open until a
     `docs/specs/patches/<n>.json` names it.
   - **`outcome: wait`:** GitHub refused a read or a write: call it again; it writes only what is still different.
     `--dry-run` writes nothing and shows each comment (`comments`), to check a pass before it runs.
   - **The Feedback page learns what this machine carries:** `tools/found installed <candidate>`. It reads the
     patch list at the candidate, takes each issue's "Device check:" line as its Try it words, and tells shepherdr-task
     (`shepherdr-task feedback --installed <candidate> --issues …`), so each problem filed on one of those issues says
     On this machine. `said.ignored` in its line: the install recorded another build, or none; nothing changed, and
     the run carries on. A `false` `ok` is noted in `--says`'s words only as "the Feedback page wasn't told".
2. Every Stable run, whatever its outcome (never an Insiders run): `tools/found`. Each new issue the Feedback page (or a chat yes) posted on
   our repo is handed to this space's Assistant once, and one not taken yet is sent again (AGENTS.md: "Every post
   becomes work here, once"). Its line's `pending` ones wait for the next run; nothing more to do here.
3. `tools/pipeline finish` (an install adds `--says "<what's new, plain words>"`). It checks the worktree and lets go
   of the lease when the phase is final.
4. `outcome: again`: go to [Install merged](#install-merged)'s step 3. No run waits for CI after its install
   (an open run would hold back the next install): `finish` gives the `command` at once. Never read or watch
   GitHub's runs yourself (`gh run list`, `gh run watch`, `gh api`). `tools/pipeline ci` and `finish --wait-ci`
   stay for a person who asks to wait on one, and no step calls them.
5. Run each command in its `before` (an alert for an unknown outcome), then its `command` exactly as printed: a
   `shepherdr-task ready … --nothing` or `--told "…"`. Never `ready --summary` or `--pr`: an install run has no pull
   request of its own.

The `--told` words go to the person, who doesn't code: what's new for them; what waits and why; or what failed. Name
each issue by what it is, its link after: "the install step's terminal check (#25)". A held record the person
already heard of ends `--nothing`.

## Install merged

A task merged in this space, and our main installs right away. No trial runs, and nothing waits for CI. The steps, as
the script calls them:

1. Step 1, preflight (`settled` resumes at this section's step 3).
2. Step 2, `tools/pipeline baseline`.
3. `tools/pipeline settle`. It pins origin/main's tip now, with no waiting:

| `path` | Do |
|---|---|
| `nothing` | main is installed, or its tip is quarantined or already held (`why`). Step 7. |
| `skip` | Only files that install nothing changed. Step 7. |
| `install-merged` | Step 4. |

4. `rehearse: true` in its line: the tip changed the pipeline's own code. In this worktree, `git checkout --detach
   <candidate>`, then `tools/rehearse <candidate> --own-code` (background; read its last line; it takes minutes).
   `PASS` records itself. `FAIL`: **held** (`--blocker main-rehearsal`, below). Then go back with
   `git checkout -`.
5. Step 6 with the `candidate`: `install`, `health`, `rollback`. No trial and no main's checks: `install` takes
   them as this path's.
6. Step 7. `finish` says `again` when merges came in meanwhile: back to this section's step 3. A healthy install
   with `--says`: what's new for the person, from the merged tasks.

**CI after the install.** Nothing waits for it. Shepherdr itself watches main after each merge, and tells this
space's Assistant once when it goes red, with the failing check, to open a fix task. A later run's `settle` reads
main's runs once (no waiting) for the installs without a verdict: a pass moves the recovery point (the last install
CI passed), and a red one or one that never ran is told once in that run's `--told` words (Shepherdr's notice may
have told a red one first: nothing here can see that it did). Never roll back on red CI. Go back to the recovery
point only when the person asks, with `tools/pipeline recover --run <key> --folder <space>` from an open run's own
terminal (after its finish too; a free lease is taken and let go): it checks first and moves nothing on a refusal (a
done run is refused: the schedule's next run recovers), holds the install, asks the update from the run's terminal
and runs health on the recovery point; `rolled-back` makes it the baseline and quarantines the install it left,
`broken` is as for rollback. Post the words `finish` gives as they are: never add commit hashes, waits or verdicts of
your own.

## Held

1. Record it: `tools/pipeline hold --blocker main-<the gate it names> --tag <the release in settle's line> --sha <its
   sha> --kind <kind, as the line says> --head <candidate> --line "<one sanitized line>"` (`main-rehearsal`,
   `main-hooks`, `main-permission`, ...). A `hooks` hold means the update would change an agent's hook file, so the
   person reads what the new hook does and runs `shepherdr update` once themselves. A yes in the chat isn't enough:
   the run never writes an agent's config.
2. A gate that is the pipeline's own (`main-rehearsal`) goes on the open `pipeline` issue, in plain words: what
   broke, what you tried. The next merge is the fix: no other issue and no question to the person.
3. `git reset --hard <start>`, then step 7.

### Before a release is selected

`preflight` and `baseline` can be held before there is a candidate to record. Nothing was written, so there is no
hold: tell the person with `shepherdr-task alert "<what, a few words>" --body "<why>"`, add it to the open `pipeline`
issue in fixed words unless it already says so, then step 7.

## Moving Stable

Stable moves only by a run of its own, never by "Install each merge" (docs/specs/channels.md, "Phase 2"), and every
such run needs the developer's yes for that one run. The run is Stable's install step (no `--channel`):
- **Up to an Insiders tag:** `tools/install-merged --run <key> --folder <space> --promote <insiders-tag> --e2e <the
  end-to-end run's out folder on that tag's commit>`. Promote's gates hold it in words (`held`, gate
  `promote-gates`): Insiders' healthy hours on that commit (`channels.promote_hours`, 48 unless the developer set
  less), while `channels.promote_e2e` is on a report of the runner's whole run on that commit with every setup
  passed, and the rollback proven by promote itself on a scratch root (gate `promote-rollback`). Hold it ([Held](#held), `--blocker main-promote`) and tell the Assistant what is missing; never lower a gate
  yourself.
- **Back:** `tools/install-merged --run <key> --folder <space> --back` takes Stable to the install before its last
  promote, its task records kept by the fenced down steps.
- **Main** (only the one-time "Move Stable up to main", which hasn't happened yet): the same run without either
  flag, with `--sha <the commit its brief pins>` when the brief names one. Once Insiders is installed, its settle needs
  the developer's yes for main naming this run and that exact commit (`allow-stable main --run <key> --sha <commit>`,
  as its hold says), and installs only that commit. After the hold, `--from finish` ends the run held.
- **The developer's yes:** a `held` with gate `developer-yes` names it: `tools/pipeline allow-stable
  <insiders-tag|main|back>` (main with its `--run` and `--sha`), run by the developer from a checkout of main in a terminal of their own outside Herdr. It
  refuses an agent's terminal: never run it, and never ask the person to paste its output. Hold the run
  (`--blocker main-permission`), tell the Assistant the exact command, and end; the run is started again once they
  have given it.
- **The yes from a card:** for a promote, a held run at `developer-yes` with every other gate passed has recorded
  its request (`yes_wanted`), and the developer sees one card under Needs you with Approve and Not now
  (docs/specs/channels.md, "The yes from a card"). Approving it starts the held run again by its own resume; you
  do nothing different, and never answer the card or call `allow-stable-card` yourself: it refuses an agent. A
  run started again with no card or yes still ends held with the terminal command.

## Schedules

- "Install each merge" runs each time a task in this space is merged: our own merges merge right away, without
  waiting for CI, and install right away; CI on main reports after, and no run waits for it (CI after the install).
  Merges that land during an install fold into one run after it, not one each (the schedule's `--fold`). Its health
  check also reads the web app and shepherdr-task. Its `--check "tools/install-check --channel insiders"` ends a
  merge with nothing to install before an agent starts (main installed, only files that install nothing, a tip
  quarantined or held, a run holding the lease, which gets the merge in `pending`); a red CI result nobody was told
  of still starts a run. A `--gap <minutes>` (the person's setting) lets one run start at most that often, the merges
  between in one run.
- "Read upstream releases" reads each new upstream release and files what is worth taking (upstream-releases skill).
- "Upstream sync", which took each upstream release into main, is retired.
