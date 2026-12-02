# Layer 2: the contract's checkers read the schema

The last part of layer 2 ([rebuild.md, "Layer 2: The contract (#828)"](../rebuild.md#layer-2-the-contract-828), with
"The contract's tooling"). Its first part (#852) built `protocol/` and two readers, each with its own draft-07 subset
checker. This part puts a library that reads the schema behind each reader's one call, proves both languages still
answer alike, closes the must-adds the first part left, and closes the layer on the ratchet. Part of #828 and #850.

Skills used: codebase-design and api-and-interface-design (the seam below), tdd (the fixtures pin the old behaviour
before the swap), deprecation-and-migration (the old TypeScript checker removed in the same change, nothing to
migrate: no record is written with it). Library docs read through Context7: Ajv 8.20.0 (`/ajv-validator/ajv`),
jsonschema 4.26.0 (`/python-jsonschema/jsonschema`), fastjsonschema 2.22.3 (`/websites/horejsek_github_io_python-fastjsonschema`),
and @asyncapi/parser 3.6.6's README. The official JSON Schema test suite at commit e2a68a1.

## The interface (unchanged in shape)

One call per language, the only place a schema engine is built:

- TypeScript: `schemaErrors(schemas, schemaId, value) -> SchemaError[]` (`service/protocol/schema.ts`).
- Python: `schema_errors(schemas, schema_id, value) -> [(path, keyword, limit, got)]` (`protocol.py`).

What a caller may rely on, the same in both:

- `[]` exactly when the value is valid under draft-07, as the protocol's schemas use it (below).
- Every field over a `maxLength` is named once (each error once, in the order found, however many branches found it),
  with its path (`payload.options[0].label`), its limit and the length
  it got in code points. That holds beside other errors and in a failed `anyOf` or `oneOf` that no branch matched. A
  `oneOf` that two branches match is invalid for that alone, and a third branch's fields are not named: Ajv stops
  there (measured), so Python does too. Pinned by `test/protocol-length-cases.json`, read by both languages' tests
  through each one's call. The protocol's schemas use `oneOf` only between shapes that exclude each other.
- Nothing else in the error list is part of the contract: other keyword spellings may differ between engines, and
  only `role_problems`'s lines, read by people, show them.

The readers' check order (protocol/README.md) is unchanged: the schema is step 3 in both, so refusal order can't move.
`follow()` (a `$ref` read as data, for the readers' lint) stays beside the call: it reads schemas, it doesn't check.

### The draft-07 the protocol uses

Engines differ at the edges of draft-07, so the protocol's schemas keep to the middle, and a test over every schema
holds it (`test_protocol.Schemas`), so a schema change can't step outside it unnoticed:

- **No keyword beside a `$ref`** but annotations (`description`, `title`, `$comment`): draft-07 ignores them, Ajv 8
  checks them.
- **Patterns use ASCII classes only:** no `.`, `\d`, `\w`, `\s` or `\b`, whose meaning differs between Python and
  JavaScript (`\d` takes `２` in Python; `.` stops at `\r` and U+2028 in JavaScript only). The one pattern using `.`
  today, a screen's `scope` (`project:.+`), takes an address's own class instead.
- **`date-time` is one ASCII grammar,** `[0-9]` not `\d`, in both readers and the reference. At e2a68a1's base Python
  takes `２０２６-12-01T09:00:00Z` and Bun refuses it; a fixture step now pins the refusal in both.
- No array-form `items`, no `$id` below a schema's root, `$ref`s only to a relative file and a plain pointer.

## TypeScript: Ajv replaces the own checker

- `schemaErrors` builds one Ajv 8.20.0 per schema set (cached by the set's object), every schema added by its `$id`.
  Options: `allErrors` (every over-limit field is named), `strictTypes: false` (our `type` unions are deliberate),
  everything else Ajv's default: `strictSchema` on, so an unknown keyword throws when the schemas load (the promise
  "refused, not skipped" now covers typos too); coercion, defaults and property removal off; `unicodeRegExp` on.
  Strict mode refuses some valid draft-07 (a lone `if`): right for our own schemas, which must say what they mean.
- `date-time` is given to Ajv as the same regular expression protocol.py uses, not ajv-formats: one rule in both.
- Paths: Ajv's JSON pointer is walked over the value, so an array index prints as `[0]` and an object key as `.key`,
  as before. `got` is read from the value (code points for a string).
- Deleted: the `Schemas` class, its keyword lists, its type and pattern helpers (about 110 code lines).
- **Standalone output is left out:** nothing on the page validates a message yet. Layer 12, which first sends from
  the page, takes it.

## Python: the own checker stays, measured and narrowed

The plan replaces it with build-time fastjsonschema "once parity holds on the fixtures and on the official suite,
refusal order and length diagnostics included, and the zipapp's cold start is measured". Measured on this branch:

| | fastjsonschema 2.22.3, generated | own checker |
|---|---|---|
| Official suite, draft-07 cases (955 tests, format assertion aside) | 947 right, 0 wrong, 8 not compiled (refs it can't load) | before: 726 right, 60 wrong, 169 refused; now: 719 right, 0 wrong, 236 refused |
| Fixture messages (110), valid or not | same as jsonschema | same as jsonschema |
| Every field over its limit named | **no:** it raises the first error only, no all-errors mode | yes |
| Generated code for the envelope alone | 2 545 lines, 449 KB | none |
| Cold start (p50 of 15, `python3 -I`) | 17.3 ms | 14.1 ms (bare Python 6.0 ms) |

Parity fails on the length diagnostics, which G8 makes a promise: a message with two fields over their limits, or one
over its limit behind an earlier error, would name one field or none. So **the own checker stays**, as the plan says
to when parity doesn't hold. fastjsonschema's generated code is not committed.

The 60 suite cases the own checker got wrong were all forms the protocol doesn't use and it silently misread:
array-form `items`, an `$id` below the root, and `$ref`s that are absolute, an anchor, or a pointer with an escape
(`~`, `%`) or an empty token. It now refuses each (raises, as for an unknown keyword), so on every suite case it
accepts it agrees with the suite.

## The references in CI

- **The official JSON Schema test suite:** its draft-07 cases by the suite's own `compatibility` rule, tagged cases
  (the optional format assertions) left out, with their `externalSchemas` (the suite now carries each case's remote
  schemas inline): 268 cases, 955 tests, copied from commit e2a68a1 into `test/json-schema-suite/draft7.json`, with
  the suite's MIT licence and `refresh.py` beside them.
  - **Ajv** plays it in its conformance setup, as Ajv's own draft-07 runner does: `strict: false` (a lone `if` is
    valid draft-07), `ignoreKeywordsWithRef` (draft-07's `$ref` siblings), the external schemas added, and
    `ownProperties` as at runtime (without it Ajv took `toString` or `constructor` as a present field: six cases
    wrong, now right). 952 right; the 3 left are named in `test/json-schema-suite/ajv-exceptions.json`, each with
    why it can't touch the protocol (an `$id` beside a `$ref`, a `__proto__` property); the test fails when a listed
    case starts passing, so the list only shrinks.
  - **The own Python checker:** every case it accepts right, and every case using only the protocol's draft-07
    (above) accepted.
  - **`jsonschema`:** every case right.
- **Python's reference, the official `jsonschema`** (4.26.0, with its dependencies, pinned by hash in
  `test/protocol-reference-requirements.txt`, installed only in CI's test job; Renovate's pip manager keeps it
  current, OSV-Scanner reads it beside `bun.lock`), given the same `date-time` rule. `test_protocol.Reference` checks
  every fixture message with it and with `schema_errors`: the same verdict on each. Only the pinned version counts
  (4.19, a distribution's, is wrong on six suite cases): locally another one is skipped; in CI
  (`SHEPHERDR_PROTOCOL_REFERENCE=1`) a missing or other version fails rather than skips.
- **The official AsyncAPI parser** (@asyncapi/parser 3.6.6, a dev dependency: about 150 packages, none shipped)
  checks `protocol/asyncapi.yaml` in CI (`test/asyncapi-check.ts`, run by the web job): an error fails it. Its
  generators stay turned down, as the plan says.
- **Supply chain:** Ajv ships, so `sbom.spdx.json` and `THIRD_PARTY_NOTICES.txt` are regenerated with
  `tools/supply-chain` (Ajv and its four dependencies, all MIT or BSD); the parser is a dev dependency, in the SBOM
  only.

## The generated enums and raw compares

The Assistant's decision: only compares that read a contract value move to the generated enums; words that only
share a spelling with an enum keep their raw compare under `test/closed-sets-raw.json`'s ratchet (it may only shrink,
and `test_repo` fails a new one), and get their own enums in the layer that rebuilds their module. No compare outside
the two readers reads a contract message yet (nothing sends with the contract: Delivery will, in layer 7), and both
readers already compare through the generated enums. So no compare moves here. The 1 319 compares in 229 files, by
the domain their word belongs to, and the layer that gives it its enum.

`need`'s set is out of the rule (the Assistant's decision): its words, `yes` and `decision`, are everyday words, and
18 old compares share them (settings read as yes or no, triage answers, `can-reply`), which would be false alarms in
a list meant to mean something. Code that reads a typed need uses the generated `Need`. The Needs module's rebuild
(layer 10, #834) may scope the rule to its own files if it wants one.

The words by domain:

| Words (compares) | What they are today | Its enum comes with |
|---|---|---|
| `state`, `done`, `ready`, `running`, `blocked`, `declined`, `failed` (about 700) | a task's state and outcome in the task store, the CLI and the page | layer 5, the task store (#844) |
| `working`, `starting`, `idle`, `gone`, `permission` (about 200) | an agent's state and its prompts | layer 6, agent state (#830) |
| `merge`, `fix`, `hold`, `passed`, verdicts (about 120) | landing actions and review results in landing.py and review_slots.py | layer 8, the Review ledger and the Merge gate (#832) |
| `ask`, `answer`, `chat`, `reply`, `question`, `news`, `held`, `unknown`, `open`, `closed` (about 230) | message kinds, marks and conversation states in today's send paths | layers 7 and 9, the outbox and safe delivery (#831, #833) |
| the rest, on the page and in the service (`web/`, `service/`) | words the screen shows | layer 12, the page (#837) |

Each moves to the generated enum where its module starts reading contract messages, and to an enum of its own where
it stays a local word.

## The must-adds, checked against what #852 merged

| Must-add | Merged | This change |
|---|---|---|
| Whole words, a test for each | a body | a fixture step each for a body, an answer's words, a finding's claim, a withdraw's, a hold's and a resume's reason: 10 000 characters, taken whole |
| Bounded fields, a test for each | a question's title | `protocol/fixtures/limits.json`: each of the 12 bounded fields one over its limit, named in both readers, plus one message with two over; a test fails when a schema gains a `maxLength` no step names |
| A typed reason for a need | `hold_cause` only | `need` on a question and a hand-up (below) |
| A typed `done` outcome | `done`, `merged` on a result; no closed, abandoned | a task ends merged, closed or abandoned (below); the reviewer-launch check: layer 8 |
| The review result typed | verdict (`outcome`), round, cap (`rounds_max`), `final`, `escalate`, `not_run` | `risk` (below) |
| `hold` with scope, until, release | its task (`re`), `until`, `resume` | its kind (#879); `resume` names its hold; a wider scope: layer 10 |
| `amend` with a revision | yes (control.json) | none |
| Ids, id kept on resend | yes (question.json, tokens.json) | none |
| The three delivery states | seven marks; their three outcomes not asserted | layer 9, Delivered only from evidence (#833) |
| Replyable sender, recipient scope, no sender without a role | yes (invalid.json, researcher.json) | none |
| A space in the envelope | no: an address names a project or a task, not its space | layer 7 (#831), below |
| One shape for a many-part question | no | layer 9 (#833) |
| Ids that never collide or change on a re-add | no | layers 7 and 5 (#831, #844) |
| A hand-in lists what was decided | yes (`decided`) | none |
| Options say what they change | yes (`changes`) | none |
| `from` from the caller check | yes, in both readers (TheCaller, researcher.json) | none |
| Covered: `wants` belongs to the kind | yes (outcomes per kind) | a fixture step for `no-answer-needed` |
| Covered: "added by another task" news | `task-added` in the enum | a fixture step for it |

**Built here:**

- **A typed need** on a question and a hand-up, required: `need`, one of VISION's four reasons to come to someone
  ("a product call, a yes their switches ask for, a prompt to confirm, or a failure it can't fix"): `decision`,
  `yes`, `prompt`, `failure`. A status line can't fill it. Generated as `Need`.
- **A task's typed end:** a task's `result` is `merged`, `closed` (finished with nothing to merge, or its pull
  request closed) or `abandoned`, instead of `done`; `declined` and `failed` stay. Its sender wakes on `failed` and
  `abandoned`. The `open-under` refusal now counts everything open under the work, asks too (a review, a candidate, the
  gate's landing decision, a question), not only requests and hand-ins; the check
  that refuses an end while a reviewer launch is live is layer 8's (#832). Consult and project-ask keep `done`: they
  are answers, not work that lands. So that a task can end without merging, its **hand-in** can end `closed` (its
  pull request closed without merging) or `abandoned` (the task given up) as well as `merged` or `sent-back`, by the
  Merge gate only, and never while anything under it is open (`open-under`): a review round closes first, and the
  gate takes its landing decision back, so a late Merge is refused as `closed`. `sent-back` doesn't wait. Fixtures: a
  candidate closed after review, one closed with its landing decision taken back first, and one abandoned.
- **A hold ends with its task:** a closed task's holds hold no one, in both readers, and a resume of one is refused
  as `closed`. A fixture step closes a held task (what is under it first) and the developer's next chat wakes the
  worker.
- **A choice is at most 40 characters,** the chip on a phone-wide card that every command offering a choice already
  refuses past (`hand_up.CHOICE_MAX`); it was 80 in the schema. Fixture steps: 40 accepted, 41 refused naming it.
- **`risk` on a review result,** optional, beside `escalate`: they answer different questions. `risk` is how
  dangerous the change is for the Merge gate (`low`, `medium`, `high`); `escalate` is which items of the Ask me first
  list need the developer. One finding may feed both. Omitted means the reviewer gave no risk, never `low`; a missing
  review is a missing `review-result`. **Open for layer 8:** nothing reads `risk` yet; the Merge gate (#832) decides
  what each level does, and what an omitted one does.
- **A hold names its kind** (#879, the developer's), required: `landing` (the developer decides how it lands: today's
  card) or `waiting-on` (a step or condition before landing), which then requires `waits_on` (the step or condition,
  in words) and `whose` (whose step: `developer`, `assistant`, `staff` or `shepherdr`). Generated as `HoldKind` and
  `HoldWhose`. Only the shape is here; what a card shows for each and what ends it are layers 8 and 13's (#879).
- **A resume names the hold it ends,** required: with a landing hold and a waiting-on hold on one task, a resume
  without it could end the wrong one. Both readers drop the "latest active hold" fallback; a fixture step with two
  holds ends each by its id and the other stays.

**Named with the layer whose module first uses them** (each a comment on that layer's issue):

- A hold beyond its one task (a project, everything): layer 10, authority and fan-out (#834).
- The landing decision's parent: layer 15, continue the hand-in (#836). Proven here: a landing decision that is open
  and linked to its hand-in (`re`) must be taken back before the hand-in closes. communication.md puts the decision
  id in `re` instead, which today's readers refuse as `unknown-conversation`, and a landing asked after its hand-in
  closed is accepted. Layer 15 defines the parent and proves a late card can't be answered.
- One shape for a many-part question, and its answer: layer 9, the typed form (#833).
- The three delivery states a sender sees (delivered, not delivered, not yet confirmed) from the seven marks, with
  their assertions: layer 9, where Delivered comes only from evidence (#833).
- Ids that never collide across machines, and the envelope's space: layer 7, where `deliver` mints the id and stamps
  the space it resolved the recipient in, as the caller check stamps `from` (#831); ids kept on a folder re-add:
  layer 5, rename-safe keys (#844).

## Files

- Changes: `service/protocol/schema.ts` (Ajv), `service/protocol/contract.ts` and `protocol.py` (resume by its
  hold), `service/protocol/contract.test.ts`, `protocol.py` (refuses forms it misreads, the ASCII date-time),
  `test/test_protocol.py` (Reference, OfficialSuite, the protocol's draft-07, the bounded-field coverage; the guard
  names where each engine is built), `protocol/schemas`, `protocol/kinds.json` and `protocol/fixtures/*.json` (the
  shapes and steps above), the two generated modules and `bin/protocol-gen`'s sets, `protocol/README.md` ("Checking
  it"), `package.json`, `bun.lock`, `sbom.spdx.json`, `THIRD_PARTY_NOTICES.txt`, `.github/workflows/check.yml`,
  `docs/develop.md`, `docs/specs/rebuild.md` (layer 2's Libraries line: done), `test/ratchet.json`.
- New: `test/json-schema-suite/` (draft7.json, ajv-exceptions.json, LICENSE, refresh.py),
  `service/protocol/suite.test.ts`, `protocol/fixtures/limits.json`, `test/protocol-reference-requirements.txt`,
  `test/asyncapi-check.ts`, this note.
- Switch: none. Nothing sends with the contract yet, so nothing a developer sees changes and no end-to-end run.

## The ratchet

Opened in the first commit (`--open 2`, budget 0,0: this change never stands above its start), closed in the last
with `--write`: 99,305 code lines in all before, 99,197 after (108 down): `service` 17,636 to 17,522 (the checker
out, Ajv's glue in), `mods/tasks` 43,026 to 43,032 (the refusals). Duplicated lines unchanged at 560.

## Measured

- **`schemaErrors` per message,** every fixture message against the envelope, warm, three runs on the dev VM (Bun
  1.4.5): main's own checker p50 21.5 to 26.3 µs, p95 49 to 68 µs (111 messages); Ajv p50 2.9 to 4.9 µs, p95 11 to
  19 µs (141 messages). The price is once, at load: Ajv compiles the schema set in 65 to 71 ms on its first call,
  against about 1 ms. The service loads the contract once.
- **Python's `schema_errors`:** unchanged but for the refusals (a check per schema node); the cold start in the table
  above is this branch's.
- **The official suite:** Ajv 952 of 955 right (3 named exceptions); the own Python checker 719 right, 0 wrong, the
  rest refused; `jsonschema` 4.26.0 955 of 955.

## Left out

- Standalone Ajv code for the page (layer 12).
- Python payload types from datamodel-code-generator, json-schema-to-typescript types (piloted when a caller needs
  them, as the plan says).
- Enums for words that only share a spelling with the contract's (the layers in the table above).
