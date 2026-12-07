# Deep modules: one module per shared concern

**What this is:** a plan, not a build. It names the places where one concern is spread across many files, says which
module should own each, and ranks them. Agents and Codex act on it slice by slice. Each slice is its own pull request,
"Part of" its issue. This file changes no code.

**File:line references are to main at `cbebd2858`,** the commit this plan was rechecked against on 2026-12-01. Codex's
map audited `082d783c`; [Codex's view](#codexs-view) keeps that commit's numbers. Lines move. A slice re-reads its
files first, and names the function, not only the line.

**The person's words, the reason for it:**

> We need a centralized system for Needs you: deterministic, everything that touches Needs you goes through one
> system which understands everything, has its own store if needed.

> Extend it to all parts of our code: services, DDD are great because they group the work and everyone uses the
> same one. If agents need to talk to the Assistant, that is one; Needs you is a flag you get, and based on the
> settings you decide whether you can handle it; if not, another one actually needs the person. Map Needs you
> levels: level 1 a worker or reviewer needs someone, the Assistant decides, escalated to level 2, and so on. They
> are easy to test and the code doesn't duplicate: calling the same alert from fifteen places is fragile.

**The person's words on 2026-12-01, the reason for the recheck:**

> This fork will become a standalone product. At some point we stop merging upstream and read its changelog for
> ideas and fixes instead. Templates and core are ours, whole: never two pieces side by side, part upstream's and
> part ours.

> Keep in mind that orchestrator architecture is super important here. I need to see red dots whenever I'm needed
> and not before. If a worker or reviewer or someone asks the Assistant, as the orchestrator, something, then this is
> not the checkpoint to get my attention, and we also have settings for this. I don't want to go overboard with the
> settings: check them, remove what we don't need and add what's missing, and make sure I can change all the settings
> with the agent as well, and the agent can propose changes. I should get the card to approve or deny, or even
> 'don't remind me again' if something like this happens. And of course I need a way to undo this.

**It builds on these specs and never re-argues them:**

- [needs-you.md](needs-you.md): the agreed Needs you design and its as-built parts.
- [needs-only-yours.md](needs-only-yours.md): false items removed at their source.
- [never-stalls.md](never-stalls.md): the stall engine's layers. This plan's Needs you module is its L5 Projection
  and L6 To the person. The delivery module is its L2 Delivery.
- [last-mile.md](last-mile.md): the landing switches.

**Beside it:** [communication.md](communication.md), on main since 2026-12-01. It owns every message and event,
Delivery, Agent state, and how a setting's change, a proposal's card and an undo travel. This plan leaves those
two candidates as they were and points there. What this plan takes from it, and the one place the two differ:
[what communication.md settled](#what-communicationmd-settled).

**Next:** [agentic.md](agentic.md) adds Assistants that work together and every setting by talking, and their order.

**Contents**

1. [The recheck: what changed, and the person's decisions](#the-recheck-what-changed-and-the-persons-decisions)
2. [The words](#the-words)
3. [Needs you: the design](#needs-you-the-design)
4. [The candidates, ranked](#the-candidates-ranked)
5. [Top recommendation and order](#top-recommendation-and-order)
6. [The unfork point](#the-unfork-point)
7. [Where a slice can't stay in one module's files](#where-a-slice-cant-stay-in-one-modules-files)
8. [What herdr-core already offers](#what-herdr-core-already-offers)
9. [Open issues and Feedback: the module each waits for](#open-issues-and-feedback-the-module-each-waits-for)
10. [The AGENTS.md rule](#the-agentsmd-rule)
11. [Codex's view](#codexs-view)
12. [Nothing that risks a ban](#nothing-that-risks-a-ban)

## The recheck: what changed, and the person's decisions

The plan was written at `082d783c`. On 2026-12-01 a lot landed: the launch gate (#779), each landing decision asked
once (#761, #799), review results told as recorded (#796), the Assistant's waits staying quiet (#807), Ban risk as a
switch (#800, #809), messages held while a dialog is open, and On hold and the Assistant's own question card inside
Needs you (#756). The end-to-end run was done twice ([#813](https://github.com/dmalis/shepherdr/pull/813)): four of
its six setups still fail. This section says what that changes. The rest of the file is corrected in place.

**Two commits, not one.** The run tested main at `c3d83a022`. This plan was read against main at `ef09bd4af`, five
commits later: Ban risk's Off value (#809), the iPhone app's screen (#812), the milestone rule (#811), the run's own
report (#813) and communication.md (#814). None of the five was run end to end, and none changes how a message is
delivered. A sixth, communication.md's second edit (#816, `0051a7c4c`), landed as this recheck was handed in. It
changes that spec only, and was read for what it asks of this plan
([what communication.md settled](#what-communicationmd-settled)).

### What changed in the plan

| Module | Still true | What the recheck changed |
|---|---|---|
| 1. Needs | The centre, and 7 of its 9 bypasses | 2 bypasses and 1 double decision are fixed (#756). 3 new quiet sources bypass it. Its rule must follow the Ban risk switch |
| 2. Agent state | Not rechecked here | [communication.md](communication.md) owns it: five states, with `starting`, fed by events |
| 3. Review ledger | All of it | Worse: about 12 copies of "does a round cover HEAD". The card and the record now disagree in a real run |
| 4. Delivery | Not rechecked here | [communication.md](communication.md) owns it: four calls, and a mark per recipient |
| 5. Merge gate | All four problems | Up from Worth exploring to **Strong**: four more fixes of the same shape landed, and no single "may this merge now?" exists |
| 6. Start gate | The spread | Up to **Strong**. One part is built (`launch_gate.py`, the provider stop only). The run's "start nudge" is a start nobody owned: a task added and never started |
| 7. Effective settings | The six merges and the mirror pairs | Up to **Strong**. One claim was false and is removed. It grows the person's new asks: fewer settings, a card, an undo |
| 8. One status rule | Two copies | Now three, with two failures in the run. Up to Worth exploring, built inside Needs |
| 9. One "is it merged" | Eight predicates | A real failure: a reused branch name reads as merged. Up to Worth exploring |

Three candidates are new, from a second look with fresh eyes ([the candidates](#the-candidates-ranked), 10 to 12).

### Decisions for the person

The person answered these on 2026-12-01, in the walkthrough recorded on #774 (its comment "The walkthrough: the
developer's decisions"), numbered there as on the plain-words plan page; each item below names that number. Each
now says what was decided and when. The options it replaced stay only where they say why. All are decided; 1, when we
stop merging upstream, was settled later the same evening: stopped. Everything else in this file is technical and
settled here. Three were asked in
communication.md's decisions too, and answered once: 1 is its decision 7 (the standalone cutover), 6 its decision
10 (the lost message); 4, 5 and 7 stood in its decision 11, which the person answered item by item instead.

1. **When do we stop merging upstream? Decided 2026-12-01 (walkthrough 1, settled later the same evening;
   communication.md's decision 7): stopped.** The person's call: stop syncing with upstream now.
   - **The last sync is upstream's 3.2.31,** the newest release, which this fork already has. "Install each merge"
     keeps installing our own merges. From now on decision 2's schedule reads upstream's release notes.
   - **Nothing waits for it:** rows 3 and 4 of communication.md's one [build order](communication.md#build-order)
     go ahead, though they change files upstream also changes.
   - Why: the rebuild can't be "ours, whole" while upstream's code must stay recognisable for the next merge, and
     upstream lands about 20 commits a day. [The unfork point](#the-unfork-point) has the numbers.
   - Turned down: after the rebuild (every slice pays the merge cost, and half-ours modules are the rule until
     then), or module by module (the two-pieces state the person ruled out, for months).
2. **What do we still take from upstream after that? Decided 2026-12-01 (walkthrough 2), as recommended: a schedule
   reads each upstream release's changelog and files what is worth doing here as issues of ours,** fixes for a new
   Claude Code or Codex version first, which upstream ships within days and which we would otherwise meet as
   breakage.
   - Turned down: read it by hand when something breaks.
3. **What is rebuilt first? Technical, so settled here: three lanes at once, since their files don't meet.** The
   Needs read side; the settings declaration, then the Review ledger, then the Merge gate; and the communication
   core. [The order](#top-recommendation-and-order) says why this differs from the first plan in two places. When
   each step lands is the one order, [rebuild.md](rebuild.md), which keeps these lanes.
   The plain-words page left it out of the walkthrough by the Assistant's mistake; it is the person's to turn back.
   - Turned down: one module at a time, in rank order. Slower, and the Merge gate, with the most repeated fixes,
     waits last.
4. **Which settings go? Decided 2026-12-01 (walkthrough 8): retire about 15, and every effective value shows with
   where it came from.** The person's words: "keep in mind shep is no blackbox/magic."
   - The list is [agentic.md's](agentic.md#the-settings-lean), about 15 keys out of about 75: retired, duplicated by
     a plugin switch, ignored since 3.2, or the old way of something the rebuild replaces. Eight landing switches
     stay, shown as one group that hides what the Merge switch makes moot. Added: brief review before start (#618),
     presets (#603), and the list of what the person said not to ask again. A task agent's permission mode is not
     added: it is a setting already, and the plan makes it easier to find.
   - **Nothing is hidden:** every setting shows its effective value with its source (a task, its brief, a repo, a
     space, Everywhere or the default), on the page and in `setting get`; a "Don't ask again" shows beside its
     setting, with Undo. Built in [7. Effective settings](#7-effective-settings), proven in communication.md's build
     order rows 3 and 13.
   - Turned down: keep every key and only add the declaration. Nothing gets leaner.
5. **What does "Don't ask again" mean on a proposal's card? Decided 2026-12-01 with 4 (walkthrough 8): "no, and
   don't propose this setting here again", shown beside its setting with Undo.** It keeps the person's value, and
   covers that one setting in that one place (a repo, a space, or everywhere), from any agent, for any new value.
   - Turned down: a narrower one (only the same value, or only the same agent), or a fourth button, "Always allow",
     which lets an agent change that switch without the person. It would turn "an agent proposes, the person
     applies" into a setting.
6. **Does anything the end-to-end run found get a fix before its module is rebuilt? Decided 2026-12-01 (walkthrough
   9): rerun the lost message's repro on main, and fix narrowly before the rebuild only if it still fails. The repro
   stays in Delivery either way.**
   - The finding: in the run's diagnostic the person's "Is it running?" showed as went while Claude Code's own
     dialog held the Assistant. It never reached the Assistant, and the task stayed in To do (9b5130b555). The
     tested commit, `c3d83a022`, already had the earlier narrow fix for this (messages held while a dialog is open,
     #785); the run met it behind another dialog.
   - Why it needed the person: the rebuild's plan on #774 said "if E2E reproduces a lost or doubled message, a
     narrow Delivery fix comes first"; the core freeze, written on #774 later the same day, said no task patches the
     core's areas until each module is rebuilt, except "something that stops all work right now".
   - The narrow fix, if the repro still fails: a message isn't shown as went while any dialog of the agent's own is
     open; it is held, shown as waiting with why, and typed when the dialog closes. Either way the repro is a
     must-keep test of the build order's row 7 (communication.md's table of findings: the marks, "Delivered needs
     evidence").
   - **For everything else the run found: no fix before its module.** None stops all work, and the order puts the
     modules behind most of the run's failures first. Each finding is listed with its module
     [below](#open-issues-and-feedback-the-module-each-waits-for).
   - Turned down: the freeze as written, with no fix until Delivery's slices in lane C (#785 was already a narrow
     fix for this, and missed a dialog); or the smallest fix now for the reused branch name (b5ed400be7) and the
     reviewer's sandbox (e3cd812d49).
7. **Does adding a task start it? Decided 2026-12-01 (walkthrough 7): two explicit actions, and no setting.**
   - **Start** adds the task and starts it in one write (`add --start`).
   - **Add for later** puts it in To do, shown "Not started" with who added it, and nothing starts it.
   - Built in [6. Start gate](#6-start-gate), the start intent. The run met a task added and never started five
     times in six.
   - Turned down: every `add` starts unless told to wait. A forgotten start can't happen, but adding becomes
     permission to start: a task noted for later would need a "not yet" each time, and a missed one starts work
     nobody asked for. A setting for it was turned down too.

**Asked in the same walkthrough, decided outside this file:**

- Splitting big tasks (walkthrough 10) and model and effort by kind of work (walkthrough 12) are not trials. Each is
  a separate job with its own benchmark plan: #824 (split against unsplit on a throwaway repo: time, findings,
  rework; about 500 lines is only one input) and #825 (the same briefs across models and efforts: quality, cost,
  time, rework). This plan proposes no trial of either.
- Text-only changes (walkthrough 11): proof off for that one task, as a visible per-task choice, with review and
  checks still running. No new setting or plugin. It sits in [5. Merge gate](#5-merge-gate)'s proof hold.

### Settled here, without the person

- **The strengths and the order** in [the candidates](#the-candidates-ranked).
- **Needs' rule follows the Ban risk switch.** A ban-risk hold is the person's only when the switch says Ask me, or
  when the Assistant answered hold. The first plan had it always the person's.
- **The Review ledger starts from `landing.result`** (`landing.py:257`), which already answers passed, must fix,
  unreviewed or off for a commit. The other copies fold into it.
- **The run's "start nudge" is the Start gate's.** In five of six setups the Assistant added a task and never
  started it (f073dac835). `add` and `start` are two commands, and a task between them is nobody's. A start
  intent is recorded when work is authorized, giving work out becomes one command (`add --start`), and a To do row
  says "Not started" and who added it ([6. Start gate](#6-start-gate)). A plain `add` stays inert, as decision 7
  decided: Start and Add for later.
- **The status rule and "is it merged" are built inside Needs and the Merge gate,** not as modules of their own.
- **Two names in [agentic.md](agentic.md#the-recheck-2026-12-01):** an ask between projects is `project-ask` in
  every command, since "ask" already means four things; and the settings' write side takes the person's answer to
  a proposal with one call, `answer`, for Approve, Deny and Don't ask again.
- **The record of a setting's change is the Settings module's, and Delivery carries it.** communication.md keeps
  a journal of its own for the same change; one thing gets one record
  ([what communication.md settled](#what-communicationmd-settled)).
- **Shared files get a "split first" slice** before two rebuild tasks run beside each other ([where a slice can't
  stay in one module's files](#where-a-slice-cant-stay-in-one-modules-files)).
- **Modules use herdr-core's own status, events and documents** where it has them ([what herdr-core already
  offers](#what-herdr-core-already-offers)).
- **"Upstream cost" no longer ranks anything.** It stays in each candidate as history, with what changes once it is
  gone.

### Open, from the last review

Codex reviewed this plan once and found six must-fix points. Each has an answer written into the plan, and none of
those answers was reviewed again. So none is settled here. Each is a required test of the build slice named, in
milestone "4 · Core rebuild", and that slice's own review is where the answer is checked.

1. **Adding a task was a permission to start it.** Slice: [6. Start gate](#6-start-gate), the start intent.
   Required test: a plain `add` starts nothing and records no intent; `add --start` records one, and a To do row
   says "Not started" and who added it. Decision 7 settled that a plain `add` (Add for later) never starts.
2. **A reviewer its provider refused could land under Merge anyway.** Slices: [3. Review ledger](#3-review-ledger)
   and [5. Merge gate](#5-merge-gate). Required test: a round that was refused, skipped or never run holds for the
   person whatever "When review isn't fully green" says; only a round that ran and wasn't green follows the switch.
3. **The landing record came after the merge.** Slice: [5. Merge gate](#5-merge-gate), `land`. Required test: the
   record is written and the task list saved before the merge, so a stop between the two leaves a record and no
   merge that nothing recorded.
4. **A saved setting could miss the agents running on it.** Slice: [7. Effective settings](#7-effective-settings),
   the write side ([agentic.md](agentic.md)). Required tests: a stop after the save and before the send is handed
   over again on the next read, once, under the same id; and a change to any key, the five once kept from the
   brief included, is enforced for a running task at once and told to its agent on its next turn
   (communication.md's decision 5, decided 2026-12-01), while a task's own value still wins.
5. **The Settings and Delivery slices waited on each other.** Slice: the same write side and its card. Required
   test: `change`, `answer` and the card pass on Needs alone, with none of lane C built; communication.md's slice
   13 comes after and changes only how they travel.
6. **The plan dropped the audit's exception for a lost message.** Slice: [4. Delivery](#4-delivery), or the narrow
   fix before it if decision 6's rerun on main still fails. Required test: a message isn't shown as went while a
   dialog of the agent's own is open; it is held, shown as waiting with why, and typed when the dialog closes.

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
  AGENTS.md "Cheap to carry", the lower the better. A new fork-only file costs 0. An upstream file costs its number
  even when the slice only swaps a call in it.
  - **Since the recheck this field is history.** It ranks nothing: after [the unfork point](#the-unfork-point) no
    file is upstream's. Each candidate keeps its numbers and adds **Once unforked:** what the module may now do that
    the cost had ruled out.
- **Strength:** Strong, Worth exploring or Speculative.
- **Order**

## Needs you: the design

### What is there today

Needs you already has a centre:

- `projectAttention` (`web/shared/attention.ts:197`) turns the snapshot into **actions**. Each action has an id, an
  owner (`you` or `shepherdr`), a kind and an `up` reason. It has eight kinds: `prompt`, `question`, `review`,
  `alert`, `wait`, `chat`, `triage` and `ask`.
- The service stamps them once per snapshot (`service/attention.ts:68` `attend`).
- `service/alert-ledger.ts` remembers on disk what was sent, what closed and how.

Parts 1 to 6b of [needs-you.md](needs-you.md) built this, and it works for what goes through it.

The trouble is what goes around it. Codex audited main at `082d783c`, read-only, and a code map checked each place.
Together they found 26 kinds of thing that ask the person for something, about 45 places that write Needs you state,
and 15 decisions made twice. The recheck at `cbebd2858` read each again:

- **Two of the nine bypasses are fixed, and one of the eleven double decisions,** all by #756. They are marked below.
- **The write sites grew.** `t["attention"]` is set on 9 lines and cleared on 11, in 8 files. With the calls that
  open or close a wait or a hand-up, about 49 places write Needs you state now.
- **Seven new sources arrived.** Four go through the rule. Three are quiet and go around it.

```
 writers (~49 sites)                       one rule (partly)              readers
 ───────────────────                       ─────────────────              ───────
 Python: t["attention"] ×20 ─┐                                        ┌─ red counts, sidebar
 wait and ask opens ×8 ──────┤                                        ├─ Needs you list
 hand-ups ×5, alert label ───┼─► status "need" ─► projectAttention ───┼─ badge count
 service: compat ×8, ────────┤    (forced in 4     (attention.ts)     ├─ chat news rows
 prompts, next ×3 ───────────┤    more places)                        ├─ Tasks count (since #756)
 on_hold, override asks, ────┘    (since #756)                        │
 the Assistant's own card                                             │   around the rule:
                                                                      │
 queue_unsure, triage holds, schedule stops, machine ─────────────────┼─ push alertsOf: Ready, Done,
 warnings, raw hc alert labels, main is red, a held                   │   messages, raw alerts, ops
 reviewer, alerts from timers                                         ├─ Glance: Ready, counts, ops
                                                                      ├─ badge tags (+ snap.asks)
                                                                      ├─ question tray (raw wait.up)
                                                                      └─ Radar, voice (snap.needs)
```

**Sources that bypass the rule.** Each was read on main. The file:line is where it is written and where it shows.

| Source | Written | Shown | In the list, red count, push? |
|---|---|---|---|
| Landing **On hold** (#730) | `landing.py:1048` in `policy` (`t["on_hold"]`) | `service/applies.ts:172-185`, the task's Merge card | **Fixed (#756).** `attention.ts:259-266` makes it an action, `review:<task>:<since>`, the person's. `service/needs-sources.test.ts` holds it. Push and Glance still key it `ready:<task>` (`push.ts:125`), so the list and the phone use two ids for one thing |
| A settings change only the person may approve (#617) | `overrides.py:245` `request` | `web/shared/overrides.ts:39` `overrideFacts`, `web/plugins/alerts/override-ask.tsx:30` | **Fixed (#756).** `attention.ts:268-270` makes it `override:<task>:<id>`, behind the same Done guard as the rest. `overrideCards` itself still has no guard |
| An earlier merge-queue entry ("I checked GitHub") | `queue_owed.py`, `service/next.ts:692` | `web/plugins/tasks/queue-entry.tsx` | None |
| A Triage issue held for possible ban risk | `triage.py:931` `hold_risks` | Its own per-issue hold, plus a raw `hc` alert | Push only, from the raw label |
| A schedule's provider or plan-limit stop (#757) | `provider_stop.py:33` `record` | `service/next.ts:868` `providerStopOf`, the Schedules page | None for the stop. A stopped run's own task gets `t["attention"]` (`provider_stop.py:172`), a second path |
| Machine, memory, settings and usage warnings | `service/next.ts:544` `warningsOf` | `web/src/warnings.tsx` | Push and bell from `service/push.ts:169`, outside the actions |
| An agent's own alert | `commands.py:1675` `cmd_alert`, then `hc label shepherdr.alert` | `attention.ts:115` `alertStands` decides whether it stands | Push reads the raw label (`push.ts:158-164`), gated by `a.notify`, not by `alertStands` |
| Ready and Done | Task status | The task card | Push builds `ready:` and `done:` from status (`push.ts:125, 133`), including `accepting` tasks that have no action |
| An Assistant's unread message | `snap.needs`, `unread()` | The chat | Push reads them itself (`push.ts:143`) |

**Sources that arrived after the first audit:**

| Source | Written | Through the rule? |
|---|---|---|
| The Assistant's own question card (#756) | `person_ask.py` `cmd_ask_person`, read by `service/person-asks.ts` into `snap.personAsks` | Yes: `attention.ts:337-340`, kind `ask`, id `ask:<id>` |
| A landing decision (#761, #799) | `landing.py:607` `request`, called by `at_ready` (`:556`): a typed wait | Yes, as a wait. It is the Assistant's or the person's by Who decides |
| A ban-risk flag the Assistant decides (#800) | `landing.py:351` `ban_flags` | Yes, as that same wait. It is the person's only as the switch says |
| A task paused or stopped by the person (#756) | `agents.py:210` | Yes: the task reads as theirs |
| **Merges wait while main is red** (#760) | `main_breaks.py:386` `hold`, `task.base_wait` | **No.** A card of its own (`web/plugins/tasks/base-wait.tsx`). Quiet by design, but no reader can ask Needs "what is this task waiting for" |
| **A reviewer that is held** (#741) | `service/reviewer-held.ts` | **No.** A card of its own. The run showed the cost: a reviewer on a trust screen read as "Committed, starting review" (09c962e817) |
| **An alert from a timer or script** (#788) | `machine_alert.py`, the label `shepherdr.machine-alerts` | **No.** Push reads the label itself (`service/push.ts`, `labelledAlerts`). Bell only |

**Decisions made twice.** This list is trimmed to the ones that change behaviour.

1. **The status rule exists twice, and a third time in the service.**
   - Python: `agents.py:189` `task_status`. JavaScript: `core/tasks.js:165` `place`.
   - The JavaScript one has a `provider` need (`core/tasks.js:188`) that the Python one lacks. So `shepherdr-task
     list` and the app can disagree on a provider-stopped task. It also has `trust_ask`, `held_ask` and a quiet-time
     grace that Python lacks. Python has the person's own stop (`agents.py:210`) and a failed start, which JavaScript
     lacks.
   - Neither has a branch for the launch gate, a red main or On hold.
2. **Status is forced to "need" in four more places** after `place` runs: `service/compat.ts:632`,
   `service/prompts.ts:105-112` `holdForPrompts`, and `service/next.ts:649-651` and `:674`.
   - `prompts.ts:4-7` says why one was added: "the task's status alone left the counts at 0 while the card stood in
     Needs
     you".
   - The order of these writes decides which reason wins.
3. **`alertStands` reads `task.status === 'need'`** (`attention.ts:115-123`). Whether an alert stands depends on the
   forced status above, not on the action set.
4. **Push gates agent alerts on `a.notify`** (`push.ts:158-164`), and the bell records the same map
   (`service/main.ts:278-293`). An alert the list no longer shows can still push and land in history.
5. **Fixed (#756): the quiet Tasks count.** `web/shared/task-filter.ts:140` now counts the person's actions
   (`yourTasks`, `:106`), the same set as the red count (`view.ts:458`).
6. **Badge tags add `snap.asks`** (`web/shared/alerts.ts:45`), so the tags and the count can disagree.
7. **Glance rebuilds Ready from push's map and counts on its own** (`service/glance.ts:228-245`). Its device gating
   copies push's (`glance.ts:415-426`).
8. **The question tray reads raw `wait.up`** (`web/shared/open-questions.ts:55, 66`), while the list reads the
   actions. So a worker's earlier ask can show as yours in the tray with no row and no count.
9. **One hand-up over two tasks is two list rows and two badge units, but one push** (`attention.ts:392` `yours`).
   Its answer is now the same for all its tasks (#770, `service/hand-up-answer.ts`); the rows and the count are not.
10. **Two queued questions on one task share one push tag** (`push.ts:66`, `tag: n.task ?? n.chat`). The second
    replaces the first on the phone while both count.
11. **Radar has its own `needsYou` and red count** (`web/plugins/radar/model.ts:224, 240`). Voice reads `snap.needs`
    and status directly (`service/voice-tools.ts:458, 922`).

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
- **The end-to-end run of 2026-12-01** ([#813](https://github.com/dmalis/shepherdr/pull/813)) met three more:
  - A worker stopped on its own permissions and asked the person, and its card said Working for 15 minutes
    (d171be5298).
  - A reviewer on Codex's trust screen showed as "Committed, starting review", with nothing saying where to answer
    it (09c962e817).
  - A ready task's card said "Merging" for 78 seconds while main was already red (1f2583b6ff).
- **Two the person hit the same day, both must-fix for the rebuild:**
  - **An ordinary reply became "asks you", with a red dot** (Feedback d712b176f6). The Assistant wrote "…when
    something goes up to you…" in a plain answer. `web/shared/plain-ask.ts` reads an ask off the words of a reply
    (`HANDOVER`, `:38`, matches "up to you"), and `attention.ts:245-247` turns that into a `chat` action owned by
    the person. A need guessed from words is wrong both ways: this one is a false red dot, and Feedback 7481ece1bf
    is a real wait in plain words that never showed.
  - **Tapping that Needs you row while its chat was open did nothing** (Feedback fa175e12ea). The row knows its
    chat, not the message that asks.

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

One module, **Needs**, owns the whole concern. Its interface is two writes and two reads:

- **`raise(need)`:** a source says "this needs someone", with a key it mints itself. Raising the same key again
  updates the record. It never makes a second one.
- **`clear(id, how, note)`:** the source says it is over, and how: answered, settled by the Assistant, moved on, or
  gone.
- **`needsOf(scope)`:** every open need in a space, a task or everywhere. Each comes once, with its level and owner
  already worked out.
- **A second read, from communication.md: `may_settle(need, caller)`.** Who is shown a need (its owner) and who
  may answer it are two facts. This one is worked out from Who decides when it is asked, never stored at `raise`,
  so a switch changed while a question is open holds from that moment. It is the same rule table, read for
  another column ([what communication.md settled](#what-communicationmd-settled)).

**What moves behind it:**

- the level and owner rule;
- deduplication;
- the Late after clock (late, a stall: #883) and the hand-up;
- the no-Assistant check;
- grouping;
- which needs notify, and with what tag;
- when each closed, and how;
- the Handled list.

Readers never decide Needs you again from task status, raw labels or settings.

### The record

| Field | What it holds |
|---|---|
| `id` | The source's own key, stable for one round of one thing: `prompt:<chat>:<prompt>`, `wait:<wait id>`, `hold:<reason>:<task>:<head>[:<generation>]`, `override:<request id>`. For a message that wants something (a question, a hand-up, a proposal), the id is its message's id (communication.md). Each hold has its own reason in the id: `landing.policy` (`landing.py:1015-1048`) can put a vision hold and a proof hold on one head, and they are two needs. On hold adds its own generation. A new round (a new head, a new wait generation) gets a new id, so it is new to the person. This is PagerDuty's `dedup_key` and Opsgenie's alias. Where `projectAttention` already has an id for the same thing (`wait:<id>`, a prompt's id), the record keeps it, so the `sent` records in `alerted.json`, phone tags and links stay valid. Any id that does change is migrated in the ledger before push moves to it |
| `source` | One of a closed list: `prompt`, `hands`, `ask`, `wait`, `hand-up`, `review`, `hold`, `override`, `alert`, `triage`, `schedule`, `machine`, `chat`, and from communication.md `message` (a message Not delivered, or Not yet confirmed with no safe way to send it again) and `stall` (an agent or a mark past a limit that only shows). A `hold` names its reason: `vision`, `ask-first`, `ban-risk`, `proof`, `merge-accept`, `on-hold`, and since the recheck four for review, never one: `review-refused` (a reviewer was refused by its provider and nobody waived it), `review-skipped` (a reviewer was skipped on the person's word), `review-without` (handed in without review on the person's word; all three from `landing.person_hold`, `landing.py:299-311`) and `review-not-green` (the rounds are used, and a must-fix is left or the last fix is unreviewed). `ask-first` covers a named item, a reviewer that gave no Ask me first line, and no verdict for this commit (`landing.py:312-319`). Then `base-moved` (`landing.py:1140-1144`), `main-red` (`main_breaks.hold`) and `launch` (`launch_gate.py`). A quiet hold is still a need: it is Level 1, so "what does this task wait for" has one answer. A test fails on a source the rule doesn't name |
| `subject` | What it is about: a task, a space, a chat, a schedule or a machine. A hand-up over several tasks keeps them all in one record, and `needsOf` gives it back for each of them |
| `owner` | Worked out by the rule, never written by a source: the Assistant (Level 1) or the person (Level 2) |
| `level` | Worked out by the rule: 1 or 2 |
| `why` | One line in the person's words, written by the source |
| `since` | When the source first raised this id |
| `deadline` | When a Level 1 wait is late if nothing settled it (Late after; never Level 2 by the clock, #883), or none |
| `closes` | The one fact that ends it, in words and as a check: "the prompt leaves the screen", "the task leaves Ready", "the setting is set", "the wait's generation moves on". The source clears the need when that happens. The reconciler (below) clears it if the source never does |
| `card` | What opens: the task card, the chat card, or the Settings row. One tap lands on it. For an ask it names the asking message too: a tap opens that chat at that message and highlights it, and does the same when the chat is already open (Feedback fa175e12ea; Slack's and Linear's jump to a message) |
| `count` | How many times the source raised it again while it was open (Opsgenie's count). A repeat shows as "3 times since 10:04", not as three items |
| `snoozed` | Reserved for snooze (#674). Nothing in the first build writes or reads it |
| `outcome` | Once closed: how, when, and the Assistant's note when it settled it. Kept seven days for the Handled list and for a late tap |

### Where it is stored, and why

There are three stores, each for what only it can know, and one database, for conversations only.

- **A need a conversation raises lives with its conversation** (a question, a hand-up, a landing, a proposal, and
  their waits): in communication.md's conversation store, SQLite on the conversation's owning machine, raised and
  cleared in the same transaction as its message ([How Shepherdr reacts](communication.md#how-shepherdr-reacts)).
  Needs' rule still decides its level and owner, and `needsOf` reads it beside the rest. Every other need stays
  where the bullets below put it, until an invariant needs a transaction.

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
    (`service/compat.ts:592-632`, `service/screens.ts` `createScreens`).
  - The service raises those through the same `raise`, and clears them when a fresh read shows the screen changed.
  - **A restart doesn't lose them.** The ledger keeps each open need's last-known record, prompts included. Today,
    after a restart, `keepLast` needs one good read of a machine before it keeps anything
    (`service/attention.ts:79-84`).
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
  - `web/shared/needs.ts` `raise` and `clear` for live facts: prompts, hands, machine warnings.
  - `needsOf` for every reader.
- **Never from words.** No need is raised by reading what an agent wrote. `web/shared/plain-ask.ts`'s word match
  (`HANDOVER` and its neighbours) and `service/plain-ask.ts` are deleted, not moved (Feedback d712b176f6).
  - The Assistant's ask to the person is explicit: its own question card (`person_ask.py` `cmd_ask_person`, #756),
    source `ask`. The Assistant's template tells it to ask that way; that line and how the ask travels are
    `communication.md`'s.
  - A reply that ends a turn without an ask raises nothing. It is an unread message, which the chat already marks.
  - Source `chat` stays only for a fact: the Assistant's own terminal waits on a prompt or a card.
- **Agents: unchanged.** A worker's `shepherdr-task ask` and the Assistant's `alert --task` are already typed
  commands. They call `raise_need` inside.

### The rule: settings to owner and level

The rule is one pure function and one table, in one file. Python and TypeScript both read the table from one JSON
file, the same way `layout.py`'s paths are shared today, so there is no mirror to drift.

| In order | When | Level | Owner |
|---|---|---|---|
| 1 | `source` is one of the person's four: `prompt` (trust, permission, sign-in); `hold` for the person's own Accept (`vision`, `ask-first`, `merge-accept`, `proof`, `on-hold`, `review-refused`, `review-skipped`, `review-without`, and `ban-risk` and `review-not-green` when their switch leaves them to the person); `override` that only the person may approve; `hands` | 2 Needs you | The person |
| 2 | The Assistant handed it up (`up: asked`) and hasn't taken it back (`settled`); or no Assistant is running in its space (`up: no-shepherdr`, its words saying so first). Its `deadline` (Late after) passing is never one (#883): the wait is `late`, a stall on its task and in the stall view, Level 1 and the Assistant's | 2 Needs you | The person |
| 3 | It is a decision, and the repo's settings don't let the Assistant settle it: Who decides is you (`tasks.decides`, `who_decides.py`). A guidance ask (`shepherdr-task ask` under Who decides = you) is not a decision: it stays the Assistant's (`who_decides.py:14-23`) | 2 Needs you | The person |
| 4 | Anything else | 1 With Shepherdr | The Assistant |

**`merge-accept` covers Ready waiting for the person's Accept.** It is a counted Level 2 need, and its push goes out
under the device choice "Needs you" (`web/shared/reach.ts:13-24`, topic `ready`), as today. A Ready task that merges
on its own raises nothing.

**Two holds follow a switch, and the table reads it through the settings module, never on its own:**

- **`ban-risk` follows the Ban risk switch** (`tasks.ban_risk`, `landing.py:65`, #800 and #809). Ask me: row 1, the
  person's. My Assistant decides: row 4, the Assistant's, unless the Assistant answered hold, another of the
  person's items is named with it, or the decision is still open (`landing.ban_flags`, `:351`). Off: no need is
  raised. The first plan had it always the person's.
- **`review-not-green` follows When review isn't fully green** (`tasks.review_not_green`). Ask me: row 1.
  Decides: the Assistant's, or the person's by Who decides (row 3). Merge anyway: no need is raised.
- **The three other review holds follow no switch.** `review-refused`, `review-skipped` and `review-without`
  are row 1, the person's, whatever that switch says, Merge anyway too. `landing.person_hold` asks them apart
  from it today (`landing.py:299-311`): nobody judged all of the change, so only the person may merge it. An
  earlier draft of this recheck had one `review` reason for all four, which Merge anyway would have silenced.
- **`base-moved`, `main-red` and `launch` are never the person's by themselves.** They are row 4, quiet, and reach
  the person only through row 2.

Rows 2 and 3 keep the cases `projectAttention` handles today (`web/shared/attention.ts:285-315`):

- a worker's words that ask nothing (a statement) never reach Level 2 on a deadline;
- a hand-up the Assistant took back drops to Level 1;
- a record still landing stays quiet for at most a tick.

The rule's test pins each of these.

**How the rows follow the person's decisions:**

- **Row 1 is the person's "straight to Needs you" list, and nothing else.** A test fails if any other source reaches
  Level 2 without passing row 2 or 3.
- **Rows 2 and 3 are the person's definition of Level 2:** the Assistant can't settle it under the repo's settings,
  or it handed it up, or no Assistant runs. Late after passing is not one (#883): late is a stall, Level 1.
- **Row 3 keeps "based on the settings you decide whether you can handle it" deterministic.** The Assistant never
  judges whether a question is its to settle; the table does.
- **The urgent mark is unchanged.** It still orders the Assistant's news (`news.py`'s `urgent`) and adds no level.
- **Row 4 is the person's words of 2026-12-01:** "If a worker or reviewer or someone asks the Assistant, as the
  orchestrator, something, then this is not the checkpoint to get my attention." A message or a question to the
  Assistant is Level 1 by the table. It turns red only through row 2 or 3, never because of who sent it. And a red
  dot is a Level 2 need, nothing else: it shows when the need is raised and goes when its `closes` fact holds. How
  those messages travel is `communication.md`'s.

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
| Red counts, sidebar, Tasks button, bell count | `needsCount` (`view.ts:458`) over `yours` | `needsOf(scope)`, Level 2, counted by id |
| Quiet Tasks count | The person's actions since #756 (`task-filter.ts:140`), the same set as the red count | The Level 1 count, labelled With Shepherdr |
| Needs you list | `needs-open.ts`, `task-filter.ts:106` | `needsOf`, grouped |
| App badge and its tags | `alerts.ts:45`, plus `snap.asks` | The ids of Level 2 needs |
| Push and the bell | `alertsOf` (`push.ts:86`), many rules | One alert per id on reaching Level 2, tagged with the id. Ready waiting for Accept is one of these (`merge-accept`). The device choices in `web/shared/reach.ts` keep their meaning: Done is pushed only under "Needs you and done", and an Assistant's messages and machine notices stay in the bell only (`BELL_ONLY`). Those are notices, not needs: never counted, read from their own source |
| Glance | Its own Ready and counts (`glance.ts:228-245`) | `needsOf`, and the same notify decision as push |
| The task's own cards for a red main and a held reviewer | Their own snapshot fields (`web/plugins/tasks/client.tsx:579-587`) | `needsOf(task)`: the card shows the need, and the need says where to answer it |
| Question tray | Raw `wait.up` (`open-questions.ts:55, 66`), plus question cards and typed asks (`open-questions.ts:102-120`) | `needsOf`, sources `prompt`, `ask` and `hand-up`. It moves only once every open question has a record of its own: each question card and each typed ask, even one whose task now waits on something else. Each record keeps its answer target (the chat that asked), so an answer still reaches that agent when the Assistant is down. It stays pinned until its own answer or withdrawal (VISION promise 6). `open-questions.test.ts:103` (an unanswered ask hidden by failing checks) stays green |
| Chat news | `waitsOnPerson` (`needs-you.ts:49`) | Level 1 items for the Assistant, Level 2 lines for the person |
| Voice, Radar | `snap.needs`, their own `needsYou` | `needsOf` |
| Handled by Shepherdr | None | Closed Level 1 needs with their note, from the ledger. Quiet, never pushed |

The device decision (mute, visible, grace) moves into one function that push and Glance both call, so a mute fix
reaches both.

### What the research says, and what fits

| From | What it does | What fits here | What doesn't |
|---|---|---|---|
| **PagerDuty** (Events API v2, escalation policies) | Every event carries a `dedup_key`, and `trigger`, `acknowledge` and `resolve` act on it. An escalation policy moves an unacknowledged incident to the next rule after a timeout | The source-minted id is the `dedup_key`. `raise` and `clear` are trigger and resolve. Late after (#883) is a timeout that marks it late and nudges its Assistant, never an escalation to the person: the Assistant's hand-up is | **Acknowledge:** in PagerDuty it stops escalation while someone claims it. Here it would be a claim with no end, and the agreed design has "no claims, leases or renewals" ([needs-you.md](needs-you.md)). Escalation stops only when the source clears. **Urgency levels:** the person decided against an Urgent level for now |
| **Opsgenie** (alerts, escalations, heartbeats) | An alias dedupes, and a repeat raises the alert's count. "Notify next if not acknowledged." Heartbeats raise an alert when a sender goes silent | The record's `count`: #285's seven filings become one record with a count. Level 1 turns into Level 2 only by a hand-up or with no Assistant running: its deadline makes it late (#883). The no-Assistant check and the stall engine's liveness ([never-stalls.md](never-stalls.md), L4) act as the heartbeat | Escalation chains through several people. There is one person here |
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
- **A case from Codex's review of the recheck:** with When review isn't fully green set to Merge anyway, a
  reviewer refused by its provider, a skipped reviewer and a hand-in without review each still give one
  Level 2 need, the person's, with its own reason. Only `review-not-green` gives none.
- **Must-fix cases the person hit on 2026-12-01, one test each, at the interface:**
  - **A reply's words raise nothing** (Feedback d712b176f6). A snapshot whose Assistant ended its turn with "when
    something goes up to you, I'll say so" and no question card gives no need, no red dot and no "asks you" row.
    The same snapshot with the Assistant's question card gives exactly one Level 2 need, source `ask`.
  - **A tap on an ask's row lands on its message** (Feedback fa175e12ea). With the chat already open, opening the
    need's `card` scrolls to the asking message and highlights it. With the chat closed, it opens there. A need
    whose message is gone opens the chat's end and still clears nothing.
- **A must-keep from before the rebuild** (AGENTS.md, "Work moves by milestone"): a wait on the person in plain words
  must still reach them (Feedback 7481ece1bf). The rebuild keeps that by the explicit ask, never by a better word
  match, and its test is the pair above.

### Built in this order

Each step is one pull request. Each keeps today's behaviour except where it names a fix, and runs the flow check
(`test/test_flow.py`). The order of the steps among themselves is below; which layer of the one order each
lands in is [rebuild.md](rebuild.md)'s "Where each module's steps land".

1. **The rule and the record, read-only.** This is Codex's "smallest change", below.
   - `web/shared/needs.ts` holds the table, the record type and `needsOf`.
   - `needsOf` is built by adapting `projectAttention`'s actions, plus the bypassing sources in the table above.
   - Nothing reads it yet. A test compares its counts with today's and lists each difference as a known fix.
2. **Readers move to `needsOf`.**
   - Counts first.
   - Then the task card's own visibility decisions (`web/plugins/tasks/client.tsx:579-587`).
   - Then push and Glance through the shared device decision, with the ledger cutover in `service/main.ts:278-295`.
     Kept ids, or ids migrated first; see the record's `id`.
   - Then the tray, voice and Radar together, at settlement's cutover: communication.md's row 8 (layer 10), after
     the open waits are migrated and each question has its own record; until then all three stay on their old path,
     never in row 3 with the readers above.
   - The collisions close here.
   - The `needs-you` schedule trigger (`automations.py:874-876`, "its agent asks something, or waits for a reply")
     keeps firing on the same moments. Its saved schedules depend on it.
3. **`needs.py` and the Python sources** move to `raise_need` and `clear_need`, one source at a time.
   - Holds come first: On hold, overrides, the queue entry, and the quiet ones (a red main, the launch gate, a held
     reviewer). The Merge gate and the Start gate return their hold as a value; raising it is one call here.
   - Waits, hand-ups and the Assistant's own question card come next, with communication.md's slice 7
     (conversations and `settle`): a need is raised and cleared in the same write as its message. This is the
     part of Needs that waits for Delivery.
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

The rank is by the failures a module would end, not by upstream cost: that column is gone, and each candidate keeps
its old numbers as history. Strengths changed by the recheck are marked.

| Rank | Candidate | Strength | What the recheck found |
|---|---|---|---|
| 1 | [Needs](#1-needs) | Strong | 7 of 9 bypasses stand, 3 new quiet ones. The run's wrong cards (Working, Merging, "starting review") are its readers |
| 2 | [Agent state](#2-agent-state) | Strong | Not rechecked: `communication.md` |
| 3 | [Review ledger](#3-review-ledger) | Strong | About 12 copies of "does a round cover this commit". The record and the card disagreed in the run |
| 4 | [Delivery](#4-delivery) | Strong | Not rechecked: `communication.md` |
| 5 | [Merge gate](#5-merge-gate) | **Strong**, was Worth exploring | No single "may this merge now?". Five call sites must know the holds' order. Four more fixes of one shape since the first plan |
| 6 | [Start gate](#6-start-gate) | **Strong**, was Worth exploring | `launch_gate.py` is built and deep, for the provider stop only. Seven other holds are still asked per path, and in the run a task added and never started was nobody's, five times in six |
| 7 | [Effective settings](#7-effective-settings) | **Strong**, was Worth exploring | A new switch costs 12 to 17 source files. It now carries the lean list, the card and the undo |
| 8 | [One status rule](#8-one-status-rule) | **Worth exploring**, was Speculative | Three copies now, and two wrong cards in the run. Built inside Needs |
| 9 | [One "is it merged"](#9-one-is-it-merged) | **Worth exploring**, was Speculative | A reused branch name reads as merged at two unguarded calls. Built inside the Merge gate |
| 10 | [Two ports: herdr-core and GitHub](#10-two-ports-herdr-core-and-github) | Worth exploring, new | 1,024 `patch(` calls in one test file. Each module's tests fake `hc` and `gh` their own way |
| 11 | [The ask and the journal](#11-the-ask-and-the-journal) | Worth exploring, new | Eleven files for one ask's life. No record of what a task did in order. `communication.md` |
| 12 | [The hand-in](#12-the-hand-in) | Worth exploring, new | `ready` and `reviewed` hold the review round, the landing and the pull request in one command each |

### 1. Needs

- **Files:**
  - Today's centre: `web/shared/attention.ts`, `service/attention.ts`, `service/alert-ledger.ts`.
  - Readers: `service/push.ts`, `service/glance.ts`,
    `web/shared/{alerts,view,task-filter,needs-you,needs-open,open-questions}.ts`, `web/plugins/radar/model.ts`,
    `service/voice-tools.ts`, `web/plugins/tasks/client.tsx:579-587`.
  - The ledger and push cutover: `service/main.ts:278-295`.
  - Writers: `service/{compat,prompts,next,person-asks,reviewer-held}.ts`, and in Python `wait_record.py`,
    `hand_up.py`, `person_ask.py`, `landing.py`, `overrides.py`, `queue_owed.py`, `triage.py`, `provider_stop.py`,
    `main_breaks.py`, `launch_gate.py`, `machine_alert.py`, plus `commands.py` and `tick.py`.
- **Problem, with real failures:** see "What is there today":
  - about 49 write sites and 10 decisions made twice;
  - the no-reply wait that held a green pull request (#702);
  - the count fixes #45, #121, #223, #426, #142 and #1633, and #756, which fixed two bypasses by adding two more
    branches to `projectAttention`;
  - three wrong cards in the end-to-end run (d171be5298, 09c962e817, 1f2583b6ff);
  - a red dot guessed from an ordinary reply's words, and a row whose tap did nothing (Feedback d712b176f6,
    fa175e12ea): both must-fix, each with its test in "Tests at the interface", and again through the page in
    communication.md's slice 10.
- **Solution:** the **Needs** module above.
  - Interface: `raise`, `clear`, `needsOf`.
  - Behind it: the level rule, dedupe, the deadline, grouping, notify, closing and the Handled list.
  - Deleted: the list at the end of "Built in this order".
- **Benefits:**
  - Locality: one file for "is this the person's?".
  - Leverage: every count, badge, push and list agrees by construction.
  - Tests: one rule table, plus one "reads only `needsOf`" test per reader, replacing per-reader cases.
- **Dependencies:** in-process for the rule and `needsOf`. The stores are local files, tested on a scratch folder.
- **Upstream cost (history):**
  - The module's own files are fork-only: both attention.ts files, alert-ledger.ts, prompts.ts, wait_record,
    hand_up, landing and overrides are ours, absent upstream.
  - Upstream files were to be touched only to swap a read or a write for one call: service/main.ts 87, compat.ts
    73, commands.py 61, web/plugins/tasks/client.tsx 52, tick.py 40, voice-tools.ts 25, next.ts 21, view.ts 20,
    push.ts 16, glance.ts 14, alerts.ts 11.
- **Once unforked:** the "one hunk each in main.ts and compat.ts" limit goes. The four forced-status writes are
  deleted where they stand, not wrapped, and `core/tasks.js` `place` gives up its Needs you branches to the rule
  (candidate 8).
- **Strength:** Strong.
- **Order:** first. Steps 1 and 2 are TypeScript only and run beside the engine lanes. Step 3 waits for the gates'
  records and for Delivery's `settle` (communication.md's slice 7). See "Top recommendation".

### 2. Agent state

**[communication.md](communication.md) designs this module** and settles its interface and its order: five states
(`starting` is new); `since`, `cause` and `progress` in the answer; and a second call, `watch`, the one
subscription to herdr-core's events. What follows is the first plan's, kept as that spec's starting point, and
was not rechecked.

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
  - `commands.py`: `rounds_used` (`:1206`), `artifact_rounds` (`:1213`), `review_refusal` (`:1217`),
    `moved_reviewed` (`:1266`), `rounds_this_run` (`:1361`), `carried_over` (`:1366`), `cmd_reviewed` (`:1428`).
  - `review_records.py` (1,427 lines): `passed_for` (`:211`), `cmd_reviewed` (`:760`), `refusal` (`:1222`).
  - `review_slots.py` (963 lines): `waived_on` (`:236`), `advance` (`:575`), `reviewers` (`:808`), `recorded`
    (`:859`).
  - `review_rebase.py:17` `rounds_left`, `review_decide.py` (`rounds_used` `:68-77`, `covers` `:161`),
    `review_risk.py`, `review_since.py`, `review_proof.py`, `brief_rounds.py`, `vision.py` `check_words`.
  - `settings.py:1226` `review_limits`, `landing.py` `_speaks` (`:229`), `record_for` (`:238`), `result` (`:257`).
  - `service/model.ts` (its own words for the last recorded round, `:470`), `web/shared/applies.ts`,
    `service/next.ts`, `tools/sync/gate.py`.
- **Problem:** every part of "what did review say about this commit" is answered several times.
  - **Rounds used is counted four ways.** `commands.rounds_used` skips artifact rounds and the final check.
    `artifact_rounds` counts only artifact rounds. `review_rebase.rounds_left` keeps its own `REVIEWED` list and
    skips neither (#423). `rounds_this_run` filters by start time and skips the final-check filter.
  - **"Does a round cover this commit?" has about 12 copies** of "the exact head, or `moved_reviewed`, or
    `carried_over`": `commands.review_refusal`, `commands.cmd_reviewed`, `review_records.passed_for`,
    `review_decide.covers`, `landing._speaks`, `record_for` and `result`, `review_slots.waived_on`,
    `review_risk.py` twice, `landing.merge_hold` (which accepts `moved_reviewed` only), `vision.check_words`,
    `review_rebase.since_words` and `catch_up.py`. The first plan counted five.
  - **Rounds allowed has one resolver in Python** (`settings.review_limits`) **and two mirrors in TypeScript.**
  - **`t["reviews"]` has three writers,** and a round with two reviewers is written there only when every slot has
    an outcome. Until then its state lives in a second record, `t["review_round"]`.
  - **The card words its own result from raw `reviews`** (`service/model.ts`), though #796 added one read of each
    reviewer's state (`review_slots.reviewers`: passed, must fix, failed, refused, running, missing, waived). That
    read is Python only.
  - **The record can't say two things it is asked for:** which kind of run a round was (code, artifact, research;
    only `final` is a field), and the Must fix level the reviewer ran under.
  - **Real failures:**
    - **Ready refused a HEAD that was the reviewed commit** (`e152bb6d`, #490; `c9c7cc9b`, #419).
    - **The sync's gate wants a round on the exact head while ready accepts a clean base merge** (finding
      157e99f1e2, [never-stalls.md](never-stalls.md)).
    - **In the end-to-end run, a reviewer's record said must fix while the task's card said "no review"**
      (f0d69426fe): the slot had its outcome, the round wasn't written yet, and the card read the other record.
    - **A reviewer whose sandbox refused every command ended its round with nothing the record could name**
      (e3cd812d49).
    - **A research round with no reviewer** leaves a record with no head (`result: report`, `no_commit`), which the
      copies above read three different ways.
    - **An answer to an older review wait read as a new round** (Feedback f103e3023c), and a tests-only commit after
      the last check re-asked the whole review decision (Feedback ca50445618).
- **Solution:** `review_ledger.py`, with one interface, grown from `landing.result`, which already answers `off`,
  `passed`, `must_fix` or `unreviewed` for a commit:
  - `ledger(s, t, head) -> {allowed, used, left, covers_head: passed | must_fix | unreviewed | off, reviewers,
    record}`.
  - `record(t, round)` is the only writer. A round is one record from the moment it starts: its slots are fields of
    it, so "one reviewer is done, one is running" is a state of the round, not a second record.
  - `allowed` is the authorized budget only, never brief prose (#617; `brief_rounds.py:36` `apply`). It comes with
    where each part came from: the live effective setting and its layer, read at each decision, never a copy kept
    from the brief (communication.md's decision 5, decided 2026-12-01, replaces #527's keep-from-brief rule); a
    task's own value, set by the person, which wins over the repo's, space's or Everywhere's; and each added round
    as its own grant, for which decision and who added it (`overrides.grants`, `overrides.py:71`). A legacy
    `t["brief_rounds"]` is no longer read: the live setting applies, unless the task has its own value.
  - `used` is one count with its kinds, so "artifact rounds" and "rounds this run" are fields, not functions.
  - `reviewers` is #796's per-reviewer state, with `refused` and `failed` saying why in the reviewer's own words.
  - The record gains `kind` and `must_fix`. A research round is a kind, not a round with a missing head.
  - It is the only reader of `t["reviews"]`, the slots and the grants. `show --json` publishes it, and
    `service/model.ts`, `applies.ts` and the gates render it.
  - A capped review decision stays one hand-up to the person with the Assistant's recommendation
    (`overrides.escalate`, `:564`). #730 retired the Assistant's added-rounds allowance for tasks started since
    (`overrides.allowance`, `landing.new`), and that still holds.
  - **Not in it:** whether the reviewer's terminal started, works or ended. That is Agent state's
    (`communication.md`). The ledger keeps one link from a slot to its terminal and asks.
  - Deleted: `review_rebase.rounds_left`, `artifact_rounds`, `rounds_this_run`, the older of the two
    `cmd_reviewed`s, the 12 inline copies, `service/model.ts`'s own result words, the TypeScript round defaults, and
    the `shepherdr.review` label as a second copy of the row.
- **Benefits:**
  - Locality: the review rules from #5, #423, #490, #742 and #796 live in one file.
  - Leverage: ready, merge, the card, Glance and the Merge gate agree.
  - Tests: one table of review records and heads, instead of a scenario per caller (`test_review_records.py` has 71
    `patch(` calls today).
- **Dependencies:** in-process. The ledger is a pure read of the task's record and the effective settings.
- **Slices:**
  1. `ledger()` read-only, beside today's code, compared in a test over recorded tasks (the run's six setups).
  2. `covers_head`: the 12 copies become calls, one caller per pull request where the caller is another module's.
  3. One record per round, with slots, `kind` and `must_fix`; one writer.
  4. `show --json` publishes it; the card renders it; the TypeScript copies go.
  5. The guard test: no file but `review_ledger.py` reads or writes `t["reviews"]`.
- **Upstream cost (history):** mostly fork-only files. Call swaps in commands.py 61, settings.py 43, model.ts 36,
  next.ts 21.
- **Once unforked:** the first plan kept `rounds_used`, `moved_reviewed` and `carried_over` in `commands.py` as
  "upstream's internals it calls". They move into the ledger's file, and `commands.py` keeps one line per command.
- **Strength:** Strong.
- **Order:** the engine lane, after the settings declaration (its `allowed` reads it) and before the Merge gate,
  which builds on `covers_head`.

### 4. Delivery

**[communication.md](communication.md) designs this module** and settles its interface and its order: four calls
(`deliver`, `settle`, `state`, `messagesOf`), a mark per recipient, and Delivered only once the agent has taken
the message. What follows is the first plan's, kept as that spec's starting point, and was not rechecked.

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
  - `landing.py` (1,710 lines): `policy` (`:1015`), `merge_hold` (`:1074`), `proof_missing` (`:1127`), `view_hold`
    (`:1148`), `undecided` (`:1197`), `persons` (`:1215`), `live` (`:1232`), `current` (`:1241`), `queued_out`
    (`:1311`).
  - `merge_guard.py`: `note` (`:50`), `hold` (`:104`), `red_now` (`:121`), `pr_merge` (`:146`), `local` (`:204`),
    `read` (`:294`).
  - The holds' own files: `vision_hold.py`, `proof_hold.py`, `review_risk.py`, `main_breaks.py` (`hold`, `:386`),
    `main_red_merges.py`, `issue_link.py`, `queue_owed.py`, `triage_fix.py` (`queue_hold`), `merge_wait.py`
    (`:140-152`), `checkwait.py`.
  - Callers: `commands.py` (`merge_now` `:2791`, `_merge_now` `:2812`, `cmd_merge` `:3013`, `cmd_accept` `:3114`,
    and ready's own merge), `tick.py` (`queue_pass` `:109`, `refuse_queue` `:149`, `:256`, `:277`, `:630`),
    `github.py` (`none_coming_merges` `:1331`, `checks_missing` `:1338`).
  - The card's copies: `web/shared/applies.ts:447` `mergeHold`, `web/shared/landing.ts`, `main-breaks.ts`,
    `checks-wait.ts`.
  - Outside all of it: `tools/sync/gate.py:550`, the sync's own `gh pr merge`.
- **Problem:** `landing.py` is the one landing policy (#730) and `merge_guard.pr_merge` is the one place that calls
  `gh pr merge` (#411). But no function answers "may this merge now?".
  - **`pr_merge` asks seven holds in an order of its own:** Triage's queue hold, `landing.merge_hold`, the vision
    hold, red checks or `landing.view_hold`, a red main, the issue link, and the earlier queue entry. Then it writes
    the landing.
  - **Its callers must run six steps first, in order:** `merge_guard.read`, `note`, `vision_hold.settle`, `pin`,
    `head_waits`, `merge_hold` (`commands.py:2833-2865`). Five call sites repeat that. The order is the interface,
    and nothing holds it.
  - **`landing.policy` is named as a question and writes four fields** (`landing_held`, `on_hold`,
    `landing_checked`, `proof_held`), and still has a branch for tasks from before #730.
  - **"Merge on its own" is decided four ways:** `commands.py` falls back to the setting; `tick.py:256` and
    `merge_wait.py:145` read only `auto_merge`; `github.none_coming_merges` is a fourth.
  - **"Are checks missing?" is called with and without `expect`** (`merge_wait.py:152` against `tick.py:277`).
  - **The person's holds come in a different order** in `landing.persons` (`:1215`) and in the card's `mergeHold`:
    proof is first on the card and fourth in the engine. So the card and the CLI can name different reasons.
  - **`merge_hold` accepts `moved_reviewed` but not `carried_over`, while `_speaks` accepts both** (`:1103`,
    `:229`). A clean base merge that ready took can be held at merge as "at another commit".
  - **The guard test checks one thing:** that the text `("pr", "merge"` and `queue_hold(` appear only in two files
    (`test/test_repo.py:338`). It can't see a caller that skips a step or a hold asked out of order.
  - **Real failures:** #411 (three of four merge paths missed a hold), `8db2ef95` (#1356), `13058409` (#84). Since
    the first plan, four fixes of that same shape: #753, #761, #778, and Ban risk as a switch (#800 and #809, 27
    and 20 files). In the end-to-end run a ready task said "Merging" for 78 seconds while main was red
    (1f2583b6ff). Feedback: the person's yes on the Assistant's card couldn't merge a task held for their Accept
    (feecd36181), a ban-risk task asked again after a conflict (7f15f549fb) and after a rebase that changed nothing
    (c88f9221af), and a repo with no checks merges anything (9f4d8116cb).
- **Solution:** `merge_gate.py`, grown out of `landing.py` and `merge_guard.py`, with one interface:
  - `decide(s, t, view, by) -> go | wait(hold) | fail(words)`. It is a pure read: settings, the task, and `view`
    (the pull request, its checks and the base, read once by the caller's port). It writes nothing.
  - `hold` is `{reason, owner, words, until}`. The holds are one ordered list inside the module, each a small
    function. A new hold is one entry. The order is the list's.
  - `land(s, t, view, by)` is the only thing that merges. Every path (ready, the tick, the queue, Merge, Accept, a
    folder merge) calls it. Its order is fixed, and it is today's (#730, `merge_guard.py:172-201`):
    1. `decide`. Anything but go ends here.
    2. The landing record is written, on the task and in the pull request's description.
    3. The task list is saved, so the record is on disk.
    4. Only then the merge, through the GitHub port, bound to the commit `decide` read.
    - A record that can't be written, in either place, or a list that can't be saved, is a hold: nothing merges,
      and the hold says which write failed. A merge is never on GitHub without its record.
    - A stop between step 3 and step 4 leaves a record and no merge. The next `land` decides again and merges
      under the same record.
  - It asks the Review ledger for `covers_head`, and never reads `t["reviews"]`.
  - It owns `merged(t)` (candidate 9).
  - **An approval is for one exact pair of head and base** (communication.md, "Ids that another module owns").
    `land` merges a pair only on an approval of that pair. When the head or the base moves, the gate's own
    `carries(old pair, new pair) -> yes | no, with why` says whether the review still speaks for the change: a
    merge of the base that touches no reviewed code, or a commit that leaves the reviewed change as it was. The
    rule is the gate's, grown from today's `base-moved` hold; Delivery only takes its answer. An approval the
    gate carries is a new record line, by `shepherdr`, naming the one it came from.
  - A hold whose owner is the person is raised as a need by the caller's one line (Needs, source `hold`). The card
    shows that need, so `mergeHold` and the other TypeScript copies are deleted.
  - **The light path for a text-only change is one task's Proof, and nothing else** (decided 2026-12-01, walkthrough
    11 on #774). Proof off for that one task is the task's own value of the existing Proof switch, read through
    `effective`. It is a visible choice: the task's page and its hand-in say "Proof: off for this task", who chose it
    and when, as any task's own value shows its source. Only the proof hold reads it: review, its rounds and the
    checks still run as the switches say. No new setting, plugin or path is added for it. Its test: a task with its
    own Proof off and no proof lands when review and checks are green, holds like any task when they aren't, and
    shows the choice on its card.
  - Deleted: the six-step prelude at five call sites, `policy`'s writes and its old-task branch (once no task from
    before #730 is open), `merge_wait.py`'s own checks call, `undecided` and `current`'s copy, `proof_hold.py` and
    `main_red_merges.py` as files (28 and 62 lines, one importer each: each is one entry in the list).
- **Benefits:**
  - Locality: a hold is added, reordered or switched off in one list.
  - Leverage: ready, the tick, the queue, the card and the Assistant's "merge them for me" get one answer.
  - Tests: a verdict table over (settings, task, view), with no `patch(`. `test_landing.py` has 70 today.
  - **Gate tests for the record's order,** on the in-memory GitHub adapter: a description that can't be written
    gives a hold and no merge; so does a task list that can't be saved; and a stop after the save and before the
    merge leaves one record, which the next `land` merges under without writing a second.
- **Dependencies:** GitHub is a true external: one port, with `gh` and an in-memory adapter (candidate 10).
  `decide` itself is in-process.
- **Slices:**
  1. `decide` read-only, beside today's path, compared in a test over the run's setups and recorded tasks.
  2. One caller at a time moves to `land`: ready's own merge, the tick, the queue, Merge, Accept, the folder merge.
  3. The hold list takes over the order. `policy` stops writing.
  4. `merged(t)`, bound to the task's own pull request.
  5. The card renders the need. The TypeScript copies go.
  6. The guard test grows: no file outside the module names a hold function or reads a hold's field.
- **Upstream cost (history):** the gate was fork-only. Call swaps in commands.py 61, tick.py 40, github.py 36, the
  three busiest upstream files in the CLI.
- **Once unforked:** the first plan kept `github.py`'s helpers as "upstream's adapters". They move behind the
  GitHub port. The merge paths in `commands.py` (about 1,200 lines) move into the gate's files. And
  `tools/sync/gate.py`'s own merge goes with the sync itself ([the unfork point](#the-unfork-point)).
- **Strength:** Strong, up from Worth exploring. The first plan read "the policy already has one home". The home
  has no door: its callers still hold the order.
- **Order:** the engine lane, after the Review ledger.

### 6. Start gate

- **Files:**
  - Built: `launch_gate.py` (275 lines: `check_task` `:159`, `check_first` `:190`, `start` `:201`, `task_start`
    `:213`, `assistant_start` `:219`, `recheck` `:225`), with its guard `OneLaunchGate` (`test/test_repo.py:838`).
  - Built: `start_preflight.py` (#1122), the gate's preflight: what a brief and settings need for their checks (a
    program, Docker, Postgres, a socket, the boundary hiding one), said at once with who provides it. Advice, never a
    hold: a brief is read by its words, and a worker can do the rest first. `start_gate.preflight` is its one caller.
  - The other holds: `automations.py` (`starts_runs` `:1028`, inlined again in `automations_pass` `:1036`),
    `schedule_gate.py` (`gate` `:151`, `settle` `:378`), `tick.py` (`stop_at_start` `:1094`, `launch_held` `:1118`,
    `stop_holds` `:1126`), `queues.py` (`waiting_ext` `:157`, `waiting_for` `:219`, `queue_reason` `:227`,
    `machine_hold` `:325`), `queue_stall.py`, `start_after.py`, `vision_start.py`, `triage.py:458`
    `start_refusal`, `launch.py:1008` `branch_taken`, `provider_stop.py`.
  - The paths that start something on their own: the tick's queue loop, `automations.fire` (`:714`), `cmd_start`
    (`:666`), `start_after.py`, `after_merge.py`, `triage_fix.py`, `start_again` (`commands.py:2369`), `revive.py`,
    `carry_over.py`, `space_resume.py`, and the reviewer starts in `review_records.py` and `review_slots.py`.
- **Problem:** "may this start now?" is asked per path.
  - **One part is built, and it is deep.** #779 put the provider and plan-limit stop behind `launch_gate.py`: nine
    importers, one question, a guard test. Deleting it would put that check back in nine places. It earns its keep.
  - **It covers only that stop.** The schedule gate, the queue, start-after and the vision start don't use it. The
    tick and the schedules have their own `stop_at_start`, `launch_held` and `stop_holds`.
  - **The other holds are still per path:** the Schedules switch (a queued start doesn't re-check it), pause,
    Triage's start refusal, predecessors (the tick's queue loop never calls `queues.queue_reason`), room on the
    machine, a taken branch, a failed setup.
  - **Real failures:** #757 fixed the provider stop in three paths, #765 in a fourth a day later, and #779 in 13
    files. A queued task whose predecessor was done didn't start (`848e68f2`, #746). Feedback: four narrow races
    after the launch check (fa28acf5fd), and a task set to start after a schedule's run started before that run's
    pull request merged (84c91b1f39).
  - **A start nobody owned: the run's "start nudge".** In five of the run's six setups the Assistant added a task,
    never started it, and told the person its worker would do it (f073dac835). The run's stand-in for the person had
    to ask "Is it running?". `add` and `start` are two commands (`commands.py:117`, `:666`), and the template tells
    the Assistant to run both. A task left between them is `todo`: the same state as one the person said not to
    start yet. Nothing on the task says which of the two it is, who added it, or that nothing will start it.
- **Solution:** `launch_gate.py` grows into the Start gate, keeping its shape:
  - `may_start(s, subject, at, by) -> None | Hold(why, owner, until)`, where `subject` is a task, a schedule or a
    reviewer slot. It is asked right before every start or fire. `by` is the person only when the call is their
    own (their shell or the app, as `launch_gate.person()` tells today), never an agent's, the Assistant's too.
  - It owns one ordered list: a start intent, the plugin and the switch being on, pause, the provider stop,
    Triage's refusal, predecessors, room on the machine, a taken branch, archived.
  - **A start intent is recorded when work is authorized, never when a task is added.** An ordinary `add` leaves
    the task in To do, inert, as today (`commands.py:152`). To do is where work is kept for later, and adding to
    it permits nothing. VISION.md's "From talk to work" says when work starts: on the Start card, on "Go", or at
    once with Understand first off. None of them is an add.
    - The intent is `{when: now | at a time | after named tasks, by, at}`. What authorizes the work writes it:
      `start`, `add --start` and `add --at`, a schedule's run, the person's Start card. `add --after` alone writes
      none (#1176: it was #54's exception, and a task added for later started by itself once its tasks were done).
    - The gate's pass starts only a task that has one. A task with none is never started on Shepherdr's own.
  - **Adding a task is two explicit actions, and no setting** ([decision 7](#decisions-for-the-person), decided
    2026-12-01). Both are named the same in the app, the commands and the template:
    - **Start:** `add --start` adds the task and records "now" in one write. The template's two commands become
      one, and nothing can be forgotten between them.
    - **Add for later:** a plain `add`. The task goes to To do, records no intent, and nothing starts it.
    - There is no setting that makes an add start, or makes Start wait.
  - **A To do task says what it is.** Every task records who added it. Its row says "Not started", who added it and
    when. `add` answers its caller the same in words: added, not started, nothing will start it. In the run the
    Assistant said "its worker will do it" about a task nothing would start; with this it is told otherwise in the
    command's own answer.
  - **What lifts a hold, and what the person's own Start may go past.** It keeps today's releases and adds none:

    | Hold | Lifted by |
    |---|---|
    | No start intent | What authorizes the work, as above. Never the gate's own pass |
    | The provider's stop | Only the person's own Start, Resume, Restart or message, for exactly that launch. A newer stop holds again. Never an agent's call (`launch_gate.py:13-15`, #754) |
    | Its time | The time, or `start --now` |
    | The tasks it comes after | Their merge. A new `start` goes past one that ended without merging (#745). `--now` goes past all of them, only when the person asked (`templates/assistant.md:133`) |
    | Room on the machine | Room, or a second `start` of the queued task (`commands.py:721-724`) |
    | Archived | A `start` puts it back in its list (#706) |
    | The Schedules switch, a plugin that is off, a paused schedule | The person turns it on or resumes it. No Start goes past it |
    | Brief review before start (#618), once built | The brief's review being answered. Only the person's own Start goes past it |
    | A taken branch, a done task, an agent already running, Triage's refusal | Nothing: the start fails with its words, and the task stays as it was |

  - A Hold whose owner is the person raises a need (Needs, row 3). A quiet one is a Level 1 need, so the card can
    say why a queued task isn't starting (#745, #727). A To do task with no intent raises none: it waits for
    nothing.
  - **A plain `add` never starts:** the person decided it on 2026-12-01 ([decision 7](#decisions-for-the-person)).
  - **Not in it:** "did the brief arrive, did the agent start". The brief travels as the agent's last argument
    (`launch.py:1363-1364`), and nothing asks whether it arrived. Agent state answers that from herdr-core's own
    `first_message` and `wait` ([what herdr-core already offers](#what-herdr-core-already-offers)).
  - Deleted: `tick.stop_at_start`, `launch_held` and `stop_holds`, the inlined `starts_runs`, and
    `queues.queue_reason` as a second reading of the queue.
- **Benefits:** a new reason to hold is one entry. The #757 shape (one fix, three paths, then a fourth) can't
  happen. Brief review before start (#618) becomes one entry and one setting, not a new path. And the Assistant
  can give work out with one command, not two, while a plain `add` stays what it is today.
- **Dependencies:** in-process, plus herdr-core for "room on the machine" (the port, candidate 10).
- **Slices:**
  1. The start intent: `start`, `add --start` and `add --at` record it (`add --after` alone doesn't, #1176), the
     gate's pass starts only what has one, and the template's two commands become one. Its tests:
     - a task added with a plain `add` (Add for later) stays in To do through any number of passes, and its row
       says "Not started" and who added it;
     - one added with `add --start` (Start) starts with no second command, and its intent and the task are one
       write: a stop in between leaves neither;
     - no setting changes either answer;
     - an agent's `start` of a task under a provider's stop is held, and the person's own starts it.
  2. One hold per pull request, in the list's order, each with the paths that asked it on their own deleted in the
     same change.
  3. The guard test grows from the provider stop to every hold.
- **Upstream cost (history):** most of the logic was fork-only. Call swaps in launch.py 46, tick.py 40,
  automations.py 18, queues.py 7.
- **Once unforked:** the tick's and the schedules' own start checks are deleted, not wrapped, and `automations.py`
  (1,335 lines) gives up its gate to this one.
- **Strength:** Strong, up from Worth exploring. The pattern is proven here, the same move is left for seven more
  holds, and the run's most common failure is a start nobody owned.
- **Order:** slice 1 right after the split, in the engine lane: the run failed on it five times in six. The holds
  come after Agent state, in the communication lane: they need "is the machine busy" and "did it start" from there.

### 7. Effective settings

The person's words for this module, from 2026-12-01: "I don't want to go overboard with the settings: check them,
remove what we don't need and add what's missing, and make sure I can change all the settings with the agent as
well, and the agent can propose changes. I should get the card to approve or deny, or even 'don't remind me again'
if something like this happens. And of course I need a way to undo this."

- **Files:**
  - `settings.py` (1,336 lines): `DEFAULTS` (`:35`), `settings_layers` (`:120`), `settings_for` (`:135`),
    `setting_sources` (`:156`), `SET_KEYS` (`:528`), `set_task` (`:577`), `by_layer` (`:721`), `task_settings`
    (`:955`), `keep_review` (`:1205`), `review_limits` (`:1226`), `merge_policy` (`:1266`).
  - `assistant_settings.py` (`layers` `:66`, `resolve` `:124`, `rows` `:185`, `settings_pass` `:392`),
    `landing.py`'s own layered read, `who_decides.py`, `build_to_last.py`, `overrides.py`, `switch_offer.py`.
  - About 38 direct `settings_for(...)` reads across the engine.
  - `service/next.ts` (`levelOf` `:110`, `repoLevel` `:243`, `configOf` `:251`, `setConfig` `:293`),
    `service/settings.ts` (`writeSettings` `:115`, `set` `:434`), `service/applies.ts` (`layersFor` `:23`),
    `core/settings.js`.
  - `web/shared/applies.ts` (`valueOf` `:54`, `pickOf` `:91`, `repoApplies` `:149`, `taskApplies` `:243`), and the
    mirror files `web/shared/{landing,decides,overrides,task-groups,vision,main-breaks,ask-after}.ts`, plus a row
    component per switch in `web/src/`.
- **Problem:** a switch has no single declaration, so everything about it is written once per reader.
  - **The layer merge** (a task's own value, then the brief's kept value, then repo, space, Everywhere, then the
    default) is spread over about 16 functions in Python and 11 in TypeScript.
  - **A new switch costs 12 to 17 source files.** Ban risk took 17 (27 with tests and docs), Build to last 12,
    Ban risk: Off about 12 more. The same eleven files change every time.
  - **46 TypeScript files name a `shepherdr_task/*.py` file in a comment** as the thing they must match. The match
    is kept by hand.
  - **`settings.json` has five writers:** the service from two files, the sync, the settings keeper, and the engine
    for Triage and analytics. The service has two setters (`Settings.set`, `setConfig`).
  - **A change reaches the Assistants** (`settings_pass`) **and no running task.**
  - **About 75 keys, about 20 with no row in the app,** and several that are two switches for one thing. The
    inventory and what goes are in [agentic.md](agentic.md#the-settings-lean).
  - **Only `--set` keys can be changed by talking,** and `shepherdr-task config` only reads.
  - **Removed since the first plan:** the claim that `landing.not_green_of` accepts loose spellings. It is strict
    now (`landing.py:97`); loose spellings are taken only at `--set` (`settings.py:621-623`).
  - **Real failures:** the editor and the sheet disagreed (`ca66dc18`, #693, #640); a task's own `review=on` lost
    its brief's round cap (#527); settings flipped between defaults and the person's own several times (#711,
    Feedback b0927c19df, 75d872badf); an Assistant had no way to propose a switch on a card (Feedback 58ae1efa8c).
- **Solution:** one module in two halves. The design is [agentic.md](agentic.md), Part 2; this is its place in the
  rebuild.
  - **The read side: one declaration per switch.** One data file holds each key's values, default, words, layers,
    who may change it, whether the tool enforces it or it is advice (#588), and its group on the page.
    `effective(s, subject, key) -> (value, source, kept_from)` is the only merge. `config --json` publishes the
    table; the service and the app render it. The seam is the data file: the engine and the app are its two
    adapters, so it is a real one.
  - **The write side: one writer.** `change`, `answer`, `undo` and `changes` over one change record. Every setting
    can be changed by talking to the Assistant, the Assistant can propose one, and a proposal is one card: Approve,
    Deny, or Don't ask again, each undone later from the same place. How the card and its undo travel is
    communication.md's: a change is one `setting` message, a proposal one `proposal` message. The record of the
    change is this module's ([what communication.md settled](#what-communicationmd-settled)).
  - **Leaner:** about 15 keys go, three pairs fold into one switch each, the landing switches show as one group,
    and two settings and one record are added. The person settled it on 2026-12-01
    ([decision 4](#decisions-for-the-person)): retire about 15.
  - **Nothing hidden** (the same decision; the person's words: "keep in mind shep is no blackbox/magic"):
    - every setting shows its effective value with its source, from `effective`'s `source`, on the page and in
      `setting get`. A value set on the task itself says so, beside what Settings says elsewhere;
    - no mode hides a setting: while Merge is Wait for my Accept, the rows it makes moot fold under it but still
      show their effective value, source and any Don't ask again with Undo, marked "not used while Merge waits for
      you";
    - a "Don't ask again" shows beside its setting, with Undo, which lifts it there
      ([decision 5](#decisions-for-the-person));
    - a change made while tasks run is enforced at once, and each running agent's row says whether it has the new
      value yet; what a start fixed (agent, model, effort) says it changes at the next start (communication.md's
      decision 5).
    - Proven in communication.md's build order rows 3 (the read side, on the page) and 13 (the write side,
      Wait for my Accept, and `setting get`, which ships there).
  - Deleted: the mirror files, the per-switch row components' own values and words, the second setter, the engine's
    own writes to `settings.json`, and `core/settings.js`'s older words for Merge.
- **Benefits:** a new switch is one declaration and, when it changes a decision, one line in the module that
  decides. "What applies here" can't disagree with what runs. Where a value came from (#602) and what switched an
  automatic action on (#606) are fields, not features.
- **Dependencies:** in-process for `effective`. `settings.json` is a local file, tested on a scratch folder.
- **Slices:**
  1. The declaration file, read by nothing, with a test that every key read anywhere is declared and every
     declared key is read.
  2. `effective` in the engine. Each module's rebuild swaps its own reads, so this slice is the ledger's, the
     gates' and Needs' first step too.
  3. `config --json`, and the app's rows from it. The mirrors go.
  4. One writer of `settings.json`, with the change record, and `setting get|list|history`.
  5. `change`, `answer`, the proposal card and Don't ask again, on Needs alone (after Needs steps 4 and 5); then
     `setting set|undo|do` for agents. It waits on nothing in lane C.
     - communication.md's slice 13 (settings travel) follows this slice, and is the only one that changes how a
       change and a proposal travel: through `deliver` and `settle`. It is the communication lane's.
     - Neither waits on the other in a loop: this slice needs no Delivery, and slice 13 needs this slice.
  6. The lean list, key by key, each removal with the test that nothing read it.
- **Upstream cost (history):** high: settings.py 43, service/settings.ts 26, next.ts 21, assistant_settings.py 14,
  and the call sites spread through upstream files. It was why this module came last.
- **Once unforked:** the declaration covers every key, not only ours. `settings.py` and `service/settings.ts` no
  longer keep upstream's shape, and "upstream's sections one at a time" (agentic.md's old step 5) is just the rest
  of the work.
- **Strength:** Strong, up from Worth exploring. Its lateness was upstream cost and nothing else.
- **Order:** first in the engine lane for the read side: Needs' rule, the ledger's `allowed` and both gates read
  it. The write side follows Delivery (communication.md's slices 4 to 9).

### 8. One status rule

- **Files:** `agents.py:189` `task_status`, `core/tasks.js:165` `place`, `service/model.ts:391`, and the four
  places that force "need" after `place` (`service/compat.ts:632`, `service/prompts.ts:105-112`,
  `service/next.ts:649-651` and `:674`).
- **Problem:** the status rule is written in Python and in JavaScript, and the forced writes are a third copy.
  - Only JavaScript has the `provider` need, `trust_ask`, `held_ask` and the quiet-time grace. Only Python has the
    person's own stop, the `error` state and a failed start.
  - Neither has a branch for the launch gate, a red main or On hold.
  - **Real failures:** in the end-to-end run a worker stopped on its own permissions and asked the person, while
    its card said Working for 15 minutes (d171be5298), and "Merging" stood for 78 seconds on a task that was held
    (1f2583b6ff). The web row says "Agent
    stopped" for a worker its shell holds before it starts (#715).
- **Solution:** status stops deciding anything.
  - "Is it the person's, and why" is `needsOf(task)`.
  - "Is the agent working, asking, resting or gone" is Agent state's.
  - What is left (queued, running, ready, done, archived) is the task's own stored state, which `place` only
    words. `shepherdr-task` and the app read the same three answers.
- **Benefits:** the CLI and the app can't disagree on a task's section, and a new hold needs no branch in either.
- **Upstream cost (history):** both files were upstream's and busy (core/tasks.js 28, agents.py 30, model.ts 36),
  which made this Speculative.
- **Once unforked:** one of the two is deleted.
- **Strength:** Worth exploring, up from Speculative.
- **Order:** no task of its own. Its Needs you branches go in Needs steps 3 to 5, its working and resting branches
  with Agent state.

### 9. One "is it merged"

- **Files:** `github.py` (`pr_merged` `:785`, `landed` `:799`, `last_tip` `:815`, `already_merged` `:822`,
  `merged_here` `:1429`, `own_work` `:1438`, `merged_by` `:1477`), `tick.py:401` `squash_merged`, `after_merge.py`
  (`landed` `:164`, `merged_head` `:202`, `merged_before` `:396`), `landing.py` (`landed` `:1516`, `agent_merged`
  `:1536`, `merged_in` `:1543`), `stack.py:32` `merged_base`, `commands.py:3086` `in_base`.
- **Problem:** sixteen predicates for "is this task's work merged?", each with its own evidence.
  - **A real failure now: a reused branch name reads as merged.** `already_merged` and `squash_merged` check the
    tip, and `merged_before` checks ancestry. The push path and the pull-request path don't
    (`github.py:367`, `:433`): they call `pr_merged(task, repo)` and refuse with "already merged" on any merged
    pull request with the same branch name and base. The end-to-end run hit it (b5ed400be7; #401).
- **Solution:** `merged(t) -> merged(by, commit) | not | unknown`, inside the Merge gate. It is bound to the task's
  own pull request number and its tip, never to a branch name alone. The sixteen become its callers.
- **Upstream cost (history):** github.py 36; the rest fork-only.
- **Strength:** Worth exploring, up from Speculative.
- **Order:** slice 4 of the Merge gate.

### 10. Two ports: herdr-core and GitHub

- **Files:** every engine module that runs `hc` or `gh`. `test/test_shepherdr_task.py` (26,929 lines, 1,344 tests,
  1,024 `patch(` calls), `test/test_landing.py` (70), `test/test_review_records.py` (71), and `test/harness.py`'s
  `Throwaway`.
- **Problem:** the engine's tests reach past the interface. Each fakes `hc` and `gh` by patching the functions of
  the module under test, so a test breaks when the inside is rewritten and the behaviour is the same. AGENTS.md
  names that as a test in the wrong place. The rebuild rewrites every inside: these tests can't guard it.
- **Solution:** two ports, each a small typed module, passed in:
  - **herdr-core:** terminals and their status, labels, events, documents, send, machines.
  - **GitHub:** a pull request's view, its checks, merge, the base's state.
  - Each has the real adapter and an in-memory one. `Throwaway` is the real one's test harness. Two adapters make
    each a real seam, not a hypothetical one.
  - A rebuilt module takes its ports as arguments, and its tests are tables over the in-memory adapter.
- **Benefits:** each module's tests survive its own rewrite, and one fake is kept right instead of a thousand
  patches.
- **Dependencies:** GitHub is a true external (a mock adapter). herdr-core is local and substitutable: a throwaway
  core is the real thing.
- **A must-keep from before the rebuild** (dmalis/shepherdr#820): herdr-core cuts an exec's output at 8 MiB and
  says `truncated`, at once; the in-memory adapter does the same. A busy repo's task list over that size still shows
  every task, a list that can't be read whole is named on the warnings line with why, and reading it ties up no
  exec slots: `service/list-reads.test.ts` (core/tasklists.js `readTaskLists`) keeps passing.
- **Strength:** Worth exploring.
- **Order:** not a task of its own. The first engine slice defines the two port files, in the "split first" step,
  so no later task has to change them at the same time as another.

### 11. The ask and the journal

- **Files:** `ask_closed.py` (525 lines), `answer_first.py` (353), `person_ask.py` (342), `asks.py` (316),
  `ask_wait.py` (235), `answered.py`, `asking.py`, `assistant_wait.py`, `hand_up.py`, `waits.py`, `wait_words.py`;
  `service/{asks,asks-there,typed-ask,plain-ask,person-asks}.ts`; `store.py` (938).
- **Problem:**
  - **One ask's life runs through eleven Python files** (about 2,700 lines) **and five in the service.** "Ask"
    means four things: a card from an agent's hook, a typed ask, the Assistant's ask to the person, and a message
    to an Assistant.
  - **A task has no record of what happened to it in order.** Its fields are written from many files:
    `auto_merge`, `attention` and `attention_at` from 8 each, `review_out` and `merge_queued` from 6. Two fixes on
    2026-12-01 were for a reader that met a half-written record (#755, #758).
- **Solution:** [communication.md](communication.md)'s: kinds of message, conversations closed once by `settle`,
  and `messagesOf` as the one read. They are named here so the walkthrough sees them beside the rest: an ask
  with one life, and events with an order, are what Needs step 3 and the settings' write side stand on.
- **Strength:** Worth exploring.
- **Order:** that spec's.

### 12. The hand-in

- **Files:** `commands.py` (`cmd_ready`, `cmd_reviewed`, `cmd_review_more`), `review_records.py` (1,427 lines, 47
  functions), `review_slots.py` (963, 58), `review_log.py`, `review_decide.py`, `review_since.py` (174),
  `review_without.py`, `review_proof.py` (108), `review_rebase.py` (69), `reviewers.py`, `reviewer_start.py`.
- **Problem:** `ready` is one command that pushes, opens the pull request, checks the proof and the vision
  answers, decides the review, decides the landing and may merge. `reviewed` starts reviewers, waits, reads their
  verdicts and records them. Each knows every module's insides. #796 alone changed `review_records.py` by 206 lines
  and `review_slots.py` by 221. `review_rebase.py`, `review_since.py` and `review_proof.py` fail the deletion test:
  each is a fragment of one round with one caller.
- **Solution:** no new module. Once the ledger, the Merge gate and Delivery exist, a hand-in is a short list of
  calls: the ledger (may this commit hand in), the gate (`decide`, `land`), the message. What is left of
  `cmd_ready` after "split first" should read as that list.
- **Strength:** Worth exploring.
- **Order:** it falls out of the Review ledger and the Merge gate. Named so that neither rebuild leaves it behind
  in `commands.py`.

## Top recommendation and order

**The one order to build in is [rebuild.md](rebuild.md):** eighteen layers for milestone "4 · Core rebuild". This
section keeps the three lanes, which files each owns and why its steps come in their order inside it; so does each
candidate's "Order" line. Where they and rebuild.md say different things about when, rebuild.md wins, and its table
"Where each module's steps land" names the layer of every step. Where this file names a row of communication.md's
build order, rebuild.md's "Why this order" gives its layer.

**Three lanes, by the files each owns; when each step starts is rebuild.md's.** Each lane's first step is
read-only: Needs step 1 (rebuild.md's layer 3a) and the settings declaration (layer 3c, after the split). Neither
changes anything anyone sees. Each can be checked against today's answers before any reader or caller
moves. And everything else reads one of them.

| Lane | Its modules and steps | Its files | What its steps depend on |
|---|---|---|---|
| **A. What the person sees** | Needs step 1 (the rule, the record, `needsOf` as an adapter) and step 2 (readers) | `web/shared/needs.ts` and the readers, all TypeScript | Readers need the rule first. The person's ask; the run's wrong cards are its readers |
| **B. The engine's decisions** | The split; the settings declaration and `effective`; the Review ledger; the Merge gate with `merged(t)` | `settings.py`, the review files, `landing.py`, `merge_guard.py` and the holds' files | The ledger reads the declaration (`allowed`); the gate reads the ledger (`covers_head`) |
| **C. The communication core** | communication.md's [slices](communication.md#build-order): the kinds file, Agent state from events, alerts as rows, Delivery (the outbox, the send gate, conversations and `settle`, the page, other machines), and the Start gate's holds | communication.md names them | The Start gate's holds need "did it start" and "is the machine busy" (Agent state); its first slice, the start intent, needs neither, only the split in lane B |
| **Where the lanes meet** | Needs step 3 (the sources raise and clear); Needs steps 4 and 5 with the status rule; the settings' write side and its card; communication.md's slice 13 (settings travel) | `needs.py`, one line in each source | Each needs its source's module rebuilt, and one way for a question to travel |

**Why the lanes' steps depend on each other** (when each is built is rebuild.md's; this keeps only the reasons,
which rebuild.md's order follows):

- **Needs read-only comes before its readers move.** #756 fixed two bypasses by adding two branches to
  `projectAttention`, which is the adapter step done by hand.
- **Agent state and the Review ledger share no files.** The run put a failure behind each (the reviewer's trust
  screen; the record and the card disagreeing).
- **The settings declaration comes before what reads settings:** Needs' rule, the ledger and both gates, each of
  which would otherwise keep its own read. It was last in the first plan only for its upstream cost.
- **The Merge gate depends on the ledger** (`covers_head`). It has the most repeated fixes of any module since the
  first plan, and it holds the person's own holds.
- **What waited on communication.md is settled there** ([what communication.md settled](#what-communicationmd-settled)):
  the order inside lane C, how a question travels, the Start gate's later holds, the settings' write side and
  the ledger's link to a reviewer's terminal.
  - Nothing in lane A, or in lane B before the Merge gate's last slice, waits on lane C.

**Every module comes with a guard test** in `test/test_repo.py`, like the one merge guard's (#411) and
`OneLaunchGate`: it fails on a second writer, a second rule or a reader that re-derives the answer.

**After each module, the end-to-end run is repeated** (#730's six setups), and its result is the module's proof.

## What communication.md settled

[communication.md](communication.md) landed on main while this recheck was being written, and was read against
this plan on 2026-12-01, and again after its second edit (#816) the same day. It designs lane C. What this plan
had left open for it:

| This plan left open | communication.md's answer |
|---|---|
| Whether Agent state or the events come first in lane C | Together: its slice 2 is "Agent state from events", one subscription per machine. Its slices 1 (the kinds file) and 3 (alerts as rows) are new files of ours |
| How a question travels (Needs step 3's waits, hand-ups and asks) | A message of a kind that wants something, closed once by `settle`, which raises and clears its need in the same write (its slice 7) |
| The Start gate's "did it start" and "is the machine busy" | Agent state's fifth state, `starting`, and its `watch` |
| The settings' write side: a change as an event, the card, the undo | A change is one `setting` message to every running agent it applies to. A proposal is one `proposal` message, shown as the card. An undo is a new change (its slice 13, after this plan's settings slices) |
| The ledger's link from a reviewer slot to its terminal | The ledger gives Delivery a result's id (round, slot and attempt). Agent state keeps the one list of a task's agents |

**Needs takes four additions from it** (its "Where this differs from deep-modules.md", as of #816):

- two sources, `message` and `stall` ([the record](#the-record));
- a need's id is its message's id, for the kinds that want something;
- a hand-up's one need names every task it covers, and `needsOf` gives it back for each;
- a fourth call, `may_settle(need, caller)`: `settle` asks it, to refuse a caller who may not answer that need
  now. Its first version read the need's owner from `needsOf`; #816 split who is shown a need from who may
  answer it, and the second is worked out from Who decides at that moment. It is Needs', since Needs holds the
  rule ([the module](#the-module)).

**The Merge gate takes one:** `carries(old pair, new pair)`, and an approval that lands only the exact head and
base it names ([5. Merge gate](#5-merge-gate)).

**Settings takes one, and answers one:**

- **Taken:** changes are ordered for an agent by one counter for the whole machine, its `seq`. That is the
  Settings record's `rev` ([agentic.md](agentic.md#with-communicationmd)).
- **Answered:** communication.md leaves to this recheck whether the person may tune its limits (how long before
  a quiet agent or a waiting message is shown). No: they are not settings. A limit only decides when something
  is shown, nobody asked to change one, and this plan makes the list shorter. They stay in its kinds file, and
  one that proves wrong on real work is changed there, for everyone.

**The person's two of 2026-12-01 are tested twice, on purpose** (Feedback d712b176f6, fa175e12ea). This plan's
tests are at Needs' interface ("Tests at the interface"): what `needsOf` gives. Its slice 10 has them through the
page: what the tap does.

**Its decisions are its own,** answered with this plan's in the walkthrough of 2026-12-01. One is this plan's too,
and is asked once: its decision 7 (when this fork stops taking upstream's releases) is [decision
1](#decisions-for-the-person) here, decided 2026-12-01: syncing stopped, at upstream's 3.2.31, before any
slice.

**Where the two differ: the record of a setting's change.** One thing can't have two records (AGENTS.md, "One module
per shared concern").

- **communication.md** keeps the change's journal as the `setting` message's row in the task store: written
  `applying`, then the file saved, then `applied`. Approve is `settle` plus that row in one write, and Don't ask
  again is "a setting of its own".
- **This plan** keeps it in the Settings module's own record beside the settings file
  ([agentic.md](agentic.md#solution-one-command-over-effective-settings)): the record line, then the file, under the
  file's lock, with one revision per write.
- **Settled here: the change's record is the Settings module's, and Delivery carries it.**
  - communication.md's own rule says so ("Ids that another module owns"): Delivery takes a setting change's id
    "from the change's own record", as it takes a review result's from the ledger and a landing decision's from
    the Merge gate.
  - The record must never disagree with the settings file, so the two are written together, under the file's own
    lock. The task store is another file under another lock.
  - The record and `setting history` land in lane B, before Delivery exists.
  - The `setting` message's row then holds who was told and each mark, never the value's history.
- **What communication.md's next edit takes in:**
  - its three-step order becomes "Settings' `change` writes its record and the file, then calls `deliver`";
  - its crash test (a stop after the file is saved) is answered by the record's own debt: a change line with no
    `told` line is handed to `deliver` again at the next read, under the same id;
  - its line that what Shepherdr enforces "follows the live value by construction (#527)" is turned round: #527
    kept the brief's round cap, and five keys are kept from the brief while a task runs. Since the walkthrough
    (communication.md's decision 5) that keeping is replaced: every key is live, and the agent is told;
  - its slice 13 says "after the Settings module": that is after this plan's settings slice 5, which needs no
    Delivery;
  - Approve becomes `settle` calling Settings' `answer`, applied once per proposal id;
  - Don't ask again is a standing answer in Settings' record, shown at the setting's row and lifted there, not a
    key.
  - [agentic.md](agentic.md#with-communicationmd) has the table.
- **Nothing the person sees differs between the two:** one card, three answers, each undone from Settings.

## The unfork point

The person's direction (2026-12-01): this fork becomes a standalone product. At some point we stop merging
upstream and read its changelog for ideas and fixes. Templates and core are ours, whole: never two pieces side by
side, part upstream's and part ours.

**Decided 2026-12-01 ([decision 1](#decisions-for-the-person)): stopped.** The last sync is upstream's 3.2.31,
which this fork already has; "Install each merge" keeps installing our own merges, and decision 2's schedule reads
upstream's release notes from now on. No row of communication.md's [build order](communication.md#build-order)
waits for it.

**Where it was recommended: at the start of the core rebuild.** One last sync, then no more merges, before the
first slice that changes a file upstream also changes. The person chose it at once, before any slice, so every
slice is ours whole. What follows is why.

**Why there, and not later (the case the person accepted):**

- **The first plan's shapes are the two-pieces state.** It kept upstream's code recognisable so the next merge
  stayed cheap: "`at_work` and `merge_held` are upstream's, so they keep their names and call the new one",
  "upstream's `rounds_used` and `carried_over` stay as internals it calls", "keep `core/send.js`'s `hc send`
  adapter as it is upstream", "keep each one's change to one hunk". Each is a wrapper around a piece that isn't
  ours. Rebuilding that way and unforking later means rebuilding twice.
- **Upstream moves fast in exactly these files.** It landed 1,240 commits in the last 60 days and 326 in the last
  14, about 20 a day. In those 60 days: `service/main.ts` 87 commits, `service/compat.ts` 73,
  `templates/assistant.md` 59, `templates/worker.md` 41, `service/next.ts` 21. A sync during the rebuild would
  conflict with a slice nearly every time, and resolving it would be patching a module while it is rebuilt.
- **We are most of the way there already.** Main is 345 commits ahead of the release it stands on (v3.2.31), with
  about 107,000 lines added outside tests:

  | Area | Lines today | In files only we have | Our changes to upstream's files |
  |---|---|---|---|
  | The engine (`shepherdr_task/`) | 57,360 | 28,497 (100 of 145 files) | 35,575 added, 973 removed |
  | The service | 22,185 | 4,406 (35 of 108 files) | 17,881 added, 581 removed (with its tests) |
  | `web/shared` | 6,787 | 2,801 (30 of 41 files) | 5,295 added, 198 removed |
  | `core/` | 8,411 | 344 (9 of 47 files) | 2,284 added, 134 removed |
  | The templates | 258 | 0 | 36 added, 22 removed |

  The engine and `web/shared` are ours in the main. `core/` and the templates are still upstream's nearly whole:
  they are what "ours, whole" has yet to reach, and `communication.md` owns most of it.

**What it costs, said plainly:**

- **Upstream's fixes for new agent versions stop arriving.** When Claude Code or Codex changes a screen, a log
  format or a flag, upstream fixes `service/compat.ts` and `core/screens.js` within days. After the unfork point
  that is our work. The schedule the person chose in [decision 2](#decisions-for-the-person) reads each upstream
  release's changelog and files what is worth doing here, Claude Code and Codex compatibility fixes first. It is
  a note for `communication.md`, which owns those files.
- **Upstream's new features arrive as ideas, not code.** Each is shaped like any other ask.

**What changes at the unfork point, each in a pull request of its own, on the person's yes:**

- AGENTS.md's aim ("on top of every upstream release", "Every upstream release comes in", "Cheap to carry") and its
  sync rules, and VISION.md where it says the same.
- The sync machinery: `tools/sync/`, the upstream-sync skill, the "Upstream sync" schedule, and the install tags'
  name (`ours-<upstream version>-<n>`), with the product's own version (#810).
- `agents.feedback_repo`, whose default is still upstream's repo (`settings.py:46`), and Triage's `UPSTREAM`
  (`triage.py:37`).
- The person's own open issues upstream are still followed (the upstream-issue skill). That rule stays.

**Other places it could go, and why not:**

- **After the rebuild.** Every slice pays the merge cost, each module is built in the wrapper shape and then
  reshaped, and the syncs keep landing changes in frozen modules.
- **Module by module** (a module leaves upstream when its rebuild starts). It is the two-pieces state by design,
  for as long as the rebuild takes, and a sync still has to merge the modules that haven't left.

**"Upstream cost" in this file is history from here on.** Each candidate keeps its numbers, with "Once unforked":
what it may now do that the cost had ruled out. The counts in those lines are upstream's commits per file as the
first plan measured them, over a longer window than the 60 days above.

## Where a slice can't stay in one module's files

The rule: each module's slices touch only that module's files, so two rebuild tasks never change the same code.
It holds for the modules' own files. It can't hold for these, which every module passes through:

| File | Why every module meets there |
|---|---|
| `commands.py` (3,286 lines, 25 commands) | `cmd_ready`, `cmd_reviewed`, `cmd_merge`, `cmd_accept`, `cmd_alert`, `cmd_start` and `cmd_config` each belong to a different module |
| `tick.py` (1,220 lines) | One loop runs the queue, the merges, the waits and the reviewer watch in turn |
| `service/next.ts`, `service/main.ts`, `service/model.ts`, `service/compat.ts` | The snapshot is built in one place: settings, status, needs and review words together |
| `web/shared/types.ts`, `web/shared/applies.ts` | One type for the snapshot; one file for "What applies here" |
| `web/plugins/tasks/client.tsx` | The task card shows every module's answer |
| `web/demo/data.ts` | Every new state needs a demo row |
| `test/test_shepherdr_task.py` (26,929 lines), `test/test_repo.py`, `test/test_flow.py` | Every module's tests and guards |
| The two port files (candidate 10) | Every engine module calls `hc` or `gh` |

**The remedy is a "split first" slice,** once, right after the unfork point and before lane B's first module:

- **Pure moves, no behaviour change.** Each command moves to the file of the module that owns it, and
  `commands.py` keeps a table of names. The tick becomes a list of passes, each a function in its module's file.
  The snapshot's builder calls one function per module. Each module's tests move to a file of their own.
- **Its proof is that nothing changed:** the same tests pass, moved, and the end-to-end run gives the same
  results.
- **It could not be done before the unfork point.** Moving 25 commands out of a file upstream changes is the most
  expensive patch to carry. After it, the move is cheap and it is what makes the lanes real.

**Where it still can't hold after the split, and what happens then:**

- **A reader swap.** When a module's answer replaces a copy in another module's file (the gate calls
  `covers_head`; a source calls `raise_need`), that one line is changed by the module that owns the answer, one
  caller per pull request, after the other module's task has landed or before it starts. The slices above are
  ordered so.
- **The task card and the snapshot type.** Tasks that touch `client.tsx` or `types.ts` run one at a time. The
  Assistant queues them (`--after`).
- **`test/test_repo.py`.** Each module adds its guard as a class of its own, at the end of its last slice.
- **Lane A against lane B before the split.** Needs steps 1 and 2 are TypeScript and touch no engine file, so they
  don't wait for it.

## What herdr-core already offers

Read from `hc` 0.1.22's own schema and help (protocol generation 1); nothing was run against a live session. What
a module should use instead of working it out by hand:

| Module | Shepherdr works out today | herdr-core has | The module should |
|---|---|---|---|
| **Needs** | "The agent waits on its own prompt": screen reads in `service/screens.ts`, `service/compat.ts` and `core/screens.js`, then a forced status | A terminal's `status` with `blocked`, a `kind` (permission, question, auth), and `status_ms`. Nothing reads `kind` today | Take `blocked` and its kind as the first signal for source `prompt`, and keep the screen read for an agent that reports no status. First check that Claude Code and Codex fill `kind` |
| **Needs** | Alerts as one `shepherdr.alert` label per terminal, last writer wins (`commands.py:1672-1680`, `revive.py`, `tick.py`) | Documents: versioned JSON up to 1 MiB, refused on a stale version, one event per change (`doc.get`, `doc.set`) | Keep live needs that belong to a terminal or a machine in one document per subject. The version check is the compare-and-set labels lack. The task's own needs stay in the task's record |
| **Needs** | Changes found by a tick every few seconds (`scheduler.py`, `tick.py`, `news.py`) | `hc events`: a snapshot, then every change in order, a heartbeat every 15 s, and `missed` with a fresh snapshot after a gap. The service already uses it (`service/hub.ts:97`); the engine never does | Let the reconciler run on events, with the tick as the fallback after `missed`. The shared consumer is `communication.md`'s |
| **Review ledger** | Whether a reviewer started, works or froze: timers and screen reads (`reviewers.py:30-36`, 90 s and 5 min; `reviewer_start.py`) | Per terminal: `turn`, `status`, `first_message{sent, reason}`, and events for each. `hc wait` with a reason (`status`, `exit`, `output`, `timeout`, `not_started`) | Keep one link from a slot to its terminal and ask Agent state. The ledger keeps no timers. Re-test #444 (`hc wait` returning idle at turn 0) against this version first: its notes say a sent launch task counts as working until its turn moves |
| **Review ledger** | The slot's state copied into a label (`shepherdr.review`, `review_records.py:437-440`) and read back in three files | Labels are free-form, with no compare-and-set | Drop the label as a record. The ledger's row is the record; a label, if kept, is only how to find the terminal |
| **Review ledger** | The verdict, from the agent's own session log (`review_log.py`) | Nothing: herdr-core doesn't know what a verdict is | Keep it. This stays Shepherdr's |
| **Merge gate** | Everything | Nothing. Merging is GitHub's, the checks' and the policy's | Use nothing of it, beyond the port |
| **Start gate** | "Did the brief arrive, did it start": not asked at all | `first_message.sent` with a reason, and `wait`'s `not_started` | Ask Agent state, which reads these. The decision to start stays Shepherdr's |
| **Start gate** | Room on the machine, by its own probes (`machines.py`, about 45 `hc` calls; `service/machines.ts`) | `hc machine ls`: each machine's state (connecting, connected, needs login, unreachable), since when, and why | Read a machine's reach from there. Load, memory and disk stay Shepherdr's own probes |
| **Effective settings** | Its own file and layers | Only its own `config.toml`, and documents | Nothing for the layers. A document is one way to carry a settings change to another machine; `service/serve-from.ts` and `service/secrets-move.ts` already use one each, with a helper of their own. Whether the change record travels that way is `communication.md`'s |

**Not there, so not to wait for:** an alert or "needs attention" of herdr-core's own; compare-and-set on labels;
anything about pull requests.

**Follow-ups this found, outside this task:** one shared consumer of `hc events` for the engine. (The two copies of
the document helper are one now: `service/core-link.ts`'s `openCore`, which `serve-from.ts` and `secrets-move.ts` use.)

## Open issues and Feedback: the module each waits for

Nothing in the core is patched while it is rebuilt (#774). Each open problem waits for the module below. The
rebuild's task reads each again when it starts, and takes it as a must-fix or says why not. Assigned from titles,
labels and the rows' own details.

**The end-to-end run's findings** ([#813](https://github.com/dmalis/shepherdr/pull/813)):

| Finding | Waits for |
|---|---|
| The Assistant added a task and never started it, in 5 of 6 setups: the person had to ask (f073dac835) | Start gate (the start intent) |
| With Trust task folders off, a reviewer on Codex's trust screen reads as running, and the person is told nothing waits (6782222e63) | Agent state |
| The card doesn't say where to answer that screen (09c962e817) | Needs |
| A message was lost behind Claude Code's own dialog (9b5130b555) | Delivery |
| A reused branch name read as already merged (b5ed400be7, #401) | Merge gate (`merged(t)`) |
| A worker stopped on its own permissions and asked the person, while its card said Working (d171be5298) | Needs and Agent state (the status rule) |
| A Claude reviewer's sandbox refused every command (e3cd812d49) | Review ledger, for what the record says; Agent state, for the start |
| The reviewer's record (must fix) and its card ("no review") disagreed (f0d69426fe) | Review ledger |
| "Merging" showed for 78 seconds before the red-main hold (1f2583b6ff) | Merge gate and Needs |

**Open issues in "4 · Core rebuild":**

| Waits for | Issues |
|---|---|
| **Needs** | The no-reply wait that held a task for hours (#702); a space that went idle with fixable work and told nobody (#696); snooze (#674); overdue waits' overflow notice (#634); Triage's ban-risk holds visible, with a person-only Clear (#747); what is left of the Assistant's own question card (#756) and of a hand-up's one answer (#731), both with `communication.md` |
| **Review ledger** | An unreviewed hand-in says so (#673); every finding answered and counted (#504); a backup reviewer (#503); rounds with a focus, and Until clean (#502); focused reviewers (#793); a reviewer's findings without scraping its terminal (#698); the review wake's follow-ups (#741), with Agent state |
| **Merge gate** | The person's holds cleared only by the person (#750); the vision hold on GitHub itself (#658) and its wait on the card (#655); ready checking a merge's own edits (#625); area tests that missed another patch's break after a rebase (#382); a local hand-in's Feedback row and its issue (#771) |
| **Start gate** | A plan-limit stop is never lost (#754); why a queued task can't start, across machines (#745, #727); Brief review before start (#618), with a new setting; which role is blocked when an agent can't run (#605), with Agent state |
| **Effective settings** | Settings flipping to defaults (#711); presets (#603); where each value comes from (#602); a save that couldn't be confirmed (#599); enforced or advice (#588); every automatic action shows its switch (#606), with each gate's verdict |
| **The status rule** (inside Needs and Agent state) | "Agent stopped" for a worker held before it starts (#715) |
| **The communication core** (`communication.md`: Agent state, Delivery, events) | Messages never cut silently (#762); Codex's own hook trust screen (#736); a Claude question's history (#732); a guard prompt that stopped a push overnight (#717); a question to the Assistant unseen for an hour (#714); Codex 0.172's log item (#712); a duplicate follow-up task (#705); closure notices (#663); a card's answer exactly once (#657); queue notices (#644, #642); trust and sign-in prompts relayed (#600); delivered or not (#598); what was decided on the way (#594); asks between Assistants (#593); `hc wait` idle at turn 0 (#444); reviewers stopped on a trust screen (#285) |
| **None of them** | A project without git (#604): both gates assume git, so it follows them. A page that can't reach Shepherdr (#596): the app's shell. Each promise's failure state (#595): checked after each module, against its result type. A page that explains Shepherdr's insides (#815): the rebuild's last item, written from the rebuilt modules and these specs once every lane has landed |

**Feedback rows** (the Feedback page's ids):

| Waits for | Rows |
|---|---|
| **Needs** | d712b176f6 and fa175e12ea (the person's two of 2026-12-01, must-fix); 7481ece1bf (a wait in plain words never shows); 1eaf6d0372, 9d48b3a9c9 (held for the person, shown as Ready); ea7e9568ba, 0eceea0d48, 90e1209ddc (an Assistant's own wait shown as the person's); 0ba259c65d (a heading with a question mark read as an ask); 10cc9fce11 (answered, still "Waits for your reply"); f69cf535a4, c0db63aa9b, 70a2eb1229, ba8f231713 (questions queued behind a card); d2f2e993c7 (a restart clears paused tasks' waits); 3d7a196ea7 (alert outside an agent's terminal) |
| **Review ledger** | f103e3023c (an old wait's answer read as a new round); 332620aef9 (more rounds on a Ready task start nothing); 55827a4047, 6301d655a2 (the wake when a reviewer finishes); ca50445618 (a tests-only commit re-asks the review decision); 1d6d0967e6 (`reviewed` and a body file); 55156c029f (review results as recorded, leftovers); af32945ac3 (a brief against the review rules) |
| **Merge gate** | feecd36181, b3535275c9 (the person's yes that couldn't merge); 7f15f549fb, c88f9221af (a ban-risk landing asked again); 9f4d8116cb (no checks counts as passed); 48a74a6a95, e72be575f1, 7afd5e2b0a (a red main, leftovers); d9b74a3530 (merge points); 3b59f642a2 (the Ban risk switch's fixes not reviewed again); 8c7837d51a (a second pull request on one head) |
| **Start gate** | f073dac835 (the run's: a task added and never started); fa28acf5fd (four races after the launch check); 84c91b1f39 (started before the run it follows had merged); 2980437cff (asks that touch the same core start side by side); 5d4bfc70dd (Codex trusts task folders, leftovers); 59716b61f4 (idle for an hour behind a hung test run) |
| **Effective settings** | b0927c19df, 75d872badf (settings reset to defaults); 98fb34576b (a Base branch for a project without git); c5baf01346 (the permission mode is a setting, and hard to find); 032d45878b (Build to last, leftover); 58ae1efa8c (no card for an Assistant to propose a switch); 30f8cda57e (a Backup agent row nothing acts on); cd986bab0b (the app's yes can't be told from an agent with the service's token) |
| **The communication core** | d2f18a23ab, 9b5a2eead7, dab79b0ab5, 35ab48e91f, 8915de1c15, 04165f33bc, b02cd0b2a5, and the run's 6782222e63 and 9b5130b555 |

**Outside the core, so not held by the freeze:** the 64 open issues in "5 · Roadmap". Eleven of them touch a
module's edge and should be read when its rebuild is planned: #734, #729, #722, #572, #571, #570, #556, #517, #438,
#349 and #274.

## The AGENTS.md rule

**The rule is on main.** The first plan proposed it; AGENTS.md now has it under "Rules", as "One module per shared
concern", and its "Work moves by milestone" adds that a module being rebuilt is changed only by its rebuild task.
Two guard tests hold it so far: the one merge guard's (`test/test_repo.py:338`) and `OneLaunchGate` (`:838`).

**What the recheck asks of it, each for a pull request of its own, on the person's yes** (this task edits no
AGENTS.md):

- **It names this file for the modules "and the order they are built in".** The order is now [rebuild.md](rebuild.md),
  which keeps [the three lanes](#top-recommendation-and-order). The rule's words still fit.
- **At [the unfork point](#the-unfork-point), AGENTS.md's aim changes,** and with it "Cheap to carry": a patch "built
  the way upstream builds things" with "a test for every upstream behaviour it relies on" is the wrapper shape the
  rebuild leaves behind. The rule above stays as it is. It is what replaces upstream cost as the reason to keep a
  change small.
- **The guard tests grow with each module.** The merge guard's is a text match on two calls today
  ([5. Merge gate](#5-merge-gate), slice 6).

## Codex's view

Codex is the second view. Its read-only map of every person-facing source on main at `082d783c` came in before this
spec was written. Its review round follows the spec.

**This section is the first plan's record, kept as it was.** Its file:line references are `082d783c`'s, and its
"what changed in this plan" column describes the first plan. Where the recheck moved something, the section above
it says so: the six blockers still hold, and blockers 1 and 6 are now `communication.md`'s to carry. Whether
Codex's order still holds is answered in [Top recommendation and order](#top-recommendation-and-order): it does,
with two changes.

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
| 5 | The review ledger read "the brief's round cap", which #617 retired, and an aggregate count that loses who added each round | `brief_rounds.py:36-41`, `overrides.py:534-562`, `overrides.allowance` | `allowed` is the authorized budget with its sources: the live setting, the task's own value (which wins), and per-decision grants; a legacy brief value is no longer read (decision 5 replaced #527's keep-from-brief rule). The capped decision stays one hand-up with a recommendation |
| 6 | `deliver` returned an id, so a retry after a lost answer couldn't name the first try | `service/send-once.ts:35-52` (`cid`) | `deliver` takes the caller's stable id and writes a pending record first. `state(id)` asks about it without sending again |

**The two follow-ups:**

- **The cutover inventory and upstream cost.** Accepted:
  - `web/plugins/tasks/client.tsx` (52) and `service/main.ts` (87) are now in Needs' files, cost and step 2.
  - The `needs-you` schedule trigger (`automations.py:847-849`) keeps its moments.
  - References are pinned to `082d783c`, with landing.py's moved On hold line refreshed.
- **A `Part of #n` line.** Rejected for this branch. No issue exists for this plan, and the brief didn't ask the
  task to file one. The issue for each slice is filed when that slice starts (AGENTS.md, "Every piece of work is
  recorded on GitHub"). #617 stays named where its rules apply.

**What Codex didn't challenge:** the ranking, the two levels, the three stores, the Top recommendation and the
AGENTS.md rule.

## Nothing that risks a ban

- **This change is a Markdown plan, and touches no code.** The recheck read herdr-core's own help and schema and
  ran nothing against a live session.
- **The modules it proposes would not touch an agent's interface:**
  - Needs reads screens the service already reads, and never answers a prompt.
  - Delivery keeps `hc send` and the documented `hc` commands as its only transport. It makes "never type into an
    agent mid-turn on Shepherdr's own" one rule in one place, instead of six paths. Its send gate re-reads the screen
    right before every send, on every path, and holds the message while the agent's own menu or prompt is open,
    because `hc send`'s Enter would answer it (Codex's blocker 1, above).
  - Agent state reads `hc` statuses and the screen, read-only, as today. It never presses a key, and it never
    permits a send on its own.
  - None reads an agent's sign-in, tokens or usage, or edits its settings.
- **Every slice built from this plan repeats this check before ready** (AGENTS.md "Nothing that risks a ban").
