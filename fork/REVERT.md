# Going back to the classic engine

This guide is for any agent asked to take Shepherdr back from the new engine
([fork/specs/never-stalls.md](specs/never-stalls.md)) to the classic one. Read all of it before acting.

- **Who decides:** the person. Act only on their ask.
- **Trying it first:** any try runs on a throwaway session and a scratch store (AGENTS.md: Tests). Never on the live
  Shepherdr.

## The revert point

The revert point is **the last `ours-*` install tag before the first engine pull request merges**. That PR records
it here: the tag and its full SHA, checked against the installed record.

- **Until it merges, nothing is recorded.** Today's candidate is `ours-3.2.22-101` (`c9c7cc9b`). The person named
  `ours-3.2.22-100` (`9ff82820`) earlier the same day, and installs keep moving it.
- **These tags are lightweight,** so don't sort them by date to find "the last one". Use the line this file records.

**What the revert point is for:** the flow check compares with it, and its herdr-task must read a store that next
wrote. The full way back doesn't revert commits back to it. It removes the engine by its marks (section 2), so it
works whatever merge method or sync brought a change in.

## 1. By the switch (seconds, nothing reinstalled)

The new engine sits beside the classic one. At `classic`, none of its code acts.

```sh
herdr-task engine classic    # on the serving machine: withdraws every machine's lease
herdr-task engine status     # per machine: effective, fenced, settled, pending or unsupported
```

- **What `status` shows** per machine:
  - *fenced*: no new work starts, and the attempts the serving machine's registry still holds open finish and
    settle;
  - *settled*: no attempt is open in the registry. It runs classic;
  - *pending*: it can't be reached, and the registry still holds an open attempt of its. Its lease stopped its new
    work within 2 minutes;
  - *unsupported*: an older herdr-task, which has never run next.
- **The flip is complete** when every machine is *settled* or *unsupported*.
  - **A pending machine blocks only itself.** No machine can dispatch without the serving machine's acknowledgement,
    so the registry knows every attempt. Every other machine's flip completes at once.
    - **A PR attempt** the serving machine settles itself, once GitHub shows the PR for the branch. Opening a PR
      is idempotent by its branch, so a late landing is adopted, never repeated.
    - **An attempt with no effect seen,** such as a terminal on the away machine, stays fenced until the machine
      is reached again. It then settles its open attempts first.
    - **For a machine that is gone for good,** the person says so: `herdr-task engine forget <machine>`, which asks
      for their yes. Its attempts are settled as gone.
  - **A machine that comes back with its store lost** reconciles from the registry.
  - **The full removal (section 2) waits** until every machine is *settled* or forgotten.
- **One layer only:** `herdr-task engine --layer <name> --off`, where the layers are stops, delivery, steps,
  liveness, projection, alerts and prompts. A layer that others depend on keeps those in shadow too (the spec's
  "Supported layer combinations").
- **Without the command:** in Settings › General › Engine, choose Classic. Don't hand-edit the settings file: the
  serving machine's writer and its leases are what reach the other machines.
- **To check it:**
  - The Engine page lists no layer as acting.
  - Needs you shows no `stop:` item.
  - "With Shepherdr" lines read as they did before.

## 2. Fully, by code (the engine code gone)

The engine lives in its own paths, and every hook into another file is marked `engine-hook`. `test/test_repo.py`
enforces both.

- **CI runs the removal below on every PR,** with the classic checks and the fork's patch validation on the result.
- **For each "Engine: …" PR,** the removal of its head must be identical to the removal of its base. So no engine
  change can sit unmarked outside the engine paths.

This route is therefore proven at every commit of main.

1. **Flip to classic first** (section 1) and wait until it is complete. The reconcile of open attempts is engine
   code, so it must have finished before the code goes.
2. **Remove the engine.** On a branch from `origin/main`:

   ```sh
   git switch -c revert-engine origin/main
   fork/bin/engine-remove        # deletes the engine paths and every engine-hook line or block; exits non-zero on any failure
   git status --short            # check: only deletions, and edits that remove marked lines
   ```

   - The engine paths: `herdr_task/engine/`, `service/engine/`, `fork/sync/engine/`, `web/shared/stops.ts`,
     `web/plugins/engine/`, and the engine's patch entry `fork/patches/<the engine issue's number>.json` with its
     tests.
   - If the script refuses (an unmatched `engine-hook begin`, or a reference to an engine path left over), fix that
     mark on main first, through its own PR. Never remove engine code by hand.
3. **Run the checks:** the same ones CI's removal job runs. They are `bunx tsc`, the web build, `bin/sync-shared
   --check`, `test/test_repo.py`, the fork's patch validation, and `test/test_flow.py` on classic (it is kept, and
   must equal main's classic run).
4. **Open the PR** on dmalis/shepherdr with `-R dmalis/shepherdr`, titled "Remove the new engine", with `Part of #<the
   engine's issue>`.
5. **Install it.** Once it merges, the "Install each merge" schedule installs it the usual way. Only the install step
   installs.

**Not supported:** reinstalling an older install tag by hand. The install step installs main's tip and refuses an
arbitrary older commit. Use the revert PR.

## What a revert keeps, and what it converts

The engine never writes the task lists: all of its state is in `.engine/` in each task store. Draining turns
in-flight work back into classic's own state, so a flipped store needs no conversion.

| State | Where | Under next | After the flip to classic |
|---|---|---|---|
| `everywhere.engine`, `everywhere.engine_off` | The serving machine's settings | `next` | `classic`. The revert point's code ignores both |
| Leases and acknowledged modes | `.engine/lease.json`, `.engine/mode.json` in each store | Renewed every 30 s on the service's own timer | Withdrawn, or lapsed within 2 min. Ignored once the engine is removed |
| A task's own fields: `state`, `attention`, `attention_at`, `wait` (and its history), `pr` (its news, push and merge pins) | Task lists | Written only by classic's code | Unchanged. Classic carries on from them |
| Reserved attempts (a PR create, an `hc run`) | `.engine/<list slug>/steps.json`, and the serving machine's attempt registry | Reserved in both before dispatch | Settled before the flip completes. Classic's own `pr_open` keeps a PR that already exists |
| Stops, steps, ownership entries | `.engine/<list slug>/stops.json`, `steps.json`, `owns.json`; a machine's stops in `.engine/stops.json` | Live | Ownership entries are removed by the drain after classic's save, and are void anyway once classic's record shows the cause resolved. Stops and steps stay, inert |
| A rate-limited first PR | `steps.json`, and classic's `attention` and wait | The step opens it after the reset. The worker already has ready's "run ready again after HH:MM" | Nothing is sent. Classic's wait shows. If GitHub had created the PR, the drain reconciled it into classic's `pr` field with its continuation, in one save |
| A start being recovered | `steps.json`, and the row back in todo or queued with "Couldn't start" | Retried by its caller | Classic's card. Start it as classic does |
| A setup that failed | Classic's `setup_failed`, bound to its attempt | Not retried | Unchanged. A manual restart reruns setup |
| News, held messages, messages kept for a later agent, GitHub news, the reviewer watch's `asked` and `told` flags | `.news.json`, `.held.json`, task lists | Classic's own queues. The engine only skips a withdrawn notice | Unchanged. Classic delivers what is left |
| The send log, lanes, shadow records | `.engine/<list slug>/sends.jsonl`, `.engine/lanes.json`, `.engine/shadow/` | Appended | Ignored |
| The sync run's state and its dispatched, reconciled and verified checkpoints | `fork/sync`'s state file | Saved before each next step | A dispatched merge is reconciled first, and a landed one verified, before the flip completes. Before the next try's push, classic picks it up. After a pushed head merged with main, it is held for a fresh round on that head, with those words for the person |
| A verification hold on a sync merge, or a sync merge not yet settled | `fork/sync`'s state file | Both install routes refuse any candidate containing it | Kept. The hold and the install routes' check are `fork/sync`'s own code, outside the engine paths, so they work under classic and survive the removal. Only the person's settle clears it |
| Triage rows, approvals, receipts, attempts, a "post anyway" authorization not yet used | Triage's store | The fence is kept. Link and "post anyway" are separate records | An unused authorization is never used by classic. An unsure post stays unsure, as classic leaves it |
| Alert ledger, `stop:` entries, push tags | The service's data | Recorded | Never matched again, and they age out |
| Pending and deferred push routes | The service's data, saved before the ledger can dedupe | Settled after a restart | A classic action's route (a formal prompt, a hand-up) is carried across with its identity and TTL, and settled by classic's own path. An engine-only action's route is dropped with its action |
| Handoff records not yet accepted (kept messages for a brief, kept status lines, reviewer results, unread Ready-PR comments) | `.engine/<list slug>/` and classic's own queues | Written before the giver lets go, removed on the receiver's receipt | Drained in either mode by classic's hook, each by its receipt id, so nothing arrives twice. The full removal waits until they are drained |
| Agents' terminals and labels | herdr-core | Never changed by the engine | — |

**Turning next on again** after classic has moved tasks on is safe. Each step revalidates against its task's
generation, commit, branch, base, repo and hand-in attempt, and cancels itself if classic moved past it.

`test/test_flow.py` proves all of this on every engine PR:

- it flips an in-flight store both ways at each step;
- it covers a partition with an attempt in flight, before and after the lease lapses;
- CI runs the removal of section 2 and the classic flow on the result;
- the revert point's herdr-task reads a store next wrote and runs the whole flow.
