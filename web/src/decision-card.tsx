// The decision card (docs/specs/ui-rebuild.md, slice 1; docs/design.md, Components): one card for whatever is the
// developer's to answer: a question, a hand-up, a landing, a proposal, a held command and a prompt only they may answer
// (the contract's ask kinds, protocol/schemas/acts/ask.schema.json). It draws what the need's record says, in one
// order: a quiet line of who asks and since when, the question, one sentence why it waits and for whom, each choice
// as a row with what it changes and the recommendation marked, then "Or answer in your own words", then the kind's own
// buttons. Each kind keeps its own answer route: this is only how it looks. A choice is a row, never a chip: chips are
// suggested replies alone. Its folded form is a row (DecisionRow), and once answered or withdrawn a quiet line
// (DecisionDone).
// Followed: iOS action sheets (the choices as full-width rows, the safe one first, a thumb's reach), Slack's Block Kit
// (a choice and the words of what it does; once picked the message says what was picked), GitHub's merge box (one
// primary action, why it waits said above it) and Linear's inbox (who and since when, quiet, over the item).
// States: open; a pick on its way (that row's mark turns, the others wait, aria-busy); a no from the server (its words
// under the rows, role alert, every row pressable again); answered and withdrawn (DecisionDone); read only, with why
// (last known while Shepherdr can't be reached, a machine out of reach): what it asked, each choice and what it does,
// and nothing to press. No motion of its own beyond a press: a card or a row comes and goes at once.
import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode } from 'react'
import { agoShort, agoWords } from '@shared/view.ts'
import type { IconName } from './icons.ts'
import { press, waiting } from './pending.ts'
import { ActError, cx, I, type CardActs } from './ui.tsx'
import './decision-card.css'

/** what asks: the contract's ask kinds, and the two the page draws the same way (a hand-in's landing decision, a
 *  command the guard held) */
export type DecisionKind = 'question' | 'hand-up' | 'landing' | 'proposal' | 'prompt' | 'command' | 'hand-in'

/** each kind's mark, in the quiet line and its folded row: a question in amber, as the chat marks one; a prompt and a
 *  held command by their terminal; a hand-in by its Ready mark */
export const KIND_MARK: Record<DecisionKind, { n: IconName; c: string }> = {
  question: { n: 'ask', c: 'c-ask' },
  'hand-up': { n: 'ask', c: 'c-ask' },
  landing: { n: 'merged', c: 'c-ask' },
  proposal: { n: 'ask', c: 'c-ask' },
  prompt: { n: 'term', c: 'c-ask' },
  command: { n: 'prompt', c: 'c-ask' },
  // a hand-in waits for you as any decision does: its mark the ask's, never Ready's green check, which reads as done
  'hand-in': { n: 'ask', c: 'c-ask' },
}

/** the words of the field that opens your own answer */
export const OWN_WORDS = 'Or answer in your own words…'

export interface DecisionOption {
  /** stays while the card is open: its press's id */
  id: string
  label: string
  /** what picking it changes (the contract's `changes`, a choice's description): said under it, read as its description */
  changes?: ReactNode
  recommended?: boolean
  /** a pick that asks the server, through the card's acts: it sends at once */
  run?: () => Promise<string | null>
  /** its words while it goes ("Sending…") */
  busy?: string
  /** false: a yes lets go at once (pending.ts) */
  hold?: boolean
  /** or a pick that does something on the page first (opens a box for words, drafts a reply, asks to confirm) */
  pick?: () => void
  /** marked: the pick made (on its way, or kept), or ticked where several may be picked */
  on?: boolean
  disabled?: boolean
  /** going on its own (a merge under way): its busy words and a turning mark, nothing to press */
  going?: boolean
  /** data- attributes a kind finds its row by (a landing's, to give focus back) */
  data?: Record<`data-${string}`, string>
}

/** "Or answer in your own words": a field-shaped button that opens the kind's own way to type an answer in place
 *  (open: that box, its Cancel and its Send), or that takes you to the box that answers it */
export interface OwnWords {
  label?: string
  open?: boolean
  onOpen: () => void
  /** the box while open */
  box?: ReactNode
}

export interface DecisionProps {
  /** the card's id (data-card): the same card wherever it shows */
  id: string
  kind: DecisionKind
  /** who asks, its task's title or Shepherdr */
  who?: string
  /** since when it waits (ms) */
  since?: number
  /** a step of several ("1 of 3") */
  step?: string
  title?: ReactNode
  /** one sentence: why it waits and for whom */
  why?: ReactNode
  /** what it is about, between the why and the choices: a command, a plan, a setting, a hand-in's result */
  children?: ReactNode
  options?: DecisionOption[]
  /** several may be picked: each row ticks, the kind's Send sends them */
  several?: boolean
  /** its choices are said here and answered elsewhere (a prompt, in its own terminal): a list to read */
  readChoices?: boolean
  acts?: CardActs
  own?: OwnWords | null
  /** the kind's own buttons, the primary last */
  actions?: ReactNode
  /** a quiet line under the buttons (what became of a pick) */
  after?: ReactNode
  /** it can't be answered here, and why (Last known, a machine out of reach): drawn to read, nothing to press */
  readOnly?: string
  /** inside its folded row (the chat's pinned bar): no frame, and the row above is its who and its question */
  /** under its folded row, which names it; showTitle: the row's question isn't this one (a later step of several) */
  flat?: { labelledBy: string; showTitle?: boolean }
  /** the first choice takes the focus (a step that replaced the one just answered, which had it) */
  focusFirst?: boolean
  className?: string
  data?: Record<`data-${string}`, string | undefined>
}

const MOVE = new Set(['ArrowDown', 'ArrowUp', 'Home', 'End'])

/** the arrow keys move between a card's choices, as a list's rows (Tab still goes on to the next control) */
function moveIn(e: KeyboardEvent<HTMLElement>) {
  if (!MOVE.has(e.key) || e.altKey || e.metaKey || e.ctrlKey) return
  const rows = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('button.dc-opt:not(:disabled)')]
  const at = rows.indexOf(document.activeElement as HTMLButtonElement)
  if (at < 0 || !rows.length) return
  e.preventDefault()
  const next = e.key === 'Home' ? 0 : e.key === 'End' ? rows.length - 1 : (at + (e.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length
  rows[next]!.focus()
}

/** how long ago, short on screen and whole for a screen reader */
export function Since({ at }: { at: number }) {
  const short = agoShort(at)
  return (
    <>
      <span aria-hidden="true">{short}</span>
      <span className="vh">{`asked ${agoWords(at)}`}</span>
    </>
  )
}

/** the card focus was last in: once it settles to its line, that line takes the focus its pressed row had, rather
 *  than drop it to the page (WCAG 2.4.3) */
let focusedCard: string | null = null

export function DecisionCard(p: DecisionProps) {
  const id = useId()
  const tid = `${id}q`, wid = `${id}w`
  const mark = KIND_MARK[p.kind]
  const ro = !!p.readOnly
  const optErr = !ro && !!p.acts?.now?.error && !!p.options?.some((o) => o.id === p.acts!.now!.which)
  const busy = waiting(p.acts?.now)
  const kicker = (!p.flat && (p.who || p.since)) || p.step
  const showTitle = !!p.title && (!p.flat || !!p.flat.showTitle)
  return (
    <section
      className={cx('card dc', p.flat && 'flat', ro && 'ro', p.className)}
      data-card={p.id}
      data-decision={p.kind}
      {...p.data}
      aria-labelledby={showTitle ? tid : p.flat?.labelledBy}
      aria-describedby={p.why ? wid : undefined}
      onFocus={() => { focusedCard = p.id }}
    >
      {kicker && (
        <p className="dc-k">
          {!p.flat && <I n={mark.n} c={ro ? 'c-mute' : mark.c} />}
          {p.who && !p.flat && <span className="dc-who">{p.who}</span>}
          {p.step && <span className="dc-step">{p.step}</span>}
          {p.since && !p.flat ? <span className="dc-at"><Since at={p.since} /></span> : null}
        </p>
      )}
      {ro && <p className="dc-ro"><I n="clock" />{p.readOnly}</p>}
      {showTitle && <p className="dc-q" id={tid}>{p.title}</p>}
      {p.why && <p className="dc-why" id={wid}>{p.why}</p>}
      {p.children}
      {!!p.options?.length && <Options options={p.options} several={!!p.several} acts={p.acts} readOnly={ro || !!p.readChoices} focusFirst={p.focusFirst} />}
      {/* a choice's press that failed says so under the choices, where the eye is; an action's under its button */}
      {optErr && <ActError acts={p.acts!} />}
      {p.own && !ro && (p.own.open ? p.own.box : (
        <button type="button" className="dc-own" disabled={busy} onClick={p.own.onOpen}>
          <I n="pen" />
          <span>{p.own.label ?? OWN_WORDS}</span>
        </button>
      ))}
      {p.actions && !ro && <div className="acts">{p.actions}</div>}
      {p.after}
      {p.acts && !ro && !optErr && <ActError acts={p.acts} />}
    </section>
  )
}

/** the choices: a row each, its words then what it changes; to read only, a list of the same (exported for a card
 *  that lists several questions' choices, each under its own) */
export function Options({ options, several, acts, readOnly, focusFirst }: { options: DecisionOption[]; several: boolean; acts?: CardActs; readOnly: boolean; focusFirst?: boolean }) {
  const id = useId()
  const group = useRef<HTMLDivElement>(null)
  useEffect(() => { if (focusFirst) group.current?.querySelector<HTMLButtonElement>('button.dc-opt:not(:disabled)')?.focus({ preventScroll: true }) }, [focusFirst])
  if (readOnly)
    return (
      <ul className="dc-opts" aria-label="Its choices">
        {options.map((o) => (
          <li key={o.id} className={cx('dc-opt', o.on && 'on')}>
            <Mark several={several} on={!!o.on} />
            <span className="dc-l">{o.label}{o.recommended && <Rec />}{o.on && <span className="vh">, picked</span>}</span>
            {o.changes && <span className="dc-c">{o.changes}</span>}
          </li>
        ))}
      </ul>
    )
  const p = acts?.now
  const anyGoing = waiting(p) || options.some((o) => o.going)
  // what a pressed row is doing, read out once it shows ("Stop the deploy: Sending…"); the region is there, empty,
  // before any press, so its words are announced
  const going = options.find((o) => o.going || (waiting(p) && p!.which === o.id && !!p!.shown))
  return (
    <>
    <span className="vh" role="status">{going ? `${going.label}: ${going.busy ?? 'Sending…'}` : ''}</span>
    <div ref={group} className="dc-opts" role="group" aria-label={several ? 'Pick any' : 'Pick one'} onKeyDown={moveIn}>
      {options.map((o, i) => {
        const mine = waiting(p) && p!.which === o.id
        const shown = (mine && !!p!.shown) || !!o.going
        const cid = `${id}${i}`
        return (
          <button
            key={o.id}
            type="button"
            className={cx('dc-opt', o.on && 'on', mine && 'going')}
            {...o.data}
            disabled={o.disabled || (anyGoing && !mine && !o.going)}
            aria-disabled={mine || o.going || undefined}
            aria-busy={shown || undefined}
            aria-pressed={several || o.on !== undefined ? !!o.on : undefined}
            // its name is its words (and Recommended); what it changes, or what it is doing, its description
            aria-label={o.recommended ? `${o.label}, Recommended` : o.label}
            aria-describedby={o.changes || shown ? cid : undefined}
            onClick={() => {
              if (o.going || waiting(p)) return
              if (o.run && acts) void press(acts.card, acts.at, o.id, o.run, o.hold)
              else o.pick?.()
            }}
          >
            {shown ? <I n="working" c="dc-mk" /> : <Mark several={several} on={!!o.on} />}
            <span className="dc-l">{o.label}{o.recommended && <Rec />}</span>
            {shown ? <span className="dc-c" id={cid}>{o.busy ?? 'Sending…'}</span> : o.changes && <span className="dc-c" id={cid}>{o.changes}</span>}
          </button>
        )
      })}
    </div>
    </>
  )
}

/** a choice's mark: a ring for one of several answers (filled once picked), a box where several may be ticked */
function Mark({ several, on }: { several: boolean; on: boolean }) {
  return <span className={cx('dc-mk', several ? 'box' : 'ring', on && 'on')} aria-hidden="true">{several && on && <I n="check" />}</span>
}

/** the recommendation: words beside the choice's, read with it ("Stripe, recommended"), never colour alone */
function Rec() {
  return <><span className="vh">, </span><span className="dc-rec">Recommended</span></>
}

/** the card folded: one row, its mark, the question cut with …, who asks and since when, opening it in place, or
 *  (`current` given) picking the one card shown beside the list (the pinned bar's list; Needs you's rows later).
 *  `controls`: the card it opens, while open */
export function DecisionRow({ kind, title, who, since, note, open, toggle, controls, id, current, data }: {
  kind: DecisionKind
  title: string
  who?: string
  since?: number
  /** said in place of who: its machine out of reach */
  note?: string
  open: boolean
  toggle: () => void
  controls?: string
  id?: string
  /** a list beside its card: this row's card is the one shown (aria-current), and no chevron */
  current?: boolean
  data?: Record<`data-${string}`, string>
}) {
  const mark = KIND_MARK[kind]
  const pick = current !== undefined
  return (
    <button type="button" className="dc-row" id={id} {...data} aria-expanded={pick ? undefined : open} aria-current={pick ? current || undefined : undefined} aria-controls={open ? controls : undefined} onClick={toggle}>
      <I n={mark.n} c={mark.c} />
      <span className="dc-rt">
        <span className="dc-rq">{title}</span>
        {(who || note || !!since) && (
          <span className="dc-rw">
            {note ?? who}
            {since && !note ? <>{who ? ' · ' : ''}<Since at={since} /></> : null}
          </span>
        )}
      </span>
      {!pick && <I n="down" c={cx('dc-chev', open && 'up')} />}
    </button>
  )
}

/** the card once settled, where it stood: a quiet line, its question and what became of it ("You answered: Stripe",
 *  "Withdrawn: answered in its terminal"), as Slack replaces a message's buttons with what was picked */
export function DecisionDone({ id, title, said, icon = 'check', data }: { id: string; title?: ReactNode; said: ReactNode; icon?: 'check' | 'minus' | 'warn'; data?: Record<`data-${string}`, string> }) {
  const ref = useRef<HTMLDivElement>(null)
  // its card had the focus and took it away when it settled: the line holds it, so Tab goes on from here
  useEffect(() => {
    const a = document.activeElement
    if (focusedCard !== id || (a && a !== document.body)) return
    focusedCard = null
    ref.current?.focus({ preventScroll: true })
  }, [id])
  return (
    <div ref={ref} tabIndex={-1} className={cx('dc-done', icon !== 'check' && 'quiet')} data-card={id} data-done="" {...data}>
      <I n={icon} c="s16" />
      <span className="dc-dt">
        {title && <span className="dc-dq">{title}</span>}
        <span className="dc-ds">{said}</span>
      </span>
    </div>
  )
}
