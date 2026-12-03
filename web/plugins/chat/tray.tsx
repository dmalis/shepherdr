// Open questions stay pinned until answered (dmalis/shepherdr#592): above the message box, outside the chat's scroll,
// one compact row per question that waits on the person, until its source says it is answered, withdrawn or over.
// The space's Assistant chat holds every one in its space (one over several tasks once), a task's chat (its page and
// its pane) those that hold it. A row opens the question in place, as Linear's Inbox opens an item to act on it and
// Cursor keeps its clarifying questions over the input while the work goes on, and answers it the way its own place
// does: a card's own answers (its card, as in the chat), a hand-up's card (the same one as in its task), a typed ask
// in its task's chat (a message of yours there answers it), a hand-in's decision by its own choices (dmalis/shepherdr#898),
// a command the guard held by Copy command or Leave it (layer 11c). The tray sends nothing of its own: how an answer is
// delivered is the card's, the hand-up's and the chat's, as before. The rows come from the snapshot
// (web/shared/open-questions.ts), never from the messages, so scrolling, older pages, newer messages, another chat or
// a reload leave them as they are. No motion: a row comes and goes at once.
import { useId, useLayoutEffect, useRef, useState } from 'react'
import { openTask, registry, useSnap, useUI, type Thread } from '@client/kernel.ts'
import { focusBox } from '@client/commands.ts'
import { I } from '@client/ui.tsx'
import { assistantDown, openQuestions, type OpenQuestion, type TrayScope } from '@shared/open-questions.ts'
import type { Snapshot } from '@shared/types.ts'
import { LandingAnswer, landingPlace } from './landing-answer.tsx'
import { HeldCommandCard } from './held-command.tsx'
import type { QuestionCard } from './cards.tsx'
import type { handUpOf, HandUpCard } from '@plugins/alerts/hand-up.tsx'
import './tray.css'

/** the cards a row opens, handed in by the chat plugin: both are on the first screen already, and importing them in
 *  this part that comes later would split them out of it into chunks of their own (web/first-screen.ts) */
export interface TrayParts { QuestionCard: typeof QuestionCard; HandUpCard: typeof HandUpCard; handUpOf: typeof handUpOf }

/** the tray's scope in this thread: a task's own chat, or its space's Assistant chat; none elsewhere (a helper's chat) */
export function trayScope(snap: Pick<Snapshot, 'places'>, thread: Pick<Thread, 'chat' | 'place' | 'task'>): TrayScope | null {
  if (thread.task) return thread.chat === (thread.task.agent?.chat ?? `${thread.task.id}/worker`) ? { task: thread.task.id } : null
  const p = snap.places.find((x) => x.id === thread.place)
  return p && p.chat === thread.chat ? { place: p.id } : null
}

/** how many questions, in words */
export const questionsWord = (n: number) => (n === 1 ? '1 question waits for you' : `${n} questions wait for you`)

/** the task a row names in the Assistant's tray: the one that asked, and how many more one question holds */
export function whoOf(snap: Pick<Snapshot, 'tasks'>, q: Pick<OpenQuestion, 'tasks'>): string {
  const first = q.tasks[0] && snap.tasks.find((t) => t.id === q.tasks[0])?.name
  if (!first) return ''
  return q.tasks.length > 1 ? `${first} +${q.tasks.length - 1}` : first
}

/** dmalis/shepherdr#898: the pinned decision a link opens. Needs you, a push and the Glance still link to a hand-in's
 *  card (review:<task>); its decision is now a pin, so the link opens it in the one chat it leads to: the task's own
 *  chat while that task is open (its pane, or maximized), else its space's Assistant chat. Never two at once. */
export function linkedDecision(qs: Pick<OpenQuestion, 'id' | 'kind' | 'tasks'>[], link: string | null | undefined,
  here: { task?: string | null; open: (string | null)[] }): string | null {
  if (!link?.startsWith('review:')) return null
  const task = link.slice('review:'.length)
  if (here.task ? here.task !== task : here.open.includes(task)) return null
  return qs.find((q) => q.kind === 'decision' && q.tasks[0] === task)?.id ?? null
}

/** the list folded away in a chat, kept while the page is open (opening another chat and back keeps it) */
const folded = new Set<string>()

export function QuestionTray({ thread, parts }: { thread: Thread; parts: TrayParts }) {
  const snap = useSnap()
  const scope = snap ? trayScope(snap, thread) : null
  const qs = snap && scope ? openQuestions(snap, scope, Date.now()) : []
  // a link to a hand-in (a fresh page's ?focus=, or a jump from Needs you) opens its decision
  const link = useUI((u) => u.jump ?? u.chatLink?.focus ?? null)
  const shownTask = useUI((u) => u.task)
  const shownMax = useUI((u) => u.max)
  // a fresh page's link names its task before the task is shown
  const linkTask = useUI((u) => u.chatLink?.task ?? null)
  const linked = linkedDecision(qs, link, { task: thread.task?.id, open: [shownTask, shownMax, linkTask] })
  // the open row and the fold are this chat's: the tray of another chat (React keeps the component) starts as its own
  const [opened, setOpened] = useState<{ chat: string; id: string | null }>(() => ({ chat: thread.chat, id: linked }))
  const open = opened.chat === thread.chat ? opened.id : null
  const setOpen = (id: string | null) => setOpened({ chat: thread.chat, id })
  const [, setFolds] = useState(0)
  const fold = folded.has(thread.chat)
  const list = useRef<HTMLUListElement>(null)
  const shown = useRef<string[]>([])
  const focused = useRef<string | null>(null)
  const togFocused = useRef(false)
  const listId = useId()
  useLayoutEffect(() => {
    if (!linked) return
    folded.delete(thread.chat)
    setOpened({ chat: thread.chat, id: linked })
  }, [linked, thread.chat])
  const ids = qs.map((q) => q.id).join('\n')
  const many = qs.length > 1
  // a row with focus that leaves (answered here or anywhere): focus goes to the row now in its place, else to the box.
  // The count's toggle with focus that leaves (one question left): focus goes to that row
  useLayoutEffect(() => {
    const was = shown.current, now = ids ? ids.split('\n') : []
    shown.current = now
    const rows = list.current?.querySelectorAll<HTMLElement>('.qtray-row')
    const lost = (a = document.activeElement) => !a || a === document.body || !a.isConnected
    if (togFocused.current && !many) {
      togFocused.current = false
      if (lost()) rows?.[0] ? rows[0].focus() : focusBox(thread.chat)
      return
    }
    const f = focused.current
    if (!f || now.includes(f) || !was.includes(f)) return
    focused.current = null
    const a = document.activeElement
    if (!lost(a) && !list.current?.contains(a)) return
    const next = rows?.[Math.min(was.indexOf(f), rows.length - 1)]
    if (next) next.focus()
    else focusBox(thread.chat)
  }, [ids, many, thread.chat])
  if (!snap || !scope || !qs.length) return null
  const place = scope.place ?? snap.tasks.find((t) => t.id === scope.task)?.place ?? thread.place
  const down = assistantDown(snap, place)
  const toggle = () => {
    if (fold) folded.delete(thread.chat)
    else folded.add(thread.chat)
    setFolds((n) => n + 1)
  }
  return (
    <section className="qtray" aria-label="Open questions" data-tray={thread.chat}>
      {(many || down) && (
        <div className="qtray-head">
          {many ? (
            <button type="button" className="qtray-tog" aria-expanded={!fold} aria-controls={listId} onClick={toggle} onFocus={() => (togFocused.current = true)} onBlur={(e) => { if (e.relatedTarget) togFocused.current = false }}>
              <span>{questionsWord(qs.length)}</span>
              <I n="down" c={fold ? 'qtray-chev up' : 'qtray-chev'} />
            </button>
          ) : null}
          {down && <p className="qtray-down"><I n="warn" c="s16" />Shepherdr isn’t running in this space. Its questions stay here until you answer.</p>}
        </div>
      )}
      <ul className="qtray-list" id={listId} ref={list} hidden={many && fold}>
        {qs.map((q) => (
          <li
            key={q.id}
            data-q={q.id}
            className={open === q.id ? 'on' : undefined}
            onFocus={() => (focused.current = q.id)}
            onBlur={(e) => { if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget as Node)) focused.current = null }}
            onKeyDown={(e) => {
              if (e.key !== 'Escape' || open !== q.id) return
              e.stopPropagation()
              setOpen(null)
              e.currentTarget.querySelector<HTMLElement>('.qtray-row')?.focus()
            }}
          >
            <Row snap={snap} q={q} named={!!scope.place} open={open === q.id} toggle={() => setOpen(open === q.id ? null : q.id)} />
            {open === q.id && <Answer snap={snap} q={q} thread={thread} parts={parts} />}
          </li>
        ))}
      </ul>
    </section>
  )
}

function Row({ snap, q, named, open, toggle }: { snap: Snapshot; q: OpenQuestion; named: boolean; open: boolean; toggle: () => void }) {
  const who = named ? whoOf(snap, q) : ''
  return (
    <button type="button" className="qtray-row" aria-expanded={open} aria-controls={open ? `qtray-${q.id}` : undefined} onClick={toggle}>
      <I n="ask" c="c-ask" />
      {/* one line (cut with …), the whole question once opened; on a phone the task under it */}
      <span className="qtray-t">
        <span className="qtray-what">{q.what}</span>
        {(who || q.stale) && <span className="qtray-who">{q.stale ? `Can’t reach ${q.stale}` : who}</span>}
      </span>
      <I n="down" c={open ? 'qtray-chev up' : 'qtray-chev'} />
    </button>
  )
}

/** the opened question's way to answer it, under its whole words (the row's): which card answers it (exported for its routing test) */
export function Answer({ snap, q, thread, parts }: { snap: Snapshot; q: OpenQuestion; thread: Thread; parts: TrayParts }) {
  const { QuestionCard } = parts
  const c = q.question
  // scrolled into the tray's view when it opens (its row kept in view), so its answers are in reach in a short tray;
  // only the tray's own list scrolls, never the chat or the page
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const li = ref.current?.parentElement, box = li?.closest('.qtray-list')
    if (!li || !box) return
    const b = box.getBoundingClientRect(), r = li.getBoundingClientRect()
    if (r.bottom > b.bottom) box.scrollTop += Math.min(r.bottom - b.bottom, r.top - b.top)
  }, [])
  return (
    <div className="qtray-p" id={`qtray-${q.id}`} ref={ref}>
      {/* its machine out of reach: the question stays, its answers wait for the link (nothing would get there) */}
      {q.stale ? <p className="qtray-s">{`Can’t reach ${q.stale} now. Answer here once it’s back.`}</p>
        : q.kind === 'card' && c ? <QuestionCard q={c} chat={q.chat ?? ''} place={q.place} />
        : q.kind === 'handup' ? <HandUpAnswer snap={snap} q={q} parts={parts} />
        : q.kind === 'decision' ? <DecisionAnswer snap={snap} q={q} thread={thread} />
        : q.kind === 'command' && q.alert ? <HeldCommandCard a={q.alert} />
        : <TypedAnswer snap={snap} q={q} thread={thread} />}
    </div>
  )
}

/** dmalis/shepherdr#898: a hand-in's decision of the developer's own: its choices, as the task's record has them (the
 *  tasks plugin's decision view), and the way to its whole hand-in; with Tasks off, answered in its task */
function DecisionAnswer({ snap, q, thread }: { snap: Snapshot; q: OpenQuestion; thread: Thread }) {
  const t = snap.tasks.find((x) => x.id === q.tasks[0])
  const Decision = registry.views.decision
  if (!t) return null
  return Decision ? <Decision task={t} here={thread.task?.id === t.id} /> : <InChat snap={snap} task={t.id} thread={thread} />
}

/** a hand-up: its own card, the one in the task where it came up (web/plugins/alerts/hand-up.tsx), sent as it sends */
function HandUpAnswer({ snap, q, parts: { HandUpCard, handUpOf } }: { snap: Snapshot; q: OpenQuestion; parts: TrayParts }) {
  const t = q.tasks.map((id) => snap.tasks.find((x) => x.id === id)).find((x) => x && handUpOf(snap, x)?.handUp.lead === q.handUp?.lead)
  if (t) return <HandUpCard snap={snap} t={t} />
  // its card shows on none of its tasks now (something else of yours leads there): answered in its task
  const first = q.tasks[0]
  return first ? <InChat snap={snap} task={first} thread={null} words="Answer it in its task." /> : null
}

/** a worker's typed ask: its choices, answered in its task's chat (a message of yours there answers it) */
function TypedAnswer({ snap, q, thread }: { snap: Snapshot; q: OpenQuestion; thread: Thread }) {
  const picks = q.typed?.choices
  // dmalis/shepherdr#799: a landing decision is answered by --land, not in its task's chat: through its space's
  // Shepherdr, or straight on its wait while that isn't running (#883)
  if (q.typed?.landing && picks?.length && landingPlace(snap, q.tasks[0])) return <LandingAnswer snap={snap} task={q.tasks[0]} wait={q.typed.id} choices={picks} />
  return <InChat snap={snap} task={q.tasks[0]} thread={thread} words={picks?.length ? `Choices: ${picks.join(' / ')}` : undefined} />
}

/** the task's own chat, its box ready to write in: this one when the tray is the task's, else opened */
function InChat({ snap, task, thread, words }: { snap: Snapshot; task: string | undefined; thread: Thread | null; words?: string }) {
  const t = task ? snap.tasks.find((x) => x.id === task) : undefined
  if (!t) return null
  const chat = t.agent?.chat ?? `${t.id}/worker`
  const here = thread?.chat === chat
  return (
    <>
      {words && <p className="qtray-s">{words}</p>}
      <div className="chips">
        <button
          type="button"
          className="chip"
          onClick={() => {
            if (here) return void focusBox(chat)
            openTask(t.id)
            requestAnimationFrame(() => requestAnimationFrame(() => focusBox(chat)))
          }}
        >
          {here ? 'Answer below' : `Answer in ${t.name}`}
        </button>
      </div>
    </>
  )
}
