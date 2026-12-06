# Develop

```text
web/src/                 the app's shell: kernel.ts (the places, the store, the link), App.tsx, list, picker, settings
web/plugins/<name>/      the features, each a plugin (docs/plugins.md); web/plugins.json lists them
web/shared/              what the page and the service share: types.ts, view.ts (the status rules), alerts
web/demo/                the demo (serve.ts, data.ts) and live.ts, a go-between for a throwaway service
service/                 the always-on service (Bun): the app's API, background work, tailnet sharing (docs/web.md)
core/                    plain JavaScript the service and the page share
mods/tasks/bin/          shepherdr-task (entry) and its shepherdr_task package
mods/tasks/bin/shepherdr_task/layout.py   where Shepherdr's data lives (the one source); core/paths.js says the same
mods/artifacts/          shepherdr-artifact (bin/) and ARTIFACTS.md, the guide agents read
bin/shepherdr            the installer (install, update, uninstall, doctor); ./install.sh runs it
bin/                     shepherdr-secret, shepherdr-browser, shepherdr-desktop, sync-shared
herdr/open-shepherdr/    the one Herdr mod: an "Open Shepherdr" button
hooks/                   the agents' question and permission hooks
templates/               assistant.md, worker.md, reviewer.md: the agents' instructions (herdr-core templates)
lib/addons.json          a marker 3.1's `shepherdr update` looks for; nothing reads it
docs/specs/              the design specs, and docs/specs/patches/ (one JSON record per carried fix)
tools/                   the install step's and the fork's scripts (install-check, found, pipeline, trial, ...) and
                         their tools/sync/ modules; not shipped, so not in bin/
test/                    python tests: repo rules, the installer in throwaway roots, shepherdr-task (test_task_<module>.py,
                         one file per module; task_kit.py holds what they share)
test/tools/              the tests of tools/ (CI's fork-check job runs them)
test/e2e/                the end-to-end run of a task's whole life (test/e2e/README.md)
```

`shepherdr-task` and `shepherdr-artifact` keep their 3.1 paths under `mods/`, so machines on 3.1 and 3.2 find each other's
copies.

### shepherdr-task's modules, its two ports and the test seam (layer 3b)

Each command lives in the file of the module that owns it (`agent_state`, `effective_settings`, `needs`, `task_records`,
`delivery`, `merge_gate`, `review_ledger`, `start_gate`, `hand_in`); `commands.py` is only the table of their names.
The tick is a list of passes (`tick.PASSES`), the scheduler's round after its folders another (`automations.ROUND_AFTER`),
and the service builds its snapshot from a list of stages (`service/snapshot.ts`, `STAGES` in `service/main.ts`).
A new step goes in its list, in the order it needs, never as one more call inside another.

The two doors to the outside are ports, each with a real and an in-memory adapter held to the same cases
(`test/test_ports.py`): herdr-core's (`herdr_core_port.HcCore`, `test/memory_ports.MemoryCore`: terminals, status,
labels, events, documents, send, machines) and GitHub's (`github_port.GhCli`, `MemoryForge`: pull request view, checks,
merge, base). `GhCli.merge` is the one place that holds `gh pr merge` (`merge_guard.pr_merge` is its one caller). A
rebuilt module takes a port as an argument and its tests use the in-memory adapter; a module not rebuilt yet keeps its
per-test `hc` and `gh` fakes until its tests move.

`test/cmdspace.py` is a **transitional seam**: tests that patched `commands.<name>` now patch it through `cmdspace`, whose
`patch.object` sets the value on every file that holds the name. No new test file may import it
(`test_repo.CommandSeam`); each module's rebuild takes its tests off it. Tests that reuse another class's `setUp`
name that class's new file (`test_task_delivery.TaskFlow`), never import the class by name, which would run it twice.

## Rules

- Agent account integrations and provider rules are tracked in [Agent accounts and provider rules](agents-and-terms.md).
- A new feature is a plugin: [Plugins](plugins.md).
- Every agent Shepherdr starts has the guard first on its PATH (a seatbelt against stopping or replacing the live
  session by mistake): [The guard](guard.md). A new way to start an agent puts it there too.
- Behaviour is words, not code. A setting reaches an agent as a line in its brief or its instructions. Shepherdr's
  code never judges work.
- No model in the status path: a status comes from the agent's report and plain facts (`web/shared/view.ts`).
- The app never says Assistant, worker or coordinator. It says Shepherdr, Everything, space, task, schedule.
- Nothing personal: no absolute home paths, no machine or account names. `test/test_repo.py` checks.
- Version: `VERSION` in `bin/shepherdr`, `package.json`, the top of `CHANGELOG.md` and the README say the same.
- A squash merge or merge commit never publishes a personal email as its author. GitHub, given no author, names the
  account's primary email on the commit it creates, public on every merge. So Shepherdr's one merge path
  (`merge_guard.pr_merge`) always passes `--author-email`: the repo's `git config user.email` when it is a GitHub
  no-reply address (`…@users.noreply.github.com`), else the account's own (`<id>+<login>@users.noreply.github.com`,
  read with `gh api user`). With neither, the merge waits (Accept and Merge keep it merging by itself) and says why;
  it never goes out with the author unnamed. A rebase merge keeps the authors of the branch's own commits, so those
  use the repo's no-reply email (`git config user.email`). `test/test_merge_author.py` tests the merge. Defence in depth, on GitHub: turn on **Keep my email addresses private** (Settings › Emails), and **Block
  command line pushes that expose my email**, so a personal address can't reach a public repo by another route.
- `test/test_repo.py`'s `MergeAuthors` fails on a personal author on any commit of main dated after the cutoff,
  **2026-12-05T16:45:10Z** (`AUTHORS_CUTOFF`), by when the Shepherdr doing the merges has the rule; older history stays.
  It names the commit and never the address. When it fails, find what made that merge (an older Shepherdr, a merge by
  hand without `--author-email`) and fix that. History isn't rewritten, so then move `AUTHORS_CUTOFF` to that commit's
  committer date plus one second. It moved once: four pull requests merged by hand with `gh pr merge` from an agent's
  terminal, so now the guard's `gh` stand-in (`shepherdr_task/guard.py`) adds the same no-reply `--author-email` to such
  a merge, or refuses it when there is none.

## Where data lives

- Shepherdr's data is in its own folders ([Install](install.md)). Never write a `~/.herdr/...` path in new code.
  Python reads `layout.Where().path(kind)` (shepherdr-task: `base.WHERE`), the service `where()` from `service/paths.ts`,
  a one-file helper (shepherdr-secret, shepherdr-artifact) its SHEP block, which `bin/sync-shared` writes from `layout.py`.
- A new kind of data: add it to `KINDS` in `layout.py` and `core/paths.js` (`test/test_layout.py` checks they agree),
  then run `bin/sync-shared`.
- Tests never touch the real folders: shepherdr-task moves nothing when `SHEPHERDR_TASK_STORE`, `SHEPHERDR_TASK_SETTINGS` or
  `SHEPHERDR_NO_MIGRATE` is set. `shepherdr --root <scratch>` ignores `SHEPHERDR_HOME` and `XDG_*`.
- Each test run has a temp folder of its own (`shep-run-<pid>-*`): `test/preload.ts` for Bun, `test/home_guard.py` for
  Python (its throwaway HOME is in there too). `TMPDIR`, `TMP` and `TEMP` point into it, so `tmpdir()`, `tempfile` and
  the programs a test starts land there, and it is removed when the run ends; one a killed run left goes when the next
  run starts. Then a `shep-*` folder the run left in the shared temp folder fails the run, by name: make it under
  `tmpdir()`, or remove it when the test ends. With another run beside it (another checkout's tests), it only warns,
  since whose it is can't be told. A program started without the test's environment (`Bun.spawn` with no `env`) still
  uses the shared one. In a task, the shared temp folder is the task's own, under `/var/tmp/shepherdr` on Linux
  (`~/.shep-tmp` on macOS; older copies: `~/.cache/shepherdr/tmp`): `home_guard.py` lets a test open that folder and
  the run's own, and still fails every other real-home path and every other task's folder. Tests never make or sweep
  folders in `/var/tmp/shepherdr`: `task_tmp.py` uses it only with the account's own HOME. That folder is short so sockets fit (`task_tmp.py`'s `MAX_HOME` and `SOCKET_ROOM`); a test
  that binds a Unix socket makes its folder with `harness.short_dir()` (below): a macOS TMPDIR, or the run's own
  folder inside a task's, can be too long for one.
- A test's core never takes a live session's name (#899): herdr-core's socket is `<XDG_RUNTIME_DIR>/herdr-core/
  <session>.sock` whatever HOME is, so a core started with no runtime folder of its own listens in the real one and
  holds `shepherdr` or `shepherdr-insiders` after its throwaway HOME is gone. `home_guard.py` sets the run's
  `XDG_RUNTIME_DIR` to a short folder of its own (`rt<pid>-*` beside the run's folder; a test that builds an
  environment from scratch passes it on, as `test_channel_install.py`'s `env_for` does), fails a test that starts `hc`
  or `herdr-core` for a live session in the real runtime folder (Linux and macOS), and after every test fails it if a
  herdr-core appeared on a live session there and names its pid (Linux only: it reads `/proc`; it never stops it). At
  the run's end, each core still listening in the run's own runtime folder is asked to stop through its own socket
  (`hc server stop` with that folder and session, in a clean environment: Linux and macOS, HC_SOCKET set to a hard
  link to the socket it checked, HOME and XDG_CONFIG_HOME in empty folders of the run's own) before the folders go. A
  link in that folder is never followed. A socket that is still there, can't be probed, or whose stop the guard refused
  is named, with the guard's words, and fails the run; a refusal whose socket is gone by the end is named too, and
  doesn't. Nothing in the guard ends a process by its pid (`test_repo.py`
  checks), so a live core can't be hit. `LIVE_SESSIONS` is one list (`test/live_sessions.py`, read from `layout.py`).

## The test harness

`test/harness.py` is the one supported way to run Shepherdr's real commands in a test, never near the live ones.
Import it after `home_guard`. Its parts:

- `Throwaway()`: a throwaway Shepherdr. Its own task store, settings file (start limits off), data folder, temp and
  runtime folders, a session of its own (`th<pid><letter><n>`, never `shepherdr` or `default`), and a PATH whose `hc`,
  `gh`, `claude`, `codex` and `shepherdr-task` are stand-ins: the flow check's fake herdr-core (`test/flow/hc`, which logs
  every call and every message an agent would get), its fake GitHub (`test/flow/gh`), agents that only print a
  version, and this checkout's shepherdr-task. `th.ht("add", …)` runs shepherdr-task's real commands in it, nothing patched:
  `th.repo()` makes a scratch repo (`github=True`: one whose pushes and pull requests the fake gh takes),
  `th.add_assistant()` a space's Assistant, and `th.sends()`, `th.calls()`, `th.terminals()` and `th.tasks()` show
  what happened. `th.env()` is the environment for anything else you run in it (the service:
  `bun service/main.ts`). `real_core=True` puts a real throwaway herdr-core behind `hc` instead, its session named on
  every call; `close()` (or `with`) stops it and removes every folder.
- Everything a throwaway starts ends with it (dmalis/shepherdr#530): each process gets its own mark in its
  environment (`throwaway.MARK`, from `th.env()`), shepherdr-task's detached ones too, and `close()` ends them, then stops
  a real core while its runtime folder is still there, then ends whatever still carries the mark. `th.marked()` lists
  them. A throwaway a test never closed is closed when the run ends, and SIGTERM ends a run as Ctrl-C does. Why:
  shepherdr-task's `_track` asks `hc get` every 5 s; once a test removed its fake `hc`, that call reached the real one,
  which started a real core for the test's session.
- `Service()` (`test/throwaway.py`): a throwaway real service. A herdr-core session of its own, the service on its own
  port, data folder, task store and settings file, Shepherdr's folders under its root (`SHEPHERDR_HOME`: a page's
  Delete reaches only its own artifacts), Herdr's app home of its own inside its runtime folder (`HERDR_APP_HOME`: chat attachments and first
  messages), its core in a runtime folder of its own, and shepherdr-task and shepherdr-artifact
  wrappers that run this checkout's copies (the service is pointed at them by `SHEPHERDR_HERDR_TASK` and
  `SHEPHERDR_HERDR_ARTIFACT`). `s.get("/api/state")` calls its API with its token; `s.hc(...)` names its session.
  `close()` (or `with`) ends every process it started and removes its folders and the core's state folder, when it
  made it. The service's background work is off unless `jobs=True` (its scheduler runs the installed shepherdr-task). A
  herdr-core config that pins one socket for every session makes it refuse to start, and so does a `tree` whose service
  or shepherdr-artifact would use the person's folders (a checkout from before SHEPHERDR_HOME alone moved them). `python3 test/throwaway.py
  service` is the same from a shell, with your real HOME.
- shepherdr-task's switch for it: `SHEPHERDR_TASK_THROWAWAY=1` (which `th.env()` sets) lets shepherdr-task run `hc` with a
  throwaway HOME, only while every core hc can reach is a throwaway one: `XDG_RUNTIME_DIR` is a folder of the test's
  own (each session's socket is there, so even another session named from here lands on a throwaway core),
  `HC_SOCKET` and `HC_TERMINAL_SOCKET` are in it, `SHEPHERDR_SESSION` and `HC_SESSION` name the same session that
  isn't `shepherdr` or `default`, herdr-core's config pins no one socket and `HERDR_APP_HOME` is unset or a folder inside that runtime folder (never the account's real one; a link out of it is out). herdr-app
  stays refused. `close()` raises when a real core won't stop.
- `short_dir()`: a folder short enough for Unix sockets, removed when the run ends.
- `as_person()`: inside it, none of the marks Shepherdr puts on an agent's terminal (`SHEPHERDR_GUARD_*`), for code that
  tells one apart, so a test runs the same in a task's terminal as in CI (the installer's in-place install cases).
- `unguarded(path)`: a PATH without Shepherdr's guard folders.

Never ask a throwaway core `hc server status` whether it stopped: herdr-core starts a stopped core to answer
(dmalis/shepherdr#276). `th.running()` looks at its socket instead.

```python
with harness.Throwaway() as th:
    repo = th.repo()
    a = th.add_assistant("sp1", cwd=repo)
    th.ht("add", "Fix the login", "--space", "sp1", "--here", cwd=repo, terminal=a)
    th.ht("start", "1", cwd=repo, terminal=a)      # th.sends(): the worker it started, its brief and its parent
```

`test/test_harness.py` checks the harness itself; `SHEPHERDR_REAL_CORE=1` adds its real throwaway-core case.

### A real agent on a throwaway core

- **Its first message after its start screens, never at start.** A Claude Code or Codex started with a prompt on a
  folder it doesn't trust drops that prompt behind its trust screen (feedback e648c03419). Start it in a folder its
  own configuration already trusts (rebuild.md, "The runner (R)"), with no prompt, then `HC_SESSION=<it> hc send` the
  prompt once `hc get` shows a status. A trust screen that appears anyway stops the run: no agent answers it.
- **Two words mean resting.** herdr-core reports a rested agent as `idle` before its first turn and `done` after one
  (feedback ef59c9f004): a wait for `idle` alone never ends on a worker that took a turn. Wait with plain `hc wait`
  (it ends at a turn's end, a block, an error or an exit), or treat both as resting, as `agent_word.agent_state()`
  does.

### The timing harness

How fast Shepherdr reacts, measured the same way before and after a change (docs/specs/communication.md, Build order
row 1, keeps the baseline). Test fixtures only; nothing in the product reads them.

- `python3 test/timing.py flows [FLOW ...] [--runs N] [--idle S] [--no-big] [--json FILE]` (`--idle 0`: no idle
  count, to rerun only the flows a change touched): the flows (task start,
  answer, prompt, review, check, settings change, reconnect, restart, task completes, pause everything, review rounds; a
  name with a space takes a dash, `task-start`)
  on one throwaway real service (`Service()` above, so your real HOME), with this checkout's built web app in a
  headless Chrome. Build it first (`bun run build`); it needs a Chrome, as the bridge does. For each flow: p50, p95
  and max in ms from the change to the first frame that shows it ("seen": a look at the page itself, such as a task
  row's status or the Proof switch, checked on every frame), to the message reaching a page's socket ("on the
  socket") and to what the agent has ("received"). Also the agent turns it cost: each brief started and each message
  typed in, matched to the flow's task and counted once, at the end, so a late one still counts. A figure that never
  came, or whose attempt failed after the change, counts as the slowest: a percentile that lands on one reads ">"
  and how long it was watched (150 s, or a flow's own wait in `timing_flows.LIMITS`). A setup that failed before
  the change timed nothing and is counted apart ("setup failed"); a figure no attempt reached, a flow whose every
  attempt failed in setup included, reads "no sample". A browser that failed after the change gives no "seen": that
  figure is "unmeasured" (left out and counted apart, never a slow screen), and the page's and the agent's figures
  of that attempt stay. "screen after socket" is each change's own pair (its frame minus its message), never two
  separately ranked p95s subtracted.
  "Pause everything" holds three agents in a turn for longer than a task counts as just started (95 s), then runs the
  commands and times, beside the commands, when every row of the web app says Paused. Then the idle count, on
  rigs of their own that no flow has used, so the tasks at work are the ones it names (none, none, one): the programs
  started per hour, the page's bytes per hour and agent turns, with the page open and with none, then with one task at
  work, each with what started it, the page's messages by type, the task lists read and saved and the bytes the reads
  opened (the kernel's count, inotify, task lists only: a read the service makes in its own process shows only there)
  and the load at its start and end. "Bytes" is the one page's socket traffic, so none with no page; the read bytes are
  what the opens could read, and what a machine's list read puts on the wire is the `store` report's transfer figures,
  with the service's own list reads (programs) counted here beside it. Then, unless `--no-big`, the same with a 220-task, 1 MB task list loaded. About 75 minutes
  for 10 runs. Each sample keeps the machine's 1-minute load
  average: run it when the machine is quiet (other agents at rest), or a busy machine's spread reads as Shepherdr's.
- `python3 test/timing.py fresh [--runs N] [--json FILE]`: a fresh install (`install.sh --root <scratch> --yes
  --no-hooks`, never the real home), its service started from that folder, and a task taken the whole way (added,
  started, committed, `ready`, its checks pass, merged, done): the install's time, the service up, and each step's own
  wait. One install per run, so a few minutes for 5. Every attempted install is a sample: one that fails after the
  install keeps the steps it measured, the figures it never reached read as the slowest, and "reached done" says how
  many got there.
- `python3 test/timing.py store [--runs N] [--json FILE]`: the task store on a 220-task, 1 MB list and on the largest
  real list (634 tasks, 8.7 MB, dmalis/shepherdr#820), in a throwaway home with no core or service: the cold read
  (the file dropped from the page cache first; "no sample" on tmpfs) and the warm one, in the store's own code and
  through `show` and `list`; the one-task save (a whole-file rewrite) in the store's code and through `edit`; and a
  save and a read while a second writer saves back to back (the worst case, which no scheduler is), with the share of time
  the list's lock was held by that writer alone. Then, on a throwaway service, the real scheduler beside each list with
  three tasks at work (it skips a list with none): the lock's held share over 45 s with nothing else running, the
  lists read and saved and the programs started in that time, and `show` and `edit` of an active task as it runs. Also what
  the service's own list read (core/tasklists.js's program) puts on the wire for a first read, a read when nothing changed
  and one when a task changed. Every attempt is kept in the JSON, failures too, with its outcome and the load it ended in. The Storage choice (rebuild.md) waits on these.
- `python3 test/timing.py idle [--seconds N] [--json FILE]` (default 600 s per case, about an hour in all): the idle count on
  a 1 MB list and on the largest real one, with a tap on the service's link to herdr-core (`test/timing_tap.py`: the
  service starts it as its `hc`, it runs the real `hc connect` and counts each list-read poll in whole frames, both ways).
  Each case reports the window's own sums (polls, bytes sent, bytes answered, by machine) and the hour scaled from them;
  a rig made without `tap=True` says "no sample". The tap adds one program to the link, so only this run uses it.
- `python3 test/timing.py thin [--runs N] [--json FILE]`: a command's start through a thin client (one line over a
  Unix socket to a stand-in owner: Python with the standard library only, and a Bun script) beside `shepherdr-task`'s
  `where`, `show` and `list` today, and the interpreters' own floors.
- `python3 test/timing.py bridge [--runs N] [--json FILE]`: the conversation store's bridge measurement, a scratch
  SQLite store (`test/timing_store.py`) read four ways, each from a commit to a headless Chrome's render: a fresh
  shepherdr-task process as installed (its package compiled on each start, as the installed one keeps no bytecode),
  the same with its bytecode made first, a Python that imports only sqlite3, and bun:sqlite in the service's process.
  Then the rule on the first (the bridge stays when its p95 is within 250 ms), which decides only when run on the
  machine that serves the web app. Needs a Chrome:
  agent-browser's, one on PATH, or `SHEPHERDR_TEST_CHROME`.
- Its parts: `test/timing_flows.py` (the rig and each flow), `test/timing_agent.py` (a stand-in agent run under the
  name `claude` in the throwaway core's terminals: it reports its status as Claude Code does, logs what reaches it,
  keeps a session log as Claude Code does in the rig's own `CLAUDE_CONFIG_DIR`, and runs commands from inside its
  terminal), `test/timing_screen.ts` (the web app in Chrome, with the Tasks pane open, and its looks),
  `test/timing_page.ts` (a page on the service's WebSocket, which applies patches as the app does),
  `test/timing_bridge.ts`, `test/timing_tasks.py` (the store and thin-client measurements, and the big list's
  fixture), `test/timing_transfer.ts` (the service's own list read, every call and both directions counted), `test/timing_tap.py` (the link's byte count). `cd test && python3 -m unittest test_timing` checks them; `bunx tsc` type-checks the
  TypeScript ones.
- What it leaves out: the person's own shell start (the rig sets `SHELL=/bin/sh`), a real agent's thinking time,
  and other machines: a figure from one machine is not another's, and the bridge's rule decides on the machine that
  serves the web app.

### The pre-ready checks

A repo that has them keeps one executable, `tools/pre-ready`: the list of the checks its pull request must pass on
GitHub anyway. `shepherdr-task ready` gives it what GitHub's run will read: the base branch, head branch and title of the
open pull request (the task's, or one the push goes to that ready would adopt, asked through the GitHub port), else the
task's; and the base's newest commit, fetched from where ready pushes. It merges the branch with that commit in a scratch
tree (committed work only) and runs the merged tree's list there by its own path, as CI does:
`tools/pre-ready --base <commit> --branch <head> --title <title>`. A non-zero exit refuses the hand-in with the end of
what the list printed (each failed check's own words come last): nothing is pushed.

**Ready refuses only what it knows GitHub would refuse.** When it can't tell, it goes on, says why in one line on stderr,
and names it on the hand-in as not checked before ready: GitHub or the base can't be read; this hand-in changes an open
pull request's title (ready edits it after the push, so that run reads the old one); the merged tree can't be made; the
list can't be run; the whole check passes 600 seconds (its process group is then stopped); or the check itself hits an
error. A task whose earlier run was kept then waits at its merge for a run of its own. It runs after ready's earlier
refusals (a review round still due, a conflict) and before the vision and review ones, so no review round is spent on
code that must change. A repo without the list, or without a remote, is as it was.
(`mods/tasks/bin/shepherdr_task/pre_ready.py` is the whole of ready's side. The list's own `--merged` and `--pr` are for an
installed Shepherdr from before: drop them once every install here runs the new ready.)

This repo's list is the first screen's script under its budget (`bun web/first-screen.ts`, after a build the list makes itself). `check.yml` runs the same
file, a job at a time (`--only <id>`; the build job makes the tree with `--prepare-only`, its next step runs the check
with `--no-prepare`), so a command is written once, in `tools/pre-ready`'s `CHECKS`. `test/test_pre_ready.py` tests it.
A check that compares with the base is skipped, and said, where there is no base (a branch's first push).
`tools/pre-ready --steps` prints check.yml's calls of the file and the base branches its pull requests run for (`STEPS`,
`BASES`; `test/tools/test_check_workflow.py` holds them equal to check.yml's), for ready to make the same calls (#897). A
check that couldn't be made on this machine (its program missing, exit 127, or a prepare command failing) is no failure:
the list exits 127 when nothing else failed, its last line `couldn't run <command> on this machine`.

### The supply chain's checks

Layer 1c of the rebuild (docs/specs/rebuild.md, "Dependencies"). The checks are one tool, `tools/supply-chain`, so CI and a
developer run the same thing (`tools/supply-chain --help`); `.github/workflows/supply-chain.yml` runs them on every pull
request and push to main (`check.yml`'s `check` waits for it) and by itself every Monday, because a new advisory on a
package nobody touched has no pull request to arrive on. A failed Monday run shows in the Actions tab and in GitHub's mail
to whoever last changed the schedule; it files nothing yet.
- **Vulnerabilities:** `tools/supply-chain audit` runs `bun audit` and `tools/supply-chain osv --osv-scanner <binary>` runs
  OSV-Scanner on `bun.lock` and on the two Python pin files (`test/protocol-reference-requirements.txt`, the protocol's
  reference, CI only, and `tools/dead-code-config/requirements.txt`, vulture, a dev tool); either failing fails the
  check. The workflow downloads OSV-Scanner's release binary and compares it with the checksum written in the workflow
  (the release's `osv-scanner_SHA256SUMS`) before running it.
- **Accepted ones:** `osv-scanner.toml` is the one ignore file for both scanners. Each entry has a GHSA id, a reason that
  starts with the day it was accepted (`YYYY-MM-DD: why`) and `effectiveUntil`, the day it is looked at again, at most a
  year on. A malformed entry, or one whose date has passed, fails the check before either scanner runs.
- **Actions:** every `uses:` is a full commit SHA with its version in a comment (`# v4.4.0`); `test/test_repo.py`'s
  `SupplyChain` fails on a tag or a branch. Renovate keeps them current, SHA and comment together.
- **Bun:** `bin/shepherdr` fetches Bun's own release zip for the machine, compares its SHA-256 with `BUN_SHA256`, and only
  then writes it to `~/.bun/bin`; a mismatch writes and runs nothing. The script run on another machine asks the sending CLI's own
  installer, carried in the pack beside the tree (`BUN_STEP_FILE`), never the tree's: a tree one version back has no
  `install-bun`. A new Bun is one hand-made change: `BUN_VERSION`, `bun-version:` in every
  workflow, `@types/bun`, and `BUN_SHA256` (copy the lines of the release's `SHASUMS256.txt`; `tools/supply-chain bun-pins`
  compares them online in CI). Renovate leaves those to it. `oven-sh/setup-bun` in CI still downloads Bun itself: the
  installer's check doesn't reach that.
- **Inventory:** `sbom.spdx.json` (SPDX 2.3: every package in `bun.lock`, with its checksum and what depends on what) and
  `THIRD_PARTY_NOTICES.txt` (the license texts of what ships: the production packages and what they need, and
  `emojibase-data`, whose data is committed into the tree). `emojibase-data` is no dependency: `bun tools/emoji/data.ts`
  fetches the pinned release, checks it, and writes `web/plugins/reactions/emoji-data.ts` and its license beside it
  (a newer release: change the version and checksum at its head). After a lockfile change run `tools/supply-chain sbom --write` and,
  with the packages installed (`bun install --frozen-lockfile`), `tools/supply-chain notices --write`; `--check` is what CI runs.
- **Renovate** (`.github/renovate.json5`): one weekly window (Monday, UTC), packages and Actions each in one pull request
  for minor and patch updates and a major update in its own, the lockfile refreshed in the same window, a security update
  at once in a pull request of its own. **A Renovate pull request that changes `bun.lock` fails the inventory check at
  first**, because `sbom.spdx.json` and `THIRD_PARTY_NOTICES.txt` are generated from the lockfile and the bot does not
  regenerate them: the agent that takes the pull request runs `bun install --frozen-lockfile`, `tools/supply-chain sbom
  --write` and `tools/supply-chain notices --write` on its branch and pushes the two files (the check's message names the last
  two commands). A Renovate pull request that moves OSV-Scanner's version fails `osv` until the checksum beside it in `supply-chain.yml`
  is the new release's (`osv-scanner_SHA256SUMS`): that is on purpose, and the second manual step. Major updates of
  different packages can share one major pull request. A self-hosted Renovate could run the regeneration as a
  post-upgrade task. **It does nothing until
  the Renovate app is installed on dmalis/shepherdr.** Without the app: `npx --yes --package renovate --
  renovate-config-validator --strict` checks the file (CI does, at the version in `supply-chain.yml`), and
  `renovate --platform=local --dry-run=lookup` shows the branches it would open.

## Finding dead code

`bun run dead-code` (the same as `tools/dead-code`) lists what nothing uses, with `file:line`, in a few seconds
(issue #905); it reports and never deletes. Shepherdr has no cap on its code lines (#1051): this is for finding what can
go, not a gate.

```bash
tools/dead-code            # both halves; --js or --py for one; exit 0 clean, 1 something is unused, 2 could not run
bun run dead-code          # the same, as a package script
```

- **Knip 6.50.0** (a devDependency, pinned; config `knip.ts`) reads web/, service/ and core/: unused files, exports and
  dependencies. An export used inside its own file is not reported (removing `export` frees no line). A name taken from
  a namespace import through a cast (`const { a } = V as any`, which `service/` writes) is used: Knip cannot follow it,
  so the tool does. A plugin's `client.tsx` is an entry point only when `web/plugins.json` names it.
- **vulture 2.16** (pinned by hash in `tools/dead-code-config/requirements.txt`) reads all the Python and reports
  `mods/tasks/` and `tools/`: unused functions, classes, methods, attributes and variables, each with its confidence
  (60% is a name nothing mentions, 100% a certainty). The tool runs the running Python's vulture when it is that
  version (CI pip-installs it) or makes a venv once in `$SHEPHERDR_DEAD_CODE_CACHE` (default `~/.cache/shepherdr-dead-code`), with `uv` or `venv` + `pip`.
- **Used only by a test counts as used:** both finders treat tests as users, so a report is code nothing at all calls.
  Code only tests call is a separate question the report does not ask.
- **A file a program names as a string is an entry point:** `mods/tasks/bin/shepherdr_task/machines.py`, `bin/shepherdr` and
  `install.sh` copy and start files by name (`core/markup.js` goes beside shepherdr-artifact on other machines), so a
  source file whose name they write in quotes is never reported, and what it imports is used too (`NAMERS` in `knip.ts`).
  A name with a folder (`"core/x.js"`) is that path from the repo's root, whatever variable leads it (`"$here/core/x.js"`
  in install.sh); a bare one (`"x.js"`) is any file of that name in web/, service/, core/ or herdr/. A name in a comment
  names nothing (in Python a `#` outside a string, in install.sh a `#` after a space).
- **A false positive is a missing line, never an ignore of a real finding.** Code reached by a string or a library goes in
  `knip.ts` (entry points: the plugin registry's `client.tsx` files, scripts and programs started by path, Herdr's mods)
  or `tools/dead-code-config/allow.py` (names reached by `getattr`, a table of strings, or Python's import system), each
  with why. A JS export only a Python test reads (through `bun -e`) says so with a `@public` tag in its doc comment.
  Vulture matches by name, so an allowlisted name also hides a dead one of the same name: list only what is reached.
- `test/test_dead_code.py` plants an unused export and an unused function and shows them reported, and a registry-only plugin
  and a string-dispatched command left alone.

## Checks

A task runs only the ones for what it touched (the test files for its area, plus a type check or build if its change
could break one). The whole list below is the full suite: GitHub's run on main, and a release, which starts only from
a green main and runs all of it before it ships.

```bash
python3 bin/sync-shared --check
for f in core/*.js herdr/open-shepherdr/main.js; do node --input-type=module --check < "$f"; done
bun install --frozen-lockfile && bun web/build-plugins.ts
bunx tsc --noEmit -p . && bun test service core web && bun run build
bun test/asyncapi-check.ts         # protocol/asyncapi.yaml, read by the official AsyncAPI parser
bun web/demo/tap-check.ts          # tap sizes on a touch screen, against the build (needs a Chrome; $CHROME)
bun web/demo/phone-box-check.ts    # typing on a phone: Return, Send, Enter and the message box's rows (the same)
bun web/demo/still-check.ts        # a still page does no work while pictures wait, and nothing moves as they load (the same)
bun web/demo/motion-check.ts       # nothing moves with the device's reduced motion or Settings' Motion › Reduced alone (the same)
bun web/demo/swipe-check.ts        # a task row's swipe to the left with real touch: open, close, Archive and Undo (the same)
bun web/demo/fit-check.ts          # every card, row and bubble in a chat fits its column at 320 and 390 px (the same)
bun web/demo/landing-check.ts      # with Shepherdr stopped, a landing pick in the tray answers its task, never Shepherdr's chat (the same)
bun web/demo/shots.ts --self-check # the proof-shots helper fails loudly on a bad path, a blank page or a crash (the same)
for f in install.sh bin/shepherdr-browser bin/shepherdr-desktop hooks/*.sh service/restart.sh; do bash -n "$f"; done
python3 test/gate.py --check && python3 test/gate.py test_boundary test_guard test_boundary_868   # first: the sandbox
python3 test/gate.py test_task_recovery   # the incident's reconcile (docs/recovery.md)
python3 -m unittest discover -s test
# the protocol's Python reference, the official jsonschema at its pin (in a scratch venv; CI installs it the same way):
#   pip install --require-hashes -r test/protocol-reference-requirements.txt
#   SHEPHERDR_PROTOCOL_REFERENCE=1 python3 -m unittest test_protocol   (from test/)
python3 -m unittest discover -s test/tools   # the fork's own tools, tools/supply-chain among them
tools/supply-chain audit && tools/supply-chain sbom --check && tools/supply-chain notices --check   # the supply chain's checks
tools/dead-code   # not a gate: lists unused code (above); `python3 -m unittest test_dead_code` (from test/) holds the tool itself
```

Tests of destructive commands run only inside the test gate (`test/gate.py`, [boundary.md](boundary.md)). With no
sandbox on the machine it refuses (exit 70) and runs nothing.

GitHub runs these on every pull request to main and after each merge (`.github/workflows/check.yml`), and then
installs into a new throwaway home: dry run, install, doctor, uninstall. Its parts run side by side as separate jobs
that share one build of the web app; the last job, `check`, passes when every part passed, and is the one check a
pull request needs. Its verdict is its needs' results; it also reads the run's jobs one by one, and a listing GitHub
can't serve doesn't fail a run whose parts all passed and whose matrix and supply-chain jobs each left their mark (it
says so in a warning).

A run has few jobs (#1155): GitHub gave this account two or three hosted jobs at once, so every job a run adds queues
behind the others and repeats its set-up. The browser checks against the built demo are two jobs (shards), each of
which sets up once and runs its checks with `tools/ci-each`: every check is a collapsible group of its own, one that
fails doesn't skip the ones after it, and a failure is an annotation naming the check with the end of its log, then a
list of every check's result (also on the job's summary page). A new browser check is one more entry in the shorter
shard's `checks`. A pull request that changes only what the push trigger ignores (docs, and Markdown nothing installs:
the same `paths-ignore` list, read by `tools/ci-scope` in the `build` job) skips the browser checks and the
installer's tests, and `check` accepts that skip and no other; a push to main, a run by hand and any doubt (no merge
commit, an empty or unreadable diff) run everything. Locally: `python3 tools/ci-scope --event pull_request` in a pull
request's merge checkout prints `code=false` for docs only.

### The flow check

`test/test_flow.py` runs one task's whole path (add, start, a round, status, a status kept while the task list is
busy and the next round putting it on, one review round, ready, the checks
passing, the Assistant told, the person's Accept merging it) through shepherdr-task and the real service, on main and on
the branch, and fails where they differ. Each run is a throwaway Shepherdr of the test harness (above): its own
scratch store, settings file, data folder, git repo and remote, a fake `hc` (`test/flow/hc`, which also answers the
service's `hc connect` link) and a fake `gh` (`test/flow/gh`); the two runs go side by side, in about 10 s. Per step it compares the command's output and exit
status, every message an agent receives and who it went to, the pull requests, the service snapshot's actions and
task rows, and its alerts. Main is `FLOW_BASE` (CI's `flow` job passes the pull request's base), else the merge-base
with `origin/main`.

```bash
cd test && python3 -m unittest -v test_flow
```

To try one case by hand, `FLOW_CASE=<name>[,<name>]` (a run's name, e.g. `branch` or `typed`) runs only those; tests that read another run are skipped.

A change to the flow on purpose: add a file `test/flow/differences/<its issue>.json` holding `{"<key>": "why"}`, the
one place a pull request lists it. A file per pull request keeps tasks built side by side from conflicting on rebase;
the test reads them all into `DIFFERENCES` (and, for a main from before the folder, its old list). A key is the one the failure names, e.g. `accept.out` or `ready.github.0.title`; a shorter one
(`ready.github`) excuses everything under it. Each file is compared on its own: an entry main's copy of the same file
already has word for word doesn't count, so nothing needs clearing after a merge, and every entry of a file new on the
branch counts, whatever its name sorts against main's files. A branch that changes that same fact again gets a
failure that says the entry is main's and to reword its reason or name it in the branch's own file. Facts compare type-exact (`true` is not `1`, a missing one is not `null`).

The failure it protects: the first two steps also run on a copy of the branch whose shepherdr-task starts its worker with
no parent, and must differ at exactly `start.sends.0.parent`. A change to how shepherdr-task starts a worker updates
`broken()` in the test, which says so when its break no longer applies.

Same result on any machine: each run keeps its own clock (`test/flow/clock.py`). It never passes on its own: it moves
1 s at the start of each step and stands still through the step and the test's reads of it. shepherdr-task takes it
through `test/flow/ht.py` (`base.now`) and the service through a preload (`bun --preload test/flow/clock.ts`), so
time-based lines (Herdr's 20 s grace before Needs you, the 90 s an agent counts as starting, "Ready just now") read the
same however slow the runner. Time a case lets pass is explicit: `Flow.wait(<s>)` (never `time.sleep` in a step), or
the task's own times moved back (`later()`, `age()`). The test's own times (a status line's age, a log row) come from
`Flow.now()`, never `time.time()`. To see a slow runner on purpose, `FLOW_SLOW=25` starts every step and every read
25 s late; the result must not change. A real core keeps the real clock. The fake core listens on its socket, so
shepherdr-task's session tracker (its own process, on the real clock) never counts it gone. A step's snapshot is one the
service built from a read of the task lists that began after the step and came back whole: the fake core logs how
each read ended, and the look (`snapshot.ts follow`) stays open until then, probes the service (a folder list over
the same link, answered in order) until it started no new read, and lets its build timer run. A read that
failed, came back after the service stopped waiting, or hasn't come back after 600 s fails its run at that step,
instead of an older snapshot standing in for it. The run's JSON files (the fake core's `state.json`, the fake GitHub's
`gh.json` and `checks.json`) go through `test/flow/whole.py`: written whole at once, read again until whole, never
half a file taken for none. When the setup of the cases fails (unittest then counts only the other classes' tests),
the error lists every run that failed, the step it was on and its service's log.

A case that needs other checks than one passing `check`: write `checks.json` in the run's fake-gh folder (`Flow.set_checks`:
the rows as GitHub lists them, and the names the base requires); the fake gh answers the pull request's view, the
required-checks query and the check-runs read from it. The merge guard's cases (`MERGE_GUARD`) use it.

By hand before ready, when a change touches herdr-core calls: the same path on throwaway real herdr-core sessions,
with script agents. Each run's core gets its own `XDG_STATE_HOME` and `XDG_RUNTIME_DIR`, its session (`flow<pid><letter><n>`)
is named on every `hc` call, and the run stops that core and removes its folders, the scratch repo and its worktrees
after. Never in CI. The worker's stand-in leaves a mark when its terminal starts it, so an installed agent CLI never
runs unnoticed. The Assistant there is a script that never reports an agent status, so shepherdr-task holds its news
(news.py waits_for_news) and that delivery is checked only on the fake core.

```bash
cd test && FLOW_REAL_CORE=1 python3 -m unittest -v test_flow
```

## Self-hosted runners

GitHub gives this account only two or three hosted jobs at once, and one Check run has about 28 (#1161). So the
checks also run on 8 runners of our own on the machine that serves Shepherdr, `tools/runners/`:

| File | What it is |
|---|---|
| `Dockerfile` | GitHub's own runner image (`ghcr.io/actions/actions-runner`, version pinned) plus Chrome, the GitHub CLI, Python 3, build tools and the command-line tools the tests call. Python 3.12, Node and Bun still come from each job's own `setup-*` step |
| `supervisor` | Keeps `SHEPHERDR_RUNNERS_COUNT` (8) runners alive: for each, it asks GitHub for a registration token (`gh api -X POST repos/dmalis/shepherdr/actions/runners/registration-token`: the repo, never the organisation), starts a container and hands it the token on standard input. The container registers one ephemeral runner, takes one job and ends (`--rm`); the supervisor then starts the next with a new token, so every job gets a fresh container |
| `entrypoint.sh` | The image's entry: reads that token, runs `config.sh --ephemeral`, sets the job-started hook and runs `run.sh` |
| `job-started-hook.sh` | The runner's own rule for each job it is given, before any step: this repo's push, schedule, manual run or pull request from its own branch passes; anything else fails the job |
| `gh-runners.slice` | The memory cap on all the containers together (`MemoryMax=36G`, no swap), so a busy hour kills a test job and never Shepherdr or herdr-core on this machine's ~59 GB |
| `gh-runners.service` | The systemd user unit that keeps the supervisor running. A unit of its own: it never touches `shepherdr.service`, `shepherdr-insiders.service` or herdr-core |
| `install` | Builds the image, copies the supervisor to `~/.local/share/self-hosted-runners/`, installs the unit and (re)starts it. Safe to run again |

The unit is named `gh-runners`, not `shepherdr-…`: an agent terminal's guard refuses `systemctl restart` on any name that starts
with `shepherdr`, and `install` has to restart the unit.

The unit was first installed as `shepherdr-runners`. To move it over, in your own terminal (an agent's terminal can't stop
a `shepherdr-…` unit, and `install` refuses to run while the old one is there; the supervisor also takes a lock, so two
never run together):

```bash
systemctl --user disable --now shepherdr-runners.service && unlink ~/.config/systemd/user/shepherdr-runners.service
systemctl --user daemon-reload && tools/runners/install
```

Set up or update, as the person's user, outside any task's sandbox (a task's terminal has no systemd and no Docker):

```bash
tools/runners/install
systemctl --user status gh-runners.service
journalctl --user -u gh-runners.service -f            # the supervisor's and the runners' own log
docker ps --filter name=shepherdr-box                        # the 8 containers
gh api repos/dmalis/shepherdr/actions/runners --jq '.runners[]|[.name,.status,.busy]|@tsv'
```

**What a container has.** No host mount (no home, no `~/.config`, no secrets), no Docker socket, no added capability,
no host network or PID namespace; its own network namespace (Docker's bridge); `--cpus 4`, `--memory 12g` with no swap
on top (the flow check runs ~250 processes at once and was killed at 6g), `--cgroup-parent gh-runners.slice` (all eight together: 36G), `--pids-limit 4096`, `--shm-size 1g` (Chrome). The registration token is in the supervisor's memory and the
pipe to the container only: on this machine never in a file, an argument list (`ps`, `docker inspect`), the container's
environment or a log (inside, `config.sh` gets it as an argument for the seconds it runs). The job's own `GITHUB_TOKEN` is the one GitHub gives each run. Docker here is rootless, so root in a container
is still this user's own unprivileged subuid on the host. Once, after changing Docker's setup, check that a container
can't reach the host's loopback (where Shepherdr listens) and that the limits really apply: `docker run --rm --cpus 1
--memory 64m alpine sh -c 'wget -T2 -qO- http://10.0.2.2:<the service's port> || echo unreachable'` must print "unreachable", and
`docker info` must not warn about missing cgroup limits.

**Which jobs go there.** Every job of `check.yml` and `supply-chain.yml` except the test gate has one `runs-on`
expression: the labels `self-hosted, shepherdr-box` for a run in this repo that is a push, a schedule, a manual run or a
pull request whose head is a branch of this repo, and GitHub's `ubuntu-latest` for anything else (a fork's pull request,
or a copy of this repo). A fork's code never reaches the runners; `test/tools/test_runners.py` evaluates the real
expression for each case and fails if a job's line differs. A new job in those files copies the line.

The expression is routing, not the lock: a fork's pull request runs the workflow file *it* carries, so it can ask for
these labels. The lock is `job-started-hook.sh`, set in the container's own environment, outside the pull request's
reach: it reads the event GitHub gave the runner and fails a pull request whose head repo isn't this one, and any event
but push, schedule and a manual run, before the job's first step or checkout. The test gate
stays on GitHub's runner: bubblewrap needs a user namespace and a sysctl that a container never gets.
`fork-check.yml` is untouched. Note the same machine's runners also run this repo's own branches' workflow files
(a pull request can change `check.yml`): only people and agents who can push a branch here can reach them, which is
who can already run anything on this machine.

**Fork pull requests, the repo's Actions setting** (read 6 Dec 2026, not changed): "Approval for running fork pull
request workflows from contributors" is `first_time_contributors`: a returning outside contributor's fork pull request
runs without anyone's approval, on a hosted runner. It would be safer set to "Require approval for all external
contributors" (Settings › Actions › General, or `gh api -X PUT repos/dmalis/shepherdr/actions/permissions/fork-pr-contributor-approval
-f approval_policy=all_external_contributors`). With the routing above it doesn't protect the runners, which a fork never
reaches; it keeps a fork's code off GitHub's minutes until the person looks.

**Upkeep.** The runner software updates itself at a container's start; every few months raise `RUNNER_VERSION` in the
Dockerfile and run `tools/runners/install` again (running jobs finish first: the unit restarts, so run it between
runs). A runner that was stopped mid-job stays listed as offline for a while; the next one with the same name replaces
it (`--replace`). `systemctl --user stop gh-runners.service` stops all 8 containers; their runners stay listed as offline for up to a day, and with no runner online the jobs that name them wait (up to 24 hours, then fail), so stop the service only with a plan for the queue. To go back to hosted for a while, change the one expression's labels to `'ubuntu-latest'`.

## Looking at the app

The demo, with a fictional day and no service:

```bash
bun run build
bun web/demo/serve.ts [port]      # then open it; ?case=empty and ?case=down show those states
curl -d '{"tasks":"SHOP-12","set":{"status":"done"}}' 127.0.0.1:7799/demo/change   # a row changed while it's open
```

Each tab keeps the case it was opened with (its calls carry it, and a cookie named by the demo's port backs them), so
a before and an after demo on one host, or two tabs of one demo, never reset each other. `?case=fail` makes every action fail, and every send fail as the service refuses
one (a send Not yet confirmed, with Remove). `/demo/change` takes `{ "tasks" | "places" | "artifacts" | "cards": "<id>",
"set": { … } }` or `"remove": true`, or `{ "say": "<chat key>", "text": "…" }`; a reload starts the day over.

Proof screenshots of the demo, without a script of your own: list the states as named click paths and
`web/demo/shots.ts` takes each at 390 px and desktop width, light and dark (`<name>-<phone|desktop>-<light|dark>.png`).
`web/demo/shots.example.json` takes a ready task and Settings › General; copy it and change the paths:

```bash
bun run build
bun web/demo/shots.ts my-shots.json --out <scratch>/shots [--only a,b] [--jobs 3] [--sizes phone] [--themes dark]
```

A path is a `name`, a `url` (`?place=…&page=…`, after the host), a `case`, `steps` (`click`, `type` with `text`,
`press`, `wait`, `gone`, `scroll`, `spaces`, `goto`, `eval`, `sleep`, and `change` with what `/demo/change` takes;
a step with `"on": "phone"` runs at that size only) and an optional `crop` (a selector or a box). A picture taken
some other way (a shepherdr-browser screenshot) is cut with `bun web/demo/shots.ts --crop <picture> <x,y,width,height>
--out <file.png>`, no image library needed. Selectors are Playwright's: CSS, `text=…`,
`role=button[name="Pause"]`. It does the demo's chores itself: the one-time notice, the spaces list on a phone when a
click's target is in it, any Loading waited out (`"loading": true` takes the loading screen instead), fonts,
pictures and animations settled, reduced motion and Settings' Motion off (`--motion reduced` for both on). Every
shot has a fresh demo server on a port of its own and the run its own browser profile, so runs, jobs and paths never
share a case cookie, the demo's day or a changed setting. It fails loudly, naming the path, size and step, on a
missing element, a page with no app or no words or still loading, a picture of one colour, a crashed tab or browser
or a taken port, and writes no picture for that shot; the run exits 1 after trying every path. The file's head says
the rest.

A real service that touches nothing of yours. It keeps your real HOME but its own herdr-core session, runtime folder
and folders (artifacts and settings too), and Ctrl-C (or SIGTERM) ends it all and removes it, its core's
`~/.local/state/herdr-core/<session>` too:

```bash
python3 test/throwaway.py service --page 7802      # prints its port, token, data folder and the hc line for its core
```

`--jobs` turns on its background work, whose scheduler runs the installed shepherdr-task rather than this checkout's.

Its shepherdr-task and shepherdr-artifact are wrappers that run this checkout's copies with the same variables. A page can't
use the service on 127.0.0.1 by itself, so `--page` starts `web/demo/live.ts` between them, which adds the token
(build first: `bun run build`). In a test it is `harness.Service()` ("The test harness").

Never run the service or shepherdr-task on a changed `HOME`: a scheduler on another home can overwrite every machine's
spaces.
