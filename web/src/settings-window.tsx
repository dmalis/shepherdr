// The settings window (dmalis/shepherdr#995, docs/specs/layers/17b-settings-in-sections.md), as macOS System Settings
// and iOS Settings lay theirs out: the sections on the left with search over them, the page on the right; on a phone a
// list of sections with the search over it, each section pushed in. Tasks, Review and Merge and landing share one
// scope at their top (Everywhere or one project, ui.settings.repo), with a line under it of what that scope sets. The
// pages and their rows are settings.tsx's (Section), unchanged: this file only finds them and opens them.
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent as KE, type ReactNode, type RefObject } from 'react'
import type { Snapshot } from '@shared/types.ts'
import { isEverything, placeOf, spaceLabel } from '@shared/view.ts'
import type { IconName } from './icons.ts'
import { registry, setUI, useUI } from './kernel.ts'
import { calm } from './motion.ts'
import { ALL } from './settings-rows.tsx'
import { Section } from './settings.tsx'
import { changedAt } from './settings-source.tsx'
import { findSettings, INDEX, isPart, type Entry } from './settings-index.ts'
import { AppliesTo } from './applies-to.tsx'
import { cx, I, IB, Row } from './ui.tsx'
import './settings-window.css'

/** a space's own window: its four pages (SHEP-335), then a plugin's for spaces */
const SPACE: [string, IconName][] = [['Space', 'hash'], ['Agents', 'agent'], ['Tasks', 'tasks'], ['Secrets', 'key']]
/** the sidebar's groups, with a gap between them as macOS System Settings spaces its own: how work goes, this device
 *  and you, what Shepherdr runs on, then the plugins' (any section not named here) and About */
const GROUPS: Record<string, number> = { Tasks: 0, Review: 0, 'Merge and landing': 0, 'Agents and models': 0, General: 1, Notifications: 1, Secrets: 2, Machines: 2, Usage: 2, Channels: 2, About: 4 }
const groupOf = (n: string) => GROUPS[n] ?? 3

type Win = { scope: string; sec: string | null; repo?: string | null }

/* ---------- opening a row: its page, then the row in the middle, ringed for a moment, its control focused ---------- */

let spot: Pick<Entry, 'label' | 'under'> | null = null
/** open a result's section and, once its page is drawn, point at its row; a result that is the page itself (Secrets,
 *  Usage) only opens it */
function open(s: Win, e: Entry) {
  spot = e.label === e.sec ? null : e
  setUI({ settings: { ...s, sec: e.sec } })
}

/** a row's label as it shows: its own words, without the small print under them */
export function labelOf(row: Element): string {
  const n = row.querySelector(':scope > .n, .agr-n')
  if (!n) return ''
  if (n.classList.contains('agr-n')) return n.textContent?.trim() ?? ''
  return [...n.childNodes].filter((x) => x.nodeType === 3).map((x) => x.textContent).join('').trim()
}

/** on a new page: back to its top, or to the row search opened. A page that comes later (laterView) draws its rows a
 *  moment after, so the row is looked for again on the next frames, a second at most; a row that a switch above it
 *  hides (Review's while review is off) is pointed at by that switch, once the page has drawn without it. */
function useSpot(pg: RefObject<HTMLElement | null>, cur: string | null) {
  useLayoutEffect(() => {
    const want = spot
    spot = null
    const el = pg.current
    if (!el) return
    // a phone's window scrolls as a whole, a computer's page on its own
    const scroller = el.scrollHeight > el.clientHeight ? el : (el.closest('.win') as HTMLElement | null)
    if (!want) { if (scroller) scroller.scrollTop = 0; return }
    let tries = 0, raf = 0
    const look = () => {
      const rows = [...el.querySelectorAll('.srow')]
      const row = rows.find((r) => labelOf(r) === want.label) ?? (tries >= 10 ? rows.find((r) => labelOf(r) === want.under) : undefined)
      if (!row) { if (++tries < 60) raf = requestAnimationFrame(look); return }
      const unit = (row.closest('.kset') ?? row) as HTMLElement
      unit.scrollIntoView({ block: 'center', behavior: calm() ? 'auto' : 'smooth' })
      unit.classList.remove('st-spot')
      void unit.offsetWidth
      unit.classList.add('st-spot')
      unit.addEventListener('animationend', () => unit.classList.remove('st-spot'), { once: true })
      unit.querySelector<HTMLElement>('button:not(:disabled), input, textarea, [role="button"][tabindex="0"]')?.focus({ preventScroll: true })
    }
    look()
    return () => cancelAnimationFrame(raf)
  }, [cur])
}

/* ---------- what the window holds ---------- */

export function sectionsOf(snap: Snapshot, space: boolean): [string, IconName][] {
  const own = registry.settings.filter((x) => (space ? x.scope !== 'all' : x.scope !== 'space')).map((x) => [x.name, x.icon] as [string, IconName])
  if (space) return [...SPACE, ...own]
  // Channels (Insiders beside Stable) after Usage; a plugin's own pages after Plugins, before About
  const at = ALL.findIndex(([x]) => x === 'Usage') + 1
  const channels: [string, IconName][] = snap.stableMoves ? [['Channels', 'branch']] : []
  return [...ALL.slice(0, at), ...channels, ...ALL.slice(at, -1), ...own, ALL.at(-1)!]
}

/** every row search can find in this window, at this scope: the built-in index, each plugin's switch and own page */
export function entriesOf(snap: Snapshot, secs: string[], project: boolean): Entry[] {
  const pages: Entry[] = registry.settings.flatMap((x) => (x.rows ?? []).map((label) => ({ label, sec: x.name })))
  const plugins: Entry[] = (snap.config?.plugins ?? []).map((p) => ({ label: p.name, sec: 'Plugins', words: 'plugin feature switch on off' }))
  const channels: Entry[] = snap.stableMoves ? [{ label: 'Stable moves up after', sec: 'Channels', words: 'insiders promote hours' }, { label: 'End-to-end run first', sec: 'Channels', words: 'insiders e2e promote' }] : []
  return [...INDEX, ...plugins, ...channels, ...pages].filter((e) => secs.includes(e.sec) && !(project ? e.everywhere : e.project) && (!e.shown || e.shown()))
}

/** the rows this scope sets itself, each once: a project's on its three pages, Everywhere's on any page; null when it
 *  can't be told (Everywhere without the sources' read) */
export function changedList(snap: Snapshot, entries: Entry[], place: string): Entry[] | null {
  if (place === 'all' && !snap.config?.all?.from) return null
  const seen = new Set<string>()
  return entries.filter((e) => e.k && (place === 'all' || isPart(e.sec)) && changedAt(snap.config, place, e.k) && !seen.has(e.k) && !!seen.add(e.k))
}

/* ---------- the search field, its results and its keys ---------- */

const mac = () => typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

/** Cmd/Ctrl K or F reach the search from anywhere in Settings, as VS Code's and macOS's; by the character the key types,
 *  so every keyboard layout gets it. A menu or dialog over Settings keeps its own keys. */
function useFindKey(box: RefObject<HTMLInputElement | null>, on: boolean) {
  useEffect(() => {
    if (!on) return
    const key = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey) return
      const c = e.key.toLowerCase()
      if ((c !== 'k' && c !== 'f') || document.querySelector('.layer')) return
      e.preventDefault()
      e.stopPropagation()
      box.current?.focus()
      box.current?.select()
    }
    addEventListener('keydown', key, true)
    return () => removeEventListener('keydown', key, true)
  }, [box, on])
}

function SearchBox({ q, setQ, box, onKey, list, lit }: { q: string; setQ: (q: string) => void; box: RefObject<HTMLInputElement | null>; onKey: (e: KE<HTMLInputElement>) => void; list: boolean; lit?: string }) {
  const ph = useUI((u) => u.phone)
  return (
    <div className="st-q" role="search">
      <I n="search" />
      <input ref={box} className="inp" type="search" name="settings-q" value={q} placeholder="Search settings" aria-label="Search settings" autoComplete="off" spellCheck={false}
        role="combobox" aria-expanded={list} aria-controls="st-results" aria-activedescendant={lit} aria-autocomplete="list" enterKeyHint="go"
        onChange={(e) => setQ(e.target.value)} onKeyDown={onKey} />
      {q ? <IB icon="x" label="Clear search" onClick={() => { setQ(''); box.current?.focus() }} /> : !ph && <kbd className="st-k" aria-hidden="true">{mac() ? '⌘K' : 'Ctrl\u00a0K'}</kbd>}
    </div>
  )
}

/** results: a row per setting with its page under it; the one the arrow keys are on is lit (aria-activedescendant) */
function Results({ list, active, icons, onPick, label }: { list: Entry[]; active: number; icons: Map<string, IconName>; onPick: (e: Entry) => void; label: string }) {
  return (
    <div className="st-res" id="st-results" role="listbox" aria-label={label}>
      {list.map((e, i) => (
        <Row key={`${e.sec}\n${e.label}`} id={`st-r${i}`} role="option" aria-selected={i === active} tabIndex={-1} className={cx('st-r', i === active && 'on')}
          icon={icons.get(e.sec) ?? 'gear'} label={e.label} sub={e.sec} onClick={() => onPick(e)} />
      ))}
    </div>
  )
}

/* ---------- the scope over a project's pages, and what it sets ---------- */

/** the words under the scope: how many rows this scope sets, with Show; or that none are, or that it can't be told */
export function scopeWords(count: number | null, project: boolean): { words: string; show: boolean } {
  if (count === null) return { words: 'Which values are set Everywhere shows once Shepherdr reads where each comes from.', show: false }
  if (!count) return { words: project ? 'Nothing is set for this project: every value is Everywhere’s.' : 'Nothing is set Everywhere: every value is Shepherdr’s default.', show: false }
  return { words: `${count} ${count === 1 ? 'setting is' : 'settings are'} set ${project ? 'for this project' : 'Everywhere'}.`, show: true }
}

function Scope({ snap, count, onShow }: { snap: Snapshot; count: number | null; onShow: () => void }) {
  const key = useUI((u) => u.settings?.repo)
  const repo = key ? snap.config?.repos?.find((r) => r.key === key) : undefined
  const { words, show } = scopeWords(count, !!repo)
  return (
    <div className="st-scope">
      <AppliesTo snap={snap} repo={repo} />
      <p className="st-sum">{words}{show && <> <button type="button" className="lk" onClick={onShow}>Show {count === 1 ? 'it' : 'them'}</button></>}</p>
    </div>
  )
}

/* ---------- the window ---------- */

export function SettingsWindow({ snap }: { snap: Snapshot }) {
  const s = useUI((u) => u.settings)!
  const ph = useUI((u) => u.phone)
  const space = s.scope !== 'all' && !isEverything(snap, s.scope) ? placeOf(snap, s.scope) : undefined
  const place = space ? space.id : 'all'
  const L = useMemo(() => sectionsOf(snap, !!space), [snap.stableMoves, space?.id])
  const icons = useMemo(() => new Map(L), [L])
  const title = space ? `Settings for ${spaceLabel(snap, space.id)}` : 'Settings'
  const cur = s.sec ?? (ph ? null : L[0]![0])
  const [q, setQ] = useState('')
  // the rows this scope sets, listed in the sidebar (the scope line's Show)
  const [shown, setShown] = useState(false)
  const [active, setActive] = useState(0)
  const box = useRef<HTMLInputElement>(null)
  const pg = useRef<HTMLDivElement>(null)
  useFindKey(box, !space)
  useSpot(pg, cur)
  const scope = s.repo ? `repo:${s.repo}` : 'all'
  const repoName = s.repo ? snap.config?.repos?.find((r) => r.key === s.repo)?.name ?? 'this project' : null
  const entries = useMemo(() => (space ? [] : entriesOf(snap, L.map((x) => x[0]), !!s.repo)), [snap, L, s.repo, space])
  const sets = useMemo(() => changedList(snap, entries, scope), [snap, entries, scope])
  const query = q.trim()
  const list = query ? findSettings(query, entries) : shown ? sets ?? [] : null
  useEffect(() => setActive(0), [query, shown])
  useEffect(() => setShown(false), [s.repo])
  useEffect(() => { document.getElementById(`st-r${active}`)?.scrollIntoView({ block: 'nearest' }) }, [active])
  const pick = (e: Entry) => open(s, e)
  const onKey = (e: KE<HTMLInputElement>) => {
    if (e.key === 'Escape' && (q || shown)) { e.preventDefault(); e.stopPropagation(); setQ(''); setShown(false) }
    else if (!list?.length) return
    else if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => Math.min(list.length - 1, a + 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => Math.max(0, a - 1)) }
    else if (e.key === 'Enter') { e.preventDefault(); const it = list[active]; if (it) { pick(it); if (ph) box.current?.blur() } }
  }
  const showSets = () => {
    setQ('')
    setShown(true)
    if (ph) setUI({ settings: { ...s, sec: null } })
    else requestAnimationFrame(() => box.current?.focus())
  }
  const close = () => setUI({ settings: null })
  const X = <IB icon="x" label="Close settings" onClick={close} />
  const nav = (
    <div className="st-nav">
      {L.map(([n, ic], i) => (
        <Row key={n} icon={ic} label={n} current={!ph && n === cur} className={cx(!space && i < L.length - 1 && groupOf(L[i + 1]![0]) !== groupOf(n) && 'st-brk')} end={ph ? <I n="right" c="s16" /> : undefined}
          onClick={() => { spot = null; setUI({ settings: { ...s, sec: n } }) }} />
      ))}
    </div>
  )
  const listHead: ReactNode = !query && (
    <div className="st-lh">
      <span>{repoName ? `Set for ${repoName}` : 'Set Everywhere'}</span>
      <button type="button" className="lk" onClick={() => setShown(false)}>Done</button>
    </div>
  )
  const side = list ? (
    <>
      {listHead}
      {list.length
        ? <Results list={list} active={active} icons={icons} onPick={pick} label={query ? 'Settings found' : repoName ? `Set for ${repoName}` : 'Set Everywhere'} />
        : <div className="st-none" role="status">{query ? <>No setting matches “{query}”. <button type="button" className="lk" onClick={() => { setQ(''); box.current?.focus() }}>Clear search</button></> : 'Nothing is set here.'}</div>}
    </>
  ) : nav
  const page = cur && (
    <>
      {!space && isPart(cur) && <Scope snap={snap} count={sets ? sets.length : null} onShow={showSets} />}
      <Section snap={snap} place={place} sec={cur} />
    </>
  )
  const search = !space && <SearchBox q={q} setQ={(v) => { setQ(v); if (v) setShown(false) }} box={box} onKey={onKey} list={!!list} lit={list?.length ? `st-r${active}` : undefined} />
  if (ph)
    return (
      <div className="win in st" role="dialog" aria-modal="true" aria-label={title}>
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
              <div className="ttl st-pt"><h2 className="t1">{title}</h2></div>
              {X}
            </div>
            <div className="nav">
              {search}
              {side}
            </div>
          </>
        )}
      </div>
    )
  return (
    <div className="win in st" role="dialog" aria-modal="true" aria-label={title}>
      <div className="nav">
        <h2 className="st-t">{title}</h2>
        {search}
        {side}
      </div>
      <div className="pg" ref={pg}>
        <span className="x">{X}</span>
        <h2 className="ptl">{cur}</h2>
        {page}
      </div>
    </div>
  )
}
