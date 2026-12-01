import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { PersonAsk, Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'
import { mockModule } from '@client/mock-module.ts'

// dmalis/shepherdr#756 (its review): an Assistant's question card answers the card as it showed, by its revision, and
// never carries an Accept: that stays on the task's own card. An answer its Assistant hasn't got yet shows as a quiet
// card, with nothing to press.

const snap: Snapshot = snapshot()
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap, attempt: () => {}, openTask: () => {}, definePlugin: (p: unknown) => p }))
const { answerOf, PersonAskCard, personAskCards } = await import('./client.tsx')

const place = snap.places[0]!.id
const ask: PersonAsk = { id: 'q1', q: 'Merge Dark theme?', place, at: 1000, again: 2000, choices: ['Yes, merge it', 'Not yet'] }
const text = (node: React.ReactElement) => renderToStaticMarkup(node).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')

test('its answer carries the revision it showed, and only words', () => {
  expect(answerOf({ id: 'q1', at: 1000 }, { text: '--accept' })).toEqual({ type: 'person-ask', ask: 'q1', rev: 1000, text: '--accept' })
  expect(answerOf(ask, { text: 'Yes, merge it' })).toEqual({ type: 'person-ask', ask: 'q1', rev: 2000, text: 'Yes, merge it' })
})

test('a card that asks about a Ready task has no Accept of its own: its answers are words', () => {
  // Shepherdr's hold on #756: a card read before a change could accept another task. Accept stays on the task's card
  const html = renderToStaticMarkup(<PersonAskCard a={ask} />)
  const buttons = [...html.matchAll(/<button[^>]*>(.*?)<\/button>/g)].map((m) => m[1]!.replace(/<[^>]+>/g, ''))
  expect(buttons).toEqual(['Yes, merge itRecommended', 'Not yet', 'Other…'])
  expect(text(<PersonAskCard a={{ ...ask, choices: undefined }} />)).not.toContain('Accept')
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
