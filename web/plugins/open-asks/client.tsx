// Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756): a space's
// Assistant asks with `shepherdr-task alert "<q>" --ask`, which returns at once, so it keeps answering its tasks
// meanwhile. Its question is a card in its own chat, under Needs you (web/shared/person-asks.ts): the question, why, its
// choices as chips (its recommendation first, marked) and Other… for your own words. The answer goes back to that
// Assistant as one news line (the service's person-ask action runs shepherdr-task ask-answer, never from an agent's
// terminal). Layer 10d part 6 (Feedback ba8f231713): a card whose Assistant offered a Ready task's Accept (alert --ask
// --accept) shows it as one chip; the tap sends only the card and its revision, and shepherdr-task accepts the task's
// record as the card showed it, refused once it moved, so a card read before a change never merges another task or
// commit. One card per question until it is answered or withdrawn: a re-ask keeps the same card. As
// GitHub's and Linear's inbox items: what it is, why, and the actions right on it. Question cards off (Settings ›
// Plugins, `person-asks`) stops only new asks: one already asked stays here, answerable, until it is answered or
// withdrawn, so this page part has no switch of its own (named apart from person-asks, the page never leaves it out).
import { useState } from 'react'
import { attempt, definePlugin } from '@client/kernel.ts'
import { ActBtn, ActError, Btn, useCardActs } from '@client/ui.tsx'
import { press, waiting } from '@client/pending.ts'
import { tierLabel } from '@shared/needs-words.ts'
import { askKey, askRev, asksSent, asksShown } from '@shared/person-asks.ts'
import type { PersonAsk, SettingAsk, Snapshot } from '@shared/types.ts'
import './open-asks.css'

/** the action a card's answer sends: a choice or your own words, bound to the card's revision: a question asked again
 *  since is refused, to be read again */
export const answerOf = (a: Pick<PersonAsk, 'id' | 'at' | 'again'>, answer: { text: string }): { type: 'person-ask'; ask: string; rev: number; text: string } =>
  ({ type: 'person-ask', ask: a.id, rev: askRev(a), text: answer.text })

/** layer 10d part 6: the card's one-tap Accept: the card and its revision, nothing of the task (shepherdr-task binds it) */
export const acceptOf = (a: Pick<PersonAsk, 'id' | 'at' | 'again'>): { type: 'person-ask'; ask: string; rev: number; accept: true } =>
  ({ type: 'person-ask', ask: a.id, rev: askRev(a), accept: true })

/** #928: a setting request's Set or Keep: one action, bound to the card's revision. For Set the service checks the
 *  saved request is still open as it showed and the setting still at its value now, then writes it through Settings'
 *  own write and answers; Keep only answers (service/person-asks.ts setAsk, which words both answers): a withdrawn,
 *  re-asked or overtaken card changes nothing */
export const setIt = (a: PersonAsk & { setting: SettingAsk }, keep = false) => (): Promise<string | null> =>
  attempt({ type: 'setting-ask', ask: a.id, rev: askRev(a), ...(keep ? { keep } : {}) })

export function PersonAskCard({ a }: { a: PersonAsk }) {
  // a re-ask with new words is a new state of the same card: a press on the old one settles
  const acts = useCardActs(askKey(a), String(askRev(a)))
  const busy = waiting(acts.now)
  const [other, setOther] = useState<string | null>(null)
  const id = `pa-${a.id.replace(/[^\w-]/g, '-')}`
  const say = (text: string) => () => attempt(answerOf(a, { text }))
  const choices = a.choices ?? []
  const s = a.setting
  return (
    <section className="card pa-card" data-card={askKey(a)} data-ask="" aria-labelledby={`${id}-q`} aria-describedby={a.why ? `${id}-why` : undefined}>
      <span className="t" id={`${id}-q`}>{tierLabel('person', a.q)}</span>
      {a.why && <span id={`${id}-why`} className="pa-why">{a.why}</span>}
      {/* #928: the setting a request names, its value now and the one its Assistant recommends, in its row's words */}
      {s && (
        <div className="pa-set">
          <span className="pa-set-name">{s.label} <span className="pa-set-where">in {s.project}</span></span>
          <dl>
            <div><dt>Now</dt><dd>{s.wasWords}</dd></div>
            <div className="pa-set-rec"><dt>Recommended</dt><dd>{s.valueWords}</dd></div>
          </dl>
        </div>
      )}
      {other === null ? (
        <>
          <div className="chips">
            {s && (
              <>
                <ActBtn acts={acts} id="set" chip className="pa-rec" busy="Setting…" run={setIt({ ...a, setting: s })}>{`Set to ${s.valueWords}`}</ActBtn>
                <ActBtn acts={acts} id="keep" chip busy="Sending…" run={setIt({ ...a, setting: s }, true)}>{`Keep ${s.wasWords}`}</ActBtn>
              </>
            )}
            {a.accepts && (
              <ActBtn acts={acts} id="accept" chip className={choices.length ? undefined : 'pa-rec'} busy="Accepting…" run={() => attempt(acceptOf(a))}>
                {`Accept “${a.accepts.title}”`}
              </ActBtn>
            )}
            {choices.map((c, i) => (
              <ActBtn key={c} acts={acts} id={`c${i}`} chip className={i === 0 && choices.length > 1 ? 'pa-rec' : undefined} busy="Sending…" run={say(c)}
                aria-label={i === 0 && choices.length > 1 ? `${c}, recommended` : undefined}>
                {/* one run of words, so the tag wraps with them instead of squeezing them */}
                <span>{c}{i === 0 && choices.length > 1 && <span className="pa-tag" aria-hidden="true">Recommended</span>}</span>
              </ActBtn>
            ))}
            <button type="button" className="chip" disabled={busy} onClick={() => setOther('')}>{choices.length || s || a.accepts ? 'Other…' : 'Answer'}</button>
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
    .map((a) => ({ key: askKey(a), at: a.at, after: () => true, node: <PersonAskCard a={a} /> }))
  const sent = asksSent(snap).filter((a) => a.place === thread.place)
    .map((a) => ({ key: askKey(a), at: a.sent!.at, after: () => true, node: <SentAskCard a={a as PersonAsk & { sent: NonNullable<PersonAsk['sent']> }} /> }))
  return [...open, ...sent]
}

export default definePlugin({
  name: 'open-asks',
  setup(reg) {
    reg.chatCards.push({ order: 45, cards: personAskCards })
  },
})
