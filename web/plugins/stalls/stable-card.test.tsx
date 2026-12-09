// The yes from a card (docs/specs/channels.md, "The yes from a card"): the tap sends only the request's revision and
// the answer; the card is one action in the held run's space under Needs you.
import { expect, test } from 'bun:test'
import { stablePlace } from '@shared/attention.ts'
import { stableYesOf } from './stable-card-view.tsx'
import { projectAttention } from '@shared/attention.ts'

const card = { id: 'stable:abcdef0123456789', rev: 'abcdef0123456789', tag: 'insiders-3.2.31-4', what: 'Move Stable up to insiders-3.2.31-4?', since: 10, brings: [], gates: [], run: 'SD-5', folder: '/work/sp' }
const places = [{ id: 'sp1', chat: 'p:sp1', folder: '/work/sp' }, { id: 'sp2', chat: 'p:sp2', folder: '/other' }]

test('a tap sends the revision and the answer, never the tag or the commit', () => {
  expect(stableYesOf(card, 'approve')).toEqual({ type: 'stable-yes', rev: card.rev, answer: 'approve' })
  expect(stableYesOf(card, 'later')).toEqual({ type: 'stable-yes', rev: card.rev, answer: 'later' })
})

test('the card is one action of the developer\'s in the space of the held run, keyed by its revision', () => {
  const snap: any = { places, tasks: [], needs: [], stableCard: card }
  const acts = projectAttention(snap, 100).actions.filter((a) => a.card === card.id)
  expect(acts.length).toBe(1)
  expect(acts[0]).toMatchObject({ owner: 'you', place: 'sp1', what: 'Move Stable up to insiders-3.2.31-4?' })
  expect(stablePlace(snap)?.id).toBe('sp1')
})

test('the run\'s own task places it when the task is listed; no card, no action', () => {
  const tasks: any = [{ id: 'SD-5', place: 'sp2', status: 'work', at: 1 }]
  expect(stablePlace({ places, tasks, stableCard: { ...card, task: 'SD-5' } } as any)?.id).toBe('sp2')
  expect(projectAttention({ places, tasks: [], needs: [] } as any, 100).actions.filter((a) => a.card?.startsWith('stable:'))).toEqual([])
})

test("an approved request whose run didn't start stays one action, worded as starting it, with the same revision", () => {
  const snap: any = { places, tasks: [], needs: [], stableCard: { ...card, approved: true, what: "Start Stable's held run (insiders-3.2.31-4)" } }
  const acts = projectAttention(snap, 100).actions.filter((a) => a.card === card.id)
  expect(acts.length).toBe(1)
  expect(acts[0].what).toBe("Start Stable's held run (insiders-3.2.31-4)")
})
