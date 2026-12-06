# Layer 10: authority, fan-out and wakeups

Core rebuild, layer 10. Part of #834 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 10: Authority, fan-out and
wakeups (#834)"; design: [communication.md](../communication.md) ("Authority", "An authority switch and a settle share
one boundary", "Only one who may settle it settles it"; tasks G, H and I, slices 8 and 9) and
[deep-modules.md](../deep-modules.md) ("The module": `may_settle`, "The rule: settings to owner and level"). Built with
the repo's skills: **codebase-design** (one pure rule per concern, read from data, its seam where `settle` and the
send will call it), **tdd** (the cases first, by hand, through the interface), **domain-modeling** (the words below).
No separate design round: the developer chose speed (2026-12-03).

## Four parts

Started early, beside layer 9's last two parts and 5b's owner, so it is cut where those land (as layer 9 was):

| Part | What | Builds on | State |
|---|---|---|---|
| **10a** | The rules, pure, from data: Needs' `may_settle(need, caller, authority)`, a second column of the Needs table, in both readers, played from one file; Delivery's `fan_out(event, agents, open)`, one message to a scope once, coalesced and superseded by the kind's own keys, refused outside the sender's reach; a hold's wider scope in `protocol/`; the guard | merged layers only (2, 3a, 3c) | merged (#955) |
| **10b** (part 1: this one) | The authority keys' boundary: Settings' `change` for the keys `needs-rule.json` names as `authority`, under the conversation store's write lock, with the settings file's revision; every writer through it (the page, the CLI, `service/sync.ts`, `service/settings-keeper.ts`), the older peer's fence, the crash check; the guard that fails on a write outside it. Part 2: who may set a task's Review, rounds and proof (#920's cases) | 7's conversation store; part 2 on 5b's `caller()` | part 1: #971; part 2: built (below) |
| **10c** | Settlement's cutover behind `settlement` (off). Part 1: every answer path to 9b's `settle`, which asks `may_settle` inside its transaction on the store's copy; the wait record's open waits migrated; a hand-up's own card told apart from its questions; the raw-compare rule for Need's words in Needs' files. Part 2: the tray, voice and Radar to `needsOf`, their shadows. Part 3: the readers' shadows and the pinned card, live | 9b, 10b | part 1: #979; part 2: #982; part 3 next |
| **10d** | Live policy and wakeups: covered questions settled, durable marks published, the sends through `fan_out`, keyed reconciliation, the stall display and repair counts, the token rules' filter and the budget replay; the tick becomes the sweep, and every clock that drops, sends or closes goes | 10c | part 1: #984 (the seam, setting news, reconciliation, 8i, the two-core proof); part 2: #986 (part 1's review items); part 3: #989 (the task's own conversation, heads-ups, a setting keyed by its own change); part 4: #990 (part 3's review items, the hand-up card); part 5: #998 (part 4's review items, the hand-up's covers); part 6: this pull request (layer 10's Feedback problems 62 to 65); part 7 next: stalls and the sweep (below) |

Why the cut there: everything in 10a is decided from data alone and proven by tables. 10b needs the store 7b writes
and the caller 5b serves; building either here would be a second copy of theirs. No switch in 10a: nothing live calls
either rule yet (as 9a). The layer's switch, `settlement` (off), comes with 10b, where a save first goes through the
boundary; 10c adds the answers that go through `may_settle` to the same switch.

## The words

- **Settle:** close a need by answering it (communication.md's `settle`). Not `clear`: a source clears its need when
  its `closes` fact holds; that is never a decision, so `may_settle` is not asked.
- **Who may settle it:** a need's second fact beside its owner. The **owner** is who is shown it now; **who may
  settle it** is who may answer it now. Moving a need up changes the first, never the second.
- **Authority keys:** the settings `may_settle` and the landing gates read: Who decides (`tasks.decides`), Merge,
  Ban risk, When review isn't fully green, Changes to the vision file and Ask me first for. `needs-rule.json`'s
  `authority` lists them; 10b's boundary is for these keys only.
- **Scope** of a fan-out: one task, one space (by its id, never its folder), or everything.
- **Fan-out:** one event made into one message whose recipients are every agent in its scope that the kind reaches,
  each once.

## Part 10a

### `may_settle(need, caller, authority)` (`needs_rule.py`, `may-settle.ts`'s `maySettle`)

- **The same table, another column.** `needs-rule.json` gains `settle`: per row, who may settle a need that row
  decides. Row 1 (the developer's four) and row 3 (Who decides leaves it to the developer): the developer only.
  Row 4: the Assistant or the developer. Row 2 has no column: **moving up never changes who may settle it**, so the
  row a need would have without its `up` decides (communication.md: a question handed up, or with no Assistant
  running, is the developer's to see and still the Assistant's to settle while Who decides lets it).
- **Interface:** `may_settle(need, caller, authority) -> {may, who, because}`. `need` is the rule's facts (`source`,
  `hold`, `up`, `decision`) and the need's `space`. `caller` is the caller check's answer: its `position` and, for an
  Assistant, its `space`. `authority` is the authority keys as they are at that moment (10c passes the store's
  copy, inside `settle`'s transaction); a key left out reads as its declared default. Pure: it reads and writes
  nothing, and stores nothing at `raise`, so a switch changed while a question is open holds from that moment.
- **`who`:** the positions that may settle it now, for the refusal's words ("only the developer may settle this").
  **`because`** (a refusal's cause, one of five): `staff` (a worker, reviewer or any other staff role never settles
  a need: #750, 8a's "an agent answering the developer's wait"), `shepherdr` (Shepherdr clears, never settles),
  `other-space` (only the need's own space's Assistant, by space id: another space's, or one sharing its folder, is
  refused: #920, 8g), `developer-only` (row 1: a prompt, a hold for the developer's own Accept, an override only they
  may approve, a step for their hands) and `who-decides` (row 3).
- **The developer may always settle a need.** A prompt's need is theirs to answer in that agent's own terminal
  (layer 11 adds where; who is this rule's).
- **A switch that raises no need** (Ban risk off; When review isn't fully green at Merge anyway): nothing reserves
  it, so the rule reads row 4 for it.
- **Both readers play `web/shared/may-settle.cases.json`,** whose expected answers are written by hand:
  `test/test_may_settle.py` (Python) and `web/shared/may-settle.test.ts` (Bun).
- **Python reads the table through a generated copy** (`needs_rule_gen.py`, by `bin/settings-gen` beside the
  settings declaration's, checked in CI): the zipapp ships without `web/`. Turned down: a second generator (one copier
  for the shared tables), and reading the file by a path (the installed zipapp has none).

### `fan_out(event, agents, open)` (`fan_out.py`)

- **Interface:** `fan_out(event, agents, open=()) -> {to, same, supersedes, refused, ends}`. `event` is the message
  to make: its `kind`, `from` (the caller), `scope`, `payload` and `body`, and optionally `concerns` (the roles it is
  about). `agents` is every agent here, each with its address, its space's id and its task. `open` is the open
  records (id, kind, scope, payload, body, and `to`: who each still owes). Pure.
- **Recipients from the registry:** an agent is reached when its position is in the kind's `to` (kinds.json), its
  role's profile receives the kind, and it is in scope. A `direct` (hold, resume, amend) reaches only each task's
  writer (`writes: code`): it changes running work, and a reviewer is read-only. `concerns` narrows to those roles
  (8d: setting news reaches only who it concerns). Each address once, in a stable order, never the sender itself (8b).
- **Scope by space id, never folder** (8g): a space-wide event never reaches another space, nor one sharing its
  folder.
- **Who may fan out how wide:** the developer and Shepherdr to any scope; an Assistant only within its own space, so
  `everything` or another space is `refused: wrong-scope` (communication.md's Authority: a hold beyond one task is
  the developer's or its own space's Assistant's); staff never fans out (`wrong-sender`).
- **Once per cause** (8c, 8e, 8j): only coalesce keys make a cause: kinds.json's `coalesce`, or a hold's `group`
  (the one fan-out it came from). An open record of the same kind and scope whose keys hold the same values is the
  same cause. The same payload and words again are `same`: no new record, nobody woken (a worker's "paused for X"
  renewal, a second usage-limit notice for one provider, the same pause sent twice). Changed words under the same keys
  `supersede` the open record only when the newer reaches everyone the open one still owes: the contract moves it to
  superseded and Delivery withdraws its untaken marks, so the newer one is delivered once (8f), and nobody loses an
  update; a narrower one is a record of its own. A kind with no keys (a note) is never the same as another message:
  two notes are two, and a retry is the contract's duplicate, by its id (the review round's first blocker).
- **A release ends each hold it names, once** (8b): a `resume` names a hold, or a wider hold's group. Its recipients
  are the writers its open holds hold, found from those holds, never from the scope, so a task that moved space while
  held is released too; `ends` gives each recipient its own hold, as the contract wants one resume per task naming
  it (`test_fan_out`: a project pause and its release, taken by the contract end to end).
- **What it does not decide:** how each recipient is reached (wake, next-turn, screen, held) is the contract's
  `reaches`, from the kind's delivery class and the holds; a wake typed only to a resting agent (8k) is 9c's send
  gate. `fan_out` decides only who and whether.
- Played from `protocol/cases/fan-out.json` (`test/test_fan_out.py`), expected values written by hand.

### A hold beyond its one task (from layer 2)

`direct.schema.json`'s hold payload gains `scope` (`project` or `everything`; absent, its one task) and `group`, the
one fan-out it came from: a project hold is one `hold` message per task in scope (each `re` its own task, as the
contract checks a direct), all with one `group`, so it was fanned out once and a release reaches the same tasks
once. `protocol/fixtures/control.json` adds a project hold over two tasks.

### Follow-ups from the review round

The round's three blockers (two notes taken for one, a setting update lost for the recipients a narrower one left
out, a project release that ended no hold) are fixed above, after the round: not reviewed again. Its other findings,
below the blocker bar, wait for the parts named:
- **A hand-up's own card is the developer's:** with Who decides the Assistant, a need whose source is the hand-up
  itself reads row 4 and lets the Assistant settle it, where kinds.json's hand-up resolves only by the developer. 10c
  tells the card apart from the questions it covers (each keeps its own right) before any answer path asks it, with
  both in `may-settle.cases.json`.
- **The guard checks spellings:** `AuthorityGuard` matches `["receives"]` and `.receives`; a reader through
  `.get("receives")` would pass. 10b widens it with a test that a bypass fails it.
- **An older update replayed:** `fan_out` takes the event as the newest; a replay of an older setting change is the
  contract's duplicate by its id. 10d's sends pass each setting's revision (10b's counter) so an older value never
  supersedes a newer one.

### The guard (`test/test_repo.py`, `AuthorityGuard`)

- `needs-rule.json`'s `settle` and `authority` are read only by the Needs rule's two readers (`needs_rule.py`,
  `needs.ts` and `may-settle.ts`) and its generated copy: who may settle a need is never worked out again by a reader.
- `fan_out.py` is the only Python module that resolves a scope (`"everything"`) into recipients.
- 10b extends it to every write of an authority key; 18 makes it Needs' whole guard.

## Part 10b: the authority keys' boundary

One module, `shepherdr_task/authority.py`: Settings' `change` for the authority keys (communication.md, "An authority
switch and a settle share one boundary"). Behind the layer's switch, `settlement` (off), which comes here rather than
in 10c because the boundary is the first thing that changes how a setting is saved; 10c adds the settles to the same
switch. **Off, every writer saves as before, byte for byte** (pinned).

### The words

- **The authority copy:** the authority keys as the settings file held them at a revision, kept in the conversation
  store (its `authority` table, written only through `outbox.authority_write`). 10c's `settle` reads it inside its own
  transaction (`outbox.authority_copy(db=…)`). The table is made by its first write, not a numbered migration: a store
  an older Shepherdr opens after a rollback keeps its version and stays writable there (it never reads the table).
  Turned down: migration 2, which an older Shepherdr refuses as "written by a newer Shepherdr".
- **The revision:** a counter in the settings file (`revision`, a mark like `version`: never an entry, never synced),
  raised by every save through the boundary. The copy records the revision it was written with.

### The interface (`authority.py`)

- **`save(next, base=None, *, path, reset, allow, writer)`:** every settings write with the switch on. Takes the
  store's write lock (`BEGIN IMMEDIATE`, through `outbox.DbFile.transaction`, the store's one writer), then the
  file's own lock (`<file>.lock`), reads the file as it is now, and writes:
  - **every other key as `next` has it** (the whole-file writers stay until layer 17);
  - **the authority keys as the file holds them under the lock,** never from the writer's earlier copy, **plus the
    writer's own edits:** the authority keys where `next` differs from `base`, the copy the writer started from. A
    writer with no `base` (the settings keeper, Triage, analytics) changes no authority key;
  - the revision one past the file's; then `settings_safe.write_whole`, confirmed as the service's writer is (#599:
    the checksum first holds the sum before and the new one, then the file synced, private, through a temp name of
    its own, never a fenced one, then the new sum alone; the wipe check; the backups `.1` to `.5`, and a second
    history `.kept.1` to `.5`, which an older peer's script never rotates: it rotates `.1` to `.5` even when the
    fence then refuses its write); then the copy at that revision; then the commit. A refusal writes nothing. A commit that fails after
    the file was saved is `NotConfirmed`: the file stands, and `ready` refuses settles until the copy is caught up
    (the crash case).
- **The copy's shape:** the authority keys at each level, with what `settings.settings_for` needs to resolve them as
  it resolves the file: the file's `here` and every legacy space's `folder`, in the file's order (`repo_own` takes
  the first space on a folder). Proven by resolving both for several folders and spaces.
- **`ready(path)`:** whether a settle may read the copy now: the file's revision and authority keys (read without
  its lock: the file is replaced whole) against the copy's. A file that differs (a crash between the save and the
  commit, a save made with the switch off, turning the switch on, a hand edit) is refused, "a setting is being
  applied", and the copy is caught up under both locks (`catch_up`), so the next settle goes through. The keys are
  compared as well as the revision because a save with the switch off keeps whatever revision its copy held. **`copy()`:** the copy, settings-shaped (only the authority keys),
  for 10c to resolve per task with `settings.settings_for`.
- **Who saves what (the writers):**
  - the page's and the agent's `setting` action (`service/settings.ts`, `service/next.ts`): `base` is the file as
    the change read it, so only the row the developer changed moves;
  - the settings sync (`service/sync.ts`), here: `base` is this machine's file as its round read it, so only what
    the host changed comes in; there, when the host is fenced or this machine's switch is on: through the receiving
    machine's own boundary (`shepherdr-task _settings-save` over `machine.exec`, `base` the host's file as the round
    read it), **never a whole-file write.** A host without the boundary (no `settingsBoundary` in its node record) is
    too old: the round stops and says so, never falls back to the raw write. The revision is each machine's own
    count: never merged, never sent;
  - Serve from (`service/serve-from.ts`), the person's move of the settings to another machine: through that
    machine's boundary when it is fenced, its whole file as `next` and its file now as `base`, so every row moves;
  - the window's push to machines that keep a pushed copy (`service/settings.ts` PUSH): it gets the file as saved,
    never the draft, and never writes a machine whose `.sync-tmp` is fenced (that machine keeps its own file);
  - the settings keeper (`service/settings-keeper.ts`): no `base`, so what it puts back never carries an authority
    key from its own earlier copy;
  - Python's whole-file writers (Triage, analytics, through `settings_safe.write`): no `base`.
  The service reaches the boundary through `shepherdr-task _settings-save` (JSON in, the saved revision out), so
  there is one writer of the copy and one rule, in Python, beside the store's other writer.
- **The older peer's fence** (`service/settings-keeper.ts`): with the switch on, the receiving machine fences
  `<file>.sync-tmp` as it fences `.host-tmp`, so a Stable or older peer's raw whole-file write fails before it
  touches the file; switched off, the fence comes down so those peers sync again. Each node record says
  `settingsBoundary: 1` (this Shepherdr saves a synced copy through its boundary) and `settingsFenced` (its switch is
  on: it takes settings no other way). With the switch on, a linked peer without `settingsBoundary` is named on the
  warnings line as too old to sync settings with. 10c keeps settlement off on a machine with such a peer linked.
- **Lock order:** the store's write lock, then the file's (`<file>.lock`); a settle never takes the file's.

### Who may set a task's Review, rounds and proof (10b, part 2)

Built after part 1 (#920's authority cases; the reviewer-fallback items stay with layer 13, as review-start
behaviour). Behind the same switch, `settlement` (off): **off, every path is as on main** (`test_settings_are_law`,
and `test_assistant_decides`'s switch-off case). On:

- **One rule, pure: `authority.may_set(fields, space, who, facts)`** -> developer, assistant, card or allowance, with
  why (`authority.NOT_OWN`). `who` is caller.caller()'s answer (5b part 3), never an argument a caller writes; the facts
  are read by `overrides.set_facts` from the task's folder's settings at that moment.
  - The developer: always. Staff (a worker, reviewer, helper, an unplaced terminal): a card, as today (#882's stricter
    Merge stays apart, `overrides.stricter`). Another project's Assistant (by project id, never folder): a card.
  - The task's own Assistant sets **Review, Final check, Review rounds and Proof** (`authority.ASSISTANT_SETS`; Merge,
    Who decides and When review isn't fully green stay the developer's) itself, no card, when all hold: Who decides
    there is the Assistant; the task hasn't said ready; the same edit moves it to no other project or folder; no review
    hold of the developer's is open (When review isn't fully green: Ask me's wait, or a review wait handed up to them);
    and it adds no rounds once review is used up (allowance: review-more's, `overrides.plan`, as today).
  - **Decided (the developer, #920: "i accept and approve everything"):** the proposal's third condition (Merge there
    doesn't land on its own) is dropped. Under a Merge that lands on its own the Assistant's choice stands, and every
    place says so plainly. Turned down: keeping it, which left the developer a card for a choice their Assistant may make.
- **Every path asks it, in `overrides.py`:** add's and edit's `--set` (`guard_new`, `check_edit`), `answer
  --final-check` (`final_check_auth`), a schedule's `--set` (`schedule_sets`, for the schedule's own project). With the
  switch on, Proof is guarded too (`GUARDED_ON`), so a worker's Proof change is a card like its Review change.
- **Listed as its own** (VISION promise 4): kept as `overrides[<field>] = {by: assistant, how: own}`; the Settings line
  says "(set by the Assistant)"; add's reply (what the Start card shows) and edit's say "Set by the Assistant: Review
  off"; the hand-in's details get one line, "- Set by the Assistant: …" (`with_assistant_note`, at ready).
- **A move** (edit `--space`, `--move-to`, only before a task starts): each value its Assistant set is checked again at
  the destination, as that project's Assistant setting it now (`after_move`); one that fails goes back to the
  destination's setting, the move's reply says so, and the hand-in's line names it.
- **The guard** (`AuthorityGuard.test_who_may_set_a_tasks_review_is_one_rule`): `may_set` is asked only in
  `overrides.py`; who set a task's value (`overrides`) is written only there; a guarded field is set by name only after
  it (answer_first asks `final_check_auth` first).
- **Not proven here:** that the developer's own task edits from Shepherdr's page read as the developer through
  caller() (the tests fake caller()'s answer; test_caller proves caller() itself): 10c's switch-on proof checks it on a
  throwaway service before settlement goes on.

### The guard (`AuthorityGuard`, widened)

- `settings_safe.write_whole` (the file's own save) is called only by `authority.save` and by `settings_safe.write`
  with the switch off; each caller of the two safe writers (`settings_safe.write`, `writeSettingsFile`) is named,
  and each safe writer asks the switch first; `.sync-tmp` (the raw write on another machine) appears only in
  `sync.ts`, `settings-keeper.ts`, `serve-from.ts` and `settings.ts` (the push), each of which saves through the
  receiving boundary, or leaves the machine alone, when it is fenced.
- The guard's spelling follow-up from 10a: `.get("receives")` and `['receives']` count as reads of the profiles too,
  with a test that each spelling is seen.

### Proof (`test/test_authority.py`, `service/authority-boundary.test.ts`)

- A revocation and a settle share one lock: a save waits for a transaction holding the store's write lock, the
  settle in it read the old value, and the copy after holds the new one (`OneLock`).
- A crash between the save and its copy refuses settles until the revisions match (`Crash`).
- The settings keeper saving a stale whole file while Who decides changes keeps the new value (both files).
- The page's change moves only its own row; the sync's save here keeps a Who decides saved during its round; the
  sync to a fenced host goes through its boundary with the host's copy as base, never the revision; a fenced host
  that can't is too old and nothing is written; the fence; the warnings line's peers.
- From the review round, each as found: a synced save with the fence up; the copy resolving as the file does; a
  save confirmed and vouched for; an older peer's refused writes never taking the boundary's history; the push
  getting the file as saved and never writing a fenced machine.
- **Not proven here:** the synced revocation and the Stable peer's fence on two throwaway cores (the plan's live
  proofs) need a core each and a channel's tag; they run with 10c's switch-on proof, where settles first read the
  copy. Serve from's boundary path is covered by the guard only (its script needs a real core).

## Part 10c, part 1: every answer through settle

Cut in two (the Assistant's answer, 2026-12-03): this part moves the answers, part 2 the three readers. Behind the
layer's switch, `settlement` (off): **off, every answer path is as before** (`TheAnswerCommand.test_switched_off_…`).

### One path: `settlement.py`

- **Where every answer goes in:** `shepherdr-task answer` is the one command every answer reaches today: the page's
  cards and the landing card (`service/actions.ts`, `--land`), voice (its `answer` action, the same route), the
  Assistant's own answers, `--follow-up`, `--review-more` and `--final-check`. With the switch on it asks
  `settlement.check` after today's checks that the wait is open and a reply (their words stay), before the answer does
  anything (its decision checked and kept, its words staged): a refusal stops it there, nothing written. Then
  `settlement.answer` settles **last**, still in the list's lock, once every check of the decision passed, so an
  answer refused by its own decision's check (a `--follow-up` with nothing to move) never closes the conversation
  (the review round's first blocker). A settle refused there leaves today's record unsaved and its staged words
  unsent (they go only once the list's save holds their token, answer_first). A settle that commits and a list save
  that then fails: the worker's `wait-for` reads the store's answer (9b), and the same command again is settle's
  first result and finishes it. Today's wait record carries the answer to its worker until 10d moves the sends.
- **`answer(s, t, wait, how, words, labels, by_person)`:** `authority.ready()` first (a copy behind the file is
  refused, `BEING_APPLIED`, and caught up for the next try), and again inside settle's transaction (`settle`'s
  `ready`, `authority.current`): a save whose copy didn't commit (`NotConfirmed`) after `ready()` said yes is never
  read as the old value (the round's third blocker); the wait recorded as its question if it isn't
  (`record_wait`, the migration of one wait); then `outbox.settle`, whose `may_settle` is asked inside settle's
  transaction with the authority copy read on the same connection (`authority_copy(db=…)`), resolved for the task as
  `settings.settings_for` resolves the file, then the task's own value. So a switch changed while a wait is open holds
  from then (edge case 3), and a settle commits wholly before a revocation's save or after it under the new value.
- **The caller** is the caller check's: the developer by their own shell or card (`vision_hold.by_person`), an
  Assistant by its terminal's labels, **its space from its labels, never from the task it answers** (8g: another
  space's Assistant is refused by id), staff and anything that can't be told apart refused. A refusal names who may
  settle it (`needs_rule.refusal_words`), also when the contract refuses the sender before `may_settle` is asked.
- **The need's facts** (`need_of`, one or two needs, each must let the caller): a review decision Herdr asked (the
  ask's `review`: a round, a follow-up, Final check) is a `decision`, so Who decides reads it as it stands now (the
  round's second blocker: Who decides saved as the developer while it was open); one kept for the developer when it
  was asked (the ask's `person`, #730) is also the `review-not-green` hold, read as its switch stands now; every other
  reply wait (a worker's typed ask, an inferred wait, a landing decision request) is a `wait`, handed up or not. A
  worker's own ask is no decision here: today it asks its Assistant only what Who decides leaves to it. **Turned
  down:** reading Who decides into every typed ask (row 3), which would refuse the Assistant answers it gives today
  with no switch saying so; and a landing request as a decision (Merge, not Who decides, decides a landing:
  `landing.py`'s own gates, as today).
- **Once:** the same answer again is the first result (#731); another is refused naming what won ("already settled
  by …"). The answer command's own "answered already" check comes first and keeps its words.
- **The 9b shadow** is not run with the switch on: settle decided.

### A hand-up's own card is the developer's

10a's follow-up: `needs-rule.json`'s `settle.sources` names a source whose own kind says who may answer it, whatever
row it reads: a hand-up's card (kinds.json's hand-up resolves only by the developer). Each question it covers keeps
its own row, so with Who decides the Assistant, the Assistant still settles a covered question (its take-back), while
an answer on the card itself is the developer's. Both readers, played from `may-settle.cases.json` (four cases).

### The open waits migrated

`migrate()` (`shepherdr-task _settlement-migrate`, run when the switch is turned on) records every open reply wait of
every task as its question, under its natural key (`question:<task>:<wait>`), in the very shape a typed ask records
itself (`ask_outbox.question_of`, one shape, the same bytes), each once: run again, nothing new; a wait an ask
recorded already is the same message; a wait answered already, its worker yet to move on, is no question. A wait it
misses is recorded when it is answered.

### The raw-compare rule for Need's words, in Needs' files

`test_repo.ClosedSets.test_needs_own_files_compare_a_needs_words_through_its_enum`: the words only `Need` has (`yes`,
`decision`, which layer 2 left out as everyday words) are a raw compare in Needs' own files (`needs_rule.py`,
`settlement.py`, `may-settle.ts`, `needs.ts`); everywhere else they stay out. A word another set shares stays the
ratchet's.

### The guard (`SettlementGuard`, widened)

Only `settlement.py` asks `needs_rule.may_settle`; today's answer write (`wait_record.settle_answered`) is made only by
the answer command, after `settlement.answer`, and by `overrides.settle_stale` (a hold gone: a clear, never a settle).

### Proof (`test/test_settlement.py`)

Its own Assistant settles, another space's and staff are refused with who may; the developer's hold is theirs, then
the Assistant's once the switch is turned off while the wait is open, and the other way round; a task's own value is
read; a copy behind the file refuses once and goes next; the same answer again, another told what won; the migration
of a populated set (a typed ask, an inferred wait, a conflict, an answered wait), each once and answerable once; the
answer command through settle, refused before today's record, untouched with the switch off. An answer reaching its
asker with the Assistant down: the closing is the store's, to the worker, pending until delivered (promise 6).

### Left for part 2 and 10d

- **Part 2:** the tray, voice and Radar read `needsOf` (their shadows first), and the switch-on proof live (with 10b's
  synced revocation and the Stable peer's fence on two throwaway cores).
- **From the review round, below the bar:** a question recorded before its task moved space still names the old
  Assistant, so the new one is refused by the contract until 10d's reconciliation carries open questions with a move.
- **10d:** the hand-up card recorded in the store with the sends, so `alert --settled` (the take-back) goes through
  settle too; today it closes the task lists' records only, after each covered question was answered through settle.
  A wait Shepherdr clears (`overrides.settle_stale`, a hold gone) closes its stored question by reconciliation.

## Part 10c, part 2: the readers through needsOf

Cut with the Assistant (2026-12-03): this part moves the readers; #928's project-setting request runs as its own task;
the live switch-on proof (every open wait migrated and answerable once on a populated copy, the readers' shadows clean,
an answer reaching its asker with the Assistant down, with 10b's synced revocation and the Stable peer's fence on two
throwaway cores) is part 3, after part 1 (#979) lands. Behind the layer's switch, `settlement` (off): **off, every
reader is as before** (`needs-readers.test.ts`, "switched off").

- **The switch reaches the readers in the snapshot.** `settlement` is now in `service/next.ts` `PLUGINS` (off by
  default, Settings › Plugins), so the snapshot's `off` carries it as it carries every switch, and the service's own
  readers read the same snapshot. Its rule is the one `authority.on` and `settings-safe.ts` `boundaryOn` read:
  Everywhere's `plugins_on` has it and `plugins_off` doesn't. `needs.ts` `settlementOn(snap)`: no `off` list (a test, an
  older service) reads as off.
- **Needs' owners, set once: `needs.ts` `ownedByNeeds`.** Today's actions with each owner read from Needs: the
  developer's exactly when a Level 2 need came from that action (`needsOf` keeps, inside, which action each need came
  from). With the switch on, the service sets them where it builds the snapshot's attention (`service/attention.ts`
  `attend`), so every count, the app badge, toasts, voice's tools, the glance feed and what may push read the same
  owners and still agree (the Assistant's answer, 2026-12-03: the badge must never say 1 while the tray says 0). So
  Needs you lists only what the rule gives the developer (#965's merged rule kept: a wait on an Assistant, another task
  or a process is never theirs). Reading them again moves nothing (proven on every demo day).
- **One door for the named readers: `attentionNow(snap, now)`.** Off: today's
  attention, the same object. On: `ownedByNeeds`, so a reader is right on a snapshot the service didn't build too (the
  page's own projection, a test).
- **The readers:** the tray (`needs-you.ts` `needsYou` and `waitsOnPerson`, read by the glance feed and the chat's
  wait-owner and news rows) reads the service's attention, which carries Needs' owners already: it is on the first
  screen, and the door would bring the rule table there (6 kB over the first screen's budget; turned down). What
  reaches a device and the glance feed's Ready rows (`service/push.ts` `alertsOf`) and voice (`service/voice-hear.ts`
  `needsNow`) read through the door. Radar read it too until layer 18 deleted the prototype (#406).
- **Chosen:** keep the readers on today's `Action` (its card, words, keys and links as the app draws them) and move
  only whose it is. **Turned down:** drawing the readers from `NeedRecord`, which would change every key the push
  ledger, phone tags and glance items hang on in the same step; and reading the switch on the service only, which
  would leave Radar and the chat rows on today's answer.
- **The shadow:** `needs-compare.ts` `compareOwners(snap)`: each action whose owner Needs reads differently, with its
  named fix (`words-raise-nothing`, `landing-is-the-assistants`); one with no name fails its test. Every demo day: each
  reader's items that differ belong to those actions, and each is named.
- **The pinned card:** with the switch on, a question card and an Assistant's typed ask stay in the tray however much
  talk comes after, and with the Assistant stopped, until their record goes (`needs-readers.test.ts`).
- **The guard** (`test_repo.NeedsReadersGuard`): the readers above never call `attentionOf`, `yours` or
  `projectAttention`, nor read `.attention.actions`: whose an action is comes only through the door.
- **Every switch in one list** (the developer's ask, 2026-12-03): each switch read from `plugins_on` is declared in
  `PLUGINS`, the list the service (`pluginOn`, a Settings toggle) and the page (`off`) both read; `task-archive` and
  `task-owner` as `hidden` (not listed in Settings › Plugins, turned on by their switch-on step). Found doing it: a
  Settings toggle of any plugin dropped from `plugins_on` every id `PLUGINS` didn't declare, so it switched those layers
  off unseen (`task-archive`, `task-owner`, and `settlement` before this part). No page reader of `off` acted on a switch
  that was really off: the page reads it only for its web plugins, all declared. The guard: `test_repo.LayerSwitches`,
  with a test that a missing switch is seen.
- **From the review round (its blocker):** part 1's `settlement.need_of` read a landing decision request (its `review:
  landing` mark, landing.ask_fields) as a review decision, so with Who decides at the developer `may_settle` refused its
  own Assistant while the readers showed it as the Assistant's. A landing request is a wait, as part 1's note says
  (Merge decides a landing): fixed in `need_of`, tested with Who decides changed while it is open
  (`test_settlement.WhoMaySettle.test_a_landing_request_is_its_assistants_whatever_who_decides_says`). The demo's day
  lists `settlement` as off, as the service does. Below the bar, for part 3 or Needs' step 2: a landing task that
  leaves Needs you shows in the web app under Working still saying "Ready for review", and the glance feed drops it
  (it shows only work and merging rows): it should say who it waits on and since when (#965); the shadows read
  `needsYou`, not the chat's question tray (`openQuestions`), and not the glance feed's removals.
- **Not moved here:** the Tasks panel's counts, groups and badge read the service's attention, so they follow the
  owners it sets; they are not yet drawn from `needsOf`'s records (one need per hold, a hand-up counted once:
  `compareWithToday`'s other fixes), which is Needs' step 2.

## Part 10d, part 1: the first send through fan_out, reconciliation, 8i and the two-core proof

Cut in two (the Assistant's answer, 2026-12-03): this part builds the live seam and its first send, keyed
reconciliation of the stored questions, 8i's table and the live two-core proof; part 2 moves the other sends (list
below, also on #834). Behind the layer's switch, `settlement` (off): **off, every path is as before**
(`test_fan_send.SettingNews.test_switched_off_records_nothing`, `test_reconcile.Switch`).

### The words

- **Owed:** a recipient whose mark still waits for a try (pending, held or failed). A send types only what a record
  owes, so a pass that died before typing types it next time, and one whose typed mark was saved never types it
  again. A pass that dies between the paste and its typed mark never types it again either (part 2: its try claimed
  as `unknown` before the paste).
- **Carried:** a stored question re-addressed to the Assistant of the space its task moved to, superseding the old one.
- **Repair:** what the sweep had to fix because an event missed it; counted per module (communication.md, "The safety
  sweep": a count above zero is a missed wake to find).

### Delivery's live fan-out: `fan_send.py`

- **Interface:** `send(event, agents, *, id) -> {record, same, supersedes, refused, owes}`; `agents_of(terminals)`
  (herdr-core's live terminals as fan_out's agents, their address from `caller.role_of`, their space by id);
  `open_of(kind)` (the records still owed, none superseded, in fan_out's `open` shape, read through
  `outbox.of_kind`); `typed(id, recipient)`; `terminals(sent, agents)`.
- **One record before anything is typed:** fan_out's answer is written with `outbox.deliver` under the event's
  natural key, a pending mark per recipient; the same cause again is that record (nobody new), still owed until its
  try; a supersede withdraws the older record's untried marks in the same pass (8f: the older is never typed after
  the newer; a mark already typed stays). Refused (stale, wrong-scope, wrong-sender) or nobody in scope: nothing
  recorded.
- **An older sequence never supersedes** (#955's follow-up): fan_out's rule, played from `fan-out.json`: under the same
  coalesce keys, a payload whose `seq` is not higher than the open record's is `refused: stale`, nobody told. A
  setting's `seq` is the settings file's revision (10b's counter).
- **A kind's scope is read back from its own envelope** (`SCOPES`): a setting's payload `scope` (`project:<id>`,
  `task:<key>`, `everywhere`). Turned down: a column of the scope beside the envelope (a second record of it).

### The first send through it: the Assistants' setting news

`assistant_settings.settings_pass`, with `settlement` on and a file that carries its revision: each changed line is
one `setting` record (`setting:<space>:<key>:<revision>`) to the space's Assistant fan_out finds (concerns:
assistant, by space id), and only the lines a record owes that Assistant are typed, in today's one notice; each is
marked typed once it went. So a pass that lost its label after the mark is never typed twice, a busy Assistant gets
it next time from the same record, and a newer change before the try withdraws the older. A notice that could not be
typed (a shell in front, the Assistant's restart failed) never goes to the held queue, which could drop it while its
record said typed: its record and the label stay as they were, and the next pass tries again. What stays
as before, said: the whole block to an Assistant started before (no single setting), the `instructions` line
(Shepherdr's own), an Assistant that started after its record (not in it), a file with no revision yet, and any store
error (the line goes as today). `changed_by` says `developer` until Settings' change record names who (layer 13).

### Keyed reconciliation: `reconcile.py`

- **Interface:** `task(ref, t)` (one task's questions made true to it now) -> `{carried, cleared}`; `current(ref, t,
  wait)` (the open question for that wait, carried first) -> its id; `at_move(ref, t)`; `sweep(tasks)`;
  `sweep_pass(report)`; `repairs()`.
- **Carried with a move** (10c's follow-up): a question its task brought from another space is re-addressed to the new
  space's Assistant as `question:<task>:<wait>@<space>` (`.2`, `.3` when it comes back), superseding the old, so the
  new Assistant may settle it and the old one is refused (`other-space`); the answer still reaches its asker.
- **Cleared when its wait is over for good** (10c's "Left for 10d"): a stored question whose wait the task's record
  shows answered or settled (`overrides.settle_stale`, an answer from before the switch) is closed as moved on, by its
  own asker's record. A wait that only moved on may come back under the same id (wait_record's reopen), so its
  question stays open and answerable.
- **One lookup through a carry:** `outbox.latest(id)` follows a question's supersedes to the one that stands now;
  `ask_outbox.live_id` reads through it for wait-for, its receipts, its answer's mark and the settle shadow, so a carried
  question never reads as gone.
- **At the event, and by the sweep:** edit `--space` calls `at_move`, and `settlement.answer` reconciles its own key
  (`current`) before it settles, so a missed carry never refuses the right Assistant. The scheduler's round runs
  `sweep_pass` (its pass `reconcile_error`, after the news), at most once per 5 minutes, jittered; each carry or clear
  it makes is a repair, counted in `<store>/.repairs.json` by module. **Not here:** a move to another folder
  (`--move-to`) makes a new task key before its worker starts, so it has no open question to carry.
- **The guard** (`test_repo.FanOutGuard`): `fan_out.fan_out` has one live caller, `fan_send.py`; `outbox.of_kind` is
  read only there; a question is carried (`@{space}`) or closed as moved on only in `reconcile.py`.

### 8i: each promise's failure state after layer 10's modules (`test/test_promise_failures.py`)

| Promise | Its failure state, through layer 10's modules | Test |
|---|---|---|
| 1 Work never stalls unseen | an owed setting shows Not yet confirmed, since when | `test_1_…` |
| 2 No message lost unseen | a superseded setting reads withdrawn, the newer owed; nothing dropped | `test_2_…` |
| 3 Saved work never lost | a settings save whose copy didn't commit is NotConfirmed, and settles wait, said | `test_3_…` |
| 4 Nothing decided silently | not this layer's: the hand-in's list (10b part 2 adds the Assistant's own choices) | `test_assistant_decides` |
| 5 Only the Assistant talks to the developer | a worker's fan-out and its settle are refused, said | `test_5_…` |
| 6 Nothing that needs the developer lost | a moved task's answer still reaches its asker, pending until taken | `test_6_…` |
| 7 Done says what is proven | not this layer's modules | layer 8's |
| 8 Switches are law | an older setting replayed never overrides a newer one (stale) | `test_8_…` |
| 9 Improves from what it finds | the sweep counts each repair it had to make | `test_reconcile` |

### The live proof on two cores (`test/test_two_cores.py`, opt-in `SHEPHERDR_REAL_CORE=1`)

Two throwaway herdr-core sessions; `a` links `b` as a machine (`--via 'sh -c'`), and every step on b runs over that
link (`hc exec --on vmb`) with b's own store and settings file, `settlement` on:
- a Stable peer's whole-file write through `<file>.sync-tmp` fails at b's fence, and b's file and copy stay as they
  were;
- a synced revocation through b's boundary (`shepherdr-task _settings-save` over the link) moves b's copy to the next
  revision, and b's settle of a review decision then refuses the Assistant it let before; given back, it settles;
- fan-out live on b: one setting news is typed once into sp1's Assistant's terminal, never into sp2's (one folder);
  sent again, nothing; an older revision refused and typed nowhere.

**Not proven here:** the readers' shadows and the pinned card live (10c part 2's), an answer reaching its asker with
the Assistant down on a real service (proven on the store in `test_settlement`).

### Left for 10d, part 2 (also on #834; part 2 closed the review items, the rest is part 3, below)

- The other sends through `fan_send`: hold and resume to a scope (8b; no live hold command yet), usage-limit notices
  (8e), stalls one per cause (8c), heads-ups (8j), `project-at-rest` news (#696), reactions and switch offers; the
  hand-up card recorded with the sends, so `alert --settled` goes through settle.
- The stall display and the sweep's repair counts on screen (diagnostics), the tick's other rounds as the sweep, and
  every clock that drops, sends or closes removed.
- The token rules' filter, coalescing and references, and the budget replay on a recorded day.
- `changed_by` from Settings' change record (layer 13) instead of `developer`.

### Must-adds, each to its test or its part

| Item (#834, rebuild.md) | Where |
|---|---|
| 8a every answer path checked against the wait's owner (#750, #274) | The rule: `may-settle.cases.json` (staff, Shepherdr, another space, row 1, row 3); every path through it: 10c part 1 (`test_settlement`, `SettlementGuard`) |
| 8b hold and release fan out to a scope once; a hold beyond its one task (from layer 2) | `fan-out.json`'s hold and resume cases; the shape: `control.json`'s project hold |
| 8c one open wait per cause | `fan-out.json`'s stall renewal |
| 8d setting news wakes only who it concerns | `fan-out.json`'s setting cases (concerns, scope); `setting` is next-turn in kinds.json, so it never starts a turn |
| 8e usage-limit notices one fan-out record | `fan-out.json`'s usage-limit cases |
| 8f a superseded directive withdrawable and delivered once | `fan-out.json`'s superseding heads-up; the contract's move to superseded (`control.json`); withdrawing untaken marks: 9c |
| 8g no fan-out across spaces or same-folder spaces | `fan-out.json` (a space sharing the folder) and `may-settle.cases.json` (its Assistant refused) |
| 8h a time window across midnight fires | Already fixed (#559): `test_task_schedules.test_an_overnight_window_runs_through_the_night` |
| 8i each promise's failure state checked after every module (#438, #595, #696) | 10d part 1: `test_promise_failures` (the table above); #696 (`project-at-rest` news): 10d part 2 |
| 8j main-moved heads-ups held | Covered: the contract's held reach (`control.json`); `fan-out.json`'s same cause |
| 8k a wake only if idle (#741) | 9c's send gate (the contract's delivery class says wake; the gate types it only to a resting agent) |
| The raw-compare rule for `need`'s words, `yes` and `decision`, scoped to Needs' files (from layer 2) | 10c part 1: `ClosedSets.test_needs_own_files_compare_a_needs_words_through_its_enum` |
| Edge case 3: settlement authority never outlives its switch | The rule stores nothing (the revoked case in `may-settle.cases.json`); the boundary: 10b |
| Edge case 6: quiet tests and builds keep their protection in the stall table | 10d |
| The developer's words on workers and the Assistant (#834, 2026-12-02): a worker's question goes to its Assistant first, a worker never addresses the developer, the developer may be brought to a worker by the Assistant | The contract's `staff-never-to-developer` (layer 2); `may_settle` refuses staff; being brought to a worker: 10c's answer paths |
| Who decides covers what it covers; an Assistant may set a task's Review, rounds and proof, listed on the Start card and hand-in; #920's items | `may_settle` reads Who decides live; who may set Review, rounds and proof on one authority record, with #920's must-keeps: 10b part 2 (`authority.may_set`, `test/test_assistant_decides.py`); the reviewer-fallback items: layer 13 |
| #928's project-setting request under Needs you | Its own task, beside 10c part 2 (an `override` need, row 1: `developer-only` in the rule already) |
| #883's must-keeps (Needs you holds only what is the developer's; the hand-up group's take-back) | Unchanged: their tests pass as they are (the switch off); the landing answer goes through `settle` in 10c part 1, Needs you's reader in part 2, the take-back with the hand-up card's record in 10d |
| Proof: the settle under a revocation, the synced revocation, the Stable peer's fence, the crash between save and copy, the keeper's stale whole file | 10b |
| Proof: the cutover (every open wait migrated and answerable once, the readers' shadows clean, a card pinned until answered, an answer reaching its asker with the Assistant down) | 10c: the migration, answerable once, and the answer to its asker in part 1 (`test_settlement`); the readers' shadows and the pinned card in part 2 (`needs-readers.test.ts`); the whole cutover live on two throwaway cores in part 3 |
| Proof: one answer wakes every eligible recipient, a dropped wake recovered by the sweep and counted, the budget table on a recorded day; numbers | 10d |

## Part 10d, part 2: a try claimed before the paste, and the proof through the pass

Cut again (the brief: what one review round holds): this part closes part 1's two review items; part 3 (below, and on
#834) moves the other sends. Behind `settlement` (off), as part 1: off, nothing here runs.

### A try claimed before the paste (`fan_send.trying`, `untried`)

- **The gap:** part 1 marked a setting notice typed only after `hc send` returned, so a pass that died between the
  paste and that mark left it pending, and the next pass typed it again.
- **The claim:** `news_send(…, claim=)` asks the caller right before `hc send`, once every check passed (in front,
  nobody typing, at rest, no prompt): `settings_pass` claims each recorded line there with `fan_send.trying(id, to,
  terminal)`, which moves its mark to `unknown` (communication.md, "The marks": a try made whose result is lost), with
  where and when. Then the paste; went, `typed` (unknown -> typed); not sent, `untried` (unknown -> failed: owed, the
  next pass types it). A mark that failed before goes back to pending first (Send again), as marks only move forward.
- **Died after the claim:** the mark stays `unknown`. It is not owed, so no pass types it again on its own, and the
  sender reads it as Not yet confirmed (the contract's `seen`). Chosen: never typed twice over never lost unseen
  being proven by evidence now, as communication.md G3 says: with no id in its text and no log read, nothing proves the
  Assistant never had it, so Send again is someone's deliberate act. Turned down: typing an `unknown` setting again
  because a second read changes nothing (G3's applied-once leave): a setting is no command, and "typed once" is the
  promise part 1 made. Its limit showing it stalled is the stall display's (part 3).
- **A claim the store refused** (a save error): nothing is pasted, the claims kept so far go back to owed, and the
  pass says `settings_error`; the next pass tries again.
- **Only a try that may have reached it stays `unknown`** (the review's two blockers, fixed after the round, not
  reviewed again): a claimed paste whose `hc` never started (an `OSError` at launch) is not sent, so its claim goes
  back to owed; and an exited Assistant started again with the notice as its first message is claimed before that
  handoff, so a pass that dies after it never hands the same notice over twice.
- **The guard** (`FanOutGuard.test_only_the_fan_out_send_claims_a_try`): a mark moves to `unknown` only in
  `fan_send.py`.

### The two-core proof through the pass itself (`test_two_cores`, opt-in `SHEPHERDR_REAL_CORE=1`)

On b, two Assistants are stand-in agents (`test/timing_agent.py`: named claude, reporting their status as Claude Code
does), sp1 and sp2 on one folder, each told its settings at its start (`session_note`). A save of sp1's own setting
through b's boundary moves the revision; then `settings_pass` itself runs on b:
- while sp1's Assistant works, nothing is typed and its record stays owed (it is never typed into a turn);
- once it rests, the next pass types it once (through the claim: pending, unknown, typed), and a pass after that
  nothing;
- sp2's Assistant hears nothing.

What it proves is today's idle-only send: the notice is pasted on its own once the Assistant rests, which starts a
turn there. The contract's next-turn rule (communication.md: it rides on the next message typed or the next command's
output, never a turn of its own) is part 3's, with the token rules.

### Proof

`test_fan_send.SettingNews` (a pass that dies after the paste never types it again and reads Not yet confirmed; a
paste that failed after its claim goes next time; a claim the store refused pastes nothing), `test_dialog_hold`
(`news_send` asks its claim only right before the paste, and pastes nothing without it), `test_two_cores` (above),
`test_repo.FanOutGuard`.

### Left for 10d, part 3 (also on #834)

- **First, the task's own conversation recorded at its start.** A heads-up (`re` required: `request.schema.json`) and a
  hold, resume or amend (a direct's `re`: its task) name the task's conversation, and no live path records a task's
  brief as one yet: the contract refuses them (`unknown-conversation`). Then heads-ups (8j: one per collision, the
  newer superseding what was never typed) and hold and resume to a scope (8b) go through `fan_send`.
- **Stalls one per cause (8c), the stall display and the sweep's repair counts on screen, the tick's other rounds as
  the sweep, every clock that drops, sends or closes removed:** one piece, since a stall line today rides in the news
  pass's queue beside every other line to an Assistant (`news.py`'s outbox), and moving it out is the sweep's work.
- Usage-limit notices (8e) and `project-at-rest` news (#696: its news isn't built yet), reactions and switch offers.
- The hand-up card recorded with the sends, so `alert --settled` withdraws it through settle.
- The token rules' filter, coalescing and references, and the budget replay on a recorded day.
- `changed_by` from Settings' change record (layer 13) instead of `developer`.
- From part 2's review: a setting's record is keyed by the whole file's revision, so an unrelated save (another space's
  setting) after a claim makes a new record and the same words can go again: key it by the setting's own change. Ride
  setting news on the next message (next-turn) and prove it. A mark shows on the page only with the Conversations and
  marks switch (`service/main.ts`).

## Part 10d, part 3: the task's own conversation, heads-ups, and a setting keyed by its own change

Cut again (the brief: what one review round holds, in its order): the first two items above and the heads-ups that
the first unblocks; the rest is part 4 (below, and on #834). Behind `settlement` (off), as parts 1 and 2: off, nothing
here runs (`test_task_conversation`'s and `test_fan_send.HeadsUps`' switched-off cases).

### The words

- **The task's conversation:** the `task` request its space's Assistant opened (kinds.json: "the work itself, with its
  brief by reference"), under its natural key `task:<task>`, from `assistant:<space>` to `worker:<task>`. Every other
  conversation of a task hangs under it.

### The task's own conversation: `task_conversation.py`

- **Interface:** `record(ref, t, space, brief)`, `typed(ref, terminal)`, `ensure(ref, t, space)`; `id_of(ref)`,
  `worker_of(ref)`.
- **At its start** (`start_gate.begin`): the brief recorded before its agent is launched with it (the outbox's rule:
  recorded before the first try), its `rev` the brief's sha-256, `made` the start's own time; the launch went, one try
  kept on its mark (typed, Not yet confirmed). A launch the gate refused leaves it recorded and untried; a start again
  keeps the first record (its words then).
- **Recorded first by what names it** (`ensure`): a task started before the switch has no record, and its brief as
  typed then is gone, so it is pinned by its prompt. Turned down: recording every running task at the switch's turn
  (a migration pass): nothing needs a task's conversation until something names it.
- **A store that can't be written never stops a start:** `begin` swallows it, and `ensure` records it at its first need.
- **What it unblocks:** a hold, resume or amend (a direct's `re`) and a heads-up (`re` required) are now the
  contract's to check on deliver (`test_task_conversation.WhatNamesIt`: a resume from another space is not-allowed, an
  amend that skips a revision stale). Hold and resume to a scope (8b) still have no live command: part 4.

### Heads-ups through `fan_send` (8j; `heads_up.py`)

- With `settlement` on, a collision is one `heads-up` record (`heads-up:<task>:base-moved:<hash of what collides>`)
  to its task's worker, naming its conversation, typed once through a claimed try as setting news is (part 2):
  pending, claimed `unknown` right before the paste, `typed` once it went, `failed` (owed) when it didn't. A pass that
  dies after the paste never types it again, even when the base moved on meanwhile with the same collision: keyed by
  what collides (`mark()`), never the base's newest commit. A newer collision before the try supersedes the older
  (its untried mark withdrawn): the worker gets one, the newest.
- **A record already under its natural key is that record** (`fan_send.send`): whatever the words now (a heads-up's
  names the base's newest commit), nobody is told again from it.
- **The worker by its task's key:** a worker's terminal labels carry the task list's own key (`<slug>#<n>`), which the
  contract reads as a slot, so `agents_of` can't name it as its conversation does. The heads-up names its one agent
  itself (`worker:<task>`). Follow-up: `caller.role_of`'s worker address and the task's key made one.

### A setting keyed by its own change (part 2's review)

- `settings_pass` asks `fan_send.newest(kind, scope, keys)` for the setting's newest record in the space: the same
  words (its line, kept as the record's body) and value are that change, so its record and `seq` stay that change's;
  only other words are a change at the file's revision now. An unrelated save after a claim or a try types nothing
  again; a value that comes back (3, 4, 3 rounds) is a change of its own. Turned down: keying by the value alone
  (Review's value stays `on` while its rounds move), and by a hash of the value in the id (a value that comes back
  would be its old record, typed already).

### The guard (`FanOutGuard`, widened)

`test_a_task_s_conversation_is_recorded_only_at_its_start_and_messages_only_by_their_own_module`: a `task` message is
made only in `task_conversation.py`, and `outbox.deliver` is called only by the modules that own a kind's send
(`ask_outbox`, `fan_send`, `page_send`, `reconcile`, `settlement`, `task_conversation`).

### Proof

`test_task_conversation` (the record, its start, what names it), `test_fan_send.HeadsUps` (on a real throwaway repo:
one record typed once, a dying pass never typing it again, a paste that failed owed, the newer superseding),
`test_fan_send.SettingNews` (an unrelated save after a claim and after a try, a value that comes back), the guard.
**Not proven here:** a live two-core run of the heads-up (the two-core proof stays the settings pass's).

### The review's three blockers (fixed after the one round, not reviewed again)

- **A question recorded before its task's conversation stays answerable.** A task from before the switch has open
  questions naming `task:<task>` already; recording the task later (`ensure`) made the book replay each question
  before its parent, refused, so it could not be settled. The book now leaves out a parent recorded after the message
  that names it (`outbox._rooted`, by recorded order), as it did for one not recorded at all: each message replays as
  it was when recorded (`test_task_conversation.AfterItsQuestions`).
- **A collision back after it was withdrawn is told anew.** A record under its natural key whose every mark was
  withdrawn before any try is no longer that record: the cause back again gets the key's next id (`.2`, `.3`, as a
  carried question), never taken as told (`HeadsUps.test_a_collision_that_comes_back_…`).
- **A value learned through the session hook makes its return news.** Each setting record keeps what its Assistant's
  label showed for that line when it was made (the payload's `was`); its newest record is reused only while the label
  still shows that. A label that moved since (a `/clear` read the setting through the hook, no record did) makes the
  value now a change of its own (`SettingNews.test_a_value_learned_through_its_session_hook_…`).

### Follow-ups from the review (below the blocker bar, also on #834)

- A store read that fails on the next pass after a claimed heads-up falls back to the old path and types it again:
  with `settlement` on, leave it queued until Delivery can read its claim.
- A recorded hold doesn't govern the heads-up's send yet (an idle held worker still gets it): honour the contract's
  held reach at the send, with the hold's live command (part 4).
- The contract lets another space's Assistant record a hold or amend on a task (only a resume of another's hold is
  refused): check the task's own space for all three before wiring their live sends.
- A start the gate refused and then started in another space keeps the first record's sender and brief, and `typed`
  marks it whatever the switch says: bind the mark to the brief and space of the launch that went.
- The worker's address from its terminal's labels (`caller.role_of`), above.

### Left for 10d, part 4 (also on #834)

- **The hand-up card recorded with the sends,** so `alert --settled` withdraws it through settle: the contract's
  `hand-up` requires `options` and `recommended`, and today's hand-ups may have no choices (`alert --task` without
  `--choice`). A contract change first (options optional on a hand-up, or the card's own Answer and Keep as options).
- Stalls one per cause (8c), the stall display and the sweep's repair counts on screen, the tick's other rounds as
  the sweep, every clock that drops, sends or closes removed (one piece, with its UI).
- Hold and resume to a scope (8b) once a live hold command exists; usage-limit notices (8e), `project-at-rest` news
  (#696), reactions and switch offers.
- The token rules' filter, coalescing and references, the budget replay, and setting news riding on the next message
  (next-turn) with its proof; `changed_by` from layer 13.

## Part 10d, part 4: part 3's review items and the hand-up card in the store

Cut again (the brief: what one review round holds, in its order): part 3's review items and the hand-up card; stalls,
the sweep and its screen are part 5 (below, and on #834). Behind `settlement` (off), as parts 1 to 3: off, nothing
here runs (`HandUpRecord.test_switched_off_records_nothing`, `HeadsUps.test_switched_off_…`), except a task's agents'
address (`caller.role_of`, below), which is how every caller is named, switch or not.

### Part 3's review items

- **A heads-up whose store can't be read is kept, never typed the old way** (`heads_up._recorded` -> `ERROR`): with
  the switch on, a store error leaves the heads-up on its task for the next pass. Typing it as before could type a
  claimed try a second time. Turned down: falling back after N errors (a stuck store would then type it twice).
- **A recorded hold holds the heads-up** (the contract's held reach, `control.json`): `outbox.holds(cid)` reads the
  holds still live on a task's conversation (a hold direct not yet ended by its resume) from the book itself; while
  one stands, the heads-up is recorded and owed, never typed (`HELD`), and the pass after its resume types it once.
  Its mark stays pending: no held cause names a hold (`HeldCause` is the agent's own state), and adding one is the
  contract's change for when the hold's live command comes.
- **Another project's Assistant directs none of a task's conversations** (`protocol.py` and `contract.ts`'s `take`):
  a hold, amend or resume from an Assistant whose project didn't open the task is `not-allowed`
  (`control.json`'s two new steps); the developer and Shepherdr still may.
- **A task's agents are named by their task's key** (`caller.task_of`, `role_of`): launch labels a task's terminals
  with its list's own key (`shop#4`), which the contract read as a slot. `role_of` reads the number through that
  list's prefix (its folder's before it has one), so a worker is `worker:SHOP-4` everywhere: `caller()`,
  `fan_send.agents_of` (which now also finds its space in `shepherdr.task.space`), the held command's row. A list that
  can't be read is unplaced (staff to every rule), never the slot form.
- Still a follow-up: a start refused and then started in another space keeps the first record's sender and brief.

### The hand-up card recorded with the sends (`settlement.record_hand_up`, `take_back_hand_up`)

- **The contract first:** a hand-up's `options` and `recommended` are optional, as a question's (a recommendation
  needs options); one with no choices is answered in words, never a pick (`protocol/fixtures/hand-up.json`).
- **Recorded:** `alert --task` writes `hand-up:<its lead>` from the caller check's sender (the Assistant) to the
  developer, its choices as options when it has two or more (none recommended: today's carry none), `need: decision`.
  Asked again in the same words, the same record; in new words, `hand-up:<lead>.2` superseding it.
- **Closed through the store:** `alert --settled` from the Assistant is its withdrawal through `settle` (the contract
  lets only that conversation's Assistant; another space's is refused and the card stays open in the store); from the
  developer's card (the service runs it with no terminal) it is Shepherdr's take-back on its sender's behalf,
  `taken-back:<id>` (`outbox.take_back`, as settle takes one back when every question it covers is settled).
- **It covers no question yet.** The contract's take-back answers every question it covers with its words, while
  today's `--settled` gives the wait back to the Assistant to answer: covering them now would close each question in
  the store while its wait stays open, and the Assistant's answer would then be refused. The covers come with the
  answer paths (part 5).
- **The store decides first** (the review's two blockers, fixed after the one round, not reviewed again): a hand-up
  asked again by another space's Assistant than the one that handed it up is refused before its card's words change
  (`settlement.hand_up_refusal`); `--settled` closes the record before the task list's take-back
  (`needs._close_hand_up`), so a refusal, or a write the store didn't save, changes nothing and the same command
  again finishes both. A store that can't take the first record never stops the hand-up: said on stderr.

### The guard (`FanOutGuard`, widened)

`test_a_hand_up_card_is_recorded_and_closed_only_by_settlement_and_a_hold_read_only_at_the_send`: a `hand-up` record
and `outbox.take_back` only in `settlement.py`; `outbox.holds` only in `heads_up.py`.

### Proof

`test_fan_send.HeadsUps` (a store read failing after a claim; a hold until its resume), `test_fan_send.Agents`,
`test_caller`, `test_protocol` (control.json's steps, hand-up.json, in Python and Bun), `test_hand_up.HandUpRecord`
(through `shepherdr-task alert`), the guard. **Not proven here:** a live run on two cores.

### Left for 10d, part 5 (also on #834)

- **Stalls one per cause (8c), the stall display and the sweep's repair counts on screen, the tick's other rounds as
  the sweep, every clock that drops, sends or closes removed:** one piece, with its UI (docs/design.md, the UI skills,
  shots at 390 px and desktop, light and dark).
- The hand-up's covers (its covered questions closed with its answer) with the answer paths; a held mark's cause for
  a hold.
- From part 4's review (below its blocker bar): the record's options from the card's own cleaned choices, and a
  card with one choice (the contract's options take two or more); a held heads-up whose collision clears is left
  pending (withdraw it); a hold saved between the scan and the claim (check it in the claim's transaction once a
  live hold command exists).
- Hold and resume to a scope (8b) once a live hold command exists; usage-limit notices (8e), `project-at-rest` news
  (#696), reactions and switch offers.
- The token rules' filter, coalescing and references, the budget replay, and setting news riding on the next message
  (next-turn) with its proof; `changed_by` from layer 13.
- From part 3's review: a start refused and then started in another space keeps the first record's sender and brief.

## Part 10d, part 5: part 4's review items and the hand-up's covers

Cut again (the Assistant's answer, 2026-12-03): part 4's and part 3's review items, then the hand-up's covers; stalls,
the sweep and their screen are part 6 (below, and on #834). Behind `settlement` (off), as parts 1 to 4: off, nothing
here runs (`HandUpRecord.test_switched_off_records_nothing`, `test_task_conversation`'s switched-off cases).

### Part 4's and part 3's review items

- **The hand-up record's options are the card's own** (`settlement.record_hand_up`): its choices cleaned as the card
  shows them (`hand_up.choices_of`: one line each, no repeats, no blanks), so the record never has an option the card
  lacks. **A card with one choice** records it: the contract's hand-up options now take one or more
  (`ask.schema.json`, a step in `protocol/fixtures/hand-up.json`), since its card always takes words too. Turned down:
  the card's own "Answer in chat" as a second option (it is the words path, not a pick).
- **A held heads-up whose collision clears is withdrawn** (`heads_up._withdrawn`, `fan_send.withdraw_open`): clean
  again, or its task left Working, every heads-up record still owed on that task (held by a hold, or a paste that
  failed) has its untried marks withdrawn, so the resume after never types a collision that is gone. A try made stays.
  A store that can't be read keeps the heads-up on its task for the next pass.
- **A start refused, then started with another brief or from another space, takes that launch's record**
  (`task_conversation.record`): a record never tried (its gate refused the launch) is replaced by `task:<task>.2`
  (`.3`, …): the same Assistant's supersedes its own; another space's withdraws the first by its own sender (only a
  request's sender takes it back, and nothing of it reached anyone). A record tried already, or the same sender and
  brief, stands. `current(ref)` names the newest, which a heads-up's `re` and the hold read follow. **Its typed mark
  follows the switch and the launch** (`typed(ref, terminal, space, brief)`): only while `settlement` is on, and only
  on the record whose sender and brief are that launch's.
- Still a follow-up: a hold saved between the scan and the claim (check it in the claim's transaction once a live hold
  command exists); a worker's question still names `task:<task>` after its task's record moved to `.2`
  (`ask_outbox.question_of`).

### The hand-up's covers

- **Recorded:** `alert --task` covers each handed-up task's wait as its question (`question:<task>:<wait>`, recorded
  first by `record_wait` if it wasn't, a carried one by its newest id), with any still open that its newest record
  covered; one already settled, or asked in parts, is left out (the contract refuses covering it).
- **Closed with its answer:** the developer's answer on each task's wait (the card's choice Herdr does on each wait,
  `task-decide`) settles that question through settle, and the last one leaves the hand-up nothing open, so it is
  taken back in that same write (`outbox.settle`); the card's take-back after finds it closed.
- **A take-back gives its questions back** (`outbox.take_back(id, words, by)`): today's `--settled` gives each wait
  back to the Assistant to answer, so the record is withdrawn (the Assistant's own `withdrawal:<id>`, which the
  contract lets only that conversation's Assistant make, or the card's `taken-back:<id>` on its sender's behalf) and
  every question it covers stays open. Turned down: settle's withdrawn, which answers each covered question with the
  take-back's words (communication.md, "A hand-up that covers several questions") and would then refuse the
  Assistant's own answer to its worker. That one fits once the developer's words reach the workers as the hand-up's
  own answer, not as words in the Assistant's chat.

### Proof

`test_hand_up.HandUpRecord` (cleaned options, one choice, covers, the developer's answer on each task closing the
hand-up, both take-backs giving the questions back, a settled question never covered), `test_fan_send.HeadsUps` (a
held heads-up whose collision clears, one whose task left Working), `test_task_conversation` (a refused start then a
new brief, then another space; typed only for its own launch and switched on), `test_protocol` and
`bun test service/protocol` (the one-choice hand-up), `test_repo`.

### The review's blocker (fixed after the one round, not reviewed again)

- **A git read that failed withdrew a held heads-up.** `collision()` reads a failed check as no collision, so a held
  heads-up was withdrawn while its branch still conflicted, and the worker heard nothing after. A heads-up still owed
  is now withdrawn only when git confirms the branch merges cleanly (`github.merges_cleanly`); else it stays on its
  task for the next pass (`HeadsUps.test_a_git_read_that_fails_never_withdraws_a_held_heads_up`).

### Follow-ups from the review (below the blocker bar, also on #834)

- A card's pick sent to the Assistant's chat takes the hand-up back with its questions open (by design here: the
  Assistant answers them); the card's answer through settle on the hand-up itself is the answer path still to wire.
- A covered question carried to another space (a moved task) is checked by its old id when deciding the hand-up has
  nothing open: resolve a carried question to its newest inside settle's transaction.
- A refused start retried in another space: its new record shows in the task's saved space's chat until the launch
  saves the new space; stamp the record with the launch's destination space.

### Left for 10d, part 6 (also on #834)

- **Stalls one per cause (8c), the stall display and the sweep's repair counts on screen, the tick's other rounds as
  the sweep, every clock that drops, sends or closes removed:** one piece, with its UI (docs/design.md, the UI skills,
  shots at 390 px and desktop, light and dark). What entangles it: a stall line today rides in `news.py`'s pass and
  outbox beside every other line to an Assistant (`stall_of`, `late_wait`), the app's stall list is `stalls.py` and
  `stall_history.py`, the queue's own stalls are `queue_stall.py`, and the rounds that would become the sweep are
  `tick.py`'s and `automations.py`'s (its `stalled` event's 30-minute clock).
- Hold and resume to a scope (8b) once a live hold command exists, with a held mark's cause for a hold; usage-limit
  notices (8e), `project-at-rest` news (#696), reactions and switch offers.
- The token rules' filter, coalescing and references, the budget replay, and setting news riding on the next message
  (next-turn) with its proof; `changed_by` from layer 13.

## Part 10d, part 6: layer 10's Feedback problems (62 to 65)

Cut (the brief: problems 62 to 65 of docs/specs/feedback-triage-2026-12-03.md first, as the developer sees them, then
the stalls piece; one review round): the four problems, each a fix to today's live path, so none is behind
`settlement` (a heads-up's record through `fan_send` stays behind it, as part 3 built it). Stalls, the sweep and
their screen move whole to part 7 (below, and on #834).

### 62: wait-for on another task (Feedback bd96aa3d5b; 56e9c3f4ef was built by the typed ask's wait)

- `shepherdr-task wait-for <another task's key>` (`task_wait.py`) waits until that task **lands** (exit 0: its pull
  request merged, or a task with nothing to merge finished) or **closes** without landing (exit 4: its pull request
  closed, archived, removed, or no list here has it); still open after `--timeout`: exit 3. It reads that task's own
  record in its task list on this machine, never GitHub (the tick reads the pull request already, so a wait spends
  none of the account's budget). Named by its title in what it says. A reviewer's or helper's name keeps its meaning
  (`sd-833-review` is never read as a key).
- Turned down: polling GitHub (`gh pr view`) inside wait-for: a second reader of what the tick reads, and the shared
  request budget. Another machine's task: not read here yet (says no list has it); a follow-up.
- The review's edge cases for this layer (86df3bbcb2): 3, a settle reads Who decides as it stands, is
  `test_settlement`'s `test_a_review_decision_reads_who_decides_as_it_stands_now`; 6, quiet tests' stall protection,
  goes with the stall table in part 7. The row spans layers 9, 15, 16 and 17 too, so it isn't tied here.

### 63: a home (~) space's waits are Everything's Assistant's (Feedback 0cae0bc0ae, 90e1209ddc)

- **One rule:** `launch.told_in(space)`, the space whose Assistant hears a space's news and owns its waits: Everything's
  for this machine's own ~ space beside it (3.2.8), else the space itself. The news pass routes by it (it was an inline
  lambda there) and `show`/`list` ask whether that Assistant runs (`assistant_wait._running`).
- **The app's twin:** the snapshot's ~ place carries `answeredBy: <Everything's id>` (service/compat.ts, from
  `core/spaces.js`'s `tildeOf`/`everythingOf`); `attention.ts`'s `noShepherdr`, the one reader of "no Assistant
  runs here", follows it. With Everything's Assistant stopped, the ~ wait is the developer's at once, said so.

### 64: main moved (Feedback b31508bb21, d298e729b5, af6bebb92f)

- **One word per branch state:** a task told of a collision hears nothing more while its branch stays at the tip it had
  then (`told_tip`): a task its Assistant paused got one heads-up per merge, each asking to rebase now. Its branch
  moves (a commit, a rebase) and a collision after is told anew. Turned down: holding heads-ups by a hold, which needs
  the live hold command (8b, part 7); the tip needs no command and covers a pause in chat too.
- **An early word:** a base move that still merges cleanly but changed files the branch changes (and the branch's
  copy differs from the base's) is told once, at the agent's turn end, as heads-ups are: "Rebase early … so your checks
  run on what you will ship, not at ready" (`github.overlap`, `heads_up.early_words`; its own mark `overlaps`, its own
  tip `overlap_tip`, so an early word never silences the collision after it; a collision told silences both). With
  `settlement` on it is a `heads-up` record of fact `base-overlaps`.
- **Said on status:** while a collision stands (against the base as last fetched, no fetch), every `shepherdr-task
  status` adds "Your branch conflicts with <base> now (<files>): rebase before your final checks; ready refuses it."
- Not here: rebasing a task with no commits of its own by itself (9f64f20199), a file the brief names changing on main
  (37c97ce2e1), and two tasks' drafts on a shared seam (9d0a6bee11): follow-ups, not tied.

### 65: an Assistant's card offers a Ready task's Accept (Feedback ba8f231713; 61b65aaff0 was built in 10d part 1)

- `alert --ask "<q>" --accept <task>`: the card keeps that Ready task's approval record as its own card shows it now
  (`person_ask.accepts_of`: its key and title, `landing.card`'s commit and branch, a vision hold's pair) as `accepts`.
- The card shows **Accept “<title>”** as its first chip (the recommended one when the Assistant gave no choices). The
  tap sends only the card and its revision (`{type: person-ask, ask, rev, accept: true}`); the service passes
  `ask-answer <id> --rev <rev> --accept`, never a task, commit or pair from the page.
- `ask-answer --accept` checks the card as it showed (open, its revision), then runs that task's own Accept
  (`merge_gate.cmd_accept` with `--card`, the kept commit and branch, a vision pair): a newer hand-in, another branch or
  another pair is refused there (`landing.card_moved`, `vision_hold.refused`), nothing accepted and the card kept. Then
  the card is answered ("Accept “<title>”") and its Assistant told, as any answer.
- Why it is safe now: #756's hold took the Accept off because a card read before a change could accept another Ready
  task. The card now names one task by its key, and that task's record as the card showed it; nothing the page sends
  can point it elsewhere. Kept from #756: re-asked without `--accept`, a card offers none; a card saved before keeps
  its old `accept` field ignored.
- 61b65aaff0 (only a newer sequence replaces a pending setting): `fan_out._older`, played by
  `protocol/cases/fan-out.json`'s "an older sequence replayed" case since part 1.

### Proof

`test_task_wait` (open, landed, landing while waiting, closed, archived, unknown, a reviewer's name),
`test_task_schedules.AssistantWaitWords` (the ~ task's wait With Shepherdr while Everything's runs, the person's once
it stops), `service/attention.test.ts` and `service/task-where.test.ts` (the ~ place's `answeredBy`, its wait quiet
then the developer's), `test_task_delivery.ParallelCollisions` (a paused task told once over three merges and again
once it moves; the early word once, none for files the branch already has as the base does, none for other files;
status's line), `test_fan_send.HeadsUps`, `test_person_ask` (the bound Accept: refused on a newer hand-in and on a
card asked again, accepted once, never another task; only the person), `service/person-asks.test.ts`,
`web/plugins/open-asks/card.test.tsx`, the flow check. Screenshots of the card: `bun web/demo/shots.ts` on
`?case=personask` (its `pa-merge` card), phone and desktop, light and dark.
**Not proven here:** a vision-held task's Accept from the card (the pair is passed as the task's own card passes it;
no test plays the vision hold through the card).

### Its review round (three blockers fixed here)

- **A re-ask raced the tap's Accept:** the card is now claimed (the Set's `claim`, CLAIM_MS) with the Accept's intent
  (`accepting`) under its list's lock before the Accept runs, so a re-ask or withdrawal while it runs is refused
  ("being set now") and only the task the card showed is accepted. A refused Accept frees the card.
- **An Accept whose answer died:** one rule, `person_ask.accept_went_through` (the task's `accepted_at` at or after the
  intent: it may still be Ready while its checks run). A tap again only answers it, never accepting twice; once the
  dead tap's claim runs out, the news pass (`tell_pass`, `settle_accept`) closes the card as that Accept and tells its
  Assistant, and a re-ask or withdrawal finds it answered. An intent whose Accept never went through is dropped.
- **The early word's record with settlement on:** its payload is the contract's `base-moved` (an early word is a base
  move; the newest per fact wins), its id keeps `base-overlaps`. No new fact in the contract.

### Left for 10d, part 7 (also on #834)

- **Stalls one per cause (8c), the stall display and the sweep's repair counts on screen, the tick's other rounds as
  the sweep, every clock that drops, sends or closes removed:** one piece, with its UI, unchanged from part 6's plan
  above (`news.py`'s `stall_of`/`late_wait`, `stalls.py`, `stall_history.py`, `queue_stall.py`, `tick.py`'s and
  `automations.py`'s rounds); with it the review's edge case 6 (quiet tests and builds keep their protection).
- Hold and resume to a scope (8b) once a live hold command exists; usage-limit notices (8e), `project-at-rest` news
  (#696), reactions and switch offers; the token rules' filter, coalescing and references, the budget replay, and
  setting news riding on the next message; `changed_by` from layer 13; part 5's follow-ups (#834).
- From this part: wait-for on another machine's task; the Assistant's words naming wait-for's three waits.
- From part 6's review: a pause (the Assistant's hold) silencing a first heads-up too, with a test through resume;
  the early word for a base moved by a merge outside Shepherdr (the tick reads only `base_moved` and a heads-up owed);
  a vision-held task's Accept from an Assistant's card showing the vision pair it approves, or sending the developer
  to the task's card; wait-for reading an archived task's landing (today an archived landed task reads as closed).

## Part 10c: a project setting's request (#928)

Beside 10c part 2 (the readers through `needsOf`): only the request's raise, show and clear. On the live path, no
switch: it is a kind of the Assistant's own question card (`person-asks`, #756), which that plugin already switches.

- **The word:** a **setting request** is an Assistant's question card that names one project setting and the value it
  recommends. The settings stay the developer's: no agent writes them, so the card's yes is the developer's own write.
- **Raise:** `shepherdr-task alert "<the question>" --ask --setting <key>=<value> [--body "<why>"]`, from a space's
  Assistant only (`person_ask.py`). The key is a project setting the card can set through Settings' own write
  (`SETTABLE`: Review rounds, Must fix, Merge, Who decides, Proof, When review isn't fully green, Ban risk, Land only up to date); the value is
  read by its declaration (`effective_settings`). It is kept on the space's task list as before, with
  `setting: {key, value, was}`: `was` is the project's value when asked (the list's folder, `Repo(folder)`). A value
  it already has asks nothing; an open request for the same key in the space is the same card, asked again.
- **Show:** one need, source `override` (the rule's row 1: the developer's, and `may_settle` gives it only to the
  developer), in that space's chat and under Needs you: the question, the setting with its value now and the
  recommended value, the project, why. Its actions: **Set to <value>**, **Keep <was>**, or the developer's own words.
  Set is one service action (`setting-ask`, `service/person-asks.ts` `setAsk`), and it never writes a stale value
  (the follow-up to #928: a check, then a separate write, let a withdrawal or a newer setting in between). The list
  and the settings file each keep their own lock, on possibly different machines, so the Set is a claim, a guarded
  write and an answer:
  - **Claim** where its list lives (`ask-answer --claim`, under the list's lock): still open, at the revision the card
    showed, no other Set under way, the setting still at `was`. While claimed (`person_ask.claim_of`, two minutes at
    most, so a Set that died frees it), the card is never withdrawn, asked again, answered otherwise or closed by
    the setting's move.
  - **Guarded write:** Settings' own write for that repo (`configWrite`, the page's one write of a setting) of the
    claimed request's value, bound to `was` (`expect`): `_settings-save` checks the project's value under the settings
    file's lock in the same step as the write, with the authority switch on or off (`person_ask.expected`; a repo on
    another machine read as that machine reads its copy, `effective_settings.seen_by`). A setting changed since is
    refused, "This setting changed since the card showed: <label> is <value> now. Nothing was set.", nothing written,
    and the claim is freed (`--release`). Only the Set's own edits are written, over the file as it is under the lock
    (`settings_safe.applied`), so a draft read before another change never puts it back. The write must land within
    a minute of the claim (`until`, `SET_WITHIN`, half the claim's two minutes), so a card freed once its claim ran
    out is never written after. No other save lands between the check and the write: Triage's and analytics' saves
    take the same file lock with the switch off, and the service's own saves run on its one thread, which the Set's
    synchronous save holds.
  - **Answer** with the claim (`--claimed`). A double Set finds the card claimed, then answered.
  Turned down: one lock over both (the list and the file can be on two machines), and a second writer of the repo's
  setting in shepherdr-task (setConfig stays the one write).
- **Clear:** answered on the card (as any ask, by `ask-answer`, never from an agent's terminal), withdrawn by its
  Assistant (`--settled`), or **the setting changed**: the news pass finds the project's value no longer `was` and
  closes it with what it is now, told to the Assistant as an answer. Until that pass the card still shows (seconds).
- Turned down: a setting request on its own list or a second card type (two paths to the developer for an Assistant's
  question); an Assistant writing the setting itself on a yes in chat (the settings are the developer's, promise 8).
- Proof: `test/test_person_ask.py` (`SettingRequest`: raise, refusals, the close on a moved setting, Set's claim: a
  withdrawal, a newer setting and a double Set), `test/test_authority.py` (`Expected`: the guarded write, switch on
  and off, `service/authority-boundary.test.ts` from the service's side), `web/shared/needs.test.ts` (the need, its row and owner, `may_settle`), `service/person-asks.test.ts` (the setting's
  words, `setAsk`'s order and refusals), the card's test, and the end-to-end runner's U6, which now reads the request
  through Needs (`test/e2e/snapshot.ts`'s `asked.settings`).
