// What the service sends a page after the first snapshot and chat: only what changed (#1468). A busy machine's
// snapshot is over a megabyte (hundreds of tasks), and it was sent whole on every change, to every page.
//
// A snapshot patch, per top-level key: `set` (its new value, whole), `del` (gone), or `items`: a list whose every entry
// has its own string id (tasks, spaces, artifacts, needs) sends the entries that changed and the ids in their new order
// when that changed; a plain object (a record by key: screens, last, read) sends the keys that changed and the ones
// gone. The page applies it to the snapshot it has; one that can't (none yet) asks for the whole again.
//
// A chat patch keeps the first `keep` messages the page has, adds `add` after them, and takes the rest of the chat's
// fields from `chat` (all but messages).

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v)

/** a list made of entries with their own string ids: a key for each, in order (its id; one that repeats it, as the
 *  same artifact on two machines, its id and how many came before), else null */
export function idsOf(v: unknown): string[] | null {
  if (!Array.isArray(v)) return null
  const ids: string[] = []
  const seen = new Map<string, number>()
  for (const x of v) {
    const id = isObj(x) ? x.id : undefined
    if (typeof id !== 'string') return null
    const n = seen.get(id) ?? 0
    seen.set(id, n + 1)
    ids.push(n ? `${id}\u0000${n}` : id)
  }
  return ids
}

/** One top-level value, cut up so a later one compares part by part: a list by its entries' ids, a record by its
 *  keys, anything else whole. */
interface Part {
  json: string
  value: unknown
  items?: Map<string, string>
  ids?: string[]
  keys?: Map<string, string>
}
/** a snapshot as sent, cut up for diffing */
export interface Cut {
  json: string
  parts: Map<string, Part>
}

export function cut(snap: unknown): Cut {
  const parts = new Map<string, Part>()
  for (const [k, value] of Object.entries(isObj(snap) ? snap : {})) {
    const ids = idsOf(value)
    if (ids) {
      const items = new Map<string, string>()
      const list = value as Obj[]
      list.forEach((x, i) => items.set(ids[i]!, JSON.stringify(x)))
      parts.set(k, { json: '[' + list.map((_, i) => items.get(ids[i]!)).join(',') + ']', value, items, ids })
    } else if (isObj(value)) {
      const keys = new Map<string, string>()
      for (const [kk, vv] of Object.entries(value)) keys.set(kk, JSON.stringify(vv))
      parts.set(k, { json: JSON.stringify(value), value, keys })
    } else parts.set(k, { json: JSON.stringify(value) ?? 'null', value })
  }
  return { json: JSON.stringify(snap), parts }
}

export interface SnapPatch {
  set?: Obj
  del?: string[]
  items?: Record<string, { up?: Obj[]; at?: string[]; rm?: string[]; ids?: string[] }>
  keys?: Record<string, { set?: Obj; del?: string[] }>
}

/** What turns snapshot `a` into `b`; null when nothing changed. */
export function diff(a: Cut, b: Cut): SnapPatch | null {
  if (a.json === b.json) return null
  const p: SnapPatch = {}
  for (const [k, nb] of b.parts) {
    const na = a.parts.get(k)
    if (na && na.json === nb.json) continue
    if (na?.items && nb.items) {
      const up: Obj[] = []
      const at: string[] = []
      ;(nb.value as Obj[]).forEach((x, i) => {
        const id = nb.ids![i]!
        if (na.items!.get(id) !== nb.items!.get(id)) (up.push(x), at.push(id))
      })
      const rm = na.ids!.filter((id) => !nb.items!.has(id))
      const moved = rm.length || na.ids!.length !== nb.ids!.length || na.ids!.some((id, i) => nb.ids![i] !== id)
      ;(p.items ??= {})[k] = { ...(up.length ? { up, at } : {}), ...(rm.length ? { rm } : {}), ...(moved ? { ids: nb.ids } : {}) }
    } else if (na?.keys && nb.keys) {
      const set: Obj = {}
      const v = nb.value as Obj
      for (const [kk, j] of nb.keys) if (na.keys.get(kk) !== j) set[kk] = v[kk]
      const del = [...na.keys.keys()].filter((kk) => !nb.keys!.has(kk))
      ;(p.keys ??= {})[k] = { ...(Object.keys(set).length ? { set } : {}), ...(del.length ? { del } : {}) }
    } else (p.set ??= {})[k] = nb.value
  }
  const del = [...a.parts.keys()].filter((k) => !b.parts.has(k))
  if (del.length) p.del = del
  return p
}

/** Snapshot `snap` with patch `p` applied (a new object; entries that didn't change stay the same objects). */
export function apply<T>(snap: T, p: SnapPatch): T {
  const out: Obj = { ...(snap as Obj) }
  for (const k of p.del ?? []) delete out[k]
  for (const [k, v] of Object.entries(p.set ?? {})) out[k] = v
  for (const [k, d] of Object.entries(p.items ?? {})) {
    const old = Array.isArray(out[k]) ? (out[k] as Obj[]) : []
    const was = idsOf(old) ?? []
    const byId = new Map<string, Obj>(old.map((x, i) => [was[i]!, x]))
    d.up?.forEach((x, i) => byId.set(d.at![i]!, x))
    for (const id of d.rm ?? []) byId.delete(id)
    const ids = d.ids ?? was
    out[k] = ids.map((id) => byId.get(id)).filter((x): x is Obj => !!x)
  }
  for (const [k, d] of Object.entries(p.keys ?? {})) {
    const v: Obj = { ...(isObj(out[k]) ? (out[k] as Obj) : {}) }
    for (const kk of d.del ?? []) delete v[kk]
    Object.assign(v, d.set ?? {})
    out[k] = v
  }
  return out as T
}

export interface ChatPatch {
  keep: number
  add: unknown[]
  chat: Obj
}

/** What turns chat `a` (as last sent, with its messages' JSON) into `b`; null: send it whole (nothing in common). */
export function chatDiff(a: { msgs: string[] }, b: { messages: unknown[] }, bMsgs: string[]): Omit<ChatPatch, 'chat'> | null {
  let keep = 0
  while (keep < a.msgs.length && keep < bMsgs.length && a.msgs[keep] === bMsgs[keep]) keep++
  if (!keep) return null
  return { keep, add: b.messages.slice(keep) }
}

/** Chat `old` with patch `p` applied; null when `old` hasn't the messages it keeps (the page asks for it whole). */
export function chatApply<C extends { messages: unknown[] }>(old: C | undefined, p: ChatPatch): C | null {
  if (!old || old.messages.length < p.keep) return null
  return { ...(p.chat as unknown as C), messages: [...old.messages.slice(0, p.keep), ...p.add] }
}

// ---- Revisioned patches (core rebuild layer 12, docs/specs/layers/12-the-page.md) -------------------------------------
// The interface: subscribe(rev) -> patches | snapshot. Each snapshot the service publishes gets a revision,
// "<epoch>.<n>": the epoch is this run of the service, so a revision from before a restart is never taken for one of
// now. Each step names the revision it builds on (base) and the one it makes (rev). A page that comes back with the
// revision it has gets the steps since, or the snapshot whole when that base is gone (another run, no longer kept, or
// steps that would weigh more than the snapshot: a slow tab). The page and the phone screen are its adapters: follow().

/** one step: the patch that turns revision `base` into `rev` */
export interface FeedStep {
  base: string
  rev: string
  patch: SnapPatch
}
/** what a page is sent: the steps since its revision (none: it is current), or the snapshot whole (its JSON) */
export type Feeding = { type: 'patches'; rev: string; steps: FeedStep[] } | { type: 'snapshot'; rev: string; json: string }

/** how many steps, and how many bytes of them, a feed keeps for pages coming back */
export const FEED_KEEP = 64
export const FEED_BYTES = 1 << 20

export class Feed {
  private now: Cut | null = null
  private n = 0
  private steps: { step: FeedStep; bytes: number }[] = []
  private bytes = 0
  readonly epoch: string
  private keep: number
  private most: number

  constructor(o: { epoch?: string; keep?: number; bytes?: number } = {}) {
    this.epoch = o.epoch ?? `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
    this.keep = o.keep ?? FEED_KEEP
    this.most = o.bytes ?? FEED_BYTES
  }

  /** the revision of the snapshot published last (null: none yet) */
  get rev(): string | null {
    return this.now ? `${this.epoch}.${this.n}` : null
  }

  /** the snapshot as last published, cut up */
  get cut(): Cut | null {
    return this.now
  }

  /** what the feed keeps now, for its bound's tests and numbers */
  kept(): { steps: number; bytes: number } {
    return { steps: this.steps.length, bytes: this.bytes }
  }

  /** A new snapshot: its step from the one before (null: the first, or nothing changed). */
  publish(snapshot: unknown): FeedStep | null {
    const next = cut(snapshot)
    const was = this.now
    if (was && was.json === next.json) return null
    const base = this.rev
    this.now = next
    this.n++
    if (!was || !base) return null
    const step: FeedStep = { base, rev: this.rev!, patch: diff(was, next) ?? {} }
    const bytes = JSON.stringify(step).length
    this.steps.push({ step, bytes })
    this.bytes += bytes
    while (this.steps.length && (this.steps.length > this.keep || this.bytes > this.most)) this.bytes -= this.steps.shift()!.bytes
    return step
  }

  /** What a page at revision `rev` is sent (null: nothing published yet). */
  subscribe(rev: string | null | undefined): Feeding | null {
    const now = this.now, cur = this.rev
    if (!now || !cur) return null
    if (rev === cur) return { type: 'patches', rev: cur, steps: [] }
    const whole: Feeding = { type: 'snapshot', rev: cur, json: now.json }
    const from = rev ? this.steps.findIndex((s) => s.step.base === rev) : -1
    if (from < 0) return whole
    const since = this.steps.slice(from)
    // a slow tab far behind: the snapshot is cheaper than the steps
    if (since.reduce((n, s) => n + s.bytes, 0) >= now.json.length) return whole
    return { type: 'patches', rev: cur, steps: since.map((s) => s.step) }
  }
}

/** the message a Feeding goes as on the page's socket */
export function feedText(f: Feeding): string {
  return f.type === 'snapshot' ? `{"type":"snapshot","rev":${JSON.stringify(f.rev)},"snapshot":${f.json}}` : JSON.stringify(f)
}

/** What a page has after `f`: its revision and snapshot, or null when it can't build on what it has (a step whose base
 *  isn't its revision, a gap, a patch that won't apply): it keeps what it shows and asks for the snapshot whole. */
export function follow<T>(have: { rev: string | null; snap: T | null }, f: Feeding): { rev: string; snap: T } | null {
  if (f.type === 'snapshot') {
    try {
      return { rev: f.rev, snap: JSON.parse(f.json) as T }
    } catch {
      return null
    }
  }
  if (have.snap === null || have.rev === null) return null
  if (!f.steps.length) return f.rev === have.rev ? { rev: have.rev, snap: have.snap } : null
  let rev = have.rev, snap = have.snap
  try {
    for (const s of f.steps) {
      if (s.base !== rev) return null
      snap = apply(snap, s.patch)
      rev = s.rev
    }
  } catch {
    return null
  }
  return rev === f.rev ? { rev, snap } : null
}
