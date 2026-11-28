# Work never stalls unseen: the engine

**The aim, in the person's words: autonomous operation until Shepherdr needs THEM.** Then they get an alert, come to
the workstation and get things going by answering. Every row below is tested against it: does work go on by itself,
and when it can't, does the alert reach the person wherever they are and open the one thing to answer?

**The scope, the person's decision:** "We've outgrown the original Shepherdr idea, so don't be constrained by the
author's vision of what Shepherdr is. Rebuild the engine." The engine is how work, waits, messages and checkpoints
flow. It is rebuilt here, on these conditions:

- It is built beside today's engine, behind one switch.
- It migrates layer by layer, and each layer has its own switch.
- Going back is a flip ([fork/REVERT.md](../REVERT.md)).
- The provider rules, herdr-core's independence and the untouched live Shepherdr hold as before.

## The invariant

Every way work can stop ends, within a bounded time, in one of two ways:

- **(a) Shepherdr handles it.** If it can't, it hands the stop up by a fixed deadline.
- **(b) A red Needs you item** that opens exactly what the person must do.

Nothing is silent. Noise is the main risk: needs-you.md's first complaint is "numerous notifications for almost
anything". So an item turns **red only when only the person can act and its deadline has passed** (or there is no
Shepherdr to act). Everything else stays quiet: a "With Shepherdr · …" line in context, never counted, never pushed.

## Why an engine, not more patches

Four surveys went into this spec:

- **The issues and Feedback findings**, open and closed: 261 issues and every space's findings.
- **The message flow** between the Assistant, workers and reviewers.
- **herdr-core's documented API.**
- **The prompts as one system:** templates, brief, start notes, settings notes and refusal texts.

They found the same problem in small pieces. Dozens of issues and findings are one stall, filed again each time it
showed up somewhere new. Most of them come from eleven mechanisms. Each earlier fix patched one checkpoint, with its
own retry, its own words and its own notice. None made the next stall visible.

- **The incident.** A space's Shepherdr finished its tasks, asked in plain chat text, and sat idle while 100+ issues
  waited. Nothing showed it. #426 has since made the plain ask an action, but it is never pushed.
- **A busy main starved the Upstream sync** (v3.2.25 held). Main moved during the sync's merge while other tasks
  merged. The re-merge needed a review round the run no longer had, and the next try is the next scheduled run, a day
  later. Each busy day can push it back another day.
- **The same stall, filed again and again.** #285 was filed seven times (six closed as duplicates), #305 five times
  and #388 thirteen times. A record per cause would have been one item, seen once.
- **Two checkpoints disagree about one rule.** Ready accepts a review carried over a clean base merge (`commands.py
  carried_over`, #741, #1178, and #419's reviewed HEAD). The sync's gate wants a round on the exact head
  (`fork/sync/gate.py review_round`). The sync's own run hit it (finding 157e99f1e2).
- **Two instructions disagree, or come in the wrong order.**
  - The Settings block says `wait-for`, because `hc wait` ends at turn 0. The reviewer start-screen notice still says
    `hc wait` (`reviewer_start.py:53`).
  - The brief says to review, then fetch and rebase before ready (`launch.py:628`, upstream's SHEP-320 sentence after
    the review sentence). So the reviewed commit and the shipped one differ (finding 2380c01641).

So the engine puts each guarantee in one layer. A piece of work relies on the layer that owns its guarantee, and
doesn't build its own.

## The hierarchy: invariant → layers → pieces → issues

Seven layers hold the invariant, each guaranteeing one thing. A layer relies on the ones above it and never redoes
their work.

| Layer | It guarantees | Pieces | Issues and findings (mechanism clusters) |
|---|---|---|---|
| **L1 Stops** (`herdr_task/engine/stops.py`) | Every stop has one record per cause, with an owner, a deadline and an exact next action. Nothing is silent | Couldn't start · no progress · tasks not moving on a machine · a dropped message whose cause is still open · a machine fault only the person can fix | Waits nobody saw: #378 and #402 (fixed in their own task; a run that can't start surfaces here), #259, #386, #334, #348, 57ffeac684, 96271e0249. Machine faults: #337–#345, #376, #371–#373, 2e73580612, 0f34f78ce9 |
| **L2 Delivery** (hooks in `news.py`, `ghnews.py`, `reviewers.py`, `reviewer_start.py`) | A message from Shepherdr to an agent is still true when it goes, and every send and drop is on record | Fresh check before send · one send log · drops reported to L1 · wait-for's read-only view of what is held and was sent | The Assistant as the only reader: #381, 43f3877985, 88dd79a308. Reviewer notices: #346, #257, #278, f7568f21a9, 60332490a7, 7e74381f34. Prompt audit items 2 and 6 |
| **L3 Steps** (`herdr_task/engine/steps.py`; the sync's in `fork/sync/`) | A checkpoint step that Shepherdr can finish is finished by Shepherdr, with one backoff and one vocabulary. Only one that can't go on becomes an L1 stop, never "run it again by hand" | First pull request open · start recovery · the merge wait, cut-off, ready-again and rebased-push retries · the sync's merge after main moved | Checkpoints: #305, #308, #312, #315, #367, #311, #299, #281, #357, #380, #385, #401, #411, cec4c6a7c7, 26ee92bd41. The sync: the v3.2.25 hold, 157e99f1e2 |
| **L4 Liveness** (`herdr_task/engine/beat.py`, `service/engine/liveness.ts`) | Everything that must keep moving says when each of its lanes last made progress. A stale lane is diagnosed and handed to L1. Nothing live is killed for it | Per-lane beats (tick, schedules, home, each folder) · event stream silence · reviewer past turn 0 | #268, #292, #350, #324, #276, #393, #395, 2aaf629d25, 838f4961e0. Reviewer lifecycle: #212, #4, #255, 77006d980e |
| **L5 Projection** (`web/shared/stops.ts`, hooked into `attention.ts`) | One cause shows once, as one action, where it belongs: quiet while Shepherdr owns it, red only when the person owns it and its deadline passed | `stop:` actions · ownership by cause · trust card named by terminal · grouped trust card | #285 and its six duplicates, d569da7f9a, c34689b952, 94cd340b3c. Identity: #274, #374, cd986bab0b |
| **L6 To the person** (`service/engine/alerts.ts`) | A red action reaches a device the person set up (phone, locked machine, badge, Glance). When none can, the person sees that once | `stop:` alerts with their source · one push tag per prompt · a person-owned plain ask pushed after Ask me after · "Alerts reach no device" | #258, #279, 1ed5ffd764, 41a72cfa85, the incident |
| **L7 The prompt rules** (settings-note rows, `test/test_prompts.py`) | No two instructions contradict each other, and every command an instruction names works as written | The prompt audit's 15 items as rows and our own texts · a lint over every instruction | #275, #306, #272, #266, #228, f8528c3c0e, aaf0f69d9a, 0eb8564121, 642b8606ff, 8167889e4d, 2380c01641 |

**Kept outside the generic layers, on purpose.** These keep their own state machines; L1 only observes them:

- **Triage posting** keeps its fence and its one publisher. Its "unsure" post gets its own PR (below).
- **The install** keeps its phases in `fork/sync/state.py`.

The mapping comes from titles and spot reads of bodies. Some placements are low-confidence: #292, #321, #326, #320,
#329, #408.

### Who owns each cause

Each cause has exactly one of each: a **producer** (what notices it), an **executor** (who acts), a **projection** (what
the person sees) and a **terminal outcome**, or an explicit exclusion.

| Cause | Producer | Executor | Projection | Ends as | PR |
|---|---|---|---|---|---|
| Provider prompt (trust, permission, sign-in, question) | Screen watch (classic) | The person, in the terminal | Classic card, named by terminal (L5) | Answered on screen | 8, 9 |
| Task waits: reply, attention, stopped | `wait_record.track()` (classic) | The Assistant, then the person | Classic `wait:`, hand-up | Classic outcomes | — |
| Couldn't start | L3 `start` at each entry point | L3 recovery | `stop:` quiet; red only for a verified refusal only the person can fix | Started, withdrawn, or the person's | 3 |
| First PR on a GitHub limit | `finalize()` | L3 `pr_open` | Classic wait shown quiet while the step owns it | PR open and on to checks, or the person's after 3 failed tries | 4 |
| Merge on a limit, cut-off runs, ready-again, rebased push | Their classic code | L3, one backoff and one vocabulary | Classic lines in L3's words | As classic | 5 |
| No progress on a Working task | `stall_of()` plus L1's diagnosis | The Assistant (classic `stalled` news), then L1 | Quiet; red only once the diagnosis finds no progress signal and no live Assistant | Progress, or the person's | 2 (shadow), 6 (red) |
| Held news never delivered | L2 send log | L1 updates the original cause | The original cause's action, reused | As its cause | 6 |
| A lane not moving | L4 | Diagnosis; `--ensure` only for a lost scheduler | `stop:` per machine and lane, red after 10 min | Fresh beat | 7 |
| The sync held after main moved | `fork/sync/gate.py` | The same sync run, under its own lease | Its held record, quiet while retrying | Merged, or held to the person after the run's tries | 10 |
| Triage post "unsure" | `triage_publish.reconcile` | The person: link the issue, or post anyway (a separate one-shot yes) | Its own card | Linked or posted | 11 |
| Install held or broken | `fork/sync/install.py` phases | The install step | `stop:` from the phase record, read-only | Healthy, or the person's | 12 |
| A plain ask by Shepherdr | `plain-ask.ts` (#426) | The person | `chat:` action, pushed once after Ask me after (L6) | Answered | 13 |
| An alert reaching nobody | L6 | The person (Settings) | One quiet warning | A device receives again | 13 |
| A machine fault only the person can fix | A worker's `alert --kind env`, verified by Shepherdr | The person | `stop:` per machine and fingerprint, from an allowlist | The resolution check passes | 15 |
| A machine that can't be read; a queue or dependency waiting | `model.ts`; the queue | — | Neutral, with its age | Excluded: neutral by design, shown with how long | — |

## How the new engine sits beside the old one

### Three modes

`everywhere.engine` takes one of three values:

- **`classic`** (the default) is today's Shepherdr. No new code path acts.
- **`shadow`** runs every built layer's detection and records what it *would* do, in `.engine/`, and changes nothing
  agents or the person see.
  - The Engine page (Settings › General › Engine) shows these records, so a layer's behaviour is seen before it may
    act.
  - Shadow comes first for every layer. Each layer's red comes only after it has run in shadow.
- **`next`** lets each built layer act.

`everywhere.engine_off` lists layers kept classic in `shadow` or `next`.

### One authority, every machine reports

- **The serving machine owns the mode.** The keys are written only there: `herdr-task engine`, or the Settings row,
  both through the service's settings writer, which already pushes `everywhere` to managed copies.
- **Each machine says what it runs.** Each machine's herdr-task writes `.engine/mode.json`: the requested mode and
  its generation, the **effective** mode, the layers its code has, and when it last heard the host.
- **The service shows it.** `herdr-task engine status` and the Engine page show per machine one of: effective,
  draining, unreachable, or unsupported (an older herdr-task, which is classic by definition).
- **Fail-safe is classic.** A machine that hasn't heard the host's mode for 10 min, or that keeps its own settings
  file and no managed copy, runs classic. An isolated machine never acts as next.
- **Fencing.** Every next side effect re-reads the effective mode under the store lock, right before it acts: a
  retry's write, a red hand-up, a held notice withdrawn. A pass that started before a flip can't act after it.
- **A flip is complete** when every affected machine has acknowledged it, or is fenced (unreachable, hence classic).

### Ownership by cause, and draining

These rules replace "a classic action for the same task wins", which Codex showed was wrong for the first PR.

1. **Classic's records keep their meaning.**
   - The new engine writes every field classic would write, with classic's words. For the first PR that means
     `attention`, and with it the wait that keeps Accept guarded.
   - Its own records sit beside them in `task["engine"]` and `.engine/`. Classic's saves keep unknown task keys
     (`store.py` loads and writes the whole object; verified).
2. **Precedence is by cause, not by task.**
   - A step that owns a cause marks the classic wait for that cause as owned (`task["engine"]["owns"] = {<wait id>:
     <step>}`).
   - The projection then shows that one wait quiet, in the step's words, and the alert path, which reads the same
     projection, doesn't push it.
   - Every other action on the task (a prompt, a hand-up, a review) is untouched.
   - An older service, which doesn't read `owns`, shows the classic wait as today. That is loud, never silent.
3. **Draining a flip back.** Turning a layer off (or `classic`) drains it before the machine reports it effective:
   - Each in-flight step either finishes its current call or stops at its next fence.
   - It removes its `owns` marks.
   - It sends the worker the classic notice it had held back. For the first PR: "run ready again after HH:MM", sent
     through the classic path once the agent is idle.
   - The task is then exactly as classic would have left it.
4. **Turning next on again** revalidates every step against the task's generation, commit, branch, base and repo,
   and cancels any step classic has moved past.
5. **Off is exactly classic.** Each hook is one `engine.on("<layer>")` call at a call site in upstream's files. Off,
   the rest (new files) never runs.

### What must not change

- **Under `classic` and `shadow`, nothing that agents or the person meet changes.** The flow check compares both with
  main, field by field.
- **Under `next`,** these contracts stay. Every difference is listed on purpose.

| Contract | Kept as is | The differences under next |
|---|---|---|
| The Assistant's commands (`add`, `start`, `edit`, `reply`, `tell-assistant`, `review-more`, `fix`, `alert`, `show`, `list`) | Flags, refusals, words, exit status | New optional JSON fields only. `reply` stays the person's voice: no system message goes through it |
| The worker's commands (`status`, `reviewed`, `ready`, `wait-for`, `feedback`) | Same | `ready` on a rate-limited first PR keeps its words and exit status, and the step opens the PR. `wait-for` adds read-only `held`, `recent_sends` and `still_working` |
| News events, words and delivery (to an idle agent only, held while busy, 6 h, a stopped worker's 14 days) | Same queues, same owners, same retention | A notice that is no longer true when it is due to go is withdrawn (reviewer notices, by instance and finding). The first PR's classic notice waits while the step owns the cause, and is sent on drain |
| Templates (`assistant.md`, `worker.md`, `reviewer.md`, upstream's) | Untouched | Settings-note rows (L7), only under next |
| The brief, its Settings block, the Reviewer line, start notes | Untouched | The catch-up sentence (below). The start-screen notice names `wait-for` |
| Labels | Untouched | `herdr.beat.<lane>` on the scheduler's own terminal only |
| The wait record (`task["wait"]`) | Untouched, never written | The `owns` mark beside it |
| Attention ids | Untouched | `stop:<source core>:<cause>` is new. A wait a step owns shows quiet |
| Review, rounds, ready's gate, Must fix | Untouched | The sync gate uses the same review-equivalence rule as ready, plus its stricter checks |
| Ready, merge, Merge policies, proof hold, post-accept, install | Same commands and route | L3 finishes what classic left for "ready again". The sync retries within its own run |
| `alert` | Same | `--kind env` is new, and pages only through L1's allowlist |
| Agents' own prompts | Only the person answers them, in the terminal | Unchanged |
| herdr-core | Documented commands only | `hc label` on the scheduler's own terminal |

**Instructions already delivered under next keep working after a flip.** Every word next sends to an agent names a
command that classic runs the same way (`ready`, `wait-for`, `status`). The new `wait-for` fields are additive, and an
older herdr-task ignores flags it doesn't know. The catch-up sentence asks only for git commands.

## The layers

### L1 Stops

**A stop record** lives in `task["engine"]["stops"][<cause>]`, or in `.engine/stops.json` for a machine. Its fields:

- `id`, `cause`, `owner` (`shepherdr`, `assistant`, `worker` or `you`);
- `first`, `deadline`, `diagnosis`, `next` (the exact action, in words), `tries`, `why`, `first_why`;
- `outcome` and `up`.

**One cause, one stop.** A cause keeps one identity across heuristic changes (quiet ↔ late is one stop). What resets
its clock is written per cause. A dropped message updates its original cause's stop and reuses its alert identity.

**The first causes:**

- **`start`.** Recorded by L3 at each entry point (below). Red only for a verified refusal that only the person can
  fix: a hook that failed on their machine setup, a folder that doesn't exist, a repo that refuses access. One stop
  per shared schedule problem.
- **`progress`.** The `stalled` news line and its schedule event stay as they are. The stop itself works in three
  steps:
  1. **Diagnosis, quiet.** When `stall_of()` fires, L1 checks afresh for any progress signal: the session log
     growing, the screen changing, child processes using CPU, status or commits. Any signal resets the clock and
     leaves the stop quiet ("With Shepherdr · Busy, no status for 40 min").
  2. **Owner.** While a live Assistant runs, it owns the stop, through the classic `stalled` line.
  3. **Red.** Only when the diagnosis finds no progress signal of any kind for 30 min and no Assistant is running.
     The red names the concrete action: "Fix login has made no progress for 50 min and no Shepherdr is running: open
     its terminal". With an Assistant, a task that stays signal-less for 2 h after its `stalled` line is handed up
     the same way.
  - Both thresholds are set in shadow from real data before red is turned on (PR 6).
- **`machine.<lane>`.** From L4.
- **`env`.** A worker's `alert --kind env --fault <ssh-host-key|temp-folder|missing-tool>` is a claim, not a page.
  - What makes it a stop: Shepherdr checks its own fingerprint for that fault on that machine (the host key line the
    worker quotes against `ssh-keyscan`, the temp folder's writability, `command -v`).
  - What pages: only a verified, allowlisted fault, one per machine and fingerprint, closed by the same check passing.
  - Shepherdr never changes trust, SSH or sandbox settings for it.

**Excluded, neutral by design.** These show where they live, with how long they have waited:

- checks still running, and GitHub's merge queue;
- a task queued on capacity or on another task;
- a schedule's check that found nothing;
- a machine that can't be read.

The `approval` cause of the first draft is dropped (Codex round 1).

### L2 Delivery

**L2 doesn't own a queue.** Classic's queues stay the only writable owners, each with its own completion and
retention:

- task news, sent and then removed;
- held messages, grouped by delivery mode, 14 days for a stopped worker;
- GitHub news, pinned to its hand-in;
- the reviewer watch's `asked` and `told` flags.

L2 adds three things:

- **Fresh before send.** Each queue's existing send path calls one hook. A notice whose cause no longer holds is
  withdrawn there: a reviewer screen that is gone, a reviewer that moved on (keyed by instance and finding, #346).
- **The send log.** Each send and each drop is appended to `.engine/sends.jsonl` (to, instance, kind, key, at).
  L1 and wait-for read it. Nothing is ever completed from it.
- **wait-for's view.** These fields are read-only and advisory:
  - `held` lists messages Shepherdr holds for the caller. Classic still delivers them; nothing is marked delivered.
    A Codex worker looping in wait-for can read them (prompt audit item 6).
  - `recent_sends` lists Shepherdr's sends to the caller during the wait, labelled as recent, never as the cause of
    the wake.
  - `still_working` comes from a fresh `hc get` of the same terminal instance. The wait returns on every message, as
    today.
- **GitHub comments on a Ready PR whose agent ended** (prompt audit item 2) are an L1 stop owned by the Assistant,
  quiet. They are not a `reply`, which is the person's voice and grants scope.
- **The reviewer's report** is deferred (PR 14). It is tied to the turn that began after the worker's request, and
  left out when that link is uncertain.

### L3 Steps

**A step** lives in `task["engine"]["steps"][<name>]`.

- **Pinned:** to the task's generation and the commit, branch, base and repo it was validated for, and to one
  attempt id.
- **Backoff, the only one:** the reset time for a GitHub limit; 1, 2, 5, 10 and 30 min otherwise.
- **Words, the only ones:** quiet "Shepherdr retries at 04:40: <why>". To the person: "Couldn't <step> after 3
  tries: <why>. <exact action>".
- **How it runs:** in the tick, re-reading the mode under the store lock before each write. It revalidates after any
  lock release and is cancelled when the worker takes the task back.

**The steps:**

- **`pr_open` (#305).**
  - It owns the classic wait for this cause and keeps `attention` (Accept stays guarded).
  - Before any write it reconciles by repo, base, branch and head: a PR GitHub already created is adopted, never
    opened twice.
  - Then it runs the normal post-open continuation: fresh checks, proof hold, Merge policy.
  - Drain sends classic's "run ready again" notice.
  - A failed repo lookup (`github_unreachable()`) and secondary limits share the backoff.
- **`start`**, one recovery per entry point. Whatever the entry point, a start never leaves a running row with no
  agent: on failure after `begin()`, the row goes back to its pre-begin state (todo or queued, with classic's
  `attention` "Couldn't start"), with its worktree and brief kept. That state is what classic shows, so drain needs
  nothing.
  - **Manual:** the refusal is printed as today, and no retry.
  - **Queued and scheduled:** retried with backoff under one attempt id.
  - **Triage fix:** retried like a queued start.
  - **Setup hook:** never retried, since it is the person's setup.
  - **Uncertain `hc run`:** the real terminal is checked by name and task label before any retry.
  - **Branch allocation is not built here.** The branch-held fix (#378) is its own task, running now. This step only
    relies on it.
  - **Surfacing stays this layer's job.** Whatever the cause (a held branch, a refused worktree, a failed hook), a run
    that can't start becomes a `start` stop at its entry point. It is quiet while the retry can still help, and the
    person's once it can't. A finished run's leftover worktree that keeps blocking the next run is exactly that case.
- **The classic retries** (`merge_wait`, `cutoff.py`, `ready_again.py`, `rebased_push.py`, `proof_hold.py`) keep
  their code. Under next they take L3's backoff and words, one at a time, each a small switchable change (PR 5).

**The sync's merge after main moved** stays in `fork/sync`, under the sync run's own lease, not in L3's runner:

- **Review equivalence.** One predicate, `review_holds(reviewed, head)`, is shared by ready and the sync gate:
  `carried_over`'s clean base merges or the same own changes. The sync keeps its stricter checks on top: release
  ancestry, fresh checks on the new head, the exact-tree trial.
- **When main moves** between the gate and the merge (GitHub refuses, or the ancestry check fails), the same run, in
  this order:
  1. reconciles first (did the merge land anyway?);
  2. merges main into the sync branch and pushes;
  3. reruns checks and the trial;
  4. merges once `review_holds()` says the round still covers it.
- **Bounded.** Up to 6 tries in 3 h, then held to the person. It never waits for the next scheduled run.
- **No cross-task lease.** Other merges keep going: `--match-head-commit` pins the sync's head, and main moving is
  handled by the retry. That race, and GitHub's UI or another machine merging, remain, bounded by the tries.
- **A resume point at every phase**, so classic's run can pick it up after a flip. Classic would hold it as today,
  so a flip mid-retry falls back to today's day-later run, which is loud, not lost.

### L4 Liveness

- **Lanes, not one beat.** The scheduler sets `herdr.beat.<lane>=<epoch s>` on its own terminal after each lane's
  successful pass, at most once a minute. The lanes are `tick`, `schedules`, `home` and one per folder.
  - A lane that ran into a lock or an error doesn't beat.
  - Its error is kept beside the beat in `.engine/lanes.json`.
- **Diagnosis first.**
  - What is stale: a lane older than 5 min while it has work, checked against the source afresh at expiry.
  - What it records: the stop's diagnosis names the lane, its last error and whether `.tick.lock` is held, and for
    how long.
  - What is "unknown", never stale: an older runner with no lanes, a source not read yet, a disconnected machine.
- **Recovery.**
  - A lost scheduler is replaced by the existing `--ensure`, serialized under a new ensure lock and rechecked after
    an uncertain start.
  - Nothing replaces a live scheduler. `--replace` is deferred until an instance-pinned drain exists.
- **Red.** A stale lane is red after 10 min: "Schedules on <machine> aren't running: <its last error>", opening the
  scheduler's terminal. There is one stop per source core, lane and outage.
- **The event stream.** The service measures event-channel silence apart from terminal streams. It uses the
  heartbeat only once PR 7 has verified its cadence on a throwaway core, then resubscribes with backoff after three
  missed heartbeats.
- **A reviewer past turn 0** that shows `working` with an unchanged screen for 20 min gets an advisory notice to its
  worker, through L2's fresh check. It is never ended for that.

### L5 Projection

- **`stop:<source core>:<cause>` actions.** A machine-wide one carries its source and lane, so links and `keepLast`
  find it without a task.
- **Ownership by cause.** A wait a step owns shows quiet. Everything else on the task stays as it is.
- **The trust card names who asks.** "Codex reviewer for Fix login: trust this folder?"
  - The role and task come from the exact terminal's parent, `herdr.task` and `herdr.role`.
  - Unknown stays "An agent: trust this folder?".
  - The words live in `core/screens.js TRUST.titleFor()`, and `TRUST.title` stays.
- **The grouped card.** Two or more open trust prompts in one verified folder on one source core become one card
  through `web/src/card-group.tsx`: "2 Codex reviewers in shop want folder trust".
  - Each row is keyed by prompt and terminal, shows the CLI's choices as text, and has one **Answer in the
    terminal** control that opens that row's terminal.
  - Nothing presses keys (`service/actions.ts` refuses `scr-*` answers).
  - A notification opens its own row through group creation, collapse and closure.
  - Each prompt stays its own action and count, and closes from its own fresh screen.

### L6 To the person

- **`stop:` alerts.** `alertsOf()` projects them, with explicit source identity. Glance and voice include them.
- **Dedupe by cause.** A wait a step owns is projected quiet, so the ledger never sees a classic `wait:` and a
  `stop:` for one cause.
- **One Web Push tag per prompt.**
- **A plain ask pushed once.** A person-owned plain ask (`chat:`, #426), still unanswered after Ask me after, is
  pushed once.
  - This is a product decision for the person: #426 chose "never pushed". The aim says a person-owned item must
    reach them away from the screen.
- **"Alerts reach no device"** is one quiet warning that the person can dismiss, with a link to Settings ›
  Notifications.
  - When: notifications are on, a red action was eligible to push, and every eligible route failed or none existed
    (no subscription left). It is judged per red action.
  - What clears it: a later accepted push.
  - When it never shows: on the first snapshot, right after a toggle, or when a route was skipped on purpose (the
    device on screen, a mute, Off).
- **Limits of the guarantee, stated on the Engine page:** the first-snapshot rule, the one-hour push TTL, and that an
  accepted push doesn't prove the device showed it.

### L7 The prompt rules

These are settings-note rows (only under next) and our own texts, never template edits. The prompt audit's items, by
number:

- **1** is L3's `pr_open`. **6** is L2's `held`. **2** is L2's quiet stop.
- **3 and 4** (plain asks): live since #426. The row is extended to name open work outside tasks, such as the repo's
  issues.
- **5:** the start-screen notice names `herdr-task wait-for`.
- **7–9:** "Tell the person" texts say "set your status and ask with your question tool". A new row: "Blocked and
  the Assistant could answer: plain chat. Only the person can decide: your question tool."
- **10:** a row, "Ask me after: N min".
- **11:** a row explaining `<herdr-overview>`, `<herdr-health>` and `accept-failed`.
- **12:** `tell-assistant` carries the person's own words.
- **13:** reminders end with `ready --told`.
- **14 and 15** are checked before anything is built on them.
- **Catch-up before review** (2380c01641), built on #419's reviewed-HEAD wording. In a worktree task with review on:
  "Before your review round, fetch and rebase onto `<base>`'s newest. Record the round on the commit the reviewer
  read. Before ready, if `<base>` moved, catch up again: ready takes the round if your own changes are unchanged, and
  asks for one if they changed."

**`test/test_prompts.py`** checks that every `herdr-task` and `hc` command line named in a template, the brief, a
settings note or a refusal text parses with the real argument parser. It also keeps a list of known contradictions
resolved. It runs on classic too, since it is a test.

## The checks every PR runs

`test/test_flow.py` runs on a throwaway herdr-core session (its own `XDG_STATE_HOME` and `XDG_RUNTIME_DIR`, the
session named on every command), with a throwaway store and HOME, a scratch git repo with a unique name, and a fake
`gh`. Its baseline is pinned: the full SHA of main the PR starts from, run from a `git archive`.

**The cases.** Each asserts the shell commands' output and exit status, the service snapshot's actions and the
alerts:

1. An Assistant-like caller adds, starts, replies, runs `tell-assistant` and `review-more`.
2. The worker sends status and commits.
   - A message arrives while it is busy (held), then once it is idle (delivered).
   - Held news expires.
   - A lost write response is retried.
3. The reviewer:
   - sits at turn 0;
   - records a round against a commit;
   - has Must fix findings;
   - is carried over a clean base merge.
4. Ready: a proof hold, each Merge policy, and a rate-limited first PR.
5. Merge, post-accept and the install's resume.

**The runs:**

- main;
- this branch on classic (equal to main);
- on shadow (equal to main for agents and the person);
- on next (only the listed differences);
- each supported `engine_off` combination;
- a mixed-version peer.

**The transitions.** The same in-flight store is flipped both ways at each step:

- a flip after GitHub accepted the create but before the step saved it;
- a flip with a reviewer notice held;
- next turned on again after classic moved the task on.

**The revert point.** The revert point's herdr-task (a `git archive` of its tag) reads a store next wrote and runs
the whole flow.

The flow harness lands in its own commit titled "Flow check: …", not "Engine:", so a revert keeps it.

## The pull requests, in order

Each PR is "Part of" the issue "Work never stalls unseen" and titled "Engine: …". Its squash commit's full SHA is
appended to `fork/engine-commits.txt` by the next engine PR, or by the install step's issues step. Each PR can be
reverted on its own.

0. **The switch.** Modes, the host as the authority, `mode.json`, `herdr-task engine`, the fence, drain, `engine.on()`
   in both runtimes, and fork/REVERT.md. It proves mode propagation and acknowledgement on two throwaway cores. It
   comes after "Flow check: …" and "Prompt check: …", which land first and are not engine commits.
1. **L1's records and L5's quiet projection, in shadow only.** The Engine page lists what each layer would do.
2. **`progress` diagnosis, in shadow.** It gathers the data the thresholds need.
3. **L3 `start`,** recovery and surfacing per entry point (the branch-held fix, #378, is its own task).
4. **L3 `pr_open`,** with ownership by cause and its drain.
5. **The classic retries take L3's backoff and words,** one per commit.
6. **L2:** the fresh check, the send log, wait-for's view, drops updating their cause. Then `progress` red, with
   the thresholds from PR 2.
7. **L4 lanes:** diagnosis, ensure serialized, the event stream once verified.
8. **The trust card names who asks,** with the Settings › General › Engine row. Screenshots at 390 px and desktop,
   light and dark.
9. **The grouped trust card.** Screenshots.
10. **The sync's merge after main moved** (`fork/sync`), with the shared `review_holds()`.
11. **Triage's unsure post:**
    - Its classic fence and the first attempt stay as they are, with the publisher as the only writer.
    - The card offers "Link the issue" (paste or pick it) after a marker reconcile.
    - "Post anyway, may duplicate" is a separate one-shot authorization for that target and generation. Both attempt
      records are kept, and late evidence settles them.
    - Mode, publisher, privacy and pacing are checked again at dispatch.
12. **The install observed as `stop:`** (read-only).
13. **L6:** `stop:` alerts, per-prompt tags, the pushed plain ask (after the person's yes), "Alerts reach no
    device".
14. **L7 rows and texts,** then the reviewer's report.
15. **`env` stops.**

**Before classic could ever go:**

- every layer on next for two weeks on the person's machines;
- the flow check green;
- no stop found by hand that the engine missed;
- no more red items a day than before, apart from the person's own.

Retiring classic is the person's decision, asked then and not before.

## Upstream syncs afterwards: what it costs

**What still comes from upstream by itself:**

- everything outside the engine: the web app, plugins, CLI features, agents, launches, sessions, herdr-core
  integration, the installer;
- classic, which stays the default and keeps running upstream's engine fixes as today.

**What we own:**

- **The new code:** `herdr_task/engine/`, `service/engine/`, `web/shared/stops.ts`, and the flow and prompt tests.
- **The hooks:** one line each in upstream's files.
- **The behaviour next replaces:** fresh sends, steps, lanes, stop projection.
- **The fork's patch entries:** the engine adds its own entry to `fork/patches/` (the patch list the sync checks),
  with tests for every upstream behaviour it relies on.
  - It replaces these fork rules under next: `ready_again.py`, `proof_hold.py`, `merge_wait` and #201's limited
    merge. They stay in place for classic.

**The method.** A sync's added work is reviewing upstream's changes in the engine areas:

- the files are `herdr_task/` news, ghnews, tick, commands, agents, helper_wait, reviewers, reviewer_start,
  automations, scheduler and launch, plus `service/` push, attention and hub, `service/hc/`, `web/shared/attention.ts`
  and `core/screens.js`;
- the command is `git diff --shortstat vA vB -- <those paths>` for each pair of adjacent release tags.

**Measured over v3.2.14 → v3.2.25 (eleven releases):**

- about 1,070 lines added and 410 removed in all;
- five releases touched none of these files;
- the median is about 3 lines added over all releases, and about 76 over the releases that changed something;
- the largest was 620 (v3.2.19).

**What each sync also does** while classic and next both live, even when those files are quiet:

- the flow check in every mode;
- checking that next's store still reads on the revert point;
- the `engine_off` combinations;
- the engine's patch tests.

That is about 15 minutes of machine time.

**Agent time** has no measured basis yet. The first two syncs after PR 0 record it, in the sync's own run record,
and this section is updated from that. Until then the guess is:

- nothing extra for a quiet release;
- up to an hour for a usual one;
- several hours for one like v3.2.19.

**The burden starts when next diverges** (PR 3 onwards), not at PR 0. The sync's PR template gets one line: "Engine
areas changed upstream: …, ported / not needed because …".

## Needs from herdr-core (for the person to decide)

herdr-core is a separate project. We never change it and never file there. The study of its documented API found
that **nothing in it needs to change for this engine**. These gaps would let a layer be simpler:

1. **`hc wait` ends at turn 0** on an agent started with its prompt in its argv.
2. **`hc wait` ends on any message typed to the caller,** with no flag to wait only for the terminal and no word on
   who typed it.
3. **`hc events` has no resume cursor.**
4. **There is no progress signal for a program that reports no status.** The scheduler sets its own lane labels.

## Not covered

- **The serving machine asleep or down.** It holds push keys, liveness and the hand-up timer. It needs its own
  design.
- **A historical reinstall** (going back to an older install tag without a merge). It is not supported: REVERT.md
  uses the switch or a revert PR.
- **A reviewer's quality loss** (#250, #252, #270, #273, #325, #328) is not a stop. It is its own issue.

## Nothing that risks a ban

- **Agents' prompts.** Nothing answers or drives them. Group rows open terminals.
- **Agents' files.** No agent settings, auth or tokens are read or written.
- **Machine faults.** `env` stops only check what the worker quoted. They never change trust, SSH or sandbox
  settings.
- **The reviewer's report.** It reads only the local transcript the chat view already reads. Its PR updates the
  dated table in `docs/agents-and-terms.md`, as does the trust card's.
- **Only documented `hc` and the existing `gh` calls.** No retry on another agent after a quota refusal.

## Codex's rounds on this plan

### Round 1

Round 1 reviewed the first draft, which patched classic: 5 blockers and 12 majors, NOT CONVERGED. After it the
person widened the scope to this engine. Each finding's disposition, checked again by round 2:

| # | Finding | Now |
|---|---|---|
| 1 | Grouped card's Trust and No buttons restore a removed press path | Resolved: rows open terminals (L5) |
| 2 | Stale beat kills a live scheduler | Resolved: never killed. Lanes and diagnosis; `--replace` deferred (L4) |
| 3 | `pr_open()` alone doesn't finish a hand-in | Resolved in design: pinned step, reconcile, post-open continuation, ownership by cause, drain (L3, PR 4) |
| 4 | Gates sharing `task["wait"]` | Resolved: separate `task["engine"]`, `owns` marks (L1) |
| 5 | Triage reposting on a spent Yes | Resolved in design: fence kept, link or a separate one-shot "post anyway" (PR 11) |
| 6 | Grouping misattributes or hides prompts | Resolved: exact terminal identity, rows keyed per prompt, links to rows (L5) |
| 7 | Stall deadline measures age | Resolved in design: diagnosis first, red only with no progress signal and no Assistant, thresholds from shadow (L1, PRs 2 and 6) |
| 8 | Red `approval` | Resolved: dropped |
| 9 | Start gate misses failures | Resolved in design: per entry point, back to pre-begin, uncertain runs reconciled (L3) |
| 10 | wait-for continuing on a message | Resolved: returns on every message. Fields are read-only (L2) |
| 11 | Report without a review boundary | Deferred to PR 14, tied to a turn |
| 12 | Reviewer notices stale at delivery | Resolved: fresh check in each queue's own send path, by instance (L2) |
| 13 | Watchdog can't tell what is stuck | Resolved in design: lanes, unknown kept, heartbeat verified first (L4) |
| 14 | A red action isn't delivery | Resolved in design: eligible attempts, source identity, per-prompt tags, stated limits (L6) |
| 15 | Missing stop sources | Resolved: the ownership table, with exclusions named |
| 16 | Branch cap fix too broad | Moved: #378 is fixed in its own task. L3 `start` only surfaces a run that can't start |
| 17 | PR split | Resolved: 16 PRs, by behaviour, shadow before red |

### Round 2

Round 2 reviewed the first engine draft: 5 blockers, 10 majors and 1 minor, NOT CONVERGED. What changed:

- **The fleet contract.** One authority (the serving machine), per-machine `mode.json` with effective mode,
  fail-safe classic, fencing at every side effect, and a flip complete only when acknowledged or fenced.
- **Ownership by cause** replaces "classic wins". A step owns its one classic wait, which shows quiet and isn't
  pushed. A drain sends the held classic notice. The first PR is reconciled by branch before any write.
- **L2 owns no queue.** Classic's queues stay the owners. L2 adds a fresh check, a send log, and read-only wait-for
  fields (`held`, `recent_sends`, `still_working`).
- **The sync's retry stays in `fork/sync` under its own lease.** There is no cross-task merge lease. A shared
  `review_holds()` and the sync's stricter checks. Bounded tries, with a resume point at every phase.
- **REVERT.md no longer reinstalls an old tag.** Its paths are the switch and a revert PR, with a commit manifest,
  first-parent commit lists, a stop on the first failure, and the flow harness kept out of the revert set.
- **Starts recover per entry point** and never leave a running row with no agent.
- **Stall red needs a diagnosis with no progress signal,** with thresholds from shadow. Drops update their cause.
  `env` has an allowlist and Shepherdr's own check.
- **Lanes instead of one beat.** Diagnosis first; `--replace` deferred.
- **Triage is kept out of the step runner:** link, or a separate one-shot "post anyway".
- **GitHub comments** don't go through `reply`. The brief's catch-up builds on #419. The contract table lists every
  difference.
- **Alerts:** "no device" is judged from eligible attempts, with dedupe by cause and source identity. The plain ask
  is pushed after Ask me after, as the person's decision.
- **The ownership table** maps every cause. **Shadow mode** comes before any red, and the PRs are re-cut.
- **Transition tests** in both directions, a pinned baseline, more flow cases.
- **The sync cost** gives its method and path list, corrected numbers, the costs beyond churn, and agent time to be
  measured.
- **The counts fixed:** seven layers, the runs listed once.

### Round 3

(pending)
