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
- **Older records, no migration.** A record from before this layer has no `added_by`; every record from this layer
  on has one. So:
  - `intent_of(t)`: its `start_intent`; else, **only for a record with no `added_by`** (an older one), queued means
    `after` and scheduled means `at` (every path that set those states before this layer was a start, `--after` or
    `--at`); else none. A new record that reached queued or scheduled without an intent has none, and the gate
    holds it (section 2), so a path that forgets to write it is found, never let through.
  - Its row says "Not started" without "added by".
- **Who writes and clears the intent.** Every path that authorizes, through `intend`:
  - `schedule()`, the one place a task becomes scheduled (`add --at`, `start --at`, `edit --at`): `at`;
  - `queue_at_add` (`add --after`, `edit --after` does not queue: it stays inert, as today): `after`;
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
| `add --after` | queued (`queue_at_add`) | the same, with the intent `after` |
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
`--json` answer is `start`'s, plus `ref`: `{ref, terminal, parent, folder, branch}` when it started, `{ref,
queued: true, reason}` when it waits, and on a failed start `{ref, started: false, error}` with a non-zero exit, so
the template can tell a saved task that didn't start from a start. The template's block becomes:

```sh
A=$(shepherdr-task add "Add the API route" --prompt "…" --folder "$REPO" --start --space "$SPACE" --parent "$HC_TERMINAL_ID" --json | jq -r .ref)
C=$(shepherdr-task add "Release" --prompt "…" --after "$A,$B" --folder "$REPO" --start --space "$SPACE" --parent "$HC_TERMINAL_ID" --json | jq -r .ref)
```

and "Add a task to …, don't start it yet" stays a plain `add`. The words the Assistant is sent change, so
`test/flow/differences/829.json` names each difference.

## 4. `add --start`: the order of the writes

The design round's first finding: a worker must never run before its task and intent are saved. So `add --start` is
two steps, the first one durable:

1. **Write 1, under the store's lock:** the task, `added_by`, the intent (`now`, or `after` with `--after`), state
   queued with its plan (`space`, `parent`, `added: True`, as `queue_at_add`'s, so its first start still waits for a
   busy machine as a To do one's would). Saved before anything is launched.
2. **The start, `start_in`,** in a second store session, exactly as `start` on that queued task: the checks, then
   queue or `begin`. `start_in` is `cmd_start`'s body, now one function used by `start` and by `add --start`.

What each failure leaves:
- **A crash before write 1 is saved:** nothing (no task, no intent).
- **A crash after write 1, before the launch:** a queued task with its intent. The scheduler's next round starts it
  (the queue already does this for any queued task); `add --start` also wakes the scheduler. Nothing is lost and the
  task is never inert by accident.
- **A start that fails with words** (a refusal, a launch error): the task stays queued with its intent, the queue's
  own failed-start record says why on its row (`queue_stall.couldnt_start`, Needs you after a while), and the answer
  says: added, couldn't start, the words, and that it stays queued. The earlier draft's "back to To do" is turned
  down: it would make an authorized task inert, which is the run's failure.
- **A launch whose result is lost** (the agent started, the record of it not saved): today's `start` has the same
  window. `just_started()` and the queue's start check read the agent's labels from herdr-core, so the scheduler
  doesn't start a second one (DoubleStart's tests pin it). Agent state's `starting` (communication lane) closes the
  rest; not this layer's.
- **A provider's stop:** held in the queue, as `start` today (`Held`).

**The dependency hold** (finding 4): `add --start --after` keeps the dependency it just declared. `start_in` skips
`go_past()` (the release past predecessors that ended without merging) when the start is `add --start`'s own; only a
later, deliberate `start` goes past them, as #745 decided.

**One path for queue-or-begin.** The follow-up's and a schedule run's own copies of "queue it if it must wait, else
`begin`" become one helper beside `start_in`, `queue_or_begin`. This pays for the new lines: the ratchet has no open
layer, so 3d adds no net code lines (section 7).

## 5. The rollout: no switch, by decision (finding 6)

rebuild.md says a layer that changes what the developer sees lands behind a switch, off, until it is proven in
Insiders. This layer asks for an exception, to be decided by the Assistant (Who decides) before the build:
- Decision 7 (2026-12-01) settled both actions as permanent and turned down a setting for them.
- The change is additive: a new flag, two new record fields older code ignores, new words on a row that today is
  blank. An older install reading a newer record loses nothing (rollback after writes: the old path ignores
  `added_by` and `start_intent`, and a queued task still starts there).
- The template change is the one part that changes how the Assistant works. Its rollback is the previous install tag.

If the exception is turned down: a plugin switch `start-intent` (off) in `web/plugins.json` until 3c's declaration
exists, gating the row's words and the template's `add --start` lines; the record is written either way (one writer,
no second path), and the switch goes in this layer's last pull request.

## 6. The row

`service/model.ts` passes `added_by` (closed set, else dropped) and `added_at` into the snapshot's `x`;
`service/next.ts` gives the app `added: {by, at}` for a task not started yet. `web/shared/view.ts`'s row line for a
task not started (To do, no agent, never started) is "Not started · added by the Assistant", or "Not started" when
who is unknown; a To do task that waits on tasks it comes after (`edit --after`, inert) says "Not started · after
<title>", never only "Starts after" (it won't start by itself). The time at the row's right is how long ago it was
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
- `test_add_start_starts_with_one_command`, and its `--json` answer for started, queued and failed.
- `test_a_crash_after_the_first_write_is_started_by_the_queue` and `test_a_crash_before_it_leaves_neither`.
- `test_a_failed_add_start_stays_queued_and_says_why`.
- `test_add_start_after_keeps_its_dependency` (a predecessor ended without merging: it still waits).
- `test_add_start_with_at_is_refused`.
- `test_add_at_starts_nothing_before_its_time` (the must-add) and starts at it; `test_add_after_records_after`.
- `test_start_records_its_intent` (`now`, `at`); `test_edit_at_records_and_unschedule_drops_it`;
  `test_reopen_to_todo_drops_it`.
- `test_begin_without_an_intent_is_refused` and `test_switch_never_starts_a_task_added_for_later` (and a scheduled
  one early); `test_resume_and_switch_of_a_started_task_still_work`.
- `test_an_older_queued_and_scheduled_task_still_start` (a saved record with no `added_by`) and
  `test_a_new_record_queued_without_an_intent_is_held`.
- `test_who_added_it`: person, Assistant, agent, a forwarded call (`--by-agent`), schedule, Triage.
- `test_a_moved_task_keeps_who_added_it_and_when`.
- `test_no_setting_changes_either_answer`: the same cases with Settings › Tasks keys at other values.
- The guard, `test_repo.py`'s `OneStartIntent`: `start_intent` and `added_by` are written only in `launch_gate.py`,
  and `may_start` is asked in `task_start` and `begin`.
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
  rerun alone; written under "Measured" below. `add --start` adds one store write before the launch: expected
  within noise.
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
| No rollout switch | section 5: the exception asked of the Assistant, and the switch if it is turned down |
| Follow-ups: the real gate in tests, the row after edits and moves, the command contract | sections 7, 6 and 1, 3 |

## Measured

(filled in after the build)
