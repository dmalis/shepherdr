import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Task } from '@shared/types.ts'
import { HELD_HEAD, HELD_NEXT, RETRY, ReviewerHeldCard } from './reviewer-held.tsx'

// dmalis/shepherdr#741: a reviewer that waits for the person's word has a card in the task's pane while it works:
// who and why, one line each, and that Shepherdr doesn't start it again on its own. dmalis/shepherdr#775: how an empty
// end ended, and the person's own Try again (one per reviewer when several), never started by Shepherdr itself.

const task = (more: Partial<Task> = {}): Task =>
  ({ id: 'SHOP-18', name: 'Product page copy', place: 'p', status: 'work', state: 'work', ...more }) as Task

test('its card names the reviewer and why, with the person’s Try again', () => {
  const html = renderToStaticMarkup(
    <ReviewerHeldCard t={task({ reviewerHeld: [{ who: 'Codex', why: 'it ended in an error.', agent: 'codex' }] })} />,
  )
  expect(html).toContain(HELD_HEAD(1))
  expect(html).toContain('<b>Codex</b>: it ended in an error.')
  expect(html).toContain(HELD_NEXT.replace(/'/g, '&#x27;'))
  expect(html).toContain('data-card="reviewer-held:SHOP-18"')
  expect(html.match(/<button/g)?.length).toBe(1)
  expect(html).toContain(`>${RETRY(null)}</`)
})

test('an empty end shows how it ended, never "no findings"', () => {
  const html = renderToStaticMarkup(
    <ReviewerHeldCard
      t={task({
        reviewerHeld: [
          { who: 'Claude Code', why: 'it ended with no words', agent: 'claude', exit: 'ran 41 s; Herdr says its terminal had ended (exit code 0)' },
        ],
      })}
    />,
  )
  expect(html).toContain('<span class="rhexit">ran 41 s; Herdr says its terminal had ended (exit code 0).</span>')
  expect(html).not.toMatch(/no findings|passed/i)
})

test('two reviewers, two lines, each its own Try again', () => {
  const html = renderToStaticMarkup(
    <ReviewerHeldCard
      t={task({
        reviewerHeld: [
          { who: 'Codex', why: 'refused', agent: 'codex' },
          { who: 'Claude Code', why: "can't run here", agent: 'claude' },
        ],
      })}
    />,
  )
  expect(html).toContain(HELD_HEAD(2))
  expect(html.match(/<li>/g)?.length).toBe(2)
  expect(html).toContain(`>${RETRY('Codex')}</`)
  expect(html).toContain(`>${RETRY('Claude Code')}</`)
})

test('a reviewer with no CLI id has no button', () => {
  const html = renderToStaticMarkup(<ReviewerHeldCard t={task({ reviewerHeld: [{ who: 'Its reviewer', why: 'refused' }] })} />)
  expect(html).not.toContain('<button')
})

test('none held, no card', () => {
  expect(renderToStaticMarkup(<ReviewerHeldCard t={task()} />)).toBe('')
  expect(renderToStaticMarkup(<ReviewerHeldCard t={task({ reviewerHeld: [] })} />)).toBe('')
})
