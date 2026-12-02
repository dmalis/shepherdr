# Agentic Shepherdr: Assistants that work together, every setting by talking

**What this is:** a plan, not a build. It is the second part of the architecture plan (#773), after
[deep-modules.md](deep-modules.md). It designs two more deep modules: one for a project's Assistant asking another
project's Assistant for work, and one for an agent reading and changing any of Shepherdr's own settings. Agents and
Codex build it slice by slice. Each slice is its own pull request, "Part of" its issue. This file changes no code.

**File:line references are to main at `cbebd2858`,** rechecked on 2026-12-01
([the recheck](#the-recheck-2026-12-01)). Lines move. A slice re-reads its files first, and names the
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

## The rule: an agent proposes, the person applies

The person's rule for this plan, given through their Assistant:

> Any agent may read any setting and propose any change. Every change, an undo too, applies only on the person's own
> command in chat, or their tap on the exact proposal.

No change applies on an agent's word alone. Stricter and looser are the same, and there are no tiers.

- **A proposal is one exact change.** It names the operation (set, undo or an action), the scope (Everywhere, a
  machine, a repo, a space or a task), the value, and the settings file's revision the agent read. The person's command
  or tap applies that proposal and nothing else, once. If the file has moved since, the proposal is stale, and the
  agent makes a new one.
- **The person's command in chat** applies a proposal only when it names that setting and that value plainly.
  Anything less plain becomes a card with the exact proposal, through Needs, for the person's tap.
- **The card has three answers:** Approve, Deny, or Don't ask again. Each can be undone later
  ([the card](#the-card-approve-deny-or-dont-ask-again)).
- **#617's path stays** for a task's guarded switches (Review, Review rounds, Merge, Who decides, When review isn't
  fully green) until its replacement is shown to keep the same promise (Part 2, "What moves behind it").
- **What isn't a setting stays as it is.** An agent's own work on tasks and schedules through `shepherdr-task` (add a
  task, edit its brief, start it, pause a schedule) is not a Shepherdr setting, and this plan doesn't change it. A
  task's guarded switches set through `--set` are #617's.
- **The tap is not yet proof of the person** (#274): an agent holding the service token can post the same action.
  Until #274's passkey lands, the command and the tap stop mistakes, not a determined agent. The spec says so wherever
  it relies on them.

**Contents**

1. [The recheck (2026-12-01)](#the-recheck-2026-12-01)
2. [The words](#the-words)
3. [Part 1: Asks between projects](#part-1-asks-between-projects)
4. [Part 2: Every setting by talking](#part-2-every-setting-by-talking)
5. [The order, with the first plan](#the-order-with-the-first-plan)
6. [Codex's view](#codexs-view)
7. [Nothing that risks a ban](#nothing-that-risks-a-ban)

## The recheck (2026-12-01)

This plan was written at `a87b8052`. It was read again against main at `cbebd2858`, with
[deep-modules.md](deep-modules.md#the-recheck-what-changed-and-the-persons-decisions)'s recheck. What that changed:

- **Nothing of either part is built.** No `project_asks`, no `tasks.takes_asks`, no schema, no `effective`, no
  `setting` command and no change record exist on main. Every "today" line was checked and its file:line corrected
  in place.
- **One claim was false and is removed:** that `landing.not_green_of` takes loose spellings the app shows as unset.
  It is strict now (`T/landing.py:97`). Loose spellings are taken only at `--set` (`T/settings.py:621-623`).
- **"Ask" was built twice since, so Part 1's word in code is the two words, `project_ask`.** A worker's typed ask
  (`shepherdr-task ask`, #592) and the Assistant's own question to the person (#756) both landed. With an agent's
  own question card and an Assistant's `tell-assistant` message, "ask" already means four things. Part 1's command
  is `shepherdr-task project-ask`, never `asks`, which is one letter from the worker's.
- **The person's new words on settings** (below) add three things to Part 2: a lean list
  ([The settings, lean](#the-settings-lean)), a card with three answers, and an undo for each answer.
- **The walkthrough of 2026-12-01 decided Part 2's open questions** (#774, "The walkthrough: the developer's
  decisions"): the lean list goes ahead, every effective value shows with its source, Don't ask again shows beside
  its setting with Undo (deep-modules.md's decisions 4 and 5), and a change made while tasks run is enforced at
  once, reaching each running agent on its next turn (communication.md's decision 5). They are written in below.
- **The fork becomes a product** ([the unfork point](deep-modules.md#the-unfork-point)). "Upstream cost" no longer
  shapes either part: the schema covers every key from its first slice, and the templates take their lines directly.
  The cost lines stay as history.
- **The order is deep-modules.md's three lanes** ([the order](#the-order-with-the-first-plan)). The settings' read
  side moves from last to first.
- **[communication.md](communication.md) designs Delivery,** how a question travels, and how the proposal's card
  and its undo travel. It is on main since 2026-12-01 and was read against this plan, #816's edit too. Where this
  plan says Delivery, it needs three things from it: an id per message, `state(id)`, and the at-rest gate (its send
  gate). What Part 2 takes from it, and the two places the two differ:
  [With communication.md](#with-communicationmd).

The person's words for Part 2, from 2026-12-01:

> I don't want to go overboard with the settings: check them, remove what we don't need and add what's missing, and
> make sure I can change all the settings with the agent as well, and the agent can propose changes. I should get the
> card to approve or deny, or even "don't remind me again" if something like this happens. And of course I need a way
> to undo this.

## The words

This plan uses deep-modules.md's words ([The words](deep-modules.md#the-words)): module, interface, depth, seam,
adapter, leverage, locality and the deletion test. Each part has the same fields as a candidate there: Files,
Problem, Solution, Benefits, Upstream cost, Strength and Order. Upstream cost is upstream commits in 60 days to the
files a slice would touch, over both the current path and its name before the 3.2.27 rename. A new fork-only file
costs 0. **From the unfork point it counts for nothing:** each Upstream cost section below is kept as history, with
what changes once it is gone.

Three words of its own:

- **Project ask** (in the code, always both words, `project_ask`; to the person, a **request from another
  project**): one project's Assistant asking another project's Assistant for work its project needs. It is never a
  worker's typed ask (`shepherdr-task ask`), which stays within one project, and never the Assistant's own question
  to the person.
- **Proposal:** one exact settings change, or action, that an agent asks for: the operation, the scope, the value and
  the revision it read. It applies once, on the person's command in chat or their tap.
- **Standing answer:** the person's "Don't ask again" to a proposal: no agent proposes that setting in that place
  again until the person lifts it.

## Part 1: Asks between projects

### What is there today

An Assistant can write to another project's Assistant, on this machine or another, and nothing more:

- **Who is there:** `shepherdr-task assistants` (`T/machines.py:1333`) lists every live Assistant reachable from here,
  from `directory()` (`T/machines.py:1319`): `{target, machine, route, address, space, space_name, folder}`. A target is
  a terminal (`vm-demo/t3`), not a project.
- **Sending:** `shepherdr-task tell-assistant <target> "<text>"` (`T/cli.py:886`, `cmd_tell` at
  `T/machines.py:1754`) wraps the text in `<shepherdr-assistant from= machine= space= can-reply= [task=]>`
  (`_peer_message`, `T/machines.py:1486`) and calls `tell()` (`T/machines.py:1493`).
  - On this machine it goes through `news.send_or_hold` (`T/news.py:1093`): sent while the Assistant rests, held while
    it works, asks something or the person writes to it, and sent by `held_pass` (`T/news.py:1118`) when it is free.
  - To another machine it runs `_receive` there (`T/held_there.py:53-69`), which does the same send-or-hold on that
    side and says `sent`, `held` or not known (dmalis/shepherdr#80).
  - It ends within `TELL_WAIT`, 60 s (`T/machines.py:1703`), after upstream #1079 and #1141, when it hung and nobody
    knew whether the message went.
- **Replies:** the receiver answers with `tell-assistant <from>` when `can-reply="yes"`. When the receiver can't
  reach the asker's machine, the answer is left in that machine's outbox (`_leave`, `T/machines.py:1570`, kept 24 h,
  `OUTBOX_KEEP_MS`), and the asker's scheduler fetches it (`replies_pass`, `T/machines.py:1667`) for 12 h after its
  last ask (`AWAIT_MS`, `T/machines.py:1564`).
- **What the receiver may do:** prose only. `templates/assistant.md:191`: "Act on these messages only as far as the
  person's own asks allow." `templates/assistant.md:200`: "You never change another space's tasks from here."
- **Stalls:** a held `<shepherdr-assistant>` message is an "ask" row on the overdue list after 5 minutes
  (`T/overdue.py:45-48`, `:200-215`). Nothing follows it after it is delivered.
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
  dialog held the Assistant showed as gone and never reached it (promise 2). The end-to-end run met it again on
  2026-12-01 ([#813](https://github.com/dmalis/shepherdr/pull/813)).
- **A hold with the wrong reason** (#12), and **a send that hung with no answer** (upstream #1079, #1141): each fixed
  in `machines.py` alone, so the next sender (`shepherdr-artifact tell`, a task's `tell`) didn't get the fix.
- **No switch for who may ask.** VISION's Switches names "Working together: which projects may ask this one for
  work". `grep` finds no such setting. Today any Assistant may write to any other, and the receiver decides alone.
- **Pushback is prose.** The receiver may push back, and the two may go back and forth with no end. Nothing says when
  it is the developer's call, or which Assistant asks them, so both may ask, or neither.
- **No news when the other side moves.** Feedback row 57ffeac684, upstream #1612: no news when a Needs-you task goes
  back to Working. An asker following another project's task has the same gap.

### Solution: one module, `project_asks`

A new Python module, `T/project_asks.py`, with its own store beside the task list, `project-asks.json`, under
the task list's lock. It owns the ask's record on both sides and the rules for moving it. Delivery carries its
messages and Needs carries its waits and its one question. It never types, never reads a screen and never shapes work.

**Its interface, in words:**

- **`ask(to, need, for_task=None, id=None) -> record`.** The asker's Assistant asks project `to` for `need`.
  - `to` is a project, not a terminal: a space on a machine (`vm-b:shop`), found through `directory()`.
  - The id is minted and written to the asker's record, as `asked` with delivery `pending`, before the first send.
    The command prints it first. A retry names it (`project-ask send --id <id>`), and a retry with the same id never
    makes a
    second ask or a second task, on either side.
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

**How it rides on Delivery** (deep-modules.md candidate 4, now designed in [communication.md](communication.md);
the calls below are the first plan's, and that spec's replace them: `deliver(id, kind, to, body, re)` with the
kind `project-ask`, in its slice 14):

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
  - The asker's scheduler asks the receiver's record directly, `shepherdr-task _project-ask --state <id>` over the
    same hops,
    while the ask is open and its `heard` is behind. The receiver does the same for the asker's moves (`agree`,
    `withdraw`). This replaces today's outbox for asks.
  - **Nothing is dropped until it is heard.** A move stays in its own side's record until the other side has heard it,
    with no 12- or 24-hour limit (today's `AWAIT_MS` and `OUTBOX_KEEP_MS`, `T/machines.py:1564-1566`). A closed ask is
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
  (`T/overdue.py:200-215`), become one need per open ask.

**The commands** (the Assistant's only way in, all under `shepherdr-task project-ask`):

- `project-ask list` lists both sides. `--json` for agents, with `--from-me` and `--to-me`.
- `project-ask send <project> "<need>" [--for <task>] [--id <id>]` raises an ask. It writes the record and prints its id
  before it sends, so a send that dies or times out still leaves the id. Run again with `--id <id>`, it retries that
  ask: the same record, never a second one. Its exit and its `--json` say whether the send went, was held, or is
  unknown.
- `project-ask take <id> [--task <ref>]`, `project-ask propose <id> "<other way>"`,
  `project-ask decline <id> "<why>"` and
  `project-ask done <id> "<result>"` are the receiver's moves.
- `project-ask agree <id>` and `project-ask withdraw <id>` are the asker's moves.
- `project-ask answer <id> "<the developer's answer>"` records the developer's answer to the one question.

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

- New: `T/project_asks.py`, its store `project-asks.json`, `test/test_project_asks.py`.
- Changed: `T/cli.py` (the `project-ask` commands), `T/machines.py` (the reply address; `_receive` checks the switch),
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

### Upstream cost (history)

The first plan's measure: machines.py 28, cli.py 54, templates/assistant.md 59, queues.py 7, held_there.py 0,
overdue.py 0, project_asks.py 0 (new). It kept the change in upstream files to call sites, and gave
`templates/assistant.md` its lines through `assistant_settings.rows`, as `asks.py` does (`T/asks.py:25-40`), so
upstream's template stayed as it was.

**Once unforked:** the template is ours, whole, and the commands' lines are written in it. Whether a running
Assistant still learns a new line through `assistant_settings.rows` is communication.md's to say: there, a changed
switch reaches every running agent it applies to as one `setting` message (its decision 5, decided 2026-12-01).
The record and its rules stay in one file because that is the module, not because the file is ours alone.

### Strength

**Strong.** It is the vision's first line ("Projects work together"), it has real failures, and it is one new
file. It needs Delivery's `id` and `state(id)` to keep promise 2, so it comes after Delivery's first slices.

### Order

After Delivery's outbox and send gate, in the communication lane (communication.md's slice 14; [rebuild.md](rebuild.md)'s layer 16). The switch comes
first, as #593 says. Its own slices:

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

**The app writes almost all of it.** POST `/api/action` calls `Settings.set` (`service/settings.ts:434-571`) or
`setConfig` (`service/next.ts:293-497`). Both save through `writeSettings` (`service/settings.ts:115`). The service
then notes the key only, with no value and no one, to personal analytics (`service/main.ts:914`). The voice
Assistant's `setting` action (`service/voice-tools.ts:962`) takes the same path, as the person.

**An agent can change almost none of it.**

- `shepherdr-task config` (`T/cli.py:729`, `cmd_config` at `T/commands.py:2295`) only reads. It prints each value and
  its source.
- Only two commands write the file:
  - `triage set` (`write_key`, `T/triage.py:142`), refused in any agent terminal (`T/triage.py:1361`);
  - `analytics on|off` (`cmd_analytics`, `T/analytics.py:460-477`), which no person-only check stops.
- One task's switches change with `add|edit --set` (`SET_KEYS`, `T/settings.py:528`, `set_task` at `:577`). The guarded
  ones become requests (`GUARDED`, `T/overrides.py:26`, `check_edit` at `:159`, `request` at `:245`, `confirm` at
  `:273`).

**What only the app can do today:**

| Area | Settings and actions with no command an agent can run |
|---|---|
| Tasks, for a repo or Everywhere | Every `tasks.*` row as a default (Review, Review rounds, Must fix, Merge, Proof, Who decides, When review isn't fully green, Ask me first for, Ban risk, When main breaks, Build to last, Ask me after, vision and vision changes); base branch, branch names, notes, extra flags, `automations.enabled` |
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
| Close, Reset an Assistant, Restart, Restart all | A chat's or a space's menu (`service/actions.ts:626`, `:663`, `:699-719`) | Nothing: the conversation restarts. Reset starts a fresh one |
| Update an agent | A chat's menu (`service/actions.ts:658`) | Nothing: the CLI is updated on its machine |
| Commit a space's folder | A space's menu (`service/actions.ts:728`) | A new commit that reverts it, never a rewrite |
| Send now, or take back a queued message | The queued message (`service/actions.ts:720`) | Nothing: sent is sent |
| Yes or no to an agent's request on a task | Its card (`service/actions.ts:1024`, #617) | A new request the other way |
| Archive or remove a space | A space's menu | Archive: restore. Remove: nothing |

**And what is the device's own,** kept in that browser's storage
(`shepherdr.ui`, `web/src/kernel.ts:404`, and `web/src/prefs.ts`):
theme, zoom, chat text size, chat width, the side panels, motion, haptics and sounds, keep the screen on, and the
device's alert level and topics. No agent can reach a device's browser storage, and this plan doesn't give it a way:
they stay the device's, changed on the device.

**Who is asking** is decided in three places: `in_agent_terminal()` (`T/feedback_page.py:25`), `kind(labels)`
(`T/overrides.py:81`, the person, the Assistant or an agent), and `refusal(argv)` (`T/overrides.py:98`), called
before parsing (`T/cli.py:227`). Each says it "stops mistakes, not a determined agent". The app's own actions run as
the person.

### Problem

- **Talking to the Assistant can't change a setting.** It can only tell the person where the row is. **Real
  failure:** feedback row 58ae1efa8c: no way for an Assistant to propose a repo's switches on a card the person
  confirms; "Change" only sends the person to Settings.
- **A yes in one place doesn't reach the other.** Feedback row feecd36181: the person's yes on the Assistant's
  question card can't merge a task held for their own Accept, and accept from the Assistant's terminal is refused.
  It takes two taps.
- **The layer merge has no one home** (deep-modules.md candidate 7): it is spread over about 16 functions in Python
  and 11 in TypeScript, so the CLI and the app can disagree on a value. #693, #640 and #527 were such failures.
- **Too many settings, kept unevenly.** About 75 keys. About 20 have no row, seven are ignored and still carried,
  and several pairs say one thing twice ([The settings, lean](#the-settings-lean)).
- **A proposal has two answers and no memory.** #617's card is yes or no. The person can't say "not this, and don't
  bring it up again", so the same proposal can come back, and no answer can be turned back.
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

### The settings, lean

The person's ask: "check them, remove what we don't need and add what's missing". Counted on main at `cbebd2858`:

- **About 75 keys,** or about 100 with the plugin switches. About 24 are this fork's own. About 20 have no row in
  the app.
- **Five places a value can sit:** Everywhere, a repo, a space, the task's own `--set`, and this device.
- **Four ways to change one without the app:** `--set` (only `SET_KEYS`), `triage set`, the voice Assistant's
  `setting` action, and editing the file by hand.

**Decided 2026-12-01** ([decision 4](deep-modules.md#decisions-for-the-person), walkthrough 8 on #774): retire
about 15, and every effective value shows with where it came from. The lists below are what the person agreed to;
each removal is its own small slice, with a test that nothing reads the key. The person's words with it: "keep in
mind shep is no blackbox/magic." So a leaner list never means a hidden one:

- **Every setting shows its effective value and its source** (the task, its brief, a repo, a space, Everywhere or
  the default), in the app's rows and in `setting get`. `effective`'s `source` and `kept_from` are what they show.
- **A "Don't ask again" shows beside its setting, with Undo** ([the card](#the-card-approve-deny-or-dont-ask-again)),
  never only in a history.
- **A retired key goes from the file, the page and `setting list` together.** None is kept as a hidden default.

**Remove: about 15 keys.**

| Key | Why it can go |
|---|---|
| `tasks.final_check`, `tasks.assistant_rounds` | Retired by #730. They are read only for a task made before it, and go with that path once no such task is open |
| `tasks.review_records` | Off means "the agent starts its own reviewer, as before". The Review ledger has one way to start and record a reviewer, so the old way goes with its rebuild |
| `automations.enabled` | The Schedules plugin switch says the same, and both are checked (`T/automations.py:322`) |
| `agents.reactions` | The Reactions plugin switch says the same, and both are checked (`T/settings.py:73`). The key can differ by space and has no row, so nobody sets it per space today without editing the file |
| `agents.feedback_repo` | Its default is still upstream's repo (`T/settings.py:46`). After the unfork point there is one place a report goes, and it is not a setting |
| `autopilot`, `tasks.max_running`, the add-ons' off list, Notify, `instructions`, `backup.agent`, `star_prompt` | Ignored since 3.2, and still carried in old files (`service/settings.ts:7-8`, `core/settings.js:103`). The Backup agent row still promises what nothing does (Feedback 30f8cda57e) |

With them go `core/settings.js`'s older words for Merge, and the second setter (`setConfig` beside `Settings.set`).

**Fold: fewer rows for the same choices.**

| Today | Becomes |
|---|---|
| Reviewers (One, Two, Off) writes `tasks.review_rounds` and `reviewer.agents` (`service/next.ts:393-399`), and Review rounds writes `tasks.review_rounds` too: Off is rounds 0 | One key for who reviews and one for how many rounds, each written by one row |
| `tasks.vision` (the file's name) and the Project vision plugin switch | One switch: the plugin's, with the file's name as its value |
| `analytics_off` (`T/analytics.py:85`) and the Analytics plugin switch: two switches for one feature | One switch |
| Eight rows that each answer "may this merge without me": Merge, Who decides, When review isn't fully green, Ask me first for, Ban risk, Changes to the vision file, Proof, When main breaks | The keys stay. They show as one group under Merge, and while it is Wait for my Accept the rows Merge makes moot fold under it, marked "not used while Merge waits for you", still showing their effective value, source and any Don't ask again with Undo (decided 2026-12-01: nothing about a setting is hidden). They are the Merge gate's ordered holds, shown in that order |
| Alerts set in four places: a space's alerts, the device's level, the device's topics, and Needs' own level | `communication.md`'s to fold, with the red dot |

**No row today: each gets one, or goes.** `tasks.worktrees`, `tasks.base`, `tasks.branch`, `tasks.worktree_root`,
`tasks.archive_after`, `tasks.accept_command`, `tasks.setup`, `tasks.start_notes`, `tasks.finish_notes`,
`tasks.claude_flags`, `tasks.codex_flags`, `tasks.issue_required`, `agents.suggestions`, `agents.feedback`,
`agents.feedback_note` and the `machine.*` keys (docs/settings.md, "Settings from 3.1 with no row"). The schema gives
each a row under Advanced,
so each can be read, changed and undone by talking like any other. A default that lives only in the app moves to the
schema: Ask me after's 5 is in `web/shared/ask-after.ts:10` alone.

**Add: two settings, one record and two fields.**

| What | Why |
|---|---|
| Brief review before start (#618) | One key and one hold in the Start gate, not a new path |
| Presets (#603) | A named set of values, applied as one change with one undo |
| The standing answers: what the person said not to ask again | A record beside the changes, not a key ([the card](#the-card-approve-deny-or-dont-ask-again)) |
| Where a value comes from (#602), and enforced or advice (#588) | Two fields of every schema row, not settings |

**Looked at and not added:**

- **A merge method switch and snooze lengths.** Nothing the person said or the run found asks for either.
- **The limits that only show** (how long before a quiet agent or a waiting message is shown: communication.md's
  `limits` table, which leaves the call to this plan). They are not settings: a limit decides when something is
  shown, never what Shepherdr does. They stay in its kinds file.
- **A task agent's permission mode** (Feedback c5baf01346, "isn't a setting"). It is one already: Settings ›
  Agents, the Tasks row's picker, has Permissions, and one task takes `add|edit|start --permission`
  (docs/settings.md, "Permissions"). What the Feedback met is that it is hard to find: it sits inside a picker,
  and no agent can read or propose it. The schema gives that existing key its row, so `setting get` answers it,
  What applies here shows where its value comes from, and it changes by talking like any other. Nothing new is
  stored.

### Solution: one command over Effective settings

Part 2 builds deep-modules.md's candidate 7, **Effective settings**, and puts one agent-facing command and one record
in front of it. Three pieces, each one file in each language, both reading one schema.

**1. The schema: `lib/settings-schema.json`** (new, read by Python and TypeScript):

- One row per setting: key, scopes (Everywhere, machine, repo, space, task), type and allowed values, aliases, the
  default, the words the app shows, and `proposable`: false for what Shepherdr's guard already refuses an agent
  (install, update, secrets, where the app is served from), which an agent can't even propose.
- One row per action, from the buttons table above: the command that does it, and how it is undone, if at all. An
  action is recorded like a change but has **no undo**: the record says what would compensate for it (a revert commit,
  a restore), and that is a new proposal of its own.
- The app's Settings rows render from it, so a row with no schema entry, or a schema entry that nothing acts on, fails
  a test (feedback 30f8cda57e).

**2. The module: `effective`** (`T/effective.py`, and its twin `service/effective.ts`):

- `effective(s, subject, key) -> (value, source, kept_from)`, as candidate 7 says. `source` names the place the
  value sits (the task, its brief, a repo, a space, Everywhere or the default).
- `change(subject, key, value, by, how, command=None, rev=None) -> change | proposal`. It is **the only writer of the
  settings file**, through `settings_safe` in each language. `rev` is the revision the caller read: if the file moved
  since, the change is refused, never applied on top.
  - `subject`: Everywhere, a machine, a repo, a space or a task.
  - `by`: the person, an Assistant (`assistant:<space>`) or an agent (`agent:<task>`), from `kind(labels)`, never from
    an argument.
  - `how`: `app` (the person's tap), `shell` (the person's own terminal), `command` (an agent citing the person's
    message that names this change) or `propose` (an agent alone).
  - **The one rule:** it writes when `by` is the person, or when `how` is a command bound to this exact change and not
    used before. Otherwise it keeps a **proposal** for the person's tap, the same shape as a task's `override_asks`
    (#617), now for any subject.
- `answer(proposal_id, answer, by, how) -> change | None` records the person's answer to a kept proposal, once:
  `approve` applies it, and only at the revision it names; `deny` closes it; `never` closes it and keeps a standing
  answer ([the card](#the-card-approve-deny-or-dont-ask-again)). It was `apply` in the first plan.
- `changes(subject=None, key=None) -> [change]` and `undo(change_id, by, how) -> change` read and turn back the record,
  answers and standing answers included.

**3. The record: `settings-changes.jsonl`**, beside the settings file, one line per change:

```json
{"id": "<16 hex>", "rev": 41, "at": 1796116076000, "subject": "repo:vm-b:/srv/shop", "key": "tasks.merge",
 "had": true, "old": "accept", "new": "checks", "by": "assistant:shop", "how": "command",
 "words": "let shop merge on its own once checks pass", "message": "<the person's message id>", "undo_of": null}
```

A proposal and its answer are lines of the same record: who proposed, their words, the answer (`approve`, `deny`
or `never`), and who gave it. So the history of one setting is one read.

**The file and its record can't disagree.** Two languages write today, and `service/sync.ts:145-148` merges and writes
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

**A change owed to running agents can't be lost between the save and the send.** The record is the debt, so no
second store has to agree with it:

- **A change line owes one `deliver`,** under the id `setting:<subject>:<key>:<rev>`. It says so itself, with
  `owes: "tell"`. The message's body is rebuilt from the line alone: the old and the new value, where, and who.
- **When `deliver` has returned, a second line says so:** `{"told": "<change id>", "at": …}`. `deliver` writes
  its own row before its first try (communication.md's slice 4), so from then on Delivery finishes it alone.
- **The reconciliation on read hands over what is still owed.** Every line that owes and has no `told` line is
  given to `deliver` again, under the same id. The tick reads settings on every pass, so this happens within one
  pass of a restart. The same id twice sends once (communication.md's rule for every id), so a stop after
  `deliver` and before the `told` line costs nothing.
- **Who gets it is worked out at the hand-over,** not at the change: the agents running then whose value changed.
  One started after the change read the new value in its brief, and Delivery never types a revision an agent
  already has.
- **A line that failed owes nothing,** and neither does a line from before Delivery carries settings
  (communication.md's slice 13): `change` writes `owes` only from then on, so that slice's first run replays no
  history.
- **Its tests,** at `change`'s interface, with Delivery's in-memory adapter:
  - stop the process after the file is saved and before `deliver`. After a restart and one read, each running
    agent the change applies to has the message once, and the record has one change line and one `told` line;
  - stop it after `deliver` and before the `told` line: still once.

**Which value a running task runs on: the live one.** communication.md's decision 5 (decided 2026-12-01,
walkthrough 6 on #774) says a setting changed while tasks run is enforced at once. So every key is `live` for a
running task: from the save, Shepherdr enforces the new value, and every running agent it applies to gets the newest
value on its next turn. The task's page shows, per agent, whether it has it yet.

- **#527's keep-from-brief rule is replaced by decision 6** (the walkthrough's number; communication.md's decision
  5). Today five keys keep what a running task's brief said until it ends: Review and Review rounds (`brief_review`,
  #750 and #527; docs/specs/review-risk-final-check.md), and When review isn't fully green, the Ask me first items
  and Ban risk (`landing.keep`, `landing.py:165-174`). From this module on they follow Settings like every other key.
  - **#527's reason still holds:** no agent loosens a running task's checks. Only the person changes these
    switches (an agent can only propose: [the rule](#the-rule-an-agent-proposes-the-person-applies)), so a change
    the gate enforces mid-task is always the person's own.
  - **The brief's promise is kept by telling, not by freezing:** the agent gets the new value on its next turn,
    so what it was told and what the gate enforces never stay apart.
  - **Ban risk too:** a change to Ban risk while a task runs applies to that task's next landing decision at once,
    and its agent is told on its next turn. This is the one place it is said.
- **A task's own value still wins.** A value set on the task itself (`--set`, or a one-off word in chat, VISION.md's
  "Switches") is the task's scope, and a change to the repo's, space's or Everywhere's value doesn't reach it. That
  is scope, not a kept brief: `effective`'s `source` says "this task".
- **What a start fixed (the agent, its model and effort) changes at that agent's next start,** and the task's page
  says so beside the new value. It is the only exception, because a running agent can't change it.
- **The schema has no `while_running` field.** `brief_review` and `landing.keep` go with the slice that makes these
  keys live, with a test that a change of each mid-task is enforced at the next gate decision and told once.

**Undo turns back one change, and only the last one to that key there.**

- It refuses if any later line touches the same subject and key, even one that set the same value back. It says who
  changed it after, and when, and never undoes their change.
- **`had` says whether the key was set in that scope.** An undo of a change that had none removes the key again, so
  the setting goes back to inheriting, never to a copied value.
- An undo is a change too: an agent proposes it, and it applies only on the person's command or tap, like any other.
- Actions have no undo (the buttons table above).

The record is kept 90 days or 2000 lines, whichever is more. Those numbers are a choice made for the developer, listed
under "Decided without you".

**The command: `shepherdr-task setting`**, the agents' one way in. It replaces `config`, which stays as an alias:

- `setting get <key> [--for <repo|space|task|machine>] [--json]` prints the value, where it comes from (scope and
  source), what it would be without that source, and the allowed values.
- `setting list [--for …] [--changed]` prints every setting that applies there, as What applies here shows it.
- `setting set <key> <value> --for … --rev <n> [--command <message id>]` proposes a change. It prints "Changed"
  (only with the person's command for it), "Proposed: <card>", or the refusal with its reason.
- `setting history [--for …] [--key …]` lists the changes and the open proposals: who, how, the person's words, and
  when.
- `setting undo <change id>` proposes turning one change back.
- `setting do <action> <subject>` proposes an action from the buttons table, through the same rule and the same
  record. It has no undo.

**How a proposal applies.** Two ways, both the person's own, and both bound to one exact change:

- **The person's command in chat** (`how: command`):
  - **What is new:** the service keeps the person's own sent messages, by the page's `cid`, for 24 hours
    (`once`, `service/send-once.ts:41`, keeps the id and the send's result for an hour, not the text).
  - The Assistant cites that message with `--command <id>`. `change` checks that it is the person's, sent in that
    space's chat, recent, and **not used before**: one message applies one change, once.
  - **The command must name it.** The Assistant writes the proposal it read it as: the operation, the setting, where,
    the new value, and the `rev` it read. `change` applies it only if the message names that setting and that value
    plainly (the schema's words and aliases for both). Anything less plain, a message that asks for several changes,
    or a `rev` that moved, becomes a card with that exact proposal for the person's tap.
  - A message the person typed straight into the Assistant's terminal has no such record, so the change becomes a
    card too. This is never refused silently: the Assistant is told why.
  - **Who is asking crosses machines.** `by` comes from `kind(labels)` on the machine the agent runs on. A `setting`
    run through `--on` or as a detached job (`--detach`) carries no proof of who started it or which message it
    cites, so the receiving side treats it as a bare proposal, and it becomes a card.
- **The person's tap on the exact proposal** (`how: app` or `shell`): every other proposal is a card, shown in Needs
  you as a Level 2 need with source `override` (deep-modules.md, Needs' rule). The card has Approve, Deny and Don't
  ask again ([the card](#the-card-approve-deny-or-dont-ask-again)).
  - The person's tap through the app, their own shell, or the Assistant's question card when the person chose
    Approve there, all count as their tap. That ends feedback feecd36181's two taps.
  - **#274 still holds:** until a passkey proves the tap, a determined agent with the service token could post it.
    The card says nothing it can't prove.

**What moves behind it, and what is deleted:**

- `triage.write_key` (`T/triage.py:142`) and `analytics on|off`'s write (`T/analytics.py:466-477`) become `change`
  calls. Their own person-only checks become the one rule in `change`, and `analytics off` gets it too.
- `overrides.request` and `confirm` (`T/overrides.py:245`, `:273`) become `change`'s request for the subject "task",
  **only once the new card has been shown to keep #617's promise:** the same refusals from an agent's terminal, and the
  same card button (`service/actions.ts:1024`). Until then #617's path stays as it is, and `change` calls it for
  a task's guarded keys. The `override_asks` field stays readable for old tasks.
- `Settings.set` and `setConfig`'s writes (`service/settings.ts:434-571`, `service/next.ts:293-497`) become one call
  to `effective.ts`'s `change`, with `by: person, how: app`. Their per-key checks become the schema's types and values.
- `service/main.ts:914`'s key-only note becomes a reader of the record, with no value sent to analytics.
- Candidate 7's layer merges become `effective()` calls (candidate 7's own slices).
- Feedback 58ae1efa8c's "Change" button becomes `setting set` from the Assistant, shown as a card.

**What stays out:**

- An agent's own config and settings files (`~/.claude`, `~/.claude.json`, `~/.codex`). The schema has no row for
  them, and `change` writes only the settings file.
- A device's own preferences (above): they are the device's, not the file's.
- Secrets: `shepherdr-secret` keeps its own vault and rules.
- Install, update and serve-from: `guard.py` keeps refusing them to agents, and they are `proposable: false` in the
  schema in case a later command offers them.

**Tests at the interface:**

- Every key in the file has a schema row, and every row has a reader.
- `effective()` gives the same answer in Python and TypeScript for a table of cases, run in both test suites.
- `change` writes only for the person's tap or shell, or a command bound to that exact change. An agent's call alone
  is always a proposal, for every key, stricter or looser, and for undo.
- A proposal applies once, and never after the revision it names has moved.
- `undo` refuses after any later change to that key, even one back to the same value. Undoing a change that set a
  key where none was set removes it again.
- A request is applied only by the person's tap. One message's words apply one change, once, and only one they name.
- After Don't ask again, an agent's proposal for that setting in that place makes no card and no need, and the agent
  is told why. One for another setting, or the same setting in another place, still makes a card. The setting's row
  shows the standing answer with Undo, and `setting get` names it.
- Every row and `setting get` give the effective value with its source; no retired key is shown or read.
- A change to any key while a task runs, the five once kept from its brief included (Review, Review rounds, When
  review isn't fully green, Ask me first, Ban risk), is what the next gate decision for that task reads. A value
  set on the task itself still wins over the changed repo, space or Everywhere value, and its source says "this
  task".
- An agent's proposal to lift a standing answer is refused. The person's own undo lifts it.
- Each answer's undo does what [the card](#the-card-approve-deny-or-dont-ask-again)'s table says, and a standing
  answer outlives the record's pruning.
- A write that dies between the record line and the file leaves a line marked failed. A hand edit shows up as
  "changed outside Shepherdr". A sync's merge is recorded per key.
- A `test/test_repo.py` guard fails on any other writer of the settings file.

### The card: Approve, Deny, or Don't ask again

The person's ask: "I should get the card to approve or deny, or even 'don't remind me again' if something like this
happens. And of course I need a way to undo this." The first plan's card had Apply and Don't apply. It now has three
answers.

- **The card says** who asked, in their words, what exactly changes (the setting, where, from which value to which),
  and what that changes in practice. It says nothing it can't prove (#274).
- **Approve** applies that one proposal, once: `answer(id, "approve", …)`.
- **Deny** closes it. The agent is told, with the person's words if they gave any. A later proposal is a new card.
- **Don't ask again** is Deny plus a **standing answer**: for this setting in this place, no agent proposes again,
  whatever the value and whoever asks.
  - "This place" is the proposal's own subject: one repo, one space, or Everywhere.
  - `change` then answers such a proposal at once with "the person said not to ask this again, on <date>". No card
    is made and no red dot shows. The agent is told, so it can say so if the person brings it up.
  - **An agent can't propose lifting it.** That would be the question the person turned off. Only the person lifts
    it, in the app or by a message that names it.
  - **It shows beside its setting, with Undo** ([decision 5](deep-modules.md#decisions-for-the-person), decided
    2026-12-01 with the lean list): the setting's row says "Not asked again here, since <date>" with Undo, so a
    question the person turned off is never invisible.
  - **There is no "Always allow".** An answer that lets an agent change a switch without the person would turn "an
    agent proposes, the person applies" into a setting ([decision 5](deep-modules.md#decisions-for-the-person)).
- **Each answer is a line in the change record,** beside the changes: who asked, their words, the answer, who gave
  it and when. A standing answer is never pruned while it stands.
- **Each answer can be undone, in two places:**
  - **Right after the tap,** on the answered card.
  - **Later, at the setting's own row:** its history lists every change, proposal and standing answer for that key
    there, each with who made it and an Undo. `setting history` lists the same by talking.
- **What each undo does:**

  | The answer | Its undo |
  |---|---|
  | Approve | Turns that one change back, by the rule under "Undo turns back one change" above |
  | Deny | Shows the proposal again with today's value. The person's tap applies it at today's revision |
  | Don't ask again | Lifts the standing answer. The denied proposal stays denied |

- **How the card reaches the person, and how its undo travels, is communication.md's**
  ([With communication.md](#with-communicationmd)). This plan owns what the card says, its three answers, and
  the record behind them.

### With communication.md

[communication.md](communication.md) ("Settings: a change, a proposal and its undo") says how a change, a proposal
and an undo travel as messages. It landed while this plan was being rechecked. The two fit like this:

| Thing | Whose | How |
|---|---|---|
| The change's record | This plan's: `settings-changes.jsonl`, written by `change` with the file, under the file's lock | One record per change. communication.md's `setting` row is the message about it, not a second journal |
| Telling running agents | communication.md's: one `setting` message, with a mark per agent | `change` calls `deliver` once its record and the file are written. The message's id is `setting:<subject>:<key>:<rev>`, from the record. The record line is the debt: one with no `told` line is handed over again at the next read, under the same id |
| The proposal | Both: one line in the record, and one `proposal` message with the same id | The message is what Needs raises and the card shows. The line is what `answer` applies |
| The card's tap | communication.md's `settle`, which calls `answer` | `answer` is applied once per proposal id, then the message closes. A crash between the two is finished at the next read: a proposal the record says is answered gets settled |
| Don't ask again | This plan's standing answer | A line in the record, shown at the setting's row and lifted there. Not a key of the settings file |
| Undo | Both | `undo` writes a new change with `undo_of`, which travels as a new `setting` message. Neither edits an old line |

**The one difference, settled here.** communication.md keeps the change's journal as its `setting` row in the task
store (`applying`, the file saved, `applied`), makes Approve one write of `settle` and that row, and calls Don't ask
again "a setting of its own". Here the record is the Settings module's:

- **The record must never disagree with the settings file.** So the two are written together, under the file's own
  lock. The task store is another file under another lock.
- **communication.md's own rule says so** ("Ids that another module owns"): Delivery takes a setting change's id
  "from the change's own record", as it takes a review result's from the Review ledger.
- **The record and `setting history` land in lane B,** before Delivery exists.
- **A standing answer as a key** would add one key per setting and place, to a list this plan makes shorter.
- **`rev` is the file's one revision,** not a count per key. It only grows, so for one key in one place a later
  change always has the higher number. That is what communication.md needs to never tell an agent an older value
  after a newer one.
  - Since #816 communication.md has two numbers: a `revision` per key and place, which names the change, and a
    `seq` for the whole machine, which orders changes for an agent across places. `rev` is that `seq`. It also
    names the change, so this plan needs no second number, and the message's id carries it.
  - Its "a save never goes back in `seq`" is kept here by the lock, with nothing to compare: the record line and
    the file are one write under `settings.json.lock`, and a write that never landed is marked failed on the
    next read, before any other write. No older change can be finished after a newer one.

Nothing the person sees differs: one card, three answers, each undone from Settings. communication.md's next edit
takes this in ([deep-modules.md](deep-modules.md#what-communicationmd-settled)).

**A second difference, now settled: which value a running task runs on.** This plan kept five keys from a
running task's brief, as #527 and `landing.keep` do today. The walkthrough's decision 6 (communication.md's
decision 5, 2026-12-01) replaced that: every key is live for a running task, its agent is told on its next turn,
and only a task's own value and what a start fixed stand apart
([above](#solution-one-command-over-effective-settings)). communication.md's rule for who is told ("each running
worker and reviewer whose effective value changed") is right as it stands.

### Files

- New: `lib/settings-schema.json`, `T/effective.py`, `service/effective.ts`,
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
- **Locality:** the one rule lives in one function. Who changed what lives in one record.
- **Promise 4 has its tool:** every change, by anyone, is listed with its words and can be turned back on its own.
- **Promise 8 gets one enforcement point:** the guarded switches are guarded in `change`, not in each command.
- **The deletion test:** delete `effective` and the layer merge, the per-key validation, the person-only checks and
  the request cards come back in each of their callers. That is today.

### Upstream cost (history)

The first plan's measure was high: settings.py 43, commands.py 61, cli.py 54, service/settings.ts 26,
service/next.ts 21, service/main.ts 87, and core/settings.js 30 for the rows. To keep it cheap, the first plan
changed only call sites in upstream's files, started the schema with this fork's own keys, and took upstream's
sections one at a time, stopping where a section cost more than its failures.

**Once unforked,** none of that shapes the module:

- The schema covers every key from its first slice. No key is read raw as "not in the schema yet".
- `Settings.set` and `setConfig` are replaced, not wrapped, and one setter is left.
- The Settings page's rows come from the schema for every section at once.

### Strength

**Strong,** up from Strong for the command and Worth exploring for moving every key. The command, the record and
undo answer real failures (58ae1efa8c, feecd36181, promise 4's missing tool). Moving every writer behind `change`
was held back only by upstream cost.

### Order

The same work as deep-modules.md's candidate 7's six slices, as this plan's six steps. Steps 1 and 2 are [rebuild.md](rebuild.md)'s layer 3c, steps 3 to 6 its layer 17:

1. The schema for every key and `tasks.takes_asks`, read by nothing, with the test that every key read anywhere has
   a row and every row has a reader. First in the engine lane.
2. `effective` in the engine, then `config --json` and the app's rows from it. The mirror files go.
3. The revision, the lock and the record, with one writer of the settings file, and `setting get|list|history`,
   read-only.
4. `change`, `answer` and the one rule, with the card. A proposal is a line in the record that `change` raises as
   a need (Needs, source `override`). The card and its three answers are drawn from that need (Needs steps 4
   and 5), and `answer` clears it. This step waits on nothing in lane C: until slice 13 a change reaches the
   Assistants as today (`settings_pass`), and no running task.
5. `setting set|undo|do` for agents, with the person's command record.
6. [The lean list](#the-settings-lean), key by key. A key that nothing reads can go as soon as slice 1's test
   exists.

Steps 1 and 2 are candidate 7's slices 1 to 3, step 3 its slice 4, steps 4 and 5 its slice 5, and step 6 its
slice 6.

**Then communication.md's slice 13, and only it, changes how these travel.** It is the communication lane's, and
comes after step 4 and after its own slice 7 (`settle`):

- the change's debt is paid through `deliver`, to running agents too;
- the proposal becomes a `proposal` message with the record line's id, and Needs raises the card from it;
- the card's tap goes through `settle`, which calls `answer`.

Nothing the person sees changes in it. Step 4 never waits for slice 13, and slice 13 waits only for step 4, so
neither lane holds the other.

### Nothing that risks a ban

- **Only Shepherdr's own settings file.** The schema has no row for an agent's own config. `change` refuses any path
  but the settings file, and a guard test pins it.
- **Changing an agent's model, effort, speed or permissions** changes Shepherdr's setting for the next start. The
  agent is restarted with documented flags, as today. Nothing is typed into a running agent's interface, and no slash
  command is sent.
- **No plan usage, limits or credits** are read or set. Usage stays the app's links to `/usage` and `/status`.
- **A command in chat is read from the service's own record of what the person sent in its app,** never from an
  agent's transcript or screen.
- **Restart and update actions** run through the commands that exist (`hc` and `shepherdr-task`). `guard.py`'s refusals
  stand.

## The order, with the first plan

The one order is [rebuild.md](rebuild.md): Part 2 steps 1 and 2 are its layer 3c, Part 1 its layer 16, Part 2
steps 3 to 6 and communication.md's slice 13 its layer 17. This table keeps only why each slice comes after what,
inside deep-modules.md's [three lanes](deep-modules.md#top-recommendation-and-order). The first plan's twelve-row
order is gone: it put the settings last, for their upstream cost.

| Where | This plan's slices | Why then |
|---|---|---|
| Lane B (the engine's decisions), first | **Part 2 steps 1 and 2:** the schema for every key, `effective`, `config --json`, the app's rows | Needs' rule, the Review ledger and both gates read settings. Read-only first changes nothing anyone sees |
| Lane B, after the Merge gate | **Part 2 step 3:** the revision, the record, one writer, `setting get|list|history` | The gate's holds read `effective` by then, so the writers can move without a decision moving |
| Lane C (the communication core), after Delivery | **Part 1 step 1:** the Working together switch, checked on the receiving side | #593's first slice: the switch exists before any ask can start work. Its row comes from the schema |
| Where the lanes meet, after Needs steps 4 and 5 | **Part 2 step 4:** `change`, `answer`, the one rule, the card and its three answers | Needs' Level 2 must exist for the card. It waits on nothing in lane C |
| Lane C, after Part 2 step 4 | **communication.md's slice 13,** not this plan's: the `setting` message to running agents, the proposal as a message, the tap through `settle` | The one slice that changes how a change and a proposal travel. It needs `change`, `answer` and the record first |
| After that | **Part 1 steps 2 to 4:** the project ask's record, its needs, another machine | After the switch, Delivery and Needs' levels. The vision's first line |
| After that | **Part 2 step 5:** `setting set|undo|do` for agents, the person's command bound to one change | After `change` and the card exist |
| After that | **Part 1 step 5:** pushback and the one question | The question needs Needs' Level 2 |
| Any time after Part 2 step 1 | **Part 2 step 6:** the lean list, key by key | Each removal needs only the test that nothing reads the key |

## Codex's view

Codex is the second view. Its review round challenged both designs, with six blockers. Each was checked against the
code and the issues it named. What held up is folded in above, and what was rejected is listed here with why.

**This section is the first plan's record.** Its file:line references are `a87b8052`'s. Only the command's name is
today's: `project-ask send` was first written `asks send`. All six of its points still hold after the recheck.

| Codex's challenge | Checked against | What changed |
|---|---|---|
| The person's words bind to the sender, not the change: any recent message could be cited for a change never asked for. `--on` and `--detach` lose who is asking | `service/send-once.ts` (ids only), `T/overrides.py:81-125`, `service/auth.ts` (#274) | **Held.** One message applies one change, once, only a change it names plainly (operation, scope, value), at the `rev` read. Anything else is a card. A call from another machine or a detached job is a bare proposal. #617's path stays until its replacement is shown to keep the same promise |
| An ask can lose its result, or make work twice on a retry: `project-ask send` has no caller id. Delivery's `state(id)` only knows transport, and the outbox drops answers after 12 or 24 hours | `T/machines.py:1554-1600` (`AWAIT_MS`, `OUTBOX_KEEP_MS`), the planned `project-ask send` | **Held.** `project-ask send` writes the record and prints the id before it sends, and `--id` retries that same ask. The two records settle against each other by `gen`, and nothing is dropped until the other side has heard it. Each side's failures show only what it can know |
| The switch comes after the feature it governs, and a receiver too old to check it gets a plain send | #593's comment ("First slice: the 'Working together' switch"), `T/held_there.py:53-59` | **Held.** The switch is Part 1's first slice. An ask never falls back to a plain send. "None" also refuses plain messages from other projects |
| The settings file and its record can disagree: two writers, a sync that writes on its own, and undo that compares values | `service/sync.ts:122-158`, `service/settings-safe.ts`, `T/settings_safe.py` | **Held.** One revision number, one lock and one order of writing, in both languages. Reconciling on read. A sync is recorded per key. Undo refuses after any later change, and restores "not set" when nothing was set |
| The inventory leaves out the device's own controls and the cards' buttons, and some actions can't be undone | `web/src/appearance.tsx:85-113`, `service/actions.ts:656-730`, `:1007-1016` | **Held.** The buttons table and the device's own list are added. Actions are recorded with no undo, only a named compensation |
| The guard reopens a settled decision: agents should only propose, and every change, an undo too, needs the owner's command or yes | The person's Assistant, which confirmed the decision for this plan | **Held.** The first draft's question and its tiers are gone. The rule at the top is the person's: an agent proposes, and every change applies only on their command in chat or their tap on the exact proposal |

**Rejected, and why:**

- **Publishing the spec itself as the proof.** The proof page shows the rule, what changed and excerpts of the spec,
  each captioned. The pull request carries the spec whole.

## Nothing that risks a ban

- **This change is a Markdown plan, and touches no code.** The recheck changed no code either.
- **Part 1** carries messages only through herdr-core's documented `hc send`, behind Delivery's send gate. It reads no
  screen of its own, answers no agent's prompt, and runs only `shepherdr-task`'s documented commands on the person's
  own machines.
- **A standing answer stops Shepherdr's own cards,** never an agent's own prompt: a trust, permission or sign-in
  screen is still the person's to answer.
- **Part 2** writes only Shepherdr's own settings file, never an agent's config (`~/.claude`, `~/.claude.json`,
  `~/.codex`). It changes an agent's model or permissions only by restarting it with documented flags, and reads no
  plan usage.
- **Every slice built from this plan repeats this check before ready** (AGENTS.md "Nothing that risks a ban").
