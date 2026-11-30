// Who merges a task that waits for you (dmalis/shepherdr#274; herdr-task's merge_ask.py): an agent's accept or merge of
// such a task is refused and kept as a request on its card ("Merge it? Shepherdr asked."), and a merged task keeps a
// receipt: who merged it, by which way, when and which commit. These are the service's reading of both and the app's
// words for them. The app's words name Shepherdr, never the Assistant.

export type MergeAsk = { id: string; by: string; how: 'accept' | 'merge'; at?: number }
export type ReceiptBy = 'person' | 'assistant' | 'agent' | 'setting' | 'github'
export type ReceiptVia = 'app' | 'terminal' | 'chat' | 'agent' | 'setting' | 'github'
export type Receipt = { by: ReceiptBy; via: ReceiptVia; at?: number; commit?: string }

const ID = /^[0-9a-f]{6,32}$/
const SHA = /^[0-9a-f]{7,40}$/
const BY: ReceiptBy[] = ['person', 'assistant', 'agent', 'setting', 'github']
const VIA: ReceiptVia[] = ['app', 'terminal', 'chat', 'agent', 'setting', 'github']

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
export function receiptHow(r: Receipt): string {
  if (r.by === 'person') return r.via === 'app' ? 'by you in the app' : 'by you from your terminal'
  if (r.by === 'assistant') return 'by Shepherdr'
  if (r.by === 'agent') return 'by an agent'
  if (r.by === 'setting') return 'by its Merge setting'
  return 'on GitHub'
}

/** the receipt's one line: who and how, when, which commit ("Merged by you in the app · 14:02 · a1b2c3d"); lead
 *  false leaves out "Merged" where the line already says it ("Done and merged · by you in the app · …") */
export function receiptWords(r: Receipt, now = Date.now(), locale?: string, lead = true): string {
  const how = receiptHow(r)
  const parts = [lead ? `Merged ${how}` : how]
  if (r.at) {
    // as the app writes a time (web/src/states.ts timeWords): "14:02" today, "Mon 14:02" this week, else the date
    const d = new Date(r.at), hm = d.toLocaleTimeString(locale, { hour: 'numeric', minute: '2-digit' })
    parts.push(d.toDateString() === new Date(now).toDateString() ? hm
      : now - r.at < 6 * 86400_000 ? `${d.toLocaleDateString(locale, { weekday: 'short' })} ${hm}`
      : d.toLocaleDateString(locale, { day: 'numeric', month: 'short' }))
  }
  if (r.commit) parts.push(r.commit.slice(0, 7))
  return parts.join(' · ')
}
