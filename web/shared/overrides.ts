// dmalis/shepherdr#617 ("Switches are law"; docs/specs/settings-are-law.md).
// - tasks.assistant_rounds: the review rounds Shepherdr may add to a task on its own once its rounds are used and a
//   review decision is left (shepherdr_task/overrides.py reads it the same way: 0 to 3, the row's choices, anything else 0). Past them it
//   asks the person, with its recommendation. Settings › Tasks, under Review.
// - What a task keeps of who changed its own Review, Review rounds, Final check, Merge and Who decides, and the changes
//   an agent asked for, which wait for the person's yes on its card. Never an agent's words: those stay in
//   shepherdr-task show.
import type { OverrideAsk, TaskSettingFacts } from './types.ts'
import { MERGE_WORDS } from './merge-words.ts'   // never applies.ts: overrides.ts is on the first screen

export const MAX = 3

/** a value from the settings file as shepherdr-task reads it, or null when the file holds none */
export function extraRoundsOf(v: unknown): number | null {
  if (v === undefined || v === null) return null
  return typeof v === 'number' && Number.isInteger(v) && v >= 0 && v <= MAX ? v : 0
}

// layer 10b part 2 (#920): Proof too, guarded with the settlement switch on (a worker's Proof change is a card)
export const FIELDS = ['review', 'review_rounds', 'final_check', 'merge', 'decides', 'proof'] as const
export type Field = typeof FIELDS[number]
export const NAMES: Record<Field, string> = { review: 'Review', review_rounds: 'Review rounds', final_check: 'Final check', merge: 'Merge', decides: 'Who decides', proof: 'Proof' }

const obj = (x: unknown): Record<string, any> => (x && typeof x === 'object' && !Array.isArray(x) ? x as Record<string, any> : {})
const short = (v: unknown, n = 80) => (typeof v === 'string' && v.trim() ? v.trim().slice(0, n) : undefined)

/** layer 10b part 2 (#920): the record of a value the task's own Assistant set itself (shepherdr-task overrides.OWN) */
const OWN = { by: 'assistant', how: 'own' } as const

/** dmalis/shepherdr#882: who may set a Merge that asks more of the developer without their yes, in the app's words */
const STRICTER_BY: Record<string, string> = { assistant: 'Shepherdr', agent: 'its task agent' }

/** a task list's task: who added its rounds, who set its own guarded settings, what an agent asked for */
export function overrideFacts(task: unknown): Pick<TaskSettingFacts, 'roundGrants' | 'overrides' | 'overrideAsks'> {
  const t = obj(task)
  const out: Pick<TaskSettingFacts, 'roundGrants' | 'overrides' | 'overrideAsks'> = {}
  const grants = (Array.isArray(t.round_grants) ? t.round_grants : []).map(obj)
    .filter((g) => g.by === 'assistant' || g.by === 'person').slice(-20)
    .map((g) => ({ by: g.by as 'assistant' | 'person', ...(Number.isInteger(g.n) ? { n: g.n } : {}), ...(Number.isInteger(g.of) ? { of: g.of } : {}) }))
  if (grants.length) out.roundGrants = grants
  const own: NonNullable<TaskSettingFacts['overrides']> = {}
  for (const f of FIELDS) {
    const r = obj(obj(t.overrides)[f])
    // dmalis/shepherdr#882: an agent's change that asks more of the developer applies without their yes: kept as whose
    const stricter = r.how === 'stricter' && !!STRICTER_BY[String(r.by)]
    // layer 10b part 2 (#920): the task's own Assistant set it itself (shepherdr-task overrides.own)
    const mine = r.by === OWN.by && r.how === OWN.how
    if (r.by !== 'person' && r.by !== 'triage' && r.by !== 'schedule' && !stricter && !mine) continue
    own[f] = { by: r.by, ...(r.how === 'direct' || r.how === 'confirmed' || stricter || mine ? { how: r.how } : {}),
      // who asked for the change the person said yes to: Shepherdr, or a task's agent (never its words)
      ...(r.how === 'confirmed' ? { asked: r.asked_by === 'the Assistant' ? 'shepherdr' as const : 'agent' as const } : {}),
      // the person's own words, when they set it by answering (answer --final-check): theirs to see, never an agent's
      ...(r.by === 'person' && r.how === 'direct' && short(r.words, 120) ? { said: short(r.words, 120) } : {}),
      ...(short(r.rule) ? { rule: short(r.rule) } : {}), ...(short(r.title) ? { title: short(r.title) } : {}) }
  }
  if (Object.keys(own).length) out.overrides = own
  const asks: OverrideAsk[] = (Array.isArray(t.override_asks) ? t.override_asks : []).map(obj)
    .filter((r) => typeof r.id === 'string' && /^[0-9a-f]{6,32}$/.test(r.id) && (FIELDS as readonly string[]).includes(r.field))
    .slice(-5)
    .map((r) => ({ id: r.id, field: r.field, value: typeof r.value === 'string' || typeof r.value === 'number' ? r.value : null,
      by: short(r.by, 30) ?? 'an agent', at: Number(r.at) || 0 }))
  if (asks.length) out.overrideAsks = asks
  return out
}

/** "1 added by Shepherdr (1 of 2), 1 added by you": who added a task's extra rounds (ones added before Shepherdr kept
 * that: by whom isn't known) */
export function addedWords(added: number, grants: TaskSettingFacts['roundGrants']): string | undefined {
  if (!added) return undefined
  const gs = (grants ?? []).slice(-added)
  const parts = gs.map((g) => (g.by === 'assistant' ? `1 added by Shepherdr (${g.n ?? '?'} of ${g.of ?? '?'})` : '1 added by you'))
  const older = added - gs.length
  if (older > 0) parts.unshift(`${older} added before Shepherdr kept who added ${older === 1 ? 'it' : 'them'}`)
  return parts.join(', ')
}

/** who set a task's own value of field, in a few words, or undefined (not kept: set before Shepherdr asked) */
export function whoSet(f: TaskSettingFacts, field: Field): string | undefined {
  const r = f.overrides?.[field]
  if (!r) return undefined
  if (r.by === 'triage') return `Set by Triage: ${r.rule ?? 'its rule'}`
  if (r.by === 'schedule') return `From its schedule${r.title ? ` ${r.title}` : ''}`
  if (r.how === 'stricter') return `Set by ${STRICTER_BY[r.by] ?? 'its task agent'}: it asks more of you`
  if (r.how === 'own') return 'Set by Shepherdr'
  if (r.how !== 'confirmed') return r.said ? `Set by you: “${r.said}”` : 'Set by you'
  return `Set by you, on its card, when ${r.asked === 'shepherdr' ? 'Shepherdr' : 'its task agent'} asked`
}

/** an ask's change in words: "Merge to Ask the developer first" (the Settings row's own words) */
export function askWords(a: OverrideAsk): string {
  const v = a.value
  const to = v === null || v === '' ? 'its setting again'
    : a.field === 'merge' ? MERGE_WORDS[String(v)] ?? String(v)
      : a.field === 'decides' ? (v === 'assistant' ? 'Shepherdr' : v === 'person' ? 'you' : String(v))
        : a.field === 'review_rounds' ? (Number(v) > 0 ? `${v} round${Number(v) > 1 ? 's' : ''}` : 'no review')
          : v === 'on' ? 'On' : v === 'off' ? 'Off' : String(v)
  return `${NAMES[a.field]} to ${to}`
}
