# Stable and Insiders: two Shepherdrs side by side

Part of [#848](https://github.com/dmalis/shepherdr/issues/848), a sub-issue of the core rebuild
([#850](https://github.com/dmalis/shepherdr/issues/850)). First in milestone "4 · Core rebuild".

**The developer's words (2026-12-01):** continuous development: every merge installed and used, while their other
projects' work runs on a version that doesn't change under them. "I prefer the VS Code idea, or however the industry
works: they have stable and other releases."

**Their direction, the same day, relayed by the space's Assistant:**
- Insiders runs Shepherdr's own repo and throwaway test projects; Stable runs the developer's other projects.
- **Insiders' install and rollback are driven from Stable**, so a broken Insiders can always be repaired by the healthy
  one, the way a compiler's next version is built by the previous release.
- A from-scratch rewrite in another language may come one day: nothing here depends on how a channel's install is
  built ("The contract").
- **As automatic as possible:** the developer is asked only what only they may answer. The first switch (this repo's
  project to Insiders) is the Assistant's once the rehearsal passes, announced; later ones wait for the developer's
  yes. Stable moves up only at the foundation checkpoint, after Insiders ran that tag healthily and the end-to-end
  run is green, announced first. Each such default is a switch ("Switches").

**The shape, after five design rounds (the Assistant's call):** as VS Code Insiders works. You open a project in the
other app; nothing is migrated live. A project changes channel only when it has no unfinished work, and starts fresh
in its new channel; its history stays readable in the old one. Stable's version changes only when the Assistant
installs a named tag. What that gave up is listed at the end.

## Words

- **Channel:** one whole Shepherdr install on a machine, with a name: **Stable** or **Insiders**, as VS Code's Stable
  and Insiders, Chrome's Stable and Canary.
- **Places:** everything one channel owns on the machine (the table). Two channels share none of them.
- **Project:** a git repo Shepherdr works in (a linked worktree counts as its main repo). It runs on exactly one
  channel.
- **Switch:** a project changes channel: the old one closes it, the new one starts it fresh.
- **Promote:** Stable is installed at a tag Insiders already ran.
- **Checkpoint:** a point in the core rebuild that fork/specs/rebuild.md names as safe for Stable (#850).
- **Stable's first version:** the first channel-aware install tag (the one "Install each merge" installs when this
  change merges). `ours-3.2.31-30` stays Stable's rollback floor.

## What each channel owns

| Place | Stable | Insiders |
|---|---|---|
| Install folder (the code) | `~/.local/share/shepherdr` | `~/.local/share/shepherdr-insiders` |
| Shepherdr's own folders (config, data, state, cache): settings, task store, artifacts, secrets, browsers, worktrees | the usual ones (as today) | `…/shepherdr-insiders/home/{config,data,state,cache}` (`SHEPHERDR_HOME`) |
| The old `~/.herdr` (moved from, healed, rolled back to) | as today | none, ever (`SHEPHERDR_NO_LEGACY=1`) |
| herdr-core session (its socket, its agents) | `shepherdr` | `shepherdr-insiders` |
| herdr-core's own config (its templates: the role instructions) | `~/.config/herdr-core` (as today) | `…/home/herdr-config/herdr-core` |
| Herdr app home (open questions, attachments) | `~/.config/herdr-app` (as today) | `…/home/app` (`HERDR_APP_HOME`) |
| Service port on 127.0.0.1 | 7788 | 7789 |
| Web address (tailnet HTTPS) | `https://<machine>/shepherdr` (443, as today) | `https://<machine>:8443/shepherdr` |
| Service unit | `shepherdr.service` / `dev.shepherdr.service` | `shepherdr-insiders.service` / `dev.shepherdr.insiders.service` |
| Commands for its agents | `~/.local/bin/shepherdr-task`, … | `…/shepherdr-insiders/commands/` (with its own `hc`) |
| The person's CLI | `shepherdr` | `shepherdr-insiders` (one link in `~/.local/bin`, as VS Code's `code-insiders`) |
| Source checkout it installs from | `~/development/projects/shepherdr` (FORK.md's install folder) | `~/development/projects/shepherdr-insiders` |
| Install pipeline state, watchdog | `~/.local/state/shepherdr-fork/sync/`, `fork-sync-watchdog` (as today) | `…/shepherdr-fork/sync-insiders/`, `fork-sync-watchdog-insiders` |
| Herdr window button, agents' hooks | yes (as today) | none of its own: Stable's hooks serve both (they write to `$HERDR_APP_HOME`, the agent's own) |
| The desktop helper (`shepherdr-desktop`) | as today | its own virtual display on Linux; off on macOS (one screen: it would take input from Stable's agents) |
| Other machines | as today | none: Insiders runs on the Linux dev machine only, and copies its commands nowhere |

**Where Insiders runs (the developer's choice):** only on the Linux dev machine. Every other machine, the Mac
included, stays on Stable until Stable moves up, and gets the new version only then, as today's install does. The
macOS rows above (the launchd agent, the desktop helper off on macOS) are there so the code is whole, not because
Insiders runs on a Mac now. Cross-machine and macOS behaviour are proven on throwaway setups (two throwaway cores
linked with `hc machine add --via`, macOS paths under bash with faked tools, AGENTS.md), and once on the real pair,
the Linux dev machine and the Mac, right before Stable moves up ("Promote").

**Stable is today's install, unchanged.** Nothing of it moves or is renamed. A machine with one install has one
channel, Stable, and sees nothing new.

**Nothing written by one is read or changed by the other,** except a project's channel (below) and a cross-channel
message (handed to the other channel's own receiver).

## The contract, and the one module

A channel is its places, the variables its processes run with, the commands on their PATH, and a file in its install
folder that says what it is. Whatever builds a channel's install (this installer, or a rewrite one day) gives it
those; nothing else depends on how it was built.

- **The marker:** `channel.json` in the install folder, written by the installer: name, label, session, port, HTTPS
  port, and the other channel's address when it is installed. Every reader takes these values from the marker; none
  works one out itself. An install into a scratch root (`--root`) writes a throwaway session and free ports into its
  marker, so a rehearsal never names a live session or port.
- **The variables:** `SHEPHERDR_CHANNEL`, `SHEPHERDR_SESSION` and `HC_SESSION` (the marker's session); for Insiders
  also `SHEPHERDR_HOME`, `HERDR_APP_HOME`, `SHEPHERDR_TASK_TEMPLATES` and `SHEPHERDR_NO_LEGACY=1`.
- **Its commands and its `hc`:** each channel's commands folder is first on its PATH, and the other channel's
  commands folder is never on it. Insiders' folder holds an `hc` wrapper that runs the real hc with Insiders' session
  and `XDG_CONFIG_HOME=<Insiders' herdr-config>`: herdr-core reads its templates in the **core** process, from the
  core's own `XDG_CONFIG_HOME` (tried on a throwaway core: a client's value changes nothing), so every Insiders core
  starts with Insiders' templates, and only hc sees that variable (git's, gh's and the agents' own config stay the
  account's). Stable's `hc` is the real one, with Stable's session.

**`shepherdr_task/channel.py` owns "which channel this is and where its places are".** It stands alone, as `layout.py`
does, so the installer imports it from the source it installs.
- `places(name, home)`, `env(name, home)`, `sessions()`: the table, the variables, every channel's session.
- `current()`: the install folder's marker first, then `SHEPHERDR_CHANNEL`, then Stable. A command run by its full
  path acts on its own channel from any shell.
- `apply()`: first in every entry point (shepherdr-task, the installer, the service's start line, the commands'
  wrappers). It sets its channel's variables, takes the other channel's commands folder off PATH and puts its own
  first, so its `hc` is its own channel's. When the caller is a terminal of the other channel's session, it drops that
  terminal (`HC_TERMINAL_ID`, `HC_TERMINAL_SOCKET`, …) and keeps who called as
  `SHEPHERDR_CALLER_TERMINAL=<channel>:<id>`, which the one "is this the person" check
  (`feedback_page.in_agent_terminal`) counts as an agent: a worker can't approve a person-only action by calling the
  other channel's command.
- `wrap(argv)`: `env <variables> <argv>` for a command a core runs on this machine; mirrored by `service/channel.ts`.
  The service's local `machine.exec` calls (`service/model.ts` `exec`, `core/tasklists.js`'s readers) use it, so a
  core started from a plain shell still reads its own channel's store.

**The boundary holds at each way in,** and `test/test_repo.py` rules keep it: no file but `channel.py` and the
installer names `shepherdr-insiders` or 7789; every file that names `.layout-rollback` or `.config/herdr-app` also
honours `SHEPHERDR_NO_LEGACY` or `HERDR_APP_HOME`.
- **The old `~/.herdr`:** with `SHEPHERDR_NO_LEGACY=1`, `layout.py`, `core/paths.js` (its shell and Python blocks),
  `shepherdr-browser` and `shepherdr-desktop` use only the channel's own folders: no move from it, no heal, no rollback
  marker read.
- **Templates:** `core/paths.js`'s `templatesDir` and `TEMPLATES_SH` take `SHEPHERDR_TASK_TEMPLATES` first (for
  Insiders, its herdr-config's templates), so the service's one-off templates (`spaces.ts` `execTemplate`), the
  restart script and shepherdr-task use the folder its core reads.
- **The installer** for Insiders writes a fresh layout (`LAYOUT` at today's number, its folders made) and skips every
  step that reads the account's old places: the move from `~/.herdr`, the instructions and repo-settings
  carry-overs, the 3.1 session carry-over, the herdr- rename, hooks, the Herdr button, the copy to other machines.
  `doctor` checks a channel's own layout without asking for links to `~/.herdr`.
- **The core:** before it writes anything, Insiders' install checks the two sessions get two cores: herdr-core's
  config pins no one socket for every session (`base.pinned_socket`), and Insiders' `hc` answers with another core
  id than Stable's. Insiders' service checks again after each reconnect that its core reads Insiders' templates (a
  marker template in `hc templates`); when not, it starts no Assistant and says so, with `shepherdr-insiders doctor`.
- **The person's shell profile:** agents start through the person's interactive shell (`launch.in_shell`:
  `$SHELL -ic`, `-lic` on a Mac), whose rc file may put `~/.local/bin` (Stable's commands) first again. So the line the
  shell runs after its rc file starts by setting the channel's variables again and its commands folder first on PATH
  (`channel.shell_prefix()`), and the shell lookups (`settings.shell_which`, `machines.py`'s `command -v
  shepherdr-task`) use the same prefix: an agent's `shepherdr-task` and `hc` are its own channel's whatever the rc
  file says.
- **The task store:** one rule says where it is: `SHEPHERDR_TASK_STORE` when set, else the channel's data folder's
  `tasks` (`layout.py`, mirrored by `core/paths.js`'s `pathsFrom`), and the service's task-list watch
  (`service/model.ts`, today `where().tasks`, which ignores `SHEPHERDR_TASK_STORE`) uses it, so the service and
  shepherdr-task always read the same store. A test runs both under each combination of the two variables.
- **The scheduler:** `scheduler.ensure_scheduler` starts the channel's own entry (its install folder's
  `shepherdr-task`, from the marker, through `wrap`), never the caller's `sys.executable` entry or a `shepherdr-task`
  found on PATH, and a scheduler that runs another channel's entry is restarted as its own.
- **The service's helpers:** every helper the service runs (shepherdr-task, shepherdr-artifact, …, in its first
  background tick too) is its own install's, by the path the marker gives (`service/channel.ts` `helper(name)`), run
  through `wrap`: never a bare name, never `~/.local/bin/<helper>` written out (today `service/feedback-machines.ts`
  `RUN`). A `test/test_repo.py` rule fails on a `.local/bin/shepherdr-` path in `service/`.
- **No herdr- rename in Insiders:** `rename.ensure()` (run by shepherdr-task's entry and by each scheduler round)
  does nothing under `SHEPHERDR_NO_LEGACY`, so Insiders never touches an old helper bridge a Stable agent still uses.
- **The guard** (`guard.py`) protects every channel's session (`channel.sessions()`).

## A project's channel

**One record, in the repo itself:** `git config --local shepherdr.channel insiders`, beside the repo's id
(`shepherdr.id`, SHEP-141) in its `.git/config`. Both channels read it; it is shared by the repo's worktrees and moves
with the folder, so a renamed or moved repo keeps its channel. No value is Stable. Only a switch writes it. A folder
outside git runs on Stable.

**The rule** (`channel.runs_here(folder)`): a channel takes new work for a project only when the record names it
and no switch is pending (`shepherdr.switch`, below); the switch's own steps are the only work that passes then.
- **Asked at:** shepherdr-task `add`, `start`, `resume`, a schedule firing, a message received (`_receive`); the
  service's `act()` (every send and Assistant start goes through it) and `newSpace`; and `launch_gate.start()`, which
  every agent process start goes through (test_repo's OneLaunchGate), so reboot recovery is covered too.
- **Refused in words** with where it runs: "This project runs on Shepherdr Insiders: open it there" and its address.

**Branches stay apart:** both channels make task branches in the same repo, and Insiders' task 1 may get the name
Stable's task 1 had. So a new task's branch name is checked against the repo's existing refs whatever the branch
pattern (with a task number or key too), and one taken gets the next free suffix, as a name without a number already
does: a task never starts from another task's old commits.

**Shown as a setting:** Settings › Tasks on the project's page has the row **Channel**: "Stable" (**Default**) or
"Insiders" (**Switched on <date>**), and a button **Open in Insiders…** (or Stable) that runs the switch: pressing it
is the person's yes. When the switch is refused, the row says why.

## Switching a project: drain, then switch

`<CLI> channel switch <folder> --to <channel>`. The person's button runs it; an Assistant may run it when "Switches"
allow. Refused in a task's terminal (the guard).

1. **Checks, nothing changed:** both channels installed at or above Stable's first version and answering; the folder
   is a git repo this channel runs; **the project is drained:** none of its tasks is unfinished (working, queued, waiting
   to start, in review, waiting on an Accept or a question) and none of its schedules is on. The refusal names each
   one; the person or the Assistant finishes or closes them, and turns the schedules off. Nothing waits on its own.
2. **Pending:** the switch is recorded in the repo before anything closes: `git config --local shepherdr.switch
   <id> <from> <to>`. While it is there, **neither** channel takes new work for the project (the rule below), so no
   send can reach the old Assistant once the switch began. Then the drain check runs again, and the project's
   Assistants must be idle with no send in flight (the service counts a send as in flight until its turn ends): if
   not, the pending record is taken out, nothing else has changed, and the words say what was still busy.
3. **Close here:** each of the project's spaces ends its Assistant, says one line in its chat ("This project moved to
   Shepherdr Insiders on <date>: <its address>"), and becomes read-only (its chat and tasks readable, nothing to send).
4. **Record:** `shepherdr.channel` is set to the new channel.
5. **Open there:** the new channel's own CLI makes a fresh space for the folder, named by the switch's id (a space
   with that id already there is the one, never a second); its Assistant's first message is one line: "This project
   came from Shepherdr Stable on <date>; its history is there: <address>".
6. **Done:** the pending record is taken out. From here only the new channel takes its work.

**Run again after a crash,** from either channel's CLI: a pending record is resumed before any ownership check,
from the step it reached (each step looks at what is done, so nothing happens twice). `--cancel` before step 4 reopens
the old spaces and takes the record out; from step 4 on, the switch only goes forward.

**What it starts with there:** a fresh space, task list and chat. Its settings are the new channel's (Everywhere and
the project's row there); the switch's words list the project's own settings in the old channel, so the person or the
Assistant sets what they want again. Secrets belong to a channel and are not copied.

**Back:** the same command with `--to stable`; the Stable space that was closed stays read-only, and a fresh one starts.

## Insiders installs every merge, from Stable

- **The runner is Stable.** The install schedules ("Install each merge", "Upstream sync") run in a Stable project of
  their own: a clone of the fork on `main` (`~/development/projects/shepherdr-pipeline`), which the pipeline's
  preflight accepts and which never moves.
- **Merges are found by polling,** not by a task merging in this space (once this repo runs on Insiders, its merges
  land in Insiders' task store, which Stable never reads): "Install each merge" in the pipeline project runs every
  10 minutes with a check (`fork/bin/install-check --channel insiders`: exit 0 while `origin/main`'s tip isn't
  Insiders' installed or quarantined commit), and settles the candidate with today's pending-merge handling
  (`merged.settle`).
- **One step moves merges to Insiders:** "Install each merge" installs into Stable only while Stable runs code that
  isn't channel-aware. The first time it installs a channel-aware commit into Stable, it writes the cutover into
  Stable's pipeline state (`{"cutover": {"tag", "sha", "at"}}`), once; from then on routing reads that record, never
  the install folder, so a rollback of Stable below its first version can't send merges to Stable again. Every merge
  goes to Insiders, and Stable never installs on its own again: its version changes only by "Promote" or a rollback, both
  the Assistant's, each named by tag.
- **Each install** is today's pipeline (fork/specs/sync-pipeline.md: baseline, install of main's tip, health,
  rollback, install tags) with Insiders' checkout, install folder, port, session, state and watchdog
  (`fork/bin/install-check --channel insiders`, `state.Paths(channel=…)`). The pipeline checks the run's permission as
  today (`install.may_ask`), then asks for the install through the existing authorized runner
  (`shepherdr-task update-shepherdr <run> --channel insiders --source <checkout>`, self_update.py: its own process
  session, the guard taken off its PATH, the outcome kept on the run and the schedule in Stable's store), which runs
  `python3 <Insiders' checkout>/bin/shepherdr install --channel insiders --source <checkout>`; a target other than
  Insiders' install folder is refused there. The guard's exit 77 never meets it, and no new hole is opened.
- **The first install** has no baseline: `fork/bin/channels bootstrap` pins `origin/main`'s tip, installs it through
  the same runner, and records Insiders' first baseline (`installed.json` in `sync-insiders/`) only after health
  passes. Run again, it retries a partial install of the same pinned commit; until it has passed, the pipeline takes
  no Insiders candidate. It needs nothing of
  Insiders running, nor its CLI or install record: rollback's and recovery's checks for Insiders read Stable's
  pipeline records and the target's checkout, never the failed install's.
- **Then the end-to-end run:** fork/e2e's cheap setup on throwaway cores at the installed commit, its result kept in
  Insiders' pipeline state by commit (`pass`, `fail`, `not run`).
- **Insiders rolls back alone:** a failed health or `recover` moves only Insiders. Stable is never touched.
- **Forward repair:** when Insiders is `broken` (its candidate raised the layout, failed health, and the rollback was
  refused), its pipeline still takes a newer candidate: main's tip that descends from the broken commit, installed with
  the same steps and health. A pass ends `broken`; Stable's pipeline phase is never involved.

## Rolling back by install tag

Each channel keeps its own list of install tags that passed its health. `fork/bin/channels tags --channel <c>` lists
them; `fork/bin/channels rollback --channel <c> --to <tag>` installs one into that channel with today's rollback steps.
The Assistant runs it, from Stable. Its checks:
- the tag passed health on that channel before;
- **the tag's code accepts the channel's data:** `layout` refuses a newer layout ("update Shepherdr"), and the
  rollback stops with nothing moved. Insiders is then repaired forward: a fix merges and installs (forward repair);
- Insiders: at or above Stable's first version. Stable: at or above `ours-3.2.31-30`, and below its first version only
  while no project runs on Insiders and Insiders is stopped (that older code doesn't read a project's channel).

## Promote: Stable moves up

`fork/bin/channels promote --to <tag>`, run by the Assistant. There is no scheduler. It installs the tag into Stable
with today's pipeline, Stable's own health and rollback, only when (`fork/sync/channels.py`, one function returning
why not):
- the tag's commit descends from Stable's installed commit;
- Insiders installed it, its health passed, and it was Insiders' install for `channels.stable_after_hours` (48) with
  no rollback away from it;
- the end-to-end run at its commit says `pass`;
- for the first promote past Stable's first version, and for any tag that changes cross-machine or macOS code: the
  real-pair check passed at that tag, once, right before the promote (`fork/bin/channels pair-check --tag <tag>`: the
  tag installed with `--root <scratch>` on the Mac, a throwaway service there linked to one on the Linux dev machine,
  a cross-machine send, a task on the other machine, its desktop and browser helpers; nothing live touched on either).

**When:** `channels.stable_moves`:
- **At checkpoints** (default): the Assistant promotes when a checkpoint is reached: fork/specs/rebuild.md lists each
  checkpoint and its issues, and the checkpoint is reached when they are all closed; the Assistant promotes to the
  newest qualifying tag that contains them. It announces it first (which tag, what it brings), then runs it when no
  Stable task is working. Until rebuild.md names a checkpoint, Stable moves up only on the developer's yes.
- **On my yes:** the Assistant asks the developer, naming the tag; a yes promotes that tag.

## The app says which one you're in

- **When both are installed**, each shows its name, "Stable" or "Insiders", as a neutral chip (it names the install,
  it isn't a state: no status colour), at the top of whatever is on screen: the list's top row, and the chat's or
  task's header when the list is hidden (the phone, a collapsed sidebar). Insiders' tab and installed app are named
  "Shepherdr Insiders". One install only: no chip.
- Settings › About: "Channel: Stable" or "Insiders", and the other one's address when it is installed.
- A space whose project switched away shows its history read-only, with "This project runs on Insiders" and a link,
  in place of its chat box.
- **Sharing:** each service shares `/shepherdr` on its own HTTPS port; `service/tailscale.ts` looks up, shares and
  removes only its own port's handler.

## Assistants on different channels ask each other

`shepherdr-task tell-assistant <channel>:<target> "…"` (`insiders:sp3`, `stable:t3dx`) runs the other channel's own
`shepherdr-task _receive`, the receiver held_there.py already runs across machines, with its contract unchanged:
"sent", "held" and why, "no agent", or "not known whether it reached"; nothing resends by itself. The message carries
`from="stable:t3dx"`, and the reply goes back the same way. Targets are on this machine.

## Switches

In Stable's settings file, Everywhere, each shown with its source:

| Switch | Key | Default | Other values |
|---|---|---|---|
| Stable moves up | `channels.stable_moves` | At checkpoints | On my yes |
| Time on Insiders before a promote | `channels.stable_after_hours` | 48 | any number of hours |
| First switch | `channels.first_switch` | The Assistant, after the rehearsal | On my yes |
| Later switches | `channels.switches` | On my yes | The Assistant |

## The switch-over

The pull request carries these as exact commands:
1. This change merges; "Install each merge" installs it into the live install, which becomes Stable's first version.
   From then on every merge waits for Insiders.
2. The Assistant adds the pipeline project (`shepherdr-pipeline`) in Stable and adds the install schedules there from
   their definitions; the person gives them permission to update Shepherdr (a person-only prompt). The ones in this
   repo's project are turned off.
3. Insiders' checkout is cloned; `fork/bin/channels bootstrap` installs Insiders from Stable, health passes.
4. The rehearsal (below) passes on throwaway copies.
5. The Assistant switches this repo's project to Insiders once it is drained, and announces it.

## Proof: the rehearsal

`fork/bin/channels rehearse` runs on scratch roots and throwaway sessions only; each line passes or says "not run":
1. Two channels side by side: Stable's first version and an Insiders candidate installed into scratch roots
   (Insiders from Stable by `update_channel`), each service started from its marker, answering on its own port,
   each core distinct and reading its own templates; Stable's old `~/.herdr` and its rollback marker present, and
   Insiders' browser and desktop helpers writing only under Insiders' home.
2. Each channel's commands run from the other's agent shell act on their own channel and core only; a worker's call
   can't approve a person-only action; a core started from a plain shell still reads its own store. With a shell rc
   file that puts `~/.local/bin` first, an Insiders agent's `shepherdr-task`, `hc` and `command -v shepherdr-task`
   are Insiders'; Insiders' scheduler runs Insiders' entry (also when it was first started from Stable's); with
   `SHEPHERDR_TASK_STORE` set, the service's task list and shepherdr-task show the same store.
3. Insiders' first install by `bootstrap`, killed midway and run again; then a merge to the scratch main, found by
   the poll, reaches only Insiders through the authorized runner from a task's terminal; Stable unchanged. Stable
   rolled back below its first version: the next merge still goes to Insiders. A candidate that raises the layout and
   fails health leaves Insiders `broken`; the next merge repairs it forward.
4. Promote: refused for a tag with a failed or missing e2e, too few hours, a rollback, or a commit that doesn't descend
   from Stable's; done for one that qualifies.
5. A switch: refused while a task is open or a schedule is on, naming them; once drained, done: the old chat read-only
   with its line, the new space fresh with its line, Stable refuses new work for the project (also after the folder
   is renamed), Insiders takes it; a send during the switch is refused with words; killed after each step and run
   again from either channel, it finishes with one new space; Insiders' first task gets a branch name of its own
   beside a closed Stable task's branch. Insiders' service, first tick included, runs only Insiders' helpers, and an
   old helper bridge of a Stable agent survives Insiders' commands and scheduler rounds.
6. Each channel rolled back by tag alone; a newer layout refused; Insiders rolled back with its own shepherdr-task
   broken; Stable below its first version refused while a project runs on Insiders.
7. A cross-channel ask sent and replied to.
8. Cross-machine and macOS, on throwaway setups: two throwaway cores linked as two machines, a Stable task sent to the
   other machine while Insiders runs beside it; macOS paths (launchd agent, `-lic` shell, desktop helper off) under
   bash with faked tools. The real pair is checked once right before Stable moves up, not here.

## Choices made for the developer

1. Stable is today's install, untouched; only Insiders gets new places.
2. Insiders keeps everything under one folder with `SHEPHERDR_HOME`.
3. Insiders' address is port 8443 on the same tailnet name.
4. Insiders has no Herdr button and installs no hooks of its own; Stable's serve both.
5. Insiders runs on the Linux dev machine only (the developer's choice); the Mac stays on Stable until Stable moves
   up. Insiders' desktop helper is off on macOS, for when it ever runs there.
6. A neutral chip with each channel's name when both are installed; none when one is.
7. Cross-channel asks reuse the cross-machine receiver, to targets on this machine only.
8. A project's channel is one line in its repo's `.git/config`, beside its id.
9. A switch needs a drained project and starts fresh; history stays readable in the old channel (the Assistant's
   call, as VS Code Insiders).
10. Stable never installs on its own after its first version; the Assistant promotes or rolls it back by tag.
11. The e2e gate is fork/e2e's cheap setup on throwaway cores at the exact commit, plus 48 hours of Insiders running
    that tag; no harness inside Insiders.
12. A rollback never moves data back: a newer layout is refused and Insiders is fixed forward.
13. Insiders' core gets its own config folder through its own `hc`, not `XDG_CONFIG_HOME` for all of Insiders.

## What simplifying gave up

- **A switch moves nothing:** chats, tasks, open questions, schedules and settings stay in the old channel (chats and
  tasks readable there). The brief asked for a move that keeps them; the developer's history is one link away instead.
- **A busy project can't switch:** its work is finished or closed first; nothing waits on its own.
- **Not every merge is tried alone:** Insiders installs main's tip, as today, so two quick merges install together.
- **Promotion isn't automatic at a quiet hour:** the Assistant runs it, announced.
- **No rollback across a layout change:** Insiders is fixed forward.

## Where the code goes

- `mods/tasks/bin/shepherdr_task/channel.py` (places, variables, the marker, PATH and `hc`, `wrap`, the project's
  channel and its rule), `test/test_channel.py`.
- `layout.py` (a fresh channel layout, `SHEPHERDR_NO_LEGACY`, the task store rule), `launch.in_shell`,
  `settings.shell_which`, `scheduler.py`, `core/paths.js` (its blocks, the task store rule, `templatesDir`,
  `TEMPLATES_SH`), `bin/shepherdr-browser`, `bin/shepherdr-desktop`, `agents.py` (the app home from
  `HERDR_APP_HOME`), `guard.py`, `base.py`, `feedback_page.in_agent_terminal`.
- The `shepherdr-task` entry: `channel.apply()` first; `launch_gate.py`, `commands.py`, `automations.py`,
  `held_there.py`: the rule. `machines.py`: `<channel>:` targets.
- `bin/shepherdr`: `use_channel()`, `--channel` on install, update, doctor and uninstall, the marker, the `hc`
  wrapper, the Stable-only steps skipped, the core check, and `channel switch` (`shepherdr_task/channel_switch.py`).
  Tests: `test/test_install.py`, `test/test_channel_switch.py`.
- `service/channel.ts` (the marker, `wrap`, the rule), its calls in `actions.ts` `act()`, `spaces.ts` `newSpace` and
  `model.ts` `exec`; `service/tailscale.ts` by port; `test/throwaway.py` starts a scratch root's service from its
  marker.
- `web/plugins/channel/`: the chip, the About rows, the Channel row and its button, the read-only notice.
- `fork/sync/channels.py` (the floors, the promote rule, `update_channel`), `state.Paths(channel=…)`, the watchdog per
  channel, `fork/bin/channels` (bootstrap, tags, rollback, promote, pair-check, rehearse), `self_update.py` (`--channel insiders`), `fork/bin/install-check --channel`; the
  upstream-sync skill's install part. Tests: `fork/tests/test_channels.py`, `fork/tests/test_install.py`.
