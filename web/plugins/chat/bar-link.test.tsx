import { afterAll, afterEach, expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'

// dmalis/shepherdr#898: a hand-in's decision is on the chat's pinned bar, never a card in the chat. Needs you, a push
// and the Glance still link to the hand-in (review:<task>), so that link opens its decision on the bar, on a page drawn
// fresh too (docs/specs/ui-rebuild.md, slice 2).

;(globalThis as { location?: unknown }).location ??= new URL('http://127.0.0.1/')
const { getState, registry } = await import('@client/kernel.ts')
const { putBack } = await import('@client/mock-module.ts')
const { PinnedBar, linkedDecision } = await import('./bar.tsx')
const { BarPanel } = await import('./bar-panel.tsx')
const { HandInDecision } = await import('../tasks/client.tsx')
const { barItems } = await import('@shared/open-questions.ts')

// the kernel's store as this file found it, for the next file: the registry's views, the snapshot and the UI
putBack(registry)
const was = { snap: getState().snap, ui: getState().ui }
afterEach(() => void Object.assign(getState(), { ...was, ui: { ...was.ui } }))
afterAll(() => void Object.assign(getState(), was))
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim()
const parts = { QuestionCard: () => null, HandUpCard: () => null, handUpOf: () => null } as never

test('a link to a hand-in opens its decision in the one chat it leads to; any other link opens none', () => {
  const items = [{ key: 'review:SHOP-12:1', action: { id: 'review:SHOP-12:1' } }, { key: 'n:1', action: { id: 'need:SHOP-3/worker:n1' } }]
  const space = { open: [null, null] }
  expect(linkedDecision(items, 'review:SHOP-12', space)).toBe('review:SHOP-12:1')
  expect(linkedDecision(items, 'review:SHOP-3', space)).toBeNull()
  expect(linkedDecision(items, 'n:1', space)).toBeNull()
  expect(linkedDecision(items, null, space)).toBeNull()
  // its task open beside the space's chat (a desktop's pane, or maximized): only the task's own chat opens it
  expect(linkedDecision(items, 'review:SHOP-12', { open: ['SHOP-12', null] })).toBeNull()
  expect(linkedDecision(items, 'review:SHOP-12', { task: 'SHOP-12', open: ['SHOP-12', null] })).toBe('review:SHOP-12:1')
  // another task's chat never opens it
  expect(linkedDecision(items, 'review:SHOP-12', { task: 'SHOP-25', open: ['SHOP-25', null] })).toBeNull()
})

test("the bar opened from Needs you's link: the task's decision is the open card, with its choices", () => {
  const s = snapshot('normal') as Snapshot
  const t = s.tasks.find((x) => x.id === 'SHOP-12')!
  registry.views.decision ??= HandInDecision
  Object.assign(getState(), { snap: s })
  const thread = { chat: t.agent?.chat ?? `${t.id}/worker`, place: t.place, task: t, where: 'chat' as const }
  const key = barItems(s, { task: t.id }).find((i) => i.action.kind === 'review')!.key
  const html = renderToStaticMarkup(<BarPanel thread={thread} parts={parts} close={() => {}} first={key} wide={false} />)
  expect(text(html)).toContain('Merge into main')
  // no link: the task's record is right here
  expect(text(html)).not.toContain('See its hand-in in Tasks')
  // its space's chat: the same decision, with the way to its hand-in
  const space = { chat: s.places.find((p) => p.id === t.place)!.chat, place: t.place, where: 'chat' as const }
  const spaceKey = barItems(s, { place: t.place }).find((i) => i.action.kind === 'review' && i.action.task === t.id)!.key
  expect(text(renderToStaticMarkup(<BarPanel thread={space} parts={parts} close={() => {}} first={spaceKey} wide />))).toContain('See its hand-in in Tasks')
})

test("the bar's line: For you, the red count of its scope, the first thing that waits and who asks", () => {
  const s = snapshot('pins') as Snapshot
  Object.assign(getState(), { snap: s })
  const shop = s.places.find((p) => p.name === 'shop' && p.chat)!
  const html = renderToStaticMarkup(<PinnedBar thread={{ chat: shop.chat, place: shop.id, where: 'chat' }} parts={parts} />)
  const n = barItems(s, { place: shop.id }).length
  expect(html).toContain(`<span class="cnt needs">${n}</span>`)
  expect(html).toContain('aria-haspopup="dialog"')
  expect(html).toContain('aria-expanded="false"')
  // blockers first: a question an agent waits on leads, never the hand-in that waits for a review
  expect(text(html)).toContain('For you')
  expect(text(html)).not.toMatch(/For you \d+ Merge its changes/)
  // nothing waits on you in a chat: no bar at all
  const empty = { ...s, tasks: [], needs: [], alerts: [], attention: undefined, personAsks: [], triage: undefined } as Snapshot
  Object.assign(getState(), { snap: empty })
  expect(renderToStaticMarkup(<PinnedBar thread={{ chat: shop.chat, place: shop.id, where: 'chat' }} parts={parts} />)).toBe('')
})
