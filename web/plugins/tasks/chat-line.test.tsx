import { afterEach, expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot, Task } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'

// dmalis/shepherdr#898: in a chat a task is one line, only when something changed that matters to the developer: what
// changed and what to do. No hand-in card, proof, files or status cards there: the task's record at the top of its page
// holds them, folded, and a decision of the developer's own is pinned with its choices. Read as the developer sees it.

const { getState } = await import('@client/kernel.ts')
const tasksPlugin = (await import('./client.tsx')).default
const { DecisionCard } = await import('./client.tsx')

;(globalThis as { location?: unknown }).location ??= new URL('http://127.0.0.1/')
afterEach(() => void Object.assign(getState(), { snap: null }))
const text = (html: string) => html.replace(/<wbr\/?>/g, '').replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button[^>]*>(.*?)<\/button>/g)].map((m) => text(m[1]!))

type Cards = (snap: Snapshot, thread: { chat: string; place: string; task?: Task; where: 'chat' }) => { key: string; node: unknown }[]
/** what the tasks plugin registers: its chat cards and its views */
function setup() {
  let cards: Cards | null = null
  const views: Record<string, unknown> = {}
  const reg = new Proxy({} as Record<string, unknown>, {
    get: (o, k: string) => (k === 'chatCards' ? { push: (c: { cards: Cards }) => (cards ??= c.cards) } : k === 'views' ? views : (o[k] ??= [])),
  })
  tasksPlugin.setup(reg as never)
  return { cards: cards!, views: views as { taskTop: (p: { task: Task }) => React.ReactNode } }
}
const day = () => snapshot('normal') as Snapshot
const shop = (s: Snapshot) => s.places.find((p) => p.name === 'shop')!
const own = (t: Task) => ({ chat: `${t.id}/worker`, place: t.place, task: t, where: 'chat' as const })
const render = (node: unknown) => renderToStaticMarkup(<>{node as React.ReactNode}</>)

test("the space's chat: a hand-in waiting on the developer is one line that opens the task, nothing else", () => {
  const s = day()
  Object.assign(getState(), { snap: s })
  const got = setup().cards(s, { chat: shop(s).chat, place: shop(s).id, where: 'chat' })
  const line = got.find((c) => c.key === 'decision:SHOP-12')!
  const html = render(line.node)
  expect(text(html)).toBe('Task Faster product search Waits for you Merge its changes into main?')
  // its name and what changed, then the rest wrapping under them inside the chat's column (kind.css, chat-line.css)
  expect(html).toContain('<span class="kline"><span class="knd">')
  // the line is the one button: no Merge, no proof, no files, no summary
  expect(buttons(html)).toHaveLength(1)
  expect(html).not.toContain('Results show in about 80 ms')
  expect(got.some((c) => c.key.startsWith('review:'))).toBe(false)
})

test("a task's own chat: its line says what to do, with the one tap it needs at the end", () => {
  const s = day()
  const t = { ...s.tasks.find((x) => x.id === 'SHOP-12')!, status: 'need', state: 'need', stopped: { by: 'error', why: 'its session ended' }, needsAt: Date.now() } as Task
  const snap = { ...s, tasks: s.tasks.map((x) => (x.id === t.id ? t : x)) }
  Object.assign(getState(), { snap })
  const html = render(setup().cards(snap, own(t)).find((c) => c.key === 'stopped:SHOP-12')!.node)
  expect(text(html)).toBe('Stopped Its session ended. Restart it to carry on. Restart')
  // what changed opens its record; the one tap restarts it
  expect(buttons(html)).toEqual(['Stopped', 'Restart'])
})

test("a task's own chat: a decision's line links to its record, and is where a link to its hand-in lands", () => {
  const s = day()
  Object.assign(getState(), { snap: s })
  const t = s.tasks.find((x) => x.id === 'SHOP-12')!
  const html = render(setup().cards(s, own(t)).find((c) => c.key === 'decision:SHOP-12')!.node)
  expect(buttons(html)).toEqual(['Waits for you'])
  // its name for a screen reader starts with the words it shows, then says where it goes
  expect(html).toMatch(/<button[^>]* aria-label="Waits for you: see its hand-in and status"/)
  // and it is the first thing on the line, before what to do, so the line wraps as words do
  expect(html).toMatch(/<span class="kline"><button[^>]*>Waits for you<\/button><span class="kw">/)
  // Needs you, a push and the Glance link to review:<task>
  expect(html).toContain('data-card="review:SHOP-12"')
})

test("every task line's link lands somewhere: the top of its task's page, with only its status to show too", () => {
  const s = day()
  Object.assign(getState(), { snap: s })
  const t = s.tasks.find((x) => x.id === 'BLOG-6')!
  const { cards, views } = setup()
  const html = render(cards(s, own(t)).find((c) => c.key === 'done:BLOG-6')!.node)
  expect(buttons(html)).toEqual(['Done and merged'])
  const top = render(<views.taskTop task={t} />)
  expect(top).toContain('data-card="record:BLOG-6"')
  // nothing to fold away: no record, only its status
  expect(text(top)).not.toContain('Hand-in and status')
})

test("merged: the task's record still holds what it did and its proof, with no choices left", () => {
  const s = day()
  const t = { ...s.tasks.find((x) => x.id === 'SHOP-12')!, status: 'done', state: 'done', merged: true, doneAt: Date.now() } as Task
  Object.assign(getState(), { snap: { ...s, tasks: s.tasks.map((x) => (x.id === t.id ? t : x)) } })
  Object.assign(getState().ui, { jump: 'record:SHOP-12' })
  try {
    const { views } = setup()
    const top = render(<views.taskTop task={t} />)
    expect(text(top)).toContain('Hand-in and status')
    expect(top).toContain('aria-expanded="true"')
    expect(text(top)).toContain(t.summary!)
    expect(buttons(top)).not.toContain('Merge into main')
    expect(text(top)).not.toContain('Merge its changes into main?')
  } finally {
    Object.assign(getState().ui, { jump: null })
  }
})

test("the task's page: its hand-in is in its record, folded, never in its chat", () => {
  const s = day()
  Object.assign(getState(), { snap: s })
  const t = s.tasks.find((x) => x.id === 'SHOP-12')!
  const { cards, views } = setup()
  expect(cards(s, own(t)).map((c) => c.key)).toEqual(['decision:SHOP-12'])
  const top = render(<views.taskTop task={t} />)
  expect(top).toContain('aria-expanded="false"')
  expect(text(top)).toContain('Hand-in and status')
  expect(text(top)).not.toContain('Merge into main')
  // a task that works with nothing to show has no record
  const working = s.tasks.find((x) => x.status === 'work' && !x.checksWait && !x.baseWait && !x.queueUnsure && !x.reviewerHeld?.length && !x.settings?.onHold)!
  expect(text(render(<views.taskTop task={working} />))).not.toMatch(/Hand-in and status|Status$/)
})

test('a pinned decision: why it waits and its choices, then the way to the whole hand-in', () => {
  const s = day()
  Object.assign(getState(), { snap: s })
  const t = s.tasks.find((x) => x.id === 'SHOP-12')!
  const html = renderToStaticMarkup(<DecisionCard task={t} here={false} />)
  expect(text(html)).toContain('Waits for you to merge it: in this repo, tasks merge only when you say so.')
  expect(buttons(html)).toEqual(['Not now, keep it here', 'Merge into main', 'See its hand-in in Tasks'])
  expect(html).not.toContain('Results show in about 80 ms')
  // in the task's own chat its record is right there: no link
  expect(buttons(renderToStaticMarkup(<DecisionCard task={t} here />))).toEqual(['Not now, keep it here', 'Merge into main'])
})
