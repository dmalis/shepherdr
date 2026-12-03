// The settings window (dmalis/shepherdr#995, docs/specs/layers/17b-settings-in-sections.md): sections on the left with
// search over them, the page on the right; on a phone a list of sections that each push in, the search over the list.
// Tasks, Review and Merge and landing share one scope at their top: Everywhere, or one project. The pages and their
// rows are settings.tsx's (Section), unchanged; this file only finds and opens them.
//
// PROTOTYPE (the demo's ?case=settings): three directions behind the prototype bar, A, B and C, to compare. The one
// picked stays; the others go before this layer merges.
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent as KE, type ReactNode, type RefObject } from 'react'
import type { Snapshot } from '@shared/types.ts'
import { isEverything, placeOf, spaceLabel } from '@shared/view.ts'
import type { IconName } from './icons.ts'
import { registry, setUI, useUI } from './kernel.ts'
import { calm } from './motion.ts'
import { ALL } from './settings-rows.tsx'
import { PARTS, Section } from './settings.tsx'
import { changedAt } from './settings-source.tsx'
import { findSettings, INDEX, PROJECT_SECTIONS, type Entry } from './settings-index.ts'
import { AppliesTo, RepoPicker } from './applies-to.tsx'
import { openDialog } from './overlay.tsx'
import { cx, I, IB, Row } from './ui.tsx'
import './settings-window.css'

const SPACE: [string, IconName][] = [['Space', 'hash'], ['Agents', 'agent'], ['Tasks', 'tasks'], ['Secrets', 'key']]
/** where a gap goes in the sidebar: after these sections */
const BREAKS = new Set(['Notifications', 'Secrets', 'Channels', 'Usage'])

type Look = 'a' | 'b' | 'c'
let lookNow: Look = 'a'
const lookSubs = new Set<() => void>()
function useLook(): [Look, (l: Look) => void] {
  const [, tick] = useState(0)
  useEffect(() => { const f = () => tick((n) => n + 1); lookSubs.add(f); return () => void lookSubs.delete(f) }, [])
  return [lookNow, (l) => { lookNow = l; lookSubs.forEach((f) => f()) }]
}

/* ---------- opening a row: its section, then the row in the middle, marked for a moment (macOS System Settings) ---------- */

let spot: string | null = null
/** open `sec` and, once its page is drawn, point at the row labelled `label` */
type Win = { scope: string; sec: string | null; repo?: string | null }
function go(s: Win, sec: string, label?: string) {
  spot = label ?? null
  setUI({ settings: { ...s, sec } })
}
/** a row's label as it shows: its own words, without the small print under them */
export function labelOf(row: Element): string {
  const n = row.querySelector(':scope > .n, .agr-n')
  if (!n) return ''
  if (n.classList.contains('agr-n')) return n.textContent?.trim() ?? ''
  return [...n.childNodes].filter((x) => x.nodeType === 3 || (x as Element).tagName === 'B').map((x) => x.textContent).join('').trim()
}
function useSpot(pg: RefObject<HTMLElement | null>, cur: string | null) {
  useLayoutEffect(() => {
    const want = spot
    spot = null
    const el = pg.current
    if (!el) return
    if (!want) { el.scrollTop = 0; return }
    // a page that comes later (laterView) may draw its rows a moment after: look again on the next frames
    let tries = 0, raf = 0
    const look = () => {
      const row = [...el.querySelectorAll('.srow')].find((r) => labelOf(r) === want)
      if (!row) { if (++tries < 20) raf = requestAnimationFrame(look); return }
      const unit = row.closest('.kset') ?? row
      unit.scrollIntoView({ block: 'center', behavior: calm() ? 'auto' : 'smooth' })
      unit.classList.remove('st-spot')
      void (unit as HTMLElement).offsetWidth
      unit.classList.add('st-spot')
      const ctl = unit.querySelector<HTMLElement>('button, input, textarea, [tabindex="0"]')
      ctl?.focus({ preventScroll: true })
    }
    look()
    return () => cancelAnimationFrame(raf)
  }, [cur])
}

/* ---------- what the window holds ---------- */

function useSections(snap: Snapshot, space: boolean): [string, IconName][] {
  const own = registry.settings.filter((x) => (space ? x.scope !== 'all' : x.scope !== 'space')).map((x) => [x.name, x.icon] as [string, IconName])
  if (space) return [...SPACE, ...own]
  const channels: [string, IconName][] = snap.stableMoves ? [['Channels', 'branch']] : []
  return [...ALL.slice(0, -2), ...channels, ALL.at(-2)!, ...own, ALL.at(-1)!]
}

/** every row search can find in this window, at this scope */
function entriesOf(snap: Snapshot, secs: string[], project: boolean): Entry[] {
  const plugins: Entry[] = registry.settings.flatMap((x) => [{ label: x.name, sec: x.name }, ...(x.rows ?? []).map((label) => ({ label, sec: x.name }))])
  const named: Entry[] = (snap.config?.plugins ?? []).map((p) => ({ label: p.name, sec: 'Plugins', words: 'plugin feature on off' }))
  const channels: Entry[] = snap.stableMoves ? [{ label: 'Stable moves up after', sec: 'Channels', words: 'insiders promote hours' }, { label: 'End-to-end run first', sec: 'Channels', words: 'insiders e2e promote' }] : []
  return [...INDEX, ...named, ...channels, ...plugins].filter((e) => secs.includes(e.sec) && !(project ? e.everywhere : e.project))
}

/* ---------- the parts every direction shares ---------- */

/** the search field: Cmd/Ctrl K or F reach it from anywhere in Settings (VS Code, macOS), Esc empties it first */
function SearchBox({ q, setQ, box, onKey, label = 'Search settings', wide }: { q: string; setQ: (q: string) => void; box: RefObject<HTMLInputElement | null>; onKey?: (e: KE<HTMLInputElement>) => void; label?: string; wide?: boolean }) {
  const ph = useUI((u) => u.phone)
  const mac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)
  return (
    <div className={cx('st-q', wide && 'wide')} role="search">
      <I n="search" />
      <input ref={box} className="inp" type="search" name="settings-q" value={q} placeholder={label} aria-label={label} autoComplete="off" spellCheck={false}
        role="combobox" aria-expanded={!!q} aria-controls="st-results" aria-autocomplete="list"
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape' && q) { e.preventDefault(); e.stopPropagation(); setQ('') }
          onKey?.(e)
        }} />
      {q ? <IB icon="x" label="Clear search" onClick={() => { setQ(''); box.current?.focus() }} /> : !ph && <kbd className="st-k" aria-hidden="true">{mac ? '⌘K' : 'Ctrl K'}</kbd>}
    </div>
  )
}
function useFindKey(box: RefObject<HTMLInputElement | null>) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey) return
      const c = e.key.toLowerCase()
      if (c !== 'k' && c !== 'f') return
      if (document.querySelector('.layer')) return
      e.preventDefault()
      e.stopPropagation()
      box.current?.focus()
      box.current?.select()
    }
    addEventListener('keydown', key, true)
    return () => removeEventListener('keydown', key, true)
  }, [box])
}

/** search's results as a list: the arrow keys move from the field, Enter opens one */
function Results({ list, active, onPick, empty, icons }: { list: Entry[]; active: number; onPick: (e: Entry) => void; empty: ReactNode; icons: Map<string, IconName> }) {
  if (!list.length) return <div className="st-none" role="status">{empty}</div>
  return (
    <div className="st-res" id="st-results" role="listbox" aria-label="Settings found">
      {list.map((e, i) => (
        <Row key={`${e.sec}\n${e.label}`} id={`st-r${i}`} role="option" aria-selected={i === active} className={cx('st-r', i === active && 'on')} icon={icons.get(e.sec) ?? 'gear'}
          label={e.label} sub={e.sec} tabIndex={-1} onClick={() => onPick(e)} />
      ))}
    </div>
  )
}
function useActive(list: Entry[], onPick: (e: Entry) => void) {
  const [active, setActive] = useState(0)
  useEffect(() => setActive(0), [list.length, list[0]?.label])
  const onKey = (e: KE<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => Math.min(list.length - 1, a + 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => Math.max(0, a - 1)) }
    else if (e.key === 'Enter' && list[active]) { e.preventDefault(); onPick(list[active]!) }
  }
  useEffect(() => { document.getElementById(`st-r${active}`)?.scrollIntoView({ block: 'nearest' }) }, [active])
  return { active, onKey }
}

/** the scope of the project pages: Everywhere, or one project (Applies to's searchable picker) */
function Scope({ snap }: { snap: Snapshot }) {
  const key = useUI((u) => u.settings?.repo)
  const repo = key ? snap.config?.repos?.find((r) => r.key === key) : undefined
  return <div className="st-scope"><AppliesTo snap={snap} repo={repo} /></div>
}
const placeOfScope = (repo: string | null | undefined) => (repo ? `repo:${repo}` : 'all')

/** the rows changed at this scope, each once (a row on two pages: on this scope's) */
function changedList(snap: Snapshot, entries: Entry[], place: string): Entry[] {
  const c = snap.config
  const seen = new Set<string>()
  return entries.filter((e) => e.k && (PROJECT_SECTIONS.includes(e.sec) || place === 'all') && changedAt(c, place, e.k) && !seen.has(e.k) && !!seen.add(e.k))
}

function ProtoBar() {
  const [look, setLook] = useLook()
  const L: [Look, string][] = [['a', 'A · Sidebar search'], ['b', 'B · One bar on top'], ['c', 'C · How work runs']]
  return (
    <div className="st-proto" role="group" aria-label="Prototype: pick a direction">
      <span>Prototype</span>
      <span className="seg">{L.map(([l, w]) => <button key={l} type="button" aria-pressed={look === l} onClick={() => setLook(l)}>{w}</button>)}</span>
    </div>
  )
}

export function SettingsWindow({ snap }: { snap: Snapshot }) {
  const [look] = useLook()
  const s = useUI((u) => u.settings)!
  const space = s.scope !== 'all' && !isEverything(snap, s.scope) ? placeOf(snap, s.scope) : undefined
  const proto = !!snap.settingsProto && !space
  return (
    <>
      {proto && look === 'b' ? <WindowB snap={snap} /> : proto && look === 'c' ? <WindowC snap={snap} /> : <WindowA snap={snap} />}
      {proto && <ProtoBar />}
    </>
  )
}

/* ---------- A · Sidebar search (macOS System Settings, iOS Settings) ---------- */

function WindowA({ snap }: { snap: Snapshot }) {
  const s = useUI((u) => u.settings)!
  const ph = useUI((u) => u.phone)
  const space = s.scope !== 'all' && !isEverything(snap, s.scope) ? placeOf(snap, s.scope) : undefined
  const place = space ? space.id : 'all'
  const L = useSections(snap, !!space)
  const icons = useMemo(() => new Map(L), [L])
  const title = space ? `Settings for ${spaceLabel(snap, space.id)}` : 'Settings'
  const cur = s.sec ?? (ph ? null : L[0]![0])
  const [q, setQ] = useState('')
  const [changed, setChanged] = useState(false)
  const box = useRef<HTMLInputElement>(null)
  const pg = useRef<HTMLDivElement>(null)
  useFindKey(box)
  useSpot(pg, cur)
  const scopePlace = placeOfScope(s.repo)
  const entries = useMemo(() => entriesOf(snap, L.map((x) => x[0]), !!s.repo), [snap, L, s.repo])
  const found = q.trim() ? findSettings(q, entries) : changed ? changedList(snap, entries, scopePlace) : []
  const listing = !!q.trim() || changed
  const pick = (e: Entry) => { go(s, e.sec, e.label); if (!ph) box.current?.focus() }
  const { active, onKey } = useActive(found, pick)
  const close = () => setUI({ settings: null })
  const X = <IB icon="x" label="Close settings" onClick={close} />
  const nav = L.map(([n, ic]) => (
    <div key={n} className={cx('st-ni', BREAKS.has(n) && 'brk')}>
      <Row icon={ic} label={n} current={!ph && n === cur && !listing} end={ph ? <I n="right" c="s16" /> : undefined} onClick={() => { spot = null; setUI({ settings: { ...s, sec: n } }) }} />
    </div>
  ))
  const filter = !space && (
    <button type="button" className={cx('st-chg', changed && 'on')} aria-pressed={changed} onClick={() => setChanged((v) => !v)}>
      <I n="filter" />Changed {s.repo ? 'in this project' : 'Everywhere'}
    </button>
  )
  const listed = listing && (
    <Results list={found} active={active} onPick={pick} icons={icons}
      empty={q.trim() ? <>No setting matches “{q.trim()}”.<button type="button" className="lk" onClick={() => setQ('')}>Clear search</button></> : <>Nothing is changed {s.repo ? 'in this project' : 'Everywhere'}: every value is Shepherdr’s default.</>} />
  )
  const page = cur && (
    <>
      {!space && PARTS[cur] && <Scope snap={snap} />}
      <Section snap={snap} place={place} sec={cur} />
    </>
  )
  if (ph)
    return (
      <div className="win in st st-a" role="dialog" aria-modal="true" aria-label={title}>
        {cur ? (
          <>
            <div className="hd">
              <IB icon="back" label="Back" onClick={() => setUI({ settings: { ...s, sec: null } })} />
              <div className="ttl"><span className="t1">{cur}</span></div>
              {X}
            </div>
            <div className="pg" ref={pg}>{page}</div>
          </>
        ) : (
          <>
            <div className="hd">
              <div className="ttl" style={{ paddingLeft: 12 }}><span className="t1">{title}</span></div>
              {X}
            </div>
            <div className="nav">
              {!space && <SearchBox q={q} setQ={setQ} box={box} onKey={onKey} />}
              {filter}
              {listed || nav}
            </div>
          </>
        )}
      </div>
    )
  return (
    <div className="win in st st-a" role="dialog" aria-modal="true" aria-label={title}>
      <div className="nav">
        <div className="lab st-t">{title}</div>
        {!space && <SearchBox q={q} setQ={setQ} box={box} onKey={onKey} />}
        {filter}
        {listed || nav}
      </div>
      <div className="pg" ref={pg}>
        <span className="x">{X}</span>
        <h2 className="ptl">{cur}</h2>
        {page}
      </div>
    </div>
  )
}

/* ---------- B · One bar on top, live results (VS Code's Settings editor) ---------- */

/** a page's rows filtered in place: only the units whose label is in `keep` stay; the page's code still draws and
 *  writes every one of them (VS Code's search shows the real, editable rows) */
function Filtered({ keep, children }: { keep: Set<string>; children: ReactNode }) {
  const at = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const el = at.current
    if (!el) return
    const apply = () => {
      const units = [...el.querySelectorAll('.srow')].map((r) => ({ r, unit: (r.closest('.kset') ?? r) as HTMLElement, on: keep.has(labelOf(r)) }))
      for (const ch of [...el.children] as HTMLElement[]) ch.hidden = !units.some((u) => u.on && ch.contains(u.unit))
      for (const u of units) u.unit.hidden = !u.on
      let prev: HTMLElement | null = null
      for (const u of units) { u.unit.classList.toggle('st-first', u.on && (!prev || prev.nextElementSibling !== u.unit)); if (u.on) prev = u.unit }
    }
    apply()
    const mo = new MutationObserver(apply)
    mo.observe(el, { childList: true, subtree: true })
    return () => mo.disconnect()
  })
  return <div className="st-live" ref={at}>{children}</div>
}

function WindowB({ snap }: { snap: Snapshot }) {
  const s = useUI((u) => u.settings)!
  const ph = useUI((u) => u.phone)
  const L = useSections(snap, false)
  const cur = s.sec ?? (ph ? null : L[0]![0])
  const [q, setQ] = useState('')
  const [changed, setChanged] = useState(false)
  const box = useRef<HTMLInputElement>(null)
  const pg = useRef<HTMLDivElement>(null)
  useFindKey(box)
  useSpot(pg, cur)
  const scopePlace = placeOfScope(s.repo)
  const entries = useMemo(() => entriesOf(snap, L.map((x) => x[0]), !!s.repo), [snap, L, s.repo])
  let found = q.trim() ? findSettings(q, entries) : entries
  if (changed) { const ch = new Set(changedList(snap, entries, scopePlace).map((e) => e.k)); found = found.filter((e) => e.k && ch.has(e.k) && (PROJECT_SECTIONS.includes(e.sec) || !s.repo)) }
  const listing = !!q.trim() || changed
  const bySec = L.map(([n]) => [n, found.filter((e) => e.sec === n)] as const).filter(([, l]) => l.length)
  const close = () => setUI({ settings: null })
  const repo = s.repo ? snap.config?.repos?.find((r) => r.key === s.repo) : undefined
  const pickRepo = () => openDialog((c) => <RepoPicker snap={snap} repos={snap.config?.repos ?? []} value={repo?.key ?? null} close={c} onPick={(key) => setUI({ settings: { ...s, repo: key } })} />, { wide: true, bare: true, label: 'Applies to' })
  const bar = (
    <div className="st-bar">
      {!ph && <h2 className="st-bt">Settings</h2>}
      <SearchBox q={q} setQ={setQ} box={box} label="Search every setting" wide />
      <button type="button" className={cx('st-chg', changed && 'on')} aria-pressed={changed} onClick={() => setChanged((v) => !v)}><I n="filter" />Changed</button>
      <span className="seg st-tabs" role="group" aria-label="Settings for">
        <button type="button" aria-pressed={!repo} onClick={() => setUI({ settings: { ...s, repo: null } })}>Everywhere</button>
        <button type="button" aria-pressed={!!repo} onClick={pickRepo}>{repo ? repo.name : 'A project'}<I n="down" c="s16" /></button>
      </span>
      {!ph && <IB icon="x" label="Close settings" onClick={close} />}
    </div>
  )
  const live = listing && (
    <div className="st-found">
      {bySec.length ? bySec.map(([n, l]) => (
        <section key={n} aria-label={n}>
          <h2 className="st-sh">{n}</h2>
          {PARTS[n] && repo && <p className="hint">For {repo.name}</p>}
          <Filtered keep={new Set(l.map((e) => e.label))}><Section snap={snap} place="all" sec={n} /></Filtered>
        </section>
      )) : <div className="st-none" role="status">{q.trim() ? <>No setting matches “{q.trim()}”.</> : <>Nothing is changed here.</>}</div>}
    </div>
  )
  const nav = L.map(([n, ic]) => {
    const hits = listing ? found.filter((e) => e.sec === n).length : 0
    return (
      <div key={n} className={cx('st-ni', BREAKS.has(n) && 'brk')}>
        <Row icon={ic} label={n} current={!ph && n === cur && !listing} className={cx(listing && !hits && 'st-dim')}
          end={listing && hits ? <span className="cnt">{hits}</span> : ph ? <I n="right" c="s16" /> : undefined} onClick={() => { setQ(''); setChanged(false); spot = null; setUI({ settings: { ...s, sec: n } }) }} />
      </div>
    )
  })
  if (ph)
    return (
      <div className="win in st st-b" role="dialog" aria-modal="true" aria-label="Settings">
        <div className="hd">
          {cur && !listing ? <IB icon="back" label="Back" onClick={() => setUI({ settings: { ...s, sec: null } })} /> : null}
          <div className="ttl" style={{ paddingLeft: cur && !listing ? 0 : 12 }}><span className="t1">{cur && !listing ? cur : 'Settings'}</span></div>
          <IB icon="x" label="Close settings" onClick={close} />
        </div>
        {bar}
        <div className="pg" ref={pg}>{live || (cur ? <Section snap={snap} place="all" sec={cur} /> : <div className="nav">{nav}</div>)}</div>
      </div>
    )
  return (
    <div className="win in st st-b" role="dialog" aria-modal="true" aria-label="Settings">
      {bar}
      <div className="nav">{nav}</div>
      <div className="pg" ref={pg}>
        {live || (cur && <><h2 className="ptl">{cur}</h2><Section snap={snap} place="all" sec={cur} /></>)}
      </div>
    </div>
  )
}

/* ---------- C · How work runs (Codex's sketch: fewer sections, the project picker on top) ---------- */

/** Codex's six sections, each one or more of today's pages */
const C_SECTIONS: [string, IconName, string[]][] = [
  ['How work runs', 'tasks', ['Tasks', 'Review', 'Merge and landing']],
  ['Agents', 'agent', ['Agents and models']],
  ['Notifications', 'bell', ['Notifications']],
  ['Appearance and input', 'gear', ['General', 'Shortcuts', 'Voice']],
  ['Automations and integrations', 'filter', ['Triage', 'Secrets']],
  ['Machines and app', 'server', ['Machines', 'Usage', 'Channels', 'Plugins', 'Personal analytics', 'About']],
]

function WindowC({ snap }: { snap: Snapshot }) {
  const s = useUI((u) => u.settings)!
  const ph = useUI((u) => u.phone)
  const L = useSections(snap, false)
  const have = new Set(L.map((x) => x[0]))
  const secs = C_SECTIONS.map(([n, ic, parts]) => [n, ic, parts.filter((p) => have.has(p))] as const).filter(([, , p]) => p.length)
  const big = (fine: string) => secs.find(([, , p]) => p.includes(fine))?.[0] ?? fine
  const cur = s.sec ? big(s.sec) : ph ? null : secs[0]![0]
  const [q, setQ] = useState('')
  const box = useRef<HTMLInputElement>(null)
  const pg = useRef<HTMLDivElement>(null)
  useFindKey(box)
  useSpot(pg, s.sec)
  const entries = useMemo(() => entriesOf(snap, L.map((x) => x[0]), !!s.repo).map((e) => ({ ...e, sec: big(e.sec), fine: e.sec })), [snap, L, s.repo])
  const found = q.trim() ? findSettings(q, entries) : []
  const icons = new Map(secs.map(([n, ic]) => [n, ic] as [string, IconName]))
  const pick = (e: Entry & { fine?: string }) => { setQ(''); spot = e.label; setUI({ settings: { ...s, sec: e.fine ?? e.sec } }) }
  const { active, onKey } = useActive(found, pick)
  const repo = s.repo ? snap.config?.repos?.find((r) => r.key === s.repo) : undefined
  const changedN = changedList(snap, entriesOf(snap, L.map((x) => x[0]), !!s.repo), placeOfScope(s.repo)).length
  const close = () => setUI({ settings: null })
  const page = (n: string) => {
    const parts = secs.find(([x]) => x === n)?.[2] ?? []
    return (
      <>
        {n === 'How work runs' && (
          <>
            <p className="hint st-sum">{changedN ? `${changedN} ${changedN === 1 ? 'setting differs' : 'settings differ'} from ${repo ? 'Everywhere' : 'Shepherdr’s defaults'} here.` : `Every value here is ${repo ? 'Everywhere’s' : 'Shepherdr’s default'}.`}</p>
          </>
        )}
        {parts.map((p) => (
          <section key={p} className="st-part" aria-label={p}>
            {parts.length > 1 && <h2 className="st-sh">{p}</h2>}
            <Section snap={snap} place="all" sec={p} />
          </section>
        ))}
      </>
    )
  }
  const nav = secs.map(([n, ic]) => <Row key={n} icon={ic} label={n} current={!ph && n === cur && !q} end={ph ? <I n="right" c="s16" /> : undefined} onClick={() => { spot = null; setUI({ settings: { ...s, sec: secs.find(([x]) => x === n)![2][0]! } }) }} />)
  const head = (
    <>
      <SearchBox q={q} setQ={setQ} box={box} onKey={onKey} label="Search, e.g. “stop asking”" />
      <div className="st-proj">
        <button type="button" className="st-pj" onClick={() => openDialog((c) => <RepoPicker snap={snap} repos={snap.config?.repos ?? []} value={repo?.key ?? null} close={c} onPick={(key) => setUI({ settings: { ...s, repo: key } })} />, { wide: true, bare: true, label: 'Applies to' })}>
          <I n={repo ? 'folder' : 'layers'} />
          <span className="n"><span className="l1">{repo ? repo.name : 'Everywhere'}</span><span className="l2">{repo ? 'This project' : 'Every project'}</span></span>
          <I n="down" c="s16" />
        </button>
      </div>
    </>
  )
  const listed = q.trim() && <Results list={found} active={active} onPick={pick} icons={icons} empty={<>No setting matches “{q.trim()}”.</>} />
  if (ph)
    return (
      <div className="win in st st-c" role="dialog" aria-modal="true" aria-label="Settings">
        {cur ? (
          <>
            <div className="hd">
              <IB icon="back" label="Back" onClick={() => setUI({ settings: { ...s, sec: null } })} />
              <div className="ttl"><span className="t1">{cur}</span></div>
              <IB icon="x" label="Close settings" onClick={close} />
            </div>
            <div className="pg" ref={pg}>{page(cur)}</div>
          </>
        ) : (
          <>
            <div className="hd"><div className="ttl" style={{ paddingLeft: 12 }}><span className="t1">Settings</span></div><IB icon="x" label="Close settings" onClick={close} /></div>
            <div className="nav">{head}{listed || nav}</div>
          </>
        )}
      </div>
    )
  return (
    <div className="win in st st-c" role="dialog" aria-modal="true" aria-label="Settings">
      <div className="nav">
        <div className="lab st-t">Settings</div>
        {head}
        {listed || nav}
      </div>
      <div className="pg" ref={pg}>
        <span className="x"><IB icon="x" label="Close settings" onClick={close} /></span>
        <h2 className="ptl">{cur}</h2>
        {cur && page(cur)}
      </div>
    </div>
  )
}
