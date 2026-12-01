import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { PersonAsk, Snapshot, Task } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'
import { mockModule } from '@client/mock-module.ts'

// dmalis/shepherdr#756 (its review): an Assistant's question card answers the card as it showed: its revision, and for
// an Accept its task and a vision hold's pair, as the task's own card sends them. An answer its Assistant hasn't got
// yet shows as a quiet card, with nothing to press.

const snap: Snapshot = snapshot()
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap, attempt: () => {}, openTask: () => {}, definePlugin: (p: unknown) => p }))
const { answerOf, PersonAskCard, personAskCards } = await import('./client.tsx')

const place = snap.places[0]!.id
const head = 'a'.repeat(40), base = 'b'.repeat(40)
const held = { id: 'SHOP-9', name: 'Change the vision', place, status: 'ready', state: 'ready', created: '', age: '', repo: 'branch', base: 'main', visionHeld: { head, base } } as Task
const ask: PersonAsk = { id: 'q1', q: 'Merge the vision change?', place, at: 1000, again: 2000, accept: { task: 'SHOP-9', name: 'Change the vision' } }
const text = (node: React.ReactElement) => renderToStaticMarkup(node).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')

test('its answer carries the revision it showed; an Accept its task and the vision pair', () => {
  expect(answerOf({ id: 'q1', at: 1000 }, { text: '--accept' })).toEqual({ type: 'person-ask', ask: 'q1', rev: 1000, text: '--accept' })
  expect(answerOf(ask, { accept: true }, held)).toEqual({ type: 'person-ask', ask: 'q1', rev: 2000, accept: true, task: 'SHOP-9', head, base })
  expect(answerOf(ask, { accept: true }, { ...held, visionHeld: undefined })).toEqual({ type: 'person-ask', ask: 'q1', rev: 2000, accept: true, task: 'SHOP-9' })
})

test('a vision-held Accept card says the pair its button merges', () => {
  const s = text(<PersonAskCard a={ask} snap={{ ...snap, tasks: [held] }} />)
  expect(s).toContain(`Accept merges commit ${head.slice(0, 7)} against base ${base.slice(0, 7)}`)
})

test('an answer kept for its Assistant is a quiet card in its space, with nothing to press', () => {
  const kept: PersonAsk = { id: 'q2', q: 'Ship today?', place, at: 1000, sent: { at: 3000, text: 'Yes, today' } }
  const cards = personAskCards({ ...snap, personAsks: [kept] }, { place })
  expect(cards.map((c) => c.key)).toEqual(['ask:q2'])
  const html = renderToStaticMarkup(cards[0]!.node)
  expect(html).not.toContain('<button')
  expect(text(cards[0]!.node)).toContain('Your answer: “Yes, today”. Its Assistant isn’t running, so it gets it when it runs again.')
  // on its way to a busy Assistant: kept on the card until it has it
  const going: PersonAsk = { ...kept, sent: { ...kept.sent!, waiting: true } }
  const [card] = personAskCards({ ...snap, personAsks: [going] }, { place })
  expect(text(card!.node)).toContain('Your answer: “Yes, today”. Its Assistant gets it as soon as its turn ends.')
  // its hand-over failing: retried, never said as its Assistant stopped
  const failing: PersonAsk = { ...kept, sent: { ...kept.sent!, retrying: true } }
  const [f] = personAskCards({ ...snap, personAsks: [failing] }, { place })
  expect(text(f!.node)).toContain('Your answer: “Yes, today”. Not delivered yet: Shepherdr is retrying.')
  expect(text(f!.node)).not.toContain('isn’t running')
})
