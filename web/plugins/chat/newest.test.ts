import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { JUMP_PAD, isOffEnd, jumpBy, newSince, onEnd, pillOf, setOffEnd, toEnd } from './newest.ts'

const r = (id: string, mine = false) => ({ id, mine })

test('counts what came after you left the end, not what you sent', () => {
  expect(newSince([r('a'), r('b'), r('c'), r('d', true), r('e')], 'b')).toBe(2)
  expect(newSince([r('a'), r('b')], 'b')).toBe(0)
})

test('earlier pages loading at the top change nothing; an unknown or no mark counts none', () => {
  expect(newSince([r('x'), r('y'), r('a'), r('b'), r('c')], 'b')).toBe(1)
  expect(newSince([r('a')], 'gone')).toBe(0)
  expect(newSince([r('a')], null)).toBe(0)
})

test('End goes to the open chat only while it is away from its end', () => {
  let went = 0
  const off = onEnd('c1', () => went++)
  expect(isOffEnd('c1')).toBe(false)
  setOffEnd('c1', { count: 3 })
  expect(isOffEnd('c1')).toBe(true)
  expect(toEnd('c1')).toBe(true)
  expect(went).toBe(1)
  expect(toEnd('c2')).toBe(false)
  off()
  expect(toEnd('c1')).toBe(false)
  setOffEnd('c1', null)
  expect(isOffEnd('c1')).toBe(false)
})

// Feedback 41a72cfa85: a Needs you card opened on a phone kept its answer buttons below the fold, under the pill
test('a jumped-to card that fits is centred; a taller one shows its end, where its buttons are', () => {
  const view = { top: 100, height: 600 }
  // fits: its middle at the view's middle
  expect(jumpBy({ top: 900, height: 200 }, view)).toBe(900 - 100 + (200 - 600) / 2)
  // taller than the view: its bottom JUMP_PAD above the view's bottom, its top cut off instead
  const tall = { top: 900, height: 1000 }
  const by = jumpBy(tall, view)
  expect(tall.top - by + tall.height).toBe(view.top + view.height - JUMP_PAD)
  // a card just short of the view but taller than it less the pad: its end still clears the pad
  const near = { top: 900, height: 590 }
  expect(near.top - jumpBy(near, view) + near.height).toBeLessThanOrEqual(view.top + view.height - JUMP_PAD)
})

test('the questions-below pill hides while a jumped-to card is highlighted; the plain ↓ stays', () => {
  expect(pillOf({ count: 0, asks: 1 }, false, false)).toBe('asks')
  expect(pillOf({ count: 0, asks: 1 }, false, true)).toBeNull()
  expect(pillOf({ count: 2 }, false, true)).toBe('end')
  expect(pillOf({ count: 0, asks: 1 }, true, false)).toBe('end')
  expect(pillOf(null, false, false)).toBeNull()
})

test('the room under a jumped-to card clears the pill over the chat foot', () => {
  const css = readFileSync(new URL('../../src/ds.css', import.meta.url), 'utf8')
  const toend = /\.toend\{[^}]*\}/.exec(css)![0]
  const height = Number(/height:(\d+)px/.exec(toend)![1])
  const above = Number(/bottom:calc\(100% \+ (\d+)px\)/.exec(toend)![1])
  expect(JUMP_PAD).toBeGreaterThan(height + above)
})
