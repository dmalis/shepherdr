# Typed asks and answers (Stalls 2d)

Step 2(d) of "Work never stalls unseen" (#438, [never-stalls.md](never-stalls.md), "What we build now"). A fix that
needs no engine: classic gains a typed ask and a typed answer, and everything that works today keeps working.

**The person's rule:** "Cross-agent communication must always be deterministic, with a command or typed news. Prose
can be misinterpreted, which is not optimal for autonomy."

## The incident

A task waited hours on a reply after the Assistant answered its wait news with no-reply (finding 7ba1845af7):

1. A worker ended its message with prose: "If it fails again… I'll tell you".
2. Shepherdr inferred a reply wait from its quiet agent (`agents.task_status`: idle, no ready) and sent
   `<shepherdr-news event="waiting" needs="reply" wait="…">`.
3. The Assistant read the prose as no question and answered `<hc no-reply/>`.
4. Nothing closed the wait. At its deadline (Ask me after) it was handed up: the task showed under Needs you, and its
   green pull request didn't merge for hours, since only the worker's `ready` merges a changed head.

Both sides guessed from prose: Shepherdr that the worker asked, the Assistant that nothing was asked.

## What is typed today, and what is inferred

- **Typed:** shepherdr-news events (`ready`, `waiting`, `needs-you`, `failed`, `stalled`, `working-again`, `done`,
  `told`, `feedback`), `<shepherdr-github>` news, `<shepherdr-assistant>` (tell-assistant), and the worker's `status`,
  `ready`, `alert`, `reviewed`, `wait-for`.
- **Inferred from prose or screens:** whether a worker is asking (its idle terminal and its last words), whether the
  Assistant's answer settled it (only the worker taking a new turn closes the wait), whether a reviewer is done.

## The design

### 1. The typed ask: `shepherdr-task ask`

```
shepherdr-task ask <task> "<question>" --choice "<an answer>" [--folder <f>]
```

`--choice` is optional and repeatable (up to four). Run by the task's worker. Under the task list's lock (a bounded
wait, as `status`'s: a busy list fails loudly, nothing half-written), in one save:

- **The ask.** `task["ask"] = {"id": <16 hex>, "q": <one line, at most 300>, "choices": [...], "at": <ms>}`. A newer
  ask replaces an open one (its `outcome` is `replaced`).
- **Its wait, opened at once.** The task's wait record (`task["wait"]`, wait_record.py) gets a reply wait whose id
  *is* the ask's id, `typed: true`, mark `ask:<id>`, its words the question, first now and its deadline from Ask me
  after, exactly as an inferred wait's. The open wait it replaces is kept as `prev`, and its queued news goes unsaid
  (news.holds() drops a line whose wait is no longer the open one).
- **Its output** names the wait id and says to end the turn: the answer comes as typed news.
- **Refusals,** exit 1 with the reason: an empty or too long question, a task that isn't running, a terminal labelled
  for another task, a reviewer, a helper or an Assistant (`shepherdr.role`), and `--on` (another machine can't see who
  calls: `ask` and `answer` run where the task is). `ask` joins the worker's own commands that run without asking
  (launch.py `OWN`).

The worker then ends its turn. While the ask is open and nobody wrote to its agent since, the task reads as waiting
on a reply even if a background job of its own runs or its turn goes on (output.typed_waits()): its Assistant hears
the ask, and no "its earlier question cleared" goes out while it is open. news_pass sends the Assistant the usual
`waiting` line, with the whole question (not the task row's short preview), one new attribute, `ask="typed"`, the
choices, and how to answer it. A typed ask is told even on news_pass's first look at the list, which otherwise tells
nothing old:

```
<shepherdr-news task="HAT-5" event="waiting" needs="reply" wait="3f9c2a7d1b0e4c56" ask="typed">"Sticker book" is waiting: Rename the flag or keep it? · Choices: Rename / Keep · Answer with shepherdr-task answer HAT-5 --wait 3f9c2a7d1b0e4c56 "‹the answer›", or --settled</shepherdr-news>
```

**A new wait id is news even between passes.** news_pass keeps the wait id it last told in its seen record, so an ask
that replaces an announced wait between two ticks is told again under its own id.

**When a typed wait closes** (wait_record.track, holds_typed):

- **It outlives its worker's own work.** A background job's notice waking it, Herdr's own news lines, a moment of work:
  the wait stays open under its id.
- **It ends** with its `ready`, a newer ask, the task leaving Working, or **someone writing to its agent after the
  ask** (`agents.written_since`: the person, or an Assistant that still answers in plain chat). Herdr's own
  `<shepherdr-news>`/`<shepherdr-github>` lines, its plain notices (the exact lines its marked builders made: heads_up.words,
  stack.words, reviewers.message, reviewer_start.message and moved_on, agent_menu.note, each `@ask_closed.notice`, each line
  ending with Herdr's `<shepherdr-notice h="…"/>` tag that hashes its words, carried with it through every delivery and the
  held queue, which the chat hides; one held unmarked at the upgrade is marked once by its first words; alone or in hc
  send's `<hc from="…">` wrapper; a reply
  that starts with a notice's own words still counts; dmalis/shepherdr#639) and job notices don't count. That last rule keeps old prose working: a plain
  answer closes a typed wait the way it closes an inferred one today, also when its worker read it and rests again
  before the next pass (what it waits on then is a new, inferred wait, and the ask's queued line goes unsaid).
- **A close before its answer is never silent** (dmalis/shepherdr#639, ask_closed.py): someone writing to its agent,
  or a newer ask, leaves a notice on the task (`ask_closed`). Each news pass that writes its list, its task archived or not, puts its Assistant's
  `<shepherdr-news event="ask-closed">` line in the outbox if it isn't there (the question, even when it was told
  before; one per question, whatever urgent's mark does to its tag), and the notice stays on the task until the news
  state records that hc delivered that line to an Assistant with its agent in front (a send news_send only held is no
  delivery): a lost or expired outbox line, a failed save or an Assistant that exited (its line waits, never in
  the six-hour held queue) only mean it is told again. Its worker gets one such line at its next rest (held news), or,
  for a newer ask, hears it from that `ask` at once. An answer, `--settled`, the task ending, or the person's Stop
  (which pauses the ask, below) say nothing more.
- **It pauses** on a prompt of its agent's own (the person's) or the person's Stop, and comes back under the same id,
  first time and deadline. So it does after another wait in between (failing checks): the ask keeps its first time
  and deadline for that, as soon as its worker works on (an answered prompt, a fixed check), so it can be answered
  while the worker runs. Someone who wrote since the ask ends it instead. A paused ask ends with the task's Working
  (ready, done), so it never comes back later.
- **Another wait never hides it** (feedback 5e26511521, dmalis/shepherdr#568). A wait that takes the record while the
  ask is open (a conflict, failing checks, a crash) only hides it (`ask.hidden`): the ask stays open, its Assistant is
  told the question again beside that wait's line (news.ask_line: "Still open, while it also waits on: …"), a queued
  ask line holds while the ask is open and only a newer line of the same ask replaces it, and `shepherdr-task answer
  --wait <the ask's id>` answers it there, leaving the other wait as it is. Words written to its agent while it was
  hidden were about that wait (the Assistant's "Your PR conflicts with main"): they never end it, and it comes back
  under its id once that wait is over (`ask.since`: only words after that end it, as above). An ask still untold
  20 s after it was asked (news.ASK_TELL_MS), whatever its task shows, is told on its own. Its queued line keeps while
  it is open (never too old, a line queued before marks known by its `ask="typed"` wait id: news.ask_of), and goes out
  only from a pass that read its task. It is told only while its task runs and the person didn't stop it (their Stop
  pauses it, as above; `answer` refuses it then). A crash or a usage limit keeps it told and answerable: the answer is
  kept for the agent the person starts next (held under `task:<key>`, never sent to the stopped one), the crash's wait
  left as it is. A hidden ask ends when its task leaves Working (ready's finalize, a withdrawn fix, the tick:
  wait_record.leave_working), even with the other wait still open. A record from before this (another wait under a
  different id, no `ask.hidden`) counts as hidden from that wait's start (wait_record.adopt).
- `settle_back()` never returns a task to Ready while its ask is open.

An inferred wait still closes the moment its worker takes a new turn, as today.

### 2. The typed answer: `shepherdr-task answer`

```
shepherdr-task answer <task> --wait <id> "<the answer>"
shepherdr-task answer <task> --wait <id> --settled
```

Run by the Assistant, for a reply wait, typed or inferred. Under the task list's lock, in one save:

- **Bound to the exact wait.** `--wait` must name the task's open wait, of kind `reply`. A wait that is over, was
  replaced or is of another kind is refused (exit 1), and nothing is sent: "That wait is over or was replaced:
  nothing sent. `shepherdr-task show <task>` says what it waits on now." Attention waits keep `shepherdr-task fix`; a Stopped
  task keeps its restart. The words and `--settled` are exclusive (exactly one). A task that isn't running or that the
  person stopped is refused, so an answer never wakes what the person stopped. Any task's own agent (a worker, a
  reviewer, a helper) is refused; the Assistant answers, or the person from a terminal of their own. A terminal
  herdr-core can't look up is refused, never taken for the person's (`ask` too). The wait id is
  the capability: 64 random bits, told in that task's news to its space's Assistant (and to Everything's, which
  forwards it; `show --json` shows it to whoever may read the task list). Any of the person's Assistants may answer:
  each answers for the person. A check of the Assistant's space by label is left out on purpose: spaces are labelled
  in two ways (`shepherdr.space`, `shepherdr.coordinator.space`), and a false refusal would block the one Assistant that
  should answer.
- **The record decides, not this instant's screen.** An answer is checked against the wait record, which news_pass
  brings up to date every tick. A wait that ended since the last pass (its worker read a plain reply, or took a new
  turn) is still accepted in that gap: its words reach a worker that asked them a moment before, as a plain
  `hc send` would today, and the next pass closes the wait. Reading the agent's screen and log inside `answer` would
  be a second classifier to keep in step.
- **One accepted answer per wait,** its own marker: `wait.answer = {at, how: answered | settled}`. A second answer is
  refused as answered already, so a rerun never sends twice. It is not `up.settled`: a person's choice on a hand-up
  card can take the hand-up back first, and the Assistant's answer after it is still accepted. A landing answer
  (`--land`) again is judged by the choice saved on that wait (#883's follow-up, `landing.answered_again`): the same
  choice is a success that sends and decides nothing again (the card's Retry), another is refused naming the one saved
  (a stale card), never a success.
- **It settles the wait, quiet.** A hand-up standing on the wait is left as it is: its card is the person's until they
  choose on it or `alert --settled` settles it, for every task it holds (settling one task of a card over several
  would hide its siblings' card, Codex round 3). `alert --settled` takes it back on every task that holds it, also a
  wait its own prompt paused, never on a list a caller read off Needs you (which shows a task with its own prompt under
  that prompt). A question's id is its lead's wait id (`up.lead`, on every task's record). The take-back works in the
  lock of the question's home list: the task that keeps it taken back (`task.taken_back`, a list of question ids), else
  the task whose own wait is its lead, found on every task list. There it first keeps the question taken back on that
  task and saves it, before any task is taken back; that mark is never removed. `alert --task` adds a task in the
  same lock and is refused as busy when the question is marked taken back, when its lead's wait is answered or is no
  longer the lead (it moved on), or when no home is found, so nothing is ever added to a question taken back, whatever
  its lead's wait is by then (#883's follow-up, Codex's checks of #907 and of this change). A lead whose own save
  failed still takes its question back, by its wait's id or without `--wait`; a task named that no question holds (no
  hand-up on its own record, none holding its wait, no mark) is left alone. A take-back asked again finishes the tasks
  still open and says each question with the tasks it took back (`{"settled": [...], "questions": {lead: [...]}}`).
  There it reads who holds the question:
  every task whose own record names its lead, unsettled, on every task list (a list kept elsewhere can miss one: a busy
  retry, a save that failed, a record from before), and every task its lead's record lists (`up.tasks`,
  `{ref: folder}`: a hand-up's write in progress is waited for, never missed). Each is taken back in its own list's
  lock, the other lists first, then the named task's wait, the lead's last: a busy list stops it before those two, so
  its card keeps the saved pick and Retry, and nothing is read again after the lead, so a list busy or handed up anew
  afterwards never turns a success into a failure. So after a hand-up the Assistant settles the card first, then answers
  with the person's words. Else the record gets a settled hand-up, `up = {at, what, lead: <its id>, settled: at, by: "answer"}`:
  the state `alert --settled` leaves today, which the service reads as Shepherdr's, quiet, with no deadline
  (web/shared/attention.ts). The wait stays open, quiet, until the answer (or anyone's words after it) reached its
  agent and it moved on, so a background turn before delivery never reads as a new question; a waiting line still
  queued for it goes unsaid (news.holds()). An answer that landed and was worked through before the next pass ends the
  wait on that pass, and what the worker waits on next is a new wait.
- **What counts as someone writing** (agents.someone_wrote(), line by line, since a held batch joins several): Herdr's
  own `<shepherdr-news>`, `<shepherdr-github>` and `<shepherdr-setting>` lines are no one writing; a `<shepherdr-answer>` counts only
  for the ask it names; anything else left is someone writing.
- **The words as given, on one line,** with `<` and `>` shown as `‹›`, as every news line shows them: the chat hides a
  tag whole.
- **A typed ask's outcome.** `ask.outcome = {how: "answered" | "settled", at}`.
- **The worker gets it as typed news**, never by reading a chat screen:
  `<shepherdr-answer task="HAT-5" wait="3f9c2a7d1b0e4c56">Rename it.</shepherdr-answer>`. With `--settled`, a typed ask's
  worker hears `<shepherdr-answer … settled="1">` "Your Assistant settled this without an answer: carry on as you judge
  best, or ask again"; an inferred wait's worker hears nothing (it asked nothing).
- **Delivery is classic's hold, keyed to the task.** The line is handed to the hold file inside the lock (R1), keyed to
  the task (`hold(…, task=<key>)`), then delivered at once to that worker only (`held_pass(only=…)`). The hold sends
  through herdr-core's own send only with the agent in front of its terminal (never a shell), never onto a question
  or permission card (its status, or the card Herdr's chat hook holds while its status misses it: `asking()`, now
  checked by every news send too) or while someone types to it; it keeps the line for the task's next agent when this one ends
  (`take_kept`), so nothing is lost and nothing restarts. The recipient is the task's latest worker agent, never its
  reviewer or a helper. The output says sent, held or kept.

**Why a new command, not `reply --wait`.** `reply` is the person's voice (never-stalls.md, "What must not change":
"no system message goes through it"), and it starts an agent when none is left. An answer never restarts anything,
and it says it is the Assistant's.

### 3. The Assistant's no-reply

**Chosen: the Assistant always answers a reply wait with `shepherdr-task answer`** (`--settled` when nothing is needed);
a no-reply alone closes nothing.

- **Why not "a no-reply closes the wait".** A no-reply answers a whole message, often several news lines of several
  tasks at once, and Shepherdr can only find it by reading the Assistant's log (news_read()). Which wait it settles
  would again be a guess from prose, the very thing the rule forbids.
- **What an Assistant that still only no-replies gets:** today's behaviour, unchanged. The wait stays open and goes
  to the person at its deadline, so nothing is lost.
- **How every Assistant learns it, running ones too:** the `waiting` line itself says how to answer it, by its id (the
  hint above). A new row in the settings note, "Answering a task's wait", says it in full at the next start; it never
  sends a message of its own (asking.py's rule), and templates/assistant.md gains the same line.

### 4. Inferred waits stay, as the fallback

- **Unchanged:** an agent that still asks in prose is seen as today (`task_status`, `last_question`, `last_words`),
  owned by Shepherdr (quiet) until its deadline, and its Assistant gets the same `waiting` line. `answer` now settles
  it deterministically.
- **A statement is never the person's by its deadline** (Stalls 4b, never-stalls.md step 4): words that ask nothing
  ("Already fixed, to close: #287 …") record no action only the person can take. The wait is still kept and told,
  and the nudge below still reads it, but it stays Shepherdr's, quiet, until its Assistant answers, settles or hands
  it up (needs-you.md, "When a wait is the person's"). A question in prose keeps its deadline, and so do words that
  ask someone for something without a "?" ("Waiting for your go on the merge").
- **A green pull request never waits on an inferred reply wait unheard.** The incident's shape: a running task with an
  open pull request whose checks all passed (`checks_state` "passed", read fresh this tick, no problem), at a commit
  its worker hasn't said ready on, its worktree clean there, its worker resting, its only wait an inferred reply wait
  (no typed ask), and its last words ask nothing (no "?"). Its worker is told at once, as typed GitHub news
  (ready_again.green_nudge, beside ready_again's own nudge, which keeps the task back from Ready by itself):
  "Every check passed at your commit <commit>, but the task is still Working and merges only after you run your ready
  command again. If your work is done, run it now with your summary. If you need an answer first, ask it with your
  shepherdr-task ask command and end your turn. If you are still on it, carry on."
  - **Once per commit** (`pr.green_told`), so prose answered with prose can't loop.
  - **A pull request its worker opened itself** before ready (`pr_seen`, #1176) gets the same nudge: read only while its
    worker rests on an inferred reply wait, at most once a minute, and no checks yet is never green. Ready still adopts
    it as the task's own (review round).
  - **Never merged on a guess.** Merging still needs the worker's `ready` (never-stalls.md, "What must not change":
    "A changed head still needs the worker's ready"); the nudge only turns prose into one typed command.
  - **After the nudge, an inferred wait at the same commit is not made quiet.** Codex round 1 asked to keep it quiet
    and non-gating. We don't: a quiet wait nobody acts on is the stall this whole spec exists to end, unseen. It
    stays Shepherdr's until its deadline, then the person's, as today, and its Assistant can settle it with
    `answer`. Codex round 2 agreed. Stalls 4b narrowed it on live data: a wait whose words ask nothing (the nudge's
    own shape: its last words ask nothing) stays Shepherdr's past its deadline, as above, since the person can't act
    on it; its Assistant still hears it and hands it up when it needs them.
  - **Its facts.** A clean worktree is one `git status` read without error (a failed read is not clean); untracked
    files don't count, as for ready_again's own nudge (build output is common). It reads the wait record of the last
    pass, so a wait that opened this pass is nudged on the next pull-request read: a delay, never a wrong nudge,
    since its worker must still be resting now and no background job of its own may run (`own_work`, kept by news_pass
    from the current view). ready_again's own nudge never fires while an ask is open.
  - **A prose question ("?") keeps today's path:** the Assistant answers it, now with `answer`.

### Templates, the brief and the settings note

- **The brief's closing line** (launch.closing_line, our own text): ask the Assistant with `shepherdr-task ask`, then end
  the turn; the answer comes as `<shepherdr-answer>`; a decision only the person can make keeps the question tool. The
  prompt lint (test/test_prompts.py, L7) parses the command as written.
- **worker.md:** the two lines that said to ask in the chat now name `shepherdr-task ask`.
- **reviewer.md:** a reviewer runs read-only and can't write the task list, so a question it can't settle goes in its
  findings under "Questions:", and its worker asks it with `shepherdr-task ask`. Added after the built-in text, as the
  fork's other reviewer lines.
- **assistant.md** and the settings-note row: answer a `needs="reply"` waiting line with `shepherdr-task answer`.
- These are additions to texts the fork already edits (#206, #223); never-stalls.md's "templates untouched" (L7) is
  the engine's rule, under next.

### What must not change, checked

- **Old prose keeps working.** No inferred wait changes until `answer` names it; a no-reply behaves as today; a plain
  answer to a typed ask closes it as a plain answer closes a wait today; an older Assistant reads the new attribute
  and hint as words.
- **No new news events or queues.** `waiting` gains one optional attribute and a hint; `<shepherdr-answer>` goes through
  the existing held and kept queues, with their owners and retention.
- **The wait record keeps its fields;** `typed`, `answer` and the settled `up` are additive, read by the existing
  parser (service/wait-record.ts keeps a settled hand-up today, and ignores the rest).
- **The flow check** (test/test_flow.py) still equals main on its path, except the brief's allow-list and closing line
  and the Assistant's settings note (DIFFERENCES). It gains:
  - **a typed ask and answer:** `ask`, the Assistant's `waiting … ask="typed"` news, `answer`, the worker's
    `<shepherdr-answer>`, the wait quiet with no deadline, and a later round sending nothing again. The wait's id is
    checked raw end to end: the command's output, the stored ask and wait, the news line and the answer;
  - **the stale-wait incident,** on main and on the branch: an inferred reply wait with Ask me after "now". On main,
    a no-reply leaves it the person's; on the branch, `answer --settled` by its id leaves it Shepherdr's, quiet, and
    the worker is told nothing.

### The rules, site by site

- **R1 (handoff):** an answer is in the hold file before `answer` returns, keyed to the task, and kept for a later
  agent when none runs. The wait settles in the same save that records the answer. Hold file and task list are two
  saves: the hold is written first, inside the list's lock, so a crash between them leaves a held answer for a wait
  still open, never a settled wait with no answer. The Assistant's rerun then finds the same line held and holds it
  once. Two narrower gaps stay the hold's own, as for every held line today: a crash right after a send, before the
  hold file is rewritten, sends it again (the worker reads the same answer twice), and a kept line handed to a new
  agent's brief (take_kept) is gone if that start fails. Delivery with receipts is never-stalls L2's, built with the
  engine; this PR adds no second delivery path.
- **R2 (idempotent):** one accepted answer per wait (`wait.answer`); a rerun is refused and sends nothing.
- **R3, R4:** an inferred wait nobody answers keeps its deadline (today's owner and outcome).
- **R5 (guard where authorized):** the wait id, its kind and the caller's role are checked under the list lock that
  writes it.
- **R6:** `ask` and `answer` each commit in one save of the task list.
- **R7:** unchanged: a wait in a space with no Assistant is the person's at once (attention.ts), answered or not.
- **Nothing that risks a ban:** answers go through herdr-core's own send, by the existing hold's rules; no keys, no
  prompts answered, no agent settings touched (docs/agents-and-terms.md, "Typed asks and answers").

## The other prose paths, mapped

Built here: items 1 to 4. Each other path between the Assistant, workers and reviewers, with what would make it typed:

| Path | Today | What would make it typed |
|---|---|---|
| The reviewer's findings (finding 77006d980e) | On the reviewer's screen; the worker scrapes it with `hc read --lines 400` | `shepherdr-task review-report <file>` written by the reviewer's last turn to a file its sandbox may write, read by `reviewed --report-file` (never-stalls PR 14) |
| A reviewer's questions | "Questions:" in its findings (this PR), prose on its screen; its worker asks them typed | The typed report above, with a questions field |
| A reviewer is done | `wait-for` returns on its idle screen; "done" is read from the screen | The report file's presence, by reviewer instance |
| A worker is done | `ready` (typed) | Already typed; a quiet worker without ready is inferred (this PR's fallback and nudge) |
| The Assistant answers a wait | `answer --wait` (this PR) | Typed |
| The Assistant guides a worker unasked | `hc send <t> "<guidance>"`, prose with no binding | Unbound guidance stays prose (an Assistant may still talk); a plain message closes a typed wait as before |
| The Assistant tells a worker to run ready | `hc send`, prose | `shepherdr-task fix`-style typed news; ready_again and the green nudge cover the pull-request cases |
| `shepherdr-task fix` and `review-more` | Typed commands, their instructions to the worker prose | A typed `<shepherdr-fix>` line naming the problem and head |
| A worker asks the person | The question tool (a card), typed | Unchanged |
| The person's message to a worker | `reply`, the person's voice | Unchanged: the person's prose is the person's |
| `tell-assistant` | Typed envelope `<shepherdr-assistant from=…>` with reply routing, its body prose | Intent fields where the recipient must act (L7 item 12) |
| Reviewer notices (blank, frozen, error) | `send_or_hold` prose to the worker | Typed cause and instance (never-stalls L2) |
| Stalled news handled by the Assistant | `hc send` a nudge | `answer` cannot apply (no wait); a typed `nudge` later, if data shows the need |
| A worker's question in plain text | Inferred reply wait (kept as the fallback) | `shepherdr-task ask` |

## Codex rounds

Read-only design rounds (`codex exec --sandbox read-only`, gpt-6.2-sol, high effort), each against the spec and, from
round 2, the code on this branch. What each found and what was done is also in the pull request.

- **Round 1** (the design only): 9 major and up, 1 minor. All taken: the wait opens inside `ask`'s save, the answer
  marker, the hold keyed to the task, the settings row and line hint, the green nudge, the flow cases, the prose map.
- **Round 2:** 2 blockers, 6 majors, 2 minors. Taken: `asking()` before every news send, caller and state checks,
  `--on` refused, a plain reply closing an ask between passes, the ask's id and deadline kept across Stop and another
  wait, an answered wait quiet until its answer lands, the full question, a typed ask told on a first look and
  through background work, a git status that failed not counted as clean.
- **Round 3:** 1 blocker, 8 majors, 3 minors. Taken: `someone_wrote()` line by line (settings lines aren't writing, an
  answer in a batch is), a paused ask ending with Working, an answer that landed between passes ending its wait, the
  next wait not taking the ask's words, a hand-up's card left to `alert --settled`, an unknown terminal refused, the
  green nudge skipping a worker's own background work, the flow taking the id from the delivered news.
- **Round 4:** 1 blocker, 7 majors. Taken: `ask` and `answer` refused before any `--on` or `--detach` (a job or another
  machine carries no caller), the caller's labels from one look-up, `ask` only from its own task's terminal, a held
  answer kept while the person has the task stopped (`asks.held_back()`), Claude Code's `<pasted_content>` wrapper no
  one writing, a paused ask ending when the task leaves Working under another wait, a closed ask's words never the
  next wait's row or news, a typed ask told after an older shepherdr-task's news (no wait ids). Not converged: the two
  left are under "Kept as they are".
- **Review round** (1 of 1, Codex): 5 majors, all fixed: the green nudge on a pull request its worker opened
  (`pr_seen`), an answered wait never reopening for the same words, the next wait taking its worker's latest words
  after an ask's answer, a paused ask back while its worker works on, `own_work` read before a typed ask's override.

**Kept as they are, with why** (Codex re-raised several; these stay today's classic behaviour, which this PR doesn't
make worse):

- **The send itself** (round 3's blocker): `hc send` is herdr-core's own documented send, checked just before (front,
  typing, blocked, the hook's card) and refused by herdr-core for a blocked terminal. Every news line, GitHub news to
  workers and ready_again's nudge go the same way today. A send that checks inside herdr-core belongs there, not here.
- **The hold's crash windows and its lock** (R1 above): a line drained before `answer`'s save, or sent again after
  a crash, reaches the worker twice at most; the hold lock is the one every held line takes.
- **A line held for a worker the person then stops** is delivered as every held line is; `answer` itself refuses a
  stopped task.
- **The app while its worker works on.** core/tasks.js shows a worker that asked and still runs its own background
  job as Working, which it is (`own_work` is read before a typed ask's needs, review round); the Assistant hears the
  ask from news_pass, and the wait shows in the app when the worker rests.
- **Any of the person's Assistants may answer** (above).
- **An answer to an inferred wait has no receipt** (round 4): the worker asked nothing typed, so a turn of its own
  before the answer lands ends the wait as any turn does today, and the answer still reaches it. Asking typed is the
  way to an answer bound end to end.
- **A nudge on the last pass's background-work read** (round 4): a job started between passes may get the green
  nudge, a one-line typed news line; nothing is interrupted.
