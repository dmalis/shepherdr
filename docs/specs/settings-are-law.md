# Switches are law: extra review rounds and task overrides (dmalis/shepherdr#617)

**The need.** The developer's settings decide how a task's work goes. Today the Assistant can add review rounds
whenever a task runs out (`review-more`, `answer --review-more`) and can change a task's Review, Review rounds, Final
check, Merge or Who decides when it adds or edits it (`--set`), or by writing a cap into a brief. Nobody is asked and
nothing records who allowed it.

The app calls the Assistant "Shepherdr" (docs/develop.md: the app never says Assistant), so the setting reads
"Shepherdr may add up to N more rounds" there; shepherdr-task's words to agents say the Assistant.

## 1. The setting: Shepherdr may add up to N more rounds

- `tasks.assistant_rounds` in the settings file, 0 to 3 (the row's choices), default 0. Everywhere's and each project's, as every other
  Review row: a project's explicit 0 wins over Everywhere's 3; Reset removes the project's key, so it follows
  Everywhere's again (VS Code's scoped settings and Reset). Settings › Tasks shows it under Review rounds while review
  is on.
- shepherdr-task reads the task's project's effective value when a round is asked for, so a raised value applies at once.

## 2. Who may change a task

**The developer** is a call with no herdr-core terminal: their own shell, or Shepherdr's app (its service runs
shepherdr-task with no terminal id). A command forwarded to another machine (`--on`) or run as a job (`--detach`) carries
no terminal id there, so cli.main refuses a guarded change from an agent's terminal before it goes (as urgent's and
Triage's person-only calls are).

**An agent** (the Assistant, a worker, any other terminal) asking for a guarded change gets it only through the
developer's **confirmation**: shepherdr-task keeps one exact request on the task and the task shows a card in its thread
(section 4). Agent-supplied quotes, brief prose and role labels confer nothing.

**Triage's own rules** (its fix tasks' `merge=ask` at add and when it blocks a fix; its scoring schedule's
`review=off`) are attributed to that rule, and no agent's `--set` can claim them.

## 3. Extra rounds (`review-more`, `answer --review-more`), under the task list's lock

- **The developer** adds a round as before. No allowance is used. Shown "added by you".
- **The Assistant** adds one on its own only when all hold, else it is refused and nothing changes:
  - the task's ordinary rounds are used;
  - the task's effective Who decides is the Assistant (a decision the person owns is theirs: refused);
  - a review decision blocks the task: its open review wait (review_decide.wait: opened once the final checks are
    used, or a final check gave no verdict), or, with none open, ready's own review check refuses its recorded head
    (review_records.refusal, e.g. a disputed must-fix with Final check off), in which case that wait is opened now. A
    normal last-fix hand-in (ready takes it) is no decision, nor is a final check still due (Final check on, a check
    left: its worker runs it first), nor a wait that isn't that review decision (a worker's ordinary question). Checked again for a wait
    already open: a commit newer than the last review record (its worktree's HEAD now, not only what ready saved), with Final check on and a check left, is a final
    check due (overrides.final_due);
  - the project's allowance has room: the Assistant added fewer than N rounds to this task.
  Each is kept as a grant `{"by": "assistant", "n": k, "of": N, "for": <the wait id>}` and shown "added by the
  Assistant (k of N)".
- **One grant per decision.** A grant for that wait id already on the task refuses a retry or a racing second
  command (the lock serialises them).
- **At the limit** (N used, N 0, or the decision is the person's): refused; the wait stays open and answerable; the
  same decision is handed up to the developer at once (hand_up.mark on the open wait) with the Assistant's
  recommendation first in its words ("The Assistant recommends: add a review round: <its words>") and the findings.
  The refusal saves only the hand-up. `answer --review-more`'s words are that recommendation. A hand-up of that wait the
  developer took back before (a choice that went to the chat) is raised again as a new question; when nothing could
  be handed up (the wait closed), the refusal says so and saves nothing. A wait answered already, whose review still
  holds ready (ready's own check, read on a copy), can take no card answer: the decision gets a fresh review wait, and
  that one goes up. Any wait it would use, open or answered, whose review no longer holds ready (a follow-up taken,
  Final check turned off) is closed as settled: no card, no round.
- **The card acts, bound to its wait.** The hand-up keeps which choices Herdr can do itself (`acts`: Add a review
  round → `review_more`, Turn Final check off for it → `final_check_off`). Tapping one runs, through the service as the
  developer, `shepherdr-task answer <task> --wait <its wait> --review-more "<the choice>"` (or `--final-check off`) for the
  task the card is on, on another machine's task too (an `answer --on` from no agent's terminal is the developer's),
  and the card settles only once that succeeded. Move it to a follow-up needs an issue: it opens Shepherdr's
  chat about the task, as today. With Who decides the person, review_decide.wait marks its hand-up the same way.
- In `answer`, the decision (the grant, or the cap's hand-up) is made before the wait is marked answered, under the
  same lock; a successful answer then goes down the existing staged path, answer first.

Ordinary last-fix hand-in, the final-check verdict holds, the follow-up and merge holds stay as they are.

## 4. Task overrides: Review, Review rounds, Final check, Merge, Who decides

Any change to a task's own value of one (by any alias, `SET_KEYS`), including clearing it back to Settings' and
writing the value it has now (a pin), through `add --set`, `edit --set`, `answer --final-check`, `schedule add/edit
--set`:

- from the developer: applied, kept as `overrides[<field>] = {"by": "person", "how": "direct"}`;
- from an agent, on `edit`: nothing in the edit is applied (a mixed edit is refused whole: no move, no brief change,
  no news). Herdr keeps the request `{"id", "field", "value", "by": "the Assistant"|"its worker", "words"?: what
  the agent says the person asked, "at"}` (one per field, a newer one replaces it) and the task's card asks the
  developer: "Change Merge to Ask me first?" with Change it / Keep it. Change it runs `shepherdr-task
  override <task> --request <id> --yes` through the service as the developer and applies exactly that value, kept as
  `{"by": "person", "how": "confirmed", "asked_by", "request", "asked_at"}`; Keep removes the request. A Merge request
  confirmed once the task said ready (its merge already decided, `auto_merge`) is dropped and refused, not shown as
  applied; A running task's worker is told
  (settings_note), behind its open wait;
- one ask for a setting change (#1073): the developer's own yes in chat, to their Assistant or in the task's own chat,
  since the request was made, applies it too: its Assistant runs `override <task> --request <id> --chat-yes <message
  id>` (no id: their messages since the request, listed), checked by chat_yes.check as a Ready's Accept is, their
  words kept as the record's `chat`. While a request is open, an Assistant's hand-up of the task's wait or its own
  `alert --ask` card that names the same setting (overrides.ABOUT) is refused, pointing at the request's card; a
  request made while such a hand-up is open names it to take back. Every refusal names that one path
  (overrides.the_one_path);
- from an agent, on `add`: the task is added without them, each kept as a request as on `edit`; on `schedule --set`:
  refused whole, nothing changed;
- `answer --final-check` from the Assistant: refused; the developer turns it off on the hand-up's card.

The allowance grants only extra rounds: it allows no other override.

**Brief prose is no authority.** A cap in a brief no longer sets Review rounds (brief_rounds). A task that got its
rounds that way keeps them, shown "its brief's words, before settings decided". An override set before this change
is shown "set for this task before Shepherdr asked you". The Settings block's head says that for these five settings
its lines win over the brief's words.

**Who decides takes effect at once.** A Who decides the developer set or Reset for the task (directly or confirmed)
becomes its kept value (`brief_decides`, what its brief said kept as `was`): routing at its next decision, the
Settings block, `show` and its card read that one value, without a new brief. A task started before Who decides
was kept gets it too, its brief's value kept as unknown. A Ready task's worker asking its
Assistant as its brief told it still takes it back to work (who_decides.ask_from_ready reads `was` too).

**Schedules.** A guarded `--set` on a schedule needs the developer, kept as the schedule's `set_by`; each run carries
it as `{"by": "schedule", "title", "then"}`. A schedule's guarded value set before this change still applies, shown
as set before Shepherdr asked; Triage's scoring schedule's as its rule.

## 5. What shows, and where words stay

- `--on` and `--detach` from an agent's terminal: a guarded option by any prefix argparse takes there (`--se`,
  `--review-m`, `--fin=off`) is refused before it leaves.
- Settings block and `show`: Review rounds "at most 4 (1 added by the Assistant (1 of 2); 1 added by you)"; a
  guarded line set for the task says by whom ("set for this task by you, confirmed on its card"). The agent's quoted
  words, with the request, the exact change the developer said yes to and when, and their own words in an `answer
  --final-check`, stay only in the private `show` text (and rounds added
  before Shepherdr kept who added them say so, never "by the Assistant"), never on the confirmation card, in a brief's block, a pull request or
  the snapshot's shared facts.
- The Assistant's settings note: the allowance, that it supersedes "add a round only when asked" for those rounds,
  and that any other override goes through the developer's confirmation.
- What applies here (web/shared/applies.ts): the same attributions; Built in lists the fixed rules: one grant per
  decision, the confirmation, Triage's rules.
- Nothing expires on its own: a request stays until the developer answers it or the task is done.

## Tests

- shepherdr-task: zero allowance refused and handed up; the last allowed addition; a retry spends one grant; the person's
  decision refused for the Assistant; confirmation from a request the Assistant or the worker made; a forged request
  id; brief prose sets no rounds; a mixed edit refused before anything moves; resets and pins guarded; schedules;
  `--on` refused from an agent.
- service: the setting's inheritance, explicit zero and Reset; the card's acts and the confirmation action.
