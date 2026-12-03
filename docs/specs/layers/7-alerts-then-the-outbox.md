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
| **7, alerts as rows** (this one) | Alerts as durable Needs rows: `need_rows` (`raise_need`, `clear_need`, `open_needs`) over a storage port; the reader (the service shows rows beside the old label, always); the writer (every `shepherdr.alert` writer and the machine's own alerts raise rows) behind the switch, off | this pull request |
| 7, the outbox | The conversation store (SQLite): the scoped repository, its migrator and change log, the outbox and `deliver`/`state`, every message an envelope, one real Delivery write through a reader; the store in the owner's daily backup; its down step | next |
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

- The service marks an alert told (`alert-ledger.ts`) before its push and bell row are written: a restart between
  them tells it never. Today's ledger, for labels and rows alike; "told only after the commit" is part 2's outbox.
- The rows ride in the task-list read's 8 MiB cap: 300 rows at the largest body can pass it. Budget them apart.
- The bell keeps 7 days: an open row older than that is in the row file and the page's toasts, not the bell.
- The guard's count for `needs.py` includes the new `--clear` of a label; count raises and clears apart.

## Numbers and the ratchet

Part 1 adds a file to each task-list read (bounded: at most 100 open and 200 closed rows) and no new process; layer
1's flows stand. The ratchet: the new module adds lines; the label's writers stay until part 3.
