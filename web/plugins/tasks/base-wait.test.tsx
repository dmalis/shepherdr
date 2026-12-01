import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Task } from '@shared/types.ts'
import { BaseWaitCard, RedMergeCard, UNQUEUE_FAILED_LINE, baseWaitHead } from './base-wait.tsx'

// dmalis/shepherdr#730: a task whose merge waits for its red base branch: its own card, what it waits for, that it
// merges by itself, and the failing run on GitHub; a withdrawal GitHub refused said on it until it's out

const task = (more: Partial<Task> = {}): Task => ({ id: 'SHOP-25', name: 'Search suggestions', place: 'p', status: 'work', state: 'work', ...more }) as Task
const red = { line: 'Waits: main is red since 14:05 (check)', base: 'main', state: 'red' as const, check: 'check', url: 'https://github.com/o/r/actions/runs/9' }

test('its card says why it waits, that it lands by itself, and links the failing run', () => {
  const html = renderToStaticMarkup(<BaseWaitCard t={task({ baseWait: red })} />)
  expect(html).toContain('Main is red since 14:05 (check)')
  expect(html).toContain('It merges by itself once main is green.')
  expect(html).toContain('href="https://github.com/o/r/actions/runs/9"')
  expect(html).toContain('See the failing run (check)')
  expect(html).toContain('data-card="base-wait:SHOP-25"')
  expect(html).toContain('c-red')
  expect(html).not.toContain('merge queue')
})

test('a refused withdrawal shows on the card; an unchecked base has no link and no red', () => {
  const html = renderToStaticMarkup(<BaseWaitCard t={task({ baseWait: red, unqueueFailed: true })} />)
  expect(html).toContain(UNQUEUE_FAILED_LINE)
  const none = renderToStaticMarkup(<BaseWaitCard t={task({ baseWait: { line: "Waits: main's newest commit has no checks yet", base: 'main', state: 'missing' } })} />)
  expect(none).toContain('Main&#x27;s newest commit has no checks yet')
  expect(none).not.toContain('href=')
  expect(none).not.toContain('c-red')
  expect(baseWaitHead('Waits: main is red')).toBe('Main is red')
})

test('no wait, no card', () => {
  expect(renderToStaticMarkup(<BaseWaitCard t={task()} />)).toBe('')
  expect(renderToStaticMarkup(<RedMergeCard t={task()} />)).toBe('')
})

test('merged while main was red: on the person’s Accept, or as main’s fix, with the run that was failing', () => {
  const { line: _, ...was } = red
  const html = renderToStaticMarkup(<RedMergeCard t={task({ status: 'done', redMerge: { ...was, by: 'person' } })} />)
  expect(html).toContain('Merged while main was red, on your Accept')
  expect(html).toContain('href="https://github.com/o/r/actions/runs/9"')
  expect(html).toContain('See the run that was failing (check)')
  expect(html).toContain('data-card="red-merge:SHOP-25"')
  const fix = renderToStaticMarkup(<RedMergeCard t={task({ status: 'done', redMerge: { ...was, by: 'fix' } })} />)
  expect(fix).toContain('Merged while main was red: it’s the fix for main')
  const early = renderToStaticMarkup(<RedMergeCard t={task({ status: 'done', redMerge: { base: 'main', state: 'running', by: 'person' } })} />)
  expect(early).toContain('Merged before main’s newest commit passed its checks, on your Accept')
  expect(early).not.toContain('href=')
})
