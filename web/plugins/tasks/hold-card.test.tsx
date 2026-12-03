import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot, Task } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'
import { holdLines, holdRecommends, holdWords } from '@shared/ready-words.ts'
import { mockModule } from '@client/mock-module.ts'

// dmalis/shepherdr#730: a task its Assistant put On hold (--land hold "<why>") has a card that leads with the hold, as
// a blocked merge does on GitHub and Linear: "On hold: <its first line>", the rest under it, then its choices as the
// decision card's rows (ui-rebuild.md slice 1), the one its why recommends first and marked Recommended. Merge anyway
// is never recommended. Its rows are the person's own taps.

await mockModule(import.meta, '@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const snap: Snapshot = snapshot('more')
// what the card's buttons were given, and what pressing them sends: its Close it asks first (overlay's confirm)
const given: { kind: 'btn' | 'act'; props: any }[] = []
const sent: { how: string; a: any }[] = []
const asked: any[] = []
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap,
  attempt: async (a: any) => { sent.push({ how: 'attempt', a }); return null },
  tryAct: async (a: any) => { sent.push({ how: 'tryAct', a }); return true } }))
await mockModule(import.meta, '@client/overlay.tsx', () => ({ confirm: (o: any) => { asked.push(o) } }))
await mockModule<typeof import('@client/ui.tsx')>(import.meta, '@client/ui.tsx', (real) => ({
  Btn: (p: any) => { given.push({ kind: 'btn', props: p }); return <real.Btn {...p} /> },
  ActBtn: (p: any) => { given.push({ kind: 'act', props: p }); return <real.ActBtn {...p} /> },
}))
const { holdOptions, ReviewCard, TaskLine } = await import('./client.tsx')
const { taskLines } = await import('@shared/chat-lines.ts')

const WHY = 'Its last fix changes the refund rules, and the review didn’t check it.\nThe fix rounds a partial refund down to the cent. I recommend one more review round.'
const held = (why: string, more: Partial<Task['settings']> = {}): Task => ({
  id: 'SHOP-26', name: 'Partial refunds', place: snap.places[0]!.id, status: 'work', state: 'work', created: '', age: '',
  repo: 'branch', worktree: true, branch: 'task/partial-refunds', base: 'main', pr: { number: 219, url: 'https://example.com/pr/219' },
  summary: 'Refunds can now cover part of an order.',
  settings: { base: 'main', onHold: `On hold: ${why.split('\n')[0]}`, onHoldWhy: why, onHoldNext: 'Its card waits for your Accept or close.', ...more },
} as Task)
const html = (t: Task, ctx: 'pin' | 'thread' = 'thread') => renderToStaticMarkup(<ReviewCard t={t} ctx={ctx} />).replace(/&#x27;/g, "'")
const text = (h: string) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')
/** the card's choices in order, its decision card's rows: their words, whether each is marked Recommended, and off */
const buttons = (h: string) => [...h.matchAll(/<button[^>]*class="dc-opt[^"]*"[^>]*>(.*?)<\/button>/g)].map((m) => ({
  label: text(/<span class="dc-l">(.*?)(?:<span class="vh">|<\/span>)/.exec(m[1]!)?.[1] ?? '').trim(), pri: m[1]!.includes('class="dc-rec"'), off: /\sdisabled=""/.test(m[0]) }))

test('the on-hold card leads with the hold and offers the three choices, the recommended first', () => {
  for (const ctx of ['thread', 'pin'] as const) {
    const h = html(held(WHY), ctx)
    const s = text(h)
    // the hold is the question: its first line as the heading (pinned, its row says it: dmalis/shepherdr#898), the
    // rest under it, before what its agent said (pinned: not there, its hand-in is in Tasks)
    if (ctx === 'thread') expect(s).toContain('On hold: its last fix changes the refund rules, and the review didn’t check it')
    expect(s).toContain('The fix rounds a partial refund down to the cent. I recommend one more review round.')
    if (ctx === 'thread') expect(s.indexOf('On hold:')).toBeLessThan(s.indexOf('Refunds can now cover part of an order.'))
    else expect(s).not.toContain('Refunds can now cover part of an order.')
    // not the plain Ready card's question and its Not now
    expect(s).not.toContain('Merge its changes into main?')
    expect(s).not.toContain('Not now, keep it here')
    const b = buttons(h).map((x) => x.label).filter((l) => ['One more review round', 'Merge anyway', 'Close it'].includes(l))
    expect(b).toEqual(['One more review round', 'Merge anyway', 'Close it'])
    expect(buttons(h).find((x) => x.label === 'One more review round')!.pri).toBe(true)
    expect(s).toContain('One more review round , Recommended')
    // each says what it changes: Merge anyway with the hold's risk, Close it keeps the branch and pull request
    expect(s).toContain('Merges it into main as it is, though its last fix changes the refund rules, and the review didn’t check it.')
    expect(s).not.toContain('what holds it stays unsettled')
    expect(s).toContain('Done, not merged: its branch and pull request stay as they are.')
    // and the person's own words to Shepherdr
    expect(s).toContain('Or tell Shepherdr what to do, in your own words')
  }
  // pinned in the tray, flat under its row: the row is its question
  const flat = text(renderToStaticMarkup(<ReviewCard t={held(WHY)} ctx="pin" flat={{ labelledBy: 'r' }} />))
  expect(flat).not.toContain('On hold: its last fix')
  expect(flat).toContain('One more review round')
})

test('a why that recommends closing puts Close it first and recommended', () => {
  const h = html(held('The checkout rework already shows gift cards, so this one isn’t needed.\nI recommend closing it.'))
  const b = buttons(h).filter((x) => ['One more review round', 'Merge anyway', 'Close it'].includes(x.label))
  expect(b.map((x) => x.label)).toEqual(['Close it', 'One more review round', 'Merge anyway'])
  expect(b[0]!.pri).toBe(true)
  expect(b.filter((x) => x.pri)).toHaveLength(1)
})

test('Merge anyway is never recommended, whatever the why says', () => {
  for (const why of [WHY, 'CI is flaky on this branch', 'I recommend merging it: the risk is small', 'Merge it, the review missed nothing', '', 'I recommend closing it']) {
    const t = held(why || 'x')
    if (!why) t.settings = { ...t.settings!, onHoldWhy: undefined, onHold: 'On hold' }
    const b = buttons(html(t))
    const merge = b.find((x) => x.label === 'Merge anyway')
    expect(merge).toBeDefined()
    expect(merge!.pri).toBe(false)
    expect(b.filter((x) => x.pri).length).toBeLessThanOrEqual(1)
    expect(holdWords(t)!.choices.find((c) => c.id === 'merge')!.primary).toBe(false)
    expect(holdWords(t)!.choices[0]!.id).not.toBe('merge')
  }
})

test('nothing recommended: the safe action, one more review round, still leads, untagged', () => {
  const w = holdWords(held('CI is flaky on this branch'))!
  expect(w.choices.map((c) => c.id)).toEqual(['review', 'merge', 'close'])
  expect(w.choices[0]!.primary).toBe(true)
  expect(w.choices.some((c) => c.recommended)).toBe(false)
  expect(w.heading).toBe('On hold: CI is flaky on this branch')
})

test('a round the person already added: the card says so, and nothing to press twice', () => {
  const b = buttons(html(held(WHY, { onHoldRound: true })))
  const review = b.find((x) => x.label === 'Review round added')
  expect(review).toBeDefined()
  expect(review!.off).toBe(true)
  expect(review!.pri).toBe(false)
  expect(b.find((x) => x.label === 'Merge anyway')!.pri).toBe(false)
})

test('two holds differ at a glance in a chat: the task title, then the hold’s first line (its one line, #898)', () => {
  const line = (t: Task) => text(renderToStaticMarkup(<TaskLine t={t} l={taskLines(t, true)[0]!} own={false} />))
  const a = line(held(WHY))
  const b = line({ ...held('The checkout rework already shows gift cards.\nI recommend closing it.'), id: 'SHOP-27', name: 'Gift cards at checkout' })
  expect(a.indexOf('Partial refunds')).toBeLessThan(a.indexOf('On hold: its last fix'))
  expect(b.indexOf('Gift cards at checkout')).toBeLessThan(b.indexOf('On hold: the checkout rework already shows gift cards'))
})

test('the why splits into its first line and the rest; a run-on line leads with its first sentence', () => {
  expect(holdLines('On hold: A. B')).toEqual({ first: 'A', rest: 'B' })
  expect(holdLines('Its fix is unreviewed. It touches refunds.\nMore.')).toEqual({ first: 'its fix is unreviewed', rest: 'It touches refunds.\nMore.' })
  expect(holdLines('CI is red')).toEqual({ first: 'CI is red', rest: '' })
  expect(holdRecommends('I recommend one more review round.')).toBe('review')
  expect(holdRecommends('Recommend: close it, it is superseded')).toBe('close')
  expect(holdRecommends('The review didn’t see it. I recommend closing it.')).toBe('close')
  expect(holdRecommends('CI is flaky')).toBe(null)
})

test('its choices are the decision card’s rows: each the card’s width, what it changes under its words', () => {
  const h = html(held(WHY))
  // a row a choice, its words then its line, its mark before them: one target from edge to edge
  expect(h).toMatch(/<button[^>]*class="dc-opt"[^>]*><span class="dc-mk ring" aria-hidden="true"><\/span><span class="dc-l">One more review round/)
  const css = readFileSync(new URL('../../src/decision-card.css', import.meta.url), 'utf8')
  expect(css).toContain('.dc-opt{display:grid;grid-template-columns:var(--ic) minmax(0,1fr)')
  expect(css).toContain('.dc-c{grid-column:2;')
  expect(readFileSync(new URL('./review-card.css', import.meta.url), 'utf8')).toContain('.card.holdcard>.holdr{white-space:pre-line}')
})

test('the demo’s ?case=more has two hold cards that recommend different things', () => {
  const ts = snap.tasks.filter((t) => t.settings?.onHold)
  expect(ts.map((t) => t.id).sort()).toEqual(['SHOP-26', 'SHOP-27'])
  expect(ts.map((t) => holdWords(t)!.choices[0]!.id).sort()).toEqual(['close', 'review'])
})

test('review blocker 2: only its own recommendation counts, never a word it mentions or a recommendation it denies', () => {
  // a review recommended, though the words mention a duplicate
  expect(holdRecommends('I recommend one more review round to check the duplicate refund')).toBe('review')
  expect(holdWords(held('Refunds may run twice.\nI recommend one more review round to check the duplicate refund.'))!.choices[0]!.id).toBe('review')
  // denied: no recommendation, so the safe action leads, untagged
  for (const why of ['I do not recommend closing it', 'I don’t recommend closing it yet', 'I wouldn’t recommend a review round',
    'Never recommend closing a task with a fix in it', 'I recommend against closing it', 'I recommend not closing it'])
    expect([why, holdRecommends(why)]).toEqual([why, null])
  const w = holdWords(held('The fix touches refunds.\nI do not recommend closing it.'))!
  expect(w.choices[0]!.id).toBe('review')
  expect(w.choices.some((c) => c.recommended)).toBe(false)
  // a word in the why, not in a recommendation, decides nothing
  expect(holdRecommends('It closes a duplicate refund the review didn’t check')).toBe(null)
  expect(holdRecommends('The review missed the rounding')).toBe(null)
  // what it names first, when it names both
  expect(holdRecommends('I recommend closing it rather than another review round')).toBe('close')
  expect(holdRecommends('I suggest one more review round before closing anything')).toBe('review')
  expect(holdRecommends('I recommend closing it as a duplicate of SHOP-12')).toBe('close')
})

test('review blocker 2: Close it asks first, as its menu’s Mark as done does, and closes only on the yes', () => {
  given.length = sent.length = asked.length = 0
  const close = holdOptions(held(WHY), holdWords(held(WHY))!, false, false).find((o) => o.id === 'close')
  expect(close?.pick).toBeDefined()
  expect(close?.run).toBeUndefined()
  close!.pick!()
  expect(sent).toEqual([])   // nothing closed yet: it asks
  expect(asked).toHaveLength(1)
  expect(asked[0].title).toBe('Close “Partial refunds” without merging?')
  expect(asked[0].body).toBe('Done, not merged: its branch and pull request stay as they are.')
  expect(asked[0].ok).toBe('Close it')
  asked[0].run()
  expect(sent).toEqual([{ how: 'tryAct', a: { type: 'close', chat: expect.stringContaining('SHOP-26') } }])
  expect(sent[0]!.a).not.toHaveProperty('force')
})

test('review blocker 4: Merge anyway sends the commit its card showed held, so a newer hand-in is refused', async () => {
  const head = 'e4e59f4a1b2c3d4e5f60718293a4b5c6d7e8f901'
  given.length = sent.length = 0
  const t = held(WHY, { onHoldHead: head, onHoldAt: 1000 })
  const merge = holdOptions(t, holdWords(t)!, false, false).find((o) => o.id === 'accept')
  expect(merge?.run).toBeDefined()
  await merge!.run!()
  expect(sent).toHaveLength(1)
  // layer 8: and the hold it showed, so a hold replaced since at the same commit is refused
  expect(sent[0]!.a).toMatchObject({ type: 'accept', task: 'SHOP-26', onHold: head, onHoldAt: 1000 })
})

test('review blocker 5: Merge anyway names the hold’s own risk: its sentence about merging, else what holds it', () => {
  const line = (why: string) => holdWords(held(why))!.choices.find((c) => c.id === 'merge')!.line
  expect(line('The checkout rework already shows gift cards, so this one isn’t needed.\nMerging both would add a second gift card field to checkout. I recommend closing it.'))
    .toBe('Merges it into main as it is: merging both would add a second gift card field to checkout.')
  expect(line(WHY)).toBe('Merges it into main as it is, though its last fix changes the refund rules, and the review didn’t check it.')
  expect(line('CI is flaky on this branch')).toBe('Merges it into main as it is, though CI is flaky on this branch.')
  for (const why of [WHY, 'CI is flaky on this branch']) expect(line(why)).not.toContain('stays unsettled')
})

test('review blocker 3: a why’s own lines reach the card whole: the first its heading, each other on its own line', () => {
  const h = html(held('Its fix is unreviewed.\nIt rounds refunds down.\nI recommend one more review round.'))
  expect(h).toMatch(/class="s holdr"[^>]*>It rounds refunds down\.\nI recommend one more review round\.</)
})
