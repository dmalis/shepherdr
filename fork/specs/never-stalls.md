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
showed up in a new place. Most of them come from eleven mechanisms. Each earlier fix patched one checkpoint, with its
own retry, its own words and its own notice. None of them made the next stall visible.

- **The incident.** A space's Shepherdr finished its tasks, asked in plain chat text, and sat idle while 100+ issues
  waited. Nothing showed it.
- **A busy main starved the Upstream sync** (v3.2.25 held). Main moved during the sync's merge while other tasks
  merged. The re-merge needed a review round the run no longer had, and its next try is the next scheduled run, a day
  later. Each busy day can push it back another day.
- **The same stall, filed again and again.** #285 was filed seven times (six closed as duplicates), #305 five times
  and #388 thirteen times. A record per cause would have been one item, seen once.
- **Two checkpoints disagree about the same fact.**
  - Ready accepts a review carried over a clean base merge (`commands.py carried_over`, #741, #1178). The sync's gate
    wants a round on the exact head (`fork/sync/gate.py review_round`). The sync's own run hit it (finding
    157e99f1e2).
  - The Settings block says `wait-for`, because `hc wait` ends at turn 0. The reviewer start-screen notice still says
    `hc wait` (`reviewer_start.py:53`).
- **Two instructions in the wrong order.** The brief says to review, then fetch and rebase before ready
  (`launch.py:628`, upstream's SHEP-320 sentence, after the review sentence). So the reviewed commit and the shipped
  one differ, and an unclean rebase leaves the shipped one unreviewed (finding 2380c01641).

So the engine below puts the guarantee in a few layers. A piece of work relies on the layer that owns its guarantee,
and doesn't build its own.

## The hierarchy: invariant → layers → pieces → issues

The invariant is held by six layers, each guaranteeing one thing. A layer relies on the ones above it and never
redoes their work. **Owner layer** owns a stop's guarantee; the others only read its record.

| Layer | It guarantees | Pieces | Issues and findings (mechanism clusters) |
|---|---|---|---|
| **L1 Stops** (`herdr_task/engine/stops.py`) | Every stop has one record with an owner, a deadline and an exact next action, so nothing is silent | Couldn't start · went quiet (stall) · scheduler not moving · a dropped message whose stop is still open · environment faults only the person can fix · Triage post that couldn't be verified | Waits nobody saw: #378, #402, #259, #386, #334, #348, 57ffeac684, 96271e0249. Environment faults: #337–#345, #376, #371–#373, 2e73580612, 0f34f78ce9 |
| **L2 Delivery** (`herdr_task/engine/deliver.py`) | Every message from Shepherdr to an agent is delivered when it is still true, held where it can be seen, or turned into an L1 stop when it is dropped. Each delivery leaves a receipt | News, GitHub news, reviewer notices, ready-again, through one path · wait-for's view of Shepherdr's own sends · held news shown to a worker inside wait-for | The Assistant as the only reader: #381, 43f3877985, 88dd79a308. Reviewer notices: #346, #257, #278, f7568f21a9, 60332490a7, 7e74381f34. Prompt audit items 2, 6 |
| **L3 Steps** (`herdr_task/engine/steps.py`) | Every checkpoint step (start, hand-in, pull request, merge, sync merge, install, Triage post) is a durable continuation with one backoff and one vocabulary. Only a step that can't go on becomes an L1 stop, never "run it again by hand" | First pull request open · merge on a limit · start retry and branch allocation · sync merge after main moved · Triage attempt generations · install held or broken | Checkpoints: #305, #308, #312, #315, #367, #311, #299, #281, #357, #380, #385, #401, #411, cec4c6a7c7, 26ee92bd41. Schedules and Triage: #409, #254, 1a3887f713, the v3.2.25 sync hold and its gate rule (157e99f1e2). Install: #43, #302, #304, #307, #309, #314, #319, #362, #363, #369, #379 |
| **L4 Liveness** (`herdr_task/engine/beat.py`, `service/engine/liveness.ts`) | Everything that must keep moving says when it last made progress. A missed beat raises an L1 stop, and nothing live is killed for it | Scheduler beat after a successful pass · event stream silence · reviewer past turn 0 · a worker hung in a tool (covered by its stall) | #268, #292, #350, #324, #276, #393, #395, 2aaf629d25, 838f4961e0. Reviewer lifecycle: #212, #4, #255, 77006d980e |
| **L5 Projection** (`web/shared/stops.ts`, a hook in `attention.ts`) | A stop shows once, where it belongs: quiet while Shepherdr owns it, red only when the person owns it and its deadline passed. A classic action for the same task always wins | `stop:<id>` actions · quiet lines · trust card named by terminal · grouped trust card | #285 and its six duplicates, d569da7f9a, c34689b952, 94cd340b3c. Identity: #274, #374, cd986bab0b |
| **L6 To the person** (`service/engine/alerts.ts`) | A red stop reaches a device: phone, locked machine, badge, Glance. When no device can be reached, the person sees that once | Alert projection for `stop:` · one push tag per prompt · sustained "Alerts reach no device" | #258, #279, 1ed5ffd764, 41a72cfa85 |
| **L7 The prompt rules** (settings-note rows, `test/test_prompts.py`) | No two instructions contradict each other, and every command an instruction names works as written | The prompt audit's 15 items, as rows and fixed refusal texts · a lint over every instruction | #275, #306, #272, #266, #228, f8528c3c0e, aaf0f69d9a, 0eb8564121, 642b8606ff, 8167889e4d, 2380c01641 (rebase after review) |

The mapping comes from titles and spot reads of bodies. Some placements are low-confidence: #292, #321, #326, #320,
#329, #408.

### Earlier point fixes the layers replace or contradict

Under the new engine these stop being separate mechanisms. Under classic they stay exactly as they are.

- **Each checkpoint's own retry and words.** These become one L3 step type each, with one backoff and one vocabulary:
  - `rebased_push.py`, `merge_wait` and `cutoff.py`;
  - `ready_again.py` and `proof_hold.py`;
  - `finalize()`'s "run ready again after HH:MM", which contradicts assistant.md:87's "never run ready for it";
  - the sync gate's exact-head rule.
- **Reviewer notices sent directly with `send_or_hold(parent, …)`** (`reviewers.py`, `reviewer_start.py`). They have
  their own once-only rule and no freshness check (#346). They go through L2.
- **`wait-for` as a retry loop around `hc wait`.** L2 gives it what it lacked: which wakeups were Shepherdr's own
  sends.
- **The planned `gate_track()` beside `track()`** (this spec's first draft) is dropped. It would have shared the
  `task["wait"]` slot and broken its generations, news and hand-ups (Codex, round 1). L1's record is separate.
- **Triage's `absent` special case** becomes an L3 attempt generation.
- **Filing duplicates by hand.** An L1 stop keyed by its cause is one item, however often it shows up.

## How the new engine sits beside the old one

**It overlays, and replaces nothing in place.** This rule is what keeps the cooperation unbroken and the revert a
flip:

1. **Classic's own records keep their meaning.** The new engine still writes every field classic would write (a
   task's `attention`, `wait`, `pr`, its news lines), with classic's words. Its own records sit beside them, in fields
   and files classic never reads (`stops`, `steps`, `$HERDR_TASK_STORE/.engine/`). Classic's store keeps unknown keys
   as they are (`store.py save()` writes the list it read).
2. **The new engine only adds actions.** It retries a step, hands a stop up, delivers a held message with a fresh
   check, or projects a stop. It never changes what a classic command prints, refuses or exits with. Where its layer
   is on, it also stops classic from doing the same thing twice: classic's own notice for that one case isn't sent.
3. **A classic action for the same task wins.** The person never sees a stop and a classic card for one thing.
4. **Off is exactly classic.** With the switch off, no new code path runs: each hook is one
   `if engine.on("<layer>")` at a call site in upstream's files, and the rest lives in new files.

### The switch

- **The setting.** `everywhere.engine` is `"classic"` (the default) or `"next"`. `everywhere.engine_off` lists the
  layers kept classic while the engine is next (`["steps", "liveness"]`), the way `plugins_off` lists plugins.
- **Read in two places.** herdr-task reads it in `settings.py`. The service reads it through its settings reader,
  once a pass, so a flip takes effect within one tick (15 s) and needs no restart.
- **Other machines.** It travels the way Everywhere settings already reach other machines. PR 0 checks that path and
  names it in REVERT.md. Until then this is unverified.
- **The command.** `herdr-task engine [classic|next|status] [--layer <name> --on|--off]` sets it under the settings
  file's lock and prints what is on.
  - It is the person's decision: the Assistant runs it only on their ask.
  - A Settings row (Settings › General › Engine) comes with L5's PR. It is UI, so it needs screenshots.
- **Which layer is live.** Each layer turns on only with the engine next, the layer not in `engine_off`, and its code
  shipped. A layer not built yet is classic whatever the setting says.

### What must not change

Under **classic**, nothing changes: the flow check compares this branch on classic with main, field by field.

Under **next**, these contracts stay as they are. Where a layer changes a word or a step, that change is listed here
on purpose.

| Contract | Kept as is | The new engine's only differences |
|---|---|---|
| The Assistant's commands: `add`, `start`, `edit`, `reply`, `tell-assistant`, `review-more`, `fix`, `alert`, `show`, `list` | Flags, refusals, printed words, exit status | New optional JSON fields only |
| The worker's commands: `status`, `reviewed`, `ready`, `wait-for`, `feedback` | Same | `ready` on a rate-limited first PR still prints its words and exit status. L3 then opens the PR itself, and the task's card says so. `wait-for` adds `held` and `sent` fields (L2) |
| News: `told`, `waiting`, `working-again`, `ready`, `done`, `failed`, `needs-you`, `stalled`, `accept-failed`, `feedback`, `wait="<id>"`. Only to an idle agent, held while it is busy | Events and words | Checked once more just before delivery: a notice that is no longer true isn't sent (L2). A 6-hour drop whose stop is still open becomes an L1 stop instead of disappearing |
| Templates (`assistant.md`, `worker.md`, `reviewer.md`, upstream's) | Untouched | L7's fixes are settings-note rows, which classic leaves out, and our own refusal and notice texts |
| The brief, its Settings block, the Reviewer line, start notes | Untouched | The reviewer start-screen notice says `wait-for`. The brief's catch-up sentence says to rebase before the review round, then again before ready (L7) |
| Labels `herdr.task`, `role`, `agent`, `alert`, `resume`, `chat.read` | Untouched | `herdr.beat` on the scheduler's own terminal only |
| The wait record (`task["wait"]`: ids, kinds, generations, `prev`, outcomes, hand-up) | Untouched, and never written by the new engine | L1's stops are a separate record with their own ids |
| Attention ids `need:`, `hands:`, `review:`, `alert:`, `wait:`, `chat:`, `triage:` | Untouched | `stop:<id>` is new. A classic id for the same task wins |
| Review: rounds counted per commit, `reviewed`, ready's gate, Must fix, the reviewer watch's turn-0 rules | Untouched | The sync's gate accepts a review carried over as ready does (L3) |
| Ready, merge, the Merge policies, proof hold, install | Same commands, same merge route | L3 retries what classic left for "ready again" or a day-later run |
| Agents' own prompts (trust, permission, sign-in) | Only the person answers them, in the terminal | Unchanged. The grouped card's rows each open one terminal |
| herdr-core | Documented commands only | `hc label` on the scheduler's own terminal, the event stream's heartbeat |

**The flow check (every PR).** `test/test_flow.py` runs the whole cooperation on a throwaway herdr-core session (its
own `XDG_STATE_HOME` and `XDG_RUNTIME_DIR`), with a throwaway store, a scratch git repo and a fake `gh`:

1. An Assistant-like caller adds and starts a task. Its agent is a script.
2. The worker sends status and commits. A message arrives while it is busy (held), then once it is idle (delivered).
3. A reviewer round is recorded against a commit, then carried over a clean base merge.
4. The worker says ready. The check covers a proof hold and each Merge policy.
5. The merge happens and the task is done. Then post-accept and the install's guards run.

It checks every refusal text and exit status it meets, the brief, its Settings block and Reviewer line, start notes,
labels, news lines (including busy holds and the 6-hour drop), and `wait`, `up` and `prev`.

- **Three runs.** It runs on main (a `git archive` of main, the baseline), on this branch with the engine classic
  (must equal the baseline) and with it next (may differ only in each layer's listed differences).
- **One more case.** A store written by next is read by the revert point's herdr-task (a `git archive` of its tag),
  which must run the same flow.

## The layers

### L1 Stops

**A stop record** sits on the task (`task["stops"][<kind>]`) or, for a machine-wide stop, in
`$HERDR_TASK_STORE/.engine/stops.json`. Its fields:

- `id`, minted on its own (`s` + 10 hex);
- `kind`, `owner` (`shepherdr`, `assistant`, `worker` or `you`), `mark` (what makes it the same stop);
- `first`, `deadline`, `step` (what Shepherdr does next, in words), `tries`, `why`, `first_why`;
- `outcome` (`resolved`, `moved-on`, `gone`) and `up` (handed to the person).

**How a stop runs:**

1. One stop per cause. The same mark keeps the same id across heuristic changes, so a stall that flips between
   quiet and late is one stop.
2. Until its deadline it is quiet ("With Shepherdr · …").
3. At the deadline, a stop Shepherdr owns is handed up: its owner becomes `you`, with the exact action. A stop the
   person owns is red from its deadline.
4. A stop closes when its cause is gone, checked afresh.

**The first kinds.** Each has an owner, a deadline and what the person sees:

- **`start`, Couldn't start.** A start attempt failed at its real boundary, before or after `begin()`. That includes
  a caller that caught `Fail` and saved a running task with no agent (Codex 9).
  - Owner: Shepherdr. L3 retries it with backoff.
  - Deadline: when a retry can't help (a refusal only the person can fix), or 3 failed tries.
  - The person sees: "Couldn't start <task>: <why>", which opens the task. One stop per shared schedule problem, not
    one per run.
- **`stall`, Went quiet.** It comes from `stall_of()`. The `stalled` news line and schedule event stay as they are.
  - Owner: the Assistant, while L2's receipt shows a live Assistant took the `stalled` line. Shepherdr when no
    Assistant runs, its news was dropped, or it has been held past the deadline.
  - Deadline: 30 min after the stall was confirmed when no Assistant reads it (about 50 min after the last activity).
    2 h when an Assistant took the news and the task is still quiet.
  - Until the deadline it is a quiet line only, since a long build looks the same (Codex 7).
  - The person sees: "<task> went quiet 50 min ago and no Shepherdr is reading", which opens its terminal.
- **`machine`, Tasks aren't moving.** From L4.
- **`dropped`, A message that never arrived.** L2 dropped a held message after 6 h, and the stop it was about is
  still open. That stop is handed up at once, and the drop is named.
- **`env`, Only you can fix this machine.** A worker reported an environment fault with `herdr-task alert --kind
  env` (new), for example an SSH host key or a refused temp folder. It is one stop per machine and cause, not one
  per task (#337–#345 were one cause).
- **`sync`, the sync is held.** Waits are bounded, as L3's sync step sets them.

**Not stops (deliberately quiet).** These move on by themselves or show neutrally where they live:

- checks still running, and GitHub's merge queue;
- a task queued on capacity or on another task;
- a schedule's check that found nothing;
- a machine that can't be read ("Can't check <machine> right now").

The `approval` stop of the first draft is dropped. `needs_approval` also covers changes requested, which may be the
worker's, and nothing says the person is the one to approve (Codex 8). Requested changes keep their PR news.

### L2 Delivery

**One path, `deliver(to, kind, key, text, fresh)`,** carries news, GitHub news, reviewer notices and ready-again:

- **The same rules as today.** It goes only to an idle agent, holds while the agent is busy, and keeps classic's
  words.
- **Fresh at delivery.** `fresh()` is checked again just before sending: a reviewer notice whose screen is gone, or
  whose reviewer moved on, is withdrawn, not sent.
- **One key per notice.** Its key is the reviewer instance plus the finding, not a text prefix (Codex 12).
- **A receipt.** Each delivery records `delivered_at` beside the message, in its existing queue. L1 reads receipts
  to know whether the Assistant took a `stalled` line.
- **A drop becomes a stop.** At the 6-hour drop, if the message's stop is still open, the drop is an L1 `dropped`
  stop. Otherwise it is dropped as today.

**wait-for under L2.** These are additive JSON fields. A wakeup is never ignored:

- **`sent`.** When hc wait ends on `message`, wait-for checks L2's ledger for a Shepherdr send to the caller in that
  moment. If there was one, `sent` carries its text, so the worker reads Shepherdr's own notice without scraping its
  screen.
- **`held`.** wait-for also returns `held`: messages Shepherdr holds for the caller because it is busy. A Codex
  worker looping in wait-for never goes idle, so they were never delivered (prompt audit item 6). Its own command
  output is a delivery to itself, so they are marked delivered.
- **The wait still returns on any message, as today** (Codex 10). A message from the person or the Assistant is
  never delayed. It adds `still_working: true` from a fresh `hc get` of the same terminal instance (pinned by id),
  so the worker knows to run it again after reading.
- **The reviewer's report** is deferred to the last PR (Codex 11). It is tied to a boundary: the reviewer's final
  message of the turn that began after the worker's request, read from its session log the way the chat view already
  reads local transcripts. It is left out when that link is uncertain. It is advisory: `hc read` and
  `reviewed --commit` stay.

### L3 Steps

**A step** is a durable continuation on the task (`task["steps"][<name>]`) or the machine (`.engine/steps.json`).

- **What it is pinned to:** the task's generation and the commit, branch, base and repo it was validated for.
- **What it records:** its tries and next try.
- **The backoff, the only one:** the reset time for a GitHub limit, else 1, 2, 5, 10 and 30 min.
- **Its words, the only ones:** quiet "Shepherdr retries at 04:40: <why>". Red "Couldn't <step> after 3 tries:
  <why>. <exact action>".
- **Its lifecycle:** it runs in the tick under the store lock, revalidates after any lock release, and is cancelled
  when the worker takes the task back.

**The first steps:**

- **`pr_open`, the first pull request on a GitHub limit (#305).**
  - What classic does: `ready` still prints "run ready again after HH:MM" and writes classic's `attention`, which
    keeps Accept guarded (Codex 3).
  - What the step does: it opens the PR after the reset with the same `pr_open()`. It reconciles an uncertain open
    (by branch) before writing again, then runs the normal continuation after an open: fresh checks, proof hold and
    Merge policy.
  - Projection: the attention projects as the step's quiet line, not red.
  - A failed repo lookup (`github_unreachable()`) and secondary limits use the same backoff.
- **`merge`.** #201's limited merge wait moves into the step runner unchanged.
- **`start`.** It retries a failed start with backoff, after reconciling an uncertain `hc run` against the real
  terminal.
  - Branch allocation in it (#378, #402): the automatic slug path has no cap, and git's create is the final
    authority, retried only on a freshly confirmed collision.
  - `--branch`, `{n}` and `{key}` patterns, taken-PR behaviour and registered-worktree reuse are unchanged (Codex
    16).
- **`sync_merge`, the sync's merge after main moved** (the v3.2.25 hold).
  - The sync gate takes a review carried over the same way ready does (`carried_over`: only clean base merges since,
    or the same own changes).
  - Main moving no longer spends a round.
  - A merge that failed only because main moved is retried by the step within the hour, with a short merge lease:
    other merges in this space wait up to 10 minutes while the sync merges. It never waits for the next scheduled
    run.
  - Seen in the sync's own run (finding 157e99f1e2): `review_round()` compares the last round's head with the PR's
    head exactly. The step calls ready's `carried_over()` instead, and the PR pins both rules with one shared test,
    so they can't drift apart again.
- **`triage_post`.**
  - "Couldn't verify the post", not "absent": a clean search can't prove a post isn't there (Codex 5).
  - It keeps gh's first error and the attempt's identity, and fences that attempt from auto-post and batches.
  - A fresh Yes on its own card binds to a new attempt generation, consumed once under the row lock, with the marker
    and target checked again before sending. The card names the duplicate risk.
- **`install`.** The install step's held or broken phase becomes a `sync` stop with the phase's own record as its
  action. It doesn't retry: its own state machine stays the authority.

### L4 Liveness

- **The scheduler's beat.**
  - When it is set: after a successful pass, counting schedule and home work (not on round entry, not on a lock
    skip), at most once a minute.
  - How: the scheduler labels its own terminal `herdr.beat=<epoch s>`.
  - Reading it: the service reads label events it already receives. An older runner, a source not yet read and a
    disconnected machine stay "unknown", never stale (Codex 13).
- **A stale beat** is older than 5 min while that machine has work. It is checked again at expiry.
  - If the scheduler is gone, the existing `scheduler --ensure` replaces it. That runs serialized under a new
    `.scheduler.ensure.lock`, rechecks afresh, and rechecks after an uncertain start.
  - If the scheduler is alive, nothing kills it: a long round can hold a GitHub write (Codex 2). Instead an L1
    `machine` stop is opened, red after 10 min: "Tasks on <machine> aren't moving". It opens the scheduler's
    terminal, for diagnosis, and names `herdr-task scheduler --ensure --replace`. That new flag is only the person's.
    It waits for the tick lock and then replaces the scheduler.
  - One stop per source core and outage, so alias changes, short link drops and service restarts don't page again.
- **The event stream.** The service measures silence on the event channel, apart from terminal streams. After three
  missed heartbeats it resubscribes and reloads the map as on `missed`. Reconnects close active terminal streams,
  and the PR handles that.
  - Before relying on the 15 s heartbeat, the PR verifies it on a throwaway core.
- **A reviewer past turn 0** that reports `working` with an unchanged screen for 20 min is an advisory L2 notice to
  its worker, through the fresh-at-delivery path. It is never ended for it.
- **A worker hung in a tool** (proof publishing, browser timeouts) stops changing its log, so it is caught as an L1
  `stall`.

### L5 Projection

- **`stop:<id>` actions**, built in `web/shared/stops.ts` and hooked into `projectAttention`.
  - Their validation is their own: the service doesn't make a stop's kind match `needs` (Codex 4).
  - A classic `need:`, `hands:`, `review:`, `wait:` or prompt action for the same task wins.
- **The trust card names who asks.** "Codex reviewer for Fix login: trust this folder?"
  - The role and task are resolved from the exact terminal: its parent, its `herdr.task` and `herdr.role`.
  - Unknown stays "An agent: trust this folder?", never a guess (Codex 6).
  - The words live in `core/screens.js TRUST.titleFor()`. `TRUST.title` stays for old callers.
- **The grouped card**, a second PR after the naming. It groups two or more open trust prompts in one verified
  folder, on one source core, through `web/src/card-group.tsx`: "2 Codex reviewers in shop want folder trust".
  - Each row is one prompt keyed by prompt and terminal, with the CLI's choices shown as text and one **Answer in the
    terminal** control that opens that row's terminal.
  - There are no Trust or No buttons. Shepherdr never presses keys in an agent's prompt, not even on a tap (Codex 1;
    `service/actions.ts` refuses `scr-*` answers).
  - A notification for one prompt opens its row directly, through group creation, collapse and closure.
  - Each prompt stays its own Needs you action and count.
  - A row closes from its own terminal's fresh screen.
- **The quiet lines.** "With Shepherdr · Opens its pull request at 04:40", "With Shepherdr · Went quiet 25 min ago",
  "With Shepherdr · Retrying the sync's merge at 14:10".

### L6 To the person

- **`alertsOf()`** gets a projection for `stop:` actions, including machine-wide ones, which have no task. Glance and
  voice include them.
- **Each prompt gets its own Web Push tag,** so a second prompt on one task doesn't replace the first on the lock
  screen.
- **"Alerts reach no device"** is one quiet, dismissible warning, linked to Settings › Notifications.
  - When: notifications are on and no device has had an accepted push for a red action for 24 h, or no subscription
    is left.
  - Not when: notifications are Off, or the space is muted. One device failing while another receives never shows
    it.
  - The words are about delivery attempts, since an accepted push doesn't prove a device showed it (Codex 14).
- **Kept as is:**
  - the alert ledger;
  - the first-snapshot rule;
  - the one-hour push TTL (the action waits in Needs you, the badge and Glance).
- **Delivery receipts and retries** are a separate later change.
- **The serving machine down** is not covered ("Not covered").

### L7 The prompt rules

Fixes for the prompt audit's items. Each is a settings-note row (shown only with the engine next) or one of our own
texts, and none is a template edit. Items 1 and 6 are L3's and L2's:

- **Item 2, review comments on a Ready PR whose agent ended.** The comment goes through `herdr-task reply`, which
  restarts the agent with it, through L2. Today only a resting agent reads them.
- **Items 3 and 4, plain-text asks and "stop and wait".** Already live, on classic too: #426 merged the "Asking the
  person" row (`asking.py`: the question tool, including "what to work on next once everything is done") and the
  plain-ask action `chat:<space>` (needs-you.md, "As built: Shepherdr's asks"). What it still leaves open is a space
  with open work outside tasks, such as its repo's issues. L7 adds that to the row's text under next. Its "idle"
  signal stays as built.
- **Item 5, the start-screen notice.** It says `herdr-task wait-for`, not `hc wait`.
- **Rebase before review (finding 2380c01641).** In a worktree task with review on, the brief's catch-up sentence
  reads: "before your review round, fetch and rebase onto `<base>`'s newest; before ready, do it again. A clean
  catch-up keeps the round (ready takes a review carried over)." It is a hook on `launch.py`'s sentence under next,
  and classic keeps upstream's text.
- **Items 7–9, "Tell the person" texts.** They say "set your status and ask with your question tool". A new row:
  "Blocked and the Assistant could answer: plain chat. Only the person can decide: your question tool."
- **Item 10.** A row: "Ask me after: N min".
- **Item 11.** A row explaining `<herdr-overview>`, `<herdr-health>` and `accept-failed`.
- **Item 12.** `tell-assistant` carries the person's own words.
- **Item 13.** Reminders end with `ready --told`.
- **Items 14 and 15** are checked first: they were not verified.

**`test/test_prompts.py`** checks every instruction:

- Every `herdr-task` and `hc` command line that a template, the brief, a settings note or a refusal text names must
  parse with the real argument parser.
- A short list of known contradictions must stay resolved.

It runs under classic too: it is a test, not behaviour.

## The pull requests, in order

Each PR is "Part of" the issue "Work never stalls unseen". Each turns one layer on under next and runs the flow check
three ways. Each is small enough to revert alone.

0. **The switch and the flow check.** `everywhere.engine` and `engine_off`, `herdr-task engine`, `engine.on()` in
   herdr-task and the service, `test/test_flow.py` (main / classic / next / the revert point reading next's store),
   `test/test_prompts.py`, and fork/REVERT.md. No behaviour.
1. **L1 Stops and L5's `stop:` projection.** The `start` and `stall` kinds, the quiet lines, precedence.
2. **L3 Steps, part one.** `start` (with branch allocation) and `pr_open`.
3. **L3 Steps, part two.** `sync_merge` and the sync gate's carried-over review, `triage_post`, `install` as a stop.
4. **L2 Delivery.** One path, fresh at delivery, receipts, drops become stops, wait-for's `sent`, `held` and
   `still_working`.
5. **L4 Liveness.** The beat, the stale check, the serialized ensure, the `machine` stop, the event stream.
6. **L5 Who asks.** The trust card naming and the Settings › General › Engine row. Screenshots at 390 px and
   desktop, light and dark.
7. **L5 The grouped trust card.** Screenshots.
8. **L6 To the person.** `stop:` alerts, per-prompt tags, "Alerts reach no device".
9. **L7 rows and texts.** Then the `env` stop and `alert --kind env`.
10. **The reviewer's report** (L2), once its boundary is proven.

**Proven, before classic could ever go.** Two weeks on next on the person's machines with:

- the flow check green;
- no stop found by hand that the engine missed;
- fewer red items a day than before, apart from ones the person owns.

Retiring classic is the person's decision, asked then and not before. Until then classic stays, tested on every PR.

## Upstream syncs afterwards: what it costs

**What still comes from upstream by itself:**

- everything outside the engine: the web app, plugins, the CLI's features, agents, launches, sessions, herdr-core
  integration, the installer;
- classic itself, for as long as it stays.

Classic is the default, so upstream's engine fixes keep landing and running exactly as today.

**What we now own:**

- the new files: `herdr_task/engine/`, `service/engine/`, `web/shared/stops.ts`, the flow and prompt tests;
- the behaviour each layer replaces under next: delivery's freshness and receipts, the step runner's retries and
  words, the beat, stop projection.

**What a sync now costs.** One more review step per release: for each upstream change in an engine area, does it
alter something a layer replaced under next? If it does, port it into that layer, or note why it isn't needed.

- **Measured.** Upstream's own changes to the engine-area files (news, tick, commands, agents, wait handling, the
  reviewer watch, automations, scheduler, GitHub news, launch, push, attention, screens, the hc client) over the last
  eleven releases (v3.2.14 → v3.2.25):
  - four releases changed none of them;
  - the rest changed 1–8 files, 3–620 lines added;
  - about 1,100 lines in all, a median release about 70.
- **Estimated agent time per release:**
  - nothing for a quiet release;
  - about 30–60 minutes for a usual one;
  - a few hours for a large one like v3.2.19.
- **Conflict risk.** The hooks in upstream's files are one line each, so merge conflicts stay rare.
- **After classic is retired**, if the person ever decides that: upstream's engine fixes no longer apply by
  themselves. Each must be read and ported, and that review is the price. The sync's PR template gets a line "Engine
  areas changed upstream: …, ported / not needed because …".

## Needs from herdr-core (for the person to decide)

herdr-core is a separate project. We never change it and never file there. The study of its documented API found
that **nothing in it needs to change for this engine**: everything above uses documented commands and the event
stream. These gaps would let a layer be simpler:

1. **`hc wait` ends at turn 0** on an agent started with its prompt in its argv. wait-for works around it.
2. **`hc wait` ends on any message typed to the caller,** with no flag to wait only for the terminal and no word on
   who typed it. L2's ledger covers Shepherdr's own sends only.
3. **`hc events` has no resume cursor.** The service treats a fresh snapshot as the truth.
4. **There is no progress signal for a program that reports no status.** The scheduler sets `herdr.beat` itself.

## Not covered

- **The serving machine asleep or down.** Push keys, the liveness checks and the hand-up timer live there. A peer
  can notice but can't push. It needs its own design.
- **A reviewer's quality loss** (#250, #252, #270, #273, #325, #328: no tests or temp folder in its sandbox) is not a
  stop. Its own issue.

## Nothing that risks a ban

- **Agents' prompts.** Nothing answers or drives them. The grouped card's rows open terminals; the person answers
  there.
- **Agents' files.** No agent settings, auth or tokens are read or written.
- **The reviewer's report**, when it comes, reads the local session transcript the chat view already reads. The PR
  updates the dated table in `docs/agents-and-terms.md` with its exact read scope: no auth, settings or provider API.
- **Only documented commands.** `hc`: label, exec, the event stream, get, wait. `gh`: the calls already made. No
  retry on another agent after a quota refusal.
- **The prompt surface.** The trust card's change updates `docs/agents-and-terms.md` too.

## Codex's rounds on this plan

**Round 1** reviewed the first draft (additive patches on classic): 5 blockers, 12 majors, NOT CONVERGED. What
changed:

- **The grouped card's Trust and No buttons are gone** (they would have restored a removed press path). Each row now
  opens its own terminal (L5).
- **A stale beat never kills a live scheduler.** Recovery is serialized and only for a lost scheduler, and a live
  one is diagnosed by the person (L4).
- **The rate-limited first PR is a full continuation**, pinned and guarded, and the normal post-open steps run
  after it (L3 `pr_open`).
- **Stops are a separate record.** They are not new kinds in `task["wait"]`, which `track()`, news and hand-ups own
  (L1).
- **Triage's "absent" became "couldn't verify"**, with attempt generations and a fresh Yes per attempt (L3
  `triage_post`).
- **The trust card's identity** comes from the exact terminal, with an explicit unknown. Group rows are keyed per
  prompt and terminal, and notification links reach a row (L5).
- **The stall stays quiet** until no reader is left, with one identity per episode (L1 `stall`).
- **The `approval` stop is dropped** (L1).
- **Starts are recorded at their real boundaries**, with reconcile and backoff (L1 `start`, L3 `start`).
- **wait-for still returns on every message** (L2).
- **The reviewer's report is deferred** and tied to a request boundary (L2, PR 10).
- **Reviewer notices are fresh at delivery and keyed by instance** (L2).
- **The beat is set after a successful pass, with "unknown" kept**, and the event stream is measured apart from
  terminal streams (L4).
- **Alerts get a projection for `stop:`, per-prompt tags, and a sustained, quiet no-device warning** (L6).
- **New rows for a missing Assistant, schedule checks, the install, news retention and the serving machine**
  (L1, L3, "Not covered").
- **Branch allocation is scoped to the automatic path**, and git is the authority (L3 `start`).
- **The PRs are split by behaviour**, and the flow check pins much more (PR order, flow check).

After round 1 the person widened the scope to an engine rebuild. That's why the layers, the switch and the revert
exist.

**Round 2:** (pending)
