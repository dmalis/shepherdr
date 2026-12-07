// Shepherdr's plain asks and idle spaces (dmalis/shepherdr, "Shepherdr's asks in Needs you"). A space's Shepherdr that
// ends its turn waiting on the person in plain chat words, not with its question card, still waits on them: this says
// when it does, from Shepherdr's own words, and when a space has stopped with work still to start.
// web/shared/attention.ts makes the ask one of the person's actions (red, counted in Needs you, never pushed: it is
// read off words, and the message itself already reached the bell); the space's row shows the idle one quietly
// (web/src/list.tsx).
//
// Precise on purpose (docs/specs/needs-you.md: too many alerts was the person's first complaint). Only the words count,
// never the reply bubbles (they end almost every reply) or what runs in the space. Shepherdr's newest words, with
// nothing the person wrote since, wait on the person when
// - they close on a direct question (not a throwaway "Anything else?"), or
// - they hand the next step to the person in so many words ("your call", "up to you", "your go-ahead"), or
// - their closing words ask the person for a step ("Two things are still waiting on you:", "you need to run the
//   deploy"): dmalis/shepherdr#1096, only the turn's closing paragraph (and the line leading into a closing list), never
//   said in the negative ("Nothing waits on you") or as a condition ("If you want it live, you need to…").
// Slack and Linear mark what waits on you (a mention, a review asked of you), not every message; GitHub keeps a review
// request until you act on it. So it lasts until the person answers, not until it is read.
import type { Place, Task } from './types.ts'

/** Shepherdr's newest words when they wait on the person, as the service read them off its chat for that turn */
export interface PlainAsk {
  /** the words a row shows: its question, else the words that hand over the next step, cut short */
  what: string
  /** the chat's turn it was read at (snapshot `last`): words from another turn never count */
  turn: number
  /** when it was said (ms), as its log has it: the row's since (#1096) */
  at?: number
  /** what it asks about, when that is one of the calls a space's settings can give its Assistant (askAbout); Needs
   *  decides whose it is (web/shared/needs.ts whoseCall) */
  about?: CallAbout
}

/** "Assistant keeps its own calls": the asks a space's settings can leave to its Assistant: landing a task (merge it,
 *  Mark as done), running a step again (a retry), restarting a stopped task or agent, and an optional check */
export type CallAbout = 'landing' | 'retry' | 'restart' | 'optional-check'

// precise on purpose, as the rest of this file: a word that names the step, in the ask itself
const ABOUT: [CallAbout, RegExp][] = [
  // an optional check first: "Should I run the optional device check?" is about the check, not a run
  ['optional-check', /\boptional\b[^.?!]*\b(checks?|tests?|verif\w*|steps?|reviews?)\b|\b(checks?|tests?|verif\w*)\b[^.?!]*\boptional\b/i],
  ['landing', /\b(merge|merging|land|landing)\b|\bmark (it |this |them |that )?(as )?done\b|\bmark as done\b/i],
  ['restart', /\b(restart|restarting|resume|resuming|relaunch)\b|\bstart (it|them|the \w+) (up )?again\b|\bbring (it|them) back\b/i],
  ['retry', /\b(retry|retrying|re-?run|rerunning)\b|\btry (it |that |this )?again\b|\brun (it|that|this|the \w+) again\b/i],
]

// dmalis/shepherdr#1173 (item 9): a preset (Prototype, Live product) is applied only by the person, so an ask whose action
// is switching to one is theirs, whatever else it says ("Live product … now that it is ready to merge, should I switch
// to it?" was told back as the Assistant's landing). Read off the action asked: "Should I merge the prototype UI?" lands.
const PRESET = /\bpresets?\b|\blive product\b/i
const SWITCH = /\b(switch\w*|mov(e|ing)|chang(e|ing)|apply\w*|adopt\w*|use|using|turn(ing)? on)\b/i

/** what an ask's words are about, when it is one of those calls: the first that names it, else undefined. context: the
 *  words around the ask (its closing paragraph), where the preset it switches to may be named */
export function askAbout(words: string, context = words): CallAbout | undefined {
  if (SWITCH.test(words) && (PRESET.test(words) || PRESET.test(context))) return undefined
  return ABOUT.find(([, re]) => re.test(words))?.[0]
}

/** a chat's newest message with words, the person's or its agent's (service/plain-ask.ts wordsOf) */
export interface LastWords { who: 'you' | 'agent'; text: string; at?: number }

const MAX = 120
const cut = (s: string) => (s.length > MAX ? `${s.slice(0, MAX - 1).trimEnd()}…` : s)
// markdown a line closes with (bold, code, a bracket, a quote) before its question mark is read
const plain = (s: string) => s.replace(/\*\*|__|`/g, '').replace(/\s+/g, ' ').trim()
const asks = (s: string) => /\?$/.test(s.replace(/[\s*_`)"'”’\]]+$/, ''))
const isList = (para: string) => para.split('\n').every((l) => /^\s*([-*•]|\d+[.)])\s/.test(l) || !l.trim())
const sentencesOf = (paras: string[]) => paras.flatMap((p) => p.split('\n')).flatMap((l) => plain(l).split(/(?<=[.?!])\s+/)).filter(Boolean)
// a closing offer that asks nothing in particular: the chat's own end, not a wait
const THROWAWAY = /^(is there )?(anything|something) else\b|^what(['’]s| is| now)? next\b|^(need|want) anything( else)?\b|^any (other )?questions\b/i
// the next step handed to the person in so many words
// #1096: a step asked of the person in the closing words, addressed to them
const ASKED = /\b((still )?(waits?|waiting) (on|for) you\b(?! to\b)|needs? you to|you(['’]ll| will)? (need|have) to|only you can|over to you|for you to \w+|(is|are) (still )?(yours|on you)\b|your turn\b|(please|kindly) (run|confirm|check|approve|merge|sign|add|set|send|deploy|restart|review|decide|reply|answer|revoke|try|open|paste))/i
// said in the negative just before it ("Nothing waits on you", "you don't need to"), or a condition ("If you want…")
const NEGATED = /\b(nothing|nobody|no one|none|not|never|no)\b|n['’]t\b/i
const CONDITION = /^(if|when|once|whenever|in case|should you|unless)\b/i
/** the sentence from its clause that asks the person for a step on (the action leads: "You need to run the deploy,
 *  since…"), else null */
function asksStep(sentence: string): string | null {
  if (CONDITION.test(sentence)) return null
  let from = 0
  for (const clause of sentence.split(/[:;,—–]\s*/)) {
    const at = sentence.indexOf(clause, from)
    from = at + clause.length
    const m = ASKED.exec(clause)
    if (!m) continue
    const before = clause.slice(0, m.index).trim().split(/\s+/).slice(-3).join(' ')
    if (NEGATED.test(before)) continue
    const rest = sentence.slice(at)
    return rest.charAt(0).toUpperCase() + rest.slice(1)
  }
  return null
}
const HANDOVER = /\b(your call|up to you|your (decision|choice|pick|go-ahead|go ahead|say-so|ok|okay)\b|you decide|waiting (on|for) your (answer|reply|word|go|decision|ok|okay)|which (one|option|way) (do you|would you|should i)|pick one)\b/i

/** the ask in Shepherdr's newest words, or null: none when the person wrote last, or when its words wait on nothing */
export function plainAskOf(m: LastWords | null | undefined, turn: number): PlainAsk | null {
  if (!m || m.who !== 'agent' || !m.text) return null
  // its own tags (reply bubbles, reactions, a reply's quote) and a no-reply never show as words
  const text = m.text.replace(/<hc\b[^>]*\/>/g, '').replace(/<hc\b[^>]*>[\s\S]*?<\/hc>/g, '').replace(/<no-reply\s*\/?>/g, '').trim()
  if (!text) return null
  const paras = text.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean)
  // its closing words: the last paragraph, and the one that leads into it when that is a list of options
  const last = paras.length - 1
  const closing = isList(paras[last]!) && last > 0 ? [paras[last - 1]!, paras[last]!] : [paras[last]!]
  const at = typeof m.at === 'number' && m.at > 0 ? { at: m.at } : {}
  // what it asks about: the words the row shows (before they are cut short), else the closing words they close
  // ("The optional device check can only run on a phone. Should I skip it?")
  const around = sentencesOf(closing).join(' ')
  const about = (s: string) => ((a) => (a ? { about: a } : {}))(askAbout(s, around) ?? askAbout(around))
  const q = sentencesOf(closing).findLast(asks)
  if (q && !THROWAWAY.test(q)) return { what: cut(q), turn, ...at, ...about(q) }
  const handed = sentencesOf(paras).find((s) => HANDOVER.test(s))
  if (handed) return { what: cut(handed), turn, ...at, ...about(handed) }
  // #1096: a step asked in its closing words; a line leading into a closing list says its first item too
  const lead = closing.length > 1 ? sentencesOf([closing[0]!]) : []
  const said = sentencesOf(closing).find((x) => asksStep(x) !== null)
  const step = said && asksStep(said)
  if (!said || !step) return null
  const listed = lead.includes(said) ? firstItem(closing[1]!) : ''
  const whole = listed ? `${step.replace(/[:\s]+$/, '')}: ${listed}` : step
  return { what: cut(whole), turn, ...at, ...about(whole) }
}

/** a list's first item, its marker off */
const firstItem = (list: string) => plain(list.split('\n').find((l) => l.trim()) ?? '').replace(/^([-*•]|\d+[.)])\s+/, '')

const RUNNING: ReadonlyArray<Task['status']> = ['work', 'merging', 'queued']
const inSpace = (t: Task, place: string) => t.place === place || !!t.also?.includes(place)
const open = (t: Task) => !t.archived && t.status !== 'done'

/** a task of the space's is at work, on its way in, or about to start by itself */
export const spaceRunning = (tasks: Task[], place: string) => tasks.some((t) => open(t) && inSpace(t, place) && RUNNING.includes(t.status))

/** Shepherdr's turn ended and its chat runs (it answers when the person writes) */
export const idleShepherdr = (p: Pick<Place, 'shepherdr' | 'status'>) => p.shepherdr !== 'stopped' && p.shepherdr !== 'none' && p.status !== 'work' && p.status !== 'need'

/** does the space's Shepherdr wait on the person in plain words now: its ask, else null */
export function asksYou(p: Place, last?: Record<string, number>): PlainAsk | null {
  const a = p.asks
  if (!a || p.archived || !idleShepherdr(p)) return null
  // words of another turn than the chat's newest say nothing of now
  if (last && p.chat && last[p.chat] !== undefined && Number(last[p.chat]) !== a.turn) return null
  return a
}

/** a space with nothing running and work waiting to start (tasks To do of its own): how many, else null. Quiet: the
 *  person sees that work there stopped, without a count of theirs */
export function spaceIdle(p: Place, tasks: Task[]): { todo: number } | null {
  if (p.archived || p.status === 'work' || spaceRunning(tasks, p.id)) return null
  const todo = tasks.filter((t) => open(t) && t.place === p.id && t.status === 'todo').length
  return todo ? { todo } : null
}

/** its mark on the space's row, short so a long space name keeps its room (the sidebar is narrow): "Idle · 2" */
export const idleWords = (n: number) => `Idle · ${n}`
/** what a screen reader hears after the space's name */
export const idleSaid = (n: number) => `idle, ${n} ${n === 1 ? 'task' : 'tasks'} up next`
