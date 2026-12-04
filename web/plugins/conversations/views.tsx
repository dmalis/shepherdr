// Core rebuild layer 12 (docs/specs/layers/12-the-page.md), behind its switch (Settings › Plugins › Conversations and
// marks, off): what the page draws of Delivery's record, read through web/shared/marks.ts and never worked out here.
// These views come after the first screen (client.tsx registers them through laterView).
// - The marks: a clock until it goes out (Sending; Waiting, with why and for whom), one check sent, two once every recipient took it into its turn, a mark of its own with its cause when it
//   couldn't be delivered. Small, quiet, the same size whatever they say, so nothing moves as they change. A tap lists
//   each recipient's own (a small dialog on a desktop, a sheet on a phone: it is a list, not a menu of actions). As WhatsApp's and iMessage's ticks (the
//   developer's direction on #837), with Slack's quiet inline status for the words.
// - One quiet line per conversation between agents, in its space's chat where it last moved: no card, no buttons, as
//   Linear's and GitHub's activity lines. Amber when it needs a look (not delivered, or one recipient not yet), never red.
// - The developer's answered question stays on the chat's pinned bar until its asker has it, a quiet row under what is
//   still open: its question, then "Answered: <pick> · waiting for <asker>" with its marks, then folds into its quiet
//   line (docs/specs/ui-rebuild.md slice 2). An open question keeps its own card (open-asks, the pinned bar).
import { useSnap, type Thread } from '@client/kernel.ts'
import { openDialog } from '@client/overlay.tsx'
import { Btn, cx, I } from '@client/ui.tsx'
import { lateOf, lineOf, markWords, recipientWords, SENDING, SENT, tickOf, ticksOf, WAITING, whyWaits, type PageConversation, type Ticks } from '@shared/marks.ts'
import { Position, Seen } from '@shared/protocol-gen.ts'
import type { Message, Snapshot } from '@shared/types.ts'
import { mineOf } from './client.tsx'
import './conversations.css'

/** a time of day, as the chat's own rows say it (chat/client.tsx) */
const clock = (at: number) => {
  const d = new Date(at)
  return `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
}

/** who an address is, in the chat's words: You, Shepherdr (a space's Assistant), a task by its title, else its role */
export function namer(snap: Snapshot | null): (address: string) => string {
  return (a) => {
    if (a === Position.DEVELOPER) return 'You'
    if (a === Position.SHEPHERDR) return 'Shepherdr'
    const [role = a, ...rest] = a.split(':')
    if (role === Position.ASSISTANT) return 'Shepherdr'
    const home = (rest.at(-1) ?? '').split('#')[0]
    if (role === 'worker') {
      const t = snap?.tasks.find((x) => x.id === home)
      if (t) return t.name
    }
    return role.charAt(0).toUpperCase() + role.slice(1)
  }
}

/** a clock before it goes out (Sending, Waiting), one check once sent, two once delivered, its own mark otherwise */
const ICON = { [SENDING]: 'clock', [WAITING]: 'clock', [SENT]: 'check', [Seen.DELIVERED]: 'checks', [Seen.NOT_DELIVERED]: 'warn', [Seen.WITHDRAWN]: 'minus' } as const

/** a message's marks: one button, its icon only (its words are its name); a tap opens each recipient's own */
export function Marks({ ticks, name, words = false }: { ticks: Ticks; name: (a: string) => string; words?: boolean }) {
  // 12d: an overdue one check says since when and why, still Not yet confirmed
  const late = lateOf(ticks, Date.now())
  const said = markWords(ticks) + (late ? ` since ${clock(late.since)}, ${late.why}` : '')
  // 11b: with several recipients, one sentence says which it waits for and why (one recipient: its row says it)
  const why = ticks.each.length > 1 ? whyWaits(ticks, name) : null
  return (
    <button
      type="button"
      className={cx('mk', `mk-${ticks.tick}`, ticks.amber && 'mk-look')}
      aria-label={`${said}. Show each recipient`}
      aria-haspopup="dialog"
      data-marks={ticks.tick}
      onClick={() =>
        openDialog((close) => (
          <>
            <h2>{said}</h2>
            {why && <p className="mk-why">{why}</p>}
            <MarksList ticks={ticks} name={name} />
            <div className="acts">
              <Btn onClick={close}>Close</Btn>
            </div>
          </>
        ), { label: said })
      }
    >
      <I n={ICON[ticks.tick]} c="s16" />
      {words && <span className="mk-w">{said}</span>}
    </button>
  )
}

/** each recipient's own mark, with its cause and since when */
export function MarksList({ ticks, name }: { ticks: Ticks; name: (a: string) => string }) {
  return (
    <ul role="list" className="mk-list" aria-label="Each recipient">
      {ticks.each.map((e) => (
        <li key={e.to} className={cx(e.seen === Seen.NOT_DELIVERED && 'c-ask')}>
          <I n={ICON[tickOf(e)]} c="s16" />
          <span className="mk-r">{recipientWords(e, name)}</span>
          <span className="mk-t">{e.seen === Seen.DELIVERED ? '' : `since ${clock(e.since)}`}</span>
        </li>
      ))}
    </ul>
  )
}


/** one conversation's quiet line (nothing for one drawn as a card or pinned) */
export function ConversationLine({ c, snap }: { c: PageConversation; snap: Snapshot | null }) {
  const name = namer(snap)
  const l = lineOf(c, name)
  if (l.show !== 'line') return null
  return (
    <div className={cx('fold quiet cv-line', l.amber && 'cv-look')} data-conversation={c.id}>
      <I n="chat" c="s16" />
      <span className="ql">
        {l.text}
        <span className="qm">{clock(l.at)}</span>
      </span>
      <Marks ticks={l.ticks} name={name} />
    </div>
  )
}

/** the developer's answered questions whose askers don't have the answer yet: rows in the pinned bar's list */
export function AnsweredPins({ thread }: { thread: Thread }) {
  const snap = useSnap()
  const name = namer(snap)
  const pins = mineOf(snap, thread).flatMap((c) => {
    const l = lineOf(c, name)
    return l.show === 'pinned' ? [{ c, l }] : []
  })
  if (!pins.length) return null
  return (
    <ul className="cv-pins" aria-label="Answered, on the way">
      {pins.map(({ c, l }) => {
        const title = String((l.ask.payload as { title?: unknown } | undefined)?.title ?? '')
        return (
          <li key={c.id} className={cx('cv-pin', l.amber && 'cv-look')} data-conversation={c.id}>
            <I n="check" c="cv-pm" />
            <span className="cv-pt">
              <span className="t">{title}</span>
              <span className="cv-s">
                <span className="s">{l.text}</span>
                <Marks ticks={l.ticks} name={name} />
              </span>
            </span>
          </li>
        )
      })}
    </ul>
  )
}

/** your own message's marks, under it, from Delivery's record */
export function MessageMarks({ msg }: { msg: Message }) {
  const snap = useSnap()
  if (!msg.delivery || msg.who !== 'you') return null
  return (
    <div className="cv-edge">
      <Marks ticks={ticksOf(msg.delivery)} name={namer(snap)} words />
    </div>
  )
}
