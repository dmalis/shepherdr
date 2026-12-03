// Core rebuild layer 12: what the page shows of Delivery's record, on the demo's `?case=marks` day (web/demo/marks.ts,
// made from the store's shape through the service's own reader, service/conversations.ts). The rules are web/shared/marks.test.ts's; here, what reaches the screen.
import { expect, test } from 'bun:test'
import type { ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'
import { marksMessages } from '../../demo/marks.ts'
import { mockModule } from '@client/mock-module.ts'
import { withDelivery } from '@shared/marks.ts'

const snap: Snapshot = snapshot('marks')
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap, definePlugin: (p: unknown) => p }))
const { conversationCards, leftOutWords, mineOf } = await import('./client.tsx')
// the views come after the first screen (laterView): drawn here as they are once there
const { AnsweredPins, ConversationLine, MessageMarks } = await import('./views.tsx')
/** what each card of a thread draws: its quiet line, or nothing (a card or a pin draws elsewhere) */
const drawn = (cards: ReturnType<typeof conversationCards>) =>
  cards.filter((c) => c.key !== 'cv:left-out').map((c) => ({ key: c.key, html: renderToStaticMarkup(<ConversationLine {...(c.node as ReactElement<Parameters<typeof ConversationLine>[0]>).props} />) })).filter((c) => c.html)

const SHOP = 'p:mac-mini:shop'
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const thread = { chat: SHOP, place: SHOP, where: 'chat' as const }

test("#shop's chat: one quiet line per conversation that isn't yours to answer, each with its mark; no card, no buttons but the mark", () => {
  const cards = drawn(conversationCards(snap, thread))
  expect(cards.map((c) => c.key)).toEqual(['cv:q-thumbs', 'cv:q-debounce', 'cv:q-button', 'cv:n-deps', 'cv:q-checklist'])
  const html = cards.map((c) => c.html).join('')
  expect(text(html)).toContain('Thumbnails on the product list asked Shepherdr: Which image library should the thumbnails use? · answered: Keep sharp · delivered')
  expect(text(html)).toContain('You answered Share the review checklist: Reviewers only')
  // 11b: a line that waits says why and for whom, from the typed reason; no check before it went out
  expect(text(html)).toContain('Search suggestions as you type asked Shepherdr: Debounce the suggestions by 150 ms or 300 ms? · waiting for Shepherdr, it is working')
  expect(text(html)).toContain('answered: Only on phones · not yet with Reviewer, it is working')
  expect(html).toContain('data-marks="waiting"')
  // the only buttons are the marks, each named by what it says
  const buttons = [...html.matchAll(/<button[^>]*aria-label="([^"]*)"/g)].map((m) => m[1])
  expect(buttons).toEqual(['Delivered. Show each recipient', 'Waiting: it is working. Show each recipient', 'Waiting: it is working. Show each recipient',
    'Not delivered: no agent in that role. Show each recipient', 'Delivered. Show each recipient'])
  // amber only where a look is needed: the answer one recipient hasn't got, the note that couldn't go
  const amber = cards.map((c) => c.html).filter((h) => /^<div class="[^"]*cv-look/.test(h)).map((h) => /data-conversation="([^"]+)"/.exec(h)![1])
  expect(amber).toEqual(['q-button', 'n-deps'])
})

test("a task's own chat shows only the conversations about it", () => {
  const task = snap.tasks.find((t) => t.id === 'SHOP-21')!
  expect(drawn(conversationCards(snap, { ...thread, chat: 'SHOP-21/worker', task })).map((c) => c.key)).toEqual(['cv:q-thumbs'])
})

test('your answered question stays pinned, saying whom it waits for, until its asker has it', () => {
  const html = renderToStaticMarkup(<AnsweredPins thread={thread} />)
  expect(text(html)).toBe('Ship the new search index behind a flag? Answered: Behind a flag · waiting for Faster product search, its own prompt is open')
  expect(html).toContain('data-marks="waiting"')
  // the one its asker has is a line, not a pin
  expect(html).not.toContain('Share the review checklist')
})

test("your own messages, found by their ids in the store's read: two checks once it reached its Assistant, one once typed (never Sent), a clock and why while held", () => {
  const [took, typed, held] = withDelivery(marksMessages().map((msg) => ({ msg })), snap.conversations, SHOP, () => undefined).map((r) => r.msg)
  expect(text(renderToStaticMarkup(<MessageMarks msg={took!} />))).toBe('Delivered')
  expect(renderToStaticMarkup(<MessageMarks msg={took!} />)).toContain('data-marks="delivered"')
  expect(text(renderToStaticMarkup(<MessageMarks msg={typed!} />))).toBe('Not yet confirmed')
  expect(renderToStaticMarkup(<MessageMarks msg={typed!} />)).toContain('data-marks="sent"')
  expect(text(renderToStaticMarkup(<MessageMarks msg={held!} />))).toBe('Waiting: it is working')
  expect(renderToStaticMarkup(<MessageMarks msg={held!} />)).toContain('data-marks="waiting"')
  // an agent's message, or one with no record, has none
  expect(renderToStaticMarkup(<MessageMarks msg={{ ...took!, who: 'agent' }} />)).toBe('')
  expect(renderToStaticMarkup(<MessageMarks msg={{ id: 'x', who: 'you', text: 'hi' }} />)).toBe('')
})

test("a hand-up's conversation shows in each covered task's own chat", () => {
  const h = { ...snap.conversations![0]!, id: 'h', task: 'SHOP-21', tasks: ['SHOP-21', 'SHOP-25'] }
  const task = snap.tasks.find((t) => t.id === 'SHOP-25')!
  expect(mineOf({ ...snap, conversations: [h] }, { place: SHOP, task }).map((c) => c.id)).toEqual(['h'])
})

test("12c: your own chat messages draw no quiet line of their own, and the space's chat says how many older ones the read left out (#634)", () => {
  const cards = conversationCards(snap, thread)
  expect(cards.map((c) => c.key).filter((k) => k.startsWith('cv:chat:'))).toEqual(['cv:chat:mk-1', 'cv:chat:mk-2', 'cv:chat:mk-3'])
  expect(drawn(cards).map((c) => c.key).filter((k) => k.startsWith('cv:chat:'))).toEqual([])
  const left = cards[0]!
  expect(left.key).toBe('cv:left-out')
  expect(text(renderToStaticMarkup(left.node as ReactElement))).toBe('3 older conversations not shown')
  expect(left.at).toBeLessThan(Math.min(...cards.slice(1).map((c) => c.at)))
  expect(leftOutWords(1)).toBe('1 older conversation not shown')
  // 12d: another space's chat says only its own count
  expect(conversationCards({ ...snap, conversationsLeftOut: { 'p:mac-mini:garden': 2 } }, thread).map((c) => c.key)).not.toContain('cv:left-out')
  // a task's own chat: only its conversations, and no count of the machine's
  const task = snap.tasks.find((t) => t.id === 'SHOP-21')!
  expect(conversationCards(snap, { ...thread, chat: 'SHOP-21/worker', task }).map((c) => c.key)).toEqual(['cv:q-thumbs'])
})

test("12d: your message typed long ago and not confirmed says so, with since when and its cause; never Sent nor Not sent", () => {
  const old = Date.now() - 2 * 60 * 60_000
  const msg = { id: 'm', who: 'you', text: 'hi', delivery: { to: ['assistant:shop'], marks: { 'assistant:shop': { state: 'typed', seen: 'not-yet-confirmed', since: old } } } } as unknown as Parameters<typeof MessageMarks>[0]['msg']
  const said = text(renderToStaticMarkup(<MessageMarks msg={msg} />))
  expect(said).toMatch(/^Not yet confirmed since .+, cause unknown$/)
  expect(said).not.toMatch(/\bSent\b|Not sent/)
})
