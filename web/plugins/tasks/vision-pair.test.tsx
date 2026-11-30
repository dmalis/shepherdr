import { expect, mock, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot, Task } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'

// dmalis/shepherdr#616 (Codex's check): the Accept is for one exact pair. A card held for a change to the vision file
// shows the pair (its head commit and the base commit GitHub diffs it against), and its Accept sends that pair.

mock.module('@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const snap: Snapshot = snapshot()
const kernel = await import('@client/kernel.ts')
mock.module('@client/kernel.ts', () => ({ ...kernel, useSnap: () => snap }))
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

test('its Accept sends the pair the card shows', () => {
  const src = readFileSync(new URL('./client.tsx', import.meta.url), 'utf8')
  expect(src).toContain("attempt({ type: 'accept', task: t.id, ...(t.visionHeld ? { head: t.visionHeld.head, base: t.visionHeld.base } : {}) })")
})
