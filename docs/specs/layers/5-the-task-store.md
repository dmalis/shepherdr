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
| 5, the rollback's down step wired | The install step's rollback by tag runs `store.fold_archive` with the fence, the staged copy and the journal (rebuild.md, "Which way") | built with 5b's wiring (`tools/sync/down.py`, 5b-the-owner.md "The wiring"); **the archive switch goes on in its own change after it lands** (the Assistant, 2026-12-03) |
| 5b, the owner | The scheduler serves the interface on a Unix socket; `caller()`; the CLI becomes its client; daily backups and restore | its own note: [5b-the-owner.md](5b-the-owner.md) |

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
- **The switch:** `task-archive`, Settings › Plugins › Task archive (`service/next.ts` `PLUGINS`), **on by default**
  and off in `everywhere.plugins_off` (`base.plugin_off`), a plugin switch until 3c, as rebuild.md says. Opened by #1140:
  the install step's rollback runs the down step (the review found the switch could be turned on before a rollback
  could recover it, and the wiring landed with 5b), `store.ARCHIVE_READY` is `True` (kept as a constant a test or a
  stand-in for a tag with no down step holds `False`), and each item #844 left has its fix and test (below). Default
  on, not off, because the archive is what keeps a list under its bound (one repo's list was 15.5 MB against 4 MB) and
  what it does is undone whole: `fold_archive` on every rollback, `ArchiveOpens`'s count of every task, and the switch
  itself. **Off**, nothing moves: the old behaviour, pinned. Off after on, nothing more moves and every reader still
  reads the archive, and a removal is still recorded: the old path reads what the new one wrote (rebuild.md, "Keeps
  one writer per record"). **Closed under a channel's root** (Shepherdr Insiders): its rollback runs no down step yet
  (`tools/sync/install.py` returns before folding a channel's lists), so its store keeps every task live until that
  path folds it (a follow-up; the review of #1140 found it).
- **What leaves:** on a save, an archived Done task archived at least a day ago (`SET_ASIDE_AFTER`), with nothing the
  news pass still owes for it (`news.owes`: a run's told words, a failed accept command, a merge queue notice, a closed
  ask's notices: it reads them off the task in its list) and no open task in its list waiting after it. Hand-archived
  open tasks stay: their readers (the queue's stall words, the archive pass's bring-back) read them in the list.
- **Where:** a JSON Lines file in STORE, `.archive-<12 hex>.jsonl`, named in the list (`"archive"`): a list that moves
  (a renamed folder) keeps it with no file move. One line per set-aside record, `{"task": …}`; an id's last line wins.
  **A removed task** (`shepherdr-task rm`: the record leaves its list) leaves the archive too: the save that sees it
  gone (`Store.settle_archive`: ids the open held in the list that are no longer there and still have a line) writes
  the archive again without it under a new name (`Store.rewrite_archive`: synced whole, then the list names it, then
  the old file is removed), with the switch on or off. So no reader, old or new, sees a removed task or an old record
  of an edited one, and the file is in the one format the install tag before this reads: no line only this version
  understands. A write that fails fails the save (`NotSaved`: nothing changed, the task still there), never a removal
  lost behind a saved list. Turned down: a `{"gone": id}` line (the first build: the previous reader ignores it, so a
  rollback brought the removed task back, the review's blocker) and a layout 3 with its own down step (a format change
  for what a rewrite does in the old one).
- **Committed with the list:** the list keeps the archive's committed end (`"archive_len"`), and only that much of the
  file is the archive. A save writes past it (`durable.append`, which first cuts whatever lies there: a write never
  committed, or a torn line), syncs the file and its folders, checks its size (a zero-byte or short write is never a
  save), and only then saves the list with the new end and without the records, in one replace. So:
  - a failed write keeps the task in the list;
  - a list save that fails, or a crash before it, leaves the old end: the new lines are never read, the record stays
    the last saved one (in the list, or the archive's earlier line), and the next write cuts them and writes again;
  - **the live list wins** over an archive line for the same id.
  Turned down: a plain append read to its end (the review's two blockers: a retry counted on a copy whose sync had
  failed, and a refused save's record became the one read).
- **A change to a set-aside task** (`Store.find` by key or title, `task_store.change`) brings it back in the list,
  where it is saved; still set aside, it leaves again as a new line. A title is matched over the list and its archive
  at once, so an exact title set aside wins over part of a live one's. `Store.released()` keeps a task the caller holds
  when the save before it sets that task aside.
- **Readers of archived tasks read both:** `task_store.tasks(archived=True)` and `find` (the port's
  `lists(archived=True)`, `edit(…, bring=n)`), `Store.find` (by key or title), `Store.archived_tasks()` and
  `archived_count()` (`list --archived` and its count), `queues.ext_state` (a task after an unmerged archived one
  still waits), `feedback_tie.tasks_here`, and the service's read (`core/tasklists.js` `CHANGES_PY` puts each list
  back together, reading only the committed end; every archive change changes its list's `archive_len`, so the
  list's stamp is enough). Where python3 is missing, `READ_CHANGES` sends each archive whole as a file of its own and
  `changedLists` puts it back with its list (`asideOf`, the same rule); an archive too big to send or shorter than its
  list says (or is missing) makes that list "can't be read", never a smaller one: the last whole read of it stays. The Herdr panel's read (`READ_PANEL`) is gone (#1021
  deleted it with `READ_LISTS`), so that half of the review's item does not hold. A scoped read (`tasks(folder)`) finds
  a list by the rule the Store opens by (`store.belongs_to`: its path and id, or its own id when it moved), so a folder
  renamed and not yet written is found, and a folder that isn't the one a list records (another repo or plain folder
  made at the old path, or one whose id was lost) never gets its list, as the Store refuses it (`other_repo_words`).
  A list's old folder that now holds another repo, or a plain folder with another id, counts as gone
  (`moved_here`), so the renamed folder still finds its list. `wait-for` reads through the archive too.
- **The down step:** `store.fold_archive(path)` puts the archive back in the list under its lock, saved and confirmed
  whole, then removes the file: what the install tag before it reads. Cut short, the list and its archive are as they
  were, and it runs again. The rollback runs it (the fence, the staged copy, the journal: `tools/sync/down.py`, 5b).
  `ArchiveOpens` proves the way back: a list past `LIST_BOUND` shrinks on its next save, and folding back returns every
  record whole, none lost or doubled.
- **The bound:** `LIST_BOUND`, 4 MiB (half herdr-core's 8 MiB cut, #820): a save past it says so on stderr, and is
  never refused. A 200-task list of over 8 MiB reads in well under 2 s (`SizeBound`).
- **What the bound's warning says** (Auto-archive Done tasks): what fills the list and what will happen to it, never
  a switch the person can't see. Its archived tasks: "stay in it while Task archive is off (Settings › Plugins)" while
  `archive_on()` is false, else "leave the list a day after they're archived". Its Done tasks not yet archived: how many, the
  folder's **Archive after (days)** (`tasks.archive_after`, read with `settings_for`, as the archive pass reads it)
  and the day the first is due, or "never archived: Archive after is off". It names the setting by its words and key,
  changed through the Assistant: the web app's Settings has no row for it yet. It names Settings › Plugins › Task
  archive only when that is what holds the archived tasks. Turned down: a second archiving rule in the store (the
  archive pass, `archive.py`, stays the one place Done tasks are archived).
- **Archive after (days)'s default is 3** (was 7): at this repo's pace a week's Done tasks alone filled the list.
- **What the pass keeps back** (`archive.archive_day`, the one rule the warning reads too): a Done task the person
  unarchived (`unarchived_by: "you"`, set by `shepherdr-task unarchive`, cleared when they archive it again), one an
  open task in its list waits after (`store.waited_on`, the set-aside's own rule), and one whose follow-up is still
  offered. The warning counts these apart ("N more Done tasks stay: …") and gives no day for them.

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
- **A list that names its folder's id is that folder's only** (`store.at_its_path`, the review's seventh blocker,
  fixed on the Assistant's call): a fresh folder made at a renamed folder's old path gets a list of its own, the
  renamed folder keeps its list even with its old path back, and the fresh folder's saves never write over the stored
  id (an id is written only into a list without one). The cost, turned down as rarer: a folder whose id is lost (a
  copy without its extended attributes, a restore from backup; on macOS a folder made again) gets a new, empty list,
  and the old one stays in the store unread. A repo's list keeps its rule (`other_repo_words`).
- **Ids kept on a re-add** (layer 2): a folder moved away and back keeps its list, key and ids. A list file that was
  deleted is not a re-add: its numbers are gone with it (a lost save, not this part's).
- **A list from before stored prefixes** reads by its folder's own key in `task_store` (`prefix_of`), as the Store
  does, never `None-1` (#933's follow-up).

**States:** `store.TaskState` (a `str` enum: todo, scheduled, queued, running, ready, done, failed), the words on disk.
The store's own files (`store.py`, `task_store.py`, `archive.py`, `task_records.py`) compare through it, held by
`TaskStoreGuard`; `test/closed-sets-raw.json` loses their raw compares. The other files' compares move to it with
their modules' rebuilds (the outcome is the generated `ResultOutcome`, used where a module reads a result).

## Waiting its turn (`shepherdr_task/kept_writes.py`)

Feedback 773e63ec31 and 264a7a4466 (2026-12-03): `ask`, `answer` and `alert` said "Not saved: busy, try again" dozens
of times a day, up to six times in a row, while `status` in the same moment was kept; every agent wrapped them in retry
loops by hand.

- **Who held the list** (sampled live from `/proc/locks` on the 14 MB shepherdr-dev list, 7 minutes): every `status`
  held it ~6.2 s, reading its agents from herdr-core (`hc ls`, ~3 s each on a busy core, twice) inside the lock, past
  ask's 5 s wait; the scheduler's round held it up to a minute, ~13 s of each 25 s waiting on `hc ls` per Working task
  (`stopped_pass`) and ~8 s in Python over the list. Fixed here: `status` and `stopped_pass` read herdr-core before the
  lock or after it. **Not yet:** `tick_turn`'s per-task reads (merges, GitHub, `hc ls` for Ready and Working tasks)
  under the folder's lock, and `list`'s, are the next to move out.
- **The wait:** `durable.Lock` backs off with jitter (SQLite's busy handler, PostgreSQL's `lock_timeout`): 50 ms first,
  half again each try, up to 1 s apart, each jittered down to half. An agent's `ask`, `answer` and `alert` (as the CLI
  runs them, `kept_writes.run`) wait their turn `TURN_WAIT`, 60 s; the person's and the app's `APP_WAIT`, 20 s (the
  app stops a command at 30 s); the same commands run in-process by another (the landing's take-back) keep 5 s, so no
  caller holds its own list for a minute while it waits on another.
- **Kept past it:** the command raises `kept_writes.Missed` where it refused, nothing of it saved; `run` writes the
  command, its arguments (its folder resolved), the caller's terminal variables, folder and labels to
  `STORE/.kept/<id>.json` (private; the file and its folders confirmed on disk, else refused as before, never said
  kept) and starts `shepherdr-task _kept <id>` in its own session, with those variables and folder, before it says
  "kept" (`queued` in its JSON, as status's). A replay whose terminal says other labels now, or can't say, is refused,
  never run as another caller (the person, for one). That process claims the record by a rename,
  runs the same command with a long wait until it lands or is refused for its own reason (kept as `<id>.refused.json`,
  logged), then lets it go. The scheduler's round and the tick start again a record whose process is gone.
- **Done once:** one live process's claim; a command run again after its save (a crash before the record went) is one
  each already takes twice: ask runs with the wait id it was told and finds itself asked; an alert with its id (its row
  keyed `alert:<id>`); a hand-up or a take-back without `--wait` on the waits it saw (pinned), never one that replaced
  them meanwhile; an answer finds its wait answered; a person card is one per question. A hand-up whose own list was
  free but a sibling's busy is kept too (the siblings done on replay), where the person's gets the old "hand it up
  again".
- **Not yet (follow-ups from the review):** `wait-for` doesn't know a kept ask until it lands, and a replay of an answer
  that had landed before a crash is logged as refused (the answer itself went once).
- **One writer:** the kept write is the same command through the same `Store`; turned down: the next holder applying
  it, as a kept status line is (`Store.take_progress`), which would copy an ask's or an answer's checks and sends.

Tests: `test/test_busy_list.py` (a long holder waited out; the backoff; kept past the wait and done once; two kept
writes at once; a dead process's record restarted by the tick, a live one's left; the person refused after a shorter
wait; status and `stopped_pass` read herdr-core with the list let go).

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
| The review's blockers fixed (round 1, not reviewed again) | `test_a_write_whose_sync_failed_is_written_again_before_the_task_leaves`, `test_a_refused_save_of_a_task_set_aside_keeps_its_last_saved_record`, `test_an_exact_title_set_aside_wins_over_part_of_a_live_one`, `test_a_task_with_news_still_to_tell_stays_in_the_list`, `test_a_task_held_across_a_release_keeps_what_is_changed_after`, `test_the_switch_does_nothing_before_the_rollback_runs_the_down_step`, `test_a_fresh_folder_at_a_renamed_ones_old_path_never_takes_its_list` |
| A zero-byte copy never a save (#599) | `test_a_zero_byte_write_is_never_taken_for_a_save`; a torn line: `test_a_torn_last_line_is_left_out_and_the_next_write_starts_clean` |
| The down step; the rollback after writes | `test_the_down_step_folds_…`, `test_a_down_step_cut_short_loses_nothing`; wired into the install step's rollback: its own task, before the switch goes on |
| The key allocated under one lock across lists (#933's follow-up) | `Keys.test_two_new_lists_opened_at_once_never_get_one_key` |
| A rename keeps tasks visible; ids kept on a re-add (layer 2) | `Keys.test_a_renamed_plain_folder_keeps_its_tasks_and_keys`, `test_a_folder_moved_away_and_back_keeps_its_ids`, `test_a_new_folder_where_one_was_deleted_never_takes_its_list` |
| The size bound | `SizeBound.test_a_list_past_its_bound_says_so` |
| The state enum (layer 2) | `States`, `TaskStoreGuard.test_the_stores_own_files_compare_a_tasks_state_through_its_enum`; the outcome is the generated `ResultOutcome`; the other files' compares move with their modules |
| #820's 8 MiB case | kept: `core/tasklists.test.js` and `memory_ports.MemoryCore`'s cut; `SizeBound.test_a_200_task_8_mib_list_reads_fast` |
| 3d's launch claim saved before a worker starts; a retried start reconciles it | the open problems' part ([below](#the-open-problems-from-the-feedback-page)): `test_task_launch_claim` |
| "Task list busy" counts, `list` and a thin client's start against layer 1 | 5b, where the owner changes them |
| `caller()`, the owner's starts and the fence, backups | 5b |

## The open problems from the Feedback page

The triage of 2026-12-03 (`docs/specs/feedback-triage-2026-12-03.md`, problems 35 to 37; 34, the busy refusal, is its
own task) and #844's "Must-keeps from the Feedback page". Checked against main first; each row is tied to the task
that fixed it (`shepherdr-task feedback --fixed-by`).

| Row | What | Where |
|---|---|---|
| a85f87e2ee | `list` left archived tasks out without a word in its JSON and with `--all` | `task_records.left_out`: every list it reads carries `not_shown` ("24 archived tasks not shown: list --archived shows them"), said in the text too, `--all`'s included. `test_task_schedules.Next32.test_list_says_how_many_archived_tasks_it_leaves_out` |
| bf62be784f | Tasks › Now filtered to one project, or with no task at all, looked empty while a list couldn't be read (#820's warning showed only on Everything's line) | the service marks a list's warning (`list: true`, `service/model.ts`); Tasks › Now names each above the list in every filter and view, and above "No tasks yet" (`UnreadLists`, `web/plugins/tasks/client.tsx`). It can't be closed: the tasks are still missing. `views.test.tsx`, `list-reads.test.ts` |
| 52e6cbc1bd | 3d's must-keep: a worker started before its task, worktree and claim were saved | `launch_claim.py` (below) |
| 5ba7474f33 | a worker's address read as a slot | fixed on main by layer 10d part 4 (#990: `caller.task_of`, `fan_send.agents_of` reads `shepherdr.task.space`) |
| d34559d655 | two first saves got one key | fixed by part 2 (`store.pick_prefix`, #941). Its second item, the guard's write bypass, is left (below) |
| b50ae619c1 | the fence's folder sync, starts refused across the swap, one list discovery | fixed in 5b (#945: `Fence.test_a_mark_that_cant_be_confirmed_on_disk_raises`, `test_starts_stay_refused_across_the_stores_swap`; #961: `store.list_paths`) |

**The launch claim** (`launch_claim.py`, one module): right before the worker's `hc run`, after its brief,
`begin()` saves and confirms `launching: {id, at}` with what the start decided (its worktree, branch and start, its
folder's start commit, its space, the brief's frozen settings), the task keeping the state it had (To do, or Queued
with its plan) until the launch is recorded; a save that fails starts nothing. The worker's terminal is labelled
`shepherdr.launch=<id>`, and the save after the launch drops the claim. A launch that fails with nothing started puts
the task back as it was (its new worktree kept, its setup owed) and saves it. Before any new launch (`begin()`, so a
start and the queue alike) an older claim's terminal is looked up by its label, whatever its screen shows: live, it is
adopted (Working, its review gate on, its agent recorded) and nothing starts again; gone, the claim stays marked looked
at and the new start keeps what the first saved (an in-place start's commit stays in review); herdr-core not answering
keeps the claim and starts nothing. The scheduler's pass adopts a worker a dead command left on a task that isn't
queued (`tick.claimed`). Turned down: 3d's "launching" state (one more reader of every running task) and the first
build of this part, which saved the task Working before its launch (the review: a crash there stranded a queued
task's plan, and an adopted worker lost its review gate and space). With the owner on (`task-owner`, off), the
claim's save moves into the owner's named start.

**Left, named on #844, closed by #1140** (the archive opened with them): part 2's review majors (c44e9539ee) and
the guard's gap, each with a test that failed before its fix:
- *a new list claiming an older list's effective key:* `prefixes_in_use` counts a list's key (its stored prefix, else
  its folder's own, `Store.prefix`'s rule): `ArchiveOpens.test_a_new_list_never_takes_an_older_lists_key`;
- *the service showing an old archived record after an edit, a removed archived task still findable:* one fix, the
  archive rewritten without a removed task, above: `ArchiveOpens` (removed, removed after unarchive, switch off, the
  previous reader's view of the file, a write that fails) and `core/tasklists.test.js`;
- *a scoped read missing a renamed folder before its first write:* `store.belongs_to`, used by `task_store.tasks`:
  `ArchiveOpens` (renamed, a fresh folder, a new repo at the old path of a renamed one);
- *the Herdr panel's and the no-python3 read's archived tasks:* the panel's read no longer exists (#1021); the no-python3
  read sends and merges the archives, and a missing, short or over-large one keeps the last whole read of that list and
  names it: `core/tasklists.test.js`. A list whose archive passes the read's 7 MiB cap on a machine with no python3
  shows as "can't be read" (never partial; chunked reads are a follow-up: shepherdr-task needs python3, so that
  machine can't have written it);
- *the one-writer guard's write bypass:* `test_repo.TaskStoreGuard.test_a_task_list_or_its_archive_is_written_only_by_the_store_whatever_the_call`
  reads the code's syntax for any write, move or removal whose path names a list or an archive, or a local set from one
  (and has its own check that it sees each form).
Still outside this change (a follow-up, none needed to open the archive): about 25 modules read a list file directly
(`read_list` or `store_files`: `needs`, `tick`, `queues`, `merged_sweep` and others) and see only live tasks. The
set-aside rule is what keeps that safe (an archived Done task a day old, owed no news and waited on by no open task is
what leaves); none of them was audited one by one here, and each is to move to `task_store` as the rebuild reaches it.

## Numbers and the ratchet

Part 1 changes no flow's path (the same Store saves the same lists), so layer 1's numbers stand; the guard and the
interface are new. The ratchet goes down: the one helper replaces each file's own lock-and-rename lines.

Part 2, with its switch off, changes one step of a flow: a new list's first task takes the keys lock once. With it on,
a save that sets tasks aside appends once and reads its archive once. The archive's new path stands beside the old
one (`mods/tasks` about 580 code lines above the rebuild's starting numbers, within its budget) until the switch-over
deletes the in-list archived rows' readers.
