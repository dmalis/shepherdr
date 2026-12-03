// Core rebuild layer 12: what the page shows of Delivery's record, on the demo's `?case=marks` day (web/demo/marks.ts,
// made through the service's own reader). The rules are web/shared/marks.test.ts's; here, what reaches the screen.
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'
import { marksMessages } from '../../demo/marks.ts'
import { mockModule } from '@client/mock-module.ts'

const snap: Snapshot = snapshot('marks')
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap, definePlugin: (p: unknown) => p }))
const { AnsweredPins, conversationCards, MessageMarks } = await import('./client.tsx')

const SHOP = 'p:mac-mini:shop'
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const thread = { chat: SHOP, place: SHOP, where: 'chat' as const }

test("#shop's chat: one quiet line per conversation that isn't yours to answer, each with its mark; no card, no buttons but the mark", () => {
  const cards = conversationCards(snap, thread)
  expect(cards.map((c) => c.key)).toEqual(['cv:q-thumbs', 'cv:q-debounce', 'cv:q-button', 'cv:n-deps', 'cv:q-checklist'])
  const html = cards.map((c) => renderToStaticMarkup(c.node)).join('')
  expect(text(html)).toContain('Thumbnails on the product list asked Shepherdr: Which image library should the thumbnails use? · answered: Keep sharp · delivered')
  expect(text(html)).toContain('You answered Share the review checklist: Reviewers only')
  // the only buttons are the marks, each named by what it says
  const buttons = [...html.matchAll(/<button[^>]*aria-label="([^"]*)"/g)].map((m) => m[1])
  expect(buttons).toEqual(['Delivered. Show each recipient', 'Sent. Show each recipient', 'Sent. Show each recipient',
    'Not delivered: no agent in that role. Show each recipient', 'Delivered. Show each recipient'])
  // amber only where a look is needed: the answer one recipient hasn't got, the note that couldn't go
  const amber = cards.map((c) => renderToStaticMarkup(c.node)).filter((h) => /^<div class="[^"]*cv-look/.test(h)).map((h) => /data-conversation="([^"]+)"/.exec(h)![1])
  expect(amber).toEqual(['q-button', 'n-deps'])
})

test("a task's own chat shows only the conversations about it", () => {
  const task = snap.tasks.find((t) => t.id === 'SHOP-21')!
  expect(conversationCards(snap, { ...thread, chat: 'SHOP-21/worker', task }).map((c) => c.key)).toEqual(['cv:q-thumbs'])
})

test('your answered question stays pinned, saying whom it waits for, until its asker has it', () => {
  const html = renderToStaticMarkup(<AnsweredPins thread={thread} />)
  expect(text(html)).toBe('Ship the new search index behind a flag? Answered: Behind a flag · waiting for Faster product search')
  expect(html).toContain('data-marks="sent"')
  // the one its asker has is a line, not a pin
  expect(html).not.toContain('Share the review checklist')
})

test('your own messages: two checks once it reached its Assistant, one while not yet confirmed', () => {
  const [took, typed] = marksMessages()
  expect(text(renderToStaticMarkup(<MessageMarks msg={took!} />))).toBe('Delivered')
  expect(renderToStaticMarkup(<MessageMarks msg={took!} />)).toContain('data-marks="delivered"')
  expect(text(renderToStaticMarkup(<MessageMarks msg={typed!} />))).toBe('Sent')
  // an agent's message, or one with no record, has none
  expect(renderToStaticMarkup(<MessageMarks msg={{ ...took!, who: 'agent' }} />)).toBe('')
  expect(renderToStaticMarkup(<MessageMarks msg={{ id: 'x', who: 'you', text: 'hi' }} />)).toBe('')
})
