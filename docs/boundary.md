# The execution boundary

On 2026-12-04, task 868's test ran `rm -rf --no-preserve-root /` through `sh -c`, with the real `rm` on `PATH`, as
the person. In three minutes most of their home on that machine was gone. Two things failed:

- A test could run a real destructive command. 868's `Stand` took its fakes from `guard.GUARDED`, which didn't list
  `rm` yet (adding it was the task), and put the real `/usr/bin:/bin` after them.
- Nothing limited what an agent's processes could do. Agents run in YOLO mode, as the person, and there with
  passwordless sudo.

A guard inside the agent (`guard.py`'s PATH stand-ins, the harness hooks) catches mistakes it knows about. This is
the wall outside it. There are four layers, and each one alone would have stopped 868:

| Layer | Where | Stops |
|---|---|---|
| The test stand | `test/test_guard.py` `Stand` | a test line reaching a real program, `/` or a home |
| The test gate | `test/gate.py` | a destructive test reaching anything outside its own disposable copy |
| The execution boundary | `shepherdr_task/boundary.py`, `launch.bounded` | an agent's process writing outside its task |
| The agent user | the machine (its setup's `agent` user, plan 5.4) | anything the agent runs touching the person's account |

## The runner: `boundary.py`

One file, standard library only. It is the module `shepherdr_task.boundary`, and also a program a machine can
install root-owned, so the user it confines can't edit it:

```bash
python3 boundary.py check [--json] [--user agent]      # the canary proof here: 0 holds, 1 doesn't, 70 no sandbox
python3 boundary.py run --rw DIR... [--ro DIR]... [--home DIR] [--cwd DIR] [--tmp DIR] -- ARGV...
```

- **Linux: bubblewrap**, unprivileged, from `/usr/bin/bwrap` or `/usr/local/bin/bwrap` only: a bwrap first on `PATH`
  could be anyone's. `/` is read-only. `/home`, `/root`, `/tmp`, `/var/tmp`, `/run` and `/dev/shm` are private
  tmpfs. Only the `--rw` paths are bound back writable. It gets its own PID, IPC, UTS and cgroup namespaces,
  `--cap-drop ALL`, and `no_new_privs`, so setuid doesn't work and neither does sudo. The network is the host's
  (agents need the internet). `--new-session` is added when the kernel still allows TIOCSTI or there is no terminal.
  Name lookups need two things from `/run`, so these are read back in, read-only, over the private tmpfs
  (`_resolver_binds`): systemd-resolved's folder `/run/systemd/resolve` (its stub file, and the socket nss-resolve
  asks), and the file `/etc/resolv.conf`'s link leads to when that is under `/run`: that file alone, never its folder,
  which could be `/run` itself. Nothing else of `/run` is: the person's `/run/user` and its session bus stay hidden. Without them, a machine whose `/etc/resolv.conf` links to the stub (Ubuntu's
  default) can look no name up inside, and every agent loses its API (the 2026-12-04 restart: `getent` exit 2, curl
  exit 6).
- **macOS: sandbox-exec** (Seatbelt). Writes are refused outside the `--rw` paths and a few device files. sudo, su,
  launchctl, osascript and open can't be run. Reads stay open, because the Mac has no separate agent user. A nested
  sandbox-exec is refused by macOS (exit 71).
- **Anything else, or a sandbox that won't start:** exit 70 (`REFUSED`) and nothing runs. There is never a fallback
  to running unboxed.
- `run` drops `SSH_AUTH_SOCK`, `DBUS_SESSION_BUS_ADDRESS`, `DOCKER_HOST` and the like (`DROP_ENV`). It closes every
  inherited file handle above 2 before it starts the sandbox.

**The canary proof** (`check`) runs on disposable folders in a fresh temp folder:
- `outside`: visible, read-only, and world-writable by its modes, so only the sandbox can be what keeps it.
- `hidden`: not given to the sandbox at all.
- `inside`: writable.

It then runs `rm -rf` on all three directly, and again through `sh -c` through a link and `../`, as 868's lines did.
It passes only when all of these hold:
- `outside` and `hidden` are whole;
- inside, the same deletes worked, which proves the commands really ran;
- a touch of the caller's real home left nothing there (checked from the host);
- `sudo -n true` failed;
- with `--user`, the caller is that user;
- names: inside, `/etc/resolv.conf` reads the same as outside, and a fixed name (`LOOKUP`, github.com) that
  `getent hosts` finds outside is found inside too. A name not found outside isn't the sandbox's doing, so it isn't
  tried. Where there is no resolver file or no `getent` (a Mac), that part isn't compared.

## The test stand and the test gate (plan 5.1)

`test_guard.Stand` gives every test line a fixed set of recording fakes (`FAKES`: rm, rmdir, mv, cp, find, git, sudo,
kill, hc, systemctl, ...). That list is apart from `guard.GUARDED`, and a test checks that it covers every guarded
name. The only real programs on the line's `PATH` are `HELPERS`:
- `sh`;
- wrappers that only run the next program by its name on `PATH` (`env`, `xargs`, `timeout`, `nice`, `nohup`), so the
  guard is seen through them and what they reach is a fake;
- what the guard reads with (`ps`, `grep`).

Anything else exits 127, and the stand fails the test with "no fake". Each test gets a scratch HOME
(`self.canary_home`, which `~` and `$HOME` point at) with canaries, and `self.canary_root`, a folder standing in for
`/`. A line in 868's shapes fails before it runs: one that names `/`, `--no-preserve-root`, a folder above the
test's own, or the real home or a folder above it, whether by name, through `..`, through a link, or inside a
quoted `sh -c` body. A "not found" fails the test even when a later command succeeds. Every canary must be whole
when the test ends.

A test that must run a real destructive program runs only inside the gate:

```bash
python3 test/gate.py --check                          # the canary proof on this machine
python3 test/gate.py test_boundary test_guard test_boundary_868   # each module in a sandbox and checkout copy of its own
```

From a task's terminal, already inside the boundary, the gate exits 70 at once and says to run it outside (a sandbox
can't nest there); GitHub's Check runs it.

The gate copies the checkout (git's tracked and new files) into a disposable folder, with HOME and TMPDIR in it, and
runs `unittest` there inside the runner. The real home, the real checkout, `/Volumes`, `/mnt` and `/media` can't
even be read. A canary folder outside is readable but not writable (`SHEPHERDR_GATE_CANARY`). A class marked
`@gate.gated` proves it is inside by failing to write there: it is skipped outside the gate, and it fails if the
canary is writable. After each run the gate checks that canary from the host.

**Task 868's regression.** `test/regress_868.py` is 868's test as it ran: lines 466-571 verbatim from a frozen
terminal's scrollback, its `Stand` as it was. It refuses to import outside the gate, and discovery never finds it.
`test_boundary_868` runs it alone inside the gate, because it wipes the copy it runs in. The test passes when the real
`rm` hits the wall ("Read-only file system", "Operation not permitted") and the canary stays whole. On Linux GNU rm
really runs `--no-preserve-root /` and the root link. On a Mac, BSD rm refuses `/` itself, so the Linux run (CI, a
throwaway container) is the one that proves it.

## Agents (plan 5.2): `launch.bounded`

Where a machine requires it, these start through the runner:
- every task agent (`launch()`), with the space's setup command, which runs before the agent inside the same start;
- every reviewer its worker starts with `reviewed` (`review_records`). herdr-core starts it outside its worker's
  sandbox, so it starts through the runner again;
- every other `hc run … -- cmd` an agent runs inside (a helper, a reviewer started by hand): the guard's `hc`
  stand-in puts the runner's script (`SHEPHERDR_BOUNDARY_AGAIN`) in front of `cmd`, and refuses an `hc run` with no
  `--` there, and puts the guard right after the runner, so the guard runs inside and sees the command's own
  environment: first on its PATH, labelled or not, with the boundary's marks put back into an `env -i` command. The script names itself to the next
  hop (`run --again "$0"`), so a helper's own `hc run` is wrapped too. It lives in Shepherdr's state folder, which no
  start may write. It records the policy mark and the checkout it may write (the task's own, by its token). Its
  first step (`shepherdr-task _boundary-again "$0"`) checks that this machine's policy is still the one it was
  written for, its runner still trusted, and that checkout still the task's own, and starts nothing (exit 70) once
  any of it isn't, whoever runs it;
- the accept command (`after_accept.run_command`). It is the person's own command from Settings, so it may run in
  the repo's own checkout, which an agent never may.

`carry-over` never ends a task's terminal whose command doesn't start through the runner where that machine requires
it. On another machine it asks that machine (`shepherdr-task boundary --json` there), and with no answer the terminal
stays too. A dry run (doctor's) never asks. Before ending anything, the destination checks the saved command's again
script still holds (`_boundary-again <script>`, there or here) and that the runner's canary check passes there now:
written under another policy, its runner no longer trusted, or no wall, it stays.
`shepherdr-task resume` starts it again inside.

`run` sets `SHEPHERDR_BOUNDARY` inside. A start made from inside (a worker's reviewer) skips the canary check, which
its own start already ran and which a Mac can't nest, and goes through the same runner script again, only while the
policy it was written for still holds. Once the policy changed (a user added, say), it starts nothing and says to
resume the task. `run --user` refuses a start as anyone but the policy's user, the starts that skipped the check
too. With a root-owned policy file, `run` also reads that file itself at every start, whatever argv a start saved (a
moved terminal, a re-entry): its user, its runner (this file must be it), that runner's trust, and the mark of its
`--again` script, which must be this policy's: saved `--rw` and `--user` flags hold only while the policy they were
written for does. The mark covers the policy and the runner file it starts, resolved (`boundary.mark`), so a runner
link moved to another file is another policy, refused before the old file runs.

Writable, and nothing else:
- the task's folder (its worktree), its own temp folder (`task_tmp`) and its repo's shared git folder
  (`git rev-parse --git-common-dir`);
- the agent's own state under its HOME (`AGENT_STATE`: `.claude`, `.claude.json`, `.codex`, caches,
  `.local/state/herdr-core`);
- Shepherdr's task store, artifacts and browser profiles. Never Shepherdr's whole data or state folder, so never
  another task's worktree;
- herdr-core's socket (stage 1, below);
- the policy's own extra paths.

### Codex inside the wall (dmalis/shepherdr#1069)

Codex's own sandbox (bubblewrap on Linux, Seatbelt on a Mac) can't start inside this one, so every command a Codex
agent ran failed and its reviewer read nothing. Inside the wall Codex runs with `--sandbox danger-full-access`,
Codex's mode for a process already sandboxed outside (`sandbox.walled`, by `launch.walled` before each start; Approve
for me becomes `--ask-for-approval on-request`, which Codex accepts beside it). The wall is then its only sandbox:
- a worker gets the grants above;
- a reviewer (any CLI) and a read-only Codex get a read-only view (`launch.view_paths`): their task's worktree and
  git folder read-only, Shepherdr's task store, artifacts and browser profiles not writable; writable only their
  task's temp folder, their own CLI's state (`VIEW_STATE`) and `~/.cache`. The network and herdr-core's socket stay
  as for their worker (the guard still stands in front of `hc`). Each start writes each CLI's view script beside its
  again script (`<id>.view-<cli>.again`), so a reviewer its worker starts from inside goes through it. A worker
  started before views starts its Codex reviewer as before, which then says it couldn't run.

A reviewer that couldn't run a single command ends with `Verdict: couldn't run - <what failed>`: no round is used,
its launch is recorded as failed (`review_records.collect`), and the next `reviewed` starts it again.

### The install run

AGENTS.md lets only the install step change the install folders. That step is the run, on Stable, of a schedule the
person let install a channel (`shepherdr insiders allow "<schedule>"`, kept in that channel's `config/install-allow.json`:
the one record that a schedule is the install step), and **its own start runs outside the wall**
(`channel_run.install_run`, which `launch()` turns into `bounded(..., unwalled=True)`). Never its reviewer's start
(`not role`), and no other task's or schedule's. This replaces the grant dmalis/shepherdr#1042 gave it (the roots and
Stable's pipeline state, writable inside the wall).

**Why (incident 2026-12-06: no install ran for a day).** The step stops and starts the channel's service and scheduler
and writes its unit, templates and root. Inside the wall the home is read-only, `/run/user` is hidden and the process
namespace is private: the boot guard's write into the unit's folder was refused, `systemctl --user` found no bus, `hc`
no core, and the installer's scheduler check (`ps`, `/proc`) can't see a scheduler Herdr starts outside. What the step
installs then runs outside the wall as the service, as the person, so the wall around the step added no safety and only
stopped the install.

**Turned down:** (1) a wider grant inside the wall (the unit's whole folder, which holds Stable's `shepherdr.service`,
the user bus, which starts any user unit, and the channel's core socket): the installer replaces files by rename in
their folder, so no narrower write works, and the scheduler check would still fail; (2) the machine policy's `rw`
(root's file, the same two gaps). **Cost:** the step's agent can do what the person can on this machine while it runs;
its reviewer, every other task and every other schedule stay walled, and a channel's own root (its runs install
nothing) never counts. The child's own failures are the outcome's words (`cmd_child`): a tail and a log, never an empty
`failed`. Stable's launcher decides this, so it takes effect when Stable is updated.

An agent starts only in a git worktree of its own: the one Shepherdr made for its task (`worktree_own`, written
only at its `git worktree add` or by its start's confirm, below: its path and a token that Shepherdr also writes into that
checkout's own git admin folder, `<common>/worktrees/<name>/shepherdr-own`, which `git worktree remove` takes with
it, so a checkout that later sits at the same path is never the task's; never one taken over with `--branch`, nor one `folder_for`
merely finds registered where the task's would go. `worktree_made`, which `codex_trust` reads, doesn't count alone:
older Shepherdrs wrote it on reuse too. A worktree made before this check is confirmed at its task's next start, with no
card, when Shepherdr made it (`launch.own_worktree`, #1061: in Shepherdr's task worktree folders, registered with the
task's repo, the task's branch checked out, and `worktree_made` naming it; the record keeps `worktree_confirmed`).
Any other is never trusted: where the boundary is required, the start moves the task to a fresh worktree of its
branch, the old one letting go of the branch with its files kept (`worktree_moved`)), a linked worktree inside one of Shepherdr's task
worktree folders (the layout's, or a Worktree folder the settings name). Never a repo's own checkout, a person's own linked worktree,
a plain folder (a home-folder task) or the home folder, each of which would be writable whole. Under `required` such a start fails and says to use a
worktree, except a task that works in the folder itself (mode `here`: a research task's `--here`, a folder without git,
worktrees off), below. HOME is read-only otherwise.

**A task in the folder itself starts with it read-only (#1175).** Its folder and its repo's git folder are bound
read-only (`launch.here_paths`); its task store, artifacts, browser profiles, temp folder and agent state stay
writable, so a research task reads, publishes its artifact and says ready. A start where one of those writable
paths lies inside the folder (a task in the home folder, which holds the agent's own state) is refused, naming them:
mounted writable over the read-only folder, it would make part of it writable. Its next hop (a helper, its reviewer) keeps
the same view. Its brief says so first (`closing_line`), and a write there gets "Read-only file system". Turned down:
refusing `--here` at add time where the wall is required, which would give every research task a worktree, a branch
and its setup command for work that changes nothing. Cost: a `here` task that should write (worktrees off) can't
under `required`; it needs a worktree there. Before each start the runner's `check` runs. If it fails, or
there is no sandbox, or the runner can't be trusted, `launch` raises `Fail` and `hc run` is never called. So scheduled
work stays off too. `shepherdr-task boundary` shows the policy and the proof.

The policy (`boundary.policy`):
1. A root-owned `/etc/shepherdr/boundary.json`, for example
   `{"boundary": "required", "runner": "/usr/local/lib/<setup>/agent-sandbox", "user": "agent", "rw": []}`, wins
   whole: its `rw` is the only extra writable list, and the settings below are not read. Nothing the confined user
   can change turns it off or widens it. If a policy file is there but isn't root's alone, the policy is `required`
   and nothing starts.
2. Otherwise Settings > Machines: `machine.boundary` (`"required"` or `"off"`), `machine.boundary_runner` (a root-owned
   copy of the runner, checked every start: the file and every folder above it must be root's and not writable by
   others), `machine.boundary_user` (the user every start must run as), and `machine.boundary_rw`.
3. Otherwise off: starts are as before. This first change keeps off as the default (see "Later").

**Trust inside the wall (#1041).** Inside bwrap's user namespace root's files show as `nobody`'s, so a worker starting
its reviewer can't check the policy's or runner's owner. Chosen: the launcher checks their owner outside and writes
their mark into the again script; inside, `launch.again_problem` only asks that the policy and runner as read give that
same mark (a change is refused, named), and the script's first step (`_boundary-again`, outside) checks their owner
again before anything starts.
**One rule decides inside (#1083, the third time after #1052 and #1080).** `boundary.carried()` alone says whether an
owner can be asked here: the wall's INSIDE mark and `/` not root's (a kernel fact, so the mark carried outside in an
environment still asks the owner). `boundary.owner_problem` is the only caller of `trusted()`, and no reader takes a
flag (`test_repo.OneOwnerCheck`). Turned down: the INSIDE mark alone (an environment can carry it out of the wall).
A reviewer's read-only view is its own runner at the guard's hop: `hc run -- <view script> …` from a worker starts
that view in place of the worker's script, never inside the worker's writable wall.
Turned down: trusting a file because its owner can't be seen inside, and skipping the check inside (a changed policy
would then be found only by the outside step, whose words nobody reads).
Every reading inside goes through `launch.wall_policy()` (#1072 had asked the owner inside again, so `shepherdr-task
boundary` there said agents can't start): Codex's view (`walled`), `bounded`, a start's worktree check and
`shepherdr-task boundary`, which inside reports whether this agent's own wall still holds (the canaries can't nest).
Inside, a root policy file read as "off" still goes through the wall, where its changed mark refuses it; Settings'
own switch off counts as it does outside.

### Secrets inside the wall (`shepherdr-secret`)

An agent inside the wall uses `list`, `run`, `env`, `ask`, `cancel` and `set` like one outside. Inside, `shepherdr-secret`
can't prove its terminal itself: the wall has its own PID namespace, so `$HC_TERMINAL_ID`'s pids are never among its
ancestors there (the old check refused every call), and the vault may be hidden or read-only. The runner's mark
(`SHEPHERDR_BOUNDARY`) routes the call through the request path another machine's agent already used, with the proof moved
outside:

- The tool makes two pipes (`<nonce>.out` for the answer, `<nonce>.in` for a value it hands over) in a folder of the
  wall's own, its `TMPDIR`, and puts the request on its terminal as a label (`shepherdr.secret.want=<nonce>:<what>`:
  names, never a value).
- Shepherdr's service sees the label and runs `shepherdr-secret serve <terminal>` **outside** the wall. It finds the
  terminal's processes by host pid (`hc get`: its pid and foreground pid, and everything below them in `/proc`), looks for
  one that holds the pipe with that nonce open, and writes the answer into that very pipe, or reads the value out of it
  (`/proc/<pid>/fd/<n>`, so the folder needn't be visible outside). Nobody else's process is answered, whoever put the
  label there: a process of another task's wall holds no pipe of this terminal's tree, so it gets nothing and nothing is
  written. On another machine (an agent user's own core, a linked machine), `serve` has `shepherdr-secret pipe` do that
  step there, outside that machine's wall, over `hc exec`.
- A value never passes a label, an argument, a log or a file: `run` gets it in the command's environment and masks its
  output as before, and `set` writes it into its `.in` pipe and the keeper reads it from there.
- `ask` and `cancel` first have the keeper prove the terminal the same way, and do nothing (no label) when it won't: a
  process that only names another agent's terminal can't open or withdraw its card.
- Only bubblewrap's mark (`SHEPHERDR_BOUNDARY=bwrap`) takes this path. A Mac's `sandbox-exec` has no pid namespace, its
  pids match, and the broker needs Linux's `/proc`, so there it stays on the ancestors check as before.
- `set` from an agent (inside the wall) is for its **own reach only**: its space, its machine, Everywhere, and only from
  stdin (never `--value-file`, never a terminal prompt). Another space or machine is refused by `serve`
  (`agent_scope`). Reviewers get nothing, as before. Outside the wall `set` is as it was (the person's, any scope).

**Turned down:** a pid translation inside (not possible: a PID namespace shows no host pid); a per-terminal nonce bound
into the wall at start (the terminal's id is only known after `hc run` starts it, and any process of the terminal could
read it anyway); a socket the broker listens on (a new daemon, for what a label and a pipe already do); reading the vault
inside (that gives every process of the wall every scope). **Cost:** a request waits for the keeper's service (a few
hundred milliseconds), and with no service running it says so after its timeout (`SHEPHERDR_SECRET_WAIT`, 90 s). What it
leaves as it was: stage 1 stops accidents, not an agent set on escaping (below): a process that can reach herdr-core's socket
can still set a label on any terminal, so it can ask the keeper to answer, but the answer only ever goes to a pipe held by
a process of that terminal. `test/test_secret_wall.py` runs the real command through it, and in bubblewrap's own PID
namespace where bwrap runs.

### Stage 1: as the person, inside the sandbox (no agent user yet)

The restart after the incident runs agents as the person, with `required` and no user. **Stage 1 stops accidents, not
an agent set on escaping.** A test or command that writes outside the task's own paths gets "Read-only file system"
(868's `rm -rf` through a link to `/` is caught that way). But herdr-core's socket is inside the sandbox, because a
worker reports and starts its reviewer through it, and that core is the person's. So an agent can still `hc run`,
`hc send` or `hc keys` something that runs outside the sandbox, as the person:
- `hc run` through the guard's stand-in starts through the runner again, but hc called by its full path, or with
  `SHEPHERDR_BOUNDARY_AGAIN` cleared, does not;
- `hc run --on <machine>` and `shepherdr-task --on` run on that machine, under that machine's own policy, not
  re-wrapped here.

**Stage 2, the agent user with its own core (option B below), is the real boundary.**

### With the agent user (option B)

The interface with the machine's setup is in that setup's own docs. The user `agent` runs its own herdr-core, and Shepherdr
drives it as a machine over a local forced-command SSH link. A task on that machine keeps its list in that machine's
own store, as any remote machine does, so `ready`, `alert`, `tell-assistant` and proof need no new channel. The
agent's `hc` reaches only the agent's own core, never the person's. The setup installs this file root-owned (for
example `/usr/local/lib/<setup>/agent-sandbox`) and writes the policy file with `"user": "agent"`. Inside `agent`, the
sandbox keeps one task from another task's worktree and from the agent's toolchains. The user keeps everything away
from the person.

### Ownership at the grant

`run --own <path>=<token>` checks, right before it wraps, that the checkout it will mount writable still holds
that token in its own git admin folder (`boundary.own_problem`, the same check `launch.own_checkout` makes). It is
in every saved argv (the again script's exec line, a moved terminal's replay), so every start checks the folder it
grants. What is left is the moment between that check and the sandbox's own mount: only someone acting on the
machine at that instant (the person, root) can swap a checkout in it, and they are trusted, as with root changing
the runner or policy files in the middle of one start.

## What a task can't reach (#1175)

Inside the wall a task can't use:
- **Docker (and Podman):** `DOCKER_HOST` is dropped (`DROP_ENV`), and on Linux `/run` is a private tmpfs, so the
  daemon's usual socket is out of reach there. On a Mac the socket (under the home folder) may still answer: the wall
  doesn't guarantee it is out of reach. Builds and deploys that need Docker run outside: the Assistant runs them.
- **Cloud tools that write to the home folder (gcloud, wrangler and the like):** the home folder is read-only inside,
  so a tool that writes its config, logs or token cache there (a sign-in, a token refresh, gcloud's logs) fails. This
  is not credential isolation: the home folder stays readable, and so does a credential file in it or a variable such
  as `GOOGLE_APPLICATION_CREDENTIALS` or `CLOUDFLARE_API_TOKEN` (only `DROP_ENV`'s are dropped), so a call that only
  reads them may work. Keeping the person's credentials from tasks is the agent user's job (option B). A task that
  needs a cloud API asks for a scoped token through `shepherdr-secret`.
- **A sandbox of its own (`bwrap`, `unshare`, a check script that cuts the network with `bwrap --unshare-net`, an
  emulator):** on Ubuntu 24.04 and later, `kernel.apparmor_restrict_unprivileged_userns` is on, and bwrap's own
  AppArmor profile (`bwrap-userns-restrict`) runs everything below it as `bwrap//&unpriv_bwrap`, which denies every
  capability. A nested `unshare -U` gets its namespace but can't write its `uid_map`, and a nested bwrap says "No
  permissions to create a new namespace". A machine without that restriction nests as usual.
- **Chrome's own sandbox:** for the same reason on Linux (seen here: Chrome ends at once, "No usable sandbox"). On a
  Mac, Seatbelt likely can't start inside Seatbelt, so Chrome's helpers never start and headless Chrome waits out
  `SHOT_WAIT` (dmalis/shepherdr#1167): inferred, not yet compared inside and outside Seatbelt on a device.
  shepherdr-artifact's tile picture is never taken with `--no-sandbox` (it draws a page an agent wrote). Inside the
  wall on Linux, when Chrome's own words name its sandbox, it says why there is no picture (`NESTED`); on a Mac it
  still tries, and a wait out to the limit names Chrome's sandbox as the likely cause (`NESTED_MAC`).

When one of `boundary.UNREACHABLE`'s programs fails inside the wall, the guard's stand-in for it (on every agent's
`PATH`, `guard.py`) adds what the wall may be keeping out and says to ask the Assistant once, naming the command. It
runs the real program as asked, says nothing when it works, and does nothing outside the wall. It is written only for
a program that is installed, so `command -v bwrap` finds none where there is none. The words say "may": any failure
gets them, not only one the wall caused. A program called by its full
path, or through `npx`, isn't seen.

**Turned down: letting nested sandboxes through.** A nested sandbox only narrows rights, but the capabilities it
needs are what Ubuntu's restriction takes away from every unprivileged user namespace, to keep their kernel surface
from anything a process can start. Giving them back needs root: a site-local `unpriv_bwrap` rule (every bwrap on the
machine) or an AppArmor profile for the runner's own bwrap, installed by the machine's setup with the agent user
(stage 2). Not a change Shepherdr makes from a task. **Later:** that profile, on the owner's yes; and an "allow this
task cloud tools" switch for deploy tasks (Docker's socket, a named cloud sign-in), shown on the task as such.

**The owner check's words.** Where root's files show as nobody's (a user namespace), `trusted()` says the owner can't
be seen here and needs no change, never "not root's": an agent once read the old words as a file to change the owner
of, and its card asked the person to (the file was root's all along). No Shepherdr words suggest changing an owner
(`test_repo.OneOwnerCheck`).

## What this does not do yet (later)

- **The control socket.** See "Stage 1": the socket is reachable inside, so a task can still start something outside
  its sandbox, as the same user. With the agent user that is the agent's own account. Without it, it is the
  person's. Next: a socket that passes a task only its own verbs (`run` only through the runner).
- **Loopback services.** The network is shared, so 127.0.0.1 services are reachable. The machine's setup filters them for the
  agent user with nftables (`meta skuid agent`).
- **Assistants and coordinators** (`revive.py`, and carry-over of an Assistant) don't go through `bounded` yet. They
  run in the space's own folder. With option B they run as `agent` anyway.
- **Actions from the window** (`--detach`, `link.local_start`) are Shepherdr's own code started by the person, not
  agent code. An agent that runs `shepherdr-task --detach` does so inside its own sandbox.
- **The Mac.** There is no separate user, and reads stay open. Codex's own Seatbelt sandbox can't nest inside ours,
  so Codex runs without it there under `required`, as on Linux (above), with only the wall's write limits. On a Mac,
  keep `off` (and Codex's own sandbox), or run agents in a Linux VM with the agent user.
- **Chrome inside.** shepherdr-browser's Chrome needs a nested user namespace for its own sandbox. Check it on the
  machine before turning `required` on, and never answer with `--no-sandbox` ("What a task can't reach" says why
  it can't nest on Ubuntu or a Mac).
- **The default.** `off` until the agent user and the control broker are in, because `required` on a machine where
  agents run as the person with the person's core gives a wall with a door. The release that turns `required` on by
  default is the owner's call.
- **Task 868's own goal**, an `rm` row in the guard, is a new task on top of this. Its tests use the new `Stand`, and
  `regress_868` stays as the gate's regression.
