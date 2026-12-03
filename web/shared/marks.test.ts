// Core rebuild layer 12 (docs/specs/layers/12-the-page.md): the message marks and the quiet lines, read from Delivery's
// record (each recipient's mark, with what its sender sees of it, `seen`), never worked out on the page. The developer's
// direction on #837: one check when saved and sent, two once every recipient took it into its turn, a tap lists each
// recipient's own, and a message that couldn't be delivered gets a mark of its own with its cause.
import { expect, test } from 'bun:test'
import { HeldCause } from './protocol-gen.ts'
import { causeWords, lineOf, markWords, recipientWords, ticksOf, whyWaits, type PageConversation, type PageMark, type PageMessage } from './marks.ts'

const T = 1_796_290_000_000
const m = (state: PageMark['state'], seen: PageMark['seen'], cause?: string, since = T): PageMark => ({ state, seen, since, ...(cause ? { cause } : {}) })
const msg = (o: Partial<PageMessage> & Pick<PageMessage, 'id' | 'kind' | 'from' | 'to' | 'marks'>): PageMessage => ({ at: T, ...o })
const names: Record<string, string> = { developer: 'You', 'assistant:shop': 'Shepherdr', 'worker:SHOP-2': 'Fix login', 'reviewer:SHOP-2': 'Reviewer', 'worker:SHOP-3': 'Dark mode' }
const name = (a: string) => names[a] ?? a

test('sent: one check once it went out (typed, or a try whose result is lost), never before', () => {
  for (const [state, seen] of [['typed', 'not-yet-confirmed'], ['unknown', 'not-yet-confirmed']] as const) {
    const t = ticksOf(msg({ id: 'a', kind: 'chat', from: 'developer', to: ['worker:SHOP-2'], marks: { 'worker:SHOP-2': m(state, seen) } }))
    expect(t.tick).toBe('sent')
    expect(t.amber).toBe(false)
    expect(markWords(t)).toBe('Sent')
  }
})

test("before it goes out there is no check: Sending while recorded, Waiting with its cause while held (#960's review)", () => {
  const pending = ticksOf(msg({ id: 'a', kind: 'chat', from: 'developer', to: ['worker:SHOP-2'], marks: { 'worker:SHOP-2': m('pending', 'not-yet-confirmed') } }))
  expect(pending.tick).toBe('sending')
  expect(markWords(pending)).toBe('Sending')
  const held = ticksOf(msg({ id: 'a', kind: 'chat', from: 'developer', to: ['worker:SHOP-2'], marks: { 'worker:SHOP-2': m('held', 'not-yet-confirmed', 'working') } }))
  expect(held.tick).toBe('waiting')
  expect(held.amber).toBe(false)
  expect(markWords(held)).toBe('Waiting: it is working')
  expect(whyWaits(held, name)).toBe('Waiting for Fix login, it is working')
  // one gone out and one still held: the message hasn't gone out to all, so no check yet
  const mixed = ticksOf(msg({ id: 'a', kind: 'chat', from: 'developer', to: ['worker:SHOP-2', 'worker:SHOP-3'], marks: { 'worker:SHOP-2': m('typed', 'not-yet-confirmed'), 'worker:SHOP-3': m('held', 'not-yet-confirmed', 'starting') } }))
  expect(mixed.tick).toBe('waiting')
  expect(whyWaits(mixed, name)).toBe('Waiting for Fix login and Dark mode (it is starting)')
})

test('11a: every hold reason reaches the screen in words; 11c: the words come from the typed reason, and an unknown one is still said', () => {
  const said = Object.values(HeldCause).map((c) => causeWords(c))
  for (const [i, c] of Object.values(HeldCause).entries()) expect(said[i]).not.toBe(c)
  expect(new Set(said).size).toBe(said.length)
  expect(causeWords('a-newer-cause')).toBe('a-newer-cause')
  for (const c of Object.values(HeldCause)) {
    const t = ticksOf(msg({ id: 'a', kind: 'note', from: 'assistant:shop', to: ['worker:SHOP-2'], marks: { 'worker:SHOP-2': m('held', 'not-yet-confirmed', c) } }))
    expect(whyWaits(t, name)).toBe(`Waiting for Fix login, ${causeWords(c)}`)
  }
})

test('two checks once the recipient took it into its turn', () => {
  const t = ticksOf(msg({ id: 'a', kind: 'chat', from: 'developer', to: ['worker:SHOP-2'], marks: { 'worker:SHOP-2': m('taken', 'delivered') } }))
  expect(t.tick).toBe('delivered')
  expect(markWords(t)).toBe('Delivered')
})

test('several recipients: two checks only once all of them have it; one still waiting is named, and the line is amber', () => {
  const to = ['worker:SHOP-2', 'reviewer:SHOP-2']
  const some = ticksOf(msg({ id: 'a', kind: 'answer', from: 'developer', to, marks: { 'worker:SHOP-2': m('taken', 'delivered'), 'reviewer:SHOP-2': m('held', 'not-yet-confirmed', 'working') } }))
  expect(some.tick).toBe('waiting')
  expect(some.amber).toBe(true)
  expect(whyWaits(some, name)).toBe('Waiting for Reviewer, it is working')
  expect(some.waiting).toEqual(['reviewer:SHOP-2'])
  const all = ticksOf(msg({ id: 'a', kind: 'answer', from: 'developer', to, marks: { 'worker:SHOP-2': m('taken', 'delivered'), 'reviewer:SHOP-2': m('taken', 'delivered') } }))
  expect(all.tick).toBe('delivered')
  expect(all.amber).toBe(false)
  expect(all.waiting).toEqual([])
})

test("a tap lists each recipient's own mark, in the order the message named them, with its cause and since when", () => {
  const t = ticksOf(msg({ id: 'a', kind: 'answer', from: 'developer', to: ['worker:SHOP-2', 'reviewer:SHOP-2'],
    marks: { 'reviewer:SHOP-2': m('held', 'not-yet-confirmed', 'working', T - 60_000), 'worker:SHOP-2': m('taken', 'delivered') } }))
  expect(t.each.map((e) => e.to)).toEqual(['worker:SHOP-2', 'reviewer:SHOP-2'])
  expect(t.each.map((e) => recipientWords(e, name))).toEqual(['Fix login: delivered', 'Reviewer: waiting, it is working'])
  expect(t.each[1]!.since).toBe(T - 60_000)
})

test("a message that couldn't be delivered gets its own mark, with its cause, never a quiet single check", () => {
  const t = ticksOf(msg({ id: 'a', kind: 'chat', from: 'developer', to: ['worker:SHOP-2', 'reviewer:SHOP-2'],
    marks: { 'worker:SHOP-2': m('taken', 'delivered'), 'reviewer:SHOP-2': m('failed', 'not-delivered', 'no-agent') } }))
  expect(t.tick).toBe('not-delivered')
  expect(t.amber).toBe(true)
  expect(markWords(t)).toBe('Not delivered: no agent in that role')
  expect(recipientWords(t.each[1]!, name)).toBe('Reviewer: not delivered, no agent in that role')
  // with no cause recorded it still says it
  const bare = ticksOf(msg({ id: 'b', kind: 'chat', from: 'developer', to: ['worker:SHOP-2'], marks: { 'worker:SHOP-2': m('failed', 'not-delivered') } }))
  expect(markWords(bare)).toBe('Not delivered')
})

test('withdrawn for everyone: withdrawn; withdrawn for one, the others decide', () => {
  const all = ticksOf(msg({ id: 'a', kind: 'setting', from: 'shepherdr', to: ['worker:SHOP-2'], marks: { 'worker:SHOP-2': m('withdrawn', 'withdrawn') } }))
  expect(all.tick).toBe('withdrawn')
  expect(markWords(all)).toBe('Withdrawn')
  const one = ticksOf(msg({ id: 'a', kind: 'setting', from: 'shepherdr', to: ['worker:SHOP-2', 'worker:SHOP-3'],
    marks: { 'worker:SHOP-2': m('withdrawn', 'withdrawn'), 'worker:SHOP-3': m('taken', 'delivered') } }))
  expect(one.tick).toBe('delivered')
})

test('the mark is read from what Delivery says its sender sees, never from the internal state', () => {
  // a typed mark Delivery reads as delivered (as a later contract might) shows delivered: the page has no table of its own
  const t = ticksOf(msg({ id: 'a', kind: 'chat', from: 'developer', to: ['worker:SHOP-2'], marks: { 'worker:SHOP-2': m('typed', 'delivered') } }))
  expect(t.tick).toBe('delivered')
})

/* ---------- conversations: one quiet line each, the developer's own pinned until its asker has the answer ---------- */

const question = (to: string[], extra: Partial<PageMessage> = {}): PageMessage =>
  msg({ id: 'q1', kind: 'question', from: 'worker:SHOP-2', to, body: 'Which one?', payload: { need: 'decision', title: 'Which library should the login use?',
    options: [{ id: 'keep', label: 'Keep the current one' }, { id: 'new', label: 'Move to the new one' }] },
    marks: Object.fromEntries(to.map((t) => [t, m('taken', 'delivered')])), ...extra })
const answer = (from: string, to: string[], marks: Record<string, PageMark>, payload: Record<string, unknown> = { outcome: 'answered', pick: 'keep' }): PageMessage =>
  msg({ id: 'a1', kind: 'answer', from, to, re: 'q1', payload, marks, at: T + 1000 })
const conv = (state: PageConversation['state'], messages: PageMessage[]): PageConversation => ({ id: 'q1', space: 'shop', state, about: 'Fix login', messages })

test('between agents: one quiet line, who asked whom what, the answer and its mark; no card', () => {
  const c = conv('closed', [question(['assistant:shop']), answer('assistant:shop', ['worker:SHOP-2'], { 'worker:SHOP-2': m('taken', 'delivered') })])
  const l = lineOf(c, name)
  expect(l.show).toBe('line')
  if (l.show !== 'line') return
  expect(l.text).toBe('Fix login asked Shepherdr: Which library should the login use? · answered: Keep the current one · delivered')
  expect(l.amber).toBe(false)
  expect(l.at).toBe(T + 1000)
})

test('between agents, still open: the line says it waits on whom, and is no card', () => {
  const l = lineOf(conv('open', [question(['assistant:shop'], { marks: { 'assistant:shop': m('held', 'not-yet-confirmed', 'starting') } })]), name)
  expect(l.show).toBe('line')
  if (l.show !== 'line') return
  expect(l.text).toBe('Fix login asked Shepherdr: Which library should the login use? · waiting for Shepherdr, it is starting')
  const typed = lineOf(conv('open', [question(['assistant:shop'], { marks: { 'assistant:shop': m('typed', 'not-yet-confirmed') } })]), name)
  expect(typed.show === 'line' && typed.text).toBe('Fix login asked Shepherdr: Which library should the login use? · waiting for Shepherdr · sent')
})

test("between agents, an answer one recipient hasn't got: amber, naming which", () => {
  const c = conv('closed', [question(['assistant:shop']), answer('assistant:shop', ['worker:SHOP-2', 'reviewer:SHOP-2'],
    { 'worker:SHOP-2': m('taken', 'delivered'), 'reviewer:SHOP-2': m('held', 'not-yet-confirmed', 'working') })])
  const l = lineOf(c, name)
  if (l.show !== 'line') throw new Error(l.show)
  expect(l.amber).toBe(true)
  expect(l.text).toBe('Fix login asked Shepherdr: Which library should the login use? · answered: Keep the current one · not yet with Reviewer, it is working')
})

test("a question to the developer, open: it is the developer's card (drawn by its own card), not a line", () => {
  expect(lineOf(conv('open', [question(['developer'])]), name).show).toBe('card')
})

test('answered by the developer, the asker not confirmed yet: the card stays pinned, "Answered: <pick> · waiting for <asker>"', () => {
  const c = conv('closed', [question(['developer']), answer('developer', ['worker:SHOP-2'], { 'worker:SHOP-2': m('typed', 'not-yet-confirmed') })])
  const l = lineOf(c, name)
  expect(l.show).toBe('pinned')
  if (l.show !== 'pinned') return
  expect(l.text).toBe('Answered: Keep the current one · waiting for Fix login')
  expect(l.ticks.tick).toBe('sent')
  // 11b: why it waits and for whom, from the record's typed reason
  const held = lineOf(conv('closed', [question(['developer']), answer('developer', ['worker:SHOP-2'], { 'worker:SHOP-2': m('held', 'not-yet-confirmed', 'prompt-open') })]), name)
  expect(held.show === 'pinned' && held.text).toBe('Answered: Keep the current one · waiting for Fix login, its own prompt is open')
})

test('once the asker has it, the card folds into its quiet line: "You answered <task>: <pick>"', () => {
  const c = conv('closed', [question(['developer']), answer('developer', ['worker:SHOP-2'], { 'worker:SHOP-2': m('taken', 'delivered') })])
  const l = lineOf(c, name)
  expect(l.show).toBe('line')
  if (l.show !== 'line') return
  expect(l.text).toBe('You answered Fix login: Keep the current one')
  expect(l.ticks.tick).toBe('delivered')
})

test("the developer's answer couldn't be delivered: the card stays, amber, with the cause", () => {
  const c = conv('closed', [question(['developer']), answer('developer', ['worker:SHOP-2'], { 'worker:SHOP-2': m('failed', 'not-delivered', 'no-agent') })])
  const l = lineOf(c, name)
  if (l.show !== 'pinned') throw new Error(l.show)
  expect(l.amber).toBe(true)
  expect(l.text).toBe('Answered: Keep the current one · not delivered: no agent in that role')
})

test('answers in words, a many-part answer and no answer needed read as themselves', () => {
  const words = lineOf(conv('closed', [question(['assistant:shop']), answer('assistant:shop', ['worker:SHOP-2'], { 'worker:SHOP-2': m('taken', 'delivered') }, { outcome: 'answered', words: 'Use the one in the lockfile' })]), name)
  expect(words.show === 'line' && words.text).toBe('Fix login asked Shepherdr: Which library should the login use? · answered: Use the one in the lockfile · delivered')
  const none = lineOf(conv('closed', [question(['assistant:shop']), answer('assistant:shop', ['worker:SHOP-2'], { 'worker:SHOP-2': m('taken', 'delivered') }, { outcome: 'no-answer-needed' })]), name)
  expect(none.show === 'line' && none.text).toBe('Fix login asked Shepherdr: Which library should the login use? · no answer needed · delivered')
  const parts = question(['assistant:shop'], { payload: { need: 'decision', title: 'How should sessions be kept?', parts: [
    { id: 'store', title: 'Where?', options: [{ id: 'db', label: 'In the database' }] }, { id: 'ttl', title: 'How long?' }] } })
  const many = lineOf(conv('closed', [parts, answer('assistant:shop', ['worker:SHOP-2'], { 'worker:SHOP-2': m('taken', 'delivered') },
    { outcome: 'answered', parts: [{ part: 'store', pick: 'db' }, { part: 'ttl', words: 'A week' }] })]), name)
  expect(many.show === 'line' && many.text).toBe('Fix login asked Shepherdr: How should sessions be kept? · answered: In the database; A week · delivered')
})

test('a withdrawn question is a line that says so', () => {
  const l = lineOf(conv('withdrawn', [question(['developer'])]), name)
  expect(l.show === 'line' && l.text).toBe('Fix login asked You: Which library should the login use? · withdrawn')
})

test('a message that asks nothing (a note) is one line with its first words and its mark', () => {
  const note = msg({ id: 'n1', kind: 'note', from: 'assistant:shop', to: ['worker:SHOP-2'], body: 'Main moved: rebase before ready.\nDetails follow.', marks: { 'worker:SHOP-2': m('held', 'not-yet-confirmed', 'working') } })
  const l = lineOf({ id: 'n1', space: 'shop', state: 'closed', messages: [note] }, name)
  expect(l.show === 'line' && l.text).toBe('Shepherdr to Fix login: Main moved: rebase before ready. · waiting for Fix login, it is working')
})
