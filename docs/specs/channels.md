# Stable and Insiders: two Shepherdrs side by side

Part of [#848](https://github.com/dmalis/shepherdr/issues/848), a sub-issue of the core rebuild
([#850](https://github.com/dmalis/shepherdr/issues/850)). First in milestone "4 · Core rebuild".

**The developer's words (2026-12-01):** continuous development: every merge installed and used, while their other
projects' work runs on a version that doesn't change under them. "I prefer the VS Code idea, or however the industry
works: they have stable and other releases."

**The shape, after ten design rounds (the Assistant's call):** VS Code's Stable and Insiders live side by side because
every path either one writes comes from one product root (its `dataFolderName`), not from isolating them. Shepherdr
gets the same, in two phases:
- **Phase 1, built now:** one root for everything Shepherdr writes, named by one variable and resolved only by
  `layout.py`. Insiders is a second install under its own root, on the Linux dev machine, running only the notes test
  project, and it takes every merge. **Stable is frozen at its install tag** and keeps running its old code: Insiders
  needs nothing from Stable's side. Same `HOME`, same sign-ins, no isolation layer.
- **Phase 2** (its section at the end): part 1, built, moves Stable up by promote and back, on the developer's yes
  for each run; part 2, later, moves projects between channels.

## Words

- **Channel:** one whole Shepherdr install on a machine, with a name: **Stable** or **Insiders**, as VS Code's Stable
  and Insiders.
- **Root:** the one folder a channel's places all come from. Stable has none and keeps today's places.
- **Notes test project:** the throwaway project Shepherdr's own end-to-end work runs in. In phase 1 it is the only
  project Insiders runs.
- **Stable's old code:** whatever install tag Stable is on, from before this change until the Assistant installs a
  newer one. Nothing in phase 1 relies on it knowing about channels.

## Phase 1

### Stable stays where it is

- **Stable takes no merge.** "Install each merge" (the one schedule that installs since upstream's releases stopped
  coming in, #849) installs only into Insiders from now on. It loses Stable's permission to update Shepherdr (`may_update` off), so Stable's old code never adds its updater to a
  run's brief; its Insiders installs go by Insiders' own permission (below).
- **Stable moves up only at the rebuild's checkpoint** (docs/specs/rebuild.md, Part 5), by phase 2's promote. The one
  exception is a fix the developer asks for: the fix alone, cherry-picked onto Stable's own install tag (never a
  `main` tag that carries rebuild layers), first proven on a throwaway copy of that tag (`install --root <scratch>`
  with the fix, its tests and a health check), then announced and installed with today's install step at night, when
  no Stable task is working.
- **Insiders needs no change on Stable's side.** Its installer, runner, pipeline steps and checks all come from the
  commit being installed (below), and every check of a project's channel, the guard's sessions and the tailnet share
  by port reach Stable only when Stable is installed at a tag that has them. Until then each phase 1 rule says what
  holds on Stable's side without it.

### One root for everything Shepherdr writes

**`SHEPHERDR_ROOT=<folder>`** names a channel's root. **`layout.py` is the one place that turns it into paths.** With
the variable set, every place Shepherdr writes is under that root:

| Place | Stable (no root: today's, unchanged) | Under a root |
|---|---|---|
| install folder (the code, hooks, web app) | `~/.local/share/shepherdr` | `<root>/current`, a link to `<root>/releases/<commit>` |
| commands (`shepherdr`, `shepherdr-task`, the helpers) | links in `~/.local/bin` | `<root>/bin`, links into `<root>/current` |
| config, data (task store, artifacts, secrets, worktrees), state (service, browsers), cache | `~/.config/shepherdr` and the rest, `SHEPHERDR_HOME` and `XDG_*` honoured as today | `<root>/config`, `<root>/data`, `<root>/state`, `<root>/cache`, as `SHEPHERDR_HOME=<root>` puts them today |
| Herdr app home (questions, attachments) | `~/.config/herdr-app` (`HERDR_APP_HOME` honoured) | `<root>/herdr-app` |
| herdr-core templates Shepherdr writes (herdr-core reads one folder per account, so this one stays shared) | `~/.config/herdr-core/templates`: `worker.md`, `shepherdr-<role>-<id>.md` | the same folder, every name prefixed: `insiders-worker.md`, `insiders-<role>-<id>.md` |
| task temp folders and their sweep | `/var/tmp/shepherdr` | `/var/tmp/shepherdr-insiders` |
| new tasks' worktrees | `<data>/worktrees` (or `tasks.worktree_root`) | `<root>/data/worktrees`; a `tasks.worktree_root` outside the root is refused in words |
| the old `~/.herdr` place (move, heal, roll back) | `~/.herdr` | none: a root has no old data and never touches `~/.herdr` |
| channel marker | none (Stable) | `<root>/channel.json`: `{"channel": "insiders"}` |

A new variable, not `SHEPHERDR_HOME`: a person who set `SHEPHERDR_HOME` today keeps their install folder where it is.

**The root is chosen first:** `shepherdr` and `shepherdr-task` pick their root as the first thing their entry point
does, before any startup code (layout or rename maintenance, a store open) runs. Code run from
`<root>/releases/<commit>` takes the root it sits in, checked against `<root>/channel.json`; a checkout given
`--channel insiders` takes Insiders' fixed root, checked the same way. Never the environment: a `SHEPHERDR_ROOT` that
disagrees, or a missing marker, is refused before anything runs. So `<root>/bin/shepherdr uninstall` from a plain
shell acts on Insiders, the candidate's runner never runs Stable's maintenance, and Stable's commands never act on a
root. The variable alone counts only for a checkout or a test without `--channel`.

**A root has no old data:** under a root, every legacy import, move and heal returns at its entry before it touches
anything: `layout.migrate`, `heal` and `heal_back`, `rename.migrate`, `Store.migrate()` (the old task list in a
repo's `.git`), and the scheduler's maintenance round. A `test/test_repo.py` rule fails on a legacy entry without the
`layout.is_root()` check.

**Insiders' templates are safe from Stable's rename pass:** Stable's old code rewrites the old names of its commands
in every template in herdr-core's shared folder. No template Insiders writes contains a name that pass
rewrites: a test runs every Insiders template through the rename pass's own rewrite and expects it unchanged, and the
install step runs the same check on every `insiders-*` file in the folder, edited ones too, before it swaps `current`.
A rewrite would only turn an old name into its new one anyway, which is harmless.

**The same root everywhere:** `layout.py` already writes its paths into the shell (`layout.SH`) and into the one-file
helpers (`layout.PY`, `bin/sync-shared`), and `core/paths.js` reads them for the service and the web build. Each gets
the root's rows above, so Python, shell and TypeScript resolve the same place from the same variable.

**A check holds it:** a `test/test_repo.py` rule fails on any code outside `layout.py`, `layout.SH`, `layout.PY`,
`core/paths.js` and the installer's table that builds a Shepherdr path or name by hand: `~/.local/share/shepherdr`,
`.config/shepherdr`, `.local/state/shepherdr`, `.cache/shepherdr`, `.config/herdr-app`, `herdr-core/templates` or a
template name, `/var/tmp/shepherdr`, `.herdr`, or `~/.local/bin/shepherdr…` (`service/feedback-machines.ts`'s `RUN` among today's). The paths it finds today
move behind `layout.py` in this change. Another machine's paths (reached over `hc exec`) are Stable's by definition and
keep their shell lines, named in the rule's allowlist.

**Its processes keep the root:** every process a channel starts gets its root and session from `layout.channel_env()`
(`SHEPHERDR_ROOT`, `SHEPHERDR_SESSION`, `HC_SESSION`, `HERDR_APP_HOME`), and its own commands first on `PATH`. An agent
starts through the person's shell (`launch.in_shell`, `$SHELL -ic`), whose profile may put `~/.local/bin` first again,
so `in_shell` puts the channel's commands folder first after the profile has run. Shepherdr's own commands are run by
their path in the channel's commands folder, never looked up on `PATH` (the scheduler, the service's helpers); a
`test/test_repo.py` rule holds that too. With no root, nothing changes: Stable's own processes, on any code, get
today's names.

### Insiders

Under `~/.local/share/shepherdr-insiders` (its root), on the Linux dev machine only:

| | Stable | Insiders |
|---|---|---|
| version | its install tag, frozen | every merge to `main` |
| install folder | `~/.local/share/shepherdr` | `<root>/current` |
| herdr-core session | `shepherdr` | `shepherdr-insiders` (its own core, state, machine links: herdr-core keeps each session's apart) |
| service | `shepherdr.service`, port 7788, on the tailnet as today | `shepherdr-insiders.service`, port 7789, on 127.0.0.1 only |
| task store, worktrees, settings, secrets, artifacts, browsers | today's | under `<root>` |
| scheduler | Stable's `shepherdr-task` | Insiders' own, from `<root>/bin`, on Insiders' store |
| projects | everything but the notes test project | only the notes test project |

**Shared, as they are today:** `HOME`, the account's sign-ins and agent config (`~/.claude`, `~/.claude.json`,
`~/.codex`, gh's config, `~/.gitconfig`, `~/.ssh` and the SSH agent), the agents' and herdr-core's programs. One sign-in
refresh serves both. Nothing runs with a changed `HOME` (AGENTS.md's hazard).

**What Insiders' install does not do** (`shepherdr install --channel insiders`, which sets the root, the session and
port 7789, and writes the marker): it writes no hooks, MCP registration or other line into the shared agent config,
runs no rename migration, makes no links in `~/.local/bin`, adds no Herdr button, shares nothing on the tailnet, copies
itself to no machine, and moves no old data. Its uninstall removes only what is under its root and its own unit. One
check, `layout.is_root()`, guards each of those steps, install and uninstall alike, and `test/test_channel_install.py` runs an
Insiders install and uninstall against a scratch home whose shared files are read-only.

**Its agents use Stable's hooks:** the hook lines in `~/.claude/settings.json` are Stable's and run Stable's hook
scripts, on Stable's old code. Those scripts already find everything through the agent's own environment:
`shepherdr-task` from `PATH` (Insiders' first) and `HERDR_APP_HOME` (Insiders'), so an Insiders agent's questions and
notes land in Insiders. A test pins that the hook scripts keep reading only those two.

**Its service unit:** written by the installer with `SHEPHERDR_ROOT`, `SHEPHERDR_SESSION=shepherdr-insiders` and
`SHEPHERDR_PORT=7789` (the stock unit's form, its own name). `shepherdr doctor` checks the unit of its own channel.
Under a root the service never shares itself on the tailnet: its sharing loop (`service/main.ts`) doesn't run, and
`doctor` doesn't look for a share; a test runs both with Stable's `/shepherdr` share already present.

**Its own core, and only its own:** before Insiders' service, scheduler or runner makes any herdr-core call, it checks
that the call reaches `shepherdr-insiders`' core: herdr-core's shared `config.toml` pins no top-level `socket` (that
would send every session to one core: refused, nothing changed), no inherited `HC_SOCKET`, `HC_CORE_ID`,
`HC_TERMINAL_ID` or `HC_TERMINAL_SOCKET` crosses (dropped by `layout.channel_env()`), and the core answers with the
id Insiders recorded. **First boot:** when Insiders has no recorded id, its own command
(`<root>/bin/shepherdr insiders core-start`) starts the core after the socket and variable checks, from a clean
environment (only `HOME`, `USER`, `PATH`, `LANG`, `HC_SESSION=shepherdr-insiders`, and the same resolved
`XDG_RUNTIME_DIR`, `XDG_STATE_HOME` and `XDG_CONFIG_HOME` every later call uses), then records the id from that
session's `core.json`; every later call checks it. The runtime guard (`base.home_problem()`) then takes
the app home `layout.py` resolves for the channel as its own, not as a foreign one.

**Not on the tailnet in phase 1:** Stable's old service takes the first `/shepherdr` share it finds on any HTTPS port
as its own (`service/tailscale.ts`'s `served`), so an Insiders share on another port would make Stable report
"already shared". Insiders' service listens on 127.0.0.1:7789 only; the Assistant and the proof reach it there. Phase 1 has no
browser entry: a browser page on 127.0.0.1 is refused as on Stable (no token for a page), so only agents and the
proof use it. A fresh Insiders carries over no spaces or chat history from another core (`legacySession`), and its
Assistants start only in its test folder (`assistantRefused`, at the first message). Its
share comes with phase 2, once Stable runs a `tailscale.ts` that looks only at its own port.

**No other machines:** Insiders' core links none. In Insiders, `shepherdr-task` and the service refuse to add a
machine, never run `--on`, and offer no "Serve from" (the Mac takeover of the address): one check on the channel in
`machines.py` and the service's takeover. `HOME` is the account's, but no Insiders process can reach another machine's
spaces, which is what AGENTS.md's changed-HOME hazard is about.

**Its session is protected:** Insiders' guard counts `shepherdr-insiders` as a live session: no Insiders task
terminal stops, restarts or updates it. Stable's old guard counts it as a throwaway, so until Stable moves up at the
checkpoint, AGENTS.md says it in words: "`shepherdr-insiders` is a live session: never stop or restart it".

**Only the notes test project:** its repo holds `git config --local shepherdr.channel insiders`, set once by setup.
Insiders' home folder is the notes test project's folder, `~/development/shepherdr-test` (`layout.work_home()`, the
service's `WORK_HOME`), not `~`: an Insiders agent in `~` could act on Stable's projects. Its Everything space is that
folder, and it takes work only there and in a task worktree of a repo there: `channel.runs_here(folder)`, asked where
work begins (`add`, `start`, a schedule firing, `newSpace` before it makes any folder, `launch_gate.start()`), refused
in words: "Shepherdr Insiders works only in ~/development/shepherdr-test." A space from before outside it shows "This
project runs on Stable" in its message box's place. Stable keeps `~` as its home folder. Stable's old code has no such
check: on Stable's side the notes test project simply has no space
and no schedule (the switch-over makes sure), and Stable refuses it in words only once it moves up at the
checkpoint. Insiders' new task branches are checked against the repo's existing refs, so they never take a branch name
Stable's tasks have.

**`shepherdr_task/channel.py`:** the channel's name from the marker, `runs_here`, and the labels the app shows. The
places themselves stay in `layout.py`.

### How Insiders installs every merge

- **Insiders' own permission:** the person allows a schedule to install Insiders with a person-only command
  (`shepherdr insiders allow "<schedule>"`), kept in Insiders' root. It is refused by process ancestry
  (`shepherdr_task/caller.py`): when this process or any above it is herdr-core or an agent's CLI, or carries an
  agent's terminal or guard variables, and when that can't be read (fails closed). So the person runs it from a
  terminal of their own outside Herdr. Before Insiders
  exists it is run as the candidate's own executable (`python3 <candidate>/bin/shepherdr insiders allow …`), which
  makes the root and its marker; Stable's installed CLI never sees it. It allows nothing
  on Stable. A "Run now" of an allowed schedule is how the first install starts while the schedules are otherwise off.
- **The runs are Stable's, the code is the commit's.** "Install each merge" still runs as a schedule in this repo's project on Stable: Stable's old code only runs the schedule. Every step that
  installs comes from the commit being installed: the upstream-sync skill and `tools/` scripts at `main`, and that
  commit's own runner, `python3 <candidate>/mods/tasks/bin/shepherdr-task update-shepherdr <run> --channel insiders
  --source <candidate>` (`self_update.py`).
- **The runner's checks:** the run is a run, in its own terminal, of a schedule Insiders allows: its task and schedule
  rows are read straight from Stable's store files, opened read-only (never through Stable's commands, which may
  save); then, in its own process session with the guard off its `PATH`, it stops Insiders' service and pauses its scheduler while the files change,
  runs the candidate's `bin/shepherdr install --channel insiders --source <candidate>`, and starts both again, also
  when the install failed halfway. It never runs `shepherdr update` and never touches Stable's install folder, checkout
  or unit.
- **Everything the pipeline touches is Insiders':** its candidate checkout (`<root>/source`, a clone of the fork,
  never the Stable install folder's checkout), its install record, sync hold, health probes, the install's outcome,
  and its installed, quarantined and healthy commits (`state.Paths(channel="insiders")`, `Site` from the root). An
  empty record is the first install: no baseline to compare or roll back to. Stable's state stays as it is.
  `tools/sync/channel.py` holds what differs, each piece called from the one place in `install.py` that does Stable's.
  Left out for a channel, since each guards Stable's install folder or agents: the hooks, hold-patch, Triage-pause and
  rehearsal gates (`tools/rehearse` records into Stable's state, so the channel's run would wait on it for ever),
  the sync hold (Insiders syncs to no machine) and the watchdog's timer (its runner always ends, and the next run
  finishes an activation). "Every merge" is every merge that ships something: one that changes only `tools/`, docs,
  skills, CI or tests installs nothing into Insiders' release (the pipeline runs from the space's checkout of
  `main`), so it is skipped as Stable skips it.
- **A runner that dies mid-install** (a reboot, a kill) leaves its outcome "running": the child writes its pid, and
  the next `--status` writes "failed" for a "running" whose child is gone, before anything else, then starts the
  service and scheduler again on a release that passed doctor (`channel_run.start_safe`, as after any failed install:
  both stopped first and seen stopped, since the failed release's activation may have started it, then `current` if
  the record lists it passed, else the installer's way back pointed at first, else nothing starts and its outcome
  says so; seen stopped only on a positive answer, systemd's not-running exit saying inactive or failed and `hc ls`,
  which lists live terminals only, with no scheduler row; an unknown state, a row with no state or an error is not,
  so one still running or that can't be seen stopped is said, and nothing moves or starts) in the
  channel's own environment (the detached runner's, whatever terminal asked),
  taking one look, every step ending within 40 s (the pipeline gives `--status` 60), and adds what really started. A restart that stalls or a `--status` cut off can't leave "running":
  the pipeline rolls back (its install of the last healthy release recovers the root first). A run that died
  before its ask resumes on the channel's own checks (its checkout, the candidate's runner), never Stable's.
- **The core, before any call:** the runner checks Insiders' core (`channel_core.problem`) before it stops anything;
  on the first install it boots the core (`core-start`'s checks) before the candidate's installer, whose activation
  needs it. The service checks the same (`service/channel.ts` `coreProblem`) before every connect. A socket pinned in
  herdr-core's config.toml (its key bare or quoted, one pattern: `layout.pinned_socket`) is refused by both. Activation
  is healthy only when `/api/channel` says the service is on its own core with its jobs on, and the scheduler's check
  (`channel_core.scheduler`, `scheduler --ensure` in the core's clean environment) finds it isn't needed yet (nothing
  at work in a fresh Insiders) or its own record (`.scheduler.json`) names a live scheduler on the release's code: the same
  check Stable's health asks (shepherdr-task's `scheduler.record`); hc taking the launch isn't enough. The core's start environment carries Insiders' `SHEPHERDR_ROOT`,
  `SHEPHERDR_SESSION`, `HERDR_APP_HOME` and its commands first on `PATH`, so every terminal, agent and reader it
  starts is Insiders'. A terminal of Insiders' own core (its `HC_TERMINAL_SOCKET` is that session's socket) passes
  the check.
- **Its commands are bound to its root:** `<root>/bin/<name>` is a small script that sets `SHEPHERDR_ROOT` to the
  root (refusing another one) and runs the release `current` names, so a plain shell never reaches Stable's stores;
  code under `<root>/releases/` whose root lost its marker refuses. A rollback never goes back to a release older than
  the data's layout: `current` stays and says why. Uninstall keeps an `insiders-*` template the person edited.
- **Releases and a `current` link,** as Capistrano and most deploy tools do: the installer writes the whole new
  install into `<root>/releases/<commit>` and marks it complete, then makes `current` point at it in one step (a new
  link at a temporary name, renamed over `current`). `current` always names a whole release: there is no moment
  without one. A release never marked complete (a crash, a reboot) is removed by the next run; one that `current` already names but
  that never passed activation (service and scheduler started, health) is finished by the next run, unless the
  pipeline found it failed, or `current` is pointed back at the last healthy release that passed doctor and both are
  started again; until a first release
  is complete, Insiders has no `current` and nothing of it runs. The commands and the unit name only `<root>/current`.
  The last three releases are kept.
- **Health:** Insiders' service on 127.0.0.1:7789 says it is Insiders (its marker) and names its core's session, and
  `shepherdr doctor` passes for the root. Each healthy commit gets an install tag, `insiders-<version>-<n>`
  (`channel.tag_prefix`), counted among Insiders' own tags and never from Stable's `ours-*` sequence, among which
  phase 2's promote chooses Stable's.
- **Insiders reports nothing to Stable.** An Insiders run skips every step that says what Stable has or hands work to
  Stable's Assistant (`channel.reports_to_stable`): the "Live since" comments, Triage's closes and the device checks
  (`sync issues`), what the Feedback page learns this machine carries (`found installed`) and the Feedback sweep, and
  its check doesn't wait on a Feedback post. Stable's issues close only after Stable receives the fix; the person's
  words from an Insiders run say "New on Shepherdr Insiders". Who sweeps the Feedback posts once Stable's "Install
  each merge" no longer runs is a follow-up (named in the pull request).
- **Its PID checks read the real command line:** a process is Insiders' (or Stable's) scheduler only if its own
  command line is `<python> <shepherdr-task> scheduler` and it began no later than the second its record
  (`.scheduler.json`) was written (`scheduler.alive`), so a reused PID or any process with "scheduler" among its words
  never passes. The dead runner's recovery gives its last look at the record what is left of its 40 s.
- **Rollback, Insiders alone:** a failed health points `current` back at its last healthy release, never below its first
  install (older commits have no `--channel`) and never across a layout its data has moved past (read from the
  commit before anything moves; Insiders is then fixed by the next merge). Stable is never touched.
- **One record of what Insiders runs:** its `installed.json` (the healthy release it names, and which releases passed
  doctor or failed), read and written through its installer's `Root.record` and `Root.save` only. The pipeline reads
  it at `baseline` and again at rollback. A release a run's installer only finished itself (`recover`: activated,
  never doctor) is never gone back to: this reverses #901's call, on Codex's review and the Assistant's call (#848).
  A baseline, first or saved (an older pipeline saved one at activation alone), is taken only once doctor passed on
  it: listed passed, or its doctor run then and passing; a doctor that ran there and failed fails the release
  (`channel.unmark`), and every later baseline step holds on a `current` the record lists failed. When `current`
  names another release (a switch cut short), doctor can't be run on it: the step holds and records nothing. A
  release Insiders' own installer marked healthy, other
  than the pipeline's baseline, is taken and said only when a recorded install run of Insiders activated it and
  passed doctor on it (its `installs`, or its latest `install` with health passed), and neither the quarantine nor
  the broken record says it failed, even after broken is cleared: Insiders can mark a release healthy at its
  activation, before doctor fails. Any other is held with what was found ("Insiders still runs <title>, which failed
  at <step> and is quarantined"; "… which no recorded install run activated and passed doctor"), never guessed to be
  a hand install. A release that failed or is quarantined is never the baseline, recorded or not: the run holds and
  says what it found. When `current` still names it with no run under way (a rollback whose update failed too:
  the 2026-12-04 incident), the developer settles it with `tools/pipeline settle-failed --channel insiders`: the
  unit is disabled, the link alone moves onto the installer's way back once both are seen stopped, named healthy
  and the baseline, and nothing starts until the next merge's install, which enables it again.
- **A failed release is never run, adopted or fallen back to:** its update, health or doctor failing, or its
  quarantine (a refused or broken rollback included), takes it out of Insiders' record as healthy at once, whatever
  happens next: the release's mark goes, `healthy` stops naming it and `failed` lists it (`channel.unmark`). A
  release whose health, a rollback's or a recover's included, passed doctor is listed in `passed` (`channel.passed`),
  and every baseline step brings the record in line with the pipeline's quarantine and installs
  (`channel.settle_record`). The installer's own way back (`way_back`, whose `last_healthy` the pipeline's rollback
  asks too, never a copy) takes only a release whole, marked healthy and listed passed, so never one only activated,
  failed or quarantined. Its next run's recover never finishes (starts) a release `failed` lists: `current` goes back
  from it as from an incomplete one. Before a rollback's or recover's update the pipeline moves `current` off a
  release that isn't healthy onto that way back (`channel.off_unhealthy`): the update runs the baseline's installer,
  which may be older than this rule. When there is no way back to move to, nothing is asked: the rollback holds,
  saying so. With no release that passed doctor there is nothing to go back to: Insiders stays stopped, and the words
  say so, naming its last good release by title when one is listed but can't be gone back to. A release the record
  lists failed is never left running: a runner's `--status` (never `--check`, which stays read-only) stops it
  when no install runs (`channel_run.settle_failed`). The pipeline asks it (`channel.stop_failed`) of the installing
  runner, its own checkout's (`channel.own_code`), never the failed release's or the channel checkout's: either may be
  older, and say it stopped or start it. It asks at every hold of the baseline step or a rollback's, whose words then
  say it is stopped or why it may still run, and at a first failure, which stays unresolved, held with the runner's
  words, until the release is seen stopped. A rollback's hold keeps its words in the state (`channel.unresolved`, gone
  once the phase moves or the ask goes on), and finish tells them, keeping the lease for the retry. So a first
  install that passed activation and then failed doctor stops too. The person's words name the merged task, never a
  commit: "Rolled back: the install of <title> failed at <step>. Insiders still runs: <title>."
- **Its scheduler follows `current`:** it is started as, and re-execs into, the release's `shepherdr-task` by its
  path through `<root>/current` (`layout.through_current`, `base.LIVE_ENTRY`), so its 15 s re-exec check sees the new
  release's code once `current` moves, as Stable's sees its install folder change. One an older release started by
  that release's own path never would: the activation's `scheduler --ensure` replaces it. Chosen over stopping the
  scheduler at every switch, which the runner already does around the files but the installer's own recovery
  doesn't. Stable's start path is unchanged.
- **The first install** is a step of the switch-over, the same runner with `main`'s tip.

### The app says which one you're in

- **Insiders** shows "Insiders" as a neutral chip (it names the install, it isn't a state: no status colour), at the
  top of whatever is on screen: the chat's or task's header, on a phone too. Not the list's top row: at the list's
  narrowest its name, bell and Search leave no room for it without cutting the name. Its tab and installed app are named "Shepherdr Insiders". Settings › About says
  "Channel: Insiders".
- **Stable** shows nothing new until it moves up at the checkpoint; from then on, with Insiders installed, its
  chip says "Stable".
- A project that runs on the other channel shows "This project runs on Stable" (or Insiders) in place of its chat box.

### The switch-over

The pull request carries these as exact commands (`<id>` is "Install each merge"'s id in `shepherdr-task auto list`
in the repo's folder; the Assistant runs them at the switch-over, never an agent's task):
1. Before this change merges, "Install each merge" is turned off and loses Stable's permission to update Shepherdr
   (`may_update` off), and the Assistant waits until no run of it is in flight. Stable stays on
   its install tag:
   ```
   shepherdr-task auto pause <id> --folder ~/development/projects/shepherdr-dev
   shepherdr-task auto edit <id> --folder ~/development/projects/shepherdr-dev --may-update-shepherdr off
   ```
2. This change merges. The notes test project's Stable space has no unfinished task, and its Stable schedules are
   off.
3. The person allows "Install each merge" for Insiders, in a terminal of their own, with the merged candidate's own
   executable, since Stable's installed `shepherdr` has no `insiders` command and the schedule and the project are named:
   `python3 <a checkout of main's tip>/bin/shepherdr insiders allow "Install each merge" --folder
   ~/development/projects/shepherdr-dev` (a person-only prompt). No sign-in is asked.
4. The first Insiders install: a "Run now" of "Install each merge" (a manual run reads no saved check), the runner at
   `main`'s tip; health passes. The upstream-sync skill's "The first Insiders install" writes the run out, whose first
   command is `tools/install-merged … --channel insiders`.
5. Setup marks the notes test project for Insiders.
6. "Install each merge" is turned on again, now installing only Insiders: its saved check is pointed at Insiders'
   install first (written down here, applied only at this step; until then the schedule stays paused):
   ```
   shepherdr-task auto edit <id> --folder ~/development/projects/shepherdr-dev --check "tools/install-check --channel insiders"
   shepherdr-task auto resume <id> --folder ~/development/projects/shepherdr-dev
   ```
   Every run after it is the upstream-sync skill's, with `--channel insiders` (its "The first Insiders install"
   writes out step 4's run).
7. The proof below passes on the real pair of installs.

### Proof

On a throwaway (`test/throwaway.py`-style: a scratch Stable on a pre-change commit and a scratch Insiders root,
throwaway sessions, free ports), then the switch-over's step 7:
1. Both installed side by side, Stable on old code, each service on its own port and core; listing every folder
   outside Insiders' root before and after an Insiders install, update, task and uninstall shows nothing changed
   there, shared agent config and Stable's install included.
2. An Insiders agent's `shepherdr-task`, questions and notes land in Insiders, also with a shell profile that puts
   `~/.local/bin` first and with Stable's old hook scripts; a Stable agent's land in Stable.
3. Each scheduler runs its own store's schedules only.
4. A merge reaches only Insiders, through the runner from an allowed run; Stable's install tag, checkout, files and
   store are byte for byte unchanged (the run's rows only read); a run without Insiders' permission is refused; a
   schedule run's brief on Stable's old code carries no updater line.
5. An install killed at every point, the first one included, leaves `current` on a whole release or absent (first
   install), and the next run removes the incomplete release.
6. `<root>/bin/shepherdr uninstall` from a plain shell removes Insiders only; a `SHEPHERDR_ROOT` that disagrees with
   the marker is refused; the candidate's runner, started from a Stable terminal, runs no layout or rename
   maintenance and leaves Stable's folders byte for byte as they were; the first boot starts Insiders' core and later
   calls check its id; a `config.toml` that pins a socket stops Insiders before any core call; the scheduler starts
   on Insiders' app home; Stable's old installer, template cleanup and rename pass leave `insiders-*` templates as they were, and a fresh
   Insiders Assistant starts through the real core from its `insiders-` template.
7. Under a root, no legacy import or heal runs: an old task list in the notes repo's `.git` is left as it is; Insiders'
   temp sweep never touches `/var/tmp/shepherdr`; a `tasks.worktree_root` outside the root is refused.
8. The notes test project: Insiders takes its work; another project is refused by Insiders in words; an Insiders task
   never gets a branch name Stable's tasks have.
9. In Insiders, adding a machine, `--on` and Serve from are refused, and the reach probe (test_reach's logging fakes
   for ssh, tailscale and hc) contacts no one; Stable's tailnet share is the same before and after, and Insiders'
   `doctor` passes with it present.
10. Insiders rolled back alone; a layout it has moved past refused before anything moved.
11. The chip: screenshots at 390px and desktop width, light and dark.

### Where the code goes

- `mods/tasks/bin/shepherdr_task/layout.py`: `SHEPHERDR_ROOT`, the new rows, `channel_env()`, `is_root()`, and the same
  in `layout.SH`, `layout.PY`; `core/paths.js`. Tests: `test/test_layout.py` (no root: every path as today; every row
  under a root), the two `test/test_repo.py` rules.
- The places that build paths by hand today, moved behind `layout.py`; `launch.in_shell` (commands first);
  `service/feedback-machines.ts`; `spaces.ts`'s template names; `task_tmp.py`'s folder and sweep; the worktree root
  check in `launch.py`; the legacy entries (`layout.migrate`/`heal`, `rename.migrate`, `Store.migrate()`, the
  scheduler's maintenance) and the third `test/test_repo.py` rule.
- `mods/tasks/bin/shepherdr_task/channel.py` and `test/test_channel.py`; `runs_here` at its callers; branch names
  against existing refs; `machines.py` and the service's takeover; `guard.py`'s sessions.
- `bin/shepherdr`: `install --channel insiders` (releases and `current`), `insiders core-start`, the root first in
  both entry points,
  `is_root()` on every shared step, its unit, doctor, `insiders allow`. `service/main.ts`: no sharing under a root.
  `base.py`: the core check and the channel's app home. Tests: `test/test_channel_install.py`, `test/test_channel.py`.
- `self_update.py` (`--channel insiders`, run from the candidate, read-only store rows), `state.Paths(channel=…)` and
  `Site` from the root, the upstream-sync skill's install part, `test/tools/test_install.py`. AGENTS.md's line on the Insiders session.
- `web/plugins/channel/`: the chip, the About row, the Channels page, the other channel's notice.

## Phase 2: projects move, Stable moves up

It builds on phase 1's one root and changes none of it. Two parts:
- **Part 1, built:** Stable moves up by promote, goes back across channels, and takes the developer's yes for each run.
- **Part 2:** moving projects between channels (shepherdr-dev and others: drain, then switch, their chats, tasks, open
  questions, schedules and settings carried over, resuming after a crash). Its first part, the move's records, is
  built ([Part 2: a project moves](#part-2-a-project-moves)); the rest is named on #848: the project's agents started
  again in the other channel on their own conversations, a Settings row, the Mac and other machines with the check of
  the exact tag on the real pair, Insiders on the tailnet, a browser page for Insiders, and asks between Assistants on
  different channels.

### Words

- **Promote:** Stable installs an exact Insiders install tag (`insiders-<version>-<n>`), never main's tip.
- **Back:** Stable returns to the install it ran before its last promote.
- **The developer's yes for Stable:** one use, for one run, given only from a terminal of the developer's own.
- **The yes from a card:** the same yes, given by Approve on one card under Needs you (#1185), for one tag and one
  run. **Yes wanted** is the held run's request for it (`yes_wanted` in Stable's sync state).
- **Moving Stable up** (Settings › Channels, on Stable with Insiders beside it): the two gates' values and their sources.

### Part 1: promote

- **A run moves Stable up:** a schedule run on Stable (Run now only, as the one-time "Move Stable up to main"), its
  brief: `tools/install-merged --run <key> --folder <space> --promote <insiders-tag> --e2e <out folder>`, no
  `--channel`. The walk calls `tools/pipeline promote <tag>` in `settle`'s place; everything after it is Stable's
  install step as for any install: install, health (its own `ours-*` tag on that commit), the rollback to the baseline
  with its down steps on a failed health, "Live since" on the issues it brought, finish.
- **`promote` pins the tag's commit** (phase settled, path `promote`), refused in words with nothing written until:
  1. the tag is on the fork and its commit on main;
  2. Stable's quarantine doesn't list it, and Stable doesn't run it already (then: nothing);
  2a. **up only:** the commit Stable runs is an ancestor of the tag's. A move down would install older code over a
     newer task store without the fenced down steps that keep its records readable: that is a back, never a promote
     (gate `promote-forward`). The same holds for Stable's install of main;
  3. **Insiders' healthy hours:** Insiders ran that exact commit healthily for at least `channels.promote_hours`
     (default 48): from its healthy install in Insiders' own record to the next install begun there (a newer merge
     starts the hours again, as rebuild.md says), or now while Insiders still runs it. A commit Insiders quarantined,
     or a broken Insiders, has none;
  4. **the end-to-end run,** while `channels.promote_e2e` is on (default): the runner's report (`--e2e <out folder>`)
     names that commit with nothing uncommitted, and every setup the runner has at that commit passed or ended at the
     developer's Accept, answer or step, as those setups are meant to. Not run, UNPROVEN, stopped on a prompt or
     failed is no pass;
  5. **the proven rollback,** run by promote itself (`tools/sync/proof.py`), never a checklist: the tag's exact commit
     installed into a scratch root by its own `install.sh --root`, its own shepherdr-task writing task lists (archived
     Done tasks among them), then the fenced down steps to the layout Stable's install reads, and Stable's own reader
     (its commit's code, from git) counting every task the tag wrote. A tag that doesn't install, or a down step that
     loses a record, holds the promote (gate `promote-rollback`). Insiders' own record of a rollback counts only as
     extra evidence;
  6. **the developer's yes** for that tag, taken (marked used by this run) only once every gate holds.
- **The gates are switches** (web/shared/settings-schema.json, group "Moving Stable up", Everywhere only), read by
  the install step through the effective-settings module, with their source: a refusal names the setting, its value
  and where it comes from ("of the 48 that Moving Stable up asks (channels.promote_hours, the default)"). A settings
  file that can't be trusted holds the promote: it never passes on defaults. The developer lowers them by asking their
  Assistant; Settings › Channels shows both, read only, on Stable while Insiders is installed beside it.
- **Its record:** each promote is kept in Stable's sync state (`promotions`, its last 50 as the state's other lists): the
  tag, its commit, the run, the yes, what each gate found, the install it left (`from`: commit, version, tag) and its
  outcome. A back marks it, never removes it.

### Part 1: back

- `tools/install-merged --run <key> --folder <space> --back` calls `tools/pipeline back`: with the developer's yes for
  a back, Stable returns to the `from` of its last promote, while Stable still runs that promote's commit (else
  refused, nothing moved). It is `recover`'s path aimed at that commit, plus the rollback's fenced down steps before
  the checkout: the task store goes to that tag's layout, counted by the older tag's own reader, so the records
  written since the promote are kept. Health on it, then it is the baseline; the tag it left is quarantined on Stable
  ("the developer took Stable back"), so no later promote takes it again.
- A back that dies on the way resumes as a back (`--back` again: preflight's `rolling-back`).

### Part 1: the developer's yes

- `tools/pipeline allow-stable <insiders-tag|main|back>`, from a checkout of main, in a terminal of the developer's own
  outside Herdr. Refused by process ancestry (`shepherdr_task/caller.py`, as `shepherdr insiders allow`): an agent's
  CLI or herdr-core above it, an agent's terminal variables, or ancestry that can't be read (fails closed). Nothing
  is written then. The Assistant never runs it and never words it as something it could.
- It records one yes in Stable's sync state, naming the tag and its commit, and replaces an earlier unused one. The run that pins its candidate takes it; that run may take it again on a resume, no
  other run can. **The install checks it again** right before it begins (`install.install`, under its lock, before
  its checks and again before the folder moves): the yes is this run's own and names this commit. A run that took
  over another's settled candidate (preflight) needs a fresh yes of its own; the old one is never reused.
- A run without it is held (kind permission, gate `developer-yes`) with the exact command.
- **Main on Stable is one run, not a route:** the early move "Move Stable up to main" (a one-time schedule) has not
  happened; it waits for the developer. Its yes is `allow-stable main --run <that run's key> --sha <the exact
  commit>`: it names the one held run and one commit, never main's tip at the time, and no other run takes it. Once
  Insiders is installed on this home (its root's marker), Stable's settle of main (the install step without
  `--channel`) installs only the commit that yes named, for that run; any other Stable run of main is held. Without
  Insiders, settle is as before. That run, settled before this change and held at its permission, settles again on
  its resume, so it carries on once the developer gives the yes.
- **The held run names its commit and ends** (feedback 903fe7bdef). Its brief pins the commit:
  `tools/install-merged --run <key> --folder <space> --sha <commit>` (settle `--sha`), carried into every command the
  walk prints, and refused (stop) when that commit isn't on main. Its hold names exactly the commit it would install:
  the pin, else main's tip as that settle read it, never the state's `candidate` (the last run's, which outlives it).
  A yes for another commit isn't taken. A settle held in words takes the merges pending before its pin with it, as a
  settle that pins does (the hold is their answer), so after the agent's hold `--from finish` ends the run once: it
  never sends it round again for its own title, which preflight keeps pending. A merge recorded after the pin still
  sends it round, once. Started again after the yes (its worktree kept), the run begins again rather than replaying
  the held line it ended with; `--from finish` still gives that line. Turned down: leaving preflight's pending out for a run's own fresh lease (a takeover needs it,
  test_merged's), and a finish that skips its own title (the same title can be another run's merge).
- **A run that found the lease another run's says so, and starts again** (feedback 469506a1a0). Its preflight ends
  `nothing` naming the run that holds the install's lease and why (still open, or its state can't be read); the walk
  keeps that (`waited`) and its done line's `why` says it, with how to go on. A call without `--from` after it
  begins the run again, as after a held end, so its preflight asks once more; `--from finish` still gives the saved
  line, and a `nothing` end with the lease its own (nothing to install) is replayed as before. A record the old code
  saved is read from its done line's `[preflight, False, nothing]` step. Turned down: a run that waits for the lease
  itself (a call must fit a shell call; the agent or the schedule calls again).
- **A stopped or archived run gives the lease up** (feedback 0a215ad457). The lease's owner is GONE
  (`state.GONE`, the one rule take_lease, the schedule's check and the 24-hour question read) when it is done,
  missing, stopped by the person (`stopped_by: you`) or archived, unless its agent is at work again. A takeover
  resumes its unfinished phase as it always has, and also adopts a healthy install whose run never finished
  (stopped after health): its walk reports that install first (`state.adopt_run`, `walk.healthy_untold`), so a
  Stop never drops an install's report. The stopped run's own steps then refuse (`owns_lease`, stop). An
  agent that crashed or hit a limit keeps the lease: the person's next message carries it on. Nothing else in how
  the lease guards two installs changed.
- The schedule's `may_update` stays: Stable's installed code (its updater) still asks for it. The yes is the
  install step's gate in front of it, given per run.

### Part 1: the yes from a card

The terminal yes (`tools/pipeline allow-stable <insiders-tag>`) stays exactly as it is. This adds a second way to the
same yes: one Approve on a card, from the phone or the desktop (#1185). The writer is still `promote.py`: the card
adds no second writer of the yes, no second one-use rule and no second place that reads it.

- **Who presents the card.** The held run does, by recording its request. When `promote` stops at gate `developer-yes`
  with every other gate passed, it writes **yes wanted** in Stable's sync state (`yes_wanted`: the tag, its exact
  commit, the run's key and folder, a revision, the PRs since Stable's commit, the gates' findings), in a lock block of
  its own before it raises: the refusal itself writes nothing. One request per run, tag and commit: the held run
  started again keeps the same request and revision. The service reads it from the state file as it reads the held
  records (`service/stalls.ts`, no second record) and shows one decision card under Needs you: the build (the tag),
  what it brings (the merged PRs between Stable's commit and the tag's, by title), the gates passed (hours,
  end-to-end run, proven rollback). Approve and Not now. **The card lives as long as the run waits:** while the run
  holds Stable's install lease, and after it ended held, when `finish` lets the lease go but the run is still the
  last one and its hold stays (`promote.waiting`, read by the same two lines in `service/stable-card.ts`). Another run
  holding the lease, or a later run, ends it. With the switch below off the card is not shown.
- **What proves the answer is the developer's.** Two links, both kernel facts and neither a word an agent can type:
  1. *The service takes the tap only through the tailnet door, on a connection tailscaled itself opened*
     (`peerUid` 0, `service/peer.ts`). An agent has the data folder's bearer token and can write any header, so
     neither the token (local door) nor the Tailscale login header is evidence; both can come from a process of the
     same user, whose connection shows the owner's uid, not root's. Anything else is refused with the terminal
     command. On macOS without a socket table only lsof's "system" answer counts.
     And the tap must come **from another device**: the last address of the `X-Forwarded-For` that Serve adds is not
     one of this machine's own (its interfaces', Tailscale's). An agent on this machine that reaches the page through
     its own Tailscale name arrives from its own address, and a missing or odd header can't be told: both refused.
  2. *The writer takes the answer only from the running service:* its own process chain (`caller.served_by`,
     shepherdr_task/caller.py) must contain the pid in the service's own run file, with no agent or herdr-core below
     it, and no agent variable set. The service runs it as `tools/pipeline allow-stable-card`, with the request's
     revision. An agent that runs that command in its own terminal has itself in the chain: refused, as the terminal
     yes is.
  An agent's `shepherdr-task answer`, a curl with the service's token, an answer replayed from earlier and the new
  command run from a worker's, a reviewer's, an Assistant's or a helper's terminal all fail one of the two links.
- **One tag, one run, once.** The card's answer names the request's revision. The writer checks it is still the open
  request, that the tag still points at the commit the card showed, and that the run still waits (`promote.waiting`).
  It then writes the same record as the terminal yes, `stable_yes`, but with the run's key in it (the terminal's names
  none: "the next that asks"), and marks the request approved. `take_yes` takes it for that run and that tag only,
  once: a yes for one tag does not serve another tag on the same commit, and one run's use ends it for the others. A
  newer request (another commit) has another revision, so an old tap can't reach it.
- **Then the run starts again by its own path:** after the yes the service starts the held run's task with the
  existing `task-resume`. Nothing new decides whether it goes on: `promote` takes the yes as before. If the task is
  gone or the resume fails, the answer says so in words, the yes stays saved, and the card stays as "Start the run":
  the same tap again returns the same yes (nothing new is written) and tries the start again, until the service tells
  promote.py the run started (`allow-stable-card --answer started`). A used or replaced yes can't be asked for again.
- **Fails closed, in words.** A caller that can't be told (no `/proc`, the service's pid unreadable, the chain not
  holding it, the tailnet door not by tailscaled, the settings file unreadable) is refused, and the refusal says what
  the developer does instead: `tools/pipeline allow-stable <tag>` from a terminal of their own outside Herdr. Nothing
  is written.
- **Not now** marks the request declined: the card goes, the run stays held, and the held row keeps naming the
  terminal command. The same run asking again does not bring the card back; a new tag or run is a new request.
- **Settings.** Approve Stable from a card (`channels.promote_card`, Everywhere only, Settings › Channels; default
  **on**): off, no card is shown and the writer refuses a card's answer, so Stable moves up only by the terminal
  command. Default on because the two links above keep an agent out, not this switch, and the developer asked for the
  card; the switch is how to go back to terminal only. Read through the effective-settings module like the two gates
  (`promote.gate_settings`); a settings file that can't be read is off.
- **Still terminal only:** `allow-stable main` (the early exception, it names a run and a commit by hand) and
  `allow-stable back` (Stable going back): neither has a card. Both are rare and ask for more than one tap.
- **Turned down:**
  - *A person ask* (`person_asks`, the Assistant's question card): an agent creates it and it carries an `accepts`
    binding, so it would be a second writer of the yes with an agent in the loop.
  - *Trusting the service token or the Tailscale header:* both can be sent by any agent of the same user.
  - *An Approve that writes `stable_yes` from the service itself:* the service is not `promote.py`; a second writer.
  - *A code typed on the card:* the developer would copy it from the terminal anyway; no gain.
- **Honest limits.** Same-user agents stop mistakes, not a determined agent (caller.py's own words): an agent that
  edits the state file or the service's run file directly is outside what either link can see, as for the terminal
  yes today. Tailscale proves the device and the account, not that a person tapped: an agent on **another device
  signed into the developer's own tailnet account** looks like the developer's own phone, exactly as it does for
  every other tap in the app. Proof of presence (a passkey the tap must carry, bound to the revision) would close
  that, and is not built here. That tailscaled's connection shows root's uid is checked on Linux by the socket's owner; on the real
  tailnet pair it is checked by hand.
- **Industry practice compared:** GitHub Environments' required reviewers: a deployment waits on a named reviewer's
  approval in the web UI, the workflow that started it can't approve its own run, and the approval is per deployment.
  Same here: per tag and run. GitHub lets a reviewer's token approve through its API; here no token can, which is the
  stricter reading of the same rule.

### Part 1: what was given up

- **The Assistant moving Stable on its own at the checkpoint** (rebuild.md, Part 5; #850): the brief has the
  developer give Stable's install permission per run, never an agent. The Assistant prepares the run and its evidence;
  the developer's yes starts it. rebuild.md's "done by the Assistant and announced" now means: prepared and announced
  by the Assistant, started on the developer's yes.
- **A timed promote** (#848's switch "on its own after a set time"): needs no yes by definition, so it waits for the
  developer's checkpoint decision.
- **The checkpoint's other evidence** (each layer's last pull request an ancestor, every assertion on the candidate,
  shadows clean, the numbers, the real pair): promote checks the end-to-end verdicts, the healthy hours and the
  rollback on the exact tag itself; these others are part 2's or the checkpoint's own work, not built here.
- **Recover's down steps:** only a back runs them; a plain `recover` across a layout is unchanged (a follow-up).
- **A Settings row the developer edits:** the rows are read only; the value changes by talking.

### Part 2: a project moves

**Words.** **Move:** a project's records go from the channel it runs on to the other, then its channel line changes.
**The hold:** `git config --local shepherdr.moving <to>` in the project's repo; while it is there neither channel
starts work in the project. **The move's record:** `<repo>/.git/shepherdr-move.json`, in the project's own repo, so
whichever channel's command runs next finds it. A project is a repo (its channel line lives in its `.git/config`);
a subfolder or a worktree names its repo, and a folder with no git can't move yet.

**One command, two runs.** `shepherdr-task move-project [<folder>] --to <stable|insiders>` says what the move would
do and changes nothing: the lists, tasks, schedules, open questions, settings rows, needs and spaces it carries, the
agents it ends (by name), and what refuses it. With `--go` it moves: that is the developer's yes, refused for an
agent's terminal by process ancestry (`shepherdr_task/caller.py`, as `allow-stable`; fails closed). Run again, it
finds its record and carries on from the step it was at, so a crash at any step resumes. **Back is the same move
the other way** (`--to stable`): nothing is special about going back. `shepherdr_task/project_move.py` is the one
module that writes the channel line, the hold and the record (a `test/test_repo.py` guard).

**Both channels' places from one command.** The move reads both channels' places through `layout.py`
(`layout.Where` with and without the channel's root), so it runs the same from either channel's commands or a
checkout. Refused, nothing written: the other channel isn't installed here (no root with its marker); the project
runs there already with no move under way; a move under way to the other channel ("finish it first: `--to <it>`");
the target holds a list for the project that this move didn't write; the settings boundary (Settings › Plugins) is
on in either channel; Messages kept as records is on in the source, or its conversation store keeps any conversation
of the project's spaces, whatever the switch says now (carried in a later part); or the two channels' cores can't be
told apart (a socket pinned for every session in herdr-core's config.toml, a core not running, or one core id behind
both sessions), checked before any write or ending.

**The steps,** each written to the record before it is done, each safe to run again:
1. **hold:** the record, then the hold line. From here neither channel's code starts work there (`runs_here`).
2. **drain:** no task of the project is running and no agent of it is at work, waiting on the person or still
   starting in the source's core (the one agent word, layer 6); a core whose terminals can't be read stops the move. `--wait <seconds>` waits that long (default: no wait); not drained, it says what it waits for and stops
   (exit 3), the hold kept, and the next run goes on. Stable's old code doesn't read the hold, so step 4 checks again
   under each list's own lock (the same `flock` its old code takes), and a task that started meanwhile sends the move
   back to drain.
3. **agents:** the project's agents in the source's core (its spaces' Assistants, its tasks' agents), all at rest
   now, are ended. The plan named each before `--go`, and said that in the other channel a message starts a new
   Assistant and a resume starts a task's agent again, neither on its own conversation yet. Starting them there on
   their own conversations is part 2b; **no real project moves before it lands** (the Assistant, 2026-12-03).
4. **lists:** each task list of the project (the repo's, and a subfolder project's under it) goes whole, its archive
   with it, into the target's task store, saved and confirmed on disk under the list's lock; then the source's is
   moved aside to `<store>/.moved/` (kept, never deleted). A list kept under the repo's id from before a rename
   (`shepherdr.id`, the store's own lookup) is the project's too. The list carries the project's tasks, its schedules
   and the Assistant's open questions (`person_asks`). The record names a list before its copy is written, so after a
   crash the move knows its own file from a stranger's.
5. **settings:** the project's rows, `repos[<folder>]` and `spaces[<its spaces>]`, are written into the target's
   settings file (the project's own values win over a stale entry there), then removed from the source's, each by
   the settings file's one safe write (`settings_safe.write_checked`, the entries named as the change). The removal
   looks again under the file's lock: rows saved since their copy are copied again first. Everywhere's and the
   machines' rows stay each channel's own.
6. **needs:** the open Needs rows of the project's tasks are raised in the target's (same id, skipped when open there
   already) and closed in the source's as moved on (`need_rows`).
7. **spaces:** the project's spaces (this machine's entries of the shared document's `spaces`, by folder, those made
   while the move drained too) and their `chat.history` entries (the conversation log each space's chat reads) are
   added to the target core's document with the same id, then removed from the source's, each written at the
   version read. A space keeps its id, so its chat, settings and tasks still find it.
8. **switch:** once the target reads every list this move wrote as a task list, the channel line names the target
   (`insiders`, or removed for Stable), the hold goes, and the record becomes `shepherdr-move.last.json`.

**What reads the line.** `channel.runs_here` (shepherdr-task, asked wherever work begins): with the hold, either
channel refuses in words ("This project is moving to Shepherdr Insiders: it takes work again once the move is
done"). Under a channel's root, a project whose line names that channel is its own, outside the home folder too, in
`runs_here` and in `service/channel.ts` (the app's notice and New space). Phase 1's rule stays for everything else: an
Insiders agent in `~` still can't reach Stable's projects.

**What stays where it is:** task worktrees (each task keeps its recorded folder), artifacts (their index stays in the
source's store: a moved task's proof opens there until a later part carries it), agents' own conversation logs
(under the shared home, read by both), and each channel's machine-wide records (seen marks, reactions, schedules'
last fired).

**Proven:** `test/test_project_move.py` on temp task stores and settings files with a fake core per channel (the
real agent word): the move and back, a crash after each step and inside the lists step resumed, the old code's lock
honoured, and the refusals; and the module's real core port (`HcCore`) on two throwaway herdr-core sessions with a
scratch project, moved and back. Not proven: the command against a whole throwaway install (`install.sh --root`,
`harness.Service`), and any real project.

**Given up in part 2a:** the agents' restart in the other channel (2b, above), the conversation store's rows, the
artifacts, a Settings row, another machine's projects, and the hold in the service: while a move drains, the app
still shows the project as before and can send to its Assistant or start one (shepherdr-task refuses new work; the
drain waits for an Assistant at work, and spaces made meanwhile move too). A project moved back out of Insiders' test
folder stays Insiders' to Insiders' own code, which takes everything in that folder (a follow-up).

## Choices made for the developer

1. One root per channel, from one variable that only `layout.py` resolves; Stable's places unchanged.
2. A new variable (`SHEPHERDR_ROOT`), so `SHEPHERDR_HOME` keeps today's meaning.
3. Stable frozen at its tag on its old code; it moves up only at the rebuild's checkpoint, apart from a fix the
   developer asks for, cherry-picked onto its own tag and installed at night, announced.
4. Insiders installs every merge with the merge's own code; nothing on Stable's side changes for it.
5. Same `HOME`, same sign-ins and agent config; no isolation layer.
6. Insiders on the Linux dev machine only, on 127.0.0.1:7789, with no machine links, no Serve from and no tailnet share.
7. Insiders writes nothing outside its root but its own unit; Stable's install owns hooks and agent config.
8. Insiders runs only the notes test project, in its folder, Insiders' home folder; a project's channel is one line in
   its `.git/config`.
9. A neutral chip with the channel's name.
10. Insiders' installs go by a permission of its own, which the person gives; the install schedules lose Stable's.

## What was given up

From the brief and the earlier designs, left for phase 2 or dropped:
- **Moving projects between channels:** no switch, drain or "Open in Insiders" button; shepherdr-dev stays on Stable.
- **Promote, the e2e gate and the 48 hours,** and rollback across channels: built in phase 2, part 1 (above).
- **Asks between Assistants on different channels.**
- **The Mac and other machines** for Insiders, and the real-pair check.
- **Insiders on the tailnet:** it waits for Stable to run a `tailscale.ts` that looks only at its own port.
- **A browser page for Insiders:** phase 1 serves 127.0.0.1 only, and a page there gets no token, so only agents and
  the proof use Insiders' service; the person's page comes with its tailnet share.
- **Stable's own channel checks** (refusing the notes test project, the chip, protecting Insiders' session): they
  arrive when Stable moves up at the checkpoint (a cherry-picked fix doesn't bring them); until then the switch-over and AGENTS.md hold them.
- **Isolation:** no second OS user, no bubblewrap view, no container; the two installs are kept apart only by their
  paths, which the `test/test_repo.py` rules hold.
- **Worktrees outside the root:** a new Insiders worktree is always under its root, but a task that adopts or reuses
  a checkout made elsewhere isn't checked yet (a follow-up).
- **Not quite one root:** herdr-core reads templates from one folder per account, so Insiders' templates sit there
  beside Stable's, kept apart by their `insiders-` names.
- **Insiders can't try a change to the hook lines or the shared agent config:** those are Stable's.
- **A per-project channel setting** in Settings: in phase 1 the record is set once by setup.
- **The switch settings** (`channels.*`): nothing in phase 1 needs one.
