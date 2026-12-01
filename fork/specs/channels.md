# Stable and Insiders: two Shepherdrs side by side

Part of [#848](https://github.com/dmalis/shepherdr/issues/848). First in milestone "4 · Core rebuild".

**The developer's words (2026-12-01):** continuous development: every merge installed and used, while their other
projects' work runs on a version that doesn't change under them. "I prefer the VS Code idea, or however the industry
works: they have stable and other releases."

**Their direction, the same day:** Insiders runs Shepherdr's own repo and throwaway test projects (the cheap
end-to-end runs go there after each merge); Stable runs the developer's other projects. Insiders' install and rollback
are driven from Stable, so a broken Insiders can always be repaired by the healthy one, the way a compiler's next
version is built by the previous release. A from-scratch rewrite in another language may come one day: the channel
design doesn't depend on how a channel's install is built.

## Words

- **Channel:** one whole Shepherdr install on a machine, with a name: **Stable** or **Insiders**. VS Code's Stable and
  Insiders, Chrome's Stable and Canary, Firefox's Release and Nightly are channels in this sense.
- **Places:** everything one channel owns on the machine (below). Two channels share none of them.
- **The channel's project:** a project (a folder) belongs to exactly one channel. Its setting **Channel** says which.
- **Move:** taking a project from one channel to the other with its chats, tasks, schedules, open questions and
  settings.
- **Stable moves up:** Stable is installed at a version Insiders already ran healthily.

## What each channel owns

| Place | Stable | Insiders |
|---|---|---|
| Install folder (the code) | `~/.local/share/shepherdr` | `~/.local/share/shepherdr-insiders` |
| Shepherdr's own folders (config, data, state, cache) | `~/.config/shepherdr`, `~/.local/share/shepherdr`, `~/.local/state/shepherdr`, `~/.cache/shepherdr` (as today) | `~/.local/share/shepherdr-insiders/home/{config,data,state,cache}` (`SHEPHERDR_HOME`) |
| Settings, task store, artifacts, secrets, browsers, worktrees | in those folders (as today) | in those folders |
| herdr-core session | `shepherdr` | `shepherdr-insiders` |
| Herdr app home (open questions, attachments, first messages) | `~/.config/herdr-app` (as today) | `…/shepherdr-insiders/home/app` (`HERDR_APP_HOME`) |
| Role instructions (templates) | `~/.config/herdr-core/templates` (as today) | `…/shepherdr-insiders/home/templates` (`SHEPHERDR_TASK_TEMPLATES`) |
| Service port on 127.0.0.1 | 7788 | 7789 |
| Web address (tailnet HTTPS) | `https://<machine>/shepherdr` (port 443) | `https://<machine>:8443/shepherdr` |
| Service unit | `shepherdr.service` / `dev.shepherdr.service` | `shepherdr-insiders.service` / `dev.shepherdr.insiders.service` |
| Commands for its agents | `~/.local/bin/shepherdr-task`, `shepherdr-artifact`, … | `…/shepherdr-insiders/commands/shepherdr-task`, … (first on its agents' PATH) |
| Its CLI for the person | `shepherdr` | `shepherdr-insiders` (one link in `~/.local/bin`, as VS Code's `code-insiders`) |
| Source checkout it installs from | `~/development/projects/shepherdr` (FORK.md's install folder) | its own checkout, e.g. `~/development/projects/shepherdr-insiders` |
| Herdr window's "Open Shepherdr" button, the agents' question-card hooks | yes (as today) | none of its own: Stable's hooks serve both (they write to the agent's own app home) |
| Other machines | as today | none: Insiders runs on this machine only and never copies its commands to another |

**Stable is today's install, unchanged.** Nothing of it moves or is renamed: the existing data, session, port,
address and commands are Stable's. A machine with one install has one channel, Stable, and sees nothing new.

**Nothing written by one is read or changed by the other.** The one exception is the move, which is a command of its
own run by the install step (below), never by either running service.

### The one module: `shepherdr_task/channel.py`

One module owns "which channel this is and where its places are". It stands alone (no other shepherdr_task module), as
`layout.py` does, so the installer imports it from the source it installs.

- `NAMES`: `stable`, `insiders`. `DEFAULT`: `stable`.
- `current(env)`: this process's channel: `SHEPHERDR_CHANNEL`, else the install folder's `channel.json` beside this
  code, else Stable.
- `places(name, home)`: every place in the table, for one home (the real one, or an installer's `--root`).
- `env(name, home)`: the variables a channel's processes run with: `SHEPHERDR_CHANNEL`, and for Insiders
  `SHEPHERDR_HOME`, `SHEPHERDR_SESSION`, `HERDR_APP_HOME`, `SHEPHERDR_TASK_TEMPLATES`. Stable's is empty but its name:
  every reader keeps today's defaults.
- `apply(env)`: sets those variables when the process didn't get them, from the install folder's `channel.json`. The
  entry points call it first (shepherdr-task, the installer), so a command run by its full path acts on its own
  channel even from another channel's shell.
- `sessions()`: every channel's herdr-core session, for the guard (an agent can't take down any channel's core).
- `of_folder(folder, settings)`: the project's channel and its source (below).

Everything else asks it: the installer for the install folder, unit, port, web address and commands; the service
(`service/channel.ts`, the same table read from its environment) for the badge and the other channel's address;
shepherdr-task for the guard and the project check. No other file names `shepherdr-insiders`.

**The install folder says its channel.** The installer writes `channel.json` (`{"channel": "insiders"}`) into the
install folder it fills, like VS Code's `product.json` `quality`. Whatever builds a channel's install (this installer,
or a rewrite in another language one day) gives it the same places, the same `channel.json` and the same
variables; nothing else in the design depends on how it was built.

## The per-project setting: Channel

- **Key:** `repos[<folder>].channel` in each channel's own settings file: `"stable"` or `"insiders"`. Default Stable.
  A project's row shows its value with its source, as every task setting does: **Default** (nothing set: Stable),
  **This project** (set by a move, with when).
- **Who writes it:** only the move, in both channels' files: the channel the project left keeps a row that says where it
  went (the tombstone), the one it joined says it is here.
- **What it enforces** in a channel the project isn't on: no task is added or started there, no schedule of it runs
  (except one the move left behind on purpose, below), and its space in the app shows "Runs on Insiders" with that
  channel's address. The refusal names the other channel and its address; it never hides.
- **Shown:** Settings › Tasks on the project's page, the row "Channel", read only, with "Moved here on <date>" or
  "Default", and how to move it (ask the Assistant; the install step runs the move on the developer's yes).

## Insiders installs every merge; Stable moves up by its switch

**Insiders is installed from Stable.** The install step's schedules ("Install each merge", "Upstream sync" and
"Stable moves up") run in Stable, in a project that stays on Stable. An install of Insiders is the same pipeline as
today's (fork/specs/sync-pipeline.md: baseline, install, health, rollback, the install tags), aimed at the Insiders
channel: its source checkout, its install folder, its session's Assistants and scheduler, its service's port, its own
sync state (`~/.local/state/shepherdr-fork/sync-insiders/`). `shepherdr-task update-shepherdr --channel insiders` asks
the update of the Insiders CLI (`shepherdr-insiders update`) from Stable's runner. A broken Insiders is rolled back the
same way, from Stable, which is never touched by it.

**Stable moves up** to an install tag Insiders ran healthily. Its switch is a Shepherdr setting in Stable's settings
file, Everywhere: **Stable moves up** (`channels.stable_moves`):
- **On my yes** (`"yes"`, the default): the install step asks the developer once a tag qualifies, with what it brings.
- **On its own** (`"auto"`): after **Time on Insiders** (`channels.stable_after_hours`, default 48) with no rollback
  of Insiders since that tag, and the end-to-end run green on it.

A tag **qualifies** when: Insiders installed it and its health passed; Insiders hasn't rolled back since; it has been
Insiders' baseline at least the set time (On its own only); and the newest end-to-end run recorded for it passed (On
its own only: the developer's yes may waive it, and the question says so). `fork/sync/channels.py` holds this rule as
one pure function over the two sync states; the "Stable moves up" schedule's check (`fork/bin/stable-check`) calls it,
and the run installs the tag into Stable through Stable's own pipeline state, health and rollback, as today.

## Each channel rolls back on its own

Each channel has its own sync state, baseline and install tags record. A rollback (health failing, or `recover`) moves
only that channel's source checkout back to its baseline tag and installs it into that channel. Insiders rolling back
never touches Stable; Stable rolling back never touches Insiders.

## The app says which one you're in

- **Insiders** shows a badge in the list's top row, "Insiders", in the warning colour with a contrasting text, on the
  phone and the desktop, and its tab and installed app are named "Shepherdr Insiders". Its Settings › About says
  "Channel: Insiders" and links Stable's address.
- **Stable** shows nothing new on screen (VS Code Stable and Chrome Stable carry no label; the label marks the
  newer one), and Settings › About says "Channel: Stable", linking Insiders' address when Insiders is installed.
- Both are on the developer's devices through the tailnet: Stable at its address as today, Insiders on port 8443.

## Assistants on different channels ask each other

Today an Assistant asks another, on any machine, with `shepherdr-task tell-assistant <target> "…"`. A target on the
other channel is written `<channel>:<target>` (`insiders:sp3`, `stable:vm-demo/sp1`). shepherdr-task hands it to the
other channel's own `shepherdr-task tell-assistant`, which delivers it in its own session with its own code, the
sender named as `<this channel>:<terminal>`, so the reply comes back the same way. Each side writes only its own
records. Answers, holds and "not delivered" work as for a target on this channel.

## Moving a project keeps everything

`shepherdr channel move <folder> --to <channel>` (the installer's CLI, which knows both channels' places). Run by the
install step on the developer's yes, never by an agent in a task (the guard refuses it there).

1. **Checks first, nothing moved:** the folder is a project of the channel it leaves; both channels are installed and
   their services answer; no task of the project is working (one at work moves once it is idle: the move says which,
   and `--force` is never offered); no Assistant of it waits on the person's prompt.
2. **The records,** each copied into the joining channel, then checked, then marked moved in the leaving one:
   - the project's task list (its tasks, waits and schedules), all but the schedules named with `--leave-schedule`,
     which stay in the leaving channel;
   - its settings row (`repos[<folder>]`) and its spaces' own settings (`spaces[<id>]`);
   - its spaces (the session's shared spaces list), with their ids, names and folders, so everything that names a space
     by its id still finds it;
   - its open questions (the app home's asks of its agents);
   - its artifacts (the ones its tasks and spaces made).
3. **The agents:** each idle agent of the project (its Assistant, an open task's worker or reviewer) is ended in the
   leaving session and started again in the joining one on its own conversation, with the same labels, folder and
   command (carry_over.py's `move_one`, made to take both sessions). Its chat continues there: the conversation is
   the agent's own log, which both channels read.
4. **Then** `repos[<folder>].channel` names the joining channel in both files, and the leaving channel's copies stay as a
   backup (`moved-out/<time>/` in its data folder), never deleted by the move.
5. **Again is safe:** a move that stopped halfway runs again and finishes; what is already there is never replaced.

The first move, Shepherdr's own repo to Insiders, is rehearsed end to end on throwaway copies (`fork/bin/channels
rehearse`), then run by the install step on the developer's yes, with the steps in the pull request.

## Edge and failure cases

- **Insiders not installed:** Stable is the only channel; no badge, no Channel row value but Default; `<channel>:`
  targets and moves to it are refused with "Insiders isn't installed here".
- **A port or address taken:** the installer's `--port` and `--https-port` as today; the channel keeps what was set.
- **A shell or agent of one channel runs the other's command by its full path:** the command acts on its own channel
  (`apply` from its `channel.json`); its session guard refuses hc into a session that isn't its own.
- **Insiders' core started by someone else** (a person's shell before the service): its agents get the channel's
  variables from their launch line anyway (shepherdr-task's `channel.env`), never Stable's places.
- **A project on two channels at once** can't happen through Shepherdr: only the move writes the setting, and it marks
  the leaving copy moved before saying done. A hand-made copy is refused in the channel the setting doesn't name.
- **Rollback of the move:** the same command the other way (`--to stable`).

## Choices made for the developer

1. Stable is today's install, untouched; only Insiders gets new places. (Turned down: renaming both, which would move
   every person's data.)
2. Insiders keeps everything under one folder, `~/.local/share/shepherdr-insiders`, with `SHEPHERDR_HOME` for its data
   (every reader already honours it), not XDG folders named `shepherdr-insiders` (which would change every reader).
3. Insiders' web address is port 8443 on the same tailnet name, not a second path (the web app's paths are built
   for `/shepherdr`).
4. Insiders has no Herdr-window button and installs no hooks of its own; Stable's hooks serve both.
5. Insiders runs on this machine only, and never copies its commands to other machines.
6. The badge is on Insiders only; Stable says its channel in Settings › About.
7. Cross-channel asks go through the other channel's own command, not a herdr-core link between the sessions (a link
   would make each channel see and act on the other's tasks as another machine's).
8. Stable moves up on the developer's yes by default; On its own waits 48 hours with the end-to-end run green.
9. The install schedules stay on Stable, in a project of their own, when Shepherdr's own repo moves to Insiders.

## Where the code goes

- `mods/tasks/bin/shepherdr_task/channel.py`: the module above. Tests: `test/test_channel.py`.
- `bin/shepherdr`: one call at its start (`use_channel`) that sets the install folder, unit, commands, port and web
  address from the module, `--channel <name>` on install/update/doctor/uninstall, `channel.json` written, and the
  `channel move` command (`shepherdr_task/channel_move.py`). Tests: `test/test_install.py` (Insiders installed beside
  Stable in a scratch root, each with its own files), `test/test_channel_move.py`.
- `mods/tasks/bin/shepherdr-task` (the entry): `channel.apply()` before anything reads a path.
- `shepherdr_task/guard.py`: every channel's session is protected.
- `shepherdr_task/base.py`: the channel's own app home is its real one (`home_problem`).
- `shepherdr_task/machines.py`: `<channel>:` targets for tell-assistant; no copies to other machines from Insiders.
- `shepherdr_task/commands.py` / `automations.py`: the project check (`channel.of_folder`) before add, start and a
  schedule's run.
- `service/channel.ts`: the channel's name, label and the other's address, in the state the app reads; the templates'
  folder from the environment.
- `web/plugins/channel/`: the badge, the About rows and the project's Channel row.
- `fork/sync/channels.py`, `fork/bin/stable-check`, `fork/bin/channels`: the promotion rule, its schedule check, and the
  rehearsal; the sync state and install paths per channel (`state.Paths(channel=…)`, `install.Site`).
  Tests: `fork/tests/test_channels.py`.
