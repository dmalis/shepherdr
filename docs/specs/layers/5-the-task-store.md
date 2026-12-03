# Layer 5: the task store

Core rebuild, layer 5. Part of #844 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 5: The task store (#844)" and
"Storage". Built with the repo's skills: **codebase-design** (one module, a port and its two adapters), **tdd** (the
interface's table first, run over both adapters), **deprecation-and-migration** (each direct call's removal, held by a
guard). No separate design round: the developer chose speed (2026-12-03).

## The parts, in order

The plan names 5 and 5b. Layer 5 alone touches every file that keeps a record, the service's reader and the web
app's Archived row, so it lands in four pull requests, each whole on its own (the Assistant's call, 2026-12-03):

| Part | What | State |
|---|---|---|
| **5, one writer** (this one) | The one lock and the one whole-file write; the writes that skipped them (#734) go through them; the store's interface over a storage port, its JSON and in-memory adapters; the guard | this pull request |
| 5, the archive | Archived tasks leave the live list for a JSON Lines archive beside it (#821, redone narrowly); `find` reads both; the service's reader and the down step for the install's rollback; behind its switch, off | next |
| 5, keys and states | Rename-safe keys (a renamed plain folder never hides its tasks), ids kept on a re-add (from layer 2), the size bound, the `TaskState` and outcome enums replacing those words' raw compares | after |
| 5b, the owner | The scheduler serves the interface on a Unix socket; `caller()`; the CLI becomes its client; daily backups and restore | last |

## The interface (`shepherdr_task/task_store.py`)

- `tasks(scope=None, storage=None, archived=False)`: the tasks of every list, or of one folder's, as read now. Set
  aside ones only when asked.
- `find(task_id, storage=None)`: the task with this key (`HAT-4`), set aside or not; `None` when there is none.
- `change(task_id, fn, storage=None, wait=30)`: `fn(task)` changes it in place under its list's lock, and the list is
  saved and confirmed (store.Store's save) -> the task as saved. Refused rather than lost: `fn` raising, a missing
  task, a list busy past `wait` (`store.Busy`, "Not saved: busy, try again"), a save that failed
  (`durable.NotSaved`, `NotConfirmed`) each leave the list as it was, or say it wasn't confirmed.
- `archive(task_id, storage=None, by="you")`: `set_archived`, through `change`. The record's rule (`set_archived`) is
  the one `archive` and the archive pass (Archive Done after) both use now.
- Every task returned is a copy, with `ref` and `folder` beside its fields.
- **The storage port:** `lists()` (every list, as read now, no lock) and `edit(prefix, fn, wait)` (fn on the list
  under its lock, then saved). Adapters: `task_store.JsonFiles` (the files under STORE, written only by
  `store.Store`) and `MemoryLists` (`test/memory_ports.py`: busy lists and failed saves as data).
- Reads take no lock and never make or need the lock file: a store folder nobody may write to still reads (AGENTS.md's
  read-only sandbox check). `Store` no longer opens the lock file for a plain read.

**Why a port over today's Store, not a new writer.** The plan's rule is one writer per record. `store.Store` already
is that writer (its confirmed save, #599; its kept status lines; analytics and start-after on save), and about 100 call
sites open it. `JsonFiles.edit` opens it, so the interface adds no second write path; callers move onto the
interface module by module, and 5b serves the same four calls from the owner. Turned down: a fresh store class beside
Store (two writers of one file while callers move) and moving every caller now (the whole engine in one change).

## The one lock and the one write (`shepherdr_task/durable.py`)

- `durable.Lock(path, wait=None, read_only=False)`: an exclusive lock, `wait` None (as long as it takes), 0 (once) or
  seconds; `held`, `take()`, `release()`, `close()`, a `with`. `read_only`: a sandbox that can't write the lock file
  opens it to read, and says `writable` False.
- `durable.write(path, text, sync=False, keep_mode=False, private=False, encoding=None)`, `durable.write_json(path,
  data, sync=False, **dump)`: the whole file through a temp beside it and a rename; nothing left behind on a failure.
  `sync` syncs the file and its folder (a write someone is told of); a task list's confirmed save stays
  `durable.replace` (#599).
- `durable.move(src, dst)`: a file renamed over another in one step (a claim, a `.bak`, a rotation).
- **Deleted:** the direct `fcntl` and `os.replace` calls in the engine's files, `store.open_lock`, `store.sync_dir`,
  `rename._held`, `rename._list_lock` (rename now takes `store.lock_path`, the store's own rule), `rename._write`.
- **Left, named in the guard:** `layout.py` (the layout migration's own lock, journal and link swaps, step by
  step), `task_tmp.py` (a shared lock, also taken from a shell line) and `machines.py`'s `INSTALL` (a script sent to
  another machine to run there, as a string). The guard's counts only go down.

## The guard (`test/test_repo.py`, `TaskStoreGuard`)

- No file of `shepherdr_task` but `durable.py` calls `fcntl` or `os.replace`, beyond the counts it lists.
- A task list's confirmed save (`durable.replace`) is called only from `store.py`, and from `rename.py`'s migration,
  which runs over another install's store before any Store can open it.

## Must-adds and must-keeps, each to its test or its part

| Item | Where |
|---|---|
| #734: a save made while the rename update runs is kept (under the store's lock) | `test_rename.SaveMeanwhile` (kept, now through `store.lock_path` and `durable.Lock`) |
| Every write under the store's lock; two writers can't interleave | `test_task_store.Files.test_two_writers_never_interleave` |
| A failed save loses nothing; refused rather than lost; a refusal fn raises keeps nothing; a key two lists hold is refused | `Table.test_a_refusal_the_store_would_save_on_keeps_nothing_of_the_change`, `Files.test_a_key_two_lists_hold_is_refused_and_both_kept`, `Table.test_a_save_that_fails_is_refused_with_words_and_the_list_kept`, `test_a_change_that_fails_saves_nothing`, `test_a_busy_list_refuses_the_change_and_keeps_the_list` (both adapters) |
| Reads take no lock, need nothing writable (#841) | `Files.test_reads_take_no_lock_and_need_nothing_writable`, `test_task_records.ReadOnlyStore` (kept) |
| `find` across live and archive | `Table.test_find_finds_a_task_set_aside_too`, `test_archive_sets_a_task_aside_and_find_still_finds_it` (the archive file: the archive part) |
| The one write: whole or not at all, modes kept | `OneLockOneWrite` |
| #599's confirmed save, its revision | `Files.test_a_change_is_on_disk_with_its_confirmed_revision`, `test_task_records.TaskListSaveSeams` (kept) |
| Hundreds of done tasks end small and every reader finds each; #821; #826's review's failure cases; a zero-byte copy never a save; the down step and its rollback | the archive part |
| A rename keeps tasks visible; ids kept on a re-add (layer 2); the size bound; the state and outcome enums (layer 2) | the keys and states part |
| #820's 8 MiB case | kept: `core/tasklists.test.js` and `memory_ports.MemoryCore`'s cut; the archive part adds the 200-task, 8 MiB list's read time |
| "Task list busy" counts, `list` and a thin client's start against layer 1 | 5b, where the owner changes them |
| `caller()`, the owner's starts and the fence, backups | 5b |

## Numbers and the ratchet

This part changes no flow's path (the same Store saves the same lists), so layer 1's numbers stand; the guard and the
interface are new. The ratchet goes down: the one helper replaces each file's own lock-and-rename lines.
