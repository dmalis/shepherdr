import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot, Task } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'
import { holdLines, holdRecommends, holdWords } from '@shared/ready-words.ts'
import { mockModule } from '@client/mock-module.ts'

// dmalis/shepherdr#730: a task its Assistant put On hold (--land hold "<why>") has a card that leads with the hold, as
// a blocked merge does on GitHub and Linear: "On hold: <its first line>", the rest under it, then its choices, the one
// its why recommends first and primary. Merge anyway is never primary. Its buttons are the person's own taps.

await mockModule(import.meta, '@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const snap: Snapshot = snapshot('more')
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap }))
const { ReviewCard } = await import('./client.tsx')

const WHY = 'Its last fix changes the refund rules, and the review didn’t check it.\nThe fix rounds a partial refund down to the cent. I recommend one more review round.'
const held = (why: string, more: Partial<Task['settings']> = {}): Task => ({
  id: 'SHOP-26', name: 'Partial refunds', place: snap.places[0]!.id, status: 'work', state: 'work', created: '', age: '',
  repo: 'branch', worktree: true, branch: 'task/partial-refunds', base: 'main', pr: { number: 219, url: 'https://example.com/pr/219' },
  summary: 'Refunds can now cover part of an order.',
  settings: { base: 'main', onHold: `On hold: ${why.split('\n')[0]}`, onHoldWhy: why, onHoldNext: 'Its card waits for your Accept or close.', ...more },
} as Task)
const html = (t: Task, ctx: 'chat' | 'thread' = 'thread') => renderToStaticMarkup(<ReviewCard t={t} ctx={ctx} />).replace(/&#x27;/g, "'")
const text = (h: string) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')
/** the card's buttons in order: their words, and whether each is the primary */
const buttons = (h: string) => [...h.matchAll(/<button[^>]*class="(btn[^"]*)"[^>]*>(.*?)<\/button>/g)].map((m) => ({ label: text(m[2]!).trim(), pri: /\bpri\b/.test(m[1]!), off: /\sdisabled=""/.test(m[0]) }))

test('the on-hold card leads with the hold and offers the three choices, the recommended first', () => {
  for (const ctx of ['thread', 'chat'] as const) {
    const h = html(held(WHY), ctx)
    const s = text(h)
    // the hold is the question: its first line as the heading, the rest under it, before what its agent said
    expect(s).toContain('On hold: its last fix changes the refund rules, and the review didn’t check it')
    expect(s).toContain('The fix rounds a partial refund down to the cent. I recommend one more review round.')
    expect(s.indexOf('On hold:')).toBeLessThan(s.indexOf('Refunds can now cover part of an order.'))
    // not the plain Ready card's question and its Not now
    expect(s).not.toContain('Merge its changes into main?')
    expect(s).not.toContain('Not now, keep it here')
    const b = buttons(h).map((x) => x.label).filter((l) => ['One more review round', 'Merge anyway', 'Close it'].includes(l))
    expect(b).toEqual(['One more review round', 'Merge anyway', 'Close it'])
    expect(buttons(h).find((x) => x.label === 'One more review round')!.pri).toBe(true)
    expect(s).toContain('Recommended.')
    // each says what it changes: Merge anyway with the hold's risk, Close it keeps the branch and pull request
    expect(s).toContain('Merges it into main as it is: what holds it stays unsettled.')
    expect(s).toContain('Done, not merged: its branch and pull request stay as they are.')
    // and the person's own words to Shepherdr
    expect(s).toContain('Or tell Shepherdr what to do, in your own words')
  }
})

test('a why that recommends closing puts Close it first and primary', () => {
  const h = html(held('The checkout rework already shows gift cards, so this one isn’t needed.\nI recommend closing it.'))
  const b = buttons(h).filter((x) => ['One more review round', 'Merge anyway', 'Close it'].includes(x.label))
  expect(b.map((x) => x.label)).toEqual(['Close it', 'One more review round', 'Merge anyway'])
  expect(b[0]!.pri).toBe(true)
  expect(b.filter((x) => x.pri)).toHaveLength(1)
})

test('Merge anyway is never primary, whatever the why says', () => {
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

test('two hold cards differ at a glance: the task title, then the hold’s first line', () => {
  const a = text(html(held(WHY), 'chat'))
  const b = text(html({ ...held('The checkout rework already shows gift cards.\nI recommend closing it.'), id: 'SHOP-27', name: 'Gift cards at checkout' }, 'chat'))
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

test('its choices sit beside their lines on a wide card, under them on a narrow one or a phone', () => {
  const css = readFileSync(new URL('./review-card.css', import.meta.url), 'utf8')
  expect(css).toContain('.holdch{list-style:none')
  expect(css).toMatch(/@container rvcard \(max-width:420px\)\{[^@]*\.holdch\{grid-template-columns:minmax\(0,1fr\)/)
  expect(css).toContain('.app.phone .holdch{grid-template-columns:minmax(0,1fr)')
  expect(css).toContain('.card.holdcard>.holdr{white-space:pre-line}')
})

test('the demo’s ?case=more has two hold cards that recommend different things', () => {
  const ts = snap.tasks.filter((t) => t.settings?.onHold)
  expect(ts.map((t) => t.id).sort()).toEqual(['SHOP-26', 'SHOP-27'])
  expect(ts.map((t) => holdWords(t)!.choices[0]!.id).sort()).toEqual(['close', 'review'])
})
