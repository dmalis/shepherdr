# Stable and Insiders: two Shepherdrs side by side

Part of [#848](https://github.com/dmalis/shepherdr/issues/848), a sub-issue of the core rebuild
([#850](https://github.com/dmalis/shepherdr/issues/850)). First in milestone "4 · Core rebuild".

**The developer's words (2026-12-01):** continuous development: every merge installed and used, while their other
projects' work runs on a version that doesn't change under them. "I prefer the VS Code idea, or however the industry
works: they have stable and other releases."

**Their direction, the same day, relayed by the space's Assistant** (it changes the brief where they differ):
- Insiders runs Shepherdr's own repo and throwaway test projects; Stable runs the developer's other projects.
- **Insiders' install and rollback are driven from Stable**, so a broken Insiders can always be repaired by the healthy
  one, the way a compiler's next version is built by the previous release.
- A from-scratch rewrite in another language may come one day: nothing here depends on how a channel's install is
  built ("The contract").
- **As automatic as possible:** the developer is asked only what only they may answer. "The first move (this repo's
  project to Insiders) is done by the Assistant once the full rehearsal passes, announced to the developer, not
  waiting for their yes; any later move of their other projects still needs it." "Stable moves up on its own only at
  the foundation checkpoint named in fork/specs/rebuild.md, after Insiders has been healthy and the end-to-end run is
  green, at a quiet hour, announced first." Each such default is a switch the developer can change ("Switches").
- **Stable's first version** is the first channel-aware install tag: the one "Install each merge" installs when this
  change merges. Until then the live install takes every merge, and only behaviour-neutral rebuild work merges before
  it, so it holds nothing more than today's version plus channels. `ours-3.2.31-30` stays Stable's rollback floor.

## Words

- **Channel:** one whole Shepherdr install on a machine, with a name: **Stable** or **Insiders**, as VS Code's Stable
  and Insiders, Chrome's Stable and Canary.
- **Places:** everything one channel owns on the machine (the table). Two channels share none of them.
- **Project:** a folder Shepherdr works in, named by the folder its task list names (the repo root's real path, a
  linked worktree counting as its main repo). It belongs to exactly one channel.
- **Move:** taking a project from one channel to the other with its chats, tasks, schedules, open questions and
  settings.
- **Stable moves up:** Stable is installed at a newer install tag Insiders already ran.
- **Checkpoint:** a point in the core rebuild that fork/specs/rebuild.md names as safe for Stable (#850).
- **Stable's first version:** the first channel-aware install tag (above). It is also the **channel floor**: no channel
  is installed below it, except Stable's deliberate rollback to its **rollback floor**, `ours-3.2.31-30`.

## What each channel owns

| Place | Stable | Insiders |
|---|---|---|
| Install folder (the code) | `~/.local/share/shepherdr` | `~/.local/share/shepherdr-insiders` |
| Shepherdr's own folders (config, data, state, cache) | the usual ones (as today) | `…/shepherdr-insiders/home/{config,data,state,cache}` (`SHEPHERDR_HOME`) |
| Settings, task store, artifacts, secrets, browsers, worktrees | in those folders (as today) | in those folders; its worktree root is always its own |
| The old `~/.herdr` (moved from, healed, rolled back to) | as today | none, ever (`SHEPHERDR_NO_LEGACY=1`) |
| herdr-core session (its socket, its agents) | `shepherdr` | `shepherdr-insiders` |
| Herdr app home (open questions, attachments, first messages) | `~/.config/herdr-app` (as today) | `…/home/app` (`HERDR_APP_HOME`) |
| herdr-core's own config (its templates: the role instructions) | `~/.config/herdr-core` (as today) | `…/home/herdr-config/herdr-core` (its `hc` wrapper's `XDG_CONFIG_HOME`) |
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
message (handed to the other channel's own receiver).

## The contract, and the one module

A channel is its places, the variables its processes run with, and a file in its install folder that says what it is.
Whatever builds a channel's install (this installer, or a rewrite in another language one day) gives it those three;
nothing else depends on how it was built.

- **The variables:** `SHEPHERDR_CHANNEL`; for Insiders also `SHEPHERDR_HOME`, `SHEPHERDR_SESSION` and `HC_SESSION`,
  `HERDR_APP_HOME`, `SHEPHERDR_TASK_TEMPLATES`, `SHEPHERDR_NO_LEGACY=1`. Stable's is its name alone.
- **Its `hc`:** Insiders' commands folder, first on every Insiders PATH (its service, its commands' wrappers, its
  agents), holds an `hc` wrapper: `XDG_CONFIG_HOME=<Insiders' herdr-config> HC_SESSION=shepherdr-insiders`, then the
  real hc. herdr-core reads its templates in the **core** process, from the core's own `XDG_CONFIG_HOME` (tried on a
  throwaway core: a client's own value changes nothing), so every Insiders core starts with Insiders' herdr-core
  config and templates, and only hc sees that variable: Shepherdr's other commands and the agents keep the account's
  `XDG_CONFIG_HOME` (gh's and git's config stay theirs). The template paths in `core/paths.js` (`templatesDir`,
  `TEMPLATES_SH`) take `SHEPHERDR_TASK_TEMPLATES` first (for Insiders, that same `…/home/herdr-config/herdr-core/templates`), so the service's one-off templates (`spaces.ts`
  `execTemplate`, written and removed), the restart script and shepherdr-task all use that same folder.
- **The marker:** `channel.json` in the install folder, written by the installer from `channel.py`: its name, label,
  port, HTTPS port and session, and the other channel's address when it is installed. Every reader that isn't Python
  (the service, shell helpers) reads this file and the variables; none works a place out itself.

**`shepherdr_task/channel.py` owns "which channel this is and where its places are".** It stands alone, as `layout.py`
does, so the installer imports it from the source it installs.

- `places(name, home)`, `env(name, home)`, `sessions()`: the table, the variables, every channel's session.
- `current()`: **the install folder's marker first**, then `SHEPHERDR_CHANNEL`, then Stable. A command run by its full
  path acts on its own channel from any shell; an inherited variable never overrides the marker.
- `apply()`: first in every entry point (shepherdr-task, the installer, the service's start line, the commands'
  wrappers). It sets its channel's variables and takes out a value that is exactly the other channel's. When the
  caller is a terminal of the other channel's session, it drops that terminal (`HC_TERMINAL_ID`,
  `HC_TERMINAL_SOCKET`, …) **and keeps who called** as `SHEPHERDR_CALLER_TERMINAL=<channel>:<id>`: the one "is this
  the person" check (`feedback_page.in_agent_terminal`, which vision_hold and every person-only action use) counts
  it as an agent, and detached jobs inherit it. A worker can't approve a person-only action by calling the other
  channel's command.

**The boundary holds at each way in,** and `test/test_repo.py` rules keep it: no file but `channel.py` and the
installer names `shepherdr-insiders` or 7789; every file that names `.layout-rollback` or `.config/herdr-app` also
honours `SHEPHERDR_NO_LEGACY` or `HERDR_APP_HOME`.
- **The old `~/.herdr`:** `SHEPHERDR_NO_LEGACY=1` makes every reader of the old paths use only the channel's own
  folders: `layout.py`, `core/paths.js` with its shell block `SH` and its Python block (so `service/paths.ts` and the
  helpers they are written into), and the two helpers' own checks, `shepherdr-browser` and `shepherdr-desktop`. No move from it, no heal, no rollback marker read: a Stable rollback to `~/.herdr` never sends Insiders
  there.
- **The app home:** every reader takes it from `HERDR_APP_HOME` (`agents.py`'s held questions included), never the
  account's `~/.config/herdr-app` by name.
- **The installer** for Insiders skips every step that reads the account's old places: the move from `~/.herdr`, the
  instructions and repo-settings carry-overs, the 3.1 session carry-over (a new record starts with them done), the
  herdr- rename of hc labels and agents' CLIs, hooks, the Herdr button, the copy to other machines.
- **The core:** before it writes anything, Insiders' install checks that the two sessions get two cores: herdr-core's
  config pins no one socket for every session (`base.pinned_socket`; with one, every session shares one core, and
  Insiders refuses with the words to remove the pin), and `HC_SESSION=shepherdr-insiders hc` answers with another
  core id than Stable's. shepherdr-task's `session_socket` accepts a pinned socket only for Stable.
- **The guard** (`guard.py`) protects every channel's session (`channel.sessions()`).
- **Agents' launch lines** carry their channel's variables (shepherdr-task's start line, the service's `childEnv`).
- **Every command a core runs here** gets the channel's variables in its own argv (`channel.wrap(argv)`, mirrored by
  `service/channel.ts` from the marker: `env <variables> <argv>`): the service's local `machine.exec` calls (task-list
  reads in `core/tasklists.js`, `service/model.ts` `exec`) and shepherdr-task's own. A core started from a plain shell
  with only `HC_SESSION` set still reads Insiders' store, never Stable's. Insiders' service also checks, at start and
  after each reconnect, that its core reads Insiders' templates (a marker template listed by `hc templates`); when it
  doesn't, it starts no Assistant and says so in the app, with `shepherdr-insiders doctor`, which restarts that core
  once no agent of it is running.

## A project's owner, and the fence

**The owner record** is the one record of a project's channel: `<data>/channel/projects.json` in each channel's data
folder, `{"<folder>": {"state": "here"|"moving"|"arriving"|"returning"|"moved", "move": "<id>", "since": <ms>, "to": "<channel>"}}`.
Only the move writes it. It is outside the settings file, so restoring settings from a backup can't undo a move;
Settings shows it as the project's Channel (below).

**The rule** (`channel.runs_here`, one line every reader applies to that file alone):
- **admission** (new work for the project) is open when the record says `here`, or there is no record and the channel
  is Stable;
- **a launch** (an agent's process start) is allowed when admission is open, or the record says `arriving` or
  `returning` and the launch carries that move's id (only the move's own restarts, or its abort's).

So at every moment at most one channel admits a project's work, and during a move neither does.

**Where it is asked:**
- **Admission:** shepherdr-task `add`, `start`, `resume`, a schedule firing (`automations_pass`), a message received
  (`_receive`); the service's `act()` (a send, an Assistant's start or restart: every one goes through it) and
  `newSpace` (a folder another channel owns is refused, with that channel's address).
- **The launch gate:** `launch_gate.start()`, which every agent process start already goes through (test_repo's
  OneLaunchGate), and its `recheck()` after a worktree's setup, so a start that passed admission and then waited in
  setup is still refused once a move began. Reboot recovery (`revive.py`) starts through it too.
- A `test/test_repo.py` rule fails when a launch path skips the gate's owner check.

**Shown as a setting:** Settings › Tasks on the project's page has the row **Channel**: "Stable" or "Insiders" with
its source (**Default**: no record, Stable; or **Moved here on <date>**), "Moving…" while a move runs, and the last
move's refusal if one stopped. Its **Move to Insiders…** (or Stable) button is the person's own yes: it starts the move
job and shows its progress. A space whose project is owned by the other channel shows "Runs on Insiders" with a link
to its address in place of its chat box.

## Moving a project

`<CLI> channel move <folder> --to <channel> [--schedules-to <stable project folder>]` runs as a job of its own,
detached from the terminal that asked (as `shepherdr-task --detach` jobs are), so it can end and restart the very
Assistant that asked; `--abort <id>` undoes one that hasn't committed. Refused in a task's terminal (the guard); an
Assistant may run it when "Switches" allow.

It keeps a **journal** (`<leaving data>/channel/moves/<id>.json`): each step done, what it copied where, and each
agent's identity before that agent is ended. Run again, it continues from the journal; nothing is done twice.

1. **Checks, nothing changed:** both channels installed at or above the channel floor, both services answer, the two
   cores distinct; the folder is a project the leaving channel owns; and every open task's worktree can move: no
   initialized submodules, no lock, no git operation under way, its destination free (`git worktree move`'s own
   limits). One that can't is named, and nothing moves.
2. **Fence:** the leaving record says `moving`. Admission closes there (shepherdr-task and the service read the record
   on every admission); the joining channel admits nothing either (no record, or an older one that isn't `here`).
   Work already admitted carries on and drains: a turn in progress ends, held messages reach their agents.
3. **Quiet:** wait (up to `channels.move_wait`, default 2 h) until no task of the project is working, no agent of it
   is mid-turn, nothing is held for its agents (shepherdr-task's held messages, the service's `held.json`), nothing
   is in flight (the service counts a message as in flight from the moment it leaves its queue until the agent's turn
   for it has ended, and answers the move's `quiet` question from that, under the fence: with admission closed, an
   empty queue and nothing in flight, nothing new can start), and none of its agents waits on a hook-backed question
   (a card bound to the live agent's prompt). Those cards stay visible
   and answerable: the fence stops new work, never answers. Then each store of the project is taken under its own
   lock for the copy, so no write is mid-flight. Past the wait, the fence goes back (`here`), nothing moved, and the
   move's words name what was still busy.
4. **Reserve:** the joining record says `arriving` (this move's id). Admission stays closed there; only this move's
   launches pass.
5. **Records:** the joining channel's own copy of the project's records is set aside first (`moved-out/<time>/` in
   its data folder), so a move back brings the current records, never an older copy. Then each is copied by the module
   that owns it and read back:
   - **the store** (`store.project_records(folder)`, one list kept by the store module): the task list (tasks with
     their durable questions, waits and Needs you; schedules) and every side record keyed by its tasks or spaces;
   - **the worktrees:** each open task's worktree moves into the joining channel's worktrees folder with
     `git worktree move`, uncommitted work and all (all of them passed step 1's check), and the task's record names
     the new path; the journal keeps each one's way back (`git worktree move` to its old path) before the next moves;
   - **settings:** the project's row and its spaces' rows; each value it got from the leaving channel's Everywhere
     that differs in the joining one is written to its row, so it behaves as before; a worktree root inside the
     leaving channel's places becomes the joining channel's own (the move's report lists each);
   - **the session's documents:** every entry keyed by the project's spaces: the spaces list rows (ids, names,
     folders), their chat history references (`chat.history`, `service/compat.ts`) and stopped agents' resume
     records, so a stopped or imported chat still opens and resumes;
   - **the app home:** its agents' attachments (same names, under the joining app home); the joining service serves an
     old message's path under the leaving app home from its own copy;
   - **artifacts:** the ones its tasks and spaces made;
   - **schedules for Stable:** with `--schedules-to`, each schedule that has a paused copy of the same name staged in
     that Stable project hands it its record and history and leaves the moved task list; the copy is unpaused at
     commit (the journal makes it once). The permission to update Shepherdr is the person's, set on the staged copy
     beforehand, never copied.
6. **Agents:** for each live agent of the project (its Assistant, an open task's worker or reviewer): its identity
   (labels, folder, agent, its conversation's resume key) goes into the journal; it is ended in the leaving session;
   the joining channel's own shepherdr-task starts it on that conversation with its own launch line, carrying the
   move's id. Run again, the move first looks in the joining session for a terminal with that resume key, and starts
   none twice. A start that keeps failing stops the move here, for `--abort`.

**Abort,** journaled step by step like the move, and run again the same way until it ends:
1. the leaving record says `returning` (admission stays closed; only this move's launches pass there);
2. the joining record goes back to what was set aside (or none), so the joining channel admits nothing of it;
3. every agent the move started in the joining session is ended there;
4. the journal's way back is taken for each step done: worktrees moved back to their old paths, copied records
   removed from the joining channel and its set-aside copy put back, moved schedules back;
5. each agent the move ended starts again in the leaving session on its conversation, carrying the move's id;
6. the leaving record says `here`: admission opens again.
7. **Commit:** the joining record says `here` (admission opens there), then the leaving one says `moved`. A crash
   between the two leaves only the joining channel admitting work, never both.
8. **Out of the leaving channel:** its live copies of the project's records go to its `moved-out/<time>/`, and its
   spaces leave its spaces list, so even a Stable rolled back below its first version has nothing of the project to
   run.
9. **Checked after:** the leaving service is asked for the project (nothing), the joining one shows its spaces, tasks,
   schedules and a stopped chat's history, and each moved agent answers in the joining session. The job's last words
   go to the asking Assistant (in its new channel when it moved too).

**What carries over by itself:** a chat's history is the agent's own conversation log (Claude's or Codex's), which
both channels read. Secrets belong to a channel, not a project: Insiders starts with none, and the switch-over steps
name the ones the moved schedules need, by name.

**Back:** the same command with `--to stable`.

## Insiders installs every merge, from Stable

- **The runner is Stable.** The install schedules ("Install each merge", "Upstream sync", "Stable moves up") run in a
  Stable project of their own: a clone of the fork on `main` (`~/development/projects/shepherdr-pipeline`), which the
  pipeline's preflight accepts and which never moves. The first move takes the schedules there (`--schedules-to`).
- **Every merge, in order.** Insiders' pipeline state keeps an ordered list of merges: main's first-parent commits
  since the last one it took, each with its outcome (`installed`, `failed health`, `rolled back`, `skipped: installs
  nothing`). "Install each merge" runs every 10 minutes with a check (`fork/bin/install-check --channel insiders`:
  exit 0 while a merge in the list has no outcome) and installs the oldest one waiting, one per install; it reads
  GitHub and the pipeline's own state, never Insiders' task store. Two merges between checks are two installs.
- **The update's route.** The pipeline's install step checks the run's permission as today (`install.may_ask`, the
  Stable schedule's run in Stable's store), then starts the installer itself as a detached job outside the task's
  terminal (`fork/sync/channels.py`'s `update_channel`, as self_update's runner does): `python3 <Insiders' source
  checkout>/bin/shepherdr install --channel insiders --source <checkout>` (`install`, which works on a clean machine
  and over a broken install alike, and is what `update` does once there is a record), its log and outcome in Insiders'
  pipeline state. It needs nothing of Insiders: not its service, its CLI or its install record.
- **Rollback and recovery need nothing of the failed install either.** For Insiders, their checks read what Stable's
  pipeline recorded (Insiders' pipeline state: each install's commit, tag and checkout) and verify the target in its
  checkout (the tag's commit there, the tree clean), instead of today's checks of the installed CLI and its record
  (`rollback_checks`, `recover_checks`: `installed_cli`, `recorded_source`), which a failed install can break. The
  same job then runs the baseline checkout's installer. Rehearsed with Insiders' own shepherdr-task made unimportable.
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
- the tag passed health on that channel before;
- Insiders: at or above the channel floor. Stable: at or above its rollback floor, `ours-3.2.31-30`; below its first
  version the run says what that gives up ("Stable below its first version");
- the tag's own code accepts the data: `layout` refuses a newer layout ("update Shepherdr"); then the rollback stops
  with nothing moved.

A rollback the person or the install step chose on Stable holds Stable's move-up until the person lifts it
(`fork/bin/channels hold --channel stable --off`); the status says so.

## Stable moves up

**A tag qualifies** (`fork/sync/channels.py`, one pure function over the two pipeline states, returning the reason
when it doesn't):
- its commit descends from the commit Stable runs now (Stable only moves forward; going back is a rollback);
- Insiders installed it and its health passed;
- the end-to-end run for its exact commit says `pass`;
- it ran on Insiders for `channels.stable_after_hours` (default 48): the hours that **exact tag** was Insiders'
  install, counted only while Insiders' service answered at the hourly check, ended by the next install or a rollback;
- Insiders didn't roll back away from it, or below it, since;
- no hold is on Stable.

**When it moves** (`channels.stable_moves`):
- **At checkpoints** (default): on its own, to the first qualifying tag that contains the newest checkpoint Stable
  doesn't have yet. Nothing else moves Stable up.
- **On my yes:** the newest qualifying tag, once the developer says yes to it (bound to its tag and commit; a newer one
  replaces an unanswered question).
- **On its own:** the newest qualifying tag.

**Checkpoints:** fork/specs/rebuild.md lists each checkpoint with the issues it needs. `fork/bin/channels checkpoint
<name>` pushes the git tag `checkpoint-<name>` on main's commit only when every issue rebuild.md lists for it is
closed, and records the tag and commit in Insiders' pipeline state; the Assistant runs it when the last one closes.
Nothing else makes one. `stable-check --status` names the checkpoint Stable waits for and its open issues.

**How it moves:**
1. **Announced first:** when a tag qualifies, the "Stable moves up" run tells the developer (a notice in the app and
   the space's Assistant) which tag, what it brings, and when: the next quiet hour.
2. **At a quiet hour:** inside `channels.quiet_hours` (default 03:00–05:00, the pipeline's time zone), and only while
   no Stable task is working and no Stable Assistant is mid-turn; else the next quiet hour.
3. **Asked again under the install lease,** right before anything moves: the rule for that exact tag and commit,
   Stable's installed commit, rollbacks and holds. Any change stops it, with why.
4. **Installed** with today's pipeline into Stable, with Stable's own health and rollback.

`fork/bin/stable-check --status` says what holds each recent tag ("e2e not run", "rolled back on …", "12 h of 48",
"waits for checkpoint …", "next quiet hour 03:00").

## Stable below its first version

Only a deliberate rollback takes Stable there (to `ours-3.2.31-30` at the lowest). That code predates channels: it
reads no owner record, so it could start a second Assistant for a folder Insiders owns. So a rollback below Stable's
first version is refused while Insiders owns any project or runs: it names them, and goes only once each has moved
back to Stable and Insiders is stopped (`shepherdr-insiders` service stopped by the same job). Stable's move-up holds
afterwards until the person lifts it.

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

`shepherdr-task tell-assistant <channel>:<target> "…"` (`insiders:sp3`, `stable:t3dx`). It is the cross-machine path
with a local hop instead of herdr-core's: the sending CLI runs the other channel's own `shepherdr-task _receive` (its
commands folder, from `channel.places`), the receiver held_there.py already runs on another machine, with the same
contract: "sent", "held" and why (its scheduler sends it once that Assistant is free), "no agent", or "not known
whether it reached" when no answer came back (a lost reply, a receiver that ended after delivering). Nothing resends by
itself, so a message is never delivered twice by Shepherdr; "not known" stays the sender's answer, as across machines,
and the sender asks again in words if it needs to. The message carries `from="stable:t3dx"` with its space and task,
and the reply `tell-assistant stable:t3dx "…"` goes back the same way. The receiving project's own switches apply.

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
| First move | `channels.first_move` | The Assistant, after the rehearsal | On my yes |
| Later moves | `channels.moves` | On my yes | The Assistant |
| How long a move waits for quiet | `channels.move_wait` | 2 h | any time |

## The switch-over

In order, each step only after the one before it passed; the pull request has them as exact commands:
1. This change merges; "Install each merge" installs it into the live install, which becomes Stable's first version.
2. The pipeline project (`shepherdr-pipeline`, a clone on main) is added in Stable, and the three install schedules are
   staged there **paused**, from the same definitions; the person sets their permission to update Shepherdr (a
   person-only prompt). The originals keep running in this repo's project meanwhile.
3. Insiders' source checkout is cloned; Insiders is installed from Stable (`update_channel`'s first `install`), health
   passes.
4. The full rehearsal (below) passes on throwaway copies.
5. The Assistant moves this repo's project to Insiders with `--schedules-to` the pipeline project: the move hands each
   original schedule's record and history to its staged copy, takes the original out of the moved task list, and
   unpauses the staged copy at commit, all once (the journal). It announces it.

## Proof: the rehearsal and its gates

`fork/bin/channels rehearse` runs on throwaway roots, sessions and HOME-safe scratch only, and passes only when every
line passes; a line that couldn't run says "not run", never "pass":
1. On a clean scratch root, Stable (Stable's first version's code) installed, then Insiders (a scratch candidate on
   top of it) installed from Stable by `update_channel`'s first `install`: each service answering on its own port,
   each core distinct, Stable's old `~/.herdr` links and rollback marker present and a custom worktree root set;
   `shepherdr-browser` and `shepherdr-desktop` of Insiders write only under Insiders' home; opening an Insiders space
   reads and writes only Insiders' templates.
1a. Insiders' core stopped and started again from a plain shell with only `HC_SESSION`: Insiders' task lists still
   show Insiders' projects, and the service flags the templates check.
2. Each channel's commands run from the other's agent shell act on their own channel, leave the other's files
   unchanged, and a worker's call can't approve a person-only action.
3. Two merges to the scratch main before one check: both reach Insiders, in order, each with its outcome; Stable
   unchanged.
4. The real fork/e2e cheap setup runs at the exact scratch candidate that the rehearsal then promotes, and passes; the
   same candidate with a failed and with a missing result holds Stable.
5. Stable moves up by each switch (a checkpoint tag; a yes; On its own after the set time), never to a commit that
   doesn't descend from its own, and not after Insiders rolled back.
6. A project moved with a working task (the move waits), an open hook-backed question (it waits, the card
   answerable), a durable question, a held message, a message in flight as the queue empties (the move waits for its
   turn), a message sent during the move (refused, with words), a worktree with uncommitted work, an attachment, a
   stopped chat and a staged schedule: after the move each is there on Insiders,
   the stopped chat opens and resumes, nothing of it runs on Stable, and the Assistant answers on its conversation.
7. The move killed after each step and run again: it finishes, nothing twice, never both channels admitting work;
   a second worktree with an initialized submodule refuses the move before anything moves; `--abort` after a failed
   agent start (and killed midway, then run again) puts every record, worktree, schedule and agent back, and the
   project runs on the leaving channel again.
7a. Insiders rolled back by Stable's job after its own shepherdr-task was made unimportable.
7b. A Stable rollback below its first version refused while Insiders owns a project, and allowed once it moved back.
8. Each channel rolled back by tag on its own; the other's install unchanged.
9. A cross-channel ask held and replied to; a receiver ended right after delivery gives "not known", and the message
   arrived once.

## Choices made for the developer

1. Stable is today's install, untouched; only Insiders gets new places (renaming both would move every person's data).
2. Insiders keeps everything under one folder with `SHEPHERDR_HOME`, not XDG folders of its own.
3. Insiders' address is port 8443 on the same tailnet name (the web app's paths are built for `/shepherdr`).
4. Insiders has no Herdr button and installs no hooks of its own; Stable's serve both.
5. Insiders runs on this machine only.
6. A neutral chip with each channel's name when both are installed, at the top of whatever is on screen; none when one is.
7. Cross-channel asks reuse the cross-machine receiver and its contract, to targets on this machine only.
8. Stable moves up on its own only at checkpoints, after Insiders ran the tag healthily for 48 hours and its e2e
   passed, at a quiet hour, announced first (the developer's direction).
9. The e2e gate is fork/e2e's cheap setup on throwaway cores at the exact commit, plus Insiders running that tag; no
   harness inside Insiders (the Assistant's answer). A yes doesn't waive it.
10. Insiders installs every merge, one at a time, in main's order.
11. The install schedules move to a Stable project of their own, a clone on main; the permission to update is set
    again there by the person.
12. A move waits for quiet (no working task, no turn, nothing held, no hook-backed question) and gives up after 2 hours
    without moving anything; it never forces. Durable questions move; hook-backed ones are answered first.
13. The owner of a project is a record of its own, outside the settings file, shown in Settings as the project's
    Channel with a Move button that is the person's yes.
14. A secret belongs to a channel: the move copies none.
15. The first move is the Assistant's, after the rehearsal, announced; later moves wait for the developer's yes (the
    developer's direction).
16. Stable's first version is the first channel-aware install tag; `ours-3.2.31-30` is only its rollback floor (the
    Assistant's answer). A rollback below the first version waits until every project is back on Stable and
    Insiders is stopped, since that code can't keep out of a project Insiders owns.
17. Insiders' herdr-core gets its own config folder (for its templates) through an `hc` wrapper in Insiders' commands,
    not through `XDG_CONFIG_HOME` for all of Insiders, so git's, gh's and the agents' own config stay the account's.

## Where the code goes

- `mods/tasks/bin/shepherdr_task/channel.py` (the module: places, variables, the marker, the owner record and its
  rule), `test/test_channel.py`.
- `layout.py`, `core/paths.js` (its `SH`, its Python block, `templatesDir` and `TEMPLATES_SH`), `bin/shepherdr-browser`,
  `bin/shepherdr-desktop`: `SHEPHERDR_NO_LEGACY` and the channel's templates. `channel.wrap(argv)` and its mirror in
  `service/channel.ts`, used by `service/model.ts` `exec` for this machine and `core/tasklists.js`'s readers; the
  `hc` wrapper in Insiders' commands, written by the installer. `agents.py`: the app
  home from `HERDR_APP_HOME`. `guard.py`: every channel's session. `base.py`: the channel's own app home and session
  are its real ones; a pinned socket is Stable's only. `feedback_page.in_agent_terminal`: `SHEPHERDR_CALLER_TERMINAL`.
- The `shepherdr-task` entry: `channel.apply()` first. `launch_gate.py`: the owner check in `start()` and `recheck()`.
  `commands.py`, `automations.py`, `held_there.py` (`_receive`): admission. `store.py`: `project_records(folder)`.
  `machines.py`: `<channel>:` targets; no copies to other machines from Insiders.
- `bin/shepherdr`: `use_channel()` once at its start, `--channel` on install, update, doctor and uninstall, the marker,
  the Stable-only steps skipped, the core check, the hand-over's floor check, and `channel move`
  (`shepherdr_task/channel_move.py`). Tests: `test/test_install.py` (Insiders beside Stable in a scratch root),
  `test/test_channel_move.py`.
- `service/channel.ts` (reads the marker and the owner record), its calls in `actions.ts` `act()` and `spaces.ts`
  `newSpace`, `service/tailscale.ts` by port, `service/settings.ts`'s templates from the environment, the attachment
  path mapping.
- `web/plugins/channel/`: the chip, the About rows, the project's Channel row and its Move button, the "Runs on
  Insiders" notice.
- `fork/sync/channels.py` (the floors, the qualify rule, the merge list, `update_channel`), `state.Paths(channel=…)`,
  `watchdog` per channel, `fork/bin/stable-check`, `fork/bin/channels` (tags, rollback, hold, checkpoint, rehearse),
  `fork/bin/install-check --channel`; the upstream-sync skill's install part. Tests: `fork/tests/test_channels.py`,
  `fork/tests/test_install.py`.
