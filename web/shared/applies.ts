// dmalis/shepherdr#602, What applies here: each value that shapes a project's tasks and each task, where it comes from
// (Everywhere, This project, This task, Herdr's default, an older machine setting, or not recorded), when it reaches a
// task, and what holds the task now, beside the chosen value (as GitHub shows a branch's merge requirements beside its
// merge button). Read only: the settings file's layers as shepherdr-task merges them (shepherdr_task/settings.py settings_for:
// Everywhere, then the machine's older layer, then the repo's, field by field, null inherits, false and 0 are values) and
// the facts shepherdr-task keeps on a task (its own --set, what its brief kept, its base, its launch). A value a task kept
// whose level its record doesn't name shows as not recorded, today's value beside it. Nothing here is kept anywhere.
import type { AgentPick, AppliesFrom, AppliesRow, AppliesWhen, Task, TaskSettingFacts, WaitOwner } from './types.ts'
import { ASK_AFTER_DEFAULT, ASK_AFTER_LABEL, LATE_IS_NOT_YOURS, askAfterOf, askAfterWords } from './ask-after.ts'
import { DECIDES, DECIDES_DEFAULT, DECIDES_LABEL, DECIDES_OLD, decidesOf } from './decides.ts'
import { MERGE_WORDS } from './merge-words.ts'
import { WAITING_ON } from './needs-words.ts'
import { addedWords, type Field, whoSet } from './overrides.ts'
import { ASK_FIRST_KEY, BAN, BAN_DEFAULT, BAN_KEY, BAN_OLD, BAN_LABEL, banOf, itemsOf, NOT_GREEN, NOT_GREEN_DEFAULT, NOT_GREEN_KEY, notGreenOf, type BanRisk, type NotGreen } from './landing.ts'
import { VISION_CHANGES_DEFAULT, VISION_CHANGES_KEY, VISION_CHANGES_LABEL, visionChangesOf, visionChangesWords } from './vision-changes.ts'
import { VISION_DEFAULT, VISION_KEY, VISION_PLUGIN, visionIsOff, visionPathProblem } from './vision.ts'
import { MAIN_BREAKS, MAIN_BREAKS_DEFAULT, MAIN_BREAKS_KEY, MAIN_BREAKS_LABEL, mainBreaksOf } from './main-breaks.ts'
import { LIMIT_DEFAULT, LIMIT_KEY, LIMIT_LABEL, limitOf, LAND_UP_TO_DATE_DEFAULT, LAND_UP_TO_DATE_KEY, LAND_UP_TO_DATE_LABEL, landUpToDateOf, REVIEW_CONTINUE, REVIEW_CONTINUE_DEFAULT, REVIEW_CONTINUE_KEY, REVIEW_CONTINUE_LABEL, reviewContinueOf, RECOVER_DEFAULT, RECOVER_KEY, RECOVER_LABEL, recoverOf, BUILD_TO_LAST_DEFAULT, BUILD_TO_LAST_KEY, BUILD_TO_LAST_LABEL, buildToLastOf, DAILY_NOTE_DEFAULT, DAILY_NOTE_KEY, DAILY_NOTE_LABEL, dailyNoteOf, REVIEWERS_LABEL, reviewersOf, reviewersWords } from './task-groups.ts'

/** a settings file's three layers for one repo, least specific first: Everywhere's, this machine's older one (set
 *  before machine scope went, SHEP-335: shepherdr-task still reads it), the repo's own (its "repos" entry, else the space
 *  sitting on it) */
export interface Layers {
  everywhere: any; legacy: any; project: any
  /** layer 17a: the preset a scope sets, as a layer of its values, just below that scope's own (effective_settings
   *  with_presets); the service fills them from the declaration (service/applies.ts layersFor) */
  presets?: { everywhere?: [Preset, any]; project?: [Preset, any]; gates?: [Preset, any] }
}
type Preset = 'prototype' | 'live_product'

export const FROM_WORDS: Record<AppliesFrom, string> = {
  everywhere: 'Everywhere', project: 'This project', task: 'This task', default: 'Default', legacy: 'This machine (older setting)', unknown: 'Not recorded',
  prototype: 'Prototype preset', live_product: 'Live product preset',
}
export const WHEN_WORDS: Record<AppliesWhen, string> = {
  added: 'When a task is added', brief: 'From its brief, when it starts', round: 'At each review round', ready: 'When it says ready',
  'brief-ready': 'From its brief, and again when it says ready', wait: 'When a wait opens', launch: 'At its agent’s next start',
  queued: 'When it is queued', worktree: 'When its worktree is made', moved: 'When it is moved onto another base', unrecorded: 'When it was set isn’t recorded',
  merge: 'At each merge',
  daily: 'Each morning, for the day before',
  stopped: 'Each time its infrastructure stops a task',
  limit: 'Each time a plan limit stops a task',
}
/** the task page's words for a value its brief, its adding, its launch, its wait or its ready kept */
export const KEPT_WORDS: Partial<Record<AppliesWhen, string>> = {
  brief: 'Kept from its brief', added: 'Kept from when it was added', launch: 'Since its agent last started', ready: 'Set when it said ready or was accepted',
  wait: 'Fixed when this wait opened', queued: 'Chosen when it was queued', worktree: 'Read when its worktree was made',
  moved: 'Moved onto it after it was added', unrecorded: 'When it was set isn’t recorded',
}

/** shepherdr-task's word for who set a value (settings.py FROM_WORDS' keys, brief_review's by) as a source; undefined: its
 *  record says nothing (older history) */
export function fromBy(by: unknown): AppliesFrom {
  if (by === null) return 'default'
  return by === 'task' ? 'task' : by === 'repo' || by === 'folder' || by === 'space' ? 'project' : by === 'machine' ? 'legacy' : by === 'all' ? 'everywhere'
    : by === 'prototype' || by === 'live_product' ? by : 'unknown'
}

const has = (v: unknown) => v !== undefined && v !== null
const part = (layer: any, section: string) => (layer && typeof layer === 'object' && layer[section] && typeof layer[section] === 'object' ? layer[section] : {})
/** the layers, most specific first, each scope's preset just below its own values, and the approval gates of the most
 *  specific preset below them all (layer 17a, effective_settings.with_presets) */
function ordered(l: Layers): [any, AppliesFrom][] {
  const pre = (k: 'everywhere' | 'project' | 'gates'): [any, AppliesFrom][] => { const p = l.presets?.[k]; return p ? [[p[1], p[0]]] : [] }
  return [[l.project, 'project'], ...pre('project'), [l.legacy, 'legacy'], [l.everywhere, 'everywhere'], ...pre('everywhere'), ...pre('gates')]
}
/** a CLI, model or effort as words: a short name, never anything longer a setting or a command may hold */
const name = (v: unknown, n = 80) => (typeof v === 'string' && /^[\w.:@/[\]-]+$/.test(v.trim()) ? v.trim().slice(0, n) : undefined)

/** one value as shepherdr-task reads it: the most specific layer holding it (null inherits), else undefined from 'default' */
export function valueOf(l: Layers, section: string, key: string): { v: unknown; from: AppliesFrom } {
  for (const [layer, from] of ordered(l)) { const p = part(layer, section); if (has(p[key])) return { v: p[key], from } }
  return { v: undefined, from: 'default' }
}

/** (agent, model, effort, speed) a launch command asks for, as shepherdr-task's argv_for writes them (settings.py
 *  argv_model, argv_speed): its CLI's name, those two words and its tier only, never the command */
export function argvPick(argv: unknown): { agent: string; model: string | null; effort: string | null; fast?: AgentPick['fast'] } | undefined {
  if (!Array.isArray(argv) || !argv.length) return undefined
  const a = argv.map(String)
  const agent = name(a[0]!.split('/').pop(), 40)
  if (!agent) return undefined
  let model: unknown = null, effort: unknown = null, fast: AgentPick['fast'] | undefined
  for (let i = 0; i < a.length - 1; i++) {
    const nxt = a[i + 1]!
    if (a[i] === '--model' || a[i] === '-m') model = nxt
    else if (a[i] === '--effort') effort = nxt
    else if ((a[i] === '-c' || a[i] === '--config') && nxt.startsWith('model_reasoning_effort=')) effort = nxt.split('=', 2)[1]!.replace(/["']/g, '')
  }
  // its tier, as argv_speed reads it: `--flag value` or `--flag=value`, the last one said
  for (let i = 0; i < a.length; i++) {
    const eq = a[i]!.indexOf('=')
    const [flag, value] = eq > 0 ? [a[i]!.slice(0, eq), a[i]!.slice(eq + 1)] : [a[i]!, a[i + 1] ?? '']
    if (agent === 'codex' && (flag === '-c' || flag === '--config') && value.startsWith('service_tier=')) {
      const tier = value.split('=', 2)[1]!.replace(/["']/g, '')
      // SPEED_VALUES' words; Codex's own priority is Fast
      const w = tier
      fast = w === 'priority' || w === 'fast' || w === 'on' ? true : ['ultrafast', 'ultra-fast', 'ultra fast'].includes(w) ? 'ultrafast' : false
    } else if (agent === 'claude' && flag === '--settings' && value.startsWith('{')) {
      try { const v = JSON.parse(value)?.fastMode; if (typeof v === 'boolean') fast = v } catch { /* not JSON: no tier */ }
    }
  }
  return { agent, model: name(model) ?? null, effort: name(effort, 20) ?? null, ...(fast !== undefined ? { fast } : {}) }
}

/** an agent pick merged field by field, as shepherdr-task does (settings_for: out[section].update), each field's source. An
 *  older setting's launch command (argv) wins, as worker_argv runs it: only its CLI, model and effort come back */
export function pickOf(l: Layers, section: 'worker' | 'reviewer'): { pick: Partial<AgentPick>; from: AppliesFrom; fields: Record<string, AppliesFrom>; command?: true; plain?: Partial<AgentPick> } {
  const pick: Record<string, unknown> = {}, fields: Record<string, AppliesFrom> = {}
  let cmd: { pick: Partial<AgentPick>; from: AppliesFrom } | undefined
  for (const [layer, from] of ordered(l).reverse()) {
    const p = part(layer, section)
    for (const f of ['agent', 'model', 'effort'] as const) { const v = name(p[f], f === 'model' ? 80 : 40); if (v) { pick[f] = v; fields[f] = from } }
    if (p.fast === true || p.fast === false || p.fast === 'ultrafast') { pick.fast = p.fast; fields.fast = from }
    const a = argvPick(p.argv)
    if (a) cmd = { pick: { agent: a.agent, ...(a.model ? { model: a.model } : {}), ...(a.effort ? { effort: a.effort } : {}), ...(a.fast !== undefined ? { fast: a.fast } : {}) } as Partial<AgentPick>, from }
  }
  // the fields beside it: what a task's own model, effort, speed or permission starts from instead
  if (cmd) return { pick: cmd.pick, from: cmd.from, fields: {}, command: true, plain: pick as Partial<AgentPick> }
  const from = ordered(l).find(([, f]) => Object.values(fields).includes(f))?.[1] ?? 'default'
  return { pick: pick as Partial<AgentPick>, from, fields }
}

const CLI: Record<string, string> = { claude: 'Claude Code', codex: 'Codex' }
const cliName = (a: unknown) => (typeof a === 'string' ? CLI[a] ?? a : '')
/** an agent pick in words: "Codex · gpt-5 · high" */
export function pickWords(p: { agent?: string | null; model?: string | null; effort?: string | null; fast?: unknown }): string {
  return [cliName(p.agent), p.model, p.effort, p.fast === 'ultrafast' ? 'Ultra-fast' : p.fast === true ? 'Fast' : null].filter(Boolean).join(' · ')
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
const pickNote = (p: ReturnType<typeof pickOf>) => (p.command ? 'From an older setting’s start command' : mixedNote(p.fields, p.from))

/** fork #730 slice 4: Merge's choices' words (task-groups.ts MERGE_CHOICES); an older Right away ("auto") shows as On
 *  its own, as it still works. dmalis/shepherdr#882: Your Assistant decides is the default */
export { MERGE_WORDS }
const MUST: Record<string, string> = { blocker: 'Blockers', major: 'Major and up', minor: 'Everything' }
const onOff = (v: boolean) => (v ? 'On' : 'Off')
const rounds = (n: number) => `${n} ${n === 1 ? 'round' : 'rounds'}`
const notes = (...n: (string | false | undefined)[]) => n.filter(Boolean).join('. ') || undefined
/** Herdr's count for a task reviewed with no Review rounds set (settings.py task_settings) */
export const ROUNDS_DEFAULT = 3
const NO_RECORDS = 'It needs reviewer records, which are off'
/** dmalis/shepherdr#643: the Project vision row (the plugin's name, next.ts PLUGINS) */
const VISION_LABEL = 'Project vision'
const PLUGIN_OFF = 'The Project vision plugin is off in Settings › Plugins'
const VISION_STATE: Record<string, string> = { missing: 'missing', unreadable: 'unreadable', too_big: 'too big to give in full', outside: 'outside the project' }

/** today's project value beside a task's own or kept one, when its value or its source differs: a saved value whose
 *  source isn't recorded names today's (dmalis/shepherdr#640), and Herdr's default counts too (after a Reset) */
function beside(pr: AppliesRow | undefined, v: string, from: AppliesFrom): { usual?: string } {
  if (!pr) return {}
  const otherFrom = pr.from !== from
  return pr.value !== v || otherFrom ? { usual: otherFrom ? `${pr.value}, from ${FROM_WORDS[pr.from]}` : pr.value } : {}
}

/** A project's rows: what its tasks get from now on, each with its source and when it reaches a task. plain: its task
 *  list says it is a folder without git (no worktree, no base) */
export function repoApplies(l: Layers, opts: { plain?: boolean } = {}): AppliesRow[] {
  const out: AppliesRow[] = []
  const row = (r: AppliesRow) => out.push(r)
  const rr = valueOf(l, 'tasks', 'review_rounds')
  const n = Number(rr.v) || 0
  // fork #730 slice 4: Reviewers, One, Two side by side or Off (tasks.review_rounds and reviewer.agents)
  const ra = valueOf(l, 'reviewer', 'agents')
  const two = Array.isArray(ra.v) && ['claude', 'codex'].every((a) => (ra.v as unknown[]).includes(a))
  // Off is review_rounds' own; One or Two is both keys': the more specific layer of the two says where it comes from
  // (a repo's own `agents: []` under Everywhere's two is One from the repo)
  const order = ordered(l)
  const at = (f: AppliesFrom) => { const i = order.findIndex(([, x]) => x === f); return i < 0 ? order.length : i }
  const rvFrom = n > 0 && at(ra.from) < at(rr.from) ? ra.from : rr.from
  row({ id: 'review', label: REVIEWERS_LABEL, value: reviewersWords(reviewersOf({ review: n > 0, reviewBoth: two })), from: rvFrom, when: 'brief' })
  row({ id: 'rounds', label: 'Review rounds', value: n > 0 ? rounds(n) : `${rounds(ROUNDS_DEFAULT)} when a task turns review on`, from: n > 0 ? rr.from : 'default', when: 'brief' })
  const mf = valueOf(l, 'tasks', 'must_fix')
  // dmalis/shepherdr#1149: read by shepherdr-task at each review round after the first
  const rc = valueOf(l, 'tasks', REVIEW_CONTINUE_KEY)
  const rcv = reviewContinueOf(rc.v)
  row({ id: 'review_continue', label: REVIEW_CONTINUE_LABEL, value: REVIEW_CONTINUE.find(([v]) => v === (rcv ?? REVIEW_CONTINUE_DEFAULT))![1], from: rcv === null ? 'default' : rc.from, when: 'round' })
  row({ id: 'must_fix', label: 'Must fix', value: MUST[String(mf.v)] ?? MUST.major!, from: MUST[String(mf.v)] ? mf.from : 'default', when: 'round' })
  // fork #730: the landing switches (landing.py not_green, ask_first), which replaced Final check and Shepherdr may add
  // for new tasks; tasks started before keep theirs (taskApplies)
  const ng = valueOf(l, 'tasks', NOT_GREEN_KEY)
  const ngv = notGreenOf(ng.v)
  row({ id: 'not_green', label: NOT_GREEN_LABEL, value: notGreenWords(ngv ?? NOT_GREEN_DEFAULT), from: ngv ? ng.from : 'default', when: 'brief' })
  const bn = valueOf(l, 'tasks', BAN_KEY)
  const bnv = banOf(bn.v)
  const af = valueOf(l, 'tasks', ASK_FIRST_KEY)
  const afv = Array.isArray(af.v) ? itemsOf(af.v) : null
  row({ id: 'ask_first', label: ASK_FIRST_LABEL, value: askFirstWords(afv ?? [], bnv ?? BAN_DEFAULT), from: afv ? af.from : 'default', when: 'brief' })
  row({ id: 'ban_risk', label: BAN_LABEL, value: banWords(bnv ?? BAN_DEFAULT), from: bnv ? bn.from : 'default', when: 'brief' })
  const rv = pickOf(l, 'reviewer')
  row({ id: 'reviewer', label: 'Reviewer', value: rv.from === 'default' ? 'The other CLI, else the task’s own' : pickWords(rv.pick), from: rv.from, when: 'brief', pick: rv.plain ?? rv.pick, ...(pickNote(rv) ? { note: pickNote(rv) } : {}) })
  const m = valueOf(l, 'tasks', 'merge')
  // #603: Shepherdr's default is Prototype's, On its own when checks pass
  row({ id: 'merge', label: 'Merge', value: MERGE_WORDS[String(m.v)] ?? MERGE_WORDS.checks!, from: MERGE_WORDS[String(m.v)] ? m.from : 'default', when: 'ready' })
  // fork #730: read at each merge itself (main_breaks.py), never kept on the task
  const mb = valueOf(l, 'tasks', MAIN_BREAKS_KEY)
  const mbv = mainBreaksOf(mb.v)
  row({ id: MAIN_BREAKS_KEY, label: MAIN_BREAKS_LABEL, value: MAIN_BREAKS.find(([v]) => v === (mbv ?? MAIN_BREAKS_DEFAULT))![1], from: mbv ? mb.from : 'default', when: 'merge' })
  // dmalis/shepherdr#1154: read at each merge itself (land_line.py), never kept on the task
  const lu = valueOf(l, 'tasks', LAND_UP_TO_DATE_KEY)
  const luv = landUpToDateOf(lu.v)
  row({ id: 'land_up_to_date', label: LAND_UP_TO_DATE_LABEL, value: onOff(luv ?? LAND_UP_TO_DATE_DEFAULT), from: luv === null ? 'default' : lu.from, when: 'merge' })
  const p = valueOf(l, 'tasks', 'proof')
  // #603: off unless set (Prototype's)
  row({ id: 'proof', label: 'Proof', value: onOff(has(p.v) && p.v !== false), from: p.from, when: 'brief-ready' })
  const d = valueOf(l, 'tasks', 'decides')
  const dv = decidesOf(d.v)
  row({ id: 'decides', label: DECIDES_LABEL, value: decidesWords(dv ?? DECIDES_DEFAULT), from: dv ? d.from : 'default', when: 'brief' })
  // dmalis/shepherdr#643: the vision file a task's brief gets (vision.py path_of): its path, off for the project (false or
  // an off word), or off for everything by the plugin's switch, Everywhere's plugins_off (base.plugin_off). A value
  // that isn't a path inside the project is the default.
  const pluginOff = Array.isArray(l.everywhere?.plugins_off) && l.everywhere.plugins_off.includes(VISION_PLUGIN)
  const vs = valueOf(l, 'tasks', VISION_KEY)
  const vsOff = visionIsOff(vs.v)
  const vsPath = !vsOff && typeof vs.v === 'string' && !visionPathProblem(vs.v) ? vs.v.trim() : undefined
  row({ id: 'vision', label: VISION_LABEL, value: pluginOff || vsOff ? 'Off' : vsPath ?? VISION_DEFAULT, from: pluginOff ? 'everywhere' : vsOff || vsPath ? vs.from : 'default', when: 'brief',
    ...(pluginOff ? { note: PLUGIN_OFF } : vsOff ? {} : { path: true }) })
  // fork #616: judged at ready and again at the merge itself (vision_hold.py); with the vision off, nothing is held
  const vc = valueOf(l, 'tasks', VISION_CHANGES_KEY)
  const vcv = visionChangesOf(vc.v)
  const visionOff = pluginOff || vsOff
  row({ id: 'vision_changes', label: VISION_CHANGES_LABEL, value: visionChangesWords(vcv ?? VISION_CHANGES_DEFAULT), from: vcv ? vc.from : 'default', when: 'ready',
    ...(visionOff ? { note: 'Project vision is off here, so nothing is held' } : {}) })
  const aa = valueOf(l, 'tasks', 'ask_after')
  row({ id: 'ask_after', label: ASK_AFTER_LABEL, value: askAfterWords(has(aa.v) ? askAfterOf(aa.v) : ASK_AFTER_DEFAULT), from: aa.from, when: 'wait' })
  // fork #730 slice 4: the repo's Daily note (daily_note.py), read each morning
  const dn = valueOf(l, 'tasks', DAILY_NOTE_KEY)
  const dnv = dailyNoteOf(dn.v)
  row({ id: 'daily_note', label: DAILY_NOTE_LABEL, value: onOff(dnv ?? DAILY_NOTE_DEFAULT), from: dnv === null ? 'default' : dn.from, when: 'daily' })
  // fork #794: advice in the brief's Settings block (and each review round's prompt, the Assistant's note)
  const bl = valueOf(l, 'tasks', BUILD_TO_LAST_KEY)
  const blv = buildToLastOf(bl.v)
  row({ id: 'build_to_last', label: BUILD_TO_LAST_LABEL, value: onOff(blv ?? BUILD_TO_LAST_DEFAULT), from: blv === null ? 'default' : bl.from, when: 'brief' })
  // dmalis/shepherdr#1118: read by the tick each time a task its infrastructure stopped could start again
  const rs = valueOf(l, 'tasks', RECOVER_KEY)
  const rsv = recoverOf(rs.v)
  row({ id: 'recover_stopped', label: RECOVER_LABEL, value: onOff(rsv ?? RECOVER_DEFAULT), from: rsv === null ? 'default' : rs.from, when: 'stopped' })
  // dmalis/shepherdr#1148: read by the tick each time a task its agent's plan limit stopped could carry on
  const lc = valueOf(l, 'tasks', LIMIT_KEY)
  const lcv = limitOf(lc.v)
  row({ id: 'limit_carry_on', label: LIMIT_LABEL, value: onOff(lcv ?? LIMIT_DEFAULT), from: lcv === null ? 'default' : lc.from, when: 'limit' })
  const w = pickOf(l, 'worker')
  // with no CLI set and no start command, Claude Code (settings.py worker_pick)
  row({ id: 'agent', label: 'Task agent', value: pickWords(w.from === 'default' ? { agent: 'claude' } : w.pick) || 'Claude Code', from: w.from, when: 'launch',
    pick: w.command ? w.plain ?? {} : { agent: 'claude', ...w.pick }, ...(w.command ? { cmd: w.pick } : {}),
    ...(pickNote(w) ? { note: pickNote(w) } : {}) })
  // a folder without git works in itself (settings.py worktrees_on); plain: its task list says it isn't a git repo
  const wt = valueOf(l, 'tasks', 'worktrees')
  if (opts.plain) row({ id: 'checkout', label: 'Checkout', value: 'In the folder itself', from: 'default', when: 'added', note: 'Not a git repo, so its tasks work in the folder itself' })
  else row({ id: 'checkout', label: 'Checkout', value: wt.v === false ? 'In the folder itself' : 'Its own worktree', from: wt.from, when: 'added', ...(wt.v === false ? {} : { note: 'In a git repo; a folder without git works in itself' }) })
  if (opts.plain) return out
  // a base set here is kept when a task is added (commands.py set_base); none: the folder's branch when its worktree is
  // made (launch.py)
  const b = valueOf(l, 'tasks', 'base')
  const base = typeof b.v === 'string' ? b.v.trim() : ''
  row({ id: 'base', label: 'Base branch', value: base || 'The folder’s current branch', from: base ? b.from : 'default', when: base ? 'added' : 'worktree' })
  return out
}

const decidesWords = (v: string) => DECIDES.find(([x]) => x === v)?.[1] ?? v
const NOT_GREEN_LABEL = 'When review isn’t fully green', ASK_FIRST_LABEL = 'Ask me first for'
const notGreenWords = (v: NotGreen) => NOT_GREEN.find(([x]) => x === v)![1]
/** the person's phrases, and ban risk while Ban risk is Ask me (landing.BUILT_IN; off: dmalis/shepherdr#801) */
const askFirstWords = (items: string[], ban: BanRisk) => ban !== 'ask' ? (items.length ? items.join(', ') : 'Nothing')
  : items.length ? `${items.join(', ')}, and ban risk` : 'Only ban risk'
const banWords = (v: BanRisk) => BAN.find(([x]) => x === v)![1]

/** The task page's rows: its project's (its own space's, for an older settings file), with what the task set itself,
 *  what its brief, its launch, its wait or its ready kept (beside what the project gives now), and what holds it. What
 *  its record doesn't say stays not recorded. */
export function taskApplies(project: AppliesRow[], f: TaskSettingFacts, t: Pick<Task, 'status' | 'checksWait' | 'waitsWhy' | 'mergeFailed' | 'wait' | 'reviewerNotice' | 'started'>, owner?: WaitOwner | null, now = Date.now()): AppliesRow[] {
  const rows = f.applies ?? project
  const at = (id: AppliesRow['id']) => rows.find((r) => r.id === id)
  const set = f.set ?? {}
  const brief = f.brief
  const lk = f.landingKept   // fork #730
  const started = !!f.launched
  const out: AppliesRow[] = []
  const push = (id: AppliesRow['id'], over: Partial<AppliesRow> | null) => {
    const base = at(id)
    if (!base && !over) return
    const r = { ...base!, ...(over ?? {}), id } as AppliesRow
    // a value kept or set for this task beside what the project gives new tasks now (not Herdr's own default: its words
    // say what happens, not a value to compare)
    if (base && over && (over.from === 'task' || over.kept) && over.value !== undefined && over.value !== base.value && !('usual' in over) && base.from !== 'default') r.usual = base.value
    delete r.covered
    delete r.pick
    out.push(r)
  }
  // Review: its own --set, else its brief's, else the project's (not started yet)
  const ownReview = set.review !== undefined ? set.review === 'on' : set.review_rounds !== undefined ? set.review_rounds > 0 : undefined
  const projOn = at('review')?.value
  const reviewOn = ownReview ?? (brief ? brief.on : !!projOn && projOn !== 'Off')
  // on: as many reviewers as its project's (a project that has none: one)
  const revWords = (on: boolean) => (!on ? 'Off' : projOn && projOn !== 'Off' && projOn !== 'On' ? projOn : reviewersWords('one'))
  push('review', ownReview !== undefined ? { value: revWords(ownReview), from: 'task' }
    : brief ? { value: revWords(brief.on), from: fromBy(brief.by), kept: true } : null)
  if (reviewOn) {
    const added = f.roundsAdded ?? 0
    const plus = addedWords(added, f.roundGrants)   // dmalis/shepherdr#617: who added each
    const projRounds = Number(/^\d+/.exec(at('rounds')?.value ?? '')?.[0]) || ROUNDS_DEFAULT
    const usual = { usual: rounds(projRounds) }
    const own = set.review_rounds !== undefined && set.review_rounds > 0 ? set.review_rounds : 0
    // a cap its brief's words set (brief_rounds.py), then one set for it by hand (edit tells a running task at once)
    if (own && f.briefRounds === own) push('rounds', { value: rounds(own + added), from: 'task', kept: true, when: 'brief', ...usual, note: notes('Its brief set it, before settings decided', plus) })
    else if (own) push('rounds', { value: rounds(own + added), from: 'task', when: 'round', ...usual, ...(plus ? { note: plus } : {}) })
    // its own count, even 0, sets its brief's aside (settings.py show: "review_rounds" in its --set)
    else if (brief?.rounds && set.review_rounds === undefined) push('rounds', { value: rounds(brief.rounds + added), from: fromBy(brief.roundsBy), kept: true, ...(brief.rounds !== projRounds ? usual : {}), ...(plus ? { note: plus } : {}) })
    else if (at('rounds')?.from === 'default') push('rounds', { value: rounds(ROUNDS_DEFAULT + added), from: 'default', ...(plus ? { note: plus } : {}) })
    else push('rounds', added ? { value: rounds(projRounds + added), note: plus } : null)
    push('must_fix', set.must_fix ? { value: MUST[set.must_fix] ?? set.must_fix, from: 'task' } : null)
    if (!lk && (brief || f.finalKept || set.final_check)) {
      // fork #730: a task started before the landing switches keeps its old path to the end (landing.covers)
      // Final check: its own, else its brief's, else an older handoff's, else the project's (review_records.py
      // final_check), and only in its own worktree where reviewer records cover it
      const pfc = at('final_check')
      const fc: Partial<AppliesRow> & { on: boolean } = set.final_check ? { on: set.final_check === 'on', from: 'task' }
        : brief && brief.finalCheck !== undefined ? { on: brief.finalCheck, from: brief.finalCheck ? fromBy(brief.finalCheckBy) : 'unknown', kept: true }
          : f.finalKept ? { on: f.finalKept.on, from: f.finalKept.on ? fromBy(f.finalKept.by) : 'unknown', kept: true }
            : { on: pfc?.value === 'On' || /^Set to On/.test(pfc?.note ?? ''), from: pfc?.from ?? 'unknown' }
      const covered = f.records ?? pfc?.covered !== false
      const { on, ...shown } = { label: 'Final check', when: 'brief' as const, ...fc }
      if (f.mode && f.mode !== 'worktree') push('final_check', { ...shown, value: 'Off', note: on ? 'Set to On, but it needs a task in its own worktree' : 'Only for a task in its own worktree' })
      else if (!covered) push('final_check', { ...shown, value: 'Off', note: on ? `Set to On. ${NO_RECORDS} for it` : `${NO_RECORDS} for it` })
      else push('final_check', pfc && !fc.from && covered === pfc.covered ? null : { ...shown, value: onOff(on), note: undefined })
      push('extra_rounds', null)   // dmalis/shepherdr#617: its project's, read when a round is asked for
    }
    // fork #730: what lands when review isn't fully green, as its brief kept it (landing.keep), else the project's
    push('not_green', lk ? { label: NOT_GREEN_LABEL, when: 'brief', value: notGreenWords(lk.notGreen), from: fromBy(lk.notGreenBy), kept: true } : null)
    // Reviewer: the one its brief kept starts every round (review_records.py start); its own pick, from its next brief,
    // over the project's field by field (settings.py reviewer_pick: another CLI starts from its own defaults)
    const pr = at('reviewer')?.pick ?? {}
    const or = f.reviewer
    const resolved = or && (or.agent || or.model || or.effort)
      ? { ...(or.agent && or.agent !== pr.agent ? { agent: or.agent } : pr), ...(or.model ? { model: or.model } : {}), ...(or.effort ? { effort: or.effort } : {}) } : undefined
    const ownPick = resolved ? (resolved.agent ? pickWords(resolved) : `The other CLI · ${pickWords(resolved)}`) : undefined
    const kept = f.reviewerKept ? pickWords(f.reviewerKept) : undefined
    const sameCli = !!kept && (at('reviewer')?.value ?? '').startsWith(kept)
    // dmalis/shepherdr#601: a Reviewer its brief couldn't apply (signed out, too old, not installed), in its own words
    const miss = t.reviewerNotice ? { notApplied: t.reviewerNotice } : null
    push('reviewer', kept ? { value: kept, from: 'unknown', kept: true, note: undefined, ...(sameCli ? { usual: undefined } : {}),
      ...(ownPick && ownPick !== kept ? { pending: `Its own pick, from its next brief: ${ownPick}` } : {}), ...miss }
      : ownPick ? { value: ownPick, from: 'task', note: undefined, ...miss } : miss)
  }
  // fork #730: the person's Ask me first items, as its brief kept them, else the project's (a task started before them
  // has none of its own)
  // Ban risk: as its brief kept it; a brief from before the switch keeps Ask me, its value then, as landing.ban_risk
  // does (#801: never the project's Off for a task that still waits); none yet: the project's
  const ban: BanRisk = lk ? lk.banRisk ?? BAN_OLD : BAN.find(([, w]) => w === at('ban_risk')?.value)?.[0] ?? BAN_DEFAULT
  if (lk || !(brief || f.finalKept)) {
    push('ask_first', lk ? { label: ASK_FIRST_LABEL, when: 'brief', value: askFirstWords(lk.askFirst, ban), from: lk.askFirst.length ? fromBy(lk.askFirstBy) : 'default', kept: true } : null)
    push('ban_risk', lk ? { label: BAN_LABEL, when: 'brief', value: banWords(ban), from: lk.banRisk ? fromBy(lk.banRiskBy ?? null) : 'default', kept: true } : null)
  }
  // Merge: set when it said ready (or was accepted) and kept since; before that its own, else the project's. What holds
  // it now beside it.
  const hold = mergeHold(f, t)
  // today's Merge beside the one it kept, when its value or its source differs (beside)
  const pm = at('merge')
  const today = (v: string, from: AppliesFrom) => beside(pm, v, from)
  if (f.mode === 'here') push('merge', { value: 'Nothing to merge', from: 'default', note: 'It works in the folder itself; you mark it as done' })
  else if (f.autoMerge) {
    const from: AppliesFrom = set.merge === f.autoMerge ? 'task' : 'unknown'
    push('merge', { value: MERGE_WORDS[f.autoMerge]!, from, kept: true, ...today(MERGE_WORDS[f.autoMerge]!, from), ...(hold ? { hold } : {}) })
  } else if (f.handedIn) {
    // ready and the person's: its saved line says it was Ask me and where that came from (waits.py
    // waits_why, MERGE_WHERE), else a hold or nothing to merge made it so and what it was set to then isn't kept
    const ww = t.waitsWhy ?? ''
    const ask = /only when you say so/.test(ww)
    const from = ask ? mergeWhere(ww) : 'unknown'
    push('merge', mergeDecides(ww) ? { value: MERGE_WORDS.decides!, from, kept: true, when: 'ready', ...today(MERGE_WORDS.decides!, from), ...(hold ? { hold } : {}) }
      : ask ? { value: MERGE_WORDS.ask!, from, kept: true, when: 'ready', ...today(MERGE_WORDS.ask!, from), ...(hold ? { hold } : {}) }
      // #1116: its landing is its Assistant's to decide (a ban-risk flag, words its list doesn't hold): whom it waits on,
      // never "Waits for you"; what Merge was set to when it said ready isn't kept in that line
      : assistantLands(ww) ? { value: WAITING_ON, from, kept: true, when: 'ready', note: 'Its landing decision is with Shepherdr; what Merge was set to when it said ready isn’t recorded', ...today('', from), ...(hold ? { hold } : {}) }
      : f.holds?.proof ? { value: MERGE_WORDS.checks, from, kept: true, when: 'ready', ...today('', from), ...(hold ? { hold } : {}) }
        : { value: 'Waits for you', from, kept: true, when: 'ready', note: 'What it was set to when it said ready isn’t recorded', ...today('', from), ...(hold ? { hold } : {}) })
  }
  else push('merge', { ...(set.merge ? { value: MERGE_WORDS[set.merge] ?? set.merge, from: 'task' as const } : {}), ...(hold ? { hold } : {}) })
  push('proof', set.proof ? { value: onOff(set.proof === 'on'), from: 'task' } : null)
  // Who decides: what its latest brief said; started before the setting existed, its brief said you (history unknown)
  const dk = f.decidesKept
  push('decides', dk ? { value: decidesWords(dk.value), from: fromBy(dk.by), kept: true }
    : started ? { value: decidesWords(DECIDES_OLD), from: 'unknown', kept: true, note: 'Started before this setting: its brief said you' }
      : set.decides ? { value: decidesWords(set.decides), from: 'task' } : null)
  // dmalis/shepherdr#643, Project vision: the file its brief kept as it started (vision.py take), who set its path then
  // (none: Herdr's default) and today's beside it. Started with none kept (before this setting, or with it off): not
  // recorded, never a guess. Not started: its own --set over the project's, unless the plugin is off (then none is read).
  const pv = at('vision')
  const vk = f.visionKept
  const pluginNote = pv?.note === PLUGIN_OFF ? PLUGIN_OFF : undefined
  if (vk) {
    const from = fromBy(vk.by)
    const state = VISION_STATE[vk.state]
    push('vision', { value: vk.path, path: true, from, kept: true, when: 'brief', note: notes(state && `The file was ${state} when it started`, pluginNote), ...beside(pv, vk.path, from) })
  } else if (started || !!t.started) {
    // its first agent's start time counts too: an older record may keep no launch command
    push('vision', { value: 'None kept', path: undefined, from: 'unknown', kept: true, when: 'brief', note: notes('It started before this setting, or with Project vision off', pluginNote), ...beside(pv, 'None kept', 'unknown') })
  } else if (set.vision !== undefined && !pluginNote) push('vision', { value: visionIsOff(set.vision) ? 'Off' : String(set.vision), path: visionIsOff(set.vision) ? undefined : true, from: 'task', note: undefined })
  else push('vision', null)
  // Changes to the vision file (fork #616): its own --set, an override; shepherdr-task doesn't record who set it. What holds
  // its merge for it beside it.
  const vcOwn = visionChangesOf(set.vision_changes)
  const vcHold = f.holds?.vision && t.status !== 'done' ? f.holds.vision : undefined
  push('vision_changes', vcOwn ? { value: visionChangesWords(vcOwn), from: 'task', note: 'Set for this task only; who set it isn’t recorded', ...(vcHold ? { hold: vcHold } : {}) }
    : vcHold ? { hold: vcHold } : null)
  // Late after: an open wait keeps the time it opened with (its deadline); whose it is now, as Needs you counts it
  // (owner: its action in attention.ts, the one projection: handed up, or no Shepherdr in its space). Past its time it
  // is late, Shepherdr's still (#883)
  const w = t.wait
  if (w && w.deadline > 0 && w.first > 0 && w.deadline >= w.first) {
    const mine = owner?.owner === 'you'
    const hold = mine ? (owner!.up === 'asked' ? 'Shepherdr handed it to you' : owner!.up === 'no-shepherdr' ? 'Yours now: no Shepherdr runs in its space' : 'This wait is yours now')
      : owner?.deadline && !w.statement ? (owner.late ? `Late since ${clock(owner.deadline)}` : owner.deadline > now ? `Late at ${clock(owner.deadline)} if Shepherdr hasn't settled it` : undefined) : undefined
    const note = mine ? undefined : w.statement ? 'Its agent asked nothing, so it is never late' : w.up?.settled ? 'Answered, so its time no longer counts' : LATE_IS_NOT_YOURS
    push('ask_after', { value: askAfterWords(Math.round((w.deadline - w.first) / 60_000)), from: 'unknown', kept: true, ...(hold ? { hold } : {}), ...(note ? { note } : {}) })
  } else push('ask_after', null)
  // Task agent: the next start's pick (its own over the project's)
  // (settings.py worker_pick and worker_argv): an older start command, unless its own model, effort, speed or
  // permission sets it aside, or its own CLI differs; another CLI starts from its own defaults
  const pa = at('agent')?.pick ?? {}
  const cmd = at('agent')?.cmd
  const o = f.ownAgent
  const other = !!o?.agent && o.agent !== pa.agent
  const next = cmd && !o?.model && !o?.effort && !o?.speedOrPerm && !other ? cmd
    : o ? { agent: 'claude', ...(other ? { agent: o.agent } : pa), ...strip({ model: o.model, effort: o.effort }), ...(o.speed ? { fast: SPEED[o.speed] } : {}) }
      : cmd ?? pa
  const nextWords = next ? pickWords(next) : undefined
  if (f.launched) {
    // a restart starts its last command again unless its pick was edited after it (commands.py restart_argv)
    const nowWords = pickWords(f.launched)
    const edited = (f.pickAt ?? 0) > (f.launchedAt ?? 0)
    // its tier counts too (argv_speed): a Fast launch whose pick went back to Standard starts Standard
    const tier = (p: { fast?: unknown } | undefined) => p?.fast ?? false
    const changed = edited && !!next && (nextWords !== nowWords || tier(next) !== tier(f.launched))
    const restart = changed ? `${nextWords}${tier(next) === false && tier(f.launched) !== false ? ' · Standard' : ''}` : undefined
    push('agent', { value: nowWords, from: 'unknown', kept: true, note: edited ? undefined : 'A restart starts it the same way',
      ...(restart ? { pending: `Next start: ${restart}`, usual: undefined } : {}) })
  } else if (f.queued) {
    // its queue entry starts the agent chosen then (tick.py: queue.argv first)
    push('agent', { value: pickWords(f.queued), from: 'unknown', kept: true, when: 'queued', note: undefined })
  } else push('agent', { ...(nextWords ? { value: nextWords } : {}), ...(o ? { from: 'task' as const, note: undefined } : {}) })
  // Checkout: set when it was added, by an edit or a start since (commands.py cmd_edit, cmd_start: the record can't
  // tell which); base: its own, set when it was added or by an edit before it started (the same fields either way), a
  // setting's when it was added (base_by), else the folder's branch when its worktree was made, or moved since
  // (stack.py move)
  if (f.mode) push('checkout', { value: f.mode === 'here' ? 'In the folder itself' : 'Its own worktree', from: 'unknown', kept: true, when: 'unrecorded', note: undefined })
  if (f.mode === 'worktree') {
    const fromProject = f.baseBy === 'space' || f.baseBy === 'repo'
    push('base', f.baseMoved && f.base ? { value: f.base, from: 'unknown', kept: true, when: 'moved' }
      : f.baseSet ? { value: f.base ?? '', from: fromProject ? 'unknown' : 'task', kept: true, when: fromProject ? 'added' : 'unrecorded', ...(fromProject ? { note: 'A setting’s base when it was added' } : {}) }
      : f.base ? { value: `${f.base}, the folder’s branch then`, from: 'default', kept: true, when: 'worktree' }
        : { value: 'The folder’s current branch', from: 'default', when: 'worktree' })
  }
  // dmalis/shepherdr#617: who set its own Review, Review rounds, Final check, Merge and Who decides
  const field: Partial<Record<AppliesRow['id'], Field>> = { review: 'review', rounds: 'review_rounds', final_check: 'final_check', merge: 'merge', decides: 'decides', proof: 'proof' }
  for (const r of out) {
    const k = field[r.id]
    const who = k && r.from === 'task' ? whoSet(f, k) ?? (k === 'review' ? whoSet(f, 'review_rounds') : undefined) : undefined
    if (who) r.note = notes(who, r.note)
  }
  return out
}

/** where a saved "only when you say so" line says its Merge came from (waits.py waits_why and MERGE_WHERE) */
function mergeWhere(line: string): AppliesFrom {
  if (/this task was set to/.test(line)) return 'task'
  const where: [string, AppliesFrom][] = [['in this repo', 'project'], ['in this space', 'project'], ['on this machine', 'legacy'], ['in every space', 'everywhere'], ['by default', 'default']]
  return where.find(([w]) => line.includes(`${w},`) || line.includes(`${w} tasks`))?.[1] ?? 'unknown'
}
/** a task's own speed in its CLI's terms (settings.py SPEEDS) */
const SPEED: Record<string, AgentPick['fast']> = { regular: false, fast: true, ultrafast: 'ultrafast' }
const strip = (p: Record<string, unknown>) => Object.fromEntries(Object.entries(p).filter(([, v]) => has(v) && v !== ''))
const clock = (ms: number) => new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' }).format(ms)
/** core/tasks.js readyWait's words that say only that it merges by itself, not what it waits on */
const ITSELF = new Set(['Merging', 'Merges once its checks pass'])

/** what holds its merge now, in a few words, from what shepherdr-task already keeps (proof_hold, review_risk, a failed
 *  merge, its checks' wait, GitHub's approval, queue or limit as its row says them, why a Ready task waits for the
 *  person). Ready to merge by itself with no such cause kept (an issue line GitHub doesn't show yet, say): not recorded */
/** dmalis/shepherdr#882: a Ready task's saved line says its merge waits for its checks, then its Assistant's landing
 *  decision (landing.py WAITING_FOR_CHECKS, MERGE_UNBOUND): Merge is Your Assistant decides, and the wait is its */
export const assistantLands = (ww?: string) => /^(Waits for its Assistant['’]s landing decision|Waiting for checks: its Assistant decides)/.test(ww ?? '')
/** of those, the ones Merge's own Your Assistant decides made (MERGE_UNBOUND, WAITING_FOR_CHECKS): a ban-risk flag's
 *  wait (BAN_UNBOUND, Ban risk: My Assistant decides) is its Assistant's too, under any Merge */
export const mergeDecides = (ww?: string) => /^(Waits for its Assistant['’]s landing decision: Merge is Your Assistant decides|Waiting for checks: its Assistant decides)/.test(ww ?? '')

export function mergeHold(f: TaskSettingFacts, t: Pick<Task, 'status' | 'checksWait' | 'waitsWhy' | 'mergeFailed'>): string | undefined {
  if (t.status === 'done') return undefined
  if (f.holds?.proof) return 'Waiting for proof'
  if (f.holds?.risk) return 'Waiting for you: its reviewer marked it a risky change'
  if (f.holds?.vision) return f.holds.vision   // fork #616: its own words (an unreadable change says so)
  if (f.onHold) return f.onHold   // fork #730: its Assistant held its landing
  if (t.mergeFailed) return `Last merge failed: ${t.mergeFailed}`
  if (t.checksWait?.line) return t.checksWait.line
  if (f.mergeWait && !ITSELF.has(f.mergeWait)) return f.mergeWait
  // GitHub's approval holds a merge the person asks for too (github.py merge_checks)
  if (f.needsApproval) return 'Needs an approval on GitHub'
  if (t.status === 'ready' && t.waitsWhy) return t.waitsWhy
  // back at work from Ready (its issue link, a failed merge): nothing merges until it says ready again
  if (f.backWhy) return `Back at work: ${f.backWhy}`
  if (f.mergeWait) return 'Waiting to merge by itself; what it waits on isn’t recorded'
  return undefined
}

/** Built in: what Herdr does on its own, with its timings, so nothing that decides how work goes is hidden
 *  (wait_record.py ASK_AFTER_MIN, checkwait.py SLOW_OVER and SLOW_NONE, settings.py's 3 rounds and Must fix major,
 *  proof_hold.py, review_risk.py, waits.py closes_alone; a web send's, web/src/outbox.ts prune and send.ts, dmalis/shepherdr#598) */
export const SLOW_OVER_MIN = 10
export const SLOW_NONE_MIN = 30
export const BUILT_IN: { label: string; words: string; issue?: number }[] = [
  { label: ASK_AFTER_LABEL, words: `With nothing set, a wait Shepherdr hasn't settled shows as late after ${ASK_AFTER_DEFAULT} minutes. ${LATE_IS_NOT_YOURS}` },
  { label: 'Slow checks', words: `A GitHub check is called slow at twice its usual time or ${SLOW_OVER_MIN} minutes past it, whichever is later; with no usual time, after ${SLOW_NONE_MIN} minutes.` },
  { label: 'Review rounds', words: `A task with review on and no count set gets ${ROUNDS_DEFAULT} rounds. Must fix is major and up unless set.` },
  { label: 'Proof', words: 'With Proof on and none yet, a merge that would happen on its own waits for you.' },
  { label: 'Ban risk', issue: 730, words: 'Each reviewer is asked whether a change could get an agent or provider account banned. If one says yes, the change waits for your yes, whatever Merge and When review isn’t fully green say, unless Ban risk is My Assistant decides: then your Assistant decides its landing, that line first, and its hold is still yours. With Ban risk Off, reviewers aren’t asked and nothing waits for it.' },
  { label: 'Nothing to merge', words: 'A task in its own worktree that changed nothing and left no new files closes by itself, unless its merge waits for you.' },
  { label: 'Open questions', issue: 639,
    words: 'A task’s question to its Assistant stays open until it’s answered or settled. Herdr’s own notices to the task never close it: a notice counts as Herdr’s only in the session of the agent Herdr sent it to, where it first arrived. A copy of one is a message like any other, except where Herdr can’t tell it from that delivery (its record of notices is missing, no longer has it, or a save failed): then the question stays open, never closed by Herdr’s own words. A few notices from before this record still count as messages. If a message to the task, or a newer question, closes it first, the task and its Assistant are both told: the task at its next rest, or at once when it asks the newer question, and its Assistant once one is running to take it, however long that takes, even after the task is archived. When Herdr can’t confirm its Assistant got it (a save failed, and its session doesn’t show it), it is told again rather than lost.' },
  { label: 'Extra review rounds', issue: 617,
    words: 'For a task started before When review isn’t fully green: Shepherdr adds a round on its own only as Shepherdr may add allowed, once its rounds are used and a review decision is left, one per decision. Past that it asks you once, with its recommendation, and the task waits.' },
  { label: 'Landing record', issue: 730,
    words: 'Before a task merges, its pull request and its task say how review ended (passed, last fix checked by Shepherdr but not re-reviewed, or merged anyway), what was left for a follow-up and who merged it. A follow-up says “filing pending” until its issue is filed.' },
  { label: 'Changes to a task', issue: 617,
    words: 'A task’s own Review, Review rounds, Merge and Approvals are yours (and Final check, for a task started before it was retired). When an agent asks to change one, the task asks you on its card, and nothing changes until you say yes. A brief’s words never change them.' },
  { label: 'Triage’s fixes', issue: 617,
    words: 'A fix Triage adds asks you before it merges when Triage says so, or when Triage blocked it. Its scoring runs have no review.' },
  { label: 'Unconfirmed sends', issue: 598,
    words: 'When the page can’t confirm that a message you sent arrived, it stays in its chat as Not yet confirmed, with Remove. Shepherdr never sends it again by itself. Its own late answer still confirms it while the page stays open; after a reload it stays, however old, until you remove it or its chat is gone.' },
]
