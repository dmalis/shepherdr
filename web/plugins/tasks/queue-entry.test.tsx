import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Task } from '@shared/types.ts'
import { QUEUE_ENTRY_HEAD, QUEUE_ENTRY_LINE, QueueEntryCard } from './queue-entry.tsx'

// dmalis/shepherdr#576: an older record's earlier merge queue entry is a card of its own in the task, beside any other
// problem, with one button that says GitHub was checked (shepherdr-task queue-checked)

const task = (more: Partial<Task> = {}): Task =>
  ({ id: 'SHOP-25', name: 'Search suggestions', place: 'p', status: 'work', state: 'work', mergeFailed: 'Checks failing', ...more }) as Task

test('its card says what may still be active, beside a failing check, with one button', () => {
  const html = renderToStaticMarkup(<QueueEntryCard t={task({ queueUnsure: true })} />)
  expect(html).toContain(QUEUE_ENTRY_HEAD)
  expect(html).toContain(QUEUE_ENTRY_LINE.replace(/'/g, '&#x27;'))
  expect(html).toContain('I checked GitHub')
  expect(html).toContain('data-card="queue-entry:SHOP-25"')
})

test('no notice, no card', () => {
  expect(renderToStaticMarkup(<QueueEntryCard t={task()} />)).toBe('')
})
