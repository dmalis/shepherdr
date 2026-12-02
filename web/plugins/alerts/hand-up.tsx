// A hand-up's card (fork Needs you 6b; the design: docs/specs/needs-you.md): Shepherdr handed a task's wait up to the
// person (shepherdr-task alert --task, optional --choice). In the task, where it came up: "Needs you · <the ask>", a line
// more, the other tasks the same question holds, and its choices as buttons. With no choices, Answer in chat opens
// Shepherdr's chat about the task. The pattern of Slack's and Linear's actionable notifications: the question, then one
// button per answer.
// dmalis/shepherdr#731: a choice goes through the service, which claims the hand-up once for every task it holds
// (service/hand-up-answer.ts) and sends it: to Shepherdr's chat as the person's own message about this task, or as a
// choice Herdr does itself on each task's wait (#617), then takes the hand-up back on each task. The first pick that
// reached the service wins on every device: a later, different one says it lost and what won. The pick stays marked
// (as a poll's vote in Slack) with what became of it under the chips, and while it isn't confirmed its Retry stays,
// here and, once Shepherdr takes the hand-up back or rewords it meanwhile, on a card of its own in each task it holds,
// as a message that didn't go keeps its Retry in Slack or iMessage. Nothing is kept on the page: it is the snapshot's.
import { useSyncExternalStore } from 'react'
import { act, attempt, go } from '@client/kernel.ts'
import { HOLD_MAX, shortError } from '@client/pending.ts'
import { replyToTask } from '@plugins/chat/slide.tsx'
import { LandingAnswer } from '@plugins/chat/landing-answer.tsx'
import { assistantDown } from '@shared/open-questions.ts'
import { ActBtn, ActError, useCardActs, type CardActs } from '@client/ui.tsx'
import { attentionOf, leadOf, type Action } from '@shared/attention.ts'
import { tierLabel } from '@shared/needs-words.ts'
import { answerLine, answerOf, lostWords, retryable, type HandUpAnswer } from '@shared/hand-up-answer.ts'
import type { Snapshot, Task } from '@shared/types.ts'

export { answerText } from '@shared/hand-up-answer.ts'

/** the task's open hand-up action, if it has one */
export function handUpOf(snap: Snapshot, t: Pick<Task, 'id'>): (Action & { handUp: NonNullable<Action['handUp']> }) | null {
  const a = leadOf(attentionOf(snap), t.id)
  return a?.up === 'asked' && a.handUp ? (a as Action & { handUp: NonNullable<Action['handUp']> }) : null
}

/** an answer to a hand-up of this task that isn't confirmed while the hand-up is gone (taken back, or now another
 *  question): its own card keeps it, with Retry, until it is in */
export const pendingOf = (snap: Snapshot, t: Pick<Task, 'id'>, open: string | null): HandUpAnswer | undefined =>
  snap.handUpAnswers?.find((x) => x.tasks.includes(t.id) && x.lead !== open && x.state !== 'went')

/** a Retry of the answer the service holds: under its one send id, so it never goes twice */
const retry = (lead: string, choice: string, task: string) => () => attempt({ type: 'handup-answer', lead, choice, task })

/* ---------- this page's picks the service hasn't taken yet ---------- */
// A pick on its way, or one whose request never got an answer (the link dropped, the service was down) or was refused:
// the page's own outbox, as a chat's unsent message (Slack, iMessage), until the snapshot holds the service's answer
// for that hand-up. It is never a second claim: the service decides, and a page's pick only asks it. It keeps the
// question as the page saw it, so the pick, its Retry, or the note that it lost stays in each task it was asked in when
// Shepherdr takes the hand-up back meanwhile. In memory only: a reload starts without it.

/** a pick this page sent, as the page saw its hand-up */
export interface Sent {
  lead: string
  what: string
  choice: string
  /** the task whose card it was picked on, and every task the question held */
  task: string
  tasks: string[]
  /** Shepherdr's chat in the question's space; none for a choice Herdr does itself (only an open hand-up takes that) */
  chat?: string
  /** when the hand-up was asked (HandUp.at): the same pick on the same ask keeps one send id in the service */
  asked?: number
  at: number
  /** the service said yes: it waits for the snapshot to show it */
  ok?: true
  /** it didn't get through, in the service's or the link's words */
  error?: string
  /** another pick was first: the one that won */
  won?: string
}

const sent = new Map<string, Sent>()
const heard = new Set<() => void>()
let sentVersion = 0
const told = () => {
  sentVersion++
  for (const f of heard) f()
}
const useSent = () => useSyncExternalStore((f) => (heard.add(f), () => void heard.delete(f)), () => sentVersion, () => sentVersion)

/** tests: a pick as this page kept it; none to forget them all */
export function keepSent(s?: Sent) {
  if (s) sent.set(s.lead, s)
  else sent.clear()
  told()
}

/** this page's pick on hand-up `lead` while the snapshot doesn't hold it yet (the service's own answer is then shown) */
const sentOf = (snap: Snapshot, lead: string): Sent | undefined => {
  const s = sent.get(lead)
  return s && answerOf(snap, lead)?.choice !== s.choice ? s : undefined
}

/** a pick lost to another: what won, from the service's no or from the snapshot */
const wonOf = (snap: Snapshot, s: Sent) => s.won ?? (s.ok ? undefined : answerOf(snap, s.lead)?.choice)

/** its line under the chips */
const sentLine = (snap: Snapshot, s: Sent) => {
  const won = wonOf(snap, s)
  if (won && won !== s.choice) return lostWords(s.choice, won)
  return answerLine(s.error ? { state: 'failed', choice: s.choice, error: s.error } : { state: 'sending', choice: s.choice })
}

/** asks the service for the pick: what it says is kept on the pick (the card shows it), never thrown at the button */
async function send(s: Omit<Sent, 'at' | 'ok' | 'error' | 'won'>): Promise<null> {
  const mine: Sent = { ...s, at: sent.get(s.lead)?.at ?? Date.now() }
  sent.set(s.lead, mine)
  told()
  let r: { ok?: boolean; error?: string; won?: string }
  try {
    r = await act({ type: 'handup-answer', lead: s.lead, choice: s.choice, task: s.task, what: s.what, tasks: s.tasks, chat: s.chat, asked: s.asked })
  } catch (e) {
    r = { ok: false, error: e instanceof Error && e.message ? e.message : 'That did not work.' }
  }
  if (sent.get(s.lead) !== mine) return null
  if (r.ok === false) sent.set(s.lead, { ...mine, error: shortError(r.error || 'That did not work.'), ...(r.won ? { won: r.won } : {}) })
  else {
    // the service holds it now: shown from the snapshot once that comes, or let go in time
    const ok: Sent = { ...mine, ok: true }
    sent.set(s.lead, ok)
    setTimeout(() => {
      if (sent.get(s.lead) === ok) {
        sent.delete(s.lead)
        told()
      }
    }, HOLD_MAX)
  }
  told()
  return null
}

const forgetSent = (lead: string) => async () => {
  sent.delete(lead)
  told()
  return null
}

/** its line and buttons: Retry and Don't send while it didn't get through, Dismiss once it lost */
function SentState({ snap, s, acts, live }: { snap: Snapshot; s: Sent; acts: CardActs; live?: true }) {
  const won = wonOf(snap, s)
  const lost = !!won && won !== s.choice
  return (
    <>
      <span className={s.error && !lost ? 's c-red' : 's'} role={live && 'status'} aria-hidden={!live || undefined}>{sentLine(snap, s)}</span>
      {(lost || s.error) && (
        <div className="acts">
          {lost ? (
            <ActBtn acts={acts} id="dismiss" busy="Dismissing…" hold={false} run={forgetSent(s.lead)}>Dismiss</ActBtn>
          ) : (
            <>
              <ActBtn acts={acts} id="drop" busy="Removing…" hold={false} run={forgetSent(s.lead)}>Don’t send</ActBtn>
              <ActBtn acts={acts} id="retry" kind="pri" busy="Sending…" hold={false} run={() => send(s)}>Retry</ActBtn>
            </>
          )}
        </div>
      )}
    </>
  )
}

/** a pick of this page's whose hand-up is gone from this task before the service took it, or that lost: the question as
 *  the page saw it, the pick, and what became of it */
export function SentCard({ snap, lead, t }: { snap: Snapshot; lead: string; t: Task }) {
  useSent()
  const acts = useCardActs(`handup-sent:${lead}`, lead)
  const s = sentOf(snap, lead)
  if (!s || s.ok) return null
  return (
    <div className="card" data-card={`handup:${lead}`}>
      <span className="t">{tierLabel('person', s.what)}</span>
      <div className="chips">
        <button type="button" className="chip" aria-pressed disabled>
          {s.choice}
        </button>
      </div>
      <SentState snap={snap} s={s} acts={acts} live />
      <ActError acts={acts} />
    </div>
  )
}

export function HandUpCard({ snap, t }: { snap: Snapshot; t: Task }) {
  useSent()
  const a = handUpOf(snap, t)
  // keyed by the hand-up's own id, so a reworded card keeps a press on its way
  const acts = useCardActs(`handup:${a?.handUp.lead ?? t.id}`, a?.handUp.lead ?? '')
  if (!a) return null
  const u = a.handUp
  const chat = snap.places.find((p) => p.id === a.place)?.chat
  const others = (a.tasks ?? []).filter((id) => id !== t.id).map((id) => snap.tasks.find((x) => x.id === id)?.name).filter(Boolean)
  const got = answerOf(snap, u.lead)
  const mine = sentOf(snap, u.lead)
  // the pick shown: the service's answer, else this page's on its way
  const shown = got?.choice ?? mine?.choice
  const held = a.tasks?.length ? a.tasks : [t.id]
  const pick = (c: string) => () => send({ lead: u.lead, what: u.what, asked: u.at, choice: c, task: t.id, tasks: held, ...(chat && !u.acts?.[c] ? { chat } : {}) })
  // #883 (VISION promise 6): a landing decision, handed up and then its Shepherdr stopped: answered straight on its wait
  // (answer --land), as its typed ask's card does, never as words to the stopped Shepherdr's chat. Its follow-up: once
  // its pick is saved and this question still up (taking it back failed), that pick and its Retry, whoever runs
  const saved = !got && !mine ? snap.tasks.find((x) => x.landed?.wait === u.lead) : undefined
  const asked = !got && !mine && assistantDown(snap, a.place) ? snap.tasks.find((x) => x.typedAsk?.landing && x.typedAsk.id === u.lead && x.typedAsk.choices?.length) : undefined
  const head = <><span className="t">{tierLabel('person', u.what)}</span>{u.why && <span>{u.why}</span>}{others.length > 0 && <span className="s">{`Also holds ${others.join(', ')}`}</span>}</>
  const land = saved ?? asked
  if (land) return <div className="card" data-card={`handup:${u.lead}`} data-ask="">{head}<LandingAnswer snap={snap} task={land.id} wait={u.lead} choices={asked?.typedAsk?.choices ?? []} saved={saved?.landed?.how} /></div>
  // as a question's card (web/plugins/chat/cards.tsx): its answers as chips, then a way to say more in chat
  return (
    <div className="card" data-card={`handup:${u.lead}`} data-ask="">
      {head}
      <div className="chips">
        {u.choices?.map((c, i) => (
          // once picked, the pick stays marked and the others wait: the first pick is every task's answer
          <ActBtn key={c} acts={acts} id={`c${i}`} chip busy="Sending…" hold={false} run={pick(c)} aria-pressed={shown ? shown === c : undefined} disabled={!!shown}>
            {c}
          </ActBtn>
        ))}
        {chat && !shown && (
          <button
            type="button"
            className="chip"
            onClick={() => {
              // Shepherdr's chat in this task's space, a reply about this task ready to write
              go(a.place)
              replyToTask(t)
            }}
          >
            {u.choices?.length ? 'Answer in chat' : 'Answer'}
          </button>
        )}
      </div>
      {/* the live region is there before the pick, so its "Sending…" and what follows are read out */}
      <span className="vh" role="status">{[got && answerLine(got), mine && sentLine(snap, mine)].filter(Boolean).join(' ')}</span>
      {got && <AnswerState got={got} acts={acts} task={t.id} />}
      {mine && !mine.ok && <SentState snap={snap} s={mine} acts={acts} />}
      <ActError acts={acts} />
    </div>
  )
}

/** what became of the answer, under the chips; Retry (the same answer, never sent twice) and Don't send while it isn't
 *  confirmed */
function AnswerState({ got, acts, task, live }: { got: HandUpAnswer; acts: CardActs; task: string; live?: true }) {
  const again = retryable(got)
  return (
    <>
      <span className={got.state === 'failed' ? 's c-red' : 's'} role={live && 'status'} aria-hidden={!live || undefined}>{answerLine(got)}</span>
      {again && (
        <div className="acts">
          <ActBtn acts={acts} id="drop" busy="Removing…" run={() => attempt({ type: 'handup-drop', lead: got.lead })}>
            Don’t send
          </ActBtn>
          <ActBtn acts={acts} id="retry" kind="pri" busy="Sending…" hold={false} run={retry(got.lead, got.choice, task)}>
            Retry
          </ActBtn>
        </div>
      )}
    </>
  )
}

/** a hand-up's answer whose hand-up is gone before it was confirmed: the question as it was, the pick, and its Retry */
export function PendingAnswerCard({ snap, got, t }: { snap: Snapshot; got: HandUpAnswer; t: Task }) {
  useSent()
  const acts = useCardActs(`handup:${got.lead}`, got.lead)
  // this page's own pick that lost to this answer: said here too
  const mine = sentOf(snap, got.lead)
  return (
    <div className="card" data-card={`handup:${got.lead}`}>
      <span className="t">{got.what}</span>
      <div className="chips">
        <button type="button" className="chip" aria-pressed disabled>
          {got.choice}
        </button>
      </div>
      <AnswerState got={got} acts={acts} task={t.id} live />
      {mine && !mine.ok && <SentState snap={snap} s={mine} acts={acts} live />}
      <ActError acts={acts} />
    </div>
  )
}

/** the task thread's card list entries (web/plugins/tasks/client.tsx taskCards): where the hand-up came up, an answer
 *  to one that is gone before it was confirmed, and this page's picks the service hasn't taken while their hand-up is
 *  gone from this task (or that lost, once the winner's card closed) */
export const handUpCards = (snap: Snapshot, t: Task) => {
  const a = handUpOf(snap, t)
  const p = pendingOf(snap, t, a?.handUp.lead ?? null)
  const shown = new Set([a?.handUp.lead, p?.lead])
  const own = [...sent.values()].filter((s) => s.tasks.includes(t.id) && !shown.has(s.lead) && !s.ok && sentOf(snap, s.lead))
  return [
    ...own.map((s) => ({ key: `handup-sent:${s.lead}`, at: s.at, after: () => true, node: <SentCard snap={snap} lead={s.lead} t={t} /> })),
    ...(p ? [{ key: `handup:${p.lead}`, at: p.at, after: () => true, node: <PendingAnswerCard snap={snap} got={p} t={t} /> }] : []),
    ...(a ? [{ key: `handup:${a.handUp.lead}`, at: a.handUp.at, after: () => true, node: <HandUpCard snap={snap} t={t} /> }] : []),
  ]
}
