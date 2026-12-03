import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot, Task } from '@shared/types.ts'
import { doneWords } from '@shared/view.ts'
import { snapshot } from '../../demo/data.ts'
import { LATER, readyWords } from '@shared/ready-words.ts'
import { mockModule } from '@client/mock-module.ts'

// dmalis/shepherdr#29: a card that waits for the person starts with the decision in plain words and says why it waits;
// each button names what it does. A task that changed nothing reads "Close, nothing changes", never a merge.

await mockModule(import.meta, '@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const snap: Snapshot = snapshot()
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap }))
const { ReviewCard, TaskLine } = await import('./client.tsx')
const { taskLines } = await import('@shared/chat-lines.ts')

const ready = { id: 'SHOP-9', name: 'Check the coupon bug', place: snap.places[0]!.id, status: 'ready', state: 'ready', created: '', age: '' } as Task
// pinned, as the chat's tray opens it: flat under its row, which says the question
const text = (t: Partial<Task>, ctx: 'pin' | 'thread' = 'thread') => renderToStaticMarkup(<ReviewCard t={{ ...ready, ...t }} ctx={ctx} {...(ctx === 'pin' ? { flat: { labelledBy: 'r' } } : {})} />).replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ')

test('nothing to merge: the decision is to close it, and the button says nothing changes', () => {
  const why = 'Waits for you to close it: it has nothing to merge, and in this repo tasks finish only when you say so.'
  for (const ctx of ['thread', 'pin'] as const) {
    const s = text({ repo: 'branch', base: 'main', nothingToMerge: true, summary: 'Already fixed upstream.', waitsWhy: why }, ctx)
    // pinned (dmalis/shepherdr#898), the question is its row's and what its agent said is in Tasks
    if (ctx === 'pin') {
      expect(s).not.toContain('Close it?')
      expect(s).not.toContain('Already fixed upstream.')
    } else expect(s).toContain("This task changed nothing, so there's nothing to merge. Close it?")
    expect(s).toContain(why)
    expect(s).toContain('Close, nothing changes')
    expect(s).toContain(LATER)
    expect(s).not.toContain('merge Not')
    expect(s).not.toContain('Merge into')
    // the decision comes before what its agent said
    if (ctx === 'thread') expect(s.indexOf('Close it?')).toBeLessThan(s.indexOf('Already fixed upstream.'))
  }
})

// dmalis/shepherdr#861: what the main button does, as a fact, for readers that aren't the card (the end-to-end runner)
test('what the Accept does: merges a branch, closes a task that changed nothing, marks done one in the folder', () => {
  expect(readyWords({ ...ready, repo: 'branch', branch: 'task/x' }).does).toBe('merge')
  expect(readyWords({ ...ready, repo: 'branch', nothingToMerge: true }).does).toBe('close')
  expect(readyWords({ ...ready, repo: 'branch', nothingToMerge: true, leftFiles: ['x.txt'] }).does).toBe('close')
  expect(readyWords({ ...ready, repo: 'folder' }).does).toBe('done')
})

test('on a branch: the button merges into its base, by name', () => {
  const s = text({ repo: 'branch', base: 'main', pr: { number: 3, url: 'https://example.com/pr/3' }, summary: 'Faster search.' })
  expect(s).toContain('Merge its changes into main?')
  expect(s).toContain('Merge into main')
  expect(s).not.toContain('Mark as done and merge')
})

test('in the folder itself, or no repo: mark it as done', () => {
  expect(readyWords({ ...ready, repo: 'folder' }).go).toBe('Mark as done')
  expect(readyWords({ ...ready }).ask).toBe('It is finished. Mark it as done?')
})

test('closed by its Merge setting: one quiet line with what it found', () => {
  // its one line in a chat (dmalis/shepherdr#898): its kind and name, then its state and what it found, wrapping as words do
  const t = { ...ready, status: 'done', state: 'done', repo: 'branch', nothingToMerge: true, closedAlone: true, summary: 'Already fixed upstream.', doneAt: Date.now() } as Task
  const html = renderToStaticMarkup(<TaskLine t={t} l={taskLines(t, false)[0]!} own={false} />)
  const s = html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')
  // "Task · Check the coupon bug · Done · nothing to merge" (the · are drawn by kind.css)
  expect(s).toContain('Task Check the coupon bug Done nothing to merge')
  expect(s).toContain('Already fixed upstream.')
  expect(s).not.toContain('Close, nothing changes')
  expect(doneWords({ ...ready, repo: 'branch', nothingToMerge: true })).toBe('Done · nothing to merge')
  // Fix: phone card buttons fit: "Done" stays with the name; what it found wraps after it, never cut short
  expect(html).toContain('<span class="ks">Done</span></span><span class="kw">nothing to merge · Already fixed upstream.')
  expect(html).not.toContain('class="kx"')
})

test('new files left uncommitted: the card says closing deletes them', () => {
  const s = text({ repo: 'branch', nothingToMerge: true, leftFiles: ['research.md'], waitsWhy: "Waits for you to close it: closing deletes the new files it left and didn't commit (research.md)." })
  expect(s).toContain("left new files it didn't commit. Close it and delete them?")
  expect(s).toContain('Close, delete its files')
  expect(s).not.toContain('Close, nothing changes')
})

// fork UI 15 (dmalis/shepherdr#184): the why line is a sentence naming the card's own action, never a setting's name
// and value; on a phone or in a narrow card its buttons share the card's width, the primary last (review-card.css).
test('the why line says what waits on you, right under the question', () => {
  const why = 'Waits for you to merge it: in this repo, tasks merge only when you say so.'
  const s = text({ repo: 'branch', base: 'main', summary: 'Faster search.', waitsWhy: why })
  expect(s.indexOf('Merge its changes into main?')).toBeLessThan(s.indexOf(why))
  expect(s.indexOf(why)).toBeLessThan(s.indexOf('Faster search.'))
  // the demo's cards speak the new way: no line a setting's name and value
  for (const t of snap.tasks.filter((x) => x.waitsWhy)) {
    expect(t.waitsWhy).toStartWith('Waits for you to ')
    expect(t.waitsWhy).not.toContain(' is When I mark it as done')
  }
})

test('its buttons: Not now first, the primary last, in a card that can share its width', () => {
  const html = renderToStaticMarkup(<ReviewCard t={{ ...ready, repo: 'branch', base: 'main', summary: 'x' }} ctx="thread" />)
  expect(html).toContain('class="card rvcard"')
  const acts = html.slice(html.indexOf('class="acts"'))
  expect(acts.indexOf(LATER)).toBeLessThan(acts.indexOf('Merge into main'))
  const css = readFileSync(new URL('./review-card.css', import.meta.url), 'utf8')
  expect(css).toContain('.card.rvcard{container:rvcard/inline-size}')
  expect(css).toContain('.app.phone .card.rvcard>.acts>.btn{flex:1 1 0;min-width:fit-content')
  expect(css).toContain('@container rvcard (max-width:420px)')
  expect(readFileSync(new URL('./client.tsx', import.meta.url), 'utf8')).toContain("import './review-card.css'")
})
