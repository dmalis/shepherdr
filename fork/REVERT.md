# Going back to the classic engine

This guide is for any agent asked to take Shepherdr back from the new engine
([fork/specs/never-stalls.md](specs/never-stalls.md)) to the classic one. Read all of it before acting.

- **Who decides:** the person. Act only on their ask.
- **Trying it first:** any try runs on a throwaway session and a scratch store (AGENTS.md: Tests). Never on the live
  Shepherdr.

## The revert point

The revert point is **the last `ours-*` install tag before the first engine pull request merges**, recorded here by
that PR with the tag's full SHA, checked against the installed record.

- **Until it merges, nothing is recorded.** Today's candidate is `ours-3.2.22-101` (`c9c7cc9b`). The person named
  `ours-3.2.22-100` (`9ff82820`) earlier the same day, and installs keep moving it.
- **These tags are lightweight,** so don't sort them by date to find "the last one". Use the line this file records.

The engine's commits on main are listed in [engine-commits.txt](engine-commits.txt), oldest first, one full SHA and
title per line. Each engine PR appends its predecessor's squash commit. Only commits titled `Engine: …` are listed.
The flow and prompt checks ("Flow check: …", "Prompt check: …") are not, so they survive a revert.

## 1. By the switch (seconds, nothing reinstalled)

The new engine sits beside the classic one. At `classic`, none of its code acts.

```sh
herdr-task engine classic    # on the serving machine: the whole engine
herdr-task engine status     # every machine: requested, effective, draining, unreachable or unsupported
```

- **What `status` shows** per machine:
  - *effective classic*: done there;
  - *draining*: steps are handing their work back to classic's own state, usually within one tick;
  - *unreachable*: that machine already runs classic, because a machine that hasn't heard the host's mode for 10 min
    falls back to classic by itself;
  - *unsupported*: an older herdr-task, which is classic anyway.
- **When the flip is complete:** every machine shows effective classic, or unreachable.
- **One layer only:** `herdr-task engine --layer <name> --off`, where the layers are stops, delivery, steps,
  liveness, projection, alerts and prompts. The same drain runs for that layer.
- **Without the command:** in Settings › General › Engine, choose Classic. Hand-editing the settings file is
  not a supported route: the serving machine's writer is what tells the other machines.
- **To check it:**
  - The Engine page lists no layer as acting.
  - Needs you shows no `stop:` item.
  - The "With Shepherdr" lines read as they did before.

## 2. Fully, by git (the engine code gone)

1. **Flip to classic first** (section 1) and wait until the flip is complete. Then no in-flight step is left.
2. **Revert the engine commits.** On a branch from `main`, revert them newest first and stop at the first one that
   fails:

   ```sh
   tac fork/engine-commits.txt | cut -d' ' -f1 | while read -r c; do git revert --no-edit "$c" || break; done
   git status   # a conflict stops the loop: resolve it for the classic side, git revert --continue, run the loop again
   ```

   These are squash commits, so each is reverted as an ordinary commit, with no `-m`.
3. **Run the checks:** `test/test_flow.py` (it is kept, and compares with the revert point), `bin/sync-shared
   --check`, `bunx tsc`, and each reverted PR's area tests.
4. **Open the PR** on dmalis/shepherdr with `-R dmalis/shepherdr`, titled "Revert the new engine", with `Part of #<the
   engine's issue>`.
5. **Install it.** Once it merges, the "Install each merge" schedule installs it the usual way. Only the install step
   installs.

**Not supported:** reinstalling an older install tag by hand. The install step installs main's tip and refuses an
arbitrary older commit. Use the revert PR.

## What a revert keeps, and what it converts

Draining turns in-flight work back into classic's own state, so a flipped store needs no conversion. Classic's saves
keep the engine's keys untouched: `store.py` reads and writes each task whole.

| State | Where | Under next | After the flip to classic |
|---|---|---|---|
| `everywhere.engine`, `everywhere.engine_off` | Serving machine's settings, pushed to managed copies | `next` | `classic`. The revert point's code ignores both. |
| Each machine's acknowledged mode | `.engine/mode.json` in each task store | `next` | `classic`. It is ignored after a git revert. |
| A task's own fields: `state`, `attention`, `attention_at`, `wait` (its history included), `pr` (its news, push and merge pins) | Task lists | Written as classic writes them | Unchanged. Classic carries on from them. |
| The engine's task record: `task["engine"]` (stops, steps, `owns` marks) | Task lists | Live | The `owns` marks are removed by the drain, so classic's waits show and alert as before. Stops and steps stay, inert. |
| A rate-limited first PR the step was opening | `steps.pr_open` and classic's `attention` | The step opens it after the reset. The classic notice is held back. | The drain sends the worker classic's "run ready again after HH:MM". If GitHub had already created the PR, the step adopted it before the flip, and the task shows it. |
| A start being recovered | `steps.start`, and the row back in todo or queued with "Couldn't start" | Retried with backoff | Classic's card. Start it again as classic does. |
| News, held messages, GitHub news, the reviewer watch's `asked` and `told` flags | `.news.json`, `.held.json`, task lists | Classic's own queues, unchanged. The engine only withdraws stale notices before send. | Unchanged. Classic delivers what is left. |
| The engine's send log | `.engine/sends.jsonl` | Appended | Ignored |
| The sync run's state and holds | `fork/sync`'s state file | A resume point at every phase | Classic's run resumes from it. A merge retry left half-way is held, as it is today, until the next scheduled run. |
| Triage rows, approvals, receipts, attempts | Triage's store | The fence is kept. Link and "post anyway" are separate records. | Unchanged. An unsure post stays unsure, as classic leaves it. |
| Alert ledger, `stop:` entries, push tags | The service's ledger | Recorded | Never matched again. They age out. |
| Lane labels `herdr.beat.<lane>` | The scheduler's own terminal | Set | Read by nothing. They go when the scheduler restarts. |
| Agents' labels (`herdr.task`, `herdr.role` and the others) | Agents' terminals | Never changed | — |

**Turning next on again** after classic has moved tasks on is safe. Each step revalidates against its task's
generation, commit, branch, base and repo, and cancels itself if classic moved past it.

`test/test_flow.py` proves all of this on every engine PR: it flips an in-flight store both ways at each step, and
the revert point's herdr-task reads a store next wrote and runs the whole flow.
