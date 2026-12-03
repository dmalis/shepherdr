// dmalis/shepherdr#731: a hand-up's card keeps its Retry while its answer isn't confirmed, whatever Shepherdr does to
// the hand-up meanwhile (takes it back, rewords it), in every task the question holds; the pick stays marked and the
// other answers wait. The answer is the snapshot's (service/hand-up-answer.ts), never kept on the page. Made-up data.
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import { handUpCards, keepSent, type Sent } from './hand-up.tsx'
import type { HandUpAnswer } from '@shared/hand-up-answer.ts'

const NOW = 1_800_000_000_000
const task = (id: string) => ({ id, name: `Task ${id}`, place: 'p:box:shop', status: 'need', state: 'need', created: '', age: '', at: NOW, wait: { id: `w-${id}` } }) as any
const answer = (x: Partial<HandUpAnswer> = {}): HandUpAnswer => ({ lead: 'aaaa01', what: 'Which plan?', choice: 'Plan A', tasks: ['a', 'b'], state: 'failed', error: 'Can’t reach the service.', at: NOW, ...x })
/** one hand-up over tasks a and b, or none (taken back) */
const snapOf = (x: { open?: { what: string; at: number }; answers?: HandUpAnswer[] }) => ({
  places: [{ id: 'p:box:shop', chat: 'p:box:shop', machine: 'box', name: 'shop' }],
  tasks: [task('a'), task('b')],
  attention: { actions: x.open ? [{ id: 'wait:aaaa01', tier: 'person', up: 'asked', place: 'p:box:shop', task: 'a', tasks: ['a', 'b'], at: NOW, why: '',
    handUp: { lead: 'aaaa01', at: x.open.at, what: x.open.what, choices: ['Plan A', 'Plan B'] } }] : [] },
  handUpAnswers: x.answers ?? [],
}) as any
/** a choice's row (the decision card's) pressed or not, by its words */
const row = (pressed: boolean, label: string, off = false) => new RegExp(`<button[^>]*${off ? 'disabled=""[^>]*' : ''}aria-pressed="${pressed}"[^>]*>(?:(?!</button>).)*?<span class="dc-l">${label}<`)
const html = (snap: any, id: string) => handUpCards(snap, snap.tasks.find((t: any) => t.id === id)).map((c) => renderToStaticMarkup(c.node)).join('')

test('a withdrawn card with an unconfirmed send keeps its Retry, in each task it held', () => {
  for (const state of ['failed', 'unknown'] as const) {
    const snap = snapOf({ answers: [answer({ state })] })
    for (const id of ['a', 'b']) {
      const h = html(snap, id)
      expect(h).toContain('Which plan?')
      expect(h).toContain('>Retry<')
      expect(h).toContain('Don’t send')
      expect(h).toMatch(row(true, 'Plan A'))
    }
  }
  // on its way: no Retry yet, but the card stays; once in, it goes
  expect(html(snapOf({ answers: [answer({ state: 'waiting' })] }), 'a')).toContain('waits until Shepherdr can take it')
  expect(html(snapOf({ answers: [answer({ state: 'waiting' })] }), 'a')).not.toContain('>Retry<')
  expect(html(snapOf({ answers: [answer({ state: 'went' })] }), 'a')).toBe('')
})

test('a reworded card keeps the pick and its Retry; the other answers wait', () => {
  const h = html(snapOf({ open: { what: 'Which plan, now that A is cheaper?', at: NOW + 60_000 }, answers: [answer()] }), 'b')
  expect(h).toContain('Which plan, now that A is cheaper?')
  expect(h).toMatch(row(true, 'Plan A'))
  expect(h).toMatch(row(false, 'Plan B', true))
  expect(h).toContain('didn’t go through: Can’t reach the service.')
  expect(h).toContain('>Retry<')
  expect(h).not.toContain('Or answer in your own words')
})

// a pick whose request the service never answered (the link dropped, the service was down): the page's own outbox
const mine = (x: Partial<Sent> = {}): Sent => ({ lead: 'aaaa01', what: 'Which plan?', choice: 'Plan B', task: 'a', tasks: ['a', 'b'], chat: 'p:box:shop', at: NOW, ...x })

test('a pick whose request failed keeps its Retry once its card is taken back, in each task it held', () => {
  keepSent(mine({ error: 'Can’t reach the service.' }))
  try {
    // still open: on its own card, pressed, with Retry
    let h = html(snapOf({ open: { what: 'Which plan?', at: NOW } }), 'a')
    expect(h).toMatch(row(true, 'Plan B'))
    expect(h).toContain('didn’t go through: Can’t reach the service.')
    expect(h).toContain('>Retry<')
    // taken back meanwhile: a card of its own, in each task
    for (const id of ['a', 'b']) {
      h = html(snapOf({}), id)
      expect(h).toContain('Which plan?')
      expect(h).toContain('>Retry<')
      expect(h).toContain('Don’t send')
    }
    // the service holds it after all (its answer was lost on the way back): the service's own answer only
    h = html(snapOf({ answers: [answer({ choice: 'Plan B', state: 'went' })] }), 'a')
    expect(h).toBe('')
  } finally {
    keepSent()
  }
})

test('a pick that lost says so and what won, also once the winner’s card closed, until dismissed', () => {
  keepSent(mine({ error: 'lost', won: 'Plan A' }))
  try {
    let h = html(snapOf({ open: { what: 'Which plan?', at: NOW }, answers: [answer({ state: 'waiting' })] }), 'b')
    expect(h).toMatch(row(true, 'Plan A'))
    expect(h).toContain('“Plan B” wasn’t sent: “Plan A” was picked first')
    expect(h).toContain('>Dismiss<')
    expect(h).not.toContain('>Retry<')
    // the winner went in and its hand-up is taken back: the note stays
    h = html(snapOf({ answers: [answer({ state: 'went' })] }), 'b')
    expect(h).toContain('“Plan B” wasn’t sent: “Plan A” was picked first')
    expect(h).toContain('>Dismiss<')
  } finally {
    keepSent()
  }
})

test('an open card with no answer yet offers every answer, and your own words in chat', () => {
  const h = html(snapOf({ open: { what: 'Which plan?', at: NOW } }), 'a')
  expect(h).not.toContain('aria-pressed')
  expect(h).not.toContain('>Retry<')
  expect(h).toContain('Or answer in your own words…')
  expect(h).toContain('<span class="dc-l">Plan A<')
  // the live region is there, empty, before any pick, so what the pick becomes is read out
  expect(h).toContain('<span class="vh" role="status"></span>')
})
