// The alerts list (fork #37): a bell in the list's top row with the unread count, opening every push alert of the last
// 7 days, newest first, by day. The pattern of Slack's Activity, Linear's Inbox and GitHub's notifications: unread
// until opened or marked read (one tap on the row, or Mark all read), and read on every device at once (the service
// keeps the list, service/inbox.ts). An alert also counts as read once its task or space is open on a screen you use.
// Open comes first (GitHub's notifications by reason, Linear's inbox): what still waits on someone, from the Needs
// record (web/shared/attention.ts), whose turn and since when; All and Unread are the history, done news faded.
import { useEffect, useId, useRef, useState, useSyncExternalStore } from 'react'
import { definePlugin, notice, openLink, openSettings, useSnap, useUI, type UI } from '@client/kernel.ts'
import { openMenu } from '@client/overlay.tsx'
import { Btn, Cnt, cx, Empty, I, IB, Seg } from '@client/ui.tsx'
import type { IconName } from '@client/icons.ts'
import type { InboxItem, Snapshot } from '@shared/types.ts'
import { agoShort, spaceLabel, taskOf } from '@shared/view.ts'
import { attentionOf, type Action } from '@shared/attention.ts'
import { actionUrl } from '@shared/action-link.ts'
import { agoWords, byDay, doneNews, openCount, openSections, quiet, stateOf, turnWords } from './words.ts'
import { useKindFit } from './fit.ts'
import './inbox.css'
import { KindName, KindTitle } from '@plugins/chat/kind.tsx'

/* read marks sent but not yet back in the snapshot: shown at once, dropped once the snapshot has them, undone if the
 * service said no (the bell must never say read on one device and unread on the others) */
const sent = new Set<string>()
let all = 0
const ls = new Set<() => void>()
const tell = () => ls.forEach((l) => l())
let ver = 0
const useSent = () => useSyncExternalStore((l) => (ls.add(l), () => void ls.delete(l)), () => ver)

const isRead = (x: InboxItem) => !!x.read || sent.has(x.id) || x.at <= all

export async function markRead(ids: string[] | 'all', items: InboxItem[] = []) {
  const was = all
  const added = ids === 'all' ? [] : ids.filter((id) => !sent.has(id))
  if (ids === 'all') all = Math.max(all, ...items.map((x) => x.at), 0)
  else added.forEach((id) => sent.add(id))
  ver++
  tell()
  const ok = await fetch('api/inbox/read', { method: 'POST', headers: { 'content-type': 'application/json', 'x-shepherdr': '1' }, body: JSON.stringify(ids === 'all' ? { all: true } : { ids }) })
    .then((r) => r.ok)
    .catch(() => false)
  if (ok) return true
  if (ids !== 'all') for (const id of ids) failed.set(id, Date.now())
  if (ids === 'all') all = was
  else added.forEach((id) => sent.delete(id))
  ver++
  tell()
  return false
}

/** marks the snapshot now has (or whose alert is gone) are no longer held here */
export function settle(items: InboxItem[]) {
  const byId = new Map(items.map((x) => [x.id, x]))
  let changed = false
  for (const id of sent) {
    const x = byId.get(id)
    if (!x || x.read) { sent.delete(id); changed = true }
  }
  if (all && items.every((x) => x.at > all || x.read)) { all = 0; changed = true }
  if (changed) { ver++; tell() }
}

/** reads the service refused, by when: not asked again on their own for 30 s (a page left open never loops) */
const failed = new Map<string, number>()
const RETRY_MS = 30_000

/** The unread alerts the screen shows now. Nothing while Settings or Search is open, or on a phone while the list of
 *  spaces is out. A task's alerts once that task shows (beside the chat, maximized, or a phone's Tasks pane on it); a
 *  space's own once its chat shows, which on a phone a pane covers (web/src/read-marks.ts seenChats' rule). */
export function seenIds(ui: Pick<UI, 'phone' | 'drawer' | 'pane' | 'settings' | 'search' | 'task' | 'max' | 'at'>, items: InboxItem[], now = Date.now()): string[] {
  if (ui.settings || ui.search || (ui.phone && ui.drawer)) return []
  const task = ui.phone ? (ui.pane === 'tasks' ? ui.task : null) : ui.task
  const shown = new Set([task, ui.max].filter(Boolean) as string[])
  const chat = !ui.task && !ui.max && !(ui.phone && ui.pane)
  return items
    .filter((x) => !isRead(x) && now - (failed.get(x.id) ?? 0) >= RETRY_MS)
    .filter((x) => (x.task ? shown.has(x.task) : chat && !!x.place && x.place === ui.at))
    .map((x) => x.id)
}

export const unreadOf = (items: InboxItem[] | undefined) => (items ?? []).filter((x) => !isRead(x)).length

/** what kind of alert, by its icon: still waiting (amber), ready (green), resolved, done, an Assistant's message */
function iconOf(x: InboxItem): [IconName, string] {
  const st = stateOf(x)
  if (st === 'Resolved') return ['check', 'c-mute']
  if (x.topic === 'ready') return ['ready', 'c-ready']
  if (doneNews(x)) return ['check', 'c-ready']
  if (x.topic === 'assistant') return ['chat', 'c-mute']
  // fork Needs you 3/6: a machine or schedule warning
  if (x.topic === 'ops') return ['server', 'c-mute']
  const key = x.key ?? x.id
  if (key.startsWith('alert:') || key.startsWith('provider:')) return ['bell', 'c-ask']
  return ['ask', 'c-ask']
}

/** where an alert opens: its own link, else its task or space */
const hrefOf = (x: InboxItem) => x.url ?? (x.place ? `./?${new URLSearchParams({ place: x.place, ...(x.task ? { task: x.task } : {}) })}` : null)

/** one alert (UI 16, "Alerts read whole"): its name is its title (the task's kind, name and what happened), with
 *  Unread first while it is; its body, place, time and status are its description, read from the words on screen,
 *  as GitHub's notifications and Slack's Activity read theirs. Exported for its test. */
export function Item({ x, snap, close, now }: { x: InboxItem; snap: Snapshot; close: () => void; now?: number }) {
  const read = isRead(x)
  const st = stateOf(x)
  const [icon, tone] = iconOf(x)
  const where = x.place ? spaceLabel(snap, x.place) : ''
  const href = hrefOf(x)
  const id = useId()
  const title = useRef<HTMLSpanElement>(null)
  useKindFit(title, x.title)
  const ago = agoShort(x.at, now)
  return (
    <button
      type="button"
      className={cx('inbx-it', !read && !quiet(x) && 'new', quiet(x) && 'fade')}
      aria-labelledby={`${read ? '' : `${id}u `}${id}t`}
      aria-describedby={[x.body && `${id}b`, `${id}m`].filter(Boolean).join(' ')}
      onClick={() => {
        if (!read) void markRead([x.id]).then((ok) => ok || notice("Couldn't mark it read. Try again.", { tone: 'error' }))
        close()
        if (href) openLink(href, true)
      }}
    >
      <I n={icon} c={tone} />
      <span className="n">
        {!read && <span id={`${id}u`} className="vh">Unread:</span>}
        <span id={`${id}t`} ref={title} className="inbx-t"><KindTitle title={x.title} /></span>
        {x.body && <span id={`${id}b`} className="inbx-b">{x.body}</span>}
        <span id={`${id}m`} className="inbx-m">
          <span>
            {where && <span className="inbx-w">{where}</span>}
            <span className="inbx-a">
              <span aria-hidden="true">{ago === 'now' ? 'now' : `${ago} ago`}</span>
              <span className="vh">{agoWords(x.at, now)}</span>
            </span>
          </span>
          {st && <span className={cx('inbx-st', st === 'Waiting' && 'wait')}>{st === 'Waiting' ? 'Waiting on you' : 'Resolved'}</span>}
        </span>
      </span>
      {!read && <span className="inbx-dot" aria-hidden="true" />}
    </button>
  )
}

/** one open action of the Needs record (Open, the bell's first view): what is blocked (its task, else its space), what
 *  it waits for, where, and whose turn it is since when. A tap opens its exact card (web/shared/action-link.ts), as
 *  its Needs you row and its push do. Exported for its test. */
export function OpenItem({ a, snap, close, now }: { a: Action; snap: Snapshot; close: () => void; now?: number }) {
  const t = taskOf(snap, a.task)
  const where = spaceLabel(snap, t?.place ?? a.place)
  const turn = turnWords(a, now)
  const [icon, tone]: [IconName, string] = a.owner === 'you' ? ['ask', 'c-ask'] : turn.tone === 'late' ? ['warn', 'c-ask'] : ['clock', 'c-mute']
  const id = useId()
  return (
    <button
      type="button"
      className={cx('inbx-it', a.owner === 'you' && 'new')}
      aria-labelledby={`${id}t`}
      aria-describedby={`${id}b ${id}m`}
      onClick={() => {
        close()
        openLink(actionUrl(snap, a), true)
      }}
    >
      <I n={icon} c={tone} />
      <span className="n">
        <span id={`${id}t`} className="inbx-t">{t ? <KindName t={t} name={t.name} /> : where}</span>
        <span id={`${id}b`} className="inbx-b">{a.what}</span>
        <span id={`${id}m`} className="inbx-m">
          <span>
            {t && <span className="inbx-w">{where}</span>}
            <span className={cx('inbx-st inbx-turn', turn.tone !== 'quiet' && 'wait')}>{turn.text}</span>
          </span>
        </span>
      </span>
    </button>
  )
}

const SHOW = ['Open', 'All', 'Unread'] as const

function Panel({ close }: { close: () => void }) {
  const snap = useSnap()
  useSent()
  const actions = snap ? attentionOf(snap).actions : []
  // Open first while anything waits on someone; with nothing open, the history
  const [show, setShow] = useState<(typeof SHOW)[number]>(() => (actions.length ? 'Open' : 'All'))
  if (!snap) return null
  const items = snap.inbox ?? []
  const unread = unreadOf(items)
  const shown = show === 'Unread' ? items.filter((x) => !isRead(x)) : items
  if (show === 'Open') return (
    <div className="inbx">
      <Head show={show} setShow={setShow} close={close} />
      {actions.length > 0 && (
        <div className="inbx-bar">
          <span>{openCount(actions)}</span>
        </div>
      )}
      <div className="inbx-list">
        {openSections(actions).map((g) => (
          <section key={g.name} aria-label={g.name}>
            <div className="cap">{g.name}</div>
            {g.items.map((a) => <OpenItem key={a.id} a={a} snap={snap} close={close} />)}
          </section>
        ))}
        {!actions.length && <Empty title="Nothing open">Nothing waits on you or on Shepherdr. All has every alert of the last 7 days.</Empty>}
      </div>
    </div>
  )
  return (
    <div className="inbx">
      <Head show={show} setShow={setShow} close={close} />
      {unread > 0 && (
        <div className="inbx-bar">
          <span>{unread === 1 ? '1 unread' : `${unread} unread`}</span>
          <Btn small onClick={() => void markRead('all', items).then((ok) => ok || notice("Couldn't mark them read. Try again.", { tone: 'error' }))}>Mark all read</Btn>
        </div>
      )}
      <div className="inbx-list">
        {byDay(shown).map((g) => (
          <section key={g.name} aria-label={g.name}>
            <div className="cap">{g.name}</div>
            {g.items.map((x) => <Item key={x.id} x={x} snap={snap} close={close} />)}
          </section>
        ))}
        {!shown.length && (
          <Empty title={show === 'Unread' && items.length ? 'All read' : 'No alerts yet'}>
            {show === 'Unread' && items.length ? 'Every alert of the last 7 days is read.' : 'What needs you, a task ready for review and agents’ alerts show here for 7 days.'}
          </Empty>
        )}
      </div>
    </div>
  )
}

function Head({ show, setShow, close }: { show: (typeof SHOW)[number]; setShow: (v: (typeof SHOW)[number]) => void; close: () => void }) {
  return (
    <div className="inbx-hd">
      <b>Alerts</b>
      <Seg label="Show" values={SHOW} value={show} onChange={setShow} />
      <IB
        icon="gear"
        label="Notification settings"
        onClick={() => {
          close()
          openSettings('all', 'Notifications')
        }}
      />
    </div>
  )
}

function Bell() {
  const snap = useSnap()
  useSent()
  const n = unreadOf(snap?.inbox)
  return (
    <IB icon="bell" label={n ? `Alerts, ${n} unread` : 'Alerts'} onClick={(e) => openMenu(e.currentTarget, (close) => <Panel close={close} />, { label: 'Alerts' })}>
      <Cnt n={Math.min(n, 99)} />
    </IB>
  )
}

/** what is open on a screen in use counts as read: a task's alerts once its task shows, a space's own once it shows */
function SeenOnScreen() {
  const snap = useSnap()
  const ui = useUI()
  useSent()
  const [looking, setLooking] = useState(() => document.visibilityState === 'visible' && document.hasFocus())
  useEffect(() => {
    const on = () => setLooking(document.visibilityState === 'visible' && document.hasFocus())
    document.addEventListener('visibilitychange', on)
    addEventListener('focus', on)
    addEventListener('blur', on)
    return () => {
      document.removeEventListener('visibilitychange', on)
      removeEventListener('focus', on)
      removeEventListener('blur', on)
    }
  }, [])
  useEffect(() => settle(snap?.inbox ?? []), [snap?.inbox])
  const ids = looking && snap ? seenIds(ui, snap.inbox ?? []) : []
  const key = ids.join('\n')
  useEffect(() => {
    if (key) void markRead(key.split('\n'))
  }, [key])
  return null
}

export default definePlugin({
  name: 'inbox',
  setup(reg) {
    reg.sideHead.push(Bell)
    reg.overlays.push(SeenOnScreen)
  },
})
