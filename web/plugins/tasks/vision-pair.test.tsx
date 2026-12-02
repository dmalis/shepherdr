import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot, Task } from '@shared/types.ts'
import { acceptPair } from '@shared/vision-changes.ts'
import { acceptCard } from '@shared/landing.ts'
import { snapshot } from '../../demo/data.ts'
import { mockModule } from '@client/mock-module.ts'

// dmalis/shepherdr#616 (Codex's check): the Accept is for one exact pair. A card held for a change to the vision file
// shows the pair (its head commit and the base commit GitHub diffs it against), and its Accept sends that pair.

await mockModule(import.meta, '@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const snap: Snapshot = snapshot()
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap }))
const { ReviewCard } = await import('./client.tsx')

const ready = { id: 'SHOP-9', name: 'Change the vision', place: snap.places[0]!.id, status: 'ready', state: 'ready', created: '', age: '', repo: 'branch', base: 'main', pr: { number: 3, url: 'https://example.com/pr/3' } } as Task
const text = (t: Partial<Task>) => renderToStaticMarkup(<ReviewCard t={{ ...ready, ...t }} ctx="thread" />).replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ')

test('a held card shows the pair its Accept is for, under why it waits', () => {
  const why = 'Waits for your Accept: it changes the project’s vision file.'
  const s = text({ waitsWhy: why, visionHeld: { head: 'a'.repeat(40), base: 'b'.repeat(40) } })
  expect(s).toContain('Accept merges commit aaaaaaa against base bbbbbbb, only while GitHub still shows both.')
  expect(s.indexOf(why)).toBeLessThan(s.indexOf('Accept merges commit'))
  expect(text({ waitsWhy: why })).not.toContain('Accept merges commit')
})

test('acceptPair: the pair a held task shows, and nothing for one not held', () => {
  const p = { head: 'a'.repeat(40), base: 'b'.repeat(40) }
  expect(acceptPair({ visionHeld: p })).toEqual(p)
  expect(acceptPair({})).toEqual({})
})

// Codex's focused check: every Accept sends it (shepherdr-task accepts nothing for a hold without it): the card, the E
// shortcut, voice and the phone alert's Mark as done
const src = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8')
// (#882: acceptCard sends it, with the approval record: approval-record.test.tsx)
test('every Accept path sends the pair the card shows', () => {
  expect(acceptCard({ visionHeld: { head: 'a'.repeat(40), base: 'b'.repeat(40) } })).toEqual({ head: 'a'.repeat(40), base: 'b'.repeat(40) })
  expect(src('./client.tsx')).toContain("run={() => attempt({ type: 'accept', task: t.id, ...acceptCard(t) })}")
  expect(src('./client.tsx')).toContain("void tryAct({ type: 'accept', task: t.id, ...acceptCard(t) }, undefined, onBranch(t) ? 'Merging…' : 'Marking as done…')")
  expect(src('../../../service/voice-tools.ts')).toContain('body = { type: "accept", task: t.id, ...acceptCard(t) }')
  expect(src('../../../service/push.ts')).toContain('accept: { task: t.id, ...acceptCard(t) }')
  expect(src('../../public/sw.js')).toContain("act({ type: 'accept', task: d.accept.task, ...(d.accept.head && d.accept.base ? { head: d.accept.head, base: d.accept.base } : {}),")
  for (const f of ['./client.tsx', '../../../service/voice-tools.ts']) expect(src(f)).not.toMatch(/type: ["']accept["'], task: t\.id \}/)
})
