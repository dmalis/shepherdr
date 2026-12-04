# The UI rebuilt on the foundation: chat, tasks and cards

Part of #996 and #850. The design pass for steps 2 to 4 of #996's order: the chat, then tasks (the list, the task page,
the Start card and the hand-in), then cards and Needs you. Settings (#995) is its own pass; the navigation between
spaces and machines (step 5) is the next one. This note is the design only: an audit of today, two or three
directions for each area as still prototypes, the one picked with its reasons, what each reads from the foundation's
records, the order of the builds, and what [docs/design.md](../design.md) changes.

The developer asked for care, not speed (#996, 2026-12-03): "Take time with settings ui. Really. And all ui. With new
foundation we can update chat tasks cards and all of this."

## How to see it

- **The prototypes:** `bun run build`, then `bun web/demo/serve.ts`, and open `?case=design` for the gallery, or
  `?case=design&d=<scene>` for one (`chat-a`, `chat-a-open`, `chat-b`, `chat-b-open`, `chat-c`, `tasks-a`, `tasks-b`,
  `tasks-c`, `page-a`, `page-b`, `page-c`, `cards-a`, `cards-b`, `cards-c`). They are still pictures drawn with the
  app's own tokens and classes (`web/src/ds.css`), its icon set and the demo day's words, in
  [`web/demo/design/`](../../web/demo/design/): no plugin, kernel or record is used, so none of it is product code.
- **The screenshots:** `bun web/demo/shots.ts web/demo/design/shots.json --out <dir>` (each scene at 390 px and
  1280 px, light and dark); today's app for the audit: `bun web/demo/shots.ts web/demo/design/audit.json --out <dir>`.
- **Turned down:** prototypes as plugins behind a switch (as Radar's was): the directions are compared, not shipped,
  and a plugin would be product code to delete afterwards.

## 1. The audit: today's chat, tasks and cards

Taken from the demo (`audit.json`: `#shop`'s chat, Everything, the Tasks list in Needs you and All, a ready task and
a task with a question, `?case=cards`, `?case=marks`, `?case=pins`), at 390 px and desktop, light and dark. Each line
names the picture (`<scene>-<phone|desktop>-<light|dark>`).

### Duplicated: one fact, said in several places on one screen

| What | Where it shows at once | Picture |
|---|---|---|
| A hand-in's decision, "Merge its changes into main?" | Four times on one desktop screen: the space chat's task line, the space's tray over the box, the task page's hand-in card, the task page's own tray | `task-ready-desktop-*` |
| A task's state, "Ready for review" | Three times on its page: the header's status, a green heading under it, and the line "Waits for you" in its chat | `task-ready-*` |
| A question's choices | Stripe and Adyen as choice chips under the question, and "Go with Stripe" as a suggested reply under "Replying to", looking the same | `task-question-phone-*` |
| The Assistant's model | The space's header ("Sonnet 5.5 · Medium") and the box's agent picker beside it | `chat-space-*` |
| A task's branch | "Its own branch" and "In the folder, on its own branch" in one record | `task-question-phone-*` |
| What needs you | The red counts (14 in Everything), the tray ("7 questions wait for you"), the prompt banner and the inline question lines: four lists of one thing, each a different size | `chat-everything-*`, `pins-*` |

### Cluttered: the room by the box

- **Up to five things stack between the chat and the box:** the prompt banner ("Waiting at a prompt"), the warnings
  line ("2 things need a look"), the question tray, "Replying to …" and the suggested replies. In Everything on a
  desktop they take about 440 px of an 800 px window, leaving the chat about 200 px (`chat-everything-desktop-*`);
  on a phone the chat shows a few lines between the header and the stack (`pins-phone-*`).
- **Six shapes for one kind of thing in a space's chat:** a quiet task line, a "Needs you" line with a note icon and
  chips, a bubble with a blue "Schedule run" link, a bordered banner, a folded tray row and "Replying to". Each says
  "something happened to a task" in its own way (`chat-space-*`).
- **A live browser card at full size inline** (its Skip and Take over) pushes the conversation off screen
  (`chat-space-desktop-*`).
- **Marks as words under every bubble** ("Delivered", "Not yet confirmed", "Waiting: it is working"): three status
  lines for three messages (`marks-*`); the answered card ("Answered: Behind a flag · waiting for…") is a third box
  stacked between the banner and the tray.

### Unclear

- **A task row says its state, not what it needs:** five rows in Needs you read "Ready for review" under a green
  mark, and the project line sits above the name (design.md's one deliberate exception), so a phone row is about
  80 px and the eye reads the project first (`tasks-all-phone-*`).
- **Whose move is it:** "2 reviewers wait · Choose in its record, or answer its agent to go on without them" and
  "Merge queue · An earlier entry may still be active: look on GitHub, then say you checked" are quiet lines in grey,
  yet both are the developer's (`chat-space-*`).
- **The Start card doesn't exist.** VISION names it ("what the Assistant shows before work starts"), but today the
  Assistant writes prose and then a "Started Task …" bubble; nothing shows what will be built, what is left out, or
  the switches the task will run under, before it starts. Layer 3d records the start intent, and says the Start card
  "has no record yet".
- **The hand-in hides behind its pin:** on the task page the hand-in card is folded under "Hand-in and status", and the
  pinned tray covers its own "Not now, keep it here" (`task-ready-desktop-*`).
- **What is proven and what isn't** is a picture and a "3 files changed · checks passed" fold; nothing names what is
  unproven or a check that didn't run (VISION promise 7).

## 2. The directions, and the one picked

Every direction draws the same day: `#shop` with a question to the developer (Switch payment provider), a prompt only
they may answer (Bigger checkout button on phones), a hand-in waiting for their merge (Faster product search), a task
with Shepherdr (Search suggestions as you type), and the developer's own messages with their marks.

**The developer's Codex sketch** (handed to this pass mid-way: "Today", projects that open into their chat with Work
one tap away, outcome-first task pages, cuts) is drawn as one direction in each area (Tasks C, Task page C, Cards C)
and critiqued with the rest ([below](#the-codex-sketch-critiqued)).

### The chat

| | Direction | From | Verdict |
|---|---|---|---|
| A | **The stack above the box** (`chat-a`, `chat-a-open`): every open item one stacked card over the box, a red count, one decision at a time with a pager; the box says what it answers | iOS's notification stack; today's tray as one | Not picked. Opened, it takes three quarters of a phone (`chat-a-open-phone-*`) and fights the keyboard for the same room: it moves today's clutter, it doesn't remove it. VISION's promise 6 says "at the top" |
| **B** | **The pinned bar under the header** (`chat-b`, `chat-b-open`): one line, "For you · 3 · Which provider should I switch to?", ticks at its edge for how many; tapped, a sheet from the bottom on a phone (the decision, then the rest as rows), a panel under the bar on a desktop (rows beside the open decision) | Telegram's and WhatsApp's pinned message, Slack's pinned bar; iOS sheets; Linear's inbox opening an item beside its list | **Picked** |
| C | **In the flow** (`chat-c`): each question a card where it was asked, a "2 more for you above" pill and a "For you" count in the header | GitHub's and Linear's timelines, Slack's "new messages" pill | Not picked. A question scrolls away under later talk: promise 6 kept only by a pill |

**Why B:** it keeps the letter of promise 6 (pinned at the top of the chat however much talk comes after) in one line,
and frees the room by the box, the audit's worst crowding, for the box and its suggested replies alone. Every kind of
open item joins the one bar: a question, a hand-up, a landing decision, a command the guard held, and a prompt only
the developer may answer (the banner goes; its row says "only you can answer it" and opens its terminal). Answering
is near the thumb, in a sheet. The bar is the chat's one red. It holds every Needs you item of its scope (`barItems`: the
entries Needs you counts, each carrying the tray's question when it has one), so the bar, the Tasks badge and Needs
you never disagree (VISION promise 6; decided in slice 2, where the tray's items alone left a held task's prompt,
hands step or Shepherdr's own ask off the bar while its count had them). Each answers the way the tray did
([section 3](#3-what-each-reads-from-the-foundations-records)): a new look over the same model and routes, never a
second list.

**One count.** The bar's number, the Tasks badge and Needs you's count are one number: open items in that scope, from
one read. A task with two open items counts two everywhere, and its row says "2 for you" with the first item's title;
the prototype draws the bar, its ticks and the badges from one list for that reason.

**The rest of the chat, in every direction** (already decided by #898 and #837, drawn here as they would read):
- **A task is one quiet line per change that matters** (#898): its mark, its name, what changed and what to do,
  opening the task; no card in the space's chat.
- **A conversation between agents is one quiet line** (`lineOf`): who asked whom what, the answer, its marks.
- **Your message's marks sit inside its bubble,** at its end, in a fixed box (WhatsApp): a clock, one check, two. Words
  come under a bubble only when something needs a look ("Waiting: it is working", Not delivered with Send again), and
  only under the last one they concern.
- **The header's second line says what is underway** ("2 working · 1 next"), opening Tasks, in place of the model,
  which the box's agent picker already shows (from the Codex sketch: "the header shows what's underway and next").

### Tasks: the list

| | Direction | From | Verdict |
|---|---|---|---|
| **A** | **One line a task, grouped by who acts** (`tasks-a`): Needs you, Working (and With Shepherdr), Up next, Done today; on a desktop the mark, the name, what it needs, the time on one line; on a phone two lines, each cut with … | Linear's list, Things' Today | **Picked** |
| B | **For you, with the next action on the row** (`tasks-b`): two lines and a button (Answer, Open terminal, Merge into main) under each of yours; the rest compact | GitHub's notifications, Superhuman's split inbox | Not picked. "Merge into main" from a row merges without seeing the proof (promise 7); rows of buttons make the list a wall of controls. Its one good idea, a row's next action, is already design.md's one shortcut per row |
| C | **Work inside the project, Now · Next · Done** (`tasks-c`, the Codex sketch): the project's chat with Work one tap away; "Since you last looked" | The developer's Codex sketch; Things' Today and Upcoming | Not picked now: it is a change of navigation (step 5). Its list is A's; "Since you last looked" needs a read position kept across devices, a record the foundation doesn't have |

**Why A:** a row reads in one look and the group says whose move it is before the row does. It keeps the Needs you
view and filters of today (design.md, "Views for the day") and changes what a row says: what it needs or just did,
never its state again under a coloured mark ("Which provider, Stripe or Adyen?", not "Needs you"). The project line
moves after the name, quiet, and only where it tells two apart (it is the same space in a space's own list).

### Tasks: the task page, the Start card and the hand-in

| | Direction | From | Verdict |
|---|---|---|---|
| A | **Tabs and properties** (`page-a`): Hand-in, Chat, Start card, Reviews, Changes as tabs; the agent, branch and switches in a side column | Linear's issue page | Not picked. Tabs hide the record behind names (VISION: nothing hidden), and the side column has no room on a phone |
| B | **Start card, timeline, merge box** (`page-b`): the Start card as the page's description, then the timeline (started, review rounds, the chat), then the hand-in as a merge box at the end | A GitHub pull request | Not picked as it stands: it gives the spec, routine events and the result the same weight (the Codex sketch's critique, which holds), and on a phone the decision is a scroll away |
| **C** | **Outcome first** (`page-c`, the Codex sketch): what it did, what is proven, what isn't, what was decided without you, and the decision, at the top; checks, review and the pull request in one line; the Start card, history and chat folded after | The developer's Codex sketch; Vercel's deployment page | **Picked**, with B's one scroll (no tabs) for what is folded |

**Why C:** promise 7 puts what is proven and what isn't first, and the developer came to the page to decide. The
hand-in is the top of the page and the pinned decision at once, so it is said once (the audit's four "Merge its
changes into main?" become one). Below it, in one scroll as B has it: the Start card it was built and reviewed
against, folded to its first line, then the timeline. The task's pinned bar holds every open item of the task, as in
a chat, whether or not it has handed in (a working task with a question shows the bar and no outcome). The one item
it leaves out is the landing decision while the outcome is on screen, since the outcome is that decision; once the
outcome scrolls out of view the landing decision joins the bar again, as GitHub's sticky header keeps a pull
request's state. A question that comes beside a hand-in stays on the bar.

**The Start card** is a card before the task starts (Cards A's `cards-a`, first): the question "Start <title>?", what
will be built, what you'll notice, what is left out, the choices made for you each with Turn back (promise 4), and the
switches it will run under with where each comes from ("On, 2 rounds · this repo": 3c's source), then Not yet and
Start. Once started it is kept, folded, on the task page.

### Cards and Needs you

| | Direction | From | Verdict |
|---|---|---|---|
| **A** | **One decision card** (`cards-a`): a quiet line of who and since when, the question, one sentence why it waits and for whom, each choice as a row with what it changes and the recommendation marked, then "Or answer in your own words"; for a prompt only you may answer, Open its terminal; for a hand-in, its result in a line and Merge into main | iOS action sheets, Slack's Block Kit, GitHub's merge box | **Picked** |
| B | **A bubble and chips** (`cards-b`): the question in the agent's bubble, choices as chips, the recommended one outlined, why behind Show | iMessage's and WhatsApp's quick replies; today's app | Not picked. A chip has no room for what a choice changes; choices and suggested replies look the same (the audit's duplicate); the recommendation is an outline easy to miss |
| C | **Today: one queue across projects** (`cards-c`, the Codex sketch): Needs you, Off track, Since you last looked, each a row with its one action | The developer's Codex sketch; Linear's inbox, Superhuman | Its queue is picked as **Needs you's look** (rows that open into A's card); Today as the app's home is a navigation question for step 5 |

**Why A:** it is the contract's own shape. An `ask` (`protocol/schemas/acts/ask.schema.json`) carries a title, a
`need`, options each with a `label` and the `changes` it makes (required), a `recommended` option and `blocking`;
a `prompt` names its agent, kind and what, with a recommendation never typed into the agent; a `landing` carries
its review rounds and last verdict. Promise 5 asks for exactly this: "a recommendation, what each choice changes and
room to answer in their own words". One card shape serves a question, a hand-up, a landing, a proposal, a held command and a prompt, each with its own actions;
its folded form is a row (C's), used in the pinned bar's list and in Needs you.

### The Codex sketch, critiqued

What it gets right, and taken: one queue of what is the developer's own across every entry point; outcome first on a
task's page; work in the chat as one-line links; delivery states said in words; a header that says what is underway.

What doesn't hold, or waits:
- **Today as the home, in place of Everything's chat,** takes away the one place the developer talks to Shepherdr
  across projects (promise 5: the developer talks to the Assistant). Its queue is good; as a home it needs the box
  too. That is step 5's question, with the navigation.
- **"Since you last looked"** needs a read position kept across devices: no foundation record holds one. It is new
  work, not a view.
- **Its words for delivery** ("Queued", "Delivery unconfirmed", "Failed") are a second set: the page already says
  Waiting, Not yet confirmed and Not delivered from Delivery's marks (layer 12c). One word per thing: keep those.
- **Tabs of Today, Projects and Search on a phone** move Artifacts, Files and Changes under each project's tools:
  a navigation change, step 5.
- **"Show the real count, put the most consequential item first"** holds, and Needs you's order already has a target
  (design.md: what blocks an agent before what waits for a review). The prototype orders it so.

## 3. What each reads from the foundation's records

The page draws what the records say and works nothing out (communication.md, G2). Each row is the record and its one
interface; nothing here adds a second reader.

| Part | Reads | Interface (layer) |
|---|---|---|
| The pinned bar, its sheet | The chat's open items, each with its kind, one line, since, the tasks it holds, and the question, hand-up, typed ask, task or held command behind it; "Assistant not running" when it is down (promise 6) | `barItems(snap, scope)` and `assistantDown` (`web/shared/open-questions.ts`): Needs you's own entries (`yours`) of the scope, each with the tray's `openQuestions` question behind it when there is one, blockers first. Needs' `needsOf` gives the counts and owners (3a, 10) |
| An answer from the card, kind by kind | **card** (an agent's question): its choices and answer go to the chat it names, as the tray's card sends them today, straight to the asking agent when the Assistant is down. **handup** and **typed**: as the tray answers them today (`shepherdr-task` reply through the Assistant, or to the worker when none runs). **decision**: the hand-in's own actions (Merge into main, Not now). **command**: Leave it (`need-clear`, the developer's alone) and Copy command only where its folder and session were kept (`heldCopy`). **prompt**: Open its terminal | The routes the tray and its cards used, now `web/plugins/chat/bar-panel.tsx`'s `Answer`. Each kind moves to `settle(id, how, words)` (9, 10) only when its typed form is in the conversation store: hook questions aren't yet (12d, "Question-card answers through deliver … next part") |
| An answered item | Stays on the bar, "Answered: <pick> · waiting for <asker>", until its delivery is confirmed (two checks) or its source closes it; Not delivered puts Send again on its row | `lineOf` and `ticksOf` (12a), through the registry's `pinned` place (the conversations plugin's answered rows, behind its switch) |
| A message's marks | One check, two, a clock, Not delivered with its cause; why it waits | `ticksOf`, `whyWaits`, `lateOf` (`web/shared/marks.ts`, 12a to 12d) |
| A conversation's quiet line | Who asked whom what, the answer, its marks | `lineOf` (12a) |
| A task's quiet line in a chat | Only a change that matters to the developer | `web/shared/chat-lines.ts` (#898) |
| A task row's mark and group | Agent state (starting, working, asking, resting, gone) with since and cause; Needs' owner (you, With Shepherdr); the start intent (now, at, after) for Up next; the landing decision for Done today | Agent state's `Word` (6); `needsOf` (10); `start_intent` (3d); the Merge gate's decision (8b) |
| A row's second line | What it needs (the need's title) or just did (its last change that matters) | `needsOf`; `chat-lines.ts` |
| The header's work line | Counts of working, next and with Shepherdr in this space | the task store's list (5) and Agent state (6) |
| The outcome: its result and what is proven | Summary, details, proof, what is not proven, its files and commits | The hand-in's `evidence(t)` (`proof.py`): `summary`, `details`, `proof`, `unproven`, `commits`, `diff` |
| The outcome: checks | The checks GitHub ran and their state | `evidence(t)`'s `checks` (`checks_of`). **Checks that did not run have no record:** a prerequisite of slice 5 (layer 14's checks run for the reviewer is the nearest), until then not shown |
| The outcome: review | Rounds used of allowed, the last verdict, must fix, whether it covers the head | The Review ledger's `ledger(t, head)` (8) |
| The outcome: choices made for you | One row each, with Turn back | **No typed record:** today they are prose in the ready `details` under "Decided without you". A typed list on the hand-in is a prerequisite of slice 5; until then the outcome shows `details` as written and draws no rows |
| The outcome: the vision line | The three answers, checked or not | `t.vision_answers` (`vision.py`, written by ready) |
| The outcome: the decision | Its options with their actions, the recommendation, what it waits for | The landing `ask` and the Merge gate's decision and holds (8b, 15) |
| The Start card | What will be built, what you'll notice, left out, choices made for you, the switches with their source | **No record yet** (3d: "the Start card writing the intent … has no record yet"); the switches from 3c's `effective()` with its source |
| Anything shown while the page can't reach Shepherdr | Last known, with since when | the feed's revision and `last-known` (12a, #596) |

## 4. The builds, in order

Each slice is one task. Each reads docs/design.md first, uses the UI skills, checks itself as design.md's "Check it"
says, moves its Target lines below into rules in the same pull request, and keeps #837's and #898's must-keeps
passing (or replaces each with one that checks the same). Behind the layers' switches where it reads their records
(`conversations` for 12's), off until switched on in Insiders.

1. **The decision card.** One component for a question, a hand-up, a landing, a proposal and a prompt (Cards A),
   drawn from the need's record: the question, why it waits and for whom (`whyWaits`, 11b), each option with what it
   changes, the recommendation marked, "Or answer in your own words" (the box, replying to it). Each kind keeps its
   own actions and answer route (section 3): a prompt waiting on an agent's screen opens its terminal; a command the
   guard held keeps Leave it and, only where its folder and session were kept, Copy command; a hand-in keeps its own.
   Replaces how today's question card, held-command card, prompt card and the review card's decision look, not what
   they do; choice chips go. Its folded form, the row, is part of it. After: layer 12's remaining parts that touch
   the same files (the one-at-a-time rule in rebuild.md).
2. **The pinned bar.** In a space's chat and a task's: one line under the header, a sheet on a phone, a panel on a
   desktop; every Needs you item of the chat's scope (`barItems`, the tray's questions inside), ordered blockers first, one count with the Tasks badge and
   Needs you. Deletes the tray's place over the box (its model stays), the prompt banners (`Stuck`), and the "1
   question below" pill. "Assistant not running" said on the bar when it is, and a card's answer then goes straight
   to the asking agent, as today. An answered item stays until its delivery is confirmed. After: 1.
3. **The chat's lines and marks.** Marks inside the bubble, words only under the last bubble they concern; the
   header's work line in place of the model; a live browser card folded to one line with its Take over. After: 2.
4. **The task list.** The groups (Needs you, Working with With Shepherdr, Up next, Done today), one line a row on a
   desktop and two on a phone, its second line what it needs or just did, the project after the name. Keeps Views
   for the day, the filter sheet, the one shortcut per row and the swipe. After: 1 (its rows link to the card).
5. **The task page, outcome first.** The outcome on top as the hand-in and its decision; checks, review and the pull
   request in one line; the Start card, the timeline and the chat folded after, in one scroll; the task's pinned bar
   with every open item, leaving out only the landing decision while the outcome is on screen. Deletes the folded
   "Hand-in and status" and the second status heading. After: 1, 2, and layer 15's landing decision. Needs first:
   a typed list of the choices made for the developer on the hand-in, and a record of checks that did not run
   (section 3); until each lands, the outcome leaves its part out rather than parse prose.
6. **The Start card.** The card before work starts, and its folded copy on the task page. Waits for a Start card
   record, which no layer builds yet (3d left it out: "it has no record yet"): an issue of its own, filed from this
   note, writes the card with the task and its start intent in one write. The card's look is settled here; it isn't
   built on prose the page would have to parse.
7. **Needs you across projects.** Everything's Needs you as the queue of rows that open into the card (Cards C's
   look), blockers first. Today as a home goes to step 5 with the navigation.

## 5. What docs/design.md changes

Added now as Target lines (this pull request), each made a rule by its slice:
- **Information order:** a task's row says what it needs or just did, never its state again under its mark; the
  project line after the name, quiet, only where it tells two apart (slice 4). A space's header's second line says
  what is underway, not the model (slice 3).
- **What needs the person:** every open item of a chat is in its pinned bar under the header, the chat's one red; a
  sheet on a phone, a panel on a desktop (slice 2).
- **Spacing:** "A question and its choices are one group" becomes the decision card's rows; choice chips are only
  suggested replies (slice 1).
- **Components:** the decision card (the question, why, the options with what each changes, the recommendation, your
  own words) is the one card for what is the developer's; a banner for a prompt joins the pinned bar (slices 1, 2).
- **Marks:** a message's marks inside its bubble in a fixed box; words under it only when it needs a look (slice 3).

Unchanged: the tokens, the sizes, type, colour roles, motion and the performance budgets. The prototypes use only
what ds.css has: no new colour, size or radius.

## Apps followed

Linear (one-line rows grouped by who acts; an item opened beside its list), Slack (the pinned bar; app messages as
one line; quiet status words), GitHub (the merge box: checks, review, the one primary action; notifications as one
line that links to the item), Notion (one record shown in several views, never copied), VS Code (a setting's source
beside its value: "this repo", "everywhere"), iMessage and WhatsApp (marks: a clock, one check, two, in a fixed box;
words only under the last message), Telegram (the pinned message's bar and its ticks), iOS (sheets from the bottom,
a thumb's reach, 44 px rows; the notification stack, turned down), macOS (a panel under its bar on a desktop), Vercel
(outcome and its checks first on a deployment), Things (Today and Up next apart).

## Not proven here

- The prototypes are still pictures: nothing is answered, nothing moves, no keyboard path is walked. Motion (the
  sheet, the panel) follows design.md's rules when built and is checked by `motion-check.ts` then, under both
  reduced-motion switches.
- Contrast was not measured on the new rows and cards; they use only `--fg`, `--sub` and `--muted` on `--canvas` and
  `--overlay`, which design.md already measures. `contrast-check.ts` runs on each slice.
- No live day: the directions use the demo's words, not a busy real space with dozens of tasks.
- The review pass (web-design-guidelines) over the prototypes: the pinned bar became a button and the sheet keeps its
  scroll to itself. Its other findings are the prototypes being pictures (icon buttons drawn as spans with no name,
  no keyboard handling): the slices build with `IB`, `Btn` and `overlay.tsx`'s sheet, which carry them.
