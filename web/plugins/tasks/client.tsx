// Tasks: the pane with Now (Needs you, Working, Up next, Done, Archived) and Scheduled, a task opened as a thread
// (back, title, Terminal, Screen, its menu, expand, its own reply box), the review card wherever it comes up, the
// Start task dialog for one not started yet, and a task's menu. Now lists every task everywhere unless its filter says
// otherwise (SHEP-331): a filter button in the header, the choices that are on as chips under it.
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { PaneFrame, placeholderOf, showList } from '@client/App.tsx'
import { newSpaceDialog, renameDialog } from '@client/list.tsx'
import { definePlugin, getState, go, has, type Command, maximize, sideHidden, minimize, notice, openTask, registry, setUI, togglePane, tryAct, act, attempt, useLastKnown, useSnap, useStore, useUI, type MenuRow, type Thread } from '@client/kernel.ts'
import { confirm, openDialog, openForm, openMenu } from '@client/overlay.tsx'
import { AgentField, pickFor, PickSummary, reportedPick, useCatalog, type Pick } from '@client/picker.tsx'
import { edge } from '@client/resize.ts'
import { DecisionCard, type DecisionOption } from '@client/decision-card.tsx'
import { ActBtn, ActError, Btn, type CardActs, Cnt, cx, Empty, Hd, useSayOnChange, I, IB, MenuGroup, Row, useCardActs } from '@client/ui.tsx'
import { waiting } from '@client/pending.ts'
import { filterCountWords, LAST_KNOWN, lastKnownSaid, withoutLeft } from '@client/states.ts'
import { copyText } from '@client/copy.ts'
import { appliesMenuRow } from '@client/applies-open.tsx'
import { SwitchNotice } from './switch-notice.tsx'
import { alertWhat, taskAlerts, type Alert } from '@shared/needs-you.ts'
import { askInChat, focusBox, focusChat, focusTask } from '@client/commands.ts'
import { SpaceIcon } from '@client/space-icon.tsx'
import type { MergeEvidence, Message, Snapshot, Task } from '@shared/types.ts'
import { visionPairWords } from '@shared/vision-changes.ts'
import { acceptCard } from '@shared/landing.ts'  // dmalis/shepherdr#882: what every Accept sends
import { redAccept } from '@shared/main-breaks.ts'
import { AFTER_DONE, askedWords, isEverything, machineLabel, nowGroups, onBranch, placeDown, reposOf, spaceLabel, spaceOnFolder, spacesOf, etaOf, headLine, leftWords, statusWord, taskChat, taskGroup, taskLine, taskWhen, tasksIn, tstate, workKey, workName, type Repo } from '@shared/view.ts'
import { KindName } from '@plugins/chat/kind.tsx'
import { Markdown } from '@plugins/chat/markdown.tsx'
import { readable, words as saidWords } from '@core/accept.js'
import { replyToTask, SlideActs, SlideHint, useSlide } from '@plugins/chat/slide.tsx'
import { archiveTask, swipeActs } from './swipe.tsx'
import { StatusIcon } from './icon.tsx'
import { AfterMergeCard } from './after-merge.tsx'
import { handUpCards } from '@plugins/alerts/hand-up.tsx'
import { overrideCards } from '@plugins/alerts/override-ask.tsx'   // fork #617
import { decisionsOf, ended as taskEnded, reviewerWaits, stoppedOnItsOwn, taskLines, type ChatLine, type LineAct } from '@shared/chat-lines.ts'
import { fromSpace, rowWhere, TaskWhere } from './where.tsx'
import { shortcutOf, shortcutRow, ShortcutBtn } from './shortcut.tsx'
import { afterMergeNote, offersAfterMerge } from '@shared/after-merge.ts'
import { ChecksCard } from './checks-card.tsx'
import { QueueEntryCard } from './queue-entry.tsx'
import { ReviewerHeldCard } from './reviewer-held.tsx'
import { BaseWaitCard, RedMergeCard } from './base-wait.tsx'
import { UrgentMark, UrgentTag, UrgentWord, urgentRows } from './urgent.tsx'
import { explainAt, explainHeld, HeadRing } from './marks.tsx'
import { urgentFirst } from '@shared/urgent.ts'
import { holdWords, readyWords, type HoldChoice, type HoldWords } from '@shared/ready-words.ts'
import { needsCount } from '@shared/view.ts'
import { moreActions, needsWords } from '@shared/needs-open.ts'
import { cantCheck, tierLabel } from '@shared/needs-words.ts'
import { AskRow, listNeeds, needsAsks } from '@client/needs-count.tsx'
import { chipsOf, choices, clean, filterCount, filterOn, filterTasks, GROUPS, groupNarrows, hereOn, NO_FILTER, pickView, scopeLabel, toggle, type GroupKey, type TaskFilter, type View } from '@shared/task-filter.ts'
import { Views } from './views.tsx'
import './chat-line.css'

export { StatusIcon }

/* ---------- where a task works (SHEP-325) ---------- */

/** a repo's or folder's tasks: the Tasks panel with its filter on that repo (SHEP-331: one filter; its other picks
 *  stay, but not a space, which would hide the rest of the repo) */
export function showRepo(key: string) {
  setUI((ui) => ({ pane: 'tasks', task: null, tab: 'Now', tf: { ...clean(ui.tf), repo: [key], space: [], allSpaces: true }, drawer: false, search: false, settings: null }))
}

/* ---------- its branch and pull request (SHEP-348) ---------- */

export type PrState = 'merged' | 'closed' | 'running' | 'failed' | 'passed' | 'open'

/** what its pull request says, in one word: merged, closed on GitHub, else its checks (open when none are known) */
export function prState(t: Task): PrState | null {
  if (!t.pr) return null
  if (t.merged) return 'merged'
  if (t.pr.closed) return 'closed'
  return t.pr.checks ?? 'open'
}

const PR_WORDS: Record<PrState, string> = { merged: 'merged', closed: 'closed', running: 'checks running', failed: 'checks failed', passed: 'checks passed', open: 'open' }

/** a failed check's colour (UI 11): red only while the task waits on the person, amber while its agent fixes it */
const failTone = (t: Task) => (taskGroup(t) === 'ask' ? 'c-red' : 'c-working')

/** the one tiny mark for its checks: running a quiet ring, failed a cross (failTone), passed green (nothing for the rest) */
function ChecksMark({ st, t }: { st: PrState | null; t: Task }) {
  if (st === 'running') return <I n="checking" />
  if (st === 'failed') return <I n="x" c={failTone(t)} />
  if (st === 'passed') return <I n="check" c="c-ready" />
  return null
}

/** never started, no agent: it opens its Start dialog. A queued one that can't start is in Needs you, still never
 *  started (dmalis/shepherdr#706) */
const unstarted = (t: Task) => (tstate(t) === 'next' || tstate(t) === 'ask') && !t.agent && !t.started

/** open a task at its branch and pull request strip (a row's repo line): the chat scrolls there and marks it a moment */
export function openAtStrip(t: Task) {
  if (unstarted(t)) return startDialog(t)
  openTask(t.id)
  setUI({ jump: `strip:${t.id}` })
}

/** A row's repo line: where it works, quiet, the folder icon a branch one when it has its own branch (or worktree); its
 *  machine only where it tells two apart, and the space it came from (rowWhere). Its pull request and model are in the
 *  task's header (fork UI 14). A tap opens the task at its strip. */
export function RepoLine({ snap, t }: { snap: Snapshot; t: Task }) {
  // its name stands out on a row, its machine stays quiet (dmalis/shepherdr#100)
  const { name, machine, from } = rowWhere(snap, t)
  if (!name) return null
  // started by a space in another folder: it says that space, so "#shop only" listing it reads right (dmalis/shepherdr#131)
  const branch = onBranch(t)
  const rest = `${from ? ` from ${from}` : ''}${machine ? ` · ${machine}` : ''}`
  const spoken = [`${name}${rest}`, branch ? 'own branch' : t.repo === 'folder' ? 'in the folder' : ''].filter(Boolean).join(', ')
  const go = (e: { stopPropagation: () => void }) => {
    e.stopPropagation()
    openAtStrip(t)
  }
  return (
    <span className="l2 rline" role="link" aria-label={`${spoken}: show its branch`} onClick={go}>
      <I n={branch ? 'branch' : 'folder'} />
      <span className="rn">{name}</span>
      {from ? <span className="rs">· from {from}{machine && ` · ${machine}`}</span> : machine && <span className="rm">· {machine}</span>}
    </span>
  )
}

/** fork UI 14: an open task's pull request, in its header's status line: "PR #1318" with one mark for its checks, or
 *  "Merged #1314". Plain words (the strip under the title links to GitHub); it never gives way before the model. */
export function HeadPr({ t }: { t: Task }) {
  const st = prState(t)
  const past = useLastKnown()
  if (!t.pr || !st) return null
  const n = t.pr.number
  const said = st === 'merged' ? `merged, pull request ${n}` : `pull request ${n}, ${PR_WORDS[st]}`
  // fork #596: its checks may have moved on since: said as last known (the header's line says it on screen)
  const spoken = past ? lastKnownSaid(said) : said
  return (
    <span className="hpr" role="img" aria-label={spoken}>
      <span aria-hidden="true">·</span>{st === 'merged' ? <><I n="merged" /><span className="pn">Merged #{n}</span></> : <><span className="pn">PR #{n}</span><ChecksMark st={st} t={t} /></>}
    </span>
  )
}

/** The task's page, under its title: its full branch and what it builds on, its pull request (state, checks, a link to
 *  GitHub), and where it works: its own worktree, or the folder itself. Nothing for a task outside a repo. */
export function GitStrip({ t }: { t: Task }) {
  const on = useUI((u) => u.jump === `strip:${t.id}`)
  // fork #596: a pull request's state from before the link went, still open on GitHub: said as last known
  const past = useLastKnown()
  const branch = onBranch(t)
  if (!branch && t.repo !== 'folder' && !t.pr) return null
  const st = prState(t)
  const prWords = past && st !== 'merged' && st !== 'closed' ? `${LAST_KNOWN} · ${PR_WORDS[st!]}` : PR_WORDS[st!]
  return (
    <div className={cx('gstrip', on && 'jump')} data-card={`strip:${t.id}`}>
      {branch && (
        <div className="gl">
          <I n="branch" />
          <span className="tr gb">{t.branch || 'Its own branch'}</span>
          {t.base && <span className="mu">from {t.base}</span>}
        </div>
      )}
      {t.pr ? (
        <div className="gl">
          <I n={st === 'merged' ? 'merged' : 'pr'} />
          <span className="pn">PR #{t.pr.number}</span>
          <ChecksMark st={st} t={t} />
          <span className={cx('tr', st === 'failed' ? failTone(t) : 'mu')}>{prWords}</span>
          <a className="gh" href={t.pr.url} target="_blank" rel="noreferrer" aria-label={`Pull request ${t.pr.number} on GitHub`}>GitHub<I n="ext" /></a>
        </div>
      ) : branch && (
        <div className="gl"><I n="pr" /><span className="tr mu">No pull request yet</span></div>
      )}
      <div className="gl">
        <I n="folder" />
        <span className="tr mu">{!branch ? 'Works in the folder itself, no branch' : t.worktree ? 'In its own worktree' : 'In the folder, on its own branch'}</span>
      </div>
    </div>
  )
}

/* ---------- a task's menu ---------- */

/** open a task: one not started yet opens its Start dialog instead of its thread; one whose agent is starting opens
 *  its thread (its brief, and that it is starting: SHEP-330) */
export function open(t: Task) {
  if (unstarted(t)) return startDialog(t)
  openTask(t.id)
}

/** Mark as done from the menu asks first: a slip of the thumb has no one-tap undo (reopening a task loses its Ready
 *  or its place in the queue), and it merges nothing */
function markDone(t: Task) {
  confirm({
    title: `Mark “${t.name}” as done?`,
    body: onBranch(t) ? 'Nothing is merged: its branch stays as it is.' : 'It moves to Done.',
    ok: 'Mark as done',
    run: () => tryAct({ type: 'close', chat: taskChat(t), force: true }, undefined, 'Marking as done…'),
  })
}

function del(t: Task) {
  confirm({
    title: 'Delete this task?',
    body: `“${t.name}” is removed from Shepherdr and its agent is stopped. Its branch and files are left alone.`,
    ok: 'Delete',
    danger: true,
    run: async () => {
      if (await tryAct({ type: 'delete', chat: taskChat(t), force: true }, undefined, 'Deleting…')) setUI((ui) => ({ ...(ui.task === t.id ? { task: null } : {}), ...(ui.max === t.id ? { max: null } : {}) }))
    },
  })
}

/** A task's menu, on its row and in its thread: in its thread first Terminal and Screen (its header has no buttons for
 *  them); Reply in chat (in the space's chat, SHEP-415), Open task, Show in #space, Show screen, Move to (only before it has started), Mark as done, Rename,
 *  Stop, then Archive and Delete. In its thread, View as terminal / View as chat follows Terminal and Screen below a line:
 *  it changes this chat's view rather than opening one beside it. */
export function taskMenu(anchor: Element, t: Task, where: 'row' | 'thread') {
  const rows = taskRows(t, where)
  if (rows) openMenu(anchor, rows, { label: t.name })
}

/** a task's menu's rows (its menu, and the palette's actions on the task in focus) */
export function taskRows(t: Task, where: 'row' | 'thread'): MenuRow[] | null {
  const snap = getState().snap
  if (!snap) return null
  const s = tstate(t)
  const th = where === 'thread'
  const chat = taskChat(t)
  const every = isEverything(snap, t.place)
  const extra = registry.taskMenu.flatMap((m) => m.rows(t, where))
  const views = extra.filter((r) => r.on !== undefined)
  const viewSwitch = extra.filter((r) => r.icon === 'viewswap')
  const rows: MenuRow[] = [
    ...views,
    ...viewSwitch,
    ...(th ? [] : [
      // fork UI 14: the row's shortcut (Reply, Open PR), first, so touch has it too
      ...shortcutRow(snap, t),
      // Reply in chat quotes it in the space's chat, as a reply to a message: "status?" is then about this task. Writing
      // to its own agent is Open task.
      { icon: 'reply' as const, label: 'Reply in chat', run: () => replyToTask(t) },
      { icon: 'chat' as const, label: 'Open task', run: () => open(t) },
    ]),
    { icon: every ? 'layers' : 'hash', label: `Show in ${spaceLabel(snap, t.place)}`, line: views.length + viewSwitch.length > 0, run: () => go(t.place) },
    ...(t.work ? [{ icon: 'folder' as const, label: `All tasks in ${workName(t)}`, run: () => showRepo(workKey(t)) }] : []),
    // dmalis/shepherdr#602: each value it runs with, its source and timing, and what holds it, read only
    ...(th && t.settings ? [appliesMenuRow(t)] : []),
    ...extra.filter((r) => r.label === 'Show screen'),
    ...(s === 'next' ? [{ icon: 'folder' as const, label: 'Move to', sub: spacesOf(snap).filter((p) => p.id !== t.place && !p.archived).map((p) => ({ label: spaceLabel(snap, p.id), run: () => void tryAct({ type: 'task-move', chat, place: p.id }, undefined, 'Moving…') })) }] : []),
    // from the menu it closes without merging: "Done · not merged" for a task on its own branch
    ...(s !== 'done' && s !== 'archived' ? [{ icon: 'check' as const, label: 'Mark as done', run: () => markDone(t) }] : []),
    // dmalis/shepherdr#119: Mark as urgent / Mark as not urgent, on an open task
    ...urgentRows(t),
    { icon: 'pen', label: 'Rename', cmd: 'tasks.rename', run: () => renameDialog(t.name, (name) => tryAct({ type: 'task-rename', chat, name })) },
    // Stop pauses the agent, like pressing Esc: it drops what it was doing and waits
    ...(s === 'working' ? [{ icon: 'stop' as const, label: 'Stop', cmd: 'tasks.stop', run: () => void tryAct({ type: 'stop', chat }, undefined, 'Stopping…') }] : []),
    ...extra.filter((r) => r.label !== 'Show screen' && r.on === undefined && r.icon !== 'viewswap'),
    // fork #185: an Archive offers Undo (swipe.tsx), from the menu as from a swipe
    { icon: 'archive', label: t.archived ? 'Unarchive' : 'Archive', line: true, run: () => { if (t.archived) return void tryAct({ type: 'archive', chat, on: false }, undefined, 'Unarchiving…'); setUI((ui) => ({ ...(ui.task === t.id ? { task: null } : {}), ...(ui.max === t.id ? { max: null } : {}) })); void archiveTask(t) } },
    { icon: 'bin', label: 'Delete', danger: true, run: () => del(t) },
  ]
  return rows
}

/* ---------- a task not started yet ---------- */

/** its agent, model, effort and speed: in an open task's header (a row leaves it out, fork UI 14) */
function TaskAgentSummary({ t, className }: { t: Task; className?: string }) {
  const agent = useStore((s) => s.chats[taskChat(t)]?.agent)
  const cat = useCatalog(t.on)
  const pick = reportedPick(agent ?? t.agent?.settings) ?? t.plannedAgent
  if (!pick) return null
  return <span className={className}><PickSummary pick={pick} cat={cat} /></span>
}

function startDialog(t: Task) {
  openForm(
    function Form({ close }) {
      const snap = getState().snap!
      const every = isEverything(snap, t.place)
      const machine = snap.places.find((p) => p.id === t.place)?.machine ?? t.on
      const initial = t.plannedAgent ?? pickFor(snap, every ? 'all' : t.place, 'Tasks')
      const [pick, setPick] = useState<Pick>(initial)
      const [busy, setBusy] = useState(false)
      // queued (dmalis/shepherdr#54), or in Needs you because it can't start (#706): the person's Start is their go
      const now = t.status === 'queued' || !!t.queueHeld
      const start = async () => {
        if (busy) return
        setBusy(true)
        // Start task starts it and opens its thread
        // a queued one (started --after, dmalis/shepherdr#54): the person's Start is their go, as the dialog says
        if (await tryAct({ type: 'task-start', chat: taskChat(t), ...(now ? { now: true } : {}), ...(pick === initial ? {} : { agent: pick }) })) {
          close()
          openTask(t.id)
        } else setBusy(false)
      }
      return (
        <>
          <div className="hd" style={{ height: 'auto', padding: 0, gap: 8, alignItems: 'flex-start' }}>
            <h2 style={{ flex: 1, minWidth: 0 }}>{t.name}</h2>
            <IB icon="x" label="Close" onClick={close} />
          </div>
          <p>{t.desc ? `${t.desc.replace(/\s+$/, '')}${/[.!?]$/.test(t.desc.trim()) ? '' : '.'} ` : ''}{t.queueHeld ? `${t.queueHeld}. It starts now if you say go.` /* dmalis/shepherdr#706 */ : t.afterTitle ? `It waits for ${t.afterTitle}${t.afterMore ? ` and ${t.afterMore} more` : ''}; nothing starts before that unless you say go.` : t.afterDone ? `${AFTER_DONE}.` : t.status === 'queued' ? 'It is queued and starts by itself when it can, or now if you say go.' : 'Nothing starts until you say go.'}</p>
          <div className="fld">
            <span>Space</span>
            <span className="fake">
              <SpaceIcon snap={snap} id={t.place} />
              <span style={{ marginLeft: 8 }}>
                <b style={{ fontWeight: 500 }}>{spaceLabel(snap, t.place).replace(/^#/, '')}</b> <span style={{ color: 'var(--muted)' }}>{machineLabel(snap, machine)}</span>
              </span>
            </span>
          </div>
          <AgentField title="This task runs on" machine={machine} pick={pick} onChange={setPick} />
          <Btn kind="pri" className={busy ? 'busy' : undefined} style={{ width: '100%' }} aria-busy={busy || undefined} onClick={() => void start()}>{busy ? <><I n="working" c="s16" />Starting…</> : now ? 'Start now' : 'Start task'}</Btn>
        </>
      )
    },
    { label: t.name },
  )
}

/* ---------- the review card ---------- */

interface Evidence {
  summary?: string
  details?: string
  proof?: { id: string; title?: string } | string
  diff?: MergeEvidence['diff']
  checks?: MergeEvidence['checks']
  git?: { repo?: boolean; branch?: string; base?: string } | null
}
const evidence = new Map<string, Evidence | 'loading'>()
const later = new Set<string>()

function useEvidence(t: Task): Evidence | undefined {
  const [, tick] = useState(0)
  const key = `${t.id}@${t.at ?? ''}`
  useEffect(() => {
    if (evidence.has(key)) return
    evidence.set(key, 'loading')
    act<{ evidence?: Evidence }>({ type: 'evidence', task: t.id })
      .then((r) => evidence.set(key, r.evidence ?? {}))
      .catch(() => void evidence.delete(key))
      .finally(() => tick((n) => n + 1))
  }, [key])
  const e = evidence.get(key)
  return e && e !== 'loading' ? e : undefined
}

/** One review card: the task's full hand-in in its record (ctx thread, TaskRecord), and its decision where it is pinned
 *  (ctx pin, the chat's tray: dmalis/shepherdr#898), answerable from either. It starts with the decision and why it
 *  waits for you; its buttons say what they do (ready-words.ts). Pinned, it is only that: why it waits, its choices and
 *  a link to the task for the detail, as Slack's and Linear's notifications link to the item that holds it.
 *  "Not now" leaves it under Needs you; what you type next in that task goes to its agent. */
/** A hand-in's changed files. With the Diff viewer on, a file opens its changes in the Changes pane; once its task
 *  ended they are plain words, as on main: Changes holds no finished task (dmalis/shepherdr#898) */
export function HandInFiles({ t, files }: { t: Task; files: { path: string; added: number; removed: number }[] }) {
  const links = has('diff') && !taskEnded(t)
  return (
    <div className="files">
      {files.map((f) => {
        const n = <>{f.path}<em>{[f.added ? `+${f.added}` : '', f.removed ? `−${f.removed}` : ''].filter(Boolean).join(' ')}</em></>
        return links ? <button type="button" key={f.path} onClick={() => setUI({ pane: 'diff', task: null, art: null, artWide: false, diff: { src: `task:${t.id}`, file: f.path } })}>{n}</button> : <span key={f.path}>{n}</span>
      })}
    </div>
  )
}

export function ReviewCard({ t, ctx, flat }: { t: Task; ctx: 'thread' | 'pin'; flat?: { labelledBy: string } }) {
  const snap = useSnap()
  const ev = useEvidence(t)
  const [fold, setFold] = useState(false)
  const [more, setMore] = useState(false)
  const [, bump] = useState(0)
  const Tile = registry.views.tile
  // its buttons answer at once and wait together (pending.ts): Mark as done holds until the server's state moves on
  // (an On hold card's One more review round settles when its round shows on the task: onHoldRound)
  const acts = useCardActs(`review:${t.id}`, `${tstate(t)}|${t.status ?? ''}|${t.mergeFailed ?? ''}|${t.visionHeld?.head ?? ''}${t.visionHeld?.base ?? ''}|${t.settings?.onHoldRound ? 'r' : ''}`)
  // fork #596: a merge seen going before the link went may be over by now: said as last known, nothing turning
  const past = useLastKnown()
  if (!snap) return null
  const pin = ctx === 'pin'
  // its task merged or closed: what it did and its proof stay, with no question and no choices
  const ended = taskEnded(t)
  const down = placeDown(snap, t.place)
  const branch = onBranch(t)
  const merging = t.status === 'merging' || !!t.accepting
  const rw = readyWords(t)
  // dmalis/shepherdr#730: On hold: the hold leads, then its choices (holdOptions); what its agent said stays the evidence
  const hw = holdWords(t)
  const readOnly = down ? `Can't reach ${down.name}: this waits until the link is back` : undefined
  // its decision, the same on its pin and in its record: the hold's choices as rows, else Not now and its Accept
  const decision = (
    <>
      {/* dmalis/shepherdr#616: the exact pair a vision hold is for; its Accept below sends it */}
      {t.visionHeld && <span className="s">{visionPairWords(t.visionHeld)}</span>}
      {/* VISION promise 7: on its pinned decision too, before the Accept */}
      {!!t.unproven?.length && <span className="s">{t.unproven.join('. ')}.</span>}
      {t.mergeFailed && <span className="s c-red">{t.mergeFailed}</span>}
      {!hw && !ended && later.has(t.id) && <span className="s">It stays under Needs you until you answer. Say what to change in the box below.</span>}
    </>
  )
  const holdOpts = hw ? holdOptions(t, hw, merging, !!past) : undefined
  const ownHold = { label: 'Or tell Shepherdr what to do, in your own words…', onOpen: () => { go(t.place); replyToTask(t) } }
  const accept = (
    <>
      <Btn disabled={waiting(acts.now) || merging} onClick={() => { later.add(t.id); bump((n) => n + 1) }}>{rw.later}</Btn>
      {merging && past ? (
        <Btn kind="pri" aria-disabled data-past="">{LAST_KNOWN} · Merging</Btn>
      ) : merging ? (
        <Btn kind="pri" className="busy" aria-disabled aria-busy><I n="working" c="s16" />Merging…</Btn>
      ) : (
        <ActBtn acts={acts} id="accept" kind="pri" busy={rw.busy} run={() => attempt({ type: 'accept', task: t.id, ...acceptCard(t) })}>
          {rw.go}
        </ActBtn>
      )}
    </>
  )
  // the decision card, the same on its pin and in its thread: the hold's first line is the question, the rest of its
  // why under it, its own lines kept; once merged or closed, nothing to ask
  const asks = ended ? {} : {
    title: hw ? hw.heading : rw.ask, why: hw ? hw.rest || undefined : t.waitsWhy, since: t.needsAt, readOnly,
    options: holdOpts, own: hw ? ownHold : null, actions: hw ? undefined : accept,
  }
  // pinned (the chat's tray: dmalis/shepherdr#898): only the decision card, its detail a link away, as Slack's and
  // Linear's notifications link to the item that holds it
  if (pin) {
    if (ended) return null
    return <DecisionCard id={`review:${t.id}`} kind="hand-in" who={t.name} flat={flat} acts={acts} {...asks}>{decision}</DecisionCard>
  }
  const where = branch ? 'On its own branch' : t.repo === 'folder' ? 'Changed in the folder, no branch' : 'Not a repo'
  const files = ev?.diff?.list ?? []
  // what its checks say, in their own words where they have some ("site builds")
  const checks = ev?.checks && ev.checks.state !== 'none' && ev.checks.state !== 'unknown' ? (ev.checks.state === 'passed' ? ev.checks.text || 'checks passed' : ev.checks.state === 'failed' ? 'checks failed' : 'checks running') : ''
  const foldWords = files.length ? [`${files.length} ${files.length === 1 ? 'file' : 'files'} changed${branch ? '' : ' in the folder'}`, checks].filter(Boolean).join(' · ') : ''
  const proof = t.proof ?? (typeof ev?.proof === 'string' ? ev.proof : ev?.proof?.id)
  // what its agent said with ready: the short summary up top, its details folded under it (an older, too long summary
  // keeps its first sentence and folds the rest)
  const said = saidWords({ summary: t.summary ?? ev?.summary, details: t.details ?? ev?.details }) as { summary: string; details: string }
  return (
    // the decision first, then why it waits for you (dmalis/shepherdr#29); what its agent said follows as evidence
    <DecisionCard id={`review:${t.id}`} kind="hand-in" acts={acts} {...asks}>
      <span className="s">{where}</span>
      {(said.summary || !ended) && <span>{said.summary || 'Ready for you to look at.'}</span>}
      {t.reviewerNotice && <span className="s">{t.reviewerNotice}</span>}
      {t.reviewContinued && <span className="s">{t.reviewContinued}</span>}
      {said.details && (
        <button type="button" className="fold" aria-expanded={more} onClick={() => setMore(!more)}>
          <I n={more ? 'down' : 'right'} c="s16" />
          Details
        </button>
      )}
      {more && said.details && <Markdown text={readable(said.details)} />}
      {proof && Tile && <div className="atile"><Tile id={proof} /></div>}
      {foldWords && (
        <button type="button" className="fold" aria-expanded={fold} onClick={() => setFold(!fold)}>
          <I n={fold ? 'down' : 'right'} c="s16" />
          {foldWords}
        </button>
      )}
      {fold && <HandInFiles t={t} files={files} />}
      {decision}
    </DecisionCard>
  )
}

/** dmalis/shepherdr#898: a hand-in's decision as its pin opens it (the chat's tray): its decision card, then the way to
 *  the task's whole hand-in in Tasks. here: the pin is in the task's own chat, whose record holds it at the top */
export function HandInDecision({ task: t, here, flat }: { task: Task; here: boolean; flat?: { labelledBy: string } }) {
  return (
    <>
      {/* #934: a fix for a red main asks on its red-main card, not as a hand-in */}
      {redAccept(t) ? <BaseWaitCard t={t} pin /> : <ReviewCard t={t} ctx="pin" flat={flat} />}
      {!here && <button type="button" className="lk chlink" onClick={() => open(t)}>See its hand-in in Tasks</button>}
    </>
  )
}

/** dmalis/shepherdr#730: an On hold card's choices as the decision card's rows, as a blocked merge offers them on
 *  GitHub and Linear: the safe one first (the one its why recommends, else One more review round), marked
 *  Recommended, Merge anyway with its risk under it, Close it, then the person's own words to Shepherdr. Each row
 *  says what it changes. Every one is the person's own tap through the service, which runs shepherdr-task as the
 *  person: from an agent's terminal review-more, accept and done are refused (overrides.kind). */
export function holdOptions(t: Task, hw: HoldWords, merging: boolean, past: boolean): DecisionOption[] {
  const added = !!t.settings?.onHoldRound
  type Base = DecisionOption & { busy: string }
  // each choice's row, by its id: what pressing it does and when it can't be pressed
  const row: Record<HoldChoice, (b: Base) => DecisionOption> = {
    // a round already added is done: no longer recommended, nothing to press twice
    review: (b) => ({ ...b, recommended: b.recommended && !added, disabled: merging || added, run: () => attempt({ type: 'task-review-more', chat: taskChat(t) }) }),
    // a merge under way: said on its row, nothing to press (last known: said so, nothing turning). Only the commit this
    // card showed held: a newer hand-in, or the hold taken off since, is refused (a new decision)
    merge: (b) => merging
      ? past ? { ...b, label: `${LAST_KNOWN} · Merging`, disabled: true } : { ...b, going: true, busy: 'Merging…' }
      : { ...b, id: 'accept', run: () => attempt({ type: 'accept', task: t.id, ...acceptCard(t), ...(t.settings?.onHoldHead ? { onHold: t.settings.onHoldHead, onHoldAt: t.settings.onHoldAt } : {}) }) },
    // closing without merging asks first, as its menu's Mark as done does: a slip has no one-tap undo
    close: (b) => ({ ...b, disabled: merging, pick: () => confirm({ title: `Close “${t.name}” without merging?`, body: b.changes, ok: 'Close it', run: () => tryAct({ type: 'close', chat: taskChat(t) }, undefined, b.busy) }) }),
  }
  return hw.choices.map((c) => row[c.id]({ id: c.id, label: c.label, changes: c.line, recommended: c.recommended, busy: c.busy }))
}

/** An agent that crashed or was cut off is never started again by Shepherdr on its own: a card with the reason and
 *  Restart. Stopped by you: the next message carries on. */
export function StoppedCard({ t }: { t: Task }) {
  const acts = useCardActs(`stopped:${t.id}`, `${tstate(t)}|${t.stopped?.why ?? ''}|${t.stopped?.by ?? ''}`)
  if (!t.stopped || t.stopped.by === 'you') return null
  // fork Needs you 5/6: a stop its space's Shepherdr handles first is quiet: it says whose it is, never red
  const theirs = t.action?.owner === 'shepherdr'
  return (
    <div className="card" data-card={`stopped:${t.id}`}>
      <span className={cx('t', !theirs && 'c-red')}>{theirs ? tierLabel('shepherdr', 'Stopped') : 'Stopped'}</span>
      <TaskAgentSummary t={t} className="s" />
      <span>{t.stopped.why || (t.stopped.by === 'limit' ? "It hit its plan's limit." : 'Its agent is no longer running.')}</span>
      <div className="acts">
        <ActBtn acts={acts} id="restart" kind="pri" busy="Restarting…" run={() => attempt({ type: 'task-resume', chat: taskChat(t) })}>Restart</ActBtn>
      </div>
      <ActError acts={acts} />
    </div>
  )
}

/** its agent's alert while it stands (#1561): its words, say a guard's one-time approval code, and Copy. A command
 *  the guard held for the developer is no alert card: it is a pinned question (layer 11c, web/plugins/chat/held-command.tsx) */
function AlertCard({ a }: { a: Alert }) {
  return (
    <div className="card" data-card={`alert:${a.id}`}>
      <span className="t">{alertWhat(a)}</span>
      {a.body && <span>{a.body}</span>}
      {a.body && (
        <div className="acts">
          <Btn onClick={(e) => void copyText(a.body, e.currentTarget).then((ok) => ok && notice('Copied'))}>Copy</Btn>
        </div>
      )}
    </div>
  )
}

/** fork #730: On hold leaves Ready (Working, its row says why), yet its card stays: the person still merges or closes it */
const onHoldCard = (t: Task) => !!t.settings?.onHold && tstate(t) === 'working' && !t.archived

/** dmalis/shepherdr#898: in a chat, a task is one line, only when something changed that matters to the developer
 *  (web/shared/chat-lines.ts), each where it came up: what changed and what, if anything, they must do. The space's
 *  Assistant chat opens the task in Tasks from it; the task's own chat offers the one tap the line names. Its hand-in,
 *  checks and status are its record, under Details at the top of the task (TaskRecord), and a decision of the
 *  developer's own is pinned (the chat's tray, web/shared/open-questions.ts). In a task, its agent's alert, a hand-up
 *  and a settings request stay cards: each asks the developer something. */
function taskCards(snap: Snapshot, thread: Thread): { key: string; at?: number; past?: boolean; after?: (m: Message) => boolean; node: ReactNode }[] {
  const theirs = decisionsOf(snap)
  // lines stay in the chat that asked (SHEP-325): a space's Tasks also holds what works in its folder, its chat does not
  const mine = thread.task ? [thread.task] : tasksIn(snap, thread.place).filter((t) => isEverything(snap, thread.place) || t.place === thread.place)
  const own = !!thread.task
  const lines = mine.flatMap((t) => taskLines(t, theirs.has(t.id)).map((l, i) => ({
    key: l.key,
    // the demo's day: a hand-in waiting stands in the morning's talk, as the fictional conversation tells it
    at: snap.demo && !own && l.kind === 'decision' ? new Date().setHours(7, 30, 0, i + 1) : l.at,
    // how it ended belongs to its moment: an older page brings it in with its messages
    past: l.kind === 'done',
    node: <TaskLine t={t} l={l} own={own} />,
  })))
  // layer 11c: a command the guard held (an Assistant's or a task's) is pinned in the tray (open-questions.ts), never here
  if (!thread.task) return lines
  const t = thread.task
  const standing = taskAlerts(snap).get(t.id)
  const alert = standing?.prompt ? undefined : standing
  return [...lines, ...(alert ? [{ key: `alert:${alert.id}`, at: alert.at, after: () => true, node: <AlertCard a={alert} /> }] : []), ...handUpCards(snap, t), ...overrideCards(t)]
}

/** the one tap a task's own chat offers on its line, and what it says while it goes. (Written with no generic in
 *  angle brackets: test_repo's tooltip scan reads one as an open tag.) */
type LineTap = { label: string; busy: string; done?: string; run: (t: Task) => { type: string; [k: string]: unknown } }
const LINE_ACTS: { [k in LineAct]: LineTap } = {
  restart: { label: 'Restart', busy: 'Restarting…', run: (t) => ({ type: 'task-resume', chat: taskChat(t) }) },
  retry: { label: 'Try again', busy: 'Starting its reviewer…', run: (t) => ({ type: 'task-reviewer-retry', chat: taskChat(t), reviewer: t.reviewerHeld?.find((x) => x.agent)?.agent }) },
  checked: { label: 'I checked GitHub', busy: 'Saving…', run: (t) => ({ type: 'task-queue-checked', chat: taskChat(t) }) },
  'follow-up': { label: 'Start a follow-up', busy: 'Starting the follow-up…', done: 'Follow-up started', run: (t) => ({ type: 'follow-up', chat: taskChat(t) }) },
}

/** A task's one line in a chat (dmalis/shepherdr#898): its mark, then what changed and what to do, wrapping as words do.
 *  In its space's Assistant chat the whole line is the link to the task (Slack's and GitHub's notification rows); in
 *  the task's own chat its name goes (it is the page), and the one tap it needs is a link at its end. */
export function TaskLine({ t, l, own }: { t: Task; l: ChatLine; own: boolean }) {
  const a = own && l.act ? LINE_ACTS[l.act] : null
  // a decision's line is where every link to its hand-in lands (Needs you, a push, the Glance: review:<task>), as its pin is
  const card = l.kind === 'decision' ? `review:${t.id}` : l.key
  const words = (
    <>
      <StatusIcon t={t} time="none" still />
      <span className="kline">
        {/* in the task's own chat, what changed is the link to its record at the top of the page */}
        {own ? <button type="button" className="lk chlw" aria-label={`${l.what}: see its hand-in and status`} onClick={() => openRecord(t)}>{l.what}</button> : <KindName t={t} name={t.name} state={l.what} />}
        {l.todo && <span className="kw">{l.todo}</span>}
        {/* its one tap at the words' end, wrapping with them */}
        {a && <>{' '}<button type="button" className="lk chla" onClick={() => void tryAct(a.run(t), a.done, a.busy)}>{a.label}</button></>}
      </span>
    </>
  )
  if (!own) return <button type="button" className="ref chl" data-card={card} onClick={() => open(t)}>{words}</button>
  return <div className="ref chl" data-card={card}>{words}</div>
}

/** opens a task's record and brings the top of its page into view (its status line, then its record), as the chat
 *  scrolls to any linked card (ui.jump): every task has that top, with a record to open or only its status */
const recordCard = (t: { id: string }) => `record:${t.id}`
const openRecord = (t: Task) => setUI({ jump: recordCard(t) })

/** dmalis/shepherdr#898: the task's record, folded at the top of its page in Tasks: its full hand-in, its checks, what
 *  its merge waits for, a stop, a reviewer that waits, and what came after its merge. The chat says each change in one
 *  line; here is the whole of it, as Linear's and GitHub's item pages hold the detail a notification links to.
 *  Closed at first, so the developer opens it only when they want the detail. */
function TaskRecord({ t }: { t: Task }) {
  // a line's link (openRecord) opens it, on a page drawn fresh too
  const linked = useUI((u) => u.jump === recordCard(t))
  const [open, setOpen] = useState(linked)
  useLayoutEffect(() => { if (linked) setOpen(true) }, [linked])
  // its hand-in stays once it merged or closed, archived too: what it did and its proof, with no choices left, from
  // whatever it handed in (its words, its proof, its pull request or merge: their files and commits are its record).
  // One closed without merging may keep none of those: the time it was handed in says it was. A quiet run (nothing to
  // do, or told in a chat) never handed in: its summary is its own words, not a hand-in
  const ended = taskEnded(t) && !t.quiet && !!(t.summary || t.details || t.proof || t.pr || t.merged || t.needsAtWas)
  const handIn = tstate(t) === 'ready' || t.status === 'merging' || !!t.accepting || onHoldCard(t) || ended
  const cards = [
    handIn && <ReviewCard key="review" t={t} ctx="thread" />,
    t.checksWait && <ChecksCard key="checks" t={t} />,
    t.baseWait && <BaseWaitCard key="base" t={t} />,
    t.redMerge && <RedMergeCard key="red" t={t} />,
    offersAfterMerge(t) && <AfterMergeCard key="after" t={t} />,
    t.queueUnsure && <QueueEntryCard key="queue" t={t} />,
    reviewerWaits(t) && <ReviewerHeldCard key="reviewer" t={t} />,
    stoppedOnItsOwn(t) && <StoppedCard key="stopped" t={t} />,
  ].filter(Boolean)
  if (!cards.length) return null
  const id = `trec-${t.id.replace(/[^\w-]/g, '-')}`
  return (
    <div className="trec">
      <button type="button" className="fold" aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}>
        <I n={open ? 'down' : 'right'} c="s16" />
        {handIn ? 'Hand-in and status' : 'Status'}
      </button>
      {open && <div className="trec-c" id={id}>{cards}</div>}
    </div>
  )
}

/* ---------- an open task ---------- */

/** An open task's header. In the pane: Back to tasks, and Maximize, which gives it the middle. Maximized (SHEP-435,
 *  as Linear's and Notion's peek opened as a full page): Minimize in Back's place puts it back in the pane, and its
 *  space shows under its title, so where it sits and the way back are in sight. */
function TaskHead({ task: t, where, scrolled }: { task: Task; where: 'chat' | 'pane'; scrolled?: boolean }) {
  const ph = useUI((u) => u.phone)
  const hidden = useUI(sideHidden)
  const snap = useSnap()
  const thread: Thread = { chat: taskChat(t), place: t.place, task: t, where }
  const big = where === 'chat'
  // #1473: how it is doing, live, as its row in the list: its ring and its words (maximized, then its space)
  const live = (snap && snap.tasks.find((x) => x.id === t.id)) || t
  // fork #596: Shepherdr can't be reached: its status as last known, with no time left
  const past = useLastKnown()
  const line = past ? `${LAST_KNOWN} · ${withoutLeft(taskLine(live) || statusWord(live).word)}` : headLine(live)
  return (
    <Hd
      back={big ? undefined : { label: 'Back to tasks', run: () => setUI({ task: null }) }}
      lead={big ? <>{hidden && !ph && <IB icon="panel" label="Show the list" onClick={showList} />}<IB icon="shrink" label="Minimize" onClick={minimize} /></> : undefined}
      title={t.name}
      kicker={snap ? <TaskWhere snap={snap} t={live} onShow={() => showRepo(workKey(t))} /> : undefined}
      sub={
        <span className="hline">
          <UrgentWord t={live} />
          <HeadRing t={live} />
          {/* fork UI 14: its status whole, then its pull request; the model gives way first (rows.css) */}
          <span className="hst">{big && snap ? `${line} · in ${spaceLabel(snap, t.place)}` : line}</span>
          <span className="hmore">
            <HeadPr t={live} />
            {/* waiting on its checks, its agent is done: the words what it waits for get the room (dmalis/shepherdr#42) */}
            {!live.checksWait && <TaskAgentSummary t={live} className="head-agent" />}
          </span>
        </span>
      }
      scrolled={scrolled}
    >
      {registry.taskHeader.map((h, i) => <h.View key={i} thread={thread} />)}
      <IB icon="dots" label="More" aria-haspopup="menu" onClick={(e) => taskMenu(e.currentTarget, t, 'thread')} />
      {/* maximized, the space header's own buttons (Artifacts, Tasks) open the pane beside it */}
      {big && !ph && registry.header.map((h, i) => <h.View key={`h${i}`} thread={thread} />)}
      {where === 'pane' && !ph && <IB icon="expand" label="Maximize" onClick={() => maximize(t.id)} />}
      {where === 'pane' && !ph && <IB icon="x" label="Close" onClick={() => togglePane(null)} />}
    </Hd>
  )
}

/** the status line: its status, time left (SHEP-322: never its key; its pull request is in the strip under it, SHEP-348;
 *  where it works is over its title in the header, dmalis/shepherdr#100) */
function TaskTop({ task: t }: { task: Task }) {
  const snap = useSnap()
  // fork #596: Shepherdr can't be reached: the status is said as last known, in no status colour, with no time left
  const past = useLastKnown()
  if (!snap) return null
  const w = statusWord(t)
  const left = past ? '' : leftWords(etaOf(t))
  const strong = !past && (w.tone === 'ask' || w.tone === 'ready' || w.tone === 'warn')
  return (
    <>
    <div className="status" data-card={recordCard(t)}>
      {past && <span>{LAST_KNOWN} ·</span>}
      {/* UI 11: red only for what waits on you, a failed check amber (docs/design.md, Colour) */}
      {strong ? <b className={w.tone === 'ask' ? 'c-red' : w.tone === 'warn' ? 'c-working' : `c-${w.tone}`}>{w.word}</b> : w.word}
      {/* fork Needs you 5/6: a wait its space's Shepherdr handles says what it is about, quietly */}
      {t.action?.owner === 'shepherdr' && tstate(t) === 'ask' && t.action.what && <span>· {t.action.what}</span>}
      {/* dmalis/shepherdr#488 (plugin stalls): went quiet or far past its time, quietly */}
      {t.stall && tstate(t) === 'working' && <span className="stall-w">· {tierLabel('shepherdr', t.stall.words)}</span>}
      {left && <span>· {left}</span>}
    </div>
    {/* dmalis/shepherdr#601: a switch that didn't take effect, under it while it works and after */}
    <SwitchNotice t={t} />
    {/* dmalis/shepherdr#898: its hand-in and status, folded: the chat says each change in one line */}
    <TaskRecord t={t} />
    </>
  )
}

/** the one quiet line under it: the space that asked for it, a tap opens that chat */
function AskedIn({ snap, t }: { snap: Snapshot; t: Task }) {
  const words = askedWords(snap, t)
  if (!words || !t.asked) return null
  const id = t.asked
  return <button type="button" className="asked lk" onClick={() => go(id)}>{words}</button>
}

function TaskPane({ t }: { t: Task }) {
  const snap = useSnap()!
  const ui = useUI()
  const thread: Thread = { chat: taskChat(t), place: t.place, task: t, where: 'pane' }
  const down = placeDown(snap, t.place)
  const Body = registry.chatBody.find((b) => b.when(ui, thread))?.View
  const Messages = registry.views.messages
  const Box = registry.views.box
  const drawer = registry.drawer.find((d) => d.when(ui, thread))
  return (
    <PaneFrame
      head={(sc) => <TaskHead task={t} where="pane" scrolled={sc} />}
      under={registry.underHead.map((u, i) => <u.View key={i} thread={thread} />)}
      scrollKey={thread.chat}
      foot={!down && !Body && Box ? (
        <>
          {registry.aboveBox.filter((a) => a.inPane).map((a, i) => <a.View key={i} thread={thread} />)}
          <Box thread={thread} placeholder={placeholderOf(snap, thread)} />
        </>
      ) : down ? registry.aboveBox.filter((a) => a.inPane && a.whenDown).map((a, i) => <a.View key={i} thread={thread} />) : undefined}
      drawer={drawer && (
        <>
          <div className="rzh" {...edge('term')} />
          <div className="tdr"><drawer.View thread={thread} /></div>
        </>
      )}
    >
      <div className="msgs">
        {down ? (
          <Empty title={`Can't reach ${down.name}`}>{down.unreachableSince ? `Last seen ${down.unreachableSince}. ` : ''}Work there carries on, and shows here when the link is back.</Empty>
        ) : Body ? (
          <Body thread={thread} />
        ) : (
          <>
            <TaskTop task={t} />
            <GitStrip t={t} />
            <AskedIn snap={snap} t={t} />
            {Messages && <Messages thread={thread} />}
          </>
        )}
      </div>
    </PaneFrame>
  )
}

/* ---------- the list ---------- */

export function TaskRow({ snap, t, tag, alert }: { snap: Snapshot; t: Task; tag: boolean; alert?: Alert }) {
  const cur = useUI((u) => u.task === t.id)
  const down = placeDown(snap, t.place)
  const s = tstate(t)
  // fork #596: Shepherdr can't be reached: its line starts "Last known ·" (its mark dims, StatusIcon)
  const past = useLastKnown() && !down
  // fork Needs you 5/6: one with an open action keeps its last known row, saying it can't be checked now
  const sub = down && t.action ? `${cantCheck(down.name)} · ${taskLine(t)}` : down ? `Can't reach ${down.name} · last seen ${{ ask: 'asking', working: 'working', ready: 'ready', next: 'waiting', done: 'done', archived: 'done' }[s]}` : past ? `${LAST_KNOWN} · ${withoutLeft(taskLine(t) || statusWord(t).word)}` : taskLine(t)
  const when = down ? '' : taskWhen(t)
  // a slide to the right replies to it in the space's chat, as to a message (Reply in chat); fork #185: a slide to the
  // left shows its safe actions (swipe.tsx), and a press held still opens its menu, as a message's does
  // dmalis/shepherdr#415: a press held on its ring or urgent mark says what it means, elsewhere opens its menu; the lift's
  // click is already swallowed (swallowClick), so the next tap on the row opens it again
  const { on, slide, armed, skip, moving, sliding, tray } = useSlide(() => replyToTask(t), { acts: down ? [] : swipeActs(snap, t), hold: (el) => { skip.current = false; explainHeld(el) || taskMenu(el, t, 'row') } })
  // fork UI 14: the one shortcut its state calls for, with a mouse (rows.css)
  const sc = down ? null : shortcutOf(snap, t)
  return (
    <div className={cx('rowx tsl', sliding && 'sl')} data-task-row={t.id} {...on}>
      <SlideHint slide={slide} armed={armed} />
      <button type="button" className={cx('row row2 tk', down && 'dim', moving.className)} style={moving.style} onTransitionEnd={moving.onTransitionEnd} inert={moving.inert} aria-current={cur} onClick={(e) => (skip.current ? void (skip.current = false) : explainAt(e.target, e.currentTarget) || open(t))}>
        <StatusIcon t={t} dim={!!down} />
        <span className="n">
          <span className="l1"><UrgentMark t={t} />{t.name}</span>
          {/* fork UI 14: one line of what it needs or just did (an alert's kind, then its words) */}
          {/* dmalis/shepherdr#415: an urgent one's line starts with "Urgent ·" */}
          {alert && !down ? (
            <span className="l2 one">{past && `${LAST_KNOWN} · `}<UrgentTag t={t} more /><span className="alw">{alertWhat(alert)}</span>{alert.body && <> · {alert.body}</>}</span>
          ) : (sub || t.urgent) && <span className="l2 one"><UrgentTag t={t} more={!!sub} />{sub}</span>}
          {/* one repo picked leaves the line out, unless it says the space it came from (dmalis/shepherdr#131) */}
          {(tag || !!fromSpace(snap, t)) && t.work && <RepoLine snap={snap} t={t} />}
        </span>
        {/* with a shortcut, the time's place holds its size too, so the shortcut over it never covers the name (rows.css) */}
        {sc ? (
          <span className="v vsc">
            {when && <span className="vw">{when}</span>}
            <span className="btn s vsz" aria-hidden="true"><I n={sc.icon} />{sc.label}</span>
          </span>
        ) : when && <span className="v">{when}</span>}
      </button>
      {sc && <ShortcutBtn sc={sc} className={moving.className} style={moving.style} />}
      <IB icon="dots" label={`More for ${t.name}`} aria-haspopup="menu" className={moving.className} style={moving.style} inert={moving.inert} onClick={(e) => taskMenu(e.currentTarget, t, 'row')} />
      <SlideActs tray={tray} />
    </div>
  )
}

/** a repo's tasks: its name, folder and machine, and its space, or "Make it a space" when none works there */
function RepoHead({ snap, r }: { snap: Snapshot; r: Repo }) {
  const sp = spaceOnFolder(snap, r)
  const n = r.tasks.length
  const facts = [r.short !== r.name ? r.short : '', snap.machines.length > 1 ? machineLabel(snap, r.machine) : '', `${n} ${n === 1 ? 'task' : 'tasks'}`].filter(Boolean).join(' · ')
  return (
    <div className="rhead">
      <I n="folder" />
      <span className="n">
        <span className="l1">{r.name}</span>
        <span className="l2">{facts}</span>
      </span>
      {sp ? (
        <Btn onClick={() => go(sp.id)}>Open {spaceLabel(snap, sp.id)}</Btn>
      ) : (
        <Btn onClick={() => newSpaceDialog(r.machine, { name: r.repo ? r.name : '', folder: r.short })}>Make it a space</Btn>
      )}
      <IB icon="x" label="Show all tasks" onClick={() => setTF((x) => ({ ...x, repo: [] }))} />
    </div>
  )
}

/** Layer 5 (#844, Feedback bf62be784f): each task list the service couldn't read whole (dmalis/shepherdr#820), named
 *  above the list whatever its filter or view, and when no task shows at all: a panel never looks empty with no word
 *  why. The warnings line above Everything's box says it too; this one can't be closed, as the lists are still missing */
const UnreadLists = ({ snap }: { snap: Snapshot }) => (snap.warnings ?? []).filter((w) => w.list).map((w) => (
  <div key={w.id} className="row row2" role="note">
    <I n="warn" c="c-ask" />
    <span className="n"><span className="l1">{w.text}</span><span className="l2">Its tasks may be missing below</span></span>
  </div>
))

/** fork UI 13: a view with nothing in it says so, and offers All */
const EMPTY_VIEW: Record<View, string> = { needs: 'Nothing needs you', working: 'Nothing working', stopped: 'Nothing stopped', today: 'Nothing done today yet', urgent: 'Nothing urgent' }

function Now({ snap, place }: { snap: Snapshot; place: string }) {
  const ui = useUI()
  const f = ui.tf
  // fork #596: while Shepherdr can't be reached, the Needs you count is last known: its header says so in words
  const past = useLastKnown()
  // one repo picked: its head on top (its space, or Make it a space), and the rows leave out its tag
  const repo = f.repo.length === 1 ? reposOf(snap).find((r) => r.key === f.repo[0]) : undefined
  // and the quiet lines other plugins put over the groups (stalls: an install held, dmalis/shepherdr#488)
  const top = <>
    {repo && <RepoHead snap={snap} r={repo} />}
    <UnreadLists snap={snap} />
    {registry.tasksTop.map((x, i) => <x.View key={i} snap={snap} place={place} />)}
  </>
  const alerts = taskAlerts(snap)
  const filtered = filterTasks(snap, f, place)
  const byId = new Map(filtered.filter((t) => !t.archived).map((t) => [t.id, t]))
  // fork Needs you 5/6: the task's other open actions of yours (a second prompt, a question asked from a card while it
  // works): a row each under Needs you, so the group shows as many as the count counts (web/shared/attention.ts)
  // (only in All and Needs you: another view lists tasks by their own state)
  const queued = !f.view || f.view === 'needs' ? [...byId.values()].flatMap((task) => moreActions(snap, task).map((a) => ({ task, a }))) : []
  const asks = needsAsks(snap, f, place)
  // fork UI 13: the Needs you view lists the Needs you group alone (a working task with a question of yours shows by
  // its question's row); in a view every group starts open, folded apart from the list's own (Done today is a Done)
  const groups = nowGroups(filtered, alerts).filter((g) => (g.tasks.length || (g.name === 'Needs you' && queued.length + asks.length)) && (f.view !== 'needs' || g.name === 'Needs you'))
  // a filter picked: its new count said once to a screen reader (the one live region, live.ts)
  useSayOnChange(JSON.stringify(f), filterCountWords(groups.reduce((n, g) => n + g.tasks.length, 0)))
  if (!groups.length)
    return snap.tasks.length ? (
      <>
        {top}
        {f.view && !filterOn(snap, f, place) ? (
          <Empty title={EMPTY_VIEW[f.view]} act={{ label: 'Show all tasks', run: () => setTF((x) => pickView(x, undefined)) }}>This view shows only some tasks.</Empty>
        ) : !filterOn(snap, f, place) && hereOn(snap, f, place) ? (
          // "Tasks follows the open space": nothing here yet, other spaces have some: one tap shows them
          <Empty title={`No tasks in ${scopeLabel(snap, f, place)}`} act={{ label: 'Show all spaces', run: () => setTF((x) => ({ ...x, allSpaces: true })) }}>Ask in this chat to add one.</Empty>
        ) : (
          <Empty title="No tasks match" act={{ label: 'Clear filter', run: () => setUI({ tf: NO_FILTER }) }}>Clear the filter to see every task here.</Empty>
        )}
      </>
    ) : (
      <>
        <UnreadLists snap={snap} />
        <Empty title="No tasks yet" act={{ label: 'Ask in the chat', run: askInChat }}>Ask in a chat to add one.</Empty>
      </>
    )
  return (
    <>
      {top}
      {groups.map((g) => {
        // Done and Archived start folded; the others open
        const o = ui.open[g.name] ?? !['Done', 'Archived'].includes(g.name)
        // fork UI 13: a view's groups start open, and fold apart from the list's own (Done today is a Done)
        const key = f.view ? `${f.view}:${g.name}` : g.name
        const isOpen = f.view ? (ui.open[key] ?? true) : o
        const shown = g.name === 'Done' ? g.tasks.slice(0, ui.doneShown) : g.tasks
        const questions = g.name === 'Needs you' ? queued : []
        const chats = g.name === 'Needs you' ? asks : []
        return (
          <div key={g.name} style={{ display: 'contents' }}>
            <button type="button" className="grp" aria-expanded={isOpen} onClick={() => setUI({ open: { ...ui.open, [key]: !isOpen } })}>
              {g.name} · {g.tasks.length + questions.length + chats.length}
              {past && g.name === 'Needs you' && <span className="grp-past"> · {LAST_KNOWN}</span>}
              <I n="down" c="s16" />
            </button>
            {/* its hand-up's words when that is what its row leads with (another of its actions has a row of its own below) */}
            {isOpen && (!['Needs you', 'Paused', 'Done', 'Archived'].includes(g.name) ? urgentFirst(shown) : shown).map((t) => <TaskRow key={t.id} snap={snap} t={t} tag={!repo} alert={!t.action || t.action.kind === 'alert' ? alerts.get(t.id) : undefined} />)}
            {isOpen && questions.map(({ task, a }) => <Row key={a.id} icon="chat"
              label={a.what} sub={task.name} onClick={() => { openTask(task.id); if (a.card) setUI({ jump: a.card }) }} />)}
            {isOpen && chats.map((i) => <AskRow key={`ask:${i.place}:${i.card}`} snap={snap} i={i} />)}
            {isOpen && shown.length < g.tasks.length && (
              <button type="button" className="grp" onClick={() => setUI({ doneShown: ui.doneShown + 20 })}>Show more</button>
            )}
          </div>
        )
      })}
    </>
  )
}

/* ---------- the filter ---------- */

const setTF = (f: (tf: TaskFilter) => TaskFilter) => setUI((ui) => ({ tf: f(clean(ui.tf)) }))

/** a box in a multi-select row: ticked when the choice is on */
const Tick = ({ on }: { on: boolean }) => <span className={cx('cbx', on && 'on')} aria-hidden="true">{on && <I n="check" />}</span>

/** the menu (a sheet on a phone): the quick choices, then State, Machine, Space and Repo, each a multi-select under its
 *  name, in the list's filter rhythm (MenuGroup); it stays open while you pick. Each row: its box, its name (a space's or
 *  repo's machine quiet beside it when there are several) and how many tasks it has. Its body scrolls, fading at the
 *  edge with more; Clear stays at its foot while a filter is on. A long Space or Repo list gets a search box. */
function FilterMenu() {
  const snap = useSnap()
  const f = useUI((u) => u.tf)
  const at = useUI((u) => u.at)
  const [qs, setQs] = useState<Record<string, string>>({})
  const body = useRef<HTMLDivElement>(null)
  const [fade, setFade] = useState({ up: false, down: false })
  const look = () => {
    const el = body.current
    if (!el) return
    const next = { up: el.scrollTop > 1, down: el.scrollHeight - el.scrollTop - el.clientHeight > 1 }
    setFade((was) => (was.up === next.up && was.down === next.down ? was : next))
  }
  useLayoutEffect(() => {
    look()
    const el = body.current
    const ro = el && typeof ResizeObserver !== 'undefined' ? new ResizeObserver(look) : null
    if (el) ro?.observe(el)
    return () => ro?.disconnect()
  })
  if (!snap) return null
  const inSpace = !!at && !isEverything(snap, at)
  const machines = new Set(snap.machines.map((m) => m.machine)).size > 1
  const check = (key: string, label: ReactNode, on: boolean, run: () => void, n?: number, sub?: string) => (
    <Row key={key} lead={<Tick on={on} />} label={label} sub={sub} value={n ? String(n) : undefined} role="checkbox" aria-checked={on} onClick={run} />
  )
  const group = (key: GroupKey, name: string) => {
    // fork UI 13: each choice counts what the list would show with it, in the view you're in
    const all = choices(snap, key, f, at)
    if (!groupNarrows(snap, key, f, at)) return null
    const many = (key === 'space' || key === 'repo') && all.length > 8
    const q = qs[key] ?? ''
    const shown = many && q ? all.filter((c) => `${c.label} ${c.machine ?? ''}`.toLowerCase().includes(q.toLowerCase())) : all
    const find = key === 'space' ? 'Find a space' : 'Find a project'
    return (
      <MenuGroup key={key} cap={name}>
        {many && <input className="inp tfq" name={`${key}-search`} aria-label={find} placeholder={find} value={q} onChange={(e) => setQs({ ...qs, [key]: e.target.value })} />}
        {shown.map((c) => {
          // a project names its machine only when another of its name is on one (choices() says when)
          const where = (key === 'repo' || machines) && c.machine ? c.machine : ''
          const label = where ? <><span className="tft">{c.label}</span><span className="tfw">{where}</span></> : c.label
          return check(c.id, label, f[key].includes(c.id), () => setTF((x) => toggle(x, key, c.id)), c.n)
        })}
        {many && q && !shown.length && <p className="tfnone">Nothing called “{q}”</p>}
      </MenuGroup>
    )
  }
  const on = filterOn(snap, f, at)
  const picked = chipsOf(snap, f, at).length
  return (
    <div className="tfm">
      <div ref={body} className="tfb" onScroll={look} data-up={fade.up || undefined} data-down={fade.down || undefined}>
        {/* fork UI 13: Project first, then Space (where it was asked), then Machine and State; the quick choices last */}
        {GROUPS.map((g) => group(g.key, g.name))}
        <MenuGroup>
          {/* "Tasks follows the open space": the list is this space's; this shows every space's until you go to another */}
          {inSpace && check('allSpaces', 'All spaces', f.allSpaces, () => setTF((x) => ({ ...x, allSpaces: !x.allSpaces })), undefined, 'Every space’s tasks, until you go to another space')}
          {check('hideDone', 'Hide done', f.hideDone, () => setTF((x) => ({ ...x, hideDone: !x.hideDone, state: x.hideDone ? x.state : x.state.filter((s) => s !== 'done' && s !== 'archived') })))}
        </MenuGroup>
      </div>
      {on && (
        <div className="tff">
          {/* the view stays: it has its own row, one tap back to All */}
          <Row icon="x" label="Clear filters" value={`${picked} on`} role="menuitem" onClick={() => setTF((x) => (x.view ? { ...NO_FILTER, view: x.view } : NO_FILTER))} />
        </div>
      )}
    </div>
  )
}

/** the filter button: the sidebar's, with a dot while a filter is on; its menu stays inside the panel, lined up with it */
function FilterButton() {
  const snap = useSnap()
  const f = useUI((u) => u.tf)
  const at = useUI((u) => u.at)
  const on = !!snap && filterOn(snap, f, at)
  return (
    <IB icon="filter" label={on ? 'Filter tasks (on)' : 'Filter tasks'} aria-haspopup="dialog" data-marks="" onClick={(e) => openMenu(e.currentTarget, () => <FilterMenu />, { label: 'Filter tasks', within: e.currentTarget.closest('.hd')?.parentElement })}>
      {on && <span className="fdot" />}
    </IB>
  )
}

/** the choices that are on, each taken off by its ✕ */
function Chips({ snap }: { snap: Snapshot }) {
  const f = useUI((u) => u.tf)
  const at = useUI((u) => u.at)
  const chips = chipsOf(snap, f, at)
  if (!chips.length) return null
  return (
    <div className="fchips tfc" role="list" aria-label="Filters on">
      {chips.map((c) => (
        <span key={c.key} className="fchip" role="listitem">
          <I n={c.icon} c="s16" />
          <span className="tfl">{c.label}</span>
          <button type="button" aria-label={`Remove ${c.label}`} onClick={() => setTF(c.off)}><I n="x" c="s16" /></button>
        </span>
      ))}
    </div>
  )
}

function TasksPane() {
  const snap = useSnap()
  const ui = useUI()
  if (!snap) return null
  const t = ui.task ? snap.tasks.find((x) => x.id === ui.task) : undefined
  if (t) return <TaskPane t={t} />
  const Scheduled = has('schedules') ? registry.views.scheduled : undefined
  const tab = Scheduled ? ui.tab : 'Now'
  const now = tab === 'Now' || !Scheduled
  // "Tasks follows the open space": the heading always names whose tasks these are (Linear, Slack); the schedules keep
  // their space's own, the filter is Now's
  const inSp = now ? ` in ${scopeLabel(snap, ui.tf, ui.at)}` : isEverything(snap, ui.at) ? '' : ` in ${spaceLabel(snap, ui.at)}`
  return (
    <PaneFrame
      head={(sc) => (
        <Hd title={`Tasks${inSp}`} pad={ui.phone ? 12 : 4} scrolled={sc}>
          {now && <FilterButton />}
          {!ui.phone && <IB icon="x" label="Close" onClick={() => togglePane(null)} />}
        </Hd>
      )}
    >
      {Scheduled && (
        <div className="tabs" role="tablist">
          {(['Now', 'Scheduled'] as const).map((n) => (
            <button type="button" key={n} className="tab" role="tab" aria-selected={tab === n} aria-pressed={tab === n} onClick={() => setUI({ tab: n })}>{n}</button>
          ))}
        </div>
      )}
      {now && <Views snap={snap} />}
      {now && <Chips snap={snap} />}
      {now ? <Now snap={snap} place={ui.at} /> : <Scheduled place={ui.at} />}
    </PaneFrame>
  )
}

function TasksButton() {
  const snap = useSnap()
  const on = useUI((u) => u.pane === 'tasks')
  const at = useUI((u) => u.at)
  const tf = useUI((u) => u.tf)
  // red: what needs you here, and a tap lists it (web/src/needs-count.tsx); else the filter's own quiet count
  const red = snap ? needsCount(snap, at) : 0
  // fork #596: Shepherdr can't be reached: the count is last known, quiet, never red (red is someone who must act now)
  const past = useLastKnown()
  return (
    <IB icon="tasks" label={red ? `Tasks, ${past ? lastKnownSaid(needsWords(red)) : needsWords(red)}` : 'Tasks'} pressed={on} onClick={() => (red && listNeeds([at])) || togglePane('tasks')}>
      {snap && (red ? <span className={cx('cnt', !past && 'needs')}>{red}</span> : <Cnt n={filterCount(snap, tf, at)} />)}
    </IB>
  )
}

export default definePlugin({
  name: 'tasks',
  setup(reg) {
    reg.header.push({ order: 50, View: TasksButton })
    reg.bar.push({ order: 10, pane: 'tasks', label: 'Tasks', icon: 'tasks', count: (snap, place) => filterCount(snap, getState().ui.tf, place), needs: needsCount, openNeeds: (_, place) => listNeeds([place]) })
    reg.panes.push({ id: 'tasks', View: TasksPane })
    reg.views.taskHead = TaskHead
    reg.views.taskTop = TaskTop
    // dmalis/shepherdr#898: a task is one line in a chat; a decision of the developer's own opens from its pin
    reg.chatCards.push({ order: 20, cards: taskCards })
    reg.views.decision = HandInDecision
    reg.commands.push(...taskCommands())
  },
})

/* ---------- commands: the palette's rows and their shortcuts ---------- */

const ready = () => { const t = focusTask(); return t && (tstate(t) === 'ready' || onHoldCard(t)) && !t.accepting && t.status !== 'merging' ? t : undefined }
const shownRows = () => [...document.querySelectorAll<HTMLElement>('.col [data-task-row]')].map((r) => r.dataset.taskRow!)
/** J and K: the next or previous task of the Tasks pane's list, opened */
function step(by: 1 | -1) {
  const ids = shownRows()
  if (!ids.length) return
  const at = ids.indexOf(getState().ui.task ?? '')
  const id = ids[at < 0 ? (by > 0 ? 0 : ids.length - 1) : Math.min(ids.length - 1, Math.max(0, at + by))]
  const t = getState().snap?.tasks.find((x) => x.id === id)
  if (t) open(t)
  document.querySelector(`[data-task-row="${CSS.escape(id)}"]`)?.scrollIntoView({ block: 'nearest' })
}

/** G T opens Tasks (Linear's and GitHub's "go to"); J/K step through them (Gmail, Linear); E is Mark as done on the task
 *  in focus when it waits for you, as its card's button (Superhuman, Linear), H its Not now; C asks for a new task
 *  (Linear's create); F maximizes; Cmd+. stops its agent (the Mac's own cancel) */
function taskCommands(): Command[] {
  const open1 = () => !!focusTask()
  return [
    { id: 'tasks.open', title: 'Open Tasks', area: 'Go to', icon: 'tasks', keys: ['G T'], words: 'pane panel list show', run: () => setUI((ui) => (ui.pane === 'tasks' && !ui.task ? {} : { pane: 'tasks', task: null, art: null, artWide: false })) },
    { id: 'tasks.next', title: 'Next task', area: 'Tasks', icon: 'down', keys: ['J'], when: () => getState().ui.pane === 'tasks', run: () => step(1) },
    { id: 'tasks.prev', title: 'Previous task', area: 'Tasks', icon: 'up', keys: ['K'], when: () => getState().ui.pane === 'tasks', run: () => step(-1) },
    { id: 'tasks.new', title: 'New task', area: 'Tasks', icon: 'plus', keys: ['C'], words: 'create add make', when: () => !!getState().snap?.places.length, run: () => {
      const { snap, ui } = getState()
      const chat = snap?.places.find((p) => p.id === ui.at)?.chat
      if (ui.max) setUI({ max: null })
      // a task is made by asking the space's Assistant: the box starts the ask
      requestAnimationFrame(() => focusBox(chat, 'New task: '))
    } },
    { id: 'tasks.done', title: 'Mark as done and merge', area: 'Tasks', icon: 'check', keys: ['E'], words: 'accept merge approve finish', when: () => !!ready(), run: () => {
      const t = ready()
      if (t) void tryAct({ type: 'accept', task: t.id, ...acceptCard(t) }, undefined, onBranch(t) ? 'Merging…' : 'Marking as done…')
    } },
    { id: 'tasks.later', title: 'Not now', area: 'Tasks', icon: 'clock', keys: ['H'], words: 'later skip review', when: () => !!ready() && !later.has(ready()!.id), run: () => {
      const t = ready()
      if (!t) return
      later.add(t.id)
      notice('Not now: it stays under Needs you')
    } },
    { id: 'tasks.stop', title: 'Stop the agent', area: 'Tasks', icon: 'stop', keys: ['Mod+.'], words: 'stop pause cancel interrupt', when: () => { const c = focusChat(); const { snap } = getState(); const t = focusTask(); return !!c && !!snap && (t ? tstate(t) === 'working' : !!snap.places.find((p) => p.id === getState().ui.at)) }, run: () => {
      const c = focusChat()
      if (c) void tryAct({ type: 'stop', chat: c }, undefined, 'Stopping…')
    } },
    { id: 'tasks.max', title: 'Maximize the task', area: 'Tasks', icon: 'expand', keys: ['F'], words: 'minimize full focus expand shrink', when: () => !getState().ui.phone && (open1() || !!getState().ui.max), run: () => {
      const { ui } = getState()
      if (ui.max && (!ui.task || ui.pane !== 'tasks')) return minimize()
      const t = focusTask()
      if (t) ui.max === t.id ? minimize() : maximize(t.id)
    } },
    { id: 'tasks.rename', title: 'Rename the task', area: 'Tasks', icon: 'pen', words: 'name title', when: open1, run: () => {
      const t = focusTask()
      if (t) renameDialog(t.name, (name) => tryAct({ type: 'task-rename', chat: taskChat(t), name }))
    } },
  ]
}

export { notice }
