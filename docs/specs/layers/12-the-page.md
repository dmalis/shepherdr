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
| **12a** (this one) | The page's side: `subscribe(rev) -> patches \| snapshot` and resume, wired live; the message marks, the quiet lines and the pinned answered card as readers of Delivery's record shape, fed by the demo | merged layers only (7's outbox record, 9a's `seen`) | this pull request |
| **12b** | The service's sends through the owner's `deliver` and `state` (slice 11), and the service reading the conversation store into the page's snapshot and chats (`messagesOf`), through the demo's `web/demo/page-record.ts`, moved into the service then; deletes the old send paths and per-feature marks | 9b's `messagesOf`, 9c's send gate, layer 10 | after 9 and 10 land |

The cut (the Assistant's answer, 2026-12-03): nothing gives the page outbox rows until 9b's `messagesOf`, so 12a builds
the readers and the components over the record's shape and proves them on the demo; the service's read is 12b's.

## The switch

`conversations` (Settings › Plugins › Conversations and marks), **off until switched on** (`service/next.ts`
`LAYER_12`, `offByDefault`). It gates both halves:
- **The socket:** on, `service/live.ts` sends revisioned snapshots and steps and resumes a page from its revision; off,
  it sends today's `snapshot` and `patch` with no revision, and a page that names one is sent the snapshot whole as
  before. The page needs no switch of its own: it follows whatever the service sends, and names a revision only when
  the service gave it one.
- **The page plugin** `web/plugins/conversations`: left out of the page while off (as every plugin switch). Its data
  (`Snapshot.conversations`, `Message.delivery`) is sent by nobody but the demo until 12b.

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
(layer 9a), added by `web/demo/page-record.ts`'s `pageMessage(record, sender)`: the demo feeds the page
through it now, and 12b calls it on the store's rows.

- **`ticksOf(message)`, the marks** (the developer's direction on #837; WhatsApp's and iMessage's ticks): **one check**
  (`sent`) once it is saved and sent, **two** (`delivered`) once every recipient's mark reads delivered, **a mark of its
  own** (`not-delivered`, a warning sign in amber) with its cause, never a quiet single check; `withdrawn` for everyone
  withdrawn. A tap lists each recipient's own, with its cause and since when (a small dialog on a desktop, a sheet on a
  phone: `overlay.tsx`'s `openDialog`, as it is a list and not a menu of actions). The marks are one small fixed box, so nothing moves as a check turns two.
- **`lineOf(conversation)`, the quiet line and the pinned card** (communication.md, "On screen"):
  - between agents: one quiet line, who asked whom what, the answer and how it stands, "Fix login asked Shepherdr:
    Which library? · answered: Keep the current one · delivered"; no card, no buttons but the mark;
  - amber when it needs a look: not delivered (its cause), or one recipient not yet while others have it ("not yet
    with Reviewer"); amber is never red;
  - an open question to the developer is theirs, on its own card (today's open-asks and tray): nothing more is drawn;
  - answered by the developer and not yet with its asker: the card stays pinned above the message box, "Answered:
    <pick> · waiting for <asker>", with the marks; once the asker has it, it folds into its line "You answered <task>:
    <pick>".
- **Where:** a space's chat shows its conversations at their last move (`chatCards`), a task's chat those about it;
  the pinned card is in `aboveBox` (shown while the machine is down too); your own message's marks under it
  (`messageEdge`), in place of the old "Sent"/"Read" word.
- **Apps followed:** WhatsApp and iMessage (the ticks, a tap for each recipient), Slack (quiet inline status words,
  a failed send's own mark), Linear and GitHub (activity as one quiet line, never a card).

## Must-adds (#837, rebuild.md), each to its test or its part

| Item | Where |
|---|---|
| The message marks: one check, two once all have it, a tap for each recipient's own, a mark of its own with its cause | `web/shared/marks.test.ts`, `web/plugins/conversations/conversations.test.tsx` |
| 11d: a page that can't reach Shepherdr says so; no stale snapshot | kept from #596 (`web/src/last-known.test.ts`); a resume is live again only on steps that build exactly now |
| 11e: two tabs, a reload, a lost response, a stale cursor, a slow tab | `web/shared/feed.test.ts`, `service/live-feed.test.ts`, `web/src/last-known.test.ts` (layer 12's tests) |
| 11f: patches show errors and never drop a section | `feed.test.ts`: a step that won't apply keeps what the page had and asks again |
| Slice 10: a line with one recipient not yet confirmed and one delivered is amber and names which | `marks.test.ts` |
| Slice 10: a question to the Assistant draws no card | `marks.test.ts` (a question between agents is a line) |
| The guard | `test/test_repo.py` `PageGuard`: one feed and one follower; the page reads `seen` only through `marks.ts` and its plugin |
| 11a, 11b, 11c (hold reasons, "why it waits and for whom", card text from the typed reason), 11h (last confirmed save), 11i (no key presses rebuilt; the standalone Ajv code; an enum for the page's own words), 11g (the 250 ms tests independent of file order), the tap drawn at once and rolled back, Send again, a Needs you row opening its message, Base UI behind `overlay.tsx`, Playwright Test in CI | 12b, or a later 12 pull request: each needs the service's sends or its reads of the store |

## Not proven here

- Nothing live sends `conversations` or `Message.delivery` yet: the marks, lines and pinned card are proven on the
  demo and in tests, not on a real conversation (12b).
- The resume is proven through the real `Live` and the real kernel with a fake socket; not yet in a browser across a
  real service restart, nor in Insiders.
