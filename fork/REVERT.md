# Going back: "Work never stalls unseen"

This guide is for any agent asked to undo the work of "Work never stalls unseen" (#438), built from
[fork/specs/never-stalls.md](specs/never-stalls.md) ("What we build now"). Read all of it before acting.

- **Who decides:** the person. Act only on their ask.
- **Trying it first:** any try runs on a throwaway session and a scratch store (AGENTS.md: Tests). Never on the live
  Shepherdr.

What is built now only observes, shows and fixes wording. None of it acts on work by itself, so there is no engine
switch, no lease and nothing to drain. Each piece is its own pull request, and going back is one of two ways.

## 1. The stall view, by its switch (seconds, nothing reinstalled)

In Settings › Plugins, switch **Stalls** off. Like every plugin switch it is kept as `everywhere.plugins_off` in the
serving machine's settings file (docs/plugins.md), and an open page starts again when it flips.

- **Off means:** its reads stop and its quiet lines are gone at once.
- **Nothing else changes:** it never writes a task list, a news queue, a card or an alert.
- **Don't hand-edit the settings file:** the service's own writer keeps it consistent.

## 2. Any piece, by a revert pull request

1. Find the piece's pull request: each says `Part of #438`, and its `fork/patches/<n>.json` lists its files.
2. On a branch from `origin/main`: `git switch -c revert-<piece> origin/main`, then `git revert -m 1 <its merge>` (or
   `git revert <its squash commit>`).
3. Remove its part of its `fork/patches/<n>.json`, keeping every path and test another carried fix still needs
   (fork-patch skill: "Undoing a fix").
4. Run that piece's own tests, and `bunx tsc` plus the web build if it touched the web or the service.
5. Open the pull request on dmalis/shepherdr with `-R dmalis/shepherdr` and `Part of #438`. Once it merges, the
   "Install each merge" schedule installs it. Only the install step installs.

**Not supported:** reinstalling an older install tag by hand. The install step installs main's tip.

## What a revert keeps

| Piece | State it touches | After a revert |
|---|---|---|
| The reviewer wording | None: prompt and notice text only | The old words come back |
| The trust card naming who asks | None: the card's title only. Its id, count, alerts and link are unchanged | The old title comes back. Open cards keep their id, so nothing alerts again |
| `status` under a busy task list | The kept status file, in today's format | Unchanged format. The old order (remove, then save) comes back with its crash gap |
| The stall view | In-memory cached snapshots only | Nothing to clean up. Its plugin id `stalls` in `plugins_off` is ignored |
| A red case (step 4) | Its fresh record, listed in its own PR | Its PR says what to remove. Its card is gone; the existing card it reused stays |

## When something acts

The parts that would act on their own (retries, start recovery, the sync's re-merge, push replay) are not built.
When one is, its own spec brings back what it needs from the map's design: the engine switch, the lease, the fence,
and the removal by marks. This guide then grows with it, in the same pull request.
