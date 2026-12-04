// The pinned bar opened (bar.tsx; docs/specs/ui-rebuild.md, slice 2): what waits on you in this chat, each the decision
// card folded to a row (web/src/decision-card.tsx DecisionRow), and the one opened as its card. On a desktop a panel
// under the bar: the rows beside the open card, as Linear's inbox opens an item beside its list; on a phone, or a
// narrow pane, a sheet from the bottom: the open card first, in a thumb's reach, then the rest as rows (iOS sheets).
// The rows come from the snapshot (web/shared/open-questions.ts barItems), never from the messages, so scrolling, older
// pages, another chat or a reload leave them as they are, and one answered anywhere leaves at once.
// Each card answers the way its own place does, as the question tray did: a card's own answers, a hand-up's card, a typed ask
// in its task's chat, a landing on its wait, a hand-in's own choices (dmalis/shepherdr#898), a held command's Copy
// command or Leave it (layer 11c). With the space's Shepherdr down, a card's answer goes straight to the agent that
// asked, as each card does then. What has no card of its own here (a step for your hands, a prompt on an agent's
// screen, Shepherdr's own ask, a Triage card, an alert) says why it waits and opens where it waits, as a Needs you row
// does; a prompt only you may answer opens its terminal. The panel sends nothing of its own.
// States: open; the open card's item gone (answered here or anywhere, or withdrawn): a quiet line where its card was,
// focus kept there; nothing left: closed, focus to the box; last known: each card read only (its own rule); its
// machine out of reach: its card to read with why; settled answers still on their way (the conversations plugin's
// pinned rows) under the open ones.
import { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { openTask, registry, useChat, useSnap, useUI, type Thread } from '@client/kernel.ts'
import { focusBox } from '@client/commands.ts'
import { openItem } from '@client/needs-count.tsx'
import { Btn, I, IB } from '@client/ui.tsx'
import { DecisionCard, DecisionDone, DecisionRow, type DecisionKind } from '@client/decision-card.tsx'
import { terminalQuestion } from '@shared/alerts.ts'
import type { Action, ActionKind } from '@shared/attention.ts'
import { itemOf } from '@shared/needs-open.ts'
import { NOT_RUNNING } from '@shared/needs-words.ts'
import { assistantDown, barItems, type BarItem, type OpenQuestion } from '@shared/open-questions.ts'
import type { Snapshot, Task } from '@shared/types.ts'
import { taskChat } from '@shared/view.ts'
import { switchView } from '@plugins/terminal/menu.ts'
import { LandingAnswer, landingPlace } from './landing-answer.tsx'
import { HeldCommandCard } from './held-command.tsx'
import { barScope, whoOf } from './bar.tsx'
import type { QuestionCard } from './cards.tsx'
import type { handUpOf, HandUpCard } from '@plugins/alerts/hand-up.tsx'

/** the cards a row opens, handed in by the chat plugin: both are on the first screen already, and importing them in
 *  this part that comes later would split them out of it into chunks of their own (web/first-screen.ts) */
export interface PanelParts { QuestionCard: typeof QuestionCard; HandUpCard: typeof HandUpCard; handUpOf: typeof handUpOf }

/** an open question's kind as the decision card draws it */
export function kindOf(q: Pick<OpenQuestion, 'kind' | 'question' | 'typed'>): DecisionKind {
  if (q.kind === 'handup') return 'hand-up'
  if (q.kind === 'decision') return 'hand-in'
  if (q.kind === 'command') return 'command'
  if (q.typed) return q.typed.landing ? 'landing' : 'question'
  return q.question && terminalQuestion(q.question) ? 'prompt' : 'question'
}

/** a prompt only you may answer, on an agent's own screen: its task waits at a prompt (no card of the app's own), or
 *  a need whose card is the agent's screen (a permission, trust, a sign-in) */
const atPrompt = (snap: Snapshot, i: BarItem) => {
  const a = i.action
  const t = a.task ? snap.tasks.find((x) => x.id === a.task) : undefined
  return SCREEN[a.kind] === 'blocked' ? !!t?.blocked && AT_PROMPT[t.blocked] : SCREEN[a.kind] === 'own' && !a.id.startsWith('hands:')
}
/** which kinds wait on an agent's own screen: a prompt need is that screen; a wait is when its task says it waits at a
 *  prompt (a typed Record, so a new kind or a new way to be blocked has to say) */
const SCREEN: Record<ActionKind, 'own' | 'blocked' | null> = { prompt: 'own', wait: 'blocked', question: null, review: null, alert: null, chat: null, triage: null, ask: null }
const AT_PROMPT: Record<NonNullable<Task['blocked']>, boolean> = { prompt: true, permission: false, question: false, auth: false }

/** each entry's kind as the decision card draws it: its open question's, else by what waits */
export function barKind(snap: Snapshot, i: BarItem): DecisionKind {
  if (i.q) return kindOf(i.q)
  const a = i.action
  if (a.alert?.prompt) return 'command'
  return CARD[a.kind] ?? (atPrompt(snap, i) ? 'prompt' : 'question')
}

/** the card a kind is drawn as, where its kind alone says: a hand-in's decision, Shepherdr's or Triage's proposal */
const CARD: Record<ActionKind, DecisionKind | null> = { review: 'hand-in', ask: 'proposal', triage: 'proposal', prompt: null, question: null, wait: null, alert: null, chat: null }

/** a row's id, for the card it opens to be named by it */
const rowId = (i: Pick<BarItem, 'key'>) => `pbrow-${i.key.replace(/[^\w-]/g, '-')}`
const cardId = (i: Pick<BarItem, 'key'>) => `pbcard-${i.key.replace(/[^\w-]/g, '-')}`

/** how soon after a press its item leaving counts as your answer (a send's slowest confirm, pending.ts) */
const ANSWERED_WITHIN = 60_000

const MOVE = new Set(['ArrowDown', 'ArrowUp', 'Home', 'End'])

export function BarPanel({ thread, parts, close, first, wide }: { thread: Thread; parts: PanelParts; close: () => void; first?: string; wide: boolean }) {
  const snap = useSnap()
  const scope = snap ? barScope(snap, thread) : null
  const items = snap && scope ? barItems(snap, scope) : []
  const [sel, setSel] = useState<string | null>(() => (first && items.some((i) => i.key === first) ? first : items[0]?.key ?? null))
  const cur = items.find((i) => i.key === sel) ?? null
  // the open card's item, as last seen: once it leaves (answered here or anywhere, or withdrawn), a quiet line says so
  const last = useRef<BarItem | null>(null)
  if (cur) last.current = cur
  const gone = !cur && sel ? last.current : null
  const settled = snap ? registry.pinned.filter((p) => p.count(snap, thread) > 0) : []
  const box = useRef<HTMLDivElement>(null)
  // the card whose button you last pressed, and when: once it leaves soon after, the line says you answered it, else
  // that it went on its own (withdrawn, or answered elsewhere)
  const pressed = useRef<{ key: string; at: number } | null>(null)
  const doneRef = useRef<HTMLDivElement>(null)
  const empty = !items.length && !settled.length
  // nothing left to show (the last one answered elsewhere, and none open here): the panel closes, the box takes focus
  useLayoutEffect(() => {
    if (empty && !gone) {
      close()
      requestAnimationFrame(() => focusBox(thread.chat))
    }
  }, [empty, !!gone])
  // a card took you somewhere (its task, its hand-in, another chat): the panel gives way
  const where = useUI((u) => `${u.at}|${u.task}|${u.pane}|${u.max}|${!!u.aterm[thread.chat]}`)
  const was = useRef(where)
  useLayoutEffect(() => {
    if (was.current !== where) close()
  }, [where])
  // the open card gone with the focus in it: its line takes the focus, so Tab goes on from here (WCAG 2.4.3)
  useLayoutEffect(() => {
    const a = document.activeElement
    if (gone && (!a || a === document.body || !a.isConnected)) doneRef.current?.focus({ preventScroll: true })
  }, [gone?.key])
  if (!snap || !scope) return null
  const place = scope.place ?? snap.tasks.find((t) => t.id === scope.task)?.place ?? thread.place
  const down = assistantDown(snap, place)
  const named = !!scope.place
  const pick = (i: BarItem) => {
    setSel(i.key)
    // a sheet: the card is on top, in reach, and the row leaves the list, so the card takes the focus (WCAG 2.4.3);
    // the panel keeps the row where it is
    if (!wide) requestAnimationFrame(() => {
      box.current?.closest('[data-panel]')?.scrollTo({ top: 0 })
      document.getElementById(cardId(i))?.focus({ preventScroll: true })
    })
  }
  const row = (i: BarItem) => {
    const who = named ? whoOf(snap, i) : ''
    const prompt = atPrompt(snap, i) && !i.q
    return (
      <li key={i.key} data-bar-item={i.key}>
        <DecisionRow id={rowId(i)} kind={barKind(snap, i)} title={i.q?.what ?? i.action.what}
          who={[who, prompt ? 'only you can answer it' : ''].filter(Boolean).join(' · ') || undefined}
          since={i.action.since} note={i.action.stale ? `Can’t reach ${i.action.stale}` : undefined}
          open={i.key === sel} current={i.key === sel} controls={cardId(i)} toggle={() => pick(i)} />
      </li>
    )
  }
  // the list's arrow keys move between rows and open each, as Linear's inbox does (Tab goes on to the card)
  const keys = (e: KeyboardEvent<HTMLUListElement>) => {
    if (!MOVE.has(e.key) || e.altKey || e.metaKey || e.ctrlKey) return
    const rows = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('button.dc-row')]
    const at = rows.indexOf(document.activeElement as HTMLButtonElement)
    if (at < 0) return
    e.preventDefault()
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? rows.length - 1 : Math.min(Math.max(at + (e.key === 'ArrowDown' ? 1 : -1), 0), rows.length - 1)
    rows[next]!.focus()
    rows[next]!.click()
  }
  const others = wide ? items : items.filter((i) => i.key !== sel)
  const card = cur ? (
    <div className="pinp-card" id={cardId(cur)} key={cur.key} tabIndex={-1}
      onClickCapture={(e) => { if ((e.target as Element).closest('button')) pressed.current = { key: cur.key, at: Date.now() } }}>
      <ItemCard snap={snap} i={cur} thread={thread} parts={parts} close={close} named={named} />
    </div>
  ) : gone ? (() => {
    const mine = pressed.current?.key === gone.key && Date.now() - pressed.current.at < ANSWERED_WITHIN
    return (
    <div className="pinp-card" ref={doneRef} tabIndex={-1}>
      <DecisionDone id={`gone:${gone.key}`} title={gone.q?.what ?? gone.action.what} said={mine ? 'Answered' : 'Answered or withdrawn elsewhere'} icon={mine ? 'check' : 'minus'} />
    </div>
    )
  })() : null
  return (
    <div className={wide ? 'pinp wide' : 'pinp'} ref={box} data-pinp={thread.chat}>
      <div className="pinp-h">
        <h2 tabIndex={-1} data-autofocus="">{items.length ? <>For you<span className="vh">: </span><span className="cnt needs">{items.length}</span></> : 'Nothing else waits for you'}</h2>
        <IB icon="x" label="Close" onClick={close} />
      </div>
      {down && <p className="pinp-down"><I n="warn" />{NOT_RUNNING} here. What waits stays here until you answer, and your answers go straight to the agent that asked.</p>}
      <div className="pinp-g">
        {!wide && card}
        {(others.length > 0 || settled.length > 0) && (
          <div className="pinp-side">
            {!wide && others.length > 0 && <p className="lab">{others.length} more for you</p>}
            {others.length > 0 && <ul className="pinp-list" aria-label="What waits for you" onKeyDown={keys}>{others.map(row)}</ul>}
            {settled.length > 0 && (
              <>
                <p className="lab">Answered, on the way</p>
                {settled.map((p, k) => <p.View key={k} thread={thread} />)}
              </>
            )}
          </div>
        )}
        {wide && card}
      </div>
    </div>
  )
}

/** the open entry's card: its own card when the open-questions model has its question, else why it waits and where to answer */
function ItemCard({ snap, i, thread, parts, close, named }: { snap: Snapshot; i: BarItem; thread: Thread; parts: PanelParts; close: () => void; named: boolean }) {
  const a = i.action
  // a space's own Shepherdr (no task) waiting at a prompt on its screen, with no card of the app's own open
  const own = useChat(!a.task && !i.q ? a.chat : null)
  if (i.q) return <Answer snap={snap} q={i.q} thread={thread} parts={parts} close={close} />
  const t = a.task ? snap.tasks.find((x) => x.id === a.task) : undefined
  const frame = { id: a.id, kind: barKind(snap, i), title: a.what, who: named ? whoOf(snap, i) : undefined, since: a.since || undefined }
  const there = () => {
    close()
    openItem(itemOf(snap, a))
  }
  if (a.stale) return <DecisionCard {...frame} readOnly={`Can’t reach ${a.stale} now. Answer here once it’s back.`} />
  // a prompt only you may answer, on its agent's screen: its terminal (VISION promise 5: no agent answers it for you)
  if (atPrompt(snap, i) && t) {
    const term = () => {
      close()
      openTask(t.id)
      switchView(taskChat(t), true)
    }
    return <DecisionCard {...frame} why={`Only you can answer it: ${t.name} waits at a prompt in its own terminal.`} actions={<Btn kind="pri" onClick={term}>Open its terminal</Btn>} />
  }
  if (own && a.chat && (atPrompt(snap, i) || (IN_CHAT[a.kind] && !!own.blocked && !own.messages.some((m) => m.question && m.question.sent === undefined && !m.question.closed)))) {
    const chat = a.chat
    const term = () => {
      close()
      switchView(chat, true)
    }
    return <DecisionCard {...frame} why="Only you can answer it: Shepherdr waits at a prompt in its own terminal." actions={<Btn kind="pri" onClick={term}>Open its terminal</Btn>} />
  }
  if (a.id.startsWith('hands:') && t)
    return <DecisionCard {...frame} why={`${t.name} needs your hands for a step only you can do, in its browser.`} actions={<Btn kind="pri" onClick={there}>Open {t.name}</Btn>} />
  // a task waiting on your words (or the space's Shepherdr asking in its chat): answered in that chat
  if (IN_CHAT[a.kind] && a.chat)
    return <InChat snap={snap} id={a.id} kind={frame.kind} title={a.what} who={frame.who} since={frame.since} task={t} chat={a.chat} thread={thread} close={close} />
  const why = WHY[a.kind](a, t)
  return <DecisionCard {...frame} why={why || 'It waits for your answer where it was asked.'} actions={<Btn kind="pri" onClick={there}>Open it where it waits</Btn>} />
}

/** the kinds answered in a chat: a task's wait on your words, the space's Shepherdr asking in its own chat */
const IN_CHAT: Record<ActionKind, boolean> = { wait: true, chat: true, prompt: false, question: false, review: false, alert: false, triage: false, ask: false }
/** why an entry with no card of its own waits, by its kind */
const WHY: Record<ActionKind, (a: Action, t?: Task) => string | undefined> = {
  ask: (a) => a.personAsk?.why, alert: (a) => a.alert?.body, triage: (a) => a.triage?.title,
  review: (_, t) => `${t?.name ?? 'It'} waits for your decision on its hand-in.`,
  prompt: () => undefined, question: () => undefined, wait: () => undefined, chat: () => undefined,
}

/** a question whose machine can't be read now, not an agent's card: what it asked, why and its choices as last
 *  read, nothing to press until the link is back */
function StaleCard({ q }: { q: OpenQuestion }) {
  const choices = q.handUp?.choices ?? q.typed?.choices ?? []
  return (
    <DecisionCard id={q.id} kind={kindOf(q)} title={q.what} since={q.since} readOnly={`Can’t reach ${q.stale} now. Answer here once it’s back.`}
      why={q.handUp?.why} options={choices.map((c, i) => ({ id: `s${i}`, label: c }))} />
  )
}

/** an open question's way to answer it: which card answers it (exported for its routing tests) */
export function Answer({ snap, q, thread, parts, close }: { snap: Snapshot; q: OpenQuestion; thread: Thread; parts: PanelParts; close?: () => void }) {
  const { QuestionCard } = parts
  const c = q.question
  // its machine out of reach: the question stays, its answers wait for the link (nothing would get there)
  if (q.stale && q.kind === 'card' && c) return <QuestionCard q={c} chat={q.chat ?? ''} place={q.place} since={q.since} down={q.stale} />
  if (q.stale) return <StaleCard q={q} />
  if (q.kind === 'card' && c) return <QuestionCard q={c} chat={q.chat ?? ''} place={q.place} since={q.since} />
  if (q.kind === 'handup') return <HandUpAnswer snap={snap} q={q} parts={parts} close={close} />
  if (q.kind === 'decision') return <DecisionAnswer snap={snap} q={q} thread={thread} close={close} />
  if (q.kind === 'command' && q.alert) return <HeldCommandCard a={q.alert} />
  return <TypedAnswer snap={snap} q={q} thread={thread} close={close} />
}

/** dmalis/shepherdr#898: a hand-in's decision of the developer's own: its choices, as the task's record has them (the
 *  tasks plugin's decision view), and the way to its whole hand-in; with Tasks off, answered in its task */
function DecisionAnswer({ snap, q, thread, close }: { snap: Snapshot; q: OpenQuestion; thread: Thread; close?: () => void }) {
  const t = snap.tasks.find((x) => x.id === q.tasks[0])
  const Decision = registry.views.decision
  if (!t) return null
  return Decision ? <Decision task={t} here={thread.task?.id === t.id} /> : <InChat snap={snap} id={q.id} kind={kindOf(q)} title={q.what} since={q.since} task={t} chat={taskChat(t)} thread={thread} />
}

/** a hand-up: its own card, the one in the task where it came up (web/plugins/alerts/hand-up.tsx), sent as it sends */
function HandUpAnswer({ snap, q, parts: { HandUpCard, handUpOf }, close }: { snap: Snapshot; q: OpenQuestion; parts: PanelParts; close?: () => void }) {
  const t = q.tasks.map((id) => snap.tasks.find((x) => x.id === id)).find((x) => x && handUpOf(snap, x)?.handUp.lead === q.handUp?.lead)
  if (t) return <HandUpCard snap={snap} t={t} />
  // its card shows on none of its tasks now (something else of yours leads there): answered in its task
  const first = q.tasks[0] ? snap.tasks.find((x) => x.id === q.tasks[0]) : undefined
  return first ? <InChat snap={snap} id={q.id} kind={kindOf(q)} title={q.what} since={q.since} task={first} chat={taskChat(first)} thread={null} why="Answer it in its task." close={close} /> : null
}

/** a worker's typed ask: its choices, answered in its task's chat (a message of yours there answers it) */
function TypedAnswer({ snap, q, thread, close }: { snap: Snapshot; q: OpenQuestion; thread: Thread; close?: () => void }) {
  const picks = q.typed?.choices
  const t = q.tasks[0] ? snap.tasks.find((x) => x.id === q.tasks[0]) : undefined
  // dmalis/shepherdr#799: a landing decision is answered by --land, not in its task's chat: through its space's
  // Shepherdr, or straight on its wait while that isn't running (#883)
  if (q.typed?.landing && picks?.length && landingPlace(snap, q.tasks[0])) return <LandingAnswer snap={snap} task={q.tasks[0]} wait={q.typed.id} choices={picks} card={{ id: q.id, title: q.what, who: t?.name, since: q.since }} />
  return t ? <InChat snap={snap} id={q.id} kind={kindOf(q)} title={q.what} since={q.since} task={t} chat={taskChat(t)} thread={thread} choices={picks} close={close} /> : null
}

/** answered in a chat (a task's, or the space's own), its box ready to write in (this one when the bar is that chat's,
 *  else opened): a choice is written there for you to send, your own words go there as they are */
function InChat({ snap, id, kind, title, who, since, task: t, chat, thread, why, choices, close }: {
  snap: Snapshot; id: string; kind: DecisionKind; title: string; who?: string; since?: number; task: Task | undefined; chat: string
  thread: Thread | null; why?: string; choices?: string[]; close?: () => void
}) {
  const here = thread?.chat === chat
  const name = t?.name ?? (snap.places.find((p) => p.chat === chat) ? 'Shepherdr' : 'It')
  const write = (words?: string) => {
    close?.()
    if (here) return void requestAnimationFrame(() => focusBox(chat, words))
    if (t) openTask(t.id)
    requestAnimationFrame(() => requestAnimationFrame(() => focusBox(chat, words)))
  }
  return (
    <DecisionCard id={id} kind={kind} title={title} who={who} since={since}
      why={why ?? `${name} waits for your answer: a message of yours in its chat answers it.`}
      options={choices?.map((c, i) => ({ id: `c${i}`, label: c, pick: () => write(`${c} `) }))}
      own={{ label: here ? 'Or answer in your own words below…' : `Or answer in ${t?.name ?? 'its chat'}…`, onOpen: () => write() }}
    />
  )
}
