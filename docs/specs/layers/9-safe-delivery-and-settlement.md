# Layer 9: safe delivery and settlement

Core rebuild, layer 9. Part of #833 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 9: Safe delivery and settlement
(#833)"; design: [communication.md](../communication.md) ("The marks", G3, G4, "The interface"; tasks E and F, slices
5 to 7). Built with the repo's skills: **codebase-design** (one pure rule per concern, its seam where the send gate
will call it), **tdd** (the cases first, through the interface, the same file played in both languages),
**domain-modeling** (the screen's words: delivered, not delivered, not yet confirmed). No separate design round: the
developer chose speed (2026-12-03).

## The pull requests

Started early, beside layer 6b (the harness adapters) and layer 7b (the outbox), so it is cut where those land (the
Assistant's answer, 2026-12-03):

| Part | What | Builds on | State |
|---|---|---|---|
| **9a** | The contract and the rules: the three delivery states a sender sees, read from the seven marks; one shape for a many-part question and its answer; Delivery's evidence rule (taken only on evidence, and when a message may be typed again on its own); in both readers, played from one file each | merged layers only | merged (#946) |
| **9b** | Settlement, built and shadowed: `settle(id, how, words)`, `messagesOf(scope)` with its left-out count, `wait-for` by id returning what arrived while it waited, the hand-up's settlement must-keeps on real locks; all beside today's answer paths, logging every difference | 7b's conversation store (`outbox.py`: `deliver`, `state`, `mark`) | merged (#963) |
| **9c** | The send gate on Agent state's word, behind `safe-delivery` (off): a send to an agent that is starting or asking, or whose word isn't known now, is held, never typed into its prompt; in both languages, played from one file; every place that types into a terminal counted by the guard | layer 6's word (#936, #943) | #956 |
| **9d** | What the switch needs before it goes on: marks moved only through `typed` and `confirm` on `evidence.judge`'s verdict (the guard on every move to `taken`), the held line once-only across a crash and resumed without a page (#921), a hold of any age kept, the last look before each send, `--re` and `--op new` on `add` and `start`, the delivery mark U2 reads (#861) | 7b's outbox, 9b and 9c | this pull request |
| **later** | Every send through 6c's harness adapter's type-in (the guard's `LEFT` list emptied, evidence 1 and 2 read there), `--re` on the other commands, the rest of 9d's old list ("Left after 9d") | 6c's type-in | after 6c |

Why the cut there: everything in 9a is decided from data alone and proven by tables, as layer 6's part 1 was. 9b
needs the store 7b is writing, and 9d the adapter's type-in 6c is writing; building either early would be a second
copy of theirs. 9c needs only layer 6's word, which merged: the Assistant split the old 9c there (2026-12-03), the gate
now and the rest as 9d after 6c, 7b and 9b.

## Part 9a

### The three delivery states (`kinds.json`'s `seen`)

VISION's promise 2: each message shows as delivered, not delivered or not yet confirmed. The contract has seven
marks (layer 2); `kinds.json`'s `seen` table maps each to what its sender sees, the generated `Seen`:

| Mark | Seen |
|---|---|
| `taken` | delivered |
| `failed` | not-delivered |
| `pending`, `held`, `typed`, `unknown` | not-yet-confirmed |
| `withdrawn` | withdrawn (taken back, never a delivery) |

- **Interface:** `Contract.seen(mark)` in both readers (`protocol.py`, `contract.ts`); a value outside the marks is
  refused. The lint fails a mark with no entry or an entry outside `Seen`.
- **A try is not a delivery:** `typed` (herdr-core took the text) is not yet confirmed. Only `taken` reads
  delivered, and only evidence moves a mark there (below). What the page writes beside each (the cause and since
  when) stays layer 12's.
- **Turned down:** three values with `withdrawn` folded into one of them. A withdrawn message was never delivered and
  is not waiting either; folding it would show a lie.

### One shape for a many-part question, and its answer

Upstream's answers arrived as "[object Object]": a question could carry several questions in its words, but nothing
typed the parts. Now:

- **A question** carries either its own `options` or `parts` (2 to 8), never both. A part is `{id, title, options?,
  recommended?}`: its id the option id's pattern, its title the question title's limit, its choices the options'
  shape. Two parts with one id are `invalid`.
- **Its answer**, `answered`, carries `parts`: every part once, by its id (`{part, pick?, words?}`, a pick or words or
  both), each pick one of that part's own choices; words for the whole may sit beside them. A pick for the whole, a
  part left out, named twice or never asked, or a pick outside the part's choices is `wrong-target`. `no-answer-needed`
  carries no parts; a question with no parts takes none.
- **A hand-up may not cover a many-part question** (`wrong-target`): its one pick can't answer each part, and closing
  the covered question with it would settle parts nobody answered (the review round's blocker). The Assistant asks the
  developer such a question as its own question instead.
- Fixture: `protocol/fixtures/many-part.json`, played by both readers (`test_protocol.BothLanguages`).

### Delivered only from evidence (`evidence.py`, `evidence.ts`)

communication.md's "The marks" and G3, as one pure rule per language, played from `protocol/cases/evidence.json`
(its shape: `schemas/evidence-cases.schema.json`).

- **Interface:** `judge(mark, now) -> {taken, by, retype, why}`. `mark` is one recipient's record of its unresolved
  tries (`bare`: the text carried no id; each try's log, as `{session, file, size}`, and whether herdr-core's answer to
  that very try said it started a turn). `now` is what was read at the check (the log: which, from where, whether to
  its end, whether it holds the id; whether a turn ended since the last try; whether the id was cited in a typed
  command). Pure: it reads and writes nothing.
- **Taken** only on evidence tied to this message and recipient, in this order: `turn-started`, `in-log`, `cited`
  (the generated `Evidence`). A later turn, or a move to working, is not an input at all.
- **Typed again on its own** (`retype`) only when no evidence, the text carried the id, every try's log is the log
  read now, it did not shrink below any try, it was read whole from the earliest try, and a turn ended since the last
  try. Else `why`, the first that fails, from the generated `Unconfirmed`: `bare-text`, `no-log`, `log-replaced`,
  `log-shrunk`, `part-read`, `not-rested`. The mark then stays Not yet confirmed, with that cause.
- **Edge case 1** (resend evidence never authorizes a duplicate chat): a bare message is never typed again on its
  own, however complete the log (`test_evidence.Rules`).
- **Left to 9c:** G3's second condition (a kind whose effect its command applies once may be typed again): those
  commands' once-only records (`--re`, operations) are 9c's, so 9a claims nothing for them.
- **The words:** `turn-started`, `in-log` and `bare-text` rather than `started`, `log` and `bare`: everyday words
  today's code already compares in other meanings (a deferred finding's state, a log entry's key, a bare worktree),
  which the closed-set rule would have counted as this set's.

### Follow-ups from the review round

The round's one blocker (a hand-up's single pick closed a covered many-part question) is fixed above, after the round:
not reviewed again. Its other findings, below the blocker bar, wait for the parts named:
- **A part with no choices takes a pick** (any words as its id), as a question with no options does today. Decide in
  9b whether a pick there is refused, for both shapes at once.
- **`rested` and the log read are separate inputs:** a log read before the turn ended, joined with a rest seen after
  it, could allow a retype of a message the agent took in that turn. 9c reads the log after the rest it judges by, and
  pins that case before the gate calls `judge` (the input becomes one observation: the log read through a turn that
  ended after the last try, as communication.md says).
- **The guard names the rule, not the mark writes:** a second path that writes `taken` without `judge` would pass it.
  9c's guard covers the mark and retry paths (every move to `taken`, every resend, through `judge`).

### No switch in 9a

Nothing live calls the rule or reads `seen` yet: the contract gains data and two pure functions. The layer's switch,
`safe-delivery` (off), comes with 9c, where a send first moves a mark on a verdict.

### The guard (`test/test_repo.py`, `DeliveryEvidenceGuard`)

- `Evidence` and `Unconfirmed` are named only in `evidence.py` and `evidence.ts` (and the generated modules and
  tests): a mark turns taken, or a message is typed again, only on `judge`'s verdict.
- `kinds.json`'s `seen` is read only by `protocol.py` and `contract.ts` (`seen()`).
- `test/closed-sets-raw.json` grandfathers `relay.ts`'s two compares of `delivered`, a relay's delivery state, now a
  `Seen` value: it moves to `seen()` with the page (layer 12).

### Must-adds, each to its test or its part

| Item (#833, rebuild.md) | Where |
|---|---|
| Delivered only from evidence (#598, #657) | `test_evidence.Cases` (both readers), `DeliveryEvidenceGuard`; the gate's use of it: 9c, with open PR #689's tests |
| The three delivery states a sender sees from the seven marks, a test of each (from layer 2) | `test_protocol.Registry.test_each_mark_shows_its_sender_one_delivery_state`, Bun's in `BothLanguages` |
| One shape for a many-part question, and its answer (from layer 2) | `protocol/fixtures/many-part.json` |
| An enum for message kinds, marks and conversation states, replacing raw compares (from layer 2) | `Seen`, `Evidence`, `Unconfirmed` here; the send paths' raw compares move as 9b and 9c move those files |
| Edge case 1: resend evidence never authorizes a duplicate chat | `test_evidence.Rules.test_a_bare_message_is_never_typed_again_on_its_own` |
| `settle` by id after the deadline, the same result (#731); a second answer told "already settled by the card"; a typed reply settles the matching card (#572); `wait-for` returns what arrived; `messagesOf` says how many it left out (#634); the hand-up's settlement must-keeps; gap 10, open waits listed after a resume; deep-modules.md's open item 6 | 9b |
| A message to an agent that can't take it held, named, its sender told | 9c, for a starting or asking agent and a word not known: `test/send-gate-cases.json` (both languages), `test_send_gate.SendPaths`, `service/send-gate.test.ts`; the rest of the send paths, 9d |
| A note to a held task delivered without resuming it; a plain-text question is not a question call; a send whole or held, no key presses after sends; a recommendation on prompt cards (#600: the contract's prompt already carries `recommendation`, the card is filled from it here); #921's held-line must-keeps; edge case 7 (`--op new`); decision 10's lost-message repro; U2's delivery mark (#861) | 9d |

## Part 9b: settlement, built and shadowed

communication.md's G4 and "The interface" on layer 7's conversation store (`outbox.py`), beside today's answer paths:
nothing the developer or an agent relies on moves to it here (rebuild.md, "Settlement's cutover, pinned": the cutover
is layer 10's, 10c). Built with **codebase-design** (Delivery's interface grows by two calls, no second store),
**tdd** (the cases through `settle`, `messages_of` and `wait-for`, on both adapters and on the real file with two
processes).

### One record: the messages, replayed

- **No conversation table.** A conversation's state is what its messages say: `settle` and `messages_of` replay a
  conversation's family (the opener, everything whose `re` reaches it, the questions a hand-up covers and the hand-ups
  covering them) through the contract's own book (`protocol.Conversations.take`), the same rule the fixtures play.
  So there is one rule for every move and one record, the messages; a state column beside them would be a second
  writer of the same fact. **Turned down:** a `conversations` table kept beside the messages (a second record that
  can disagree, and a migration); replaying the whole store (it grows without bound).
- **A parent outside the store is the book's root:** a worker's question has `re` `task:<key>`, a task no message
  records yet, so the replay reads it as an opener of its own.
- **Compare and set is SQLite's write lock:** the replay, the check and the write are one `begin immediate`
  transaction, so of two settles at once one wins and the other reads the winner (G4).

### The interface (`outbox.py`)

- `settle(id, how, words="", *, by, pick=None, parts=None, may_settle=None) -> record`: `how` one of `answered`,
  `no-answer-needed`, `withdrawn`, `moved-on` (`outbox.How`). `by` is the caller check's answer. It writes one closing
  message under a natural key (`answer:<id>`, `withdrawal:<id>`), to everyone the conversation concerns (the asker;
  on a hand-up every covered question's asker too), with a `pending` mark each, in one transaction. Returns the
  conversation as `messages_of` shows it.
  - **Settled already:** the same answer again (sender, pick, words and parts) returns the first result, at any time
    after any wait's deadline (#731); another is `Refused` (`closed`) naming what won and who gave it: "already
    settled by the developer's card: …" (#833).
  - **Who may settle** is the book's `may_settle` (10a's rule, wired by 10c); refused before anything is written.
  - **A hand-up:** the developer's answer closes every covered question still open, in the same write. A take-back
    (`withdrawn` by the Assistant, with its words) answers each covered question still open with those words, and
    the hand-up closes as taken back: all of it in one write, or nothing (a question the Assistant may not settle
    refuses the whole). When a covered question's own settle closes the last one open, the hand-up closes as taken
    back in that write.
- `messages_of(scope=None, *, since=None, limit=100) -> {"conversations", "left_out"}`: `task:<key>`, `space:<id>`
  or everywhere; each conversation once, newest activity first, its messages in order, each recipient's mark with its
  since, cause and `seen` (delivered, not delivered, not yet confirmed, withdrawn: 9a's `Contract.seen`). Past
  `limit`, `left_out` counts what it didn't return (#634). The one read the task page and the page (12b) use.
- `deliver` gains the conversation checks for what it names: a hand-up whose covered question is settled, or that
  supersedes one no longer open, is refused before a row (the hand-up must-keeps 1 and 5).

### Shadowed, behind `safe-delivery` (off)

- `shepherdr-task answer` (today's path, unchanged) also settles the typed ask's question in the store when the
  switch is on and the question is recorded there, and logs every difference between the two answers to the
  analytics log (`settle-shadow`): today's saved and settle refused, or the other way round.
- **wait-for reads the store whatever the switch says** (the reader before the writer): an ask with no outcome on its
  task but closed in the store returns that answer (settle needs no live recipient); both closed and differing, the
  task's answer stands and the difference is logged. Every wait-for (an ask's, a reviewer's or a helper's) returns
  `arrived`: the messages the store recorded to its caller while it waited, with sender and text (#833: 42 empty
  results).

### Follow-ups taken here

- **9a: a free-text part requires words** (both readers): a part with no choices, and a question with no options,
  takes words and never a pick, so no pick is invented for it.
- **7b: a crash across the real send and receipt:** a pass killed after herdr-core took the line and before its
  receipt committed types it again as the same message (G3: a question's effect is applied once, by `answer`), one
  record and one mark; a pass killed after the receipt committed and before the news outbox was saved never types it
  again (the news pass drops a line whose question is typed or taken already).

### The guard (`test/test_repo.py`, `SettlementGuard`)

- A conversation's state is read only through `messages_of`/`settle` (the book is built over the store only in
  `outbox.py`), and no other file of shepherdr_task builds a `Conversations` book.

### Must-adds, each to its test

| Item (#833) | Where |
|---|---|
| `settle` by id after the deadline, the same result (#731) | `test_settle.Table.test_the_same_answer_again_is_the_first_result` |
| A second answer told "already settled by the card" | `Table.test_a_second_answer_is_told_what_won` |
| Two answers at once, one wins, a reconnect reads the same | `Files.test_two_settles_at_once_one_wins` |
| A crash mid-settle: all of it or none | `Files.test_a_crash_inside_settle_leaves_nothing` |
| `messages_of` says how many it left out (#634) | `Table.test_messages_of_says_how_many_it_left_out` |
| `wait-for` returns what arrived while it waited | `Wait.test_wait_for_returns_what_arrived`, `Wait.test_a_helper_wait_returns_what_arrived` |
| Hand-up must-keeps 1 to 5, on real locks | `HandUp.*`, `Files.test_a_member_added_during_a_take_back` |
| A typed reply settles the matching card (#572) | `settle` takes words; the matching rule stays #572's (milestone 5) |
| Gap 10, open waits listed after a resume | `Table.test_open_conversations_of_a_task_are_listed` (`messages_of(task)`'s open ones); the command is 10c's |
| A free-text part requires words (9a's follow-up) | `test_protocol.ManyPart`, `BothLanguages` |
| A crash across the real send and receipt (7b's follow-up) | `test_settle.Crash` |

### Follow-ups from 9b's review round

Its two blockers are fixed after the round, not reviewed again: a question a hand-up's card closed now carries the
winning answer on its own closed record (its pick, label and words), so the asker's wait-for has it; blank words are no
words for a free-text question or part, in both readers. Kept as designed: a card's pick answers the questions it
covers (layer 2's researcher.json). Below the bar, for 9c, 9d and 10c:
- A re-queued ask killed after its second receipt is typed a third time: `went` needs the queued line's own identity,
  and the crash test should drive the real `news_pass`.
- `arrived` lists by when a message was recorded, not delivered, and wait-for calls `typed` delivered: 9d's evidence,
  with U2's delivery mark (#861).
- The wait-for shadow compares how a question closed, not the answer's words.
- The review-result and landing-pair cases through `settle` (stub ledger ids, `carries`): `_closing` makes only a
  question's answer or a withdrawal.
- The helper wait finds its task from the helper's name, not the caller's labels.
- `_family` finds what names a message by a substring scan: an index of references before every send records here.

## Part 9c

### The send gate (`send_gate.py`, `send-gate.ts`)

communication.md's G9 ("Nothing is typed into an agent that is starting"; "a screen read never clears the way"), on
Agent state's word (layer 6). herdr-core's send ends with Enter, and Enter on a start screen or a prompt answers it for
the developer.

- **Interface:** Python `send_gate.hold(k) -> Hold(state, why) | None` over herdr-core's record, `send_gate.held(k)`
  the same behind the switch; TypeScript `holdOf(word) -> {state, why} | null` over the one subscription's word
  (`hub.word`), `gate(hub, address)` behind the switch. Pure but for the switch; played from
  `test/send-gate-cases.json` by both (the stream's cases are the service's: the engine reads `hc get` now).
- **Holds:** `starting` (no status at turn 0, or idle at turn 0 with its first message not taken: Codex comes up idle,
  and its trust screen isn't reported), `asking` (a prompt herdr-core reports), and in the service `not-known` (the
  stream lost: an unknown word never clears the way). **Not the gate's:** working (the sender's own rule: held on
  purpose, Codex's mid-turn hold, or queued by the agent), resting, gone (the send's refusal, as today).
- **Where it is asked:** the engine's `send_or_hold` (held, as a busy agent's is) and `held_pass` (the overdue row says
  why: "its agent hasn't begun yet"); the service's page send (`sendNow`: held for its turn, a later one behind it),
  the held line (`drain`, Send now or not), the moment of typing (`sendBody`'s `asking`), `send-state` (`why`, in
  words) and a reaction (refused, with why). `news_send` already holds on `NOT_YET` (layer 6), without the switch.
- **What changes when on:** in the engine, only a starting agent (a blocked one was already held: `news.typing`'s
  "asking", #12); in the service, a starting agent herdr-core doesn't refuse (#926 held only on its "still starting"
  refusal) and a lost stream.
- **Turned down:** typing on a not-known word (a lost stream hides a prompt that opened meanwhile); holding a working
  agent's send in the gate (a mid-turn send is the agent's to queue: that rule stays its sender's); gating
  `firstWhenIdle` (it is the first message's own fallback after a start screen, and the word says starting until
  that message is taken, so it would wait forever).

### The switch: `safe-delivery` (off)

A plugin switch (`service/next.ts` PLUGINS, `offByDefault`), read only by the two gate modules (the guard). Off, every
path decides as before: `test_send_gate.SendPaths`' and `send-gate.test.ts`' off cases pin today's typing into a
starting agent. On after its Insiders proof; 9d's last pull request deletes the off path and the switch.

### The guard (`test_repo.SendGateGuard`)

- The switch is named only in the gate's two modules (and its PLUGINS row).
- Every place that types into a terminal (herdr-core's send) is counted by file: `GATED` (asks the gate: `news.py`,
  `actions.ts`) and `LEFT` (doesn't yet, each with why: `core/send.js`'s typing itself, the window's person send,
  the herdr-core port, another machine's send, `main.ts`'s engine and job sends, a recap, a secret's line). A new
  place fails it; 9d empties `LEFT` into the adapter's type-in.
- Not covered here (9a's follow-up, 9d's): every move to `taken` and every resend through `judge`. Nothing moves a mark
  yet; the outbox (7b) and settlement (9b) bring the marks.

### Must-adds and must-keeps

| Item | Test |
|---|---|
| A send to a starting agent is held, never typed, and goes in once when it has begun | `test_send_gate.SendPaths.test_on_a_message_to_a_starting_agent_is_held_then_goes_once_it_has_begun`; `send-gate.test.ts` "on: a send to a starting agent is held…" |
| Idle at turn 0 is still starting (#444) | `test_on_idle_at_turn_0_with_its_first_message_not_taken_is_still_starting`; "on: Send now never types into a starting agent either" |
| Never typed into a prompt (G9) | `test_a_message_to_an_asking_agent_is_held_never_typed_into_its_prompt_switch_on_or_off`; the table's asking cases |
| Held in order, each once (#921's first two) | "on: a second message sent while the first waits for the start goes behind it, in order"; `starting-hold.test.ts` passes unchanged |
| A lost stream never clears the way (promise 1, layer 6b's word) | "on: while the stream is lost, a resting word not known now holds the send" |
| Its sender told why | `send-state`'s `why`; the overdue row's "starting" |
| Off keeps today's behaviour | the off cases in both languages |

### The review round (one, under the speed rule)

Fixed after the round, not reviewed again (each test fails on the reviewed commit):
- **A startup hold dropped by its age** (the engine's held pass, past `NEWS_KEEP_MS` while it still started): kept while
  the gate holds, its keep counted again from the gate's last hold (`test_on_a_message_held_for_a_start_is_never_dropped_by_its_age`).
- **A gate hold lost by a service restart:** kept on disk as one waiting for an answer is, restored as gated ("on: a
  restart while a send waits for the start keeps it…").
- **A held Retry pasted twice:** the gate's hold keeps `again`, so the held line presses only its Enter ("on: a Retry of
  one stuck in Claude Code's box…").
- **The person's reply (`person_send`) reached a starting agent:** it asks the gate too.

Left as follow-ups, below the speed rule's bar (none loses a message): the gate is asked before the last dispatch, not
inside it (`Hub.send`'s and `plain_send`'s final reads can still type after the word changed: 9d, in the adapter's
type-in); a later message can overtake a gate-held one while its try is on its way and herdr-core refuses it "still
starting" (reserve the address as #926's path does); the chat shows a gate-held send as Queued without its why
(`send-state` has it; the page doesn't poll a `turn` hold: layer 12); the guard counts sends by file, not by function.

## Part 9d

What safe-delivery needs before it goes on, and the rest of the marks (the Assistant's brief, 2026-12-03): the marks
through `judge`, #921's crash and no-page cases, `--re` and `--op new`, U2's delivery mark (#861), and the must-keeps
from 9c's landing and Codex's audit on #833. Built with **tdd** (each case red first, through the interface, off pinned)
and **codebase-design** (Delivery's interface grows by `typed`, `confirm` and the operations; no second store).

### The marks through judge (`outbox.py`)

- `typed(id, recipient, *, log, started, to)`: one try went in. The mark turns typed and keeps the try (its log
  `{session, file, size}`, when, and whether herdr-core's answer said it started a turn) beside the earlier unresolved
  ones: "every try keeps its place".
- `confirm(id, recipient, seen) -> (record, verdict)`: Delivery's one check, `seen` being judge's `now` (the log read
  now, `rested`, `cited`). Taken only on the verdict's evidence, kept with it (`by`); else the mark stays, with the
  verdict's cause (`why`). `retype` is the only leave to type a message again on its own. The developer's `chat` is
  judged bare (no id in its text).
- `mark()` refuses typed and taken: a try is recorded by `typed`, and taken only by `confirm`.
- **Real evidence wired now:** evidence 3, cited. An Assistant's `shepherdr-task answer --wait <ask id>` confirms the
  ask's question reached it; a worker's `wait-for <ask id>` that returns confirms the answer reached it. Evidence 1
  (herdr-core's `started`) and 2 (the log) wait for the adapter's type-in, which reads them.
- **Turned down:** a `taken` flag on `mark()` checked by the caller (a second path to taken the guard couldn't tell from
  the first).

### U2's delivery mark (#861)

The held line types `<shepherdr-answer task wait>` into the worker; `ask_outbox.answers_typed(text)` gives each answer
the store holds (settle's closing message, `answer:question:<ref>:<ask id>`) one try on its worker's mark, tied to the
ask's id. `ask_wait.look()` returns `answer_typed_at` (the first try's time), the end-to-end runner's read. It needs
the store's answer, so the `outbox` switch and `safe-delivery` (the settle shadow) on: off, the runner proves it by its
effect, as today.

### `--re` and `--op new` (`outbox.operation`, `applied_once.py`)

communication.md G3's three rules, on a new table (migration step 2, `operations`): an operation is
`<message id>:<command>:<n>`, its target the command's natural key normalised (case and spacing).
1. The same command and target from any pass: that operation, its first result, nothing applied again. One begun
   whose result was never recorded (a crash between its effect and its record) may have been applied: refused, never
   redone silently.
2. A new target while an earlier pass already made this pass's k-th: refused with the list of what the message did.
3. Else the next number. `--op new` skips 1 and 2.
- **A pass** is the number of tries of the message typed to the caller (its mark's tries); a message the store doesn't
  record, or none typed yet, is pass 1, so rule 2 never applies to it yet (the page's chats aren't recorded until 12b).
- **What a message did is the message's,** whoever runs it again: a second recipient adding the same task gets the
  first's result.
- **Wired:** `add` (its title) and `start` (its task), behind `safe-delivery`; `add` records its new task as soon as it
  is saved, before `add --start`'s start, so a start that fails never makes it twice. A command refused before its
  effect forgets its operation. **Left:** `close`, `merge`, `accept`, `ask`, `answer` (each has a once-only of its own
  today: `accept` and `merge` once per head, `answer` by settle).
- **Turned down:** recording the operation in the task store's own write (one write with its effect): two stores, and
  the task store is layer 5's; the begun-then-applied record never redoes silently instead.

### The held line, ready for the switch (`service/actions.ts`, `hub.ts`)

Behind `safe-delivery` (`send-gate.ts`'s `safeDelivery()`); off, each path is today's, pinned in
`service/safe-delivery.test.ts`.
- **A hold of any age comes back** after a restart (today a row past 24 hours is skipped), and past its limit (five
  minutes, the stall view's `held`) `send-state` says `stalledSince` when it was held. It goes once it can.
- **A hold for herdr-core's "still starting"** is kept on disk too, and restored as one waiting for its start.
- **A restart mid-send never types it again** (#921): a held message leaving the line is kept on disk as going in
  (`going`) before it is typed; a restart that finds one keeps it as may-have-gone-in: `send-state` says `failed`
  without `notSent` ("It may have gone in…"), a send under its id is refused, and × takes it off the list.
- **No page needed** (#921): `resumeHeld(hub, compat)` at the service's start takes the line up once herdr-core's list
  is read (never failing a row as "not running" before it).
- **The last look:** `Hub.send(…, gated)` asks the gate again on herdr-core's own record, read just before the send
  (`send-gate.ts`'s `lastLook`; an unreadable record never clears the way). The page's send and the held line pass
  `gated`; a new Assistant's first message doesn't (9c turned it down). The engine's `plain_send` does the same on its
  last `hc get` (`GATED`: held, nothing typed); `news_send` already holds on `NOT_YET` there.
- **The engine's startup hold** past its limit shows late in the overdue list, since it was held and why, still held
  (9c kept it from being dropped; pinned here).

### The guards (`test/test_repo.py`)

- `DeliveryEvidenceGuard`: `judge` is asked only by `outbox.py` (and the TypeScript fixture runner); the marks and
  operations are written by `outbox.py` alone; no `mark()` call names typed or taken; the one move to taken is
  `confirm()`'s, on judge's verdict.
- `SendGateGuard`, now the decision itself: each engine function that types decides on its own last read (`news_send`
  by `NOT_YET`, `person_send` and `plain_send` by the gate, after their last `hc get`); each service `hub.send` takes
  the last look or is named with why; `Hub.send` looks before `terminal.send`. Its switch is read by the gate's
  modules and 9b's settle shadow.

### Must-keeps for the switch going on

| Item | Test |
|---|---|
| A startup hold past its limit shows as stalled with since when, never dropped | `test_send_gate.SendPaths.test_on_a_startup_hold_past_its_limit_shows_stalled_with_since_when`; "on: a restart brings back a hold of any age…" |
| The service restores a hold of any age as stalled | "on: a restart brings back a hold of any age: waiting, stalled since it was held, then in once"; off pinned |
| The last dispatch re-checks the agent's prompt right before it types | "on: the last dispatch reads the agent afresh…"; `test_on_the_last_dispatch_reads_the_agent_again_right_before_it_types`; off pinned in both |
| A free-text part requires words | 9b's: `test_protocol.ManyPart`, `protocol/fixtures/many-part.json`, `test_settle.Table.test_a_question_with_no_options_takes_words_never_a_pick` |
| The guard checks the delivery decision itself | `SendGateGuard.test_each_engine_send_decides_on_its_own_last_read`, `test_each_service_send_takes_the_last_look`, `DeliveryEvidenceGuard.test_every_move_to_typed_or_taken_goes_through_delivery` |
| #921: a restart mid-send never replays | "on: a restart while a held message was going in never types it again…" |
| #921: held messages resume without a page | "on: after a restart, held messages go once their agent is free with no page and no action" |
| Edge case 7 (`--op new`), slice 5's `add`/`start` cases | `test_applied_once`, `test_outbox.Table`'s operation cases |
| U2's delivery mark (#861) | `test_settle.Delivered` |
| Delivered only from evidence, at the store | `test_outbox.Table`'s confirm cases |

### Review round 1 (its blockers fixed after it, not reviewed again)

- **Before herdr-core's list is read** (a page asking first), a restored hold is never failed as "not running": it
  waits for the list (`listed`). One the held line refused for good stays failed across a restart (`failed` rows in
  `held.json`), never unknown.
- **Only what is saved is acknowledged or typed:** a new hold whose save fails is refused (`NOT_KEPT`), never answered
  as waiting; a going-in mark that can't be saved keeps the message in its place, untyped, for the next pass.
- **A going-in row is refused by every route** (an ended Assistant's restart, a stopped task's reply), checked first in
  `act`, and is kept as such whatever the switch says after.
- **The engine:** one `hc get` that couldn't be read never drops what waits (switch on).
- **Switch isolation:** the cited marks and the answer's typed mark need `safe-delivery` as well as the store's switch;
  `resumeHeld` does nothing with the switch off.
- **Left (below the bar):** `--re` forgets an operation when `outbox.applied` fails after its effect, so a retry can do
  it again (forget only refusals proven to come before the effect); a worker's `wait-for` that marks the answer taken
  before the held line types it loses the typed try, and the runner stops reading once an answer is recorded; the last
  look in `Hub.send` comes before its screen read (up to five seconds), reactions don't take it, and a Claude Retry's
  Enter (`hc keys`) skips it; the page polls only `start` and `answer` holds, so a `turn` hold's `stalledSince` doesn't
  reach its bubble yet (layer 12).

### Left after 9d

Each send through the harness adapter's type-in (the guard's `LEFT` list, with evidence 1 and 2 read there and
`confirm` asked after each try); `close`, `merge`, `accept`, `ask`, `answer` under `--re`; a note to a held task
delivered without resuming it; a plain-text question is not a question call; decision 10's lost-message repro; 9b's
review follow-ups. The page shows `stalledSince` and may-have-gone-in under a held bubble with layer 12.

## Part 9e: the Feedback page's open problems (problems 57 to 61)

From the triage of 2026-12-03 ([feedback-triage-2026-12-03.md](../feedback-triage-2026-12-03.md), Layer 9's line), in
the order the developer feels them. Each lands live: today's paths, no switch, except where noted.

- **58, an ask its own Assistant answers by chat** (f653d48a01, f30fc65563, d7b2220428): `ask_closed.written(t, a,
  who, at)` is the one rule where someone wrote while a typed ask was open (`wait_record`'s three closing points call
  it). `agents.written_since(..., who=True)` now says who wrote last: hc send's `<hc from="<address> …">` wrapper, or
  none. A message from the task's own Assistant (its terminal's labels, `caller.role_of`: `assistant:<the task's
  space>`) is that ask's answer: `outcome {how: answered, by: chat, from}`, its words kept as an answer's
  (`whole_words.keep`, so `wait-for <id>` returns them), and nobody is told it closed unanswered. Anyone else, a
  terminal hc can't look up, or one on another machine (`<machine>/t9`, whatever its space id) closes it as before
  (#639). hc's wrapper may carry more attributes after `from` (`reach=…`). Turned down: steering the Assistant to `answer --wait`
  only; it already is, and still answered by chat three times.
- **57, wait-for's messages** (b6d0009aef, 04a23bf77c, ee4c73911b):
  `helper_wait.came_in(got)` says what came in while it waited, in both waits' last line (a reviewer's, an ask's id):
  the store's words with their sender (`arrived`; one whose mark for the caller isn't typed or taken says it isn't
  in its terminal yet), and for every message herdr-core named (`from`, never paired with a stored row), that wait-for
  can't see its words and where to read them (`hc read <sender> --lines 60`; a person's own has no screen). It never
  promises one "arrives as your next input": herdr-core typed it, and some agents never showed it. Turned down:
  reading the caller's own screen or its CLI's session log for the queued text (each CLI's own shape, and a read of
  the caller's box). 606d099145 (a silent return) wasn't reproduced: a gone reviewer prints why and exits 1.
- **60, ask's limits** (eleven rows): `ask --help` and the brief's ask line name the one-line 300-character question
  and the 40-character choice; a refusal says the length it got and how much to cut; `--context` (at most 1500
  characters, `asks.CONTEXT_MAX`) carries a decision's detail, kept on the ask, read by its Assistant in the waiting
  line ("· Context: …", its lines joined by " / ") and as the question's body in the store (`question_of`; the title
  stays the question). Turned down: a longer question (the card's title stays one line).
- **61, the dialog hold's reason** (35ab48e91f): a message held behind another that waits on its agent's own dialog
  returned before any screen read, so it waited with no reason and no since-when; it now carries that dialog's
  since-when (`service/actions.ts`, `afterAnswer`). A first send to an agent `asks()` already reads as blocked still
  returns before any screen read, so 35ab48e91f stays open for that case. The rest of 61 was built by 9d behind `safe-delivery` (the last
  look, a startup hold of any age, a free-text part's words, the guard on the decision, 9b's hand-up must-keeps on
  real locks): its rows stay b until the switch goes on.

Left on #833: a sender-visible typed-or-held mark for a message announced to a task agent (7257fe9cad); tell-assistant's message id and a status command to look an unknown delivery up (7f1c604f03: needs the
receiving machine's held line searchable by id); an answer kept for a task that isn't running (c618dd244a); the
many-part card refusing an oversized answer at its step, not at the final Send (8915de1c15); a chat-answered ask
settled in the store too when `settlement` is on (today's record answers it; the shadow logs the difference).

## Words left in the box (#965)

The developer's message from the app sat unsent in an Assistant's box for an hour, twice ("whats the status?",
"Switch now, I'll reconnect later"), and every later delivery waited behind it or glued onto it. Diagnosed on a
throwaway core (Claude Code 2.1.335, Codex 0.172): a message queued while Claude Code works, then a cut turn (two Esc,
the app's Stop) goes back into its box while its log keeps it as a user item with nothing after it, so the chat said
Read. `hc send` had answered `started: true` for the queued message. The send watched the box only 16 s (`settleBox`)
and never Codex's composer. A later `hc send` pasted after the words: "whats the status?a later delivery".

- **The module:** `service/box-watch.ts` (Words left in the box) owns the app's sends until their agent took them in.
  Interface: `watch(addr, kind, send)` from the send paths (`sendNow`, the held line), `pass()` (on the Hub's word
  events and a slow timer), `leftOf(addr)` for the chat view, `blocks(addr)` for later sends, `again(cid)` and
  `discard(cid)` for the page's `unsent` action. The rule is `judge()`; the box is read by core/send.js's `boxText`
  and compared by `inBox` (exact, marked, edited).
- **Taken** only when the agent's log has the message, newer than the receipt taken before it went (`priorIn`: the
  log's last message of the same words then), and something of the agent's after it (`repliedIn`); never on the user
  item alone, on an earlier answered "Go ahead", nor on `hc send`'s `started`.
- **Found:** the words in its box on two looks `STEADY` (4 s) apart (Codex shows a message in its composer while it
  steers it in). Exactly the message, the agent resting, no dialog: its Enter, once per message. Else Not sent.
- **Never over other words:** Send again presses Enter only on exactly the message (or its markers) and types it
  afresh only when the box no longer holds it and its log doesn't have it (sent from the terminal meanwhile); changed
  there, it presses nothing and says so. Discard clears only exactly the message (Ctrl+U a line at a time, the
  Assistant's answer, 2026-12-03) and is refused on words changed there. Exact is all of the box: Codex's composer to
  its footer, blank lines and all, one marker per picture and none more. A new send waits behind words left in the
  box (held for the turn), then goes alone: on the watch's word (`blocks`), and in the same per-terminal turn that
  would type it, on the screen read right before (`holds`, core/send.js `sendTyped`'s `boxed`). A send whose Enter
  didn't take (`stuck`) is watched too.
- **Told at once:** the chat's pages hear when a Not sent mark comes or goes (`onChange`; Chats publishes on
  `markOf`), and the watch runs from the service's start, not from a page's first action.
- **The word:** "Not sent: your words are still in the Assistant's box since 13:42" (", changed there"), with Send
  again and Discard, under the message (iMessage's "Not Delivered", Slack's "Not sent"); a discarded one "Not sent ·
  Discarded". Never Read. `Message.unsent`.
- **Kept** in `box-watch.json` across a restart: a day, or until settled while its words are left in the box. Turned down: Enter on any words in the box (they may be the
  person's own); clearing a changed box; a separate store for the mark (the chat view reads the watch).
- **Beside it:** #965's other task marks a space held while unsent words hold its news (`shepherdr.held`, the Held
  card); this one marks the message itself.
