# Recovery after the 2026-12-04 incident

`shepherdr-task reconcile` brings a channel's task list back to the truth after the restore, and holds every job
until the person says go. The design is the incident folder's `shepherdr-fix/reconcile.md`; this page is how to run
it. Code: `mods/tasks/bin/shepherdr_task/recovery.py`. Tests: `python3 test/gate.py test_task_recovery`.

```text
shepherdr-task reconcile plan  SPEC.json [--out plan.json]   checks every claim, writes the plan, lays the hold
shepherdr-task reconcile show  plan.json                     the plan as rows
shepherdr-task reconcile apply plan.json --yes               the person's: the changes, once
shepherdr-task reconcile own   plan.json N                   the person's: stopped task N's worktree is its own
shepherdr-task reconcile leave plan.json N                   the person's: stopped task N stays as it is
shepherdr-task reconcile tell  plan.json --token F [--port P] [--home SPACE]   every space's Assistant, once
shepherdr-task reconcile done  plan.json                     the person's Jobs on: the holds come off
```

`apply`, `own`, `leave` and `done` are the person's, run on the machine itself from a terminal of their own outside
Shepherdr (ssh, a plain terminal): `caller.caller()` must say the developer. An agent's are refused. No `reconcile`
command is ever sent with `--on` or `--detach` (layer 5b: such a call is never the developer's). Paths in the spec may
start with `~`.

## The spec

What happened, from the incident's evidence. `plan` trusts none of it: it checks each claim and writes a problem
instead of a change when a claim doesn't hold.

```json
{
  "folder": "~/development/projects/shepherdr-dev",
  "carved": "…/undelete/shepherdr/tasks/development-projects-shepherdr-dev.rev33945.json",
  "repo": "dmalis/shepherdr", "remote": "origin",
  "done": [{"id": 835, "pr": 1015}, {"id": 815, "why": "ended by its Assistant at 03:38, see SD-870"}],
  "carry": [866],
  "recreate": [{"from": 863, "branch": "recovery/863-pinned-bar", "sha": "dad37bf9", "note": "…"},
               {"from": 868, "title": "…", "note": "…", "brief": "…/5.3-task.md"}],
  "stopped": [812, 840],
  "holds": ["~/.local/state/shepherdr/recovery-hold", "~/.local/share/shepherdr-insiders/state/recovery-hold",
            "~/.local/state/shepherdr/sync-hold", "~/.local/share/shepherdr-insiders/state/sync-hold"],
  "channels": [{"name": "Stable", "task": "~/.local/bin/shepherdr-task"},
               {"name": "Insiders", "task": "~/.local/share/shepherdr-insiders/bin/shepherdr-task"}]
}
```

| Claim | Checked against | When it fails |
|---|---|---|
| The carve is the newer list | the restored list: the same tasks with the same id, title, branch, created and space; other fields differ only in Shepherdr's bookkeeping or on a task the spec settles | the restored list stays the base; the carve is only the source of the lost tasks |
| A task is done | `gh pr view <pr>` says MERGED (through `github_port`); without a PR, its evidence (`why`) | a problem; the task is left as it is |
| A recovered branch | `git ls-remote` has it at that commit | a problem; that task isn't recreated |

`holds` are the files `plan` lays down if missing and `done` lifts: both channels' `recovery-hold` and `sync-hold`
(nothing copies a helper to another machine meanwhile). In a release with reconcile, nothing takes `sync-hold`
away while `recovery-hold` is there (not an install's end, not `shepherdr doctor`, not `base.sync_held`'s cleanup), and
the pipeline's own doctor runs with the hold variable then, so a rollback's restored release keeps it too: every
helper's copy (task, artifact, secret) stays held through allow-stable until `done`. Only an explicit `shepherdr
uninstall` takes it away. `channels` are the running channels' own `shepherdr-task`
commands: `done` asks each of them (`boundary --json`), not this checkout.

The installs aren't reconcile's. Before Jobs on, their files are the restore's: the backup tool's own verification of
what it restored. That check doesn't cover command links (Stable's `installed.json` `links`): before `tell`, check
each one read-only (each link's path resolves to its recorded target) and stop on any missing. Run `shepherdr doctor`
for both channels only after `done`: the restored Stable's doctor lifts `sync-hold`, and its integrity lines are
warnings, not a failed exit.

## What apply changes

Under the list's own lock, refused when the plan has problems or the list changed since the plan (its revision). A
copy of the list goes to `<state>/taken-in/<time>-<plan>/` first, never over an earlier one. Applying it twice writes
nothing, and a plan made again from the same evidence recreates no task twice. No task number is given twice.

- **Done:** a task whose pull request merged.
- **Carried:** a task found only in the carve, as it was there.
- **Recreated:** a lost task, on a new number, `todo`, with its recovery note first in its brief. A recovered branch's
  commit is fetched and checked before a local branch is made from it, and a local branch already elsewhere is kept
  (the apply refuses). Its worktree is made then, from that branch, with the ownership mark the execution boundary
  needs (`launch.folder_for`, as for any new task). A checkout already at that path must be that branch at that
  commit (else the apply refuses), and it isn't marked: it waits for the person's `own`, as a stopped task does.
  Nothing is started.
- **Stopped:** a task whose agent the wipe ended. It waits for the person's `own` or `leave`. `own` confirms its
  worktree for the execution boundary: a worktree made before #1029 has no ownership mark, so it wouldn't start.
- **Held**, in every task list of the channel (each under its own lock, the others first, each copied first): every
  automation paused, every queued or scheduled task out of the queue, and every task held on its row, a done one too. The
  old scheduler starts a queued task in any list, for one when the task it waits on merges.

Nothing starts.

## Why two holds

The restored channels run the code from before the incident, which knows nothing of a recovery hold. So the hold is
laid twice:

- **In the lists** (`apply`, all of the channel's): automations paused, the queued and scheduled tasks set back to
  `todo`, and every task given a `stop_hold`, a done one too (its Resume starts an agent), the record a provider's stop leaves. Every version's launch gate
  refuses a task held so for any start but the person's own Start (an Assistant's `start`, a resume, a reviewer, a
  queued start); the person's own Start lets that one task go, as for a provider's stop. The old code
  honours that as it is. Each is marked, so `done` puts back exactly what the hold changed: a scheduled task to its
  schedule, never one the person paused (pausing one during recovery makes it theirs).
- **The file** `<state>/recovery-hold` (`plan` lays it, `done` lifts it): with this change, every task agent's start
  (`launch_gate.task_start`: a worker, a reviewer, a design review) and its after-setup recheck refuse; the background
  scheduler does no round; a tick runs only the Assistants' own pass; carry-over keeps a task terminal where it is.

Assistants are not held: they revive and are told.

## Tell

One message per space's Assistant, through the service's own send (`POST /api/action`, `type: send`, chat
`p:<space>`, or `p:<machine>:<space>` for another machine's, as the app names it, from `GET /api/state`'s
`value.spaces`), with `cid` `recovery-<plan>-<space>`: a retry replays instead of typing it twice, and a space told
once isn't told again (`<state>/recovery-told.json`). A send the service refuses stops `tell` with the spaces told so
far: run it again. The Assistant of the plan's folder gets its rows, and the home space's
Assistant gets the whole list. The rest hear that a recovery is on.

## Done (Jobs on)

Only the person, and only when:

- the plan is the one applied last to the list, and has no problems;
- every stopped task in the list is decided, whichever plan marked it;
- this machine requires the execution boundary and its canary proof holds (`shepherdr-task boundary`, #1029), and so
  does each running channel's own code (`channels`). The restored code predates #1029, so Jobs on waits until each
  channel runs a release with #1029 and reconcile (allow-stable for Stable, once Insiders proved them). Run it only
  once each channel's update passed its health check, which waits for the running scheduler to run the installed
  code (Stable's `scheduler_line`, a channel's `channel_core.scheduler`), and with both channels in `channels`.

Then, in every list, the automations it paused are unpaused, the tasks it took out of the queue or their schedule
go back, and its `stop_hold`s go (a provider's own stays); and the hold files go. Then run `shepherdr doctor` for both
channels. Send the Assistants "Jobs on" yourself (it isn't `done`'s).
