// Layer 11c (docs/specs/layers/11-guards-and-prompts.md, "11c"): Copy command on a command the guard held for the
// developer runs it where the agent meant it: its folder and its session, never the session the developer's own
// terminal names. A command its row kept cut, or one whose session wasn't kept, is never offered to paste.
import { expect, test } from 'bun:test'
import { HELD_COMMAND_MAX, heldCopy } from './held-command.ts'

test('the copy carries the session and folder it was held in', () => {
  const got = heldCopy({ command: 'hc server restart', session: 'try-9', folder: '/w/shop' })
  expect(got).toEqual({ text: "cd '/w/shop' && env HC_SESSION='try-9' sh -c 'hc server restart'" })
})

test("a compound command keeps its session for every part, and its quotes survive", () => {
  const got = heldCopy({ command: "hc server stop && echo 'done'", session: 'default', folder: "/w/it's" })
  expect(got).toEqual({ text: `cd '/w/it'\\''s' && env HC_SESSION='default' sh -c 'hc server stop && echo '\\''done'\\'''` })
})

test('with no folder kept it still pins the session', () => {
  expect(heldCopy({ command: 'shepherdr update', session: 'shepherdr' })).toEqual({ text: "env HC_SESSION='shepherdr' sh -c 'shepherdr update'" })
})

test('a cut command says so and offers nothing to paste', () => {
  const got = heldCopy({ command: 'x'.repeat(HELD_COMMAND_MAX), session: 'shepherdr', folder: '/w', cut: true })
  expect('text' in got).toBe(false)
  expect((got as { why: string }).why).toMatch(/cut/i)
  // one longer than the bound, from an older writer, is cut all the same
  expect('text' in heldCopy({ command: 'x'.repeat(HELD_COMMAND_MAX + 1), session: 'shepherdr' })).toBe(false)
})

test("a row with no session kept (11b's) is never pasted where it might mean another session", () => {
  const got = heldCopy({ command: 'hc server restart' })
  expect('text' in got).toBe(false)
  expect((got as { why: string }).why).toMatch(/session/i)
})

test("its bound is the row writer's own", async () => {
  const py = await Bun.file(new URL('../../mods/tasks/bin/shepherdr_task/guard_intent.py', import.meta.url)).text()
  expect(Number(/^HELD_COMMAND_MAX = (\d+)/m.exec(py)?.[1])).toBe(HELD_COMMAND_MAX)
})
