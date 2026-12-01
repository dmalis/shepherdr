# The protocol

The typed messages every Shepherdr agent speaks, whatever its role or harness. This folder is the reference: data
and schemas, no code. Why each piece exists is in
[fork/specs/communication.md, "The protocol"](../fork/specs/communication.md#the-protocol); this file says how to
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
| `asyncapi.yaml` | The contract seen from Delivery (AsyncAPI 3.1): the machine's door, each agent's inbox, the record's events |

The schemas are JSON Schema draft-07, the version AsyncAPI 3.1 must support.

## How to read it

Start with one fixture, `fixtures/question.json`. Each step is one message and what must happen: `accepted`,
`duplicate`, `invalid`, or `{"refused": "<reason>"}`, then the conversations' states after it, and how the message
`reaches` each recipient (`wake`, `next-turn`, `screen`, or `held`). Then read the kinds that fixture uses in
`kinds.json`, and their payloads in `schemas/acts/`.

A message is checked in this order, and the first failure is the answer:

1. `v` is this protocol's version or older, else `unsupported-version`.
2. `kind` is in `kinds.json`, else `unknown-kind`.
3. The envelope matches its schema and its kind belongs to its act, else `invalid`.
4. A known `id`: the same contents is `duplicate` (the first answer again); other contents is `same-id-other-print`.
5. The sender's position is in the kind's `from`, and its profile `sends` it, else `wrong-sender`.
6. Each recipient's position is in the kind's `to` and its profile `receives` it; staff never writes to the
   developer, and to other staff only in its own task. Else `wrong-recipient`.
7. `re` names a known conversation (on an inform: a known message, nothing more), else `unknown-conversation`; the act or kind can act on it and the outcome is
   one its kind allows, else `wrong-target`; it is still open, else `closed`; the sender may make this move, else
   `not-allowed`; a landing answer names its exact head and base, else `stale`.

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
3. List the kinds it `sends` and `receives`, from `kinds.json`. A staff role can't send a kind only the Assistant or
   Shepherdr sends; `role.schema.json` refuses it.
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
only what is shown, and code matches the action. A new value goes into the schema first; task A generates the
TypeScript (`as const` unions) and Python (`Enum`) types from these files, and a repo rule refuses the same value as
a raw string anywhere else.

## Checking it

Every fixture must validate against `schemas/fixture.schema.json`, every message in it against
`schemas/envelope.schema.json`, every profile against `schemas/role.schema.json`, and `kinds.json` against
`schemas/kinds.schema.json`; then each step must give its named answer. The communication core's task A builds that
check in Python and TypeScript, both reading these files, and runs it in the repo's tests. Until then the files are
the reference and the spec's build order is the plan.
