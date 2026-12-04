# Layer 12: the page, then the service's sends

Core rebuild, layer 12. Part of #837 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 12: The page, then the
service's sends (#837)"; design: [communication.md](../communication.md) ("The page: the WebSocket stays", "The marks",
"On screen"; task M, slices 10 and 11). Built with the repo's skills: **tdd** (each rule's test first, through its
interface, expected values written by hand), **codebase-design** (one feed, one follower, one reader of Delivery's
record), the UI skills (frontend-design, better-ui, better-layout, better-accessibility; web-design-guidelines as the
review pass) within `web/src/ds.css` and [docs/design.md](../../design.md). No separate design round: the developer
chose speed (2026-12-03, #850).

## Two pull requests

| Part | What | Builds on | State |
|---|---|---|---|
| **12a** (this one) | The page's side: `subscribe(rev) -> patches \| snapshot` and resume, wired live; the message marks, the quiet lines and the pinned answered card as one pure reader of Delivery's record shape (`web/shared/marks.ts`), tested | merged layers only (7's outbox record, 9a's `seen`) | this pull request |
| **12b** | The service reading the conversation store into the page's snapshot (`messagesOf`, each mark with its `seen`); the page plugin `web/plugins/conversations` that draws `marks.ts`'s answers; no check before a message goes out; 11a to 11c | 9b's `messagesOf` | its own pull request ([below](#12b-the-marks-on-screen-and-the-services-read)) |
| **12c** | The service's sends through the owner's `deliver` and `state` (slice 11): your own chat messages get their marks then; deletes the old send paths and per-feature marks | layer 10d | part 1: its own pull request ([below](#12c-your-own-sends-through-delivery-part-1)); 12d the rest of the sends ([below](#12d-the-rest-of-the-developers-sends)) |

The cut (the Assistant's answers, 2026-12-03): nothing gives the page outbox rows until 9b's `messagesOf`, so 12a builds
the reader over the record's shape; the service's read is 12b's. The page plugin, its demo day (`?case=marks`) and the
service-side record reader were built and reviewed here too, then moved to 12b to keep the rebuild's shared line
budget (ratchet.py): this pull request's history holds them (its "message marks, quiet lines and the pinned answered
card" commit and the fixes after it), and 12b brings them back with the store's data behind them.

## The switch

`conversations` (Settings › Plugins › Conversations and marks), **off until switched on** (`service/next.ts`
`LAYER_12`, `offByDefault`). In 12a it gates the socket; 12b adds its page plugin under the same switch.
- **The socket:** on, `service/live.ts` sends revisioned snapshots and steps and resumes a page from its revision; off,
  it sends today's `snapshot` and `patch` with no revision, and a page that names one is sent the snapshot whole as
  before. The page needs no switch of its own: it follows whatever the service sends, and names a revision only when
  the service gave it one.

Its last pull request (after Insiders) deletes the off path and the switch.

## subscribe(rev) -> patches | snapshot (`web/shared/patch.ts`)

The own revisioned patch, extended (rebuild.md's libraries: fast-json-patch, rfc6902 and Immer's patches carry no
revision or resume contract; partysocket and reconnecting-websocket considered, `web/src/link.ts` kept).

- **`Feed`** (the service's one, `Live.feed`): `publish(snapshot)` gives the snapshot revision `<epoch>.<n>` and keeps
  the step from the one before; `subscribe(rev)` gives the steps since `rev`, each `{base, rev, patch}`, an empty list
  when `rev` is current, or the snapshot whole when its base is gone. The epoch is the service's run: a revision from
  before a restart is never taken for one of now.
- **Bounded:** it keeps 64 steps and 1 MB of them (`FEED_KEEP`, `FEED_BYTES`). A slow tab is skipped while its socket
  buffer holds 1 MB (as before), and its next send is from its own revision: the steps, or the snapshot once the
  steps would weigh more than it (communication.md: "past it, that tab is reset to a snapshot; the service never
  waits on a page").
- **`follow(have, feeding)`** (the page's one adapter, `kernel.ts`): builds the steps on the revision the page has, or
  returns null for a step whose base isn't its revision, a gap, or a patch that won't apply; the page then keeps what
  it shows and asks for the snapshot whole (`resync`). A patch never drops a section (11f).
- **Resume:** the page keeps the revision of the snapshot it has (memory only: a reload starts whole) and names it on
  its next link (`/api/ws?rev=`). The steps since, or "nothing changed", make what shows live again, as a whole
  snapshot does under #596: built on that revision, they are exactly the service's snapshot of now. A link that sends
  neither is still given up (`BASE_WITHIN`).
- **Kept as it was:** chats go whole on a new link and as `chatp` after (bounded by the page's open chats); a page
  off screen hears only the needs count, and catches up from its revision when it shows again.
- **Turned down:** server-sent events (communication.md: the socket carries the page's own messages too); a
  revision per section (one counter is enough while one process makes every snapshot).

**Numbers** (`bun web/demo/feed-numbers.ts`, the demo's day, 56 tasks; this machine, 2026-12-03): the snapshot whole is
74,896 bytes; a reconnect after one change is 1,041 bytes, after eleven 18,039. Making a step: p50 0.18 ms, p95 0.51 ms;
following one: p50 0.01 ms, p95 0.03 ms. The 250 ms commit-to-render target needs the owner's change feed (12b) to
measure end to end; these are the page's and the service's share.

## Delivery's record on the page (`web/shared/marks.ts`)

The page draws what Delivery says and works nothing out (communication.md, G2: "The page draws what it returns and
decides nothing"). Each mark reaches the page with what its sender sees of it, `seen`, from the contract's `seen(mark)`
(layer 9a), added on the service side by 12b's read of the store.

- **`ticksOf(message)`, the marks** (the developer's direction on #837; WhatsApp's and iMessage's ticks): **one check**
  (`sent`) once it is saved and sent, **two** (`delivered`) once every recipient's mark reads delivered, **a mark of its
  own** (`not-delivered`, a warning sign in amber) with its cause, never a quiet single check; `withdrawn` for everyone
  withdrawn. A tap lists each recipient's own, with its cause and since when (a small dialog on a desktop, a sheet on a
  phone: `overlay.tsx`'s `openDialog`, as it is a list and not a menu of actions). The marks are one small fixed box,
  so nothing moves as a check turns two.
- **`lineOf(conversation)`, the quiet line and the pinned card** (communication.md, "On screen"):
  - between agents: one quiet line, who asked whom what, the answer and how it stands, "Fix login asked Shepherdr:
    Which library? · answered: Keep the current one · delivered"; no card, no buttons but the mark;
  - amber when it needs a look: not delivered (its cause), or one recipient not yet while others have it ("not yet
    with Reviewer"); amber is never red;
  - an open question to the developer is theirs, on its own card (today's open-asks and tray): nothing more is drawn;
  - answered by the developer and not yet with its asker: the card stays pinned above the message box, "Answered:
    <pick> · waiting for <asker>", with the marks; once the asker has it, it folds into its line "You answered <task>:
    <pick>".
- **Where (12b's plugin, as built and reviewed here):** a space's chat shows its conversations at their last move
  (`chatCards`), a task's chat those about it; the pinned card is in `aboveBox` (shown while the machine is down too);
  your own message's marks under it (`messageEdge`), in place of the old "Sent"/"Read" word.
- **Apps followed:** WhatsApp and iMessage (the ticks, a tap for each recipient), Slack (quiet inline status words,
  a failed send's own mark), Linear and GitHub (activity as one quiet line, never a card).

## 12b: the marks on screen, and the service's read

- **The read** (`service/conversations.ts`): each machine's store through its own shepherdr-task, read only
  (`shepherdr-task messages --json --after <seq>`, `outbox.page_read`: `messages_of` with the change log's cursor;
  communication.md G1, "through the task-command bridge"). From the cursor its last read gave, so while nothing moved
  the answer is `{"same": true}` and the snapshot doesn't change. Every 3 s, only while the switch is on and a page is
  open, as the stall view reads; another machine's through herdr-core's exec, as the Feedback page reads it (never
  `--on`). A machine out of reach keeps its last conversations; one no longer linked is dropped. Each conversation goes
  to its space's chat (`p:<space>`, `p:<machine>:<space>`) and the tasks it is about (its opener's `task:<ref>`, its
  task-scoped parties, and for a hand-up every task whose question it covers: each of their chats shows it), each mark as the store gives it (state, `seen`, since, cause); one with a mark outside the
  contract is left out and counted, never shown as something it isn't. 12a's demo-side reader (`page-record.ts`) is
  gone: `messages_of` already adds `seen`, so the service only maps. The demo's `?case=marks` is made from the store's
  shape through the same mapping. Past the read's limit (200) only settled history is left out: a conversation with a
  mark not yet taken nor withdrawn always comes, so newer talk elsewhere never pushes one still waiting off the page
  (the review's blocker).
  - **Turned down:** reading the SQLite file from the service (G1 keeps Python its one reader and writer until row 1's
    measurement says otherwise), and riding on the task lists' read (`core/tasklists.js`: it reads on a list's change,
    not the store's). The owner's change feed, when it comes, replaces the 3 s poll: the cursor stays.
- **No check before it goes out** (#960's review; the Assistant's answer, 2026-12-03, matching communication.md's
  "On screen" column and #837): `seen` decides first (delivered, not delivered, withdrawn); within Not yet confirmed
  the mark's state splits it: `pending` Sending and `held` Waiting with its cause, both a clock; `typed` and `unknown`
  one check, Sent; `taken` two. A message to several is its least gone recipient's (`tickOf`, `ticksOf`).
- **11a, 11b, 11c:** every hold reason (`HeldCause`) has its own words, and an unknown one is still said, never dropped
  (`causeWords`); `whyWaits(ticks)` is the one sentence "why it waits and for whom" ("Waiting for Reviewer, it is
  working"), on the pinned card, in the quiet line and at the top of the marks' dialog; all of it from the typed
  reason the store keeps, never a status word.
- **Your own messages** keep their marks drawn by the plugin (`messageEdge`) from a message's `delivery`, but nothing
  fills it from a real chat until 12c sends them through the store; the demo shows it.
- **Guard:** `PageGuard.test_the_service_reads_conversations_through_one_reader`: no service file opens the store or
  runs its read but `service/conversations.ts` (and main.ts's wiring).

## 12c: your own sends through Delivery (part 1)

The developer's own chat messages from the page, behind the same switch. The cut (one review round, the developer's
speed rule): the page's ordinary sends to this machine's Assistants and workers; the rest is named below and on #837.

- **Recorded before it is typed** (G1): `service/sends.ts` `sends.record(chat, cid, body)` runs `shepherdr-task chat-mark
  record <cid> --to <address>` (its words on stdin; `shepherdr_task/page_send.py`) before the held line holds or types
  anything. The message is a `chat` from `developer` under the page's own id, `chat:<cid>`, so a reload, a second tab
  or Send again finds the same message: the same words again are that record (its first `made` kept), other words
  under the id are refused with deliver's words, and nothing is typed. A store that can't keep it refuses the send
  too ("Not sent: Shepherdr couldn't record it"). Its address: `p:<space>` is `assistant:<space>`, `<ref>/worker` is
  `worker:<ref>` (`recipientOf`, web/shared/marks.ts, the page's rule too).
- **Its mark moves as the send goes** (`sends.move(cid, how)`, in order per message, never slowing the send): held with
  its cause where the held line holds it (Ctrl+Enter or a working agent: `working`; its question open: `prompt-open`;
  the developer's earlier words in its box: `developer-typing`; starting: `starting`; the send gate's hold:
  `starting`, `prompt-open`, or `not-safe` for a word not known); typed when it went into the terminal (also one that
  stayed in Claude Code's box: a try); failed with why when it was refused; taken only on box-watch's receipt (#978:
  its agent answered after it, in its log, newer than the receipt read before it went), which is the bare chat's
  in-log evidence (it carries no id). herdr-core's `started` is not taken as evidence for it: #978 found Claude Code
  answers `started: true` for a message it later hands back to its box. Send again on a failed one is the same
  message, its mark pending again.
- **The page draws it** from the store's read (12b's `ConversationReads`, read again at once after a move): the chat
  joins each of your messages to its record by its id (`withDelivery`, on its last part only), and the plugin draws
  its marks where the old "Sent"/"Read" word was. The tap is drawn at once: while the page's own copy is on its way and
  nothing is recorded yet, a clock that says Sending; a refusal takes it back, and the message says Not delivered with
  Send again (its line from #598). #978's states and words stay: words left in the box show "Not sent" with Send again
  and Discard, and no marks beside them. Your chat conversation draws no quiet line of its own (`lineOf`: `message`).
- **Never Sent before it is delivered:** pending is Sending, held is Waiting with its cause (a clock each), and typed
  or unknown is one check that says "Not yet confirmed" (VISION's word; the old "Sent" read as done). Two checks,
  Delivered, only once taken.
- **#634:** a space's chat starts its conversations with "N older conversations not shown" when the read left some out
  (`conversationsLeftOut`, `ConversationReads.leftOut()`); a task's chat doesn't say the machine's count.
- **Guard:** `PageGuard.test_the_developers_sends_are_recorded_through_one_writer`: `chat-mark` only from
  `service/sends.ts`, and `page_send` only through its command.
- **Turned down:** a TypeScript twin of `deliver` (rebuild.md: not built; G1 keeps Python the store's one writer);
  marks kept in the service's own files (a second record); confirming on herdr-core's `started` (above).
- **Apps followed:** WhatsApp and iMessage (a clock while it goes, one check, two; a failed send says so under the
  bubble with Send again), Slack (Not sent with its actions, quiet words).

**The review round** found three blockers, fixed after it (not reviewed again) or judged older than this part:
- Box-watch's receipt matched a longer message that starts with the same words. Delivery records taken only when the
  log's message holds exactly these words (`box-watch.ts` `wholeIn`).
- A send its record refused showed "Not yet confirmed" with only Remove. act now answers `{ok: false, notSent}` for a
  refusal before anything was typed, and the page shows Not delivered with Send again under the same id.
- A turn hold (Ctrl+Enter, a working agent) lives in memory only, so after a restart its record stays held. This is
  older than this part (the hold was lost the same way before; the page keeps the message, not yet confirmed, #598),
  and is named below.

**Left for 12c's next part** (on #837):
- another machine's chat (its record in that machine's store);
- a send that starts an Assistant or a stopped task's agent (`startFresh`, `sendToEnded`, `reply`);
- question-card answers (`answer`), and artifact and browser notes;
- turn holds kept across a restart, and the record's mark said when the chat has no row for it;
- a durable `taken` stopping a replay under the same id from typing again;
- marks on held rows and file messages in the chat renderer, and no "Sent" while the read catches up;
- the left-out count scoped to its chat;
- `unknown` for one the service stopped while typing (#921's may-have-gone-in);
- the held line's own records moved into the store (one record, not two);
- deleting the old send paths and per-feature marks;
- 11d to 11i, Base UI behind `overlay.tsx`, Playwright Test in CI.

## 12d: the rest of the developer's sends

12c's review items first (they lose or double messages), then the sends that start an agent and another machine's
chat; behind the same switch, one review round (the developer's speed rule).

- **Turn holds kept across a restart (#598):** a message held for its agent's turn (Ctrl+Enter, a working agent, the
  developer's earlier words in its box) whose record is in the store is kept on disk too (`held.json`, `turn`), and a
  restart takes it up and sends it once its agent rests; a hold that can't be kept is refused, its record failed, as
  layer 9d refuses one. Off, as before: memory only.
- **A durable taken:** `sends.record` answers the recipient's mark as the store keeps it, and `replayOf(kept)` is what a
  send asked again under its id answers from its record alone: taken is the first's answer and is never typed again,
  past `sent.json`'s hour; unknown is refused with MAY_HAVE_GONE.
- **Unknown (#921):** a held message that was going in when the service stopped (9d's `going`) is unknown in the store
  too (`chat-mark unknown`), never typed again under its id, still taken if its agent's log shows it later.
  `page_send` is the second writer of unknown beside `fan_send`: the try is the service's own held line's claim
  (`FanOutGuard` says so).
- **No Sent while the read catches up:** a row the chat would mark Sent has no record yet: it shows one check, Not yet
  confirmed, until the record is read (`withDelivery`); a row marked Read (history from before the switch) is left as it
  was, never a guess.
- **Marks on held rows and file messages:** a held row says what its record says (`queuedWords`: "Waiting: it is
  working"), Queued while there is none; a message whose last part is a file carries its marks under the file
  (`FileRow` draws the plugins' message edge).
- **The left-out count scoped to its chat (#634):** the store's read says how many it left out in each space
  (`left_out_by_space`), and the service keys them by chat (`conversationsLeftOut: {"p:[<machine>:]<space>": n}`); a
  space's chat says only its own.
- **Sends that start an agent** (`sends.starting(chat, cid, body, go, went)`): recorded before it starts, Waiting
  (starting) meanwhile, Not yet confirmed once it went in, Not delivered with why when it didn't start; a replay of one
  taken never starts it again. A new space's Assistant (`startFresh`: a first message that waits for its start moves
  with `holdFirst`: typed, unknown when it took a turn of its own first, failed), an ended Assistant (`sendToEnded`:
  recorded as `sendNow` will type it, before the restart; a fresh one after a failed restart keeps that record) and a
  stopped task's reply (`shepherdr-task reply`).
- **Another machine's chat** is recorded in that machine's store: `recipientOf` gives the same address there and
  `machineOf(chat)` the machine; `sends.there` runs `shepherdr-task chat-mark` through herdr-core's exec, as the read
  reaches it. A move finds its store by where this run recorded it, else by its agent's address (`at`: one taken up
  after a restart). With no way there it isn't recorded.
- **Turned down / cut:** the held line's own records moved into the store (one record, not two): the line's rows
  carry what the store's record doesn't (the agent's address, its kind, its files, why it waits in the line's own
  terms), so it needs the record's evidence to hold the line's state, a redesign of the line's restore: next part.
  Question-card answers through deliver: the hook asks behind the cards aren't in the store yet, so there is no message
  to answer there: next part, with them. Delivered for a fresh start's first message: nothing watches its log for the
  receipt yet, so it stays Not yet confirmed.

- **Overdue, still Not yet confirmed** (the Assistant's correction, from communication.md's Mark): a message that went
  out and isn't confirmed past `LATE_MS` (5 minutes) says since when and its cause, "cause unknown" or "Shepherdr
  stopped while typing it" (`lateOf`); never Sent, and Not sent only from box-watch's sight of the words in its box. A
  task's brief in its agent's terminal and not yet read says Not yet confirmed too (switch on).

**The review round** found four blockers, each fixed after it with its repro (not reviewed again): a hold's in-flight
claim kept on disk whenever its record is in the store (safe delivery off, a restart typed it twice); a turn hold of
any age comes back; a fresh start goes through once per id and a typed record answers a replay with the first's
answer; the record keeps the message as sent from here, so an ended remote Assistant's file message is one record
before the restart and after the copy. Its follow-ups: a receipt for a send restored as unknown (its log position isn't
kept); a definite start failure answered as `notSent`; a held send drawn from the store in a browser that didn't send
it.

**Left for 12d's next part** (on #837): the held line's records in the store (one record); question-card answers, and
artifact and browser notes, through Delivery; the receipt (Delivered) for a started agent's first message; the
record's mark said on the page when the chat has no row for it; deleting the old send paths and per-feature marks
(the switch-over); 11d to 11i, Base UI behind `overlay.tsx`, Playwright Test in CI.

## 12e: a started agent's first message, and 12d's follow-ups

Behind the same switch, one review round (the developer's speed rule).

- **A new Assistant's first message reaches Delivered:** handed in at its start (`startNew`) or held past its own
  screen (`holdFirst`), its log is watched for its receipt (`watchFirst`, box-watch's `logOnly`): taken once its agent
  answered exactly what its start typed (its template's words, then the developer's). A template whose words aren't
  known here (herdr-core's own) leaves it Not yet confirmed. Its kind is read once its terminal is up. Off: nothing
  watched.
- **A start that failed for sure is Not delivered, with Send again** (12d's follow-up): `startNew` (before hc run, or
  hc refusing here) and a stopped task's reply refused here throw `notSentOf`, so act answers `{ok: false, notSent}`.
  On another machine a lost link may have started it (link.py): `maybeGoneOf`, its record unknown, a Send again under
  its id refused with MAY_HAVE_GONE, never a second start.
- **A send restored as unknown still settles** (12d's follow-up): the held line keeps its log position (`prior`, and
  `logged`: its log could be read) with the going row on disk; a restart that finds it unknown watches its log only,
  past that position: taken once its agent's log shows it. One whose log couldn't be read as it went stays unknown.
- **Log only** (the review's blockers): a send watched again after a restart, and a first message, never get box-watch's
  Enter, Discard, Not sent or hold on later sends: the box may hold the developer's own new words.
- **Cut, named on #837** (the Assistant's answer, 2026-12-03): question-card answers through Delivery (the hook asks
  behind the cards go into the store first); artifact and browser notes (a page id for each, and their agent picked by
  Delivery, not inside shepherdr-artifact); Delivered for a stopped task's reply (nothing watches its restarted agent's
  log yet); a held send drawn from the store in a browser that didn't send it; the held line's records in the store.
- **The review round** found three blockers, each fixed after it with its repro in `sends.test.ts` (not reviewed again):
  an uncertain remote start was offered Send again; a restored send could press Enter on a new draft; a different
  message ("Do not continue", or one from before the try) could be its receipt. Its follow-ups: a first message whose
  Assistant took a turn first (`FIRST_TURN`, unknown) isn't watched; a receipt dropped from the watch before another
  machine's store confirmed the move.
- **The final check** (Codex read that fix alone) found five more, and its one review round three gaps in those fixes, each now a repro through `sends.ts`, box-watch's
  `act` route or `reply` (`sends.test.ts`, `box-watch.test.ts`, `test_page_send.AReplyThatWentIn`):
  - a start's Waiting (starting) reaches its store before anything starts, or nothing starts (Not delivered); a record
    still Waiting (starting) when its id comes again, by any route (`record()`), and no start of this run's under way
    (`startingNow`) is a start whose end never got there (a lost link, a restart): refused with `MAY_HAVE_STARTED`
    and moved to unknown, never started nor typed again; an ended Assistant's restart (`sendToEnded`) waits for its
    Waiting (starting) the same way (the audit after the round);
  - Send again and Discard refuse a send watched in its log only (`GONE_WORDS`): its box may hold a new draft;
  - a first message is found in its log by all of what its start typed, never by the developer's words alone; a send
    watched in its log only on this machine counts no message stamped before it went (`SAME_CLOCK`, one clock, in
    ms), so an older one a stale read missed is never its receipt (another machine's keeps the 60 s);
  - its receipt is the newest message of exactly its words, answered after it (`wholeIn`), wherever later messages
    that only hold its words ("Do not continue") are; such an answer no longer ends the watch: it goes on in its log
    only until its own receipt;
  - a task's reply that reached its agent before its task list's save failed says `went`, so the page shows it Not
    yet confirmed, never Not delivered with Send again.

## Follow-ups from the review round

The round's one blocker (a slow tab could miss a change until the next one, and a send the socket dropped moved its
revision) is fixed: `Live.drain` on Bun's drain, and a dropped send keeps the page's revision. Not reviewed again. Its
other findings, below the blocker bar, wait for 12b:
- ~~**One check before it goes out**~~: done in 12b (above).
- **Fold on the asker's receipt:** the developer's answered card folds once its asker has it, amber while others wait,
  focus moving to the line if it was on the card (`lineOf`).
- **A quiet line opens** to the conversation's messages whole (communication.md: "Open, it shows every message whole").
- **The guard** checks each entry point on its own and calls with a named cursor (`follow(have, f)`).
- **A step that names an id it never supplies** is refused before applying, and the page says it is catching up.
- **Bytes counted as UTF-8** for the feed's bound, its snapshot fallback and the numbers.

## Must-adds (#837, rebuild.md), each to its test or its part

| Item | Where |
|---|---|
| The message marks: one check, two once all have it, a tap for each recipient's own, a mark of its own with its cause | `web/shared/marks.test.ts`; what the screen shows: `web/plugins/conversations/conversations.test.tsx` (12b) |
| 11d: a page that can't reach Shepherdr says so; no stale snapshot | kept from #596 (`web/src/last-known.test.ts`); a resume is live again only on steps that build exactly now |
| 11e: two tabs, a reload, a lost response, a stale cursor, a slow tab | `web/shared/feed.test.ts`, `service/live-feed.test.ts`, `web/src/last-known.test.ts` (layer 12's tests) |
| 11f: patches show errors and never drop a section | `feed.test.ts`: a step that won't apply keeps what the page had and asks again |
| Slice 10: a line with one recipient not yet confirmed and one delivered is amber and names which | `marks.test.ts` |
| Slice 10: a question to the Assistant draws no card | `marks.test.ts` (a question between agents is a line) |
| The guard | `test/test_repo.py` `PageGuard`: one feed and one follower; the page reads `seen` only through `marks.ts` (12b's plugin joins it); the service reads the store only through `service/conversations.ts` (12b) |
| 11a, 11b, 11c: every hold reason reaches the page, one sentence why it waits and for whom, from the typed reason | `marks.test.ts` (each `HeldCause`, an unknown one, `whyWaits`), `service/conversations.test.ts` (every cause survives the read), `conversations.test.tsx` (on screen) (12b) |
| No check before it goes out (#960's review) | `marks.test.ts`, `conversations.test.tsx` (12b) |
| 12c: your own messages recorded before they are typed, their marks moved by the send, never Sent before delivered | `test/test_page_send.py` (the store), `service/sends.test.ts` (through `act`, the real shepherdr-task on a throwaway store), `marks.test.ts`, `conversations.test.tsx` |
| 12c: the tap drawn at once and rolled back on refusal; Send again on a failed one; #978's Not sent kept | `marks.test.ts` (`deliveryOf`, `withDelivery`), `sends.test.ts` (Send again is the same message, pending again) |
| 12c: the page says how many conversations it left out (#634) | `conversations.test.tsx` |
| 12d: turn holds kept across a restart, a durable taken, unknown after a restart mid-typing, sends that start an agent, another machine's chat | `service/sends.test.ts` (through `act` and `Sends`, the real shepherdr-task on a throwaway store), `test/test_page_send.py` |
| 12d: Not yet confirmed while the read catches up, marks on held rows and file messages, the left-out count per chat | `marks.test.ts`, `queued.test.ts`, `sent-images.test.tsx`, `conversations.test.tsx`, `service/conversations.test.ts`, `test_page_send.py` (`LeftOut`) |
| 12e: a new Assistant's first message Delivered on its log's receipt; a failed start Not delivered with Send again; an unknown send still taken | `service/sends.test.ts` (through `act`, the real shepherdr-task on a throwaway store) |
| 11h (last confirmed save), 11i (no key presses rebuilt; the standalone Ajv code; an enum for the page's own words), 11g (the 250 ms tests independent of file order), a Needs you row opening its message, Base UI behind `overlay.tsx`, Playwright Test in CI | a later 12 pull request |

## Not proven here

- 12b: the lines, marks and pinned card are proven on the demo's day (`?case=marks`, made through the service's read)
  and the store's read through both adapters; not yet with a real worker's ask recorded live and read by a running
  service across machines, nor in Insiders.
- The resume is proven through the real `Live` and the real kernel with a fake socket; not yet in a browser across a
  real service restart, nor in Insiders.

## The Feedback page's rows before the checkpoint (2026-12-03)

- **A jumped-to card keeps its buttons in view** (Feedback 41a72cfa85). A jump (a red count, a link, `?focus=`) centres
  the row when it fits with `JUMP_PAD` to spare, else puts its end, where a card's buttons are, `JUMP_PAD` above the
  chat's foot (`newest.ts` `jumpBy`). `JUMP_PAD` clears the ↓ and questions-below pill (`.toend`, a test reads its
  size from ds.css). The view shrinks after the jump on a phone (the box's tray and reply line come in) and a card
  grows as it fills in, so `keepPlaced` re-places the row on either's resize until the highlight ends or the reader
  touches the chat. The questions-below pill hides while the highlight lasts (`pillOf`). Turned down: `scrollIntoView`
  with `block: 'end'` (it takes no room for the pill, and runs once).
- **One period after a why** (Feedback 0742d09781): `landing.ended` adds the period a line needs only when the why
  has none; the On hold line itself keeps the why as written (its own lines, its own period).
- **A layer switch read as on** (Feedback b7f5e5ab6c): built in 10c part 2 (#982), `test_repo.LayerSwitches`.
- **'Sent' for an uncertain try** (Feedback f2d855484a): built in 12c to 12e behind `conversations`: a held, typed or
  waiting message shows its own mark, never Sent (`conversations.test.tsx`).
