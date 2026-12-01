# Agentic Shepherdr: Assistants that work together, every setting by talking

**What this is:** a plan, not a build. It is the second part of the architecture plan (#773), after
[deep-modules.md](deep-modules.md). It designs two more deep modules: one for a project's Assistant asking another
project's Assistant for work, and one for an agent reading and changing any of Shepherdr's own settings. Agents and
Codex build it slice by slice. Each slice is its own pull request, "Part of" its issue. This file changes no code.

**File:line references are to main at `a87b8052`.** Lines move. A slice re-reads its files first, and names the
function, not only the line. `T/` is `mods/tasks/bin/shepherdr_task/`.

**The person's words, the reason for it:**

> What about cross-Assistant communication? Also try to make all of Shepherdr agentic: anything can be set by agents.
> This is a larger plan.

**It builds on these and never re-argues them:**

- [deep-modules.md](deep-modules.md): the vocabulary, the fields, and the modules this plan rides on. Above all
  **Needs** (candidate 1), **Delivery** (candidate 4) and **Effective settings** (candidate 7).
- [settings-are-law.md](settings-are-law.md) (#617): an agent's change to a task's guarded switch is a request the
  person confirms.
- [typed-asks.md](typed-asks.md): a worker's question to its Assistant is a command with an id, never prose.
- VISION.md: "Projects work together", "Switches", "Settings are king", and promises 2, 4, 5 and 8.

## The person's decision: the guard

**Which changes may an agent make by talking, and which need you?** Every change is listed and can be turned back
either way. This only decides what has to happen before a change applies. Today an agent can change almost no
setting, and a task's Review, Review rounds, Merge, Who decides and When review isn't fully green change only by your
own tap or shell (#617).

1. **Recommended: three tiers, and stricter is easier than looser.**
   - **The agent on its own:** what only moves or names things, and never changes how work is checked. A task's title,
     start time, space and order; pausing or resuming a schedule; a space's name, order, section, pin and icon.
   - **Your own words in chat:** every other Shepherdr setting and action, among them agents and models, notes, base
     branch, plugins, alerts, Triage's level, Ask me after, Working together, schedule edits, new and archived
     spaces. A guarded switch made stricter is here too: more review rounds, Merge "When I mark it as done", Who
     decides "Me", a phrase added to Ask me first for.
   - **Only your own tap:** a guarded switch made looser (Review off, fewer rounds, a Merge that waits less, Who
     decides "Shepherdr", "Merge anyway", vision changes "Like any other change", a phrase taken off Ask me first
     for); an agent's Permissions and extra flags; anything Shepherdr's guard already refuses an agent (install,
     update, secrets, where the app is served from).
2. **Your word for every change (Codex's view):** an agent may read and propose anything, and changes nothing on its
   own, not even a title. Every change, an undo too, applies on your own command in chat or your yes to its exact
   proposal on a card. Looser and stricter are the same.
3. **Keep today's line:** today's guarded keys need your tap, and everything else needs your words. No
   stricter-or-looser split, so turning Review on also takes a tap.
4. **A tap for every setting:** an agent may only move and name things on its own, and every setting change becomes
   a card for your tap. The safest, and the most taps.
5. **No guard but the record:** an agent changes anything on its own, and every change is listed and can be turned
   back. The fastest, but it ends promise 8 for an agent's own work, so it is not recommended.

**Why the first:** it keeps promise 8 where it matters, the switches that check an agent's own work, and it stops
asking you to tap for what you just said in your own words. Stricter-is-easier is the rule banks and GitHub use: adding
a required review needs less than removing one. Option 2 is close behind: it is simpler to explain, and costs a yes
for every rename.

**Whichever you pick:**

- **"Your words" means words bound to one exact change.** The Assistant turns them into one proposal (the setting,
  where, the new value, and the version it read), shows it, and it applies once. Words that don't name a setting and
  value plainly become a card instead.
- **The tap is not yet proof of you** (#274): an agent holding the service token can post the same action. Until
  #274's passkey lands, both "your words" and "your tap" stop mistakes, not a determined agent, and the spec says so
  where it uses them.

**Contents**

1. [The words](#the-words)
2. [Part 1: Asks between projects](#part-1-asks-between-projects)
3. [Part 2: Every setting by talking](#part-2-every-setting-by-talking)
4. [The order, with the first plan](#the-order-with-the-first-plan)
5. [Codex's view](#codexs-view)
6. [Nothing that risks a ban](#nothing-that-risks-a-ban)

## The words

This plan uses deep-modules.md's words ([The words](deep-modules.md#the-words)): module, interface, depth, seam,
adapter, leverage, locality and the deletion test. Each part has the same fields as a candidate there: Files,
Problem, Solution, Benefits, Upstream cost, Strength and Order. Upstream cost is upstream commits in 60 days to the
files a slice would touch, over both the current path and its name before the 3.2.27 rename. A new fork-only file
costs 0.

Two words of its own:

- **Project ask** (in the code, an **ask**; to the person, a **request from another project**): one project's
  Assistant asking another project's Assistant for work its project needs. It is never a worker's typed ask
  (`shepherdr-task ask`), which stays within one project.
- **Tier:** what must happen before an agent's settings change applies: nothing, the person's own words, or their own
  tap.

## Part 1: Asks between projects

### What is there today

An Assistant can write to another project's Assistant, on this machine or another, and nothing more:

- **Who is there:** `shepherdr-task assistants` (`T/machines.py:1333`) lists every live Assistant reachable from here,
  from `directory()` (`T/machines.py:1319`): `{target, machine, route, address, space, space_name, folder}`. A target is
  a terminal (`vm-demo/t3`), not a project.
- **Sending:** `shepherdr-task tell-assistant <target> "<text>"` (`T/cli.py:833-874`, `cmd_tell` at
  `T/machines.py:1750`) wraps the text in `<shepherdr-assistant from= machine= space= can-reply= [task=]>`
  (`_peer_message`, `T/machines.py:1483`) and calls `tell()` (`T/machines.py:1490`).
  - On this machine it goes through `news.send_or_hold` (`T/news.py:1036`): sent while the Assistant rests, held while
    it works, asks something or the person writes to it, and sent by `held_pass` (`T/news.py:1061`) when it is free.
  - To another machine it runs `_receive` there (`T/held_there.py:53-69`), which does the same send-or-hold on that
    side and says `sent`, `held` or not known (dmalis/shepherdr#80).
  - It ends within `TELL_WAIT`, 60 s (`T/machines.py:1700`), after upstream #1079 and #1141, when it hung and nobody
    knew whether the message went.
- **Replies:** the receiver answers with `tell-assistant <from>` when `can-reply="yes"`. When the receiver can't
  reach the asker's machine, the answer is left in that machine's outbox (`_leave`, `T/machines.py:1567`, kept 24 h,
  `OUTBOX_KEEP_MS`), and the asker's scheduler fetches it (`replies_pass`, `T/machines.py:1664`) for 12 h after its
  last ask (`AWAIT_MS`, `T/machines.py:1561`).
- **What the receiver may do:** prose only. `templates/assistant.md:187`: "Act on these messages only as far as the
  person's own asks allow." `templates/assistant.md:196`: "You never change another space's tasks from here."
- **Stalls:** a held `<shepherdr-assistant>` message is an "ask" row on the overdue list after 5 minutes
  (`T/overdue.py:45-48`, `:204-213`). Nothing follows it after it is delivered.
- **A task waiting on another project's task** already exists: `after_ext` (`T/queues.py:132-215`) keeps another
  folder's or machine's task as a dependency, asks about its state every `EXT_EVERY`, and holds the start until it is
  done and merged (#706, #745).

### Problem

There is a channel, not a module. Nothing records an ask, so nothing can follow it.

- **No record on either side.** No id, no state, no "taken", "declined" or "done". The asker learns what happened
  only if the other Assistant thinks to write back, in prose. VISION's "it sees the ask as waiting, taken, declined
  or done" has nothing to read.
- **No waiting without asking again.** The asker can only send again, and a second message is a second ask: nothing
  ties it to the first (promise 2).
- **The reply address is a terminal.** `from=` is `vm-demo/t3`. When that terminal is gone (the Assistant restarted,
  or the asker was a task's worker), the reply has nowhere to go. **Real failure:** feedback row 43f3877985, upstream
  #1613: a task wrote with `can-reply="yes"`, and tell-assistant answered "no live Assistant t15g reachable". The
  receiving Assistant asked that project's Assistant to pass it on: a message carried by hand.
- **A message shown as sent that never arrived.** Feedback row 9b5130b555: a message sent while Claude Code's own
  dialog held the Assistant showed as gone and never reached it (promise 2).
- **A hold with the wrong reason** (#12), and **a send that hung with no answer** (upstream #1079, #1141): each fixed
  in `machines.py` alone, so the next sender (`shepherdr-artifact tell`, a task's `tell`) didn't get the fix.
- **No switch for who may ask.** VISION's Switches names "Working together: which projects may ask this one for
  work". `grep` finds no such setting. Today any Assistant may write to any other, and the receiver decides alone.
- **Pushback is prose.** The receiver may push back, and the two may go back and forth with no end. Nothing says when
  it is the developer's call, or which Assistant asks them, so both may ask, or neither.
- **No news when the other side moves.** Feedback row 57ffeac684, upstream #1612: no news when a Needs-you task goes
  back to Working. An asker following another project's task has the same gap.

### Solution: one module, `project_asks`

A fork-only Python module, `T/project_asks.py`, with its own store beside the task list, `project-asks.json`, under
the task list's lock. It owns the ask's record on both sides and the rules for moving it. Delivery carries its
messages and Needs carries its waits and its one question. It never types, never reads a screen and never shapes work.

**Its interface, in words:**

- **`ask(to, need, for_task=None, id=None) -> record`.** The asker's Assistant asks project `to` for `need`.
  - `to` is a project, not a terminal: a space on a machine (`vm-b:shop`), found through `directory()`.
  - The id is minted and written to the asker's record, as `asked` with delivery `pending`, before the first send.
    The command prints it first. A retry names it (`asks send --id <id>`, or `asks resend <id>`), and a retry with the
    same id never makes a second ask or a second task, on either side.
  - Asked again with the same project, need and task while the first is still open, it returns the open ask instead of
    a new one.
  - `for_task`: the asker's own task that needs it, if any.
- **`move(id, to_state, words, task=None) -> record`.** The receiving Assistant moves the ask, and only along the
  states below. `words` is its reason, its proposal or its result. `task` is the task it made for it.
- **`settle(id, how, words) -> record`.** Either side settles the ask, by agreeing to a proposal, withdrawing it, or
  recording the developer's answer to its one question.
- **`asks(side, state=None) -> [record]`.** Both sides read the same shape: what this project asked, or what it was
  asked.

**The record**, the same shape on both sides, each keeping its own copy:

```json
{"id": "<16 hex>", "gen": 2, "from": {"machine": "vm-a", "space": "app", "task": "APP-12"},
 "to": {"machine": "vm-b", "space": "shop"}, "need": "<the ask, at most 2000 characters>",
 "state": "taken", "task": "SHOP-40", "words": "<last reason, proposal or result>",
 "turns": 1, "delivery": "sent", "since": 1796116076000, "first": 1796115000000,
 "history": [{"state": "asked", "by": "app", "at": 0}, {"state": "taken", "by": "shop", "at": 0}]}
```

**The states, and who moves them:**

| State | Moved by | Means |
|---|---|---|
| `asked` | the asker | Sent through Delivery. Its `delivery` field is Delivery's state: sent, held, failed or unknown |
| `received` | the receiver's `_receive` | The receiving side wrote its record. The asker hears it as typed news |
| `taken` | the receiver | It became work there: `task` names the task. The asker's `for_task` comes after it (`after_ext`) |
| `proposed` | the receiver | Pushback: another way, in `words`. The asker agrees (back to `received`, with the new need), answers with its own proposal, or withdraws. Each round adds one to `turns` |
| `declined` | the receiver | Not this project's work, with why. It ends here |
| `asking-developer` | the asker | The two couldn't settle it: one question to the developer, from the asker (below) |
| `done` | the receiver | Its task merged, or the need was met without a task. `words` is the result. It ends here |
| `withdrawn` | the asker | No longer needed. The receiver's task, if any, is told, never stopped by the asker |

**How it rides on Delivery** (deep-modules.md candidate 4):

- Every move is one envelope through `deliver(id, to, envelope, when)`, with the ask's `id:gen` as Delivery's id, so a
  retry after a lost answer is never acted on twice (promise 2, #598).
- The envelope is typed news, never prose: `<shepherdr-ask id= gen= state= from= to=>words</shepherdr-ask>`, as
  `<shepherdr-answer>` is for a worker (typed-asks.md). The receiving Assistant learns the command from it.
- `when` is "at rest": Delivery's send gate decides when it may type, and re-reads the screen right before the send.
- **Two adapters make the seam real:** this machine through `send_or_hold`, another machine through `held_there`'s
  `_receive`. Messages go to the receiver's project, never to a terminal. That ends feedback 43f3877985's "no live
  Assistant t15g".
- **Delivery only says whether a message went.** It can't tell the asker that the ask was taken or done. So the two
  records settle against each other, not against Delivery:
  - Each side's moves are numbered (`gen`), and each side keeps the highest number it has heard from the other
    (`heard`).
  - The asker's scheduler asks the receiver's record directly, `shepherdr-task _asks --state <id>` over the same hops,
    while the ask is open and its `heard` is behind. The receiver does the same for the asker's moves (`agree`,
    `withdraw`). This replaces today's outbox for asks.
  - **Nothing is dropped until it is heard.** A move stays in its own side's record until the other side has heard it,
    with no 12- or 24-hour limit (today's `AWAIT_MS` and `OUTBOX_KEEP_MS`, `T/machines.py:1561-1563`). A closed ask is
    kept 30 days after both sides heard its end.
- The envelope through Delivery is then only the news that something moved. Losing it loses nothing: the next read of
  the other side's record brings the move.

**How it rides on Needs** (deep-modules.md candidate 1):

- **The asker's wait is a need, not a loop.** While an ask is open, the asker's project holds one `wait` need with
  source `project-ask`, owner the asker's Assistant (Level 1). Its `closes` fact is the ask reaching `done`,
  `declined` or `withdrawn`. The Assistant waits on that need, as a worker waits with `wait-for`, and is told by news
  when the state moves. It never polls the other Assistant in words.
- **When the asker's task comes after the receiver's task,** `taken` sets the task's `after_ext` to the receiver's
  task (`T/queues.py:168` `set_after`). The task then starts on its own when that one merges, as today.
- **The receiver's side** holds one need too while an ask is `received` or `proposed` and not answered: source
  `project-ask`, owner the receiving Assistant. It is the "ask" stall row on the overdue list today, now for the whole
  life of the ask, not only while held.

**Who may ask: the Working together switch.**

- A per-project switch, `tasks.takes_asks`, in Settings › Tasks with the other repo settings, and through Part 2's
  command:
  - **"Any of my projects"** (the default): any Assistant on the person's own linked machines.
  - **"These projects"**: a list of projects, by machine and space.
  - **"None"**: asks are declined on arrival, with the reason "this project takes no asks", on both sides.
- It is checked by the **receiving** side's `_receive`, so a sender on an older or changed copy can't get round it.
- An ask from a project the switch doesn't allow becomes a `declined` record, never a silent drop.
- **It comes first, before any ask can start work** (#593's first slice).
- **A receiver too old to check it gets no ask.** Today `held_there.deliver` falls back to a plain send when the
  receiver has no `_receive` (`T/held_there.py:58-59`). An ask never falls back. It stays `asked`, with "that
  machine's Shepherdr is too old to take asks: it waits for an update", on the asker's side.
- **A plain `tell-assistant` message is not an ask.** The receiving Assistant's instructions say that work for another
  project starts only from an ask record. "None" also refuses plain messages from other projects, saying so to the
  sender, so the switch can't be got round by writing prose.
- **The receiving project's switches hold.** An ask never carries settings. A task the receiver makes for it gets the
  receiving repo's Review, Merge, Proof and Who decides. An asker's request to change them is an agent's change, so
  #617 turns it into a request the person confirms.

**Pushback, and the one question to the developer.**

- The receiver may answer `proposed`, with another way. The asker agrees, answers with its own proposal, or
  withdraws.
- **After two turns without agreement** (`turns` reaches 2), the ask moves to `asking-developer`. Only the asker raises
  the question: one Level 2 need in the asker's project, source `project-ask`, with both positions, each Assistant's
  recommendation and what each choice changes (promise 5). Its id is the ask's id, so it can never be raised twice.
- The receiver's record shows "Waiting on the developer, asked by app". The receiver asks nothing of its own about
  the same ask.
- The developer's answer is recorded with `settle(id, "developer", words)` and goes to both sides. If the answer is
  the receiver's call, a product call inside its own project, the receiver's own Who decides still applies.
- **Two turns is a choice made for the developer.** It is listed under "Decided without you", and could become a
  switch later if the person asks.

**Failures, on both sides** (promises 1 and 2):

Each side shows only what it can know. A side with no record yet shows nothing, and the other side says so.

| What went wrong | The asker sees | The receiver sees |
|---|---|---|
| The send failed, or its outcome is unknown | The ask as "not delivered" or "not yet confirmed", on its overdue list | Nothing: no record arrived. The asker's row says "shop hasn't got it" |
| Held there (the Assistant busy) | "held there: <why>" (`HELD_WHY`) | Its record, and the held row it has today |
| Too old to take asks | "waits for shop's machine to be updated" | Nothing: it has no record |
| The switch says no | `declined`: "this project takes no asks" | A `declined` row in its asks, never hidden |
| No answer within the limit (`ask_after`, 5 min by default) | A stall row: "no answer from shop since …" | A stall row: "a request from app, unanswered since …" |
| Its task stalled | "taken, SHOP-40 stopped since …", read through `after_ext` and the receiver's overdue reason | Its own stall row for SHOP-40 |
| The other side can't be reached | "can't reach shop since …": the last state it heard, marked stale | The same, for a move the asker hasn't heard yet: "app hasn't heard this since …" |

**What moves behind it, and what is deleted:**

- `tell-assistant` stays, for talk that is not an ask. Its reply address becomes the sender's project, not its
  terminal, so a reply reaches whatever Assistant runs there now.
- The template's prose on acting "only as far as the person's own asks allow" becomes the record's rules plus one
  line per command in `templates/assistant.md`.
- The asker's hand-written follow-ups, and the overdue list's special case for a held `<shepherdr-assistant>`
  (`T/overdue.py:204-213`), become one need per open ask.

**The commands** (the Assistant's only way in, all in `shepherdr-task`):

- `asks` lists both sides. `--json` for agents, with `--from-me` and `--to-me`.
- `asks send <project> "<need>" [--for <task>]` raises an ask.
- `asks take <id> [--task <ref>]`, `asks propose <id> "<other way>"`, `asks decline <id> "<why>"` and
  `asks done <id> "<result>"` are the receiver's moves.
- `asks agree <id>` and `asks withdraw <id>` are the asker's moves.
- `asks answer <id> "<the developer's answer>"` records the developer's answer to the one question.

**Tests at the interface:** one state machine, tested through `ask`, `move`, `settle` and `asks` alone:

- A retry with the same id makes no second record and no second task.
- A move the state table doesn't allow is refused.
- The switch's "None" declines on arrival, and refuses a plain message too.
- A receiver without `_receive` gets nothing, and the ask stays waiting.
- Two turns raise exactly one Level 2 need, on the asker's side.
- A lost answer leaves the state "unknown", never "not delivered".
- A lost `done` envelope is still heard: the next read of the receiver's record brings it, after any number of hours.

The two transports are faked at Delivery's seam. One `test/harness.py` `Throwaway` run with two throwaway cores
proves the cross-machine path.

### Files

- New, fork-only: `T/project_asks.py`, its store `project-asks.json`, `test/test_project_asks.py`.
- Changed: `T/cli.py` (the `asks` commands), `T/machines.py` (the reply address; `_receive` checks the switch),
  `T/held_there.py` (`_receive` writes the record; an ask never falls back to a plain send), `T/overdue.py` (the
  row reads the need), `T/queues.py` (`taken` sets `after_ext`),
  `templates/assistant.md` (one line per command), `docs/settings.md` (the switch row).
- Through Part 2's schema: the `tasks.takes_asks` row, so the app's Settings page renders it without its own code.

### Benefits

- **Locality:** "an ask is followed to done" lives in one file. The asker's wait, the receiver's stall and the
  developer's one question come from the same record.
- **Leverage:** Delivery's dedupe, send gate and remote adapters come for free. The after_ext machinery already starts
  a task when the other project's work merges.
- **The deletion test:** delete `project_asks` and every Assistant writes its own follow-ups, retries and "who asks
  the developer" rule in prose. That is today, and those are today's failures.

### Upstream cost

machines.py 28, cli.py 54, templates/assistant.md 59, queues.py 7, held_there.py 0, overdue.py 0, project_asks.py 0
(new). Keep the change in upstream files to call sites, and put the record and its rules in the fork-only file.
`templates/assistant.md` gets its lines through `assistant_settings.rows`, as `asks.py` does (`T/asks.py:25-40`), so
upstream's template stays as it is.

### Strength

**Strong.** It is the vision's first line ("Projects work together"), it has real failures, and its core is
fork-only. It needs Delivery's `id` and `state(id)` to keep promise 2, so it comes after Delivery's first slices.

### Order

After Delivery's outbox and send gate (first plan's order 5). The switch comes first, as #593 says. Its own slices:

1. **The Working together switch,** checked on the receiving side: its schema row (Part 2 step 1, so the app shows
   it), the "None" refusal of plain messages from other projects, and the receiving Assistant's line that work starts
   only from an ask.
2. **The record, the states and the commands,** on one machine. Sends go through Delivery's send gate from the
   start.
3. The asker's and receiver's needs, through Needs.
4. **Another machine,** through `held_there`'s `_receive`, with no fallback send, and the two records settling
   against each other.
5. Pushback's two turns, and the one question to the developer.

### Nothing that risks a ban

- **The transport is herdr-core's documented `hc send`, through Delivery's send gate:** nothing is typed into an
  agent mid-turn, or while its own menu or prompt is open.
- **It reads no screen of its own,** and never answers a trust, permission or sign-in prompt.
- **It changes only Shepherdr's own files:** its store and the task list. It never touches an agent's config.
- **Only the documented `shepherdr-task` commands run, on the person's own machines,** through the hops
  `tell-assistant` already uses. No account is shared or pooled. An ask is never sent to another agent to get round a
  provider's refusal.

## Part 2: Every setting by talking

### What is there today

**Settings live in one file,** `~/.config/shepherdr/settings.json` on the serving machine: `everywhere`,
`repos[<folder>]` and `spaces[<id>]` (docs/settings.md, "Where they are kept"). It is written safely, with the five
files before it kept and a checksum, by `service/settings-safe.ts` and `T/settings_safe.py`. It has no record of who
changed what, or why.

**The app writes almost all of it.** POST `/api/action` calls `Settings.set` (`service/settings.ts:431-570`) or
`setConfig` (`service/next.ts:263-420`). Both save through `writeSettings` (`service/settings.ts:112`). The service
then notes the key only, with no value and no one, to personal analytics (`service/main.ts:901`).

**An agent can change almost none of it.**

- `shepherdr-task config` (`T/cli.py:682`, `cmd_config` at `T/commands.py:2169`) only reads. It prints each value and
  its source.
- Only two commands write the file:
  - `triage set` (`T/triage.py:140-166`), refused in any agent terminal (`T/triage.py:1361`);
  - `analytics on|off` (`T/analytics.py:464-485`), which no person-only check stops.
- One task's switches change with `add|edit --set` (`SET_KEYS`, `T/settings.py:525`, `set_task` at `:574`). The guarded
  ones become requests (`T/overrides.py:26`, `check_edit` at `:159`, `request` at `:245`, `confirm` at `:273`).

**What only the app can do today:**

| Area | Settings and actions with no command an agent can run |
|---|---|
| Tasks, for a repo or Everywhere | Every `tasks.*` row as a default (Review, Review rounds, Must fix, Merge, Proof, Who decides, When review isn't fully green, Ask me first for, Ask me after, vision and vision changes); base branch, branch names, notes, extra flags, `automations.enabled` |
| Agents | Which agent, model, effort and speed each role runs on (`role.*`, `agents.*`); Codex permissions; Reactions, Suggestions and Feedback; the feedback repo; Instructions templates |
| Machines | Start limits for memory, load and disk; low priority; worker memory; which machine is home; the old machine |
| Plugins | Each plugin on or off (`plugins_off`) |
| General | Shortcuts |
| Notifications | A space's alerts |
| Spaces | Name, section, order, pin, icon; a space's base branch. New, archive and remove are actions (below) |
| Schedules | All schedules on or off. Each schedule already has `auto add|edit|pause|resume|rm` |
| Triage | Its keys, refused from an agent terminal |

**And the app's buttons that are actions, not settings.** They can't be turned back by writing an old value:

| Button | Where | Undone by |
|---|---|---|
| Close, Reset an Assistant, Restart, Restart all | A chat's or a space's menu (`service/actions.ts:661-667`, `:710-716`) | Nothing: the conversation restarts. Reset starts a fresh one |
| Update an agent | A chat's menu (`service/actions.ts:656-660`) | Nothing: the CLI is updated on its machine |
| Commit a space's folder | A space's menu (`service/actions.ts:725-730`) | A new commit that reverts it, never a rewrite |
| Send now, or take back a queued message | The queued message (`service/actions.ts:717-724`) | Nothing: sent is sent |
| Yes or no to an agent's request on a task | Its card (`service/actions.ts:1007-1016`, #617) | A new request the other way |
| Archive or remove a space | A space's menu | Archive: restore. Remove: nothing |

**And what is the device's own,** kept in that browser's storage (`shepherdr.ui`, `web/src/appearance.tsx:85-113`):
theme, zoom, chat text size, chat width, the side panels, motion, haptics and sounds, keep the screen on, and the
device's alert level and topics. No agent can reach a device's browser storage, and this plan doesn't give it a way:
they stay the device's, changed on the device.

**Who is asking** is decided in three places: `in_agent_terminal()` (`T/feedback_page.py:25-31`), `kind(labels)`
(`T/overrides.py:81-90`, the person, the Assistant or an agent), and `refusal(argv)` (`T/overrides.py:98-125`), called
before parsing (`T/cli.py:214`). Each says it "stops mistakes, not a determined agent". The app's own actions run as
the person.

### Problem

- **Talking to the Assistant can't change a setting.** It can only tell the person where the row is. **Real
  failure:** feedback row 58ae1efa8c: no way for an Assistant to propose a repo's switches on a card the person
  confirms; "Change" only sends the person to Settings.
- **A yes in one place doesn't reach the other.** Feedback row feecd36181: the person's yes on the Assistant's
  question card can't merge a task held for their own Accept, and accept from the Assistant's terminal is refused.
  It takes two taps.
- **The layer merge is written six times** (deep-modules.md candidate 7): the CLI and the app disagree on a value.
  #693, #640 and #527 were such failures, and `landing.not_green_of` takes loose spellings that the app shows as
  unset.
- **What applies isn't always shown.** Feedback row 98fb34576b: What applies here hides a Base branch set for a plain
  folder.
- **Rows that promise what nothing does.** Feedback row 30f8cda57e: Settings' Backup agent row promises something
  nothing acts on. Upstream #1547: Settings › Machines has no start limits to change.
- **No record of who changed what.** A setting changed is noted by key only. Undo is copying a `.N` file back by hand,
  which also undoes every later change. Promise 4 ("any of them can be turned back through the Assistant") has
  nothing to turn back with.
- **Who may change it is checked per command.** `triage set`, `analytics`, `--set`, `urgent` and the override
  requests each have their own check, or none (`analytics off`).
- **The tap is not proof of the person** (#274): the app's yes can't be told apart from an agent that holds the
  service token. Feedback row cd986bab0b.

### Solution: one command over Effective settings

Part 2 builds deep-modules.md's candidate 7, **Effective settings**, and puts one agent-facing command and one record
in front of it. Three pieces, each one file in each language, both reading one schema.

**1. The schema: `lib/settings-schema.json`** (fork-only, read by Python and TypeScript):

- One row per setting: key, scopes (Everywhere, machine, repo, space, task), type and allowed values, aliases, the
  default, the words the app shows, and the **tier of each direction** (stricter and looser, for the guarded ones).
- One row per action, from the buttons table above: the command that does it, its tier, and how it is undone, if at
  all. An action is recorded like a change but has **no undo**: the record says what would compensate for it (a
  revert commit, a restore), and that is a new action with its own tier.
- The app's Settings rows render from it, so a row with no schema entry, or a schema entry that nothing acts on, fails
  a test (feedback 30f8cda57e).

**2. The module: `effective`** (`T/effective.py`, and its twin `service/effective.ts`):

- `effective(subject, key) -> (value, scope, source, kept_from)`, as candidate 7 says.
- `change(subject, key, value, by, how, words=None, rev=None) -> change | request`. It is **the only writer of the
  settings file**, through `settings_safe` in each language. `rev` is the revision the caller read: if the file moved
  since, the change is refused, never applied on top.
  - `subject`: Everywhere, a machine, a repo, a space or a task.
  - `by`: the person, an Assistant (`assistant:<space>`) or an agent (`agent:<task>`), from `kind(labels)`, never from
    an argument.
  - `how`: `app` (a tap), `shell` (the person's own terminal), `words` (an Assistant citing the person's message) or
    `self` (an agent on its own).
  - It looks up the tier for that key, value and direction. If `by` and `how` meet it, it writes. Otherwise it keeps a
    **request** for the person's tap, the same shape as a task's `override_asks` (#617), now for any subject.
- `changes(subject=None, key=None) -> [change]` and `undo(change_id, by, how) -> change` read and turn back the record.

**3. The record: `settings-changes.jsonl`**, beside the settings file, one line per change:

```json
{"id": "<16 hex>", "rev": 41, "at": 1796116076000, "subject": "repo:vm-b:/srv/shop", "key": "tasks.merge",
 "had": true, "old": "accept", "new": "checks", "by": "assistant:shop", "how": "words",
 "words": "let shop merge on its own once checks pass", "message": "<the person's message id>", "undo_of": null}
```

**The file and its record can't disagree.** Two languages write today, and `service/sync.ts:122-158` merges and writes
on its own. So:

- **The settings file carries one revision number,** `rev`, raised by every write. Each record line names the `rev`
  it made.
- **One write, in this order, under one lock** (`settings.json.lock`), in both languages: read the file and its `rev`;
  append the record line for `rev + 1`; write the file at `rev + 1` through `settings_safe`.
- **On read, the two are reconciled.** A record line above the file's `rev` is a write that never landed: marked
  failed, never shown as applied. A file `rev` with no line is a write from an older copy or a hand edit: the
  difference is recorded as "changed outside Shepherdr", so the history has no gap.
- **A sync is a change too.** `merge3`'s result is written through the same path, as one change per key it took from
  the other machine, `by: sync:<machine>`. Each line has its own id, so two machines' records never double one.

**Undo turns back one change, and only the last one to that key there.**

- It refuses if any later line touches the same subject and key, even one that set the same value back. It says who
  changed it after, and when, and never undoes their change.
- **`had` says whether the key was set in that scope.** An undo of a change that had none removes the key again, so
  the setting goes back to inheriting, never to a copied value.
- An undo is a change too, with its own tier: undoing a loosening is a tightening.
- Actions have no undo (the buttons table above).

The record is kept 90 days or 2000 lines, whichever is more. Those numbers are a choice made for the developer, listed
under "Decided without you".

**The command: `shepherdr-task setting`**, the agents' one way in. It replaces `config`, which stays as an alias:

- `setting get <key> [--for <repo|space|task|machine>] [--json]` prints the value, where it comes from (scope and
  source), what it would be without that source, the allowed values and its tier.
- `setting list [--for …] [--changed]` prints every setting that applies there, as What applies here shows it.
- `setting set <key> <value> --for … [--words-from <message id>]` changes a setting. It prints "Changed", or "Asked
  you: <card>", or the refusal with its reason.
- `setting history [--for …] [--key …]` lists the changes: who, how, the person's words, and when.
- `setting undo <change id>` turns one change back.
- `setting do <action> <subject>` runs an action from the buttons table, through the same tiers and the same record.
  It has no undo.

**The three tiers, where they are enforced.** The tiers' content is the person's decision (top of this spec). Their
mechanism is the same whichever option is chosen:

- **The agent on its own** (`how: self`): `change` writes and records. The Assistant says it in its next reply, and
  it is listed on the Start card or the hand-in when it is a task's (promise 4).
- **The person's own words** (`how: words`): the words are bound to **one exact change**, never to the person in
  general.
  - **What is new:** the service keeps the person's own sent messages, by the page's `cid`, for 24 hours
    (`service/send-once.ts:35-52` keeps the id, not the text).
  - The Assistant cites that message with `--words-from <id>`. `change` checks that it is the person's, sent in that
    space's chat, recent, and **not used before**: one message applies one change, once.
  - **The words must name it.** The Assistant writes the proposal it read them as: the setting, where, the new value,
    and the `rev` it read. `change` applies it only if the message names that setting and that value plainly (the
    schema's words and aliases for both). Anything less plain, a message that asks for several changes, or a `rev`
    that moved, becomes a card with that exact proposal for the person's yes.
  - A message the person typed straight into the Assistant's terminal has no such record, so the change becomes a
    card too. This is never refused silently: the Assistant is told why.
  - **Who is asking crosses machines.** `by` comes from `kind(labels)` on the machine the agent runs on. A `setting`
    run through `--on` or as a detached job (`--detach`) carries no proof of who started it, so the receiving side
    treats it as an agent's (`how: self`), and anything above tier 1 becomes a card.
- **Only the person's own tap** (`how: app` or `shell`): an agent's `set` becomes a request card, shown in Needs you
  as a Level 2 need with source `override` (deep-modules.md, Needs' rule). The card has Apply and Don't apply, and
  says who asked, in their words, and what it changes.
  - The person's tap through the app, their own shell, or the Assistant's question card when the person chose Apply
    there, all count as their tap. That ends feedback feecd36181's two taps.
  - **#274 still holds:** until a passkey proves the tap, a determined agent with the service token could post it.
    The card says nothing it can't prove.

**What moves behind it, and what is deleted:**

- `triage.write_key` (`T/triage.py:140`) and `analytics on|off`'s write (`T/analytics.py:473-480`) become `change`
  calls. Their own person-only checks become schema tiers, and `analytics off` gets one.
- `overrides.request` and `confirm` (`T/overrides.py:245`, `:273`) become `change`'s request for the subject "task",
  **only once the new card has been shown to keep #617's promise:** the same refusals from an agent's terminal, and the
  same card button (`service/actions.ts:1007-1016`). Until then #617's path stays as it is, and `change` calls it for
  a task's guarded keys. The `override_asks` field stays readable for old tasks.
- `Settings.set` and `setConfig`'s writes (`service/settings.ts:431-570`, `service/next.ts:263-420`) become one call
  to `effective.ts`'s `change`, with `by: person, how: app`. Their per-key checks become the schema's types and values.
- `service/main.ts:901`'s key-only note becomes a reader of the record, with no value sent to analytics.
- The six layer merges of candidate 7 become `effective()` calls (candidate 7's own slices).
- Feedback 58ae1efa8c's "Change" button becomes `setting set` from the Assistant, shown as a card.

**What stays out:**

- An agent's own config and settings files (`~/.claude`, `~/.claude.json`, `~/.codex`). The schema has no row for
  them, and `change` writes only the settings file.
- A device's own preferences (above): they are the device's, not the file's.
- Secrets: `shepherdr-secret` keeps its own vault and rules.
- Install, update and serve-from: `guard.py` keeps refusing them to agents, and they are tier 3 in the schema in case
  a later command offers them.

**Tests at the interface:**

- Every key in the file has a schema row, and every row has a reader.
- `effective()` gives the same answer in Python and TypeScript for a table of cases, run in both test suites.
- `change` writes only what its tier allows, for each `by` and `how`. A looser value from an agent is always a
  request.
- `undo` refuses after any later change to that key, even one back to the same value. Undoing a change that set a
  key where none was set removes it again.
- A request is applied only by the person's tap. One message's words apply one change, once, and only one they name.
- A write that dies between the record line and the file leaves a line marked failed. A hand edit shows up as
  "changed outside Shepherdr". A sync's merge is recorded per key.
- A `test/test_repo.py` guard fails on any other writer of the settings file.

### Files

- New, fork-only: `lib/settings-schema.json`, `T/effective.py`, `service/effective.ts`,
  `test/test_effective.py`, `service/effective.test.ts`.
- Changed: `T/cli.py` (the `setting` command), `T/commands.py` (`config` becomes the alias), `T/triage.py`,
  `T/analytics.py`, `T/overrides.py`, `T/settings.py` (`settings_for` reads through `effective`),
  `service/settings.ts`, `service/next.ts`, `service/main.ts` (one line), `service/send-once.ts` (keeps the person's
  words), `service/sync.ts` (the merge writes through `change`), the Settings page's rows (from the schema),
  `templates/assistant.md` (one line through
  `assistant_settings.rows`), `docs/settings.md`.

### Benefits

- **Leverage:** the Assistant can do anything the Settings window does, by talking, for every key the schema has. A
  new setting is one schema row, and it is settable by talking the day it lands.
- **Locality:** who may change what lives in one table. Who changed what lives in one record.
- **Promise 4 has its tool:** every change, by anyone, is listed with its words and can be turned back on its own.
- **Promise 8 gets one enforcement point:** the guarded switches are guarded in `change`, not in each command.
- **The deletion test:** delete `effective` and the layer merge, the per-key validation, the person-only checks and
  the request cards come back in each of their callers. That is today.

### Upstream cost

High. settings.py 43, commands.py 61, cli.py 54, service/settings.ts 26, service/next.ts 21, service/main.ts 87, and
core/settings.js 30 for the rows. Fork-only: effective.py, effective.ts, the schema, overrides.py 0, triage.py 0,
settings_safe.py 0, send-once.ts 0. To keep it cheap:

- In upstream files, only call sites change: `Settings.set` keeps its signature and calls `change` inside.
- The schema starts with the fork-only keys, as candidate 7 says (`decides`, `review_not_green`, `ask_after`,
  `vision_changes`), and with `tasks.takes_asks` from Part 1. Upstream's keys join one section at a time, each slice
  measuring its own cost.
- Where upstream adds a setting before we cover its section, `setting get` still reads it raw, and the schema test
  lists it as "not in the schema yet".

### Strength

**Strong for the command and the record, Worth exploring for moving every key.** The command, the record and undo are
fork-only and answer real failures (58ae1efa8c, feecd36181, promise 4's missing tool). Moving upstream's writers behind
`change` is candidate 7's cost, and stays Worth exploring.

### Order

1. The schema for the fork-only keys and `tasks.takes_asks`, with Needs step 3 (the first plan already puts it
   there).
2. The revision, the lock and the record, written by today's writers through one shared function, and
   `setting get|list|history`, read-only: no behaviour changes.
3. `change` and the tiers, after the person's answer above, for the fork-only keys and Triage. The request card
   rides on Needs' `override` source (Needs steps 4 and 5).
4. `setting set|undo|do` for agents, with the person's words record.
5. Upstream's sections one at a time: Tasks, then Agents, Machines, Plugins and Spaces. Each slice measures its own
   upstream cost, and stops if a section costs more than its failures.

### Nothing that risks a ban

- **Only Shepherdr's own settings file.** The schema has no row for an agent's own config. `change` refuses any path
  but the settings file, and a guard test pins it.
- **Changing an agent's model, effort, speed or permissions** changes Shepherdr's setting for the next start. The
  agent is restarted with documented flags, as today. Nothing is typed into a running agent's interface, and no slash
  command is sent.
- **No plan usage, limits or credits** are read or set. Usage stays the app's links to `/usage` and `/status`.
- **The "words" tier reads the service's own record of what the person sent in its app,** never an agent's
  transcript or screen.
- **Restart and update actions** run through the commands that exist (`hc` and `shepherdr-task`). `guard.py`'s refusals
  stand.

## The order, with the first plan

The first plan's order, with this plan's slices put in it. Rows 1 to 8 are deep-modules.md's, unchanged; this plan
adds its slices at the step each needs.

| Order | What | Why then |
|---|---|---|
| 1 | Needs steps 1 and 2 | The first plan's first |
| 2 | Agent state | Delivery and Start gate need it |
| 3 | Needs step 3, with the fork-only settings schema. **Part 2 steps 1 and 2: the schema adds `tasks.takes_asks`; the revision, the record and `setting get|list|history`, read-only** | The schema is built here anyway. Read-only first changes nothing anyone sees |
| 4 | Review ledger | Unchanged |
| 5 | Delivery, alert label first | Part 1 needs its id and send gate |
| 6 | **Part 1 step 1: the Working together switch, checked on the receiving side** | #593's first slice: the switch exists before any ask can start work. Its row comes from the schema (order 3) |
| 7 | Needs steps 4 and 5. **Part 2 step 3: `change` and the tiers, the request card on Needs' `override` source** | Needs' Level 2 must exist for the tap tier's card. Needs the person's answer to the guard question |
| 8 | **Part 1 steps 2 to 4: the ask's record, its needs, another machine** | After the switch, Delivery and Needs' levels. The vision's first line |
| 9 | **Part 2 step 4: `setting set|undo|do` for agents, the words bound to one change** | After the tiers exist |
| 10 | **Part 1 step 5: pushback and the one question** | The question needs Needs' Level 2 |
| 11 | Merge gate, Start gate | The first plan's order 7 |
| 12 | Effective settings beyond the fork-only keys, **with Part 2 step 5**; the two Speculative ones | The first plan's order 8. Part 2 step 5 is the same work |

## Codex's view

Codex is the second view. Its review round challenged both designs, with six blockers. Each was checked against the
code and the issues it named. What held up is folded in above, and what was rejected is listed here with why.

| Codex's challenge | Checked against | What changed |
|---|---|---|
| The words tier binds to the sender, not the change: any recent message could be cited for a change never asked for. `--on` and `--detach` lose who is asking | `service/send-once.ts` (ids only), `T/overrides.py:81-125`, `service/auth.ts` (#274) | **Held.** One message applies one change, once, only a change it names plainly, at the `rev` read. Anything else is a card. A call from another machine or a detached job counts as an agent's. #617's path stays until its replacement is shown to keep the same promise |
| An ask can lose its result, or make work twice on a retry. Delivery's `state(id)` only knows transport, and the outbox drops answers after 12 or 24 hours | `T/machines.py:1554-1600` (`AWAIT_MS`, `OUTBOX_KEEP_MS`), the planned `asks send` | **Held.** The id is written and printed before the send, and a retry names it. The two records settle against each other by `gen`, and nothing is dropped until the other side has heard it. Each side's failures show only what it can know |
| The switch comes after the feature it governs, and a receiver too old to check it gets a plain send | #593's comment ("First slice: the 'Working together' switch"), `T/held_there.py:53-59` | **Held.** The switch is Part 1's first slice. An ask never falls back to a plain send. "None" also refuses plain messages from other projects |
| The settings file and its record can disagree: two writers, a sync that writes on its own, and undo that compares values | `service/sync.ts:122-158`, `service/settings-safe.ts`, `T/settings_safe.py` | **Held.** One revision number, one lock and one order of writing, in both languages. Reconciling on read. A sync is recorded per key. Undo refuses after any later change, and restores "not set" when nothing was set |
| The inventory leaves out the device's own controls and the cards' buttons, and some actions can't be undone | `web/src/appearance.tsx:85-113`, `service/actions.ts:656-730`, `:1007-1016` | **Held.** The buttons table and the device's own list are added. Actions are recorded with no undo, only a named compensation |
| The guard reopens a settled decision: agents should only propose, and every change, an undo too, needs the owner's command or yes | #773's and #593's comments, VISION.md "Settings are king" | **Partly held.** Its rule is now option 2 in the guard question, described in its own terms. The claim that it was settled is rejected (below) |

**Rejected, and why:**

- **"The person already decided that agents only propose."** No such decision is recorded: #773's comments hold only
  the order of work, #593's only the switch's first slice, and the brief for this plan asks the person to decide the
  guard. So it stays the person's question, with Codex's rule as a full option beside the recommendation.
- **Dropping the "on its own" tier for every setting.** The recommendation keeps it, for moves and names only:
  nothing in it changes how work is checked, and everything in it is listed and can be turned back. Option 2 is there
  for a person who wants none.
- **Publishing the spec itself as the proof.** The proof page shows the guard question, what changed and excerpts of
  the spec, each captioned. The spec is linked from it, and the pull request carries it whole.

## Nothing that risks a ban

- **This change is a Markdown plan, and touches no code.**
- **Part 1** carries messages only through herdr-core's documented `hc send`, behind Delivery's send gate. It reads no
  screen of its own, answers no agent's prompt, and runs only `shepherdr-task`'s documented commands on the person's
  own machines.
- **Part 2** writes only Shepherdr's own settings file, never an agent's config (`~/.claude`, `~/.claude.json`,
  `~/.codex`). It changes an agent's model or permissions only by restarting it with documented flags, and reads no
  plan usage.
- **Every slice built from this plan repeats this check before ready** (AGENTS.md "Nothing that risks a ban").
