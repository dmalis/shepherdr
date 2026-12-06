// dmalis/shepherdr#730 (slice 4 of The last mile; docs/specs/last-mile.md, "Slice 4 as built"): a task's settings in
// the order of its life, on Settings › Tasks (Everything's and a repo's) and in What applies here alike:
// Starting, Working, Review, Landing, Telling you. The words of the rows this slice adds or folds together live here,
// beside the groups, so the settings page, the sheet and the service say the same.
// - Reviewers: one row for what were two switches, Review by a second agent (tasks.review_rounds above 0) and Review by
//   both Claude Code and Codex (reviewer.agents). Kept in those same keys: nothing in a settings file moves.
// - Merge: two choices. "On its own when checks pass" is tasks.merge "checks"; a file that still says "auto" (its old
//   Right away) keeps working as it did and shows as that choice; "Ask me" is "ask".
// - Daily note (tasks.daily_note, on unless set off): once a day, one message in the repo's Assistant chat of what
//   landed (shepherdr-task's daily_note.py).
// - Build to last (tasks.build_to_last, on unless set off; dmalis/shepherdr#794): Working's advice row.

import type { AppliesRow, LevelConfig } from './types.ts'

export type TaskGroup = 'starting' | 'working' | 'review' | 'landing' | 'telling'
export const GROUPS: [TaskGroup, string][] = [['starting', 'Starting'], ['working', 'Working'], ['review', 'Review'], ['landing', 'Landing'], ['telling', 'Telling you']]
export const groupTitle = (g: TaskGroup) => GROUPS.find(([x]) => x === g)![1]

/** What applies here's rows in the order of a task's life, each group's rows in its own order. final_check shows only
 *  for a task started before slice 2 that still keeps it (taskApplies) */
export const GROUP_ROWS: [TaskGroup, AppliesRow['id'][]][] = [
  ['starting', ['agent', 'checkout', 'base', 'vision']],
  ['working', ['decides', 'proof', 'build_to_last', 'recover_stopped', 'limit_carry_on']],
  ['review', ['review', 'reviewer', 'rounds', 'must_fix', 'final_check', 'not_green', 'review_continue']],
  ['landing', ['merge', 'main_breaks', 'land_up_to_date', 'ask_first', 'ban_risk', 'vision_changes']],
  ['telling', ['ask_after', 'daily_note']],
]

/** rows in the order of their groups and each group's list; empty groups left out */
export function grouped<T extends { id: AppliesRow['id'] }>(rows: T[]): [TaskGroup, T[]][] {
  return GROUP_ROWS.map(([g, ids]) => [g, ids.map((id) => rows.find((r) => r.id === id)).filter((r): r is T => !!r)] as [TaskGroup, T[]]).filter(([, rs]) => rs.length)
}

// ---- Reviewers -----------------------------------------------------------------------------------------------------

export const REVIEWERS_KEY = 'reviewers'
export type Reviewers = 'one' | 'two' | 'off'
export const REVIEWERS: [Reviewers, string][] = [['one', 'One'], ['two', 'Two side by side'], ['off', 'Off']]
export const REVIEWERS_HINT: Record<Reviewers, string> = {
  one: 'A second agent reviews each task, and its agent fixes what it finds.',
  two: 'Claude Code and Codex each review every task at the same time. It passes only when both pass it.',
  off: 'Nobody reviews a task before it’s handed in.',
}
export const REVIEWERS_LABEL = 'Reviewers'
export const reviewersWords = (r: Reviewers) => REVIEWERS.find(([x]) => x === r)![1]
export const reviewersOf =(lv: Pick<LevelConfig, 'review' | 'reviewBoth'>): Reviewers => (!lv.review ? 'off' : lv.reviewBoth ? 'two' : 'one')
export const isReviewers = (v: unknown): v is Reviewers => REVIEWERS.some(([x]) => x === v)

// ---- Merge ---------------------------------------------------------------------------------------------------------

/** the row's three choices, from the one that asks least of you: the value it writes, then its words. dmalis/shepherdr#882:
 *  the names say who acts; Your Assistant decides is the default, and Ask me is Ask the developer first */
export const MERGE_CHOICES: [LevelConfig['merge'], string][] = [['checks', 'On its own when checks pass'], ['decides', 'Your Assistant decides'], ['done', 'Ask the developer first']]
/** the choice a level's value shows as: an older "now" (Right away) is On its own, and keeps working as it did */
export const mergeChoice = (m: LevelConfig['merge']): Exclude<LevelConfig['merge'], 'now'> => (m === 'now' ? 'checks' : m)
export const MERGE_HINT: Record<Exclude<LevelConfig['merge'], 'now'>, string> = {
  checks: 'Once a task is ready, Shepherdr merges it when its checks pass. What you’re asked first still waits for you.',
  decides: 'Your Assistant reads each ready task’s checks, review and proof, then merges it or holds it for you. What you’re asked first still waits for you.',
  done: 'A ready task waits for your Accept, which merges it.',
}
/** said under the row when the file still holds the old Right away */
export const MERGE_OLD_NOW = 'Your older Right away is kept: it merges once the checks its base branch requires pass.'

// ---- Daily note ----------------------------------------------------------------------------------------------------

export const DAILY_NOTE_KEY = 'daily_note'
export const DAILY_NOTE_DEFAULT = true
export const DAILY_NOTE_LABEL = 'Daily note'
export const DAILY_NOTE_HINT = 'Once a day, one message in this repo’s Assistant chat: what merged and how, what was moved to a follow-up, and how long merges waited on a broken main. Nothing on a quiet day.'
export const dailyNoteOf = (v: unknown): boolean | null => (typeof v === 'boolean' ? v : null)

// ---- Build to last -------------------------------------------------------------------------------------------------

/** dmalis/shepherdr#794: tasks.build_to_last, on unless set off. Its words reach the agents' prompts only
 *  (shepherdr-task's build_to_last.py), so the row says it is advice, as the start notes' do */
export const BUILD_TO_LAST_KEY = 'build_to_last'
export const BUILD_TO_LAST_DEFAULT = true
export const BUILD_TO_LAST_LABEL = 'Build to last'
export const BUILD_TO_LAST_HINT = 'Tasks change the code that already does a thing instead of adding a second way, in the project’s own names. Reviewers look for it, and your Assistant plans tasks around it.'
export const BUILD_TO_LAST_ADVICE = 'Advice: agents read it in their prompts; Shepherdr doesn’t check it was followed.'
export const buildToLastOf = (v: unknown): boolean | null => (typeof v === 'boolean' ? v : null)

// ---- Recover stopped tasks -----------------------------------------------------------------------------------------

/** dmalis/shepherdr#1118: tasks.recover_stopped, on unless set off. Enforced: shepherdr-task's tick starts a task its
 *  infrastructure stopped again once the cause is gone (agent_state.py, start_gate.recover_pass) */
export const RECOVER_KEY = 'recover_stopped'
export const RECOVER_DEFAULT = true
export const RECOVER_LABEL = 'Recover stopped tasks'
export const RECOVER_HINT = 'A task stopped by a name lookup, network, core link, service restart or sandbox error starts again in its own worktree once the cause is gone: up to 3 tries, each listed on the task. Your Stop, a sign-in or an agent’s own crash always waits for you; a plan limit has its own row below.'
export const recoverOf = (v: unknown): boolean | null => (typeof v === 'boolean' ? v : null)

// ---- Later review rounds -------------------------------------------------------------------------------------------

/** dmalis/shepherdr#1149 (docs/specs/review-continue.md): tasks.review_continue, on unless set off, Everywhere or a repo.
 *  On, review round 2 and later resume the session of the reviewer that gave the round before; Off, each round starts
 *  a fresh reviewer. Enforced: shepherdr-task's review_continue.py reads it at each round. */
export const REVIEW_CONTINUE_KEY = 'review_continue'
export const REVIEW_CONTINUE_DEFAULT = true
export const REVIEW_CONTINUE_LABEL = 'Later review rounds'
/** [value, its words] */
export const REVIEW_CONTINUE: [boolean, string][] = [[true, 'Continue the reviewer'], [false, 'Fresh reviewer']]
export const REVIEW_CONTINUE_COST = 'Costs less: round 2 and later resume the reviewer’s session, so nothing is read twice.'
export const REVIEW_CONTINUE_RISK = 'Risks: it may hold on to what it read before. Fresh gives new eyes.'
export const reviewContinueOf = (v: unknown): boolean | null => (typeof v === 'boolean' ? v : null)
// ---- Land only up to date ------------------------------------------------------------------------------------------

/** dmalis/shepherdr#1154: tasks.land_up_to_date, on unless set off. Enforced: shepherdr-task's merge gate lands a task
 *  only while its branch has its base's newest commit (land_line.py, layer 8). Merge and landing's row, after When main breaks */
export const LAND_UP_TO_DATE_KEY = 'land_up_to_date'
export const LAND_UP_TO_DATE_DEFAULT = true
export const LAND_UP_TO_DATE_LABEL = 'Land only up to date'
export const LAND_UP_TO_DATE_HINT = 'Each task is brought up to date and checked again before it lands, one at a time: main stays green, landing is slower. Off: a task lands on its own checks, in parallel, unless GitHub’s own rule asks for it to be up to date.'
export const landUpToDateOf = (v: unknown): boolean | null => (typeof v === 'boolean' ? v : null)

// ---- After a plan limit ---------------------------------------------------------------------------------------------

/** dmalis/shepherdr#1148: tasks.limit_carry_on, on unless set off. Enforced: shepherdr-task's tick starts a task its agent's
 *  plan limit stopped again once the reset time its stop states has passed (provider_stop.py, start_gate.carry_on_pass) */
export const LIMIT_KEY = 'limit_carry_on'
export const LIMIT_DEFAULT = true
export const LIMIT_LABEL = 'After a plan limit: carry on by itself'
export const LIMIT_HINT = 'On: a task whose agent hit its plan’s limit starts again by itself in its own worktree once the reset time it was stopped with has passed (the task says so). Off: it waits for you. Never your usage credits: spending stays yours.'
export const limitOf = (v: unknown): boolean | null => (typeof v === 'boolean' ? v : null)

// ---- Starting ------------------------------------------------------------------------------------------------------

/** the text rows of Starting, in tasks.<field> (core/settings.js NOTES' words): saved on blur, empty: none here */
export const START_TEXTS = ['setup', 'start_notes', 'finish_notes'] as const
export type StartText = (typeof START_TEXTS)[number]
export const TEXT_MAX = 8000
/** dmalis/shepherdr#588: a task's start and finish notes only reach its agent as words in its prompt (settings.notes):
 *  shown as advice, so nobody takes them for a step Shepherdr checks */
export const ADVICE: Partial<Record<StartText, string>> = {
  start_notes: 'Advice: its agent reads them in its brief; Shepherdr doesn’t check they were done.',
  finish_notes: 'Advice: its agent reads them in its brief; Shepherdr doesn’t check they were done.',
}
export const WORKTREES_KEY = 'worktrees'
export const BASE_KEY = 'base'
