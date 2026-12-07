# Layer 3d: the start intent

Core rebuild, layer 3d. Part of #829 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 3" (3d's bullet and its
must-adds); the idea: [deep-modules.md](../deep-modules.md), "6. Start gate", slice 1, and decision 7. Built on
3b's files ([3b-split-and-ports.md](3b-split-and-ports.md)): the commands in `start_gate.py`, the gate in
`launch_gate.py`. Skills: **codebase-design** (this note), **tdd** (the tests below first, through the commands).

**What it is:** adding a task and starting it become two named actions. **Start** (`add --start`) adds the task and
starts it with one command. **Add for later** (a plain `add`) records no intent: its row says "Not started · added
by …" and nothing starts it. The Start gate gets its first entry: a task never started has no first worker without
an intent.

**When it builds:** after layer 3b is switched over in Insiders (rebuild.md, Part 4, step 1). Until then this note
is the design, reviewed, and nothing is built.

## 1. The record

Two fields on the task record, each with one writer (`launch_gate.py`):

| Field | Shape | Written by | When |
|---|---|---|---|
| `added_by` | `"person" \| "assistant" \| "agent" \| "schedule" \| "triage"` | `launch_gate.added(t, by)` | every new task, in the same write as the task |
| `start_intent` | `{when: "now" \| "at" \| "after", by, at}` | `launch_gate.intend(t, when, by)`; `intend(t, None)` takes it back | the write that authorizes the work, or takes it back |

- **Who** (`by`) is `launch_gate.caller(args)`, the one reader of the caller, until layer 5b's `caller()`:
  - `args.by_agent` (a call an agent sent on with `--on` or `--detach`: `cli.py` adds `--by-agent` for every
    action, `add` and `start` among them, before the caller's terminal is lost) → `agent`;
  - else `overrides.kind()` of the caller's terminal labels, read through the herdr-core port (`HcCore`, or 3b's
    `MemoryCore` in tests): `assistant`, `agent`, or `person` for no terminal.
  - Shepherdr's own processes name themselves, never through `kind()` (which reads no terminal as the person): a
    schedule's run is `schedule` (`automations.fire`), and Triage's fix is `triage` for both its add
    (`triage_fix.adding()`) and its start (`triage_fix.start` passes `--by triage`, a hidden flag only Shepherdr's
    own calls give, refused from an agent's terminal as `--by-agent`'s rule refuses).
  - `launch_gate.person(args)` becomes `caller(args) == "person"`: today it reads the same rule through
    `vision_hold.by_person`; one reader instead of two.
- **When** it was added is its `created`. A task moved to another folder (`move_into`) keeps its `added_by` and its
  first `created` (today the copy gets a new one: kept as `added_at` on the copy, read before `created`).
- **Older writers, no migration.** `intent_of(t)`: its `start_intent`; else queued means `after` and scheduled means
  `at`, for any record; else none. The pending start is read from the write that made it, not from who created the
  task: a record queued or scheduled by an older install (before this layer, or the previous install tag during a
  rollback, which writes `scheduled_for` and no intent on a task 3d added) still starts after the upgrade. (Round 1
  had the fallback only for records with no `added_by`; round 2 showed a rollback then strands authorized work.)
  - What catches a new path that sets queued or scheduled and forgets the intent is the guard test, not the gate at
    run time: `OneStartIntent` fails on any assignment of `"queued"` or `"scheduled"` to a task's state outside
    `launch_gate.py`'s two helpers, `queue(t, plan, when, by)` and `schedule_at(t, at, by)`, which write the state and
    the intent in one call. `schedule()`, `queue_at_add`, `start_in`, the tick's due pass (scheduled → queued keeps its
    intent), `automations.fire`, `after_merge` and `put_back` go through them.
  - A To do task's row says "Not started" without "added by" when the record has no `added_by`.
- **Who writes and clears the intent.** Every path that authorizes, through `intend`:
  - `schedule()`, the one place a task becomes scheduled (`add --at`, `start --at`, `edit --at`): `at`;
  - `add --after` and `edit --after` queue nothing: they stay inert until a start (#1176 took out `queue_at_add`);
  - `start_in` (below): `now`, or `after` when it waits for tasks it comes after;
  - `automations.fire` and `after_merge`'s follow-up: `now`.
  Every path that sends a task back to To do takes it back: `unschedule()` (`edit --at ""`) and `reopen` to To do
  (`task_records.py`'s state change, which already drops its queue and schedule). A failed start that stays queued
  (`queue_stall.put_back`, `couldnt_start`) keeps it: the work is still authorized.
- The words for `by` live in the app (`web/shared/view.ts`): you, the Assistant, an agent, its schedule, Shepherdr's
  Triage (docs/develop.md's name for Shepherdr's own work).

## 2. The Start gate's first entry

`launch_gate.py` (the gate) grows:

- `may_start(t) -> None | words`: the gate's list, today one entry: **a task never started (`started` unset) with no
  intent** → "Nothing started it: it was added for later. Start it with shepherdr-task start." A task that has
  started before (a resume, a restart, a switch, a follow-up's own agent) passes: the entry is about the first worker.
  Slice 2 adds the other holds to this list, one per pull request.
- **Asked at the shared boundary, `launch_gate.task_start`,** which every worker launch goes through (OneLaunchGate
  pins it): `begin()`'s, and `start_again()`'s, so `switch` and `resume` too. A refusal there raises as the provider
  stop's does, and the task stays as it was.
- **Asked first in `begin()` as well,** before it makes a worktree, a branch or a setup, so a refusal changes nothing.
  Both ask the same function; there is no second rule.
- **`switch` on a task never started:** today it takes a To do, queued or scheduled task straight to Working and
  starts it, and a scheduled one starts early. Now `switch` checks `may_start` and refuses a task with no intent; on
  one that has an intent, it keeps today's behaviour only for a task that may start now (To do or queued with
  intent `now` or `after` whose tasks are done); a scheduled task is refused with "It is scheduled for <time>:
  start --now to start it early". The app never offers Switch on a task not started (its menu shows Start), so this
  changes no screen.

Turned down: asking it in the tick's queue loop only. The tick never starts a To do task today (it reads `queued`
alone), so there it would test nothing; the launch is where a forgotten intent would start work.

## 3. The callers

| Caller | Today | Now |
|---|---|---|
| `add` (Add for later) | To do | To do, `added_by`, no intent; its answer says "Not started: nothing starts it until a start" |
| `add --start` (new) | `add`, then `start` | write 1: the task, `added_by`, intent, queued with its plan; then the same start as `start` (section 4) |
| `add --start --at` / `--in` | | refused before anything is written: "--start starts it now; --at or --in start it later: give one" |
| `add --after` | queued (`queue_at_add`) | To do, no intent, until a start (#1176) |
| `add --at` / `--in` | scheduled, starts nothing now | the same, with the intent `at`; must-add test: it starts nothing before its time |
| `start` (also `--at`, `--now`) | begins, queues or schedules | the same, with the intent by the caller |
| `edit --at` / `edit --at ""` | schedules / back to To do | the same; the intent `at`, or taken back |
| `switch` on a task never started | starts it, a scheduled one early | refused without an intent; a scheduled one refused (section 2) |
| A schedule's run (`automations.fire`) | adds and starts in one write | the same, `added_by` and intent by `schedule` |
| A follow-up (`after_merge`) | adds and starts in one write | the same, by its caller; its queue-or-begin is the shared one |
| Triage's fix | `add`, then `start` by job | the same commands; both by `triage` |
| The Assistant's template | `add` each, then a loop of `start` | **moved to `add --start`** (below) |
| The app's Start on a To do task | `start` | unchanged: the person's own `start` records the intent |

**The Assistant's command contract.** `add --start` takes `start`'s routing flags, `--space` and `--parent` (`add`
already has `--space`, `--agent`, `--model` and the rest; `--parent` is new on `add`, used only with `--start`). Its
`--json` answer is `start`'s, plus `ref` and `started`: `{ref, started: true, terminal, parent, folder, branch}` when
it started, `{ref, started: false, queued: true, reason}` when it waits, and on a failed launch `{ref, started:
false, queued: true, error}` with exit 1; a refused check is `{error}` with exit 1 and no `ref` (nothing saved). The
template keeps the whole answer and the exit, never only `.ref`:

```sh
out=$(shepherdr-task add "Add the API route" --prompt "…" --folder "$REPO" --start --space "$SPACE" --parent "$HC_TERMINAL_ID" --json); code=$?
A=$(printf '%s' "$out" | jq -r '.ref // empty')
# code 0 and started: it works; code 0 and queued: it starts by itself (reason says after what); code 1 with a ref:
# saved and queued, its start failed (error says why: tell the person, never add it again); code 1 without a ref:
# nothing was added (error says why)
```

and "Add a task to …, don't start it yet" stays a plain `add`. The words the Assistant is sent change, so
`test/flow/differences/829.json` names each difference.

## 4. `add --start`: the order of the writes

Round 1: a worker must never run before its task and intent are saved. Round 2: nor may the scheduler take a start
the command hasn't checked, or launch a second worker when the first one's reply was lost. So `add --start` (and
`start`, which shares `start_in`) is a checked plan, a claim, then one launch:

1. **Write 1, under the store's lock:** `start_in` runs every check `start` runs today (channel, already running,
   done, the `--here` worktree refusal, branch, pull request, agent CLI) and works out the full plan (argv, space,
   parent). Only then does it save the task, `added_by`, the intent and state queued with that plan, plus a
   **launch claim** `launching: {id, at}` (a fresh id per attempt). A refusal saves nothing (`add --start`: no task;
   `start`: the task as it was).
2. **The launch, under the lock again:** the command re-reads the task, finds its own claim, and calls `begin` with the
   saved plan. `begin` passes the claim's id to the launch, which labels the new terminal `shepherdr.launch=<id>`
   beside today's `shepherdr.task`. The save clears the claim and records the agent.

The scheduler and the claim:
- **The queue skips a task with a fresh claim** (younger than `STARTING_MS`, 120 s): the command owns that launch, so
  a scheduler pass between the steps neither starts it nor makes the command say "already running".
- **A claim older than that is reconciled before any retry:** the queue (or a later `start`) asks herdr-core, through
  the port, for a terminal labelled with the claim's id. Found: the launch happened and only its save was lost; the
  task records that agent as started (state running), and nothing is launched again. Not found: the claim is dropped
  and the task starts as any queued one.

What each failure leaves:
- **A crash before write 1, or a refused check:** nothing new on disk.
- **A crash after write 1, before the launch:** a queued task with its intent and a claim; after 120 s the queue finds
  no terminal with the claim's id and starts it. Nothing is lost and the task is never inert by accident.
- **A crash after the launch, before its save (the lost reply):** the queue finds the terminal by the claim's id and
  adopts it: one worker, never two, also while that terminal is still in its setup.
- **A launch that fails with words:** the claim is dropped, the task stays queued with its intent, the queue's own
  failed-start record says why on its row (`queue_stall.couldnt_start`), and the answer says: added, couldn't start,
  the words, and that it stays queued. (Round 1's "back to To do" was turned down: an authorized task would be inert.)
- **A provider's stop:** held in the queue, as `start` today (`Held`), its claim dropped.

**The launch seam for the tests** (round 2's follow-up): the herdr-core port gains `run(argv, name, labels, parent,
cwd, env) -> terminal record`, implemented by `HcCore` (today's `hc run --bg`, moved from `launch.py` behind
`launch_gate.task_start`) and by `MemoryCore` (adds a live terminal with those labels, its status "starting"). The
tests then go through the command, the real gate and the scheduler, with herdr-core as data; `terminals()` with a
label filter is what the reconcile reads.

**The dependency hold** (finding 4): `add --start --after` keeps the dependency it just declared. `start_in` skips
`go_past()` (the release past predecessors that ended without merging) when the start is `add --start`'s own; only a
later, deliberate `start` goes past them, as #745 decided.

**One path for queue-or-begin.** The follow-up's and a schedule run's own copies of "queue it if it must wait, else
`begin`" become one helper beside `start_in`, `queue_or_begin`. This pays for the new lines: the ratchet has no open
layer, so 3d adds no net code lines (section 7).

## 5. The rollout: the plugin switch `start-intent`, landing off (finding 6)

Decided by the Assistant (Who decides, 2026-12-02): decision 7 settled what a plain `add` does, not how it rolls
out, and rebuild.md's rule holds as for 3c: a visible change lands behind a switch, off, and is switched on after its
Insiders proof. The exception (no switch) is turned down.

- **The switch:** the plugin `start-intent` in `web/plugins.json`, off by default (`offByDefault`), read by
  shepherdr-task through the plugins' off list as every plugin switch is, until 3c's settings declaration holds it
  as a row.
- **Off keeps today's behaviour whole:** `may_start` returns None (no gate entry asked), `switch` keeps today's start
  of a To do task, the row says what it says today, the Assistant's brief keeps today's `add` then `start` lines,
  and `add --start` is refused with "Start in one command isn't on yet: add, then start". The launch claim and the
  reconcile (section 4) belong to `start_in` and run either way: they change no screen and close today's
  double-start window.
- **Written either way:** `added_by` and `start_intent` (one writer; older code ignores them), so turning it on finds
  the record already right, and turning it off loses nothing.
- **On:** the gate entry, `switch`'s refusal, the row's words, the brief's `add --start` lines and the command.
- **Rollout:** the Assistant turns it on in Insiders after the proof (Part 4, step 10); a later pull request of this
  layer deletes the switch and the off path. The pull request names the switch.

## 6. The row

`service/model.ts` passes `added_by` (closed set, else dropped) and `added_at` into the snapshot's `x`;
`service/next.ts` gives the app `added: {by, at}` for a task not started yet. `web/shared/view.ts`'s row line for a
task not started (To do, no agent, never started) is "Not started · added by the Assistant", or "Not started" when
who is unknown; a To do task with tasks it comes after but no intent (`edit --after`, inert) keeps both facts: "Not
started · added by the Assistant · after <title>", never "Starts after" (it won't start by itself). The time at the row's right is how long ago it was
added. `web/shared/types.ts` gains the one field (3c owns the rest of that file; small, and whoever merges second
rebases). Built with frontend-design and better-typography; the line follows docs/design.md's row (`l2 one`, muted),
as Linear's Backlog rows name their creator.

## 7. Tests (named, through the commands)

New file `test/test_task_start_intent.py`: a real store on disk in a throwaway folder; the caller's terminal read
through 3b's `MemoryCore`; the **real gate** in every test (`begin()`'s own check and `launch_gate.task_start`'s),
with only the launch below it stood in for (`launch.launch`'s `hc run`, through the herdr-core port's in-memory
adapter where it can, never a fake of hc or gh):
- `test_a_plain_add_starts_nothing` (deep-modules.md's open item 1): To do with no intent through any number of
  ticks; its record says who added it; its answer says it is not started.
- `test_add_start_saves_the_task_and_intent_before_the_launch`: when the launch runs, write 1 is already on disk.
- `test_add_start_starts_with_one_command`, and its `--json` answer and exit for started, queued, failed, refused.
- `test_a_refused_check_saves_nothing` (`--here` in another worktree: nothing on disk, nothing launched).
- `test_a_scheduler_pass_between_the_steps_leaves_the_launch_to_the_command`.
- `test_a_crash_after_the_first_write_is_started_by_the_queue` and `test_a_crash_before_it_leaves_neither`.
- `test_a_lost_launch_reply_is_adopted_not_started_again` (the first terminal still in its setup).
- `test_a_failed_add_start_stays_queued_and_says_why`.
- `test_a_rollback_schedule_then_upgrade_still_starts` (a record 3d added, then scheduled by the previous install's
  writer with no intent).
- `test_add_start_after_keeps_its_dependency` (a predecessor ended without merging: it still waits).
- `test_add_start_with_at_is_refused`.
- `test_add_at_starts_nothing_before_its_time` (the must-add) and starts at it; `test_add_after_records_after`.
- `test_start_records_its_intent` (`now`, `at`); `test_edit_at_records_and_unschedule_drops_it`;
  `test_reopen_to_todo_drops_it`.
- `test_begin_without_an_intent_is_refused` and `test_switch_never_starts_a_task_added_for_later` (and a scheduled
  one early); `test_resume_and_switch_of_a_started_task_still_work`.
- `test_an_older_queued_and_scheduled_task_still_start` (a saved record with no `added_by`).
- `test_who_added_it`: person, Assistant, agent, a forwarded call (`--by-agent`), schedule, Triage.
- `test_a_moved_task_keeps_who_added_it_and_when`.
- `test_no_setting_changes_either_answer`: the same cases with Settings › Tasks keys at other values.
- The guard, `test_repo.py`'s `OneStartIntent`: `start_intent`, `added_by` and a queued or scheduled state are
  written only in `launch_gate.py`, and `may_start` is asked in `task_start` and `begin`.
- Web: `web/shared/view.test.ts`, the row's words for each `by`, an older task, an inert `--after` one, queued and
  scheduled ones. The template: its `add --start` lines and `test/flow/differences/829.json`.

The existing `Scheduled`, `DoubleStart` and add/start tests pass unchanged ("today's behaviour and saved schedules").

## 8. Must-adds that are 3d's (#829)

| Must-add | Test |
|---|---|
| `add --at` starts nothing | `test_add_at_starts_nothing_before_its_time` |
| plain `add` and `start` cases | `test_a_plain_add_starts_nothing`, `test_start_records_its_intent` |
| deep-modules.md's open item 1 (a plain `add` starts nothing) | `test_a_plain_add_starts_nothing` |

The other #829 must-adds are 3a's and 3c's. The provider-stop case of slice 1 ("an agent's `start` under a stop is
held, the person's starts it") is pinned by `launch_gate`'s own tests (#754); `person()` now reading `caller()` keeps
them passing, and `test_who_added_it`'s forwarded case covers the `--by-agent` side.

## 9. Numbers and proof

- The timing flow `task start` against layer 1's baseline (seen 407 / 438 ms, received 267 / 294 ms, p50 / p95),
  rerun alone; written under "Measured" below. That flow times the app's Start on a task already added, which this
  layer changes by the claim's extra write. `add --start` as one command has no baseline: it is measured once beside
  `add` then `start` and written as its own figure, not as a comparison.
- The ratchet: `python3 test/ratchet.py --not-above origin/main`, net zero or down (no open layer).
- Screenshots from the demo (`web/demo/data.ts` gets a row added by the Assistant): the Tasks list at 390 px and
  desktop, light and dark.
- The cheap end-to-end smoke: not run (no runner verdict counts until #861's fix merges).

## 10. Left out

The other holds (slice 2), the guard over every hold (slice 3), the Start card writing the intent (it has no record
yet), a need for a hold (Needs, later), and `caller()` from the kernel (5b).

## Design round 1, taken in

| Finding | Where |
|---|---|
| A worker could start before its task and intent are saved | section 4: write 1 first, then the start; each failure's result |
| `switch` is a first-start path `begin()` misses | section 2: the check in `task_start`, `switch`'s rule |
| The older-record fallback can let a new path through | section 1: only a record with no `added_by` reads its state |
| `add --start --after` could waive the dependency; `--start --at` | section 4 (no `go_past`), section 3 (refused) |
| A forwarded agent call read as the person; Triage's start | section 1: `--by-agent`, `--by triage` |
| No rollout switch | section 5: the switch `start-intent`, landing off (decided by the Assistant) |
| Follow-ups: the real gate in tests, the row after edits and moves, the command contract | sections 7, 6 and 1, 3 |

## Design round 2, taken in (no third round: Part 4, step 4)

| Finding | Where |
|---|---|
| The scheduler could take a start the command hadn't checked | section 4: checks before write 1, the launch claim the queue skips |
| A lost launch reply could start a second worker | section 4: the claim's id on the terminal, reconciled before any retry |
| A rollback could strand authorized work | section 1: the pending start read from its write, any record; the guard test catches a forgetful path |
| The switch fallback left the new behaviour on | section 5: off keeps today's behaviour whole; the Assistant chose the switch |
| The template dropped the start's outcome | section 3: the whole answer and the exit kept, each outcome named |
| An inert `--after` row dropped who added it | section 6: both facts on the row |
| Follow-ups: the launch seam, the timing claim | sections 4 and 9 |

## As built (2026-12-03: the developer chose speed: one review round, proof off)

Built smaller than sections 1 to 7; what differs, and why:
- **`add --start` is two writes** (review round 1): the add saves the task To do with its intent `now` (no queue
  entry, so the scheduler leaves it alone), then `start_gate.add_start` runs `start_in` (`start`'s own body) in a
  second write. No worker runs for a task not saved; a start that fails keeps the task, To do with its intent, and
  names its key. With `--after`, only the start queues it, after its checks (round 2). The launch claim and its
  reconcile (section 4) are a follow-up.
- **The intent:** `launch_gate.intend` (`now`, `at`, `after`), written by `start_in`, `schedule()`, `add --after`,
  a schedule's run (`automations.fire`) and a follow-up (`after_merge`); `unschedule()` and a change of state
  (`task_records`) drop it. `added_by` by `launch_gate.added`. A queued or scheduled task counts as intended, any
  record (round 2's rollback finding). Who: `launch_gate.caller(args)` (`--by-agent` → agent, else
  `overrides.kind` of the caller's labels); Triage's start is `triage` from its task's `triage_fix`.
- **The gate:** `launch_gate.may_start`, asked first in `begin()` and in `switch` on a task not started (`begin`
  and `switch` set `started` before the launch, so `task_start` would never see one unstarted). The switch
  `start-intent` (Settings › Plugins, off by default) turns the entry on; off it holds nothing.
- **The row:** `service/next.ts` sends `addedBy` only while the switch is on; `web/shared/view.ts` says
  "Not started · added by …".
- **Not built here (follow-ups):** the launch claim and reconcile; the herdr-core `run` seam; the template's
  `add --start` lines and `test/flow/differences/829.json` (they go with switching it on); `move_into` keeping
  `added_by` and `created`; `person()` reading `caller()` (the #754 tests stand in for `vision_hold.by_person`);
  demo screenshots and the timing rerun (proof off).
- **The ratchet:** 3d stands about 61 code lines above the ceiling (main 2 more), within the rebuild's shared open
  budget (SD-727), never by folding unrelated duplicates.

## The Feedback page's rows before the checkpoint (2026-12-03)

- **An added task is never called started** (Feedback f073dac835): a plain `add` says "Not started: nothing starts it
  until a start (shepherdr-task start "<title>", or add --start …)" with start-intent's switch on or off (off, nothing
  starts a To do task either), and templates/assistant.md says `add` alone starts nothing. Not built: a turn-end warning
  for a task an Assistant added and left To do (a hook; a follow-up on #829).
- **An old variable name in a test** (Feedback 66b22543d2): test/home_guard.py fails a program a test starts with an
  old `HERDR_<x>` of ours and no `SHEPHERDR_<x>` beside it; a test of an older install's terminal says so with
  `SHEPHERDR_TEST_OLD_NAMES`. The written name was already caught (`test_repo` `test_no_old_herdr_names_of_ours`).
