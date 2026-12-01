import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Task } from '@shared/types.ts'
import { HELD_HEAD, HELD_NEXT, ReviewerHeldCard } from './reviewer-held.tsx'

// dmalis/shepherdr#741: a reviewer that waits for the person's word has a card in the task's pane while it works:
// who and why, one line each, and that Shepherdr doesn't start it again on its own. Info only: no button.

const task = (more: Partial<Task> = {}): Task =>
  ({ id: 'SHOP-18', name: 'Product page copy', place: 'p', status: 'work', state: 'work', ...more }) as Task

test('its card names the reviewer and why, with no button', () => {
  const html = renderToStaticMarkup(<ReviewerHeldCard t={task({ reviewerHeld: [{ who: 'Codex', why: 'it ended in an error.' }] })} />)
  expect(html).toContain(HELD_HEAD(1))
  expect(html).toContain('<b>Codex</b>: it ended in an error.')
  expect(html).toContain(HELD_NEXT.replace(/'/g, '&#x27;'))
  expect(html).toContain('data-card="reviewer-held:SHOP-18"')
  expect(html).not.toContain('<button')
})

test('two reviewers, two lines', () => {
  const html = renderToStaticMarkup(
    <ReviewerHeldCard t={task({ reviewerHeld: [{ who: 'Codex', why: 'refused' }, { who: 'Claude Code', why: "can't run here" }] })} />,
  )
  expect(html).toContain(HELD_HEAD(2))
  expect(html.match(/<li>/g)?.length).toBe(2)
})

test('none held, no card', () => {
  expect(renderToStaticMarkup(<ReviewerHeldCard t={task()} />)).toBe('')
  expect(renderToStaticMarkup(<ReviewerHeldCard t={task({ reviewerHeld: [] })} />)).toBe('')
})
