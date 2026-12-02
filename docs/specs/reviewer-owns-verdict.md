# The reviewer owns its verdict

Issues #4 (record the reviewer's own findings against the commit it reviewed) and #255 (the review command had to be
dug out of an old transcript). A smaller first build of the archived spec draft on `task/spec-review-records`
(`docs/specs/review-records.md`): no final check (#5), no merge gate, no record page.

## Why

Today the worker starts its own reviewer, reads its screen and records the round with `shepherdr-task reviewed --report
"<a line>"`. The round says what the worker says the reviewer said, on the commit the worker names (HEAD, or
`--commit`). So a round can be:
- **misquoted:** the reviewer listed a must-fix finding, the worker wrote "No findings";
- **stale:** the reviewer read commit A, the worker committed B and recorded the round on B;
- **lost:** after a context compaction the worker no longer has the reviewer's command or its words (#255).

## The design

shepherdr-task starts the reviewer and records its round from the reviewer's own session log. The worker runs one
command, the one its brief's closing line already names, before and after the review:

```
shepherdr-task reviewed <task> --folder <folder> [--context <file>] [--report "<a note of its own>"]
```

Each `reviewed` runs under the task list's lock (`open_store`), so two at once can't start two reviewers or record
one answer twice; what it runs there is short and bounded (`hc run --bg`, `hc get`, `hc kill`, one log read, 30 s
each at most).

| State | What `reviewed` does |
|---|---|
| A launch running: its reviewer before the end of its first turn, or ended | Reads it first (the rows below), whatever the working tree holds: the worker may already be editing its fix. |
| No launch running, uncommitted tracked changes | Refuses, as today: only a start needs a clean commit. |
| A record already on HEAD | Prints it; never starts again. A must-fix record its worker disputes with `--report "<why>"` gets a new round with those reasons. |
| Another live terminal named `<ref>-review` (one started by hand, an orphan) | Refuses: end it or wait for it. |
| No reviewer of this task running, a round left | **Starts** the reviewer on HEAD (below), returns at once with its name and the wait. No round is used yet. |
| Its reviewer still before the end of its first turn (turn 0: starting, a start screen, at work) | Says so: wait for it (`wait-for`). No round. Nothing is typed or answered. |
| Its reviewer's first turn ended | **Records** the round from its log (below) and saves it, then ends the reviewer (`hc kill`) only at rest: one at work on a later turn (someone talking to it) is left running, never interrupted. A kill that fails or times out loses nothing. Prints its words and verdict. |
| Its reviewer at rest past its first turn, its log without a finished answer | Says so and when to run `reviewed` again; after two minutes the launch is marked failed (no round used). Never a wait without end. |
| Its reviewer ended (error, killed, frozen, gone) without a finished first turn, or its log has no answer | No round. The launch is marked failed; the next `reviewed` starts it once more, with the Reviewer its brief named (kept on the task when the brief is written), never another CLI. |
| No base branch to diff against | Refused before any start: fetch it. A diff is always two commits, never the working files. |
| A research task with no commit of its own | Its artifact round, as before (`research_review.round_on`). |
| Out of rounds | As today: refused, ready takes the final commit unreviewed (#1557). |
| A clean merge of the base on a reviewed commit (`carried_over`) | As today: its review holds, no round used. |

### The launch

- The command is the brief's Reviewer line's own (`task_settings()`'s Reviewer `value["command"]`), turned into argv
  in the worker's environment exactly as the worker's shell expands it today (`sh -c 'set -f; eval "set -- $1"'`:
  its `${TMPDIR:+…}` and `$PATH`, its quotes, no globbing), because `hc run` starts a child in herdr-core's
  environment: `hc run --bg --json --name <ref>-review --cwd <worktree> --parent $HC_TERMINAL_ID --label
  shepherdr.task=<key> --label shepherdr.role=reviewer --label shepherdr.agent=<codex|claude> --label shepherdr.review=<launch id>
  -- <argv> <prompt>`. The prompt is one argv word, never shell text. It is the worker's child, so the chat shows it
  as today and `reviewers.reviewer_pass()` still watches it; that pass's notice for a reviewer with `shepherdr.review`
  says "run reviewed again", never "start it yourself" or the other CLI.
- A Codex worker runs `reviewed` escalated, as its other own commands (`launch.py` OWN); a start refused by its
  sandbox says so instead of "ask the person".
- Only the Reviewer line's CLI, never another after a failure. Nothing answers its start screens.
- The launch id is `rv-` and 12 random hex characters, on the prompt's first line.
- The prompt, written by shepherdr-task (#4: "shepherdr-task writes its prompt"): its first line `Review rv-… of "<title>"
  at commit <sha>.`; the brief as stored; the diff to read by sha (first round `git diff <merge-base>..<sha>`, a
  later round or final check only the task's own change since the last reviewed commit: `git diff <last
  reviewed>..<sha>`, or after a rebase or merge of the base `git diff <tree> <sha>`, the tree being the last reviewed
  change put onto the base sha stands on (`git merge-tree --merge-base`), naming the task's commits it covers; and
  every earlier round of this run, each with its commit, verdict, own recorded words and the worker's `--answer`
  answer given when the next round started, kept whole or refused when over 50,000 characters, never cut: #578); the Must fix line's words;
  the path of `reviewer.md`; the worker's `--context` file, marked as the worker's words (the socket checks it ran:
  #514); and the verdict contract: its findings are its last message, ending with a line `Verdict: must fix` or
  `Verdict: nothing to fix`, judged against the Must fix level (worded so the prompt itself never holds that line).
  It reads the commit by its sha (`git show <sha>:<path>`), never the working files its worker may be editing, and
  runs a check on `git archive <sha>` unpacked in its own temp folder.
- The prompt is kept in the task's temp folder (`review-<id>.md`). The launch row on the task, `t["review_launches"]`:
  `{id, sha, round, agent, name, address, at, command, prompt, state: running|recorded|failed, why}`. **#255:** the
  row keeps the exact command line; `shepherdr-task show` prints the newest launch (name, commit, state, command), and
  the closing line's `reviewed` command itself restarts the review after a compaction.

### The record

- Its log: while the reviewer lives, the log of exactly its process (`hc get` → `foreground.pid` →
  `sessions.session_of`), kept on the launch row once found; else `sessions.find_log()` keyed on the launch id (a
  whole word in its first message, from its launch on, in its worktree), so no earlier round's, worker's or other
  task's log can match. The log's first typed user message must name the launch id, or no record. Codex 0.172 logs
  an `# AGENTS.md instructions for …` user item before the prompt: skipped there and in `find_log` (it hid every
  Codex reviewer's log from it).
- Its words: the answer to the launch prompt only, its first turn, only on the log's own word that the turn ended.
  Codex: a `task_complete` with no `error`, its `last_agent_message`, else the assistant text before it; a
  `turn_aborted`, or an error, is no record. Claude: the assistant message whose `stop_reason` is `end_turn` with
  text (its blocks joined by message id); thinking only, an API error entry, a tool result or a meta entry is no
  record. A message typed to it before that is no record either.
- Its verdict: only the last non-empty line, `Verdict: must fix` → `must_fix`, `Verdict: nothing to fix` →
  `clear` (case, `*`, `` ` `` and spaces ignored); anything else → none (said, and the round still counts as today).
- Appended to `t["reviews"]`: `{round, result: "report", text: <its words; past 8000 characters its start and its end, where the verdict is>, head: <the
  launch's sha, never HEAD now>, launch, verdict, log, at, by: <reviewer address>, note: <the worker's --report, if
  any>}`. `result: "report"` keeps `rounds_used()`, `rounds_this_run()`, `carried_over()` and the card as they are.

### Ready

`review_records.refusal()` wraps `review_refusal()` with one more case, first: **a must-fix verdict on the head (or
on a commit that carries over to it, or Herdr's own restack of it: `moved_heads`) refuses ready**, whatever rounds are left: "your reviewer found what must be
fixed on `<sha>`: fix it and commit". With rounds left the fix needs a round as today; with rounds used, ready takes
the fix unreviewed (#1557). A must-fix record never carries over to a later commit in `reviewed`. A worker that
judges the finding wrong says why with `--report` on its next `reviewed` (a new round on the same commit, whose
reviewer reads it as the worker's words), or asks the person; only the person adds a round (`review-more`, whose
note says "run reviewed") or turns Review off (then no verdict holds ready, as Shepherdr's own check). A head with a launch still running or finished but not recorded: the
refusal says "run reviewed: it records your reviewer's findings". The card's Review shows Changes for a must-fix
record. The verdict is kept apart from the worker's note (`note`), never merged into it.

### Who it covers, and the switch

- Worktree tasks whose brief taught it: `t["review_records"] = True`, stamped when the brief or handoff is written,
  so a task already running keeps its old words and its `reviewed --report` (records the worker's line as today).
- For such a task `--report` is never the round: at a start it is a note for the reviewer, at a record the round's
  `note`. `--commit` is refused. The old `shepherdr-task review --pass` (a review by the person's Assistant) is refused
  unless one of that kind is pending.
- A task in the folder itself (no commit of its own) and a research task's artifact round (`reviewed --proof`) keep
  today's rule.
- `tasks.review_records` in the settings file (Everywhere → repo), default on; off gives today's behaviour for new
  briefs. `review_records.ENABLED` is the sync's switch for the whole patch.

### What it doesn't guard against

A worker that forges a log file on disk, or starts a second reviewer of its own. Nothing on one machine can.

## Safety (nothing that risks a ban)

The reviewer is started with the official CLI's documented start and the Reviewer line's flags, as the worker does
today; its local log is read (no provider contacted, docs/agents-and-terms.md "Transcript, context and token
estimates"); nothing is typed into it, no screen answered; it is ended with `hc kill` only once its turn is
recorded; never retried on another CLI.

## Tests

`test/test_flow.py`, a case of its own (the main path runs with the setting off, so it still equals main): the
reviewer started by `reviewed`; a reviewer blocked before its first turn (no round); a contradicted verdict (the
worker's `--report` "No findings" against the reviewer's must-fix: the record holds the reviewer's words and ready
refuses); a new head after review (the record stays on the reviewed commit, ready refuses the new one while a round
is left); a stale verdict (a launch on A collected after B was committed records on A). Unit tests in
`test/test_review_records.py` for the log reader (Codex and Claude, aborted, API error, a second turn, an earlier
matching log) and `reviewed` itself on a real git repo with hc faked, with one test for each review-round finding
below.

## What the review round changed

One Codex review round on the built change (Must fix: major and up); every finding was fixed, and the fixes weren't
reviewed again (one round). The verdict is read from the whole answer; a restack keeps a must-fix verdict; a
reviewer on a later turn is never ended and the round is saved before any kill; each log place is checked by its
launch id; an at-rest reviewer with an unfinished log fails in two minutes; no base, no start; the brief's Reviewer
for every start; hc calls bounded; research tasks keep their artifact round; Review off lifts the gate; `show`
prints the whole launch.

## Several reviewers (#730)

Since the 3.2.26 sync a task with two or more Reviewer lines was left to upstream's way (its worker started each by
hand and recorded the round once). Now Herdr starts and records those too, one slot per reviewer, and a round is
recorded only when every slot is judged: [last-mile.md](last-mile.md), "Slice 1 as built". One reviewer: this spec,
unchanged.

## After a compaction (#255)

Both briefs name one command that gives the reviewer's exact start command back: `shepherdr-task show <task>`, its
Settings line Reviewer (the legacy brief), and for a task this covers its launch line too; `reviewed` again
says where the reviewer is. Never rebuilt from a summary or a log.

## What the design round changed

One read-only Codex round on this design before building, and what it changed:
- Two `reviewed` at once could both start a reviewer: each now runs under the task list's lock, bounded.
- The tick's reviewer pass would have told the worker to start the reviewer itself, or on the other CLI: its notice
  for one Herdr started now says "run reviewed again".
- A turn could have been recorded half-written: a round is recorded only on the log's own word that the turn ended
  without an error (Codex `task_complete`, Claude `end_turn`), never on hc's turn count alone.
- The log could be missed or another run's: the log path is kept once found, and the fallback search needs the
  launch id and the worktree.
- `sh -c` with the prompt in the environment would have run the reviewer in herdr-core's environment: the command
  is now expanded to argv in the worker's, with `--cwd` and `--parent`.
- The reviewer could have read the fix being written while credited with the commit it was started on: it reads by
  sha, and a running launch is read before the dirty-tree check.
- The must-fix gate changed who decides: the verdict is kept apart from the worker's note, the worker disputes it
  with its reasons on a new round or asks the person, and the old `review --pass` can't finalize such a task.
- review-more and the handoff carry the new words; research tasks' artifact rounds keep their own path; the main
  flow path runs with the setting off, so it still equals main, and the default-on path has its own case.
