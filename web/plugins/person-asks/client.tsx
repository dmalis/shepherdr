// Asking the person never stops the Assistant answering its tasks (plugin person-asks, dmalis/shepherdr#756): a space's
// Assistant asks with `shepherdr-task alert "<q>" --ask`, which returns at once, so it keeps answering its tasks
// meanwhile. Its question is a card in its own chat, under Needs you (web/shared/person-asks.ts): the question, why, its
// choices as chips (its recommendation first, marked), Other… for your own words, and for a Ready task's Accept that
// task's own button. The answer goes back to that Assistant as one news line (the service's person-ask action runs
// shepherdr-task ask-answer, never from an agent's terminal, so an Accept is the person's own). One card per question
// until it is answered or withdrawn: a re-ask keeps the same card. As GitHub's and Linear's inbox items: what it is,
// why, and the actions right on it. Switched off in Settings › Plugins, the service sends none and nothing here shows.
import { useState } from 'react'
import { attempt, definePlugin, openTask } from '@client/kernel.ts'
import { ActBtn, ActError, Btn, useCardActs } from '@client/ui.tsx'
import { press, waiting } from '@client/pending.ts'
import { tierLabel } from '@shared/needs-words.ts'
import { acceptable, askKey, askRev, asksSent, asksShown } from '@shared/person-asks.ts'
import { readyWords } from '@shared/ready-words.ts'
import type { PersonAsk, Snapshot, Task } from '@shared/types.ts'
import { acceptPair, visionPairWords } from '@shared/vision-changes.ts'
import './person-asks.css'

/** the action a card's answer sends: a choice or your own words, or its Accept (its task, and a vision hold's pair as
 *  the card shows it, as the task's own Accept sends), bound to the card's revision: a question asked again since, or
 *  an Accept now for another task, is refused, to be read again */
export const answerOf = (a: Pick<PersonAsk, 'id' | 'at' | 'again' | 'accept'>, answer: { text: string } | { accept: true },
  t?: Pick<Task, 'visionHeld'>) =>
  ({ type: 'person-ask' as const, ask: a.id, rev: askRev(a), ...answer,
    ...('accept' in answer && a.accept ? { task: a.accept.task, ...(t ? acceptPair(t) : {}) } : {}) })

export function PersonAskCard({ a, snap }: { a: PersonAsk; snap: Snapshot }) {
  const t = a.accept ? snap.tasks.find((x) => x.id === a.accept!.task) : undefined
  // a re-ask with new words, or a new vision pair to accept, is a new state of the same card: a press on the old settles
  const acts = useCardActs(askKey(a), `${askRev(a)}|${t?.visionHeld?.head ?? ''}${t?.visionHeld?.base ?? ''}`)
  const busy = waiting(acts.now)
  const [other, setOther] = useState<string | null>(null)
  const id = `pa-${a.id.replace(/[^\w-]/g, '-')}`
  const say = (text: string) => () => attempt(answerOf(a, { text }))
  const canAccept = acceptable(a, snap.tasks)
  const choices = a.choices ?? []
  return (
    <section className="card pa-card" data-card={askKey(a)} data-ask="" aria-labelledby={`${id}-q`} aria-describedby={a.why ? `${id}-why` : undefined}>
      <span className="t" id={`${id}-q`}>{tierLabel('person', a.q)}</span>
      {a.why && <span id={`${id}-why`} className="pa-why">{a.why}</span>}
      {a.accept && (
        <span className="s">
          {canAccept ? `${a.accept.name} is Ready. Accept merges it as yours, as its own card in Tasks does.`
            : `${a.accept.name} isn’t waiting for your Accept any more. You can still answer in words.`}
        </span>
      )}
      {/* a vision hold's Accept merges only the pair shown, as the task's own card says it */}
      {canAccept && t?.visionHeld && <span className="s">{visionPairWords(t.visionHeld)}</span>}
      {other === null && a.accept && !choices.length ? (
        // an Accept with nothing else to pick: one row, as an inbox item's actions (Reply, Open, the main one last)
        <div className="acts">
          <Btn disabled={busy} onClick={() => setOther('')}>Reply</Btn>
          {t && <Btn disabled={busy} aria-label={`Open ${a.accept!.name}`} onClick={() => openTask(t.id)}>Open</Btn>}
          {canAccept && t && (
            <ActBtn acts={acts} id="accept" kind="pri" busy={readyWords(t).busy} run={() => attempt(answerOf(a, { accept: true }, t))}>{readyWords(t).go}</ActBtn>
          )}
        </div>
      ) : other === null ? (
        <>
          {a.accept && (
            <div className="acts">
              {t && <Btn disabled={busy} aria-label={`Open ${a.accept!.name}`} onClick={() => openTask(t.id)}>Open</Btn>}
              {canAccept && t && (
                <ActBtn acts={acts} id="accept" kind="pri" busy={readyWords(t).busy} run={() => attempt(answerOf(a, { accept: true }, t))}>{readyWords(t).go}</ActBtn>
              )}
            </div>
          )}
          <div className="chips">
            {choices.map((c, i) => (
              <ActBtn key={c} acts={acts} id={`c${i}`} chip className={i === 0 && choices.length > 1 ? 'pa-rec' : undefined} busy="Sending…" run={say(c)}
                aria-label={i === 0 && choices.length > 1 ? `${c}, recommended` : undefined}>
                {/* one run of words, so the tag wraps with them instead of squeezing them */}
                <span>{c}{i === 0 && choices.length > 1 && <span className="pa-tag" aria-hidden="true">Recommended</span>}</span>
              </ActBtn>
            ))}
            <button type="button" className="chip" disabled={busy} onClick={() => setOther('')}>{choices.length ? 'Other…' : 'Answer'}</button>
          </div>
        </>
      ) : (
        <div className="oth">
          <input
            className="inp"
            name="answer"
            aria-label="Your answer"
            placeholder="Your answer…"
            autoComplete="off"
            enterKeyHint="send"
            // eslint-disable-next-line jsx-a11y/no-autofocus
            autoFocus
            disabled={busy}
            value={other}
            onChange={(e) => setOther(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') return setOther(null)
              if (e.key !== 'Enter' || e.nativeEvent.isComposing || !other.trim() || busy) return
              e.preventDefault()
              void press(acts.card, acts.at, 'other', say(other.trim()))
            }}
          />
          <div className="acts">
            <Btn disabled={busy} onClick={() => setOther(null)}>Cancel</Btn>
            <ActBtn acts={acts} id="other" kind="pri" disabled={!other.trim()} busy="Sending…" run={say(other.trim())}>Send</ActBtn>
          </div>
        </div>
      )}
      <ActError acts={acts} />
    </section>
  )
}

/** an answer its Assistant hasn't got yet (on its way to a busy one, or kept until one runs): quiet and uncounted,
 *  nothing on it is the person's to do */
export function SentAskCard({ a }: { a: PersonAsk & { sent: NonNullable<PersonAsk['sent']> } }) {
  return (
    <section className="card pa-card pa-sent" data-card={askKey(a)} data-ask-sent="" aria-label={`Answered: ${a.q}`}>
      <span className="t">{a.q}</span>
      <span className="s">Your answer: “{a.sent.text}”. {a.sent.waiting
        ? 'Its Assistant gets it as soon as its turn ends.'
        : a.sent.retrying
          ? 'Not delivered yet: Shepherdr is retrying.'
          : 'Its Assistant isn’t running, so it gets it when it runs again.'}</span>
    </section>
  )
}

/** the cards in a space's own chat (not a task's), oldest first, where Needs you opens them */
export function personAskCards(snap: Snapshot, thread: { place: string; task?: unknown }) {
  if (thread.task) return []
  const open = asksShown(snap).filter((a) => a.place === thread.place)
    .map((a) => ({ key: askKey(a), at: a.at, after: () => true, node: <PersonAskCard a={a} snap={snap} /> }))
  const sent = asksSent(snap).filter((a) => a.place === thread.place)
    .map((a) => ({ key: askKey(a), at: a.sent!.at, after: () => true, node: <SentAskCard a={a as PersonAsk & { sent: NonNullable<PersonAsk['sent']> }} /> }))
  return [...open, ...sent]
}

export default definePlugin({
  name: 'person-asks',
  setup(reg) {
    reg.chatCards.push({ order: 45, cards: personAskCards })
  },
})
