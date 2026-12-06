# The communication core: every message and event, one way in

**What this is:** a plan, not a build. It covers every message and event between the developer, Assistants, workers
and reviewers: its kinds, who each is for, how each shows, and the guarantees each one gets, and the typed protocol every
agent speaks ([The protocol](#the-protocol), reference in [`protocol/`](../../protocol/README.md)). The core rebuild
builds from it, layer by layer ([rebuild.md](rebuild.md)), each its own pull request, "Part of" its issue. This file
changes no code. Part of #774.

**It builds on these and never re-argues them:** [VISION.md](../../VISION.md) (promises 1, 2, 3, 5, 6 and 8, "Who
does what"), [deep-modules.md](deep-modules.md) (Needs, Agent state, Delivery), [needs-you.md](needs-you.md),
[typed-asks.md](typed-asks.md), [never-stalls.md](never-stalls.md), [workers-never-stall.md](workers-never-stall.md),
[agentic.md](agentic.md) and [last-mile.md](last-mile.md). Where this file goes further than deep-modules.md's
"2. Agent state" and "4. Delivery", this file is the newer design; "Where this differs from deep-modules.md" lists
each difference.

**File and function names are main's at `cbebd2858`.** A slice re-reads its files first.

**Contents**

1. [Decisions for the developer](#decisions-for-the-developer)
2. [The developer's words: what the design must meet](#the-developers-words-what-the-design-must-meet)
3. [The words](#the-words)
4. [The company: who talks to whom](#the-company-who-talks-to-whom)
5. [Three modules, one direction](#three-modules-one-direction)
6. [Kinds of message](#kinds-of-message)
7. [What today's traffic showed](#what-todays-traffic-showed)
8. [The protocol](#the-protocol): the envelope, acts, conversations, role profiles, authority, events, token rules,
   harness adapters, closed sets as enums
9. [Events: what an agent or a machine is doing](#events-what-an-agent-or-a-machine-is-doing)
10. [How Shepherdr reacts](#how-shepherdr-reacts): state is the truth, a change log, SQLite for conversations, the
    sweep, what stays polled, the page, Delivery as the one way into an agent, each harness's signals
11. [A message's life](#a-messages-life)
12. [The guarantees, and how each is kept](#the-guarantees-and-how-each-is-kept)
13. [The interface](#the-interface)
14. [On screen](#on-screen)
15. [Settings: a change, a proposal and its undo](#settings-a-change-a-proposal-and-its-undo)
16. [Other machines](#other-machines)
17. [herdr-core: what it gives, what Shepherdr does by hand, what to use](#herdr-core-what-it-gives-what-shepherdr-does-by-hand-what-to-use)
18. [The six prisms](#the-six-prisms)
19. [Industry practice](#industry-practice)
20. [Software factories and multi-agent systems](#software-factories-and-multi-agent-systems)
21. [Every issue, and the part that fixes it](#every-issue-and-the-part-that-fixes-it)
22. [Build order](#build-order): what each row builds and proves; the order is [rebuild.md](rebuild.md)
23. [Where this differs from deep-modules.md](#where-this-differs-from-deep-modulesmd)
24. [Not proven here](#not-proven-here)
25. [Nothing that risks a ban](#nothing-that-risks-a-ban)

## Decisions for the developer

The developer answered these on 2026-12-01, in the walkthrough recorded on #774 (its comment "The walkthrough: the
developer's decisions"). The walkthrough numbered them as on the plain-words plan page; each item below names that
number. Each now says what was decided, when, and what settled it. The options it replaced stay only where they say
why. All are decided; 7, the standalone cutover, was settled later the same evening: syncing with upstream
stopped. Everything else in this file is technical and is settled
here, the protocol's shape included (the envelope, the eight acts, JSON Schema draft-07 under AsyncAPI 3.1, roles
as data, the harness adapters), and so is how Shepherdr reacts (a change log, SQLite for conversations, the
WebSocket kept: [How Shepherdr reacts](#how-shepherdr-reacts)).

The plain-words page left out 3, 6, 8 and 9 by the Assistant's mistake, so the walkthrough didn't ask them. Each of
the four says what settles it instead.

1. **What "Delivered" means. Decided 2026-12-01 (walkthrough 3): only on a receipt tied to the message and its
   recipient,** meaning the agent took it into its turn. Until then the mark is Not yet confirmed, per recipient.
   Getting the receipt costs no extra agent turn ([The marks](#the-marks): the evidence is the send's own answer,
   the agent's log or its typed command).
   - The developer's words: "on ack, proper comm protocol pls, ui shows the state."
   - Turned down: Delivered as soon as the text was typed. It was the state that was wrong when "a message shows as
     went, but never reached it" (an agent's own dialog was open).
2. **When an answered card goes away. Decided 2026-12-01 (walkthrough 4): the tap shows Sending at once, the card
   folds when the asker has the answer, and its line stays amber per recipient while others wait.**
   - The tap's Sending shows in the button's own place, with no layout shift, and the UI and UX are polished.
   - The fold keeps the scroll position and focus.
   - Where each is built: [On screen](#on-screen), and the proof of [build order](#build-order) row 11.
   - Turned down: wait for every recipient (a reviewer on a machine that is away would keep the card open for
     hours), or fold at the tap (fast, and it hides a send that failed).
3. **How messages between agents show in the chat. Settled by the developer's own words of 2026-12-01: one quiet
   line per conversation.** A question, its answer and their marks are one line, changed in place, closed until
   opened. Their words ([The developer's words](#the-developers-words-what-the-design-must-meet)): "I see the short
   inline line ('feedback noted from the task…') in my chat, and when I expand it I see what's going on."
   - Turned down: one line per message, so one question makes three or more lines.
4. **Clocks. Decided 2026-12-01 (walkthrough 5): only Ask me after acts.** It hands a question the Assistant hasn't
   settled up to the developer, and its deadline is shown on the item from the first second.
   - **Changed 2026-12-02 (#883):** "needs me means needs me personally as a human … only when you can't handle it,
     then it needs me." Late after (was Ask me after) only makes the question late: a stall under its task and in the
     stall view, with since when and its cause, and its Assistant is nudged once. It reaches the developer only when
     the Assistant hands it up, or when the Assistant isn't running (that need says so).
   - Every other limit only shows. An agent that works with no sign of progress, or a message not yet confirmed,
     for longer than its limit is shown as stalled, with since when and its cause or "cause unknown" (promise 1).
     Such a limit never drops, sends or closes anything.
   - Turned down: no clock at all (an Assistant that never settles a question would hold it quietly for good,
     against promise 1), or today's several clocks (6, 12 and 24 hour limits that drop a message).
5. **A setting changed while tasks run. Decided 2026-12-01 (walkthrough 6): enforced at once.** Shepherdr enforces
   the new value from the moment it is saved. Every running agent it applies to gets the newest value on its next
   turn, as one message with a mark per agent, coalesced (decision 8). What a start fixed (which agent, model and
   effort) changes at that agent's next start, and the screen says so.
   - It covers every key: the five a running task keeps from its brief today (Review, Review rounds, When review
     isn't fully green, Ask me first, Ban risk; #527) become live too. A value set on the task itself still wins,
     as its own scope ([agentic.md](agentic.md#solution-one-command-over-effective-settings), "Which value a
     running task runs on").
   - Turned down: only tasks started later get it (today: a running task keeps its old brief).
6. **A new word on screen: Starting. Not asked: settled as recommended, and the developer can turn it back**
   (VISION promise 4). An agent that has not yet taken its first message shows Starting, with since when and its
   cause (launching, or held on its own start screen). It is never Working and never Agent stopped.
   - Turned down: keep two words, which is why a stuck start reads as Working today.
7. **When this fork stops taking upstream's releases (the standalone cutover). Decided 2026-12-01 (walkthrough 1,
   settled later the same evening; deep-modules.md's decision 1, asked once): stopped.** The developer's call: stop
   syncing with upstream now.
   - **The last sync is upstream's 3.2.31,** the newest release, which this fork already has (nothing newer came
     out). The "Upstream sync" schedule merges nothing more; "Install each merge" keeps installing our own merges.
   - **From now on** a schedule reads upstream's release notes and files what is worth taking as issues of ours
     (deep-modules.md's decision 2, decided), harness compatibility fixes first (a new Claude Code or Codex version).
   - **Nothing in the [Build order](#build-order) waits for it:** rows 3 and 4 change files upstream also changes,
     and go ahead.
   - Turned down: keep syncing until the rebuild is done (merge work at every release, half-ours modules until
     then), or module by module (the two-pieces state the developer ruled out).
8. **Facts never start an agent's turn. Settled by the developer's own words of 2026-12-01:** "if all the agents…
   are reading every message, this is a waste of tokens."
   - Only the party an act obliges is woken: the one who must answer, fix or decide. Facts (a setting changed, a
     task merged, a candidate handed in, "taken on") reach an agent on its next turn, coalesced, and are on the
     developer's screen at once. Today about 330 setting messages a day each started an Assistant turn that replied
     nothing ([What today's traffic showed](#what-todays-traffic-showed)).
   - Turned down: every message wakes its recipient, as today, at the cost of a turn per fact.
9. **The worker's status line goes. Settled as recommended: it follows from 8 and the same words.** What a task is
   doing is shown from Agent state (working, waiting on what, since when, its last command), and the worker writes
   words only for what Agent state can't know: an expected time, or what it is blocked on. Today a worker spends
   about 14 calls per task writing status lines.
10. **The lost message. Decided 2026-12-01 (walkthrough 9; deep-modules.md's decision 6): rerun the repro on main,
    and fix narrowly before the rebuild only if it still fails.** The repro is the developer's "Is it running?"
    shown as went while Claude Code's dialog held the Assistant (feedback 9b5130b555). The narrow fix holds the
    message while any dialog of the agent's own is open, shows it as waiting with why, and types it when the dialog
    closes. **The repro stays in Delivery either way,** as a must-keep test of row 7 ([Build order](#build-order)).
    - Turned down: the narrow fix first whatever the repro shows, or the core freeze as written, with no fix until
      Delivery's rows.
11. **The product defaults, confirmed as one. Not needed: the developer answered each on its own** (1 to 5 above,
    and deep-modules.md's decisions 4, 5 and 7). What it listed holds as decided there, with the developer's added
    requirements folded into the parts that build them.

**Asked in the same walkthrough, decided outside this file:**

- Splitting big tasks (walkthrough 10) and model and effort by kind of work (walkthrough 12) are not trials. Each is
  a separate job with its own benchmark plan: #824 (split against unsplit on a throwaway repo: time, findings,
  rework, with about 500 lines only one input) and #825 (the same briefs across models and efforts: quality, cost,
  time, rework). This file proposes no trial of either.
- Text-only changes (walkthrough 11): proof off for that one task, as a visible choice on the task. It is
  deep-modules.md's [Merge gate](deep-modules.md#5-merge-gate), the proof hold.

## The developer's words: what the design must meet

These are the developer's own words, passed on by the Assistant while this spec was written. They are its acceptance
criteria.

> Shepherdr is a software factory of a kind, driven by plugins and some deterministic decisions we made, but it can
> be used by any developer or any repo. I get an alert on my Apple Watch or computer only when I'm really needed,
> according to settings. On autopilot I expect all agents (reviewers, workers, tasks and Assistants) to communicate as
> efficiently as possible, keeping me in the loop as little as possible. But I still need to see what's happening: a
> black box or magic is not the goal. If a task asks the Assistant something, I don't need a card for it, because a
> card makes me think I need to reply. I see the short inline line ('feedback noted from the task…') in my chat, and
> when I expand it I see what's going on. All changes need to be as instant as possible, and atomic. If something
> stalls, timeouts are not welcome. If I answer something, I expect all recipients to react as soon as possible.
> Visual UX matters for my anxiety about whether something is working. If I click something, it needs to acknowledge
> that I clicked, and hide or dismiss once the agent accepted it. I also need to know that the other recipients are
> getting the info and that they all accepted and acknowledged it. All this the industry-standard way that has been
> proven to work.

> Keep in mind that orchestrator architecture is super important here. I need to see red dots whenever I'm needed
> and not before. If a worker or reviewer or someone asks the Assistant, as the orchestrator, something, then this is
> not the checkpoint to get my attention, and we also have settings for this. I don't want to go overboard with the
> settings: check them, remove what we don't need and add what's missing, and make sure I can change all the settings
> with the agent as well, and the agent can propose changes. I should get the card to approve or deny, or even 'don't
> remind me again' if something like this happens. And of course I need a way to undo this.

> Imagine me as the owner of a company, the Assistant as its CEO, and tasks and reviewers as workers. The
> communication should be built with that architecture in mind, but please research how modern software factories
> work.

| # | What the words ask | Where this spec meets it |
|---|---|---|
| A1 | Who a message is for decides how it shows: only the developer's get a card or an alert, by their settings. Everything between agents is one quiet line that opens. Nothing is hidden | [Kinds of message](#kinds-of-message), column "The developer sees"; [On screen](#on-screen) |
| A2 | Answer once, delivered everywhere: the card goes, and the answer reaches every agent that needs it, not only the one that asked | [G4 Answer once](#g4-answer-once-delivered-to-everyone-it-concerns) |
| A3 | Acknowledgement you can see: a tap registers at once, each recipient shows its mark, the card goes when the agent has it, a recipient that hasn't got it shows so, with since when | [G2](#g2-every-message-shows-its-state-per-recipient), [On screen](#on-screen), decisions 1 and 2 |
| A4 | Instant and atomic: pushed events, not polling or timeouts; an answer applied wholly or not at all; a stall shown at once with its cause | [G5](#g5-instant-events-wake-every-send), [G6](#g6-atomic-one-write-or-none), [G7](#g7-never-stuck-unseen), decision 4 |
| A5 | Industry practice for each, with sources | [Industry practice](#industry-practice) |
| A6 | Any repo, any developer: no part depends on one developer's own agent files; the switches decide what alerts whom | [The six prisms](#the-six-prisms), 5; the kinds table and the Needs rule are data, not prose in a template |
| B1 | The Assistant is the orchestrator: a message to it is never a red dot or an alert for the developer | [The company](#the-company-who-talks-to-whom); [Moving up](#moving-up-when-a-message-becomes-the-developers) |
| B2 | The red dot is the one signal of "you're needed": there exactly while something waits on the developer | [On screen](#on-screen), "The red dot" |
| B3, B4 | Settings lean, every one changeable by talking, a proposal as one card (Approve, Deny, Don't ask again), each undone later | The Settings module is the architecture recheck's. How the card, the change and the undo travel: [Settings](#settings-a-change-a-proposal-and-its-undo) |
| C1 | The flow is a company's: workers and reviewers report to the CEO, who brings the owner only what is theirs, with a recommendation; the owner sees the work at a glance | [The company](#the-company-who-talks-to-whom) |
| C2 | How software factories and multi-agent systems route work and talk, and what we take or reject | [Software factories and multi-agent systems](#software-factories-and-multi-agent-systems) |

**Nothing found conflicts with these words.** Two of them needed a reading, and each is a decision above: "timeouts
are not welcome" beside the switch Ask me after (decision 4), and "dismiss once the agent accepted it" beside "all
recipients" (decision 2).

## The words

One word per thing. The screen, the code, the tests and this file use the same ones.

- **Message:** something one sender tells one or more recipients. It has an id, a kind, and a mark per recipient.
- **Event:** a change in what an agent or a machine is doing. Nobody sends it and nobody receives it: it is a fact,
  read from herdr-core. An event can cause a message (a review ended, so its worker is told).
- **Kind:** what a message is: a question, an answer, news, a hand-in and so on. The list is closed.
- **Wants:** what a kind asks of its recipient: `answer`, `act` or `nothing`. A message that wants something is
  **open** until one fact closes it.
- **Conversation:** a message that wants something, plus everything said about it, up to the message that closes it.
- **Mark:** one recipient's state for one message. On screen: Sending, Delivered, Not delivered, Not yet
  confirmed. These are VISION promise 2's words. A recipient that doesn't have it yet, held or typed without
  evidence, reads Not yet confirmed with its cause and since when; "Waiting" is not a mark (one word, 2026-12-01).
- **Outbox:** where a message is written before the first try to deliver it.
- **Send gate:** the check made at the moment text is typed into an agent's terminal.
- **Role address:** who a message is for, as a role and not as a terminal: the developer, a project's Assistant, a
  task's worker, a task's reviewer.
- **Starting:** the agent state before an agent has taken its first message (decision 6).
- **Act:** what a message does to a conversation: inform, ask, request, accept, submit, resolve, direct or withdraw.
  Each kind belongs to exactly one act ([The protocol](#the-protocol)).
- **Delivery class:** how a kind reaches an agent's context: wake, next-turn or screen.
- **Reference:** long text sent as its id, revision, title, size and summary, read whole by one command.
- **Role profile:** a role as data: its position, scope, whether it writes code, and the kinds it sends, receives and
  subscribes to. **Position** is what carries authority: developer, Shepherdr, Assistant or staff.
- **Subscription:** a kind a profile takes in beyond what is addressed to it, within its scope.
- **Harness adapter:** how one agent program is started, typed into, seen to take a message, and how long its
  commands may wait.
- **Action:** what a card's option does, an id from a closed enum that code matches (merge, approve, hold and the
  rest). Its label is only the words shown.
- **Developer, Assistant, worker, reviewer, hand-in, switch:** as in VISION.md's Words.

## The company: who talks to whom

VISION.md's "Who does what" is the map: the developer is the owner, each project's Assistant is their CEO, workers and
reviewers are its staff.

| Line | Who talks | What travels | The developer |
|---|---|---|---|
| Staff to CEO | A worker or reviewer to its own project's Assistant | Questions, hand-ins, review results | Sees one quiet line. Never a card, a red dot or an alert |
| CEO to staff | The Assistant to its workers and reviewers | Answers, briefs, nudges | Sees the same quiet line change |
| CEO to CEO | One project's Assistant to another's | Asks between projects and their moves ([agentic.md](agentic.md)) | Sees one quiet line in each project's chat |
| CEO to owner | The Assistant to the developer | Only what is theirs, with a recommendation first and what each choice changes | A card, the red dot, and an alert where their devices' settings say so |
| Owner to CEO | The developer to the Assistant | Their words, their answers, their switches | Their own message, with its mark |
| The one exception | An agent's own trust, permission or sign-in prompt | Nothing travels: the prompt is on that agent's screen | A card that says which agent asks and what the Assistant recommends. Answered only in that agent's terminal (promise 5) |

**Four rules follow, and each is a test.**

- **Staff never write to the owner.** No kind in the table below has a worker or a reviewer as sender and the
  developer as recipient. What reaches the developer from a task is the Assistant's hand-up, or the rule's
  ([Moving up](#moving-up-when-a-message-becomes-the-developers)).
- **Staff never write to staff across tasks.** A reviewer's result goes to its own task's worker and to the
  Assistant. A task that needs another task's work asks the Assistant.
- **A message to the Assistant is the Assistant's.** It raises a Level 1 need, never Level 2. Only the Needs rule
  moves it up (deep-modules.md, "The rule: settings to owner and level").
- **The owner sees the whole company without being pulled in.** Every message in every line above is in
  `messagesOf`, so the chat can show it. Nothing travels on a path the page can't list.

## Three modules, one direction

The communication core is three modules. Each has one interface. They read each other in one direction only.

```
callers ──▶ Delivery ──▶ Needs          (a message that wants something raises a need; closing it clears the need)
               │
               ▼
          Agent state ◀── herdr-core events        (reads nothing above it)
```

| Module | Owns | Never does |
|---|---|---|
| **Delivery** | Every message: its record, its kind, who it is for, getting it there, each recipient's mark, and closing a conversation exactly once | Decide whether something is the developer's (Needs does). Work out whether an agent is busy (Agent state does) |
| **Agent state** | What each agent and each linked machine is doing now, as one word with since when and its cause, fed by herdr-core's events | Send anything. Read the outbox |
| **Needs** | Whether something waits on someone, on whom, and whether it is the developer's: the red dot, the list, the alert (deep-modules.md) | Deliver anything. Read a screen |

**Why Delivery and Agent state are two modules, not one.**

- They hold different kinds of truth. A message is a durable record that must survive a crash. An agent's state is a
  fact of a terminal right now, and after a crash it is read again, not restored.
- Agent state has callers that send nothing: the Start gate, the reviewer watch, the task row's word, Needs' prompt
  source. As part of Delivery, each of them would depend on the outbox to read one word.
- Delivery needs Agent state only for "when to try". The check "may I type now" stays inside Delivery, at the send
  itself, as deep-modules.md already says.
- The deletion test: delete Agent state and its ten predicates reappear in six files. Delete Delivery and its 18 send
  paths reappear. Each earns its keep alone.

**Why Needs stays a third module, and not a part of Delivery.**

- Most messages need nobody: news, answers, marks. A need has no recipients and no marks; a message has no level and
  no owner.
- Many needs are not messages: a hold on a merge, a schedule's stop, a machine that is away.
- The link between them is one rule: **a message whose kind wants something raises a need in the same write that
  records it, and the message that closes it clears the need in the same write** ([G6](#g6-atomic-one-write-or-none)).
  The need's id is the message's id. So the two can't drift, which is how a wait once outlived its work (#702).

**Why not one "communication" module for all three.** Its interface would be as wide as what it hides: sends, marks,
states, levels, owners, alerts. Three small interfaces are each testable with one table.

## Kinds of message

The list is closed. It lives in one JSON file that Python and TypeScript both read, as the Needs rule table does:
[`protocol/kinds.json`](../../protocol/kinds.json). A test fails when code sends a kind the file doesn't name, or a
sender or recipient role the kind doesn't allow. The table below is today's set, as the studies found it;
[The protocol](#the-protocol) types it, maps each kind to its act, and retires `nudge`, `notice` and
`artifact-answer`.

**Role addresses:** `developer`, `assistant:<project>`, `worker:<task>`, `reviewer:<task>`, and `shepherdr` as a
sender only (the tool itself: the scheduler, the service). A project on another machine is
`assistant:<machine>:<project>`.

| Kind | From | To | Wants | Closed by | The developer sees |
|---|---|---|---|---|---|
| `chat` | developer | their Assistant | nothing | n/a | Their own message, with its mark |
| `reply` | Assistant | developer | nothing | n/a | The Assistant's message |
| `question` | worker, reviewer | their Assistant | answer | An `answer`, or "no answer needed" | Quiet line: "<task> asked Shepherdr: …" |
| `answer` | Assistant, developer | The asker, and everyone the question concerned | nothing | n/a | The same line: "… answered: <pick>", with each recipient's mark |
| `hand-up` | Assistant, or the Needs rule on its behalf | developer | answer | The developer's `answer`, or the Assistant taking it back | A card: recommendation first, what each choice changes, room for their own words. Red dot. Alert by their settings |
| `landing` | shepherdr | Assistant, or developer where a switch asks for their yes | answer | The decision, once per thing decided | Quiet line when the Assistant's; a card when theirs |
| `proposal` | Assistant | developer | answer | Approve, Deny or Don't ask again | A card ([Settings](#settings-a-change-a-proposal-and-its-undo)) |
| `prompt` | shepherdr, from an Agent state event | developer, and the Assistant for its recommendation | act, in that agent's own terminal | The prompt leaving that agent's screen | A card that names the agent, why it asks and the recommendation. Red dot. It has no answer buttons, except a Claude Code question its hook carries (#670) |
| `project-ask` | Assistant | another project's Assistant | answer | `done`, `declined` or `withdrawn` ([agentic.md](agentic.md)) | Quiet line in both chats: asked, received, taken, done |
| `hand-in` | worker | its Assistant | nothing, or the developer's Accept where Merge asks for it | Merged, or sent back | The task's card. A red dot only for their own Accept |
| `review-result` | reviewer | its task's worker, and the Assistant | act (the worker fixes or answers) | The worker's next hand-in or reply | Quiet line: "Review round 1: 2 must-fix", opening to the whole text |
| `news` | shepherdr | Assistant | nothing | n/a | Quiet line: a task became ready, merged, failed its checks, was added by another task |
| `heads-up` | shepherdr | worker | act | The fact it names no longer holding (rebased, conflict gone) | Quiet line: "Main moved: <task> told to rebase" |
| `nudge` | shepherdr | worker, reviewer, Assistant | act | The owed step done (a status line, saying ready again, reading a review) | Quiet line, with why |
| `notice` | shepherdr | Any agent | nothing | n/a | Quiet line: "Its question was closed: <how>" |
| `setting` | shepherdr, for the developer or an approved proposal | Every running agent the change applies to | nothing | n/a | One line: what changed, who changed it, each agent's mark |
| `artifact-answer` | developer, on an artifact's page | The agent that made it | nothing | n/a | The page's own "Sent", with its mark |

**Rules the table carries.**

- **`wants` is a property of the kind, never guessed from words.** A worker's status line that ends "I'll tell you
  if it fails" is `news`. It wants nothing and opens no conversation (#702). An agent that needs something says so
  with the typed command for a `question`.
- **Every message that wants something has exactly one way to close, and "no answer needed" is one of them.** An
  Assistant that reads a question and judges it needs no answer closes it with those words, and the asker is told. It
  can't leave it open by saying nothing.
- **`news` never asks.** News that needs a decision is a `question` or a `landing`.
- **A message carries the facts, not a pointer to guess from.** News that a review's rounds are used says "3 of 3
  used" from the record, so an Assistant never tells a task it has one left (feedback 39014cd4bc, d7d95d86d1).
- **Every option of a `question`, `hand-up`, `landing` or `proposal` says what it changes** (#571, promise 5).
- **A `review-result` is recorded as text before anyone is told** (#698, #775, #787). Nobody reads it off a screen. A
  reviewer that ended with no words is recorded as "no result", with the reason, never as passed.
- **The body is never cut silently** ([G8](#g8-whole-or-refused-with-the-limit-said)).

### Moving up: when a message becomes the developer's

A message never changes its recipient on its own. The Needs rule decides the owner, and Delivery follows it.

- A `question` or `landing` raises a need owned by the Assistant (Level 1). Needs' rule moves it to Level 2 when the
  Assistant hands it up, when the project's switches don't let the Assistant settle it (Who decides), when Ask me
  after passed, or when no Assistant is running.
- On that move Delivery makes one `hand-up` to the developer, with id `hand-up:<the question's id>`. It is part of the
  same conversation. Its card carries the question's choices, so a landing question past its deadline has a card
  with choices (feedback 1047549b13).
- **One hand-up can carry several tasks' questions,** when they ask the same thing with the same choices. It is one
  card and one red dot. How its answer closes every question it covers, once, is in
  [G4](#g4-answer-once-delivered-to-everyone-it-concerns), "A hand-up that covers several questions".
- **The Assistant asks the developer with a `hand-up`, never with its CLI's own question tool.** That tool holds the
  Assistant's turn, and every other task's question waits behind it (#756). A `hand-up` is a record; the Assistant
  goes on working.
- **An ask to the developer is always a `hand-up` or a `prompt`, never read off an agent's words.** Today the page
  reads the Assistant's last reply and calls it an ask when a sentence matches a word list
  (`web/shared/plain-ask.ts`). An ordinary reply that said "when something goes up to you" became "asks you" with a
  red dot (feedback d712b176f6). After the rebuild a `reply` wants nothing, whatever its words. An Assistant that
  needs the developer makes a `hand-up`, and no reader works an ask out from text.
- If the Assistant takes a hand-up back, the card goes, the red dot goes, and the line says so. It may only where it
  may now settle every open question the hand-up covers ([G4](#g4-answer-once-delivered-to-everyone-it-concerns),
  `may_settle`).

## What today's traffic showed

Before the protocol, today's messages were counted in cohorts kept apart, never pooled into one denominator: the
worker transcripts of 101 real tasks (this project's and others': status lines, ready, heads-ups, news), a second
sample of 47 tasks (the waits), 15 Assistant transcripts (settings, done news, acknowledgements) and 114 formal
reviews, plus Codex's study of the same traffic. Each count below names its cohort where it is a rate. The
counts are what a day of agents spends; the protocol's budget ([Token rules](#token-rules-only-the-obliged-party-wakes))
is measured against them.

| What happened | Count | Why it cost |
|---|---|---|
| A worker's status line | 1,406 calls, about 14 per task | A turn each, to write words the screen could have worked out |
| Saying ready | about 360 calls, 3.5 per task; 64 "say ready again" | A landing answer, a review round or a CI failure each meant a new ready |
| Waiting with `wait-for` | 124 calls; about 130 timeouts in 47 tasks | A wait ended on a clock, not on its answer, and was started again |
| Main moved, told to rebase | 19 heads-ups, 9 of them to one paused task | Each a turn; a held task got every one |
| GitHub news to a worker | 112 | Each typed as prose, some about checks the worker had already seen |
| "Next:" boilerplate | 49 repeated lines | The same instructions with every message |
| Setting changes typed to an Assistant | about 330, 22 per Assistant per day | Each started a turn that replied nothing |
| "Done" news to an Assistant | about 245: 60 replied nothing, 90 made it re-read the task to learn the outcome | The outcome wasn't in the message |
| "Working again" news | 35 | A fact for the screen, typed into a turn |
| "Stalled" news about the same cause | 47 repeats | No one-per-cause rule |
| Acknowledgements ("got it") | about 11 in 48 exchanges | A receipt that cost a turn on both sides |
| One fact to several Assistants | 1 fact sent to 6 Assistants one by one | No topic: six messages, six turns |
| Permission prompts answered by hand | about 40 | Not typed messages: shown so the protocol never answers them |
| Held, with no sign why | about 25 | A mark without its cause |
| A reviewer's prompt | median 15,000 characters, the largest 47,000 | Brief, vision, diff and rules pasted whole, every round |
| "Not run in my sandbox" | 68 of 114 reviews | The worker had run the check, and nobody passed it on |
| A worker's answer to each finding | about 17 in prose | No field, so the next round re-read everything |
| The "Ask me first" list in a review prompt | 87 times, 64 of them "none" | Pasted when empty |
| A later round finding a new blocker | 15 of 17 later rounds | Round 2 re-reviewed everything instead of the delta |
| Second opinions and decision help | 8 runs, 2 duplicated prompts, all by hand | No kind for asking a read-only helper |
| ask-closed notices | 3 | A notice that a question had closed, for a question nobody should have closed silently |

**What the counts say.** Most of the cost is turns that carry nothing the recipient must act on (settings, done
news, working again, acknowledgements, status lines), the same words sent again (boilerplate, the review packet
every round, ready again), and waits that end on a clock. The protocol's three additions answer exactly these: only
the obliged party wakes, long text travels by reference, and every wait wakes on its event.

## The protocol

The messages of [Kinds of message](#kinds-of-message), typed: one envelope, eight acts, conversations with explicit
moves, and roles as data. Every agent speaks it the same way, whatever its role or harness, so a new role (a
researcher, a planner, an advisor) or a new harness is data and an adapter, never a change to the core. The
reference is [`protocol/`](../../protocol/README.md): the registry `kinds.json`, JSON Schemas for the envelope and
each act, role profiles, fixtures that play whole conversations, and `asyncapi.yaml`, the contract seen from
Delivery. The schemas and fixtures are the source; this section says why each piece exists.

It is built from Codex's research of today's traffic and from industry practice: FIPA ACL's performatives (an act
says what a message does, its content says about what), A2A's task states (submitted, working, input-required,
completed), AsyncAPI 3.1 for the contract, and the Transactional Outbox, which Delivery already is.

### The envelope

Every message, between any two parties, in every harness:

| Field | What it earns |
|---|---|
| `v` | The protocol's version. A receiver refuses a newer one, so two machines on different releases never misread each other |
| `id` | The natural key (G3). The same id with the same contents is the same message; with other contents it is refused |
| `act` | What the message does to a conversation: opens, accepts, closes, changes or takes back. Delivery, the page and the wait read only this to know whether something is open |
| `kind` | Which variant of the act, and so which payload. The closed list in `kinds.json` |
| `from` | The sender, set by the caller check (#750), never by the caller |
| `to` | One or more role addresses |
| `re` | The conversation it acts on; for an opener, the larger one it belongs to (a question under its task). This is what makes a thread |
| `supersedes` | A newer message of the same kind that replaces an older one: a fixed hand-in, the newest heads-up per fact, the newest value per setting |
| `made` | When |
| `body` | Prose, whole, never cut |
| `refs` | Long text by reference: id, revision, title, size and a summary |
| `payload` | The kind's typed fields: options with what each changes, a verdict and its findings, a head and base |

`print`, `marks`, `by` and `closed` are the record's ([The record](#the-record)) and never travel. Nothing else is in
the envelope: a field with no reader was dropped (a status line, an acknowledgement, a priority nobody read).

### The acts

| Act | What it does to a conversation | Kinds |
|---|---|---|
| **inform** | Nothing: a fact or words with no obligation | `chat`, `reply`, `note`, `news`, `setting` |
| **ask** | Opens an obligation to answer | `question`, `hand-up`, `landing`, `proposal`, `prompt` |
| **request** | Opens an obligation to do work | `task`, `review`, `consult`, `project-ask`, `heads-up`, `stall` |
| **accept** | Moves a request to accepted (a task was made for it) | `accepted` |
| **submit** | Opens a candidate for evaluation; a newer one supersedes it | `hand-in` |
| **resolve** | Closes an ask, request or candidate exactly once, with an outcome its kind allows | `answer`, `review-result`, `result` |
| **direct** | Changes running work | `hold`, `resume`, `amend` |
| **withdraw** | Takes one's own open obligation back, with why and what already happened | `withdrawal` |

Each act earns its place by a move no other act makes. `ask` and `request` are two because "agreed" and "done" are two
facts for work and one for an answer. `submit` is apart from `request` because a candidate is superseded, not
answered. `direct` exists because "stay paused" in prose was not enforced (a paused task got 9 heads-ups). Nothing
else is an act: a receipt is a mark, progress is Agent state.

**The set is closed.** A new kind is a row in `kinds.json` and its payload in `schemas/acts/<act>.schema.json`; a new
act needs a move none of these makes, and a change to this section first. A kind is dropped when it has no reader or
moves no conversation; `kinds.json`'s `retired` names what went and where it went.

### Closed sets: enums from one source

The developer's rule (2026-12-01): a set of values code matches is an enum, never a free string anywhere in the
app. Today a card's choices are words, and code matches the words.

- **Each closed set is one enum in the schemas** (`schemas/common.schema.json`, or the kind's act schema):

  | Set | Enum |
  |---|---|
  | Acts | `act` |
  | Kinds | each act schema's `kind`, and `kinds.json` |
  | A card's actions | `action`: approve, deny, dont-ask-again, merge, fix, follow-up, hold, close, send-again, undo |
  | Verdicts | `verdict`: pass, must-fix, no-result |
  | Outcomes | each resolve kind's `outcome` |
  | Recipient marks | `mark` |
  | Agent states | `agent_state` |
  | Conversation states | `conversation_state` |
  | Hold causes, and a hold's until event | `hold_cause`; `until.event` (merged, done, answered) with its subject |
  | Delivery classes | `delivery`: wake, next-turn, screen |
  | Finding levels, dispositions, check results | `level`, `disposition.state`, `check.result` |
  | Refusals, positions | `kinds.json`'s `refusals` and `positions` |

- **A card's option is an action id plus words.** An option carries `id`, `label` (display text only), `changes`
  (its effect) and `action` from the enum. A card the code acts on (a landing, a proposal) must carry an action on
  every option, so a card can carry several commands and code matches the action, never the label. A question's
  own choice ids are the asker's data: code never branches on them, and a pick must be one of them.
- **Code gets them from one source.** The JSON Schemas generate the types in both languages: TypeScript `as const`
  arrays with their unions, Python `Enum`s (and `Literal`s where a type checker wants them), into one generated
  module per language, checked in. CI regenerates and fails on any difference.
- **A rule in `test/test_repo.py` holds it:** a raw string literal compared against one of these sets (an `==`, a
  `switch` case, an `in` list) outside the generated module fails the check. A new value is added to the schema,
  then regenerated, never typed in place.

Turned down: one hand-written constants file per language, which would drift from the schemas the receiver checks;
and labels as ids, which break the moment a card's wording changes.

Built (task A, slice 1): `bin/protocol-gen` writes both modules, and `bin/protocol-gen --check` is CI's drift check.
Each module also carries `protocol/`'s registry, schemas and profiles as data: the installed copies have no
`protocol/` (shepherdr-task travels as a zipapp of `.py` files only), so reading the folder at run time was turned
down. The `test_repo.py` rule (ClosedSets) finds compares by syntax (Python's `ast`, the TypeScript parser) and
covers every file that imports a generated module, tests aside: code still on today's words (1,319 compares of values
like `done` or `ready`, in 229 files) is held by a ratchet: each compare is grandfathered by its enclosing scope and
its own text (a case with its switch's selector) in `test/closed-sets-raw.json`, so removing one never makes room for
another, and one moved to another function or selector counts as new; each rebuild step that moves code onto the enums
writes the file again in the same pull request. Turned down: a count per file and value, which let a removed compare
pay for a new one.
A strict repo-wide rule was turned down for now: it would first need that code rewritten. Turned down: a JSON Schema library. shepherdr-task must
stay a stdlib-only zipapp, so Python needs its own checker anyway; the same small checker in both languages, for the
declared subset the schemas use, gives one behaviour where ajv on one side would give two. The checker sits behind one
function per runtime (`schema_errors`, `schemaErrors`; the rest reads the schemas as data), since the library research
the developer asked for may replace it.

### Today's kinds, mapped to acts

| Today | Act | Kind | What changes |
|---|---|---|---|
| `chat`, `artifact-answer` | inform | `chat` | One kind; an artifact's page is `payload.artifact` |
| `reply` | inform | `reply` | Never an ask, whatever its words |
| Assistant-to-Assistant prose | inform | `note` | Asks nothing; one that needs action is a request |
| `news` | inform | `news` | Carries its outcome (merged, with its summary), so nobody re-reads |
| `setting` | inform | `setting` | Next-turn, newest per key wins |
| `question` | ask | `question` | As today, options with what each changes |
| `hand-up` | ask | `hand-up` | As today; only the developer closes it |
| `landing` | ask | `landing` | Its answer continues the hand-in: nobody says ready again |
| `proposal` | ask | `proposal` | As today |
| `prompt` | ask | `prompt` | Closed by Shepherdr when it leaves the screen, never by a message |
| The brief | request | `task` | The brief by reference, pinned by revision |
| The reviewer's prompt | request | `review` | A packet by reference; round 2 on is a delta |
| Second opinions, decision help | request | `consult` | A kind of its own, for any read-only role |
| `project-ask` | request | `project-ask` | Accepted when it becomes a task there (agentic.md) |
| `heads-up` | request | `heads-up` | Newest per fact; held for a held task |
| Stalled news, `nudge` | request | `stall` | One per cause; closes when the fact ends |
| "Got it, started" | accept | `accepted` | Only where the kind allows it |
| `hand-in` (ready) | submit | `hand-in` | Head, summary, choices made, proof, answers to findings, checks run |
| `answer` | resolve | `answer` | `no-answer-needed` is an outcome |
| `review-result` | resolve | `review-result` | Findings with ids; checks not run; escalations only when there are some |
| Done, declined, merged news, CI failure news | resolve | `result` | Closes the task or hand-in it is about; a CI failure is `sent-back` with the check inline |
| "Stay paused", "continue", "the revised brief replaces the first" | direct | `hold`, `resume`, `amend` | Enforced by Shepherdr's gates, not only words |
| "Superseded, don't merge it" | withdraw | `withdrawal` | Records what already happened |
| `notice`, working-again news, acknowledgements, the status line | none | retired | An ask closes only by a declared act; the rest is Agent state on screen |

### Conversations

A conversation is an opener (an ask, a request or a submit) and every act whose `re` names it. Its state is one of
`open`, `accepted`, `closed`, `withdrawn`, `superseded`, and only these moves exist:

| Move | By | Refused when |
|---|---|---|
| none → open | an ask, request or submit | the sender's position or profile may not send that kind |
| open → accepted | `accepted`, by a recipient | the kind takes no accept (a task runs once made) |
| open or accepted → closed | the first resolve, by whom the kind's `resolve_by` names and `may_settle` allows now | the outcome isn't the kind's; it is already closed (the result names what won); an answer names an older head or base (`stale`) |
| open or accepted → withdrawn | a withdrawal, by whom `withdraw_by` names | it is already closed |
| open → superseded | a newer opener of the same kind by the same sender, naming it in `supersedes` | it is already closed |
| (direct) | a hold, resume or amend on a task | a resume with no hold left; anyone but the hold's sender, the developer, or Shepherdr on the hold's event |

Nothing else closes a conversation: not a later chat message, not a reply's words, not time. Three threads show the
shape; each is a fixture:

- **A question** (`fixtures/question.json`): task → question → answer. A resend is the same message; a second answer
  is refused with what won; an unrelated note closes nothing.
- **A work request** (`fixtures/work-request.json`): project-ask → accepted (a task there) → result with its summary.
  Only the recipient closes it; staff can't ask another project.
- **A review** (`fixtures/review.json`): task → hand-in → review round 1 (by reference) → must-fix → a new hand-in
  that supersedes the first, answering each finding → round 2 (a delta) → pass → landing → answer → result merged →
  task done. The worker says ready once per candidate, never again for a landing or a round.

### Role profiles

A role is a profile (`protocol/roles/*.json`): its position, its scope (one per project or one per task), whether it
writes code, which kinds it sends and receives, and what it subscribes to beyond what is addressed to it. The four
built in are `assistant`, `worker`, `reviewer` and `helper`.

- **Adding a role is one file.** `fixtures/researcher.json` adds a researcher with no change to any kind, schema or
  core rule; it asks its Assistant, answers a consult with a report by reference, and is refused the developer's yes.
  `fixtures/advisor.json` adds an advisor any harness can fill, asked for a second opinion in one consult thread.
  How several advisors and a judge would work in rounds is its own feature, later: the protocol only has to be open
  to it, and these two fixtures show it is.
- **Positions, not roles, carry authority.** There are four: the developer, Shepherdr, the Assistant (one per
  project, only the built-in profile) and staff (every other role). A profile can't claim the developer, Shepherdr or
  the Assistant's position, and a staff profile can't list a kind only the Assistant or Shepherdr sends (hand-up,
  proposal, landing, prompt, setting, hold, resume, amend). The contract refuses such a profile from the registry
  alone (a kind's `from` must name the profile's position), so a new or retired kind changes the rule in one place;
  `role.schema.json` only checks the profile's shape.
- **One writer per task.** Only a profile with `writes: code` changes the task's work; every other role on it is
  read-only.

### Authority

- **`from` is the caller,** from the caller check (#750). No field, profile or relayed words can claim another
  party's.
- **Staff never writes to the developer,** whatever the kind; what reaches the developer from a task is its
  Assistant's hand-up or the Needs rule's. Staff writes to staff only inside its own task.
- **The developer's yes is the developer's.** A hand-up or proposal closes only on the developer's own resolve, and
  a question or landing that Who decides reserves for them closes only so (`may_settle`, worked out at the moment).
  No role can grant itself that: the researcher and advisor fixtures are each refused it, and so is the Assistant on
  a hand-up.
- **Shepherdr's gates read the acts.** A hold stops the scheduler starting work and holds wake messages; an amend
  makes a hand-in on an older brief revision unable to land; a landing answer lands only its exact head and base.

### Events first

Delivery wakes on events, never on a timer. Every act's record write is itself an event (`asyncapi.yaml`'s `events`
channel) that wakes Delivery, every wait on that conversation, and the page at once; herdr-core's agent events wake
held messages ([G5](#g5-instant-events-wake-every-send)). The periodic sweep is only a safety net: it counts each
miss it finds, and a count above zero is a bug to fix, never the way something is noticed. A wait by id returns on its
conversation's event; it returns "still open" only before its harness's own command limit, and is started again
without a timeout being shown as one.

### Token rules: only the obliged party wakes

Every kind has a delivery class in `kinds.json`, and the class decides what enters an agent's context:

| Class | What it does | Kinds |
|---|---|---|
| **wake** | May start a turn: typed when the agent rests, held while it works or while its task is held, sent on the event that ends the hold | `chat`, `question`, `landing`, `task`, `review`, `consult`, `project-ask`, `heads-up`, a `stall` from a fact (an agent resting with an open conversation it must act on), the directs, and a resolve to the party it obliges |
| **next-turn** | Never starts a turn: rides, coalesced, on the next message typed to the agent or on the output of its next `shepherdr-task` command | `note`, `news`, `setting`, `prompt` (to the Assistant), `accepted`, `hand-in`, `withdrawal`, and a resolve to everyone else |
| **screen** | Never enters an agent's context | `reply`, `hand-up`, `proposal`. A stall raised by a limit is no message at all: it is a need shown on screen, and nothing is queued for any agent (decision 4) |

- **A filter before any context.** A message reaches an agent only if it is addressed to it, its role receives that
  kind, and it is in the agent's scope, or the agent's profile subscribes to it. Everything else stays on screen.
- **Only the obliged party wakes.** A resolve wakes the party its conversation's `wakes` rule names, on the outcomes
  it names (a must-fix wakes the worker; a pass doesn't); copies are next-turn.
- **Coalesce.** Next-turn messages wait together and the newest per `coalesce` key wins: one setting value per key,
  one heads-up per fact, one stall per cause. A superseded one is never typed.
- **References.** A body or file over 2,000 characters travels as a reference: its id, revision, title, size and a
  300-character summary, read whole with one command when needed. A review round 1 sends its brief, vision and diff
  by reference with at most 4,000 characters inline; a later round sends only the diff since the head the last round
  read, the prior findings with the worker's answer to each, and the checks the worker ran.
- **Empty is omitted.** An escalation list with nothing on it, a "Next:" block the agent already has: not sent.

**Built ahead of Delivery** (dmalis/shepherdr#1143), for a space's Assistant: its task news and setting notices.
`news.rides()` is the one list of what waits (working-again, a wait Shepherdr handles, a done with nothing unproven or
found; setting notices too); every other line wakes. What waits goes, older first, with the next typed batch, or with
any other turn through the Assistant's `UserPromptSubmit` hook (`shepherdr-task _held-news`); only a newer line of the
same task replaces it. An Assistant without the hook (Codex, one started before, one on another machine) is told at
once (a Codex Assistant too: giving it the same prompt hook is a follow-up, and the measured spend was Claude's). A line leaves
the wait only once the hook's answer is written out, and a setting whose delivery claim a save refused never holds the
rest back. Chosen: the hook; turned down: waiting for the next news alone, which would leave an Assistant on an old setting
when the developer writes to it. Delivery's next-turn class takes this over.

**The budget.** Task G's test replays a recorded day of traffic (and the fixtures) through the filter and counts, per
task and per Assistant day, before and after. Each line is checked once the task that builds its fix has landed (the
last column), and from then on it fails when the line goes over; a line whose task hasn't landed is reported, not
failed, so G never waits on K or O:

| Measure | Today (cohort) | Budget | Checked from |
|---|---|---|---|
| Turns a worker spends on its status line | about 14 per task (101 tasks) | 0: Agent state shows it (decision 9) | B |
| Ready per candidate | not counted per candidate yet: G counts it first; by task, 3.5 ready calls per task and 64 "again" (101 tasks) | 1 hand-in per candidate, 0 again | L |
| Waits ended by a timeout | about 130 (47 tasks) | 0 shown as a timeout | F |
| Heads-ups typed to a held task | 9 to one task (101 tasks) | 0 until it resumes, then the newest per fact | J |
| Turns an Assistant spends on settings | about 22 per day (15 Assistant transcripts) | 0 (decision 8) | O |
| Re-reads to learn a task's outcome | 90 (15 Assistant transcripts) | 0: the result carries it | I |
| Working-again, acknowledgements, ask-closed | 35, about 11, 3 | 0 | G |
| Stalls about one cause | 47 repeats | 1 | I |
| One fact to several Assistants | 6 messages | 1, to a topic | I |
| A review prompt's inline characters | median 15,000, max 47,000 (114 reviews) | at most 4,000; later rounds a delta | K |

### Harness adapters

No act depends on one harness. Every act is sent by a shell command and received as typed text, so any agent that
runs commands and reads its terminal speaks the protocol. One adapter per harness answers five questions; hooks, MCP
and a harness's question tool are only optional speed-ups on top.

| | Claude Code | Codex | pi, opencode |
|---|---|---|---|
| **start** | herdr-core's `first_message` | the same | the same |
| **type in** | `terminal.send` with `--if idle`, under the harness's paste limit; over it, a reference | the same | the same |
| **taken** | evidence 2: the message id in its session log (JSONL) | evidence 2: the id in its rollout log (JSONL) | evidence 1 and 3 only, until a log is proven |
| **prompts** | which of its screens herdr-core reports as blocked: filled by task B on real agents | the same | not known: held until proven ([G9](#g9-the-developers-protections-hold-at-every-send)) |
| **wait limit** | its shell tool's limit (2 minutes by default, 10 at most) | its command limit, read from its config | not known |

The typed form is the same for every harness and every model: a header line, the payload's typed fields, one line
per reference, then the body.

- **`<fields>`** holds the payload exactly as its schema has it, as one line of compact JSON: option ids, the pick,
  a head and base, a round, finding ids and levels, an artifact's version. The adapter never turns a field into
  prose, so what the agent acts on is the value the receiver checked, and an answer names it back the same way.
- **`<ref>`** is one line per reference: its id, pinned `rev`, size, title and summary. The agent reads it whole
  with `shepherdr-task read <id>@<rev>`, and a ref at a rev it has read is skipped.
- **The body** is prose for the model, never cut. Nothing the receiver must act on is only in the body.

A question, a work request and a review round:

```
<shepherdr-msg id="question:SHOP-7:1" act="ask" kind="question" from="worker:SHOP-7" re="task:SHOP-7">
<fields>{"title":"Which session library?","recommended":"keep","options":[{"id":"keep","label":"Keep the current one","changes":"Two lines change"},{"id":"swap","label":"Swap it","changes":"Every login test changes"}]}</fields>
The current one already handles refresh; swapping is only worth it for the new SSO.
</shepherdr-msg>

<shepherdr-msg id="project-ask:shop:3" act="request" kind="project-ask" from="assistant:shop">
<fields>{"title":"Add a prices endpoint with tax","due":"before SHOP-9 lands"}</fields>
<ref id="ask:shop:3" rev="3c3c3c3c" size="2400">Prices endpoint: what the shop needs — the fields, the cache rule, two examples</ref>
The shop's cart needs prices with tax from the API.
</shepherdr-msg>

<shepherdr-msg id="review:SHOP-8:2:1" act="request" kind="review" from="shepherdr" re="hand-in:SHOP-8:5d6e7f8">
<fields>{"round":2,"rounds_max":2,"slot":1,"head":"5d6e7f8","base":"9f8e7d6","since":"1a2b3c4","must_fix":"blocker","prior":[{"finding":"F1","disposition":{"finding":"F1","state":"fixed","test":"web/cart/total.test.ts"}}]}</fields>
<ref id="diff:SHOP-8:1a2b3c4..5d6e7f8" rev="d1ff0002" size="900">1a2b3c4..5d6e7f8, 1 file — the delta since round 1</ref>
<ref id="brief:SHOP-8" rev="b7e1c0de" size="2900">Show the order total with tax: brief — already read in round 1</ref>
Round 2: check F1's fix and the delta only.
</shepherdr-msg>
```

The `<fields>` line counts toward the inline budget; a payload over the inline limit goes as a ref like any long
text. Task E compares the typed form with today's prose on the fixtures' messages before it replaces them.

**A new role speaks with no new command:** `shepherdr-task send <kind> --to <address> --re <id>` with the payload in
a file. Today's commands (`ask`, `answer`, `ready`) become its thin wrappers, so a role added as data uses the same
door.

## Events: what an agent or a machine is doing

Agent state gives one word per agent, with since when and its cause. It is fed by herdr-core's event stream, never
by reading screens on a timer.

| State | Means | From herdr-core | On screen |
|---|---|---|---|
| **starting** | It has not taken its first message yet | A live terminal whose `first_message` is not `started`, or whose `turn` is 0 with a launch task | Starting, since when, cause "launching" |
| **working** | It is in a turn | `status.state = working` | Working |
| **asking** | It waits on someone. Its `kind` says on what: `question` (a card), `permission`, `sign-in`, `trust` (a start screen), `menu` (its own menu) | `status.state = blocked` with `kind = permission, question or auth`. For a prompt the agent doesn't report, the screen read today's `service/screens.ts` and `news.screen_asks` do, kept behind this one call | A card for the developer when the kind is theirs ([Kinds](#kinds-of-message), `prompt`) |
| **resting** | Its turn ended and nothing of its own is open | `status.state = idle or done` after `turn` went up | Resting, or what it waits for |
| **gone** | No agent is there | `state = finished` with its `reason`, a `lost` event, or a foreground that is a shell | Agent stopped, with the reason herdr-core gave |

**Machines** have their own word from herdr-core's `machine.list`: connected, connecting, needs sign-in or
unreachable, each with since when and why.

**Rules.**

- **Idle before the first turn is starting, never resting** (#444, #354, #257). herdr-core 0.1.22's wait already
  counts a child with a sent launch task as working until its turn passes that delivery. Agent state gives the same
  answer to every caller.
- **A start screen is `asking` with kind `trust`,** from the first event that shows it (#285, #346, #560, feedback
  09c962e817). It raises its `prompt` at once. Nothing waits 90 seconds to notice.
- **`done` and `idle` are both resting** (feedback ef59c9f004).
- **One list of a task's agents.** Worker, reviewers and helpers come from one read, by label, so no check skips a
  reviewer (feedback 8f54e1fcf7).
- **An agent's state is never restored from a file.** After a restart the subscription's first answer is a snapshot
  of every terminal, and states are worked out from it.
- **A lost event stream is itself a state.** herdr-core sends a heartbeat every 15 seconds. When heartbeats stop,
  every agent on that link shows "not known since …", never its last word as if it were live (promise 1).

## How Shepherdr reacts

The developer's words, the goal of this part:

> When we are wiring this into Shepherdr, reactivity is my goal… Just make sure it's up to modern approaches, how
> the system then uses this communication framework the best and in the most efficient way. By industry standards.

Simple to maintain, reliable, no agent tokens wasted, any harness. Codex answered in two rounds, with an
independent second answer between them, and the two converged. The second round is the decision; the first round
and the independent answer are its reasons. File names in this part are main's at `ad72f4188`.

**Today is half reactive already.** The page gets snapshots, patches and chat updates over its WebSocket
(`service/live.ts`), and the service already subscribes to herdr-core's events (`service/hub.ts`,
`service/hc/client.ts`). Most of the delay is before that: the service and the scheduler find changes by looking
again every few seconds ([What polls today](#what-polls-today-and-what-wakes-it-after)). What is missing is not a
technology. It is one rule and one small store.

### The rule: state is the truth, a change wakes whoever can act on it

- **Each record's current state is the truth.** A wake is a hint. Whoever is woken reads the record as it is now,
  decides and acts, written so that running twice or running late is harmless. A lost or doubled wake then costs
  time, never correctness.
- **One writer per record.** Each record has one owning module, and only it writes. Everyone else reads, or asks
  the owner through its interface (AGENTS.md, "One module per shared concern").

  | Record | Its writer | Where it lives |
  |---|---|---|
  | Conversations, their Needs rows, envelopes, recipient marks, the change log | Delivery, with Needs' rule for the rows | The conversation store: SQLite, one per owning machine ([below](#the-conversation-store-sqlite-for-one-aggregate-only)) |
  | Tasks | The task store (`store.py`) | The task list's JSON, with its confirmed save, revision and operation id, as today |
  | Review rounds and their evidence | The Review ledger | Its record on the task, as today |
  | Settings, their change journal and its debt to Delivery | Settings | The settings file and its own record, under the file's lock (deep-modules.md) |
  | Needs that no conversation raised (holds, machine warnings) | Needs | `t["needs"]` and `needs.json`, as deep-modules.md has them |
  | Terminals, agents, links between machines | herdr-core | herdr-core |
  | Pull requests and checks | GitHub | GitHub, read by one observer ([What stays polled](#what-stays-polled-on-purpose)) |

- **A message another owner's record owes is that owner's debt until Delivery has it.** A review result (the
  Review ledger), a landing decision (the Merge gate) and a setting change (Settings) are committed in their
  owner's record first, and that record names the message id it owes (the ids of
  [Ids that another module owns](#ids-that-another-module-owns)). The owner then calls `deliver` with that id. A
  crash between the two leaves a record whose owed id has no envelope in the conversation store: the owner finds
  it at its next read and at the sweep, and hands it to `deliver` again under the same id and print, so it is
  delivered once (G3). Delivery keeps no copy of the owner's record and recovers nothing from its own rows. Settings
  already works this way ([Settings](#settings-a-change-a-proposal-and-its-undo)); rows 9, 10 and 13 prove it for
  each owner. A landing's replay is toward the gate's current pair only, never step by step
  ([Ids that another module owns](#ids-that-another-module-owns)).
- **An authority switch and a settle share one boundary: the conversation store's write lock.** `may_settle`
  reads Who decides and the landing switches, which are Settings', and `settle` commits in the conversation store.
  So for those keys only (the authority keys), Settings' `change` takes the conversation store's write lock first
  (`BEGIN IMMEDIATE`), then saves its record line and the settings file under the file's own lock, writes the key's
  new value and revision into the store as its copy, and commits. The lock order is always the store's, then the
  file's; `settle` never takes the file's lock.
  - `settle` runs `may_settle` inside its own write transaction, on the store's copy, and first compares the copy's
    revision with the one in Settings' record (read without its lock: the file is replaced whole). A record newer
    than the copy means a change was saved and its copy never committed (a crash between the two): the settle is
    refused, "a setting is being applied", and Settings' next read writes the copy.
  - SQLite runs one writer at a time, so a revocation's save waits for a settle that holds the lock, and a settle
    waits for a save in progress. A settle commits either wholly before the revocation is saved, or after it under
    the new value, or is refused. **From the moment the revocation is saved, no settle goes through under the old
    switch:** "enforced at save" holds for the authority keys as for every other.
  - **The boundary for these keys comes before settlement is switched on** (rebuild.md, layer 10): every writer of
    the authority keys goes through it, the settings sync included, and the receiving machine fences an older
    peer's raw whole-file write. Row 13 (layer 17) extends the same `change` to every other key.

- **Not event sourcing.** The records are the truth, and the log beside them is only for waking and catching up.
  Throw the log away and the product still works: that is the test that it is a hint. Event sourcing as the system
  of record would replay terminal sends and GitHub calls, make old code understand old events, and is hard to
  retrofit (Fowler; Microsoft's pattern page). Nothing here needs time travel.
- **At least once, never "exactly once".** Every wake can come twice. What makes an effect happen once is its id
  and the owner's record of it (G3), never the wake.

### The change log: pointers, committed with the change

- **Every write to the conversation store appends one row per change, in the same transaction:** `seq` (a counter
  per owning machine), the change's `kind`, its `subject` (the record's id) and the record's `revision`. The origin
  is the stream it came from. The row carries no payload: a reader loads the current record.
- **Why no payload.** A fat row is a second copy of the state, which drifts, and needs a schema of its own at every
  replay. A pointer can't disagree with its record.
- **A deletion is said, never inferred:** an explicit invalidation row, or a snapshot reset for the readers.
- **A burst coalesces by subject.** Five hundred changes to one conversation are one re-read. A reader's cursor
  moves only after the whole range it scanned is covered, so coalescing never skips a subject.
- **The log is bounded:** 7 days or 100,000 rows per origin, whichever comes first. A reader whose cursor is older
  gets "reset": a consistent snapshot with its `seq`, then reads forward (Linear's delta sync, Electric's
  must-refetch).
- **Message delivery never depends on the log's retention.** Envelopes, review evidence and receipts stay in their
  owning records. A peer replays pending envelopes and unacknowledged receipts from those records even after the
  log rolled over ([Other machines](#other-machines)).

### The conversation store: SQLite for one aggregate only

- **SQLite holds the conversation aggregate:** conversations, their Needs rows, envelopes, recipient marks and the
  change log, together. An answer, its conversation's close, its cleared need and every recipient's mark are one
  transaction ([G6](#g6-atomic-one-write-or-none)). The same transaction covers a hand-up over several tasks.
- **It starts with one flow:** one question, its answer, one recipient, proven with a real write and a real reader
  (row 5 of the [Build order](#build-order)) before anything else moves into it.
- **Every other record keeps its revisioned file until an invariant needs a transaction.** Task JSON already has
  a confirmed save, a revision and an operation id; a directory watch and a revision check are enough to refresh a
  view of it. A record moves into a transaction only when two of its changes must land together and a crash
  between them would show the developer something false; that move is its own row of work, with that crash as its
  test.
- **Turned down, and why:**
  - *An append-only log file beside the task JSON, under the same lock.* A crash between replacing the file and
    appending leaves a change nobody hears of, or a log row for a change that was never saved. Where a reader can
    recover by rereading the file, the revision already does the job.
  - *The outbox inside one project JSON file.* Atomic, but that file then carries every conversation's history and
    a growing set of marks.
  - *One database for everything at once.* It moves every writer in one cutover, and no invariant asks for it.
  - *A broker (NATS JetStream).* Its per-subject sequences, acknowledgements and bounded consumers are the model for
    peer delivery here, but it is one more daemon to install, secure and upgrade on every machine, for a few
    machines that are already linked.
- **A conversation has one owning machine.** Peers receive durable copies and send their marks back on their own.
  A database file is never shared between machines or over a network filesystem (SQLite's own rule for WAL).
- **Python has the one repository and the one schema migrator** (in `shepherdr_task`). `shepherdr-task` commands
  work with the service stopped. Transactions are short; each change is applied with a revision check; terminal,
  peer and GitHub calls happen outside a transaction, never inside one.
- **SQLite's ordinary rollback journal first.** WAL is revisited only if measured readers wait on the writer.
- **Cutover by import.** Open records of today's stores are imported by id before their old writer is cut over,
  and an import stopped half way can run again and changes nothing the second time.

**How the Bun service reaches the store: one rule, decided by a measurement.**

- **First way, round two's:** the service reaches the store through the task-command bridge: it runs a
  `shepherdr-task` command as a child process (through `service/spawn.ts`), for reads and for changes. One
  language touches the database.
- **Second way:** the service opens the same database read-only with `bun:sqlite`
  (`new Database(path, { readonly: true })`) and reads through one read module. Every change still goes through
  Python, the one writer. The read module checks the schema version the migrator wrote (`PRAGMA user_version`) and
  falls back to the bridge on any mismatch. A read can meet a commit in progress, so it sets a busy timeout, and
  the rollback journal's reader waits are measured.
- **The rule that decides:** row 1 measures the bridge. A scratch command started the way the bridge starts one (a
  fresh `shepherdr-task` process) reads the changed rows from a scratch database of a real day's size, and the
  rest of the path (wake, patch over the socket, render) is measured with it. **If that path's p95 from commit to
  render is within 250 ms on the serving machine, the bridge stays. If it is over, the service reads directly, and
  Python stays the one writer.** Row 11 measures the real flow again and applies the same rule. Under neither way
  does Bun write.

### Wake, then drain from a cursor

- **After a commit the writer wakes whoever can act on it:** in-process at once, and other processes on the same
  machine through one local wake. The pattern exists already: `start_after.py`'s wake file, which the scheduler's
  sleep watches. SQLite's own hooks belong to one connection and can't wake another process.
- **A woken reader drains from its last cursor:** it reads every log row after its `seq`, re-reads each subject
  once, acts, and only then moves its cursor. A wake that never arrived costs latency until the next wake or the
  sweep, never a lost change.
- **Startup, a reconnect, a watch that overflowed, or herdr-core's `missed`** reconcile the affected records at
  once, from a snapshot, before anything waits for a wake.
- **Across machines** the same contract runs over herdr-core's links: a cursor per origin, pushed, or pulled where
  only the receiver can open the link ([Other machines](#other-machines)). herdr-core's document notices are an
  optional wake until slice 12 proves them across links.

### The safety sweep

- **One keyed sweep every 5 minutes, jittered,** per module that owns records. It reconciles each open subject
  against its record: a held mark whose cause ended, an effect a wake should have started, a need whose closing
  fact holds.
- **Every repair is counted, and the count is visible** in diagnostics, per module. A count above zero is a
  missed wake: a bug to find, never the way something is noticed. A day's replay with no dropped wake shows 0.
- **The scheduler's 15-second round becomes this sweep,** as [G5](#g5-instant-events-wake-every-send) says. Its
  wake-file nap stays as the local wake.
- **The sweep also reads the clock, for display only** ([G7](#g7-never-stuck-unseen)): blocks, exits and
  disconnects show on their first signal; silence gets an age and, past its limit, "cause unknown". A limit never
  resends, closes or stops anything. Late after (was Ask me after) only marks a question late and nudges its
  Assistant once (decision 4, changed by #883); no clock moves a question to the developer.

### What polls today, and what wakes it after

Round one's inventory, by code, at `ad72f4188`: the nominal wait for the next look, before command time, busy
rounds or throttling. Each row goes when its replacement is proven; the peripheral ones only where row 1's
baseline shows a delay a person would feel.

| What waits | How often it looks today | What wakes it after |
|---|---|---|
| Task starts, schedules and event triggers, review completion, news, stopped agents, cleanup | The Python scheduler every 15 s, with a 500 ms look for its wake file; the service's tick every 15 s and 2 s after a task-agent change (`automations.py`, `start_after.py`, `service/jobs.ts`) | Task commits, Agent state events, a child's exit and schedule deadlines, reconciled by key. The 15 s round becomes the sweep |
| An agent's or reviewer's start, prompts, exit, session discovery | Start screens and sign-in every 2.5 s (`service/watch.ts`); a per-agent watcher every 5 s (`automations.py`); a 5 min freeze limit (`reviewers.py`); shell attach in 100 ms steps (`service/shells.ts`) | herdr-core's status, turn, foreground and exit events. An output change triggers one targeted screen read, only for a prompt the harness can't report. A watch on the session-log folder, on its own machine |
| `wait-for` on a question or a helper | Questions reread every 2 s and another task's key every 5 s (`ask_wait.py`, `task_wait.py`), each pause an `hc wait` on the caller's own terminal that a message ends at once (`helper_wait.pause`); helpers re-arm 2 s after startup idle or a prompt (`helper_wait.py`); a message to the caller ends any of them as why "message" (exit 3); briefs ask for one 540 s command with a 10-minute time limit (#1144) | A subscription by conversation or review-attempt id. A command returns "still open" only at its harness's own limit, and the wait stays live |
| Held sends and first messages | Held sends 1 s, an Assistant on an offline machine 15 s, first idle 2 s, a revived Assistant 500 ms, send settling 400 ms per look (`service/actions.ts`, `core/send.js`) | Delivery, woken when the hold's cause changes. herdr-core checks eligibility at the moment of typing |
| Hook questions and chat logs | The hook every 300 ms (`hooks/ask-hook.sh`); its receipt in 50 ms steps; local requests every 4 s beside a watch, remote every 3 s, machine discovery every 6 s (`service/asks.ts`); followed chats every 1 s (`service/chats.ts`); plain asks at 2 and 6 s (`service/plain-ask.ts`) | The hook's request and answer as a conversation, woken by its commit. Log watches for chats. Typed asks instead of plain ones |
| Task lists, repository facts, remote jobs | The model every 10 s with a page, 2 min without (`service/model.ts`); git facts after 60 s; home every 60 s (`home.py`); remote job results 200 ms to 1 s (`link.py`) | Owner commits; a `.git` watch on the owning machine; a durable job-completion record |
| Settings, the serving host, secrets, saves | The settings keeper and its sync every 5 s; the remote app store 3 s; host 15 s; secrets 15 and 3 s, cleanup 5 s; remote saves 30 s (`service/settings-keeper.ts`, `sync.ts`, `store.ts`, `host.ts`, `secrets.ts`, `main.ts`) | Settings' revisions, herdr-core's document notices, a terminal's exit, versioned save receipts |
| Artifacts, Feedback, stalls, Triage | Artifacts 15 s beside a watch; Feedback 3 s local, 30 s remote; stalls 30 s while watched; Triage 2 min (`service/artifacts.ts`, `feedback.ts`, `stalls.ts`, `main.ts`) | Publish and edit commits; Agent state and progress deadlines |
| The page's own refreshes | The outbox recheck 30 s (`web/src/send.ts`), the expiry pass 2 s, held artifact answers 20 s, shell output 3 s, the MCP view 2 s | Pushed marks, output and view readiness, where the baseline shows the delay matters |

### What stays polled, on purpose

| What | How often | Why it stays |
|---|---|---|
| The safety sweep | Every 5 min, jittered | It finds missed wakes and counts them. Without it "instant" becomes "instant, and sometimes never" |
| An older peer that only answers request and response | Every 15 s while connected, idle or not | The only way to find its first new row and a final receipt that was lost |
| Pull requests and checks | One budgeted GitHub observer for active pull requests, today's 1 to 3 min, longer under budget pressure (`tick.py`) | A machine has no stable inbound address, and webhook deliveries fail and need recovery anyway. One observer replaces each module's own reads. A merge verifies the head, base and checks fresh, whatever the observer saw. Webhooks come only when a measured delay matters |
| Capacity, provider limits, reach and tailnet checks | As today (`service/machines.ts`, the reach map, the tailnet check) | Their source only answers questions. A machine that went away sends nothing |
| A screen read for a prompt | Targeted and bounded, on an output change, never on a timer alone | Only for a harness that can't report the prompt. A screen read never authorizes typing ([G9](#g9-the-developers-protections-hold-at-every-send)) |
| Thumbnails, the microphone level | Only while their view or session is open | Sampling a live picture or sound is the feature |
| Heartbeats and reconnect backoff | herdr-core's 15 s; the page's link ping (`web/src/link.ts`) | Only a heartbeat can tell a silent link from a quiet one. It feeds a shown state and decides nothing |
| Deadlines | One timer at the deadline: schedules, snoozes, an age on screen, Late after | Time itself is the event |

### The page: the WebSocket stays

- **The page keeps its one WebSocket,** and gains revisioned patches and resume for the view it has open. Each
  patch names the revision it builds on. On a reconnect the page sends its last revision; the service sends what
  changed since, or, when that base is gone or the page's subscription changed, a fresh snapshot with its revision,
  and goes on from there.
- **A slow tab gets a bounded buffer.** Past it, that tab is reset to a snapshot; the service never waits on a
  page, and other tabs stay current.
- **Why not server-sent events.** Their reconnect and `Last-Event-ID` are good for a new one-way feed. Here the
  socket also carries the page's own messages: which chats it watches, whether it is on screen, where the developer
  is, and its "resync" when a patch base is missing (`service/live.ts`). Moving to SSE would add a second
  connection, or move those to HTTP, for a resume the socket can carry itself.
- **The target:** 250 ms p95 from a commit to the page's render, locally (row 11). The developer's own tap is drawn
  before any answer comes back ([On screen](#on-screen)).

### Delivery: the only way into an agent's context

- **A log row wakes a module, never an agent.** Only the module that owns the change decides that it earns a
  message, and only Delivery puts a message in front of an agent.
- **Delivery checks, at the send:** the sender from the caller check, its live authority
  ([Authority](#authority)), and an explicit recipient, role, or a topic the recipient's profile may subscribe to.
- **Its class decides what the agent spends** ([Token rules](#token-rules-only-the-obliged-party-wakes)): `wake`
  starts a turn only when the agent may take one; `next-turn` coalesces and rides on the next turn or command;
  `screen` never enters a context.
- **No courtesy turns.** Acknowledgements, status narration and passive facts take no model turn: a receipt is a
  mark, progress is Agent state.
- **A setting takes effect in the tool when it is committed.** Each agent it applies to gets the newest value that
  applies to it, on its next turn (decisions 5 and 8).

### Each harness adapter declares its signals

A harness adapter ([Harness adapters](#harness-adapters)) declares which of these signals it can supply, and from
where (a herdr-core event, the agent's session log, a hook, a screen read). Row 4 records them on real agents:
Claude Code, Codex, pi and opencode.

| Signal | What it feeds | Without it |
|---|---|---|
| Startup | Starting, and its limit | Starting until the first evidence of a turn |
| Safe input | Whether a `wake` may be typed now | The message is `held`, "not safe to type there": shown as Not yet confirmed, with that cause |
| A prompt opening and clearing | The `prompt` card, and the hold on every send | A targeted screen read on output change may raise a card; it never clears a send |
| Turn progress | Agent state's `progress`, and the quiet limit | "No progress since …" can't be shown sooner than the session log or output shows it |
| Exit | gone, with its reason | herdr-core's `finished` and `lost` still give it |
| Session identity | Which log is evidence 2, and whether it covers a try | Only evidence 1 and 3 count; a message stays Not yet confirmed until one comes |

- **Every adapter sends through Delivery's one herdr-core send path,** with eligibility checked at the moment of
  typing.
- **Taken needs evidence tied to that try** ([The marks](#the-marks)): herdr-core says this send started the turn,
  the agent's input log holds this envelope's id, or a typed command cites it. An unrelated later turn proves
  nothing.
- **A harness with only some signals still runs.** It shows its status, and where it can't take a message safely
  the message stays Not yet confirmed, with why, and Delivery types it once the harness reports safe input or the
  sweep finds it eligible. Nobody is asked to carry it: the Assistant may offer the text to copy as an option on the
  mark, and a copy marks nothing taken. If eligibility can't be established the mark is Not yet confirmed, with that
  cause; if a try's result can't be proven, Not yet confirmed, with the marks' rules for a retry.

### Targets

Proposed p95 targets for eligible work on healthy links, measured on throwaway setups (row 1 takes the before
numbers): commit to the page's render **250 ms** locally; commit to a peer's receipt **1 s**. Durable commit, the
delivery attempt, the receipt and the render are measured apart, so a miss names its step. Each row also counts
idle reads, agent turns and sweep repairs, before and after.

### Industry practice for reacting

| Practice | Source | What we take | What we leave |
|---|---|---|---|
| A controller watches, queues the key, reconciles current state toward desired; after an expired watch, list again and restart at the new version | Kubernetes: controllers (kubernetes.io/docs/concepts/architecture/controller), client-go's architecture, API concepts on list and watch | Wakes by key, re-read the state, a snapshot and its version on a gap, the sweep | The API server, etcd and leader election |
| Write the message in the same transaction as the change; a relay may send twice, so consumers are idempotent | Transactional outbox: AWS Prescriptive Guidance, microservices.io | The log row and the outbox in the change's transaction | A separate relay process; Debezium's change data capture, for a system that must tail a database it doesn't control |
| Event sourcing pays when history must rebuild state; it is costly to replay and to retrofit | Martin Fowler, "Event Sourcing"; Microsoft's Event Sourcing pattern | State with a change feed | The log as the system of record |
| Persisted intent, resumable steps, idempotent effects | Temporal: durable execution, activity definitions | Effects once per id; a gate's intent recorded before its effect | A workflow server and deterministic replay |
| A client cursor, deltas since it, a full bootstrap on a gap; a server poke; offset-based shapes with a must-refetch | Linear's delta sync post (linear.app/now/rebuilding-delta-sync-read-path); Replicache's "How it works"; Zero; Electric's HTTP API | The cursor, "since N", the reset to a snapshot, the poke as a wake | A general replicated data layer; offline edits to shared authority (starts, approvals, merges) |
| WAL lets readers run beside one writer, on one host; hooks are per connection | SQLite: WAL (sqlite.org/wal.html), `update_hook` and `wal_hook` | One store per machine, the wake as our own signal | WAL before it is measured; a file across machines |
| SSE reconnects and sends `Last-Event-ID`; WebSockets carry both ways | WHATWG HTML, server-sent events; the WebSocket standard | Resume by revision, on the socket we have | A second connection |
| Per-subject sequences, acknowledgements, bounded consumers | NATS JetStream consumers (docs.nats.io) | The semantics for peer delivery | The broker |
| Watch files where they live; runners dial out for work and report progress apart; streaming dispatch with a polling fallback | VS Code's file-watcher internals; GitHub Actions runner (its broker listener and job server queue); Buildkite's job dispatch | Source-local watches, outbound links, progress apart from messages | Nothing |
| Webhook deliveries fail and need redelivery; `gh run watch` itself polls | GitHub: handling failed webhook deliveries; the `gh run watch` manual | One budgeted observer, verified fresh at merge | Webhooks before a measured need |

**Where the three answers differed, and what was settled:**

- *SSE for the page* (the independent answer) against *keep the WebSocket* (both of Codex's rounds): kept, above.
- *One SQLite database for every record* (round one) against *SQLite for the conversation aggregate only*
  (round two): only the aggregate, until an invariant needs more.
- *Python writes through the service's API* (the independent answer) against *Python is the writer, Bun reaches it
  through the bridge* (round two): Python is the writer, so commands work with the service stopped; how Bun reads
  is row 1's measurement.
- *Payload-free rows* (the independent answer) and *proving one real flow before generalizing*: both taken.
- *GitHub webhooks*: neither now. One budgeted observer, a fresh check at merge, webhooks only on a measured need.

## A message's life

### The record

One row per message, written to the outbox before the first try.

| Field | What it holds |
|---|---|
| `id` | Made by the sender before the first try, and the same on every retry. Where the thing has a natural key, the id is that key: `question:<task>:<n>`, `heads-up:main-moved:<task>:<base commit>`, and the keys under [Ids that another module owns](#ids-that-another-module-owns). Two code paths that would tell the same thing then make the same id, and the second is not a second message. The developer's own sends use the page's own id for the send (`cid`, as `service/send-once.ts` does today) |
| `kind`, `from`, `to` | From the kinds table. `to` is a list of role addresses |
| `re` | The id of the message it answers or is about. This is what makes a conversation |
| `body` | The whole text, and for a question its choices, each with what it changes |
| `print` | A fingerprint of the whole envelope as sent, canonical JSON: act, kind, from, to, re, supersedes, made, body, refs and payload. A retry is the same bytes; the same id with any other field changed (a pick, a head) is refused, `same-id-other-print` |
| `made`, `by` | When, and who: the developer, an agent, or the tool. `by` comes from the caller check (#750), never from a field the caller fills in |
| `marks` | One per recipient: its state, since when, its cause, and the evidence (the terminal, the turn herdr-core returned). For a recipient on another machine also `received`: when that machine's Shepherdr wrote its own record ([Other machines](#other-machines)) |
| `covers` | For a `hand-up`: the ids of the questions it carries |
| `closed` | For a message that wants something: how it closed, by whom, when, and with which message |

### Ids that another module owns

Delivery never builds these three. It takes each from the module whose record it is, so the message can't disagree
with that record.

- **A review result: `review-result:<task>:<round>:<slot>:<attempt>`,** the Review ledger's key for one result.
  `slot` is which reviewer of the round, since a round can have several. `attempt` counts a reviewer started again
  after it ended with no result. The head it reviewed is in the record, not the id.
  - Two reviewers in one round give two results, each recorded and delivered. Neither is refused as a retry of the
    other.
  - The same reviewer's same result told twice is one message.
- **A landing decision: `landing:<the Merge gate's decision id>:<head>:<base>`.** The decision id names what is
  decided (#730); the head and the base name the exact pair this message asks about. Its `re` is the decision id,
  so every pair one decision went through is one conversation, one quiet line or one card. Two things are kept
  apart: whether a change is still the one that was reviewed, which may carry over to a new pair, and an approval,
  which never does.
  - **An approval is bound to one exact pair,** the one in the id it settles. `settle` on a `landing` therefore
    names its pair explicitly, and a `settle` on a pair that is no longer the gate's current one is refused, with
    "this was for an older commit". The gate lands a pair only on an approval of that same pair.
  - **When the head or the base changes, the gate judges whether the review carries over,** by its own rule (a merge
    of the base that changes no reviewed code, or a commit that leaves the reviewed change as it was). Delivery only
    takes its verdict. The gate's call is `carries(old pair, new pair) -> yes or no, with why`.
  - **Two writes, in this order, for every case below.** The gate's own record comes first: its current pair, and
    for that pair an approval carried, an approval to ask for, or a new decision. That record is the truth of which
    pair is current. Then one transaction of the conversation store moves the conversation to match: it closes or
    withdraws every open `landing` of that decision whose pair is not the current one, makes the current pair's
    (closed by a carried approval, or open), and moves its need. Where the cases below say "in one write", it is
    this store transaction, after the gate's.
  - **A stop between the two is replayed toward the gate's current pair,** by the gate at its next read and at the
    sweep, under the current pair's id, so it is made once (G3). The replay never walks the steps it missed: after
    A to B to C it makes C's `landing` and withdraws A's, and B's is never made. It never reopens a pair the gate
    has moved past. Meanwhile the card still shows the old pair: a tap on it is refused against the gate's record,
    "this was for an older commit", the refusal runs the replay at once, and the page redraws the card on the
    current pair.
  - **It carries, and the old pair was approved:** the decision id stays, and the developer is not asked again. The
    gate records a new approval for the new pair, by `shepherdr`, carried from the approval of the old one and
    naming it and why; then in one write the new pair's `landing` is made already closed by it. The line says
    "carried to <new head>: the reviewed change is the same". The old approval still holds only for its own pair.
  - **It carries, and nothing was approved yet** (the card is still open): there is no approval to carry. The gate
    records the new pair as current; then in one write the old pair's `landing` is withdrawn, "moved to <new head>", and the new pair's is made, open, with the
    same choices. Its need takes the old one's place in that write, so the card and the red dot stay and only its
    pair changes. A tap on the old pair is refused as above, and the page redraws the card on the new pair.
  - **It doesn't carry:** a new decision id and a new `landing`. The old one closes as moved on in the write that
    makes the new one.
  - Either way an approval lands only the pair it names, so an old approval can never land a newer head or base,
    and nothing is carried that was never given.
- **A setting change: `setting:<scope>:<key>:<revision>`,** from the change's own record
  ([Settings](#settings-a-change-a-proposal-and-its-undo)).

### The marks

Each recipient has its own mark. Internally there are seven states; the developer sees VISION's words.

| State | Means | On screen | Moves on |
|---|---|---|---|
| `pending` | Recorded, not tried yet | Sending | At once |
| `held` | Its recipient can't take it now. The cause is one of a closed list: working, its own prompt is open, the developer is typing there, starting, its machine is unreachable, its machine hasn't fetched it (pull only), no agent in that role, not safe to type there, that machine's Shepherdr is too old | Not yet confirmed: <cause>, since <time> | An event that removes the cause |
| `typed` | The text went into its terminal; herdr-core gave the turn | Not yet confirmed | Evidence that it was taken |
| `taken` | The agent has it in its turn | Delivered | Final |
| `failed` | It can't be delivered as things are: the role has no agent and none will start, or the send was refused for a reason that won't pass | Not delivered: <cause>. Send again | Send again, or the cause ending |
| `unknown` | A try was made and its result is lost (a crash in between) | Not yet confirmed | Evidence, or Send again |
| `withdrawn` | It was taken back before the agent had it: by its sender, or by a newer message that replaces it (a newer value of the same setting) | Withdrawn: <why> | Final |

**Evidence that a message was taken.** Each kind is tied to this message's id and this recipient. Nothing else
counts.

1. herdr-core's own answer to this very send: `started` is true at `turn` n, so this send began that turn. It counts
   only for the try that got the answer back.
2. The recipient's own session log holds this message's id in what the agent was given (Shepherdr already reads
   these logs for `typing()`).
3. The recipient used this id in a typed command (`answer --wait <id>`, or any command's `--re <id>`).

- **A later turn, or a move to working, is never evidence.** An unrelated turn would turn a message the agent never
  saw green, and stop its retry.
- Without any of the three the mark stays Not yet confirmed, with since when. It never turns green on a guess.
- **An id missing from the log proves the agent never had it only when the log covers the try.** At each try
  Delivery records, in the mark, which log it is (the session's id and the file's identity) and how long it was. The
  log covers the try when, at the check, it is still that same log, it has not shrunk below that length, and it was
  read whole from that point to its end, through a turn that ended after the try. A log that was rotated, cut,
  replaced by a new session, or read only in part covers nothing. Its missing id proves nothing, and the mark stays
  Not yet confirmed ([G3](#g3-sent-again-never-acted-on-twice)).
- **Absence counts only where the id was in the text.** Only a message typed in the envelope carries its id into
  the agent's log. The developer's own `chat` and `artifact-answer` are typed bare, so their absence from a log
  proves nothing, however complete the log.
- **Every try keeps its place.** The mark keeps the log position of each try not yet resolved, and absence must
  cover the log from the earliest of them. A later try that missed can't rule out an earlier one that landed.
- For a recipient on another machine the evidence is read there, by that machine's Shepherdr, and reported back
  ([Other machines](#other-machines)).
- **Evidence 2 is looked for with no page open, on every send path** (task "Delivered once the agent acts", #1100).
  The page's sends: box-watch (`service/box-watch.ts`) keeps each one's agent log read until its receipt, held ones
  too, and a held one its log shows taken leaves the held line, never typed again. shepherdr-task's sends (a task's
  brief, an answer typed into its worker): each try keeps its terminal and the words its log shows it by
  (`outbox.typed(to, logged_as)`), and the tick's receipt pass (`shepherdr_task/receipts.py`) confirms it once that
  log holds them with the agent acting after them. Turned down: a log read only while a page shows its chat (a send
  made and left was never confirmed).

**For the developer as recipient** the mark is simpler: Delivered when a page showed it or a device took its push,
and the conversation closes when they answer.

## The guarantees, and how each is kept

### G1 Recorded before it is sent

- The row is written to the outbox before the first try, in the same write as the change that caused it
  ([G6](#g6-atomic-one-write-or-none)). A crash at any point after that leaves a row to carry on from. Where the
  change is another owner's record (a review result, a landing decision, a setting), that record owes the message
  until its row exists ([How Shepherdr reacts](#the-rule-state-is-the-truth-a-change-wakes-whoever-can-act-on-it)).
- **One outbox per machine,** in the conversation store, SQLite, with Python's one repository as its writer
  ([How Shepherdr reacts](#the-conversation-store-sqlite-for-one-aggregate-only)). The service reads it through the
  task-command bridge, or directly and read-only if row 1's measurement says so; it never writes it.
- Five of today's six stores go: `.held.json`, the service's `held.json`, `sent.json`, the artifact's `told` map and
  the `ask_closed` record. `.news.json` becomes rows of kind `news`.
- **Alerts are rows too.** Today four writers share one `shepherdr.alert` label on a terminal and overwrite each
  other (feedback 4b5aa9627a). An alert is a Level 2 need's notification, and its record is the need's.

### G2 Every message shows its state, per recipient

- `messagesOf` returns every conversation with every recipient's mark, since when and its cause. The page draws
  what it returns and decides nothing.
- **Nothing expires silently.** There is no 6, 12 or 24 hour limit that drops a row (today's `AWAIT_MS`,
  `OUTBOX_KEEP_MS` and the news outbox's limit: #644, #663). A row leaves the outbox only when every mark is `taken`
  and its conversation is closed, or when someone withdrew it, which is recorded and shown.
- A row whose recipient's terminal is gone is not dropped (#663). Its mark turns to `held` with cause "no agent in
  that role", and to `failed` once the task is closed. Either way it is on screen.
- A message Not delivered raises a need of source `message`, owned by the Assistant. It becomes the developer's only
  by the Needs rule, as everything does: the developer never carries a message by hand (promise 2).

### G3 Sent again, never acted on twice

Three layers, the practice of every at-least-once system ([Industry practice](#industry-practice)).

- **The outbox dedupes by id.** `deliver` with an id it has, and the same print, returns the row and sends nothing
  new for a recipient already `taken`. The same id with another print is refused. That makes a retry by any caller,
  on any machine, safe (#598, #533).
- **Before a resend, look for evidence.** An `unknown` or `typed` mark is checked against the three kinds of
  evidence first. A resend's envelope says `again="1"`.
- **A message is typed again on its own only when that is safe.** One of two must hold:
  - The message was typed in the envelope, so its id is in its text; the recipient's log covers every unresolved
    try (the same log, not shrunk, read whole from the position recorded at the earliest of them:
    [The marks](#the-marks)); the agent has rested since the last try; and that part of the log does not hold the
    id. Then the agent never had it. An unreadable, rotated, cut or partly read log is never this condition, and
    nor is a bare `chat` or `artifact-answer`.
  - Whatever the kind makes happen is applied once by its command (the table below). Then a second read costs the
    agent a moment and changes nothing.
  - Otherwise the mark stays Not yet confirmed, on screen, and goes to the Assistant as a need. Send again is then
    someone's deliberate act, never a guess.
- **What a message makes happen is applied once, where it is applied.** The record of "this id was applied" is
  written in the same write as the effect. So an agent that reads the same text twice can't make it happen twice.
  The templates tell agents that a message with an id they have is the same message. That line is advice. The
  commands are the enforcement (promise 8).

| Kind | What it makes happen | Where it is applied once |
|---|---|---|
| `answer` | The asker carries on with the pick | `settle`, first writer wins. `wait-for <id>` gives the same answer every time |
| `question`, `hand-up`, `proposal` | A need, a card | The outbox: the same id is the same message, and its need is raised once |
| `landing` | A merge, a hold, a round added | `settle` on the `landing` of the exact head and base it approves. The gate lands a pair only on an approval of that pair, given or carried from a given one |
| `review-result` | The worker fixes, then hands in | The Review ledger counts a round once per key. `ready` applies once per head |
| `hand-in` | Review, a merge | `ready`, once per head |
| `heads-up`, `nudge` | A rebase, an owed step | The id is the fact. A fact that no longer holds closes the message, and a closed message is never typed |
| `project-ask` | A task in another project | `project_asks.move` by `id:gen`: a move already heard is ignored, and an ask makes one task |
| `setting` | The agent follows a new value | By `seq`, on the agent's effective value: a change at or below the one the agent has for that key, from any scope, is never typed |
| `chat`, `artifact-answer` | Whatever the developer asked for | The commands that change tasks take `--re <message id>` and apply once per operation: `add`, `start`, `close`, `merge`, `accept`, `ask`, `answer` |

- **`--re` is how an agent says which message a command is for.** The envelope names the id, and a resend's text
  says so.
- **What is applied once is one operation, not one command per message.** One request can rightly ask for two
  `add`s. Each operation gets a stable id, `<message id>:<command>:<n>`, recorded in the same write as its effect,
  before the command returns. `n` counts that command's operations for that message.
  - **Its target** is recorded with it: the command's own natural key. `add`: the new task's title, normalised
    (case and spacing). `start`, `close`, `merge`, `accept`: the task's key. `ask`: the print of the question and
    its choices. `answer`: the id of the question answered.
  - **A pass** is the agent's handling of one try of the message (the try is known: Delivery typed it to that
    agent). A command with `--re` belongs to the pass of the last try typed to its caller.
- **How a command finds its operation,** in this order:
  1. An operation of this message with the same command and target, from any pass: it is that operation. The
     command changes nothing and returns the first result. This covers the command's own retry and a second pass
     that repeats the same work, in any order.
  2. No such target, and this is the pass's k-th new target for this command while an earlier pass already made a
     k-th with another target: the agent may be redoing it in other words. The command is **refused**, nothing is
     applied, and the refusal lists what this message already did ("add #1 made Fix login, Fix login's key"). The
     agent reruns with `--op new` only if it truly wants another.
  3. Otherwise it is a new operation with the next number.
  - In the first pass rule 2 never applies, so two `add`s with two titles make two tasks. The same command on the
    same target twice in one message, meant as two (two tasks with one title), takes `--op new` on the second.
- **So a reworded retry never makes a second task silently.** It is either the same operation by its target, or
  refused with the list. Only the agent's explicit `--op new` makes another.
- **A resend shows what its id already did.** A resend's envelope, and every command run with that `--re`, lists the
  operations already applied for the id with their results, so the agent sees them before it acts.
- **What this can't cover is said, not hidden.** Work an agent does outside Shepherdr's commands, such as editing
  files, can't be applied once by the tool. For those kinds a message is typed again on its own only under the
  first condition: the log shows the agent never had it. `chat` and `artifact-answer` carry no id in their text, so
  the first condition never holds for them: they are never typed again on their own. Their mark stays Not yet
  confirmed, with Send again on the developer's own message, and their commands' operations guard that deliberate
  Send again.

### G4 Answer once, delivered to everyone it concerns

- **`settle` closes a conversation exactly once.** It compares and sets: open to closed. The first caller wins. A
  second call with the same answer gets the first one's result back. A second call with a different answer is
  refused with what won and who gave it, and the page that sent it rolls its tap back and shows that (#657, #731,
  #732: two tabs, a reload mid-send, concurrent picks with Shepherdr down).
- **One answer goes to every recipient the conversation has,** as one `answer` message with a mark each:
  - the agent that asked;
  - every task a hand-up carried, the same answer to each (#731);
  - the task's reviewer, when a review round is open on what was asked about;
  - the Assistant, when the developer answered, so it knows what was decided.
- **Only one who may settle it settles it.** Owning a need and being allowed to settle it are two facts. The owner
  is who is shown it now (the red dot follows the owner). Who may settle it is Needs' answer to
  `may_settle(need, caller)`, worked out at the moment of the `settle`, inside its transaction, from Who decides as
  it is then: the conversation store's copy of the switch, ordered against Settings' change
  ([How Shepherdr reacts](#the-rule-state-is-the-truth-a-change-wakes-whoever-can-act-on-it)). It is never a grant stored when the need was raised, so a switch changed while a question is open holds
  from that moment (promise 8):
  - The developer may always settle a question.
  - The Assistant may too, unless Who decides, as it is now, leaves that question to the developer alone.
  - Moving up changes who is shown it, never who may settle it. A question moved up by the Assistant's own
    hand-up, or because no Assistant was running, is the developer's to see, and still the
    Assistant's to settle while Who decides lets it. One the switches reserve can't be settled by the Assistant at
    any level. Late after never moves a question up: it only makes it late (decision 4, changed by #883).
  - `settle` takes the caller from the caller check (#750) and refuses anyone `may_settle` says no to, naming who
    may settle it.
- **`settle` needs no live recipient.** The answer is a row. An agent that is resting, starting or gone gets it when
  it can take it, and a scope answer can be recorded after a worker's turn ended (feedback c618dd244a).
- **A task can have several open conversations.** There is no single wait slot per task that a later wait replaces
  (#714, #568). Each open question has its own id and stays open until its own `settle`.
- **Waiting on an answer is waiting on the conversation.** `wait-for` takes a message's id and returns when it
  closes, with the answer (feedback 56e9c3f4ef, b6d0009aef). An ask to a busy Assistant is `held` and goes in on its
  own when the Assistant rests; nobody sends it again by hand (feedback 3333789d71).
- **Order within a conversation is kept.** A later message about the same thing is typed after the earlier one, and
  two messages to one agent in one moment arrive as two, never the second replacing the first (feedback c34cf3a5d6,
  #580). One setting's changes are one conversation, with their own rule for a change that is overtaken
  ([Settings](#settings-a-change-a-proposal-and-its-undo)).

**A hand-up that covers several questions.**

- **Each question owns its own decision.** It closes once, by compare and set, whoever answers it. The hand-up
  decides nothing of its own: it is the one record the developer answers, and `covers` lists its questions.
- **Each question keeps its own right to settle** inside the hand-up: `may_settle` is asked per question, at the
  moment of each `settle` or take-back, never once for the card. The card names, per task, whether the Assistant may
  still answer it, from Needs' answer now. When Who decides changes, that line changes with it in the write that
  applies the change.
- **Making it is one write.** The hand-up row, one Level 2 need with the hand-up's id, and each covered question's
  own need folded into that need. The need names every task it is for. So it is one red dot, and `needsOf` gives it
  back for the project and for each of those tasks.
- **The developer's answer is one `settle` on the hand-up, and one write.** In it:
  - every covered question still open closes with that answer, given by the developer;
  - one `answer` message is made, with a mark for each asker, each open reviewer and the Assistant;
  - the hand-up closes and its need is cleared.
  - After a crash all of it is there or none of it is.
- **When the Assistant settles one of its questions first** (it may only while `may_settle` says yes for that question:
  the hand-up came from the Assistant itself or from no Assistant running, and Who decides still
  lets it; on a question the switches reserve, then or since, its `settle` is refused, and so is taking that hand-up
  back):
  - That question closes with the Assistant's answer and leaves the card. The card says so: "Fix login was answered
    by Shepherdr: keep the current one".
  - When it was the last one open, the hand-up closes as taken back and the need is cleared, in that same write.
  - A developer's answer that comes after applies to the questions still open. It never overwrites the one already
    closed. The result names, per task, which answer holds. Where the two differ the line is amber and says both,
    so nothing was decided unseen (promise 4).
  - When every question was already closed, the developer's answer is refused as any second answer is, with what
    won.
- **With no Assistant running** the Needs rule makes the hand-up, and the card says "Assistant not running". The
  developer's answer goes straight to each agent that asked. The Assistant's copy waits, `held` with "no agent in
  that role", for the Assistant that starts next (promise 6).
- **Where it stays pinned.** An open hand-up's card is at the top of the Assistant's chat and on the page of every
  task it covers, however much talk comes after. Both read the same need, so both lose it as a need (the red dot
  and the Needs you row) in the same write. The answered card stays in both places, drawn from the conversation,
  until each asker has the answer, then folds ([On screen](#on-screen), decision 2).

### G5 Instant: events wake every send

- Each machine keeps one subscription to herdr-core's events (`events.subscribe`). Its first answer is a snapshot;
  every change after that is pushed, in order, with a sequence number.
- **A held message goes the moment its cause ends.** The event "this agent left working" tries its held rows at
  once. Nothing waits for the next tick.
- **The scheduler's tick stays as a sweep, not as the way.** It finds what an event should have started and didn't,
  and each such find is counted, so a missed event shows up in a test and in the stall record (#536).
- **After a dropped stream** herdr-core says `missed` and sends a fresh snapshot. The subscriber rebuilds every state
  from it and ignores older events, as the protocol says.
- **The page hears a change over the socket it already has.** A commit to the conversation store appends its log
  rows and wakes the service, which drains from its cursor and sends a revisioned patch
  ([How Shepherdr reacts](#how-shepherdr-reacts)).
- **The developer's own tap is drawn before any answer comes back** ([On screen](#on-screen)).

### G6 Atomic: one write or none

- **The change and its messages are one write.** Closing a question, clearing its need and making its `answer`
  message for every recipient happen in one transaction of the conversation store, with their change-log rows
  ([How Shepherdr reacts](#the-conversation-store-sqlite-for-one-aggregate-only)). After a crash either all of it
  is there or none of it is. This is the transactional outbox. The task's own record is not in that transaction:
  a reader that needs both reads the task by its revision.
- **Delivery then runs from the rows.** Each recipient is tried on its own. One that can't take it doesn't hold the
  others back, and it shows as such.
- **One process tries a mark at a time.** A process claims the mark in a transaction (`trying`, with its process id
  and start time), types, and writes the result. A claim whose process is gone is stale at once, by that fact and
  not by a timer, and its mark is `unknown`.
- **A setting's change is recorded by Settings, never by Delivery.** Settings writes its record and the file under
  one lock, then calls `deliver`; a crash between is redone from Settings' record, under the same id
  ([Settings](#settings-a-change-a-proposal-and-its-undo)).

### G7 Never stuck unseen

- Every `held` and `unknown` mark has since when and its cause on screen from the first second. So does every open
  conversation: who it waits on, since when (#597).
- **Most stalls are facts, not expired waits.** The facts are: a held message whose cause ended and which was not
  tried; an agent that is resting with an open conversation it must act on; a stream with no heartbeat. Each is read
  from events and shown at once.
- **Silence has a limit, and the limit only shows.** Events can't see an agent that stays working and does nothing
  while herdr-core's heartbeats go on. So the sweep also reads the clock, for these:
  - an agent working with no sign of progress for longer than its limit. A sign of progress is its turn going up,
    its session log growing, its terminal's output changing, or a status line from its task. The quiet clock starts
    at the last such sign. **A command the agent runs is not a stall** (#774): while its terminal runs a test, a
    build or any command of its own, the agent shows "Running <command> since <time>", and only that command's own
    limit applies (today's `running_cmd.py`, `CMD_MAX_MS`, hours), never the quiet one;
  - an agent starting for longer than its limit;
  - a mark Not yet confirmed (`typed` or `unknown`) for longer than its limit;
  - a mark `held` on one cause for longer than its limit: a message waiting hours for an agent that is still
    working, or for a machine that stays away.
- **Past its limit it shows as stalled,** with since when and its cause where one is known ("its own command has
  run since 14:02"), or "cause unknown" (promise 1). A reviewer that has been silent for an hour reads "Working, no
  progress since 14:02 · cause unknown", never plain Working.
- **A limit decides nothing.** It never drops, closes, moves or sends a message, never starts an agent's turn, and
  never stops an agent (decision 4: Late after only marks a question late and nudges its Assistant once). It raises one stall, as a need with the agent or the
  message as its subject, shown on screen at once. It is display-only: no message is queued for any agent, not even
  for its next turn. The one exception is Late after on a question the Assistant decides (#883): past it, the
  Assistant that holds the question gets one news line saying it is late, once per question, so it can settle it or
  hand it up. That line moves, closes and decides nothing either. That is how it differs from today's 6, 12 and 24 hour limits, which drop a message
  (decision 4).
- **The limits, read from one place:** the kinds file's `stall_limits` (slice 1: every agent state, mark and held
  cause, a number of minutes or an explicit none), read by Python and
  TypeScript. Each is counted from the mark's or the state's own since when, so a new cause starts its count again.
  Agent state carries `progress`, when the last sign was seen, so every reader gets the same answer.

| What | Limit | Why this one |
|---|---|---|
| Working, no sign of progress | 20 min from the last sign | Today's quiet limit (`QUIET_MS` in `news.py`), kept. A task far past its own time left keeps today's rule beside it |
| Working, running a command of its own (a test, a build) | The command's own limit, hours | Today's `CMD_MAX_MS` in `running_cmd.py`, kept: a quiet test run is work, not a stall. The quiet limit doesn't apply while it runs |
| Starting, no start screen seen | 3 min | A start screen is `asking` from its first event and needs no limit. A launch that shows nothing for 3 min is past any agent's normal start, and today's reviewer watch (90 s) caught slow starts as false stalls |
| Not yet confirmed (`typed`, `unknown`) | 2 min | Evidence 1 comes with the send's own answer, and evidence 2 within the turn it starts. Two minutes with neither is not normal |
| Held: working | 30 min | A long turn is normal. A message half an hour behind one is worth the Assistant's look, and the agent's own 20 min limit covers a turn that stopped moving |
| Held: the developer is typing there, starting, no agent in that role, its machine is unreachable or hasn't fetched it, that machine's Shepherdr is too old | 10 min | Most end on their own in minutes when things are well; one that doesn't (too old) needs someone's step. Past that its cause is shown as a stall. Held on starting also follows the starting limit |
| Held: its own prompt is open, not safe to type there | None | Each is already a need from its first second: the `prompt` card, or G9's need to the Assistant. A stall would say it twice |

- The numbers are this spec's defaults, not switches: a limit only decides when something is shown. Whether
  the developer may tune them is the Settings module's call (the architecture recheck).
- **A stall from a fact is told; a stall from a limit only shows.** A stall from a fact (an agent resting with an
  open conversation it must act on) is a `stall` message that wakes the Assistant: a stalled agent in its project
  is its to fix, within its remit (send again, nudge, or tell the developer why it can't), and it reaches the
  developer by the Needs rule. A stall from a limit is the Assistant's need on screen, with since when and its
  cause, and nothing is sent: the Assistant meets it when it reads its project (`needsOf`), as the developer does.
- **A nudge never goes to a paused or stopped task** (feedback b31508bb21), and one cause makes one nudge (its id is
  the cause).
- **A project at rest with open work is an event too** (#696): `news` to its Assistant, and a line on the project.

### G8 Whole, or refused with the limit said

- Words the developer or the Assistant give a task reach its worker whole, and stay on the task whole (#762).
- Where a limit is real (a question's one line, a choice's width), the command refuses before anything is sent, says
  the limit and the length it got, and its help names the limit (feedback ce5f18fd52 and five more rows).
- No path cuts and carries on.

### G9 The developer's protections hold at every send

The send gate runs at the moment of every send, on every path, as deep-modules.md's Delivery says.

- **Never type into an agent's own prompt.** herdr-core's send ends with Enter, and Enter on a provider's menu would
  answer it for the developer. Delivery asks herdr-core to send only if the agent is idle (`--if idle`), and
  herdr-core refuses a blocked program itself. The check is herdr-core's own, at the moment the text goes in. That
  closes the gap between the check and the send for every prompt an agent reports (#741, feedback 6301d655a2).
- **A screen read never clears the way for a send.** A read and then a send are two steps, and a prompt can open
  between them. So a screen read can only add a hold. Where herdr-core can't see a prompt, Delivery doesn't type:
  - **A table says which prompts each agent program reports** to herdr-core as blocked: trust, permission, sign-in
    and its own menus, per program and version. Slice 2 fills it from real agents, and a version not yet tried
    counts as not proven.
  - **Proven:** herdr-core's own refusal is the guard, at the point where the text goes in.
  - **Not proven, or a prompt the program is known not to report:** the mark is `held`, with cause "not safe to
    type there: this agent's prompts can't be seen". It is on screen from the first second and goes to the Assistant
    as a need. The developer can still read the agent and answer in its own terminal.
  - **Nothing is typed into an agent that is starting.** Its first message is herdr-core's own `first_message`, set
    when it is launched. Delivery types only after its first turn was taken, so a start screen never gets an Enter
    from Shepherdr.
  - No path sends with `force`.
- **Never type over the developer's draft.** herdr-core holds a send while the developer types there and lets it go
  when they send or clear the box (#12).
- **Every message that isn't the developer's own carries Shepherdr's mark** (#653), so no agent's line is ever read
  as "the developer wrote". One envelope does it:
  `<shepherdr-msg id="…" act="…" kind="…" from="…" re="…">`, its `<fields>`, refs and body ([the typed form](#harness-adapters)). Today's six tags and the untagged
  notices become kinds of this one (feedback 35f1316268). An Assistant's plain chat reply can then never close a
  task's question as unanswered (feedback f653d48a01).

## The interface

Everything outside the modules uses these calls and nothing else. A guard test in `test/test_repo.py` fails on any
`hc send`, `hc keys` or `terminal.send` outside Delivery, and on any read of herdr-core's status outside Agent state.

**Delivery**

- **`deliver(id, kind, to, body, re=None) -> record`.** Record a message and start delivering it. The same id again
  is the same message: a recipient that has it is left alone, one that hasn't is tried again. This is also Send
  again.
- **`settle(id, how, words="") -> record`.** Close a message that wants something, exactly once. `how` is one of:
  answered (with the pick or the words), no answer needed, withdrawn, moved on. It makes the `answer` or `notice` to
  everyone the conversation concerns, and clears the need, in the same write. On a `hand-up` it closes every
  question the hand-up covers that is still open, in that same write, and the record says per task which answer
  holds. On a `landing` the id names the exact head and base, so the pair settled is explicit, and a pair that is no
  longer current is refused. Before it writes, `settle` asks Needs whether the caller may settle that need now
  ([G4](#g4-answer-once-delivered-to-everyone-it-concerns)).
- **`state(id) -> record`.** One message with every recipient's mark. After an uncertain send the caller asks this
  and never sends again to find out.
- **`messagesOf(scope) -> [conversation]`.** Every conversation of a task, a project or everywhere: each once, its
  messages in order, each recipient's mark, since when and cause. It is the only read. It says how many it left out
  when there are too many to return (#634).

**Agent state**

- **`agent_state(k) -> {state, kind, since, cause, progress}`,** with `state` one of starting, working, asking,
  resting, gone, and `progress` when its last sign of progress was seen.
- **`watch(scope, on_change)`:** the one subscription to herdr-core's events on each machine. Delivery, the Start
  gate, the reviewer watch and Needs' prompt source all hang on it.

**Needs:** `raise`, `clear`, `needsOf`, the three calls deep-modules.md gives it, and `may_settle(need, caller)`.
What this file adds to Needs is under [Where this differs from deep-modules.md](#where-this-differs-from-deep-modulesmd):
two sources, a need's id, a need that is for several tasks, and who may settle one.

**What agents use** stays typed commands, which call the same functions: `shepherdr-task ask` (a `question`),
`answer --wait <id>` (`settle`), `ready` (a `hand-in`), `reviewed` (a `review-result`), `wait-for <id>` (a
conversation closing).

## On screen

**The developer's own actions.**

- **A tap is drawn at once** (decision 2). The picked choice shows as pressed and says Sending in the button's own
  place, before any answer comes back. Nothing around it moves: the button keeps its size, and the card its height,
  so no layout shifts. The page made the id; a reload or a second tab finds the same send by it.
- **Then the card names each recipient with its mark,** for example "Worker: delivered · Reviewer: waiting, it is
  working". A mark is Delivered only on that recipient's receipt (decision 1); until then it says Not yet confirmed.
- **Between the answer and the asker's receipt the card stays where it was.** The answer's write clears the need,
  so the red dot goes at once: the developer's part is done. The card itself is drawn from `messagesOf`, not from
  `needsOf`: it stays pinned in its place, on the chat and the task's page, reads "Answered: <pick> · waiting for
  <asker>", and keeps its marks. A reload or a second tab draws it the same way, from the conversation's record.
- **The card folds into its quiet line when the agent that asked has it** (decision 2). The line reads "You answered
  <task>: <pick>", with the marks behind it. The fold keeps the chat's scroll position and the keyboard focus: what
  the developer was reading stays where it was, and focus that was on the card moves to the line it folded into,
  never to the top of the page. Focus elsewhere (the message box, a draft) is left alone.
- **The line keeps a mark per recipient,** and stays amber while any of them hasn't got the answer, with which one
  and since when.
- **If the write was refused** (someone answered first), the tap rolls back and the card says what won and who gave
  it. If a recipient is Not delivered, the line turns amber and has Send again.
- **When the page can't reach Shepherdr** the tap stays Sending and the page says it can't reach Shepherdr (#596). It
  never says Sent.

**Between agents: one quiet line per conversation** (decision 3).

- Closed, it is one line in the Assistant's chat: who, what, and the last thing that happened. "Fix login asked
  Shepherdr which library to use · answered: keep the current one · delivered."
- Open, it shows every message whole, who sent it, each recipient's mark with since when, and what happened next.
- A conversation that waits on someone other than the developer has no card and no buttons. A card means "yours to
  answer", and nothing else looks like one (#29, #799).
- A line that needs a look (Not delivered, a recipient not yet confirmed while others have it, or waiting past Ask
  me after's deadline) is amber. Amber is never red.

**The red dot.**

- It counts open Level 2 needs from `needsOf`, and nothing else. Delivery never draws it.
- It appears in the same write that makes the need the developer's, and goes in the same write that closes it:
  their answer, the Assistant taking a hand-up back, or the prompt leaving the agent's screen.
- So it can't show early (a question to the Assistant is Level 1), and can't be left behind (the answer and the
  clear are one write).

**A Needs you row opens what it stands for.** A need's id is its message's id, so the row always knows its message.
A tap opens that chat, scrolls to the asking message and highlights it for a moment. It does the same when that
chat is already open, where today the tap does nothing (feedback fa175e12ea). The apps followed: a notification in
Slack, GitHub or Linear opens the exact message or comment and marks it. With reduced motion the highlight shows
without a fade.

**Alerts.** One per need, when it becomes the developer's, to the devices their settings name. A message that isn't
theirs never alerts.

**Agents.** Every task row and agent row shows Agent state's word, with since when and its cause.

**All of it follows the app's design rules** ([docs/design.md](../../docs/design.md)) and AGENTS.md's "Industry
standard first". The slices that build it name the apps they followed.

## Settings: a change, a proposal and its undo

The Settings module (which settings exist, where a value comes from, who may change what) is the architecture
recheck's. This part says only how a change, a proposal and an undo travel as messages.

- **A change is one `setting` message.** Its id is `setting:<scope>:<key>:<revision>`.
  - `scope` is where it applies: everywhere, one project or one task.
  - `revision` counts the changes of that key in that scope. It is taken under the task list's lock in the write
    that makes the row, so two changes can never share one. It names the change, and orders nothing across scopes.
  - `seq` is one counter for every setting change on the machine, in every scope, taken in the same write. It is
    what orders changes for an agent.
  - The body holds the old value, the new value, the scope and who changed it (#774).
  - The same change is never told twice, and a round of settings lines with no real change behind it sends nothing
    (#711, #7).
- **The change's record is the Settings module's; Delivery only carries it** ([deep-modules.md, what
  communication.md settled](deep-modules.md#what-communicationmd-settled)). One thing has one record:
  1. Settings' `change` writes its record line and the settings file together, under the file's own lock, one
     revision per write. That is when the change takes effect: from then on Shepherdr enforces the new value. For
     an authority key (Who decides, the landing switches) the save is made inside the conversation store's write
     lock, with the key's copy for `may_settle`, so no settle commits under the old value once it is saved
     ([How Shepherdr reacts](#the-rule-state-is-the-truth-a-change-wakes-whoever-can-act-on-it)).
  2. It then calls `deliver` with the change's own id (`setting:<scope>:<key>:<revision>`) and `seq`.
  3. The `setting` message's row holds who was told and each mark, never the value or its history.
  - A crash between 1 and 2: Settings' record has a change line with no `told` line. At its next read it hands
    that change to `deliver` again, under the same id, so it is sent once (G3). Delivery keeps no journal of its own
    and recovers nothing from its row.
  - **A save never goes back in `seq`,** and a value found in the file with no record line (the file edited by
    hand) gets one with "changed outside Shepherdr" as who: both are Settings' rules, at its own save.
  - A change overtaken before it was typed is the coalescing below: its marks turn `withdrawn`, "replaced by a
    newer change".
- **Every running agent the change applies to gets it, on its next turn** (decisions 5 and 8): the project's
  Assistant, and each running worker and reviewer whose effective value changed, each with its mark. It never
  starts a turn, and an agent resting is never typed to for it alone: it rides on the agent's next turn that starts
  for another reason (a message that wakes it, or the output of its next `shepherdr-task` command), coalesced,
  newest per key. A task's page says which value the task runs on, since when, and
  whether its agent has it. What Shepherdr itself enforces reads Settings' effective value for every key, from the
  save (decision 5: #527's keep-from-brief rule is replaced); the message is for what only the agent can follow.
- **An agent never gets an older value after a newer one.** An agent follows one effective value per key, whichever
  scope it came from (a task's own value over its project's, a project's over everywhere's). So order is kept on
  that effective value, by `seq`, never by a scope's `revision`. A task's first override of a key is revision 1 of
  its scope while the project is at revision 5; compared by revision it would never be typed.
  - Delivery keeps, per recipient and key, the `seq` of the change whose effective value that recipient last took.
  - A change goes to a recipient only if it changes that recipient's effective value. A project change under a
    task's own override sends that task's agents nothing; removing the override sends them the project's value.
  - When a newer change for the same recipient and key is made, in any scope, while an older one still waits for
    it, the older one's mark for that recipient turns `withdrawn`, "replaced by a newer change". Only the newest is
    typed.
  - What is typed is made for each recipient when it is typed: its effective value now, the value it last took, and
    which scope each came from, so nothing in between is lost on the agent. The row's body and print stay the
    change itself.
  - A change whose `seq` is at or below the one a recipient has for that key is never typed to it.
- **It says who changed it:** the developer, or the Assistant on an approved proposal (feedback 107a5421c9).
- **Nothing about a setting is hidden** (deep-modules.md's decision 4, the developer's words: "keep in mind shep is
  no blackbox/magic"). Every setting shows its effective value with where it came from (the task, the project,
  everywhere or the default), and a Don't ask again shows beside its setting with Undo. No mode hides one: under
  Merge's Wait for my Accept the rows it makes moot still show their value, source and Undo. A change that a
  running agent hasn't taken yet shows so, per agent, with its mark (decision 5).
- **A proposal is one `proposal` message from the Assistant to the developer,** shown as one card: what would change,
  from what to what, where (everywhere, this project, this task), and why. Its choices are Approve, Deny and Don't
  ask again, each saying what it changes (feedback 58ae1efa8c).
  - Approve is `settle`, which calls Settings' `answer` under the proposal's id, applied once (deep-modules.md).
    The proposal's conversation closes in the conversation store; the change is Settings' record and file, and
    travels as above.
  - Deny closes it. The same proposal's id can't be raised again; a new reason is a new proposal.
  - Don't ask again closes it and records that choice as a setting of its own, so it shows in Settings and can be
    turned back there.
- **Undo is a change like any other.** Every applied change and every closed proposal is in `messagesOf`, with who
  made it. Undo makes the reverse change as a new `setting` message, by the developer, and travels the same way. It
  never edits the old record.

## Other machines

- **A role address works across machines.** A message to an agent on another machine uses the same `deliver`, the
  same row and the same marks.
- **It is handed to that machine's Shepherdr, never typed into its terminal from here.** herdr-core can send to
  `<machine>/t7`, and Delivery doesn't use that. The send gate, the evidence and the receiving project's switches
  are all on the receiving machine, and a send from afar would have none of them.
  - **Push:** the sender's Delivery gives the row to the receiver's `_receive`, over herdr-core's link.
  - **Pull:** where only the receiver can reach the sender, the receiver's Shepherdr fetches the rows meant for it
    and gives them to the same `_receive` (as upstream's 3.2 does for an answer).
  - **`_receive` is the one door.** It checks the kind and its roles against the kinds file, and the receiving
    project's own switches (Working together, for anything from another project). Then it writes the row to its own
    outbox under the same id, and answers received, or refused with why.
  - The receiver's own Delivery then types it to its agent, through its own send gate, on its own events.
- **Received and taken are two facts, never one.**
  - **Received:** the receiving machine wrote its own record. It is durable there, and the receiver's switches were
    checked. This is agentic.md's `received` for an ask.
  - **Taken:** the agent there has it in its turn, by the evidence read on that machine.
  - A message can be received and not taken for hours (its Assistant is working, or not running). It is never taken
    without being received.
  - The sender's mark holds both. Until `received` it is `pending` or `held`. From then on it is `held` with the
    receiver's own cause, then `typed` or `taken`, as the receiver reports.
- **The two records settle against each other,** as agentic.md does for an ask: each side numbers its changes and
  keeps the highest it has heard from the other. The receiver's reports (received, its hold and cause, typed,
  taken) travel back the way the rows came, whichever side can open the link:
  - **Push:** the receiver's answer to `_receive` carries its reports. The sender's sweep, while a mark there is
    open, asks the receiver for its reports since the highest number it holds.
  - **Pull:** the sender can't reach the receiver, so it never asks. The receiver's fetch is one call both ways:
    it sends every report the sender has not yet acknowledged and gets the rows meant for it. The sender records
    the reports in the write that answers, and its answer names the highest report number it now holds.
  - **A pull-only receiver calls every sender it pulls from on its pull timer, every 15 seconds while the link is
    up, whatever it holds,** idle or not ([What stays polled](#what-stays-polled-on-purpose); it is not the
    5-minute safety sweep). That is how it finds a first row it knows nothing of yet, and how a report whose call failed goes again
    after its mark closed. It also calls at once after it writes a received row and on every change of a mark for
    that sender, so `received` and `taken` reach the sender without waiting for its timer. A row made while the
    receiver is idle reaches it within one pull timer, and the sender's mark says "not fetched by that machine since
    <its last call>" meanwhile. herdr-core's `doc` events are tried in slice 9 as a wake signal to shorten that.
  - **Losing one report loses nothing.** The receiver keeps every report above the number the sender last
    acknowledged, open mark or not, and sends them on every call until they are acknowledged. A report heard twice
    is ignored by its number.
  - In pull mode the sender can't tell a link that is down from a receiver that hasn't called. Its mark is `held`,
    "not fetched by that machine since <its last call>", and the limit for a held mark applies
    ([G7](#g7-never-stuck-unseen)).
- **When the link is down the mark is `held`,** with cause "its machine is unreachable since …" and herdr-core's own
  reason. It goes when the link is back. Nothing is dropped meanwhile.
- **A receiver too old to have `_receive` gets nothing typed.** There is no fall back to a plain send. The mark is
  `held`, "that machine's Shepherdr is too old: it waits for an update" (agentic.md's rule for asks, here for every
  kind).
- **Both ways mark the same row, by the same id,** so nothing is acted on twice.
- **An ask between projects rides on this** exactly as agentic.md says: each move is one message with the ask's
  `id:gen`. Working together is checked by `_receive` before anything can start work, and an ask the switch refuses
  becomes a `declined` record on both sides, never a silent drop.
- **An ask that can't be delivered, or sits, shows in both projects** (#593), with since when and its cause:

| Where it is | The asker's chat | The receiver's chat |
|---|---|---|
| Not received: the machine is away, or its Shepherdr is too old | The ask's line, amber: "not received: <cause>, since <time>" | Nothing yet: it has no record |
| Refused by the switch | "declined: this project takes no asks". The ask closes | A quiet line: "declined an ask from <project>: this project takes no asks" |
| Received, not taken: its Assistant is working | "received · waiting: its Assistant is working, since <time>" | The ask's line, from the moment it is received |
| Received, not taken: its Assistant is not running, or rests without taking it | The same line, amber: "received, not taken: <cause>, since <time>" | The same line, amber, and a stall on the receiver's side ([G7](#g7-never-stuck-unseen)) |
| Taken, then silent past its limit | "taken · no progress since <time>" | The receiver's own need for the ask, as agentic.md has it |

- Each side holds its need for the ask's whole life (agentic.md), so each Assistant is told, and neither waits on
  the developer to carry anything.
- **Reading another machine's state never happens under the task list's lock** (#727).
- **Running a branch's Delivery against other machines** follows AGENTS.md, "Other machines". Tests use two
  throwaway cores.

## herdr-core: what it gives, what Shepherdr does by hand, what to use

Read from herdr-core 0.1.22's own help and schema (`hc --help`, each command's help, `hc schema`), read-only.

| For | herdr-core gives already | Shepherdr does by hand today | Use |
|---|---|---|---|
| Agent state | Each terminal's `status` (idle, working, done, blocked, error), with `kind` for blocked (permission, question, auth), `turn`, when it last changed, whether the program reports at all | About ten "is it busy" checks, each with its own set of states; screen reads on a timer | herdr-core's status, behind Agent state. Screen reads only for a prompt an agent doesn't report |
| Changes as they happen | `events.subscribe`: a snapshot, then every change in order with a sequence number, a heartbeat every 15 s, and `missed` with a fresh snapshot for a subscriber that fell behind. Filters by terminal, parent, label | The scheduler's tick and the service's own reads | One subscription per machine, in `watch` |
| The first message | A template run's `first_message`: sent or not, why not, started or not, the turn | `wait-for`'s own turn-0 workaround (`helper_wait.py`) | `first_message` for Starting. Keep the workaround until slice 2 proves it isn't needed on real Codex and Claude |
| A send | `terminal.send`: waits for the developer's draft and for quiet, refuses a blocked program, can send only if idle or only if working, and returns `started`, the status and the turn | 18 send paths with their own checks and three ways to confirm | One adapter in Delivery. `--if idle` and the returned turn as evidence 1 |
| Waiting on an agent | `terminal.wait`: until it stops working, a message to the caller ends it, a timeout is a check-in | `wait-for`, with its own reading of screens | Events for the tool's own waits. `terminal.wait` stays for an agent waiting in its own turn |
| An agent ending | `finished` and `lost` events with a reason (exited, killed, holder lost, stopped by restart) | Dead-shell checks | Agent state's gone, with herdr-core's reason as the cause |
| A restart of herdr-core | A planned restart keeps programs running and the next core adopts them | Nothing | The subscription's `missed` snapshot. Marks in `typed` are checked against evidence again |
| Other machines | `machine.list` with state, since when and why; linked machines' terminals in the same list and the same events; a send to `<machine>/t7`; `hc connect`, which speaks the protocol over a pipe (`ssh box hc connect`) | `machines.py`'s own delivery, `held_there`, its own hops | `machine.list` for the machine's word. The row goes to the receiver's `_receive` over the link, pushed or pulled. Never a send to another machine's terminal. `hc connect` stays herdr-core's way to make a link; Shepherdr builds no hop of its own |
| The developer's draft | A send waits while they type there, and `draft_wait` (60 s by default) says how long after their last key | Its own draft checks before a send (#12) | herdr-core's hold. The mark is `held`, "the developer is typing there". Shepherdr sets no second timer |
| A durable, shared record | `doc.get` and `doc.set`: a JSON document up to 1 MiB with a version, set only if the version still matches, a change pushed as an event, readable on a linked machine | Six JSON stores | Not for the outbox: a second store beside the task list could not be one write with the task's change. Tried in slice 9 as the wake signal between machines |
| Labels | Free key and value on a terminal | One shared `shepherdr.alert` label, last writer wins | Labels only to find a task's agents. Never as a message's store |
| What herdr-core types on its own | Notes to a parent agent and `<hc from>` tags, unless `notes = false` | Parses them next to its own tags | Leave on. The one envelope is Shepherdr's; herdr-core's tag stays the transport's |
| Kinds, conversations, marks per recipient, closing once, who a message is for | Nothing: herdr-core carries text to a terminal | Spread over the files deep-modules.md lists | Delivery |

**The same, for each event and each kind in this file.**

| Event or kind | herdr-core gives | Today's path, by hand | Use |
|---|---|---|---|
| starting | `first_message`, `turn` 0 | `helper_wait.py`'s turn-0 wait; a reviewer watch that counts 90 s | Agent state, from the event |
| working, resting | `status` working, idle, done; `turn` | About ten busy checks (`news.py`, `service/screens.ts`, the tick) | Agent state, from the event |
| asking | `status` blocked with `kind` | Screen reads (`service/screens.ts`, `news.screen_asks`) | The event for what the program reports. A screen read only to add a hold or a card |
| gone | `finished`, `lost`, with a reason | Dead-shell checks | Agent state, with herdr-core's reason |
| No progress | Nothing: a silent program still reads working | never-stalls.md's limits, in several readers | Agent state's `progress`, read by the sweep ([G7](#g7-never-stuck-unseen)) |
| A machine's word | `machine.list` | `machines.py`'s own probes | herdr-core's |
| `chat`, `artifact-answer` | The carry: send, the draft hold, the refusal of a blocked program | `service/send-once.ts`, `held.json`, `sent.json`; the artifact's `told` map | `deliver`, with the page's id |
| `reply` | Nothing: it is the agent's own output | The chat log reader (`core/chat-log.js`); `plain-ask.ts` reads asks off it | The log reader stays. No ask is read from it |
| `question`, `answer` | The carry | typed-asks.md's wait record, `<shepherdr-answer>`, `ask_closed` | `deliver` and `settle` |
| `hand-up`, `proposal`, `prompt` | `prompt`: the blocked event. The others: nothing | The Assistant's own question tool; alert labels; screen reads | A need from Needs, with the message as its record |
| `landing` | Nothing | `landing.py`'s ask and its own told record | `deliver` with the Merge gate's decision id |
| `project-ask` | The link between machines | `held_there`, `tell-assistant`, an outbox with 12 and 24 hour limits | agentic.md's `project_asks` on `deliver` and `_receive` |
| `hand-in`, `review-result` | A reviewer's end as `finished` | `ready` and `reviewed`; a reviewer's words read off its screen or log | The typed commands, recorded as text first, then `deliver` |
| `news`, `heads-up`, `nudge`, `notice` | herdr-core's own notes to a parent agent, unless `notes = false` | `.news.json` and its outbox; six tags; untagged notices | `deliver`, one envelope. herdr-core's notes stay on, as the transport's |
| `setting` | Nothing | A note to the Assistant; a running task keeps its brief | Settings' `change` (its record and the file), then `deliver` under the change's id |

## The six prisms

What each direction demands of the design, and where it is met.

1. **The developer.**
   - Pulled in only for what is theirs; sees everything else without being asked. Met by the company's four rules
     and the quiet line.
   - Never wonders whether a tap worked. Met by the tap drawn at once, the marks, and the card folding on evidence.
   - Never carries a message, and never reads a state that isn't true. Met by G2 and G7.
2. **The Assistant.**
   - Gets every message meant for it, in order, whole, with the facts in it. Met by the kinds' rules and G8.
   - Is never held by its own question to the developer. Met by `hand-up` as a record.
   - Knows what its staff are doing without reading screens. Met by Agent state and `messagesOf`.
   - Can settle, hand up or take back, and each is one call.
3. **A worker or reviewer.**
   - Asks once and is answered once. Never asks the developer. Met by `question` and `settle`.
   - Can have more than one thing open, and can wait on any of them by id.
   - Is told when a setting it runs on changed, and isn't typed at while its own prompt is open or it is paused.
4. **Failure.**
   - A crash, a restart or an update: every message is a row first (G1), a half-done send is `unknown` and is checked
     against evidence (G3), state is read again from a snapshot.
   - An unreachable machine or a dropped link: `held` with its cause; pull where push can't reach.
   - An agent that dies: its messages are `held` for the role, and go to the agent that takes the role next. A
     message is for a role, not for a terminal.
   - Shepherdr itself away: the page says so; the developer's taps stay Sending under their own ids.
5. **A standalone product.**
   - The fork will stop merging upstream, so the core is designed whole and as ours: one envelope, one outbox, one
     closed list of kinds, in our own files.
   - It asks nothing of a developer's own agent files. The kinds and the rule are data the tool reads, so the same
     flow holds in any repo with any coding agent.
   - What upstream does that is worth taking as an idea is in the table below. Each is already in main (3.2.31) and
     is kept as behaviour. None of it is kept as a second path.
   - Where the unfork point fits is proposed under [Build order](#build-order).
6. **Industry practice.** The next two parts.

**Upstream's ideas this design keeps,** each with upstream's own change (its pull request number in its repo, read
from `git log upstream/main`) and where it lives here:

| Upstream's idea | Its change | Here |
|---|---|---|
| Messages between agents show as a row you can open | upstream 1351 | The quiet line per conversation (decision 3) |
| Task news is a quiet row, never the Assistant's own message | upstream 1348 | Kind `news`; #653's mark on every message that isn't the developer's |
| A message row only from a real send | upstream 1470 | A row is the outbox's record; the page draws nothing else |
| An answer waits on a machine the asker fetches from | upstream 1453 | Pull, through `_receive` ([Other machines](#other-machines)) |
| Alerts that mean you; Needs you as one rule | upstream 1633, 1167, 1171 | Needs' two levels: only a Level 2 need alerts |
| A card for an agent stopped at its trust screen | upstream 1525, 1630 | Kind `prompt`, from Agent state's `asking`, kind trust |
| A reviewer's wait at turn 0; a reviewer that never starts is caught | upstream 1516, and the turn-0 fix of 26 November | Agent state's starting, and its limit ([G7](#g7-never-stuck-unseen)) |
| No system notification while the app is on screen | upstream 1316 | The developer's mark: Delivered when a page showed it |

## Industry practice

Primary sources, read for this spec. Where a page could not be read, it says so and is not quoted.

| Practice | Source | What we take |
|---|---|---|
| Store the message in the same transaction as the change; a relay sends it later; it may send more than once, so consumers must be idempotent | Transactional outbox, microservices.io/patterns/data/transactional-outbox.html | G1, G6 |
| The client makes the key before the first try; the same key returns the first result; the same key with other content is an error; "a network timeout means no confirmation, not no write" | Stripe's idempotent requests (docs.stripe.com/api/idempotent_requests); the IETF's Idempotency-Key draft (datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header, an Internet-Draft, not a standard); NATS JetStream publishing (docs.nats.io) | The id, the print, `unknown` as its own state |
| Deliver at least once; the receiver acknowledges; a message not acknowledged comes back; one that keeps failing is set aside where someone sees it | Amazon SQS standard queues and dead-letter queues (docs.aws.amazon.com); NATS JetStream acknowledgements: ack, nak, term, in progress | The marks; `failed` as a shown state and never a silent drop. We take evidence instead of an ack an agent would have to remember |
| An alert keyed so that the same thing raised again updates the open one; acknowledging stops further notifications; unacknowledged ones escalate after a set time | PagerDuty's events and escalation policies (docs.pagerduty.com) | Natural-key ids; one alert per need; escalation only by the Assistant's hand-up or no Assistant running (#883: Late after marks late, never escalates) |
| A task's states include "input required" and "auth required" as their own interrupted states; messages carry an id made by the sender; outputs are artifacts, not messages; the first event of a subscription is the current state | Google's A2A protocol, v1.0 (a2a-protocol.org/latest/specification) | `asking` with its kind; the review result and the hand-in as records; snapshot first |
| A typed request for the human's input with accept, decline and cancel; a dropped stream resumes from the last event id; a disconnect is not a cancel | Model Context Protocol, 2025-06-18 and 2025-11-25 (modelcontextprotocol.io/specification) | Every `wants: answer` kind has a closed set of ways to close, "no answer needed" among them |
| Notify by who it is for: direct messages and mentions alert, the rest is there to read; each notification says why you got it; done removes it | Slack's notification guides (slack.com/help), GitHub's notifications docs (docs.github.com), Linear's inbox docs (linear.app/docs) | The developer's messages alert; agents' messages are lines. The card says why it is theirs |
| Marks on a sent message: sent, delivered, read; a failed one says Not Delivered with Try Again | Apple's support page on a message that wasn't delivered (support.apple.com/en-us/118433); Telegram's FAQ on one and two checks (telegram.org/faq); Matrix's client-server spec on transaction ids and receipts (spec.matrix.org) | The marks' words, and Send again on the message itself |
| Show the result of an action at once and put it right if the server says otherwise | React's `useOptimistic` (react.dev/reference/react/useOptimistic) | The tap drawn at once, rolled back when refused |
| 0.1 s feels instant, 1 s keeps the flow of thought, past 10 s people need a progress mark | Nielsen Norman Group, response-time limits (nngroup.com/articles/response-times-3-important-limits) | The tap within 0.1 s; a mark that hasn't moved in 10 s shows since when |

**Could not be read** (their pages are scripts or refused the read): WhatsApp's page on its check marks, Signal's
support page, Apple's Human Interface Guidelines on feedback, Slack's own account of clearing a notification across
devices. Nothing here rests on them.

## Software factories and multi-agent systems

Read from each project's own pages. Kept to messages, bringing in the human, acknowledgements and stalls.

| System | What it does | We take | We turn down |
|---|---|---|---|
| **Gas Town** (its repo's README, glossary and escalation doc; the launch post could not be read) | A Mayor coordinates; workers run what is on their Hook ("If there is work on your Hook, YOU MUST RUN IT"); work lives in git-backed Beads, apart from any agent's memory; mailboxes and nudges; a Witness "detects stuck agents, triggers recovery (nudge or handoff)"; escalation by severity, with re-escalation when nobody acknowledged | The work and its messages outlive any agent's session: a message is for a role. A stall is found by a watcher and answered with a nudge first. An escalation has an explicit acknowledgement | Email and SMS by severity: we have one level that is the developer's, and their devices' settings. A heartbeat chain every 3 minutes: herdr-core's events and its 15 s heartbeat do it |
| **Factory's Droids** (docs.factory.com: hooks) | Permission prompts are a named notification; hooks decide allow, deny or ask at fixed points | An agent's own prompt is its own typed thing, with a reason | Answering a permission for the developer by a rule we add: promise 5 |
| **Devin** (docs.devin.ai: Slack) | Asks in the thread it was started from; shows a chip "working / blocked / done"; marks a finished run on the message | One place to ask; a state word on the work, visible at a glance | Asking the human from every session: here staff ask the CEO |
| **GitHub Copilot's cloud agent** (docs.github.com) | Reports through a pull request and session logs; steering is taken "after it finishes its current tool call" | A message to a working agent waits for a safe point, and says so (`held`: working) | The pull request as the only channel |
| **OpenAI Codex cloud** (its docs) | A task keeps working while the computer sleeps; it "pauses when it needs a decision"; notifications set to never, in the background only, or always | Alerts as a setting of the device, not of the message | Nothing |
| **MetaGPT** (arxiv.org/abs/2308.00352) | Roles pass "documents and diagrams (structured outputs) rather than dialogue", which "reduces the risk of hallucinations caused by idle chatter"; a shared pool with subscriptions | Typed kinds with facts in them, over prose between agents | A shared pool every agent reads: here each message has named recipients |
| **ChatDev** (arxiv.org/abs/2307.07924) | Two-agent chats per phase; the assistant asks for specifics before answering; a phase ends on a marker or after 10 rounds | A conversation has one explicit way to close | A round cap as the way a talk ends |
| **LangGraph** (docs.langchain.com: interrupts, persistence) | `interrupt()` pauses for a human and resumes with their value; needs a checkpointer; the node restarts from its start, so side effects before the pause "should (ideally) be idempotent" | The human's answer is a value that resumes exactly the thing that asked. Effects apply once per id | Nothing |
| **CrewAI** (docs.crewai.com: processes) | A manager agent "oversees task execution, including planning, delegation, and validation" | One orchestrator per crew, as the Assistant is per project | Nothing |
| **AutoGen** (microsoft.github.io/autogen) | A user proxy "blocks the execution of the team until the user provides feedback", and that "cannot be saved or resumed"; a handoff to the user ends the run instead; Magentic-One's orchestrator keeps a task ledger and a progress ledger and re-plans when "progress is not being made" | Asking the human must never block the team: `hand-up` is a record (#756). A ledger apart from the agents | A blocking question tool for the orchestrator |
| **Anthropic's posts** (anthropic.com/engineering: multi-agent research system, building effective agents) | A lead agent delegates; each brief needs "an objective, an output format, guidance on the tools and sources" and "clear task boundaries"; waiting on each set of subagents in turn is a bottleneck; resume from where the agent was | The orchestrator as hub; held messages and events instead of waits in sequence | Nothing |

**What they agree on, and so do we:** one orchestrator as the hub; a record of the work apart from any agent's
memory; typed messages over prose; the human is asked through a typed pause that resumes with their value; stalls are
found by a watcher, never left to the agent that stalled.

**Where the pages are silent:** only Gas Town documents stall detection and an acknowledgement, and none of them
documents a mark per recipient. That part of this design comes from messaging and queueing practice, above.

## Every issue, and the part that fixes it

Found by searching our issues, open and closed, for: messages, delivery, waits, asks, alerts, news, turn 0, trust
screen, idle, lost, twice, setting and their neighbours (385 issues read by title, the key ones in full), the
Feedback list, #774's own lists, and the end-to-end run's findings (#730).

**Parts:** K the kinds table and its rules · U [Moving up](#moving-up-when-a-message-becomes-the-developers) · E
[Events](#events-what-an-agent-or-a-machine-is-doing) · G1 to G9 [the guarantees](#the-guarantees-and-how-each-is-kept)
· S [On screen](#on-screen) · T [Settings](#settings-a-change-a-proposal-and-its-undo) · M
[Other machines](#other-machines).

### Open issues

| Issue | What goes wrong | Fixed by |
|---|---|---|
| #274 | The app's yes can't be told from an agent holding the service's token | The record's `by` comes from the caller check, never from the caller. The check itself is #750's |
| #285, #736 | Reviewers stop on a trust screen at start; Codex keeps its own hook trust screen | E: a start screen is `asking`, kind `trust`, from its first event; K: `prompt` |
| #438, #595 | Work never stalls unseen; each promise shows its failure state | G2, G7 |
| #444 | A wait returns idle at turn 0 while a Codex reviewer works | E: Starting |
| #571 | Questions say what each option changes | K: every option says what it changes |
| #572 | A chat message answers an open question card in words | G4: `settle` takes words. The card's own entry for it stays that issue's (milestone 5) |
| #573 | The Assistant acts as the developer; only it asks them | The company's four rules; U |
| #588 | Every setting enforced, or shown as advice | T: what the tool enforces follows the live value; the rest travels as a `setting` message and is advice. Which is which is the Settings module's |
| #593, #773 | An ask between Assistants is followed to done | M, with agentic.md's `project_asks` on Delivery |
| #594 | Every hand-in lists what was decided on the way | K: a `hand-in` is a record with that list in it; a message carries the facts |
| #596 | A page that can't reach Shepherdr says so | S: the tap stays Sending and the page says it |
| #599 | A save Shepherdr couldn't confirm is flagged | K: a `hand-in` names the last save that was confirmed, and says so when the newest wasn't. The check of the save is not this spec's |
| #598 | Each message shows delivered, not delivered or not yet confirmed; a resend is never acted on twice | G1, G2, G3 |
| #600 | Trust, permission and sign-in prompts relayed with a recommendation | K: `prompt`; E |
| #602 | Every switch shows where its value comes from | The Settings module's. T adds who changed it and each agent's mark |
| #605 | An agent or model that can't run shows which role is blocked | E: gone or starting, with herdr-core's reason; a message for that role is `held`: no agent in that role |
| #634 | The overdue list can lose its overflow notice | The interface: `messagesOf` says how many it left out |
| #642, #644, #663 | A queue notice or a closure notice is dropped, told stale or told twice | G2: no row is dropped by age or because its terminal is gone. G3: the id tells it once. A notice nobody needs any more is withdrawn by `settle`, and that is recorded |
| #657, #731, #732 | A question card's answer reaches the worker twice, or not, or differently per task | G4 |
| #696 | A project went idle with fixable work and nothing told the developer | G7: a project at rest with open work is an event. What it then starts is Autopilot's |
| #698 | Reading a reviewer's findings means scraping its terminal | K: `review-result` is recorded as text first |
| #702 | A task waited hours after the Assistant answered its wait news with no reply | K: `wants` belongs to the kind; "no answer needed" closes |
| #705 | A task queued a follow-up its Assistant didn't know of | K: `news`, "added by another task" |
| #711 | Settings flip between defaults and the developer's own | T: one `setting` message per real change, by id |
| #714 | A task's question went unseen for over an hour | G4: several open conversations, no single slot |
| #715 | A worker its shell holds before it starts reads Agent stopped | E: Starting |
| #741 | A review wake's screen check and its send are two reads | G9: send only if idle, checked by herdr-core at the send. A screen read never clears a send: where herdr-core can't see a prompt, the message is held. Slice 5's test opens a prompt between the read and the send |
| #756 | Asking the developer stops the Assistant answering its tasks | U: `hand-up` is a record |
| #762 | Messages are cut silently | G8 |
| #750 | The developer's holds cleared by an agent's relayed go-ahead | Not this spec's: the Merge gate's. Delivery records who settled |
| #503, #556, #655, #673, #674, #727, #747, #754 | An unreviewed hand-in says so; a final check's refusal; a hold's wait on the card; a task waiting on another machine's task; Triage's holds; a provider's plan-limit stop; snooze | Not this spec's: the Review ledger, the Start gate and Needs. Their notices travel as rows (G1), so none can be skipped or lost |
| #730 | The last mile | K: `landing`, asked once per thing decided. Its id is the Merge gate's decision id for what is decided: a fix that changes no reviewed code keeps it and doesn't ask again, through an approval carried to the new pair, and an approval only ever lands the exact head and base it names ([Ids that another module owns](#ids-that-another-module-owns)) |

### Closed issues: what they fixed is kept

Each of these was fixed on the old paths. The rebuild keeps the behaviour, and the slice that replaces a path carries
that issue's test through the new interface.

| Kept by | Issues |
|---|---|
| K, U: no card unless it is the developer's; the Assistant's waits stay quiet; who asks is named | #29, #114, #217, #416, #476, #495, #551, #639, #799, and Needs you 1 to 6b (#77, #78, #108, #122, #137, #147, #167, #204) |
| E: turn 0, start screens, a stuck start | #212, #257, #335, #336, #338, #339, #341, #346, #354, #377, #421, #424, #446, #560, #562, #784 |
| G1, G2: nothing lost, every wait with since when and cause, held lines honest | #59, #80, #381, #474, #535, #536, #591, #592, #597, #671 |
| G7: a stall found and shown; one from a fact told to the Assistant first, one from a limit only shown; a resting task with owed work is told | #215, #311, #488, #706, #783 |
| G3, G4: told once, answered once, in order | #278, #533, #568, #580, #646 |
| G9: the mark, the draft, the notice that never ends a turn | #7, #12, #55, #653 |
| K: a review's result recorded then told, and its worker woken for it; a restart doesn't end a round | #4, #434, #544, #725, #775, #787 |
| S: alerts as a list on every device; cards grouped; open questions pinned; a hook's question answered in the app | #37, #42, #45, #62, #96, #166, #258, #279, #670 |
| T: a failed switch is shown; a rounds cap follows the live setting | #527, #601 |

### From #774's lists and the Feedback list, with no issue of their own

| Finding | Fixed by |
|---|---|
| An ask to a busy Assistant is sent again by hand (3333789d71) | G4, G5: held, and sent on the event |
| `wait-for` can't wait on an ask's answer, or on another task (56e9c3f4ef, bd96aa3d5b, b6d0009aef) | G4: wait on a conversation by id |
| A wait reads "answered already" while its task shows it open | G6: closing and clearing are one write |
| A message never marked delivered while its agent's own dialog is open; one shown as went that never arrived (9b5130b555) | The marks: Delivered needs evidence; G9 |
| A held artifact answer says Sent (2f288a1d17) | The marks, on the artifact's page too |
| Four writers share one alert label (4b5aa9627a) | G1 |
| An Assistant's plain chat reply closes a task's ask as unanswered (f653d48a01) | G9: the one envelope |
| Untagged notices every reader must guess (35f1316268) | G9 |
| A decision arrives cut off; the 300 and 40 character limits found only by hitting them (08e1826117, ce5f18fd52, b4bd07d918, 55dbdb788a, 356a24ff47, 30b68d0424, 925a04684b, 5fc6a40d4c, 8f84a5f7fc, d6b9574f4c) | G8 |
| Two mid-turn messages, the second replacing the first (c34cf3a5d6) | G4: order kept |
| Main-moved heads-ups keep arriving at a paused task (b31508bb21) | G7 |
| A Claude worker's first prompt is lost behind the trust screen (e648c03419) | E: Starting; the first message is a row, `held` until the screen is gone |
| A reviewer on a trust screen reads as running; a worker blocked by its own permissions reads Working for 15 minutes (09c962e817, 6782222e63, 73400aba24, d171be5298) | E |
| A worker that rests reads done, not idle (ef59c9f004) | E |
| A task's reviewer missing from the agents' list (8f54e1fcf7) | E: one list of a task's agents |
| A reviewer that ends with no words gives no reason; a failed reviewer reached the developer as "passed with no findings" | K: `review-result` records "no result" with its reason |
| A refused reviewer's retry is a typed command, not a tap | S: Send again and retry are on the line. Whether a retry is allowed is the ban rules' |
| A small fix after a landing decision asks for it again (b13957e95f, 9a87768324) | K: the `landing` id is what was decided |
| A landing question past its deadline has no card with choices (1047549b13) | U |
| A home project's question to Everything's Assistant shows as Needs you (0cae0bc0ae) | U: the owner comes from the rule alone |
| The Assistant's ordinary reply became "asks you" with a red dot, read off its words (d712b176f6) | U: an ask to the developer is a `hand-up`, never read off words. Slice 10's test; slice 15 deletes the word list |
| A tap on that Needs you row does nothing while its chat is open (fa175e12ea) | S: a Needs you row opens what it stands for. Slice 10's test |
| The Assistant told a task a wrong fact about rounds or main (39014cd4bc, d7d95d86d1) | K: a message carries the facts |
| An answer can't be recorded after the worker's turn ended (c618dd244a) | G4: `settle` needs no live recipient |
| No way for an Assistant to propose a switch on a card (58ae1efa8c); a switch turned on with nothing saying who did it (107a5421c9) | T |
| "The task list is busy" rerun by hand (631898790e) | G6 keeps the lock's work small: one write per change, no sends and no remote reads under it. The retry itself is the store's |
| The Assistant offered to press keys in a reviewer's trust screen; closed a task when asked to merge; said an agent would do work it never started; suggested working outside Shepherdr | K: `prompt` says where it is answered and by whom. The rest are the Assistant's template and the Start gate, not messages |
| A task widened after its only review round ships unreviewed; a conflict found only at hand-in; the Backup agent row | Not this spec's: the Review ledger, the Merge gate and Settings |

### From the end-to-end run (#730)

Its second run found, in six setups: a reviewer on Codex's trust screen counted as another setup's wait, a setup that
sat 15 minutes until "stuck" because the trust screen was not seen, and a "Merging" card for 78 seconds while main
was already red. The first two are E (a start screen is `asking` from its first event, per agent, by label). The
third is the Merge gate's, and its hold is a row the moment it exists (G1, G5).

## Build order

**The one order is [rebuild.md](rebuild.md):** its layers, what each needs first and what runs beside it, with
four steps this list didn't have (the task store, install health, guards, checks run for the reviewer). This
section keeps what each of this file's fourteen rows builds and proves, which rebuild.md's layers take in by the
row's number ("Why this order" there maps each row to its layer). It came from Codex's second round on how
Shepherdr reacts ([How Shepherdr reacts](#how-shepherdr-reacts)), with its rows mapped onto this file's tasks A to
P and slices 1 to 15.

- **A row's tasks keep their own proofs** ([What each task builds](#what-each-task-builds)) and their slices'
  must-keep tests (the slice table below). Each pull request deletes the path it replaces.
- **Latency figures are proposed p95 targets** for eligible work on healthy links. Durable commit, delivery attempt,
  receipt and render are measured apart.
- **The table is listed in rebuild.md's layer order** and says what each row builds and proves, not when: a row's
  number is only its name, and where the text says "row n", read that row's layer. When each starts, and what it
  needs first, is rebuild.md's alone.

| Row (its layer) | What it builds | Tasks, slices and module steps | Proof |
|---|---|---|---|
| 1 (layer 1) | **Baseline.** A throwaway timing harness for an answer, a prompt, a task start, a review, a check, a settings change and a reconnect. Test fixtures only. Also the bridge measurement: how the service will read the conversation store ([the rule](#the-conversation-store-sqlite-for-one-aggregate-only)) | — | Before numbers, p50 and p95, for each flow, with idle reads and agent turns counted. The bridge path's p95 from commit to render, with the rule's verdict written down: the bridge stays (within 250 ms) or the service reads directly with `bun:sqlite` (over it). The numbers: [The baseline (row 1)](#the-baseline-row-1) |
| 2 (layer 2) | **The contract.** The eight acts, the schemas, role profiles, transitions and fixtures, read by Python and TypeScript; AsyncAPI describes the interface; the generated enums | A; slice 1 | Python and Bun give the same answer on every fixture. A new role uses an existing act and can't grant itself the owner's authority |
| 3 (layer 3) | **Prepare the modules.** Needs' rule read-only, then its early readers: counts, the task card's visibility, push and Glance. Not the question tray, voice or Radar: they move in row 8, at settlement's cutover, once every open question has a record of its own. Then (decision 7: upstream syncing stopped, this row goes ahead): split the shared engine files, then Effective settings' read declaration. The Start gate's start intent follows the split | Needs step 1, and step 2 up to push and Glance; deep-modules.md's "split first" with the two port files; Effective settings slices 1 to 3; the Start gate's slice 1 | Today's behaviour and saved schedules pass. Each effective value names its source on the page (`setting get` is proven in row 13). Needs' counts differ from today's only by named fixes. The tray still pins every unanswered question card and typed ask. Add for later starts nothing, and its row says "Not started" and who added it; Start adds and starts in one write |
| 4 (layer 6) | **Agent state.** herdr-core's watch, snapshot and prompt observations, normalized; each harness adapter's declared signals | B and C; slice 2 | On Claude Code, Codex, pi and opencode: each one's supported signals recorded. Prompt-to-screen and exit-to-observer latency against row 1. A missed event forced, and recovered from the snapshot |
| 5 (layer 7) | **Alerts, then the outbox.** Alerts as durable Needs rows. Then the conversation store: the scoped repository, its schema migrator and change log, proven by one real Delivery write through a reader | D; slices 3 and 4; Delivery's first slice | Two alerts at once both survive. A crash before the commit, and one after the commit before the wake: replay finds the row once. A reuse of an id with other contents is refused. An interrupted import runs again and changes nothing |
| 6 (layer 8) | **The Review ledger, then the Merge gate's foundations.** Verdicts kept by slot and attempt. Pull request and check observation in one budgeted observer. The final verification and the durable landing intent stay in the gate | Review ledger slices 1 to 5; Merge gate slices 1 to 4, `merged(t)` among them; Needs step 3's holds, as the gates return them | Two slots keep two verdicts. A refused review holds. No stale head or base lands. Check-to-screen latency and GitHub requests per hour against row 1 |
| 7 (layer 9) | **Safe delivery and settlement.** On one side the send gate and its evidence; on the other the conversations' moves, `settle` and `wait-for` by id, built and shadowed here. The answer paths, the open waits and the question tray, voice and Radar move to them in row 8's layer, all at once (rebuild.md, layer 9's "Settlement's cutover") | E and F; slices 5 to 7; Needs step 2's last readers; Needs step 3's waits and hand-ups | The send gate, live: a prompt that opens before the send holds it, and ambiguous or rotated evidence stays Not yet confirmed. Settlement, at its interface and in shadow: two answers at once, one wins, and a reconnect returns that same result. Slice 7's review-result and landing-pair cases pass at Delivery's interface on stub ledger ids and a stub `carries`; rows 9 and 10 run them end to end. Decision 10's repro is a test here |
| 8 (layer 10) | **Authority, fan-out and wakeups.** Settlement's cutover first, after the authority boundary: the answer paths, the open waits and the tray, voice and Radar move together. Then live policy applied; covered questions settled; durable marks published. Keyed reconciliation, the stall display and repair counts wired. The token rules' filter, coalescing and references, with the budget replay | G, H and I; slices 8 and 9; Needs step 4 | A question card and a typed ask stay pinned until answered, and a live answer reaches its asker with the Assistant down, through the new path. With the sweep off, one answer wakes every eligible recipient while an unavailable one stays Not yet confirmed, with its cause. A dropped wake is recovered by the sweep and counted. Silence changes only what is shown. A settle reads Who decides as saved at that moment (slice 8's test). The budget table holds on a recorded day |
| 11 (layer 12) | **The page, then the service's sends.** Quiet lines, pinned cards and marks over the WebSocket's revisioned patches and resume; then the old send paths move | M; slices 10 and 11 | **250 ms** p95 commit to render, locally, and the bridge rule applied again on this flow. Phone and desktop, two tabs, a lost response, a stale cursor and a slow tab. Decisions 1 and 2 as the developer sees them: a tap shows Sending in the button's own place within one frame, with no layout shift (the card's box and its neighbours' positions measured before and after); with the asker's receipt held back, the answered card stays in place after the answer and after a reload, the red dot already gone; when the receipt comes it folds, keeping the scroll position and focus, also with a long chat scrolled up; each recipient's mark reads Not yet confirmed until its receipt, and the line stays amber while one recipient waits and the others have it; a held recipient reads "Not yet confirmed" with its cause and since when ("Not yet confirmed: working, since 14:02"), never "Waiting" |
| 9 (layer 13) | **Task and review actions.** Revisioned directives in the Start gate. Review requests and results through the ledger, each result owed by the ledger's record until Delivery has it. Scheduler passes move to owners' commits and Agent state as each path is proven | J and K; the Start gate's holds (its slices 2 and 3) | A stale directive is refused, the right task resumes, and a review result wakes the right worker with the round's delta. A stop after `reviewed` saved the verdict and before `deliver` committed: the worker is still woken, once, under the result's id. Start and result latency measured, with the web service stopped too |
| 10 (layer 15) | **Continue the hand-in.** Typed landing decisions connected to the Merge gate: `carries`, an approval per exact pair, each decision owed by the gate's record until Delivery has it | L; the Merge gate's slices 5 and 6 | An approval continues the current pair once, with no second ready. A stale or unauthorized approval is refused. A stop between the gate's record and the store's write, for a carried approval and for an open card: the replay makes the current pair's `landing` once, withdraws the old, and never reopens a superseded pair; two moves (A to B to C) during the stop make only C's. A tap on the old pair in the gap is refused and the card redraws on the current pair |
| 12 (layer 16) | **Other machines, then asks between projects.** herdr-core's links, with receiver-opened catch-up where only that direction works | N; slices 12 and 14 | Two throwaway cores converge after an outage, with one-way reachability and a lost receipt. **1 s** p95 commit to peer receipt on a healthy link. With no other traffic, a pull-only receiver finds a first row and resends a lost final receipt on its 15 s pull timer, not the 5-minute sweep. A project ask respects the receiving switch and makes one task on retry |
| 13 (layer 17) | **Settings' write side, then its travel.** Settings' journal, proposal and undo on Needs first; then the coalesced Delivery marks | Effective settings slices 4 to 6; O; slice 13 | A crash between the save and the notice: the newest effective value survives, and each agent is told once. Who decides revoked while a settle runs: the settle commits before the save, or after it under the new value, or is refused; never after the save under the old one. A crash between the save and its copy in the store: a settle is refused until the copy is written. A passive setting change starts no agent turn. What the developer sees (deep-modules.md's decision 4): every setting shows its effective value with where it came from, a value set on the task itself says so, and a change to any key mid-task (the five once kept from the brief included) is enforced at the next gate decision; a Don't ask again shows beside its setting with Undo, and Undo there lifts it; with Merge at Wait for my Accept, every row it makes moot still shows its effective value, source and Undo; a changed setting shows, per running agent, whether it has the new value yet, and a start-fixed one (agent, model, effort) says it changes at the next start. Each retired key is gone from the page and from `setting list` |
| 14 (layer 18) | **Retire the old paths.** Outstanding records migrated, commands, templates and fixtures taught, each bypass removed in its owning module, the guards on. Peripheral refreshes converted only where row 1 shows a delay that matters | P; slice 15; Needs step 5 | The six end-to-end setups pass. Guard tests catch old sends, a second writer and an ask read off words. Before and after: latency, idle reads, agent turns and sweep repairs |

### The baseline (row 1)

Row 1's before numbers, which later rows compare against. Rerun them with `python3 test/timing.py flows` and
`python3 test/timing.py bridge` (docs/develop.md, "The timing harness").

**How they were taken.** The figures were measured on 2 December 2026, at night, on the machine that serves the web
app (Linux, 32 cores), on throwaway cores and services; the live one was not touched. The 1-minute load average stayed between 1.0 and 3.6. The settings and review flows are
from a second rerun on 2 December at midday (load 0.6 to 1.5; the settings flow on a rig of its own), after layer 1's second part corrected how they are
counted: a settings change's turns count only its own window (a later Proof-off notice, from another flow's setup, was
credited to an earlier sample), a browser error leaves the worker's and the page's figures (its own is "unmeasured",
never a slow screen), a figure with no attempt says "no sample", and the screen's gap after the socket is each change's
own pair, not two p95s subtracted. The other flows' figures stand as measured: their gap was a difference of p95s, so
read it as "about", and their next run gives it paired.
- **The setup:** one throwaway herdr-core and one throwaway service from this checkout. The built web app runs in a
  headless Chrome with its Tasks pane open, and a second page listens on the service's WebSocket.
- **The agents:** stand-ins with Claude Code's name, status signals and session log (`test/timing_agent.py`). They
  take a turn in 50 ms and call no model.
- **Samples:** 10 per flow, in ms from the change. A percentile counts every attempt that reached its change, a
  failed one too: a figure that never came is the slowest, shown as ">" and how long it was watched (150 s, or the
  review's 90 s wait). A setup that failed before the change timed nothing; it is counted apart. A figure no attempt
  reached says "no sample", never a percentile. None failed here.
- **Columns:**
  - *Seen*: the first frame that shows the change. Each flow checks the page itself on every frame (a look): a task
    row's status, its words, the reviewer in a task's thread, the Proof switch in Settings.
  - *Socket*: the message carrying it reaches a page's WebSocket.
  - *Received*: the agent's terminal or command gets it.
  - *Turns*: the agent turns the flow caused. That is each brief started and each message typed in, matched to the
    flow's task by its agents and by the words that name it, however late, and each to one flow only. A notice
    counts only in the terminal it is sent to: a settings change's in the Assistant's.

| Flow | The change | Seen p50 / p95 | Socket p50 / p95 | Received p50 / p95 | Turns per run |
|---|---|---|---|---|---|
| Task start | Start on the page | 407 / 438: the row says Working | 402 / 431 | 267 / 294: the worker starts | 2.0 |
| Answer | The Assistant runs `answer` | 5 099 / 16 549: the row stops showing the ask | 348 / 790 | 1 547 / 2 191: the asker's `wait-for` returns | 3.5, with the ask |
| The ask before it | The worker runs `ask` | — | — | 31 079 / 31 682: the Assistant is told | — |
| Prompt | A trust prompt on a worker's screen | 162 / 170: the row says Needs you | 156 / 157 | Nobody is told by Shepherdr; the Assistant gets herdr-core's notice | 1.0 |
| Review | The worker runs `reviewed` | 557 / 1 035: the task's thread shows the reviewer; 112 / 569 after the socket, change by change | 437 / 483 | 331 / 348: the reviewer starts | 5.6, the whole round |
| Reviewer done | The reviewer ends its turn with its verdict | 992 / 1 007: the thread shows the reviewer done, not the verdict; 416 / 431 after the socket | 572 / 591 | 15 / 19: the worker's `wait-for` returns; 436 / 458: the worker's `reviewed` has the verdict's own words | — |
| Check | A check fails on GitHub (a fake `gh`) | 71 225 / 72 275: the row says it failed | 71 209 / 72 264 | 71 049 / 72 105: the worker is told | 4.9 |
| Settings change | Proof switched, with Settings open | 166 / 167: the switch moves; 10.6 / 12.0 after the socket | 156 / 156 | 10 705 / 15 797: the Assistant is told | 1.0 |
| Reconnect | The network goes away, a task is added, it comes back | 810 / 830: the app shows the new row, reconnecting by itself | 2.3 / 3.4: a page's first snapshot, without the new task in 10 of 10; 35 / 41 to the current state | — | 0 |
| Restart | The service process restarts | 516 / 524: the app is live again | 499 / 500 | — | 0 |

**Restart in detail:** `/api/state` answers at 106 / 127. The install's own check, `tools/sync/install.py`'s
`web_served` with its retries run against the throwaway, passes at 2 002 / 2 016. Its first try comes while the
service is still down, and its next try is 2 s later. That is well inside the 30 s it allows.

**The verdict on screen is not measured:** the app draws no mark of a review's verdict. The worker's next steps show
it.

**The review prompt:** 3 001 characters, the reviewer's whole brief for a one-line change.

**The big list:** 220 tasks, 988 KB in one task list. The task-start, answer, reconnect and restart flows ran again
with it loaded:
- the task start: seen 443 / 1 295, received 289 / 1 241;
- the answer: seen 20 432 / 21 278, on the socket 1 694 / 2 374, received 2 267 / 3 761;
- the ask reaching the Assistant: 36 961 / 37 955;
- reconnect: seen 816 / 821;
- restart: seen 523 / 532, healthy at 2 002.

**Idle, per hour:**
- With a page open, the throwaway started about 18 000 programs. About 12 800 were `ps`, about 2 900 were `gh` and
  about 1 600 were the service's task-list read.
- The page got about 4.7 MB, in about 900 patches.
- No agent turns were started.
- With no page open (both pages gone), about 16 000 programs started. With the big list loaded, about 16 000 to
  20 000 started, and the page got 4.7 MB.
- **These counts follow the tasks at work.** They were taken after the flows, which leave dozens of tasks at work.
  - **With none at work** (an earlier run), the service started about 2 000 programs an hour and sent the page
    130 KB. About 1 300 of those programs were the service's task-list read (`core/tasklists.js`'s READ_CHANGES). It
    runs through `hc exec`, about every 3 s. There were no `ps` or `gh` calls.
  - **With three tasks at work,** the scheduler started 600 to 1 200 `ps` an hour, and the page got 740 KB.
  - **So the scheduler's `ps` grows with each task at work.** It is the largest idle cost, and row 14's to cut.
    ("python3 gh" is the rig's fake `gh`, started by the scheduler.)
- **What these counts miss:** they are programs seen in `/proc` (Linux only), so a read the service makes in its own
  process is not counted. The last part's idle count, below, has the task store's reads and saves, from the kernel.

**What the numbers say for later rows:**
- **Where an agent waits by itself, it hears quickly.** A start takes about 270 ms, and a reviewer's end wakes its
  worker in about 20 ms. Where a poll stands between, it hears slowly:
  - An answer's spread, 1.5 to 2.2 s, is `wait-for`'s 2 s poll. Row 7's `wait-for` by id.
  - An ask reaches the Assistant in about 31 s: the news outbox's settle plus scheduler rounds. Row 8's wakeups.
  - A settings change reaches the Assistant in 11 s at p50 and 16 s at p95: its look. Row 13's target. It is
    measured first, on a rig of its own: run after the review flow (which sets and resets settings by file), the
    first of 10 never reached the Assistant within 150 s, in two runs, while the flow alone told all 10. The rig's
    own file writes probably left the Assistant's last-told state in the way; this run's flow order puts the settings
    change first. Whether a notice can be lost that way for a person is not shown.
  - A failing check reaches the page and the worker in about 71 s: the next GitHub look. Row 6's target.
- **What the developer sees can lag the socket by seconds.** An answer is on the socket in 0.35 s, but the row keeps
  showing the ask for 5 s at p50 and 17 s at p95, 20 s with the big list. The row's words come from another field,
  which the scheduler's round refreshes. Row 7's answer, and row 11's 250 ms, are measured on the screen.
- **Elsewhere the screen follows the socket within about 10 to 20 ms,** except a review's reviewer, drawn from the
  thread's own jobs: change by change it is drawn 112 ms (p50) and 569 ms (p95) after the snapshot, and the reviewer
  done 416 and 431 ms after. The settings change's is 10.6 and 12.0 ms, paired; the others' (a task start, a prompt,
  a check) are differences of p95s, 7 to 13 ms. The prompt (170) and the settings change (167) are inside row 11's
  250 ms at p95. A task start (438), a review (1 035), the reviewer done (1 007), a reconnect (830) and a restart
  (524) are not.
- **A review's verdict reaches the worker's `reviewed` in about 0.44 s** (0.46 s at p95). The screen shows the
  reviewer done in about 1 s (1 s at p95). It never shows the verdict, so when the developer sees one is not measured.
- **A reconnect's first snapshot is stale** every time. The task added while away comes about 35 ms later, in the
  next push (#704). The app's own reconnect shows it 0.8 s after the network is back, most of that its own retry
  wait. Row 11's resume by revision fixes the stale snapshot.
- **A restart shows the app live in about 0.5 s.** The install's check passes at 2 s, because of its retry step.
- **Every flow with an agent spends turns that carry no decision.** A prompt and a review each start one or more
  turns from herdr-core's notices to the Assistant or the worker: a prompt shown, a reviewer exited. A review round
  costs 5.6 turns in all, and a failing check 4.9. Row 8's token rules count these.

**The bridge: 237 ms p95 on the serving machine. Decided: the bridge stays.**
- **The rule's verdict:** within 250 ms p95 on the machine that serves the web app, so the bridge stays and Python
  stays the one writer and reader. Measured there on a throwaway service, 1-minute load 1.2 to 2.2 on 32 cores.
  An earlier run the same night gave 243 ms (its load not recorded). Row 11 measures the real flow again under the
  same rule.
- **What was timed:** a fresh `shepherdr-task` process, with its package as installed, read the changed rows from a
  scratch store of a real day's size. The whole path from commit to render took 229 ms at p50 and 237 ms at p95 (40
  runs): 13 ms inside 250. A slower machine, or a heavier load, would go over.
  - **Starting Python and importing `shepherdr_task`** took 218 / 227 ms of that. This includes the modules its entry
    point loads first, but not their checks of the person's data. The installed copy keeps no bytecode of its own
    package (`sys.dont_write_bytecode`): 26 of its 145 modules had any here. So each start compiles the rest.
  - **The wake, the patch and the render** took about 17 ms.
- **Other ways, for comparison:**
  - the same process with its package's bytecode made first: 74 / 85 ms;
  - a lean Python reader with sqlite3 alone: 36 / 45 ms;
  - the direct read with `bun:sqlite`: 10 / 18 ms.

  Making the bytecode at install would give the bridge about 165 ms of room.
- **An earlier run is corrected here.** It made Python compile its standard library too, and put the bridge at
  380 ms.

**Layer 1's last part** (#827; taken on 2 December 2026 afterwards, on the same machine and kind of rig, the load
beside each run): rerun with `python3 test/timing.py fresh`, `store`, `thin` and `flows` (docs/develop.md, "The timing
harness"). Each figure is p50 / p95 in ms unless it says otherwise.
- **A fresh install's first task to done** (3 runs, each on a fresh `install.sh --root <scratch> --yes --no-hooks`;
  load 11.9 to 16; every attempted install is a sample, and **3 of 3 reached done**; an earlier 5-run set, load 6.8 to
  8.5, gave add-to-done latencies within 6 % of these, and an install p95 of 3.05 s against 3.7 s):
  - the install itself: 488 / 3 729 (the first run's install took 3.7 s, the other two about 0.4 s);
  - the service up from that folder, with its web app, its Assistant told its settings: 2 816 / 2 818 (the rig's own
    start);
  - the task added, on the page's socket: 434 / 453;
  - started, the worker has its brief: 406 / 472;
  - the worker's `ready` returns, with the pull request open: 619 / 716;
  - checks pass and it merges, done on the socket, from `ready`'s end: 10 184 / 10 235;
  - the whole way, add to done: 11 686 / 11 756. One agent turn per run, the worker's brief: `ready` and the merge cost
    none.
  - The done-wait was about 10.0 s in every run here and 5.1 and 10.2 s in two runs on a checkout: a wait with a step of
    its own, not a spread. Which poll it is was not traced.
  - A run that fails keeps what it measured (its install, its service, each step it got through, its turns); the steps
    after it read as the slowest, and "reached done" counts how many got there.
- **"Service answers after restart"** is the restart flow above, run again (4 runs, the rest of a run that was stopped
  to save time, so a spread and no p95; load 7.1 to 10.6): the app is live again at 507 to 515, `/api/state` answers at 85
  to 93, and the install's check passes at 2 002 to 2 043. The earlier table stands.
- **Reconnect's "snapshot is current"** (#704, the reconnect flow's `current`; 10 runs, load 7.4 to 11.0): the first
  snapshot after the network is back was **not current in 10 of 10**. It reaches a page 1.8 / 2.8 after it is open
  again, and the snapshot that has the task added while away comes 31 / 59 after (the next push). The app shows the
  row in 786 / 790. Row 11's resume by revision is what turns "not current" to "current".
- **Pause everything** (3 runs, load 5.2 to 29.2: other agents were working on the machine; a space with three tasks
  at work, each agent held in a turn for longer than a task counts as just started, and one schedule). Today it is
  `auto pause --space --all` and one `stop` for each working task: four commands one after another, run through
  `shepherdr-task` from the person's shell. From the first command's start (p50 / p95): the four commands are done at
  891 / 915, the page's socket shows the schedule off at 338 / 341, the last agent's terminal has taken its interrupt at
  864 / 886, and **every row of the web app, drawn, says Paused at 21 072 / 21 093**. **Agent turns: 0.** Nothing is typed
  into any agent (`stop` sends an interrupt, which the stand-in notes), so a pause costs no tokens, and the person's
  wait for the commands is the commands one after another, each a fresh Python start (about 0.2 s on a quiet machine).
  **The rows take 21 s because of the 20 s grace** (`GRACE_MS`, `core/tasks.js`): an agent that has just gone quiet
  still reads as at work for 20 s before its row says Paused. A probe of the same run, tracking all three tasks, showed their rows at
  `Idle` from 1.4 s and `Paused` from 20.9 to 21.4 s. **The first set of three runs of this flow, with the same code,
  said 1 096 / 2 534 (load 10 to 27) and does not reproduce: all three runs here, and the probe, are 21 s.** What made
  the first set fast was not found (a guess, not tested: an agent whose status had changed more than 20 s before the stop would be shown at once);
  take 21 s as the figure. A real agent mid-turn would take its own time to rest, which is not measured. **A task
  stopped less than 90 s after it started does not show it:** in a try, a row stopped soon after its start still read
  Working 70 s later, though its record said stopped at once (`core/tasks.js` counts a task as just started for 90 s,
  `STARTING_MS`; the likely cause, not confirmed). The figures above are for tasks older than that.
- **A review round as a flow** (3 runs of three rounds each on one task, no screen, load 5.0 to 5.8; a round is a
  commit, `reviewed`, the reviewer's verdict, and `wait-for` and `reviewed` again). The reviewer has its prompt at 289 /
  358, 309 / 351 and 299 / 308 in rounds 1, 2 and 3; the worker's `reviewed` has the verdict 944 / 965, 920 / 922 and
  915 / 921 after the reviewer ends its turn. **The prompt's size per round:** 3 021, 3 538 and 3 698 characters (the
  same each run): it grows by 517 and then 160. **Agent turns: 16 per run** for the three rounds and the task's start.
- **The task store**, in a throwaway home, no core, load 7 to 8 (a quieter machine than the first try's 14 to 21; every
  run's figure is kept in the JSON, failures too, with the load it ended in). The list is made as a busy project's: 220
  tasks and 974 KB, and 634 tasks and 8.5 MB (#820's largest real list): the task it has, and Done rows after it that
  are settled (finished long ago, their agents ended, no worktree, so the scheduler has nothing to end or tidy in them), a long prompt and many small
  records on each, so the parse is a list's, not one long string's. The file is dropped from the page cache
  (`posix_fadvise`) and read, 10 runs each; p50 / p95 in ms:

  | | 1 MB list | Largest real list |
  |---|---|---|
  | Read, cold, in the store's own code | 1.8 / 3.1 | 17.9 / 19.5 |
  | Read, warm | 1.4 / 1.5 | 15.0 / 15.9 |
  | `show`, cold, through the command | 228 / 238 | 387 / 399 |
  | `show`, warm | 237 / 268 | 381 / 392 |
  | `list --json`, warm (its output) | 219 / 227 (1.08 MB) | 351 / 356 (8.99 MB) |
  | One-task save, in the store's code (the whole file rewritten) | 7.6 / 8.2 | 58.5 / 61.3 |
  | One-task save, `edit` | 220 / 237 | 337 / 346 |
  | `edit`, while another writer saves back to back | 234 / 246 | 344 / 395 |
  | `show`, while it does | 239 / 264 | 395 / 436 |
  | The lock held by that back-to-back writer alone, of the time (39 and 33 saves, none refused) | 6.9 % | 27.6 % |
  | **With the real scheduler and 3 tasks at work** (45 s, nothing else running): lock held, by the scheduler and the service together | 0.5 % | 1.5 % |
  | The three tasks, after the window | all running | all running |
  | Task lists read in the 45 s, by the whole rig (the scheduler and the service) | 81 (79 MB) | 81 (692 MB) |
  | Task lists saved, in the 45 s | 0 | 0 |
  | Programs started, in the 45 s | 21 | 23 |
  | `show` of an active task, with the scheduler running | 262 / 296 | 461 / 490 |
  | `edit` of an active task, with the scheduler running | 223 / 230 | 365 / 371 |
  | **The service's own list read** (`readTaskLists`, core/tasklists.js, every call counted, both directions): the first read, request / response | 5.1 KB / 978 KB (1 call) | 27.5 KB / 8.56 MB (3 calls) |
  | The same, when nothing changed | 8.0 KB / 106 bytes | 13.4 KB / 107 bytes |
  | The same, when one task changed | 8.0 KB / 5.2 KB | 13.4 KB / 13.9 KB |

  - **The Python start is most of every command at 1 MB:** `shepherdr-task where` takes 214 / 224 on a quiet machine. The
    store's own work is 1.4 ms to read a 1 MB list and 15 ms for 8.5 MB, and 8 and 59 ms to save one task, since a save
    rewrites the whole file: it grows with the list. At 8.5 MB the command is 340 to 460 ms with the scheduler
    running.
  - **The real scheduler reads the list about twice a second** while tasks are at work: 81 reads in 45 s of either
    list, which is 692 MB for the largest, and saves it none in that time (nothing changed). That is the whole rig's
    count (the scheduler and the service; the reader is not told apart), so the lock's 0.5 and 1.5 % held are theirs
    together. The count is what a list this size costs a machine with three tasks at work, before anyone asks it
    anything. With the first try's fixture (Done rows copied from a running task, which the scheduler looked at one by one) the
    scheduler read 96 to 104 times and held the lock 1 to 5 %: that fixture was wrong and is replaced.
  - **A cold read costs little here:** about 0.4 and 3 ms more than warm. The disk is fast; a slow disk, or a file out of
    memory for hours, shows more. The Storage choice is not made by a cold read on this machine.
  - **Contention:** a second writer saving back to back (the worst case, which no scheduler is) holds the lock 7 % of
    the time on the 1 MB list and 28 % on the largest. No `edit` or `show` was refused (`Busy`); the commands' medians
    moved by 15 ms at most (readers take no lock and read the file whole after its replacement).
  - **The 0.9 s `list` of the largest real list was not reproduced:** a fixture's `list --json` takes 351 ms there,
    and the real list's records are what the fixture does not have.
- **A thin client's start** (30 runs, load 10 to 13; a stand-in owner answering one line on a Unix socket at once, so
  the owner's own work is not in it):

  | Command | p50 / p95 |
  |---|---|
  | Python, an empty program (`-I -S`, the floor) | 3.9 / 4.7 |
  | A thin client in Python (the standard library's `socket` alone) | 7.2 / 8.4 |
  | Bun, an empty program (the floor) | 1.9 / 2.8 |
  | A thin client as a Bun script (not compiled) | 8.0 / 9.7 |
  | `shepherdr-task where` today | 214 / 224 |
  | `shepherdr-task show` today, a list of one task | 232 / 243 |
  | `shepherdr-task list` today, a list of one task | 212 / 229 |
  | `show` today, the 1 MB list | 234 / 245 |
  | `list` today, the 1 MB list | 215 / 224 |

  A thin client starts in about 7 ms, 30 times faster than today's 214 ms: far inside "well under 0.2 s". The
  figures leave out what the owner takes to answer. A Bun-compiled client was not measured (rebuild.md turns it
  down until it beats this).
- **Idle, with the lists counted** (the kernel's count of task list files opened and saved, which `/proc` never sees; a file
  counts only when the store's own rule, `is_task_list`, says it is a task list, so the scheduler's own files do not).
  Taken on rigs of their own that no flow has used, 45 s of each case, so the tasks at work are the ones named; the
  machine's load was 9 to 38 (other agents), which changes the programs started, not the lists. Per hour:

  | Per hour | No tasks, page open | No tasks, no page | One task at work, page open |
  |---|---|---|---|
  | Programs started | 1 200 | 1 760 | 2 320 |
  | The one page's socket bytes | 55 KB (720 patches) | 0 | 165 KB (880 patches) |
  | Agent turns | 0 | 0 | 0 |
  | Task lists read (kernel), and the bytes those opens could read | 0 | 0 | 7 200 (11.6 MB) |
  | Task lists saved | 0 | 0 | 400 |
  | The service's own list reads (programs started) | 800 | 1 040 | 1 440 |
  | **With the 1 MB list in the store:** lists read (bytes opened); saved | 3 600 (3.5 GB); 0 | 3 600 (3.5 GB); 0 | 10 240 (3.5 GB); 320 |
  | The service's own list reads, with the 1 MB list | 1 120 | 960 | 1 120 |

  - **With nothing at work and no tasks, nothing reads or saves a list.** One task at work makes the rig read the small
    list twice a second and save it about every 9 s.
  - **A big list is read about once a second even with no task at work:** 3 600 times an hour with the 1 MB list in the
    store, 3.5 GB an hour opened, and none saved, with a page or without. The reads are not the service's: its own
    reader (core/tasklists.js's program, one `hc exec` each, the 800 to 1 440 an hour above) opens a list only when its
    stamp changed, and nothing was saved. The scheduler's pass reads every list, which its code does twice a pass
    (`store_files` and the pass's own read); that matches one a second, but which process opens the file was not
    traced.
  - **What goes over the wire per machine, measured.** A tap on the service's link to herdr-core (`test/timing_tap.py`;
    `timing.py idle`) counted every list-read poll completed in the window (it counts a poll when its answer arrives: one
    answered after the window is left out, one sent just before it is counted): whole frames, request and answer, over a 600 s window of
    each case on each list, then scaled to an hour (the window's sum × 6). The rig has one machine, the local one;
    no linked machine was run, so "per machine" here is that machine's own figure. Load was 7 to 12 (one window began
    at 50 and ended at 10):

    | Per hour, by the tap | Polls completed | Sent by the service | Answered |
    |---|---|---|---|
    | **1 MB list**, no tasks, page open | 1 338 | 12.6 MB | 0.39 MB |
    | 1 MB list, no tasks, no page | 1 320 | 12.4 MB | 0.38 MB |
    | 1 MB list, one task at work, page open | 1 356 | 13.0 MB | 0.64 MB |
    | **Largest list (634 tasks)**, no tasks, page open | 1 086 | 18.0 MB | 0.31 MB |
    | Largest list, no tasks, no page | 1 110 | 18.4 MB | 0.32 MB |
    | Largest list, one task at work, page open | 1 146 | 19.2 MB | 0.59 MB |

    A poll sends 9.4 KB on the 1 MB list and 16.6 KB on the largest, and gets back 289 bytes when nothing changed:
    **the request is 30 to 60 times the answer, and it is nearly all of the traffic.** The sums are the 600 s windows'
    own (for example 223 polls, 2 100 654 bytes sent and 64 441 back for the first row); only the hour is scaled.
    The tap counts more polls than the programs seen in `/proc` (223 against 169, 181 against 145): a short-lived
    program is sometimes between two looks, so the "service's own list reads (programs started)" rows above are
    undercounts and the tap's polls are the count.
  - **One read, call by call** (`test/timing_transfer.ts`, the reader run by hand on each list; its sizes are the
    script, arguments and stdin it was given and the output it printed, before the link's own encoding, so they
    are smaller than the tap's): the first read, request / answer, is 5.1 KB / 978 KB (1 call) for the 1 MB list and
    27.5 KB / 8.56 MB (3 calls: the first two stop at their 4 MiB budget, the third is 148,161 bytes, under it) for the largest. When nothing changed it is
    8.0 KB / 106 bytes and 13.4 KB / 107 bytes. When one task changed it is 8.0 KB / 5.2 KB and 13.4 KB / 13.9 KB.
    These are single calls, not rates: no figure above is a rate computed from them.
  - "The one page's socket bytes" is that page's traffic only, so none with no page. The traffic of the machine's own
    programs (`hc exec`, git, gh) beyond the list read is not counted.
  - The earlier idle counts of this document, taken after flows with their tasks left at work, were higher (14 list
    reads a second) and followed those tasks: they are replaced by these.
- **Not run in this part:** the flows on the 8.5 MB list (only the 1 MB list's flows are in "The big list"); a restart
  and reconnect rerun at more than 3 to 4 runs.

**Not measured here, and why:**
- **A usage limit over, then resumed:** left out. It needs a real agent's limit, and rebuild.md takes it on layer 6's
  proof day (U7).
- **The person's shell start, a real agent's thinking time and other machines:** the rig runs stand-ins on one
  machine. Row 12 times links.
- **A cold read on a slow disk and a compiled thin client:** the machine here has a fast disk, and a Bun-compiled
  client is turned down by rebuild.md until it beats the Python one.

### What each task builds

Each task is its own pull request with the proof named. They are Codex's tasks, with the three additions (token
rules, harness adapters, a check that keeps the set small) folded in. Their order is [rebuild.md](rebuild.md)'s layers.

| Task | Row | What it builds | Proof |
|---|---|---|---|
| **A** | 2 | **Publish the contract.** `protocol/` read by Python and TypeScript: the registry, the schemas, the profiles; both give the fixtures' answers. A check that keeps the set small: every kind has a reader and a move, every opener a closer, every act a kind, every field a reader (slice 1). Every closed set's enum generated from the schemas into one TypeScript module (`as const` unions) and one Python module (`Enum`/`Literal`), checked in, and a `test_repo.py` rule against raw strings for them ([Closed sets](#closed-sets-enums-from-one-source)) | Both languages play every fixture and give the same answer per step; a kind with no reader, an opener with no closer, or a staff kind to the developer fails the check; CI fails when the generated modules differ from a fresh generation; a raw `"merge"` compared outside them fails `test_repo` |
| **B** | 4 | **Agent state from events.** One subscription per machine; five states; one list of a task's agents; the prompts table filled from real agents (slice 2) | Slice 2's tests; on throwaway cores with real Claude Code and Codex, each prompt's report recorded |
| **C** | 4 | **Harness adapters.** One interface: start, type in, taken, prompts, wait limit, and each harness's declared signals ([How Shepherdr reacts](#each-harness-adapter-declares-its-signals)). Claude Code and Codex built; pi and opencode named, held until proven | On throwaway cores: a message typed to each harness is seen taken by evidence 2; a harness with no proven log only reaches evidence 1 and 3; a wait returns before the harness's limit |
| **D** | 5 | **Record before sending, alerts as rows** (slices 3, 4): the conversation store and its change log, the outbox and `deliver`, every message an envelope | Slices 3 and 4's tests; a message that fails its schema or the registry is refused before a row is written |
| **E** | 7 | **Send safely and confirm** (slices 5, 6) through C's adapters, the typed form, references over the inline limit | Slices 5 and 6's tests, on both harnesses |
| **F** | 7 | **Settle and wait by id** (slice 7): conversations' moves as `kinds.json` has them, waits woken by the record's events, and `shepherdr-task send` for any kind | Slice 7's tests; the fixtures' refusals through the real command; a role added only as a profile sends and is refused as its fixture says |
| **G** | 8 | **Filter, coalesce, reference** (the token rules) and the budget test | The budget table of [Token rules](#token-rules-only-the-obliged-party-wakes) replayed on a recorded day: every line whose checking task has landed at or under budget, the rest reported |
| **H** | 8 | **Protect and fan out decisions** (slice 8): authority, `may_settle`, one answer to everyone | Slice 8's tests; the researcher and advisor fixtures' refusals end to end |
| **I** | 8 | **Project facts and wake on events** (slice 9): news with outcomes, topics, stalls one per cause; the sweep counts its repairs | Slice 9's tests; the sweep's repair count is 0 on a day's replay |
| **J** | 9 | **Version task directives:** hold, resume, amend enforced by the scheduler and the Merge gate | `fixtures/control.json` end to end: a held task gets nothing typed, the newest heads-up per fact on resume, a hand-in on an old brief revision can't land |
| **K** | 9 | **Review threads by reference:** the packet, the delta, dispositions, the worker's checks | A round 2 packet is the delta; its inline size is under 4,000 characters on the studies' largest review |
| **L** | 10 | **Continue the hand-in:** landing answers, sent-back with the check inline, no ready again | `fixtures/review.json` end to end: one ready per candidate |
| **M** | 11 | **Show and send conversations** (slices 10, 11): one quiet line per conversation, its marks, the WebSocket's revisioned patches and resume | Slices 10 and 11's tests |
| **N** | 12 | **Other machines and asks between projects** (slices 12, 14) | Slices 12 and 14's tests; `fixtures/work-request.json` across two throwaway cores |
| **O** | 13 | **Publish Settings' committed changes** (slice 13): Settings' `change` calls `deliver` under the change's own id; Delivery holds only marks; next-turn and coalesced | Slice 13's tests; a setting change starts no turn; a stop between Settings' save and `deliver` sends the change once, from Settings' record, and Delivery's row holds no value |
| **P** | 14 | **Teach and retire** (slice 15): the templates teach the acts, the old kinds and paths go | Slice 15's guard test; no template asks for a status line or a second ready |

deep-modules.md cites this file's slices by number; each slice's task is in brackets below.

**Each slice's must-keep tests** (task in brackets):

| # | Slice | The test that proves it |
|---|---|---|
| 1 | **The words and the kinds file.** (A) One JSON file of kinds, roles, `wants` and how each closes, and the `limits` table, read by Python and TypeScript | A table test: every kind has a sender, a recipient, a `wants` and a way to close. A send of an unnamed kind fails. No kind has a worker or reviewer as sender and the developer as recipient. Every state and held cause of [G7](#g7-never-stuck-unseen)'s table has a limit or an explicit none, and Python and TypeScript read the same numbers |
| 2 | **Agent state from events.** (B) One subscription per machine; five states; one list of a task's agents | A table of herdr-core snapshots and events against states: idle at turn 0 with a launch task is starting; blocked with kind auth is asking, sign-in; no heartbeat is "not known". On a throwaway core with a real agent: a reviewer on its start screen is `asking` within one event |
| 3 | **Alerts as rows.** (D) The cheapest real bug first (deep-modules.md) | Two alerts written in the same moment: both are there after, and each is told once |
| 4 | **The outbox and `deliver`.** (D) A row before the first try; the id and the print; `state` | Kill the process between the row and the send: after a restart the message goes once. The same id twice sends once. The same id with other words is refused |
| 5 | **The send gate and the marks.** (E) One adapter on `terminal.send`; Delivered only on evidence; applied once | A send to an agent whose own menu is open is `held` and types nothing. A prompt that opens between the status read and the send: herdr-core refuses, nothing is typed, the mark is `held`. A program not proven to report its prompts: `held`, "not safe to type there", nothing typed. Nothing is typed into a starting agent. A send that herdr-core accepted but the agent never started stays Not yet confirmed. Evidence 1 to 3 each turn it Delivered. A send whose answer was lost, then an unrelated turn: the mark stays Not yet confirmed, and the message goes again once the log shows the agent never had it. A crash after the recipient acted: with the id in its log nothing is sent again; with the log unreadable, the same command with the same `--re` changes nothing the second time. A log rotated, cut, replaced by a new session or read only in part after the try, without the id: nothing is typed again on its own, and the mark stays Not yet confirmed. A `chat` whose send answer was lost, with a complete log that holds no id: never typed again on its own; it shows Not yet confirmed with Send again. Two tries, the first landed and the second's answer lost: a log read only from the second try's position proves nothing, and nothing is typed again. Two `add`s with two titles and one `--re` make two tasks; running both again, in either order, makes none more and returns the first results. After a resend, an `add` with a reworded title is refused with the list of what the message already made, and makes a task only with `--op new`. `start` of one task twice with one `--re` starts it once. Two `add`s with one title in one pass make two only with `--op new` on the second |
| 6 | **One envelope, whole words.** (E) Every non-developer message carries the envelope; limits refuse before sending | An Assistant's plain reply never closes a question. A body over a limit is refused with the limit and its length; none is cut |
| 7 | **Conversations and `settle`.** (F) Closing once; the need raised and cleared in the same write; several open at once; `wait-for` by id; the ids other modules own | Two different answers at once: one wins, the other is refused with what won. A crash mid-`settle`: all of it or none. A later wait doesn't hide an open question. "No answer needed" closes and clears the need. A `settle` by someone who may not settle that need now is refused. Two reviewers in one round with different verdicts: two results, both recorded and delivered. An approval for an old head or an old base is refused after either changes. With a stub `carries` saying yes, after an approval: a head change keeps the decision id, asks the developer nothing, and records a carried approval for the new pair that names the old one; the gate lands the new pair on it, and the old approval alone lands nothing. With `carries` yes before any answer: the open card moves to the new pair in one write, a tap on the old pair is refused, a tap on the new one lands it, and nothing is carried. Saying no: a new decision id and `landing`, the old one closed as moved on |
| 8 | **One answer to everyone.** (H) Hand-ups over several tasks; the reviewer; the Assistant | One answer to a hand-up of three tasks: three marks, the same words, one write. One recipient away: two Delivered, one Not yet confirmed with its cause and since when. The developer answers the hand-up while the Assistant answers one of its three: each question closes once, two hold the developer's answer, one holds the Assistant's, and the line says both. On a hand-up the switches reserve for the developer, the Assistant's `settle` of one question and its taking the hand-up back are both refused, and nothing closes. A hand-up made by the Assistant, then Who decides changed to leave that question to the developer: the Assistant's `settle` that was allowed before is now refused, and the card's line for that task changes in the same write. A crash in that write: all of it or none. With no Assistant running, the answer reaches each asker. After 50 later messages the open card is still at the top of the chat and on each covered task's page, and both lose its need in one write; the answered card then stays in both until each asker has the answer |
| 9 | **Held messages go on events.** (I) The tick becomes the sweep; silence has a limit that only shows | A message held for a working agent goes within one event of its rest, with the tick turned off in the test. A send the sweep had to start is counted. A reviewer that stays working, with heartbeats and no sign of progress, shows stalled with "cause unknown" once its limit passes; it raises one need for its Assistant, and crossing the limit sends no message to any agent, queues none for a next turn and starts no turn (a resting Assistant stays resting). A mark Not yet confirmed past its limit shows stalled. On a fake clock, for each row of G7's limits table: one minute under the limit shows no stall, one past shows one, with its cause; an agent starting for longer than its limit shows stalled; a mark held on one cause past that cause's limit does, and a new cause starts its count again. A worker running a silent test for 40 minutes, within its command's own limit, shows "Running <command> since <time>" and no stall; past that limit it shows one. In all of them, nothing is dropped, closed or sent again by the limit, and no turn starts |
| 10 | **The page.** (M) The quiet line per conversation, the marks, the tap drawn at once and rolled back when refused | Demo shots at 390 px and desktop, light and dark, by named click paths: tap, Sending, marks, fold; a refused tap rolls back; an amber line with Send again. Sending is in the button's own place and nothing else on the page moves; after the fold the scroll position is the same and focus is on the folded line; a line with one recipient Not yet confirmed and one Delivered is amber and names which. A question to the Assistant draws no card and no red dot. An Assistant's `reply` that says "up to you", with no `hand-up`, draws no Needs you row and no red dot. A tap on a Needs you row whose chat is already open scrolls to the asking message and highlights it |
| 11 | **The service's sends move on.** (M) The developer's chat, held and sent lines through the TypeScript twin | #657's reproductions (a reload mid-send, two tabs, a lost answer) pass through `deliver` and `state` |
| 12 | **Other machines.** (N) The same row pushed or pulled through `_receive`; received and taken apart; a link down shown | Two throwaway cores: an answer made while the link is down arrives once when it is back; with only one direction reachable it is fetched, once. A row received while its agent is working shows received, not Delivered, on the sender's side. A receiver with no `_receive` gets nothing typed. With only the receiver able to reach the sender: the sender's mark goes received, then Delivered, without the sender ever calling the receiver; a report lost on the way comes with the next call, and a report heard twice changes nothing. With no other traffic: a row made while the receiver is idle with nothing open is fetched at its next pull timer (15 s); the call carrying the last `taken` report fails, and the next pull sends it again, its mark already closed on the receiver. A guard test: no send to another machine's terminal |
| 13 | **Settings travel.** (O) `setting` to running agents with marks, from Settings' committed changes; `proposal` and undo. After the Settings module | A change while a task runs: its agent gets one message, and the page shows which value it runs on. Kill the process after Settings saved the change and before `deliver`: after a restart the value is the new one and each running agent is told once, from Settings' record. Kill it before the save: nothing changed and nobody is told. Two writers on one key: the newer `seq` wins in the file (Settings' rule) and no agent is told the older value. Two changes of one setting while a worker is busy: when it rests with nothing else for it, nothing is typed and no turn starts; when its next turn starts for another reason (a message that wakes it, or the output of its next `shepherdr-task` command), it gets one message with the newest value, the older shows Withdrawn, and no older value is typed after a newer one. A project change at revision 5, then the task's own override at revision 1: the task's agent gets the override. A project change under that override sends that agent nothing; removing the override sends it the project's value. Approve, Deny and Don't ask again each close the card once; undo travels as a change |
| 14 | **Asks between projects ride on it** (N) (agentic.md, Part 1) | agentic.md's own tests, with Delivery's marks as the ask's delivery. An ask to a project whose switch says None: a `declined` record on both sides and nothing typed there. An ask received while the receiving Assistant is not running: both chats show it received and not taken, with since when, and it is typed once when the Assistant is back |
| 15 | **Delete what is left.** (P) The five stores, the per-feature marks, the old paths, the word list that reads an ask off a reply | The guard test in `test/test_repo.py`: no `hc send`, `hc keys` or herdr-core status read outside the two modules, and no reader that makes a need from an agent's words |

**Where the unfork point fits** (#774 asks this design to propose it; it is decision 7, decided 2026-12-01).

- **It is behind us:** syncing with upstream stopped on 2026-12-01, at upstream's 3.2.31, which this fork already
  has. "Install each merge" keeps installing our own merges.
- **The rebuild goes on through every row.** Rows 3 and 4 change files upstream also changes, and wait for nothing.
  Delivery's rows, the highest upstream cost of deep-modules.md's strong candidates (its call swaps are in
  `actions.ts`, `news.py`, `machines.py` and `send.js`), no longer pay a merge at every release.
- **From now on** upstream's release notes are read by a schedule (deep-modules.md's decision 2, decided), harness
  compatibility fixes first, and one that touches messages is built as a kind, a rule or a slice here, never merged
  as a second path. The table of upstream's ideas above is the first such reading.
  here, never merged as a second path. The table of upstream's ideas above is the first such reading.
## Where this differs from deep-modules.md

These are the differences deep-modules.md takes in. The two that [How Shepherdr reacts](#how-shepherdr-reacts)
added are in it already:

- **A need a conversation raises lives with its conversation,** in the conversation store, written in the same
  transaction as its message. Every other need stays in `t["needs"]` and `needs.json` (deep-modules.md, "Where it
  is stored, and why").
- **One build order:** deep-modules.md's lanes and modules stay, and its order defers to
  [rebuild.md](rebuild.md).
- **Agent state gains a fifth word, starting,** and a second call, `watch`. It is fed by events.
- **Delivery's interface grows from two calls to four:** `deliver` and `state` stay; `settle` and `messagesOf` are
  new. Its `when` argument goes: when a message may go follows from its kind and the send gate.
- **Delivery's states are per recipient,** and gain `typed`, `taken` and `withdrawn`, so that Delivered means taken.
- **Agent state's answer gains `progress`,** when the last sign of progress was seen, for the limits that only show.
- **Needs is not unchanged.** Its three calls stay, and it gains:
  - **Two sources:** `message` (a message Not delivered, or Not yet confirmed where no safe resend exists) and
    `stall` (an agent or a mark past a limit that only shows).
  - **A need's id is its message's id,** for the kinds that want something.
  - **A need can be for several tasks:** a hand-up's one need names every task it covers, and `needsOf` gives it
    back for each.
  - **A fourth call, `may_settle(need, caller)`,** worked out from Who decides at the moment it is asked, never
    stored. `settle` asks it to refuse anyone else. The owner stays who is shown it.
- **Another machine's message goes through `_receive`,** never a send to its terminal. agentic.md's `received` stays
  the receiving side's own record and is not Delivery's `taken`.
- **The Review ledger and the Merge gate each give Delivery an id:** a result's round, slot and attempt, and a
  decision's id for what is decided. The Merge gate also gives `carries(old pair, new pair)`, and lands a pair only
  on an approval of that exact pair. Settings gives the change's scope, revision and machine-wide `seq`, and its
  file keeps each value's `seq` so a save never goes back.
- **The commands that change tasks gain `--re <message id>`** (and `--op new` for a deliberate second), applied
  once per operation: a stable id per message, command and number, found again by its target or refused.
- **The wait record of typed-asks.md becomes a view of open conversations.** Its commands stay.
- **Delivery's record is the protocol's envelope** plus what never travels. Its `kind` gains an `act`, and
  `re`, `supersedes` and `refs` are fields of every message, so a wait, the page and Needs read one shape.
- **Agent state's answer replaces the worker's status line** (decision 9), and Delivery asks it for each harness's
  adapter: how to type in, how a message is seen taken, and how long a wait may last.
- **A role is a profile, not code.** deep-modules.md's role addresses (`assistant`, `worker`, `reviewer`) become the
  first profiles of `protocol/roles/`; a new role adds a file.
- **Needs' list of what its rebuild must fix gains two,** each with its test in slice 10:
  - A need is raised only by `raise`, from a message that wants something. None is read off an agent's words
    (feedback d712b176f6). The test: a `reply` that says "up to you", with no `hand-up`, gives no row from `needsOf`.
  - A Needs you row carries its message's id, and a tap opens that message, also when its chat is already open
    (feedback fa175e12ea). The test: the tap scrolls to the asking message and highlights it.

## Not proven here

- This is a design. Nothing in it was built or run, except the protocol's reference: its schemas validate every
  fixture, a scratch interpreter played all 72 fixture steps with the answers they name, and the official AsyncAPI
  parser reads `asyncapi.yaml` with no error. That interpreter is not the product's; task A builds the real one, in
  Python and TypeScript.
- The budget's "today" column is the studies' counts from transcripts, not a replay. Task G's test replays a
  recorded day and may move a number either way.
- The harness adapters' rows for Codex, pi and opencode are read from their docs and logs, not tried. Task C tries
  Claude Code and Codex; pi and opencode stay held until someone proves their logs and prompts.
- Whether a model follows a typed `<shepherdr-msg>` header as well as today's prose is not measured. Task E compares
  them on the fixtures' messages before the typed form replaces the prose.
- herdr-core's behaviour was read from its help and schema at 0.1.22, not tried. Slices 2, 5 and 12 try it on
  throwaway cores, with real Claude and Codex agents where the fact depends on the agent: which prompts each one
  reports as blocked, whether `started` is reliable for each, and whether a link coming back is pushed as an event
  or must be read.
- Whether herdr-core's own turn-0 fix makes `wait-for`'s workaround unnecessary is not proven. It stays until slice 2
  shows it.
- The agents' session logs as evidence 2 are read today for one purpose only. Slice 5 proves the id is found there
  for both agents, and that each agent's log has a stable identity and length to prove it covers a try. Where it
  isn't, that agent's messages are typed again on their own only for the kinds a command applies once; the rest
  wait for a deliberate Send again.
- The limits in [G7](#g7-never-stuck-unseen)'s table are reasoned defaults, not measured. Slice 9 counts how often
  each fires on real work before the page shows them.
- Which prompts each agent program reports to herdr-core as blocked is not known yet. Slice 2 fills that table from
  real agents. Until a program is proven, its messages are held, not typed
  ([G9](#g9-the-developers-protections-hold-at-every-send)).
- `--re` on the commands that change tasks is new. Slice 5 proves a second run changes nothing.
- The cost in upstream files is deep-modules.md's count, not counted again here.
- [How Shepherdr reacts](#how-shepherdr-reacts) was read from code and sources, not timed. The cadences in its
  polling table are the code's nominal intervals; the 250 ms and 1 s targets are proposed; whether the task-command
  bridge meets 250 ms, and whether SQLite's rollback journal makes the service's reads wait, are row 1's and row 11's
  measurements. Whether herdr-core's document notices wake reliably across a link is slice 12's.
- Four pages on receipts and notifications could not be read ([Industry practice](#industry-practice)), and Gas
  Town's launch post.

## Nothing that risks a ban

- **Delivery never answers an agent's own prompt.** The send gate holds every message while one is open, herdr-core
  refuses a blocked program at the moment the text goes in, and no path sends with `force`. Where herdr-core can't
  see an agent's prompts, or the agent is still starting, nothing is typed at all.
- **A `prompt` card has no button that types into a provider's screen.** The one answer in the app is a Claude Code
  question carried by its own hook (#670), which the provider's CLI offers for that purpose.
- **A resend types Shepherdr's own text again to a running agent.** It never restarts an agent, never retries a
  reviewer its provider refused, and never signs in.
- **Evidence is read-only:** herdr-core's status and the agent's own log on this machine. Nothing is sent to a
  provider to find out whether a message arrived.
- **No message asks an agent to do anything for the developer on a trust, permission or sign-in screen,** and the
  kinds table has no kind that could.
