import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { newsWords } from '../../../core/chat-view.js'
import { attentionOf } from '@shared/attention.ts'
import { TIER_WORDS } from '@shared/needs-words.ts'
import { typedOwn } from '@shared/open-questions.ts'
import { needsCount, statusWord } from '@shared/view.ts'
import type { Snapshot, Task, TypedAsk } from '@shared/types.ts'
import { waitsOnPerson } from '@shared/needs-you.ts'
import { newsRow } from './news.ts'
import { rowTheirs } from './wait-owner.ts'

// dmalis/shepherdr#799: a wait that is the Assistant's (not handed up; late or not, #883) is one collapsed line in its
// chat, never its question laid out with its choices, and never under Needs you. A handed-up one stays the person's card.
const { person: Y, shepherdr: S } = TIER_WORDS
const T0 = Date.now() - 60_000 // needsCount reads the clock: a minute into a 10-minute wait
const said = (text: string, o: Record<string, unknown> = {}) => {
  const w = newsWords({ ref: 'AGEN-11', event: 'waiting', text }, { title: 'Doc links' })
  return { task: 'AGEN-11', ref: 'AGEN-11', event: 'waiting', needs: 'reply', ...w, ...o }
}
// the typed ask's waiting line as shepherdr-task writes it (news.typed_words): its question, then its choices
const TYPED = '"Doc links" is waiting: Open the pull request now, or wait for the docs review? · Choices: Open it / Wait'
// a landing ask as the person saw it (landing.py request(): the title again, then why and how to answer)
const LANDING = `"Doc links" is waiting: "Doc links": review isn't fully green on e96b609 (2 findings left: a test name, a comment). ` +
  'Decide its landing: --land merge, --land merge-follow-up or --land fix, then shepherdr-task answer AGEN-11 --wait bd11 --land <it>. ' +
  'Brief: fix the links in the docs. Findings: the test name says links; the comment is stale. · Choices: Merge / Merge and file a follow-up / One targeted fix'

test("the Assistant's typed ask is one line with no choices on it; its whole question opens under the fold", () => {
  const r = newsRow(said(TYPED), 'the task Doc links')!
  expect(r.label).toBe(`${S} · Open the pull request now, or wait for the docs review?`)
  expect(r.label).not.toContain('Choices')
  expect(r.body).toBe('Open the pull request now, or wait for the docs review? · Choices: Open it / Wait')
  expect(r.one).toBe(true) // kept to one line (assistant-waits.css)
  // a short one opens too: never a row with no chevron
  expect(newsRow(said('"Doc links" is waiting: Merge now?'), 'the task Doc links')).toEqual({ label: `${S} · Merge now?`, body: 'Merge now?', one: true })
})

test("the Assistant's landing ask is a short gist, its title not said again; all its words open under the fold", () => {
  const r = newsRow(said(LANDING), 'the task Doc links')!
  expect(r.label).toBe(`${S} · Review isn't fully green on e96b609`)
  expect(r.body).toContain('Decide its landing')
  expect(r.body).toContain('Choices: Merge / Merge and file a follow-up / One targeted fix')
  // a long one with no clause to cut at ends on a word, marked as cut
  const long = newsRow(said(`"Doc links" is waiting: ${'word '.repeat(60)}`), 'the task Doc links')!
  expect(long.label.length).toBeLessThanOrEqual(S.length + 3 + 81)
  expect(long.label.endsWith('…')).toBe(true)
})

test("a handed-up wait is the person's as today: its words and choices on the row", () => {
  // theirs: needs-you.ts waitsOnPerson, the hand-up's card under Needs you
  expect(newsRow(said(TYPED, { live: true }), 'Doc links', true)).toEqual({ label: `${Y} · Open the pull request now, or wait for the docs review? · Choices: Open it / Wait`, body: '' })
})

const task = (o: Partial<Task> = {}) => ({ id: 'AGEN-11', name: 'Doc links', place: 'agen', status: 'need', ...o }) as Task
const ask: TypedAsk = { id: 'bd11', q: 'Merge?', choices: ['Merge', 'One targeted fix'], first: T0, deadline: T0 + 600_000 } as TypedAsk
const need = { id: 'reply', chat: 'AGEN-11/worker', place: 'agen', task: 'AGEN-11', at: T0, assistantFirst: true as const }
const snap = (t: Task) => ({ places: [{ id: 'agen', name: 'agen', shepherdr: 'running' }], tasks: [t], needs: [need], alerts: [] }) as unknown as Snapshot
const rec = { id: 'bd11', gen: 1, kind: 'reply' as const, first: T0, deadline: T0 + 600_000 }

test("the Assistant's wait is never under Needs you and its typed ask never in the person's questions", () => {
  const t = task({ wait: rec, typedAsk: ask })
  const s = snap(t)
  const a = attentionOf(s, T0 + 60_000).actions.find((x) => x.id === 'wait:bd11')!
  expect(a.owner).toBe('shepherdr')
  expect(a.card).toBeNull()
  expect(needsCount({ ...s, attention: undefined } as Snapshot, 'agen')).toBe(0)
  expect(statusWord({ ...t, action: { owner: 'shepherdr' } } as Task).word).toBe(S)
  expect(typedOwn(s, t, ask, attentionOf(s, T0 + 60_000).actions)).toBe(false)
})

test('a handed-up wait is the card under Needs you, with its choices', () => {
  const t = task({ wait: { ...rec, up: { at: T0 + 1000, what: 'Merge Doc links?', choices: ['Merge', 'Hold'], lead: 'bd11' } }, typedAsk: ask })
  const a = attentionOf(snap(t), T0 + 60_000).actions.find((x) => x.id === 'wait:bd11')!
  expect(a.owner).toBe('you')
  expect(a.card).toBe('handup:bd11')
  expect(a.handUp?.choices).toEqual(['Merge', 'Hold'])
  expect(needsCount(snap(t), 'agen')).toBe(1)
  // past its deadline, with no hand-up, it is late and still the Assistant's (#883)
  expect(attentionOf(snap(task({ wait: rec, typedAsk: ask })), T0 + 600_000).actions.find((x) => x.id === 'wait:bd11')).toMatchObject({ owner: 'shepherdr', late: true })
})

test('the seams in the chat it relies on (client.tsx)', () => {
  const src = readFileSync(new URL('./client.tsx', import.meta.url), 'utf8')
  // the news row is the person's by its own wait, and an Assistant's row is kept to one line
  expect(src).toContain('!!m.news.live && rowTheirs(snap, t.id, m.news.needs))')
  expect(src).toContain("import './assistant-waits.css'")
  expect(src).toContain("kind={row.one ? 'newsone' : 'news'}")
  // QuietRow: its label sits in .ql, its words fold behind a button with aria-expanded
  expect(src).toMatch(/function QuietRow\(\{ icon, label, meta = \[\], body, startOpen = false, kind \}: \{ icon: IconName; label: ReactNode;/)
  expect(src).toContain('<span className="ql">')
  expect(src).toContain("className={cx('fold quiet', kind)} aria-expanded={open}")
})

test("a permission elsewhere on the task keeps its own card; the Assistant's question stays its quiet line", () => {
  // the chat's call site (client.tsx): newsRow(news, title, live && rowTheirs(snap, task, news.needs))
  const perm = { id: 'p1', task: 'AGEN-11', chat: 'AGEN-11/worker', notify: true, at: Date.now() - 1000, what: 'Allow Bash?' }
  const s = { ...snap(task({ wait: rec, typedAsk: ask })), alerts: [perm] } as unknown as Snapshot
  expect(waitsOnPerson(s, 'AGEN-11')).toBe(true) // the task waits on the person: its permission's card
  expect(rowTheirs(s, 'AGEN-11', 'reply')).toBe(false)
  expect(newsRow(said(TYPED, { live: true }), 'the task Doc links', rowTheirs(s, 'AGEN-11', 'reply'))!.label).toBe(`${S} · Open the pull request now, or wait for the docs review?`)
  // a row of the person's own (its agent's prompt) still follows the task
  expect(rowTheirs(s, 'AGEN-11', 'asks')).toBe(true)
  // handed up, the Assistant's question is the person's again
  const up = snap(task({ wait: { ...rec, up: { at: T0 + 1000, what: 'Merge Doc links?', choices: ['Merge', 'Hold'], lead: 'bd11' } }, typedAsk: ask }))
  expect(rowTheirs(up, 'AGEN-11', 'reply')).toBe(true)
  expect(rowTheirs(snap(task({ wait: rec, typedAsk: ask })), 'AGEN-11', 'reply')).toBe(false)
})
