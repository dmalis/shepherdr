# Layer 2: the contract's checkers read the schema

The last part of layer 2 ([rebuild.md, "Layer 2: The contract (#828)"](../rebuild.md#layer-2-the-contract-828), with
"The contract's tooling"). Its first part (#852) built `protocol/` and two readers, each with its own draft-07 subset
checker. This part puts a library that reads the schema behind each reader's one call, proves both languages still
answer alike, closes the must-adds the first part left, and closes the layer on the ratchet. Part of #828 and #850.

Skills used: codebase-design and api-and-interface-design (the seam below), tdd (the fixtures pin the old behaviour
before the swap), deprecation-and-migration (the old TypeScript checker removed in the same change, nothing to
migrate: no record is written with it). Library docs read through Context7: Ajv 8.20.0 (`/ajv-validator/ajv`),
jsonschema 4.26.0 (`/python-jsonschema/jsonschema`), fastjsonschema 2.22.3 (`/websites/horejsek_github_io_python-fastjsonschema`),
and @asyncapi/parser 3.6.6's README.

## The interface (unchanged in shape)

One call per language, the only place a schema engine is built:

- TypeScript: `schemaErrors(schemas, schemaId, value) -> SchemaError[]` (`service/protocol/schema.ts`).
- Python: `schema_errors(schemas, schema_id, value) -> [(path, keyword, limit, got)]` (`protocol.py`).

What a caller may rely on, the same in both: `[]` exactly when the value is valid under draft-07; every field over a
`maxLength` named once with its path (`payload.options[0].label`), its limit and the length it got in code points,
also when other errors stand beside it or it sits in a failed `anyOf`/`oneOf` branch. Nothing else in the error list
is part of the contract (the keyword spellings of other errors may differ between engines: only the reader's
human-readable `role_problems` lines show them). The readers' check order (protocol/README.md) is unchanged: the
schema is step 3 in both, so refusal order can't move.

`follow()` (a `$ref` read as data, for the readers' lint) stays beside the call: it reads schemas, it doesn't check.

## TypeScript: Ajv replaces the own checker

- `schemaErrors` builds one Ajv 8.20.0 per schema set (cached by the set's object), every schema added by its `$id`.
  Options: `allErrors` (every over-limit field is named), `strictTypes: false` (our `type` unions are deliberate),
  everything else Ajv's default: `strictSchema` on, so an unknown keyword throws when the schemas load (the promise
  "refused, not skipped" now covers typos too); coercion, defaults and property removal off; `unicodeRegExp` on, as
  the own checker's `u` flag.
- `date-time` is given to Ajv as the same regular expression protocol.py uses, not ajv-formats: one rule in both
  languages, one dependency fewer.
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
| Official suite, draft-07 cases (955 tests, format assertion aside) | 947 right, 0 wrong, 8 not compiled (refs it can't load) | 726 right, 60 wrong, 169 refused (outside its subset) |
| Fixture messages (110), valid or not | same as jsonschema | same as jsonschema |
| Every field over its limit named | **no:** it raises the first error only, no all-errors mode | yes |
| Generated code for the envelope alone | 2 545 lines, 449 KB | none |
| Cold start (p50 of 15, `python3 -I`) | 17.3 ms | 14.1 ms (bare Python 6.0 ms) |

Parity fails on the length diagnostics, which G8 makes a promise: a message with two fields over their limits, or one
over its limit behind an earlier error, would name one field or none. So **the own checker stays**, as the plan says
to when parity doesn't hold. fastjsonschema's generated code is not committed.

The 60 suite cases the own checker gets wrong are all forms the protocol doesn't use and it silently misreads:
array-form `items` (tuples), a nested `$id` that moves the base, and `$ref` pointers with escapes (`~0`, `~1`, `%`) or
empty tokens. It now refuses each (raises "not supported", as for an unknown keyword), so on every suite case it
accepts it agrees with the suite. A few lines, paid for by the TypeScript deletion.

## The references in CI

- **Python's reference, the official `jsonschema`** (4.26.0, with its dependencies, pinned by hash in
  `test/protocol-reference.txt`, installed only in CI's test job; Renovate's pip manager keeps it current). A test
  (`test_protocol.Reference`) checks every fixture message with it and with `schema_errors`: the same verdict on each,
  and the reference passes the suite. Locally it is skipped without `jsonschema`; in CI
  (`SHEPHERDR_PROTOCOL_REFERENCE=1`) a missing one fails rather than skips.
- **The official JSON Schema test suite:** its draft-07 cases (by the suite's `compatibility` rule; cases tagged
  `format-*` left out, as format is an annotation in draft-07), copied from a pinned commit into
  `test/json-schema-suite/draft7.json` with the suite's licence (MIT) and a refresh script beside it. Played by Ajv
  (Bun test: every case right), by the own Python checker (every case it accepts right, and at least the cases using
  the protocol's keywords accepted), and by `jsonschema` (every case right).
- **The official AsyncAPI parser** (@asyncapi/parser 3.6.6, a dev dependency: about 150 packages, none shipped)
  checks `protocol/asyncapi.yaml` in CI (`test/asyncapi-check.ts`, run by the web job): an error fails it. Its
  generators stay turned down, as the plan says.

## The generated enums and raw compares

The Assistant's decision: only compares that read a contract value move to the generated enums; task words that only
share a string with an enum (`done`, `ready`, `working`) keep their raw compare under `test/closed-sets-raw.json`'s
ratchet, and get their own enums in the layer that rebuilds their module (the task store in 5, agent state in 6). No
compare outside the two readers reads a contract value yet (nothing sends with the contract: Delivery will, layer 7),
and both readers already compare through the enums (`ClosedSets.test_code_on_the_contract_compares_through_the_enums`).
So no compare moves in this change; the list stays, may only shrink, and `test_repo` still fails a new raw compare.

## The must-adds, checked against what #852 merged

| Must-add | Merged | This change |
|---|---|---|
| Whole words, a test for each | body only | a fixture step each for an answer's words, a finding's claim, a withdraw and a hold reason: taken whole |
| Bounded fields, a test for each | a question's title | a fixture step each for an option's label, a hand-in's summary, a task's title, a reference's title, and one with two fields over: each named |
| A typed reason for a need | `hold_cause` only | `need` on a question and a hand-up (below) |
| A typed `done` outcome | done, merged on result; no closed, abandoned | named: layer 8 (below) |
| The review result typed | outcome (verdict), round, rounds_max (cap), final, escalate, not_run; no risk | `risk` (below) |
| `hold` with scope, until, release | its task (`re`), until, `resume` | its kind (#879); a wider scope named: layer 10 (below) |
| `amend` with a revision | yes (control.json) | none |
| Ids, marks, id kept on resend | yes (question.json, tokens.json) | none |
| Replyable sender, recipient scope, no sender without a role | yes (invalid.json, researcher.json) | none |
| One shape for a many-part question | no | named: layer 9 (below) |
| Ids that never collide or change on a re-add | no | named: layers 7 and 5 (below) |
| A hand-in lists what was decided | yes (`decided`) | none |
| Options say what they change | yes (`changes`) | none |
| `from` from the caller check | yes, in both readers (TheCaller, researcher.json) | none |
| Covered: `wants` belongs to the kind | yes (outcomes per kind) | a fixture step for `no-answer-needed` |
| Covered: "added by another task" news | `task-added` in the enum | a fixture step for it |

**Decided** (the Assistant, before code; the open must-adds are protocol shapes the plan names but no spec draws):

- **Built here:**
  - **A typed need** on a question and a hand-up, required: `need`, one of VISION's four reasons to come to someone
    ("a product call, a yes their switches ask for, a prompt to confirm, or a failure it can't fix"): `decision`,
    `yes`, `prompt`, `failure`. A status line can't fill it. Generated as `Need`.
  - **`risk` on a review result,** optional: the Ask me first items the change touches (ban risk among them), empty
    for none, as last-mile.md's slice 2 replaced the old risk line. The cap is `rounds_max`, already there.
  - **A hold names its kind** (#879, the developer's, today), required: `landing` (the developer decides how it
    lands: today's card) or `waiting-on` (a step or condition before landing), which then requires `waits_on` (the
    step or condition, in words) and `whose` (whose step: `developer`, `assistant`, `staff` or `shepherdr`).
    Generated as `HoldKind` and `HoldWhose`. Only the shape is here; what a card shows for each and what ends it are
    layers 8 and 13's (#879 says where).
- **Named with the layer whose module first uses them** (each a comment on that layer's issue):
  - The typed `done` outcome (merged, closed, abandoned), with its reviewer-launch check: layer 8, the Review ledger
    (#832).
  - A hold beyond its one task (a project, everything): layer 10, authority and fan-out (#834).
  - One shape for a many-part question, and its answer: layer 9, the typed form (#833).
  - Ids that never collide across machines: layer 7, where `deliver` mints them (#831); kept on a folder re-add:
    layer 5, rename-safe keys (#844).

## Files

- Changes: `service/protocol/schema.ts` (Ajv), `service/protocol/contract.test.ts`, `mods/tasks/bin/shepherdr_task/
  protocol.py` (refuses forms it misreads), `test/test_protocol.py` (Reference, OfficialSuite; the guard now names
  where each engine is built), `protocol/schemas` and `protocol/fixtures/*.json` (the shapes and steps above), the two generated modules and `bin/protocol-gen`'s sets, `protocol/README.md` ("Checking it"),
  `package.json` and `bun.lock` (ajv, @asyncapi/parser), `sbom.spdx.json`, `.github/workflows/check.yml`,
  `docs/develop.md`, `docs/specs/rebuild.md` (layer 2's Libraries line: done), `test/ratchet.json`.
- New: `test/json-schema-suite/` (draft7.json, LICENSE, refresh.py), `test/protocol-reference.txt`,
  `test/asyncapi-check.ts`, this note.
- Switch: none. Nothing sends with the contract yet, so nothing a developer sees changes and no end-to-end run.

## The ratchet

Opened in the first commit (`--open 2`, budget 0,0: this change should never stand above its start), closed in the
last with `--write`. Expected: `service` down by about 100 code lines (the checker out, Ajv's glue in), `mods/tasks`
up by a handful (the refusals). Measured numbers go here before ready.

## Measured

To fill before ready: the ratchet before and after; `schemaErrors` per message on the fixtures, before and after.

## Left out

- Standalone Ajv code for the page (layer 12).
- Python payload types from datamodel-code-generator, json-schema-to-typescript types (piloted when a caller needs
  them, as the plan says).
- Moving task-word compares to enums (layers 5 and 6, above).
