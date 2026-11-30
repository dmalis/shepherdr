// A hand-up's card (fork Needs you 6b; the design: fork/specs/needs-you.md): Shepherdr handed a task's wait up to the
// person (herdr-task alert --task, optional --choice). In the task, where it came up: "Needs you · <the ask>", a line
// more, the other tasks the same question holds, and its choices as buttons. A choice goes to Shepherdr's chat as the
// person's own message about this task (as a row's Reply in chat). dmalis/shepherdr#657: the answer goes by the
// question's one send id (answer-once.ts), at most once, and the card says what became of it: on its way, waiting its
// turn, reached Shepherdr, or not sent and why, with Retry. The card stays until the task has it: Shepherdr takes the
// hand-up back and answers the wait (templates/assistant.md), so a Shepherdr that stops in between leaves the question
// up, never answered unseen. With no choices, Answer in chat opens Shepherdr's chat about the task. The pattern of
// Slack's and Linear's actionable notifications: the question, then one button per answer.
import { attempt, go } from '@client/kernel.ts'
import { answerTasks, pickedOf, questionKey, sendAnswer, useAnswer, type AnswerState } from './answer-once.ts'
import { replyToTask } from '@plugins/chat/slide.tsx'
import { ActBtn, ActError, useCardActs } from '@client/ui.tsx'
import { attentionOf, leadOf, noShepherdr, type Action } from '@shared/attention.ts'
import { tierLabel } from '@shared/needs-words.ts'
import type { HandUp, Snapshot, Task } from '@shared/types.ts'

/** the task's open hand-up action, if it has one */
export function handUpOf(snap: Snapshot, t: Pick<Task, 'id'>): (Action & { handUp: NonNullable<Action['handUp']> }) | null {
  const a = leadOf(attentionOf(snap), t.id)
  return a?.up === 'asked' && a.handUp ? (a as Action & { handUp: NonNullable<Action['handUp']> }) : null
}

/** what a choice says to Shepherdr: the question and the answer, so its chat reads on its own */
export const answerText = (what: string, choice: string) => `“${what}”: ${choice}`

export function HandUpCard({ snap, t }: { snap: Snapshot; t: Task }) {
  const a = handUpOf(snap, t)
  const acts = useCardActs(`handup:${a?.handUp.lead ?? t.id}`, `${a?.id ?? ''}|${a?.handUp.at ?? ''}`)
  // dmalis/shepherdr#657: the question's one send id (the same for every task it holds), and what the service says
  // became of its answer
  const key = a ? questionKey(a.handUp) : null
  const sent = useAnswer(key)
  if (!a) return null
  const u = a.handUp
  const chat = snap.places.find((p) => p.id === a.place)?.chat
  const others = (a.tasks ?? []).filter((id) => id !== t.id).map((id) => snap.tasks.find((x) => x.id === id)?.name).filter(Boolean)
  const texts = (u.choices ?? []).map((c) => answerText(u.what, c))
  const picked = pickedOf(sent, texts)
  const going = sent.state === 'sending' || sent.state === 'waiting' || sent.state === 'went'
  // no Shepherdr runs here, and every task it holds is this machine's: the answer goes straight to them (else to
  // Shepherdr's chat, which starts it with the answer)
  const down = noShepherdr(snap, a.place) && (a.tasks ?? [t.id]).every(local)
  const answer = (i: number, choice: string) => async () => {
    // dmalis/shepherdr#617: a choice Herdr does itself (one more review round, Final check off), as the person's
    // answer to this wait, then the hand-up taken back (as a chat choice's below), so the card goes. A second tap
    // after a lost reply is refused (one answer per wait) and only takes it back
    const does = u.acts?.[choice]
    if (does) {
      const no = await attempt({ type: 'task-decide', chat: `${t.id}/worker`, wait: u.lead, act: does })
      if (no && !/answered already/i.test(no)) return no
      return attempt({ type: 'task-handup-settled', chat: `${t.id}/worker`, wait: u.lead })
    }
    // dmalis/shepherdr#657, vision promise 6: no Shepherdr runs in this space: straight to each task it holds
    if (down) return answerTasks(waitsOf(snap, a.tasks ?? [t.id]), u.lead, choice)
    if (!chat || !key) return 'Shepherdr’s chat for this space isn’t here any more. Reply in the task instead.'
    // one id for the question, whichever answer: the service sends it once, and refuses a second answer under it. The
    // card says what became of it (failed or unknown: why, with Retry, the same id)
    await sendAnswer(key, { chat, text: answerText(u.what, choice), replyTask: t.id })
    return null
  }
  // as a question's card (web/plugins/chat/cards.tsx): its answers as chips, then a way to say more in chat
  return (
    <div className="card" data-card={`handup:${u.lead}`} data-ask="">
      <span className="t">{tierLabel('person', u.what)}</span>
      {u.why && <span>{u.why}</span>}
      {others.length > 0 && <span className="s">{`Also holds ${others.join(', ')}`}</span>}
      <div className="chips">
        {u.choices?.map((c, i) => (
          <ActBtn
            key={c}
            acts={acts}
            id={`c${i}`}
            chip
            busy="Sending…"
            hold={false}
            run={answer(i, c)}
            // the answer on its way or in: marked; the others wait (a second answer would be refused)
            className={picked === i && going ? 'going' : undefined}
            aria-pressed={picked === i && going ? true : undefined}
            disabled={going}
          >
            {c}
          </ActBtn>
        ))}
        {/* (unsure: Shepherdr was typing it when it restarted; Retry would send nothing, so none shows) */}
        {(sent.state === 'failed' || sent.state === 'lost') && !sent.unsure && picked >= 0 && (
          <ActBtn acts={acts} id="retry" chip busy="Sending…" hold={false} run={answer(picked, u.choices![picked])}>
            Retry
          </ActBtn>
        )}
        {chat && (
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
      {picked >= 0 ? <AnswerLine s={sent} choice={u.choices![picked]} /> : down && u.choices?.length ? <span className="s">Shepherdr isn’t running: your answer goes straight to the task.</span> : null}
      <ActError acts={acts} />
    </div>
  )
}

/** a task of the machine that serves the page (another's id names it: service/compat.ts taskId): herdr-task answers
 *  only those straight (another machine's only on a card's own decision, #617) */
const local = (id: string) => !id.includes(':')

/** the open waits of these tasks, to answer straight (each task's own wait id) */
const waitsOf = (snap: Snapshot, ids: string[]) =>
  ids.flatMap((id) => { const w = snap.tasks.find((x) => x.id === id)?.wait; return w ? [{ task: id, wait: w.id }] : [] })

/** dmalis/shepherdr#657: a question Shepherdr took back whose task's wait has no answer recorded yet (its template
 *  settles the card first, then answers the wait): its card stays, saying the answer reached Shepherdr, until the task
 *  has it. A Shepherdr that stopped in between: the answer goes straight to the task from here (vision promise 6) */
export const passingOf = (t: Task): HandUp | null => {
  const w = t.wait
  return w?.up?.settled && !w.answered && w.up.choices?.length ? w.up : null
}
function PassingCard({ snap, t, u }: { snap: Snapshot; t: Task; u: HandUp }) {
  const acts = useCardActs(`passing:${u.lead}`, t.wait?.id ?? '')
  const sent = useAnswer(questionKey(u))
  // only the answer this device knows went by the question's id: one Shepherdr settled on its own needs no card
  const picked = pickedOf(sent, (u.choices ?? []).map((c) => answerText(u.what, c)))
  if (picked < 0 || (sent.state !== 'went' && sent.state !== 'waiting' && sent.state !== 'sending')) return null
  const choice = u.choices![picked]
  const down = noShepherdr(snap, t.place)
  return (
    <div className="card" data-card={`handup:${u.lead}`}>
      <span className="t">{tierLabel(down ? 'person' : 'shepherdr', u.what)}</span>
      <div className="chips">
        {u.choices!.map((c, i) => (
          <button key={c} type="button" className={i === picked ? 'chip going' : 'chip'} aria-pressed={i === picked ? true : undefined} disabled>
            {c}
          </button>
        ))}
        {down && t.wait && local(t.id) && (
          <ActBtn acts={acts} id="direct" chip busy="Sending…" hold={false} run={() => answerTasks([{ task: t.id, wait: t.wait!.id }], u.lead, choice, false)}>
            Send it to the task
          </ActBtn>
        )}
      </div>
      {down ? <span className="s" role="status">{`Shepherdr stopped before it passed “${choice}” on to the task.${local(t.id) ? '' : ' Reply in the task to give it your answer.'}`}</span> : <AnswerLine s={sent} choice={choice} />}
      <ActError acts={acts} />
    </div>
  )
}

/** what became of the answer, in a line under the chips: on its way, waiting for Shepherdr, in, or why not */
function AnswerLine({ s, choice }: { s: AnswerState; choice: string }) {
  // (lost: it may have reached Shepherdr, so never "wasn't sent")
  if (s.state === 'lost') return <span className="s c-red acterr" role="alert">{`Not confirmed that “${choice}” reached Shepherdr. ${s.error ?? ''}`.trim()}</span>
  if (s.state === 'failed') return <span className="s c-red acterr" role="alert">{`“${choice}” wasn’t sent: ${s.error ?? ''}`.trim()}</span>
  const words = s.state === 'waiting' ? `“${choice}” waits until Shepherdr can take it.` : s.state === 'went' ? `“${choice}” reached Shepherdr, which passes it to the task.` : s.state === 'sending' ? `Sending “${choice}”…` : null
  return words ? <span className="s" role="status">{words}</span> : null
}

/** the task thread's card list entry (web/plugins/tasks/client.tsx taskCards): where the hand-up came up */
export const handUpCards = (snap: Snapshot, t: Task) => {
  const a = handUpOf(snap, t)
  if (a) return [{ key: `handup:${a.handUp.lead}`, at: a.handUp.at, after: () => true, node: <HandUpCard snap={snap} t={t} /> }]
  const u = passingOf(t)
  return u ? [{ key: `handup:${u.lead}`, at: u.at, after: () => true, node: <PassingCard snap={snap} t={t} u={u} /> }] : []
}
