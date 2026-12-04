// The decision card (docs/specs/ui-rebuild.md, slice 1; docs/design.md, The decision card): what the person reads and
// can press, in each state the review of its first round found missing. Made-up questions.
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Question } from '@shared/types.ts'
import { mockModule } from '@client/mock-module.ts'

await mockModule(import.meta, '@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t }))
;(globalThis as { location?: unknown }).location ??= new URL('http://127.0.0.1/')
const { DecisionCard, DecisionRow } = await import('./decision-card.tsx')
const { QuestionCard } = await import('@plugins/chat/cards.tsx')

const html = (n: React.ReactNode) => renderToStaticMarkup(<>{n}</>)
const words = (h: string) => h.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim()
const flat = { labelledBy: 'row' }

test('under its pinned bar row a later step of several shows its own question and step; the first leaves the question to the row', () => {
  const second = html(<DecisionCard id="q" kind="question" flat={{ ...flat, showTitle: true }} step="2 of 2" title="Which sizes?" options={[{ id: 's', label: 'S' }, { id: 'm', label: 'M' }]} />)
  expect(words(second)).toContain('2 of 2 Which sizes? S M')
  // named by its own question now, not the row's (the first step's)
  expect(second).toMatch(/aria-labelledby="[^"]*q"/)
  expect(second).not.toContain('aria-labelledby="row"')
  const first = html(<DecisionCard id="q" kind="question" flat={flat} step="1 of 2" title="Which color?" options={[{ id: 'r', label: 'Red' }]} />)
  expect(words(first)).toContain('1 of 2')
  expect(words(first)).not.toContain('Which color?')
  expect(first).toContain('aria-labelledby="row"')
})

test('a question of several opened on the pinned bar starts at its first step, its step said', () => {
  const q = { id: 'q-parts', title: '', kind: 'Question', choices: [], parts: [
    { title: 'Which color?', choices: [{ label: 'Red' }, { label: 'Blue' }] },
    { title: 'Which sizes?', choices: [{ label: 'S' }, { label: 'M' }], multi: true },
  ] } as unknown as Question
  const h = words(html(<QuestionCard q={q} chat="t/worker" flat={flat} />))
  expect(h).toContain('1 of 2')
  expect(h).toContain('Red')
  expect(h).not.toContain('Which sizes?')
})

test('its machine out of reach: the question, why and choices stay readable, and nothing can be pressed', () => {
  const q = { id: 'q-down', title: 'Deploy now?', why: 'The release window closes at five.', kind: 'Question', choices: [{ label: 'Ship it' }, { label: 'Wait' }], other: true } as unknown as Question
  const h = html(<QuestionCard q={q} chat="t/worker" flat={flat} down="vm" />)
  expect(words(h)).toContain('Can’t reach vm: this waits until the link is back')
  expect(words(h)).toContain('The release window closes at five.')
  expect(words(h)).toContain('Ship it')
  expect(words(h)).toContain('Wait')
  expect(h).not.toContain('<button')
})

test('a prompt only its terminal answers, its machine out of reach: no way to the terminal, and it says why', () => {
  const q = { id: 'scr-1', title: 'Allow this folder?', kind: 'Question', choices: [{ label: 'Yes' }, { label: 'No' }] } as unknown as Question
  const h = html(<QuestionCard q={q} chat="t/worker" down="vm" />)
  expect(words(h)).toContain('Can’t reach vm: this waits until the link is back')
  expect(h).not.toContain('Answer in the terminal')
  expect(h).not.toContain('<button')
})

test('a card being sent is never marked busy as a whole, so its status words are read out as they change', () => {
  const h = html(<DecisionCard id="q" kind="question" title="Deploy now?" options={[{ id: 'a', label: 'Ship it', going: true }]} />)
  expect(h).not.toMatch(/<section[^>]*aria-busy/)
  expect(h).toContain('<span class="vh" role="status">Ship it: Sending…</span>')
})

test('a folded row with no time it waited from shows its question alone, never a stray 0', () => {
  const h = html(<DecisionRow kind="hand-in" title="On hold: its last fix changes the refund rules" since={0} open={false} toggle={() => {}} />)
  expect(words(h)).toBe('On hold: its last fix changes the refund rules')
  expect(h).not.toContain('dc-rw')
})
