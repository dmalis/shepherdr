# Work never stalls unseen: the engine

## What we build now

This spec is the **long-term map**. After seven Codex rounds that kept finding holes in the parts that act on
their own, and an independent Codex read ("Cut it down"), the person decided what is built now:

- **First observe and show.** The parts that act come later.
- **No engine machinery until something acts.** Each step below is its own small pull request, "Part of" the issue
  "Work never stalls unseen" (#438), and merges on its own.
- **The whole-flow regression check runs on every one,** on a throwaway session.

1. **This spec, as the map,** with this section. [docs/specs/revert.md](revert.md) is cut down to what is actually
   built. PR 0 is trimmed: no modes, lease, `mode.json`, reservations, fences or `engine-remove` until an acting
   part needs them.
   - **Then the flow check, cut down,** so every later PR can run it: `test/test_flow.py`.
     - **It starts with one deterministic path** against fake `hc` and `gh`: add, start, status, one review round,
       ready, merge. It runs on main and on the branch, and the branch must equal main except for the differences
       the PR lists.
     - **It is part of the required PR check.** Before ready, the same path also runs once on a throwaway real core.
     - **Each later slice adds the failure case it protects,** from "The checks every PR runs". 2(c), for example,
       adds a busy task list during `status`.
     - **Deferred until an engine exists:** the other cases, shadow and next, layer combinations, mixed versions,
       transitions, and the revert point's and the removal's runs.
2. **Fixes that need no engine,** each its own PR:
   - **(a) The reviewer wording** (L7, 2380c01641, 157e99f1e2):
     - catch up with main before the review, and record the commit actually reviewed;
     - what to do when the base moves again before ready, with today's review rules spelled out:
       - **A clean merge of the base** onto a reviewed commit keeps the round. So do task changes identical to the
         reviewed ones.
       - **Changed task changes** need a new round while rounds are left.
       - **Once the rounds are used,** ready takes the final commit unreviewed. The worker says so in ready's
         details.
       - **The sync's gate is unchanged:** it still requires a round on its exact head (`tools/sync/gate.py`);
     - `shepherdr-task wait-for` wherever a worker waits on its own reviewer, `reviewer_start.py`'s notice included.
   - **(b) The trust card names who asks** (#285): the role and task of the exact terminal that shows the prompt,
     from its own `shepherdr.role` and `shepherdr.task` labels. A reviewer is labelled a reviewer, even though it is the
     worker's child. When the match is unsure, the words stay generic. It keeps the same card id, count, alerts and
     link.
   - **(c) `status` under a busy task list** (631898790e): the success message says the line was kept, and the kept
     file is removed only after the save that applies it.
     - **Recoverable until that save succeeds.** Today `take_progress()` renames each file to a `.taking` name and
       removes it before the save.
     - **A holder that dies before saving** leaves its `.taking` file behind, and the next holder takes it again.
     - **A newer queued line** for the same task still wins over it.
   - **(d) Typed asks and answers** (7ba1845af7): a worker asks with `shepherdr-task ask`, its Assistant answers that
     exact wait with `shepherdr-task answer --wait <id>`, and a green pull request's quiet worker is told to run ready.
     The design: [typed-asks.md](typed-asks.md).
3. **One quiet, read-only stall view.**
   - **What it shows,** in this order:
     - an install already recorded as held, with its reason, its age and a link to the run; not one a newer install
       superseded, however it was installed (#1089: its commit is an ancestor of installed.json's, so the install
       step's run, `shepherdr update` and an Assistant's install all count; one on the installed commit still shows);
     - then the stall signal Shepherdr already computes (`stall_of()`).
   - **Its switch:** a plugin, `stalls`, in Settings › Plugins (docs/plugins.md). It is on by default, since it is
     quiet only: never counted, never pushed.
     - **Switched off,** it is kept in `everywhere.plugins_off` in the serving machine's settings file.
     - **Off stops its reads,** and an open page starts again without it.
   - **How it reads:**
     - from cached snapshots;
     - outside the scheduler's tick and outside every task-list lock;
     - bounded in size and time.
   - **Its proof:**
     - a test that slow, missing or corrupt observation data changes nothing else: deliveries, task writes, the
       existing cards and alerts;
     - the latency, measured on a slow peer and recorded in the PR.
4. **Then one red case at a time,** each its own PR.
   - **What turns it red:** a fresh record of an action only the person can take. It reuses the existing card when
     the same ask is already there, and clears when the cause is resolved.
   - **In the app first.** Push is a separate change, on the existing push path.
   - **Picked by the data** of every space on the serving machine (its alert ledger, news log and wait records):
     - 4a: an agent on its own menu is red (#498).
     - 4b: no false red: a worker's words that ask nothing are never the person's by their deadline (needs-you.md,
       "When a wait is the person's"). Its pull request ranks the next cases.
   - **Measured by the stall history** from now on (#536), not by one-off scripts over the news log, wait records
     and alert ledger. The same news pass that keeps the stall view keeps every stall `stall_of()` found as one
     episode (`shepherdr_task/stall_history.py`):
     - **An episode:** its task, its kind (quiet or late), first and last seen, and how it ended (answered, worked
       again, went quiet, waiting, ready, done, archived, unseen, or still open).
     - **Bounded:** 30 days, at most 2000 ended episodes, under 1 MB. It is written atomically, and never holds up
       the news.
     - **Holes in the record** (the scheduler down, a list unread) never inflate it: the same mark after one is the
       same stall; anything else ends it as unseen at its last sighting.
     - **Switched off** with the `stalls` plugin, like the view.
     - **Each red case's PR** reads `shepherdr-task stalls --since 7d` from the serving machine before and after: counts
       by kind, how they ended, the median and longest time to resolve, the five longest. It ranks the next case by
       those numbers, and records them in its PR.
     - **Not seeded from the past:** the news log keeps only the last 300 sent batches (about a day and a half) and
       only the stalls that were told, with no mark or end. The alert ledger never holds a stall (stalls are quiet).
       A seed would mix guessed episodes into measured ones, so the history starts empty.

**Out for now:** the parts that act (retries, start recovery, the sync's re-merge, push replay), and the shadow
records they would act on. Each comes later with its own spec and Codex rounds, once real data from step 3 says it's
needed.

The grouped trust card comes after 2(b), if it still earns its keep. The rest of this spec is the map those later
specs start from: its invariant, its rules R1 to R7 and its layers hold for them. Its PR order and its engine switch
are how they would be built, not what is built now.

## The long-term map

**The aim, in the person's words: autonomous operation until Shepherdr needs THEM.** Then they get an alert, come to
the workstation and get things going by answering. Every row below is tested against it: does work go on by itself,
and when it can't, does the alert reach the person wherever they are and open the one thing to answer?

**The scope, the person's decision:** "We've outgrown the original Shepherdr idea, so don't be constrained by the
author's vision of what Shepherdr is. Rebuild the engine." The engine is how work, waits, messages and checkpoints
flow. It is rebuilt here, on these conditions:

- It is built beside today's engine, behind one switch.
- It migrates layer by layer, and each layer has its own switch.
- Going back is a flip. Today's [docs/specs/revert.md](revert.md) covers only what is built now; an acting part's
  spec brings the flip back with it.
- The provider rules, herdr-core's independence and the untouched live Shepherdr hold as before.

## The invariant

Every way work can stop ends, within a bounded time, in one of two ways:

- **(a) Shepherdr handles it.** If it can't, it hands the stop up by a fixed deadline.
- **(b) A red Needs you item** that opens exactly what the person must do.

Nothing is silent. Noise is the main risk: needs-you.md's first complaint is "numerous notifications for almost
anything". So an item turns **red only when only the person can act and its deadline has passed** (or there is no
Shepherdr to act). Everything else stays quiet: a "With Shepherdr · …" line in context, never counted, never pushed.

**Its scope: while the serving machine is up.** That machine holds the push keys, the lease and the hand-up timer,
so its own outage is outside this invariant ("Not covered"). There the person sees the app say it can't reach
Shepherdr, and nothing pushes.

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
  (`tools/sync/gate.py review_round`). The sync's own run hit it (finding 157e99f1e2).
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
| **L1 Stops** (`shepherdr_task/engine/stops.py`) | Every stop has one record per cause, with an owner, a deadline and an exact next action. Nothing is silent | Couldn't start · no progress · tasks not moving on a machine · a dropped message whose cause is still open · a machine fault only the person can fix | Waits nobody saw: #378 and #402 (fixed in their own task; a run that can't start surfaces here), #259, #386, #334, #348, 57ffeac684, 96271e0249. Machine faults: #337–#345, #376, #371–#373, 2e73580612, 0f34f78ce9 |
| **L2 Delivery** (hooks in `news.py`, `ghnews.py`, `reviewers.py`, `reviewer_start.py`, `store.py`) | A message between Shepherdr and an agent is still true when it goes, lands or fails loudly, and every send and drop is on record | Fresh check before send · one send log · drops reported to L1 · wait-for's read-only view of what is held and was sent · reviewer notices kept until accepted · worker writes that land or fail loudly | The Assistant as the only reader: #381, 43f3877985, 88dd79a308. Reviewer notices: #346, #257, #278, f7568f21a9, 60332490a7, 7e74381f34. Worker to Shepherdr: 631898790e. Prompt audit items 2 and 6 |
| **L3 Steps** (`shepherdr_task/engine/steps.py`; the sync's in `tools/sync/`) | A checkpoint step that Shepherdr can finish is finished by Shepherdr, with one backoff and one vocabulary. Only one that can't go on becomes an L1 stop, never "run it again by hand" | First pull request open · start recovery · the merge wait, cut-off, ready-again and rebased-push retries · the sync's merge after main moved | Checkpoints: #305, #308, #312, #315, #367, #311, #299, #281, #357, #380, #385, #401, #411, cec4c6a7c7, 26ee92bd41. The sync: the v3.2.25 hold, 157e99f1e2 |
| **L4 Liveness** (`shepherdr_task/engine/beat.py`, `service/engine/liveness.ts`) | Everything that must keep moving says when each of its lanes last made progress. A stale lane is diagnosed and handed to L1. Nothing live is killed for it | Per-lane beats (tick, schedules, home, each folder) · event stream silence · reviewer past turn 0 | #268, #292, #350, #324, #276, #393, #395, 2aaf629d25, 838f4961e0. Reviewer lifecycle: #212, #4, #255, 77006d980e |
| **L5 Projection** (`web/shared/stops.ts`, hooked into `attention.ts`) | One cause shows once, as one action, where it belongs: quiet while Shepherdr owns it, red only when the person owns it and its deadline passed | `stop:` actions · ownership by cause · trust card named by terminal · grouped trust card | #285 and its six duplicates, d569da7f9a, c34689b952, 94cd340b3c. Identity: #274, #374, cd986bab0b |
| **L6 To the person** (`service/engine/alerts.ts`) | A red action reaches a device the person set up (phone, locked machine, badge, Glance). When none can, the person sees that once | `stop:` alerts with their source · one push tag per prompt · route results that survive a restart · "Alerts reach no device" | #258, #279, 1ed5ffd764, 41a72cfa85, the incident |
| **L7 The prompt rules** (settings-note rows, `test/test_prompts.py`) | No two instructions contradict each other, and every command an instruction names works as written | The prompt audit's 15 items as rows and our own texts · a lint over every instruction | #275, #306, #272, #266, #228, f8528c3c0e, aaf0f69d9a, 0eb8564121, 642b8606ff, 8167889e4d, 2380c01641 |

**Kept outside the generic layers, on purpose.** These keep their own state machines; L1 only observes them:

- **Triage posting** keeps its fence and its one publisher. Its "unsure" post gets its own PR (below).
- **The install** keeps its phases in `tools/sync/state.py`.

The mapping comes from titles and spot reads of bodies. Some placements are low-confidence: #292, #321, #326, #320,
#329, #408.

### Who owns each cause

Each cause has exactly one of each: a **producer** (what notices it), an **executor** (who acts), a **projection** (what
the person sees) and a **terminal outcome**, or an explicit exclusion.

| Cause | Producer | Executor | Projection | Ends as | PR |
|---|---|---|---|---|---|
| Provider prompt (trust, permission, sign-in, question) | Screen watch (classic) | The person, in the terminal | Classic card, named by terminal (L5) | Answered on screen | 8, 9 |
| Task waits: reply, attention, stopped | `wait_record.track()` (classic) | The Assistant, then the person | Classic `wait:`, hand-up | Classic outcomes | — |
| A worker's write that didn't land (status, hand-up) | L2's bounded lock wait | Kept and landed by the list's next holder, or a loud failure | The worker's own output, in plain words | Landed, or the worker's to redo | 6 |
| Couldn't start | L3 `start`, for each caller | That caller's own retry (L3's table) | `stop:` quiet; red only for a verified refusal only the person can fix | Started, withdrawn, or the person's | 3 |
| First PR on a GitHub limit | `finalize()` | L3 `pr_open` | Classic wait, shown quiet while the step owns it | PR open and on to checks. After 3 tries the Assistant's, quiet, with slow retries; the person's only for a verified action only they can take | 4 |
| Merge on a limit, cut-off checks | Their classic code | L3, one backoff and one vocabulary | Classic lines in L3's words | As classic | 5 |
| No progress on a Working task | `stall_of()` plus L1's diagnosis | The Assistant (classic `stalled` news) | Quiet line. With no Shepherdr running, it rides on classic's red "No Shepherdr chat is running here" | Progress, or the Assistant's | 2 |
| A review comment on a Ready PR whose agent ended | A budgeted comment read in `ghnews` | The Assistant: `fix --reason` in scope, else its question tool | Task news, quiet. Never red from the engine | Handed to a worker, or asked | 2, 6 |
| Held news, or a reviewer notice, never delivered | L2 send log; the reviewer watch keeps its notice until classic accepts it | L1 updates the original cause; an undelivered reviewer result is the Assistant's | The original cause's action, reused | As its cause | 6 |
| A lane not moving, or a live runner stuck on a lock | L4 lanes plus the service's watcher, on its own timer | `--ensure` for a missing runner; else the person | `stop:` per source core and lane, red only for a verified failure, with its action | A fresh lane success | 7 |
| The sync held after main moved | `tools/sync/gate.py` | The same sync run, under its own lease, behind branch protection | Its held record, quiet while retrying | Merged, or held to the person after the run's tries | 10 |
| Triage post "unsure" | `triage_publish.reconcile` | The person: link the issue, or post anyway (a separate one-shot yes) | Its own card | Linked or posted | 11 |
| Install held or broken | `tools/sync/install.py` phases | The install step | `stop:` from the phase record, read-only | Healthy, or the person's | 12 |
| A plain ask by Shepherdr | `plain-ask.ts` (#426) | The person | A `chat:` action, counted but never pushed. A decision only the person can make goes through the question tool (L7) | Answered | — |
| An alert reaching nobody | L6 typed route results, saved across restarts | The person (Settings) | One quiet warning | An accepted push | 13 |
| A machine fault only the person can fix | A worker's `alert --kind env` | — | Shadow records only in this plan; a red stop is a later PR per fault (L1) | — | 15 |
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

- **The serving machine owns the mode.** The keys are written only there: `shepherdr-task engine`, or the Settings row,
  both through the service's settings writer.
- **Acting needs a lease.** A machine starts new next work only while it holds a lease from the serving machine.
  - **What it carries:** the mode generation, the acting layers, each machine's capabilities, and a 2-minute term.
  - **Its own timer.** The service renews it every 30 s on each reachable machine, on its own timer with its own
    timeout. It never waits behind `service/jobs.ts`'s tick, so a stuck task tick or a slow peer can't let healthy
    leases lapse.
  - **Bounded on the machine's side.** The machine counts the term from when it *sent* the renewal request, not from
    when the grant arrived, so a delayed reply only shortens it. It checks the term on its own monotonic clock and
    keeps the boot id. A reboot, or a suspend seen as a gap between the boottime and monotonic clocks, voids the
    lease at once.
  - A machine without a valid lease runs classic for new work. So does one that keeps its own settings file, and an
    older shepherdr-task.
- **Each machine says what it runs** in `.engine/mode.json`: the requested generation, the effective mode, the layers
  its code has, and its in-flight attempts.
- **Fencing at dispatch, with the serving machine's registry.**
  - **Reserved twice.** A side effect first reserves an attempt in a short store transaction that checks the lease.
    It also reserves it with the serving machine, which keeps the fleet's attempt registry in its own data. The
    reservation names the operation, what it reconciles by (repo, base, branch and head for a PR; terminal name and
    task label for an `hc run`), and a dispatch deadline inside the lease's term.
  - **No acknowledgement, no dispatch.** A machine that can't reach the serving machine can't reserve, so it never
    dispatches. Partitioned, it starts nothing.
  - **Bounded calls.** The slow call (GitHub, `hc`) runs outside the store lock, with a timeout that ends before the
    dispatch deadline. A call past its deadline is never made.
  - **Fenced on return.** If the lease lapsed or changed meanwhile, the result is recorded, and nothing further is
    done.
- **A lapsed lease stops new work only.** Reserved attempts are reconciled whatever the mode. The reconcile code is
  part of classic's hook too, so it runs under classic and survives a flip. Until an attempt is reconciled:
  - the same operation for that task isn't dispatched again, by next or by classic's hook;
  - the second writer classic could be is safe by design: classic's own `pr_open` keeps a PR that already exists
    for the branch ("already exists", `github.py`), and an `hc run` is checked by terminal name first.
- **Settled is a fact, not a guess (R2).** A client timeout proves nothing about the server, so an attempt is
  settled only by its effect seen by key: the PR for its branch on GitHub, or the terminal by name on its core.
  - **No effect seen** after the deadline leaves the attempt open but harmless. Both operations are idempotent by
    their key, so a late landing is adopted, never repeated.
  - **Once the registry records the PR,** that is where the registry's part ends. The continuation is still the
    source machine's to save (R1), from its own store.
- **What status shows, per machine:**
  - *effective*;
  - *fenced* (no new work, with attempts still open in the registry);
  - *settled* (every attempt in the registry settled);
  - *pending* (unreachable, with attempts open in the registry);
  - *unsupported* (an older shepherdr-task, which has never run next).
- **A flip back is complete** only when every machine is *settled* or *unsupported*.
  - **An unreachable machine** is *pending* while the registry holds an open attempt of its.
    - **A PR attempt** the serving machine settles itself, once GitHub shows the PR for the branch.
    - **An attempt with no effect seen,** such as a terminal on that machine, stays *unknown while its machine is
      away*. It is still fenced, so nothing repeats it.
  - **A pending machine never blocks the flip for anything else.** Every other machine flips at once, and the flip is
    complete for them.
    - The away machine flips when it is next reached. It settles its open attempts first and adopts any effect.
    - **When it never comes back,** the person's yes that it is gone (`shepherdr-task engine forget <machine>`)
      settles its attempts as gone.
  - **The registry, not the machine's store, is the record.** A machine that comes back with its store lost
    reconciles from the registry.

### Ownership by cause, and draining

These rules replace "a classic action for the same task wins", which Codex showed was wrong for the first PR.

1. **Classic's records keep their meaning, and the engine never writes the task lists.**
   - The new engine writes every field classic would write, through classic's own code and words. For the first PR,
     that means `attention` and the wait that keeps Accept guarded.
   - **Where its state lives.** A task's engine state lives in `.engine/<list slug>/`, beside its folder's task
     list, keyed by task id and generation: its stops, steps, ownership entries and send log.
   - **No second lock.** Those files are written only under that folder's own list lock, the one classic takes.
     So classic, the engine and the drain are serialized for a task by one lock, with no second lock to order.
   - **Machine-wide files** (the lease, `mode.json`, the lanes, a machine's stops) sit at `.engine/`'s top level.
     Each has one writer and is replaced whole, atomically.
   - **Classic is unaffected.** A task list is never saved by the engine, so classic's saves, `read_as` comparisons,
     status merges and analytics behave exactly as today.
   - **How the service reads it.** It reads a bounded projection of `.engine/`: stops, ownership and lanes, capped
     in size, through the read it already makes (`core/tasklists.js`). It never reads the send log, which is rotated
     at 1 MB.
2. **Precedence is by cause, not by task.**
   - **Taking a cause.** When a step takes a cause, it writes an ownership entry in `owns.json`. The entry carries the
     task, the hand-in attempt it belongs to (ready's own attempt id, minted at ready's first save), the cause, the
     lease generation, and later the classic wait id once `news_pass` mints one.
   - **Quiet while it owns it.** The serving projector shows that one wait quiet, in the step's words. The alert path
     reads the same projection and the same ownership generation, so it doesn't push it.
   - **Everything else is untouched:** a prompt, an explicit or grouped hand-up, a review, any other cause.
   - **An entry is void once classic's own record shows the cause resolved.** For the first PR, that is `pr` set for
     that hand-in attempt. So a stale entry can never hide a live classic wait.
   - **Acting needs both readers.** A step that needs this (PR 4 onwards) may act only once the serving service and
     the alert path both read `owns` at the same generation. Without them it stays in shadow, so an older service
     never pages for a cause the engine owns.
   - **Accept stays guarded through every save** while an entry is active, including a repeat `ready`'s own first
     save, which today clears `attention` and reopens the store before finalizing. The service's Accept reads the
     entry too, and refuses the local-merge route while it is active.
   - **When the step's quick tries end** (3 tries), the entry stays, and its owner becomes the Assistant, quiet. The
     task news reads "Couldn't open Fix login's PR after 3 tries: <why>. Shepherdr keeps trying every 30 min".
     - The step keeps retrying at the 30-minute backoff while the cause is transient.
     - It becomes the person's only for a verified action only they can take, such as GitHub refusing the repo or
       the sign-in, once its deadline has passed. Exhaustion alone never pages.
3. **One instruction to the worker.** Under next, the worker hears what classic tells it, once: `ready`'s own words
   ("run ready again after HH:MM").
   - **If it runs ready again,** ready adopts the step's state. Both hold the same reservation: the step's attempt,
     reserved under the list lock, under ready's hand-in attempt. Whichever runs second finds the reservation and
     reconciles by repo, base, branch and head instead of creating.
   - **The Assistant's row (L7) reads current ownership:** while the task shows "Shepherdr opens the PR at HH:MM",
     a ready that printed "run ready again after" needs nothing from it. Once that line is gone, classic's rules
     apply.
4. **Draining a flip back** happens before the machine reports settled.
   - Each in-flight call finishes and is fenced on return.
   - An uncertain GitHub create is reconciled first.
   - If the PR exists, one classic save writes it through classic's own `pr` field with its continuation's
     *intent*: the retry guard cleared, and fresh checks, proof hold and Merge recorded as due.
   - The drain never calls the continuation itself. Classic's ordinary path (the tick, Merge policy, `auto`) acts
     only after that save, so nothing merges before the PR record is durable.
   - Only after that save is durable is the ownership entry removed.
   - A crash between the two leaves an entry that is already void (point 2), so classic's record wins.
   - Nothing is sent: the worker already has classic's instruction, and the task is as classic would have left it.
5. **Turning next on again** revalidates every step against the task's generation, commit, branch, base, repo and
   hand-in attempt. It cancels any step classic has moved past.
6. **Off is exactly classic.** Each hook is one `engine.on("<layer>")` call at a call site in upstream's files,
   marked `engine-hook`. An acting part's going-back guide would remove the engine by those marks; today's
   REVERT.md has no such section, since nothing of it is built. Off, the rest (new files) never runs, except
   the reconcile of attempts already reserved (above).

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
| `alert` | Same | `--kind env --fault <kind>` is new. In this plan it only records, in shadow |
| Agents' own prompts | Only the person answers them, in the terminal | Unchanged |
| herdr-core | Documented commands only | Nothing new |

**Instructions already delivered under next keep working after a flip.** Next only ever tells an agent to run
commands that every machine in the fleet supports, with flags they already have: `ready`, `wait-for`, `status`, git.
The lease carries each machine's capabilities, and an instruction a machine's CLI can't run is never sent there. The
parser refuses unknown flags, so nothing relies on an older CLI ignoring one.

## The rules every layer follows

Codex's rounds 4 to 6 kept finding new instances of the same few mistakes, so each mistake is closed here as a rule
for every layer and every PR. A layer's own section only names where a rule applies. **Each PR's own design round
lists every site its slice touches against these rules**, and a site the list misses is a defect in that PR, not in
this design.

**R1 Write-ahead handoff.** Anything one owner hands to another is written durably by the giver before the giver lets
go of it. It is removed only after the receiver durably accepted it, recorded by a receipt with a stable id, so a
second drain delivers nothing twice.

- **Drained in every mode.** The drain of handoff records is part of classic's hook, so it survives a flip, and the
  full removal waits until they are drained.
- **Where it applies:**
  - messages kept for a later agent, given in its brief (`take_kept()`, kept until the matching terminal has its
    brief);
  - kept status lines;
  - reviewer results;
  - a Ready PR's comments, moved between recipients by comment and hand-in identity;
  - push routes, a classic action's carried across a flip with its identity and TTL;
  - a PR's continuation intent on its source machine.

**R2 The engine dispatches only operations that are idempotent by a key, and an uncertain one stays open.**

- **The two operations, and their keys:**
  - opening a PR, by repo, base and head branch. GitHub refuses a second open PR for the same head and base, and
    classic's `pr_open` adopts an existing one;
  - `hc run`, by terminal name and task label on its core.
- **No other side effect is dispatched by the engine.** Merges, pushes and posts stay classic's or the sync's own.
- **Until its effect is seen by key, an attempt stays open,** and nothing repeats it. A late landing is adopted,
  never duplicated.
- **Never marked gone on a guess.** An attempt on a machine that is away is *unknown while its machine is away*.
  It is settled only by positive evidence (the PR or the terminal seen), or by the person's yes that the machine is
  gone.
- **A registry outage stops only engine dispatches.** Classic work never waits on the registry or the lease.

**R3 Exhaustion never pages.** After its quick tries, every executor hands the cause to a named quiet owner with the
next retry time or the next diagnostic step. The executors are L3's steps, start recovery, the sync's retry, and
L4's recovery.

- **The owner:** the task's Assistant, or for a machine-wide cause, the serving space's Assistant and the Engine
  page.
- **Transient causes keep retrying** at the slowest backoff: a GitHub limit, main moving, an unreachable machine.
- **A cause is red only with a verified action only the person can take,** with its remedy, once its deadline has
  passed. Provider refusals are never retried.

**R4 Every unknown has an owner and an outcome.** A cause still unknown after its diagnosis window becomes a quiet
diagnosis owned by the Assistant. It carries what was seen and the one check the Assistant may make, and it is never
red by itself, never acted on destructively. Examples:

- an unreadable source;
- a holder that may be stuck;
- an unrecognised reviewer screen.

The Assistant may still ask the person with its question tool, by its own judgement.

**R5 A guard is checked where the effect is authorized,** at every entry point, not in one screen.

- **The ownership guard on the first PR:** Accept, the CLI's `merge`, Merge policy's automatic merge, and
  post-accept.
- **The sync's install refusal:** both install routes.

Each entry point rechecks the guard under the same lock that authorizes the effect.

**R6 A command that commits in phases says what landed, and its rerun resumes.** Under the bounded lock waits:

- **On failure,** `ready`, a grouped hand-up and the sync's merge report exactly which phases or members landed.
- **A rerun of the same command** resumes the same operation by its id: a grouped hand-up keeps its group id, and
  ready keeps its hand-in attempt.

**R7 One action when a space has no Assistant.** When a quiet cause is owned by the Assistant of a space where none
is running, L5 projects one red action for the space after Ask me after: "No Shepherdr chat is running in shop.
Start it". That holds for Working and Ready tasks and machine-wide causes alike, and its remedy is the person's.
Classic's existing card covers this today only for an inferred wait on a Needs you task (`attention.ts`).

## The layers

### L1 Stops

**A stop record** lives in `.engine/<list slug>/stops.json`, keyed by task id and generation. A machine's stops
(by lane) live in `.engine/stops.json`. Its fields:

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
  - **Not red by itself.** Its only verified human action is "no Shepherdr is running". That is R7's one action for
    the space, and the stop adds its line there: "Fix login: no progress for 50 min". With an Assistant running, the
    stop stays the Assistant's, and the line is quiet on the task.
- **`comment`, a review comment on a Ready PR whose agent has ended** (prompt audit item 2).
  - **The producer.** A budgeted read of review comments in `ghnews`, for Ready tasks with no live agent. Today it
    returns before reading when no agent is resting, so nobody reads the comment.
  - **Owner: the Assistant, quiet.** The comment goes to it as task news, bound to the current hand-in, with its
    link.
    - **Its text is an observation, not an instruction.** It is quoted as "a comment on GitHub", and it grants no
      authority to restart, merge or widen scope.
    - **When the Assistant may hand it to a worker.** Only where classic would already deliver GitHub news to the
      worker: `shepherdr-task fix <task> --reason "<the comment>"`. Never for a handed-in Triage fix, whose GitHub news
      excludes worker delivery (`ghnews.py`), and never past another restart restriction classic has.
    - **Otherwise, or when unsure,** its own question tool or a hand-up. Those are classic's red, raised by the
      Assistant's judgement, never by the engine.
  - **The engine never turns it red** and never reopens a task. Its only job is that the comment is read.
    - **Kept until read.** An unread comment is a handoff (R1), keyed by comment and hand-in. If the worker ends
      after classic marked the comment seen but before it was delivered, the comment moves to the Assistant.
    - **With no Assistant running,** it is one line on R7's action for the space.
- **`machine.<lane>`.** From L4.
- **`env`**, a machine fault only the person can fix (PR 15, last). **In this plan it records in shadow only and
  never pages.** A red `env` stop needs, per fault kind, a documented read-only check that is conclusive in the
  worker's actual launch context (its cwd, environment and guard, as `launch.py` builds them). Each such check is
  designed and proven in its own later PR. Until then, the records show the person what would have paged.
  - **The report.** A worker's `alert --kind env --fault <ssh-host-key|temp-folder|missing-tool> --target
    <configured name>` is a claim, not a page. The target must be one Shepherdr knows: a repo remote from git
    config, the task temp root from settings, a tool named in the repo's setup.
  - **What can't be verified today.** For a host key, `ssh-keygen -F` shows only that an entry exists, not that
    it mismatches the failed connection. So a host-key fault stays a claim. Each target keeps its own record and
    clears on its own evidence.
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

L2 adds these:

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
- **The reviewer watch's one-shot notices are retained until classic accepts them.**
  - **Today** they go out through classic's `send_or_hold`, and the watch sets `asked` or `told` even when that
    call failed and kept nothing (`reviewers.py`), so the worker never hears.
  - **Under next,** the flag is set only once classic accepted the notice: sent, or held in `.held.json`. A failed
    send is tried again on the next pass, and the notice keeps its typed identity through the hold and a restart.
  - **Kept apart from the live scan.** A terminal result (error, blank, frozen, ended) is written pending, by
    reviewer instance, in `.engine/<list slug>/`, *before* the watch ends the reviewer. So it survives the reviewer
    leaving the live list, a failed first send, and a restart.
  - **When nobody receives it.** One bounded fallback covers both a result that never entered the hold and one that
    entered it but was never delivered. It becomes a `review` stop owned by the Assistant, quiet, in its news: "Fix
    login's reviewer ended in an error, and its worker never heard".
  - This is L2's one change to a producer, behind the delivery layer's switch.
- **The reviewer's report** is deferred (PR 14). It is tied to the turn that began after the worker's request, and
  left out when that link is uncertain.

**From the worker back to Shepherdr** (631898790e). A worker's command that writes the task list (status, alert,
hand-up, ready) is a message to the Assistant. One that doesn't land, and that the worker reads as landed or as
refused, is a lost message. Today (`store.py` `take_lock()`, `commands.py` `STATUS_WAIT = 5`):

- `status` waits 5 s, then queues its line for the list's next holder (#1490). But its note starts "The task list is
  busy right now", which reads as a refusal, so the worker reruns it by hand.
- The hand-up paths (`hand_up_mark`, `hand_up_settle`) wait 5 s and then refuse with "busy … Try again in a moment".
- Most other commands pass no wait and block on the lock with no limit, so a stuck holder hangs the worker silently.

L2 adds one rule for every command a worker or reviewer runs: **within a bounded wait (about 30 s), each write
either lands, or is kept and lands without a rerun, or fails loudly.**

- **Kept: only a status line.** Its note says so in plain words, never beginning with "busy": "Saved; it shows on
  the task within a minute. Nothing to rerun".
  - **Kept until it lands.** The kept line stays on disk until the save that applies it is durable. Today the
    consumer (`take_progress()`) deletes the claimed file before saving the list, so a crash loses a write the worker
    was told was saved. The fix is built now, without the engine ("What we build now", 2(c)): save first, then
    delete, and a leftover `.taking` file is taken again. A newer line for the same task supersedes it.
  - **Drained in every mode.** Every holder of the list applies kept lines, as today, whatever the mode.
- **Fails loudly: everything else,** a hand-up included. A hand-up is bound to its wait and its group, so it is never
  deferred. It exits non-zero with what landed and the one action (R6): "Handed up Fix login; Fix signup's task list
  was busy for 30 s (the scheduler holds it). Run the same command again: it finishes the group".
- **The wait covers every lock take** in the command, including a re-take after a slow call, not only the first. A
  command that has already committed a phase (`ready`) reports that phase and resumes from it on a rerun (R6).
- **No silent hang.** A wait past the limit names the holder (the scheduler, or which command), the same diagnosis
  as L4's.
- The command list and the exact wait come from PR 6's own design round. `test/test_prompts.py` checks that no
  worker-facing note reads as a refusal when the write was kept.

### L3 Steps

**A step** lives in `.engine/<list slug>/steps.json`, keyed by task id, generation and hand-in attempt.

- **What it is pinned to:** the commit, branch, base and repo it was validated for.
- **The one backoff:** the reset time for a GitHub limit; 1, 2, 5, 10 and 30 min otherwise.
- **The one vocabulary:** quiet "Shepherdr retries at 04:40: <why>". To the Assistant, after 3 tries: "Couldn't
  <step> after 3 tries: <why>. Shepherdr keeps trying every 30 min". To the person, only for a verified action only
  they can take: "Couldn't <step>: <why>. <exact action>".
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
    that can't start becomes a `start` stop at its entry point.
    - It stays quiet with the Assistant while retries go on (R3).
    - It becomes the person's only for a verified action only they can take: a setup hook that failed, a folder
      that's gone, a repo that refuses access. A finished run's leftover worktree that keeps blocking the next run is
    exactly that case.
- **The classic retries take L3's backoff and words,** one at a time, each a small switchable change (PR 5):
  - `merge_wait` and #201's limited merge;
  - `cutoff.py`'s reruns of cut-off checks.
  - **Unchanged:** `ready_again.py`'s nudge (a changed head needs the worker's ready, with its review and proof
    gates), `rebased_push.py` and `proof_hold.py`.

**The sync's merge after main moved** stays in `tools/sync`, under the sync run's own lease, not in L3's runner.

- **Review equivalence.** One predicate, `review_holds(reviewed, head)`, is shared by ready and the sync gate: only
  clean base merges since, or the same own changes (`carried_over`). The sync keeps its stricter checks on top:
  release ancestry, fresh checks on the new head, and the exact-tree trial.
- **Automatic retries only behind an enforced, server-side guard.**
  - **When they are on:** only when GitHub enforces "branch must be up to date" on main for the identity that
    merges. That means the effective rules for the branch (GitHub's documented branch-rules and branch-protection
    endpoints, rulesets included), with no bypass for that identity: not an admin past an unenforced protection,
    and not a ruleset bypass actor.
  - **Why it is enough:** then GitHub refuses a merge onto a main that moved, so the race can't produce a merge on a
    base nobody checked.
  - **When it can't be shown,** for any reason, retries are off. The run holds as today and names the setting for
    the person. Whether main is protected that way today is for PR 10 to read, not assumed here.
- **Every merge attempt is checkpointed** in the sync's state file, each step saved before the next begins:
  1. *dispatched* (the head and the expected parent);
  2. *reconciled* (did it land, and as which commit?);
  3. *verified* (the gate's parent-and-tree check on that commit).
  A run that dies, or a flip, resumes from the last saved checkpoint and never merges again until *reconciled*.
- **When main moves,** the same run:
  1. reconciles first: did the merge land?
  2. merges main into the sync branch and pushes;
  3. reruns checks and the trial;
  4. merges once `review_holds()` and the stricter checks pass.
- **Bounded, then quiet (R3).** Up to 6 quick tries in 3 h. It never waits for the next scheduled run.
  - **Main still moving after that** is transient. The run keeps trying at the slowest backoff, owned by the sync
    task's Assistant, quiet.
  - **It is held to the person** only for a verified action only they can take: a conflict needing a human choice,
    a check that fails on the merged tree, or a review round the run can't get.
- **A merge that landed but fails verification** is a terminal hold to the person, never retried.
  - The hold names the sync's merge commit and outlives the run.
  - **Both install routes refuse any candidate that contains it**, the commit itself or any descendant: the release
    install, and "Install each merge" (`install-main`), which pins main's current tip. So an ordinary merge on top
    can't ship it.
  - **The same refusal holds while a sync merge is only *dispatched*** (its outcome unknown) or *reconciled* but not
    yet *verified*. No candidate on main installs until it is settled.
  - Only the person's explicit settle clears it.
  - The hold and the install routes' check are `tools/sync`'s own code, outside the engine paths. So they hold under
    classic too, and survive the engine's removal.
- **No cross-task lease.** Other merges keep going.
- **What classic can pick up after a flip:**

  | The sync's checkpoint | After a flip to classic |
  |---|---|
  | Before the next try's push | Classic picks it up as it is today |
  | Next pushed a head merged with main | Classic's exact-head gate needs a fresh round on that head. The run is held with those words for the person |
  | *Dispatched*, not yet *reconciled* | The reconcile runs first, under the run's lease (it is part of classic's hook, like L3's attempts). Classic does nothing until then |
  | *Reconciled* as landed, not yet *verified* | Verification runs. A failure is the terminal hold above |
  | *Verified* | Nothing is left to pick up |

  The run's lease is released only at *verified* or at a hold.

- **When the sync's worker dies** with a checkpoint open (*dispatched*, or *reconciled* but not *verified*), a
  recovery job in `tools/sync` takes the checkpoint over, whatever the mode.
  - **Its own path.** The scheduler's `schedules` lane runs it, outside the task tick's global lock, with a timeout
    on every call.
  - **Exclusive.** It takes the sync state's own lock, and only after the run's worker is verified gone: its
    terminal no longer exists. So no surviving merge command runs beside it.
  - **Read-only:** git and GitHub reads. It never merges and never pushes. A further try needs the sync task's own
    run.
  - **Its outcomes:**

    | It finds | Then |
    |---|---|
    | The merge proven absent (main doesn't contain the head) | The refusal is released, and the checkpoint goes back to "before the next try" |
    | The merge verified | The refusal is released |
    | A proven mismatch | The terminal hold, with the person's action: "Revert the sync merge <sha>, or settle it" |
    | An unreadable result | It stays open and is retried with backoff, owned by the sync task's Assistant, quiet (R4) |

  - **Installs resume on their own.** When the refusal is released, an install that waited on it is run again by its
    own route. A candidate proven not to contain the suspect merge was never refused.

### L4 Liveness

- **Lanes, not one beat.** After each lane's successful pass, the scheduler writes `.engine/lanes.json`: each lane's
  last success, its last error, and whether `.tick.lock` was held and by whom. It writes at most once a minute, and no
  label is set.
  - The lanes are `tick`, `schedules`, `home` and one per folder.
  - A lane that hit a lock or an error records that instead of a success.
- **An independent watcher.** The service reads each store's expected work and compares it with the lanes:
  - **What it reads:** running, ready, queued and scheduled tasks, schedules due, and every folder the store knows,
    including one the runner skipped or can no longer find.
  - **Never behind what it watches.** It runs on its own timer, apart from `service/jobs.ts`'s awaited tick, with a
    timeout on every call. So a stuck task tick or a slow peer can't hide a stale lane, and the lease renewal (its
    own timer too) can't lapse behind it.
  - **One peer can't starve the others.** Under next, `jobs.ts`'s work for each machine runs on its own, with its own
    timeout. A hung helper on one machine then delays only that machine, and its lane shows it.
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
  - a missing runner that `--ensure` failed to start twice, with the command it failed with;
- **A holder that may be stuck is never red** (R4). No outside evidence can tell a wedged process from a long or
  blocked operation.
  - **Who gets it.** After 30 min it is a quiet diagnosis to the Assistant and on the Engine page, with the holder's
    command, how long it has held the lock, and its CPU time and children.
  - **The one check the Assistant may make** is reading the holder's terminal. Shepherdr never kills it.
  - **Once the holder is gone,** `--ensure` starts a new runner.
  - **One folder can't block the others.** Under next, the tick runs each folder's pass under that folder's own
    lock, with its own timeout. A blocked folder then stalls only its own lane.
- **Grouped by cause.** Lanes stale because of one verified cause (one stuck holder, one unreachable machine) are
  one stop, not one per lane.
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
  - The role and task come from the exact terminal that shows the prompt: its own `shepherdr.role` and `shepherdr.task`
    labels, never its parent's (a reviewer is the worker's child, labelled reviewer).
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
- **A plain ask stays as #426 built it:** a `chat:` action, counted in Needs you but never pushed.
  - **Why it isn't pushed.** The detector (`web/shared/plain-ask.ts`) matches "Is the test flaky? I'll check now."
    The Assistant asked nobody there, and an answer from the person wouldn't prove the ask needed them.
  - **The pushed route is the formal one.** L7's row tells the Assistant to ask with its question tool when only the
    person can decide, and those prompts already alert.
  - A pushed plain ask would need labelled evidence of a decision only the person could make. It is left out of this
    plan ("Not covered").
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
  - **No crash window, for every red push:** `stop:` alerts and the formal prompts and hand-ups alike, since they
    share the path.
    - **Today** the ledger is saved before the push is sent (`service/main.ts`), and native grace lives only in
      memory.
    - **Under next,** the route intent is saved first, under the notification identity. Only then may the ledger's
      dedupe suppress a later push for that identity. Then comes the send, then the result.
    - **A restart** reads every open intent and revalidates its action: still red, still the person's.
    - **A source that can't be read after the restart** keeps the intent pending until it can be read, or until the
      push TTL (1 h) has passed.
    - It then settles each route within a bounded time, sending at most once more under the same tag.
- **The guarantee's limits, stated on the Engine page:**
  - the first-snapshot rule;
  - the one-hour push TTL;
  - an accepted push doesn't prove the device showed it.

### L7 The prompt rules

These are settings-note rows (only under next) and our own texts, never template edits. The prompt audit's items, by
number:

- **1** is L3's `pr_open`, plus a row telling the Assistant that, while the task shows "Shepherdr opens the PR at
  HH:MM", a ready that printed "run ready again after" needs nothing from it. **6** is L2's `held`. **2** is L1's
  `comment` producer.
- **3 and 4** (plain asks): live since #426. The row is extended to name open work outside tasks, such as the repo's
  issues.
- **5:** the start-screen notice names `shepherdr-task wait-for`.
- **7–9:** "Tell the person" texts say "set your status and ask with your question tool". A new row: "Blocked and
  the Assistant could answer: plain chat. Only the person can decide: your question tool."
- **10:** a row, "Ask me after: N min".
- **11:** a row explaining `<shepherdr-overview>`, `<shepherdr-health>` and `accept-failed`.
- **12:** `tell-assistant` carries the person's own words.
- **13:** reminders end with `ready --told`.
- **14 and 15** are checked before anything is built on them.
- **The lint over every instruction** (built for classic: "Briefs that work as written", #306 and its siblings):
  `brief_check.py` reads each shepherdr-task line a brief names with shepherdr-task's own parser. add, edit and a schedule's
  add and edit refuse a hand-in the task can't do (`ready --told`/`--nothing` outside a schedule; in a worktree task,
  `ready --pr` or `gh pr create`); a command or flag shepherdr-task lacks is only a heads-up. The Assistant's session note
  carries the rest (only flags that exist; a done-when that needs what a don't forbids is settled in the brief), and a
  task with no commit of its own records its review round on its artifact (`reviewed --proof`, `research_review.py`).
- **Reviewer notices and provider refusals** (Nothing that risks a ban).
  - **Being fixed for classic** by its own task, "No CLI switch after quota" (#434, not yet on this branch). After it,
    the reviewer error notice no longer sends a worker to the other CLI after a quota, rate-limit, sign-in or
    unplaced error, and tells it to ask the person instead. Next builds on that and adds only the rest below.
  - **Under next, a retry needs positive evidence of a local failure.** Either advice ("start it once more", or
    the other CLI) is offered only then: the CLI not installed, or its process exiting with a local error the code
    recognises (a crash, a missing file). "The prompt is too large" counts only when the evidence is local, such as
    the CLI's own size error.
  - **Everything else is observation and handoff:** a provider refusal, an unknown error, a blank screen, a freeze.
    The words: "Your reviewer <name> stopped before its findings (<what it showed>). It is no review round. Don't
    restart it or switch CLIs: ask the person with your question tool".
  - **A screen nobody recognises is never ended** by the watch under next. It may be a trust, permission or sign-in
    prompt (`reviewer_start.py`), so it is left for the person.
  - **Both producers follow the same rule:** the error notice (`reviewers.py`) and the start-screen notice
    (`reviewer_start.py`, which today tells the worker to end and restart an unknown screen). Both go through the
    idle-only news path.
  - **A notice the worker never receives** is handed to the Assistant (R1, R4).
  - **The order.** This applies before any other new reviewer behaviour acts, PR 6's reviewer notices included.
- **Catch-up before review** (2380c01641), built on #419's reviewed-HEAD wording. In a worktree task with review on:
  "Before your review round, fetch and rebase onto `<base>`'s newest. Record the round on the commit the reviewer
  read. Before ready, if `<base>` moved, catch up again: ready takes the round if your own changes are unchanged, and
  asks for one if they changed while rounds are left. Once they are used, ready takes your final commit unreviewed:
  say so in its details." The sync's gate still requires a round on its exact head.

**`test/test_prompts.py`** checks that every `shepherdr-task` and `hc` command line named in a template, the brief, a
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
  - It runs shepherdr-task and the service against a fake `hc` and a fake `gh`. CI provisions no real herdr-core.
  - It checks out two historical refs with `git archive`: the pinned baseline (the full SHA of main the PR starts
    from) and the revert point.
  - Each run has its own scratch store, settings file and data folder. The service runs with its documented scratch
    configuration (`SHEPHERDR_SESSION`, `SHEPHERDR_DATA`, `SHEPHERDR_TASK_STORE` and the rest, `docs/develop.md`).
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
- a partition with an attempt in flight, before and after the lease lapses, and the serving machine settling it;
- a partitioned machine that can't reserve, so dispatches nothing;
- a repeat `ready` while the step owns the first PR: Accept stays guarded through its first save;
- an ordinary merge on top of a sync merge whose verification failed: neither install route takes the new tip;
- the sync's worker killed with a checkpoint open: the tick reconciles and verifies it;
- a kept status line and a crash between its save and its file's removal: the line lands once;
- a reviewer ended by the watch before its notice was sent: the notice still reaches its worker, or the Assistant;
- a flip between a reviewer ending and classic accepting its notice: the notice is drained once, by its receipt;
- the CLI's `merge` while a PR create is reserved: refused until the attempt is settled (R5);
- a restart that dies after `take_kept()` and before the new terminal has its brief: the kept messages are given
  once (R1);
- a grouped hand-up that times out half way: it reports which members landed, and its rerun finishes the group (R6);
- a formal prompt's push route pending across a flip: settled once by classic's path;
- a reboot or a suspend voiding the lease;
- a crash between the drain's classic save and the removal of its ownership entry;
- a sync merge dispatched, then the run killed, before it was reconciled;
- a service restart with a push route pending or deferred;
- a reviewer notice whose send failed, sent on the next pass;
- a worker's `status` while the list lock is held: it lands with its plain note, and nothing is rerun;
- stale ownership read by an older service;
- a flip with a reviewer notice held;
- next turned on again after classic moved the task on.

**The revert point.** The revert point's shepherdr-task reads a store that next wrote and runs the whole flow.

**The removal.** The CI job runs `tools/engine-remove` on a scratch copy, then the classic checks
(below, "The way back by code").

**The way back by code is proven on every PR.** The engine is removed by its marks, not by picking commits, so no
merge method or sync adaptation can hide a change from it:

- **Its own paths.** All engine code lives in `shepherdr_task/engine/`, `service/engine/`, `tools/sync/engine/`,
  `web/shared/stops.ts`, `web/plugins/engine/` and its patch entry `docs/specs/patches/<the engine issue's
  number>.json` (the loader's naming), with that entry's tests.
- **Marked hooks.** Each hook in another file is one line marked `engine-hook`, or a block between `engine-hook
  begin` and `engine-hook end`. That covers the `engine.on()` calls, the L7 settings-note rows and the reviewer
  notice's refusal rule.
- **Enforced.** `test/test_repo.py` refuses any reference to an engine path outside those paths, except on a marked
  line. That holds for an upstream sync's adaptations too.
- **The removal.** `tools/engine-remove` deletes the engine paths and the marked lines.
- **Nothing escapes it.** For every PR titled "Engine: …", CI runs the removal on the PR's head and on its base. The
  two results must be identical.
  - So any change an engine PR makes outside its paths and marks fails the PR, including an unmarked change to a
    default, a branch or a guard.
  - A change meant to stay, like `review_holds()` or the sync's install refusal, lands in its own PR, not titled
    "Engine: …". It is reviewed as a permanent change to classic.
- **The CI job.** On a scratch copy, it runs the removal, then `bunx tsc`, the web build, `bin/sync-shared --check`,
  `test/test_repo.py`, the fork's patch validation (`tools/sync/patches.py`) and the flow check on classic, which
  must equal main's classic run.
- **What it keeps.** The flow and prompt checks live outside the engine paths, so the removal keeps them.

## The pull requests, in order

**This is the map's order, not what is built now** ("What we build now", at the top). Only these parts of it are
built now, without the switch:

- **From 8:** the trust card's title only. No Settings › General › Engine row.
- **From 12:** the held install as a quiet line from its existing record. No `stop:` action.
- **From 14:** L7's catch-up and `wait-for` wording. No reviewer's report.

Everything else here is future work, PR 0 and the removal by `engine-hook` marks included: it waits until an acting
part needs it.

Each PR is "Part of" the issue "Work never stalls unseen" (#438), titled "Engine: …", squash-merged, and revertible on
its own. **Each PR starts with its own Codex round** on its slice's design against this spec. Implementation details that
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

0. **The switch.** Modes, the lease on its own timer, `mode.json`, `shepherdr-task engine`, the durable reservation and
   the fence at dispatch, `engine.on()` in both runtimes, the `engine-hook` marks and `tools/engine-remove` with
   its CI job, and docs/specs/revert.md.
   - It proves the lease, acknowledgement, a lapse with an attempt in flight, and a reboot, on two throwaway cores.
   - It comes after "Flow check: …" and "Prompt check: …".
1. **L1's records and L5's quiet projection,** in shadow. The Engine page.
2. **`progress` diagnosis** in shadow, and the `comment` producer (news to the Assistant).
3. **L3 `start`:** recovery and surfacing per caller. The branch-held fix (#378) is its own task.
4. **L3 `pr_open`:** ownership by cause and its drain. It acts only once PR 13's ownership-aware alerts are on.
5. **The classic retries take L3's backoff and words,** one per commit.
6. **L2:** the fresh check at every exit, the send log, wait-for's view, drops updating their cause, the reviewer
   watch keeping its notices until accepted, and worker writes that land or fail loudly within a bounded wait.
7. **L4 lanes:** the watcher on its own timer, the stuck-lock stop, the serialized ensure, the event stream once
   verified.
8. **The trust card names who asks,** with the Settings › General › Engine row. Screenshots at 390 px and desktop,
   light and dark.
9. **The grouped trust card.** Screenshots.
10. **The sync's merge after main moved** (`tools/sync`): the shared `review_holds()`, the enforced up-to-date
    guard, the dispatched, reconciled and verified checkpoints, and the verification hold both install routes
    respect.
11. **Triage's unsure post:**
    - Its classic fence and the first attempt stay as they are, with the publisher as the only writer.
    - After a marker reconcile, the card offers "Link the issue" (paste or pick).
    - "Post anyway, may duplicate" is a separate one-shot authorization, bound to the target, the generation and the
      draft's exact revision and hash. Both attempt records are kept, and late evidence settles them.
    - Mode, publisher, privacy and pacing are checked again at dispatch.
12. **The install observed as `stop:`,** read-only.
13. **L6:** ownership-aware `stop:` alerts, per-prompt tags, typed route results saved across restarts, and "Alerts
    reach no device".
14. **L7 rows and texts** (with the reviewer error notice's refusal rule), then the reviewer's report.
15. **`env` records,** in shadow only.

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

- **The new code:** the engine paths (`shepherdr_task/engine/`, `service/engine/`, `tools/sync/engine/`,
  `web/shared/stops.ts`, `web/plugins/engine/`), and the flow and prompt tests.
- **The hooks:** marked `engine-hook` lines in upstream's files.
- **The behaviour next replaces:** fresh sends, steps, lanes, stop projection.
- **The fork's patch entries:** the engine adds its own entry to `docs/specs/patches/` (the patch list the sync checks),
  with tests for every upstream behaviour it relies on.
  - Under next it takes over the retry part of `merge_wait`, #201's limited merge and `cutoff.py`. They stay in place
    for classic.

**The method.** A sync's added work is reviewing upstream's changes in the files the engine hooks into or relies
on. The pathspec, literally:

```
mods/tasks/bin/shepherdr_task/{news,ghnews,tick,commands,agents,helper_wait,reviewers,reviewer_start,automations,scheduler,launch,github,store,cutoff,wait_record}.py
service/push.ts service/attention.ts service/hub.ts service/hc service/jobs.ts service/main.ts service/actions.ts
web/shared/attention.ts core/screens.js core/tasklists.js
```

The count for each adjacent pair of release tags is `git diff --numstat vA vB -- <pathspec>`, summed. Measured:

| Release pair | Files | Added | Removed |
|---|---|---|---|
| v3.2.14 → v3.2.15 | 3 | 26 | 1 |
| v3.2.15 → v3.2.16 | 2 | 22 | 14 |
| v3.2.16 → v3.2.17 | 1 | 4 | 3 |
| v3.2.17 → v3.2.18 | 1 | 4 | 1 |
| v3.2.18 → v3.2.19 | 12 | 846 | 86 |
| v3.2.19 → v3.2.20 | 8 | 210 | 39 |
| v3.2.20 → v3.2.21 | 10 | 120 | 250 |
| v3.2.21 → v3.2.22 | 9 | 546 | 206 |
| v3.2.22 → v3.2.23 | 1 | 8 | 0 |
| v3.2.23 → v3.2.24 | 1 | 9 | 1 |
| v3.2.24 → v3.2.25 | 2 | 20 | 0 |

- **Totals:** 1,815 lines added and 601 removed over eleven releases.
- **Every release touched at least one** of these files.
- **Six of the eleven** changed fewer than 30 lines.
- **The median** is 22 lines added.
- **These totals are a sample:** the files named above, chosen by hand.
  - **From PR 0 on,** the sync's pathspec is derived, not kept by hand. It is every file with an `engine-hook` mark
    (`git grep -l engine-hook`), plus the files the engine's patch entry lists as relied on, the alert ledger and
    hand-up paths among them.
  - **The conflict surface is the marked lines,** not these totals. A change that doesn't touch one needs only a
    read, and the mark check and the CI removal job show at once when a hook moved.

**Two costs, kept apart.** The verification cost recurs on every sync from PR 0 on, while the porting cost (below)
starts only once next diverges.

**What each sync also does** while classic and next both live, even when those files are quiet:

- the CI flow job in every mode and combination;
- the revert point reading next's store, and the CI removal job;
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

- **The serving machine asleep or down.** It holds the push keys, the lease and the hand-up timer, so the invariant
  is scoped to while it is up. It needs its own design, such as a second machine taking over serving, which is the
  person's product decision.
- **A pushed plain ask** (L6). It needs labelled evidence of a decision only the person could make, and an
  eligibility rule that rejects asks that resolve themselves.
- **A red `env` stop** (L1). It needs, per fault, a conclusive read-only check in the worker's launch context. In
  this plan `env` only records, in shadow.
- **A historical reinstall** (going back to an older install tag without a merge). It is not supported: REVERT.md
  uses the switch or a revert PR.
- **A reviewer's quality loss** (#250, #252, #270, #273, #325, #328) is not a stop. It is its own issue.

## Nothing that risks a ban

- **Agents' prompts.** Nothing answers or drives them. Group rows open terminals.
- **Agents' files.** No agent settings, auth or tokens are read or written.
- **Machine faults.** `env` only records in this plan, and never changes trust, SSH or sandbox settings.
- **Provider refusals.** No start is retried after one, and no reviewer notice advises a restart or another CLI after
  one (L7).
- **The reviewer's report.** It reads only the local transcript the chat view already reads. Its PR updates the
  dated table in `docs/agents-and-terms.md`, as does the trust card's.
- **Only documented `hc` and the existing `gh` calls.** No retry on another agent after a quota refusal. "No CLI
  switch after quota" (#434) also removes Settings' Backup agent row, and the engine adds no such path.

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
- **The sync's retry stays in `tools/sync` under its own lease.** There is no cross-task merge lease. A shared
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

Round 4 judged the design at the spec level, with implementation detail left to each PR's own round: 1 blocker and
10 majors, NOT CONVERGED.

**Already resolved in design:** shadow isolation, start callers, layer combinations and older services, L3's
authorized-only retries, the CI flow job, and Triage's one-shot authorization.

**What changed:**

- **A lapsed lease stops only new work (the blocker).**
  - Attempts are reserved durably before dispatch, and their reconcile runs whatever the mode.
  - The same operation is never dispatched again until it is reconciled.
  - A flip completes only at *reconciled* or *unsupported*. There is no *expired* state: an unreachable machine
    stays *pending*, and one that never comes back is removed with the person's yes.
  - The term counts from the renewal request, on a monotonic clock. A reboot or a suspend voids it.
  - Renewal runs on its own timer, never behind `jobs.ts`'s tick.
- **One lock for classic and the engine.**
  - A task's `.engine/` files sit beside its list and are written only under that list's lock.
  - The drain's classic save comes first, then the ownership entry is removed. An entry is void once classic's
    record shows the cause resolved.
  - The Assistant's row reads current ownership.
- **The sync.**
  - Retries need enforced up-to-date rules for the merging identity, bypasses included, and are off when that's
    unknown.
  - Dispatched, reconciled and verified checkpoints.
  - A verification hold that both install routes respect, kept in `tools/sync`'s own code.
- **The full way back is removal by marks,** not commit picking.
  - Engine code lives in its own paths, and hooks are marked `engine-hook`, enforced by `test/test_repo.py`.
  - `tools/engine-remove` removes it, and CI runs that on every PR.
- **Reviewer notices are kept until classic accepts them.** An undelivered terminal result becomes the Assistant's.
- **A Ready-PR comment goes to the Assistant,** which hands it on with `fix --reason` or asks. The engine never
  turns it red, and precedence holds only within one cause.
- **The watcher runs on its own timer,** with bounded calls. A live runner stuck on a lock is a red stop with the
  person's action, and the serving machine's outage is now the invariant's stated scope.
- **Push routes survive a restart:** pending and deferred states are saved apart from the ledger.
- **The plain-ask push leaves this plan.** Its detector can't tell a decision only the person can make, and the
  formal question tool is the pushed route.
- **Reviewer error notices** no longer advise a restart or another CLI after a provider refusal. That is filed as
  feedback for classic too.
- **`env` only records in shadow.** A host-key check can't prove a mismatch.
- **Smaller fixes:** the service reads a bounded projection and never the send log. The churn pathspec now includes
  `jobs.ts`, `main.ts`, `actions.ts`, `core/tasklists.js`, `github.py`, `store.py`, `cutoff.py` and
  `wait_record.py`.
- **The person's addition** (631898790e): worker writes land, are kept and land on their own, or fail loudly
  within a bounded wait, never reading as a refusal when they were kept (L2).

### Round 5

Round 5: 2 blockers and 9 majors, NOT CONVERGED. Resolved in design: plain asks unpushed, `env` in shadow only, and
the bounded service read. What changed:

- **The serving machine keeps the fleet's attempt registry (blocker 1).**
  - An attempt is reserved there, with a dispatch deadline, before any dispatch, so a partitioned machine
    dispatches nothing.
  - Settling is a fact: the deadline plus the call's timeout has passed, and the effect has been looked up.
  - The flip completes at *settled*, and a lost machine or a lost store changes nothing.
- **The sync's hold blocks descendants (blocker 2).**
  - Both install routes refuse any candidate containing an unverified or failed sync merge, including while its
    outcome is unknown.
  - The tick takes over a dead run's open checkpoint, read-only.
- **The first PR.**
  - Accept stays guarded through every save, a repeat ready's included.
  - The drain writes the continuation's intent, and classic's ordinary path acts after it.
- **After 3 tries a cause goes to the Assistant, quiet,** with slow retries. Exhaustion never pages, only a verified
  action only the person can take does.
- **The removal can't miss a change.** Each engine PR's stripped head must equal its stripped base. The engine's
  patch entry is inside the engine paths, and the fork's patch validation runs on the result.
- **Reviewer results are written pending, by instance, before the watch ends the reviewer.** One fallback covers a
  result that never entered the hold and one that was never delivered.
- **Ready-PR comments.** They are bound to the hand-in and quoted as observations. They are handed to a worker only
  where classic already would: never for a handed-in Triage fix.
- **A stuck holder pages only on fresh evidence that it is idle,** read twice 5 min apart. Under next one machine
  can't starve another in `jobs.ts`, and stale lanes are grouped by cause.
- **Route intent is saved before the ledger can dedupe,** for every red push, formal prompts included.
- **Reviewer retries need positive evidence of a local failure.** Everything else is handed off, and an unrecognised
  screen is never ended.
- **Worker writes.**
  - A kept status line is deleted only after its save.
  - A hand-up fails loudly instead of being deferred.
  - The wait covers every lock take.
- **The churn figures are a sample.** From PR 0 the pathspec is derived from the `engine-hook` marks and the patch
  entry.

### Round 6

Round 6: 2 blockers and 9 majors, NOT CONVERGED. Resolved in design: the full removal, subject to the drain, and the
churn method. Most of the findings were new instances of a few classes, already met in rounds 4 and 5. So this round
added **"The rules every layer follows" (R1 to R7)**, each closing a class, and pointed every known site at them:

- **R1 Write-ahead handoff.** It covers kept messages through a restart's brief, kept status lines, reviewer results
  across a flip, Ready-PR comments between recipients, push routes of classic actions across a flip, and a PR's
  continuation on its source machine.
- **R2 Only key-idempotent dispatches, and uncertain stays open.**
  - A timeout no longer settles anything.
  - A terminal on an away machine is never marked gone on a guess.
  - A pending machine blocks only itself, and `engine forget` takes the person's yes.
  - A registry outage stops only engine dispatches.
- **R3 Exhaustion never pages.** The sync keeps retrying while main moves, and is held only for a verified human
  action. Start recovery stays quiet with the Assistant.
- **R4 Unknowns have an owner.** A possibly stuck holder is never red; it is a quiet diagnosis to the Assistant. Under
  next, folders are isolated in the tick.
- **R5 Guards at every entry point.** The CLI's `merge` is included.
- **R6 Phased commands report what landed and resume.** This covers a grouped hand-up and `ready`.
- **R7 One space-level action when no Assistant runs.** It replaces reliance on classic's card, which covers only an
  inferred wait.

**Also changed:**

- **The sync's dead-run recovery** is a `tools/sync` job:
  - it runs outside the tick lock, with exclusive takeover after the worker is verified gone;
  - it has four outcomes;
  - installs resume when its refusal clears.
- **Both reviewer notice producers follow the refusal rule** and go through the idle-only path. The classic part is
  already fixed by "No CLI switch after quota" (#434), which this spec now points at.
- **The engine's patch entry** follows the loader's `<issue>.json` naming.

### Round 7

Round 7 judged the rules R1 to R7: 3 blockers and 8 majors, NOT CONVERGED.

**Resolved in design:** removal by marks, R5's guard (with PR 4 to pin Accept's lock scope), the churn method, and
the Ready-PR comment's recipient policy.

**Still open,** each in a part that *acts*:

- **R2 has a fourth state it doesn't name.** A machine can die after its reservation and before it dispatches, so
  the operation never ran. That needs per-state evidence: reserved, authorized, proven unsent, outcome unknown.
  Terminal names aren't a strong enough key either.
- **A flip can report settled while a PR's classic continuation is still owed** by its source store.
- **R1 assumes a receipt the delivery boundary doesn't give.** `hc send` and a launch report no acceptance, so
  uncertain deliveries need an owner of their own.
- **The sync's recovery can lift the install fence while a sent merge request may still land.** The "revert it"
  remedy doesn't clear a guard keyed on ancestry.
- **Some red cases still rest on failed attempts**, not on a proven human-only remedy: two failed `--ensure`, a
  failing hook or check, the post-flip fresh round.
- **A sync run that dies between tries** has no resume owner.
- **R6 needs each operation's scope pinned** (members, wait generations, the head) before its first change.
- **R4's diagnosis can't reach the Assistant** while the stuck holder blocks the tick that delivers news.
- **R7 can duplicate classic's own no-Assistant card,** or fire while classic is reviving the Assistant.
- **Push replay across a flip** has two dispatchers and no durable replay limit.
- **Blank and frozen reviewers** are still ended on weak evidence.

## Where the rounds stand (for the person)

**The trend, by round:**

| Round | Blockers | Majors | Where |
|---|---|---|---|
| 1 | 5 | 12 | The first draft, which patched classic |
| 2 | 5 | 10 | The first engine draft |
| 3 | 1 | 13 | Everywhere, all partial |
| 4 | 1 | 10 | Mostly the acting parts |
| 5 | 2 | 9 | The acting parts and delivery |
| 6 | 2 | 9 | The acting parts and delivery |
| 7 | 3 | 8 | The acting parts and delivery |

**What the numbers say.** Since round 4 every blocker has been in a part that **acts**:

- retrying and opening the first PR;
- start recovery;
- the sync's automatic re-merge;
- replaying pushes;
- moving messages across a flip.

Each of these needs exactly-once behaviour across machines, crashes and flips. Each round closes one corner and
finds the next.

The parts that only **observe and show** have had no blocker since round 3:

- the stop records (L1), in shadow, and their quiet or red projection (L5);
- the lanes and their diagnosis (L4), without the stuck-holder page;
- the alerts with typed route results (L6), without replay across a flip;
- the trust card naming who asks, and the grouped card;
- the prompt rules and their lint (L7);
- the fresh check before a send (L2), which only withholds and never resends.

**The person's decision,** after an independent Codex read ("Cut it down"): observe and show first, with no engine
machinery, each step its own small PR ("What we build now"). The recommendation it came from: build the observing
parts first and keep every acting part in shadow.

- **What the person gets:** every stall becomes visible, quietly or as a red item that opens the one thing to do,
  with nothing new acting on their work.
- **The acting parts come later, one at a time.** Each gets its own spec and Codex rounds, starting from its shadow
  records, so its design is judged on real data, not edge cases on paper.
- **The cost:** the stalls that only an acting part fixes stay visible but are fixed by hand until then. That is the
  first PR held by GitHub's limit, a start that failed, and the sync starved by a busy main.
