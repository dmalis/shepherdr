# Layer 3c: Effective settings' read side

Core rebuild, layer 3c. Part of #829 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 3" (3c's bullet, its
must-adds) and "One layer's loop"; the module: [deep-modules.md](../deep-modules.md), candidate 7 (Effective
settings), slices 1 to 3; the design: [agentic.md](../agentic.md), Part 2, steps 1 and 2. Built on 3b's
`effective_settings.py` (it held only `config`). Skills: **codebase-design** (the module, its seam, its two
adapters), **domain-modeling** (one word per source), **tdd** (the table of cases first), **deprecation-and-migration**
(the switch, and the old path's removal in 3c's second pull request).

**What this layer is:** one declaration of every setting, and one merge, in Python. With its switch on, the page's
Settings › Tasks values, their sources, their Reset and What applies here all come from one Python read; the service
and the app never work them out again. Nothing is written differently: the write side (one writer, the change record,
`setting set`) is layer 17's.

## 1. Two pull requests, and the switch

rebuild.md ("Every layer has these"): a layer that changes what the developer sees lands behind its own switch, off,
and its last pull request deletes the old path and the switch. The Assistant settled it for 3c (2026-12-02): the plan
wins over the brief's "delete now".

- **This pull request:** the declaration, `effective()`, `config`'s new forms, the service's reader, and the page
  built from them, all behind **`rebuild.effective_settings`** (a declaration row: Everywhere only, a boolean,
  default `false`, group Advanced). Off: today's TypeScript path, untouched, so a rollback is the switch. On: the
  Python path. Both are tested.
- **3c's second pull request,** after step 10 (the switch on in Insiders, the use cases passing): deletes the old
  path and the switch: `web/shared/applies.ts`'s `repoApplies`, `valueOf` and `pickOf`; `service/applies.ts`'s
  `layersFor`, `repoOwnAt` (its read use) and `spaceApplies`; `next.ts`'s `levelOf`/`repoLevel` as a merge (kept only
  as the adapter that renames Python's table into `LevelConfig`); the mirror files' values, defaults, labels and
  per-value words (`decides.ts`, `ask-after.ts`'s list, `landing.ts`'s `NOT_GREEN`/`BAN` lists and hints,
  `main-breaks.ts`'s list and words, `vision-changes.ts`'s, `task-groups.ts`'s labels and defaults), with the row
  components reading `web/shared/settings-schema.ts` instead; and the guard test that no `web/` or `service/` file
  merges layers.
- The switch is written like any other key of Everywhere's (`setConfig`, place `all`), so the Assistant turns it on
  in Insiders through the same action the page uses.

## 2. Where this differs from the plan

- **agentic.md's `service/effective.ts` "twin"** is turned down, as rebuild.md decided. The service asks the engine
  (section 5); the app reads the declaration's values and words straight from the JSON. That is the seam
  deep-modules.md names: the data file, with the engine and the app as its two adapters.
- **The task page's rows (`taskApplies`) stay TypeScript.** They explain what a running task kept (its brief, its
  launch, its wait, its merge hold) from the task record. With the switch on they read Python's project rows, and
  pass through every project row they don't change (so a declared setting is never dropped on a task). Their port
  is the slice that makes the kept keys live (communication.md's decision 5), layer 17.
- **#882 (Merge's default "decides", pull request #896) is not on main yet.** `tasks.merge` declares today's values:
  `ask` (default), `checks`, and `auto` as its own older value (it waits only on the checks the base branch
  requires; `checks` waits on all), never an alias. Whichever of #896 and this merges second adds `decides` and moves
  the default in the declaration, and the pinned cases in section 7 change with it.

## 3. The declaration: `lib/settings-schema.json`

One file. Python can't read `lib/` from the zipapp on a task-only machine, so `bin/settings-gen` writes it into
`shepherdr_task/settings_schema_gen.py` (`DATA`), as `bin/protocol-gen` does for the contract; `--check` runs in CI.
The app and the service import the JSON.

Each row: `key` (the settings file's path, `section.key`, or a whole section for an agent pick); `label`; `group`
(its place on the page); `type` (`choice`, `bool`, `int`, `minutes`, `text`, `list`, `path`, `pick`, `cli_list`);
`values` (value, then the words on the control, in its order); `older` (values still read but not offered: Merge's
`auto`); `about` (the small print per value); `default`; `when_on` (only `tasks.review_rounds`: **the round cap a
reviewed task gets with no count set, 3, from one place**, #602 and #588); `scopes` (`everywhere`, `machine`, `repo`,
`space`, `task`); `change` (`person`: an agent can only propose, layer 17's rule; `never`: not even that);
`enforced` (`true`, or `false` for advice an agent is told: Build to last, the start and finish notes, #588);
`when` (when it reaches a task, What applies here's `AppliesWhen`); `retired` (read for old tasks only, shown
nowhere); `reader` (a layer number: declared now, read from that layer, shown nowhere until then).

**Which keys: an inventory in both directions, built first and kept by a test.** Every key a reader in
`shepherdr_task`, `service` or `core` reads by name gets a row, and every row names a reader or a later layer
(`reader`). Known today: every key `DEFAULTS` holds; the ones read with no default there (`tasks.ask_after`,
`tasks.issue_required`, `tasks.review_records`, `reviewer.agents`, `agents.codex_perm`, `agents.codex_trust_tasks`, a
space's `alerts`); the `machine.*` keys (`start_memory`, `start_load`, `start_disk`, `low_priority`,
`worker_memory`, `home`; scope `machine`, read by `machine_limits` and `machine_option`); the retired
`tasks.final_check` and `tasks.assistant_rounds`; the switch; `tasks.takes_asks` (agentic.md, step 1:
which projects may ask this one for work, `reader: 16`); and **#618's Brief review before start**
(`tasks.brief_review`, `reader: 13`: its read declared here, its hold in layer 13, its cap in 8). `DEFAULTS` stays
as it is for its callers, and a test holds it equal to the declaration's defaults.

**`shown`: what may reach a browser.** Each row says how its value reaches the page: `value` (the value itself),
`set` (only whether it is set, and its source: `tasks.setup`, `tasks.accept_command`, `tasks.worktree_root`,
`tasks.branch`, `tasks.claude_flags`, `tasks.codex_flags`, `agents.feedback_repo`, whose text can hold a command,
a path or a credential), or `pick` (CLI, model, effort, speed, permission and compact only). `config --serve`
applies it before anything leaves the engine, so the service never holds the raw text for the page.

## 4. The merge: `effective(s, subject, key) -> Effective(value, source, kept_from)`

In `effective_settings.py`, the module's interface for reads:

```python
effective(d, subject, key) -> Effective(value, source, kept_from)
table(d, subject) -> {key: Effective}       # every declared key that applies to the subject
read() -> Read(d, state)                     # the settings file, and "ok", "missing" or "unreadable"
round_cap() -> int                           # tasks.review_rounds' when_on
```

- **Subjects:** `Everywhere()`; `Machine(name)` (the `machine.*` keys); `Repo(folder, machine=None, space=None)`
  (what a folder's new tasks get; `space` the one that asked, for an older file); `Space(id)` (a space's own keys);
  `Task(t, repo)` (one task).
- **One file read per answer:** every call takes `d`, the file as `read()` captured it, never reading it again, so
  one answer can't disagree with itself across a save.
- **Scope order, most specific first:** a task's own `--set` (`task`), then what its brief kept (`brief`), then its
  repo's. A repo: its own entry (`project`; for an older file, the task sections of the space on that folder,
  `repo_own`'s pick, the asking space first), the machine's older layer (`legacy`), Everywhere (`everywhere`), the
  declaration's `default`. A space's own key: the space (`space`), the older layer, Everywhere, the default.
- **A value counts when it is not null** (null inherits; `false`, `0`, `""` and `[]` are values), as `settings_for`
  reads the file. **A value the declaration can't read** (a `choice` outside its values and `older`) gives the
  default's value with source `default`, as every reader and the app's rows do today.
- **`kept_from`** is set only when `source` is `brief`: where the brief's value came from when kept
  (`brief_review.by`, `rounds_by`, `brief_landing.*_by`), in the same words. Otherwise `None`. It goes when the kept
  keys go live (layer 17).
- **Review on a task: one resolved state,** `review(d, task) -> Review(on, on_source, cap, cap_source,
  cap_kept_from, added, usual)`, pinned as `task_settings` resolves it today: its own `review_rounds` (even 0) sets
  its brief's count aside, and then the repo's count applies (`review=on`, `review_rounds=0`, a brief of 5 and a
  project of 2 give 2); its own `review=on` alone keeps its brief's count (#527); else its brief's; else the repo's,
  and `round_cap()` when that is 0 and review is on; `added` (`review_rounds_added`) goes on top. `task_settings`
  reads it (its three literal 3s go), and the service puts it on the task's facts, so the task page shows the cap
  the engine enforces instead of parsing the project row's words. A task that kept its brief's cap after the
  project changed shows that cap, `brief`, and the project's beside it (`usual`).
- **Picks merge field by field** (`agent`, `model`, `effort`, `fast`, `perm`, `compact`) and say each field's
  source. An older layer's `argv` is reported as `{command: true}` with its CLI, model and effort only: never the
  command, its path or its arguments, so nothing secret reaches the page.
- **Sources are one vocabulary,** the page's words (`AppliesFrom`): `task`, `brief`, `project`, `space`, `legacy`,
  `everywhere`, `default`.
- **A file that can't be trusted is never a set of defaults** (#711). `read()` gives one of:
  - `ok`: readable, and its checksum (`settings_safe.stamp`) matches, or it has no stamp (written by hand or by an
    older copy) and holds settings;
  - `fresh`: missing, with no kept copy (`settings.json.1` to `.5`) beside it: a first run, defaults, source
    `default`;
  - `lost`: missing, empty (`settings_safe.holds` false) or a wipe of the newest kept copy
    (`settings_safe.wiped`), while a kept copy holds settings: the settings keeper's window before it puts the
    file back;
  - `unreadable`: there, and not JSON or not an object.
  A reset the person confirmed leaves a stamped file, so it reads `ok`. For `lost` and `unreadable`, `table()` gives
  no values (source `unreadable`), and every caller below keeps its last good answer instead of defaults.

## 5. Its readers

- **`shepherdr-task config`** reads the file once. Its old fields (`folder`, `settings`, `from`, `worktrees`) become
  projections of that one read: `settings_for(s, d=...)`, `setting_sources(s, d=...)` and `worktrees_on` take the
  captured file, so they keep their exact words and keys (a section-level `worker` entry, an invalid choice
  attributed to the layer that set it), pinned by a test of their own. It adds `effective` (`{key: {value, source,
  kept_from}}`) and `file` (`read()`'s state). Its text adds one line only for `lost` or `unreadable`: "The
  settings file couldn't be read: these are Shepherdr's defaults, not yours."
- **Which readers move in 3c:** `config`, `settings_pass` (below) and `task_settings`' review state. The ~40 other
  `settings_for` reads move with their own module's rebuild (deep-modules.md, slice 2): the gates (8), Needs (9,
  10), the Start gate (13); each layer's note names its own.
- **`shepherdr-task config --serve`** (the service's): a long-running reader, one JSON request per line on stdin
  (`{repos: [{key, folder, machine, spaces, plain}], spaces: [ids]}`), one JSON answer per line: `{file, all: table,
  spaces: {id: table}, repos: {key: {table, applies, by_space: {id: applies}}}}`. `applies` is the repo's What
  applies here rows, built in Python from `effective()` and the declaration's words; `by_space` only where an older
  file keeps different settings for a space on that folder (today's `spaceApplies`). One process for the service's
  life, so a read costs no cold start: it is the shape the owner's local API (5b) takes over.
- **`assistant_settings.settings_pass`** tells no Assistant anything while the file is `lost` or `unreadable`, and
  records nothing, so the first good pass tells each one only what really changed (#711's three notices).
- **The service** (`service/effective.ts`, an adapter, no merge): with the switch on, `effectiveNow(input, rebuild)`
  returns the answer for the settings file's revision (size, mtime, and the request), asks the reader when it
  changed, and calls `rebuild` on the answer, as `elsewhereNow` does. Its states:
  - **loading** (no answer yet, at start or after the switch goes on): the rows show their values with no source
    and "Reading settings…"; no value is invented;
  - **answered**: an answer is taken only for the revision it was asked for; a late answer for an older revision
    is dropped;
  - **timed out** (2 s) **or failed**: the last answer stays, marked `stale: {since, why}`, and the page says
    "Settings last read at <time>: <why>"; with no last answer, the rows say "Settings couldn't be read" and the
    controls stay usable (a save goes through the write side as today, and the next read shows it); the reader is
    started again on the next revision or after 30 s;
  - **the file `lost` or `unreadable`**: the last good answer stays, with the same line.
  A value the page shows is never older than it says, and never a guess.
- **`configOf`**, switch on: each level's `LevelConfig` (Everywhere's, each space's, each repo's), its `own` (what
  Reset clears: the keys whose source is that level) and `older` (source `legacy`) come from the answer's tables,
  renamed, not merged; the unset agent fields are the service's installed-CLI defaults, as today. Each repo's
  `applies` is the answer's rows.

## 6. The page

- `web/shared/settings-schema.ts` (an adapter): `choices(key)`, `defaultOf(key)`, `labelOf(key)`, `aboutOf(key, v)`,
  `sourceWords(source)`, `roundCap()`, from the JSON.
- **Every row in Settings › Tasks names its value's source** under its label, from `config.effective`, switch on:
  on Everywhere "Set here" or "Default"; on a repo "Set here · Reset", "From Everywhere", "From this machine's older
  setting" or "Default". Today's "Same as Everything" says the same for Everywhere's value and the default; the new
  words tell them apart (#602's named fix). Advice rows say so from `enforced`. An unreadable file says so above the
  rows.
- **What applies here shows every declared setting that applies** (no later `reader`): the ones with no row of
  their own today (`tasks.issue_required`, `tasks.setup`, the notes, Advanced's) as plain rows, label, its `shown`
  value and source. The sheet groups rows by the declaration's `group`, not by a fixed list of row ids
  (`task-groups.ts`'s `GROUP_ROWS` becomes the declaration's order), so a new row can't fall out of it. A setting
  with no effect in the current mode says why, never disappears: Must fix and Review rounds with Review off ("Not
  used while Reviewers is Off"); a Base branch set for a plain folder, on the project and on its tasks ("Not a git
  repo, so its tasks have no base branch", Feedback 98fb34576b). A retired setting shows only on a task it still
  governs (an older task under Final check), with its kept value and "Retired: only for tasks started before
  When review isn't fully green".

## 7. Must-adds, each to a test

| Must-add (#829) | Test |
|---|---|
| Each effective value names its source | `test_effective_settings.py` `Sources`: a table of files (each layer alone, two, null, `""`, invalid, an older file's two spaces) → `(value, source, kept_from)`, written by hand; `service/effective.test.ts`: the rows' source words from a real `--serve` answer |
| The round cap from one place (#602, #588) | `RoundCap`: tasks with `review=on`, `review_rounds=0`, a brief's count, rounds added, and none, through `effective(Task)` and `task_settings`; `test_repo.py`: no literal 3 beside `review_rounds` outside the declaration |
| Settings that flip to defaults, on the read side (#711) | `Flips`: a good file, then each of: unreadable, missing with kept copies, emptied, a wipe of the newest copy; then good again: `effective()` never gives defaults, `config` says so, `settings_pass` sends nothing then and only the real change after; a first run (no kept copy) and a confirmed reset (stamped) give defaults; `service/effective.test.ts`: the same states never reach the page as defaults |
| "What applies here" never hides a setting | `Shown`: every declared key without a later `reader` is in a repo's `applies` rows and in `config --json`'s `effective`; `applies.test.ts` renders the project's and a task's sheets from a real answer with Review off, a plain folder with a Base branch, and an older task under Final check, and finds each row |
| Every key read is declared, every row read | `test_repo.py`: each settings key `shepherdr_task`, `service` and `core` read by name is declared; each row names a reader or a later layer; `DEFAULTS` equals the declaration's defaults |
| No guess, no command on the page | `service/effective.test.ts`: loading, a timeout, a first failure and a late answer for an old revision never show an older value as current; a fixture with a credential in `tasks.setup`, `tasks.accept_command` and the CLI flags, and an `argv`, never reaches the serialized config |
| Both paths, one answer | `service/effective.test.ts`: for a table of files, switch off (`levelOf`) and on (Python) give the same `LevelConfig` values, except the named fixes (a repo's `""` start note is the repo's, as tasks get it) |
| `config`'s old output | `ConfigOutput`: its text and `settings`/`from` fields for a fixed file, as written today |
| Merge's values | `Sources`: `auto` stays `auto` with its own words; an invalid Merge is the default from `default`; after #896, a saved `decides` and the unset default too |
| Late after (#883) | `Sources`: `tasks.ask_after`'s aliases (`now`, `right away`), a custom number of minutes and an out-of-range one read as `wait_record.ask_after_ms` does; its row keeps saying a late wait stays Shepherdr's until handed up |

## 8. Numbers

- **The settings change flow** (`python3 test/timing.py flows "settings change"`), switch off and on, p50 and p95,
  against layer 1's baseline; and **a complete settings read**: from the change to the row showing the new value
  and its source together, measured on the same throwaway service.
- **`config --serve`**, one request with 20 repos: p50 and p95 of 50 requests; **`config --json`** cold, beside
  layer 1's 0.2 s start.

## 9. Proof plan

Before the switch goes on in Insiders: a shadow, the service computing both paths and logging each row whose value
or source differs (named fixes excepted), clean for a day of real use. Today's behaviour (the settings, config and
landing test files, saved schedules' tests), the switch off and on;
the ratchet (`test/ratchet.py --not-above origin/main`, with how much this pull request adds and what the second
deletes); the numbers above; screenshots from the demo (`web/demo/shots.ts`) of Settings › Tasks at 390 px and
desktop, light and dark, with the sources shown.

## 10. What it leaves out

The write side (layer 17); the lean list's removals; `taskApplies`' port (layer 17); Advanced's editable rows (they
show in What applies here; the controls wait for the one writer).

## 11. What the first pull request built (2026-12-03, the developer chose speed)

The developer chose speed: one review round, no wait for 3b's Insiders proof, proof off. So this pull request builds
the read side's core and leaves the rest to 3c's second pull request, which must do it before it deletes the old path:

- **Built:** the declaration and `bin/settings-gen`; `read()`'s four states; `effective()`, `table()`, `page_table()`,
  `round_cap()` for `Everywhere`, `Machine`, `Repo` and `Space`; `config --json`'s `effective` and `file`, its old
  fields from the same read; `settings_pass` silent on a lost or unreadable file; the three literal round caps gone.
  A value the declaration can't read counts as not set (the lower layer's applies), as the page's rows read it.
- **The service reads once per revision** with `shepherdr-task config --table` (one request on stdin, one answer), not
  a long-running `--serve`: a settings read happens only when the file or the repos change, and only with the switch
  on. `--serve` comes if the switch-on timing shows the start cost.
- **The page, switch on:** each row's source and its Reset (`own`) and older rows come from the Python read; the values
  are still `levelOf`'s. The tests hold both paths to the same Reset and older rows, except the named fix.
- **Left for the second pull request:** the values from the Python read (blocker 1's other half); the `Task` subject and
  the task sheet's review state from it (blocker 2); What applies here grouped by the declaration with every row
  (blocker 5); a remote repo's older-file fallback by machine; the switch-on timing and a full settings read's timing.
