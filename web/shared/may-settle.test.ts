// Who may settle a need now (web/shared/may-settle.ts's maySettle): every case in may-settle.cases.json gives the answer it
// names. test/test_may_settle.py plays the same file through shepherdr_task/needs_rule.py, so the two readers agree.
// The expected answers are the file's own, written by hand (docs/specs/layers/10-authority-fan-out-and-wakeups.md).
import { describe, expect, test } from 'bun:test'
import CASES from './may-settle.cases.json'
import { maySettle, type Authority, type SettleCaller, type SettleNeed } from './may-settle.ts'

describe('may_settle, played from its cases', () => {
  for (const [i, c] of CASES.cases.entries()) {
    test(`case ${i + 1}: ${c.note}`, () => {
      expect(maySettle(c.need as SettleNeed, c.caller as SettleCaller, c.authority as Authority)).toEqual(c.expect as ReturnType<typeof maySettle>)
    })
  }
})
