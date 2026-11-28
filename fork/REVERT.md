# Going back to the classic engine

This guide is for any agent asked to take Shepherdr back from the new engine
([fork/specs/never-stalls.md](specs/never-stalls.md)) to the classic one. Read the whole guide before acting. The
person decides to go back. You act only on their ask, and on a throwaway session for any try first (AGENTS.md: Tests).

## The revert point

**`ours-3.2.22-100` at `9ff82820`**, today's install.

- **How it is defined.** It is the last `ours-*` install tag before the first engine pull request merges.
- **Who updates it.** The first engine PR's merge changes this line if a newer install tag landed before it. Until
  then, check it:
  `git tag -l 'ours-*' --sort=-creatordate --merged <first engine commit>^ | head -1`.
- **Finding the engine commits.** Their titles start with `Engine:` (`git log --oneline --grep='^Engine:' main`).

## 1. By the switch (seconds, nothing reinstalled)

The new engine overlays the classic one. With the switch at `classic`, none of its code runs and classic does
everything, as at the revert point.

```sh
herdr-task engine classic        # the whole engine
herdr-task engine status         # prints: engine classic, every layer classic
```

- **One layer only:** `herdr-task engine --layer <stops|delivery|steps|liveness|projection|alerts|prompts> --off`
  keeps that layer classic. It is added to `everywhere.engine_off`.
- **Without the command** (it fails, or the CLI is older): in the serving machine's Shepherdr settings file, set
  `"engine": "classic"` inside the `everywhere` object. Edit it the way every other Everywhere setting is edited,
  keeping the file's other keys.
- **When it takes effect:** within one tick (15 s) on every machine the Everywhere settings reach. Nothing restarts.
- **Check it.** Run `herdr-task engine status` on each machine. In the app, Needs you shows no `stop:` item, and
  quiet lines read as before.

## 2. Fully, by git (the engine code gone)

1. On a branch from `main`, revert the engine commits, newest first:
   `git log --format=%H --grep='^Engine:' main | xargs -n1 git revert --no-edit`. Resolve conflicts in favour of
   the classic code.
2. Run what each engine PR ran: `test/test_flow.py` (it compares against the revert point), `bin/sync-shared
   --check`, `bunx tsc`, and the area tests named in each reverted PR.
3. Open a pull request on dmalis/shepherdr with `-R dmalis/shepherdr`, titled "Revert the new engine", with
   `Part of #<the engine's issue>`.
4. Once it merges, the "Install each merge" schedule installs it the usual way. Only the install step installs.

**If the install itself must go back now**, to the revert point's code, without waiting for a merge:

- **Who runs it.** Only the install step, as an "Install each merge" run the person asks for. Never `shepherdr
  update` by hand.
- **The commands:**
  `fork/bin/sync install <full sha of the revert point> --run <run key> --folder <space folder>`, then
  `fork/bin/sync health <same sha> --run <run key> --folder <space folder>`.
- **What it costs.** Every later merge is missing until main's next install.

## What a revert keeps, and what it converts

Nothing needs converting. While it runs, the new engine also writes every field classic would write, with classic's
words. Classic leaves the new engine's own records alone.

| State | Where | On going back |
|---|---|---|
| `everywhere.engine`, `everywhere.engine_off` | The Shepherdr settings file | Kept at `classic`. The revert point's code ignores both. Remove them after a full revert, if you like. |
| A task's `stops` and `steps` | Each task list in the task store | Kept and ignored. Classic's own fields (`attention`, `wait`, `pr`) already say what classic would say. |
| A rate-limited first pull request the engine was going to open | The task's `steps.pr_open` and classic's `attention` | Classic shows its own wait, "run ready again after HH:MM". The task's agent, or the person, runs ready as before. |
| A start the engine was retrying | The task's `steps.start` and classic's `attention` "Couldn't start" | Classic's card, as before. Start it again by hand. |
| A Triage post on a new attempt | Triage's rows | It stays "unsure", as classic leaves it. |
| The engine's machine records | `.engine/` in the task store | Kept and ignored. Delete the folder only after a full revert. |
| `herdr.beat` | A label on the scheduler's own terminal | Harmless, read by nothing. It goes when the scheduler restarts. |
| News receipts | `delivered_at` beside held messages | Ignored. Delivery and its 6-hour drop work as before. |
| `stop:` entries in the alert ledger | The service's alert ledger | Never matched again. They age out. |
| Labels `herdr.task`, `herdr.role` and the others | Agents' terminals | Never changed by the engine. |

Before relying on a revert, `test/test_flow.py`'s last case proves it: a store written by the new engine is read by
the revert point's herdr-task, which runs the whole flow.
