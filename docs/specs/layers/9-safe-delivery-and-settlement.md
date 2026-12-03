# Layer 9: safe delivery and settlement

Core rebuild, layer 9. Part of #833 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 9: Safe delivery and settlement
(#833)"; design: [communication.md](../communication.md) ("The marks", G3, G4, "The interface"; tasks E and F, slices
5 to 7). Built with the repo's skills: **codebase-design** (one pure rule per concern, its seam where the send gate
will call it), **tdd** (the cases first, through the interface, the same file played in both languages),
**domain-modeling** (the screen's words: delivered, not delivered, not yet confirmed). No separate design round: the
developer chose speed (2026-12-03).

## Three pull requests

Started early, beside layer 6b (the harness adapters) and layer 7b (the outbox), so it is cut where those land (the
Assistant's answer, 2026-12-03):

| Part | What | Builds on | State |
|---|---|---|---|
| **9a** (this one) | The contract and the rules: the three delivery states a sender sees, read from the seven marks; one shape for a many-part question and its answer; Delivery's evidence rule (taken only on evidence, and when a message may be typed again on its own); in both readers, played from one file each | merged layers only | this pull request |
| **9b** | Settlement, built and shadowed: `settle(id, how, words)`, `messagesOf(scope)` with its left-out count, `wait-for` by id returning what arrived while it waited, the hand-up's settlement must-keeps on real locks; all beside today's answer paths, logging every difference | 7b's conversation store (`outbox.py`: `deliver`, `state`, `mark`) | next, once 7b merges |
| **9c** | The send gate, switched over behind `safe-delivery` (off): every send through 6b's harness adapter's type-in, marks moved only on `evidence.judge`'s verdict, the held line once-only across a crash and resumed without a page (#921's must-keeps), `--re` and `--op new`, the delivery mark U2 reads (#861) | 6b's adapters and 9b | last |

Why the cut there: everything in 9a is decided from data alone and proven by tables, as layer 6's part 1 was. 9b
needs the store 7b is writing, and 9c the adapter's type-in 6b is writing; building either here would be a second
copy of theirs.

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
| A message to an agent that can't take it held, named, its sender told; a note to a held task delivered without resuming it; a plain-text question is not a question call; a send whole or held, no key presses after sends; a recommendation on prompt cards (#600: the contract's prompt already carries `recommendation`, the card is filled from it here); #921's held-line must-keeps; edge case 7 (`--op new`); decision 10's lost-message repro; U2's delivery mark (#861) | 9c |
