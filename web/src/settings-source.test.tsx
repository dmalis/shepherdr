// Layer 3c: with Everywhere's rebuild.effective_settings on, every row in Settings › Tasks names where its value comes
// from (config.*.from, the one Python read): Set here (and Reset on a repo or a space), From Everywhere, From this
// machine's older setting, or Default. Off, the rows are as before (Own's old words).
import { expect, test } from 'bun:test'
import type { Config } from '@shared/types.ts'

const { sourceLine } = await import('./settings-source.tsx')

const cfg = (allFrom?: Record<string, string>, repoFrom?: Record<string, string>) =>
  ({ all: { from: allFrom }, spaces: {}, repos: [{ key: '/r/shop', from: repoFrom }] }) as unknown as Config

test('Everything: Set here or Default, never Reset beside it', () => {
  const c = cfg({ merge: 'everywhere', proof: 'default' })
  expect(sourceLine(c, 'all', 'merge')).toEqual({ words: 'Set here', reset: false })
  expect(sourceLine(c, 'all', 'proof')).toEqual({ words: 'Default', reset: false })
})

test('a repo: Set here with Reset, From Everywhere, the older machine setting, or Default', () => {
  const c = cfg({ merge: 'everywhere' }, { merge: 'everywhere', proof: 'project', must_fix: 'legacy', decides: 'default' })
  expect(sourceLine(c, 'repo:/r/shop', 'proof')).toEqual({ words: 'Set here', reset: true })
  expect(sourceLine(c, 'repo:/r/shop', 'merge')).toEqual({ words: 'From Everywhere', reset: false })
  expect(sourceLine(c, 'repo:/r/shop', 'must_fix')).toEqual({ words: 'From this machine’s older setting', reset: false })
  expect(sourceLine(c, 'repo:/r/shop', 'decides')).toEqual({ words: 'Default', reset: false })
})

test('the switch off: no source line, the old words stay', () => {
  expect(sourceLine(cfg(undefined, undefined), 'repo:/r/shop', 'merge')).toBeNull()
  expect(sourceLine(null, 'all', 'merge')).toBeNull()
})
