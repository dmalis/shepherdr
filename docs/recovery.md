# Recovery after the 2026-12-04 incident

`shepherdr-task reconcile` brings a channel's task list back to the truth after the restore, and holds every job
until the person says go. The design is the incident folder's `shepherdr-fix/reconcile.md`; this page is how to run
it. Code: `mods/tasks/bin/shepherdr_task/recovery.py`. Tests: `python3 test/gate.py test_recovery`.

```text
shepherdr-task reconcile plan  SPEC.json [--out plan.json]   checks every claim, writes the plan, lays the hold
shepherdr-task reconcile show  plan.json                     the plan as rows
shepherdr-task reconcile apply plan.json --yes               the person's: the changes, once
shepherdr-task reconcile own   plan.json N                   the person's: stopped task N's worktree is its own
shepherdr-task reconcile leave plan.json N                   the person's: stopped task N stays as it is
shepherdr-task reconcile tell  plan.json --token F [--port P] [--home SPACE]   every space's Assistant, once
shepherdr-task reconcile done  plan.json                     the person's Jobs on: the holds come off
```

`apply`, `own`, `leave` and `done` are refused from an agent's terminal.

## The spec

What happened, from the incident's evidence. `plan` trusts none of it: it checks each claim and writes a problem
instead of a change when a claim doesn't hold.

```json
{
  "folder": "~/development/projects/shepherdr-dev",
  "carved": "…/undelete/shepherdr/tasks/development-projects-shepherdr-dev.rev33945.json",
  "repo": "dmalis/shepherdr", "remote": "origin",
  "done": [{"id": 815, "pr": 1015}],
  "carry": [866],
  "recreate": [{"from": 863, "branch": "recovery/863-pinned-bar", "sha": "dad37bf9", "note": "…"},
               {"from": 868, "title": "…", "note": "…", "brief": "…/5.3-task.md"}],
  "stopped": [812, 840],
  "holds": ["~/.local/state/shepherdr/recovery-hold"],
  "installs": [{"name": "Stable", "home": "~", "root": "~/.local/share/shepherdr", "build": "d259f333"},
               {"name": "Insiders", "home": "~", "root": "~/.local/share/shepherdr-insiders", "release": "f2b3f866639b"}]
}
```

| Claim | Checked against | When it fails |
|---|---|---|
| The carve is the newer list | the restored list: the same tasks with the same id, title, branch, created and space; other fields differ only in Shepherdr's bookkeeping or on a task the spec settles | the restored list stays the base; the carve is only the source of the lost tasks |
| A task is done | `gh pr view <pr>` says MERGED | a problem; the task is left as it is |
| A recovered branch | `git ls-remote` has it at that commit | a problem; that task isn't recreated |
| An install is what it was | Stable: `installed.json`'s build and each file's sha256; Insiders: `current` | a problem; never repaired here |

## What apply changes

Under the list's own lock, refused when the plan has problems or the list changed since the plan (its revision). A
copy of the list goes to `<state>/taken-in/` first. Applying it twice writes nothing.

- **Done:** a task whose pull request merged.
- **Carried:** a task found only in the carve, as it was there.
- **Recreated:** a lost task, on a new number, `todo`, with its recovery note first in its brief. A recovered branch is
  fetched as a local branch, so its worktree is made from it, with the ownership mark the execution boundary needs.
- **Stopped:** a task whose agent the wipe ended. It waits for the person's `own` or `leave`. `own` confirms its
  worktree for the execution boundary: a worktree made before #1029 has no ownership mark, so it wouldn't start.
- **Held**, in the list itself: every automation paused and every queued task out of the queue.

Nothing starts.

## Why two holds

The restored channels run the code from before the incident, which knows nothing of a recovery hold. So the hold is
laid twice:

- **In the list** (`apply`): automations paused, the queue emptied. The old code honours that as it is. Each is marked
  with the plan's id, so `done` puts back exactly what the hold paused, and never unpauses one the person had paused.
- **The file** `<state>/recovery-hold` (`plan` lays it, `done` lifts it): code with this change refuses to start a
  worker or a reviewer, runs only the Assistants' own pass of the scheduler, and keeps a task terminal where it is in
  carry-over.

Assistants are not held: they revive and are told.

## Tell

One message per space's Assistant, through the service's own send (`POST /api/action`, `type: send`, chat
`p:<space>`), with `cid` `recovery-<plan>-<space>`: a retry replays instead of typing it twice, and a space told once
isn't told again (`<state>/recovery-told.json`). The Assistant of the plan's folder gets its rows, and the home space's
Assistant gets the whole list. The rest hear that a recovery is on.

## Done (Jobs on)

Only the person, and only when:

- every stopped task is decided;
- this machine requires the execution boundary and its canary proof holds (`shepherdr-task boundary`, #1029).

Then the automations it paused are unpaused, the tasks it took out of the queue go back in, and the hold file goes.
