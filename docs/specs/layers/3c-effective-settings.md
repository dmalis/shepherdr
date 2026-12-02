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

**Which keys:** every key `DEFAULTS` holds, the ones read with no default there (`tasks.ask_after`,
`tasks.issue_required`, `tasks.review_records`, `reviewer.agents`, a space's `alerts`), the retired
`tasks.final_check` and `tasks.assistant_rounds`, the switch, and **#618's Brief review before start**
(`tasks.brief_review`, `reader: 13`: its read declared here, its hold in layer 13, its cap in 8). `DEFAULTS` stays
as it is for its callers, and a test holds it equal to the declaration's defaults.

## 4. The merge: `effective(s, subject, key) -> Effective(value, source, kept_from)`

In `effective_settings.py`, the module's interface for reads:

```python
effective(d, subject, key) -> Effective(value, source, kept_from)
table(d, subject) -> {key: Effective}       # every declared key that applies to the subject
read() -> Read(d, state)                     # the settings file, and "ok", "missing" or "unreadable"
round_cap() -> int                           # tasks.review_rounds' when_on
```

- **Subjects:** `Everywhere()`; `Repo(folder, machine=None, space=None)` (what a folder's new tasks get; `space` the
  one that asked, for an older file); `Space(id)` (a space's own keys); `Task(t, repo)` (one task).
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
- **Review rounds on a task,** pinned as `task_settings` resolves them today: its own `review_rounds` (even 0) sets
  its brief's count aside; its own `review=on` keeps its brief's count (#527); else its brief's; else the repo's,
  and `round_cap()` when that is 0 and review is on; rounds added (`review_rounds_added`) go on top. The three
  literal 3s in `task_settings` read `round_cap()`.
- **Picks merge field by field** (`agent`, `model`, `effort`, `fast`, `perm`, `compact`) and say each field's
  source. An older layer's `argv` is reported as `{command: true}` with its CLI, model and effort only: never the
  command, its path or its arguments, so nothing secret reaches the page.
- **Sources are one vocabulary,** the page's words (`AppliesFrom`): `task`, `brief`, `project`, `space`, `legacy`,
  `everywhere`, `default`.
- **A file that can't be read is never a set of defaults** (#711). `read()` tells a missing file (a fresh machine:
  defaults, source `default`) from one that exists and can't be read (`unreadable`). For an unreadable file
  `table()` gives every key source `unreadable` and no value, and the callers below say so.

## 5. Its readers

- **`shepherdr-task config`** keeps its text and its JSON fields exactly (`folder`, `settings`, `from`, `worktrees`:
  still from `settings_for` and `setting_sources`, pinned by a test of their own) and adds `effective`
  (`{key: {value, source, kept_from}}`) and `file` (`ok`, `missing`, `unreadable`). Its text adds one line only for an
  unreadable file: "The settings file couldn't be read: these are Shepherdr's defaults, not yours."
- **`shepherdr-task config --serve`** (the service's): a long-running reader, one JSON request per line on stdin
  (`{repos: [{key, folder, machine, spaces, plain}], spaces: [ids]}`), one JSON answer per line: `{file, all: table,
  spaces: {id: table}, repos: {key: {table, applies, by_space: {id: applies}}}}`. `applies` is the repo's What
  applies here rows, built in Python from `effective()` and the declaration's words; `by_space` only where an older
  file keeps different settings for a space on that folder (today's `spaceApplies`). One process for the service's
  life, so a read costs no cold start: it is the shape the owner's local API (5b) takes over.
- **`assistant_settings.settings_pass`** tells no Assistant anything while the file can't be read, and records
  nothing, so the first readable pass tells each one only what really changed (#711's three notices).
- **The service** (`service/effective.ts`, an adapter, no merge): with the switch on, `effectiveNow(input, rebuild)`
  returns the answer for the settings file's revision (size, mtime, and the request), asks the reader when it
  changed, and calls `rebuild` on the answer, as `elsewhereNow` does. A reader that fails or dies keeps the last
  answer marked `stale: {since, why}`, is started again on the next revision or after 30 s, and the page says
  "Settings last read at <time>: <why>". A setting the page shows is never a guess.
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
- **What applies here shows every declared setting that applies** (not retired, no later `reader`): the ones with
  no row of their own today (`tasks.issue_required`, `tasks.setup`, the notes, Advanced's) as plain rows, label,
  value and source. A setting with no effect in the current mode says why, never disappears: a Base branch set for a
  plain folder shows "Not a git repo, so its tasks have no base branch" (Feedback 98fb34576b).

## 7. Must-adds, each to a test

| Must-add (#829) | Test |
|---|---|
| Each effective value names its source | `test_effective_settings.py` `Sources`: a table of files (each layer alone, two, null, `""`, invalid, an older file's two spaces) → `(value, source, kept_from)`, written by hand; `service/effective.test.ts`: the rows' source words from a real `--serve` answer |
| The round cap from one place (#602, #588) | `RoundCap`: tasks with `review=on`, `review_rounds=0`, a brief's count, rounds added, and none, through `effective(Task)` and `task_settings`; `test_repo.py`: no literal 3 beside `review_rounds` outside the declaration |
| Settings that flip to defaults, on the read side (#711) | `Flips`: a readable file, then the same file unreadable, then readable again: `effective()` never gives defaults for the unreadable read, `config` says so, and `settings_pass` sends nothing then and only the real change after |
| "What applies here" never hides a setting | `Shown`: every shown declared key is in a repo's `applies` rows and in `config --json`'s `effective`; `applies.test.ts` renders a project's and a task's rows from a real answer and finds each, the plain folder's Base branch among them |
| Every key read is declared | `test_repo.py`: each `tasks`/`agents`/`automations` key `shepherdr_task` reads by name is declared; `DEFAULTS` equals the declaration's defaults |
| No guess, no command on the page | `service/effective.test.ts`: a failed reader keeps the last answer marked stale; no `argv`, path or flag in the serialized config |
| Both paths, one answer | `service/effective.test.ts`: for a table of files, switch off (`levelOf`) and on (Python) give the same `LevelConfig` values, except the named fixes (a repo's `""` start note is the repo's, as tasks get it) |
| `config`'s old output | `ConfigOutput`: its text and `settings`/`from` fields for a fixed file, as written today |
| Merge's values | `Sources`: `auto` stays `auto` with its own words; an invalid Merge is `ask` from `default` |

## 8. Numbers

- **The settings change flow** (`python3 test/timing.py flows "settings change"`), switch off and on, p50 and p95,
  against layer 1's baseline; and **a complete settings read**: from the change to the row showing the new value
  and its source together, measured on the same throwaway service.
- **`config --serve`**, one request with 20 repos: p50 and p95 of 50 requests; **`config --json`** cold, beside
  layer 1's 0.2 s start.

## 9. Proof plan

Today's behaviour (the settings, config and landing test files, saved schedules' tests), the switch off and on;
the ratchet (`test/ratchet.py --not-above origin/main`, with how much this pull request adds and what the second
deletes); the numbers above; screenshots from the demo (`web/demo/shots.ts`) of Settings › Tasks at 390 px and
desktop, light and dark, with the sources shown.

## 10. What it leaves out

The write side (layer 17); the lean list's removals; `taskApplies`' port (layer 17); Advanced's editable rows (they
show in What applies here; the controls wait for the one writer).
