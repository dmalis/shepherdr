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

- **#829's "Must add" items are none of 3b's.** They are Needs' (3a), the settings' read side (3c) and the start
  intent (3d). 3b moves their files and breaks none: the tests that hold them (`NoFalseNeedsYou`, `NeedsOnlyYours`,
  `Scheduled`, `DoubleStart`) pass moved.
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

## 3. The tick: a list of passes

`cmd_tick` ran thirteen `try: … except Exception as e: report["<what>_error"] = str(e)` blocks in a row. It becomes
one table, `PASSES`, of `(error key, pass)` and a loop; each pass has the one signature `(report, folder)`:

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
Inside `tick_turn` the per-task steps stay as they are: they are one `if/elif` chain over a task's state, not
independent passes, and a rewrite of them is Agent state's and the Start gate's.

## 4. The snapshot: a list of stages

`service/main.ts` builds the page's snapshot by nesting seven calls (`withFeedback(stalls.apply(alertNewAnd(withAsks(
withTriage(withNext(compat.snapshot(…)))))))`). `service/snapshot.ts` (new) is `buildSnapshot(base, stages, b)`: each
stage is `(snap, b) => snap` with a name, the stages are a list in the order of the nesting, and a stage that throws
is the same as today (`alertNewAnd` keeps its own `try`). `main.ts` lists the stages once. The stages whose code is
small and self-contained (`withAsks`, `withFeedback`) move to their module's file (`person-asks.ts`, the feedback
module); the others stay where their closures are and are named in the list. The order is held by a test in
`service/snapshot.test.ts` that builds a snapshot through fake stages and checks the order and that a throwing
stage's error is not swallowed by the next.

## 5. Tests: each module's in a file of its own

`test_shepherdr_task.py` (26,941 lines, 134 classes) is split by module into files named `test_<module>.py`; the
classes move whole, with the helpers they inherit from (`PrLooks`, `OwnBackgroundWork`, `AcceptCommandNews`) in the
same file. No test body changes. The patches on `commands.<name>` (about 600) stand: `test/cmdspace.py` gives the
tests a `commands` object whose `patch.object` puts a value on every file that holds that name (the nine above and
the engine files that used to read it through `commands`), and restores each. It is a **transitional seam**: it is
named in docs/develop.md, and each module's rebuild replaces its tests' patches with a port argument and deletes
the names it no longer needs. A guard in `test/test_repo.py` fails when a *new* test file imports `cmdspace`
(the list is fixed at this layer's) so it can only go down.

## 6. The two ports

Two small modules, each: the interface (a class with the methods and their results, documented), the real adapter,
and, in `test/`, an in-memory adapter and the tests that run the same cases against both. A rebuilt module takes the
port as an argument (`core`, `forge`), with the real adapter as the default at the program's edge (the CLI's
entry), never inside the module. Words, from the person's and the repo's: *terminal* (not "pane"), *label*,
*document*, *machine*, *pull request*, *checks*, *base*.

### 6.1 `herdr_core_port.py`: herdr-core

| Call | Answers | Behind it today |
|---|---|---|
| `terminals(all=False)` | list of terminal records (address, labels, status, program) | `hc ls --json` (`base.hc_json("ls")`) |
| `terminal(ref)` | one record, or `None` | `hc get <t> --json` |
| `status(ref)` | the terminal's reported status (`working`, `idle`, `blocked`, …) or `None` | the `status` of `get` (a turn counted as `at_rest` in `base.rest_record`) |
| `label(ref, labels)` | `True` when set; `None` as a value clears | `hc label <t> k=v …` |
| `send(ref, text)` | `True` when delivered to the terminal | `hc send <t> <text>` |
| `read(ref, lines=None)` | the screen and history | `hc read` |
| `kill(ref)` | `True` | `hc kill` |
| `events(since=None)` | an iterator of change records: first a snapshot, then each change in order; `missed` after a gap | `hc events --json` (the service's `hub.ts` reads it too) |
| `doc_get(name, on=None)` | `{value, version}` | the API's `doc.get` (`hc connect`, `carry_over.rpc`) |
| `doc_set(name, value, version, on=None)` | `{version}`, or a refusal when `version` is stale | the API's `doc.set` |
| `machines()` | the machines and each one's state | the API's `machine.list` |

- **Real adapter** `HcCore`: the calls above through `base.hc_json`, `base.run` and `carry_over.rpc`, the three doors
  the engine already goes through (so `guard.py`'s refusal of a live-session `hc` from a task's terminal still
  holds, and a test's fake `hc` on `PATH` still works). No new door.
- **In-memory adapter** `MemoryCore` (`test/memory_ports.py`): terminals, labels, documents and machines as dicts;
  `send` appends to the terminal's inbox; `events` yields from a log. It keeps herdr-core's rules a module's tests
  must see: a document's `version` is checked and refused when stale; an exec's output is cut at 8 MiB and says
  `truncated` (the must-keep of #820); a terminal that finished is not in `terminals()` unless `all`.
- **Throwaway** (`test/harness.py`) stays the real adapter's test harness: the shared cases run against it under
  `SHEPHERDR_REAL_CORE=1`.

### 6.2 `github_port.py`: GitHub

| Call | Answers | Behind it today |
|---|---|---|
| `pr_view(repo, ref, fields)` | the pull request as a dict, or `None` | `gh pr view <n or branch> --repo … --json …` |
| `prs(repo, head=None, state="open")` | list of pull requests | `gh pr list …` |
| `checks(repo, sha)` | the checks' records for a commit (name, state, conclusion) | `gh api repos/…/commits/<sha>/check-runs` and `/status` |
| `merge(repo, number, head, method)` | `(ok, why)`: merged exactly at `head` (`--match-head-commit`), never `--delete-branch` | `gh pr merge` (`merge_guard.pr_merge`, the one caller) |
| `base(repo, branch)` | the base's newest commit and its checks, as `{sha, state}` | `gh api repos/…/branches/<b>` and the checks above |

- **Real adapter** `GhCli`: the calls through `github.gh()`, the one door: its request-limit budget (`ghbudget`), its
  "gh isn't installed" answer and its no-network answer all stay. It returns `None` / `(False, why)` where `gh()`
  returned `(False, "", err)`.
- **The merge stays one door.** `GhCli.merge` is what `merge_guard.pr_merge` calls (#411); the guard test in
  `test/test_repo.py` that holds "one `gh pr merge`" is updated to name the adapter's method as the one place. No
  other call to `gh pr merge` is added.
- **In-memory adapter** `MemoryForge` (`test/memory_ports.py`): pull requests, their checks and their base as data;
  `merge` refuses a head that is not the pull request's current one, as GitHub does; a request-limit answer can be
  set to return, so a module's tests meet it.

### 6.3 What uses them in 3b

Nothing in production: the engine's modules call `hc_json`, `run` and `gh` as they do, and keep doing so until each
is rebuilt (its layer's pull request switches it to the port and deletes the old calls). In 3b the ports are held
by:
- their own tests, the same cases against the in-memory adapter and the real one (the real `HcCore` and `GhCli`
  through a fake `hc` and a fake `gh` on `PATH`, as the existing tests do; the real throwaway core under
  `SHEPHERDR_REAL_CORE=1`);
- one module whose tests already fake `hc` or `gh` only as a pull request's view or a terminal's status, moved to
  the in-memory adapters as the proof the seam is real: its per-test fakes are deleted in the same commit.
  Every other module's fakes are deleted by its rebuild, not by 3b (deprecation-and-migration: no old path is
  removed before its replacement is called).

## 7. What it adds, what it deletes, and the ratchet

- **Adds:** nine file headers (docstring, imports), the table, the pass list, the stage list and the two ports'
  interfaces and real adapters. Tests and the in-memory adapters are not counted.
- **Deletes:** `commands.py`'s import header and the one-writer-per-name duplication of `c.<name>` reads; the tick's
  thirteen blocks; the snapshot's nesting.
- **The ratchet** (test/ratchet.py) has to end at or below its ceiling (99 305 code lines, 560 duplicated lines). The
  new headers and ports are not free, so the layer opens with a budget (`--open 3b`) only if the counts are above
  after the moves, and the same pull request closes it: the headers are paid for by the deleted header, the pass list
  and the stage list, and the ports' real adapters are written as thin calls through the doors above.
- **Measured** (written into this note when built): the ratchet's counts before and after; the timing flows "task
  start" and "check" against layer 1's baseline (the same p50 and p95 within noise, as a pure move costs one import
  per file); the cheap end-to-end smoke run (needs the trusted test folder; if a trust prompt appears it is "not
  run: the test folder isn't trusted yet", never answered).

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
