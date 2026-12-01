# Stable and Insiders: two Shepherdrs side by side

Part of [#848](https://github.com/dmalis/shepherdr/issues/848), a sub-issue of the core rebuild
([#850](https://github.com/dmalis/shepherdr/issues/850)). First in milestone "4 · Core rebuild".

**The developer's words (2026-12-01):** continuous development: every merge installed and used, while their other
projects' work runs on a version that doesn't change under them. "I prefer the VS Code idea, or however the industry
works: they have stable and other releases."

**Their direction, the same day:**
- Insiders runs Shepherdr's own repo and throwaway test projects; Stable runs the developer's other projects.
- **Insiders' install and rollback are driven from Stable**, so a broken Insiders can always be repaired by the healthy
  one, the way a compiler's next version is built by the previous release.
- A from-scratch rewrite in another language may come one day: nothing here depends on how a channel's install is
  built ("The contract").
- **As automatic as possible:** the developer is asked only what only they may answer. Each default below that acts
  without them is a switch they can change ("Switches").

## Words

- **Channel:** one whole Shepherdr install on a machine, with a name: **Stable** or **Insiders**, as VS Code's Stable
  and Insiders, Chrome's Stable and Canary.
- **Places:** everything one channel owns on the machine (the table). Two channels share none of them.
- **Project:** a folder Shepherdr works in, named by the folder its task list names (the repo root's real path, a
  linked worktree counting as its main repo). It belongs to exactly one channel.
- **Move:** taking a project from one channel to the other with its chats, tasks, schedules, open questions and
  settings.
- **Stable moves up:** Stable is installed at an install tag Insiders already ran.
- **Checkpoint:** a point in the core rebuild that fork/specs/rebuild.md names as safe for Stable (#850).
- **Stable's first version:** `ours-3.2.31-30`, installed 2026-12-01. It predates this design ("Stable before it moves
  up").
- **Channel floor:** the first install tag with this design. Insiders is never installed or rolled back below it.

## What each channel owns

| Place | Stable | Insiders |
|---|---|---|
| Install folder (the code) | `~/.local/share/shepherdr` | `~/.local/share/shepherdr-insiders` |
| Shepherdr's own folders (config, data, state, cache) | the usual ones (as today) | `…/shepherdr-insiders/home/{config,data,state,cache}` (`SHEPHERDR_HOME`) |
| Settings, task store, artifacts, secrets, browsers, worktrees | in those folders (as today) | in those folders |
| The old `~/.herdr` (moved from, healed, rolled back to) | as today | none, ever (`SHEPHERDR_NO_LEGACY=1`) |
| herdr-core session (its socket, its agents) | `shepherdr` | `shepherdr-insiders` |
| Herdr app home (open questions, attachments, first messages) | `~/.config/herdr-app` (as today) | `…/home/app` (`HERDR_APP_HOME`) |
| Role instructions (templates) | `~/.config/herdr-core/templates` (as today) | `…/home/templates` (`SHEPHERDR_TASK_TEMPLATES`) |
| Service port on 127.0.0.1 | 7788 | 7789 |
| Web address (tailnet HTTPS) | `https://<machine>/shepherdr` (443, as today) | `https://<machine>:8443/shepherdr` |
| Service unit | `shepherdr.service` / `dev.shepherdr.service` | `shepherdr-insiders.service` / `dev.shepherdr.insiders.service` |
| Commands for its agents | `~/.local/bin/shepherdr-task`, … | `…/shepherdr-insiders/commands/shepherdr-task`, … (first on its agents' PATH) |
| The person's CLI | `shepherdr` | `shepherdr-insiders` (one link in `~/.local/bin`, as VS Code's `code-insiders`) |
| Source checkout it installs from | `~/development/projects/shepherdr` (FORK.md's install folder) | `~/development/projects/shepherdr-insiders` |
| Install pipeline state, watchdog | `~/.local/state/shepherdr-fork/sync/`, `fork-sync-watchdog` (as today) | `…/shepherdr-fork/sync-insiders/`, `fork-sync-watchdog-insiders` |
| Herdr window button, agents' hooks | yes (as today) | none of its own: Stable's hooks serve both (they write to `$HERDR_APP_HOME`, the agent's own) |
| Other machines | as today | none: Insiders runs on this machine only, and never copies its commands to another |

**Stable is today's install, unchanged.** Nothing of it moves or is renamed. A machine with one install has one
channel, Stable, and sees nothing new.

**Nothing written by one is read or changed by the other,** except by the move (its own command) and a cross-channel
message (handed to the other channel's own command).

## The contract, and the one module

A channel is its places, the variables its processes run with, and a file in its install folder that says what it is.
Whatever builds a channel's install (this installer, or a rewrite in another language one day) gives it those three;
nothing else depends on how it was built.

- **The variables:** `SHEPHERDR_CHANNEL`; for Insiders also `SHEPHERDR_HOME`, `SHEPHERDR_SESSION` and `HC_SESSION`,
  `HERDR_APP_HOME`, `SHEPHERDR_TASK_TEMPLATES`, `SHEPHERDR_NO_LEGACY=1`. Stable's is its name alone.
- **The marker:** `channel.json` in the install folder, written by the installer from `channel.py`: its name, label,
  port, HTTPS port and session, and the other channel's address when it is installed. Every reader that isn't Python
  (the service, the web app's data, shell helpers) reads this file and the variables; none works a place out itself.

**`shepherdr_task/channel.py` owns "which channel this is and where its places are".** It stands alone, as `layout.py`
does, so the installer imports it from the source it installs. No other file names `shepherdr-insiders` or 7789
(a `test/test_repo.py` rule).

- `places(name, home)`, `env(name, home)`, `sessions()`: the table, the variables, every channel's session.
- `current()`: **the install folder's marker first**, then `SHEPHERDR_CHANNEL`, then Stable. A command run by its full
  path acts on its own channel from any shell; an inherited variable never overrides the marker.
- `apply()`: first in every entry point (shepherdr-task, the installer, the service's start line, the commands'
  wrappers). It sets its channel's variables, takes out a value that is exactly the other channel's, and drops the
  caller's terminal (`HC_TERMINAL_ID`, `HC_TERMINAL_SOCKET`, …) when it is in the other channel's session.

**The boundary holds at each way in:**
- **The old `~/.herdr`:** `SHEPHERDR_NO_LEGACY=1` makes the three readers of the old paths (`layout.py`,
  `core/paths.js` and its shell block `SH`, so `service/paths.ts` too) use only the channel's own folders: no move from
  it, no heal, no rollback marker read. A Stable rollback to `~/.herdr` never sends Insiders there.
- **The installer** for Insiders skips every step that reads the account's old places: the move from `~/.herdr`, the
  instructions and repo-settings carry-overs, the 3.1 session carry-over (a new record starts with them done), the
  herdr- rename of hc labels and agents' CLIs, hooks, the Herdr button, the copy to other machines.
- **The core:** before it writes anything, Insiders' install checks that the two sessions get two cores: herdr-core's
  config pins no one socket for every session (`base.pinned_socket`; with one, every session shares one core, and
  Insiders refuses with the words to remove the pin), and `HC_SESSION=shepherdr-insiders hc` answers with another
  core id than Stable's. shepherdr-task's `session_socket` accepts a pinned socket only for Stable.
- **The guard** (`guard.py`) protects every channel's session (`channel.sessions()`).
- **Agents' launch lines** carry their channel's variables (shepherdr-task's start line, the service's `childEnv`).
- **Rehearsed** with Stable's old `~/.herdr` links and its rollback marker present, and each channel's commands run
  from the other channel's agent shell: each acts on its own channel, refuses hc into the other's session, and leaves
  the other's files byte-for-byte the same.

## A project's owner, and the fence

**The owner record:** `projects.json` in each channel's data folder (`<data>/channel/projects.json`), written only by
the move: `{"<folder>": {"here": true|false, "state": "here"|"moving"|"moved", "to": "<channel>", "since": <ms>,
"move": "<id>"}}`. It lives outside the settings file, so restoring settings from a backup can't undo a move.

**The rule** (one line, the same in every reader, over that file alone): a channel runs a project's work when its own
record says `here: true`, or it has no record and it is Stable. During a move both records say `here: false`. So at
every moment at most one channel runs a project, and during a move neither does. `channel.py` writes `here`; readers
only read it.

**Where it is asked:** where work is admitted to a project, and where a process starts:
- **Admission:** shepherdr-task `add`, `start`, `resume`, a schedule firing (`automations_pass`), a cross-channel or
  cross-machine message received (`_receive`); the service's `act()` (a send, an Assistant's start or restart: every
  one goes through it) and `newSpace`.
- **The launch gate:** `launch_gate.start()`, which every agent process start already goes through (test_repo's
  OneLaunchGate), and its `recheck()` after a worktree's setup, so a start that passed admission and then waited
  minutes in setup is still refused once a move began. That covers reboot recovery (`revive.py`) too.
- A `test/test_repo.py` rule fails when a new start path skips the launch gate's check.

**Shown as a setting:** Settings › Tasks on the project's page has the row **Channel**: "Stable" or "Insiders", with
its source: **Default** (no record: Stable) or **Moved here on <date>**. Read only: a move changes it. A space whose
project runs on the other channel shows "Runs on Insiders" with a link to its address in place of its chat box.

## Moving a project

`<CLI> channel move <folder> --to <channel> [--schedules-to <stable project folder>]` runs as a job of its own,
detached from the terminal that asked (as `shepherdr-task --detach` jobs are), so it can end and restart the very
Assistant that asked. Refused in a task's terminal (the guard); an Assistant may run it (Switches: who may move).

It keeps a **journal** (`<leaving data>/channel/moves/<id>.json`): each step done, what it copied where, and each
agent's identity before that agent is ended. Run again, it continues from the journal; nothing is done twice.

1. **Checks, nothing changed:** both channels installed, both services answer, the joining one at or above the
   channel floor, the two cores distinct; the folder is a project the leaving channel runs.
2. **Fence:** the leaving record says `moving`, `here: false`. Nothing new is admitted for the project from here.
   Work already admitted carries on and drains: a turn in progress ends, held messages are delivered to their agents.
3. **Quiet:** wait (up to `channels.move_wait`, default 2 h) until no task of the project is working, no agent of it is
   mid-turn, nothing is held for its agents (shepherdr-task's held messages, the service's `held.json`), and none of
   its agents waits on a hook-backed question (a card bound to the live agent's prompt). Those cards stay visible and
   answerable meanwhile: the fence stops new work, never answers. Past the time, the fence goes back (`here`), the move
   stops having moved nothing, and its words name what was still busy.
4. **Records:** the joining channel's own copy of the project's records is set aside first (`moved-out/<time>/` in
   its data folder), so a move back brings the current records, never an older copy. Then each is copied by the module
   that owns it, and read back:
   - **the store** (`store.project_records(folder)`, one list kept by the store module): the task list (tasks with
     their durable questions, waits and Needs you; schedules), and every side record keyed by its tasks or spaces;
   - **the worktrees:** each open task's worktree moves into the joining channel's worktrees folder with
     `git worktree move`, uncommitted work and all, and the task's record names the new path;
   - **settings:** the project's row and its spaces' rows; and each value the project got from the leaving channel's
     Everywhere that differs in the joining one is written to the project's row, so it behaves as before (the move's
     report lists them);
   - **spaces:** its spaces in the session's shared spaces list, with their ids, names and folders;
   - **the app home:** its agents' attachments (same names, under the joining app home); the joining service serves an
     old message's path under the leaving app home from its own copy;
   - **artifacts:** the ones its tasks and spaces made;
   - **schedules for Stable:** with `--schedules-to`, the named schedules go to that Stable project instead, their
     record and history once (the journal); the permission to update Shepherdr is the person's and is set again there
     (the switch-over's steps say so), never copied.
5. **Agents:** for each live agent of the project (its Assistant, an open task's worker or reviewer): its identity
   (labels, folder, agent, its conversation's resume key) goes into the journal first; then it is ended in the
   leaving session; then the joining channel's own shepherdr-task starts it on that conversation, with its own launch
   line and commands. Run again, the move first looks in the joining session for a terminal with that conversation's
   resume key, and starts none twice.
6. **Out of the leaving channel:** its live copies of the project's records go to its `moved-out/<time>/`, and its
   spaces leave its spaces list, so even a Shepherdr that predates channels (Stable's first version) has nothing of
   the project left to run.
7. **Cut over:** the leaving record says `moved`, then the joining record `here: true`. A crash between the two leaves
   neither running it; running the move again finishes it.
8. **Checked after:** the leaving service is asked for the project (nothing), the joining one shows its spaces, tasks
   and schedules, and each moved agent answers in the joining session. The job's last words go to the asking
   Assistant (in its new channel when it moved too).

**What carries over by itself:** a chat's history is the agent's own conversation log (Claude's or Codex's), which
both channels read, so the chat continues. Secrets belong to a channel, not a project: Insiders starts with none, and
the switch-over steps name the ones the moved schedules need, by name.

**Back:** the same command with `--to stable`.

## Insiders installs every merge, from Stable

- **The runner is Stable.** The install schedules ("Install each merge", "Upstream sync", "Stable moves up") run in a
  Stable project of their own: a clone of the fork on `main` (`~/development/projects/shepherdr-pipeline`), which the
  pipeline's preflight accepts and which never moves. The first move takes the schedules there (`--schedules-to`).
- **The trigger is main itself.** "Install each merge" runs every 10 minutes with a check (`fork/bin/install-check
  --channel insiders`: exit 0 only when `origin/main` is ahead of what Insiders installed). It reads GitHub and the
  pipeline's own state, never Insiders' task store. Merges that land between two checks, or during an install, go in
  together: each install takes main's tip, as the pipeline already does for merges during an install (Choices).
- **The update's route.** The pipeline's install step checks the run's permission as today (`install.may_ask`, the
  Stable schedule's run in Stable's store), then starts the update itself as a detached job outside the task's
  terminal (`fork/sync/channels.py`'s `update_channel`, as self_update's runner does): `python3 <Insiders' source
  checkout>/bin/shepherdr update --channel insiders --source <checkout>`, its log and outcome kept in Insiders'
  pipeline state. It needs nothing of Insiders running: not its service, not its CLI. A rollback runs the same job on
  the baseline's checkout. This works while Stable is on its first version, whose own `update-shepherdr` knows no
  channels.
- **Each install:** today's pipeline (fork/specs/sync-pipeline.md: baseline, install, health, rollback, install
  tags), with Insiders' checkout, install folder, port, session, state and watchdog. Then fork/e2e's cheap setup on
  throwaway cores at the exact commit (`fork/e2e/run.py mvp`), recorded in Insiders' state:
  `{"e2e": {"<sha>": {"result": "pass"|"fail"|"not run", "at", "report"}}}`. Only `pass` counts.
- **Insiders rolls back alone:** a failed health or `recover` moves only Insiders' checkout and install. Stable is
  never touched.
- **The first Insiders install:** if its health fails, Insiders is left stopped and the run says so; no project has
  moved yet, and Stable is untouched.

## Rolling back by install tag

Each channel keeps its own record of install tags that passed its health (its pipeline state's `installs`).
`fork/bin/channels tags --channel <c>` lists them, newest first; `fork/bin/channels rollback --channel <c> --to <tag>`
installs that one into that channel with today's rollback steps (its checks first, the checkout moved, the update job,
health; health failing is "broken", as today). Its own checks:
- the tag passed health on that channel before (for Stable: on Stable, or a tag Stable could move up to);
- Insiders: at or above the channel floor; Stable: at or above its first version;
- the tag's own code accepts the data: `layout` refuses a newer layout ("update Shepherdr"); then the rollback stops
  with nothing moved.
A rollback the person or the install step chose on Stable holds Stable's automatic move-up until the person lifts it
(`fork/bin/channels hold --channel stable --off`); the status says so.

## Stable moves up

**A tag qualifies** (`fork/sync/channels.py`, one pure function over the two pipeline states, returning the reason
when it doesn't):
- Insiders installed it and its health passed;
- the end-to-end run for its exact commit says `pass`;
- it ran on Insiders for `channels.stable_after_hours` (default 48): the hours that **exact tag** was Insiders'
  install, counted only while Insiders' service answered at the hourly check, and ended by the next install or a
  rollback;
- Insiders didn't roll back away from it, or below it;
- it is at or above Stable's first version, and no hold is on Stable.

**When it moves** (`channels.stable_moves`):
- **At checkpoints** (default): on its own, to the first qualifying tag that contains the newest checkpoint Stable
  doesn't have yet. A checkpoint is a git tag `checkpoint-<name>` on main, set when fork/specs/rebuild.md's checkpoint
  of that name is done. Nothing else moves Stable up.
- **On my yes:** the newest qualifying tag, once the developer says yes to it (bound to its tag and commit; a newer one
  replaces an unanswered question).
- **On its own:** the newest qualifying tag, at the next quiet hour.

**How it moves:**
1. **Announced first:** when a tag qualifies, the "Stable moves up" run tells the developer (a notice in the app and
   the space's Assistant) which tag, what it brings, and when: the next quiet hour.
2. **At a quiet hour:** inside `channels.quiet_hours` (default 03:00–05:00, the pipeline's time zone), and only
   while no Stable task is working and no Stable Assistant is mid-turn; else the next quiet hour.
3. **Asked again right before:** the rule for that exact tag and commit; a rollback or a hold since stops it, with why.
4. **Installed** with today's pipeline into Stable, with Stable's own health and rollback.

`fork/bin/stable-check --status` says what holds each recent tag ("e2e not run", "rolled back on …", "12 h of 48",
"waits for checkpoint …", "next quiet hour 03:00").

## Stable before it moves up

Until Stable's first move up, Stable is `ours-3.2.31-30`, which predates channels. What that means, and how it is
covered:
- It reads no owner record: the move (step 6) takes the project's records and spaces out of it, so it has nothing of
  the project to run.
- Its guard protects only its own session; Insiders' guard protects both. Insiders' core is never stopped by
  Shepherdr's own code from Stable.
- Its tailnet sharing finds `/shepherdr` by host name, first handler: tailscale lists `host:443` before `host:8443`,
  so it finds its own. Rehearsed with both shared.
- Its `update-shepherdr` knows no channels: Insiders' installs go through the pipeline's own update job.

## The app says which one you're in

- **When both are installed**, each shows its name, "Stable" or "Insiders", as a neutral chip (it names the install,
  it isn't a state: no status colour), at the top of whatever is on screen: the list's top row, and the chat's or
  task's header when the list is hidden (the phone, a collapsed sidebar). Insiders' tab and installed app are named
  "Shepherdr Insiders".
- **One install only:** no chip (VS Code Stable and Chrome Stable carry no label).
- Settings › About: "Channel: Stable" or "Insiders", and the other one's address when it is installed.
- **Sharing:** each service shares `/shepherdr` on its own HTTPS port; `service/tailscale.ts`'s lookup, share and
  removal take the channel's port and touch only that port's handler.

## Assistants on different channels ask each other

`shepherdr-task tell-assistant <channel>:<target> "…"` (`insiders:sp3`, `stable:t3dx`). It is the cross-machine
path with a local hop: the sending CLI runs the other channel's own `shepherdr-task _receive` (its commands folder,
from `channel.places`), the same receiver held_there.py already runs on another machine. So the same answers come back
("sent", "held" and why, "no agent", or "not known whether it reached", never a silent drop), and a held message is
sent by the receiving channel's scheduler once that Assistant is free. The message carries `from="stable:t3dx"`, its
space and task, and a message id; `_receive` keeps the ids it took for a day and answers a repeat "sent" again without
delivering it twice, so the sender can send again after "not known". The reply `tell-assistant stable:t3dx "…"` goes
back the same way. The receiving project's own switches apply (its Assistant decides, as for any message).

The target is on this machine. A target on a machine linked to the other channel is refused, with the words to use
instead (ask that channel's Assistant here to pass it on).

## Switches

Each default that acts without the developer is a switch, in Stable's settings file, Everywhere, shown with its
source as every setting is:

| Switch | Key | Default | Other values |
|---|---|---|---|
| Stable moves up | `channels.stable_moves` | At checkpoints | On my yes, On its own |
| Time on Insiders | `channels.stable_after_hours` | 48 | any number of hours |
| Quiet hours | `channels.quiet_hours` | 03:00–05:00 | any window |
| First move | `channels.first_move` | Assistant, after the rehearsal | On my yes |
| Later moves | `channels.moves` | On my yes | Assistant |
| How long a move waits for quiet | `channels.move_wait` | 2 h | any time |

**The first move** (this repo's project to Insiders) is done by the space's Assistant once the full rehearsal passes
on throwaway copies, and announced to the developer, not waiting for a yes. Any later move (the developer's other
projects) needs their yes.

## Proof: the rehearsal and its gates

`fork/bin/channels rehearse` runs on throwaway roots, sessions and HOME-safe scratch only, and passes only when every
line below passes; a line that couldn't run says "not run", never "pass":
1. Stable (the first version's code) and Insiders (this branch) installed side by side, each service answering on its
   own port, each core distinct, Stable's old `~/.herdr` links and rollback marker present.
2. Each channel's commands run from the other's agent shell act on their own channel; the other's files unchanged.
3. A merge to the scratch main reaches Insiders only; Stable's install and files unchanged.
4. The e2e record for that exact commit reads `pass` (a stand-in run in the rehearsal, the real cheap setup once on the
   branch's head: its report attached to the proof).
5. Stable moves up by its switch: At checkpoints with a checkpoint tag, On my yes with a yes, On its own after the set
   time; and refuses to when Insiders rolled back.
6. A project moved with a working task (the move waits), an open hook-backed question (it waits, the card answerable),
   a durable question, a held message, a worktree with uncommitted work, an attachment and a schedule: after the move
   each is there on Insiders, nothing of it runs on Stable, and the Assistant answers on its own conversation.
7. The move killed at each step and run again: it finishes, nothing twice, never both channels running it.
8. Each channel rolled back by tag on its own; the other's install unchanged.
9. A cross-channel ask held and replied to, and a repeat after "not known" delivered once.

## Choices made for the developer

1. Stable is today's install, untouched; only Insiders gets new places (renaming both would move every person's data).
2. Insiders keeps everything under one folder with `SHEPHERDR_HOME`, not XDG folders of its own.
3. Insiders' address is port 8443 on the same tailnet name (the web app's paths are built for `/shepherdr`).
4. Insiders has no Herdr button and installs no hooks of its own; Stable's serve both.
5. Insiders runs on this machine only.
6. A neutral chip with each channel's name when both are installed, at the top of whatever is on screen; none when one is.
7. Cross-channel asks reuse the cross-machine receiver, to targets on this machine only.
8. Stable's first version is `ours-3.2.31-30`; it moves up on its own only at a checkpoint, after Insiders ran the tag
   healthily for 48 hours and its e2e passed, at a quiet hour, announced first.
9. The e2e gate is fork/e2e's cheap setup on throwaway cores at the exact commit, plus Insiders running that tag; no
   harness inside Insiders (the Assistant's answer). A yes doesn't waive it.
10. "Install each merge" follows main's tip every 10 minutes: merges that land close together install together.
11. The install schedules move to a Stable project of their own, a clone on main; the permission to update is set
    again there by the person.
12. A move waits for quiet (no working task, no turn, nothing held, no hook-backed question) and gives up after 2 hours
    without moving anything; it never forces. Durable questions move; hook-backed ones are answered first.
13. The owner of a project is kept in a record of its own, not the settings file, so a settings restore can't undo a
    move; Settings shows it as the project's Channel.
14. A secret belongs to a channel: the move copies none.
15. The first move is the Assistant's, after the rehearsal, announced; later moves wait for the developer's yes.
16. Insiders never goes below the channel floor; Stable never below its first version.

## Where the code goes

- `mods/tasks/bin/shepherdr_task/channel.py` (the module: places, variables, the marker, the owner record and its
  rule), `test/test_channel.py`.
- `layout.py`, `core/paths.js` (and its `SH`): `SHEPHERDR_NO_LEGACY`. `guard.py`: every channel's session.
  `base.py`: the channel's own app home and session are its real ones; a pinned socket is Stable's only.
- The `shepherdr-task` entry: `channel.apply()` first. `launch_gate.py`: the owner check in `start()` and `recheck()`.
  `commands.py`, `automations.py`, `held_there.py` (`_receive`): admission. `store.py`: `project_records(folder)`.
  `machines.py`: `<channel>:` targets; no copies to other machines from Insiders.
- `bin/shepherdr`: `use_channel()` once at its start, `--channel` on install, update, doctor and uninstall, the marker,
  the Stable-only steps skipped, the core check, the hand-over's floor check, and `channel move`
  (`shepherdr_task/channel_move.py`). Tests: `test/test_install.py` (Insiders beside Stable in a scratch root),
  `test/test_channel_move.py`.
- `service/channel.ts` (reads the marker and the owner record), its calls in `actions.ts` `act()` and `spaces.ts`
  `newSpace`, `service/tailscale.ts` by port, `service/settings.ts`'s templates from the environment.
- `web/plugins/channel/`: the chip, the About rows, the project's Channel row, the "Runs on Insiders" notice.
- `fork/sync/channels.py` (the floor, the qualify rule, `update_channel`), `state.Paths(channel=…)`, `watchdog` per
  channel, `fork/bin/stable-check`, `fork/bin/channels` (tags, rollback, hold, rehearse), `fork/bin/install-check
  --channel`; the upstream-sync skill's install part. Tests: `fork/tests/test_channels.py`, `fork/tests/test_install.py`.
