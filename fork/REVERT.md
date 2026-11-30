# Going back: "Work never stalls unseen"

This guide is for any agent asked to undo the work of "Work never stalls unseen" (#438), built from
[fork/specs/never-stalls.md](specs/never-stalls.md) ("What we build now"). Read all of it before acting.

- **Who decides:** the person. Act only on their ask.
- **Trying it first:** any try runs on a throwaway session and a scratch store (AGENTS.md: Tests). Never on the live
  Shepherdr.

What is built now only observes, shows and fixes wording. None of it acts on work by itself, so there is no engine
switch, no lease and nothing to drain. Each piece is its own pull request, and going back is one of two ways.

## 1. The stall view, by its switch (seconds, nothing reinstalled)

In Settings › Plugins, switch **Stalls** off. It is on by default, so off is kept as `stalls` in
`everywhere.plugins_off` in the serving machine's settings file (docs/plugins.md). An open page starts again when it
flips.

- **Off means:** its reads stop and its quiet lines are gone at once, and shepherdr-task stops keeping `.stall-view/stalls.json` on
  that machine (a file left behind goes stale and is never shown). It stops keeping the stall history too
  (`.stall-view/open.json` and `history.json`), and `shepherdr-task stalls` says it is off.
- **Nothing else changes:** it never writes a task list, a news queue, a card or an alert.
- **Don't hand-edit the settings file:** the service's own writer keeps it consistent.

## 2. Any piece, by a revert pull request

1. **Find the piece's pull request.** Each says `Part of #438`. Its landed commit is
   `gh pr view <pr> -R dmalis/shepherdr --json mergeCommit`.
2. **Branch from a fresh main:** `git fetch origin`, then `git switch -c revert-<piece> origin/main`.
3. **Revert it:** `git revert <its commit>`. Pull requests here are squash-merged, so that is one ordinary commit.
   Use `-m 1` only after checking that it really is a merge commit (`git cat-file -p <it>` shows two parents).
4. **Its patch file, if it has one.** A docs-only piece has none. Patch files are keyed by issue
   (`fork/patches/<n>.json`), so remove only this piece's paths and tests. Keep every entry a later piece or another
   carried fix still needs (fork-patch skill: "Undoing a fix").
5. **Run the checks:** that piece's own tests and the flow check, plus `bunx tsc` and the web build if it touched
   the web or the service.
6. **Open the pull request** on dmalis/shepherdr with `-R dmalis/shepherdr` and `Part of #438`. Once it merges, the
   "Install each merge" schedule installs it. Only the install step installs.

**Not supported:** reinstalling an older install tag by hand. The install step installs main's tip.

## What a revert keeps

| Piece | State it touches | After a revert |
|---|---|---|
| The reviewer wording | None: prompt and notice text only | The old words come back |
| The trust card naming who asks | None: the card's title, its task row's line ("A reviewer asks to trust this folder") and the card's long-word wrapping. Its id, count, alerts and link are unchanged | The old title and row line come back, and a card without a tip no longer wraps a long word. Open cards keep their id, so nothing alerts again |
| `status` under a busy task list | The kept status file, in today's format; a claimed one (`.taking`) left by a crash | Unchanged format. The old order (remove, then save) and the old "busy" note come back, with the crash gap. A leftover `.taking` file is ignored, never applied |
| The stall view | `.stall-view/stalls.json` in each machine's task store (shepherdr-task's copy of the stalls its news found; never a task list), a `run` field on the sync's held records (kept in its state file, never printed), and the service's in-memory cached reads | Nothing to clean up: a leftover `.stall-view/stalls.json` is read by nothing (it may be deleted). Its plugin id `stalls` in `plugins_off` is ignored |
| The stall history (#536) | `.stall-view/open.json` and `.stall-view/history.json` in each machine's task store (the stall episodes its news found, never a task list), read only by `shepherdr-task stalls` | Nothing to clean up: leftover files are read by nothing (they may be deleted). The `stalls` command is gone |
| The flow check | None: a test (`test/test_flow.py`, `test/flow/`) and CI's `flow` job | The test and the job are gone; take `flow` out of `check`'s needs |
| A red case (step 4) | Its fresh record, listed in its own PR | Its PR says what to remove. Its card is gone; the existing card it reused stays |
| No false red from a statement (4b) | A `statement` field on a reply wait's record in the task list (shepherdr-task's `wait`), passed on by the service | A kept `statement` is ignored: such a wait is the person's at its deadline again, as before. Nothing to clean up |
| An agent on its own menu (4a) | None: words read off the agent's screen each time, a `menu` field on that card and on wait-for's answer, and a held or refused send (or guard key) while the menu is open | The plain "Codex is waiting for an answer" card comes back with the same id, so nothing alerts again; its stall line and wait-for's note are gone, and sends are no longer held for it |

## When something acts

The parts that would act on their own (retries, start recovery, the sync's re-merge, push replay) are not built.
When one is, its own spec brings back what it needs from the map's design: the engine switch, the lease, the fence,
and the removal by marks. This guide then grows with it, in the same pull request.
