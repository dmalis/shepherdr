import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { PersonAsk, Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'
import { mockModule } from '@client/mock-module.ts'

// dmalis/shepherdr#756 (its review): an Assistant's question card answers the card as it showed, by its revision. An
// Accept only when its Assistant offered one (layer 10d part 6), sending the card alone. An answer its Assistant hasn't
// got yet shows as a quiet card, with nothing to press.

const snap: Snapshot = snapshot()
// the actions a card sends, kept; a config write refused while `refuse` says so
const sent: Record<string, unknown>[] = []
let refuse = false
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap, openTask: () => {}, definePlugin: (p: unknown) => p,
  attempt: async (a: { type: string }) => { sent.push(a); return refuse && a.type === 'config' ? 'That setting can’t be changed here.' : null } }))
const { acceptOf, answerOf, PersonAskCard, personAskCards, setIt } = await import('./client.tsx')

const place = snap.places[0]!.id
const ask: PersonAsk = { id: 'q1', q: 'Merge Dark theme?', place, at: 1000, again: 2000, choices: ['Yes, merge it', 'Not yet'] }
const text = (node: React.ReactElement) => renderToStaticMarkup(node).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')

test('its answer carries the revision it showed, and only words', () => {
  expect(answerOf({ id: 'q1', at: 1000 }, { text: '--accept' })).toEqual({ type: 'person-ask', ask: 'q1', rev: 1000, text: '--accept' })
  expect(answerOf(ask, { text: 'Yes, merge it' })).toEqual({ type: 'person-ask', ask: 'q1', rev: 2000, text: 'Yes, merge it' })
})

test('a card that offers a Ready task’s Accept: one row first, which sends the card and its revision alone (layer 10d part 6)', async () => {
  // Feedback ba8f231713: the Accept came back, bound where it was asked (shepherdr-task keeps the task's record as the
  // card showed it); the page names no task or commit, so a stale page can't point it elsewhere
  const offer: PersonAsk = { ...ask, accepts: { title: 'Dark theme' } }
  const html = renderToStaticMarkup(<PersonAskCard a={offer} />)
  const buttons = [...html.matchAll(/<button[^>]*>(.*?)<\/button>/g)].map((m) => m[1]!.replace(/<[^>]+>/g, ''))
  // the decision card's rows (ui-rebuild.md slice 1): the Accept first, saying what it does, then its choices
  expect(buttons).toEqual(['Accept “Dark theme”Its task’s own Accept runs on what this card showed; refused if that has moved since.', 'Yes, merge it, Recommended', 'Not yet', 'Or answer in your own words…'])
  expect(acceptOf(offer)).toEqual({ type: 'person-ask', ask: 'q1', rev: 2000, accept: true })
  // with no choices of its own, the Accept is the card's recommended row
  const alone = renderToStaticMarkup(<PersonAskCard a={{ ...offer, choices: undefined }} />)
  expect(alone).toMatch(/<span class="dc-l">Accept “Dark theme”<span class="vh">, <\/span><span class="dc-rec">Recommended</)
})

test('a card that offers no Accept has none of its own: its answers are words', () => {
  // Shepherdr's hold on #756: a card read before a change could accept another task. Accept stays on the task's card
  const html = renderToStaticMarkup(<PersonAskCard a={ask} />)
  const buttons = [...html.matchAll(/<button[^>]*>(.*?)<\/button>/g)].map((m) => m[1]!.replace(/<[^>]+>/g, ''))
  // the decision card's rows (ui-rebuild.md slice 1): the recommendation said with its choice, then your own words
  expect(buttons).toEqual(['Yes, merge it, Recommended', 'Not yet', 'Or answer in your own words…'])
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

test('#928: a setting request shows its setting, project, value now and the one recommended, with Set and Keep', async () => {
  const setting = { key: 'tasks.review_rounds', label: 'Review rounds', value: 2, was: 1, valueWords: '2', wasWords: '1', project: 'shop', repo: '/w/shop' }
  const req: PersonAsk = { id: 'r1', q: 'Two review rounds for this project?', why: 'One round let two bugs through.', place, at: 1000, setting }
  const html = renderToStaticMarkup(<PersonAskCard a={req} />)
  expect(text(<PersonAskCard a={req} />)).toContain('Review rounds in shop, now 1')
  const buttons = [...html.matchAll(/<button[^>]*>(.*?)<\/button>/g)].map((m) => m[1]!.replace(/<[^>]+>/g, ''))
  // Set is the recommended row, and each says what it changes
  expect(buttons).toEqual(['Set to 2, RecommendedReview rounds in shop becomes 2.', 'Keep 1Nothing changes: its Assistant hears you kept it.', 'Or answer in your own words…'])
  // Set: one action bound to the card's revision; the service checks, writes and answers (service/person-asks.ts setAsk)
  sent.length = 0
  expect(await setIt({ ...req, setting })()).toBeNull()
  expect(sent).toEqual([{ type: 'setting-ask', ask: 'r1', rev: 1000 }])
  // Keep: the same action, only answered (the service words it)
  sent.length = 0
  expect(await setIt({ ...req, setting }, true)()).toBeNull()
  expect(sent).toEqual([{ type: 'setting-ask', ask: 'r1', rev: 1000, keep: true }])
  void refuse
})
