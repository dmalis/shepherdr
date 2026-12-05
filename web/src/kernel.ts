// The app's small kernel (3.2): the named places plugins fill, the store (the server's data and what is on screen),
// the link to the server, the address bar. Every feature is a plugin on these places; the shell (App.tsx) only lays
// them out.
import { useSyncExternalStore, type FC, type ReactNode } from 'react'
import { buildId } from '@shared/build.ts'
import type { Stamp } from '@shared/build-stamp.ts'
import { afterLoad, mayRetry, OWN_VERSION, readMark, safeNow, writeMark, type Now } from './update.ts'
import type { Action, Chat, Message, ReplyQuote, ServerEvent, Snapshot, Task, UpdateStatus } from '@shared/types.ts'
import { everything, placeOf, taskChat, taskOf, type ListFilter, type Space } from '@shared/view.ts'
import { clean, leaveSpace, NO_FILTER, type TaskFilter } from '@shared/task-filter.ts'
import { apply, chatApply, follow } from '@shared/patch.ts'
import type { IconName } from './icons.ts'
import { catchLink } from './applink.ts'
import { BASE_WITHIN, heartbeatDue, OPEN_WITHIN, PONG_LATE, PONG_WITHIN, retryIn } from './link.ts'
import { expire, loadOutbox, newlyFailed, newlyUnsure, prune, saveOutbox, settle, type Outgoing } from './outbox.ts'
import { draftParts, keepDraft, keepEach, settleDrafts } from './draft.ts'
import { say } from './live.ts'
import { failedFelt, whenCalling } from './feel.ts'
import { failedSendWords, LINK_BACK, LINK_LOST, LINK_UPDATING, unsureSendWords } from './states.ts'
import { setupGuarded } from './guard.tsx'
import { HttpError, wakeAll } from './uploads.ts'
import { SHOW_AFTER } from './pending.ts'
import { dismiss, toast, type ToastOpts } from './toasts.ts'
import { widthUpTo } from './prefs.ts'
import { markPast } from './past.ts'

/* ---------- the places plugins fill ---------- */

/** what a chat column or a task's thread is showing: a space's chat, or a task */
export interface Thread {
  /** the chat's key on the server */
  chat: string
  /** the space it is in */
  place: string
  /** the task, when it is a task's thread */
  task?: Task
  /** where it is drawn: the middle column or the right-hand pane */
  where: 'chat' | 'pane'
}

/** One row of a menu: a popover's on a desktop, a sheet's on a phone. */
export interface MenuRow {
  icon?: IconName
  label: string
  /** quiet words at the row's right */
  value?: string
  danger?: boolean
  /** a line above it */
  line?: boolean
  /** a view it opens (Terminal, Screen): checked while that view is open */
  on?: boolean
  /** rows it folds open to (Move to group) */
  sub?: MenuRow[]
  /** the command it is too: its shortcut shows at the row's end */
  cmd?: string
  run?: () => void
}

/** One thing the app can do, from the palette (Cmd+K) and by its shortcut. A plugin registers its own; a plugin
 *  switched off takes them with it. Its id is what Settings › Shortcuts keeps a changed shortcut under: never rename one. */
export interface Command {
  /** "<plugin>.<what>", e.g. "tasks.open" */
  id: string
  title: string
  /** the sheet's and Settings › Shortcuts' heading it goes under: General, Go to, Spaces, Chat, Tasks, Terminal, Voice */
  area: string
  icon?: IconName
  /** the shortcuts it has unless changed, written for every computer: "Mod+K" (⌘K on a Mac, Ctrl+K elsewhere),
   *  "Ctrl+`" (the Control key on a Mac too), "Shift+/" (?), "G T" (G, then T) */
  keys?: string[]
  /** more words the palette finds it by */
  words?: string
  /** it can run now (a task is open, a pane is there): otherwise its shortcut passes and the palette leaves it out */
  when?: () => boolean
  run: () => void
  /** its shortcut works while a terminal has the keys too: only the palette and your own terminal */
  terminal?: boolean
  /** by its shortcut only, not a row of the palette (Space 1–9) */
  hidden?: boolean
}

export interface Pane {
  id: string
  /** fills the right-hand pane (the whole screen on a phone): header, body and foot are its own */
  View: FC
}

export interface SettingsSection {
  name: string
  icon: IconName
  order: number
  /** shown in the window for everything, in a space's, or both */
  scope: 'all' | 'space' | 'both'
  /** `place`: the space whose settings these are, or 'all' */
  View: FC<{ place: string }>
  /** dmalis/shepherdr#995: its rows for Settings' search: a label as it shows, or a row with the words that find it
   *  and the scope it shows at (`project` or `everywhere`, as Settings' own index marks its rows), and the row that
   *  shows it (`under`: while that is off, a result rings it instead) */
  rows?: (string | { label: string; words?: string; project?: true; everywhere?: true; under?: string })[]
}

export interface Registry {
  /** the parts of a thread (a chat or a task), drawn by the shell in the middle and by the Tasks pane */
  views: {
    /** a chat's messages, with what plugins draw between and after them */
    messages?: FC<{ thread: Thread }>
    /** the message box: the text, then +, the agent line, the mic and the round button (Send; a voice call while empty) */
    box?: FC<{ thread: Thread; placeholder: string }>
    /** the message box's right end (voice): the mic, and the round button where Send is, a voice call while the box
     *  is empty (SHEP-363); without it the box ends with Send */
    boxEnd?: FC<{ thread: Thread; setText: SetText; filled: boolean; send: () => void; later?: () => void }>
    /** an open task's header: back, title, its menu (Terminal and Screen are in it), and Expand and Close in the pane */
    taskHead?: FC<{ task: Task; where: 'chat' | 'pane'; scrolled?: boolean }>
    /** an open task's status line, over its messages */
    taskTop?: FC<{ task: Task }>
    /** dmalis/shepherdr#898: a hand-in's decision as a chat's pinned bar opens it (tasks); here: the bar is
     *  that task's own chat's */
    decision?: FC<{ task: Task; here: boolean; flat?: { labelledBy: string } }>
    /** Tasks › Scheduled: the schedules of a space, or of every space (schedules) */
    scheduled?: FC<{ place: string }>
    /** a page as a picture tile: in a chat, on a review card, in the Artifacts grid (artifacts) */
    tile?: FC<{ id: string }>
    /** search: one box for spaces, tasks and artifacts */
    search?: FC<{ close: () => void }>
    /** under Settings › About's version rows (whatsnew: What's new, fork patch #70) */
    about?: FC
    /** the list's Feedback row (feedback: its count, and it opens the Feedback page); without it, the old box */
    feedbackRow?: FC
    /** the picker row a dialog shows for an agent choice lives in picker.tsx; the settings window in settings.tsx */
  }
  /** buttons at the right of a chat's header, in order: Artifacts, Tasks (Tasks last: it opens where its pane's Close lands). Terminal and Screen are rows of the space's
   *  name menu instead; the voice call is the message box's round button. `phone`: also in a phone's header (none: the
   *  rest live in its bottom bar) */
  header: { order: number; phone?: boolean; View: FC<{ thread: Thread }> }[]
  /** buttons in an open task's header, after its title (none today: Terminal and Screen are in its ⋯ menu) */
  taskHeader: { order: number; View: FC<{ thread: Thread }> }[]
  /** what the right-hand pane can show */
  panes: Pane[]
  /** the phone's bottom pill, after Chat */
  /** needs: what needs you there, shown red in the count's place; openNeeds: a tap while it is red */
  bar: { order: number; pane: string; label: string; icon: IconName; count?: (snap: Snapshot, place: string) => number; needs?: (snap: Snapshot, place: string) => number; openNeeds?: (snap: Snapshot, place: string) => boolean }[]
  /** rows of a space's menu, first, before Settings: Terminal and Screen (only from the header's name: `head`), then
   *  View as terminal */
  spaceMenu: { order: number; rows: (place: Space, head: boolean) => MenuRow[] }[]
  /** rows of a task's menu (its row's and its thread's) */
  taskMenu: { order: number; rows: (task: Task, where: 'row' | 'thread') => MenuRow[] }[]
  /** drawn in a chat between its messages: under a message (cards, artifact tiles) */
  messageParts: { order: number; View: FC<{ msg: Message; chat: Chat; thread: Thread }> }[]
  /** a small mark under a message's bubble (reactions) */
  messageEdge: { order: number; View: FC<{ msg: Message; chat: Chat }> }[]
  /** a message's quick actions, first in the bar a tap or a mouse over it shows (SHEP-332: add a reaction); a phone's
   *  narrow bar shows only the first */
  messageQuick: { order: number; View: FC<{ msg: Message; chat: Chat }> }[]
  /** rows of a message's menu, and what sits above them (the emoji row) */
  messageMenu: { order: number; Top?: FC<{ msg: Message; chat: Chat; close: () => void }>; rows?: (msg: Message, chat: Chat) => MenuRow[] }[]
  /** cards the app puts in a chat from a task's status, not an agent: each sits where it came up (`at`), among the
   *  messages of that time; one without a time goes after the last message. past: history (a task's Done line), which
   *  waits for its stretch of chat to load; any other card always shows once the chat's messages are in. after: a card
   *  still waiting on you goes below the newest later message this matches (hold.ts cardsAfter) */
  chatCards: { order: number; cards: (snap: Snapshot, thread: Thread) => { key: string; at?: number; past?: boolean; after?: (m: Message) => boolean; node: ReactNode }[] }[]
  /** after a chat's messages (cards the app puts there from a task's status, the live picture, the working line) */
  chatTail: { order: number; View: FC<{ chat: Chat | undefined; thread: Thread }> }[]
  /** takes a chat's place (the agent's own terminal) */
  chatBody: { when: (ui: UI, thread: Thread) => boolean; View: FC<{ thread: Thread }> }[]
  /** above the message box, in the middle by default. whenDown: shown too while its space's machine can't be reached
   *  (no box then): what it shows stays true without the link (dmalis/shepherdr#592: the open questions) */
  aboveBox: { order: number; inPane?: boolean; whenDown?: boolean; View: FC<{ thread: Thread }> }[]
  /** under a chat's header, over its scroll, in the middle and in a task's pane alike, shown while its machine can't be
   *  reached too (the chat's pinned bar, docs/specs/ui-rebuild.md slice 2) */
  underHead: { order: number; View: FC<{ thread: Thread }> }[]
  /** settled items still on a chat's pinned bar until they are over (an answer on its way to its asker): how many in
   *  this thread, and the rows that draw them in the bar's list */
  pinned: { order: number; count: (snap: Snapshot, thread: Thread) => number; View: FC<{ thread: Thread }> }[]
  /** takes the message box's place in a thread `when` it matches (channel: "This project runs on Stable",
   *  dmalis/shepherdr#848) */
  boxInstead: { when: (snap: Snapshot | null, thread: Thread) => boolean | string | undefined; View: FC<{ thread: Thread }> }[]
  /** in the message box's bar, before its right end (none today: the voice plugin fills views.boxEnd) */
  boxButtons: { order: number; View: FC<{ thread: Thread; setText: SetText }> }[]
  /** under a column, below its message box (your own terminal) */
  drawer: { when: (ui: UI, thread: Thread) => boolean; View: FC<{ thread: Thread }> }[]
  /** rows of Settings › About, after its version rows (channel: "Channel", dmalis/shepherdr#848) */
  aboutRows: FC[]
  /** the list's brand row, before Search */
  sideHead: FC[]
  /** takes the whole middle column (an artifact expanded to the middle) */
  middle: { when: (ui: UI) => boolean; View: FC }[]
  /** whole-screen layers */
  overlays: FC[]
  /** thin lines at the very top (the link is gone) */
  topBars: FC[]
  /** quiet lines at the top of Tasks › Now, over its groups (stalls: an install held, dmalis/shepherdr#488) */
  tasksTop: { order: number; View: FC<{ snap: Snapshot; place: string }> }[]
  /** sections of the settings window */
  settings: SettingsSection[]
  /** keyboard: true when handled (before the commands' shortcuts) */
  keys: { order: number; handle: (e: KeyboardEvent) => boolean }[]
  /** what the palette and the shortcuts run (commands.ts) */
  commands: Command[]
  /** a wake word on this device: the voice plugin starts a call */
  voiceWake: (() => void) | null
  /** the line after the page updated itself (`said`, "Updated to …"), from the build it replaced (`from`, its build
   *  id): whatsnew says what the update brought (fork patch #70); none: the plain line */
  afterUpdate: ((said: string, from: string) => void) | null
  /** a button on a failed action's error notice (feedback: Report, fork #94); none: the notice alone */
  failAct: ((a: { type: string } & Record<string, unknown>) => ToastOpts['act'] | undefined) | null
}

export const registry: Registry = {
  views: {},
  header: [], taskHeader: [], panes: [], bar: [], spaceMenu: [], taskMenu: [], messageParts: [], messageEdge: [], messageQuick: [],
  messageMenu: [], chatCards: [], chatTail: [], chatBody: [], aboveBox: [], underHead: [], pinned: [], boxInstead: [], boxButtons: [], drawer: [], sideHead: [], aboutRows: [], overlays: [], topBars: [], settings: [],
  keys: [], commands: [], voiceWake: null, afterUpdate: null, middle: [], failAct: null, tasksTop: [],
}

export interface ClientPlugin {
  name: string
  setup(reg: Registry): void
}
export const definePlugin = (p: ClientPlugin) => p

let enabledNames: string[] = []
/** is this plugin on (Settings › Plugins)? */
export const has = (name: string) => enabledNames.includes(name)

export function installPlugins(plugins: ClientPlugin[], enabled: string[], user: string[] = []) {
  enabledNames = enabled
  for (const p of plugins) {
    if (user.includes(p.name)) setupGuarded(p.name, registry, (r) => p.setup(r))
    else p.setup(registry)
  }
  const byOrder = (a: { order: number }, b: { order: number }) => a.order - b.order
  for (const k of ['header', 'taskHeader', 'bar', 'spaceMenu', 'taskMenu', 'messageParts', 'messageEdge', 'messageQuick', 'messageMenu', 'chatTail', 'aboveBox', 'underHead', 'pinned', 'boxButtons', 'settings', 'keys'] as const)
    (registry[k] as { order: number }[]).sort(byOrder)
}

/* ---------- what is on screen ---------- */

export type Filter = ListFilter

/** what a machine's heading in the list shows (SHEP-342): its own filter, Active until changed */
export const shownOn = (ui: { shown?: Record<string, ListFilter> }, machine: string): ListFilter => ui.shown?.[machine] ?? 'Active'

/** an agent's browser or desktop on screen: whose (chat:<place>, task:<id>, machine:<key>), which, and who drives */
export interface ScreenAt {
  key: string
  src: 'b' | 'd'
  drive: boolean
}

export interface UI {
  /** up to 767 px: the phone layout (bottom bar, panes full screen) */
  phone: boolean
  /** up to 1023 px: opening a pane hides the list */
  narrow: boolean
  /** the space shown ('' until the first spaces are known) */
  at: string
  /** the right-hand pane: tasks, artifacts, screen, terminal (a phone's) */
  pane: string | null
  /** the open task */
  task: string | null
  /** the task maximized into the middle column (SHEP-435): it stays there, whatever the pane shows, until its own
   *  Minimize or another space; the pane's own task (`task`) is another matter */
  max: string | null
  /** the open artifact, at a version picked or its latest */
  art: string | null
  artV: number | null
  artBack: ArtifactBack | null
  /** the open artifact has the middle column */
  artWide: boolean
  tab: 'Now' | 'Scheduled'
  /** the phone's list of spaces is out */
  drawer: boolean
  /** the list is hidden (desktop) */
  sideOff: boolean
  /** SHEP-342: which spaces each machine's heading shows (by machine key; none: Active) */
  shown: Record<string, Filter>
  /** your own terminal is open under the chat (desktop), under an open task */
  term: boolean
  tterm: boolean
  /** a phone's terminal pane is a task's */
  termTask: boolean
  /** chats switched to their agent's own terminal */
  aterm: Record<string, boolean>
  scr: ScreenAt | null
  /** the Screen view fills the device: a step of its own, so the system's Back leaves it */
  scrFull: boolean
  /** repo: on Everywhere's Tasks page, the repo whose task settings it shows (Config.repos key, SHEP-335); none: Everywhere's */
  settings: { scope: string; sec: string | null; repo?: string | null } | null
  search: boolean
  /** Now's groups folded or opened by hand, by name */
  open: Record<string, boolean>
  /** groups of spaces folded shut */
  shut: Record<string, boolean>
  /** how many Done tasks show */
  doneShown: number
  /** the Tasks panel's filter (SHEP-331): nothing picked shows the open space's tasks (Everything: all); kept on this
   *  device, for the space it was picked in */
  tf: TaskFilter
  /** "Tasks follows the open space": the space the filter was picked in; in another one it starts over (leaveSpace) */
  tfAt: string
  /** a voice call is on */
  call: boolean
  callMuted: boolean
  /** what the call heard or says, one line */
  /** files in each message box, not sent yet; `lost`: its bytes didn't come back after a reload (draft.ts) */
  files: Record<string, { name: string; path?: string; id?: string; failed?: string; lost?: boolean }[]>
  /** the message each box replies to */
  reply: Record<string, ReplyQuote & { id: string }>
  /** the on-screen keyboard is up */
  keyboard: boolean
  /** since when the link to Shepherdr is gone: the first failure seen, kept until a link gives its own whole snapshot
   *  (fork #596); what shows until then is last known */
  offline: number | null
  /** a message or card to bring into view once its chat shows it (an alert's link) */
  jump: string | null
  /** A link opens its chat again even when that chat is already on screen. */
  chatLink: { place: string; task: string | null; focus: string | null } | null
  /** fork Needs you 4/6: the open action an alert's link names (its `action`), until the alerts plugin finds it: its
   *  live card, or what came of it once it closed */
  action?: string | null
  /** the artifacts grid's search box: null is closed */
  artq: string | null
  /** the warnings line was closed: the ids of the warnings it held ("a|b"), until one that isn't among them shows */
  banner: { what: string } | null
  /** the Changes pane (diff plugin): whose changes (task:<id>, space:<id>) and the file open in it */
  diff?: { src: string; file: string | null } | null
  /** a plugin's page in the middle (the feedback plugin's "feedback"), a step Back closes */
  page?: string | null
}

interface State {
  snap: Snapshot | null
  chats: Record<string, Chat>
  outbox: Outgoing[]
  update: UpdateStatus | null
  /** the web app the service serves (SHEP-337): its build and version; a page on another build updates itself */
  served: { build: string; version: string; stamp?: Stamp | null } | null
  /** what needs the person, as the service counts it while this page is off screen (it sends nothing else then) */
  needs: number | null
  /** fork #596: the chats kept from before the link went: each shows as last known until the link open now sent it
   *  whole, after its own whole snapshot */
  stale: Record<string, true>
  ui: UI
}

// the phone and narrow layouts' widths, moved by Zoom as a browser's zoom moves them (prefs.ts)
const MQ = widthUpTo(767)
const MQ2 = widthUpTo(1023)

function stored<T>(key: string, or: T): T {
  try {
    const v = localStorage.getItem(key)
    return v === null ? or : (JSON.parse(v) as T)
  } catch {
    return or
  }
}
function store(key: string, v: unknown) {
  try {
    localStorage.setItem(key, JSON.stringify(v))
  } catch {
    /* a private window: gone with it */
  }
}

/** kept on this device across visits */
const KEPT: (keyof UI)[] = ['sideOff', 'shown', 'shut', 'banner', 'term', 'tf', 'tfAt']
const params = new URLSearchParams(typeof location === 'undefined' ? '' : location.search)
export const launchHref = typeof location === 'undefined' ? '' : location.href

const paneOfUrl = (q: URLSearchParams) => (q.get('artifact') ? 'artifacts' : q.get('task') || (MQ?.matches && q.get('max')) ? 'tasks' : q.get('pane'))
/** the pane's task from a link: on a phone a maximized one is the pane's */
const taskOfUrl = (q: URLSearchParams) => q.get('task') ?? (MQ?.matches ? q.get('max') : null)

let state: State = {
  snap: null,
  chats: {},
  outbox: loadOutbox(),
  update: null,
  served: null,
  needs: null,
  stale: {},
  ui: {
    phone: !!MQ?.matches,
    narrow: !!MQ2?.matches,
    at: params.get('place') ?? stored('shepherdr.at', ''),
    pane: paneOfUrl(params),
    task: taskOfUrl(params),
    // a phone has no middle beside a pane: a maximized task opens as its pane
    max: MQ?.matches ? null : params.get('max'),
    art: params.get('artifact'),
    page: params.get('page'),
    artV: null,
    artBack: null,
    artWide: false,
    tab: 'Now',
    drawer: false,
    sideOff: false,
    shown: {},
    term: false,
    tterm: false,
    termTask: false,
    aterm: {},
    scr: null,
    scrFull: false,
    settings: null,
    search: false,
    open: {},
    shut: {},
    doneShown: 20,
    tf: NO_FILTER,
    tfAt: '',
    call: false,
    callMuted: false,
    // a draft is never lost (draft.ts, fork #149): each box's files and the message it replies to come back after a reload
    files: draftParts('files'),
    reply: draftParts('reply') as UI['reply'],
    keyboard: false,
    offline: null,
    jump: params.get('focus'),
    chatLink: params.has('focus') ? { place: params.get('place') ?? '', task: params.get('task') ?? params.get('max'), focus: params.get('focus') } : null,
    action: params.get('action'),
    artq: null,
    banner: null,
    ...stored<Partial<UI>>('shepherdr.ui', {}),
  },
}
// a filter kept from an older build, or left half-written: whatever is off counts as nothing picked; one picked in
// another space than the one this visit opens at starts over
state.ui.tf = clean(state.ui.tf)
state.ui = { ...state.ui, ...filterFor(state.ui, {}) }

const listeners = new Set<() => void>()
const emit = () => listeners.forEach((l) => l())
export const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => void listeners.delete(l)
}

export const getState = () => state

/** what makes a step in the browser's history: Back closes a task, a pane, the settings */
const ART_ROUTE = ['at', 'pane', 'task', 'art', 'max'] as const
const STEPS: (keyof UI)[] = ['at', 'pane', 'task', 'art', 'max', 'artWide', 'scrFull', 'settings', 'drawer', 'search', 'page']

/** "Tasks follows the open space": a filter set now is the space's you'll be in; going to another space without
 *  setting one leaves the old one's picks behind (task-filter.ts, leaveSpace) */
function filterFor(ui: UI, p: Partial<UI>): Partial<UI> {
  const at = p.at ?? ui.at
  if ('tf' in p) return at === ui.tfAt ? {} : { tfAt: at }
  return at === ui.tfAt ? {} : { tf: leaveSpace(ui.tf), tfAt: at }
}

export function setUI(patch: Partial<UI> | ((ui: UI) => Partial<UI>)) {
  const ui = state.ui
  const change = typeof patch === 'function' ? patch(ui) : patch
  const leftArtifact = ui.artBack && !('artBack' in change) && ART_ROUTE.some((k) => k in change && change[k] !== ui[k])
  const p0 = leftArtifact ? { ...change, artBack: null } : change
  const p = { ...p0, ...filterFor(ui, p0) }
  const keys = Object.keys(p) as (keyof UI)[]
  if (keys.every((k) => Object.is(p[k], state.ui[k]))) return
  state = { ...state, ui: { ...state.ui, ...p } }
  if (keys.some((k) => KEPT.includes(k))) store('shepherdr.ui', Object.fromEntries(KEPT.map((k) => [k, state.ui[k]])))
  if (p.at) store('shepherdr.at', p.at)
  if (p.files) keepEach('files', ui.files, state.ui.files)
  if (p.reply) keepEach('reply', ui.reply, state.ui.reply)
  if (keys.some((k) => STEPS.includes(k))) writeUrl(false)
  watchVisible()
  emit()
}

/** Pick only what a part shows: it redraws when that changes. */
export function useStore<T>(pick: (s: State) => T): T {
  const get = () => pick(state)
  // the same on a server render (tests draw parts with react-dom/server)
  return useSyncExternalStore(subscribe, get, get)
}
export function useUI(): UI
export function useUI<T>(pick: (ui: UI) => T): T
export function useUI<T>(pick?: (ui: UI) => T) {
  return useStore((s) => (pick ? pick(s.ui) : s.ui))
}
export const useSnap = () => useStore((s) => s.snap)
export const useChat = (key: string | null | undefined) => useStore((s) => (key ? s.chats[key] : undefined))

/** fork #596: what the page shows is last known, not live: the link is gone, or the one open now hasn't given its own
 *  whole snapshot yet. Kept in the page's memory only. */
export const lastKnown = (s: State) => s.ui.offline !== null
/** a chat shows as last known until the link open now gave both its whole snapshot and that chat, whole */
export const chatLastKnown = (s: State, key: string | null | undefined) => lastKnown(s) || (!!key && !!s.stale[key])
export const useLastKnown = () => useStore(lastKnown)
export const useChatLastKnown = (key: string | null | undefined) => useStore((s) => chatLastKnown(s, key))

/* ---------- drafts: a letter typed redraws only its own box ---------- */

// kept with the rest of its box's draft (draft.ts, fork #149): in storage once typing pauses, not on every letter
let drafts: Record<string, string> = draftParts('text')
const draftListeners = new Set<() => void>()
export const getDraft = (key: string): string => drafts[key] ?? ''
/** What an edit of a box's words replaced, when the box knows it (fork #186: a folded paste keeps its place in the
 *  words, fold.ts): the part `from`..`to` of the words before it, or an undo or redo */
export type DraftEdit = { from: number; to: number } | { undo: true }
/** a box's words set to `value`, with what the edit replaced when known */
export type SetText = (value: string, edit?: DraftEdit) => void
/** told of each edit of a box's words before it shows */
export const draftEdits = new Set<(key: string, before: string, after: string, edit?: DraftEdit) => void>()
export function setDraft(key: string, text: string, edit?: DraftEdit) {
  const before = drafts[key] ?? ''
  if (before === text) return
  draftEdits.forEach((f) => f(key, before, text, edit))
  drafts = { ...drafts, [key]: text }
  if (!text) delete drafts[key]
  keepDraft(key, 'text', text || undefined)
  draftListeners.forEach((l) => l())
}
export function useDraft(key: string): [string, SetText] {
  const v = useSyncExternalStore(
    (l) => {
      draftListeners.add(l)
      return () => void draftListeners.delete(l)
    },
    () => drafts[key] ?? '',
  )
  return [v, (t, edit) => setDraft(key, t, edit)]
}

/* ---------- the outbox: what you sent shows at once ---------- */

/** false when storage couldn't keep the outbox (a full storage): what was sent then shows, but a reload loses it */
export function setOutbox(fn: (out: Outgoing[]) => Outgoing[]): boolean {
  let out = fn(state.outbox)
  for (const key of new Set(out.map((o) => o.chat))) if (state.chats[key]) out = settle(out, state.chats[key])
  const kept = putOutbox(out)
  emit()
  return kept
}
function putOutbox(out: Outgoing[]): boolean {
  if (out === state.outbox) return true
  // a send that just failed is said to a screen reader once (its bubble shows Not delivered, with Send again and Remove)
  const failed = newlyFailed(state.outbox, out)
  for (const o of failed) say(failedSendWords(o.error))
  // and felt, once, when it was sent from this page, with Settings › General › Haptics and sounds (fork #196)
  if (failed.length) failedFelt(failed.map((o) => o.cid))
  // dmalis/shepherdr#598: and one that became not yet confirmed, once
  for (const o of newlyUnsure(state.outbox, out)) say(unsureSendWords(o.error))
  state = { ...state, outbox: out }
  const kept = saveOutbox(out)
  // a box waiting on a send the outbox couldn't keep lets go of it once it is safe (draft.ts)
  settleDrafts(out, kept)
  return kept
}
// a voice call's audio is the call's: no sound of the app's over it (fork #196)
whenCalling(() => !!state.ui.call)
if (typeof window !== 'undefined')
  setInterval(() => {
    const out = expire(state.outbox, Date.now(), (chat) => !!state.chats[chat]?.working)
    if (out === state.outbox) return
    putOutbox(out)
    emit()
  }, 2000)

/* ---------- the address bar and Back ---------- */

type Step = Pick<UI, 'at' | 'pane' | 'task' | 'art' | 'max' | 'artWide' | 'scrFull' | 'settings' | 'drawer' | 'search' | 'page'>
const stepOf = (ui: UI): Step => ({ at: ui.at, pane: ui.pane, task: ui.task, art: ui.art, max: ui.max, artWide: ui.artWide, scrFull: ui.scrFull, settings: ui.settings, drawer: ui.drawer, search: ui.search, page: ui.page ?? null })

function urlOf(s: Step) {
  const q = new URLSearchParams()
  if (s.at) q.set('place', s.at)
  if (s.max) q.set('max', s.max)
  if (s.task) q.set('task', s.task)
  else if (s.art) q.set('artifact', s.art)
  else if (s.pane) q.set('pane', s.pane)
  if (s.page) q.set('page', s.page)
  const t = q.toString()
  return location.pathname + (t ? `?${t}` : '')
}

let written = ''
/** the next change is a step of its own, which Back undoes (a link followed in the app) */
let stepNext = false
function writeUrl(replace: boolean) {
  if (typeof history === 'undefined') return
  const step = stepOf(state.ui)
  const key = JSON.stringify(step)
  if (key === written) return
  // going deeper is a step Back undoes; anything else takes the place of the one on screen
  const deeper = !replace && written !== '' && (stepNext || depth(step) > depth(JSON.parse(written) as Step))
  written = key
  if (deeper) history.pushState({ shep: 2, step }, '', urlOf(step))
  else history.replaceState({ shep: 2, step }, '', urlOf(step))
}
const depth = (s: Step) => (s.drawer || s.search ? 1 : 0) + (s.settings ? 1 + (s.settings.sec ? 1 : 0) : 0) + (s.pane ? 1 : 0) + (s.task || s.art ? 1 : 0) + (s.max ? 1 : 0) + (s.artWide ? 1 : 0) + (s.scrFull && s.pane === 'screen' ? 1 : 0) + (s.page ? 1 : 0)

if (typeof window !== 'undefined') {
  // The chat and terminal position themselves when a history entry comes back.
  history.scrollRestoration = 'manual'
  addEventListener('popstate', (e) => {
    const st = (e as PopStateEvent).state as { shep?: number; step?: Step } | null
    const q = new URLSearchParams(location.search)
    const step: Partial<Step> = st?.shep === 2 && st.step ? st.step : { at: q.get('place') ?? state.ui.at, task: taskOfUrl(q), art: q.get('artifact'), pane: paneOfUrl(q), max: MQ?.matches ? null : q.get('max'), artWide: false, scrFull: false, settings: null, drawer: false, search: false, page: q.get('page') }
    state ={ ...state, ui: { ...state.ui, ...step, artBack: null, jump: q.get('focus'), chatLink: null, action: null } }
    written = JSON.stringify(stepOf(state.ui))
    stayOnShown()
    watchVisible()
    emit()
  })
  // folding to a phone: a maximized task becomes the open pane's task, as a phone shows one
  const sized = () =>
    setUI((ui) => ({ phone: !!MQ?.matches, narrow: !!MQ2?.matches, ...(MQ?.matches ? (ui.max ? { max: null, task: ui.max, pane: 'tasks', art: null } : {}) : { drawer: false }) }))
  MQ?.addEventListener('change', sized)
  MQ2?.addEventListener('change', sized)
}

/** go where a link points (an alert's, or a link in the app to the app): its space, task, artifact or card.
    `step`: a step of its own, so Back returns to what was on screen (SHEP-339). */
export function openLink(href: string, step = false) {
  const q = new URL(href, location.href).searchParams
  const place = q.get('place')
  const task = q.get('task')
  const art = q.get('artifact')
  const pane = q.get('pane')
  const max = q.get('max')
  const focus = q.get('focus')
  const chatLink = !art && (task || max || !pane) ? { place: place ?? state.ui.at, task: task ?? max, focus } : null
  const targetTask = state.snap && chatLink?.task ? taskOf(state.snap, chatLink.task) : undefined
  const targetPlace = state.snap && chatLink && !chatLink.task ? placeOf(state.snap, chatLink.place) : undefined
  const chat = targetTask ? taskChat(targetTask) : targetPlace?.chat
  const clearMax = (task && task === state.ui.max) || (place && (place !== state.ui.at || (chatLink && !chatLink.task)))
  stepNext = step
  try {
    setUI({
      settings: null,
      drawer: false,
      search: false,
      ...(place ? { at: place } : {}),
      task: task ?? (state.ui.phone ? max : null),
      art,
      ...(art ? { artV: null, artBack: step && (!place || place === state.ui.at) ? artifactBackFrom(state.ui, art) : null } : {}),
      pane: art ? 'artifacts' : task || (max && state.ui.phone) ? 'tasks' : pane && pane !== 'screen' ? pane : state.ui.phone ? null : state.ui.pane,
      // A space link gives the middle back to the space. A task link must show the task only once.
      max: max && !state.ui.phone ? max : clearMax ? null : state.ui.max,
      artWide: false,
      scrFull: false,
      page: q.get('page'),
      jump: focus,
      chatLink,
      action: q.get('action'),
      ...(chat && state.ui.aterm[chat] ? { aterm: { ...state.ui.aterm, [chat]: false } } : {}),
    })
  } finally {
    stepNext = false
  }
}

// a tap on a link to this same app opens it here, never reloading the page; another site's goes to a new tab
if (typeof document !== 'undefined')
  document.addEventListener('click', (e) =>
    catchLink(e, location.href, (u) => openLink(u.href, true), (href) => void window.open(href, '_blank', 'noopener,noreferrer')),
  )

/* ---------- the link to the server ---------- */

let ws: WebSocket | null = null
let watched = ''

export async function act<T = { ok?: boolean; error?: string; [k: string]: unknown }>(a: Action | ({ type: string } & Record<string, unknown>), signal?: AbortSignal): Promise<T> {
  const r = await fetch('api/action', { method: 'POST', headers: { 'content-type': 'application/json', 'x-shepherdr': '1' }, body: JSON.stringify(a), signal })
  // with its status: a proxy's 502 is the network (uploads.ts transient), the server's own no is not
  if (!r.ok) throw new HttpError(r.status, (await r.text()) || `${r.status}`)
  return r.json().catch(() => ({})) as Promise<T>
}

/** an action asked of the server: null when it said yes, else its words why not (never thrown) */
export async function attempt(a: { type: string } & Record<string, unknown>, got?: (r: Record<string, unknown>) => void): Promise<string | null> {
  try {
    const r = await act(a)
    if (r.ok !== false) got?.(r)
    return r.ok === false ? r.error || 'That did not work.' : null
  } catch (e) {
    return e instanceof Error && e.message ? e.message : 'That did not work.'
  }
}

/** an action whose failure is said in a small notice instead of thrown. `doing`: what it does, said in the notice with
 *  a spinner while it takes longer than a moment (a menu's row is gone once tapped: the notice is its answer) */
// `done` may read the server's answer for its words (dmalis/shepherdr#563: a schedule's Resume says what it did)
export async function tryAct(a: { type: string } & Record<string, unknown>, done?: string | ((r: Record<string, unknown>) => (ToastOpts & { text: string }) | null), doing?: string): Promise<boolean> {
  let spin = 0
  let said: (ToastOpts & { text: string }) | null = done && typeof done === 'string' ? { text: done, tone: 'ok' } : null
  const busy = doing ? setTimeout(() => (spin = notice(doing, { busy: true })), SHOW_AFTER) : null
  const error = await attempt(a, (r) => typeof done === 'function' && (said = done(r)))
  if (busy) clearTimeout(busy)
  if (spin) dismiss(spin)
  if (error !== null) notice(error, { tone: 'error', act: registry.failAct?.(a) })
  else if (said) notice(said.text, said)
  return error === null
}

/* a small notice at the top (the design system's toast): toasts.ts holds how long each stays and when it waits */
/** shows a toast and returns its id; a number is the old form's least time in ms, `busy` a spinner beside its words */
export function notice(text: string, o: ToastOpts | number = {}, busy = false): number {
  return toast(text, typeof o === 'number' ? { ms: o, busy } : o)
}
export { dismiss as dismissNotice }

let tries = 0
let retrying: ReturnType<typeof setTimeout> | null = null
let opening: ReturnType<typeof setTimeout> | null = null
let pinging: ReturnType<typeof setTimeout> | null = null
/** fork #596: an open link that gave no whole snapshot yet is given up then (BASE_WITHIN) */
let basing: ReturnType<typeof setTimeout> | null = null
/** fork #596: the link open now gave its own whole snapshot (patches build on that one, not on what was shown) */
let based = false
/** fork #596: whole chats this link sent before its snapshot: shown with it, never alone over the ones from before */
const early = new Map<string, Chat>()
/** fork #596: an unstarted Assistant's chat shown with the conversation it had kept (a later empty one keeps it too) */
const kept = new WeakSet<Chat>()
let downSince: number | null = null
let pruned = false
let tried = 0
/** fork #163: the link opens while the plugins load; a call asked for before Voice was installed waits for it */
let wokeEarly = false
/** a call asked for before the plugins were in (boot.ts takes it once they are) */
export function takeEarlyWake() {
  const was = wokeEarly
  wokeEarly = false
  return was
}
/** layer 12 (docs/specs/layers/12-the-page.md), behind its switch: the revision of the snapshot this page has, as the
 *  service named it. A link opened again names it (?rev=) and gets only the steps since, which make what shows live
 *  again as a whole snapshot does: they build exactly the service's snapshot of now. null: the service sends none. */
let rev: string | null = null
/** each chat as the service last sent it (its patches build on that, not on what the screen made of it) */
const sentChats = new Map<string, Chat>()
/** when the link last heard from the server */
let heard = 0
/** a screen reader was told the link is gone (live.ts): it is told once it is back */
let saidLost = false
/** when the link last opened again after it was down, and who asks again then for what failed meanwhile */
let backAt = 0
const backs = new Set<() => void>()
/** the link to Shepherdr is open again after it was down (a real open, not only the screen coming back): `f` runs */
export function onLinkBack(f: () => void): () => void {
  backs.add(f)
  return () => void backs.delete(f)
}
/** when the link last came back (0: never). A request sent before this that failed was sent into the outage. */
export const linkBackAt = () => backAt

/** Try again from a pane that couldn't load for the outage: a new try now, its waits between tries started over. The
 *  line at the top stays until the link gives its snapshot again. */
export function retryNow() {
  if (ws?.readyState === WebSocket.OPEN) return
  forget()
  tries = 0
  connect()
}

export function connect() {
  if (retrying) clearTimeout(retrying)
  retrying = null
  // one link at a time: a link opening or open stays (a wake during start-up, then start's own connect)
  if (ws && (ws.readyState === WebSocket.CONNECTING || ws.readyState === WebSocket.OPEN)) return
  const url = new URL('api/ws', location.href)
  url.protocol = url.protocol.replace('http', 'ws')
  if (rev && state.snap) url.searchParams.set('rev', rev)
  const sock = new WebSocket(url)
  ws = sock
  tried = Date.now()
  opening = setTimeout(() => drop(sock), OPEN_WITHIN)
  // fork #596: a link given up and replaced may still call back: only the current one moves the state and its timers
  sock.onopen = () => {
    if (sock !== ws) return
    clearTimeout(opening!)
    heard = Date.now()
    const back = downSince !== null
    downSince = null
    watched = ''
    sentChats.clear()
    // fork #596: open is not live. What shows stays last known, and the waits between tries go on, until this link
    // gives its own whole snapshot (then it watches its chats); one that never does is given up
    based = false
    early.clear()
    if (basing) clearTimeout(basing)
    basing = setTimeout(() => drop(sock), BASE_WITHIN)
    // the link is back: what waits to send goes now
    wakeAll()
    if (back) {
      backAt = Date.now()
      for (const f of backs) f()
    }
  }
  sock.onmessage = (ev) => {
    if (sock !== ws) return
    heard = Date.now()
    if (pinging) clearTimeout(pinging)
    pinging = null
    if (typeof ev.data !== 'string') return
    let msg = JSON.parse(ev.data) as ServerEvent
    if (msg.type === 'pong') return
    // what changed since the snapshot or chat this page has (#1468); one it can't build on: all of it again
    if (msg.type === 'needs') {
      state = { ...state, needs: msg.n }
      return emit()
    }
    // fork #596: only a whole snapshot from this link makes what shows live again
    let whole = msg.type === 'snapshot'
    if (msg.type === 'snapshot') rev = msg.rev ?? null
    if (msg.type === 'patch') {
      // fork #596: a patch builds on this link's own snapshot, never on one kept from a link before
      if (!based || !state.snap) return sock.send(JSON.stringify({ type: 'resync' }))
      msg = { type: 'snapshot', snapshot: apply(state.snap, msg.patch) }
      rev = null
    } else if (msg.type === 'patches') {
      // layer 12: steps from the revision this page has. On a link opened again they resume it: built on that
      // revision they are the service's snapshot of now, so what shows is live again as with a whole one. One that
      // can't build (a lost step, a stale base, a patch that won't apply) keeps what shows and asks for it whole.
      const next = follow({ rev, snap: state.snap }, msg)
      if (!next) return sock.send(JSON.stringify({ type: 'resync' }))
      rev = next.rev
      whole = true
      msg = { type: 'snapshot', snapshot: next.snap }
    } else if (msg.type === 'chatp') {
      const chat = chatApply(sentChats.get(msg.key), msg)
      if (!chat) return sock.send(JSON.stringify({ type: 'resync' }))
      msg = { type: 'chat', chat }
    }
    if (msg.type === 'show') return setUI({ art: msg.artifact, artV: null, artBack: null, pane: 'artifacts', task: null })
    if (msg.type === 'voice') {
      if (registry.voiceWake) return registry.voiceWake()
      // fork #163: the plugins are still coming in (boot.ts)
      if (!(window as { shepherdrOff?: string[] }).shepherdrOff) wokeEarly = true
      return
    }
    if (msg.type === 'go') return openLink(msg.url)
    // fork Needs you 4/6: an alert sent while this screen is on screen (the alerts plugin says it)
    if (msg.type === 'alert') return void dispatchEvent(new CustomEvent('shepherdr:alert', { detail: msg.alert }))
    if (msg.type === 'snapshot') {
      // a plugin switched on or off in Settings › Plugins: the page starts again with it in or out (main.tsx)
      const booted = (window as { shepherdrOff?: string[] }).shepherdrOff
      if (booted && msg.snapshot.off && [...msg.snapshot.off].sort().join() !== [...booted].sort().join()) return location.reload()
      state = { ...state, snap: msg.snapshot }
      // fork #596: this link's first whole snapshot: the outage ends with the new data, in one redraw, and the chats it
      // sent before it come in with it
      if (whole && !based) {
        based = true
        tries = 0
        if (basing) clearTimeout(basing)
        basing = null
        let chats = state.chats
        const stale = { ...state.stale }
        for (const [key, chat] of early) (chats = { ...chats, [key]: shown(chats[key], chat) }), delete stale[key]
        state = { ...state, chats, stale, ui: { ...state.ui, offline: null } }
        for (const chat of early.values()) if (!chat.fresh) putOutbox(settle(state.outbox, chat))
        early.clear()
        if (saidLost) (saidLost = false, say(LINK_BACK))
      }
      stayOnShown()
      if (!pruned && msg.snapshot.machines.every((m) => !m.connecting && m.status !== 'off')) {
        const keys = new Set([...msg.snapshot.places.map((p) => p.chat), ...msg.snapshot.tasks.flatMap((t) => (t.agent ? [t.agent.chat] : []))])
        putOutbox(prune(state.outbox, Date.now(), (c) => keys.has(c)))
        pruned = true
      }
      watchVisible()
    } else if (msg.type === 'chat') {
      sentChats.set(msg.chat.key, msg.chat)
      // fork #596: before this link's snapshot a chat waits for it, so it never takes a kept one's place alone
      if (!based) return void early.set(msg.chat.key, msg.chat)
      const key = msg.chat.key
      state = { ...state, chats: { ...state.chats, [key]: shown(state.chats[key], msg.chat) }, stale: state.stale[key] ? (({ [key]: _, ...rest }) => rest)(state.stale) : state.stale }
      if (!msg.chat.fresh) putOutbox(settle(state.outbox, msg.chat))
    } else if (msg.type === 'update') state = { ...state, update: msg.update }
    else if (msg.type === 'build') {
      state = { ...state, served: { build: msg.id, version: msg.version ?? '', stamp: msg.stamp ?? null } }
      if (BUILD && msg.id && msg.id !== BUILD) reloadSoon()
    } else return
    emit()
  }
  sock.onclose = () => drop(sock)
}

/** what a chat shows as `chat` comes. fork #596: an Assistant not started (a chat with no agent yet) keeps the
 *  conversation shown before, with what goes on now (nothing works there), and a later empty one keeps it too. */
function shown(was: Chat | undefined, chat: Chat): Chat {
  if (!chat.fresh || !was?.messages.length || (was.fresh && !kept.has(was))) return chat
  const next = { ...chat, messages: was.messages, top: was.top, earlier: was.earlier }
  kept.add(next)
  // its open asks belong to a conversation no agent goes on with: history, never answered from here (past.ts)
  for (const m of was.messages) {
    if (m.question && m.question.sent === undefined && !m.question.closed) markPast(m.question)
    if (m.secret && !m.secret.saved) markPast(m.secret)
  }
  return next
}

function drop(sock: WebSocket) {
  if (sock !== ws) return
  forget()
  downSince ??= Date.now()
  lost()
  retrying = setTimeout(connect, retryIn(tries++))
}

/** fork #596: the link is seen gone (it closed, didn't open in time, or missed its heartbeat or its snapshot): what
 *  shows is last known at once, and the line says since this first failure, through every try and wake, until a link
 *  gives its whole snapshot. A screen reader hears it once. */
function lost() {
  based = false
  early.clear()
  // every chat shown now is from before: each waits for this link's again (one given since the last loss too)
  const stale = { ...state.stale }
  for (const key of Object.keys(state.chats)) stale[key] = true
  const more = Object.keys(stale).length !== Object.keys(state.stale).length
  if (more) state = { ...state, stale }
  if (state.ui.offline !== null) return void (more && emit())
  if (!saidLost) (saidLost = true, say(state.update?.state === 'restarting' ? LINK_UPDATING : LINK_LOST))
  setUI({ offline: Date.now() })
}

function forget() {
  if (!ws) return
  ws.onopen = ws.onmessage = ws.onclose = null
  ws.close()
  ws = null
  clearTimeout(opening!)
  if (pinging) clearTimeout(pinging)
  pinging = null
  if (basing) clearTimeout(basing)
  basing = null
}

/** back on screen (or on the network): an open link must answer a ping, any other is tried again at once. What shows
 *  stays last known until a snapshot (fork #596). */
function wake() {
  if (document.visibilityState !== 'visible') return
  if (ws?.readyState === WebSocket.OPEN) {
    if (pinging) return
    const sock = ws
    pinging = setTimeout(() => {
      if (sock !== ws) return
      tries = 0
      drop(sock)
    }, PONG_WITHIN)
    return sock.send(JSON.stringify({ type: 'ping' }))
  }
  if (ws && Date.now() - tried < 1000) return
  forget()
  tries = 0
  connect()
}

if (typeof document !== 'undefined') {
  // on screen, a quiet link is checked now and then: one dead without closing is replaced, and its chats come again
  setInterval(() => {
    if (ws?.readyState !== WebSocket.OPEN || !heartbeatDue(Date.now(), heard, document.visibilityState === 'visible', !!pinging)) return
    const sock = ws
    pinging = setTimeout(() => {
      if (sock !== ws) return
      tries = 0
      drop(sock)
    }, PONG_LATE)
    sock.send(JSON.stringify({ type: 'ping' }))
  }, 5000)
  document.addEventListener('visibilitychange', wake)
  addEventListener('pageshow', (e) => (e as PageTransitionEvent).persisted && wake())
  addEventListener('online', wake)
  document.addEventListener('visibilitychange', () => watchVisible())
}

let pushEndpoint: string | null = null
/** This device's push subscription (alerts sets it): while the app is on screen, the server sends it no alerts. */
export function setPushEndpoint(endpoint: string | null) {
  pushEndpoint = endpoint
  watchVisible()
}

/** more chats a part wants kept fresh while it shows (a search result's preview) */
const extra = new Set<string>()
export function watchAlso(key: string) {
  extra.add(key)
  watchVisible()
  return () => {
    extra.delete(key)
    watchVisible()
  }
}

/** The space and every open task, including one opened directly into the middle column. */
export function visibleChats(ui: UI, snap: Snapshot): string[] {
  const keys = new Set<string>(extra)
  const p = placeOf(snap, ui.at)
  if (p) keys.add(p.chat)
  for (const id of [ui.task, ui.max]) {
    const task = taskOf(snap, id)
    if (task) keys.add(taskChat(task))
  }
  return [...keys]
}

function watchVisible() {
  // fork #596: not before this link's own snapshot: a page off screen that said so from what it kept would get only
  // counts from a service just restarted, never the snapshot that makes it live again
  if (!ws || ws.readyState !== WebSocket.OPEN || !state.snap || !based) return
  const keys = visibleChats(state.ui, state.snap)
  const visible = document.visibilityState === 'visible'
  const next = JSON.stringify({ keys, visible, pushEndpoint })
  if (next === watched) return
  watched = next
  ws.send(JSON.stringify({ type: 'watch', chats: keys, term: null, visible, push: pushEndpoint }))
}

/** The screen stays on a space the list has, else goes to Everything. */
function stayOnShown() {
  const { snap, ui } = state
  if (!snap) return
  const here = placeOf(snap, ui.at)
  const at = here?.id ?? everything(snap)?.id ?? ''
  const gone = (id: string | null) => !!id && !taskOf(snap, id) && !snap.machines.some((m) => m.connecting)
  const task = gone(ui.task) ? null : ui.task
  const max = gone(ui.max) ? null : ui.max
  if (at === ui.at && task === ui.task && max === ui.max) return
  const moved = { ...ui, at, task, max, artBack: at === ui.at ? ui.artBack : null }
  state = { ...state, ui: { ...moved, ...filterFor(ui, { at }) } }
  writeUrl(true)
}

/* ---------- a new build: the page reloads once nothing would be lost (SHEP-337, update.ts) ---------- */

export const BUILD = typeof document === 'undefined' ? '' : buildId(document.head.innerHTML)
let reloading: ReturnType<typeof setInterval> | null = null
let holds = 0
let touched = Date.now()
if (typeof window !== 'undefined') {
  for (const ev of ['input', 'keydown', 'pointerdown', 'wheel', 'touchstart']) addEventListener(ev, () => (touched = Date.now()), { capture: true, passive: true })
  // the line after an update, once; a reload that brought the same page back is kept, so it isn't tried again soon
  const mark = readMark()
  const after = afterLoad(mark, BUILD, OWN_VERSION, Date.now())
  writeMark(after.keep)
  // said once the page is on screen: an update while it was hidden is told when you come back
  const say = () => {
    const said = after.said
    if (!said || document.visibilityState !== 'visible') return
    document.removeEventListener('visibilitychange', say)
    after.said = null
    // a plugin says what the update brought, from the build it replaced (fork patch #70); else the plain line
    setTimeout(() => (registry.afterUpdate ? registry.afterUpdate(said, mark?.from ?? '') : notice(said, { ms: 5000 })), 600)
  }
  if (after.said) {
    document.addEventListener('visibilitychange', say)
    say()
  }
}

/** Hold off reloading while something can't be picked up again (an upload on its way, dictation). Returns the release. */
export function holdReload() {
  holds++
  let done = false
  return () => {
    if (!done) holds--
    done = true
  }
}

/** the service serves a newer web app than this page runs */
export const newerServed = (s: State) => !!(BUILD && s.served?.build && s.served.build !== BUILD)

/** what reloading now would lose */
function nowFacts(): Now {
  const words = [...document.querySelectorAll('textarea')].some((t) => t.value.trim() !== '')
  return {
    holds,
    call: state.ui.call,
    modal: !!document.querySelector('[aria-modal="true"]') || !!state.ui.settings,
    composer: words,
    hidden: document.visibilityState === 'hidden',
    idleMs: Date.now() - touched,
  }
}

/** Reload onto the new web app now (the chip's Update, Settings › About): what was typed and where you were stay. */
export function updateNow() {
  writeMark({ from: BUILD, to: state.served?.build ?? '', at: Date.now() })
  location.reload()
}

function reloadSoon() {
  if (reloading) return
  const tryNow = () => {
    if (!newerServed(state)) return
    if (!mayRetry(readMark(), BUILD, Date.now()) || !safeNow(nowFacts())) return
    updateNow()
  }
  reloading = setInterval(tryNow, 2000)
  if (typeof document !== 'undefined') document.addEventListener('visibilitychange', tryNow)
  tryNow()
}

/* ---------- going places ---------- */

/** show a space's chat */
export function go(place: string) {
  setUI((ui) => ({
    at: place,
    drawer: false,
    // any space's chat in the middle: a maximized task gives it back
    max: null,
    artWide: false,
    // another space gives the middle back to the chat
    page: null,
    search: false,
    jump: null,
    chatLink: null,
    // another space: the open task goes with the one it was opened in
    ...(ui.phone ? { pane: null, task: null, art: null } : { task: null }),
    ...(ui.pane === 'screen' && ui.scr ? (ui.scr.key.startsWith('chat:') ? { scr: { key: `chat:${place}`, src: 'b' as const, drive: false } } : { pane: null }) : {}),
  }))
}

/** open a task in the pane (one not started yet opens its Start dialog instead: the tasks plugin decides); a task
 *  maximized in the middle stays there */
export function openTask(id: string) {
  const shut = { artWide: false, drawer: false, search: false, settings: null, jump: null, chatLink: null }
  // the one already in the middle stays there, not shown twice
  if (getState().ui.max === id) return setUI(shut)
  setUI({ ...shut, task: id, pane: 'tasks', art: null })
}

/** a task's chat takes the middle and stays (SHEP-435): the pane it was in closes, free for anything else */
export function maximize(id: string) {
  setUI((ui) => ({ max: id, artWide: false, ...(ui.task === id ? { task: null, pane: null } : {}) }))
}

/** the maximized task goes back to the pane, the space's chat back to the middle */
export function minimize() {
  setUI((ui) => (ui.max ? { max: null, task: ui.max, pane: 'tasks', art: null, artWide: false } : {}))
}

type ArtifactBack = Pick<UI, 'pane' | 'task' | 'art' | 'artV' | 'artWide' | 'drawer' | 'search' | 'artBack'>

function artifactBackFrom(ui: UI, id: string): ArtifactBack | null {
  const { pane, task, art, artV, artWide, drawer, search, artBack } = ui
  return art === id ? artBack : { pane, task, art, artV, artWide, drawer, search, artBack }
}

export function openArtifact(id: string, v: number | null = null) {
  setUI((ui) => ({ art: id, artV: v, artBack: artifactBackFrom(ui, id), pane: 'artifacts', task: null, artWide: false, drawer: false, search: false, settings: null }))
}

export function backFromArtifact() {
  setUI((ui) => {
    const back = ui.artBack
    if (!back) return { art: null, artV: null }
    if (back.task && state.snap && !taskOf(state.snap, back.task)) return { ...back, task: null }
    return back
  })
}

/** open or close a pane from its button: pressed again on a desktop, it closes */
export function togglePane(pane: string | null) {
  setUI((ui) => {
    if (!pane) return { pane: null, task: null, art: null, artWide: false }
    const shut = ui.pane === pane && !ui.phone
    return { pane: shut ? null : pane, task: null, art: null, artWide: false }
  })
}

export function openSettings(scope = 'all', sec: string | null = null, repo: string | null = null) {
  setUI({ settings: { scope, sec, ...(repo ? { repo } : {}) }, drawer: false })
}

/** the list is hidden: by its button, or by an open pane on a narrow window */
export const sideHidden = (ui: UI) => ui.phone || ui.sideOff || (ui.narrow && !!ui.pane)

export type { Outgoing, ReactNode }
