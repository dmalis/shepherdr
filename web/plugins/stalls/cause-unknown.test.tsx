// dmalis/shepherdr#597, end to end: a message shepherdr-task holds with no cause on record, read by the service from its
// stalls file, is a row in Tasks › Now that says "cause unknown" (never a guess), and opens its space's chat
import { expect, test } from 'bun:test'
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { Stalls } from '../../../service/stalls.ts'
import { snapshot } from '../../demo/data.ts'
import { HeldLines } from './client.tsx'

test('a held message with no recorded cause shows as "cause unknown"', async () => {
  const d = mkdtempSync(join(tmpdir(), 'cause-unknown-'))
  mkdirSync(join(d, '.stall-view'))
  const since = Date.now() - 12 * 60_000
  const held = { id: 'held:t12:1:0', kind: 'held', since, what: 'A message for an Assistant', cause: null, space: 'mac-mini/blog' }
  writeFileSync(join(d, '.stall-view', 'stalls.json'), JSON.stringify({ version: 1, at: Date.now(), stalls: {}, waits: { [held.id]: held } }))
  const st = new Stalls(() => true, () => true, null, async () => [], () => d, () => join(d, 'none.json'))
  await st.read()
  const base = snapshot('normal')
  const snap = st.apply({ ...base, stalls: undefined, places: [...(base.places ?? []), { id: 'mac-mini/blog', name: 'blog' } as never] }, [])
  const html = renderToStaticMarkup(<HeldLines snap={snap} place="p:mac-mini:~" />)
  expect(html).toContain('Message held · cause unknown')
  expect(html).toContain('A message for blog’s Assistant')
})
