# Install

Shepherdr 3.2.31 is one web app and the service behind it. One script puts everything in Shepherdr's own folder, starts
the service and shares the app on your tailnet. There is one kind of install.

## Requirements

- macOS or Linux, with herdr-core 0.1.17 or newer (`hc --version`).
- python3 3.8 or newer, git, and Claude Code or Codex, installed and signed in.
- Tailscale, signed in: the app is shared on your tailnet only.
- Bun runs the service and builds the app. The installer installs it when it is missing: the release at the version CI uses (`BUN_VERSION` in `bin/shepherdr`), from GitHub, checked against a checksum written in the installer before it is put in `~/.bun/bin`.
- Optional: `gh` (pull requests), `jq` (question cards), an ElevenLabs key for voice and dictation (added in Settings › Voice), the Herdr app.

## Install

```bash
git clone https://github.com/eliasstravik/shepherdr && cd shepherdr
./install.sh --dry-run      # what it would do; nothing is written
./install.sh                # do it
shepherdr doctor            # check it; it prints the link
```

Open the link in a browser on any device on your tailnet. `shepherdr web status` prints it again.

A fresh clone has no built app (`web/dist` isn't in git). The installer builds it with Bun when it is missing or older
than its sources. A build that fails stops the install before anything is written.

## What goes where

| What | Where |
|---|---|
| Everything Shepherdr runs: the service, the built app, `shepherdr-task`, `shepherdr-artifact`, the helpers, the hooks, the installer | `~/.local/share/shepherdr/` |
| What it installed, a sha256 per file | `~/.local/share/shepherdr/installed.json` |
| Helpers on the PATH | links in `~/.local/bin`: `shepherdr-task`, `shepherdr-artifact`, `shepherdr-secret`, `shepherdr-browser`, `shepherdr` |
| The agents' instructions | `~/.config/herdr-core/templates/{assistant,worker,reviewer}.md` |
| The service | Linux: `~/.config/systemd/user/shepherdr.service`. macOS: `~/Library/LaunchAgents/dev.shepherdr.service.plist` |
| Question and permission cards | hooks in `~/.claude/settings.json` (the session note) and `~/.codex/hooks.json`; `--no-hooks` leaves them out. Codex asks once to trust a new hook. Claude's question hook comes with each agent Shepherdr starts, in its launch settings, and an update takes out the copy an earlier install wrote in `~/.claude/settings.json` (dmalis/shepherdr#847). Taking a hook out (an update's cleanup, an uninstall) removes only Shepherdr's own command: your commands in the same group keep their group and matcher, and a group goes only when nothing of yours is left in it |
| The "Open Shepherdr" button | `~/.config/herdr-app/mods/open-shepherdr`, and the key Ctrl+Shift+O in `keys.json` when that key is free. Only when the Herdr app is on this machine |
| Notices where 3.1's views were | `~/.config/herdr-app/mods/<each 3.1 mod>`, only when the Herdr app here ran 3.1's views: the main chat says Shepherdr lives in the web app, the rest are blank ([Upgrading](upgrading.md#the-herdr-window-after-32)). `shepherdr window --remove` takes them out |
| agent-browser, for Screens | one on the PATH when it is 0.41.x from 0.41.1, else Shepherdr's own copy in `~/.local/share/shepherdr/agent-browser/<version>/`, and Chrome for Testing in `~/.agent-browser` |
| agent-desktop, for the agents' desktop | one on the PATH when it is 1.3.x from 1.3.1, else Shepherdr's own copy in `~/.local/share/shepherdr/agent-desktop/<version>/` |

Shepherdr's own folder is replaced whole on every update. Never overwritten: an instructions file you changed (the
new one goes beside it as `<file>.new`), a key you set, a Herdr mod named `open-shepherdr` that isn't Shepherdr's
(`--adopt` backs it up and takes it over). What it replaces of yours goes to
`~/.local/share/shepherdr/.shepherdr-backup/<time>/` first.

Last, the install checks that it is whole, as `shepherdr doctor` does. When it isn't, it says `NOT DONE` with each `✗`
reason.

## Options

```text
./install.sh [--root DIR] [--dry-run] [--adopt] [--no-hooks] [--no-build] [--force] [--port N] [--https-port N]
shepherdr update      the same again, from the checkout it was installed from (git pull it first)
shepherdr doctor      [--root DIR]: checks the install and says how to update
shepherdr uninstall   [--root DIR] [--dry-run]
shepherdr web status  which machine serves the app, and its link
shepherdr where       every folder Shepherdr keeps data in
```

- `--port N` moves the service off `127.0.0.1:7788`. `--https-port N` shares the app on another tailnet port than 443.
  Updates keep both. [The app](web.md) has more.
- `--root DIR` installs under another folder instead of your home: a scratch try you can look through. It starts
  nothing there.
- `--force` installs although a check failed, or switches from 3.1 while tasks are working.
- `--web`, `--guard` and `--keys` from 3.1 are still accepted and do nothing.

## Doctor

`shepherdr doctor` checks every file it installed, the links, that `shepherdr-task` runs, the hooks, the programs it
needs, where your data is, that the service answers, and where the app is served. It prints `✓ whole` or each `✗`
with the fix. It also says how this install updates.

## Coming from 3.1

`shepherdr update` does the switch. [Upgrading](upgrading.md) says what it does and what carries over.

## Other machines

Nothing to install by hand. `shepherdr-task` copies itself, `shepherdr-artifact`, `shepherdr-secret`, `shepherdr-browser` and the
agents' instructions to every linked machine. While an install or update replaces one of those, a sync hold
(`sync-hold` in `~/.local/state/shepherdr`) stops every copy until `shepherdr doctor` finds the install whole. So a
half-done copy never reaches every machine.

`shepherdr web install-on <machine>` installs the whole of Shepherdr on a linked machine, for serving the app from
there ([The app](web.md)).

## Alerts from the machine's own timers

A systemd or cron timer (a disk watch, an update check) tells the person with `shepherdr-task alert "Disk almost full"
--body "91% used on /"`: with no agent's terminal, it is this machine's own alert, named as Settings names the machine,
in the bell only, never a sound. Each title is its own alert, and the same title again updates it (its row comes back
to the top, unread). `shepherdr-task alert "Disk almost full" --settled` clears it: its row stays in the bell, marked
Resolved. A machine with nothing else at work starts its scheduler for it, which keeps the alerts until they're
cleared (at most 20).

A timer's PATH is short: give the full path, `~/.local/bin/shepherdr-task` with the home folder written out (systemd
doesn't expand `~`). It runs as the user Shepherdr runs as, never root: a root timer calls it via
`runuser -u <user> -- ~<user>/.local/bin/shepherdr-task alert …`.

## agent-browser

Screens use [agent-browser](https://github.com/vercel-labs/agent-browser). Shepherdr pins 0.41.1 and works with any
newer 0.41.x. When there is none, install, update and an agent's first `shepherdr-browser` command install Shepherdr's
own copy: the release binary for this machine, checked against the pinned checksum. No npm, no sudo, nothing global.
`shepherdr uninstall` removes it.

```bash
shepherdr-browser --install    # install or repair agent-browser and Chrome now
shepherdr-browser --status     # what is here, as JSON (doctor's line comes from it)
```

A failed try waits 10 minutes before the next automatic one. A scratch `--root` install downloads nothing.

## agent-desktop

The agents' desktop (`shepherdr-desktop`) uses [agent-desktop](https://github.com/vercel-labs/agent-desktop). Shepherdr
pins 1.3.1 and works with any newer 1.3.x. As with agent-browser, install, update, `shepherdr-task machines sync` (on the
machines it reaches) and an agent's first `shepherdr-desktop` command install Shepherdr's own copy: the release archive
for this machine, checked against the pinned checksum. No npm, no sudo. `shepherdr uninstall` removes it.

```bash
shepherdr-desktop --install    # install or repair agent-desktop now
shepherdr-desktop --status     # what is here and what is missing, as JSON (doctor's lines come from it)
```

On a Mac, only you can switch on what it needs there, and `shepherdr doctor` says which is still off: Accessibility
and Screen Recording for agent-desktop (System Settings › Privacy & Security; `shepherdr-desktop permissions --guide`
opens the page), Screen Sharing with "VNC viewers may control screen with password" (System Settings › General ›
Sharing, the i button beside Screen Sharing), and that password given to Shepherdr as the secret
`SCREEN_SHARING_PASSWORD`.

## What Shepherdr contacts

Only what you set up yourself:

- **Machines you linked** in herdr-core, over that same link: their spaces, tasks, health and artifacts.
- **GitHub**, through `gh` and git, for your tasks' own repos.
- **ElevenLabs**, with your key only, for voice and dictation when you use them.
- **Your devices' push services**, when an alert goes to a device you turned alerts on for.
- **This machine's own Tailscale**, to share the app on your tailnet. Never Funnel.

It never tries ssh to hosts in your `~/.ssh/config` or to your Tailscale peers on its own. `shepherdr-task machines find`
lists the hosts it could try, and tries each once only with `--go`.

## Where your data lives

`shepherdr where` prints every path.

```text
~/.config/shepherdr/          settings.json, model-picks.json
~/.local/share/shepherdr/     tasks/, artifacts/, secrets/ (owner-only), worktrees/, and Shepherdr's own code
~/.local/state/shepherdr/     service/ (its token and log), browser/ (the agents' sign-ins), secret-drop/
~/.cache/shepherdr/           safe to delete (macOS: ~/Library/Caches/shepherdr)
/var/tmp/shepherdr/           tasks' temp folders on Linux, macOS: ~/.shep-tmp/ (owner-only, safe to delete when no task runs)
```

`SHEPHERDR_HOME=<folder>` puts all four under `<folder>/{config,data,state,cache}`, at once: data still in `~/.herdr` is
read there only while a move into the folder hasn't finished (its `data/LAYOUT` says 1). Otherwise `XDG_CONFIG_HOME`,
`XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` are honoured. Set them before installing: the installer writes
them into the service's unit. The unit also sets `HC_SESSION=shepherdr`, so the service's agents run in Shepherdr's
own herdr-core session; `shepherdr doctor` says when a unit lacks it, and `shepherdr update` writes it. Task worktrees go to `~/.local/share/shepherdr/worktrees` unless `tasks.worktree_root`
in the settings file names another folder.

A Done task's worktree, and its branch, go once its change merged (or it had nothing to merge) and nothing still runs
there: at once when it finishes with its agents ended, else at the scheduler's next round, on its start too. One with
uncommitted changes, a terminal open in it, or commits after the merge that main doesn't have (offered as a follow-up)
stays, and is looked at again every hour; one made Done by hand with its work unmerged stays until you remove it.

Each task gets a temp folder of its own: `/var/tmp/shepherdr/<task>` on Linux (`<task>` is a short code, like
`k3x9q2`), on disk where systemd keeps long-lived temporary files, since `/tmp` is often a tmpfs held in memory with
file slots shared by everything. On macOS, on a machine whose `/var/tmp` isn't a local disk, and for an install with
`SHEPHERDR_HOME` set, it is `~/.shep-tmp/<task>` (`$SHEPHERDR_HOME/.shep-tmp`). It is made on the machine that runs the
task, when its agent starts or when you open the task's terminal first. Only you can open it, and backup tools that
honour `CACHEDIR.TAG` skip it. It is kept short on purpose: tools make sockets there (tmux, ssh, language servers, test
runners), and a socket's path can't be longer than about 100 bytes, so 60 bytes are left for a socket's name (in
`~/.shep-tmp`, with a home folder up to 26 bytes long). Its agent and that terminal get it as `TMPDIR`, `TMP` and
`TEMP`, so what its tests, builds and tools leave there (pytest, Node, Python's tempfile, mktemp, Go and Rust all use
`TMPDIR`) never fills the machine's `/tmp`. It is outside the worktree, so nothing in it shows in git.
Everything run for the task holds a lock on its folder while it runs (a shared `flock`): its agent, the shell its
terminal keeps after it, its terminal in the web app and its background actions; one that can't take the lock (the
folder is being removed) uses the machine's own temp folder instead. systemd-tmpfiles' clean-up of `/var/tmp` skips a
locked folder, and ages an unlocked one's files after 30 days. Only Shepherdr removes a folder, and never while it is
locked or herdr-core still lists a terminal of the task, its reviewer and helpers too, even after the task is
removed: when the task is Done and its agents have ended, when it is removed, and by the scheduler, when it starts
and every 10 minutes after, once its task is Done or gone and an hour has passed since it was last used. When that
can't be told, it stays. A start held because a disk is full (its space or its file slots, on the home, `/tmp` or
the disk the temp folders are on, which the Machines card shows too) has that clean-up run at once, then looks again. Folders older copies made (`~/.shep-tmp` on
Linux, `~/.cache/shepherdr/tmp`) are removed where they are by the same rules; a task's next start gets a new one. Its
reviewer gets it too: `hc run` has no way to set a variable, so the brief's
Reviewer line passes it with `env`, and the worker template asks the same for any other helper the agent starts.

## Uninstall

`shepherdr uninstall` stops the service and removes what it installed: its files, links, hooks, the Herdr button and
its key. It puts back what the install replaced. A file you changed stays. Your data stays too: tasks, worktrees,
artifacts, secrets and settings.
