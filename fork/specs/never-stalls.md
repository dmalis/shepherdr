# Work never stalls unseen

**The aim, in the person's words: autonomous operation until Shepherdr needs THEM.** Then they get an alert, come to
the workstation and get things going by answering. Every row below is tested against it: does work go on by itself,
and when it can't, does the alert reach the person wherever they are and open the one thing to answer?

Shepherdr's first promise: work never stops because the person can't see that they need to act. This spec gathers
every place where work can stop and gives each one the same ending. It builds on the shared Needs you design
(`fork/specs/needs-you.md`: owners, the wait record, Ask me after, hand-up) and never replaces it.

## The invariant

Every way work can stop ends, within a bounded time, in one of two ways:

- **(a) Shepherdr handles it.** If it can't, it hands the stop up by a fixed deadline.
- **(b) A red Needs you item** that opens exactly what the person must do.

Nothing is silent. Noise is the main risk: needs-you.md's first complaint is "numerous notifications for almost
anything". So an item turns **red only when only the person can act and its deadline has passed** (or there is no
Shepherdr to act). Everything else stays quiet: a "With Shepherdr · …" line in context, never counted, never pushed.

## Where this came from

- **The incident.** A space's Shepherdr finished its tasks, asked the person in plain chat text (no card) and sat idle
  while 100+ issues waited. Needs you showed nothing.
- **Codex's stall map.** It couldn't reach GitHub, and its local issue copy stopped at #235. Verified here against the
  code and all 261 issues, open and closed. Corrections:
  - #257 is only half covered today. wait-for retries an *idle* turn 0, but #257 and #278 end on reason `message`
    (a message typed to the waiting worker) with the reviewer still `working`.
  - #305's own path (the merge-methods read) is already caught as a wait by #201's `ghbudget.limited()`. The open
    hole is the first pull request's open, which still says "run ready again after HH:MM", and nobody re-runs it.
  - #378's cause is in the branch picker, not the schedule. Its suffix search stops at -100 and returns that name
    even when it is taken.
- **The message-flow research** (every message and wait between the Assistant, workers and reviewers) found the
  biggest silent hole: a Working task that went quiet or is stuck in a noisy loop reaches only the Assistant (the
  `stalled` news line). With no Assistant reading it, nobody ever sees it.
- **herdr-core research** (`hc --help`, `hc schema`, a throwaway core):
  - `hc events` sends a heartbeat every 15 s, and the service already subscribes to it (`service/hc/client.ts`,
    `service/hub.ts`). It ignores the heartbeat, though, so a silent socket is never noticed.
  - Nothing tells anyone that the scheduler (`herdr-automations`) is still making rounds. `ensure_scheduler` only
    replaces a lost scheduler, and only when some herdr-task command happens to run.

## What must not change

The person's hard rule: nothing may break how Shepherdr's agents work together. Each part below is **additive**: new
marks, kinds and deadlines on top of the existing records. None of them rewrites how messages flow. These contracts
stay exactly as they are:

| Contract | Kept as is | How each part keeps it |
|---|---|---|
| **The Assistant's commands** | `add`, `start`, `edit`, `reply`, `tell-assistant`, `review-more`, `fix`, `alert` / `alert --task --wait`, `show`, `list`: their flags, refusals and printed words | Only new optional output fields. No flag changes meaning. |
| **The worker's commands** | `status`, `reviewed`, `ready` (refusal texts included), `wait-for`, `feedback` | `wait-for` keeps its JSON fields and its timeout. It adds `messages`, a note and `report`. |
| **News events and their words** | `told`, `waiting`, `working-again`, `ready`, `done`, `failed`, `needs-you`, `stalled`, `accept-failed`, `feedback`, `wait="<id>"`. Delivery: only to an idle agent, never into a turn, held while busy, dropped after 6 h | No new event. A stalled task's line is unchanged. Its new wait record adds no news line. |
| **Templates** | `templates/assistant.md`, `worker.md`, `reviewer.md` (upstream's) | Untouched. A fork rule goes in as a settings-note row (as `asking.py` and `urgent.py` do). This spec adds none. |
| **Start notes and the brief** | The brief, its Settings block, the Reviewer line, the start notes | Untouched |
| **Labels** | `herdr.task`, `herdr.role`, `herdr.agent`, `herdr.alert`, `herdr.resume`, `herdr.chat.read` | One new label, `herdr.beat`, on the scheduler's own terminal only. No agent's terminal gets a new label. |
| **The wait record** | Its fields, ids, kinds `reply` / `attention` / `stopped`, generations, outcomes, the hand-up | New kinds only, each with its own mark. The service reads a kind only once it knows it, so an older service ignores the new ones. |
| **Attention ids** | `need:`, `hands:`, `review:`, `alert:`, `wait:`, `chat:`, `triage:` | New actions use new prefixes (`beat:`) or the existing `wait:<id>` |
| **Review** | Rounds counted per commit, `reviewed` recording, ready's review gate (the "Ready refuses reviewed work" task owns that change), Must fix, the reviewer watch's start-screen and frozen rules | The reviewer watch only adds a later frozen check (past turn 0) that tells the worker, as its turn-0 one does |
| **Ready, merge, install** | `finalize()`, `merge_now()`, Merge policies, proof hold, the install step | The one change is a retry of a rate-limited pull request open by the tick, which runs the same `pr_open()`. No new merge path. |
| **Provider prompts** | Only the person answers trust, permission and sign-in prompts, by their own tap or in the terminal | A grouped card has one button per prompt. One tap never answers several, and nothing answers for them. |
| **herdr-core use** | Only documented commands | Adds only `hc label` (the scheduler's own terminal) and reading the event stream's heartbeat, which the service already receives |

**The flow check (every part).** `test/test_flow.py` runs the whole cooperation on a throwaway herdr-core session with
a throwaway store, a scratch git repo and a fake `gh`:

1. An Assistant-like caller adds and starts a task (its agent is a script).
2. The worker sends status and commits.
3. A reviewer round is recorded with `reviewed`.
4. The worker says ready.
5. The merge happens, and the task is done.

The check compares the news lines, the task record's fields and the printed words against a baseline. That baseline
is taken from main, by running the same test on a `git archive` of main. Only each part's intended new marks may
differ.

## Every gate and message path

**Owner** is who acts first. **Deadline** is when an item becomes the person's if it is still open. **Today** marks
what is new with ✚.

| Gate / path | Owner | Detection | Deadline | Surfaces | Issues |
|---|---|---|---|---|---|
| Provider prompt on an agent (trust, permission, sign-in, question, secret, hands) | You | Screen watch every 2.5 s, typed asks | At once | Red card that opens it | #212, #285 |
| ✚ The same prompt kind waiting on several agents in one folder | You | Same, grouped by folder and kind | At once | ✚ One grouped card ("2 Codex reviewers in shop want folder trust"), one button per task | #285 (the person) |
| ✚ Who a trust prompt is for | You | `trustWho` | — | ✚ The card names its CLI, role and task: "Codex reviewer for Fix login" | #285 (the person) |
| Task idle without ready, failed checks, conflict, error stop | Shepherdr | `agents.py`, wait record | Ask me after (5 min) | Quiet, then red | needs-you.md 6a/6b |
| Assistant missing or stopped | You | Fresh hc read | At once | Red "No Shepherdr chat is running here" | needs-you.md |
| Assistant asks in plain text; space idle with work left | You | `plain-ask.ts` (other task) | — | The "Shepherdr's asks in Needs you" task | the incident |
| ✚ Working task gone quiet or far past its estimate | Shepherdr | `stall_of()`, today sent only as news | ✚ `STALL_ASK_MS`, 30 min after the stall was confirmed | ✚ Quiet "With Shepherdr · Went quiet 25 min ago", red at its deadline | gap 1 of the flow map |
| ✚ A task that couldn't start (a schedule run, a manual start) | Shepherdr | `attention` "Couldn't start" on a todo or queued task | ✚ Ask me after | ✚ Quiet, then red: "Couldn't start: …", opening the task | #378, #402 |
| ✚ A pull request that waits for an approving review | You (or a teammate) | `WAITS_APPROVAL` | ✚ Ask me after | ✚ Red "Approve its pull request on GitHub", linking it. Neutral before. | — |
| Merge on a GitHub limit | Shepherdr | `ghbudget.limited` | The reset | Wait words on the card. The tick merges it. | #201, #305 |
| ✚ First pull request open on a GitHub limit | Shepherdr | `finalize()` | The reset | ✚ The tick opens it after the reset. No ready again. | #305 |
| Reviewer on a start screen | You | `reviewer_start.py`, screen watch | At once | Red card, plus the worker hears once | #212, #285 |
| ✚ Reviewer warning about a screen already gone | — | ✚ The same screen seen on two passes before telling | — | No stale notice | #346 |
| Reviewer blank or frozen at turn 0 | Worker | `reviewers.py` | 90 s / 5 min | Worker told, the reviewer ended | #1439 |
| ✚ Reviewer frozen after its first turn | Worker | ✚ Working, screen words unchanged `FROZEN_RUN_MS` (20 min) | — | ✚ The worker hears once (not ended) | gap 2 of the flow map |
| ✚ wait-for ended by a message to the worker, the reviewer still working | Worker | ✚ hc wait's reason `message` plus a fresh `hc get` | Its timeout | ✚ It waits on and says a message came (`messages`) | #257, #278 |
| ✚ A reviewer's findings to its worker | Worker | Today only its screen, scraped with `hc read --lines 400` and filtered by hand | — | ✚ wait-for's result carries `report`: the reviewer's last message as text, from its own session log (as Shepherdr's chat view reads it). `hc read` still works. | finding 77006d980e |
| ✚ Branch name held by an earlier worktree | Shepherdr | ✚ Names checked out in any worktree count as taken. No cap at -100. | — | It never fails on a name | #378, #402 |
| ✚ Triage post proven absent from GitHub | You | ✚ A clean reconcile found no marker, at least 10 min after it began | — | ✚ Back on its own card for a new Yes (one post). gh's first error kept. | #409 |
| ✚ Scheduler not making rounds | Shepherdr, then you | ✚ `herdr.beat` on its terminal, older than 3 min while the machine has work | ✚ Replaced once by the service, red 10 min after the beat went stale | ✚ Red "Tasks on <machine> aren't moving", with what to run | gap 6 of the flow map |
| ✚ Service's event stream silent | Shepherdr | ✚ No event or heartbeat for 45 s | — | ✚ It subscribes again. Nothing shown. | — |
| Machine can't be read | — | `service/model.ts` | — | "Can't check <machine> right now". Nothing new is sent. | needs-you.md |
| News, held messages and their 6 h drop | Shepherdr | `news.py` | Covered by its wait's deadline, no-Shepherdr, or a blocked Assistant's own red card | — | #59, #80 |
| Ready refused on reviewed work | Worker | ready's refusal | Its agent's quiet wait | The "Ready refuses reviewed work" task | #388 |

### How the alert reaches the person away from the screen

Every red action takes one path. It is part of the map, because an alert that reaches no device is a silent stall
too.

1. **The action.** `projectAttention` (`web/shared/attention.ts`) marks it owner you. `service/attention.ts` stamps
   it on the snapshot.
2. **The alert.** `alertsOf()` (`service/push.ts`) makes one alert per action. A muted space keeps it in the bell. An
   action kept from a machine that can't be read waits until that machine is read again. The alert ledger
   (`service/alert-ledger.ts`) sends one wait once.
3. **Web Push.** `pushChanges()` goes to every subscribed device (phone PWA, desktop browser) with the badge count,
   `urgency: high` and a TTL of one hour (`PUSH_TTL_S`). The service worker (`web/public/sw.js`) shows it on a
   locked phone or machine. A device whose app is on screen gets none: its page shows the card itself.
4. **Elsewhere.** The same actions feed the app badge, Glance (`service/glance.ts`) and voice calls
   (`service/voice-hear.ts`). A tap opens the action's own card (`actionUrl`).

Gaps found on this path:

- **A gone subscription is dropped silently.** On 404 or 410 (`deliver()`), the device is removed. With every
  device gone, or every last delivery failed, an alert reaches nobody and nothing says so.
  - ✚ Fix (part 4): when a red action is made and no device can be reached, the app's warnings line says "Alerts
    reach no device: turn them on in Settings › Notifications". It is quiet, and visible as soon as the person looks.
- **A phone offline for more than an hour** misses the push (its TTL). The action still waits in Needs you, the
  badge and Glance when the app opens. Kept as is: an older push would be stale.
- **The serving machine asleep or down** sends nothing, since push keys live only there. This is not covered here.
  It is listed under "Not covered" for the person.

**Deliberately quiet (no red):** checks still running, GitHub's merge queue, a task queued on capacity or on another
task, a schedule check that found nothing, a machine that can't be read. Each either moves on by itself or is shown
neutrally where it lives.

## The fixes

### 1. One deadline rule beyond the task's own waits

It extends `wait_record.py` (herdr-task), `service/wait-record.ts` and `projectAttention`. Same record, same ids,
same hand-up and same alert ledger. New kinds:

- **`stalled`.** A running task whose `stall_of()` fires gets a wait record of kind `stalled`. Its mark is the
  stall's own mark (`quiet:<at>` / `late:<at>`).
  - It closes `moved-on` as soon as `stall_of()` stops firing (the agent did something), the task leaves running, or
    another wait kind takes over.
  - Its deadline is `max(Ask me after, STALL_ASK_MS)`, 30 min. A long build doesn't turn red after five minutes.
  - Quiet until then: "With Shepherdr · Went quiet 25 min ago".
  - The `stalled` news line and the `stalled` schedule event stay exactly as they are.
- **`start`.** A todo or queued task whose `attention` starts with "Couldn't start" (a schedule's run, a manual start
  that failed).
  - Its mark is `start:<attention_at>`. It closes `moved-on` once the task starts, `gone` when removed.
  - Its card opens the task.
- **`approval`.** A Ready task whose merge waits on GitHub's approving review (`pr.needs_approval`).
  - Its mark is `approval:<head>`.
  - Neutral until the deadline. Then red: "Approve its pull request on GitHub", linking it.
  - It closes once approved, merged or moved on.

`track()` keeps today's path for the three old kinds. The new kinds run in one new function beside it
(`gate_track()`), so an old kind's mark, generation and outcome are untouched. The service gets the new kinds in
`KINDS` and in `waitWhat()`. A service without them shows exactly what it shows today.

### 2. A watchdog on heartbeats

- **The scheduler's beat.** Each round, at most once a minute, the scheduler sets `herdr.beat=<epoch s>` on its own
  terminal (`hc label "$HC_TERMINAL_ID" herdr.beat=…`, a documented command).
  - The service already receives label events from every linked machine (`hub.ts`), so it adds no polling and no hop.
- **The service's check.** A machine whose task lists hold work (running, ready, queued or scheduled tasks, or
  schedules) and whose scheduler's beat is older than `BEAT_STALE_MS` (3 min), or that has no scheduler terminal at
  all:
  - **(a)** The service runs `herdr-task scheduler --ensure --stale` there once, through the herdr-core exec it already
    uses for machines. `--stale` also replaces a live scheduler whose beat is stale, with the same kill, rm and
    `hc run --keep` that `ensure_scheduler` uses for a lost one. A scheduler that never set a beat (an older
    herdr-task) is never called stale.
  - **(b)** Still stale 10 min after it went stale: a red action `beat:<machine>`. "Tasks on <machine> aren't
    moving: Shepherdr's scheduler there stopped." Its card says what to run. It closes on the next fresh beat. It is
    keyed by machine, so one outage is one item, and the alert ledger sends it once.
- **The event stream.** `service/hc/client.ts` notes the last message of any kind. After 45 s of silence (three
  missed heartbeats) it closes and subscribes again. The hub then reloads its terminal map, as it does on `missed`.

### 3. Waits that end only for the right reason

- **wait-for** (`helper_wait.py`). hc wait also ends when a message is typed to the waiting worker (reason
  `message`).
  - While the helper is still live and not stopped, wait-for waits on until its own timeout.
  - It counts those ends in `messages` and notes "A message came to you while you waited: read it". The message
    itself is the worker's CLI's to show, and nothing in it is answered.
  - A real stop, an exit or the timeout ends it as today.
- **The reviewer's report** (`helper_wait.py`). Once wait-for ends on a real stop past turn 0, its result adds
  `report`: the helper's last message, as plain text, read from its own session log the way `agents.said()` and the
  chat view read it. If the log can't be found or read, `report` is left out and the worker reads the screen as
  today. Nothing in the reviewer's template or the brief changes.
- **The reviewer watch** (`reviewers.py`, `reviewer_start.py`):
  - **A start screen** is told to the worker only once the same screen has been seen on two passes, 5 s or more
    apart (#346).
  - **A reviewer past turn 0** that reports `working` with the same screen words for `FROZEN_RUN_MS` (20 min): its
    worker hears once that it may have frozen, with how to read it and end it. It is not ended: a long test run can
    look like that.

### 4. Stuck starts and posts

- **Branch names** (`launch.py branch_for`). One listing gives every taken name: local branches, the remote's
  heads, every task's branch and every worktree's checked-out branch. Then the smallest free suffix wins, with no
  cap. A run never picks a name git will refuse (#378, #402).
- **The first pull request on a GitHub limit** (`finalize()`, `tick.py`). A Ready task whose pull request couldn't
  be opened only because of the limit is marked `pr_retry` with the reset time. The tick runs the same `pr_open()`
  once the reset passes. Its card says "GitHub's request limit: opens its pull request at 04:40". The merge then goes
  as Merge says. The agent's words are unchanged ("run ready again after …" still works if it does).
- **Triage posts** (`triage_publish.py`). A reconcile that read every page cleanly, found no marker, and ran at least
  `ABSENT_AFTER_MS` (10 min) after the post began marks the post `absent`. It keeps gh's first error as `first_why`.
  - An `absent` post is back on its own Yes card, with the reconcile's note and gh's first error.
  - Its old Yes is spent: only a new tap posts it, once.
  - Batches skip it.

### 5. Who is asking, and one card for several

- **The words.** A trust card's title names its CLI, its role and its task: "Codex reviewer for Fix login: trust this
  folder?", "Claude Code for Fix login: trust this folder?". A space's own Shepherdr: "Shepherdr: trust this
  folder?". The words are in `core/screens.js` `TRUST.titleFor()`. `TRUST.title` stays for old callers.
  Notifications, Glance and the watch use the same words.
- **The group.** Two or more open prompts of the same kind (trust) in one folder are one grouped card, through the
  shared group card (`web/src/card-group.tsx`): "2 Codex reviewers in shop want folder trust". It names the first
  two tasks, and Show them lists each prompt with its own Trust and No buttons.
  - Each button answers only its own prompt, by the person's own tap.
  - There is no bulk action: an agent's prompt is never answered in a batch.
  - In Needs you each prompt stays its own action (one count each), so what the list says and the count agree.

### 6. The Assistant's asks and an idle space

These come from the running task "Shepherdr's asks in Needs you": the settings-note row that says to ask with the
question tool, and the plain-ask signal. This spec only lists them, so the invariant table is complete.

## Folded issues

| Issue | Part | Status before this |
|---|---|---|
| #378, #402 (closed duplicate) a held run branch blocks schedule runs | 4 | Open |
| #305, #308, #312, #315, #367 (closed duplicates) rate limit read as a broken branch | 4 (the merge path is already #201's: a regression test pins it) | Open |
| #409 a Triage post stuck "unsure" | 4 | Open |
| #285, #335, #336, #338, #339, #341, #377 (closed duplicates) reviewer stuck on a trust screen | 5 (surfaced and named; never answered) | Open |
| #346 a start-screen warning after the screen was gone | 3 | Open |
| #257, #278 wait-for returning at turn 0 / on a message (seen again today, finding f7568f21a9: reason `message`, status working, turn 0) | 3 | Open |
| A reviewer's findings only on its screen (finding 77006d980e) | 3 | Not filed |
| #388 Ready refuses reviewed work | "Ready refuses reviewed work" task | Running |

## The parts, in order (each a pull request, Part of "Work never stalls unseen")

1. **Stuck starts, waits and posts** (herdr-task only): branch names, wait-for through messages and its `report`, the rate-limited
   first pull request, Triage `absent`, the reviewer's second look (#346) and its frozen-after-turn-0 notice. Plus
   `test/test_flow.py`, the flow check every later part runs.
2. **Who is asking** (service and web): trust card words and the grouped trust card. Screenshots at 390 px and
   desktop, light and dark.
3. **Deadlines beyond the task's own waits**: the `stalled`, `start` and `approval` kinds, their quiet lines and red
   actions.
4. **The watchdog**: the scheduler's beat, the service's check and recovery, the red `beat:` action, and the event
   stream's resubscribe.

Each part rebases on main once "Shepherdr's asks in Needs you" and "Ready refuses reviewed work" merge, and builds
on what they shipped.

## Needs from herdr-core (for the person to decide)

herdr-core is a separate project. We never change it and never file there. Everything above is designed within its
documented API. These are the gaps a core change would close better, kept here for the person:

1. **`hc wait` ends at turn 0** on an agent started with its prompt in its argv. That agent shows idle for a moment
   before it sends its prompt. Today wait-for works around it.
2. **`hc wait <terminal>` ends on any message typed to the caller** (reason `message`), and there is no flag to wait
   only for the terminal. Today wait-for waits again.
3. **`hc events` has no resume cursor.** After a disconnect a subscriber gets a fresh snapshot, and anything between
   is inferred. The service already treats the snapshot as the truth.
4. **No progress signal for a program that reports no status** (the scheduler). Today it sets a `herdr.beat` label
   as its own heartbeat.

## Not covered

- **The serving machine asleep or down.** Push, the scheduler's watchdog and the hand-up timer all live there. A
  peer machine could notice, but it can't push (the keys are the serving machine's own). It needs its own design.
- **Undelivered news lines after 6 h.** Each one is covered by its wait's deadline, by no Shepherdr running, or by a
  blocked Assistant's own red card, so none is silent. They are still dropped without a trace.

## Nothing that risks a ban

- Nothing answers or drives an agent's prompt. The grouped card's buttons are the person's own taps, one prompt
  each, the same press path a single card uses today.
- No agent settings or auth are read or written. The scheduler's beat is a label on Shepherdr's own terminal.
- Only documented `hc` (label, exec, the event stream it already reads) and `gh` (the calls already made).
- `docs/agents-and-terms.md` is unchanged: nothing here touches an agent's terms.

## Codex's rounds on this plan

(Filled in from each round: what it challenged, and what changed.)
