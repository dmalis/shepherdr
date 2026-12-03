# Layer 7: alerts, then the outbox

Core rebuild, layer 7. Part of #831 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 7: Alerts, then the outbox
(#831)" and "Storage"; design: [communication.md](../communication.md) (G1, slices 3 and 4) and
[deep-modules.md](../deep-modules.md) (Needs: the record, where it is stored, one way in). Built with the repo's skills:
**codebase-design** (one module over a storage port and its two adapters, as layer 5's), **tdd** (the interface's table
first, over both adapters), **deprecation-and-migration** (expand, then contract: the reader before the writer). No
separate design round: the developer chose speed (2026-12-03).

## The parts, in order

| Part | What | State |
|---|---|---|
| **7, alerts as rows** | Alerts as durable Needs rows: `need_rows` (`raise_need`, `clear_need`, `open_needs`) over a storage port; the reader (the service shows rows beside the old label, always); the writer (every `shepherdr.alert` writer and the machine's own alerts raise rows) behind the switch, off | merged (#940) |
| **7, the outbox** | The conversation store (SQLite): the scoped repository, its migrator and change log, the outbox and `deliver`/`state`, every message an envelope, one real Delivery write through a reader; the store's backup and its down step; part 1's follow-ups, so `alert-rows` can go on | [below](#part-2-the-outbox) |
| 7, contract | The `shepherdr.alert` label and its writers deleted, the switch gone, the guard at its final count | last, once Insiders proved the switch on |

## Part 1: alerts as rows

### Why rows, and why here

Today four writers share one `shepherdr.alert` label on a terminal, last writer wins (Feedback 4b5aa9627a: the memory
guard, the restart notice and Triage all write the scheduler's one label), the words live only in the label, and a
process with no terminal can only raise the machine's own kind. deep-modules.md puts a need with no task "in the same
store's `needs.json`, under the same lock", read by the service with that machine's task lists, which is where
[Where it is stored](../deep-modules.md#where-it-is-stored-and-why) and the plan's "alerts as durable Needs rows" meet.

- **The file:** `STORE/.need-rows.json` on each machine (not `needs.json`: analytics already keeps a `.needs.json`, the
  times a task's Needs you began, in its own folder; one word per thing), `{"v": 1, "needs": [row, …], "overflow": {...}}`. A dot file, as
  `.news.json` and `.machine-alerts.json`, so it is never a folder's task list (`is_task_list` needs `folder` and
  `tasks`). Written whole (`durable.write_json(sync=True)`: a confirmed save) under its own lock
  (`durable.Lock(STORE/.need-rows.lock)`), only by `need_rows.py`.
- **Turned down:** herdr-core documents (deep-modules.md's "What herdr-core already offers"): versioned and
  compare-and-set, but kept by the core, not on the machine's disk with its task lists, and lost with the core's state
  folder; a row a crash or a core restart can lose is not durable. The conversation store (SQLite) for alerts now: it
  is part 2's, and an alert is not a conversation (deep-modules.md keeps non-conversation needs with their sources).
  When part 2 lands, needs a conversation raises go there; alerts stay here.

### The interface (`shepherdr_task/need_rows.py`)

- `raise_need(need, storage=None) -> row`: a source says something needs someone. `need` holds `source` (one of
  `alert`, `machine`, `triage`), `why` (the title, one line), `body` (the words, whole), and optionally `id` (the
  source's own key: the same key raised again updates that row's words and counts one more, `count`; never a second
  row), `task`, `tasks`, `terminal`, `role`, `about`, `waits`, `restart`. Without an `id` a new one is minted
  (`n<12 hex>`, random: two machines never mint the same one by chance, and the service names a remote row by its
  machine too). Two raises at once are two rows: the read and the write are under the lock.
- `clear_need(id, how, note="", storage=None) -> row or None`: the source says it is over (`answered`, `settled`,
  `moved-on`, `gone`, `cleared`). The row stays, closed, with its `outcome` (`how`, `at`, `note`). None: no open row
  with that id. Clearing twice changes nothing.
- `open_needs(storage=None) -> [row]`: every open row, newest first, read with no lock (a read-only sandbox reads too).
- **The storage port:** `load()` (the file's data, no lock) and `edit(fn)` (fn on the data under the lock, then saved
  whole and confirmed; fn raising saves nothing). Adapters: `need_rows.NeedsFile` (the real one) and `MemoryNeeds`
  (`test/memory_ports.py`: a failed save as data).
- **Refused rather than lost:** a save that fails (`durable.NotSaved`) raises with words, the file as it was; a
  writer never starts from an empty file over one it couldn't read or parse (refused, the file left for a person);
  a folder sync that fails after the rename is `durable.NotConfirmed` (written, a crash may still lose it).

### No clock acts on a row

Rows leave only by `clear_need`, never by age, by their terminal ending or by their task's state (#642, #663; the
developer's decision 4 on #774). What the page shows stays a display rule: today's `alertStands` (fresh for 15 minutes,
or while its task waits on you; a terminal that ended is "ended") is read over a row as over a label, unchanged.
- **The bound is a count, said on screen:** at most `OPEN_MAX` (100) open rows per machine. Raising one past it closes
  the oldest one-off row (`source` `alert` or `triage`, no key of its own) with `how` `overflow`, and adds one to the
  file's `overflow` (`count`, `since`, `why`): the service shows it as one bell line, "N older alerts set aside here",
  with its count and cause (#634's lesson: the notice is outside what was cut). Rows a source keeps by key (the memory
  guard, the restart notice, a machine's titled alerts) are never set aside, nor is the row just raised: with no
  other one-off left, the bound is passed rather than a new alert lost. Closed rows keep the newest `CLOSED_KEEP`
  (200), by count.
- **Who clears each:**

| Writer today | Source, id | Cleared by |
|---|---|---|
| `shepherdr-task alert` from an agent's terminal (`needs.cmd_alert`) | `alert`, minted; `terminal`, `role`, `task` | its agent, `shepherdr-task alert --clear <id>`; else it stays open (shown by the display rule) |
| `shepherdr-task alert --task` (a hand-up) | `alert`, minted; `waits` | its waits' own record, as today (the row is history only, as the label was: `waits` keeps it out of push) |
| `shepherdr-task alert` from no terminal (`machine_alert.raise_alert`) | `machine`, `ident(title)` | `--settled "<title>"` (`machine_alert.settle`) |
| The memory guard (`tick.memory_guard`) | `machine`, `memory` | memory back under (`tick.clear_memory_alert`) |
| The restart notice (`revive.cut_alert_pass`) | `machine`, its cut's id; `restart` | none still stopped (`cut_alert_pass`) |
| Triage (`triage.alert`) | `triage`, minted | `--clear <id>`; else open, shown by the display rule |

### The switch: `alert-rows`, off

A plugin switch until 3c (rebuild.md, "Every layer has these"): `alert-rows` in `service/next.ts` `PLUGINS`,
`offByDefault` (Settings › Plugins, kept in `everywhere.plugins_on`), read in Python by `base.plugin_on`.
- **Off (the default):** every writer writes the label as today. Nothing writes `.need-rows.json`.
- **On:** every writer above raises and clears rows instead. **One writer per record:** a writer that raises a row
  writes no label; a switch moves the writer, never adds one.
- **The reader is not switched:** the service always reads rows beside the labels ("the reader ships before the
  writer"). So with the switch turned off after rows were written, they still show, and the sources still clear them:
  each clear path clears both a row with its id and the label it wrote when off. A keyed writer that writes its
  label again (the switch off) clears its own row in the same step, so the newest words show, never an older row's.

### The reader (the service)

- `core/tasklists.js`: `READ_CHANGES` and `READ_LISTS` carry `.need-rows.json` whole beside the lists (it is small: the
  bound above), "=" when unchanged; `changedLists`/`readTaskLists` return `needs`, that machine's rows. One read for
  every machine, here and linked, as the task lists are; a machine that can't be read keeps its last rows, as its
  lists.
- `service/model.ts` keeps each machine's rows; `push.ts` `agentAlerts` maps each open row to the alert shape a label
  gives (`id`, `at`, `title`, `body`, `task`, `notify`, `ended` by its terminal, `machine`, `ops`, `restart`, `waits`),
  beside the labels, so the bell, push, toasts, the glance and the task row show it unchanged. A remote row's id is
  `<machine>/<id>`. Each is told once: its push key is its id (`alert:<id>`), and `alerted.json` keeps what was sent.
- `actions.restartAll` finds a restart row as it finds the label.
- **Not in this part:** the Herdr window's own toasts (`lib/inbox.js` in the window's mods, outside this repo) read
  labels only; with the switch on, an alert shows in the page, the bell and push, not as a Herdr-window toast. Named
  for Insiders' check before the switch goes on.

### Down step and rollback

Part 1 adds one file and changes no existing layout. The reader's install tag is the rollback target (rebuild.md):
rolled back to it with the switch on, rows still show and clear. Rolled back past it, `.need-rows.json` is ignored and
the labels return as the writers' path: no store is converted, so no down step; the switch is turned off first.

### The guard (`test/test_repo.py`, `NeedRowsGuard`)

- Only `need_rows.py` names `.need-rows.json` among shepherdr_task's files.
- `shepherdr.alert` is written (an `hc label` of it) in no file beyond today's count; part 3 takes it to zero.

### Must-adds, each to its test or its part

| Item (#831) | Where |
|---|---|
| Two alerts at once both survive | `test_need_rows.Table.test_two_raises_are_two_rows` (both adapters), `Files.test_two_processes_raising_at_once_both_survive` |
| Alerts from any local process, with no terminal | `test_need_rows.Cli.test_an_alert_from_no_terminal_is_a_row` |
| The alert's words in the durable row | `Table.test_the_words_are_kept_whole`; `Files.test_a_row_is_on_disk_when_raise_returns` |
| No row dropped by age or terminal state | `Table.test_rows_leave_only_by_clear`, `service/alert-rows.test.ts` (an ended terminal's row still listed) |
| Each told once | `service/alert-rows.test.ts` (two rows, two pushes; read again, none) |
| One pending item keeps a count of what overflowed, shown with count and cause; survives the cap (#634, upstream #1657) | `Table.test_past_the_bound_the_oldest_one_off_is_set_aside_and_counted`; the reader's bell line in `alert-rows.test.ts` |
| Two pending at once, one with no terminal, beside the old label | `alert-rows.test.ts` |
| A switch moves the writer, never adds one; off reads what on wrote | `test_need_rows.Switch` |
| A failed save refused with words, nothing half kept | `Table.test_a_save_that_fails_is_refused_and_keeps_nothing` |
| A held message reports to its sender; "told" after the commit, a pending row never overwritten (#642, #644, #663); "no live Assistant reachable" held and visible; ids across machines minted by `deliver`; the space in the envelope; the kinds, marks and states enums | part 2 (the outbox) |
| Delete the label and its writers | part 3 |

## Follow-ups from the review round

All four are built in part 2 ([Part 1's follow-ups](#part-1s-follow-ups-so-alert-rows-can-go-on)).
- The service marks an alert told (`alert-ledger.ts`) before its push and bell row are written: a restart between
  them tells it never. Today's ledger, for labels and rows alike; "told only after the commit" is part 2's outbox.
- The rows ride in the task-list read's 8 MiB cap: 300 rows at the largest body can pass it. Budget them apart.
- The bell keeps 7 days: an open row older than that is in the row file and the page's toasts, not the bell.
- The guard's count for `needs.py` includes the new `--clear` of a label; count raises and clears apart.

## Numbers and the ratchet

Part 1 adds a file to each task-list read (bounded: at most 100 open and 200 closed rows) and no new process; layer
1's flows stand. The ratchet: the new module adds lines; the label's writers stay until part 3.

## Part 2: the outbox

Communication.md's Delivery, its first slice (task D, slice 4): every message recorded as an envelope before its first
try, with one mark per recipient, in the conversation store. Layer 7's live proof stops at the durable write and a
reader (rebuild.md): typing into an agent stays today's path until layer 9's send gate.

### The store (`shepherdr_task/outbox.py`)

- **The file:** `STORE/.conversations.db` on each machine, SQLite through Python's `sqlite3`: the rollback journal,
  `synchronous=EXTRA`, foreign keys on, a bounded busy timeout. A dot file beside the task lists, local disk only. Only
  `outbox.py` names it and opens it to write (the guard); the service never writes it.
- **Its tables (version 1):** `messages` (the id, its kind, act, sender, space, `re`, `made`, the envelope as canonical
  JSON, its print, when it was recorded, its revision), `marks` (one per message and recipient: state, since, cause,
  evidence) and `changes` (the change log: `seq`, kind, subject, revision, at; pointers only, no payload).
- **The migrator:** numbered steps in `outbox.py` (the zipapp carries `.py` files only), each applied in one
  transaction with its `PRAGMA user_version`. A store a newer Shepherdr wrote is refused with words, never written.
- **The storage port:** `connect(write)` gives a connection. Adapters: `outbox.DbFile` (the real file; a read opens it
  read-only and makes nothing, so a read-only sandbox reads too, and a missing store reads as empty) and
  `MemoryConversations` (`test/memory_ports.py`: the same schema in memory, a commit that fails as data).

### The interface

- `deliver(id, kind, to, body="", re=None, *, sender, payload=None, made=None) -> record`: one envelope checked against
  the contract (its schema, its kind's act, who may send and receive it: `Contract.envelope_refusal`, the same checks
  `Conversations.take` runs, now shared), then recorded with a `pending` mark per recipient and one change row, in one
  transaction, before any try. Refused before a row is written: `Refused(reason)`, a `kinds.json` refusal.
  - **The same id again is the same message:** the same print returns the record and writes nothing; another print is
    refused `same-id-other-print`. So a retry by any caller is safe, and a later writer never overwrites a pending row.
  - **The id:** given, a natural key (`question:<task>:<ask id>`); none, `deliver` mints one on the first send,
    `<machine>.<UUIDv7>` (`protocol/`'s `minted` id): never the same on two machines, and a retry passes it back.
  - **The sender** is the caller check's answer, a required argument, never a field of the message.
  - **The space** is stamped by `deliver`, from the space it resolved the recipient in (a task's address: its task's
    space; a project's: the project), as the caller check stamps `from`. It travels in the envelope (`space`), outside
    the print: a retry after a task moved is still the same message.
- `state(id) -> record or None`: the envelope with every recipient's mark, its since, cause and evidence.
- `mark(id, recipient, state, cause=None, evidence=None) -> record`: one recipient's mark moves, in its own
  transaction, after the try it records ("told only after the commit"). Marks move forward only: `taken`,
  `withdrawn` are final, `typed` never goes back to `pending` or `held`; a move the table refuses is `Refused`.
- `changes(after) -> {"rows", "seq", "reset"}`: the change log after a cursor; a cursor past the log's end or before
  its oldest kept row reads `reset` (read the records again). The log keeps 7 days or 100,000 rows, whichever is first;
  a message never leaves with it (G2: no row leaves the outbox by age).
- `backup(dest)`: SQLite's online backup (`Connection.backup`) into a temp file beside `dest`, synced, then renamed;
  `restore(src)` the same way back. After a restore, a reader whose cursor is past the restored log reads `reset`.
- After each commit `deliver` and `mark` touch the scheduler's wake file (`start_after.WAKE`), the one local wake.

### The switch: `outbox`, off

`outbox` in `service/next.ts` `PLUGINS`, `offByDefault`, read by `base.plugin_on`.
- **The one real flow: a worker's typed ask** (`shepherdr-task ask`, "one question, its answer, one recipient"; `shepherdr_task/ask_outbox.py`, the outbox's side of it, apart from `ask_wait.py`'s old path so that file keeps no enum import beside its old words). On,
  the ask is recorded as a `question` from `worker:<task>` to `assistant:<space>` under `question:<task>:<ask id>`,
  first by `ask` after its save, and again (the same message) by the news pass before it types the line, so a crash
  between the task's save and the row's commit is replayed once. **No line is typed before its row is committed**
  (`ask_outbox.before_send`): one whose row didn't commit waits in the news outbox for the next pass. **An ask's line
  never goes to the held queue** (`ask_outbox.never_held`), which drops a line with its Assistant's terminal or after
  six hours: it stays in the news outbox while its ask is open, sent to whichever Assistant is there. A mark that
  can't be committed after the line went is kept in `.asks-told.json` instead, which every reader reads too, so the
  line is never typed twice. The news pass then marks it: `typed` once the line
  went in; `held`, cause `starting`, when its Assistant was started again with it, then `typed` once it took it up;
  `held`, cause `no-agent`, while its space has no live Assistant ("no live Assistant reachable", a held, visible
  state). These marks are the record `.asks-told.json`'s `told` and `pending` were: **on, the outbox is their one
  writer and the file isn't written**; off, as today.
- **The reader is not switched:** `wait-for <ask id>` (ask_wait.look) reads the outbox's mark first, then the file.
  A `held` mark reads "queued" with its cause and since when, so the worker sees "no live Assistant reachable, since
  14:02" instead of silence. `wait-for`'s "delivered" reads `typed` until layer 9's evidence gives `taken`.
- **Turned down:** the person's `reply` as the first flow (it carries no id of its own yet); recording every send at
  once (rebuild.md: one flow proven before anything else moves in).

### Down step and rollback

- **Switched off after writes:** the reader still reads the outbox, so an ask told while on still reads delivered.
- **Rolled back to the previous tag:** that tag's `wait-for` reads only `.asks-told.json`. `outbox.down()` writes
  every question's `typed` or `taken` mark into its `told` map (and `held`/`starting` into `pending`), merged, never
  removing, idempotent; the store stays beside it, unread. Tested from a populated copy. The install step's rollback
  runs it with layer 5's down step, once that wiring lands ([layer 5](5-the-task-store.md), "the rollback's down step
  wired").
- **Backups:** `backup()` and `restore()` are built and tested here; the owner's daily run is 5b's, which calls them.

### Part 1's follow-ups, so `alert-rows` can go on

- **Unconfirmed until the bell is durable:** the ledger (`alert-ledger.ts`) keeps each new alert `owed` from the
  moment it is made, every new bell row too (a muted one included); the bell's row is saved first, then the push goes.
  An alert is paid one by one, and only once the bell's save is confirmed: a pushed one once its push settled too (a
  push that settles before the row is confirmed leaves it owed, marked `pushed`, never pushed again,
  `AlertLedger.pushed`/`unpushed`). One owed but not shown (its machine away, a restart's first read) stays owed,
  however long its machine is away, and is told when it shows again; it is let go only when its source, reachable,
  has gone without it 10 minutes (the ledger keeps each owed alert's space and task, `from`, for main.ts's `away`).
  One whose source can't be asked (no space or task: a machine's own alert, or kept by an older version) stays owed
  until it is told; `OWED_MAX` (500) only bounds the file. The same key about another action (a task Ready again) is a
  new round: owed from then, its push not suppressed by the last round's (review round 1). Codex's audit of the
  rebuild (2026-12-03) found both: the week dropped a machine away for longer, and a settled push paid an unconfirmed
  row. An alert still owed after a restart is made again once: its push goes once more, and the
  bell, which has its row already (`Inbox.record`'s `owed`), adds no second. A push under way isn't sent again by the
  next tick (`main.ts`'s `alertsSending`).
- **A new Assistant's first message is never dropped** (Codex's audit, 2026-12-03): `firstWhenIdle` (service/actions.ts)
  ended its wait after 15 minutes while the Assistant was still busy. It is now kept on disk (`first-held.json`)
  until it goes, its Assistant ends, or a send fails midway (it may have gone: never twice); a restart takes it up
  again (`restoreFirsts`). The page holds it over the box ("Sends once its Assistant is ready.", no Send now) and asks
  about it by its id (`send-state`, `waitsFor: "start"`); past `FIRST_LIMIT_MS` it reads "Not delivered yet: its
  Assistant isn't ready · since 14:02". Turned down: putting it in the held line, which types through core/send.js's
  checks for a running agent's box. A row in the stall view for it is a follow-up.
- **The rows within the read budget:** the task-list read sends the rows file within its own budget (`NEEDS_BUDGET`,
  1 MiB), counted in the read's whole cap; past it, the longest bodies are cut in the read (`cut`), never in the file.
- **An open alert stays in the bell:** the bell's 7 days and 200 rows bound only rows that are no longer open. Every
  durable row stands until its source clears it (an agent's as a machine's), and a bell row made before it stood is
  opened when it is read again.
- **The guard counts raises and clears apart** (`NeedRowsGuard`).

### Must-adds, each to its test

| Item (#831, rebuild.md) | Where |
|---|---|
| A row before the first try; a crash before the commit and one after it before the wake, replayed once | `test_outbox.Table.test_a_row_before_the_first_try`, `Files.test_a_crash_before_the_commit_leaves_nothing`, `Flow.test_the_news_pass_replays_an_ask_the_crash_left_unrecorded` |
| The same id twice sends once; the same id with other words refused | `Table.test_the_same_id_is_the_same_message`, `test_the_same_id_reworded_is_refused` |
| A message that fails its schema or the registry refused before a row | `Table.test_a_message_the_contract_refuses_writes_nothing` |
| Ids that never collide across machines, minted by `deliver`, a retry passing it back | `Table.test_minted_ids_name_their_machine`, `Files.test_two_machines_minting_at_once` |
| The space in the envelope, stamped by `deliver` | `Table.test_a_task_address_gets_its_space` |
| "Told" after the commit; a pending row never overwritten | `Table.test_marks_move_forward_only` |
| A held message reports to its sender; "no live Assistant reachable" held and visible | `Flow.test_no_live_assistant_is_held_and_said` |
| No line before its row; never into the held queue; a receipt that didn't commit kept | `Flow.test_no_line_is_typed_before_its_row_is_committed`, `test_a_typed_ask_line_never_goes_to_the_held_queue`, `test_a_receipt_the_store_couldnt_commit_is_kept_in_the_old_file` |
| Enums for kinds, marks and conversation states | the generated `Kind`, `Mark`, `HeldCause` in every compare `outbox.py` and the flow make |
| An interrupted migration runs again and changes nothing | `Files.test_a_migration_cut_half_way_runs_again` |
| Switched off and rolled back after writes: none lost | `Switch.test_off_reads_what_on_wrote`, `Files.test_the_down_step_from_a_populated_copy` |
| A backup restores, readers reset | `Files.test_a_backup_restores_and_readers_reset` |
| Each alert told once, after the bell is durable | `service/alert-ledger.test.ts`, `service/inbox.test.ts` |

### Not in this part

- `settle`, conversations' moves and `messagesOf` (layer 9); the send gate and evidence of `taken` (layer 9); a
  message Not delivered raising a need (layer 10). The enum migration of today's raw compares of marks and states in
  other files stays with the layers that move those files (layer 9's send paths).
- The bridge measurement on the real flow: no service reader reads the outbox yet (the reader here is `wait-for`).
