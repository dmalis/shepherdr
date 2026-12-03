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
| **1, the owner and its reads** | `owner.py`: the local API on a Unix socket in the store's folder, served by the scheduler behind the switch `task-owner` (off); `tasks` and `find` answered from memory; `task_store`'s reads go through it, and fall back to the files read-only when it is down; only the same Unix user is served; the owner's start rules (always wanted when on, the rollback's fence, one start admitted at a time) | this pull request |
| 2, writes through it | `change` and `archive` served; the CLI's task commands (`list`, `show`, `status` first: they write too, `refresh_sessions`, `back_to_work`, a status line) become its clients; a write with the owner down is refused with words, never done around it; daily backups and the tested `restore`; the "task list busy" count and `list`'s time against layer 1's | next |
| 3, `caller()` | the caller from kernel evidence (below); person-only commands accept only `developer` through the owner | last |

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

## `caller()` (part 3), as settled by the plan

From evidence the caller can't forge, never an argument: the peer's pid from the kernel; herdr-core's terminal that
runs it names `worker:<task>`, `reviewer:<task>` or `assistant:<project>`; else #695's slice 1 ancestry rule
(`caller.py`'s chain): outside herdr-core's family is `developer`, inside it with no agent's terminal, or unreadable,
is `unplaced`. The web adapter is known by the pid in the service's run file and an ancestry outside herdr-core's
family; it says who is behind each request by slice 1's rule. A call over `--on` is never the developer.

## Must-adds and must-keeps, each to its test or its part

| Item | Where |
|---|---|
| Only the owner writes; a CLI write with the owner down is refused | part 2 |
| A caller of another Unix user is refused | `test_task_owner.Socket.test_another_unix_user_is_refused` |
| The socket only its user can open | `Socket.test_the_socket_is_its_users_only` |
| `list`, `show`, `status` from memory; each command's load of the list deleted | reads from memory: `Memory.test_a_read_parses_only_a_list_that_changed`; the commands: part 2 |
| Reads fall back to the files read-only with the owner down | `Client.test_with_the_owner_down_reads_come_from_the_files`, `Client.test_a_read_with_the_owner_down_asks_for_it_once` |
| The switch off changes nothing (the old path pinned) | `Client.test_with_the_switch_off_reads_never_touch_the_socket`, `Start.test_with_the_switch_off_the_old_rule_stands` |
| The owner always wanted when on | `Start.test_with_the_switch_on_the_owner_is_wanted_with_nothing_at_work` |
| The fence: no start while it is up; one start admitted at a time | `Fence` |
| The owner with no user manager and no CLI traffic; the install step starts it before its health check | settled above; wired in part 2 |
| The owner killed comes back (timer, no client); a rollback after writes; daily backup restores | part 2 (the timer, the backup) and the rollback's wiring task |
| `caller()`'s proofs (a worker's terminal is that worker, the data folder's token is never the developer, a process posing as the service is `unplaced`, a person-only command from the developer's shell and refused from an agent's) | part 3 |
| 3d's launch claim saved before a worker starts | part 2, with `start` through the owner |
| The key allocation across lists | done in layer 5's second part (`store.pick_prefix`); the owner keeps it, as the store's writer |
| The archive's down step in the fenced rollback before its switch goes on | the wiring task; `owner.fence` is the fence it uses |

## Numbers

Part 1 changes no flow with its switch off. On, `tasks` and `find` through the owner against the files on layer 5's
200-task, 8 MiB fixture: `Memory.test_a_big_list_reads_faster_from_memory` (the second read parses nothing).
