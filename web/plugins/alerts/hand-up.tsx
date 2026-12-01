// A hand-up's card (fork Needs you 6b; the design: fork/specs/needs-you.md): Shepherdr handed a task's wait up to the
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
import { attempt, go } from '@client/kernel.ts'
import { replyToTask } from '@plugins/chat/slide.tsx'
import { ActBtn, ActError, useCardActs, type CardActs } from '@client/ui.tsx'
import { attentionOf, leadOf, type Action } from '@shared/attention.ts'
import { tierLabel } from '@shared/needs-words.ts'
import { answerLine, answerOf, retryable, type HandUpAnswer } from '@shared/hand-up-answer.ts'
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

/** the pick: the service claims it once for every task the question holds (a lost one comes back as its words) */
const pick = (lead: string, choice: string, task: string) => () => attempt({ type: 'handup-answer', lead, choice, task })

export function HandUpCard({ snap, t }: { snap: Snapshot; t: Task }) {
  const a = handUpOf(snap, t)
  // keyed by the hand-up's own id, so a reworded card keeps a press on its way
  const acts = useCardActs(`handup:${a?.handUp.lead ?? t.id}`, a?.handUp.lead ?? '')
  if (!a) return null
  const u = a.handUp
  const chat = snap.places.find((p) => p.id === a.place)?.chat
  const others = (a.tasks ?? []).filter((id) => id !== t.id).map((id) => snap.tasks.find((x) => x.id === id)?.name).filter(Boolean)
  const got = answerOf(snap, u.lead)
  // as a question's card (web/plugins/chat/cards.tsx): its answers as chips, then a way to say more in chat
  return (
    <div className="card" data-card={`handup:${u.lead}`} data-ask="">
      <span className="t">{tierLabel('person', u.what)}</span>
      {u.why && <span>{u.why}</span>}
      {others.length > 0 && <span className="s">{`Also holds ${others.join(', ')}`}</span>}
      <div className="chips">
        {u.choices?.map((c, i) => (
          // once picked, the pick stays marked and the others wait: the first pick is every task's answer
          <ActBtn key={c} acts={acts} id={`c${i}`} chip busy="Sending…" run={pick(u.lead, c, t.id)} aria-pressed={got ? got.choice === c : undefined} disabled={!!got}>
            {c}
          </ActBtn>
        ))}
        {chat && !got && (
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
      <span className="vh" role="status">{got ? answerLine(got) : ''}</span>
      {got && <AnswerState got={got} acts={acts} task={t.id} />}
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
          <ActBtn acts={acts} id="retry" kind="pri" busy="Sending…" run={pick(got.lead, got.choice, task)}>
            Retry
          </ActBtn>
        </div>
      )}
    </>
  )
}

/** a hand-up's answer whose hand-up is gone before it was confirmed: the question as it was, the pick, and its Retry */
export function PendingAnswerCard({ got, t }: { got: HandUpAnswer; t: Task }) {
  const acts = useCardActs(`handup:${got.lead}`, got.lead)
  return (
    <div className="card" data-card={`handup:${got.lead}`}>
      <span className="t">{got.what}</span>
      <div className="chips">
        <button type="button" className="chip" aria-pressed disabled>
          {got.choice}
        </button>
      </div>
      <AnswerState got={got} acts={acts} task={t.id} live />
      <ActError acts={acts} />
    </div>
  )
}

/** the task thread's card list entries (web/plugins/tasks/client.tsx taskCards): where the hand-up came up, and an
 *  answer to one that is gone before it was confirmed */
export const handUpCards = (snap: Snapshot, t: Task) => {
  const a = handUpOf(snap, t)
  const p = pendingOf(snap, t, a?.handUp.lead ?? null)
  return [
    ...(p ? [{ key: `handup:${p.lead}`, at: p.at, after: () => true, node: <PendingAnswerCard got={p} t={t} /> }] : []),
    ...(a ? [{ key: `handup:${a.handUp.lead}`, at: a.handUp.at, after: () => true, node: <HandUpCard snap={snap} t={t} /> }] : []),
  ]
}
