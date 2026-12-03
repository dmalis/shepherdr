import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot, Task } from '@shared/types.ts'
import { acceptCard, cardArgs, cardOf } from '@shared/landing.ts'
import { redAcceptAction } from '@shared/main-breaks.ts'
import { readyWords } from '@shared/ready-words.ts'
import { snapshot } from '../../demo/data.ts'
import { mockModule } from '@client/mock-module.ts'

// dmalis/shepherdr#882: one approval record decides what a merge lands. A Ready card's words name the branch the record
// says (the one its Accept lands in, even when GitHub retargeted its pull request since it was handed in), and every
// Accept sends the record's commit and branch back, so a card that went stale is refused rather than merging a newer
// commit or into another branch.

await mockModule(import.meta, '@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const snap: Snapshot = snapshot()
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap }))
const { ReviewCard } = await import('./client.tsx')

const head = 'a'.repeat(40)
const ready = { id: 'SHOP-9', name: 'Fix the login', place: snap.places[0]!.id, status: 'ready', state: 'ready', created: '', age: '', repo: 'branch', base: 'main', pr: { number: 3, url: 'https://example.com/pr/3' } } as Task
const text = (t: Partial<Task>) => renderToStaticMarkup(<ReviewCard t={{ ...ready, ...t }} ctx="thread" />).replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ')

test('the card names the branch its Accept lands in: the record’s, not the base it was started on', () => {
  const s = text({ card: { head, into: 'staging' } })
  expect(s).toContain('Merge its changes into staging?')
  expect(s).toContain('Merge into staging')
  expect(s).not.toContain('into main')
  expect(readyWords({ ...ready, card: { head, into: 'staging' } }).go).toBe('Merge into staging')
  // no record yet (an older list): its base, as before
  expect(readyWords(ready).go).toBe('Merge into main')
})

test('every Accept sends the record its card shows', () => {
  expect(acceptCard({ card: { head, into: 'staging' } })).toEqual({ commit: head, into: 'staging' })
  expect(acceptCard({})).toEqual({})
  // with a vision hold's pair, both
  expect(acceptCard({ card: { head, into: 'main' }, visionHeld: { head, base: 'b'.repeat(40) } })).toEqual({ commit: head, into: 'main', head, base: 'b'.repeat(40) })
  const src = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8')
  expect(src('../../public/sw.js')).toContain('...(d.accept.commit && d.accept.into ? { commit: d.accept.commit, into: d.accept.into } : {})')
  expect(src('./client.tsx')).not.toContain('acceptPair(t)')
})

test('the flags it becomes: always from a card, the record only when whole, never one that reads as a flag', () => {
  expect(cardArgs({ commit: head, into: 'release/2.0' })).toEqual(['--card', '--commit', head, '--into', 'release/2.0'])
  expect(cardArgs({ commit: head, into: 'release/café' })).toEqual(['--card', '--commit', head, '--into', 'release/café'])
  // dmalis/shepherdr#923: every name git allows, a non-ASCII space included (only ASCII's space is refused), and a
  // SHA-256 repository's commit
  expect(cardArgs({ commit: head, into: 'release\u00a02.0' })).toEqual(['--card', '--commit', head, '--into', 'release\u00a02.0'])
  expect(cardArgs({ commit: 'c'.repeat(64), into: 'main' })).toEqual(['--card', '--commit', 'c'.repeat(64), '--into', 'main'])
  expect(cardArgs({ commit: head, into: 'a\tb' })).toEqual(['--card'])
  const long = `${'r'.repeat(130)}/${'s'.repeat(130)}`   // git takes a name longer than 255 in all (its parts aren't)
  expect(cardArgs({ commit: head, into: long })).toEqual(['--card', '--commit', head, '--into', long])
  // none whole: still from a card, so shepherdr-task accepts nothing and the card is shown again
  expect(cardArgs({ commit: head })).toEqual(['--card'])
  expect(cardArgs({ commit: 'not a sha', into: 'main' })).toEqual(['--card'])
  expect(cardArgs({ commit: head, into: '--folder' })).toEqual(['--card'])
  expect(cardArgs({ commit: head, into: 'a b' })).toEqual(['--card'])
  expect(cardArgs(null)).toEqual(['--card'])
  expect(cardOf({ head, into: 'main' })).toEqual({ head, into: 'main' })
  expect(cardOf({ head: 7, into: 'main' })).toBeNull()
})

test('layer 8: the red-main card\'s Merge is its own kind, so shepherdr-task reads its commit, branch and holds again', () => {
  const t = { id: 'SHEP-1', baseWait: { line: 'Waits: main is red', base: 'main', state: 'red' as const, accept: { head, words: 'Merges while main is red' } } }
  const sent = redAcceptAction(t, t.baseWait.accept)
  expect(sent).toEqual({ type: 'accept', task: 'SHEP-1', commit: head, into: 'main', redMain: head })
  expect(cardArgs(sent)).toEqual(['--card', '--commit', head, '--into', 'main', '--red-main', head])
  expect(cardArgs({ commit: head, into: 'main', redMain: '--folder' })).toEqual(['--card', '--commit', head, '--into', 'main'])
  expect(cardArgs({ commit: head, into: 'main' })).toEqual(['--card', '--commit', head, '--into', 'main'])   // any other Accept: no red kind
})

test('#882 seam: the key shepherdr-task keeps the record under', () => {
  const py = readFileSync(new URL('../../../mods/tasks/bin/shepherdr_task/landing.py', import.meta.url), 'utf8')
  expect(py).toContain('CARD = "landing_card"')
  expect(readFileSync(new URL('../../../service/model.ts', import.meta.url), 'utf8')).toContain('landing_card: cardOf(task.landing_card)')
})
