# Deep modules: one module per shared concern

**What this is:** a plan, not a build. It names the places where one concern is spread across many files, says which
module should own each, and ranks them. Agents and Codex act on it slice by slice. Each slice is its own pull request,
"Part of" its issue. This file changes no code.

**File:line references are to main at `082d783c`,** the commit Codex's map audited. Lines move. A slice re-reads its
files first, and names the function, not only the line. landing.py has grown since then: its On hold write is now at
`landing.py:791`.

**The person's words, the reason for it:**

> We need a centralized system for Needs you: deterministic, everything that touches Needs you goes through one
> system which understands everything, has its own store if needed.

> Extend it to all parts of our code: services, DDD are great because they group the work and everyone uses the
> same one. If agents need to talk to the Assistant, that is one; Needs you is a flag you get, and based on the
> settings you decide whether you can handle it; if not, another one actually needs the person. Map Needs you
> levels: level 1 a worker or reviewer needs someone, the Assistant decides, escalated to level 2, and so on. They
> are easy to test and the code doesn't duplicate: calling the same alert from fifteen places is fragile.

**It builds on these specs and never re-argues them:**

- [needs-you.md](needs-you.md): the agreed Needs you design and its as-built parts.
- [needs-only-yours.md](needs-only-yours.md): false items removed at their source.
- [never-stalls.md](never-stalls.md): the stall engine's layers. This plan's Needs you module is its L5 Projection
  and L6 To the person. The delivery module is its L2 Delivery.
- [last-mile.md](last-mile.md): the landing switches.

**Next:** [agentic.md](agentic.md) adds Assistants that work together and every setting by talking, and their order.

**Contents**

1. [The words](#the-words)
2. [Needs you: the design](#needs-you-the-design)
3. [The candidates, ranked](#the-candidates-ranked)
4. [Top recommendation and order](#top-recommendation-and-order)
5. [The FORK.md rule](#the-forkmd-rule)
6. [Codex's view](#codexs-view)
7. [Nothing that risks a ban](#nothing-that-risks-a-ban)

## The words

This plan uses the codebase-design vocabulary:

- **Module:** anything with an interface and an implementation: a function, a file, a set of files.
- **Interface:** everything a caller must know to use the module: its calls, what it promises, its order rules, its
  errors.
- **Depth:** how much behaviour sits behind how small an interface.
  - **Deep:** a lot of behaviour behind a little interface.
  - **Shallow:** an interface nearly as big as what it hides.
- **Seam:** where the interface lives. Behaviour can change there without editing the callers.
- **Adapter:** one concrete thing that satisfies an interface at a seam. One adapter makes a hypothetical seam; two
  make it real.
- **Leverage:** what callers get. One fix or one rule reaches every caller.
- **Locality:** what maintainers get. The change, its bugs and the knowledge sit in one place.
- **Deletion test:** imagine deleting the module.
  - If its complexity vanishes, it was a pass-through.
  - If the complexity reappears in N callers, the module was earning its keep.

**Every candidate below has the same fields:**

- **Files**
- **Problem:** with a real failure.
- **Solution:** the deep module, its one interface in words, what moves behind it, what gets deleted.
- **Benefits**
- **Upstream cost:** upstream commits in 60 days to the files a slice would touch, from `git log upstream/main
  --since=60.days --oneline -- <file> | wc -l` over both the current folder and its name before the 3.2.27 rename. Per
  FORK.md "Cheap to carry", the lower the better. A new fork-only file costs 0. An upstream file costs its number
  even when the slice only swaps a call in it.
- **Strength:** Strong, Worth exploring or Speculative.
- **Order**

## Needs you: the design

### What is there today

Needs you already has a centre:

- `projectAttention` (`web/shared/attention.ts:190`) turns the snapshot into **actions**. Each action has an id, an
  owner (`you` or `shepherdr`), a kind and an `up` reason.
- The service stamps them once per snapshot (`service/attention.ts:68` `attend`).
- `service/alert-ledger.ts` remembers on disk what was sent, what closed and how.

Parts 1 to 6b of [needs-you.md](needs-you.md) built this, and it works for what goes through it.

The trouble is what goes around it. Codex audited main at `082d783c`, read-only, and a code map checked each place.
Together they found:

- 26 kinds of thing that ask the person for something;
- about 45 places that write Needs you state: about 30 in shepherdr-task and about 15 in the service;
- 15 decisions made twice.

```
 writers (~45 sites)                       one rule (partly)              readers
 ───────────────────                       ─────────────────              ───────
 Python: t["attention"] ×13 ─┐                                        ┌─ red counts, sidebar
 wait and ask opens ×8 ──────┤                                        ├─ Needs you list
 hand-ups ×5, alert label ───┼─► status "need" ─► projectAttention ───┼─ badge count
 service: compat ×8, ────────┤    (forced in 4     (attention.ts)     ├─ chat news rows
 prompts, next ×3 ───────────┘    more places)                        │
                                                                      │   around the rule:
 on_hold, override asks, queue_unsure, triage holds, ─────────────────┼─ push alertsOf: Ready, Done,
 schedule stops, machine warnings, raw hc alert labels                │   messages, raw alerts, ops
                                                                      ├─ Glance: Ready, counts, ops
                                                                      ├─ badge tags (+ snap.asks)
                                                                      ├─ question tray (raw wait.up)
                                                                      └─ Radar, voice (snap.needs)
```

**Sources that bypass the rule.** Each was read on main. The file:line is where it is written and where it shows.

| Source | Written | Shown | In the list, red count, push? |
|---|---|---|---|
| Landing **On hold** (#730) | `landing.py:576` at `082d783c`, `:791` now (`t["on_hold"]`) | `service/applies.ts:167`, the task's Merge card | None. The task reads Working, so its Merge card stands with a count of 0 |
| A settings change only the person may approve (#617) | `overrides.py:246` `request` | `service/applies.ts:124`, `web/plugins/alerts/override-ask.tsx:30` | None. `overrideCards` has no Done guard, so a stale card can stand on a Done task |
| An earlier merge-queue entry ("I checked GitHub") | `queue_owed.py`, `service/next.ts:614` | `web/plugins/tasks/queue-entry.tsx` | None |
| A Triage issue held for possible ban risk | `triage.py:931` `hold_risks` | Its own per-issue hold, plus a raw `hc` alert | Push only, from the raw label |
| A schedule's provider or plan-limit stop (#757) | `provider_stop.py:31` | `service/next.ts:786`, the Schedules page | None for the stop. A failed run reaches the bell |
| Machine, memory, settings and usage warnings | `service/next.ts:466` | `web/src/warnings.tsx` | Push and bell from `service/push.ts:179`, outside the actions |
| An agent's own alert | `commands.py:1535` `cmd_alert`, then `hc label shepherdr.alert` | `attention.ts:108` `alertStands` decides whether it stands | Push reads the raw label (`push.ts:137-149`), gated by `a.notify`, not by `alertStands` |
| Ready and Done | Task status | The task card | Push builds `ready:` and `done:` from status (`push.ts:111-119`), including `accepting` tasks that have no action |
| An Assistant's unread message | `snap.needs`, `unread()` | The chat | Push reads them itself (`push.ts:122-131`) |

**Decisions made twice.** This list is trimmed to the ones that change behaviour.

1. **The status rule exists twice.**
   - Python: `agents.py:189-260` `task_status`. JavaScript: `core/tasks.js:157-225` `place`.
   - The JavaScript one has a `provider` need (`core/tasks.js:181`) that the Python one lacks. So `shepherdr-task
     list` and the app can disagree on a provider-stopped task.
2. **Status is forced to "need" in four more places** after `place` runs: `service/compat.ts:621-632`,
   `service/prompts.ts:112`, `service/next.ts:573` and `:596`.
   - `prompts.ts:4-7` says why one was added: "the task's status alone left the counts at 0 while the card stood in
     Needs you".
   - The order of these writes decides which reason wins.
3. **`alertStands` reads `task.status === 'need'`** (`attention.ts:116`). Whether an alert stands depends on the forced
   status above, not on the action set.
4. **Push gates agent alerts on `a.notify`** (`push.ts:137-149`), and the bell records the same map
   (`service/main.ts:297`). An alert the list no longer shows can still push and land in history.
5. **The quiet Tasks count** (`web/shared/task-filter.ts:136`, through `view.ts:163-171`) counts Shepherdr's own waits
   and Paused tasks, so it differs from the red count (`view.ts:453`).
6. **Badge tags add `snap.asks`** (`web/shared/alerts.ts:44`), so the tags and the count can disagree.
7. **Glance rebuilds Ready from push's map and counts on its own** (`service/glance.ts:227-245`). Its device gating
   copies push's (`glance.ts:416-463` against `push.ts:278-538`).
8. **The question tray reads raw `wait.up`** (`web/shared/open-questions.ts:79`), while the list reads the actions.
   So a worker's earlier ask can show as yours in the tray with no row and no count.
9. **One hand-up over two tasks is two list rows and two badge units, but one push** (`attention.ts:363` `yours`).
10. **Two queued questions on one task share one push tag** (`push.ts:59`, `tag: n.task ?? n.chat`;
    `web/public/sw.js:166`). The second replaces the first on the phone while both count.
11. **Radar has its own `needsYou` and red count** (`web/plugins/radar/model.ts:224`). Voice reads `snap.needs` and
    status directly (`service/voice-tools.ts:457, 920`).

**The failures this causes,** from issues and tasks:

- **A no-reply wait held a green pull request for hours** (#702). The wait stayed open after the work moved on,
  because closure was guessed from status, not a fact the source cleared.
- **The Assistant's blocking question held every other task's question for about five hours** (#756). It was one
  queue the person had to clear before anything else could reach them.
- **#285 was filed seven times, #305 five and #388 thirteen** ([never-stalls.md](never-stalls.md)). One cause with
  no record of its own was seen fresh each time.
- **A hold was added to four merge paths and three were missed** (#411). That is the same shape on the landing side,
  and it is why `test/test_repo.py` now has `test_every_task_merge_goes_through_the_one_merge_guard`.
- **Earlier Needs you parts each patched drift between a count and a card:** #45 (counts at 0 while the card stood),
  #121, #223, #426, #142 and #1633.

### The person's decisions

These are the person's final answers, passed on by the Assistant. They win over anything below.

- **Two levels:**
  - **Level 1, With Shepherdr:** quiet, and the Assistant's.
  - **Level 2, Needs you:** red, listed, one notification.
- **No Urgent level.** For now it would be overengineering. The person's existing urgent mark on a task stays as it
  is; it is not a level.
- **Straight to Needs you, skipping the Assistant: exactly these four.**
  - An agent's own trust, permission or sign-in prompt.
  - A merge held for the person's own Accept.
  - A settings change only they may make.
  - A step for their hands.
- **A quiet "Handled by Shepherdr" list,** never pushed.
- **Snooze later, not in the first build:** a place for it in the record, nothing more (#674).

### The module

One module, **Needs**, owns the whole concern. Its interface is two writes and one read:

- **`raise(need)`:** a source says "this needs someone", with a key it mints itself. Raising the same key again
  updates the record. It never makes a second one.
- **`clear(id, how, note)`:** the source says it is over, and how: answered, settled by the Assistant, moved on, or
  gone.
- **`needsOf(scope)`:** every open need in a space, a task or everywhere. Each comes once, with its level and owner
  already worked out.

**What moves behind it:**

- the level and owner rule;
- deduplication;
- the Ask me after clock and the hand-up;
- the no-Assistant check;
- grouping;
- which needs notify, and with what tag;
- when each closed, and how;
- the Handled list.

Readers never decide Needs you again from task status, raw labels or settings.

### The record

| Field | What it holds |
|---|---|
| `id` | The source's own key, stable for one round of one thing: `prompt:<chat>:<prompt>`, `wait:<wait id>`, `hold:<reason>:<task>:<head>[:<generation>]`, `override:<request id>`. Each hold has its own reason in the id: `landing.py:778-786` can put a vision hold and a proof hold on one head, and they are two needs. On hold adds its own generation. A new round (a new head, a new wait generation) gets a new id, so it is new to the person. This is PagerDuty's `dedup_key` and Opsgenie's alias. Where `projectAttention` already has an id for the same thing (`wait:<id>`, a prompt's id), the record keeps it, so the `sent` records in `alerted.json`, phone tags and links stay valid. Any id that does change is migrated in the ledger before push moves to it |
| `source` | One of a closed list: `prompt`, `hands`, `ask`, `wait`, `hand-up`, `review`, `hold`, `override`, `alert`, `triage`, `schedule`, `machine`, `chat`. A `hold` names its reason: `vision`, `ask-first`, `ban-risk`, `proof`, `merge-accept`, `on-hold`. A test fails on a source the rule doesn't name |
| `subject` | What it is about: a task, a space, a chat, a schedule or a machine. A hand-up over several tasks keeps them all in one record |
| `owner` | Worked out by the rule, never written by a source: the Assistant (Level 1) or the person (Level 2) |
| `level` | Worked out by the rule: 1 or 2 |
| `why` | One line in the person's words, written by the source |
| `since` | When the source first raised this id |
| `deadline` | When Level 1 turns into Level 2 if nothing settled it (Ask me after), or none |
| `closes` | The one fact that ends it, in words and as a check: "the prompt leaves the screen", "the task leaves Ready", "the setting is set", "the wait's generation moves on". The source clears the need when that happens. The reconciler (below) clears it if the source never does |
| `card` | What opens: the task card, the chat card, or the Settings row. One tap lands on it |
| `count` | How many times the source raised it again while it was open (Opsgenie's count). A repeat shows as "3 times since 10:04", not as three items |
| `snoozed` | Reserved for snooze (#674). Nothing in the first build writes or reads it |
| `outcome` | Once closed: how, when, and the Assistant's note when it settled it. Kept seven days for the Handled list and for a late tap |

### Where it is stored, and why

There are three stores, each for what only it can know. There is no new database.

- **The source facts stay with their sources, under their own lock.**
  - Python sources write their needs into one field on the record they already own: `t["needs"][<id>]` on the task.
    That field lives in the task list, under the task list lock that `store.py` already takes.
  - A need with no task (a schedule's stop, a Triage hold) goes in the same store's `needs.json`, under the same
    lock.
  - **Why here:** a hold and its need are written in one write and cleared in one write, so they can never drift
    apart. That drift is how #702's wait outlived its work.
  - A machine that can't be read carries its needs with its task list. `keepLast` (`service/attention.ts:84`)
    already keeps a stale machine's actions.
- **The live facts stay in the service.**
  - A trust, permission or sign-in prompt is a fact of a terminal's screen right now. The service already reads it
    (`service/compat.ts:575-618`, `service/screens.ts:230`).
  - The service raises those through the same `raise`, and clears them when a fresh read shows the screen changed.
  - **A restart doesn't lose them.** The ledger keeps each open need's last-known record, prompts included. Today,
    after a restart, `keepLast` needs one good read of a machine before it keeps anything (`service/attention.ts:78-98`).
    So a prompt on a machine that is away at the restart would vanish.
  - After a restart, the ledger shows that machine's last-known needs, marked stale. Only fresh evidence from the
    machine closes a need or moves it to a new level: a read that shows the prompt gone, or the source's clear.
- **What happened to each need lives in the service's ledger:** the serving machine's `needs.json`, which grows out
  of today's `alerted.json` (`service/alert-ledger.ts`).
  - It holds when each id was first seen and notified, its outcome, the Assistant's note, and the Handled list.
  - It lives on the serving machine because that machine holds the push keys and the hand-up timer
    ([never-stalls.md](never-stalls.md), "Its scope").
  - It already survives restarts.

**A single central store was considered and rejected.** Every machine's task list is already the truth for its
tasks. A central copy would need a sync, would lie while a machine is away, and could drift from the hold it mirrors.

### One way in

Every source raises and clears through the module, in its own language, and nowhere else.

- **Python:** `shepherdr_task/needs.py`, with `raise_need(t_or_store, need)` and `clear_need(t_or_store, id, how,
  note="")`.
  - It is the only writer of `t["needs"]` and `needs.json`.
  - `t["attention"]`, `t["on_hold"]`, `t["vision_held"]`, `t["override_asks"]`, `t["queue_unsure"]`, `wait.up` and the
    hand-up's fields stay as what each source keeps for its own logic.
  - The part the person sees goes through `raise_need`.
- **The service:**
  - `web/shared/needs.ts` `raise` and `clear` for live facts: prompts, hands, machine warnings, plain asks.
  - `needsOf` for every reader.
- **Agents: unchanged.** A worker's `shepherdr-task ask` and the Assistant's `alert --task` are already typed
  commands. They call `raise_need` inside.

### The rule: settings to owner and level

The rule is one pure function and one table, in one file. Python and TypeScript both read the table from one JSON
file, the same way `layout.py`'s paths are shared today, so there is no mirror to drift.

| In order | When | Level | Owner |
|---|---|---|---|
| 1 | `source` is one of the person's four: `prompt` (trust, permission, sign-in); `hold` for the person's own Accept (`ban-risk`, `vision`, `ask-first`, `merge-accept`, `proof`, `on-hold`); `override` that only the person may approve; `hands` | 2 Needs you | The person |
| 2 | The Assistant handed it up (`up: asked`) and hasn't taken it back (`settled`); its `deadline` (Ask me after) passed on a record of an action, never a statement; or no Assistant is running in its space (`up: no-shepherdr`) | 2 Needs you | The person |
| 3 | It is a decision, and the repo's settings don't let the Assistant settle it: Who decides is you (`tasks.decides`, `who_decides.py`). A guidance ask (`shepherdr-task ask` under Who decides = you) is not a decision: it stays the Assistant's (`who_decides.py:14-23`) | 2 Needs you | The person |
| 4 | Anything else | 1 With Shepherdr | The Assistant |

**`merge-accept` covers Ready waiting for the person's Accept.** It is a counted Level 2 need, and its push goes out
under the device choice "Needs you" (`web/shared/reach.ts:13-24`, topic `ready`), as today. A Ready task that merges
on its own raises nothing. Rows 2 and 3 keep the cases `projectAttention` handles today
(`web/shared/attention.ts:275-287`):

- a worker's words that ask nothing (a statement) never reach Level 2 on a deadline;
- a hand-up the Assistant took back drops to Level 1;
- a record still landing stays quiet for at most a tick.

The rule's test pins each of these.

**How the rows follow the person's decisions:**

- **Row 1 is the person's "straight to Needs you" list, and nothing else.** A test fails if any other source reaches
  Level 2 without passing row 2 or 3.
- **Rows 2 and 3 are the person's definition of Level 2:** the Assistant can't settle it under the repo's settings,
  or Ask me after passed.
- **Row 3 keeps "based on the settings you decide whether you can handle it" deterministic.** The Assistant never
  judges whether a question is its to settle; the table does.
- **The urgent mark is unchanged.** It still orders the Assistant's news (`news.py`'s `urgent`) and adds no level.

**What each level does:**

| | Level 1 With Shepherdr | Level 2 Needs you |
|---|---|---|
| Who sees it | The Assistant, in its chat news: one typed event per id | The person |
| List | A quiet "With Shepherdr · …" line on its task | Needs you, oldest first |
| Red count, badge | No | Yes, once per id |
| Notification | Never | One, when it reaches Level 2, tagged with its id |
| When it closes | Into the Handled by Shepherdr list, with the Assistant's note | Gone from the list. Its outcome is kept for a late tap |

**Grouping, so one cause counts once.** One hand-up over several tasks is one record, with one row, one count and one
push. Today it is two rows and two badge units (decision 9 above).

### The reconciler

Sources forget. One function walks the open needs on each tick (Python) and each snapshot (service). It checks each
need's `closes` fact against the source's current state. For example:

- a `hold` whose task left Ready;
- an `override` whose setting is already set, or whose task is Done;
- a `wait` whose generation moved on.

It clears what is over with `how: gone` and counts it. A source that forgot then shows up in a test, not on the
person's phone. This is the one place that replaces today's guesses from status (#702).

### Readers

Every reader reads `needsOf` and nothing else.

| Reader | Today | After |
|---|---|---|
| Red counts, sidebar, Tasks button, bell count | `needsCount` (`view.ts:453`) over `yours` | `needsOf(scope)`, Level 2, counted by id |
| Quiet Tasks count | `filterCount` over status (`task-filter.ts:136`) | The Level 1 count, labelled With Shepherdr |
| Needs you list | `needs-open.ts`, `task-filter.ts:106` | `needsOf`, grouped |
| App badge and its tags | `alerts.ts:41`, plus `snap.asks` | The ids of Level 2 needs |
| Push and the bell | `alertsOf` (`push.ts:76`), many rules | One alert per id on reaching Level 2, tagged with the id. Ready waiting for Accept is one of these (`merge-accept`). The device choices in `web/shared/reach.ts` keep their meaning: Done is pushed only under "Needs you and done", and an Assistant's messages and machine notices stay in the bell only (`BELL_ONLY`). Those are notices, not needs: never counted, read from their own source |
| Glance | Its own Ready and counts (`glance.ts:227-245`) | `needsOf`, and the same notify decision as push |
| Question tray | Raw `wait.up` (`open-questions.ts:79`), plus question cards and typed asks (`open-questions.ts:101-120`) | `needsOf`, sources `prompt`, `ask` and `hand-up`. It moves only once every open question has a record of its own: each question card and each typed ask, even one whose task now waits on something else. Each record keeps its answer target (the chat that asked), so an answer still reaches that agent when the Assistant is down. It stays pinned until its own answer or withdrawal (VISION promise 6). `open-questions.test.ts:103` (an unanswered ask hidden by failing checks) stays green |
| Chat news | `waitsOnPerson` (`needs-you.ts:49`) | Level 1 items for the Assistant, Level 2 lines for the person |
| Voice, Radar | `snap.needs`, their own `needsYou` | `needsOf` |
| Handled by Shepherdr | None | Closed Level 1 needs with their note, from the ledger. Quiet, never pushed |

The device decision (mute, visible, grace) moves into one function that push and Glance both call, so a mute fix
reaches both.

### What the research says, and what fits

| From | What it does | What fits here | What doesn't |
|---|---|---|---|
| **PagerDuty** (Events API v2, escalation policies) | Every event carries a `dedup_key`, and `trigger`, `acknowledge` and `resolve` act on it. An escalation policy moves an unacknowledged incident to the next rule after a timeout | The source-minted id is the `dedup_key`. `raise` and `clear` are trigger and resolve. Ask me after is the escalation timeout | **Acknowledge:** in PagerDuty it stops escalation while someone claims it. Here it would be a claim with no end, and the agreed design has "no claims, leases or renewals" ([needs-you.md](needs-you.md)). Escalation stops only when the source clears. **Urgency levels:** the person decided against an Urgent level for now |
| **Opsgenie** (alerts, escalations, heartbeats) | An alias dedupes, and a repeat raises the alert's count. "Notify next if not acknowledged." Heartbeats raise an alert when a sender goes silent | The record's `count`: #285's seven filings become one record with a count. Level 1 turns into Level 2 on its deadline. The no-Assistant check and the stall engine's liveness ([never-stalls.md](never-stalls.md), L4) act as the heartbeat | Escalation chains through several people. There is one person here |
| **GitHub notifications** | Each notification has a reason: review requested, mention, assigned. A review request stays until the review is given, whatever is read | `why` and `source` give the reason. A need closes on its `closes` fact, never on being seen | "Mark as read" closing things. Reading is not doing |
| **Linear inbox** | Snooze to a fixed time; a snoozed item comes back early on new activity. Triage decides what enters | Level 1 is Linear's triage step, done by the Assistant. When snooze comes (#674), a new round is a new id, so new activity shows even while the old round is snoozed | Free snooze dates, and snooze in the first build: the person decided "later" |

### Tests at the interface

- **One table-driven test of the rule:** every source against every setting that matters (Who decides, Ask me after
  passed or not, Assistant running or not, the hand-up) gives a level and an owner. It replaces the owner and `up`
  cases spread through today's attention tests.
- **One test per reader that it reads only `needsOf`:** feed a snapshot with a raw label, a forced status and a
  `snap.asks` entry that have no need. No count, tag or push comes of them.
- **The guard test** in `test/test_repo.py` fails if:
  - any file other than `needs.py` writes `t["needs"]` or `needs.json`;
  - a reader outside the module reads `status === 'need'` or `snap.needs` to decide Needs you;
  - a push for the person is built without a need id.
- **Today's collisions become regression cases:**
  - On hold with a count of 0;
  - an override card on a Done task;
  - two questions sharing a push tag;
  - one hand-up counted twice;
  - a tray question with no row.
- **Cases from Codex's review that must not regress:**
  - a vision hold and a proof hold on one head are two needs;
  - a prompt on a machine that is away at a service restart stays listed, marked stale;
  - a question card and a typed ask stay pinned until answered;
  - a guidance ask under Who decides = you stays the Assistant's;
  - a statement never escalates on its deadline.

### Built in this order

Each step is one pull request. Each keeps today's behaviour except where it names a fix, and runs the flow check
(`test/test_flow.py`).

1. **The rule and the record, read-only.** This is Codex's "smallest change", below.
   - `web/shared/needs.ts` holds the table, the record type and `needsOf`.
   - `needsOf` is built by adapting `projectAttention`'s actions, plus the bypassing sources in the table above.
   - Nothing reads it yet. A test compares its counts with today's and lists each difference as a known fix.
2. **Readers move to `needsOf`.**
   - Counts first.
   - Then the task card's own visibility decisions (`web/plugins/tasks/client.tsx:514-525`).
   - Then push and Glance through the shared device decision, with the ledger cutover in `service/main.ts:284-297`.
     Kept ids, or ids migrated first; see the record's `id`.
   - Then the tray, once each question has its own record, then voice and Radar.
   - The collisions close here.
   - The `needs-you` schedule trigger (`automations.py:847-849`, "its agent asks something, or waits for a reply")
     keeps firing on the same moments. Its saved schedules depend on it.
3. **`needs.py` and the Python sources** move to `raise_need` and `clear_need`, one source at a time.
   - Holds come first: On hold, overrides, the queue entry.
   - Waits and hand-ups come next.
   - The reconciler comes with the first source.
4. **The two levels in the person's words, and the Handled by Shepherdr list.**
5. **The guard test** turns on once no bypass is left. The old forced-status writes and `alertStands`'s status read
   are deleted then.
6. **Later, on its own issue:** snooze (#674), in the field reserved for it.

**What gets deleted at the end:**

- the four forced "need" status writes;
- `prompts.ts`'s reason to exist (#45's workaround);
- push's own Ready, Done, raw-alert and message rules for counting;
- Glance's own counts;
- badge tags from `snap.asks`;
- the tray's raw `wait.up` read;
- Radar's `needsYou`;
- `alertStands`'s status read.

## The candidates, ranked

All the paths below without a folder are under `mods/tasks/bin/shepherdr_task/`.

| Rank | Candidate | Strength | Upstream cost (fork-only files cost 0) |
|---|---|---|---|
| 1 | [Needs](#1-needs) | Strong | Call swaps in main.ts 87, compat.ts 73, commands.py 61, tasks/client.tsx 52, tick.py 40, voice-tools.ts 25, next.ts 21, view.ts 20, push.ts 16, glance.ts 14, alerts.ts 11 |
| 2 | [Agent state](#2-agent-state) | Strong | Call swaps in compat.ts 73, github.py 36, agents.py 30, news.py 29, tick.py 40, ghnews.py 12 |
| 3 | [Review ledger](#3-review-ledger) | Strong | Mostly fork-only. Call swaps in commands.py 61, settings.py 43, model.ts 36, next.ts 21 |
| 4 | [Delivery](#4-delivery) | Strong | actions.ts 47, news.py 29, machines.py 28, send.js 18, ghnews.py 12, shepherdr-artifact 1 |
| 5 | [Merge gate](#5-merge-gate) | Worth exploring | landing.py, merge_wait.py and merge_guard.py are fork-only. Call swaps in commands.py 61, tick.py 40, github.py 36 |
| 6 | [Start gate](#6-start-gate) | Worth exploring | schedule_gate.py, provider_stop.py and queue_stall.py are fork-only. launch.py 46, tick.py 40, automations.py 18, queues.py 7 |
| 7 | [Effective settings](#7-effective-settings) | Worth exploring | settings.py 43, service/settings.ts 26, next.ts 21, assistant_settings.py 14, plus about 30 call sites |
| 8 | [One status rule](#8-one-status-rule) | Speculative | core/tasks.js 28, agents.py 30, model.ts 36 |
| 9 | [One "is it merged"](#9-one-is-it-merged) | Speculative | github.py 36; landing.py and after_merge.py are fork-only |

### 1. Needs

- **Files:**
  - Today's centre: `web/shared/attention.ts`, `service/attention.ts`, `service/alert-ledger.ts`.
  - Readers: `service/push.ts`, `service/glance.ts`, `web/shared/{alerts,view,task-filter,needs-you,needs-open,open-questions}.ts`,
    `web/plugins/radar/model.ts`, `service/voice-tools.ts`, `web/plugins/tasks/client.tsx:514-525`.
  - The ledger and push cutover: `service/main.ts:284-297`.
  - Writers: `service/{compat,prompts,next}.ts`, and in Python `wait_record.py`, `hand_up.py`, `landing.py`,
    `overrides.py`, `queue_owed.py`, `triage.py`, `provider_stop.py`, plus `commands.py` and `tick.py`.
- **Problem, with real failures:** see "What is there today":
  - about 45 write sites and 11 decisions made twice;
  - the no-reply wait that held a green pull request (#702);
  - the On hold Merge card with a count of 0 (#730's On hold, collision 1 in Codex's map);
  - the count fixes #45, #121, #223, #426, #142 and #1633.
- **Solution:** the **Needs** module above.
  - Interface: `raise`, `clear`, `needsOf`.
  - Behind it: the level rule, dedupe, the deadline, grouping, notify, closing and the Handled list.
  - Deleted: the list at the end of "Built in this order".
- **Benefits:**
  - Locality: one file for "is this the person's?".
  - Leverage: every count, badge, push and list agrees by construction.
  - Tests: one rule table, plus one "reads only `needsOf`" test per reader, replacing per-reader cases.
- **Upstream cost:**
  - The module's own files are fork-only: both attention.ts files, alert-ledger.ts, prompts.ts, wait_record,
    hand_up, landing and overrides are ours, absent upstream.
  - Upstream files are touched only to swap a read or a write for one call: service/main.ts 87, compat.ts 73,
    commands.py 61, web/plugins/tasks/client.tsx 52, tick.py 40, voice-tools.ts 25, next.ts 21, view.ts 20, push.ts
    16, glance.ts 14, alerts.ts 11.
  - main.ts and compat.ts cost the most. Keep each one's change to one hunk: the cutover call in main.ts, the four
    forced-status writes in compat.ts.
- **Strength:** Strong.
- **Order:** first. See "Top recommendation".

### 2. Agent state

- **Files:**
  - `tick.py:59` `at_work`, `:72-74` `holds_open`, `:89-90` `merge_held`, `:711` `at_rest_reviewer`.
  - `ghnews.py:99` `resting`, `github.py:1545` `mid_turn`.
  - `news.py:601` `busy`, `:606` `waits_for_news`, `:624` `codex_busy`, `:786-818` `typing`.
  - `review_records.py:569` `at_rest`, `rename.py:1088` `at_work`.
  - `core/send.js:52-61` `BG_ONLY`/`atRest`, `service/actions.ts:61` `asking`, `service/compat.ts:945`.
- **Problem:** about ten "is the agent busy?" checks, each with a different set of states. Some count blocked, some
  turn 0, some a dead shell, some helpers and reviewers.
  - **A heads-up reached a paused task.** Feedback row b31508bb21: `heads_up.py:44-70` checks only `state ==
    "running"`, then `resting`.
  - **The same heads-up was typed again, mid-turn** (`f56e2682`, #538).
  - **The rename's restart loop** (`5ac0f7a0`, `c89d7aad`).
- **Solution:** `agent_state.py` (and its twin read in `core/send.js`), with one interface:
  - `agent_state(k) -> working | asking | resting | gone`. `asking` means a card, a prompt, or blocked on its own
    menu. `gone` means a shell, another program, or no terminal.
  - Behind it: `BG_ONLY`, the dead-shell check, turn 0, Codex's busy line, the typing check, the front check
    (SHEP-324), and a read-only screen read for the agent's own menu or a numbered choice (`news.screen_asks`,
    #741). An agent's status can say idle while its own menu is open, so the status alone is never enough.
  - **It answers "when to try", never "may I type now".** That check stays at the send itself (Delivery, below).
  - Deleted: the ten predicates, which become one-word comparisons.
- **Benefits:**
  - Leverage: Delivery, Start gate and the reviewer watch all ask one question.
  - Tests: one table of screens and statuses against states, instead of a fake status per feature.
- **Upstream cost:** a new fork-only file. Call swaps in compat.ts 73, tick.py 40, github.py 36, agents.py 30,
  news.py 29, ghnews.py 12. `at_work` and `merge_held` are upstream's, so they keep their names and call the new one.
- **Strength:** Strong. It is small, and both Delivery and Start gate need it.
- **Order:** second. It can run beside Needs step 2.

### 3. Review ledger

- **Files:**
  - `commands.py:1073` `rounds_used`, `:1104-1110` `review_refusal`, `:1228` `rounds_this_run`, `:1295`
    `cmd_reviewed`.
  - `review_records.py:210-227` `passed_for`, `:671` `cmd_reviewed`, `:946-994` `refusal`.
  - `review_rebase.py:14-24` `rounds_left`, `review_decide.py:77`, `brief_rounds.py`, `vision.py:716-735`.
  - `settings.py:1219` `review_limits`, `landing.py:185` `_speaks`.
  - `service/model.ts:463-466`, `web/shared/applies.ts:233-251`, `service/next.ts:145-149`, `fork/sync/gate.py:467`.
- **Problem:** three counts of rounds used, three resolvers of rounds allowed, five or more answers to "does a round
  cover HEAD?", and two `cmd_reviewed` functions.
  - `review_rebase.rounds_left` keeps its own `REVIEWED` and doesn't skip `no_commit`, so it miscounts artifact
    rounds. `commands.rounds_used` skips them (#423).
  - **Ready refused a HEAD that was the reviewed commit** (`e152bb6d`, #490; `c9c7cc9b`, #419).
  - **A brief said "At most 2 review rounds" while the setting stayed 5,** and ready counted 5
    ([workers-never-stall.md](workers-never-stall.md)).
  - **The sync's gate wants a round on the exact head while ready accepts a clean base merge** (finding 157e99f1e2,
    [never-stalls.md](never-stalls.md)).
- **Solution:** `review_ledger.py`, with one interface:
  - `ledger(s, t, head) -> {allowed, used, left, covers_head: passed | must_fix | unreviewed | off, record}`.
  - `allowed` is the authorized budget only, never brief prose. #617 stopped a brief's words from setting rounds
    (`brief_rounds.py:36-41` `apply` returns None). It comes with where each part came from:
    - the effective setting and its layer;
    - a task's own value, set by the person;
    - a legacy `t["brief_rounds"]`, shown as the brief's, only on a task that already had one;
    - each added round as its own grant: for which decision and who added it (`overrides.py:534-562`, `grants`).
  - It is the only reader of `t["reviews"]` and those grants.
  - A capped review decision stays what it is today: one hand-up to the person with the Assistant's recommendation
    (`overrides.escalate`). #730 retired the Assistant's added-rounds allowance for tasks started since
    (`overrides.allowance`, `landing.new`), and that still holds.
  - `show --json` publishes it, so `model.ts`, `applies.ts` and `gate.py` render it instead of re-deriving it.
  - Upstream's `rounds_used` and `carried_over` stay as internals it calls.
  - Deleted: `review_rebase.rounds_left`, one of the two `cmd_reviewed`s, `model.ts`'s own result list, and the
    TypeScript round defaults.
- **Benefits:**
  - Locality: the review rules from #5, #423, #490 and #742 live in one file.
  - Leverage: ready, merge, the card, Glance and the sync's gate agree.
  - Tests: one table of review records and heads, instead of a scenario per caller.
- **Upstream cost:** mostly fork-only files. Call swaps in commands.py 61, settings.py 43, model.ts 36, next.ts 21.
- **Strength:** Strong.
- **Order:** third. Merge gate builds on its `covers_head`.

### 4. Delivery

- **Files:**
  - `service/actions.ts:58-301` (`asking`, `sendNow`, `drain`, `startFresh`, `firstWhenIdle`), `core/send.js:186-281`,
    `service/send-once.ts`.
  - `news.py:572-662` (`news_send`, `person_send`, `plain_send`), `:997-1093` (`send_or_hold`, `held_pass`).
  - `commands.py:2365-2391` `tell`, `machines.py:1403-1560` (`_deliver`, `tell`), `held_there.py`, `ask_closed.py`.
  - `heads_up.py`, `ghnews.py:225-247`, `asks.py:170-300`.
  - `mods/artifacts/bin/shepherdr-artifact:1101-1140` `tell`.
- **Problem:** 18 send paths, 6 stores that don't know about each other, 3 ways to confirm delivery and 4 places
  that decide "hold or send".
  - The 6 stores are `.held.json`, the service's `held.json`, `sent.json`, the artifact's `told` map, `.news.json`
    and the `ask_closed` record.
  - The 3 ways to confirm are `settleBox`, the `hc` exit code and held marks.
  - Six paths type into an agent mid-turn.
  - **Real failures:**
    - **One `shepherdr.alert` label is shared by four writers, so alerts overwrite each other.** Feedback row
      4b5aa9627a: `commands.py:1532`, `tick.py:854`, `revive.py:281`, `triage.py:662`.
    - **A plain chat reply by the Assistant closes a task's ask as unanswered.** Feedback row f653d48a01: any text
      without Herdr's mark counts as someone writing (`agents.py:758` `someone_wrote`). So a new sender that forgets
      `@notice` (`ask_closed.py:44-48`) brings back #664.
    - **Held answers raced Stop** (`5a0ae182`, #621).
    - **An uncertain web send** needed #626 and #672.
    - **An answer arrived cut off.** Feedback row 08e1826117: `landing.py:515` and `send.js:83-85` cut at 500 with
      no word.
- **Solution:** `delivery` (a Python module plus its TypeScript twin over one JSON outbox), with two calls:
  - `deliver(id, to, envelope, when) -> state`.
    - `id`: the caller's own stable id, made before the first try, as `send-once.ts:35-52` already uses the page's
      `cid`. A retry passes the same id and never sends twice.
    - `envelope`: who from, which kind (person, news, notice, answer, artifact), and the text.
    - `when`: now, at rest, or after the answer.
  - `state(id) -> sent | held | failed | unknown`: after an uncertain send (a lost answer, a restart), the caller asks
    about the same id without sending again (VISION promise 2).
  - Behind it:
    - one outbox, keyed by the caller's id, with a pending record written to disk before the send;
    - **the send gate, at the moment of every send on every path,** `now`, held and remote alike. A fresh read of
      the screen just before `hc send`: the agent is in front (SHEP-324), no menu of its own is open, and no numbered
      choice waits (`service/hub.ts:55-71`, `news.screen_asks` at `news.py:798-812`). `hc send` ends with Enter, and
      Enter on an agent's own menu would answer it for the person. A message queued before a menu opened is held,
      not typed. A test pins that case. Agent state only says when to try;
    - Herdr's mark on every non-person envelope, so `someone_wrote` can trust it;
    - the length rule, which says so when it cuts;
    - remote machines through `held_there`;
    - one "went in" record for the person's sent, held and failed lines.
  - Alerts get one label each, or one keyed list, never a shared last-writer-wins label.
  - Deleted: five of the six stores, the per-feature marks (`t["collides"]`, `pr.news`, `n["sent"]`), and the
    duplicated front checks.
- **Benefits:**
  - Locality: VISION's "a message is never lost or doubled" lives in one file.
  - Leverage: every sender gets dedupe, holding and the mark for free.
  - Tests: one outbox state machine, instead of per-path race tests.
  - It is [never-stalls.md](never-stalls.md)'s L2 Delivery with a concrete interface.
- **Upstream cost:** the highest of the Strong ones: actions.ts 47, news.py 29, machines.py 28, send.js 18, ghnews.py
  12, shepherdr-artifact 1. Keep `core/send.js`'s `hc send` adapter as it is upstream. Put the outbox and the rule in
  fork-only files.
- **Strength:** Strong. Its upstream cost puts it after Needs and Agent state.
- **Order:** fourth, after Agent state. Its first slice is the alert label, the cheapest real bug.

### 5. Merge gate

- **Files:**
  - `landing.py` (546 `policy`, 602 `merge_hold`, 673-683 `undecided`, 691-732 `persons`/`live`/`current`, 745
    `queued_out`).
  - `commands.py:2638, 2653`, `tick.py:242-261`, `merge_wait.py:145, 152`, `github.py:1331` `none_coming_merges`.
  - `web/shared/applies.ts:408` `mergeHold`.
- **Problem:** `landing.py` is already the one landing policy (#730), but "may this merge now?" is still answered
  several ways.
  - **"Merge on its own" is decided three ways:** `commands.py:2638` falls back to the setting; `tick.py:242` and
    `merge_wait.py:145` read only `auto_merge`.
  - **"Are checks missing?" is called with and without `expect`:** `merge_wait.py:152` against `commands.py:2653`
    and `tick.py:261`.
  - **The person's holds come in a different order** in `landing.persons` and in the card's `mergeHold`, so the
    card and the CLI can name different reasons.
  - **`merge_hold` (`landing.py:622-628`) accepts `moved_reviewed` but not `carried_over`, while `_speaks` (`:185`)
    accepts both.** So a clean base merge that ready took can be held at merge as "at another commit".
  - **Failures:** #411 (three of four merge paths missed a hold), `8db2ef95` (#1356), `13058409` (#84).
- **Solution:** grow `landing.py` into the gate, with one interface:
  - `gate(s, t, view, by) -> go | wait(words, owner) | fail(words)`.
  - It owns: "now", required checks, missing checks, the person's holds in one order, review-for-head (from Review
    ledger) and the base binding.
  - `tick`, `_merge_now`, `merge_wait`, `refuse_queue` and the card render its verdict. The card gets it through the
    task's JSON.
  - Upstream's `github.py` helpers stay as its adapters.
  - Deleted: `merge_wait.py`'s own checks call, `mergeHold`'s own order, `undecided`/`current`'s copy.
- **Benefits:** one answer for ready, the tick, the card and the queue. Its tests are a verdict table.
- **Upstream cost:** the gate is fork-only. Call swaps in commands.py 61, tick.py 40, github.py 36, which are the
  three busiest upstream files in the CLI.
- **Strength:** Worth exploring. The policy already has one home; what is left is folding in its last copies.
  Each copy is a small slice.
- **Order:** fifth, after Review ledger.

### 6. Start gate

- **Files:**
  - `automations.py:1001-1022` (`starts_runs` and its inlined copies), `:322-328`, `:718`.
  - `schedule_gate.py:216, 391`, `provider_stop.py`, `queues.py:199-205`, `queue_stall.py:45, 152`.
  - `tick.py:624-656`, `launch.py`.
- **Problem:** "may this schedule fire, or this queued task start?" is answered in several places.
  - `starts_runs` exists, but `automations_pass` inlines it again (`automations.py:1012-1022`).
  - The tick's queue loop never calls `queues.queue_reason`, which reads the queue another way.
  - **Real failures:**
    - **#757 had to fix the provider stop in three paths:** each scheduler round, new runs, and a check's late
      answer. A fourth path, inside one tick, needed its own fix a day later (#765).
    - **A queued task whose predecessor was done didn't start** (`848e68f2`, #746).
    - **A task never started after one that ended without merging** (`b6111ea5`, on a branch).
- **Solution:** `start_gate.py`, with one interface:
  - `may_start(s, task_or_schedule, at) -> None | Hold(why, owner, until)`.
  - It is called right before every automatic start or fire.
  - It owns: the plugin and setting being on, pause, the provider stop, predecessors, room on the machine, and
    archived.
  - A Hold whose owner is the person raises a need (Needs, row 3).
- **Benefits:** a new reason to hold is one line in one place. The #757 shape (one fix, three paths) can't happen.
- **Upstream cost:** most of the logic is fork-only. Call swaps in launch.py 46, tick.py 40, automations.py 18,
  queues.py 7.
- **Strength:** Worth exploring.
- **Order:** sixth. It needs Agent state for "room on the machine".

### 7. Effective settings

- **Files:**
  - `settings.py:132-153, 718, 1079-1094, 1219, 1259`, `assistant_settings.py:121`.
  - About 30 direct `settings_for(...)[...].get(key)` reads: `landing.py:101`, `review_records.py:69, 108`,
    `vision_hold.py:66`, `who_decides.py:56`, `overrides.py:68`, `launch.py:1094`, and others.
  - `service/next.ts:102-160`, `service/settings.ts:177`.
  - `web/shared/applies.ts`, plus the mirror pairs `who_decides.py`/`web/shared/decides.ts`,
    `landing.py`/`web/shared/landing.ts` and `wait_record.ask_after_ms`/`web/shared/ask-after.ts`.
- **Problem:** the layer merge (a task's `--set`, then the brief's kept value, then repo, machine, Everywhere, then
  the default) is written six or more times, three of them in TypeScript.
  - Each direct read applies its own default and its own validation.
  - **`landing.not_green_of` (`landing.py:78`) accepts loose spellings, while `web/shared/landing.ts:25` matches
    exactly.** So a hand-edited value applies in the CLI and shows as unset in the app.
  - **Failures:** the editor and the sheet disagreed (`ca66dc18`, #693, #640); a task's own `review=on` lost its
    brief's round cap (#527); the brief-against-setting rounds above.
- **Solution:** `effective.py`, with one interface:
  - `effective(s, subject, key) -> (value, source, kept_from)`, from one schema of keys, values, defaults and
    aliases in one JSON file.
  - The CLI publishes the table with `config --json`. The service and the web render it instead of merging layers.
  - The mirror pairs read the schema's values and words instead of copying them.
- **Benefits:** a new setting is one schema row. "What applies here" can't disagree with what runs.
- **Upstream cost:** high. settings.py 43, service/settings.ts 26, next.ts 21, assistant_settings.py 14, and the 30
  call sites are spread through upstream files.
- **Strength:** Worth exploring. Its value is real, but its cost to carry is the highest here. Start with the schema
  for fork-only keys (`decides`, `review_not_green`, `ask_after`, `vision_changes`), which Needs' rule needs anyway.
- **Order:** seventh. The fork-only schema comes with Needs step 1.

### 8. One status rule

- **Files:** `agents.py:189-260` `task_status`, `core/tasks.js:157-225` `place`, `service/model.ts:388-397`.
- **Problem:** the same status rule is written in Python and in JavaScript, and they already differ: the `provider`
  need exists only in JavaScript.
- **Solution:** keep one and have the other read its result: `shepherdr-task` publishes each task's section and
  reason, and `place` renders it.
- **Benefits:** the CLI and the app never disagree on a task's section.
- **Upstream cost:** both files are upstream's and busy (core/tasks.js 28, agents.py 30, model.ts 36).
- **Strength:** Speculative. Once Needs owns "is it the person's?", status matters less, and the drift that is left
  may not be worth the carry.
- **Order:** revisit after Needs step 5.

### 9. One "is it merged"

- **Files:** `github.py:785, 799, 822, 1424, 1472`, `landing.py:904`, `after_merge.py:164, 396`.
- **Problem:** eight predicates for "is this task's work merged?". No failure was found that traces only to them.
- **Solution:** one `merged(t) -> merged | not | unknown` in the Merge gate, the others its callers.
- **Upstream cost:** github.py 36; the rest is fork-only.
- **Strength:** Speculative.
- **Order:** only if a failure traces to it.

## Top recommendation and order

**Build Needs first, starting with its read-only step 1.** It is the person's ask. Its module is fork-only. It
removes the largest number of real failures. And its step 1 changes nothing anyone sees, so it can be checked against
today's counts before any reader moves.

| Order | What | Why then |
|---|---|---|
| 1 | Needs steps 1 and 2: the rule, the record, then readers | The person's ask; no source changes yet |
| 2 | Agent state | Small; Delivery and Start gate need it; can run beside Needs step 2 |
| 3 | Needs step 3: Python sources and the reconciler, with the fork-only settings schema from Effective settings | Needs' rule reads `decides` and `ask_after` |
| 4 | Review ledger | Fork-only mostly; Merge gate needs it |
| 5 | Delivery, alert label first | Highest upstream cost of the Strong ones; needs Agent state |
| 6 | Needs steps 4 and 5: the two levels, the Handled list, the guard test | Once no bypass is left |
| 7 | Merge gate, Start gate | Folding in the last copies |
| 8 | Effective settings beyond the fork-only keys; the two Speculative ones | Only if a failure asks for them |

**Every module comes with a guard test** in `test/test_repo.py`, like the one merge guard's (#411): it fails on a
second writer, a second rule or a reader that re-derives the answer.

## The FORK.md rule

A proposed change, for a pull request of its own. This task does not edit FORK.md. It goes under "Rules", after
"Only the install step installs":

```diff
 - **Only the install step installs.** Never run `shepherdr update` or `shepherdr install`, never change the install
   folder, never stop or restart the live Shepherdr, herdr-core or their agents. Every check runs on throwaway
   sessions and scratch roots (AGENTS.md: Tests).
+- **One module per shared concern.** Needs you, messages between agents, the Assistant and the person, settings,
+  landing, review rounds and starts each have one module with one interface (fork/specs/deep-modules.md names them).
+  A feature uses that module and never builds a second path to the same thing: no second writer of its record, no
+  second rule for the same decision, no reader that works the answer out again from raw state. When the module
+  can't carry a new need, the change goes into the module, in the same pull request. Each module's guard test in
+  `test/test_repo.py` fails on a bypass, as the one merge guard's does (#411).
 - **Name issues and pull requests by what they are** in anything the person reads: a short title, its link or
```

## Codex's view

Codex is the second view. Its read-only map of every person-facing source on main at `082d783c` came in before this
spec was written. Its review round follows the spec.

**Folded in from the map:**

- **The inventory.** The "sources that bypass the rule" table, and the collisions in "decisions made twice"
  (numbers 6, 8, 9, 10), are its findings, each checked against the code.
- **"Make `projectAttention` the sole source of open person actions … keep existing answer handlers and
  renderers."** This is Needs step 1: adapt first, move readers next, rewrite sources last.
- **Stable per-request ids, deduplicated by id before a task or space link is attached.** This became the record's
  `id` and the one-count-per-id rule.
- **Explicit delivery policy and source-owned closure.** These became the rule table's notify column and the
  `closes` field with its reconciler.

**Rejected, and why:** nothing from the map was rejected. Where it stopped short, this plan goes one step further:
the map keeps closure inside `projectAttention`, while this plan stores the source's need beside the source's own
record (`t["needs"]`), so a hold and its need can't drift (#702).

**The review round.** Codex, as reviewer, was asked to challenge the candidates, the Needs you design and the
upstream cost. It found six blockers and two follow-ups. Each was checked against the code. All six blockers held
up and are folded in:

| # | Codex's challenge | Checked against | What changed in this plan |
|---|---|---|---|
| 1 | Agent state read only `hc` statuses, and Delivery's at-rest check replaced the screen checks. An agent can show idle with its own menu open, and `hc send`'s Enter would answer it | `service/hub.ts:55-71` (front and menu checks, last thing before the send), `news.py:798-812` `screen_asks` | Agent state says when to try, never whether to type. Delivery's send gate re-reads the screen at every send, on every path (now, held, remote). A test pins a menu that opens after a message was queued. The ban-risk section says so |
| 2 | Moving the question tray to `ask` and `hand-up` records would unpin question cards and typed asks that have no such record | `open-questions.ts:101-120`, `open-questions.test.ts:103` | The tray moves only once every open question has its own record, with its answer target. It stays pinned until its own answer or withdrawal (promise 6) |
| 3 | The rule table dropped distinctions today's code makes: guidance asks stay with the Assistant under Who decides = you; statements and settled hand-ups never escalate on a deadline; Ready waiting for Accept is pushed under the default device choice | `who_decides.py:14-23`, `attention.ts:275-287`, `reach.ts:13-24` | Rows 2 and 3 name those cases, and the rule's test pins them. Ready waiting for Accept is `merge-accept`, a counted Level 2 need. The device choices keep their meaning |
| 4 | `hold:<task>:<head>` merges two holds on one head, and live prompts in memory vanish after a restart while a machine is away | `landing.py:778-786`, `service/attention.ts:78-98` | Ids carry the hold's reason and On hold's generation. The ledger keeps last-known needs across a restart, marked stale, and only fresh evidence closes or escalates them. Existing ids are kept, or migrated before push moves |
| 5 | The review ledger read "the brief's round cap", which #617 retired, and an aggregate count that loses who added each round | `brief_rounds.py:36-41`, `overrides.py:534-562`, `overrides.allowance` | `allowed` is the authorized budget with its sources: the setting, the task's own value, the legacy brief value on old tasks only, and per-decision grants. The capped decision stays one hand-up with a recommendation |
| 6 | `deliver` returned an id, so a retry after a lost answer couldn't name the first try | `service/send-once.ts:35-52` (`cid`) | `deliver` takes the caller's stable id and writes a pending record first. `state(id)` asks about it without sending again |

**The two follow-ups:**

- **The cutover inventory and upstream cost.** Accepted:
  - `web/plugins/tasks/client.tsx` (52) and `service/main.ts` (87) are now in Needs' files, cost and step 2.
  - The `needs-you` schedule trigger (`automations.py:847-849`) keeps its moments.
  - References are pinned to `082d783c`, with landing.py's moved On hold line refreshed.
- **A `Part of #n` line.** Rejected for this branch. No issue exists for this plan, and the brief didn't ask the
  task to file one. The issue for each slice is filed when that slice starts (FORK.md, "Every piece of work is
  recorded on GitHub"). #617 stays named where its rules apply.

**What Codex didn't challenge:** the ranking, the two levels, the three stores, the Top recommendation and the
FORK.md rule.

## Nothing that risks a ban

- **This change is a Markdown plan, and touches no code.**
- **The modules it proposes would not touch an agent's interface:**
  - Needs reads screens the service already reads, and never answers a prompt.
  - Delivery keeps `hc send` and the documented `hc` commands as its only transport. It makes "never type into an
    agent mid-turn on Shepherdr's own" one rule in one place, instead of six paths. Its send gate re-reads the screen
    right before every send, on every path, and holds the message while the agent's own menu or prompt is open,
    because `hc send`'s Enter would answer it (Codex's blocker 1, below).
  - Agent state reads `hc` statuses and the screen, read-only, as today. It never presses a key, and it never
    permits a send on its own.
  - None reads an agent's sign-in, tokens or usage, or edits its settings.
- **Every slice built from this plan repeats this check before ready** (AGENTS.md "Nothing that risks a ban").
