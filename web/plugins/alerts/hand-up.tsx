// A hand-up's card (fork Needs you 6b; the design: fork/specs/needs-you.md): Shepherdr handed a task's wait up to the
// person (herdr-task alert --task, optional --choice). In the task, where it came up: "Needs you · <the ask>", a line
// more, the other tasks the same question holds, and its choices as buttons. A choice goes to Shepherdr's chat as the
// person's own message about this task (as a row's Reply in chat), then the hand-up is taken back on each task it holds
// (the wait is Shepherdr's again, quiet). dmalis/shepherdr#657: the answer goes by the question's one send id
// (answer-once.ts), at most once, and the hand-up is taken back only once it went in: an answer that waits its turn
// says so, and the card that sees it go in takes it back (Shepherdr too, once the answer reaches it:
// templates/assistant.md); a failed or unknown one says why, with Retry. With no choices, Answer in chat opens Shepherdr's chat about the task. The
// pattern of Slack's and Linear's actionable notifications: the question, then one button per answer.
import { useEffect } from 'react'
import { attempt, go } from '@client/kernel.ts'
import { answerKey, pickedOf, sendAnswer, useAnswer, type AnswerState } from './answer-once.ts'
import { replyToTask } from '@plugins/chat/slide.tsx'
import { ActBtn, ActError, useCardActs } from '@client/ui.tsx'
import { attentionOf, leadOf, type Action } from '@shared/attention.ts'
import { tierLabel } from '@shared/needs-words.ts'
import type { Snapshot, Task } from '@shared/types.ts'

/** the task's open hand-up action, if it has one */
export function handUpOf(snap: Snapshot, t: Pick<Task, 'id'>): (Action & { handUp: NonNullable<Action['handUp']> }) | null {
  const a = leadOf(attentionOf(snap), t.id)
  return a?.up === 'asked' && a.handUp ? (a as Action & { handUp: NonNullable<Action['handUp']> }) : null
}

/** what a choice says to Shepherdr: the question and the answer, so its chat reads on its own */
export const answerText = (what: string, choice: string) => `“${what}”: ${choice}`

/** a hand-up taken back on every task it holds, and only while it is this question (lead): a newer one stays up */
async function settle(tasks: string[], lead: string): Promise<string | null> {
  for (const id of tasks) {
    const no = await attempt({ type: 'task-handup-settled', chat: `${id}/worker`, wait: lead })
    if (no) return no
  }
  return null
}
/** questions this page took back on seeing their answer went in (once each; a failure is the picked chip's to retry) */
const settling = new Set<string>()

export function HandUpCard({ snap, t }: { snap: Snapshot; t: Task }) {
  const a = handUpOf(snap, t)
  const acts = useCardActs(`handup:${a?.handUp.lead ?? t.id}`, `${a?.id ?? ''}|${a?.handUp.at ?? ''}`)
  // dmalis/shepherdr#657: the question's one send id, and what the service says became of its answer
  const key = a ? answerKey(a.handUp.lead, a.handUp.at) : null
  const sent = useAnswer(key)
  const held = a ? (a.tasks?.length ? a.tasks : [t.id]) : []
  // it went in (seen here, from another tab, or once Shepherdr's turn came): taken back, so the card goes
  useEffect(() => {
    if (!a || !key || sent.state !== 'went' || settling.has(key)) return
    settling.add(key)
    void settle(held, a.handUp.lead)
  }, [key, sent.state])
  if (!a) return null
  const u = a.handUp
  const chat = snap.places.find((p) => p.id === a.place)?.chat
  const others = (a.tasks ?? []).filter((id) => id !== t.id).map((id) => snap.tasks.find((x) => x.id === id)?.name).filter(Boolean)
  const texts = (u.choices ?? []).map((c) => answerText(u.what, c))
  const picked = pickedOf(sent, texts)
  const going = sent.state === 'sending' || sent.state === 'waiting' || sent.state === 'went'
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
    if (!chat || !key) return 'Shepherdr’s chat for this space isn’t here any more. Reply in the task instead.'
    // dmalis/shepherdr#657: it went in already (this tab's earlier tap, whose take-back failed): only taken back again
    if (sent.state === 'went' && picked === i) return settle(held, u.lead)
    // one id for the question, whichever answer: the service sends it once, and refuses a second answer under it
    const s = await sendAnswer(key, { chat, text: answerText(u.what, choice), replyTask: t.id })
    // in: taken back on every task it holds. Waiting its turn: the card says so until Shepherdr has it. Failed or
    // unknown: the card says why, with Retry (the same id)
    return s.state === 'went' ? settle(held, u.lead) : null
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
            disabled={going && !(sent.state === 'went' && picked === i)}
          >
            {c}
          </ActBtn>
        ))}
        {(sent.state === 'failed' || sent.state === 'lost') && picked >= 0 && (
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
      {picked >= 0 && <AnswerLine s={sent} choice={u.choices![picked]} />}
      <ActError acts={acts} />
    </div>
  )
}

/** what became of the answer, in a line under the chips: on its way, waiting for Shepherdr, in, or why not */
function AnswerLine({ s, choice }: { s: AnswerState; choice: string }) {
  if (s.state === 'failed' || s.state === 'lost') return <span className="s c-red acterr" role="alert">{`“${choice}” wasn’t sent: ${s.error ?? ''}`.trim()}</span>
  const words = s.state === 'waiting' ? `“${choice}” waits until Shepherdr can take it.` : s.state === 'went' ? `“${choice}” reached Shepherdr.` : s.state === 'sending' ? `Sending “${choice}”…` : null
  return words ? <span className="s" role="status">{words}</span> : null
}

/** the task thread's card list entry (web/plugins/tasks/client.tsx taskCards): where the hand-up came up */
export const handUpCards = (snap: Snapshot, t: Task) => {
  const a = handUpOf(snap, t)
  return a ? [{ key: `handup:${a.handUp.lead}`, at: a.handUp.at, after: () => true, node: <HandUpCard snap={snap} t={t} /> }] : []
}
