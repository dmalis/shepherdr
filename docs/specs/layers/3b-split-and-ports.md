# Layer 3b: the split and the two ports

Core rebuild, layer 3b. Part of #829 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 3" (3b's bullet) and
"One layer's loop"; the idea: [deep-modules.md](../deep-modules.md), "Where a slice can't stay in one module's
files" (the split) and candidate 10 (the two ports). Built with the repo's skills: **codebase-design** (modules,
seams, adapters), **domain-modeling** (one word per thing), **tdd** (the ports' tests first, through their
interface), **deprecation-and-migration** (each old path's removal, below).

**What this layer is: pure moves.** Nothing a person, an agent or a test sees changes: every command prints what it
printed, the zipapp bundles the same way, the scheduler re-execs within 15 s of a code change as before. The one
addition is the two ports, each with its real adapter and an in-memory one, which nothing in production calls yet:
the rebuilt modules (layers 5 to 9) take them as arguments.

## 1. Where this differs from the plan, and what 3b leaves to 3a, 3c and 3d

#829 builds four things in one row; 3b is the third's first half. Each item, and what holds it:

| #829's item | Layer | In 3b |
|---|---|---|
| Needs step 1 (the rule read-only) and step 2 up to push and Glance | 3a | `needs.py` is moved whole; `NoFalseNeedsYou` and `NeedsOnlyYours` pass moved (the named tests that hold today's counts) |
| "Split first, with the two port files" (deep-modules.md) | **3b** | sections 2 to 6: the split, the passes, the stages, the tests, the ports |
| Effective settings slices 1 to 3 | 3c | `effective_settings.py` gets `config` and nothing else; the read declaration is 3c's |
| The Start gate's slice 1 (start intent) | 3d | `start_gate.py` is moved whole; `Scheduled` and `DoubleStart` pass moved ("a plain `add` starts nothing") |

Where 3b differs from the plan's words:
- **The snapshot's builder** is TypeScript (`service/main.ts`), not the engine's: the plan's "one call per module"
  is a list of stages in a new `service/snapshot.ts`, below (section 4).
- **Where the plan says "each pass a function in its module's file"** the tick keeps four passes in `tick.py` until
  the module that owns each is built (section 3). The list of passes is what 3b delivers; a pass moves with its
  module.
- **The test seam `commands`** (section 5): the engine's tests patch names on `shepherdr_task.commands`. After the
  split those names live in nine files. One test helper keeps the patches working in all of them; it is the seam
  the ports delete, test file by test file.

## 2. The split of `commands.py`

`commands.py` was 3,294 lines and 25 commands (every module's, in one file). Each unit moves, with its comment and
docstring and no change to its body, to the file of the module that owns it. `commands.py` is left as a table of
names: one `from .<file> import cmd_…` line per owning file, which `cli.py` reads.

Nine files, in the order they import from (a file imports only from the ones above it):

| File (module) | Commands | Its own helpers moved with them |
|---|---|---|
| `agent_state.py` (Agent state) | | `workers`, `held_at_start`, `back_to_work` |
| `effective_settings.py` (Effective settings) | `config` | |
| `needs.py` (Needs) | `status`, `alert` | `parse_left`, `hand_up_mark`, `hand_up_settle`, `STATUS_WAIT`, `ALERT` |
| `task_records.py` (the task store's records) | `where`, `list`, `show`, `state`, `archive`, `unarchive`, `rm` | `remove_deleted_worktree`, `NOT_STARTED` |
| `delivery.py` (Delivery) | `reply`, `stop`, `fix` | `tell`, `withdraw_fix`, `STOP_WAIT_S` |
| `merge_gate.py` (Merge gate) | `merge`, `accept` | `merge_now`, `_merge_now`, `merge_failed`, `merge_waits`, `take_pr`, `set_base`, `restack`, `in_base`, `branch_tip`, `ff_merge`, `own_open_pr`, `archived_pr`, `merge_rebased`, the merge words |
| `review_ledger.py` (Review ledger) | `reviewed`, `review-more`, `review` | `rounds_used`, `rounds_this_run`, `artifact_rounds`, `review_refusal`, `moved_reviewed`, `carried_over`, `work_tree`, `unchanged_folder`, `add_round`, `REVIEWED` |
| `start_gate.py` (Start gate) | `add`, `edit`, `start`, `resume`, `switch`, `setup-failed` | `begin`, `start_again`, `just_started`, `Held`, the schedule helpers, `move_task`, `set_notes`, `brief_words` |
| `hand_in.py` (the hand-in) | `ready` | `finalize`, `quiet_ready`, `ready_words`, `pr_words`, `link_failed` |

**Why these owners.** Each follows deep-modules.md's candidates: Needs and Agent state (1, 2), the Review ledger (3),
Delivery (4), the Merge gate (5, with 9's `in_base`), the Start gate (6), Effective settings (7), the hand-in (12,
"no new module": `ready` falls out of the ledger and the gate). `fix` is a message to a Ready task's agent that takes
it back to work, so it is Delivery's; `stop` interrupts an agent and holds delivery's lock (`STOP_WAIT_S`), so it
is Delivery's too. `edit` shares every helper `add` has (the base, the notes, the schedule), so it stays with the
Start gate. A word kept: the file is named by the person's word for the module (VISION.md's Words and
deep-modules.md's), never by a function.

**Back edges, five, each a call-time import** (the idiom this package already uses for such edges), none at
import time, so no cycle: `tell` → `start_gate.just_started`, `start_gate.start_again` (it begins an agent when none
is left); `cmd_show` → `review_ledger.REVIEWED`, `rounds_used`; `cmd_review` → `hand_in.finalize`. They are where
the rebuilt modules' interfaces replace a reach: Delivery's `deliver` will take the start, Task records will ask
the ledger.

**Other modules' reads of `commands`.** Eleven files import from `commands` (`landing`, `review_records`,
`review_decide`, `review_slots`, `review_risk`, `review_design`, `overrides`, `answer_first`, `vision`, `tick`,
`ghnews`, and a few others): each import now names the owning file. Those that read through `c.open_store`,
`c.view` and `c.say` ("as the commands use them, and tests stand in for") keep reading the same names from their
real home (`store`, `output`).

**What it deletes:** `commands.py`'s 3,250 lines (moved, not removed), its 40-line import header (each file
imports only what it uses), and the `c.<name>` reach into a command file from engine modules.

## 3. The tick and the scheduler's round: lists of passes

There are two rounds, and each is a list now. They stay two: they have different guarantees.

**`tick` (the command, `cmd_tick`)** ran thirteen `try: … except Exception as e: report["<what>_error"] = str(e)`
blocks in a row. It becomes one table, `PASSES`, of `(error key, pass)` and a loop; each pass has the one signature
`(report, folder)`:

| Pass | Lives in | Error key |
|---|---|---|
| record | `revive.py` (`record_pass`) | `record_error` |
| stopped | `tick.py` (until Agent state is built) | `stopped_error` |
| reviewers | `reviewers.py` | `reviewers_error` |
| archive | `archive.py` | `archive_error` |
| the task lists (`tick_store` for each folder) | `tick.py` | none: it was never guarded |
| daily note | `daily_note.py` | `daily_note_error` |
| switch offer | `switch_offer.py` | `switch_offer_error` |
| news | `news.py` | `news_error` |
| replies | `machines.py` | `replies_error` |
| ended (end done, memory guard) | `tick.py` | `ended_error` |
| lost logs | `tick.py` | `logs_error` |
| browser | `browsers.py` | `browser_error` |
| leftovers | `leftovers.py` | `leftovers_error` |

Order, error keys and the report's text are kept exactly. A pass that took no folder gets `folder=None`. The four
that stay in `tick.py` use its helpers and its tests' patches (`tick.at_work`, `tick.exited_early`); each moves
with the module that owns it (stopped and ended: Agent state, layer 6; lost logs: Delivery's session reads).

**The scheduler's round (`automations.one_pass`)** is the background scheduler's, and it is a different sequence with
its own guarantees (the design round's finding). It takes the tick lock (waiting up to `LOCK_WAIT_S`, never
skipping: SHEP-34), then runs, in this order:

| Step | Lives in | What it keeps |
|---|---|---|
| `stopped_pass` | `tick.py` | **first**: a run its provider just stopped holds its schedule in this same round (#754) |
| each folder: `automations_pass` then `tick_store` | `automations.py`, `tick.py` | one folder's error never stops the rest (SHEP-423); **its event record goes back as it was** (`seen_all[slug]`) when its save fails, so its events stay news for the next round |
| `archive_pass`, `news_pass`, `end_done_pass` + `memory_guard`, task temp folders (`task_tmp.sweep`), `lost_logs_pass`, `cli_check_pass`, `machines_pass`, `home_pass` | their files | each in its own `try`, a failure printed as `HH:MM:SS <label>: <error>` and never stopping the scheduler |

Only the eight tail steps become a table, `ROUND_AFTER = ((label, step), …)`, in that order, printed with the same
label; the lock, the `stopped_pass` first step, and the per-folder loop with its record restore are untouched (they
are not a list of independent passes: the first two are ordering guarantees and the loop has state). The standalone
tick's error behaviour (a key in the report, `tick_store` unguarded) and the scheduler's (a printed line, the folder
loop's restore) stay separate: a test for each holds its text (`test_shepherdr_task`'s `Tick` and `Scheduled` classes,
plus new ones for `ROUND_AFTER`'s order and its isolation: a step that raises prints its label and the next one runs).

Inside `tick_turn` the per-task steps stay as they are: they are one `if/elif` chain over a task's state, not
independent passes, and a rewrite of them is Agent state's and the Start gate's.

## 4. The snapshot: a list of stages

`service/main.ts` builds the page's snapshot by nesting seven calls (`withFeedback(stalls.apply(alertNewAnd(withAsks(
withTriage(withNext(compat.snapshot(…)))))))`). `service/snapshot.ts` (new) is `buildSnapshot(base, stages, b)`: each
stage is `(snap, b) => snap` with a name, the stages are a list in the order of the nesting, and a stage that throws
is the same as today (`alertNewAnd` keeps its own `try`). `main.ts` lists the stages once. The stages whose code is
small and self-contained (`withAsks`, `withFeedback`) move to their module's file (`person-asks.ts`, the feedback
module); the others stay where their closures are and are named in the list. The order is held two ways: a test of
`buildSnapshot` through fake stages (the order, and a throwing stage's error not swallowed), and a test of the
**production list** (`STAGES`, exported) that builds a snapshot through the real stages from a small state and checks
what the nesting guarantees today: an open question and a Triage item reach Needs *before* alerts are counted
(`alertNewAnd` sees them), and a stalled task stays out of the alert counts (`stalls.apply` comes after it).

## 5. Tests: each module's in a file of its own

`test_shepherdr_task.py` (26,941 lines, 134 classes) is split by module into files named `test_task_<module>.py`
(`schedules`, `start_gate`, `agent_state`, `delivery`, `merge_gate`, `needs`, `review_ledger`, `task_records`, `hand_in`;
the old file keeps only its compile and plugin checks). A class that reuses another's `setUp` stays in the same file
as it; what they share (`Store`, `SpaceCores`, `PrLooks`, the fake-hc scripts) is `test/task_kit.py`, and the files that
reused a class (`test_prompts`, `test_stalls` and the rest) name its new file. CI runs them as the shepherdr-task job. No test body changes. The patches on `commands.<name>` (about 600) stand: `test/cmdspace.py` gives the
tests a `commands` object whose `patch.object` puts a value on every file that holds that name (the nine above and
the engine files that used to read it through `commands`), and restores each. It is a **transitional seam**: it is
named in docs/develop.md, and each module's rebuild replaces its tests' patches with a port argument and deletes
the names it no longer needs. A guard in `test/test_repo.py` fails when a *new* test file imports `cmdspace`
(the list is fixed at this layer's) so it can only go down.

**What the files being split carry with them:**
- `test_review_wake.py` read `def cmd_resume` out of `commands.py` as text (to check a call's order). It now reads the
  function through `inspect.getsource(start_gate.cmd_resume)` of the file that owns it, so a move can't break it again.
- `no_base_ci` (module setup that turns the base's CI read off for the whole run) is imported by the monolith and by
  other test files at module scope. It stays one shared module imported first by every `test_<module>.py` that needs it,
  as before, and the split files import it the same way (a test that runs alone is still isolated: the same
  `home_guard` and `no_base_ci` lines open each file).
- Fixtures other files import from the monolith (`Scheduled`'s `setUp`/`run_cmd`/`tick_at`, the helper classes
  `PrLooks` and `OwnBackgroundWork`) go to the file of their class, and the files that import them name that file.
- **Each case is found once.** A script lists the case ids before and after (`unittest` discovery, sorted), and the
  two lists are equal but for the file in each id: 1,355 tests in the monolith's baseline; the same number after.

## 6. The two ports

Two small modules, each: the interface (a class with the methods and their results, documented), the real adapter,
and, in `test/memory_ports.py`, an in-memory adapter, with the same cases run against both (`test/test_ports.py`). A
rebuilt module takes the port as an argument (`core`, `forge`), with the real adapter as the default at the program's
edge (the CLI's entry), never inside the module. Words, from the person's and the repo's: *terminal* (not "pane"),
*label*, *document*, *machine*, *pull request*, *checks*, *base*.

**Both real adapters are facades over the code that reads each answer today**, not a second reading of it
(`github.pr_view`, `github.check_rows`, `main_breaks.read`, `base.hc_json`, `carry_over.rpc`): a rebuilt module moves
those into the adapter when it is rebuilt, and until then there is one reading, not two.

### 6.1 `herdr_core_port.py`: herdr-core

| Call | Answers | Behind it today |
|---|---|---|
| `terminals(all=False)` | list of terminal records; finished ones only with `all` | `hc ls --json` (`base.hc_json("ls")`) |
| `terminal(ref)` | one record, or `None` | `hc get <t> --json` |
| `status(ref)` | the terminal's reported status, or `None` | the `status` of `get` |
| `label(ref, labels)` | `True` when set; a `None` value clears the key | `hc label <t> k=v …` |
| `send(ref, text)` | `True` when delivered | `hc send <t> <text>` (never forced into a blocked program) |
| `read(ref, lines=0)` | the screen and history, or `None` | `hc read` |
| `kill(ref)` | `True` | `hc kill` |
| `events(terminal=None)` | one record per change, in order, until the stream ends or the caller closes it | `hc events --json` |
| `doc_get(name, on=None)` | `{value, version}`, or `None` | the API's `doc.get` (`hc connect`, `carry_over.rpc`) |
| `doc_set(name, value, version, on=None)` | `{version}`, or `{error}` when `version` is stale | the API's `doc.set` |
| `machines()` | the machines and each one's state | the API's `machine.list` |
| `exec(argv, on=None, timeout=60)` | `{code, stdout, stderr, truncated}`, or `None` | the API's `machine.exec` |

- **`exec` and the cut (#820).** herdr-core cuts a program's output at 8 MiB and says `truncated`. `exec` returns that
  flag, and the same case runs against `MemoryCore` (which cuts at the same size): a caller that needs a whole answer (a
  task list) must refuse a cut one. The real adapter's case is the flow check's `hc connect` answering a `machine.exec`
  with `truncated` (the adapter passes the flag through; the cut itself is herdr-core's, held by `service/list-reads.test.ts`).
- **Events: how they open, recover and close.** The Python engine holds no snapshot of the terminals, so the port has
  none: a caller reads `terminals()` for the list and `events()` for what changes after. The real adapter opens
  `hc events --json` (one JSON line per change), ends when herdr-core's stream ends, and kills the process when the
  caller closes the generator. A gap (`hc events` says `missed`) or an end is the caller's cue to read `terminals()`
  again. `service/hub.ts`'s own `events.subscribe` (which replaces its terminal list on `missed`) is TypeScript and is
  not moved. There is no `since` cursor: herdr-core has none, and a made-up one would mean nothing to the real adapter.
  `MemoryCore.events` yields the same records and `missed` first after `forget(n)`.
- **Real adapter `HcCore`** goes through `base.hc_json`, `base.run` and `carry_over.rpc`, the three doors the engine
  already goes through (so `guard.py`'s refusal of a live-session `hc` from a task's terminal still holds, and a test's
  fake `hc` on `PATH` still works). No new door.
- **In-memory adapter `MemoryCore`** keeps herdr-core's rules a module's tests must see: a document's `version` is
  checked and a stale write refused; an exec's output is cut at 8 MiB and says `truncated`; a finished terminal is not
  in `terminals()` unless `all`; `send` never types into a blocked terminal.

### 6.2 `github_port.py`: GitHub

| Call | Answers | Behind it today |
|---|---|---|
| `pr_view(repo, number)` | the pull request as `github.pr_view` returns it (its checks as `statusCheckRollup`, `checks_unknown` when they can't be read), or `None` | `gh pr view … --json`, the checks' REST fallback |
| `checks(repo, sha)` | `{rows, whole, limited}` | `github.check_rows`: `gh api …/check-runs` and `…/status` |
| `merge(repo, number, head, method, base)` | `(ok, err)`: merged exactly at `head`, never `--delete-branch`; with `base` (#882), refused (`moved(err)`) when it merges into another branch, read right before the call (GitHub pins only the head) | `gh pr view --json baseRefName`, then `gh pr merge … --match-head-commit` |
| `base(repo, branch)` | `{commits, required, seen_ci}`, or `None` | `main_breaks.read`: the base's newest commits, its required checks, whether any commit seen has a check |

- **What a check read says, in four states** (the design round's finding: a partial answer must not clear a hold or leave
  a task waiting for the wrong reason): *complete* (`whole` true, rows are all of them); *partial* (rows, `whole`
  false: one of the two REST reads failed, so a failure may be missing: callers treat it as unseen, as `merge_guard.unseen`
  does); *unavailable* (no rows, `whole` false); *rate-limited* (`limited` true, from `ghbudget.held`: rows say nothing).
  `base` keeps the evidence `main_breaks.judge` needs to tell a base with no CI from one whose checks are missing:
  the commits, the required names and `seen_ci`; it returns `None` where any of them couldn't be read ("never green").
- **The merge stays one door (#411), and its caller too.** `merge_guard.pr_merge` now asks `GhCli(call).merge` (`call`:
  the caller's `gh`, as before), after its holds and after the landing record is saved, in the same order as before. The
  guard test in `test/test_repo.py` holds both halves: no `gh` call named `pr` `merge` outside `github_port.py`, and no
  `.merge(` of a forge outside `merge_guard.py`. The first module whose tests use `MemoryForge` is the Merge gate's
  rebuild (layer 8); 3b only moves the one call.
- **Real adapter `GhCli`** goes through `github.gh`, looked up at each call (so tests that patch `github.gh` still do):
  its request-limit budget (`ghbudget`), its "gh isn't installed" answer and its no-network answer all stay.
- **In-memory adapter `MemoryForge`:** pull requests, their check reads and their bases as data; `merge` refuses a head
  that isn't the pull request's current one ("Head branch was modified", as GitHub says) and a closed one; the
  request limit can be set (`limited`), and every call then answers as GitHub's limit does.

### 6.3 What uses them in 3b

- **`merge_guard.pr_merge` uses `GhCli.merge`** (above): the one production call.
- Their own tests (`test/test_ports.py`): the same cases against the in-memory adapter and the real one on the flow
  check's stand-ins for `hc` and `gh` (nothing real runs); the real throwaway core is the opt-in
  `SHEPHERDR_REAL_CORE=1` run of `test_guard`.
- **One module's tests, moved to the in-memory adapters** (section 5b): the proof the seam is real. Every other
  module's per-test fakes are deleted by its own rebuild, not here (deprecation-and-migration: no old path is removed
  before its replacement is called).

## 7. What it adds, what it deletes, and the ratchet

**Measured** (`python3 test/ratchet.py`, the ceiling the layer started at: 99,305 code lines, 560 duplicated; main's ceiling when it was rebased: 99,197):
99,191 code lines and 560 duplicated at the end, so the layer opens no allowance and `--write` lowers the ceiling by
six (service's own stays at 17,522: the snapshot's two stage helpers sit four lines above it, paid for by mods/tasks). The pure moves cost nothing (a function moved is counted once in each tree); what the layer adds is the two ports
(`github_port.py` 41 lines, `herdr_core_port.py` 87), the two tables (`tick.PASSES`, `automations.ROUND_AFTER`) and
`service/snapshot.ts` (5). What it deletes, named:
- `tick.guarded()`: one block for the fifteen `try / except Exception: report[...]` blocks of the tick, the folders'
  turn and the queue's loop, and `base.later()`, the one lazy step that the tick and the round each had.
- `automations.ended_step`, which repeated `tick.ended_pass`; `HcCore.read` and `MemoryCore.read`, with no caller.
- Dead code that no test or caller reached: `machines.edges`, `feedback.gh_with_body`, `issue_link.inside_marks`, `triage.check_worked`,
  `takeover.here_state`, `settings.repo_key`; and the imports no file used (browsers, launch, leftovers, machines, news,
  overdue, queues, review_risk, scheduler, settings, store, tick, triage, triage_public).
- A function-local `from . import x` repeated in a file, hoisted to the top of it where that makes no cycle
  (channel_run, ghbudget, issue_link, launch_gate, news, overrides, queue_owed, ready_again, review_decide,
  review_records, review_slots, schedule_gate, space_resume, triage*, vision_start). **Not done:** a *name* import
  (`from .x import y`) is never hoisted: it makes a cycle, and the tests that patch a name at call time stop working.

**Timing** (`python3 test/timing.py flows task-start check --runs 3 --idle 0`, this checkout, against layer 1's baseline in
communication.md): task start seen 277 / 307 / 308 ms (p50 307; baseline 407 / 438), received 173 ms (baseline 267 / 294);
check seen 63.4-63.6 s, received 63.3-63.4 s (baseline 71.2 / 72.3 s and 71.0 / 72.1 s). No flow is slower. Three runs
each, so the p95 is the slowest of three.

Outside the layer's area, and so named for the hand-in: the dead functions and unused imports above are in files this
layer otherwise only reads.

## 8. Proof, as the plan asks

- The same tests pass, moved: `cd test && python3 -m unittest test_shepherdr_task` and each new `test_<module>.py`,
  plus `test_repo`, `test_review_wake` and the other engine files; the count of tests before and after is equal.
- `bun test service core web` from the repo root, with `bunx tsc`.
- Output unchanged: `shepherdr-task --help` and every subcommand's `--help` byte for byte before and after
  (a script comparing them); `bin/shepherdr`'s bundle (`base.bundle()`) lists every new file.
- Nothing changed for a person: no UI, no setting, no message.

## 9. What it leaves out

- Moving the tick's four own passes and `tick_turn`'s steps (layer 6 and the Start gate's).
- Moving other big files' functions to their module (`github.py`, `landing.py`, `news.py`): only `commands.py`,
  the tick, the snapshot and the tests are 3b's.
- Switching any module to the ports (each rebuild's), and deleting the `cmdspace` seam (the same).
