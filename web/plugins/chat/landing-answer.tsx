// dmalis/shepherdr#799: a landing decision the person answers (service/landing-ask.ts), with the same choices its
// Assistant had. Its wait takes only `shepherdr-task answer --land <how>`, which a message in the task's own chat never
// gives. Two ways, by whether its space's Shepherdr runs:
// - running: a tap opens that chat with the answer drafted ("<task> landing: <choice>"), for the person to add words
//   to (a follow-up's, a fix's) and send, as Slack's and Linear's quick replies fill the box without sending;
// - not running (#883, VISION promise 6: the answer goes straight to the agent that asked): the card answers the
//   task's wait itself (the service's task-land, `answer --land`), never a draft to the stopped Shepherdr. Merge goes
//   at once; a choice that takes words (the finding, the fix, why) opens a question card's "Other…" box first
//   (cards.tsx OtherBox: Enter sends, Escape cancels).
// #883's follow-up: once a pick is saved (Task.landed) while its hand-up is still up somewhere (taking it back failed),
// its card shows that pick and a Retry that sends it again with no words: the saved choice is a success there and only
// the take-back is done again, as a message that didn't go keeps its Retry in Slack or iMessage. Never the open
// choices again, nor words to Shepherdr's chat: the answer is given.
import { useState } from 'react'
import { attempt, go } from '@client/kernel.ts'
import { focusBox } from '@client/commands.ts'
import { press, waiting } from '@client/pending.ts'
import { ActBtn, useCardActs } from '@client/ui.tsx'
import { DecisionCard } from '@client/decision-card.tsx'
import { OtherBox } from './cards.tsx'
import { assistantDown } from '@shared/open-questions.ts'
import type { Snapshot, Task } from '@shared/types.ts'

/** the words a choice drafts in Shepherdr's box */
export const landingWords = (t: Pick<Task, 'id' | 'name'>, choice: string) => `${t.id} ${t.name}, landing: ${choice}. `

/** a landing choice's answer (shepherdr-task's landing.ANSWERS, the choices its request offers), what its words are,
 *  and what it changes (docs/settings.md, Merge: what each answer does); unknown words: none (drafted as before) */
export const LANDING_HOW: Record<string, { how: string; words?: string; changes: string }> = {
  'Merge': { how: 'merge', changes: 'It merges once its checks are green.' },
  'Merge and file a follow-up': { how: 'follow-up', words: 'The finding to file', changes: 'It merges the same way, and what you write goes to the Feedback page as a follow-up, filed once you say yes there.' },
  'One targeted fix': { how: 'fix', words: 'The one fix', changes: 'Its agent makes the one fix you name, then it is asked again.' },
  'Put it on hold': { how: 'hold', words: 'Why it waits for you', changes: 'It stays on hold for you, with why.' },
}

/** the task's space, whose Shepherdr chat answers its landing, or undefined (the task's own chat answers then) */
export function landingPlace(snap: Snapshot, task: string | undefined) {
  const t = task ? snap.tasks.find((x) => x.id === task) : undefined
  const p = t ? snap.places.find((x) => x.id === t.place) : undefined
  return t && p?.chat ? { t, p } : undefined
}

/** the decision card a landing's choices sit on: its id, and what its frame says (a hand-up's question and who; flat
 *  under its row on the pinned bar) */
export interface LandingFrame {
  id: string
  title?: string
  who?: string
  since?: number
  /** a line more over the card's own why (a hand-up's) */
  more?: string
  flat?: { labelledBy: string }
}

/** the landing's choices as the decision card's rows: answered straight on the task's wait while its Shepherdr isn't
 *  running, else each opens its space's Shepherdr chat with that answer drafted. saved: the pick saved already, shown
 *  with its Retry */
export function LandingAnswer({ snap, task, wait, choices, saved, card = { id: `landing:${wait}` } }: { snap: Snapshot; task: string | undefined; wait: string; choices: string[]; saved?: NonNullable<Task['landed']>['how']; card?: LandingFrame }) {
  const at = landingPlace(snap, task)
  if (!at || (!choices.length && !saved)) return null
  if (saved) return <LandSaved t={at.t} wait={wait} how={saved} card={card} />
  if (assistantDown(snap, at.p.id)) return <LandDirect t={at.t} wait={wait} choices={choices} card={card} />
  const { t, p } = at, chat = p.chat
  return (
    <DecisionCard id={card.id} kind="landing" title={card.title} who={card.who} since={card.since} flat={card.flat} data={{ 'data-ask': '' }}
      why={why(card, `Pick one and send it to Shepherdr in ${p.name}, which lands it.`)}
      options={choices.map((c, i) => ({
        id: `c${i}`, label: c, ...(LANDING_HOW[c] ? { changes: LANDING_HOW[c].changes } : {}),
        pick: () => {
          go(p.id)
          requestAnimationFrame(() => requestAnimationFrame(() => focusBox(chat, landingWords(t, c))))
        },
      }))}
    />
  )
}

/** the card's why: the frame's line more, then its own */
const why = (card: LandingFrame, own: string) => (card.more ? `${card.more}\n${own}` : own)

/** the person's own landing answer, straight to the task's wait (the service's task-land, which then takes its hand-up
 *  back on every task that question's records hold); again: Retry of the pick saved already, its words saved with it */
export const landRun = (t: Pick<Task, 'id'>, wait: string, how: string, words?: string, again?: true) => () =>
  attempt({ type: 'task-land', chat: `${t.id}/worker`, wait, how, ...(words ? { words } : {}), ...(again ? { again } : {}) })

/** a pick saved while its question is still up: that pick, marked, and Retry (the same card's acts, so the error
 *  that brought it here stays said) */
function LandSaved({ t, wait, how, card }: { t: Task; wait: string; how: NonNullable<Task['landed']>['how']; card: LandingFrame }) {
  const acts = useCardActs(`landing:${wait}`, wait), c = Object.keys(LANDING_HOW).find((x) => LANDING_HOW[x].how === how) ?? how
  return (
    <DecisionCard id={card.id} kind="landing" title={card.title} who={card.who} since={card.since} flat={card.flat} acts={acts} data={{ 'data-ask': '' }}
      why={why(card, `“${c}” is saved, but its question wasn’t taken back.`)}
      options={[{ id: 'saved', label: c, on: true, disabled: true }]}
      actions={<ActBtn acts={acts} id="retry" kind="pri" busy="Sending…" run={landRun(t, wait, how, undefined, true)}>Retry</ActBtn>}
    />
  )
}

function LandDirect({ t, wait, choices, card }: { t: Task; wait: string; choices: string[]; card: LandingFrame }) {
  const acts = useCardActs(`landing:${wait}`, wait)
  const [open, setOpen] = useState<string | null>(null)
  const [words, setWords] = useState('')
  const busy = waiting(acts.now)
  const run = (c: string, w?: string) => landRun(t, wait, LANDING_HOW[c].how, w)
  // Cancel and Escape: back to the choices, focus on the one opened (as a menu's Escape returns to its button), looked
  // up only in this answer's own place (its card, on the pinned bar or in the chat), never the same choice elsewhere on the page
  const set = (v: string | null) => {
    if (v !== null) return setWords(v)
    const here = document.activeElement?.closest('.card')
    setOpen(null)
    requestAnimationFrame(() => here?.querySelector<HTMLElement>(`[data-land="${CSS.escape(`${wait} ${open}`)}"]`)?.focus())
  }
  return (
    <DecisionCard id={card.id} kind="landing" title={card.title} who={card.who} since={card.since} flat={card.flat} acts={acts} data={{ 'data-ask': '' }}
      why={why(card, `Your pick goes straight to ${t.name}.`)}
      options={open ? [] : choices.filter((c) => LANDING_HOW[c]).map((c, i) => ({
        id: `c${i}`, label: c, changes: LANDING_HOW[c].changes, busy: 'Sending…', data: { 'data-land': `${wait} ${c}` },
        ...(LANDING_HOW[c].words ? { pick: () => (setOpen(c), setWords('')) } : { run: run(c) }),
      }))}
      // a choice that takes words: its box in place of the choices, Enter sends, Escape goes back
      own={open ? {
        open: true, onOpen: () => {},
        box: <OtherBox value={words} set={set} busy={busy} last own label={`${open}: ${LANDING_HOW[open].words}`} go={(v) => void press(acts.card, acts.at, 'send', run(open, v.trim()))}
          button={<ActBtn acts={acts} id="send" kind="pri" busy="Sending…" disabled={!words.trim()} run={run(open, words.trim())}>{open}</ActBtn>} />,
      } : null}
    />
  )
}