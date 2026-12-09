// `?case=settings` (dmalis/shepherdr#995, docs/specs/layers/17b-settings-in-sections.md): Settings' day. Everywhere
// lets the Assistant decide (Approvals: Auto) and merges when checks pass; shop has its own review (two reviewers, two
// rounds, Blockers), merge and landing rules; blog its own Ban risk and vision changes; notes its own Proof and Build to
// last. Every row says where its value comes from (layer 3c's sources, as rebuild.effective_settings on gives them),
// so the scope's line has something to count, and Insiders runs beside Stable (Channels' rows).
import type { Config, LevelConfig, Snapshot } from '../shared/types.ts'

/** each row id the window shows a source for */
const ROWS = ['agents.Chats', 'agents.Tasks', 'agents.Reviews', 'worktrees', 'base', 'setup', 'start_notes', 'finish_notes', 'vision', 'decides', 'proof', 'build_to_last', 'reviewers', 'review_rounds', 'must_fix', 'review_not_green', 'merge', 'main_breaks', 'ask_first_for', 'ban_risk', 'vision_changes', 'daily_note', 'ask_after', 'codex_trust_tasks']
/** Everywhere's own: set in the settings file */
const EVERYWHERE = ['decides', 'merge', 'daily_note']
/** a level's own list as next.ts keeps it, by row id: Review's switch holds its rounds and reviewers too */
const idsOf = (own: string[]) => own.flatMap((k) => (k === 'review' ? ['reviewers', 'review_rounds'] : [k]))

const fromOf = (own: string[], mine: string) => Object.fromEntries(ROWS.map((k) => [k, idsOf(own).includes(k) ? mine : EVERYWHERE.includes(k) ? 'everywhere' : 'default']))

export function settingsDay(s: Snapshot): Snapshot {
  const c = s.config as Config
  const all: LevelConfig = { ...c.all, decides: 'assistant', merge: 'checks', mergeSet: true, dailyNote: false, from: fromOf([], 'everywhere') }
  // the root space's and each space's own rows keep their own sources
  const spaces = Object.fromEntries(Object.entries(c.spaces).map(([id, sp]) => [id, { ...sp, from: fromOf(sp.own, 'space') }])) as Config['spaces']
  const repos = (c.repos ?? []).map((r) => ({ ...r, decides: r.own.includes('decides') ? r.decides : all.decides, merge: r.own.includes('merge') ? r.merge : all.merge, dailyNote: all.dailyNote, from: fromOf(r.own, 'project') }))
  return {
    ...s,
    stableMoves: { hours: 24, hoursFrom: 'From Everywhere', e2e: true, e2eFrom: 'Default', card: true, cardFrom: 'Default' },
    config: { ...c, all, spaces, repos },
  }
}
