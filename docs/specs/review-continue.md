# Later review rounds continue the reviewer (dmalis/shepherdr#1149)

The person's words (6 Dec 2026): "Build it as a switch", "let this switch be on default on global", "all projects, just
make sure we enable it everywhere".

## Why

The token report (artifact map-where-agent-tokens-g-438d, change 3) counted 1,128 Codex reviews for 512 task folders.
Rounds 2 and later are 51% of review spend. A later round reads about 1.38M input tokens against 1.65M for a first,
though it only checks a delta: 86% of reviews read the code-review skill again and 73% the reviewer template. A reviewer
that keeps its session already has the code, the instructions and its own earlier findings in its context.

## The word

**Later review rounds** (`tasks.review_continue`, Settings › Tasks › Review). Two values:
- **Continue the reviewer** (the default, Everywhere): round 2 and later resume the session of the reviewer that gave
  the round before.
- **Fresh reviewer**: every round starts a new reviewer, as before.

Set Everywhere or per repo, never per task (a reviewer is the person's choice, like Reviewers and Must fix). It is
**on by default everywhere**, and no repo or space default turns it off: a repo has it off only when the person sets it
off there. Read live at each round, never kept from a brief. One line on what it costs and one on what it risks sit under the row (it shows while review is on, like Review rounds): "Costs less: round 2 and later resume the reviewer’s session, so nothing is read twice." and "Risks: it may hold on to what it read before. Fresh gives new eyes."

## Behaviour

- **Round 1 is always fresh.** A Final check is always fresh, and so is a design round.
- **Round 2 and later, switch on:** Herdr resumes the session of the reviewer that gave the last judged round on this
  task (per reviewer, when a task has several: each continues its own). It resumes Codex with `codex … resume <session
  id> <prompt>` and Claude Code with `claude … --resume=<session id> <prompt>`: the rest of the reviewer's command
  (model, effort, read-only sandbox, the person's Reviewer line) is the one a fresh round would use. Both CLIs append
  the new turn to the same session log, so the record reads it from there (`review_log.first_answer(…, resumed)`).
- **What it is handed:** Herdr's own words, not the whole fresh prompt: the launch line first (its id names the turn),
  that it is the same reviewer continuing, the Must fix level, the change since the commit it last judged (the same
  diff words a fresh later round gets), its own last findings and its worker's answer to them, the worker's checks, the
  task's issues, vision and Ask-me-first words as a fresh round has them, and what to do: say for each earlier finding
  whether it is fixed (with the code), check the new code, and end with the same findings and verdict lines.
- **A session that can't be resumed falls back to a fresh reviewer:** the last round's session log is gone or can't be
  named, it was another kind of reviewer (Codex then Claude Code), it has no log (a round its worker recorded itself,
  or one that failed), or its terminal is still running. The new round is a normal fresh one and says why.
- **The record says it, nothing hidden** (VISION promise 7, "Done says what is proven"). Each round's record, and each
  reviewer's slot, carries `continued: {from_round, session}` when it was continued, or `fresh_why: "<why>"` when the
  switch was on and the round started fresh anyway. `shepherdr-task show` prints a line per round ("round 2 continued
  Codex's session from round 1"); the task's card and the review ledger say "continued round 1's reviewer" or "fresh
  reviewer (<why>)" next to the round. Switch off: no words, as before.

## Where the code goes

- `review_continue.py`: the one owner of the concern. `on(s, t)`, `plan(...)` (continue or fresh and why), `resume_args`,
  `prompt_words`, the words for the record. Nothing else decides whether a round continues.
- `review_records.start` asks it, appends the resume arguments to the Reviewer command's argv, and writes the prompt
  from `review_continue`; `collect` records the answer read from the resumed turn. `review_slots` keeps `continued`
  and `fresh_why` on the slot and its record. `review_log.first_answer` reads a later turn of a session when the launch
  is a continued one.
- The switch: `web/shared/settings-schema.json` (and its generated module), `web/shared/task-groups.ts`,
  `applies.ts`, `types.ts`, `service/next.ts`, `web/src/settings.tsx`, `web/src/settings-index.ts`.

## Tests, at the interface

`test/test_review_continue.py`: the switch on by default (a repo with its own other settings, Review rounds among them,
still has it on; a repo or Everywhere set off turns it off); round 1 fresh; round 2 resumes the session named in the
last record, with the right command for each CLI and a prompt naming the launch id, the diff since the last commit and
its own findings; each fallback (no log, other kind, running terminal, switch off) starts fresh and says why; the
Final check stays fresh; a resumed log's last turn is the answer. `service/review-continue.test.ts`: the settings row.
