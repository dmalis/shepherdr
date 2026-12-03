import { afterEach, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot, Task } from '@shared/types.ts'
import { TRIAGE_GROUP_OVER } from '@shared/attention.ts'
import { snapshot } from '../demo/data.ts'

// fork #279: a run of one kind of chat card is one card past 3 (GROUP_OVER, as Android bundles 4 or more notifications
// from one app), whose Show them lists each card as it was: Triage's drafts. dmalis/shepherdr#898: a task is one line
// in a chat, never a card, so reviews waiting and stopped agents are one line each, however many. Hands cards (a step
// on an agent's own screen) stay one by one.

const { getState } = await import('./kernel.ts')
const { GROUP_OVER, GroupCard, GroupSheet } = await import('./card-group.tsx')
const tasksPlugin = (await import('@plugins/tasks/client.tsx')).default
const { handsCards } = await import('@plugins/screens/client.tsx')

;(globalThis as { location?: unknown }).location ??= new URL('http://127.0.0.1/')
afterEach(() => void Object.assign(getState(), { snap: null }))
const text = (html: string) => html.replace(/<wbr\/?>/g, '').replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ')
const src = (f: string) => readFileSync(new URL(f, import.meta.url), 'utf8')

/** the tasks plugin's chat cards, as its setup registers them */
type Cards = (snap: Snapshot, thread: { chat: string; place: string; task?: Task; where: 'chat' }) => { key: string; at?: number; node: unknown }[]
function tasksCards(): Cards {
  const got: Cards[] = []
  const reg = new Proxy({} as Record<string, unknown>, {
    get: (o, k: string) => (k === 'chatCards' ? { push: (c: { cards: Cards }) => got.push(c.cards) } : (o[k] ??= k === 'views' ? {} : []) ),
  })
  tasksPlugin.setup(reg as never)
  return got[0]!
}

const base = () => snapshot('normal') as Snapshot
const ev = (snap: Snapshot) => ({ chat: snap.places.find((p) => p.id === snap.everything)!.chat, place: snap.everything!, where: 'chat' as const })
/** n more tasks in one space, each made from `like` */
function more(snap: Snapshot, n: number, x: Partial<Task>): Snapshot {
  const place = snap.places.find((p) => p.name === 'shop')!.id
  const add = Array.from({ length: n }, (_, i) => ({ ...snap.tasks[0]!, id: `GRP-${i}`, name: `Grouped ${i}`, place, asked: place, archived: false, needsAt: Date.now() - (n - i) * 60_000, ...x }) as Task)
  return { ...snap, tasks: [...snap.tasks, ...add] }
}
const ready = { status: 'ready', state: 'ready', stopped: undefined } as Partial<Task>
const stopped = { status: 'need', state: 'need', stopped: { by: 'error', why: 'its session ended' } } as Partial<Task>
const keys = (cards: { key: string }[], prefix: string) => cards.map((c) => c.key).filter((k) => k.startsWith(prefix) || k === prefix.replace(/:$/, ''))

test('one threshold for every kind: more than 3, as Triage', () => {
  expect(GROUP_OVER).toBe(3)
  expect(TRIAGE_GROUP_OVER).toBe(GROUP_OVER)
})

test('the sheet closes on any move away: another place, pane, task or file in Changes (a link inside it)', () => {
  const s = src('./card-group.tsx')
  for (const f of ['u.at', 'u.pane', 'u.task', 'u.art', 'u.scr?.key', 'u.diff?.src', 'u.diff?.file']) expect(s).toContain(f)
  // with no card left to focus, focus goes to the message box (not on a phone)
  expect(s).toContain('if (!getState().ui.phone) focusBox()')
})

test('reviews waiting for you and stopped agents: one line each however many, never a group card', () => {
  const cards = tasksCards()
  const s0 = { ...base(), tasks: base().tasks.filter((t) => t.status !== 'ready' && (!t.stopped || t.stopped.by === 'you')) }
  const many = more(s0, GROUP_OVER + 2, ready)
  const got = cards(many, ev(many))
  expect(keys(got, 'decision:GRP-').length).toBe(GROUP_OVER + 2)
  expect(got.map((c) => c.key)).not.toContain('reviews')
  // each is a line: its name, what it waits for, no buttons but the line itself
  const one = renderToStaticMarkup(<>{got.find((c) => c.key === 'decision:GRP-0')!.node}</>)
  expect(text(one)).toContain('Task Grouped 0 Waits for you Merge its changes?')
  expect(one.match(/<button/g)!.length).toBe(1)
  const stops = more(s0, GROUP_OVER + 1, stopped)
  const st = cards(stops, ev(stops))
  expect(keys(st, 'stopped:GRP-').length).toBe(GROUP_OVER + 1)
  expect(st.map((c) => c.key)).not.toContain('stops')
})

test('the sheet lists each card as it is in the chat; empty, it says so', () => {
  const html = renderToStaticMarkup(<GroupSheet title="5 wait" note="One by one." items={[{ key: 'a', node: <i>first</i> }, { key: 'b', node: <i>second</i> }]} bulk={<p>Post all</p>} close={() => {}} />)
  expect(text(html)).toContain('5 wait One by one. Post all first second Close')
  expect(text(renderToStaticMarkup(<GroupSheet title="Nothing" items={[]} close={() => {}} />))).toBe(' Nothing Close ')
  // a group card names itself to screen readers by its words, and Show them is its one button
  const card = renderToStaticMarkup(<GroupCard id="x:y" title="4 wait" sub="Why" label="X" sheet={() => null} />)
  expect(card).toContain('aria-labelledby="cgrp-x-y-q"')
  expect(card).toContain('data-ask=""')
  expect(renderToStaticMarkup(<GroupCard id="x" title="4" label="X" sheet={() => null} ask={false} />)).not.toContain('data-ask')
})

test('hands cards stay one by one, however many: each is a step on an agent’s own screen', () => {
  const s0 = base()
  const s = more(s0, 5, { status: 'need', state: 'need' })
  const screens = { ...(s.screens ?? {}) }
  for (const t of s.tasks.filter((x) => x.id.startsWith('GRP-'))) screens[`task:${t.id}`] = { hands: { what: 'Sign in to the shop' } } as never
  const snap = { ...s, screens }
  const got = handsCards(snap, ev(snap) as never).map((c) => c.key).filter((k) => k.startsWith('hands:GRP-'))
  expect(got.length).toBe(5)
})

test('the seams it relies on: tasks as lines, none at screens, Triage on the shared card', () => {
  expect(src('../plugins/tasks/client.tsx')).toContain('reg.chatCards.push({ order: 20, cards: taskCards })')
  expect(src('../plugins/screens/client.tsx')).toContain('reg.chatCards.push({ order: 30, cards: handsCards })')
  const triage = src('../plugins/triage/client.tsx')
  expect(triage).toContain('<GroupCard id={TRIAGE_DRAFTS}')
  expect(triage).toContain('<GroupSheet')
  // upstream's card shape the grouping reads (kernel.ts Registry.chatCards)
  expect(src('./kernel.ts')).toContain('chatCards: { order: number; cards: (snap: Snapshot, thread: Thread) => { key: string; at?: number; past?: boolean; after?: (m: Message) => boolean; node: ReactNode }[] }[]')
})

test('the demo’s ?case=cards: in #shop’s chat, Triage’s drafts are one card; the reviews and stopped agents a line each', async () => {
  const day = snapshot('cards') as Snapshot
  const shop = day.places.find((p) => p.name === 'shop')!
  const th = { chat: shop.chat, place: shop.id, where: 'chat' as const }
  const got = tasksCards()(day, th).map((c) => c.key)
  expect(got.filter((k) => k === 'reviews' || k === 'stops')).toEqual([])
  expect(got.filter((k) => k.startsWith('stopped:')).length).toBeGreaterThan(GROUP_OVER)
  const { triageCards } = await import('@plugins/triage/client.tsx')
  expect(triageCards(day, th).map((c) => c.key)).toContain('triage:drafts')
})
