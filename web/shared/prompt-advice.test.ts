// Layer 11c, #600: a trust, permission or sign-in prompt on screen carries a recommendation for the developer, never
// an answer: words only, read from what the card already knows (the folder it names and whether it is the agent's own).
import { expect, test } from 'bun:test'
import { promptAdvice } from './prompt-advice.ts'
import type { Question } from './types.ts'

const q = (x: Partial<Question>): Question => ({ id: 'q', title: '', kind: 'Question', choices: [], to: '', ...x })
const trust = (x: object = {}) => ({ cli: 'claude', waits: 'Waits', allows: 'Allows', ...x })

test("a trust prompt for the agent's own folder recommends trusting it if the developer started that work", () => {
  expect(promptAdvice(q({ trust: trust({ folder: '/w/shop', matched: '/w/shop' }) }))).toMatch(/^Recommended: trust it .*its own folder/)
})

test('a trust prompt for a folder not matched to the agent, or one not read, recommends trusting it only if known', () => {
  expect(promptAdvice(q({ trust: trust({ folder: '/etc' }) }))).toMatch(/^Recommended: trust it only if you know this folder: Shepherdr couldn’t match it/)
  expect(promptAdvice(q({ trust: trust() }))).toMatch(/^Recommended: trust it only if you know the folder/)
})

test('a permission prompt recommends allowing once only what the developer expected', () => {
  expect(promptAdvice(q({ command: 'git push --force' }))).toMatch(/^Recommended: allow it once only if you expected/)
})

test('a sign-in recommends the account the agent should use, in its own terminal', () => {
  expect(promptAdvice(q({ login: { cli: 'codex', how: 'Run /login' } }))).toMatch(/^Recommended: sign in .* its own terminal/)
})

test('any other question has no recommendation from here (its own agent gives one)', () => {
  expect(promptAdvice(q({ title: 'Which provider?' }))).toBeNull()
  expect(promptAdvice(q({ menu: { id: 'rate-limit', cli: 'codex' } }))).toBeNull()
})

test('a recommendation is never an answer: no question gains a choice or a button from it', () => {
  const p = q({ command: 'rm -rf build', choices: [{ label: 'Yes' }, { label: 'No' }] })
  const before = structuredClone(p)
  promptAdvice(p)
  expect(p).toEqual(before)
})
