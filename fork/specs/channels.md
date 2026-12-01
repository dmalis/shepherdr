# Stable and Insiders: two Shepherdrs side by side

Part of [#848](https://github.com/dmalis/shepherdr/issues/848), a sub-issue of the core rebuild
([#850](https://github.com/dmalis/shepherdr/issues/850)). First in milestone "4 · Core rebuild".

**The developer's words (2026-12-01):** continuous development: every merge installed and used, while their other
projects' work runs on a version that doesn't change under them. "I prefer the VS Code idea, or however the industry
works: they have stable and other releases."

**The shape, after ten design rounds (the Assistant's call):** VS Code's Stable and Insiders live side by side because
every path either one writes comes from one product root (its `dataFolderName`), not from isolating them. Shepherdr
gets the same, in two phases:
- **Phase 1, built now:** one root for everything Shepherdr writes, named by one variable and resolved only by
  `layout.py`. Insiders is a second install under its own root, on the Linux dev machine, running only the notes test
  project. Same `HOME`, same sign-ins, no isolation layer.
- **Phase 2, later** (one paragraph at the end): projects moving between channels, promote and rollback across them.

## Words

- **Channel:** one whole Shepherdr install on a machine, with a name: **Stable** or **Insiders**, as VS Code's Stable
  and Insiders.
- **Root:** the one folder a channel's places all come from. Stable has none and keeps today's places.
- **Notes test project:** the throwaway project Shepherdr's own end-to-end work runs in. In phase 1 it is the only
  project Insiders runs.

## Phase 1

### One root for everything Shepherdr writes

**`SHEPHERDR_ROOT=<folder>`** names a channel's root. **`layout.py` is the one place that turns it into paths.** With
the variable set, every place Shepherdr writes is under that root:

| Place | Stable (no root: today's, unchanged) | Under a root |
|---|---|---|
| install folder (the code, hooks, web app) | `~/.local/share/shepherdr` | `<root>/install` |
| commands (`shepherdr`, `shepherdr-task`, the helpers) | links in `~/.local/bin` | `<root>/bin` |
| config, data (task store, artifacts, secrets, worktrees), state (service, browsers), cache | `~/.config/shepherdr` and the rest, `SHEPHERDR_HOME` and `XDG_*` honoured as today | `<root>/config`, `<root>/data`, `<root>/state`, `<root>/cache`, as `SHEPHERDR_HOME=<root>` puts them today |
| Herdr app home (questions, attachments) | `~/.config/herdr-app` (`HERDR_APP_HOME` honoured) | `<root>/herdr-app` |
| herdr-core templates Shepherdr writes | `~/.config/herdr-core/templates` | `<root>/templates` |
| new tasks' worktrees | `<data>/worktrees` (or `tasks.worktree_root`) | `<root>/data/worktrees` (or `tasks.worktree_root`) |
| the old `~/.herdr` place (move, heal, roll back) | `~/.herdr` | none: a root has no old data and never touches `~/.herdr` |
| channel marker | none (Stable) | `<root>/channel.json`: `{"channel": "insiders"}` |

A new variable, not `SHEPHERDR_HOME`: a person who set `SHEPHERDR_HOME` today keeps their install folder where it is.

**The same root everywhere:** `layout.py` already writes its paths into the shell (`layout.SH`) and into the one-file
helpers (`layout.PY`, `bin/sync-shared`), and `core/paths.js` reads them for the service and the web build. Each gets
the root's rows above, so Python, shell and TypeScript resolve the same place from the same variable.

**A check holds it:** a `test/test_repo.py` rule fails on any code outside `layout.py`, `layout.SH`, `layout.PY`,
`core/paths.js` and the installer's table that builds a Shepherdr path by hand: `~/.local/share/shepherdr`,
`.config/shepherdr`, `.local/state/shepherdr`, `.cache/shepherdr`, `.config/herdr-app`, `herdr-core/templates`,
`.herdr`, or `~/.local/bin/shepherdr…` (`service/feedback-machines.ts`'s `RUN` among today's). The paths it finds today
move behind `layout.py` in this change. Another machine's paths (reached over `hc exec`) are Stable's by definition and
keep their shell lines, named in the rule's allowlist.

**Its processes keep the root:** every process a channel starts gets its root and session from `layout.channel_env()`
(`SHEPHERDR_ROOT`, `SHEPHERDR_SESSION`, `HC_SESSION`, `HERDR_APP_HOME`), and its own commands first on `PATH`. An agent
starts through the person's shell (`launch.in_shell`, `$SHELL -ic`), whose profile may put `~/.local/bin` first again,
so `in_shell` puts the channel's commands folder first after the profile has run. Shepherdr's own commands are run by
their path in the channel's commands folder, never looked up on `PATH` (the scheduler, the service's helpers); a
`test/test_repo.py` rule holds that too. Stable's processes get nothing new: no root, today's names.

### Insiders

Under `~/.local/share/shepherdr-insiders` (its root), on the Linux dev machine only:

| | Stable | Insiders |
|---|---|---|
| install folder | `~/.local/share/shepherdr` | `<root>/install` |
| herdr-core session | `shepherdr` | `shepherdr-insiders` (its own core, state, machine links: herdr-core keeps each session's apart) |
| service | `shepherdr.service`, port 7788 | `shepherdr-insiders.service`, port 7789 |
| tailnet address | `https://<machine>/shepherdr` (443) | `https://<machine>:8443/shepherdr` |
| task store, worktrees, settings, secrets, artifacts, browsers | today's | under `<root>` |
| scheduler | Stable's `shepherdr-task` | Insiders' own, from `<root>/bin`, on Insiders' store |
| projects | everything but the notes test project | only the notes test project |

**Shared, as they are today:** `HOME`, the account's sign-ins and agent config (`~/.claude`, `~/.claude.json`,
`~/.codex`, gh's config, `~/.gitconfig`, `~/.ssh` and the SSH agent), the agents' and herdr-core's programs. One sign-in
refresh serves both. Nothing runs with a changed `HOME` (AGENTS.md's hazard).

**What Insiders' install does not do** (`shepherdr install --channel insiders`, which sets the root, the session, port
7789 and HTTPS port 8443, and writes the marker): it writes no hooks, MCP registration or other line into the shared
agent config, runs no rename migration, makes no links in `~/.local/bin`, adds no Herdr button, copies itself to no
machine, and moves no old data. Its uninstall removes only what is under its root and its own unit. One check,
`layout.is_root()`, guards each of those steps, install and uninstall alike, and `test/test_install.py` runs an Insiders
install and uninstall against a scratch home whose shared files are read-only.

**Its agents use Stable's hooks:** the hook lines in `~/.claude/settings.json` are Stable's and run Stable's hook
scripts. Those scripts find everything through the agent's own environment: `shepherdr-task` from `PATH` (Insiders'
first) and `HERDR_APP_HOME` (Insiders'), so an Insiders agent's questions and notes land in Insiders.

**Its service unit:** written by the installer with `SHEPHERDR_ROOT`, `SHEPHERDR_SESSION=shepherdr-insiders` and
`SHEPHERDR_PORT=7789` (the stock unit's form, its own name). `shepherdr doctor` checks the unit of its own channel.

**No other machines:** Insiders' core links none. In Insiders, `shepherdr-task` and the service refuse to add a
machine, never run `--on`, and offer no "Serve from" (the Mac takeover of the address): one check on the channel in
`machines.py` and the service's takeover. `HOME` is the account's, but no Insiders process can reach another machine's
spaces, which is what AGENTS.md's changed-HOME hazard is about.

**Its tailnet share:** `service/tailscale.ts` looks up, shares and removes only its own HTTPS port's `/shepherdr`
handler, so neither service touches the other's.

**Its session is protected:** the guard counts `shepherdr-insiders` as a live session like `shepherdr`: no task
terminal stops, restarts or updates it.

**Only the notes test project:** its repo holds `git config --local shepherdr.channel insiders`, set once by setup.
Each channel takes work for a project only when that record names it (none: Stable): `channel.runs_here(folder)`,
asked where work begins (`add`, `start`, a schedule firing, `newSpace`, `launch_gate.start()`). Refused in words: "This
project runs on Shepherdr Insiders". Nothing changes the record in phase 1. Both channels make branches in shared
repos, so a new task's branch name is checked against the repo's existing refs and a taken one gets the next suffix.

**`shepherdr_task/channel.py`:** the channel's name from the marker, `runs_here`, and the labels the app shows. The
places themselves stay in `layout.py`.

### How Insiders is installed

- **By the install step, from Stable's pipeline**, at the same commit as Stable: "Install each merge" installs a merge
  into Stable as today, then into Insiders through the same authorized runner
  (`shepherdr-task update-shepherdr <run> --channel insiders`), which runs that checkout's
  `bin/shepherdr install --channel insiders` with Insiders' service stopped while the files change and its scheduler
  paused (as the installer does for Stable), then starts both again.
- **Health:** Insiders' service on 127.0.0.1:7789 says it is Insiders (its marker) and names its core's session, and
  `shepherdr doctor` passes for the root. A failure rolls back only Insiders, with today's rollback by install tag.
  Stable is never touched.
- **The first install** is a step of the switch-over, run by the install step.

### The app says which one you're in

- **When both are installed**, each shows its name, "Stable" or "Insiders", as a neutral chip (it names the install,
  it isn't a state: no status colour), at the top of whatever is on screen: the list's top row, and the chat's or
  task's header when the list is hidden (the phone, a collapsed sidebar). Insiders' tab and installed app are named
  "Shepherdr Insiders". One install only: no chip.
- Settings › About: "Channel: Stable" or "Insiders", and the other one's address.
- A project that runs on the other channel shows "This project runs on Insiders" (or Stable) and a link in place of
  its chat box.

### The switch-over

The pull request carries these as exact commands:
1. This change merges; "Install each merge" installs it into Stable as today.
2. The install step installs Insiders for the first time; health passes. No sign-in is asked.
3. Setup marks the notes test project for Insiders once Stable has no unfinished task in it.
4. The proof below passes on the real install.

### Proof

On a throwaway (`test/throwaway.py`-style: a scratch Stable root and a scratch Insiders root, throwaway sessions,
free ports), then the switch-over's step 4:
1. Both installed side by side, each service on its own port and core; listing every folder outside the two roots
   before and after an Insiders install, update, task and uninstall shows nothing changed there, shared agent config
   included.
2. An Insiders agent's `shepherdr-task`, questions and notes land in Insiders, also with a shell profile that puts
   `~/.local/bin` first; a Stable agent's land in Stable.
3. Each scheduler runs its own store's schedules only.
4. The notes test project: Insiders takes its work, Stable refuses it in words; another project the other way round;
   two tasks with the same title, one per channel, get different branches.
5. In Insiders, adding a machine, `--on` and Serve from are refused, and the reach probe (test_reach's logging fakes
   for ssh, tailscale and hc) contacts no one.
6. Insiders updated and rolled back alone; Stable untouched; a task terminal can't stop Insiders' core.
7. The chip: screenshots at 390px and desktop width, light and dark, with both installed and with one.

### Where the code goes

- `mods/tasks/bin/shepherdr_task/layout.py`: `SHEPHERDR_ROOT`, the new rows, `channel_env()`, `is_root()`, and the same
  in `layout.SH`, `layout.PY`; `core/paths.js`. Tests: `test/test_layout.py` (Stable unchanged, every row under a
  root), the two `test/test_repo.py` rules.
- The places that build paths by hand today, moved behind `layout.py`; `launch.in_shell` (commands first);
  `service/feedback-machines.ts`.
- `mods/tasks/bin/shepherdr_task/channel.py` and `test/test_channel.py`; `runs_here` at its callers; branch names
  against existing refs; `machines.py` and the service's takeover; `guard.py`'s sessions; `service/tailscale.ts` by
  port.
- `bin/shepherdr`: `install --channel insiders`, `is_root()` on every shared step, its unit, doctor. Tests:
  `test/test_install.py`.
- `self_update.py` (`--channel insiders`), the upstream-sync skill's install part, `fork/tests/test_install.py`.
- `web/plugins/channel/`: the chip, the About rows, the other channel's notice.

## Phase 2: projects move, Stable moves up (its own design, later)

After the foundation's storage layer lands (#850), a second design covers what phase 1 leaves out: moving
shepherdr-dev and other projects between channels (drain, then switch, their history kept), Insiders taking every
merge while Stable stays on a named tag, promoting Stable at the rebuild's checkpoints after Insiders ran the tag
healthily and the end-to-end run passed, rollback per channel across layouts, the Mac and other machines, and asks
between Assistants on different channels. It builds on phase 1's one root and changes none of it.

## Choices made for the developer

1. One root per channel, from one variable that only `layout.py` resolves; Stable's places unchanged.
2. A new variable (`SHEPHERDR_ROOT`), so `SHEPHERDR_HOME` keeps today's meaning.
3. Same `HOME`, same sign-ins and agent config; no isolation layer.
4. Insiders on the Linux dev machine only, with no machine links and no Serve from.
5. Insiders' addresses: 127.0.0.1:7789 and the same tailnet name on 8443.
6. Insiders writes nothing outside its root but its own unit; Stable's install owns hooks and agent config.
7. Insiders runs only the notes test project; a project's channel is one line in its `.git/config`.
8. Insiders installs each merge right after Stable, at the same commit, and rolls back alone.
9. A neutral chip with each channel's name when both are installed; none when one is.

## What was given up

From the brief and the earlier designs, left for phase 2 or dropped:
- **Moving projects between channels:** no switch, drain or "Open in Insiders" button; shepherdr-dev stays on Stable.
- **Stable on a fixed version:** both channels take each merge; Insiders is not ahead of Stable in phase 1.
- **Promote, the checkpoint rule, the e2e gate and the 48 hours,** and rollback across channels or layouts.
- **Asks between Assistants on different channels.**
- **The Mac and other machines** for Insiders, and the real-pair check.
- **Isolation:** no second OS user, no bubblewrap view, no container; the two installs are kept apart only by their
  paths, which the `test/test_repo.py` rules hold.
- **Insiders can't try a change to the hook lines or the shared agent config:** those are Stable's.
- **A per-project channel setting** in Settings: in phase 1 the record is set once by setup.
- **The switch settings** (`channels.*`): nothing in phase 1 needs one.
