// Who merges a task that waits for you (dmalis/shepherdr#274; herdr-task's merge_ask.py): an agent's accept or merge of
// such a task is refused and kept as a request on its card ("Merge it? Shepherdr asked."), and a merged task keeps a
// receipt: who merged it, by which way, when and which commit. These are the service's reading of both and the app's
// words for them. The app's words name Shepherdr, never the Assistant.

export type MergeAsk = { id: string; by: string; how: 'accept' | 'merge'; at?: number }
export type ReceiptBy = 'person' | 'assistant' | 'agent' | 'setting' | 'github' | 'outside'
export type ReceiptVia = 'app' | 'terminal' | 'chat' | 'agent' | 'setting' | 'github' | 'outside'
export type Receipt = { by: ReceiptBy; via: ReceiptVia; at?: number; commit?: string }

const ID = /^[0-9a-f]{6,32}$/
const SHA = /^[0-9a-f]{7,40}$/
const BY: ReceiptBy[] = ['person', 'assistant', 'agent', 'setting', 'github', 'outside']
const VIA: ReceiptVia[] = ['app', 'terminal', 'chat', 'agent', 'setting', 'github', 'outside']

/** a request as herdr-task keeps it (merge_ask), or null */
export function mergeAskOf(v: unknown): MergeAsk | null {
  const a = v as { id?: unknown; by?: unknown; how?: unknown; at?: unknown } | null
  if (!a || typeof a !== 'object' || typeof a.id !== 'string' || !ID.test(a.id)) return null
  return { id: a.id, by: typeof a.by === 'string' ? a.by.slice(0, 40) : 'an agent', how: a.how === 'merge' ? 'merge' : 'accept', ...(typeof a.at === 'number' ? { at: a.at } : {}) }
}

/** a receipt as herdr-task keeps it (receipt), or null */
export function receiptOf(v: unknown): Receipt | null {
  const r = v as { by?: unknown; via?: unknown; at?: unknown; commit?: unknown } | null
  if (!r || typeof r !== 'object' || !BY.includes(r.by as ReceiptBy) || !VIA.includes(r.via as ReceiptVia)) return null
  return { by: r.by as ReceiptBy, via: r.via as ReceiptVia, ...(typeof r.at === 'number' ? { at: r.at } : {}),
    ...(typeof r.commit === 'string' && SHA.test(r.commit) ? { commit: r.commit } : {}) }
}

/** who asked, as the card says it */
export const askerWords = (by: string) => (by === 'the Assistant' || by === 'assistant' ? 'Shepherdr' : by === 'its worker' ? 'Its task agent' : 'An agent')

/** who merged it and how: "by you in the app", "on GitHub" */
export const receiptHow = (r: Receipt): string =>
  r.by === 'person' ? `by you ${r.via === 'app' ? 'in the app' : 'from your terminal'}`
    : ({ assistant: 'by Shepherdr', agent: 'by an agent', setting: 'by its Merge setting', outside: 'outside Shepherdr' } as Record<string, string>)[r.by] ?? 'on GitHub'

/** the receipt's one line: who and how, when (time: the app's own way to write one, web/src/states.ts timeWords),
 *  which commit ("Merged by you in the app · 14:02 · a1b2c3d"); lead false leaves out "Merged" where the line already
 *  says it ("Done and merged · by you in the app · …") */
export const receiptWords = (r: Receipt, time: (at: number) => string, lead = true): string =>
  [(lead ? 'Merged ' : '') + receiptHow(r), r.at && time(r.at), r.commit?.slice(0, 7)].filter(Boolean).join(' · ')
