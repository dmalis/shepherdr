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

**The engine's commits** are every first-parent commit on main since the revert point whose subject starts with
`Engine`:

- the engine's own PRs (`Engine: …`);
- an upstream sync's separate adaptation of engine code (`Engine (sync): …`). A sync that has to change engine code
  makes it its own PR.

The flow and prompt checks ("Flow check: …", "Prompt check: …") don't start with `Engine`, so a revert keeps them.
Nothing is kept by hand: the list is read from git each time.

```sh
git log --first-parent --reverse --format='%H %s' <revert point SHA>..origin/main | grep -E '^[0-9a-f]+ Engine( \(sync\))?: '
```

## 1. By the switch (seconds, nothing reinstalled)

The new engine sits beside the classic one. At `classic`, none of its code acts.

```sh
herdr-task engine classic    # on the serving machine: withdraws every machine's lease
herdr-task engine status     # per machine: effective, fenced, reconciled, pending, expired or unsupported
```

- **What `status` shows** per machine:
  - *fenced*: no new work starts, and calls already in flight finish and are reconciled;
  - *reconciled*: no call is in flight. It runs classic;
  - *pending*: it can't be reached, and its lease (2 minutes at most) hasn't provably expired yet. Wait;
  - *expired*: it can't be reached, and its lease has run out. It can only run classic;
  - *unsupported*: an older herdr-task, which is classic anyway.
- **The flip is complete** when every machine is *reconciled* or *expired*. Never treat a *pending* machine as
  classic.
- **One layer only:** `herdr-task engine --layer <name> --off`, where the layers are stops, delivery, steps,
  liveness, projection, alerts and prompts. A layer that others depend on keeps those in shadow too (the spec's
  "Supported layer combinations").
- **Without the command:** in Settings › General › Engine, choose Classic. Don't hand-edit the settings file: the
  serving machine's writer and its leases are what reach the other machines.
- **To check it:**
  - The Engine page lists no layer as acting.
  - Needs you shows no `stop:` item.
  - "With Shepherdr" lines read as they did before.

## 2. Fully, by git (the engine code gone)

1. **Flip to classic first** (section 1) and wait until it is complete. Then nothing is in flight.
2. **Revert the engine commits.** On a branch from `origin/main`, revert them newest first. Each loop skips the ones
   already reverted and stops at the first failure:

   ```sh
   R=<revert point SHA>
   git log --first-parent --format='%H %s' "$R"..origin/main | grep -E '^[0-9a-f]+ Engine( \(sync\))?: ' | cut -d' ' -f1 |
   while read -r c; do
     git log --format=%B "$R"..HEAD | grep -q "This reverts commit $c" && continue
     git revert --no-edit "$c" || break
   done
   ```

   - On a conflict the loop stops. Resolve it for the classic side, run `git revert --continue`, then run the loop
     again: it picks up at the next commit.
   - These are squash commits, so each is reverted as an ordinary commit, with no `-m`.
3. **Run the checks:** `test/test_flow.py` (it is kept, and compares with the revert point), `bin/sync-shared
   --check`, `bunx tsc`, and each reverted PR's area tests.
4. **Open the PR** on dmalis/shepherdr with `-R dmalis/shepherdr`, titled "Revert the new engine", with `Part of #<the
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
| Leases and acknowledged modes | `.engine/lease.json`, `.engine/mode.json` in each store | Renewed every 30 s | Withdrawn, or expired within 2 min. Ignored after a git revert |
| A task's own fields: `state`, `attention`, `attention_at`, `wait` (and its history), `pr` (its news, push and merge pins) | Task lists | Written only by classic's code | Unchanged. Classic carries on from them |
| Stops, steps, ownership entries | `.engine/stops.json`, `steps.json`, `owns.json` | Live | Ownership entries are removed by the drain, so classic's waits show and alert as before. Stops and steps stay, inert |
| A rate-limited first PR | `steps.json`, and classic's `attention` and wait | The step opens it after the reset. The worker already has ready's "run ready again after HH:MM" | Nothing is sent. Classic's wait shows. If GitHub had created the PR, the drain reconciled it into classic's `pr` field with its continuation, in one save |
| A start being recovered | `steps.json`, and the row back in todo or queued with "Couldn't start" | Retried by its caller | Classic's card. Start it as classic does |
| A setup that failed | Classic's `setup_failed`, bound to its attempt | Not retried | Unchanged. A manual restart reruns setup |
| News, held messages, messages kept for a later agent, GitHub news, the reviewer watch's `asked` and `told` flags | `.news.json`, `.held.json`, task lists | Classic's own queues. The engine only skips a withdrawn notice | Unchanged. Classic delivers what is left |
| The send log, lanes, shadow records | `.engine/sends.jsonl`, `lanes.json`, `shadow/` | Appended | Ignored |
| The sync run's state, holds and retry checkpoint | `fork/sync`'s state file | A checkpoint at every phase | Before the next try's push, classic picks it up. After a pushed head merged with main, it is held for a fresh round on that head, with those words for the person |
| Triage rows, approvals, receipts, attempts, a "post anyway" authorization not yet used | Triage's store | The fence is kept. Link and "post anyway" are separate records | An unused authorization is never used by classic. An unsure post stays unsure, as classic leaves it |
| Alert ledger, `stop:` entries, push tags, the plain-ask push setting | The service's data | Recorded | Never matched again, and they age out. The setting is ignored |
| Agents' terminals and labels | herdr-core | Never changed by the engine | — |

**Turning next on again** after classic has moved tasks on is safe. Each step revalidates against its task's
generation, commit, branch, base, repo and hand-in attempt, and cancels itself if classic moved past it.

`test/test_flow.py` proves all of this on every engine PR:

- it flips an in-flight store both ways at each step;
- it covers a partition before and after a lease expires;
- the revert point's herdr-task reads a store next wrote and runs the whole flow.
