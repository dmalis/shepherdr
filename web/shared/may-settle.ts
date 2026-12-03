// may_settle, Needs' second read (docs/specs/layers/10-authority-fan-out-and-wakeups.md; deep-modules.md, "The
// module"): who may settle a need now, the Needs table's second column (needs-rule.json's `settle`). Its own file so
// that it alone compares positions through the contract's generated enums; needs.ts's rule gives the row.
// mods/tasks/bin/shepherdr_task/needs_rule.py is the same in Python; both play may-settle.cases.json alike.
import RULE from './needs-rule.json'
import type { BanRisk, NotGreen } from './landing.ts'
import type { Decides } from './decides.ts'
import { rule, type RuleFacts } from './needs.ts'
import { Position } from './protocol-gen.ts'
import { declaredChoice } from './settings-schema.ts'

/** a position that may settle a need (kinds.json's positions) */
export type Settler = typeof Position.DEVELOPER | typeof Position.ASSISTANT
/** why a caller may not settle a need (docs/specs/layers/10-authority-fan-out-and-wakeups.md, may_settle) */
export type NotYours = 'staff' | 'shepherdr' | 'other-space' | 'developer-only' | 'who-decides'
/** the need's facts the second column reads, and its space's id */
export type SettleNeed = Pick<RuleFacts, 'source' | 'hold' | 'up' | 'decision'> & { space: string }
/** the caller check's answer: its position, and an Assistant's space */
export interface SettleCaller { position: Exclude<Position, typeof Position.TOPIC>; space?: string }
/** the authority keys as they are at that moment, by their settings keys; one left out reads as its default */
export type Authority = Partial<Record<(typeof RULE.authority)[number], unknown>>
const SETTLE = RULE.settle as unknown as Record<'1' | '3' | '4', Settler[]>
const BY_SOURCE = RULE.settle.sources as unknown as Partial<Record<string, Settler[]>>

/**
 * may_settle: who may settle a need now, the table's second column. Worked out from the authority keys passed in, at
 * the moment it is asked, never stored when the need was raised, so a switch changed while it is open holds from then.
 * Moving up never changes it: the row the need would have without its `up` decides. The developer may always settle
 * a need; staff and Shepherdr never; an Assistant only its own space's (by id), and only where its row lets it.
 */
export function maySettle(need: SettleNeed, caller: SettleCaller, authority: Authority): { may: boolean; who: Settler[]; because: NotYours | null } {
  const facts: RuleFacts = { source: need.source, hold: need.hold, decision: need.decision,
    decides: declaredChoice('tasks.decides', authority['tasks.decides']) as Decides | undefined,
    banRisk: declaredChoice('tasks.ban_risk', authority['tasks.ban_risk']) as BanRisk | undefined,
    reviewNotGreen: declaredChoice('tasks.review_not_green', authority['tasks.review_not_green']) as NotGreen | undefined }
  const row = rule(facts)?.row ?? 4
  // a hand-up's card: its kind says who answers it, whatever its row (each question it covers keeps its own right)
  const own = BY_SOURCE[need.source]
  const who = own ?? SETTLE[String(row === 2 ? 4 : row) as '1' | '3' | '4']
  const because: NotYours | null = caller.position === Position.DEVELOPER ? null : caller.position === Position.STAFF ? 'staff'
    : caller.position === Position.SHEPHERDR ? 'shepherdr' : caller.space !== need.space ? 'other-space'
    : who.includes(Position.ASSISTANT) ? null : row === 1 || own ? 'developer-only' : 'who-decides'
  return { may: because === null, who, because }
}
