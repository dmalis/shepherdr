// The chat's pinned bar (docs/specs/ui-rebuild.md, slice 2; VISION promise 6: each open question stays pinned at the
// top of its chat until it is answered or withdrawn). One line under a chat's header, in a space's chat and a task's
// alike: "For you", the red count, the first thing that waits on you, and who asks and since when (or that Shepherdr
// isn't running, when that is true). It lists what the red counts count (web/shared/open-questions.ts barItems: the
// scope's every Needs you entry, blockers first), so its number is the Tasks badge's and Needs you's, from one read.
// A tap opens them: a sheet from the bottom on a phone, a panel under the bar on a desktop (bar-panel.tsx, fetched
// after the first screen), each opening into its decision card, answered the way its kind answers.
// Followed: Telegram's and WhatsApp's pinned message (one line under the header, ticks at its edge for how many),
// Slack's pinned bar, iOS sheets for a thumb's reach, Linear's inbox opening an item beside its list, macOS's panel
// under its bar. Nothing moves but the layer opening (overlay.tsx's sheet and panel, still under either reduced-motion
// switch): the bar comes and goes at once, and so do its words.
import { useEffect, useRef, useState } from 'react'
import { getState, useLastKnown, useSnap, useUI, registry, type Thread } from '@client/kernel.ts'
import { openDialog } from '@client/overlay.tsx'
import { focusBox } from '@client/commands.ts'
import { laterView } from '@client/later.tsx'
import { cx, I } from '@client/ui.tsx'
import { Since } from '@client/decision-card.tsx'
import { LAST_KNOWN } from '@client/states.ts'
import { NOT_RUNNING } from '@shared/needs-words.ts'
import { ownerRow, ownerSub } from '@shared/needs-open.ts'
import { assistantDown, barItems, type BarItem, type TrayScope } from '@shared/open-questions.ts'
import type { Snapshot } from '@shared/types.ts'
import type { PanelParts } from './bar-panel.tsx'
import './bar.css'

/** the bar's scope in this thread: a task's own chat, or its space's chat (Everything's too); none elsewhere (a
 *  helper's chat) */
export function barScope(snap: Pick<Snapshot, 'places'>, thread: Pick<Thread, 'chat' | 'place' | 'task'>): TrayScope | null {
  if (thread.task) return thread.chat === (thread.task.agent?.chat ?? `${thread.task.id}/worker`) ? { task: thread.task.id } : null
  const p = snap.places.find((x) => x.id === thread.place)
  return p && p.chat === thread.chat ? { place: p.id } : null
}

/** who an entry names in a space's bar: the task that asked, Triage for its cards, else the space's Shepherdr */
export function whoOf(snap: Snapshot, i: BarItem): string {
  // #1096: project · why, as its Needs you row says it (web/shared/needs-open.ts ownerRow)
  return ownerSub(ownerRow(snap, i.action))
}

/** dmalis/shepherdr#898: the pinned decision a link opens. Needs you, a push and the Glance still link to a hand-in's
 *  card (review:<task>); its decision is on the bar, so the link opens it in the one chat it leads to: the task's own
 *  chat while that task is open (its pane, or maximized), else its space's chat. Never two at once. */
export function linkedDecision(items: { key: string; action: Pick<BarItem['action'], 'id'> }[], link: string | null | undefined,
  here: { task?: string | null; open: (string | null)[] }): string | null {
  if (!link?.startsWith('review:')) return null
  const task = link.slice('review:'.length)
  if (here.task ? here.task !== task : here.open.includes(task)) return null
  return items.find((i) => i.action.id.startsWith(`${link}:`))?.key ?? null
}

/** the open panel's view, fetched after the first screen; a fetch that fails closes the layer it was opened in */
const Panel = laterView(() => import('./bar-panel.tsx').then((m) => m.BarPanel), (p) => p.close(), 'chat')

/** a panel wide enough for its list beside the open card (Linear's inbox); narrower, the card over the rest */
const WIDE = 680

export function PinnedBar({ thread, parts }: { thread: Thread; parts: PanelParts }) {
  const snap = useSnap()
  const past = useLastKnown()
  const scope = snap ? barScope(snap, thread) : null
  const items = snap && scope ? barItems(snap, scope) : []
  const settled = snap && scope ? registry.pinned.reduce((n, p) => n + p.count(snap, thread), 0) : 0
  const bar = useRef<HTMLButtonElement>(null)
  // open in this chat: the bar of another chat (React keeps the component) starts closed
  const [open, setOpen] = useState<string | null>(null)
  const shut = useRef<(() => void) | null>(null)
  const link = useUI((u) => u.jump ?? u.chatLink?.focus ?? null)
  const shownTask = useUI((u) => u.task)
  const shownMax = useUI((u) => u.max)
  const linkTask = useUI((u) => u.chatLink?.task ?? null)
  const linked = linkedDecision(items, link, { task: thread.task?.id, open: [shownTask, shownMax, linkTask] })
  const show = (first?: string) => {
    const el = bar.current
    if (!el) return
    const within = el.closest('.col')
    const wide = !getState().ui.phone && (within?.clientWidth ?? 0) >= WIDE
    setOpen(thread.chat)
    shut.current = openDialog((close) => <Panel thread={thread} parts={parts} close={close} first={first} wide={wide} />, {
      anchor: el, within, label: 'For you',
      onClose: () => {
        setOpen(null)
        shut.current = null
        // nothing left on the bar to give the focus back to: the box takes it
        if (!el.isConnected) requestAnimationFrame(() => focusBox(thread.chat))
      },
    })
  }
  // a link to a hand-in (a fresh page's ?focus=, or a jump from Needs you) opens its decision on the bar
  useEffect(() => {
    if (linked && !shut.current) show(linked)
  }, [linked])
  // another chat: this chat's panel closes
  useEffect(() => () => shut.current?.(), [thread.chat])
  const isOpen = open === thread.chat
  if (!snap || !scope || (!items.length && !settled && !isOpen)) return null
  const first = items[0]
  const n = items.length
  const place = scope.place ?? snap.tasks.find((t) => t.id === scope.task)?.place ?? thread.place
  const down = assistantDown(snap, place)
  const who = first && scope.place ? whoOf(snap, first) : ''
  const what = first ? first.q?.what ?? first.action.what : settled ? `${settled === 1 ? '1 answer is' : `${settled} answers are`} on the way` : 'Nothing waits for you now'
  const label = [
    // its visible words first, in their order (WCAG 2.5.3, label in name): For you, the count, the first item
    n ? `For you ${n}${past ? `, ${LAST_KNOWN.toLowerCase()}` : ''}. ${n > 1 ? 'First: ' : ''}${what}${who ? `, from ${who}` : ''}` : what,
    down ? `${NOT_RUNNING} here: your answers go straight to the agent that asked` : '',
  ].filter(Boolean).join('. ')
  return (
    <div className="pinbar" data-bar={thread.chat}>
      <button ref={bar} type="button" className={cx('pinbar-b', !n && 'quiet')} aria-haspopup="dialog" aria-expanded={isOpen} aria-label={label} onClick={() => show()}>
        {n > 1 && (
          <span className="pinbar-ticks" aria-hidden="true">
            {items.slice(0, 5).map((i, k) => <i key={i.key} className={cx(k === 0 && 'on')} />)}
          </span>
        )}
        <span className="pinbar-t" aria-hidden="true">
          <span className="pinbar-1">
            {n ? <><span className="pinbar-k">For you</span><span className={past ? 'cnt' : 'cnt needs'}>{n}</span></> : <I n="clock" c="c-mute" />}
            <span className="pinbar-q">{what}</span>
          </span>
          {(n > 0 || down) && (
            <span className="pinbar-2">
              {past && <span>{LAST_KNOWN}</span>}
              {down ? <span className="pinbar-down"><I n="warn" />{NOT_RUNNING} here</span> : who ? <span className="pinbar-who">{who}</span> : null}
              {first && !down && first.action.since ? <span><Since at={first.action.since} /></span> : null}
            </span>
          )}
        </span>
        <I n="down" c="pinbar-chev" />
      </button>
    </div>
  )
}
