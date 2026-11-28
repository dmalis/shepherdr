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
| Couldn't start | L3 `start`, for each caller | That caller's own retry (L3's table) | `stop:` quiet; red only for a verified refusal only the person can fix | Started, withdrawn, or the person's | 3 |
| First PR on a GitHub limit | `finalize()` | L3 `pr_open` | Classic wait, shown quiet while the step owns it | PR open and on to checks, or the person's after 3 failed tries | 4 |
| Merge on a limit, cut-off checks | Their classic code | L3, one backoff and one vocabulary | Classic lines in L3's words | As classic | 5 |
| No progress on a Working task | `stall_of()` plus L1's diagnosis | The Assistant (classic `stalled` news) | Quiet line. With no Shepherdr running, it rides on classic's red "No Shepherdr chat is running here" | Progress, or the Assistant's | 2 |
| A review comment on a Ready PR whose agent ended | A budgeted comment read in `ghnews` | The person (scope is theirs) | `stop:` quiet, then red after Ask me after: "Reopen with the comment" | Reopened or dismissed | 2, 6 |
| Held news never delivered | L2 send log | L1 updates the original cause | The original cause's action, reused | As its cause | 6 |
| A lane not moving | L4 lanes plus the service's watcher | `--ensure` for a missing runner; else the person | `stop:` per source core and lane, red only for a verified failure, with its action | A fresh lane success | 7 |
| The sync held after main moved | `fork/sync/gate.py` | The same sync run, under its own lease, behind branch protection | Its held record, quiet while retrying | Merged, or held to the person after the run's tries | 10 |
| Triage post "unsure" | `triage_publish.reconcile` | The person: link the issue, or post anyway (a separate one-shot yes) | Its own card | Linked or posted | 11 |
| Install held or broken | `fork/sync/install.py` phases | The install step | `stop:` from the phase record, read-only | Healthy, or the person's | 12 |
| A plain ask by Shepherdr | `plain-ask.ts` (#426) | The person | `chat:` action. Pushed only if the person turns that on (L6) | Answered | 13 |
| An alert reaching nobody | L6 typed route results | The person (Settings) | One quiet warning | An accepted push | 13 |
| A machine fault only the person can fix | A worker's `alert --kind env`, verified in its own context | The person | `stop:` per machine and fault kind; unknown stays quiet | The same check passes | 15 |
| A machine that can't be read; a queue or dependency waiting | `model.ts`; the queue | — | Neutral, with its age | Excluded: neutral by design, shown with how long | — |

## How the new engine sits beside the old one

### Three modes

`everywhere.engine` takes one of three values:

- **`classic`** (the default) is today's Shepherdr. No new code path acts.
- **`shadow`** runs every built layer's detection and records what it *would* do, and changes nothing agents or the
  person see.
  - It reads the task lists and terminals without opening them for writing.
  - It writes only its own bounded files in `.engine/shadow/`: rotated, at most 5 MB.
  - It never saves a task list, sets a label, touches a queue or the alert ledger, emits a schedule event or feeds
    analytics.
  - The flow check hashes the task lists, queues, ledger, labels and analytics before and after a shadow pass, and
    they must be equal.
  - The Engine page (Settings › General › Engine) shows its records, so a layer's behaviour is seen before it may act.
  - Each layer acts only after it has run in shadow (its gate, under "The pull requests").
- **`next`** lets each built layer act.

`everywhere.engine_off` lists layers kept classic in `shadow` or `next`.

### One authority, every machine reports

- **The serving machine owns the mode.** The keys are written only there: `herdr-task engine`, or the Settings row,
  both through the service's settings writer.
- **Acting needs a lease.** A machine acts as next only while it holds a lease from the serving machine:
  - The lease carries the mode generation, the acting layers and an expiry 2 minutes out. The service renews it
    every 30 s on each reachable machine through its existing tick (`service/jobs.ts`), not only when settings change.
  - The machine keeps it in `.engine/lease.json` and checks its expiry against its own monotonic clock.
  - A machine without a valid lease runs classic. So does one that keeps its own settings file, and an older
    herdr-task.
- **Each machine says what it runs** in `.engine/mode.json`: the requested generation, the effective mode, the layers
  its code has, its in-flight calls.
- **Fencing at dispatch.**
  - A side effect reserves an attempt in a short store transaction that checks the lease generation.
  - The slow call (GitHub, `hc`) runs outside the store lock.
  - Its result is fenced on return: if the lease lapsed or changed meanwhile, the result is recorded and nothing
    further is done.
  - So a flip stops new work at once, and in-flight calls are reconciled, not repeated.
- **What status shows, per machine:**
  - *effective*;
  - *fenced from new work* (the lease is withdrawn, calls are still in flight);
  - *reconciled* (no call in flight);
  - *pending* (unreachable, with its lease not yet provably expired);
  - *expired* (unreachable, and its lease's expiry has passed by the serving machine's clock plus a margin);
  - *unsupported*.
- **A flip back is complete** when every machine is reconciled or expired. An unreachable machine is never counted
  as classic before its lease has expired.

### Ownership by cause, and draining

These rules replace "a classic action for the same task wins", which Codex showed was wrong for the first PR.

1. **Classic's records keep their meaning, and the engine never writes the task lists.**
   - The new engine writes every field classic would write, through classic's own code and words. For the first PR,
     that means `attention` and the wait that keeps Accept guarded.
   - All of its own state lives in `.engine/` in the task store, keyed by task id and generation: stops, steps,
     ownership, lanes, the send log, the lease. A task list is never saved by the engine, so classic's saves,
     `read_as` comparisons, status merges and analytics behave exactly as today.
   - The service reads `.engine/` together with the task lists, through the same read it already makes
     (`core/tasklists.js`).
2. **Precedence is by cause, not by task.**
   - When a step takes a cause, it writes an ownership entry in `.engine/owns.json`. The entry carries the task,
     the hand-in attempt it belongs to (ready's own attempt id, minted at ready's first save), the cause, the lease
     generation, and later the classic wait id once `news_pass` mints one.
   - The serving projector shows that one wait quiet, in the step's words. The alert path reads the same projection
     and the same ownership generation, so it doesn't push it.
   - Every other action on the task (a prompt, an explicit or grouped hand-up, a review) is untouched.
   - A step that needs this (PR 4 onwards) is allowed to act only once the serving service and the alert path both
     read `owns` at the same generation. Without them it stays in shadow, so an older service never pages for a
     cause the engine owns.
3. **One instruction to the worker.** Under next, the worker hears what classic tells it, once: `ready`'s own words
   ("run ready again after HH:MM").
   - If it does run ready again, ready adopts the step's state: the step and ready share the hand-in attempt and
     reconcile by repo, base, branch and head, so whichever gets there first opens the PR and the other adopts it.
   - The Assistant's row (L7) says such a ready needs nothing from it.
4. **Draining a flip back** happens before the machine reports reconciled:
   - Each in-flight call finishes and is fenced on return.
   - An uncertain GitHub create is reconciled first. The step's ownership entry is then removed.
   - Nothing is sent: the worker already has classic's instruction, and the task is as classic would have left it.
   - If the reconcile found the PR, it is written through classic's own `pr` field in the same save that records
     its continuation (fresh checks, proof hold, Merge), so classic carries on from there.
5. **Turning next on again** revalidates every step against the task's generation, commit, branch, base, repo and
   hand-in attempt. It cancels any step classic has moved past.
6. **Off is exactly classic.** Each hook is one `engine.on("<layer>")` call at a call site in upstream's files. Off,
   the rest (new files) never runs.

### What must not change

- **Under `classic` and `shadow`, nothing that agents or the person meet changes.** The flow check compares both with
  main, field by field.
- **Under `next`,** these contracts stay. Every difference is listed on purpose.

| Contract | Kept as is | The differences under next |
|---|---|---|
| The Assistant's commands (`add`, `start`, `edit`, `reply`, `tell-assistant`, `review-more`, `fix`, `alert`, `show`, `list`) | Flags, refusals, words, exit status | New optional JSON fields only. `reply` stays the person's voice: no system message goes through it |
| The worker's commands (`status`, `reviewed`, `ready`, `wait-for`, `feedback`) | Same flags and parser | `ready` keeps its words and exit status. On a rate-limited first PR the step may open the PR first, and a later ready adopts it. `wait-for` output adds read-only `held`, `recent_sends` and `still_working`, with no new flags |
| News events, words and delivery (to an idle agent only, held while busy, 6 h, a stopped worker's 14 days, kept for a later agent and given in its brief) | Same queues, same owners, same retention, same exits | At each delivery exit, a notice whose typed cause is verified gone is withdrawn: a reviewer screen gone, a reviewer instance replaced. Failure and exit events are never withdrawn, and an unreadable cause keeps the notice |
| Templates (`assistant.md`, `worker.md`, `reviewer.md`, upstream's) | Untouched | Settings-note rows (L7), only under next |
| The brief, its Settings block, the Reviewer line, start notes | Untouched | The catch-up sentence (L7). The start-screen notice names `wait-for` |
| Labels | Untouched | None new: lanes are a file (L4) |
| The task lists and the wait record (`task["wait"]`) | Untouched, never written by the engine | The engine's state is in `.engine/` |
| Attention ids | Untouched | `stop:<source core>:<cause>` is new. A wait a step owns shows quiet |
| Review, rounds, ready's gate, Must fix | Untouched | The sync gate uses the same review-equivalence rule as ready, plus its stricter checks |
| Ready, merge, Merge policies, proof hold, post-accept, install | Same commands and route | L3 retries only operations already authorized on the same head: opening the first PR, a merge on a limit, rerunning cut-off checks. A changed head still needs the worker's ready (`ready_again`'s nudge is unchanged). The sync retries within its own run |
| `alert` | Same | `--kind env --fault <kind>` is new, and pages only through L1's verified allowlist |
| Agents' own prompts | Only the person answers them, in the terminal | Unchanged |
| herdr-core | Documented commands only | Nothing new |

**Instructions already delivered under next keep working after a flip.** Next only ever tells an agent to run
commands that every machine in the fleet supports, with flags they already have: `ready`, `wait-for`, `status`, git.
The lease carries each machine's capabilities, and an instruction a machine's CLI can't run is never sent there. The
parser refuses unknown flags, so nothing relies on an older CLI ignoring one.

## The layers

### L1 Stops

**A stop record** lives in `.engine/stops.json`, keyed by task id and generation, or by machine and lane. Its
fields:

- `id`, `cause`, `owner` (`shepherdr`, `assistant`, `worker` or `you`);
- `first`, `deadline`, `diagnosis`, `next` (the exact action, in words), `tries`, `why`, `first_why`;
- `outcome` and `up`.

**One cause, one stop.** A cause keeps one identity across heuristic changes (quiet ↔ late is one stop). What resets
its clock is written per cause. A dropped message updates its original cause's stop and reuses its alert identity.

**Red needs a verified action only the person can take.** Age alone never makes a stop red. Each cause defines its
diagnosis window, what counts as forward progress, what stays "unknown" (quiet), and the one verified human action
that makes it red.

**The first causes:**

- **`start`.** Recorded by L3 at each entry point (below).
  - Red only for a verified refusal that only the person can fix: a setup hook that failed, a folder that doesn't
    exist, a repo that refuses access.
  - One stop per shared schedule problem.
- **`progress`.** The `stalled` news line and its schedule event stay as they are.
  - **Diagnosis.** It runs for at most 10 min once `stall_of()` fires.
    - Forward progress, which resets the clock: a new commit, a status with a higher `--done`, a new message from
      the agent in its session log.
    - Busy, which stays quiet and "unknown": a changing screen or CPU use without any of those.
  - **Owner.** The Assistant, through the classic `stalled` line.
  - **Not red by itself.** Its only verified human action is "no Shepherdr is running", and that is classic's own red
    card ("No Shepherdr chat is running here"). The stop adds its line to that card: "Fix login: no progress for 50
    min". With an Assistant running, the stop stays the Assistant's, and the line is quiet on the task.
- **`comment`, a review comment on a Ready PR whose agent has ended** (prompt audit item 2).
  - Producer: a budgeted read of review comments in `ghnews`, for Ready tasks with no live agent. Today it returns
    before reading when no agent is resting.
  - Owner: quiet first. Then the person's after Ask me after, since only they may widen the task's scope.
  - The action: "Reopen Fix login with the comment", the existing reopen, by the person's own tap.
- **`machine.<lane>`.** From L4.
- **`env`**, a machine fault only the person can fix (PR 15, last).
  - **The report.** A worker's `alert --kind env --fault <ssh-host-key|temp-folder|missing-tool> --target
    <configured name>` is a claim, not a page. The target must be one Shepherdr knows: a repo remote from git
    config, the task temp root from settings, a tool named in the repo's setup.
  - **Verification.** It runs in the worker's context, as a command in the task's own terminal environment, through
    the same `hc exec` the service already uses. For a host key, `ssh-keygen -F` against the known hosts shows only
    whether the host is known at all. Shepherdr can't tell whether a changed key is legitimate, so a changed key is
    "the person's to check".
  - **Unknown stays quiet.** When verification is unavailable, nothing pages.
  - **Nothing raw goes out.** Alerts and public records carry no host names, paths, key material or worker quotes:
    only the fault kind and the task.
  - **Hands off.** Shepherdr never changes trust, SSH or sandbox settings, and never touches provider settings, auth
    or quota data.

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
- messages kept for a later agent, given in its brief (`take_kept()`);
- GitHub news, pinned to its hand-in;
- the reviewer watch's `asked` and `told` flags.

L2 adds three things:

- **Fresh at every delivery exit:** `news_send()`, `held_pass()`, `take_kept()` (a brief) and a restart's brief.
  - **What the check reads.** Each notice carries a typed cause and the instance it is about: `screen:<terminal
    instance>:<screen kind>` or `frozen:<reviewer instance>:<since>`.
  - **When a notice is withdrawn:** only when its cause is verified gone, for example the screen kind is no longer on
    that instance's screen, or the instance was replaced.
  - **When it is kept:** an unreadable cause keeps the notice, and failure and exit events are never withdrawn.
  - **With the layer off,** classic delivers held entries as they are. The engine never edits them, only skips a
    withdrawn one.
- **The send log.** `.engine/sends.jsonl` records each notice's outcome, kept apart from the others: held,
  dispatched, kept for a later agent, withdrawn, or dropped. Each entry names the recipient, its instance, kind, key
  and time. L1 and wait-for read the log; nothing is ever completed from it.
- **wait-for's view.** These fields are read-only and advisory:
  - `held` lists messages Shepherdr holds for the caller. Classic still delivers them, and nothing is marked
    delivered. A Codex worker looping in wait-for can read them (prompt audit item 6).
  - `recent_sends` lists Shepherdr's sends to the caller during the wait. It is labelled as recent, never as the cause
    of the wake.
  - `still_working` comes from a fresh `hc get` of the same terminal instance. The wait returns on every message, as
    today.
- **The reviewer's report** is deferred (PR 14). It is tied to the turn that began after the worker's request, and
  left out when that link is uncertain.

### L3 Steps

**A step** lives in `.engine/steps.json`, keyed by task id, generation and hand-in attempt.

- **What it is pinned to:** the commit, branch, base and repo it was validated for.
- **The one backoff:** the reset time for a GitHub limit; 1, 2, 5, 10 and 30 min otherwise.
- **The one vocabulary:** quiet "Shepherdr retries at 04:40: <why>". To the person: "Couldn't <step> after 3 tries:
  <why>. <exact action>".
- **How it runs:** in the tick. It reserves its attempt in a short store transaction, runs the slow call outside the
  lock, and fences the result on return (the lease and the task's generation). It is cancelled when the worker takes
  the task back.
- **What it may retry:** only operations already authorized on the same head, never a new decision.

**The steps:**

- **`pr_open` (#305).**
  - **Guard.** It owns the classic wait for this cause (ownership by cause, above), and `attention` keeps Accept
    guarded.
  - **Reconcile first.** Before any write it reconciles by repo, base, branch and head: a PR GitHub already created
    is adopted, never opened twice.
  - **Then the normal continuation:** fresh checks, proof hold, Merge policy. It is written in the same save as
    classic's `pr` field.
  - **Shared backoff.** A failed repo lookup (`github_unreachable()`) and secondary limits use the same backoff.
- **`start`, one recovery per caller.**
  - **The one rule for every caller.** A start never leaves a running row with no agent. On a failure after
    `begin()`, the row goes back to its pre-begin state with classic's `attention` "Couldn't start". Its plan, its
    queue or schedule reservation, its worktree and its brief are kept. Classic shows that state as it is, so a drain
    needs nothing.
  - **Who retries, for each caller:**

    | Caller | Who retries |
    |---|---|
    | Manual `start` | Nobody: the refusal is printed as today |
    | The queue (`tick.py`) | The tick, with backoff under one attempt id |
    | A schedule's direct launch (`automations.py`, possibly before any queue plan exists) | The schedule's next round, which keeps the run's own reservation |
    | The post-merge follow-up (`after_merge.py`'s own `begin()`) | The tick, like the queue |
    | A Triage fix (it runs the manual CLI, then blocks a returned todo) | Triage's fix loop, with the todo kept unblocked while a retry is due |
    | A setup hook (`setup-failed`, an asynchronous callback) | Nobody: it is bound to the launch attempt id and keeps `setup_failed`, so a manual restart reruns setup |
    | Provider refusals (sign-in, quota) | Nobody, ever (Nothing that risks a ban) |

  - **An uncertain `hc run`** is reconciled by terminal instance before any retry.
  - **Branch allocation is not built here.** The branch-held fix (#378) is its own task, running now. This step only
    relies on it.
  - **Surfacing stays this layer's job.** Whatever the cause (a held branch, a refused worktree, a failed hook), a run
    that can't start becomes a `start` stop at its entry point. It stays quiet while a retry can still help, and
    becomes the person's once it can't. A finished run's leftover worktree that keeps blocking the next run is
    exactly that case.
- **The classic retries take L3's backoff and words,** one at a time, each a small switchable change (PR 5):
  - `merge_wait` and #201's limited merge;
  - `cutoff.py`'s reruns of cut-off checks.
  - **Unchanged:** `ready_again.py`'s nudge (a changed head needs the worker's ready, with its review and proof
    gates), `rebased_push.py` and `proof_hold.py`.

**The sync's merge after main moved** stays in `fork/sync`, under the sync run's own lease, not in L3's runner.

- **Review equivalence.** One predicate, `review_holds(reviewed, head)`, is shared by ready and the sync gate: only
  clean base merges since, or the same own changes (`carried_over`). The sync keeps its stricter checks on top:
  release ancestry, fresh checks on the new head, and the exact-tree trial.
- **Automatic retries only behind a server-side guard.** They are on only when main's branch protection requires
  the branch to be up to date (strict status checks, read through GitHub's documented API). Then GitHub refuses a
  merge onto a main that moved, and the race can't produce a merge on a stale base.
  - Without that protection, the run holds as today and names the setting for the person.
- **When main moves,** the same run:
  1. reconciles first: did the merge land?
  2. merges main into the sync branch and pushes;
  3. reruns checks and the trial;
  4. merges once `review_holds()` and the stricter checks pass.
- **Bounded.** Up to 6 tries in 3 h, then it is held to the person. It never waits for the next scheduled run.
- **A merge GitHub accepted that then fails the gate's parent-and-tree check** is a terminal hold to the person,
  never retried.
- **No cross-task lease.** Other merges keep going.
- **What classic can pick up after a flip:**

  | The sync's phase | After a flip to classic |
  |---|---|
  | Before the next try's push | Classic picks it up as it is today |
  | After next pushed a head merged with main | Classic's exact-head gate needs a fresh round on that head. The run is held with those words for the person |
  | Merged | Nothing is left to pick up |

  The run's lease is released only at merged or held.

### L4 Liveness

- **Lanes, not one beat.** After each lane's successful pass, the scheduler writes `.engine/lanes.json`: each lane's
  last success, its last error, and whether `.tick.lock` was held and by whom. It writes at most once a minute, and no
  label is set.
  - The lanes are `tick`, `schedules`, `home` and one per folder.
  - A lane that hit a lock or an error records that instead of a success.
- **An independent watcher.** The service's own tick (`service/jobs.ts`) reads each store's expected work: running,
  ready, queued and scheduled tasks, schedules due, and every folder the store knows, including one the runner
  skipped or can no longer find. It compares that with the lanes.
- **Diagnosis, and when it stays quiet.**
  - What is stale: a lane older than 5 min while it has work, rechecked against the source at expiry.
  - Quiet:
    - active contention (the lock is held by a live process whose own lane is moving);
    - a source that can't be read;
    - an older runner with no lanes;
    - a disconnected machine.
- **Recovery.**
  - A missing runner is replaced by the existing `--ensure`, serialized under a new ensure lock and rechecked after
    an uncertain start.
  - Nothing replaces a live scheduler. `--replace` is deferred until an instance-pinned drain exists.
- **Red, only for a verified failure that needs the person, with the action that resolves it:**
  - a folder that is gone or refuses access: "Schedules for shop can't run: its folder is gone. Remove the space or
    restore the folder";
  - settings the runner can't read;
  - a missing runner that `--ensure` failed to start twice, with the command it failed with.
  - It opens the scheduler's terminal only when one exists. There is one stop per source core, lane and outage.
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
- **Dedupe by cause.** A wait a step owns is projected quiet at the ownership generation the alert path reads too.
  So the ledger never sees a classic `wait:` and a `stop:` for one cause. A plain ask, a formal prompt and a hand-up
  for the same decision are one action: the formal one wins.
- **One Web Push tag per prompt.**
- **A plain ask, pushed only if the person turns it on.** A person-owned plain ask (`chat:`, #426) is never pushed
  today. Under next, pushing it is a setting, off by default (Settings › Notifications › "Also notify when Shepherdr
  asks in plain words").
  - **Shadow first.** It is offered only after the detector's precision has been checked: for two weeks, each match
    is logged with whether the person then answered it.
  - **Identity.** Each ask has its own identity (`chat:<space>:<message id>`) and its own Ask me after deadline.
  - **Checked at dispatch.** When the push is due, the transcript and the open prompts are read again. If the ask has
    been answered, a formal prompt or hand-up now covers it, or it no longer matches, nothing is pushed.
  - **Why it needs care.** "Is the test flaky? I'll check now." can match without asking the person anything
    (`web/shared/plain-ask.ts`).
- **"Alerts reach no device"** is one quiet warning the person can dismiss, linked to Settings › Notifications.
  - **Each route has a typed result:**
    - *accepted*;
    - *failed* (an HTTP error, or a gone subscription);
    - *deferred* (native phone grace);
    - *skipped on purpose* (the device is on screen, a mute, a subscription that doesn't want this action, Off).
  - **When it shows:** a red action's eligible routes all ended *failed*, or no route was eligible while
    notifications are on.
  - **When it doesn't:** it waits for a deferred route to end. It never shows on the first snapshot, right after a
    toggle, or when every route was skipped on purpose.
  - **What clears it:** a later *accepted*.
- **The guarantee's limits, stated on the Engine page:**
  - the first-snapshot rule;
  - the one-hour push TTL;
  - the ledger recording an alert before it is sent;
  - an accepted push doesn't prove the device showed it.

### L7 The prompt rules

These are settings-note rows (only under next) and our own texts, never template edits. The prompt audit's items, by
number:

- **1** is L3's `pr_open`, plus a row telling the Assistant that a ready which printed "run ready again after" needs nothing from it. **6** is L2's `held`. **2** is L1's `comment` stop.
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

**`test/test_flow.py`** runs the whole cooperation. It asserts more than the CLI's words:

- each command's output and exit status;
- every message an agent receives, and who it went to;
- the service snapshot's actions;
- the alerts.

**Where it runs, in two forms:**

- **In CI**, as a new `flow` job in `.github/workflows/check.yml`:
  - It runs herdr-task and the service against a fake `hc` and a fake `gh`. CI provisions no real herdr-core.
  - It checks out two historical refs with `git archive`: the pinned baseline (the full SHA of main the PR starts
    from) and the revert point.
  - Each run has its own scratch store, settings file and data folder. The service runs with its documented scratch
    configuration (`SHEPHERDR_SESSION`, `SHEPHERDR_DATA`, `HERDR_TASK_STORE` and the rest, `docs/develop.md`).
- **On the dev machine, with a real core**, before each engine PR's ready (AGENTS.md: a task runs the tests for what
  it touched):
  - The same cases run on a throwaway herdr-core session: its own `XDG_STATE_HOME` and `XDG_RUNTIME_DIR`, with the
    session named on every command.
  - Agents are script agents.
  - The scratch repo has a unique name, and its worktree folder is removed after.

**The cases:**

1. An Assistant-like caller adds, starts, replies, runs `tell-assistant` and `review-more`.
2. The worker sends status and commits.
   - A message arrives while it is busy (held), then once it is idle (delivered).
   - A message is kept for a later agent and given in its brief.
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
- this branch on classic: equal to main;
- on shadow: equal to main, plus the hash check of task lists, queues, ledger, labels and analytics;
- on next: only the listed differences;
- each supported layer combination;
- a mixed-version peer.

**The transitions.** The same in-flight store is flipped both ways at each step. These cases must each pass:

- a flip between a call's dispatch and its result;
- a flip after GitHub accepted the create but before the step saved it;
- a partition before the lease expires, and after it does;
- stale ownership read by an older service;
- a flip with a reviewer notice held;
- next turned on again after classic moved the task on.

**The revert point.** The revert point's herdr-task reads a store that next wrote and runs the whole flow.

**What a revert keeps.** The flow and prompt checks land in their own commits ("Flow check: …", "Prompt check: …"),
never titled "Engine: …", so a revert keeps them.

## The pull requests, in order

Each PR is "Part of" the issue "Work never stalls unseen", titled "Engine: …", squash-merged, and revertible on its
own. **Each PR starts with its own Codex round** on its slice's design against this spec. Implementation details that
this spec leaves to the PR are settled there and recorded in the PR.

**Supported layer combinations.** A layer acts only when the layers it relies on act too. Any other combination
keeps it in shadow:

| Layer | Acts only with |
|---|---|
| L3's `pr_open` | L5 and L6 on the serving service, reading the same ownership generation |
| L1's red for any cause | L5 and L6 |
| L2 | Nothing |
| L4 | L1 |

**Every acting step has a gate.** It turns on only after:

- at least seven days in shadow on the person's machines;
- the Engine page's records for it checked against what really happened, with no false red and no missed stop;
- the person's yes to turn it on.

**The order:**

0. **The switch.** Modes, the lease, `mode.json`, `herdr-task engine`, the fence at dispatch, `engine.on()` in both
   runtimes, fork/REVERT.md. It proves the lease, acknowledgement and expiry on two throwaway cores. It comes after
   "Flow check: …" and "Prompt check: …".
1. **L1's records and L5's quiet projection,** in shadow. The Engine page.
2. **`progress` and `comment` diagnosis,** in shadow.
3. **L3 `start`:** recovery and surfacing per caller. The branch-held fix (#378) is its own task.
4. **L3 `pr_open`:** ownership by cause and its drain. It acts only once PR 13's ownership-aware alerts are on.
5. **The classic retries take L3's backoff and words,** one per commit.
6. **L2:** the fresh check at every exit, the send log, wait-for's view, drops updating their cause.
7. **L4 lanes:** the watcher, the serialized ensure, the event stream once verified.
8. **The trust card names who asks,** with the Settings › General › Engine row. Screenshots at 390 px and desktop,
   light and dark.
9. **The grouped trust card.** Screenshots.
10. **The sync's merge after main moved** (`fork/sync`): the shared `review_holds()`, the branch-protection guard,
    the checkpoint table.
11. **Triage's unsure post:**
    - Its classic fence and the first attempt stay as they are, with the publisher as the only writer.
    - After a marker reconcile, the card offers "Link the issue" (paste or pick).
    - "Post anyway, may duplicate" is a separate one-shot authorization, bound to the target, the generation and the
      draft's exact revision and hash. Both attempt records are kept, and late evidence settles them.
    - Mode, publisher, privacy and pacing are checked again at dispatch.
12. **The install observed as `stop:`,** read-only.
13. **L6:** ownership-aware `stop:` alerts, per-prompt tags, typed route results, "Alerts reach no device". The plain
    ask's push setting comes after its shadow check and the person's yes.
14. **L7 rows and texts,** then the reviewer's report.
15. **`env` stops.** They stay in shadow for as long as their verification can't be shown to be right.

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
  - Under next it takes over the retry part of `merge_wait`, #201's limited merge and `cutoff.py`. They stay in place
    for classic.

**The method.** A sync's added work is reviewing upstream's changes in the engine areas. The pathspec, literally:

```
mods/tasks/bin/herdr_task/{news,ghnews,tick,commands,agents,helper_wait,reviewers,reviewer_start,automations,scheduler,launch}.py
service/push.ts service/attention.ts service/hub.ts service/hc web/shared/attention.ts core/screens.js
```

The count for each adjacent pair of release tags is `git diff --numstat vA vB -- <pathspec>`, summed. Measured:

| Release pair | Files | Added | Removed |
|---|---|---|---|
| v3.2.14 → v3.2.15 | 1 | 3 | 0 |
| v3.2.15 → v3.2.16 | 2 | 22 | 14 |
| v3.2.16 → v3.2.17 | 0 | 0 | 0 |
| v3.2.17 → v3.2.18 | 0 | 0 | 0 |
| v3.2.18 → v3.2.19 | 8 | 620 | 69 |
| v3.2.19 → v3.2.20 | 5 | 86 | 35 |
| v3.2.20 → v3.2.21 | 8 | 68 | 189 |
| v3.2.21 → v3.2.22 | 6 | 273 | 122 |
| v3.2.22 → v3.2.23 | 0 | 0 | 0 |
| v3.2.23 → v3.2.24 | 0 | 0 | 0 |
| v3.2.24 → v3.2.25 | 1 | 18 | 0 |

- **Totals:** 1,090 lines added and 429 removed over eleven releases.
- **Four releases touched none** of these files.
- **Medians:** 18 lines added over all releases, and 68 over those that changed something.

**What each sync also does** while classic and next both live, even when those files are quiet:

- the CI flow job in every mode and combination;
- the revert point reading next's store;
- the engine's patch tests.

The time this takes is **unmeasured** until the CI job exists. PR 0 records it.

**Agent time has no measured basis yet.** The first two syncs after PR 0 record it in the sync's own run record, and
this section is updated from that. Until then the guess is:

- nothing extra for a quiet release;
- up to an hour for a usual one;
- several hours for one like v3.2.19.

**When the burden starts.** It starts when next diverges (PR 3 onwards), not at PR 0. The sync's PR template gets one
line: "Engine areas changed upstream: …, ported / not needed because …".

## Needs from herdr-core (for the person to decide)

herdr-core is a separate project. We never change it and never file there. The study of its documented API found
that **nothing in it needs to change for this engine**. These gaps would let a layer be simpler:

1. **`hc wait` ends at turn 0** on an agent started with its prompt in its argv.
2. **`hc wait` ends on any message typed to the caller,** with no flag to wait only for the terminal and no word on
   who typed it.
3. **`hc events` has no resume cursor.**
4. **There is no progress signal for a program that reports no status.** The scheduler writes its own lane file.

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
| 4 | Gates sharing `task["wait"]` | Resolved: all engine state in `.engine/`, ownership entries by cause (L1) |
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

Round 3 reviewed the round-2 rewrite: 1 blocker and 13 majors, NOT CONVERGED. Every one was now "partial", none
"open". Round 2's emergency reinstall, Triage's single publisher and the counts were confirmed resolved. What changed:

- **Fleet (the blocker).**
  - Acting needs a renewable 2-minute lease from the serving machine, checked against a monotonic clock.
  - An unreachable machine stays *pending* until its lease has provably expired.
  - Attempts are reserved in short transactions, and slow calls run outside the store lock and are fenced on return.
  - Status tells *fenced* apart from *reconciled*.
- **The engine never writes the task lists.** All of its state is in `.engine/`, so shadow and next don't change
  classic's saves, `read_as`, status merges or analytics. Shadow writes only `.engine/shadow/`, and the flow check
  hashes the rest.
- **The first PR.**
  - Ownership is pinned to ready's hand-in attempt from its first save.
  - The worker gets one instruction, classic's own, and a later ready adopts the step.
  - The drain sends nothing, reconciles an uncertain create, and writes an adopted PR in the same save as its
    continuation.
- **L2's fresh check runs at every delivery exit,** including `take_kept()` and a restart's brief.
  - Causes are typed by instance.
  - An unreadable cause keeps the notice, and failure and exit events are never withdrawn.
  - Outcomes are logged apart.
- **The sync.**
  - Automatic retries only behind branch protection's up-to-date rule.
  - A merge GitHub accepted that then fails verification is a terminal hold.
  - A checkpoint table says what classic can resume after a flip.
- **REVERT.md.** The revert set is derived from first-parent subjects, with no hand-kept manifest. The loop resumes at
  the next unapplied commit, and the state table is longer.
- **Starts.** One recovery per caller (manual, queue, schedule, post-merge, Triage fix, setup callback), and
  provider refusals are never retried.
- **Red needs a verified action only the person can take.**
  - The `progress` cause never turns red by itself: with no Shepherdr running it rides on classic's own red.
  - A comment on a Ready PR whose agent ended has its own producer.
- **Lanes are a file**, not labels, so herdr-core use adds nothing.
  - An independent watcher reads the expected work.
  - Contention stays quiet, and red only for a verified failure with its action.
- **The plain-ask push is the person's opt-in,** after a shadow precision check, with a per-ask identity and a check
  at dispatch.
- **"Alerts reach no device"** uses typed route results.
- **Layer combinations and a shadow-to-acting gate per step.** `pr_open` acts only with ownership-aware alerts.
- **L3 retries only operations already authorized on the same head.** `ready_again`'s nudge is unchanged.
- **Instructions name only commands the fleet supports.** The claim that an older CLI ignores unknown flags is
  removed.
- **The flow check.** A CI job with fakes, plus a real-core run on the dev machine. It compares the messages agents
  receive, and covers partitions, stale ownership and a flip between dispatch and result.
- **`env`.** Typed faults against configured targets, verified in the worker's context. Unknown stays quiet, and no
  raw data goes out.
- **The sync cost.** The literal pathspec and the counts for each pair of releases; the machine time is marked
  unmeasured.
- **Each PR starts with its own Codex round** on its slice. Implementation detail is settled there, and this spec
  fixes the design.

### Round 4

(pending)
