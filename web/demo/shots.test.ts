// The proof-shots helper's list (shots.ts): a bad path is refused before a browser starts, every mistake named at
// once; a good one gets its defaults. The browser side (a missing element, a blank page, a crash) is
// `bun web/demo/shots.ts --self-check`, run in CI's browser job.
import { expect, test } from 'bun:test'
import { addressOf, looksBlank, parseList } from './shots.ts'

test('a good list gets its defaults: four shots a path, the list’s case, / as its address', () => {
  const [a, b] = parseList({ case: 'radar', paths: [{ name: 'radar-shop', url: '?page=radar' }, { name: 'one', case: 'empty', sizes: ['phone'], themes: ['dark'], steps: [{ click: 'text=Pause', on: 'phone' }, { type: 'textarea', text: 'hi' }, { sleep: 200 }, { spaces: true }] }] })
  expect(a).toMatchObject({ name: 'radar-shop', url: '?page=radar', case: 'radar', steps: [], sizes: ['phone', 'desktop'], themes: ['light', 'dark'] })
  expect(b).toMatchObject({ url: '/', case: 'empty', sizes: ['phone'], themes: ['dark'] })
  // a bare array is a list too, and the run's --sizes/--themes are the default
  expect(parseList([{ name: 'x' }], { sizes: ['desktop'], themes: ['light'] })[0]).toMatchObject({ sizes: ['desktop'], themes: ['light'] })
})

test('a bad path is refused, every mistake named with its path and step', () => {
  const bad = () => parseList({ paths: [
    { name: 'ok' },
    { name: 'ok' },
    { name: 'has space' },
    { name: 'steps', steps: [{ click: 'a', wait: 'b' }, { tap: 'x' }, { sleep: 'long' }, { type: 'textarea' }, { click: '' }, { goto: 'http://elsewhere' }, { click: 'a', on: 'tablet' }] },
    { name: 'addr', url: 'http://example.com' },
    { name: 'crop', crop: { x: 1 }, sizes: ['watch'], themes: ['night'] },
    { name: 'extra', clicks: [] },
  ] })
  expect(bad).toThrow(/mistakes/)
  let msg = ''
  try { bad() } catch (e) { msg = (e as Error).message }
  for (const want of [
    'path 2 (ok): a second path with this name',
    'path 3 (has space): needs a name of letters, digits, - and _',
    'path 4 (steps): step 1 needs exactly one of',
    'path 4 (steps): step 2 needs exactly one of',
    'path 4 (steps): step 3: sleep takes milliseconds',
    'path 4 (steps): step 4: type needs its "text"',
    'path 4 (steps): step 5: click takes a string',
    'path 4 (steps): step 6: goto starts with / or ?',
    'path 4 (steps): step 7: on is phone or desktop',
    'path 5 (addr): its url starts with / or ?',
    'path 6 (crop): crop is a selector or { x, y, width, height }',
    'path 6 (crop): sizes are phone and/or desktop',
    'path 6 (crop): themes are light and/or dark',
    'path 7 (extra): unknown key "clicks"',
  ]) expect(msg).toContain(want)
  expect(() => parseList({ paths: [] })).toThrow('no paths')
  expect(() => parseList({ case: 'not a word', paths: [{ name: 'a' }] })).toThrow('not a word')
  expect(() => parseList({ name: 'a' })).toThrow('an array of paths')
})

test('a path opens its case unless its address names one', () => {
  expect(addressOf('http://127.0.0.1:9/', '?place=p:x&page=radar', 'radar')).toBe('http://127.0.0.1:9/?place=p%3Ax&page=radar&case=radar')
  expect(addressOf('http://127.0.0.1:9/', '/?case=empty', 'radar')).toBe('http://127.0.0.1:9/?case=empty')
  expect(addressOf('http://127.0.0.1:9/', '/')).toBe('http://127.0.0.1:9/')
})

test('a picture of one colour, or as good as, is blank; a page of words is not', () => {
  expect(looksBlank({ distinct: 1, top: 1 })).toBe(true)
  expect(looksBlank({ distinct: 40, top: 0.9995 })).toBe(true)
  expect(looksBlank({ distinct: 400, top: 0.93 })).toBe(false)
})
