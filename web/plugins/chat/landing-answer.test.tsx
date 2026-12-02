import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { typedAskOf } from '../../../service/typed-ask.ts'
import { allQuestions } from '@shared/open-questions.ts'
import type { Snapshot, Task } from '@shared/types.ts'
import { LandingAnswer, landingWords } from './landing-answer.tsx'

// dmalis/shepherdr#799: a landing decision is its Assistant's (one quiet line), its deadline passing or not (#883: late
// then, a stall). With its Assistant not running it is the person's card with the same choices the Assistant had,
// answered through the space's Assistant chat (it takes --land).
const T0 = Date.now() - 60_000
const CHOICES = ['Merge', 'Merge and file a follow-up', 'One targeted fix']
// the task list's `ask` as shepherdr-task's landing.request writes it
const raw = {
  id: 'bd11aa', q: '"Doc links": review isn\'t fully green on e96b609. Decide its landing.', choices: CHOICES, at: T0, by: 'herdr',
  first: T0, deadline: T0 + 600_000, landing: 'e96b609', landing_base: 'a1b2c3d', review: 'landing',
}
const task = (ask = typedAskOf(raw, true)) => ({
  id: 'AGEN-11', name: 'Doc links', place: 'agen', status: 'need', agent: { chat: 'AGEN-11/worker' },
  wait: { id: 'bd11aa', gen: 1, kind: 'reply', first: T0, deadline: T0 + 600_000 }, ...(ask ? { typedAsk: ask } : {}),
}) as unknown as Task
const snap = (t: Task, shepherdr = 'running') => ({
  places: [{ id: 'agen', name: 'agen', chat: 'agen/assistant', shepherdr }], tasks: [t], alerts: [],
  needs: [{ id: 'reply', chat: 'AGEN-11/worker', place: 'agen', task: 'AGEN-11', at: T0, assistantFirst: true }],
}) as unknown as Snapshot

test("the landing decision reaches the app as the task's typed ask, with its choices; Herdr's other asks don't", () => {
  expect(typedAskOf(raw, true)).toEqual({ id: 'bd11aa', q: raw.q, choices: CHOICES, first: T0, deadline: T0 + 600_000, landing: true })
  // a review used up (review_decide's ask) keeps only its hand-up card and the Assistant
  expect(typedAskOf({ ...raw, review: 'review_rounds', landing: undefined }, true)).toBeUndefined()
  expect(typedAskOf({ ...raw, review: undefined }, true)).toBeUndefined()
  // answered, or its task not open, as before
  expect(typedAskOf({ ...raw, outcome: 'merge' }, true)).toBeUndefined()
  expect(typedAskOf(raw, false)).toBeUndefined()
})

test("before its deadline it is the Assistant's: no card of the person's", () => {
  expect(allQuestions(snap(task()), T0 + 60_000)).toEqual([])
})

test("with its Assistant not running it is the person's card, with the Assistant's choices, answered through the space's Assistant", () => {
  // past its deadline it is still the Assistant's (#883)
  expect(allQuestions(snap(task()), T0 + 600_000)).toEqual([])
  const qs = allQuestions(snap(task(), 'stopped'), T0 + 600_000)
  expect(qs).toHaveLength(1)
  expect(qs[0]).toMatchObject({ kind: 'typed', tasks: ['AGEN-11'], typed: { choices: CHOICES, landing: true } })
  const html = renderToStaticMarkup(<LandingAnswer snap={snap(task())} task="AGEN-11" choices={qs[0].typed!.choices!} />)
  expect([...html.matchAll(/<button type="button" class="chip">([^<]*)<\/button>/g)].map((m) => m[1])).toEqual(CHOICES)
  expect(html).toContain('agen’s Assistant')
  // a tap drafts the answer in the Assistant's box, naming the task, for the person to finish and send
  expect(landingWords({ id: 'AGEN-11', name: 'Doc links' }, 'One targeted fix')).toBe('AGEN-11 Doc links, landing: One targeted fix. ')
})

test("the tray's typed answer gives a landing to the space's Assistant (tray.tsx)", () => {
  const src = readFileSync(new URL('./tray.tsx', import.meta.url), 'utf8')
  expect(src).toContain("import { LandingAnswer, landingPlace } from './landing-answer.tsx'")
  expect(src).toContain('if (q.typed?.landing && picks?.length && landingPlace(snap, q.tasks[0])) return <LandingAnswer snap={snap} task={q.tasks[0]} choices={picks} />')
})
