# The protocol

The typed messages every Shepherdr agent speaks, whatever its role or harness. This folder is the reference: data
and schemas, no code. Why each piece exists is in
[docs/specs/communication.md, "The protocol"](../docs/specs/communication.md#the-protocol); this file says how to
read it and how to extend it.

## What is here

| File | What it holds |
|---|---|
| `kinds.json` | The closed registry: the eight acts, every kind with its act, who sends and receives it, how it closes, whom its resolve wakes, its delivery class, what it earns, and what it replaced. Also the positions, the global rules, the refusals and the limits |
| `schemas/envelope.schema.json` | The one envelope: `v`, `id`, `act`, `kind`, `from`, `to`, `re`, `supersedes`, `made`, `body`, `refs`, `payload` |
| `schemas/acts/<act>.schema.json` | Each act's rules and its kinds' payloads |
| `schemas/common.schema.json` | Shared shapes: an id, an address, a reference, an option, a finding, a check |
| `schemas/role.schema.json` | A role profile |
| `schemas/kinds.schema.json`, `schemas/fixture.schema.json` | The shape of the registry and of a fixture |
| `roles/` | The built-in profiles: `assistant`, `worker`, `reviewer`, `helper` |
| `fixtures/` | Whole conversations played step by step, each step with the answer the protocol must give |
| `cases/evidence.json` | Delivery's evidence rule, case by case (its shape: `schemas/evidence-cases.schema.json`): when a mark may turn taken, and when a message may be typed again on its own; both languages' `judge` must give each verdict |
| `asyncapi.yaml` | The contract seen from Delivery (AsyncAPI 3.1): the machine's door, each agent's inbox, the record's events |

The schemas are JSON Schema draft-07, the version AsyncAPI 3.1 must support.

## How to read it

Start with one fixture, `fixtures/question.json`. Each step is one message and what must happen: `accepted`,
`duplicate`, `invalid`, or `{"refused": "<reason>"}`, then the states after it of the ids the step names (a
conversation, or a fact another one superseded; ids it doesn't name aren't checked), and how the message `reaches` each
recipient (`wake`, `next-turn`, `screen`, or `held`). A step may also name its `caller`, the caller check's answer
(#750), which replaces the message's `from` whatever it says; and an `invalid` step over a length limit names it in
`limit`: the field, its limit and the length it got. A body is never limited: it is taken whole. Then read the kinds that fixture uses in
`kinds.json`, and their payloads in `schemas/acts/`.

A message is checked in this order, and the first failure is the answer:

1. `v` is this protocol's version or older, else `unsupported-version`.
2. `kind` is in `kinds.json`, else `unknown-kind`.
3. The envelope matches its schema and its kind belongs to its act, else `invalid` (naming any field over its
   limit).
4. A known `id`: the same contents is `duplicate` (the first answer again); other contents is `same-id-other-print`.
5. The sender's position is in the kind's `from`, and its profile `sends` it, else `wrong-sender`.
6. Each recipient's position is in the kind's `to` and its profile `receives` it; staff never writes to the
   developer, and to other staff only in its own task. Else `wrong-recipient`.
7. `re` names a known conversation (on an inform: a known message, nothing more), else `unknown-conversation`; the act or kind can act on it and the outcome is
   one its kind allows, else `wrong-target`; it is still open, else `closed`; the sender may make this move, else
   `not-allowed`; a landing answer names its exact head and base, and an amend the next revision (the brief is 1,
   each amend one more), else `stale`; a finished end (`done`, `merged`, `closed`, `abandoned`) has nothing open under
   it (a review round, a candidate, the gate's landing decision, a question), else `open-under`.

Which states each act moves a conversation from and to is one table, the `moves` of each act in `kinds.json`
(accept moves only `open` to `accepted`, so a second commitment is `closed`), and an opener's `supersedes` says
which states a newer opener may replace (only `open`: committed work can't be replaced); both readers take it from
there.
The sender is always the caller check's answer: the contract has no way to take a message without one, and a
message's own `from` is replaced by it. Numbers have one domain, the double JavaScript holds: every number becomes the
nearest double before any check (`2^53 + 1` is `2^53`), and one no double holds (`1e400`) is `invalid`. A message's
print is canonical JSON with each number as JavaScript writes it (`3800.0` is `3800`, `10^21` is `1e+21`), so a retry
has one print in both languages. G7's stall limits are `kinds.json`'s
`stall_limits`: every agent state, mark and held cause, in minutes or an explicit `null`. What a sender sees of each
mark is `kinds.json`'s `seen` (delivered only from `taken`, not delivered from `failed`, withdrawn, and every other
mark not yet confirmed), read through each reader's `seen(mark)`. A many-part question carries `parts` instead of
`options`, each with its own id and choices, and its answer answers every part once by its id
(`fixtures/many-part.json`).

On an inform, `re` names any known message (a reply to a chat, a fact about a task), never a conversation it
moves; `supersedes` names an earlier fact of the same kind, sender and `coalesce` keys, which becomes `superseded`.
On an opener, `supersedes` names a live opener of the same kind and sender, which becomes `superseded`.

## How a message is typed into an agent

A header line, the payload's typed fields, one line per reference, then the body, whatever the harness:

```
<shepherdr-msg id="answer:question:SHOP-7:1" act="resolve" kind="answer" from="assistant:shop" re="question:SHOP-7:1">
<fields>{"outcome":"answered","pick":"keep"}</fields>
Keep the current one: two lines change, nothing else moves.
</shepherdr-msg>
```

`<fields>` is the payload exactly as its schema has it, one line of compact JSON: ids, a pick, a head and base,
finding ids, an artifact's version. The adapter never turns a field into prose; nothing the receiver acts on is only
in the body. A reference is one `<ref id rev size>` line with its title and summary, read whole with
`shepherdr-task read <id>@<rev>`. The spec's "Harness adapters" shows a question, a work request and a review round. Next-turn messages come
together, newest per key, before the next message typed to the agent or after the output of its next
`shepherdr-task` command.

## Adding a role

A role is one file in `roles/` (or, for a plug-in, its own folder of profiles). No kind, schema or core change.

1. Pick its position: `staff` for every role but the built-in Assistant. Its scope: `task` (one or more per task,
   like a reviewer) or `project` (one per project, like an advisor).
2. Set `writes`: `none` unless it is the task's one writer. A task has one writer, the worker.
3. List the kinds it `sends` and `receives`, from `kinds.json`. Each kind's `from` and `to` say which positions
   may: a staff role listing a kind only the Assistant or Shepherdr sends is refused by the contract, from
   `kinds.json` alone (`role.schema.json` checks only the profile's shape).
4. Add `subscribes` only for what it must see without being addressed, within its scope.
5. Add a fixture that plays it: what it may do, and what it is refused. `fixtures/researcher.json` and
   `fixtures/advisor.json` are the pattern: both added with no other change, and both refused the developer's yes.

## Adding a kind

Only when no existing kind carries the need. A kind must earn its place: a reader, and a move or a fact no other
kind gives.

1. A row in `kinds.json` under one act: `from`, `to`, `delivery`, `earns`, and `today` (what it replaces). An opener
   also needs `resolved_with`, `outcomes`, `resolve_by`, `withdraw_by` and `wakes`.
2. Its payload in `schemas/acts/<act>.schema.json`, and the kind in that schema's `kind` enum.
3. The roles that send and receive it list it.
4. A fixture step that uses it, and one that is refused.
5. The mapping table in the spec's "The protocol" gains its row.

A new **act** needs a conversation move none of the eight makes, and a change to the spec first. Removing a kind:
move it to `retired`, saying where its traffic went.

## Closed sets are enums

Every set of values code matches is an enum here, never a free string: acts, kinds, a card's actions, verdicts,
outcomes, recipient marks, agent states, conversation states, hold causes, delivery classes (most in
`schemas/common.schema.json`). A card's option carries an `action` from that enum beside its `label`; the label is
only what is shown, and code matches the action. A new value goes into the schema first, then `bin/protocol-gen`
writes the Python `Enum`s (`mods/tasks/bin/shepherdr_task/protocol_gen.py`) and the TypeScript `as const` unions
(`web/shared/protocol-gen.ts`), with this folder's data inside so an installed copy needs no `protocol/`. Both are
checked in; CI fails when they differ from a fresh generation (`bin/protocol-gen --check`). A repo rule
(`test/test_repo.py`, ClosedSets) refuses the same value compared as a raw string in code that uses the contract.

## Checking it

Every fixture must validate against `schemas/fixture.schema.json`, every message in it against
`schemas/envelope.schema.json`, every profile against `schemas/role.schema.json`, and `kinds.json` against
`schemas/kinds.schema.json`; then each step must give its named answer. The contract does it in both languages,
`mods/tasks/bin/shepherdr_task/protocol.py` and `service/protocol/contract.ts`. TypeScript validates with Ajv
(`service/protocol/schema.ts`); Python, whose zipapp ships no dependency, with its own small draft-07 checker, which
refuses any keyword or form it doesn't read rather than skip it. The schemas keep to the draft-07 both read alike (no
keyword beside a `$ref` but notes, no `.` or `\d` in a pattern, ids and `$ref`s in one plain form; a test holds
it), and every field over its limit is named, wherever its error sits. `test/test_protocol.py` plays every fixture
in both and compares every step's answer; it also runs the contract's lint, which keeps the set small: every act has
a kind, every kind a reader, every opener a closer that can carry its outcomes, no staff-only kind goes to the
developer, and `limits` agree with the schemas.

CI adds the references: the official JSON Schema test suite's draft-07 cases (`test/json-schema-suite/`) played by
Ajv and by the Python checker, the official `jsonschema` giving the same verdict as Python on every fixture message
(`test/protocol-reference-requirements.txt`, `SHEPHERDR_PROTOCOL_REFERENCE=1`), and the official AsyncAPI parser
reading `asyncapi.yaml` (`bun test/asyncapi-check.ts`).
