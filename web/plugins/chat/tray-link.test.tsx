import { afterAll, afterEach, expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'

// dmalis/shepherdr#898: a hand-in's decision is a pin now, never a card in the chat. Needs you, a push and the Glance
// still link to the hand-in (review:<task>), so that link opens its pinned decision, on a page drawn fresh too.

;(globalThis as { location?: unknown }).location ??= new URL('http://127.0.0.1/')
const { getState, registry } = await import('@client/kernel.ts')
const { putBack } = await import('@client/mock-module.ts')
const { QuestionTray, linkedDecision } = await import('./tray.tsx')
const { HandInDecision } = await import('../tasks/client.tsx')

// the kernel's store as this file found it, for the next file: the registry's views, the snapshot and the UI
putBack(registry)
const was = { snap: getState().snap, ui: getState().ui }
afterEach(() => void Object.assign(getState(), { ...was, ui: { ...was.ui } }))
afterAll(() => void Object.assign(getState(), was))
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim()
const parts = { QuestionCard: () => null, HandUpCard: () => null, handUpOf: () => null } as never

test('a link to a hand-in opens its pinned decision in the one chat it leads to; any other link opens none', () => {
  const qs = [{ id: 'review:SHOP-12:1', kind: 'decision' as const, tasks: ['SHOP-12'] }, { id: 'n:1', kind: 'card' as const, tasks: ['SHOP-3'] }]
  const space = { open: [null, null] }
  expect(linkedDecision(qs, 'review:SHOP-12', space)).toBe('review:SHOP-12:1')
  expect(linkedDecision(qs, 'review:SHOP-3', space)).toBeNull()
  expect(linkedDecision(qs, 'n:1', space)).toBeNull()
  expect(linkedDecision(qs, null, space)).toBeNull()
  // its task open beside the space's chat (a desktop's pane, or maximized): only the task's own chat opens it
  expect(linkedDecision(qs, 'review:SHOP-12', { open: ['SHOP-12', null] })).toBeNull()
  expect(linkedDecision(qs, 'review:SHOP-12', { task: 'SHOP-12', open: ['SHOP-12', null] })).toBe('review:SHOP-12:1')
  // another task's chat never opens it
  expect(linkedDecision(qs, 'review:SHOP-12', { task: 'SHOP-25', open: ['SHOP-25', null] })).toBeNull()
})

test("a fresh page opened from Needs you's link: the task's chat shows its decision open, with its choices", () => {
  const s = snapshot('normal') as Snapshot
  const t = s.tasks.find((x) => x.id === 'SHOP-12')!
  registry.views.decision ??= HandInDecision
  Object.assign(getState(), { snap: s })
  Object.assign(getState().ui, { jump: 'review:SHOP-12' })
  const thread = { chat: t.agent?.chat ?? `${t.id}/worker`, place: t.place, task: t, where: 'chat' as const }
  const html = renderToStaticMarkup(<QuestionTray thread={thread} parts={parts} />)
  expect(html).toContain('aria-expanded="true"')
  expect(text(html)).toContain('Merge into main')
  // no link: the task's record is right here
  expect(text(html)).not.toContain('See its hand-in in Tasks')
  // its task not open anywhere: the space's Assistant chat opens it, with the way to its hand-in
  const space = { chat: s.places.find((p) => p.id === t.place)!.chat, place: t.place, where: 'chat' as const }
  expect(text(renderToStaticMarkup(<QuestionTray thread={space} parts={parts} />))).toContain('See its hand-in in Tasks')
  // its task open beside that chat (desktop): the space's pin stays closed, so one decision opens, not two
  Object.assign(getState().ui, { task: 'SHOP-12' })
  expect(text(renderToStaticMarkup(<QuestionTray thread={space} parts={parts} />))).not.toContain('Merge into main')
  // with no link, the pin stays closed
  Object.assign(getState().ui, { jump: null, task: null })
  expect(text(renderToStaticMarkup(<QuestionTray thread={thread} parts={parts} />))).not.toContain('Merge into main')
})
