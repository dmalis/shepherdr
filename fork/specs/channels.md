# Stable and Insiders: two Shepherdrs side by side

Part of [#848](https://github.com/dmalis/shepherdr/issues/848). First in milestone "4 · Core rebuild".

**The developer's words (2026-12-01):** continuous development: every merge installed and used, while their other
projects' work runs on a version that doesn't change under them. "I prefer the VS Code idea, or however the industry
works: they have stable and other releases."

**Their direction, the same day:** Insiders runs Shepherdr's own repo and throwaway test projects; Stable runs the
developer's other projects. **Insiders' install and rollback are driven from Stable:** Stable's schedule installs
Insiders and can roll it back, so a broken Insiders can always be repaired by the healthy one, the way a compiler's
next version is built by the previous release. A from-scratch rewrite in another language may come one day: the
channel design doesn't depend on how a channel's install is built (below, "The contract").

## Words

- **Channel:** one whole Shepherdr install on a machine, with a name: **Stable** or **Insiders**, as VS Code's Stable
  and Insiders, Chrome's Stable and Canary.
- **Places:** everything one channel owns on the machine (the table). Two channels share none of them.
- **Project:** a folder Shepherdr works in, named by the folder its task list names (the repo root's real path, a
  linked worktree counting as its main repo). It belongs to exactly one channel: its setting **Channel**.
- **Move:** taking a project from one channel to the other with its chats, tasks, schedules and settings.
- **Stable moves up:** Stable is installed at an install tag Insiders already ran.
- **Channel floor:** the first install tag that has this design. No channel is installed or rolled back below it once
  Insiders exists.

## What each channel owns

| Place | Stable | Insiders |
|---|---|---|
| Install folder (the code) | `~/.local/share/shepherdr` | `~/.local/share/shepherdr-insiders` |
| Shepherdr's own folders (config, data, state, cache) | the usual ones (as today) | `…/shepherdr-insiders/home/{config,data,state,cache}` (`SHEPHERDR_HOME`) |
| Settings, task store, artifacts, secrets, browsers, worktrees | in those folders (as today) | in those folders |
| The old `~/.herdr` (moved from, healed, rolled back to) | as today | none: its own home has no old data, and never moves any (`SHEPHERDR_NO_MIGRATE`) |
| herdr-core session (its socket, its agents) | `shepherdr` | `shepherdr-insiders` |
| Herdr app home (open questions, attachments, first messages) | `~/.config/herdr-app` (as today) | `…/home/app` (`HERDR_APP_HOME`) |
| Role instructions (templates) | `~/.config/herdr-core/templates` (as today) | `…/home/templates` (`SHEPHERDR_TASK_TEMPLATES`) |
| Service port on 127.0.0.1 | 7788 | 7789 |
| Web address (tailnet HTTPS) | `https://<machine>/shepherdr` (443, as today) | `https://<machine>:8443/shepherdr` |
| Service unit | `shepherdr.service` / `dev.shepherdr.service` | `shepherdr-insiders.service` / `dev.shepherdr.insiders.service` |
| Commands for its agents | `~/.local/bin/shepherdr-task`, … | `…/shepherdr-insiders/commands/shepherdr-task`, … (first on its agents' PATH) |
| The person's CLI | `shepherdr` | `shepherdr-insiders` (one link in `~/.local/bin`, as VS Code's `code-insiders`) |
| Source checkout it installs from | `~/development/projects/shepherdr` (FORK.md's install folder) | `~/development/projects/shepherdr-insiders` |
| Install pipeline state and watchdog | `~/.local/state/shepherdr-fork/sync/`, `fork-sync-watchdog` (as today) | `…/shepherdr-fork/sync-insiders/`, `fork-sync-watchdog-insiders` |
| Herdr window button, agents' hooks | yes (as today) | none of its own: Stable's hooks serve both (they write to the agent's own app home, from its environment) |
| Other machines | as today | none: Insiders runs on this machine only, and never copies its commands to another |

**Stable is today's install, unchanged.** Nothing of it moves or is renamed. A machine with one install has one
channel, Stable, and sees nothing new.

**Nothing written by one is read or changed by the other,** except by the move (a command of its own, run by the
install step) and a cross-channel message (handed to the other channel's own command).

## The contract, and the one module

A channel is its places, the variables its processes run with, and a file in its install folder that says its name.
Whatever builds a channel's install (this installer, or a rewrite in another language one day) gives it those three;
nothing else in the design depends on how it was built.

- **The marker:** the installer writes `channel.json` (`{"channel": "insiders"}`) into the install folder, as VS Code's
  `product.json` says its quality.
- **The variables:** `SHEPHERDR_CHANNEL`; for Insiders also `SHEPHERDR_HOME`, `SHEPHERDR_SESSION` and `HC_SESSION`,
  `HERDR_APP_HOME`, `SHEPHERDR_TASK_TEMPLATES`, `SHEPHERDR_NO_MIGRATE=1`. Stable's is its name alone: every reader keeps
  today's defaults.

**`shepherdr_task/channel.py` owns "which channel this is and where its places are".** It stands alone, as `layout.py`
does, so the installer imports it from the source it installs, and `service/channel.ts` mirrors its table (a test
holds them equal). No other file names `shepherdr-insiders` or 7789.

- `places(name, home)`, `env(name, home)`, `sessions()`: the table, the variables, every channel's session.
- `current()`: **the install folder's marker first**, then `SHEPHERDR_CHANNEL`, then Stable. A command run by its full
  path acts on its own channel from any shell; an inherited variable never overrides the marker.
- `apply()`: called first by every entry point (shepherdr-task, the installer, the service's start line, the commands'
  wrappers). It sets its channel's variables, takes out a value that is exactly the other channel's, and drops the
  caller's terminal (`HC_TERMINAL_ID`, `HC_TERMINAL_SOCKET`, …) when that terminal is in the other channel's session,
  so no command acts as a terminal of a core that isn't its own.
- `runs_here(folder, settings)` and `elsewhere(...)`: the project check (below), the one rule; the service asks the
  same rule through `service/channel.ts` over its own settings file.

**The boundary holds at each way in:**
- **The installer** for Insiders skips everything that reads the account's old places: the move from `~/.herdr`,
  instructions and repo-settings carry-overs, the 3.1 session carry-over (a new Insiders record starts with them
  done), the herdr- rename of hc labels and agents' CLIs, hooks, the Herdr button, and the copy to other machines.
- **`layout.py`** takes its old root from the channel: none for a channel with its own home, so no migration, healing
  or rollback touches `~/.herdr` from Insiders.
- **The guard** (`guard.py`) protects every channel's session (`channel.sessions()`), not only Stable's.
- **Agents' launch lines** carry their channel's variables (shepherdr-task's start line and the service's `childEnv`), so
  an agent of Insiders gets Insiders' places even when its core was started by another shell.
- **Rehearsed** with Stable's old `~/.herdr` links present, and with each channel's commands run from the other
  channel's agent shell: each acts on its own channel, refuses hc into the other's session, and leaves the other's
  files byte-for-byte the same.

## A project's channel, and the fence

**Key:** `repos[<folder>].channel` in each channel's own settings file:
`{"name": "stable"|"insiders", "state": "here"|"moving"|"moved", "since": <ms>, "move": "<id>"}`. Nothing set means
Stable, here. Shown with its source as every task setting is: **Default** (nothing set) or **This project** (a move
set it, with when). Only the move writes it.

**The rule** (`channel.runs_here`): a channel runs a project's work when its own row says its own name and `here`, or
there is no row and it is Stable. Every other case refuses, naming where the project runs and that channel's address:
- the leaving channel during a move (`moving`) and after it (`moved`);
- the joining channel until the move ends there (no row: Default is Stable; or a row left by an earlier move).

So at every moment at most one channel runs a project, and during a move neither does.

**Where it is asked:** the one place each kind of start goes through:
- shepherdr-task: `add`, `start`, `resume`, the scheduler's tick and a schedule's run (`automations_pass`);
- the service: `act()` (every send, Assistant start and restart in a space: `actions.ts`) and `newSpace` (`spaces.ts`).
A test in `test/test_repo.py` fails when a new start path skips it, as the one merge guard's does.

**Shown:** the project's Settings › Tasks page has the row "Channel": its value, "Default" or "Moved here on <date>",
and how to move it (ask the Assistant; the install step runs the move on the developer's yes). A space whose project
runs elsewhere says "Runs on Insiders" with a link to that channel's address in place of its chat box.

## Moving a project

`shepherdr channel move <folder> --to <channel> [--leave-schedule <id>]…` (the installer's CLI: it knows both
channels' places). Run by the install step on the developer's yes; the guard refuses it in a task's terminal.

A move keeps a **journal** in the leaving channel's data folder (`moves/<id>.json`): each step, what it copied, and each
agent's identity before that agent is ended. Run again, it continues from the journal; nothing is done twice.

1. **Checks, nothing changed:** both channels installed, both services answer, the joining one at or above the channel
   floor; the folder is a project the leaving channel runs.
2. **Fence:** the leaving row becomes `moving`. From here neither channel starts anything for the project (the rule).
3. **Quiet:** wait, up to a set time, until no task of the project is working, no agent of it is mid-turn, and none of
   its agents has an open question (a card waiting on the person). Past the time, the move stops and puts the fence back
   (`here`), naming what was busy; nothing moved. Open questions are never copied: there are none when it moves.
4. **Records:** the joining channel's own copy of the project's records is first set aside (`moved-out/<time>/` in its
   data folder), so a move back brings back the current records, never an older copy. Then copied in and checked:
   - the task list (tasks, waits and schedules), but the schedules named with `--leave-schedule` stay;
   - the settings row and its spaces' own settings (`spaces[<id>]`);
   - its spaces in the session's shared spaces list, with their ids, names and folders;
   - its artifacts.
5. **Agents:** for each live agent of the project (its Assistant, an open task's worker or reviewer): its identity
   (labels, folder, agent, its conversation's resume key) is written to the journal first; then it is ended in the
   leaving session; then the **joining channel's own** shepherdr-task starts it on that conversation, building its own
   launch line with its own commands (nothing of the old line is kept). A start that fails is retried by running the
   move again, from the journal.
6. **Cut over:** the leaving row becomes `moved`, then the joining row `here`. A crash between the two leaves neither
   running the project, never both; running the move again finishes it.

**What carries over by itself:** a chat's history is the agent's own conversation log, which both channels read, so the
chat continues. Attachments stay in the leaving channel's app home and are never deleted, so the paths old messages
name still open. The leaving channel's copies stay as a backup.

**Back:** the same command with `--to stable`.

The first move, Shepherdr's own repo to Insiders, is rehearsed on throwaway copies (`fork/bin/channels rehearse`), then
run by the install step on the developer's yes, with the steps in the pull request.

## Insiders installs every merge, from Stable

- **The runner is Stable.** The install schedules ("Install each merge", "Upstream sync", "Stable moves up") live in a
  Stable project of their own, the install folder (`~/development/projects/shepherdr`), which never moves to Insiders.
- **The code that installs and recovers Insiders is Stable's:** `fork/bin/*` run from Stable's install folder, at
  Stable's tag, never from the tag being installed. Only the install itself runs the new source's installer
  (`shepherdr-insiders update`, which hands over to the source, as today).
- **The trigger is main itself.** "Install each merge" runs every 10 minutes with a check (`fork/bin/install-check
  --channel insiders`, exit 0 only when `origin/main` is ahead of what Insiders has installed). It reads GitHub and
  Insiders' pipeline state, which Stable's pipeline writes; never Insiders' task store. A merge that lands while an
  install runs is caught by the run's own `again` step or the next check. Merged events from the project's task list
  no longer drive it: that list lives in Insiders after the move.
- **Each install:** the same pipeline as today (fork/specs/sync-pipeline.md: baseline, install, health, rollback, tags),
  with the channel's checkout, install folder, service port, session and state. Then the end-to-end run's cheap setup
  on throwaway cores at the exact commit (`fork/e2e/run.py mvp`), its result recorded for that commit in Insiders'
  state: `{"e2e": {"<sha>": {"passed": bool, "at", "report"}}}`.
- **Insiders rolls back alone:** a failed health or `recover` moves only Insiders' checkout to its baseline tag and
  installs it into Insiders, with its own watchdog (`fork-sync-watchdog-insiders`). Stable is never touched.
- **The floor:** install and rollback refuse a tag below the channel floor for either channel (`fork/sync/channels.py`
  knows it: the source has `shepherdr_task/channel.py`). The installer's hand-over checks it too: a source without the
  contract is never run as Insiders' installer.
- **The first Insiders install** happens only once Stable runs at or above the floor. If its health fails, Insiders is
  left stopped and the run says so; no project has moved yet, and Stable is untouched.

## Stable moves up

Two Everywhere settings in Stable's settings file, shown with their source:
- **Stable moves up** (`channels.stable_moves`): **On my yes** (`"yes"`, the default) or **On its own** (`"auto"`).
- **Time on Insiders** (`channels.stable_after_hours`, default 48).

**A tag qualifies** (`fork/sync/channels.py`, one pure function over the two pipeline states, with the reason when
not):
- Insiders installed it and its health passed;
- the end-to-end run recorded for its commit passed;
- Insiders hasn't rolled back away from it, or to a tag older than it, since;
- for On its own: it was installed on Insiders at least the set time ago. Insiders moving on to newer tags since doesn't
  reset the clock, so frequent merges never keep Stable waiting; the newest qualifying tag goes.

**The "Stable moves up" schedule** (in Stable, hourly, with `fork/bin/stable-check` as its check):
- On my yes: it asks the developer once a tag qualifies: the tag, its commit and what it brings. The answer is kept
  with that tag and commit. A newer qualifying tag replaces an unanswered question. Before installing, the rule is
  asked again for that exact tag: a rollback since voids the yes, and the run says why.
- On its own: it installs the newest qualifying tag.
- Either way, the install into Stable is today's pipeline, with Stable's own health and rollback (to its baseline,
  at or above the floor).
- `fork/bin/stable-check --status` says what holds each recent tag ("e2e not run", "rolled back on …", "12 h of 48").

## The app says which one you're in

- **When both are installed**, each shows its name as a badge in the list's top row: "Stable" or "Insiders", a neutral
  chip (no status colour: it names the install, it isn't a state), on the phone and the desktop. Insiders' tab and
  installed app are named "Shepherdr Insiders".
- **One install only:** no badge (VS Code Stable and Chrome Stable carry no label).
- Settings › About: "Channel: Stable" or "Insiders", and the other one's address when it is installed.
- **Sharing:** each channel's service shares `/shepherdr` on its own HTTPS port. `service/tailscale.ts`'s lookup, share
  and removal take the channel's port and look only at that port's handler, so the two never see or replace each
  other's.

## Assistants on different channels ask each other

`shepherdr-task tell-assistant <channel>:<target> "…"` (`insiders:sp3`, `stable:t3dx`). The sending CLI hands it to the
other channel's own command (`<its commands>/shepherdr-task _tell-in`) with the sender (`stable:t3dx`), its space and
task, and a message id. The receiving channel resolves the target in its own session and delivers it through its own
receive and hold path (`send_or_hold`: held while the person writes there, as any message). The receiver sees
`from="stable:t3dx"`, and its reply `tell-assistant stable:t3dx "…"` goes back the same way. The message id makes a
repeat after a timeout a no-op.

The target is on this machine: the other channel's Assistants and task terminals here. A target on a machine linked to
the other channel is refused with the words to use instead (ask that channel's Assistant here to pass it on).

## Edge and failure cases

- **Insiders not installed:** Stable only; no badge; `<channel>:` targets and moves to it refused with "Insiders isn't
  installed here".
- **A port or address taken:** `--port` and `--https-port` as today; the channel keeps what was set.
- **A command run by its full path from the other channel's shell:** acts on its own channel (marker first, `apply`).
- **A project in two channels:** only the move writes the setting, and the rule lets at most one run it. A hand-made
  copy is refused where the setting doesn't name it.
- **Insiders broken:** Stable's schedule rolls it back; a broken Insiders can't stop Stable's runner or its code.

## Choices made for the developer

1. Stable is today's install, untouched; only Insiders gets new places (renaming both would move every person's data).
2. Insiders keeps everything under one folder with `SHEPHERDR_HOME`, not XDG folders of its own.
3. Insiders' address is port 8443 on the same tailnet name (the web app's paths are built for `/shepherdr`).
4. Insiders has no Herdr button and installs no hooks of its own; Stable's serve both.
5. Insiders runs on this machine only.
6. Each shows a neutral badge with its name when both are installed, none when one is; About says it always.
7. Cross-channel asks go through the other channel's own command, not a herdr-core link between the sessions (a link
   would make each see the other's tasks as another machine's), and only to targets on this machine.
8. Stable moves up on the developer's yes by default; On its own after 48 hours since the tag reached Insiders.
9. The end-to-end gate is fork/e2e's cheap setup on throwaway cores at the exact commit, plus Insiders itself running
   that tag without a rollback; no harness inside Insiders. The developer's yes doesn't waive it.
10. "Install each merge" is driven by main (a check every 10 minutes), no longer by merged events in the project's task
    list, and its runs and recovery use Stable's code.
11. A move waits for the project to be quiet (no working task, no turn running, no open question) and gives up after a
    set time without moving anything; it never forces.
12. The install schedules stay in a Stable project of their own (the install folder), when Shepherdr's own repo moves.
13. No channel installs or rolls back below the channel floor once Insiders exists.

## Where the code goes

- `mods/tasks/bin/shepherdr_task/channel.py` (the module), `test/test_channel.py`.
- `layout.py`: its old root from the channel. `guard.py`: every channel's session. `base.py`: the channel's own app
  home and session are its real ones.
- The `shepherdr-task` entry: `channel.apply()` before anything reads a path.
- `bin/shepherdr`: `use_channel()` once at its start (install folder, unit, commands, port, HTTPS port, record),
  `--channel` on install, update, doctor and uninstall, the marker written, the Stable-only steps skipped, the
  hand-over's floor check, and `channel move` (`shepherdr_task/channel_move.py`). Tests: `test/test_install.py`
  (Insiders beside Stable in a scratch root), `test/test_channel_move.py`.
- `commands.py` / `automations.py` / the scheduler: `runs_here` before each start. `machines.py`: `<channel>:` targets and
  `_tell-in`; no copies to other machines from Insiders.
- `service/channel.ts` (the table, `runsHere`, the badge's data in `/api/state`), its call in `actions.ts` `act()` and
  `spaces.ts` `newSpace`, `service/tailscale.ts` by port, `service/settings.ts`'s templates from the environment.
- `web/plugins/channel/`: the badge, the About rows, the project's Channel row, the "Runs on Insiders" notice.
- `fork/sync/channels.py` (the floor, the qualify rule), `state.Paths(channel=…)`, `watchdog` per channel,
  `fork/bin/stable-check`, `fork/bin/channels` (move wrapper, rehearse), `fork/bin/install-check --channel`; the
  upstream-sync skill's install part. Tests: `fork/tests/test_channels.py`, `fork/tests/test_install.py`.
