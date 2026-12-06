// Settings' search (dmalis/shepherdr#995, docs/specs/layers/17b-settings-in-sections.md): one index of every row the
// window shows, by the label on screen, the section it is on and the words people look for it by. It reads nothing and
// writes nothing: a result only opens its section and points at the row, whose own code reads and writes its value.
// A declared setting's label is the declaration's (read through web/shared/settings-schema.ts), so a row and its result never
// say two names; settings-index.test.tsx renders every section and fails on a label that isn't on its page.
// Comes with Settings (later.tsx), never on the first screen.
import { declaredRow } from '../shared/settings-schema.ts'
import type { Snapshot } from '../shared/types.ts'
import { canKeepAwake } from './awake.ts'
import { levelAt } from './settings-source.tsx'
import { visionChangesShown } from './vision-row.tsx'

/** one row of the window: its label as shown, its section, and what else finds it */
export interface Entry {
  label: string
  sec: string
  /** the declared setting it is the row of (web/shared/settings-schema.ts's declaredRow), where it has one: the test that no switch is hidden reads it */
  key?: string
  /** words that aren't in the label but find it ("dark" finds Theme) */
  words?: string
  /** its row id where it has a source (`Own`'s k, the sources' `from` key): Changed only reads it */
  k?: string
  /** only on a project's page (not Everywhere's) */
  project?: true
  /** only on Everywhere's page */
  everywhere?: true
  /** the row that shows this one: while it is off, a result rings that row instead (macOS points at the switch) */
  under?: string
  /** whether the row shows at all, on this device and at this scope ('all' or 'repo:<key>'), by the row's own rule;
   *  a row that doesn't show is no result */
  shown?: (snap: Snapshot, place: string) => boolean
}

const declared = (key: string) => {
  const row = declaredRow(key)
  if (!row) throw new Error(`settings-index: ${key} isn't declared`)
  return row.label
}
const d = (key: string, sec: string, more: Omit<Entry, 'label' | 'sec'> = {}): Entry => ({ label: declared(key), sec, key, ...more })

const REVIEWERS = declaredRow('reviewer.agents')!.label

/** The sections that hold how work goes, Everywhere or one project: they share the scope at their top. Each is a part
 *  of a task's life, today's Tasks page cut at its group titles (settings.tsx TaskRows). */
export const PROJECT_SECTIONS = ['Tasks', 'Review', 'Merge and landing'] as const
export type Part = (typeof PROJECT_SECTIONS)[number]
export const isPart = (sec: string | null): sec is Part => (PROJECT_SECTIONS as readonly (string | null)[]).includes(sec)

/** Every built-in row, in each section's order. A plugin's own section adds its rows (SettingsSection.rows). */
export const INDEX: Entry[] = [
  // General: this device's, then Everything's icon
  { label: 'Theme', sec: 'General', words: 'dark light night appearance colour color mode' },
  { label: 'Zoom', sec: 'General', words: 'scale bigger smaller size' },
  { label: 'Chat text size', sec: 'General', words: 'font bigger smaller messages' },
  { label: 'Chat width', sec: 'General', words: 'wide narrow column layout' },
  { label: 'Sides', sec: 'General', words: 'left right chat pane layout' },
  { label: 'Motion', sec: 'General', words: 'animation reduced reduce' },
  { label: 'Haptics and sounds', sec: 'General', words: 'vibration vibrate sound tick' },
  { label: 'Keep the screen on', sec: 'General', words: 'awake sleep lock display', shown: () => canKeepAwake() },
  { label: 'Icon', sec: 'General', words: 'emoji everything' },
  // Notifications
  { label: 'Alerts on this device', sec: 'Notifications', words: 'push notify notification buzz phone' },
  { label: 'Late after', sec: 'Notifications', words: 'wait waiting stall minutes', k: 'ask_after', everywhere: true },
  // Tasks: Approvals and the Preset at the top (#603, layer 17a), then Starting, Working, Telling you
  d('tasks.decides', 'Tasks', { words: 'who decides approve auto ask me assistant questions cards', k: 'decides' }),
  d('tasks.preset', 'Tasks', { words: 'prototype live product mvp defaults strict careful', k: 'preset' }),
  { label: 'Task agent', sec: 'Tasks', key: 'worker', words: 'model effort speed worker claude codex', k: 'agents.Tasks' },
  d('tasks.worktrees', 'Tasks', { words: 'branch checkout git', k: 'worktrees' }),
  d('tasks.base', 'Tasks', { words: 'main branch', k: 'base', project: true, under: declaredRow('tasks.worktrees')!.label }),
  { label: 'Before the agent starts', sec: 'Tasks', key: 'tasks.setup', words: 'setup command install bun npm', k: 'setup' },
  d('tasks.start_notes', 'Tasks', { words: 'notes steps brief first', k: 'start_notes' }),
  d('tasks.finish_notes', 'Tasks', { words: 'notes steps brief last done', k: 'finish_notes' }),
  d('tasks.vision', 'Tasks', { words: 'vision.md direction file', k: 'vision' }),
  d('tasks.starts_without', 'Tasks', { words: 'skills mcp plugins context tokens cheaper name-only hide', k: 'starts_without' }),
  d('tasks.proof', 'Tasks', { words: 'evidence screenshot artifact', k: 'proof' }),
  d('tasks.command_output', 'Tasks', { words: 'bash output characters context tokens long', k: 'command_output' }),
  d('tasks.build_to_last', 'Tasks', { words: 'quality maintainable next change', k: 'build_to_last' }),
  d('tasks.recover_stopped', 'Tasks', { words: 'restart resume network dns crash stopped retry', k: 'recover_stopped' }),
  d('tasks.limit_carry_on', 'Tasks', { words: 'plan limit usage allowance resume restart continue weekly reset', k: 'limit_carry_on' }),
  d('tasks.daily_note', 'Tasks', { words: 'summary digest morning landed', k: 'daily_note' }),
  { label: 'Late after', sec: 'Tasks', key: 'tasks.ask_after', words: 'wait waiting stall minutes', k: 'ask_after', project: true },
  // Review
  // the rest of Review shows while review is on: Reviewers is its switch
  d('reviewer.agents', 'Review', { words: 'review second agent codex claude off two', k: 'reviewers' }),
  { label: 'Reviewer agent', sec: 'Review', key: 'reviewer', words: 'model effort reviews run on', k: 'agents.Reviews', under: REVIEWERS },
  d('tasks.review_rounds', 'Review', { words: 'rounds how many', k: 'review_rounds', under: REVIEWERS }),
  d('tasks.must_fix', 'Review', { words: 'blocker major minor findings', k: 'must_fix', under: REVIEWERS }),
  d('tasks.review_continue', 'Review', { words: 'later rounds continue resume same reviewer fresh session tokens', k: 'review_continue', under: REVIEWERS }),
  d('tasks.review_not_green', 'Review', { words: 'green red merge anyway ask', k: 'review_not_green', under: REVIEWERS }),
  // Merge and landing
  d('tasks.merge', 'Merge and landing', { words: 'land landing auto checks pass accept', k: 'merge' }),
  d('tasks.main_breaks', 'Merge and landing', { words: 'red ci failing hold', k: 'main_breaks' }),
  d('tasks.land_up_to_date', 'Merge and landing', { words: 'rebase behind stale parallel queue line newest base commit', k: 'land_up_to_date' }),
  d('tasks.ask_first_for', 'Merge and landing', { words: 'phrases hold accept', k: 'ask_first_for' }),
  d('tasks.ban_risk', 'Merge and landing', { words: 'ban account terms', k: 'ban_risk' }),
  d('tasks.vision_changes', 'Merge and landing', { words: 'vision.md accept', k: 'vision_changes', shown: (snap, place) => visionChangesShown(snap, levelAt(snap.config, place)) }),
  // Agents and models
  { label: 'Chats', sec: 'Agents and models', key: 'coordinator', words: 'assistant model effort chats run on', k: 'agents.Chats' },
  { label: 'Tasks', sec: 'Agents and models', words: 'worker model effort tasks run on', k: 'agents.Tasks' },
  { label: 'Reviews', sec: 'Agents and models', words: 'reviewer model effort reviews run on', k: 'agents.Reviews' },
  d('agents.codex_perm', 'Agents and models', { words: 'sandbox full access read only approve' }),
  d('agents.chats_start_without', 'Agents and models', { words: 'skills mcp plugins context tokens cheaper name-only hide assistant', k: 'chats_start_without' }),
  d('agents.codex_trust_tasks', 'Agents and models', { words: 'trust folder codex', k: 'codex_trust_tasks' }),
  // layer 11f: a space's own only (may-install-row.tsx)
  d('agents.may_install', 'Agents and models', { words: 'install update restart undo rollback service', shown: (_snap, place) => place !== 'all' && !place.startsWith('repo:') }),
  // the rest: their sections are the result
  { label: 'Secrets', sec: 'Secrets', words: 'api key token password vault env' },
  { label: 'Start limits', sec: 'Machines', key: 'machine.start_memory', words: 'memory disk processor load busy' },
  { label: 'Add a machine', sec: 'Machines', words: 'link computer server vm' },
  { label: 'Usage', sec: 'Usage', words: 'plan limits elevenlabs quota' },
  { label: 'This device', sec: 'About', words: 'version build update' },
]

const norm = (s: string) => s.toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[’']/g, '').replace(/[^a-z0-9.]+/g, ' ').trim()

/** How well a query finds an entry: 0 not at all; a label that starts with it first, then one with a word that does,
 *  then its section, then its other words. Every word of the query must be found somewhere. */
export function scoreOf(e: Entry, q: string): number {
  const words = norm(q).split(' ').filter(Boolean)
  if (!words.length) return 0
  const label = norm(e.label), sec = norm(e.sec), more = norm(e.words ?? '')
  let score = 0
  for (const w of words) {
    const s = label.startsWith(w) ? 8 : ` ${label}`.includes(` ${w}`) ? 6 : label.includes(w) ? 4 : ` ${sec}`.includes(` ${w}`) ? 3 : ` ${more}`.includes(` ${w}`) ? 2 : 0
    if (!s) return 0
    score += s
  }
  return score
}

/** the entries a query finds, best first, then in the window's order; one result per label and section */
export function findSettings(q: string, entries: Entry[]): Entry[] {
  const seen = new Set<string>()
  return entries
    .map((e, i) => ({ e, i, s: scoreOf(e, q) }))
    .filter((x) => x.s > 0)
    .sort((a, b) => b.s - a.s || a.i - b.i)
    .map((x) => x.e)
    .filter((e) => !seen.has(`${e.sec}\n${e.label}`) && !!seen.add(`${e.sec}\n${e.label}`))
}
