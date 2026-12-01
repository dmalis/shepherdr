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
  built.
- **As automatic as possible:** the developer is asked only what only they may answer. The first switch (this repo's
  project to Insiders) is the Assistant's once the rehearsal passes, announced; later ones wait for the developer's
  yes. Stable moves up only at the foundation checkpoint, after Insiders ran that tag healthily and the end-to-end
  run is green, announced first. Each such default is a switch ("Switches").
- **Insiders runs only on the Linux dev machine.** The Mac stays on Stable until Stable moves up.
- **The developer can't sign in again:** both channels use the account's one set of sign-ins.

**The shape (the Assistant's calls, after seven design rounds):**
- **Isolated by the OS, not by the code.** Earlier designs taught every path in Shepherdr about a second install, and
  each review found another path that assumed it was the only one (the home's helper folder, the app home, the task
  store, browser sessions, worktree roots, the inherited environment). So Insiders runs as an ordinary Shepherdr
  inside its own **view** of the home: a mount namespace (bubblewrap) in which Insiders' own folders sit at the very
  paths Shepherdr assumes are its own, while the account's sign-ins and everything else stay the real, shared ones,
  as devcontainers mount credentials. Inside the view Insiders is an unmodified Shepherdr with default names.
- **Drain, then switch,** as VS Code Insiders: a project changes channel only with no unfinished work, and starts
  fresh in the new channel; its history stays readable in the old one.
- **Stable's version changes only when the Assistant installs a named tag.**

## Words

- **Channel:** one whole Shepherdr install on a machine, with a name: **Stable** or **Insiders**, as VS Code's Stable
  and Insiders, Chrome's Stable and Canary.
- **The view:** the mount namespace Insiders runs in: the real home, with Insiders' own folders over Shepherdr's and
  herdr's places. A view is defined by its folders, not by one process: every process started with the same view
  sees the same files and sockets.
- **Project:** a git repo Shepherdr works in. It runs on exactly one channel.
- **Switch:** a project changes channel: the old one closes it, the new one starts it fresh.
- **Promote:** Stable is installed at a tag Insiders already ran.
- **Checkpoint:** a point in the core rebuild that fork/specs/rebuild.md names as safe for Stable (#850).
- **Stable's first version:** the first channel-aware install tag (the one "Install each merge" installs when this
  change merges).

## The view

**Stable is today's install, unchanged:** it runs outside any view, at its usual places. A machine with one install
has one channel, Stable, and sees nothing new.

**Insiders' own** (each a folder in `~/.local/share/shepherdr-insiders/view/`, mounted inside the view over the path
on the left):

| Path inside the view | What it holds there |
|---|---|
| `~/.local/share/shepherdr`, `~/.local/state/shepherdr`, `~/.config/shepherdr`, `~/.cache/shepherdr` | Insiders' install, data, task store, settings, artifacts, secrets, state |
| `~/.local/state/herdr-core`, `~/.config/herdr-core` | its herdr-core's state, config, templates, machine links (none) |
| `~/.config/herdr-app`, `~/.config/herdr`, `~/.local/share/herdr`, `~/.local/state/herdr`, `~/.herdr` | its Herdr app home (questions, attachments) and the old folders (empty: nothing to move, heal or roll back to) |
| `~/.agent-browser` | its browsers and their sessions |
| `~/.config/systemd/user` | a unit folder of its own, so the installer inside writes nothing the real user manager reads |
| `/run/user/<uid>` | its runtime folder: its core's socket, agent-browser's sockets; no systemd user bus (below) |
| `/tmp` | its own |
| `~/.local/bin` | an overlay: the real folder below (claude, codex, hc and the rest), Insiders' writes above, never in the real one |

**Shared, the real ones:** everything else: the account's sign-ins and agent config (`~/.claude`, `~/.claude.json`,
`~/.codex`, gh's config, `~/.gitconfig`, `~/.ssh`), the agents' own installs (`~/.local/share/claude`, npm's), the
projects' folders. One sign-in refresh is seen by both. `HOME` is the same: nothing runs with a changed home
(AGENTS.md's hazard), and Claude's and Codex's own files are where they always are.

**Tried here on a throwaway** (bubblewrap 0.11.1, unprivileged user namespaces on): a herdr-core started inside a view
runs without the systemd user manager ("the core ends with whatever started it") and so starts no unit outside; a
second process with the same view reaches it, and the account's own core is a different one; the `~/.local/bin`
overlay shows `claude` and keeps Insiders' writes out of the real folder; Shepherdr's Claude hooks name
`~/.local/share/shepherdr/hooks/…`, which each view resolves to its own install.

**Places outside the view's mounts that Insiders uses, at real paths both see:** its install's source checkout
(`~/development/projects/shepherdr-insiders`), its worktree root (`tasks.worktree_root` =
`~/.local/share/shepherdr-insiders/worktrees`, set by setup, so a git repo's worktree list and Claude's project folders
never hold two folders at one path), and the pair token (below).

**`shepherdr_task/channel.py` owns "which channel this is and where its places are":** the table above (the one list
of mounts), the marker, `current()` (the install folder's `channel.json`, then `SHEPHERDR_CHANNEL`, then Stable), and
the project's channel and its rule. It stands alone, as `layout.py` does.

**`shepherdr-insiders`, Stable's launcher** (`bin/shepherdr-insiders`, part of Stable's install, linked in the real
`~/.local/bin`): it builds the view from `channel.py`'s table and runs a command in it, from a clean environment (only
`HOME`, `USER`, `LANG`, `TERM`, `SHELL` and a default `PATH`; the caller's `HC_*` and Shepherdr variables never cross).
When the caller is an agent's terminal, it passes `SHEPHERDR_CALLER_TERMINAL=stable:<id>`, which the "is this the
person" check (`feedback_page.in_agent_terminal`) counts as an agent.
- `shepherdr-insiders` alone: a shell in Insiders' view (how the developer works in Insiders from a terminal).
- `shepherdr-insiders run <command…>`: one command in the view (`shepherdr-insiders run shepherdr doctor`).
- `shepherdr-insiders setup`: makes the view's folders and Insiders' two user units, outside the view:
  - `shepherdr-insiders-core.service`: its herdr-core in the view, as herdr-core runs its own (`hc server start` as a
    oneshot that stays, `hc server stop` to stop), so a service restart or an update keeps its agents running;
  - `shepherdr-insiders.service`: Insiders' Shepherdr service in the view, after the core unit.
- Stable's guard refuses `shepherdr-insiders setup` and any install, update or unit change through it in a task's
  terminal, as it refuses `shepherdr update` (guard.py), except through the authorized runner (below).

**What the installer does differently inside (`install --channel insiders`):** it writes the marker (`channel.json`:
name, label, the other channel's address), takes port 7789 and tailnet HTTPS port 8443 (the existing `--port` and
`--https-port`), and skips: the service unit and its start (the units above do that), the agents' hooks and every
write into the shared agent config (the hook lines Stable's installer wrote already name each view's own install), the
Herdr button, and the copy to other machines.

**No other machines, ever.** Insiders' herdr-core config (its own) links no machine. Inside the view, shepherdr-task
and the service refuse to add one and never run `--on` (`machines.py`, one check on `current()`), so Insiders' scheduler
can never reach another machine's spaces, even with the shared `~/.ssh`. A Mac that links this machine reaches
Stable's core, which is the only one its link can see.

**What the view takes away, and its stand-ins:** no systemd user bus inside, so workers get no per-worker scope or
memory cap (they still start at low priority), and no desktop notifications from inside. On the Linux dev machine
Insiders' desktop helper uses its own virtual display (its default there).

**Docker is the fallback** if bubblewrap ever can't do something Insiders needs: the same mounts as a container. Not
built now.

## A project's channel

**One record, in the repo itself:** `git config --local shepherdr.channel insiders`, beside the repo's id
(`shepherdr.id`, SHEP-141). Projects' folders are shared, so both channels read the same `.git/config`; it moves with
the folder, so a renamed or moved repo keeps its channel. No value is Stable. Only a switch writes it.

**The rule** (`channel.runs_here(folder)`): a channel takes new work for a project only when the record names it and
no switch is pending; a pending switch's own steps are the only work that passes then.
- **Asked at:** shepherdr-task `add`, `start`, `resume`, a schedule firing, a message received (`_receive`); the
  service's `act()`, `newSpace`, held-message delivery (a held send is delivered by a timer, after a restart too) and
  terminal input; and `launch_gate.start()`, which every agent process start goes through (test_repo's
  OneLaunchGate).
- **Refused in words** with where it runs: "This project runs on Shepherdr Insiders: open it there" and its address.

**Branches stay apart:** both channels make task branches in the same repo, so a new task's branch name is checked
against the repo's existing refs whatever the pattern (`{n}` and `{key}` too), and a taken one gets the next free
suffix.

**Shown as a setting:** Settings › Tasks on the project's page has the row **Channel**: "Stable" (**Default**) or
"Insiders" (**Switched on <date>**), and a button **Open in Insiders…** (or Stable) that runs the switch: pressing it
is the person's yes. When the switch is refused, the row says why.

## Switching a project: drain, then switch

`shepherdr channel switch <folder> --to <channel>`, run on Stable's side (it reaches Insiders through
`shepherdr-insiders run`). The person's button runs it; an Assistant may run it when "Switches" allow. Refused in a
task's terminal (the guard). Switch, resume and cancel hold one lock, in the repo's git common folder.

1. **Checks, nothing changed:** both channels installed and answering; the folder is a repo the leaving channel runs;
   **the project is drained:** none of its tasks is unfinished (working, queued, waiting to start, in review, waiting
   on an Accept or a question) and none of its schedules is on. The refusal names each one. Nothing waits on its own.
2. **Pending:** one record in the repo, `git config --local shepherdr.switch "<id> <from> <to> <step>"`. While it is
   there neither channel takes new work for the project. Then the drain check runs again, and the project's
   Assistants must be idle with no send in flight or held (the service counts a send until its turn ends, and the held
   ones it keeps on disk): if not, the record is taken out, nothing else has changed, and the words say what was busy.
3. **Close there:** each of the project's spaces in the leaving channel ends its Assistant, says one line in its chat
   ("This project moved to Shepherdr Insiders on <date>: <its address>"), and is closed: read-only, out of the list
   of open spaces, never reused by a later space for the folder. Its task list is set aside by the store
   (`store.close_project`: kept as `closed/<switch id>.json`, readable from the closed space), so a later start of the
   project there begins a fresh list.
4. **Record:** `shepherdr.channel` is set to the new channel.
5. **Open there:** the joining channel makes a fresh space for the folder, keyed by the switch's id (one with that id
   already there is the one, never a second); its Assistant's first message is one line: "This project came from
   Shepherdr Stable on <date>; its history is there: <address>".
6. **Done:** the pending record is taken out. From here only the joining channel takes its work.

**Run again after a crash:** a pending record is resumed, under the lock, before any ownership check, from the step it
names. `--cancel` before step 4 reopens the closed spaces and their lists and takes the record out; from step 4 on the
switch only goes forward.

**What it starts with there:** a fresh space, task list and chat, and the joining channel's settings; the switch's
words list the project's own settings on the old channel, to set again if wanted. Secrets belong to a channel and are
not copied.

**Back:** the same command with `--to stable`: Insiders closes its spaces the same way, and Stable opens a fresh one
(the space closed at the first switch stays closed and readable).

## Assistants on different channels ask each other

`shepherdr-task tell-assistant <channel>:<target> "…"` (`insiders:sp3`, `stable:t3dx`). Neither channel can see the
other's core, so the message goes to the other service on 127.0.0.1 (`POST /api/channel/tell`), with the **pair
token**: a file `~/.local/share/shepherdr-insiders/pair-token` that setup writes, at a real path both see, accepted
by each service for this one call only. The receiving service hands it to its own `shepherdr-task _receive` (the
receiver held_there.py runs across machines), with its contract unchanged: "sent", "held" and why, "no agent", or "not
known whether it reached"; nothing resends by itself. The message carries `from="stable:t3dx"`, and the reply goes
back the same way.

## Insiders installs every merge, from Stable

- **The runner is Stable.** The install schedules ("Install each merge", "Upstream sync", and "Channel installs", a
  schedule with no timer that the Assistant starts by hand for a bootstrap, promote or rollback) run in a Stable
  project of their own: a clone of the fork on `main` (`~/development/projects/shepherdr-pipeline`), which the
  pipeline's preflight accepts and which never moves. The person gives them permission to update Shepherdr once.
- **Merges are found by polling:** "Install each merge" runs every 10 minutes with a check (`fork/bin/install-check
  --channel insiders`: exit 0 while `origin/main`'s tip isn't Insiders' installed or quarantined commit), and settles
  the candidate with today's pending-merge handling (`merged.settle`).
- **The cutover, in one step and held:** the first time the pipeline records a healthy Stable baseline at a
  channel-aware commit, it writes the cutover into Stable's pipeline state (`{"cutover": {"tag", "sha", "at"}}`) in the
  same write; from then on every merge goes to Insiders. **Stable's installed CLI enforces it** from its first version:
  `shepherdr update` of Stable is refused unless it names a tag and why (`--tag <t> --why promote|rollback`), which only
  the authorized runner passes. That is the one entry for both schedules and for runs resumed with older pipeline code,
  so nothing installs into Stable by itself after the cutover.
- **The update's route:** the pipeline checks the run's permission as today (`install.may_ask`), then asks the
  authorized runner (`shepherdr-task update-shepherdr <run> --channel insiders --commit <sha> --source <checkout>`,
  self_update.py: its own process session, the guard off its PATH, the target, source and pinned commit kept on the
  run before the runner starts, the outcome kept in Stable's store). The runner checks out the pinned commit, runs
  `shepherdr-insiders run python3 <checkout>/bin/shepherdr install --channel insiders --source <checkout>`, and then
  restarts `shepherdr-insiders.service` from outside the view. It needs nothing of Insiders but the view's folders.
- **The first install:** `fork/bin/channels bootstrap` (a "Channel installs" run) runs `shepherdr-insiders setup`, pins
  `origin/main`'s tip, installs it, and records Insiders' first baseline only after health passes. Run again, it
  retries the same pinned commit; until it has passed, the pipeline takes no Insiders candidate.
- **Health:** today's checks, against Insiders: its service on 127.0.0.1:7789 and `shepherdr-insiders run shepherdr
  doctor`.
- **Then the end-to-end run:** fork/e2e's cheap setup on throwaway cores at the installed commit, its result kept in
  Insiders' pipeline state by commit (`pass`, `fail`, `not run`).
- **Insiders rolls back alone:** a failed health or `recover` moves only Insiders. Stable is never touched.
- **Forward repair:** when Insiders is `broken` (a candidate raised the layout and failed health, and the rollback was
  refused), its pipeline still takes a newer candidate that descends from the broken commit, starting from the broken
  checkout its state records, with the same steps and health. A pass ends `broken`.

## Rolling back by install tag

Each channel keeps its own list of install tags that passed its health. `fork/bin/channels tags --channel <c>` lists
them; `fork/bin/channels rollback --channel <c> --to <tag>` (a "Channel installs" run) installs one into that channel
with today's rollback steps. Its checks, all before anything moves:
- the tag passed health on that channel before;
- **the tag's code accepts the channel's data:** the layout the tag's `layout.py` supports is read from the tag in the
  checkout (`git show`), and compared with the channel's data; a newer layout refuses the rollback with nothing moved.
  Insiders is then repaired forward;
- Stable after the cutover: at or above its first version (that version is Stable's rollback floor from then on: older
  code can't read a project's channel or keep the cutover).

## Promote: Stable moves up

`fork/bin/channels promote --to <tag>`, a "Channel installs" run the Assistant starts. There is no scheduler. It
installs the tag into Stable with today's pipeline, Stable's own health and rollback, only when
(`fork/sync/channels.py`, one function returning why not):
- the tag's commit descends from Stable's installed commit;
- Insiders installed it, its health passed, and it was Insiders' install for `channels.stable_after_hours` (48) with
  no rollback away from it;
- the end-to-end run at its commit says `pass`;
- for the first promote past Stable's first version, and for any tag that changes cross-machine or macOS code: the
  real-pair check passed at that tag, once, right before the promote (`fork/bin/channels pair-check --tag <tag>`: the
  tag installed with `--root <scratch>` on the Mac, a throwaway service there linked to one on the Linux dev machine,
  a cross-machine send, a task on the other machine, its desktop and browser helpers; nothing live touched on either).

**When:** `channels.stable_moves`:
- **At checkpoints** (default): fork/specs/rebuild.md lists each checkpoint and its issues; when they are all closed,
  the Assistant promotes to the newest qualifying tag that contains them, announced first (which tag, what it brings),
  run when no Stable task is working. Until rebuild.md names a checkpoint, Stable moves up only on the developer's yes.
- **On my yes:** the Assistant asks the developer, naming the tag; a yes promotes that tag.

## The app says which one you're in

- **When both are installed**, each shows its name, "Stable" or "Insiders", as a neutral chip (it names the install,
  it isn't a state: no status colour), at the top of whatever is on screen: the list's top row, and the chat's or
  task's header when the list is hidden (the phone, a collapsed sidebar). Insiders' tab and installed app are named
  "Shepherdr Insiders". One install only: no chip.
- **The addresses:** Stable at `https://<machine>/shepherdr` (as today), Insiders at `https://<machine>:8443/shepherdr`.
  Each service shares `/shepherdr` on its own HTTPS port; `service/tailscale.ts` looks up, shares and removes only its
  own port's handler.
- Settings › About: "Channel: Stable" or "Insiders", and the other one's address.
- A closed space (its project switched away) shows its history read-only, with "This project runs on Insiders" and a
  link, in place of its chat box.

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
1. This change merges; "Install each merge" installs it into the live install, which becomes Stable's first version,
   and the cutover is recorded with that baseline.
2. The Assistant adds the pipeline project in Stable and the three install schedules there from their definitions; the
   person gives them permission to update Shepherdr (a person-only prompt). The ones in this repo's project are
   turned off.
3. Insiders' checkout is cloned; `fork/bin/channels bootstrap` sets up the view and installs Insiders; health passes.
   No sign-in is asked: the account's are shared.
4. The rehearsal (below) passes.
5. The Assistant switches this repo's project to Insiders once it is drained, and announces it with Insiders' address.

## Proof: the rehearsal

`fork/bin/channels rehearse` runs two views made from scratch folders, one as Stable and one as Insiders, so neither
the live install nor its folders are touched; free ports; each line passes or says "not run":
1. Two channels side by side: Stable's first version and an Insiders candidate, each service answering on its own
   port, each core distinct; nothing either writes reaches the real folders (checked by listing them before and
   after); a sign-in file changed in one is seen by the other.
2. A command from either side's agent terminal acts on its own channel only; a Stable agent's `shepherdr-insiders run`
   carries no Stable terminal and can't approve a person-only action; Stable's guard refuses an install through
   `shepherdr-insiders` from a task's terminal.
3. Insiders' bootstrap, killed midway and run again; a merge found by the poll reaches only Insiders through the
   authorized runner, from a task's terminal; a resumed run with pre-channel pipeline code can't install into Stable;
   a candidate that raises the layout and fails health leaves Insiders `broken`, and the next merge repairs it forward.
4. Promote: refused for a failed or missing e2e, too few hours, a rollback, or a commit that doesn't descend from
   Stable's; done for one that qualifies.
5. A switch: refused while a task is open, a schedule is on, an Assistant is mid-turn or a send is held, naming them;
   once drained, done: the old space closed and readable with its line, the new space fresh with its line; Stable
   refuses new work for the project, also after the folder is renamed; a held send can't reach the closed Assistant;
   killed after each step and run again, it finishes with one new space; a cancel racing a resume leaves one owner;
   back to Stable opens a fresh space and list; Insiders' first task gets a branch of its own.
6. Each channel rolled back by tag alone; a newer layout refused before anything moved; Stable below its first version
   refused.
7. A cross-channel ask sent and replied to with the pair token; one without it refused.
8. No other machines: inside Insiders' view, adding a machine and `--on` are refused, and the reach probe (test_reach's
   logging fakes for ssh, tailscale and hc) contacts no one.
9. Cross-machine and macOS, on throwaway setups: two throwaway cores linked as two machines with Stable's code; macOS
   paths under bash with faked tools. The real pair is checked once right before Stable moves up, not here.

## Choices made for the developer

1. Stable is today's install, untouched; Insiders runs in a bubblewrap view of the same home (the Assistant's call).
2. Sign-ins and agent config are shared, not copied: one refresh serves both (the developer can't sign in again).
3. Insiders' addresses are port 7789 on 127.0.0.1 and 8443 on the same tailnet name.
4. Insiders never writes the shared agent config or hooks; Stable's install owns them.
5. Insiders runs on the Linux dev machine only and never links another machine.
6. A neutral chip with each channel's name when both are installed; none when one is.
7. Cross-channel asks go service to service on 127.0.0.1 with a pair token, into the cross-machine receiver.
8. A project's channel is one line in its repo's `.git/config`, beside its id.
9. A switch needs a drained project and starts fresh; history stays readable in the old channel.
10. Stable never installs on its own after the cutover; the Assistant promotes or rolls it back by tag, never below its
    first version.
11. The e2e gate is fork/e2e's cheap setup on throwaway cores at the exact commit, plus 48 hours of Insiders running
    that tag.
12. A rollback never moves data back: a newer layout is refused and Insiders is fixed forward.
13. Docker only if bubblewrap can't do something Insiders needs.

## What simplifying gave up

- **A switch moves nothing:** chats, tasks, open questions, schedules and settings stay in the old channel, readable
  there. The brief asked for a move that keeps them.
- **A busy project can't switch:** its work is finished or closed first.
- **Not every merge is tried alone:** Insiders installs main's tip, so two quick merges install together.
- **Promotion isn't automatic:** the Assistant runs it, announced.
- **No rollback across a layout change:** Insiders is fixed forward. Stable rolls back no lower than its first version.
- **Insiders can't try a change to the agents' hook lines or shared agent config:** those are Stable's; a hook
  script's new content is Insiders' own, but a new hook entry reaches agents only when Stable moves up (it would point
  at a file Stable's view doesn't have). Fork/e2e's throwaway runs still try it before a promote.
- **Inside the view there is no systemd user bus:** Insiders' workers get no per-worker scope or memory cap, and no
  desktop notifications.
- **Insiders is Linux-only** (bubblewrap); the Mac gets each version only through Stable.

## Where the code goes

Few changes, since Insiders is an unmodified Shepherdr in its view:
- `mods/tasks/bin/shepherdr_task/channel.py`: the mounts, the marker, `current()`, the project's channel and its rule;
  `test/test_channel.py`.
- `bin/shepherdr-insiders` (the launcher, setup, the two units); `bin/shepherdr`: `install --channel insiders` (the
  marker, the skipped steps), Stable's refusal of an unnamed update after the cutover, `channel switch`
  (`shepherdr_task/channel_switch.py`), `store.close_project`. Tests: `test/test_install.py`,
  `test/test_channel_switch.py`, `test/test_insiders_view.py` (a real view on scratch folders).
- The rule at its callers: `commands.py`, `automations.py`, `held_there.py`, `launch_gate.py`; the service's
  `actions.ts` (`act()`, held delivery), `terminal.ts` (input), `spaces.ts` (`newSpace`, closed spaces); branch names
  against existing refs. `machines.py`: no machines in Insiders. `guard.py`: `shepherdr-insiders`.
  `feedback_page.in_agent_terminal`: `SHEPHERDR_CALLER_TERMINAL`.
- `service/channel.ts` (the marker, `POST /api/channel/tell` with the pair token), `service/tailscale.ts` by port.
- `web/plugins/channel/`: the chip, the About rows, the Channel row and its button, the closed space's notice.
- `fork/sync/channels.py` (the cutover, the promote rule, the route through the runner), `self_update.py`
  (`--channel insiders --commit`), `state.Paths(channel=…)`, the watchdog per channel, `fork/bin/channels`
  (bootstrap, tags, rollback, promote, pair-check, rehearse), `fork/bin/install-check --channel`; the upstream-sync
  skill's install part. Tests: `fork/tests/test_channels.py`, `fork/tests/test_install.py`.
