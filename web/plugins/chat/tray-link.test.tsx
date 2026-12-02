import { afterEach, expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'

// dmalis/shepherdr#898: a hand-in's decision is a pin now, never a card in the chat. Needs you, a push and the Glance
// still link to the hand-in (review:<task>), so that link opens its pinned decision, on a page drawn fresh too.

;(globalThis as { location?: unknown }).location ??= new URL('http://127.0.0.1/')
const { getState, registry } = await import('@client/kernel.ts')
const { QuestionTray, linkedDecision } = await import('./tray.tsx')
const { DecisionCard } = await import('../tasks/client.tsx')

afterEach(() => void Object.assign(getState(), { snap: null, ui: { ...getState().ui, jump: null, chatLink: null } }))
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim()
const parts = { QuestionCard: () => null, HandUpCard: () => null, handUpOf: () => null } as never

test('a link to a hand-in names its pinned decision; any other link opens none', () => {
  const qs = [{ id: 'review:SHOP-12:1', kind: 'decision' as const, tasks: ['SHOP-12'] }, { id: 'n:1', kind: 'card' as const, tasks: ['SHOP-3'] }]
  expect(linkedDecision(qs, 'review:SHOP-12')).toBe('review:SHOP-12:1')
  expect(linkedDecision(qs, 'review:SHOP-3')).toBeNull()
  expect(linkedDecision(qs, 'n:1')).toBeNull()
  expect(linkedDecision(qs, null)).toBeNull()
})

test("a fresh page opened from Needs you's link: the task's chat shows its decision open, with its choices", () => {
  const s = snapshot('normal') as Snapshot
  const t = s.tasks.find((x) => x.id === 'SHOP-12')!
  registry.views.decision ??= DecisionCard
  Object.assign(getState(), { snap: s })
  Object.assign(getState().ui, { jump: 'review:SHOP-12' })
  const thread = { chat: t.agent?.chat ?? `${t.id}/worker`, place: t.place, task: t, where: 'chat' as const }
  const html = renderToStaticMarkup(<QuestionTray thread={thread} parts={parts} />)
  expect(html).toContain('aria-expanded="true"')
  expect(text(html)).toContain('Merge into main')
  // no link: the task's record is right here
  expect(text(html)).not.toContain('See its hand-in in Tasks')
  // with no link, the pin stays closed
  Object.assign(getState().ui, { jump: null })
  expect(text(renderToStaticMarkup(<QuestionTray thread={thread} parts={parts} />))).not.toContain('Merge into main')
})
