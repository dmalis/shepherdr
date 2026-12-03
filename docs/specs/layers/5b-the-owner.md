# Layer 5b: the owner

Core rebuild, layer 5b. Part of #844 and #850. Plan: [rebuild.md](../rebuild.md), "Where state lives, and who owns
it" and "Layer 5: The task store (#844)" (5b, `caller()`); [communication.md](../communication.md), "`from` is the
caller". The store it serves: [5-the-task-store.md](5-the-task-store.md). Built with the repo's skills:
**codebase-design** (one module, its interface and the socket as its seam), **tdd** (the API's tests first, through
the socket). No separate design round: the developer chose speed (2026-12-03).

## The word

**The owner:** the one long-running process per machine and channel that writes the task store and answers its
reads. It is the scheduler (`shepherdr-automations`) grown: one process, one supervisor (herdr-core). Code, specs and
the CLI's words say "the owner"; the terminal keeps its name.

## The parts, in order

One task's brief splits 5b in three, each handed in when it is whole (the brief, 2026-12-03):

| Part | What | State |
|---|---|---|
| 1, the owner and its reads | `owner.py`: the local API on a Unix socket in the store's folder, served by the scheduler behind the switch `task-owner` (off); `tasks` and `find` answered from memory; `task_store`'s reads go through it, and fall back to the files read-only when it is down; only the same Unix user is served; the owner's start rules (always wanted when on, the rollback's fence, one start admitted at a time) | merged (#945) |
| 2, writes through it | `change` and `archive` served as named changes; `list`, `show` and `status` its clients; a write with the owner down refused with words, never done around it; daily backups and the tested `restore` ([Writes](#writes-part-2), [Backups](#backups-part-2)) | #961 |
| 3, `caller()` | the caller from kernel evidence ([below](#caller-part-3)); `restore`, the first person-only command through the owner, accepts only `developer` | #966 |
| **The wiring task** | the install step's pieces: the per-minute timer, `--ensure` before the health check, the fenced rollback with its down steps ([below](#the-wiring-the-install-steps-pieces)) | this pull request |

`list` and `show` are not part 1's: both save while they read (a refreshed session, a task back at work), so moving
them before the writes would make the owner a second writer beside the CLI's. They move with part 2.

## The interface (`shepherdr_task/owner.py`)

- **The API:** JSON over HTTP/1.1 on `STORE/.owner.sock` (the standard library's `asyncio` server, so the zipapp stays
  dependency-free), one request per connection, versioned under `/v1`:
  - `GET /v1/health` → `{"api": 1, "pid", "hash"}`: who answers, and the code it runs.
  - `GET /v1/tasks?scope=<folder>&archived=1` → `{"tasks": [...]}`: `task_store.tasks`, from memory.
  - `GET /v1/find?id=<key>` → `{"task": … or null}`: `task_store.find`, from memory.
  - A refusal (`Fail`: a key two lists hold, a key without its list's prefix) is `400 {"error": words}`; an unknown
    route `404`; anything else `500`, the owner kept running.
- **From memory:** `owner.Memory`, a storage-port adapter beside `JsonFiles` and `MemoryLists`: each list is parsed
  once and kept with its file's stamp (inode, size, modification time to the nanosecond); a read stats the files and
  parses again only one whose stamp changed. Until part 2 moves the writer in, the CLI still saves the lists, so the
  stamp is how memory learns of a save; from part 2 the owner's own saves update it. A list's archive changes its
  `archive_len`, so the list's stamp covers its archive too (5-the-task-store.md, "Committed with the list").
- **The client:** `owner.call(path, params)` → the answer, or `owner.Down` (no socket, nobody listening, no answer
  within its time). `task_store.tasks` and `find` with no storage given ask the owner when the switch is on and this
  process isn't the owner, and read the files read-only when it is down (no lock, nothing writable: the read-only
  sandbox check holds). In the owner, they read its memory.
- **Who may connect:** the socket is mode 0600 in the user's store folder, and the owner checks each connection's
  peer from the kernel (`SO_PEERCRED` on Linux, `LOCAL_PEERCRED` on macOS): another Unix user is refused, and so is a
  peer the kernel can't name (fails closed). Part 3 turns the same evidence into `caller()`.
- **The switch:** `task-owner` in `everywhere.plugins_on` (`base.plugin_opted_in`), as layer 5's archive. Off: no
  socket, every read as before (pinned). On: the scheduler serves the socket, and reads ask it.
  **Not in Settings yet:** part 1 moves no command a person runs, so there is nothing to turn on for; part 2 lists
  it in `service/next.ts` `PLUGINS` (`offByDefault`) once `list` and `show` read through it.

## Writes (part 2)

- **A change crosses as a name, never as code.** `task_store.change(task_id, fn)` with no storage and the switch on
  sends the owner `POST /v1/change {"id", "change", "args", "wait"}`; `fn` must be a `task_changes.Change(name,
  **args)`. The owner looks the name up in `task_changes.CHANGES` and runs it through the same `task_store.change`
  on its memory (the store's writer, `store.Store`, under the list's lock). `task_changes.py` is the owner's whole
  write vocabulary: `progress` (status), `sessions` (a read found an agent's new session), `back_to_work` (a Ready
  task's agent at work again), `archived`. A command that moves its write into the owner adds its change there; part
  3 gives each change the callers it accepts. A plain function with the switch on is refused with words. Turned
  down: sending the whole command to run in the owner (stdout, cwd and module state are the process's, and the
  owner's threads share them), and a field diff of a list read without its lock (a decision made on a stale read
  would be saved over a newer one; a named change checks its precondition on the list as it is when saved).
- **Archive** is the named change `archived` (`task_store.archive`); `POST /v1/restore {"name"}` is
  `backups.restore` in the owner.
- **Answers:** 200 `{"task": saved}`; a refusal 400 with its words; a busy list 409 (`store.Busy`, "Not saved: busy,
  try again"); a save that failed or wasn't confirmed 500 with `"saved"` (`durable.NotSaved`, `NotConfirmed`); a
  route an older owner doesn't know 404, said as "Not saved: the running owner is older".
- **With the owner down, a write is refused** (`owner.WriteDown`, "Not saved: the task owner isn't running on this
  machine, so nothing was changed. It is being started now: run this again in a moment."), and the owner is woken.
  It is never saved here around the owner. **An answer lost after the change was sent** is `NotConfirmed`: it may
  have been saved, so it is never said as refused ("look with shepherdr-task show before running it again").
- **`status`** reads the list here without its lock, checks the task is at work (its words as before), and sends
  `progress`; the owner checks again on the list as it is. A busy list (`STATUS_WAIT`) keeps the line aside as before
  (`store.queue_progress`), and the list's next holder puts it on.
- **`list` and `show`** open the list as a plain read (no lock, `task_records.read_here`), and what they learned
  goes to the owner as named changes (`task_records.learned`: `sessions`, `back_to_work`), where it can: as the
  "try" read today, a busy list or an owner down leaves it for the next read, and the read goes on.
- **Off** (the default), every command reads and saves as before: pinned by
  `Writes.test_with_the_switch_off_a_change_writes_the_files_as_before` and the commands' own tests.
- **Not yet through the owner:** the ~40 other places that open `store.Store` to save (start, ready, accept, the
  scheduler's tick, …) still save under the list's lock in their own process. Each moves as a named change with its
  module's part or rebuild; **the switch stays off and out of Settings until they have** (one writer per record:
  rebuild.md). `list`, `show` and `status` read the list file here, read-only: the same bytes the owner wrote, not
  its memory; reading them from its memory is a follow-up.

## Backups (part 2)

- **Where:** `task-backups/` in the channel's state folder (`owner.state_path`), outside the store a rollback swaps.
  One folder per backup, `<YYYYMMDD-HHMMSS>-<why>`, with every task list and its archive (`store.backup_files`: the
  list read whole first, its archive after it, so the copy holds the committed part the list names) and a
  `manifest.json` of each file's SHA-256. Written as `<name>.partial`, synced, then renamed: a copy cut short is never
  listed. The 7 newest are kept.
- **When:** the owner's round (`owner.keep`) takes one when the newest is a day old (`backups.daily`); one that
  fails is said in its terminal and the round goes on. Behind the switch.
- **Whole or refused:** a list or a named archive that can't be read fails the backup (said in the owner's
  terminal), and nothing older is pruned: a copy missing a list never pushes the last whole one out.
- **Restore** (`shepherdr-task restore <name>`; with no name it lists them), all or nothing refused before
  any write:
  - every file checked against its manifest (a damaged backup restores nothing);
  - each list against the store now (`store.restore_lists`): a path that holds another folder's list now (a folder
    renamed, another made at its old path), a folder's list that moved, or a key another list holds, each refuse
    the whole restore with words;
  - then every list's lock is taken, the store as it is then kept as a backup of its own (`before-restore`, so a
    restore is undone by restoring that one, and nothing is saved between the two), and each list put back: its
    archive under a new name first, synced, then the list naming it, with a revision past the one it replaces and
    its next number never lower (a key is never given twice). The old archive file stays for a reader of the list
    before.
  - A list made after the backup stays as it is; `.task-keys` is never put back (a prefix claimed since stays
    claimed). With the switch on it is the owner's write (`task_store.restore`).
  - **The person's only** (`backups.person_only`): refused from an agent's terminal by its process ancestry
    (`caller.agent_caller`, fail closed), in the CLI and again in the owner by its caller's pid from the kernel.
    Part 3's `caller()` replaces it (and with it the developer's own Herdr shell counts as theirs, #844's
    must-keep; until then a restore is run from a terminal outside Herdr).

## The wiring (the install step's pieces)

The install step's own pieces (the Assistant, 2026-12-03), built after part 2 merged:
- **The per-minute timer** (`bin/shepherdr`, `install_owner_timer`): every install writes `shepherdr-owner.timer`
  and its oneshot `shepherdr-owner.service` (systemd user units: on boot, then each minute) or the launchd agent
  `dev.shepherdr.owner` (`StartInterval` 60), each running the installed `shepherdr-task scheduler --ensure` with
  `SHEPHERDR_OWNER_TIMER=1`. **Behind the switch:** with `task-owner` off that run starts nothing (pinned), so the
  timer changes nothing until the switch goes on; an older CLI after a rollback ignores the variable and runs
  today's rule. On the real home it is enabled where a user manager answers (`systemctl --user show-environment`,
  launchd always); with none, the install says so and the owner comes back on the next `shepherdr-task` call. A
  scratch root gets the files only. The units are not in the install record's files (an older installer would
  delete them and leave the timer dangling); uninstall takes them away by name.
- **`scheduler --ensure` before health** (`tools/sync/install.py`, `health_result`): Stable's health runs the
  installed `shepherdr-task scheduler --ensure` before its checks, so the scheduler line reads the owner started on
  the installed code; a channel's health already does (`channel_core.scheduler`). With the switch off, `--ensure` is
  today's rule.
- **`wake()` off the read's path:** a client that finds the owner down starts `scheduler --ensure` as a detached
  process (its own session, no output) and goes on; the read is never held by the start.
- **The fenced rollback with its down steps** (`tools/sync/down.py`, called by `install.rollback` before its
  checkout). The store's layout is `store.LAYOUT` (2: the archive); a tag's is read from its `store.py` (`LAYOUT = n`,
  else 2 when it has `read_archive`, else 1), and `store.DOWN[n]` is the step from layout n to n-1 (2:
  `fold_archive`). Rolling back to a lower layout:
  1. **Said before anything is fenced** when a layout between has no down step: the rollback is refused, nothing moved.
  2. **Only when the store may hold the newer layout** (a list names an archive, or the archive's switch is on): else
     there is nothing to fold, and the rollback is today's. **Only the live install's own** (not a channel's, its own
     task; not a scratch root's, whose rehearsal keeps the real HOME, so this process's store isn't the site's: the
     review's blocker).
  3. **Fence, then stop every writer, never trusting it to stop:** `owner.fence`; the service's unit stopped and waited
     for (live Stable only); the owner's terminal killed, its pid waited for, then killed by signal; still alive, the
     rollback stops (the fence lifted, the service started again, nothing moved). While fenced no save sets a task
     aside (`store.archive_on`), so the update's own writes keep the folded layout.
  4. **Stage and count:** every list and its archive copied to `rollback-staged/` in the state folder, each list under
     its lock from the very bytes its checksum is taken of (a save after it is seen at the swap: the review's
     blocker), each down step run on the copies, then the target tag's own `store.read_list` (its code from `git archive`, in a scratch folder)
     reads the staged lists: each list's task count and checksum (its tasks by id) must equal the live store's as
     the installed code reads it (list and archive). A mismatch stops the rollback, nothing swapped.
  5. **Journal and swap:** `rollback-journal.jsonl` in the state folder gets the plan (every list and its census),
     then per list "swap <name> <staged sha>" synced before the rename and "swapped <name>" after. Each list is
     swapped under its lock, and only if its live bytes are still the ones staged (a write since stops the rollback;
     a list swapped already is readable by both codes). Then "done". The live archive files stay where they are,
     named by no list (a copy, never read).
  6. **After a crash** (the rollback resumed, its fence still up): a swap the journal names is finished by the
     checksum at the list's path (there already: marked; else the staged copy put in place), the lists not yet
     swapped are swapped, and the whole store is read again by the target's reader against the plan's census. With
     no swap begun, the staging is undone and done again.
  7. **Then the tag changes** (the update to the baseline), and only then `owner.unfence` and the journal removed;
     health's `--ensure` starts the owner on the baseline's code. A rollback that ends broken leaves the fence up
     with the journal, for the person (the tag never changed past a half-swapped store).
  The archive's switch opens only after this lands (`store.ARCHIVE_READY`, its own change).
- **The owner killed comes back:** `test_task_owner.OwnerComesBack` proves what the timer runs, on a real throwaway
  herdr-core (`SHEPHERDR_REAL_CORE=1`): the owner killed (herdr-core leaves a shell), then the timer's command brings it
  back; with the fence up it starts nothing, and lifted it starts it again. The systemd or launchd unit itself is
  never installed by a test (it would be the real home's): `test_install` checks the files it writes.

## Starting the owner

- **Wanted wherever Shepherdr is installed, when on:** `ensure_scheduler` no longer says "nothing at work here, no
  scheduler needed" with the switch on: the owner holds state whether or not work runs (rebuild.md). Off, today's
  rule stands.
- **A client starts it:** a read that finds the owner down runs `ensure_scheduler` once, quietly, then reads the
  files for this call; the next call finds it up.
- **The rollback's fence:** `owner.fence(why)` writes the `rollback` mark in the channel's state folder
  (`owner.state_path`), confirmed on disk (a folder sync that fails raises, and the rollback stops); while it is up,
  `ensure_scheduler` starts nothing and says why. `owner.unfence()` lifts it. The rollback's wiring (layer 5's own
  task) calls them; nothing does yet. **Never in the store's folder:** the rollback swaps that folder for its staged
  copy, and a mark inside it would go with the old one and let a start through (the review's blocker,
  `Fence.test_starts_stay_refused_across_the_stores_swap`).
- **One start admitted at a time with the fence:** `ensure_scheduler`'s look-and-start holds `owner-start.lock` in the state folder, and
  `fence` takes the same lock before it writes the mark: a start already admitted finishes before the fence is up,
  and one that comes after sees the mark (`Fence.test_a_start_admitted_before_the_fence_finishes_first`). Then the
  rollback stops the owner and waits for it to exit (the wiring task's).
- **The owner with no user manager and no CLI traffic** (a must-add, settled here): herdr-core runs it with `--keep`,
  which leaves a shell when the program is lost. Every install sets up a per-user timer each minute where a user
  manager exists (systemd user timer, launchd `StartInterval`) that runs `scheduler --ensure`; with no user manager,
  the owner comes back on the next CLI call of any kind (every `shepherdr-task` call is a client) or the next start of
  herdr-core's channel, which `shepherdr doctor` and the install step check. Part 2 wires the timer into the install;
  a machine with neither a user manager nor any call is idle by definition, and nothing waits on it.
- **The install step starts the owner before its health check** (a must-add): `scheduler --ensure` runs before the
  health check reads `.scheduler.json`; install health (layer 4) already reads the scheduler's record, which is the
  owner's.

## `caller()` (part 3)

`caller.caller(pid=None)` -> `developer`, `worker:<task>`, `reviewer:<task>`, `assistant:<project>` or `unplaced`,
from evidence the caller can't forge, never an argument:
- **The process chain from the kernel** (`caller.chain`: `/proc`, the pid and each parent up to pid 1, pid 1
  included, with each one's environment where it can be read). In the owner, the pid is the peer's, from
  `SO_PEERCRED`. A pid outside the kernel's first pid namespace (a sandbox, a container) has ancestors the walk
  can't see, an agent among them, so its chain can't be read: `unplaced` (review of part 3: a sandbox's agent ran
  as pid 1, which the walk had skipped).
- **A herdr-core terminal counts only when its root process is one of the caller's ancestors:** the terminal ids
  the chain's environments name (`HC_TERMINAL_ID`) are only where to look; herdr-core's record of each (`hc get`)
  gives its root pid, which must be in the chain. So a process that names another terminal (an Assistant's) is
  still its own terminal's. The terminal's labels name the agent (`caller.role_of`): `shepherdr.role=coordinator`
  is `assistant:<its space>`, `reviewer` with `shepherdr.task` is `reviewer:<task>`, `shepherdr.task` alone is
  `worker:<task>`; a helper, a shell or any other terminal is `unplaced`.
- **No such terminal:** outside herdr-core's family and every agent's CLI (slice 1's `agent_caller`) is the
  developer's own shell, `developer`; under them (an `env -i`, a command another machine sent over herdr-core's
  link), or with ancestry that can't be read, `unplaced`. A call over `--on` is never the developer.
- **The developer's own Herdr shell is `unplaced`** (the Assistant, 2026-12-03, over #844's must-keep): herdr-core
  records nothing about who opened a terminal that a process can't set. A shell the app's drawer opens carries
  `shepherdr.shell` (service/shells.ts) and no parent, but `hc label` sets any label and `hc run --no-parent` leaves
  no parent, so an agent could make the same. **The herdr-core gap**, on #844: a record of the client that created
  a terminal (an attached person's client, not `hc run` from another terminal), written by herdr-core alone; with
  it, `role_of` gives that shell `developer` and #844's must-keep is met. Until then the developer runs a
  person-only command from a terminal outside Herdr.
- **Through the owner:** `restore` accepts only `developer` (`backups.person_only`, in the CLI and again in the
  owner by the peer's pid). The other person-only commands (accept, `reviewed --go-ahead`, settings overrides) keep
  `overrides.kind` until they move into the owner as named changes; `test_repo.CallerGuard` keeps the old rule from
  gaining users, and only `caller.py` reads another process's environment to tell who calls.
- **Not yet:** the web adapter (the service's run-file pid and slice 1's rule per request) and each named change's
  accepted callers; each comes with the command that moves.

## Must-adds and must-keeps, each to its test or its part

| Item | Where |
|---|---|
| Only the owner writes; a CLI write with the owner down is refused | `test_task_owner.Writes` (served, refused when down, only named changes, busy, not saved, not confirmed); the commands: `Commands` (a real owner process; the list never locked here). The other writers: each with its module, before the switch goes on |
| A caller of another Unix user is refused | `test_task_owner.Socket.test_another_unix_user_is_refused` |
| The socket only its user can open | `Socket.test_the_socket_is_its_users_only` |
| `list`, `show`, `status` through the owner | their writes: `Commands`; their reads are of the file here, read-only (memory: a follow-up) |
| Reads fall back to the files read-only with the owner down | `Client.test_with_the_owner_down_reads_come_from_the_files`, `Client.test_a_read_with_the_owner_down_asks_for_it_once` |
| The switch off changes nothing (the old path pinned) | `Client.test_with_the_switch_off_reads_never_touch_the_socket`, `Start.test_with_the_switch_off_the_old_rule_stands` |
| The owner always wanted when on | `Start.test_with_the_switch_on_the_owner_is_wanted_with_nothing_at_work` |
| The fence: no start while it is up; one start admitted at a time | `Fence` |
| The owner with no user manager and no CLI traffic; the install step starts it before its health check | the timer: `test_install.Install.test_the_owner_timer_runs_ensure_each_minute`, `test_task_owner.Timer`; `--ensure` before health: `install.health_result` (`test_tools/test_install`'s rollback test sees it after the fence lifts) |
| A daily backup restores | `test_task_backups` (every list and its archive back, the store before it kept, a damaged backup restores nothing, one a day, the 7 newest kept, through the owner) |
| The owner killed comes back (timer, no client); a rollback after writes | `test_task_owner.OwnerComesBack` (a real throwaway herdr-core, `SHEPHERDR_REAL_CORE=1`: killed, the timer's command brings it back; fenced, it doesn't); `test/tools/test_down.Rollback.test_the_rollback_after_writes_takes_every_task_to_the_older_reader`, `Crash` |
| `caller()`'s proofs: a worker's terminal is that worker whatever it passes; a person-only command from the developer's shell and refused from an agent's | `test_caller` (11, and checked live from a worker's terminal, naming the Assistant's), `test_task_backups.test_a_restore_from_an_agents_terminal_is_refused` |
| The data folder's token is never the developer; a process posing as the service is `unplaced` | the web adapter, with the service's move into the owner |
| #844's must-keep: the developer's own Herdr shell counts as theirs | waits on the herdr-core gap above (a record of who created a terminal); until then `unplaced` |
| 3d's launch claim saved before a worker starts | with `start` through the owner (its named change), before the switch goes on |
| The key allocation across lists | done in layer 5's second part (`store.pick_prefix`); the owner keeps it, as the store's writer |
| The archive's down step in the fenced rollback before its switch goes on | `test/tools/test_down` (staged, counted by the older reader, journalled, a crash between two swaps finished, a writer that won't stop, a list written after staging never swapped over); `test/tools/test_install.Outcomes.test_a_rollback_across_the_archive_folds_it_under_the_fence_before_the_tag_changes`; the guard `test_repo.OwnerGuard.test_only_the_rollbacks_down_step_fences_and_runs_a_down_step`. The switch itself opens in its own change |

## #945's follow-ups, done here

- `Memory` tries a list that failed to read again on the next request (it is no longer kept until its file changes).
- `/v1/health` reports the hash taken when the owner started (`Server.hash`), never hashing the code per request.
- `Memory.lists` and `store.store_files` share one discovery (`store.list_paths`).
- `wake()` starts `scheduler --ensure` detached, off the read's path (the wiring task).

## Numbers

Part 1 changes no flow with its switch off. On, `tasks` and `find` through the owner against the files on layer 5's
200-task, 8 MiB fixture: `Memory.test_a_big_list_reads_faster_from_memory` (the second read parses nothing).
