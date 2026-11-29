// dmalis/shepherdr#602, What applies here: each value that shapes a project's tasks and each task, where it comes from
// (Everywhere, This project, This task, Herdr's default, an older machine setting, or unknown), when it reaches a task,
// and what holds the task now, beside the chosen value (as GitHub shows a branch's merge requirements beside its merge
// button). Read only: the settings file's layers as herdr-task merges them (herdr_task/settings.py settings_for: Everywhere,
// then the machine's older layer, then the repo's, field by field, null inherits, false and 0 are values) and the facts
// herdr-task keeps on a task (its own --set, what its brief kept, its base, its launch). Nothing here is kept anywhere.
import type { AgentPick, AppliesFrom, AppliesRow, AppliesWhen, Task, TaskSettingFacts } from './types.ts'
import { ASK_AFTER_DEFAULT, askAfterOf, askAfterWords } from './ask-after.ts'
import { DECIDES, DECIDES_DEFAULT, decidesOf } from './decides.ts'

/** a settings file's three layers for one repo, least specific first: Everywhere's, this machine's older one (set
 *  before machine scope went, SHEP-335: herdr-task still reads it), the repo's own (its "repos" entry, else the space
 *  sitting on it) */
export interface Layers { everywhere: any; legacy: any; project: any }

export const FROM_WORDS: Record<AppliesFrom, string> = {
  everywhere: 'Everywhere', project: 'This project', task: 'This task', default: 'Default', legacy: 'This machine (older setting)', unknown: 'Unknown',
}
export const WHEN_WORDS: Record<AppliesWhen, string> = {
  added: 'When a task is added', brief: 'From its brief, when it starts', round: 'At each review round', ready: 'When it says ready',
  'brief-ready': 'From its brief, and again when it says ready', wait: 'When a wait opens', launch: 'At its agent’s next start',
}
/** the task page's words for a value its brief or its adding kept */
export const KEPT_WORDS: Partial<Record<AppliesWhen, string>> = { brief: 'Kept from its brief', added: 'Kept from when it was added', launch: 'Since its agent last started' }

/** herdr-task's word for who set a value (settings.py FROM_WORDS' keys, brief_review's by) as a source; undefined: its
 *  record says nothing (older history) */
export function fromBy(by: unknown): AppliesFrom {
  if (by === null) return 'default'
  return by === 'task' ? 'task' : by === 'repo' || by === 'folder' || by === 'space' ? 'project' : by === 'machine' ? 'legacy' : by === 'all' ? 'everywhere' : 'unknown'
}

const has = (v: unknown) => v !== undefined && v !== null
const part = (layer: any, section: string) => (layer && typeof layer === 'object' && layer[section] && typeof layer[section] === 'object' ? layer[section] : {})
const ORDER: [keyof Layers, AppliesFrom][] = [['project', 'project'], ['legacy', 'legacy'], ['everywhere', 'everywhere']]

/** one value as herdr-task reads it: the most specific layer holding it (null inherits), else undefined from 'default' */
export function valueOf(l: Layers, section: string, key: string): { v: unknown; from: AppliesFrom } {
  for (const [k, from] of ORDER) { const p = part(l[k], section); if (has(p[key])) return { v: p[key], from } }
  return { v: undefined, from: 'default' }
}

/** an agent pick merged field by field, as herdr-task does (settings_for: out[section].update), each field's source */
export function pickOf(l: Layers, section: 'worker' | 'reviewer'): { pick: Partial<AgentPick>; from: AppliesFrom; fields: Record<string, AppliesFrom> } {
  const pick: Record<string, unknown> = {}, fields: Record<string, AppliesFrom> = {}
  for (const [k, from] of [...ORDER].reverse()) for (const [f, v] of Object.entries(part(l[k], section))) if (has(v) && ['agent', 'model', 'effort', 'fast', 'argv'].includes(f)) { pick[f] = v; fields[f] = from }
  const from = ORDER.find(([, f]) => Object.values(fields).includes(f))?.[1] ?? 'default'
  return { pick: pick as Partial<AgentPick>, from, fields }
}

const CLI: Record<string, string> = { claude: 'Claude Code', codex: 'Codex' }
const cliName = (a: unknown) => (typeof a === 'string' ? CLI[a] ?? a : '')
/** an agent pick in words: "Codex · gpt-5 · high" */
export function pickWords(p: Partial<AgentPick> & { argv?: unknown }): string {
  const agent = p.agent ?? (Array.isArray(p.argv) ? String(p.argv[0] ?? '').split('/').pop() : undefined)
  return [cliName(agent), p.model, p.effort, p.fast === 'ultrafast' ? 'Ultra-fast' : p.fast === true ? 'Fast' : null].filter(Boolean).join(' · ')
}
/** "effort from This project; the rest from Everywhere": only when a pick's fields come from more than one layer */
function mixedNote(fields: Record<string, AppliesFrom>, from: AppliesFrom): string | undefined {
  const other = Object.entries(fields).filter(([, f]) => f !== from)
  if (!other.length) return undefined
  const by = new Map<AppliesFrom, string[]>()
  for (const [f, src] of other) by.set(src, [...(by.get(src) ?? []), f === 'fast' ? 'speed' : f])
  const words = [...by].map(([src, fs]) => `${fs.join(' and ')} from ${FROM_WORDS[src]}`).join('; ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

export const MERGE_WORDS: Record<string, string> = { ask: 'When I mark it as done', checks: 'When all checks pass', auto: 'Right away' }
const MUST: Record<string, string> = { blocker: 'Blockers', major: 'Major and up', minor: 'Everything' }
const onOff = (v: boolean) => (v ? 'On' : 'Off')
const rounds = (n: number) => `${n} ${n === 1 ? 'round' : 'rounds'}`
/** Herdr's count for a task reviewed with no Review rounds set (settings.py task_settings) */
export const ROUNDS_DEFAULT = 3

/** A project's rows: what its tasks get from now on, each with its source and when it reaches a task. */
export function repoApplies(l: Layers): AppliesRow[] {
  const out: AppliesRow[] = []
  const row = (r: AppliesRow) => out.push(r)
  const rr = valueOf(l, 'tasks', 'review_rounds')
  const n = Number(rr.v) || 0
  row({ id: 'review', label: 'Review by a second agent', value: onOff(n > 0), from: rr.from, when: 'brief' })
  row({ id: 'rounds', label: 'Review rounds', value: n > 0 ? rounds(n) : `${rounds(ROUNDS_DEFAULT)} when a task turns review on`, from: n > 0 ? rr.from : 'default', when: 'brief' })
  const mf = valueOf(l, 'tasks', 'must_fix')
  row({ id: 'must_fix', label: 'Must fix', value: MUST[String(mf.v)] ?? MUST.major!, from: MUST[String(mf.v)] ? mf.from : 'default', when: 'round' })
  const fc = valueOf(l, 'tasks', 'final_check')
  row({ id: 'final_check', label: 'Final check', value: onOff(fc.v === true), from: fc.from, when: 'brief' })
  const rv = pickOf(l, 'reviewer')
  row({ id: 'reviewer', label: 'Reviewer', value: rv.from === 'default' ? 'The other CLI, else the task’s own' : pickWords(rv.pick), from: rv.from, when: 'brief', ...(mixedNote(rv.fields, rv.from) ? { note: mixedNote(rv.fields, rv.from) } : {}) })
  const m = valueOf(l, 'tasks', 'merge')
  row({ id: 'merge', label: 'Merge', value: MERGE_WORDS[String(m.v)] ?? MERGE_WORDS.ask!, from: MERGE_WORDS[String(m.v)] ? m.from : 'default', when: 'ready' })
  const p = valueOf(l, 'tasks', 'proof')
  row({ id: 'proof', label: 'Proof', value: onOff(p.v !== false), from: p.from, when: 'brief-ready' })
  const d = valueOf(l, 'tasks', 'decides')
  const dv = decidesOf(d.v)
  row({ id: 'decides', label: 'Who decides', value: decidesWords(dv ?? DECIDES_DEFAULT), from: dv ? d.from : 'default', when: 'brief' })
  const aa = valueOf(l, 'tasks', 'ask_after')
  row({ id: 'ask_after', label: 'Ask me after', value: askAfterWords(has(aa.v) ? askAfterOf(aa.v) : ASK_AFTER_DEFAULT), from: aa.from, when: 'wait' })
  const w = pickOf(l, 'worker')
  row({ id: 'agent', label: 'Task agent', value: pickWords(w.from === 'default' ? { agent: 'claude' } : w.pick) || 'Claude Code', from: w.from, when: 'launch', pick: { agent: 'claude', ...w.pick } as AgentPick,
    ...(mixedNote(w.fields, w.from) ? { note: mixedNote(w.fields, w.from) } : {}) })
  const wt = valueOf(l, 'tasks', 'worktrees')
  row({ id: 'checkout', label: 'Checkout', value: wt.v === false ? 'In the folder itself' : 'Its own worktree', from: wt.from, when: 'added' })
  const b = valueOf(l, 'tasks', 'base')
  const base = typeof b.v === 'string' ? b.v.trim() : ''
  row({ id: 'base', label: 'Base branch', value: base || 'The folder’s current branch', from: base ? b.from : 'default', when: 'added' })
  return out
}

const decidesWords = (v: string) => DECIDES.find(([x]) => x === v)?.[1] ?? v

/** The task page's rows: its project's, with what the task set itself, what its brief or its adding kept (beside what
 *  the project gives now), its agent as it runs now, and what holds it. Missing history stays unknown. */
export function taskApplies(project: AppliesRow[], f: TaskSettingFacts, t: Pick<Task, 'status' | 'checksWait' | 'waitsWhy' | 'mergeFailed' | 'wait' | 'plannedAgent'>, now = Date.now()): AppliesRow[] {
  const at = (id: AppliesRow['id']) => project.find((r) => r.id === id)
  const set = f.set ?? {}
  const brief = f.brief
  const started = !!f.launched
  const out: AppliesRow[] = []
  const push = (id: AppliesRow['id'], over: Partial<AppliesRow> | null) => {
    const base = at(id)
    if (!base && !over) return
    const r = { ...base!, ...(over ?? {}) } as AppliesRow
    // a value kept or set for this task beside what the project gives new tasks now (not Herdr's own default: its words
    // say what happens, not a value to compare)
    if (base && over && (over.from === 'task' || over.kept) && over.value !== undefined && over.value !== base.value && !('usual' in over) && base.from !== 'default') r.usual = base.value
    out.push(r)
  }
  // Review: its own --set, else its brief's, else the project's (not started yet)
  const ownReview = set.review !== undefined ? set.review === 'on' : set.review_rounds !== undefined ? set.review_rounds > 0 : undefined
  const reviewOn = ownReview ?? (brief ? brief.on : at('review')?.value === 'On')
  push('review', ownReview !== undefined ? { value: onOff(ownReview), from: 'task' }
    : brief ? { value: onOff(brief.on), from: fromBy(brief.by), kept: true } : null)
  if (reviewOn) {
    const added = f.roundsAdded ?? 0
    const plus = added ? { note: `${added} added by Shepherdr` } : {}
    const projRounds = Number(/^\d+/.exec(at('rounds')?.value ?? '')?.[0]) || ROUNDS_DEFAULT
    const usual = { usual: rounds(projRounds) }
    if (set.review_rounds !== undefined && set.review_rounds > 0) push('rounds', { value: rounds(set.review_rounds + added), from: 'task', ...usual, ...plus })
    else if (brief?.rounds) push('rounds', { value: rounds(brief.rounds + added), from: fromBy(brief.roundsBy), kept: true, ...(brief.rounds !== projRounds ? usual : {}), ...plus })
    else if (at('rounds')?.from === 'default') push('rounds', { value: rounds(ROUNDS_DEFAULT + added), from: 'default', ...plus })
    else push('rounds', added ? { value: rounds(projRounds + added), ...plus } : null)
    push('must_fix', set.must_fix ? { value: MUST[set.must_fix] ?? set.must_fix, from: 'task' } : null)
    // Final check needs its own worktree, where reviewer records cover it (review_records.py final_check)
    if (f.mode && f.mode !== 'worktree') push('final_check', { value: 'Off', from: 'default', note: 'Only for a task in its own worktree' })
    else push('final_check', set.final_check ? { value: onOff(set.final_check === 'on'), from: 'task' }
      : brief && brief.finalCheck !== undefined ? { value: onOff(brief.finalCheck), from: brief.finalCheck ? fromBy(brief.finalCheckBy) : 'unknown', kept: true } : null)
    const own = f.reviewer && (f.reviewer.agent || f.reviewer.model || f.reviewer.effort)
    // its brief names only the reviewer's CLI: beside the project's, only when that is another CLI
    const sameCli = !!f.reviewerUsed && (at('reviewer')?.value ?? '').startsWith(cliName(f.reviewerUsed))
    push('reviewer', own ? { value: pickWords(f.reviewer!), from: 'task', note: undefined }
      : f.reviewerUsed ? { value: cliName(f.reviewerUsed), from: 'unknown', kept: true, note: 'Its brief names the CLI only', ...(sameCli ? { usual: undefined } : {}) } : null)
  }
  // Merge: its own, else the project's, read when it says ready; what holds it now beside it
  const hold = mergeHold(f, t)
  if (f.mode === 'here') push('merge', { value: 'Nothing to merge', from: 'default', note: 'It works in the folder itself; you mark it as done' })
  else push('merge', { ...(set.merge ? { value: MERGE_WORDS[set.merge] ?? set.merge, from: 'task' as const } : {}), ...(hold ? { hold } : {}) })
  push('proof', set.proof ? { value: onOff(set.proof === 'on'), from: 'task' } : null)
  // Who decides: what its latest brief said; started before the setting existed, its brief said you (history unknown)
  const dk = f.decidesKept
  push('decides', dk ? { value: decidesWords(dk.value), from: fromBy(dk.by), kept: true }
    : started ? { value: decidesWords(DECIDES_DEFAULT), from: 'unknown', kept: true, note: 'Started before this setting: its brief said you' }
      : set.decides ? { value: decidesWords(set.decides), from: 'task' } : null)
  // Ask me after: the open wait's deadline was fixed when it opened
  const w = t.wait
  push('ask_after', w && !w.statement && w.deadline > 0 ? { hold: w.deadline > now ? `This wait is yours at ${clock(w.deadline)}` : 'This wait is yours now' } : null)
  // Task agent: as it runs now; the next start takes the project's (and its own) pick
  const next = f.ownAgent ? { ...(at('agent')?.pick ?? {}), ...(f.ownAgent.agent && f.ownAgent.agent !== at('agent')?.pick?.agent ? { model: undefined, effort: undefined } : {}), ...strip(f.ownAgent) } : at('agent')?.pick
  const nextWords = next ? pickWords(next) : undefined
  const nowWords = f.launched ? pickWords(f.launched) : undefined
  const moved = !!(nowWords && nextWords && nowWords !== nextWords)
  push('agent', {
    ...(nowWords ? { value: nowWords, kept: true } : nextWords ? { value: nextWords } : {}),
    // started on settings that changed since: which level gave it then isn't kept
    ...(f.ownAgent ? { from: 'task' as const } : moved ? { from: 'unknown' as const } : {}),
    ...(moved ? { pending: `Next start: ${nextWords}`, usual: undefined } : {}),
    // which level gave each part is the project's pick's, not the running agent's
    ...(nowWords ? { note: undefined } : {}),
  })
  // Checkout and base: fixed when it was added
  if (f.mode) {
    const mode = f.mode === 'here' ? 'In the folder itself' : 'Its own worktree'
    const same = at('checkout')?.value === mode
    push('checkout', { value: mode, kept: true, ...(same ? {} : { from: 'unknown' as const }) })
  }
  if (f.mode === 'worktree') {
    push('base', f.baseSet ? { value: f.base ?? '', from: f.baseBy === 'space' || f.baseBy === 'repo' ? 'project' : 'task', kept: true }
      : { value: f.base ? `${f.base}, the folder’s branch then` : 'The folder’s current branch', from: 'default', kept: true })
  }
  return out
}

const strip = (p: Record<string, unknown>) => Object.fromEntries(Object.entries(p).filter(([, v]) => has(v) && v !== ''))
const clock = (ms: number) => { const d = new Date(ms); return `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}` }

/** what holds its merge now, in a few words, from what herdr-task already keeps (proof_hold, review_risk, its checks'
 *  wait, a failed merge, why a Ready task waits for the person) */
export function mergeHold(f: TaskSettingFacts, t: Pick<Task, 'status' | 'checksWait' | 'waitsWhy' | 'mergeFailed'>): string | undefined {
  if (t.status === 'done') return undefined
  if (f.holds?.proof) return 'Waiting for proof'
  if (f.holds?.risk) return 'Waiting for you: its reviewer marked it a risky change'
  if (t.mergeFailed) return `Last merge failed: ${t.mergeFailed}`
  if (t.checksWait?.line) return t.checksWait.line
  if (t.status === 'ready' && t.waitsWhy) return t.waitsWhy
  return undefined
}

/** Built in: what Herdr does on its own, with its timings, so nothing that decides how work goes is hidden
 *  (wait_record.py ASK_AFTER_MIN, checkwait.py SLOW_OVER and SLOW_NONE, settings.py's 3 rounds and Must fix major,
 *  proof_hold.py, review_risk.py, waits.py) */
export const SLOW_OVER_MIN = 10
export const SLOW_NONE_MIN = 30
export const BUILT_IN: { label: string; words: string }[] = [
  { label: 'Ask me after', words: `With nothing set, a wait is yours after ${ASK_AFTER_DEFAULT} minutes. A question only you can answer is yours at once.` },
  { label: 'Slow checks', words: `A GitHub check is called slow at twice its usual time or ${SLOW_OVER_MIN} minutes past it, whichever is later; with no usual time, after ${SLOW_NONE_MIN} minutes.` },
  { label: 'Review rounds', words: `A task with review on and no count set gets ${ROUNDS_DEFAULT} rounds. Must fix is major and up unless set.` },
  { label: 'Proof', words: 'With Proof on and none yet, a merge that would happen on its own waits for you.' },
  { label: 'Risky changes', words: 'When its reviewer marks a change risky, or gives no risk line, a merge that would happen on its own waits for you.' },
  { label: 'Nothing to merge', words: 'A task that changed nothing closes by itself, unless Merge is When I mark it as done.' },
]
