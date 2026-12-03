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
| **5, one writer** | The one lock and the one whole-file write; the writes that skipped them (#734) go through them; the store's interface over a storage port, its JSON and in-memory adapters; the guard | merged (#933) |
| **5, the archive, keys and states** | Archived tasks leave the live list for a JSON Lines archive beside it (#821, redone narrowly), behind its switch, off; every reader reads both; the down step. Keys picked under one lock across lists; rename-safe plain folders (ids kept when a folder comes back); the size bound; `TaskState` in the store's own files | merged together, on the Assistant's call (2026-12-03): [below](#the-archive-keys-and-states-part-2) |
| 5, the rollback's down step wired | The install step's rollback by tag runs `store.fold_archive` with the fence, the staged copy and the journal (rebuild.md, "Which way") | its own task: **the archive switch goes on only after it lands** (the Assistant, 2026-12-03) |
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

## The archive, keys and states (part 2)

Built test first (`test_task_store`: `Archive`, `Keys`, `States`, `SizeBound`, and the `Table` rows for a task set
aside, over both adapters); the store's own words are in `store.py`'s section comments, which say what was turned down.

**The archive** (store.py, "the archive"; #821 redone narrowly, after #826 was held):
- **The switch:** Settings › Plugins › Task archive (`task-archive`, `offByDefault`, kept in `everywhere.plugins_on`;
  `base.plugin_opted_in`). A plugin switch until 3c, as rebuild.md says. **Off** (the default), nothing moves: the old
  behaviour, pinned. Off again after on, nothing more moves and every reader still reads the archive: the old path
  reads what the new one wrote (rebuild.md, "Keeps one writer per record").
- **What leaves:** on a save, an archived Done task archived at least a day ago (`SET_ASIDE_AFTER`: the news pass,
  which reads an archived task's closed ask or untold notice in its list, has long told it) with no open task in its
  list waiting after it. Hand-archived open tasks stay: their readers (the queue's stall words, the archive pass's
  bring-back) read them in the list.
- **Where:** a JSON Lines file in STORE, `.archive-<12 hex>.jsonl`, named in the list (`"archive"`): a list that moves
  (a renamed folder) keeps it with no file move. One line per set-aside record, `{"task": …}`; an id's last line wins.
- **The order, so nothing is lost:** the record is appended and confirmed (`durable.append`: synced with its folders,
  and its size checked, so a zero-byte or short write is never a save), then the list is saved without it (the
  Store's confirmed save). A failed append keeps it in the list. A list save that fails after the append leaves it in
  both, read once: **the live list wins** over its archive line. A torn last line is read as not there, and the next
  append starts on a line of its own.
- **A change to a set-aside task** (`Store.find`, `task_store.change`) brings it back in the list, where it is saved;
  still set aside, it leaves again as a new line. `Store.released()` keeps a held task the save before it set aside.
- **Readers of archived tasks read both:** `task_store.tasks(archived=True)` and `find` (the port's
  `lists(archived=True)`, `edit(…, bring=n)`), `Store.find` (by key or title), `Store.archived_tasks()` and
  `archived_count()` (`list --archived` and its count), `queues.ext_state` (a task after an unmerged archived one
  still waits), `feedback_tie.tasks_here`, and the service's read (`core/tasklists.js` `CHANGES_PY` puts each list
  back together; every archive change changes its list, so the list's stamp is enough).
- **The down step:** `store.fold_archive(path)` puts the archive back in the list under its lock, saved and confirmed
  whole, then removes the file: what the install tag before it reads. Cut short, the list and its archive are as they
  were, and it runs again. Wiring it into the rollback (the fence, the staged copy, the journal) is its own task, the
  switch's precondition.
- **The bound:** `LIST_BOUND`, 4 MiB (half herdr-core's 8 MiB cut, #820): a save past it says so on stderr, and is
  never refused. A 200-task list of over 8 MiB reads in well under 2 s (`SizeBound`).

**Keys** (store.py, "keys"):
- **Picked under one lock across lists:** `pick_prefix(claim=True)` under `.task-keys`'s lock, kept in
  `STORE/.task-keys` (`{prefix: folder}`, JSON with no `.json` name, so no list reader takes it for a list) before a
  key with it is said or saved. A new list claims its prefix at its first task (`Store.claim()`, from `new()` and the
  save). Fixes #933's follow-up: two first saves in two folders both got AO-1. Turned down: holding the keys lock to
  the new list's first save (held across a command, and a nested open waits on itself).
- **Rename-safe plain folders:** a folder outside git gets an id, `folder_id` in its list, like a repo's `project_id`
  (SHEP-141): on Linux the extended attribute `user.shepherdr.id` (no file in the folder, moved with it, gone with
  it), where Python can't set one (macOS) the file system's id, which APFS never reuses. A renamed or moved folder
  finds its list, with its prefix and numbers, so it never shows an empty list instead (`Keys`). Turned down: the
  inode on Linux (ext4 gives a deleted folder's to the next folder made: `test_a_new_folder_where_one_was_deleted…`)
  and a marker file in the folder (the developer's files are theirs). A file system without user attributes keeps a
  plain folder by its path, as before.
- **Ids kept on a re-add** (layer 2): a folder moved away and back keeps its list, key and ids. A list file that was
  deleted is not a re-add: its numbers are gone with it (a lost save, not this part's).
- **A list from before stored prefixes** reads by its folder's own key in `task_store` (`prefix_of`), as the Store
  does, never `None-1` (#933's follow-up).

**States:** `store.TaskState` (a `str` enum: todo, scheduled, queued, running, ready, done, failed), the words on disk.
The store's own files (`store.py`, `task_store.py`, `archive.py`, `task_records.py`) compare through it, held by
`TaskStoreGuard`; `test/closed-sets-raw.json` loses their raw compares. The other files' compares move to it with
their modules' rebuilds (the outcome is the generated `ResultOutcome`, used where a module reads a result).

## The guard (`test/test_repo.py`, `TaskStoreGuard`)

- No file of `shepherdr_task` but `durable.py` calls `fcntl` or `os.replace`, beyond the counts it lists.
- A task list's confirmed save (`durable.replace`) is called only from `store.py`, and from `rename.py`'s migration,
  which runs over another install's store before any Store can open it.
- A list's archive is written only by `store.py` (`durable.append`, the `.archive-` name).
- The store's own files compare a task's state through `TaskState`, never its raw word.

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
| Hundreds of done tasks end small and every reader finds each; #821 | `Archive.test_hundreds_of_done_tasks_end_small_and_every_reader_finds_each` (300 set aside: the list under 1/20 of its size; find, `Store.find`, `archived_tasks`, the count, `ext_state`, feedback ties); the service: `core/tasklists.test.js` "puts a list's archive back with it" |
| #826's review's failure cases | a failed write erasing a record: `test_a_failed_archive_write_keeps_the_task_in_the_list`, `test_a_list_save_that_fails_after_the_archive_write_loses_nothing`; a repo move deleting the only copy: `test_a_moved_folder_keeps_its_archive` (the archive is never moved); a task waiting on an unmerged archived one: `test_a_task_something_still_waits_on_stays_in_the_list`, `ext_state` above; saved answers and notices untold: `test_a_task_archived_lately_stays_until_its_news_is_told`; an older store: `test_the_down_step_folds_the_archive_back_for_the_previous_reader` |
| A zero-byte copy never a save (#599) | `test_a_zero_byte_write_is_never_taken_for_a_save`; a torn line: `test_a_torn_last_line_is_left_out_and_the_next_write_starts_clean` |
| The down step; the rollback after writes | `test_the_down_step_folds_…`, `test_a_down_step_cut_short_loses_nothing`; wired into the install step's rollback: its own task, before the switch goes on |
| The key allocated under one lock across lists (#933's follow-up) | `Keys.test_two_new_lists_opened_at_once_never_get_one_key` |
| A rename keeps tasks visible; ids kept on a re-add (layer 2) | `Keys.test_a_renamed_plain_folder_keeps_its_tasks_and_keys`, `test_a_folder_moved_away_and_back_keeps_its_ids`, `test_a_new_folder_where_one_was_deleted_never_takes_its_list` |
| The size bound | `SizeBound.test_a_list_past_its_bound_says_so` |
| The state enum (layer 2) | `States`, `TaskStoreGuard.test_the_stores_own_files_compare_a_tasks_state_through_its_enum`; the outcome is the generated `ResultOutcome`; the other files' compares move with their modules |
| #820's 8 MiB case | kept: `core/tasklists.test.js` and `memory_ports.MemoryCore`'s cut; `SizeBound.test_a_200_task_8_mib_list_reads_fast` |
| 3d's launch claim saved before a worker starts; a retried start reconciles it | kept: the start gate's own tests; this part changes no start's save (the same Store saves the same list) |
| "Task list busy" counts, `list` and a thin client's start against layer 1 | 5b, where the owner changes them |
| `caller()`, the owner's starts and the fence, backups | 5b |

## Numbers and the ratchet

Part 1 changes no flow's path (the same Store saves the same lists), so layer 1's numbers stand; the guard and the
interface are new. The ratchet goes down: the one helper replaces each file's own lock-and-rename lines.

Part 2, with its switch off, changes one step of a flow: a new list's first task takes the keys lock once. With it on,
a save that sets tasks aside appends once and reads its archive once. The archive's new path stands beside the old
one (`mods/tasks` about 580 code lines above the rebuild's starting numbers, within its budget) until the switch-over
deletes the in-list archived rows' readers.
