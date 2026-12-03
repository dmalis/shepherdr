// The demo: `bun web/demo/serve.ts [port]` serves the built app (web/dist) with a fictional day instead of the service,
// on 127.0.0.1 only. For looking at every screen and comparing it with the design; nothing is wired to a real agent.
// `?case=empty` and `?case=down` in the page's address show "Nothing yet" and "Can't reach vm"; `?case=more` adds a
// third warning (the warnings line coming back after it was closed); `?case=long` gives spaces, tasks and pages long names;
// `?case=one` and `?case=five` show one machine only and five. `?case=dialog`: every send waits on its agent's own dialog.
// `?case=mainred` (dmalis/shepherdr#730): shop's main is red: SHOP-21 waits for it, SHOP-15 still in the merge queue;
// `?case=mainfix` (#934): SHOP-21 is its fix, its Accept under Needs you.
// `?case=gate` shows the filing gate's verdicts on Feedback rows (#235): being fixed, already open, fixed before, maybe.
// `?case=post` gives the Feedback page a draft (File it…) and each step of a post after the yes (#94, slice 4).
// `?case=handup` has Shepherdr's hand-up (with choices, one question over two tasks) and a wait past Late after, late (6b, #883).
// `?case=handupsent` (dmalis/shepherdr#731): the same, with a hand-up's answer that didn't go (its Retry) and one whose
// hand-up was taken back before it was confirmed. DEMO_HANDUP_RACE=1: another device picks Hide them a moment before
// any pick of the page, so the page's other pick says it lost and what won.
// `?case=triage` switches Triage on for shop: its schedule, Settings › Triage and two yes cards in #shop's chat (fork #235).
// `?case=drafts` holds 150 drafts for you in #shop: one card says how many and opens their list, 85 in one batch Yes (fork #235).
// `?case=cards` adds 4 more tasks waiting for a review and 4 stopped agents in #shop: each kind one card past 3 (fork #279).
// `?case=machines` gives the Feedback page other machines' problems: read now, out of reach, older, none (#94, slice 8).
// `?case=fail` makes every action answer with an error, so a failed action's Report can be tried (#94, slice 7), and
// every send fail as the service refuses one (a 400), so a send not yet confirmed shows (dmalis/shepherdr#313, #598).
// Each page's case is its own (a cookie named by the demo's port: two demos on one host never mix, #466).
// `POST /demo/change` changes a row while pages are open, as if elsewhere (#383; change() below, and shots.ts's
// `change` step): `curl -d '{"tasks":"SHOP-12","set":{"status":"done"}}' 127.0.0.1:7799/demo/change`.
// `?case=marks` (core rebuild layer 12): #shop's conversations as quiet lines with their marks, your answer pinned
// until its asker has it, and your own messages' checks (marks.ts).
// `?case=radar` is Radar's clickable prototype: its row, page and fixtures, and its one card in #shop and Needs you (radar.ts).
// `?case=asks` has #notes' Shepherdr asking in plain words, nothing running there, and the portal space idle with a task up next.
// `?case=stalls` is the quiet stall view (dmalis/shepherdr#488): an install held over Tasks, a task in #shop gone quiet, and
// one overdue wait of each kind under them (dmalis/shepherdr#597, data.ts STALL_WAITS).
// `?case=law` (dmalis/shepherdr#617): Shepherdr may add 2 rounds everywhere and none in shop; SHOP-21's review decision at
// that cap is yours, with Shepherdr's recommendation, and SHOP-25's agent asks to turn its Final check off.
// `?case=pins` has three questions waiting on you in #shop at once, and SHOP-21's typed ask late with Shepherdr (#883);
// `?case=pinstop` the same with #shop's Shepherdr stopped, so all four are yours, one of each kind (dmalis/shepherdr#592:
// the question tray over the box). `?case=held` (layer 11c): two commands the guard held, pinned in the tray.
// `?case=landing` (dmalis/shepherdr#799): SHOP-21's landing decision with #shop's Shepherdr stopped, the person's card in
// #shop's tray, answered straight on its wait (#883); `?case=landingup` the same, handed up first; `?case=landinggroup` with SHOP-15 at its own prompt holding it too. `?case=late` (#883): SHOP-30's decision late with Shepherdr, a stall and not Needs you; `?case=waitingon` (#965): waits on Shepherdr, two stalled with their causes, #garden's chat held behind unsent words; `?case=latestop`
// the same with #shop's Shepherdr stopped, so it is yours.
// `?case=saves` (dmalis/shepherdr#599): the warnings line names a save of the person's settings the service couldn't
// make, and when they were last saved.
// `?case=settings` (dmalis/shepherdr#995): Settings' day, every row with its source, shop, blog and notes with their own.
// `?case=slowfiles` makes Files answer after 4 s (loading); #notes' folder is empty and #blog's can't be read (UI 18).
// `?case=design` (dmalis/shepherdr#996) is the design pass's gallery of directions for the chat, tasks and cards, still
// prototypes drawn with the app's tokens, not the app; `&d=<scene>` opens one (design/serve.ts, docs/specs/ui-rebuild.md).
import { join } from 'node:path'
import { design } from './design/serve.ts'
import { fileURLToPath } from 'node:url'
import type { Chat, Message, Snapshot, Task } from '../shared/types.ts'
import { withLinks } from '../../service/artifact-links.ts'
import { commandList } from '../../core/slash.js'
import { reachable } from '../../core/mentions.js'
import { marksMessages } from './marks.ts'
import { artifacts, catalog, chats as seed, config, EV, foldersOf, MENU_ASK, newSpaceInfo, NOTES_ASK, NOTES_CHAT, PIN_OWN, PIN_OWN_MSG, PIN_PLACE, snapshot } from './data.ts'
import { demoBuild, demoBuilds } from './builds.ts'
import { caseCookie, caseOf, keepCase } from './keep-case.ts'
import { sandboxPage } from '../../service/mcp-apps.ts'
import { cspOf } from '../../service/mcp/records.ts'
import { loopbackLink, notRunning } from '../../service/local-pages.ts'
import { DEMO_OFF, VIEW_ID } from './data.ts'
// fork Needs you 5/6: what needs the person, worked out as the service does (service/attention.ts)
import { withAttention } from '../shared/attention.ts'
import { lostWords } from '../shared/hand-up-answer.ts'
import { keepTyped } from '../../service/typed-kept.ts'
/** a snapshot as the service sends it: Needs you, then the typed asks that were the person's at the last read (#592) */
const served = (s: Snapshot) => { const out = withAttention(s); keepTyped(out); return out }

// the built app (DEMO_DIST: another folder, as a test's own start page)
const dist = process.env.DEMO_DIST || join(fileURLToPath(new URL('../', import.meta.url)), 'dist')
const port = Number(process.argv[2] || 7799)
/** the cookies that hold a page's case and build: named by the port once it listens (below) */
let CASE = caseCookie(port), BUILD = `demo-build-${port}`
const cookieOf = (req: Request, name: string) => new RegExp(`(?:^|;\\s*)${name}=(\\w+)`).exec(req.headers.get('cookie') ?? '')?.[1]
/** the days a page can be opened on (?case=…, each its own snapshot in data.ts); any other case (fail, nopics,
 *  slowfiles) shows the normal day and changes only how the demo answers */
const MODES = ['normal', 'empty', 'down', 'more', 'long', 'one', 'five', 'post', 'ship', 'machines', 'handup', 'triage', 'drafts', 'cards', 'radar', 'asks', 'stalls', 'gate', 'law', 'pins', 'pinstop', 'saves', 'personask', 'handupsent', 'mainred', 'mainfix', 'landing', 'landingup', 'landinggroup', 'insiders', 'late', 'latestop', 'waitingon', 'unsent', 'marks', 'settingask', 'held', 'stablemoves', 'settings'] as const
type Mode = (typeof MODES)[number]
const modeOf = (c: string | undefined): Mode => ((MODES as readonly string[]).includes(c ?? '') ? (c as Mode) : 'normal')
type Sock = { send(s: string): void; data: { mode: Mode; watch: string[]; app?: string; build?: string } }
const socks = new Set<Sock>()
const days = () => Object.fromEntries(MODES.map((m) => [m, structuredClone(snapshot(m))])) as Record<Mode, Snapshot>
const state = days()
const chats: Record<string, Chat> = structuredClone(seed)
let n = 1000
/** the marks of the artifact answers held here, and when (action: artifact-say, artifact-held) */
const heldAt = new Map<string, number>()
/** the group a Remove group took, for its Undo */
let gone: NonNullable<Snapshot['sections']>[number] | null = null
const held = new Map<string, any>()
// the devices taken off Settings › Notifications' list (fork #96), until the page loads again
const removedDevices = new Set<string>()
// dmalis/shepherdr#59: a message sent while its chat's own agent waits on a card (a question, a permission) waits for
// the answer and then goes, as the service does. DEMO_BEFORE=1 refuses it instead, as before that fix; DEMO_RACE=1 holds
// GARDEN-4's permission card back until a message is sent there, as when the card and a send cross.
const BEFORE = process.env.DEMO_BEFORE === '1', RACE = 'vm:GARDEN-4/worker'
/** dmalis/shepherdr#731: another device picks a hand-up's Hide them a moment before the page's pick */
const HANDUP_RACE = process.env.DEMO_HANDUP_RACE === '1'
const raced = new Map<string, Message>()
const dialogs = new Map<string, number>()  // ?case=dialog: each held send's since
/** ?case=pins: #shop's Shepherdr's own question, as it stands (answered: sent) */
let pinOwn: Message = structuredClone(PIN_OWN_MSG)
const coming = new Set<string>()
const holdRace = () => {
  if (process.env.DEMO_RACE !== '1') return
  const c = chats[RACE], i = c?.messages.findIndex((m) => m.question) ?? -1
  if (i >= 0) raced.set(RACE, c!.messages.splice(i, 1)[0]!)
}
/** the # list's map, as this machine's shepherdr-task draws it (service/main.ts reachOf): each other machine one herdr-core
 *  link away. vm runs an older release that reads mac-mini's spaces from the window's old copy, which holds one stale
 *  blank entry (#374): the list never offers it, and lists vm's spaces from what the service knows. */
function demoReach(s: Snapshot) {
  const node = (m: string) => ({ core: { id: `c-${m}`, name: m }, host: m, spaces: m === 'vm' ? [{ id: 'sp-stale', name: '', folder: '' }] : [], links: [] as unknown[] })
  return { ...node(s.host), links: s.machines.filter((m) => m.machine !== s.host).map((m) => ({ how: 'herdr-core', to: m.machine, ok: true, id: `c-${m.machine}`, next: node(m.machine) })) }
}
/** the spaces the service knows (service/main.ts knownSpaces): this machine's with no machine */
const demoKnown = (s: Snapshot) => s.places.map((p) => ({ id: p.id.split('/').pop()!, name: p.name, machine: p.machine && p.machine !== s.host ? p.machine : null, everything: p.id === EV, ...(p.emoji ? { emoji: p.emoji } : {}) }))
const ownCard = (key: string) => chats[key]?.messages.some((m) => m.question && !m.question.by && m.question.sent === undefined && !m.question.closed)
// DEMO_LONG_CHAT=400 puts that many more messages in #blog, the same each time, for web/demo/perf-check.ts's long chat:
// a short line, bold, a list with code and a long paragraph, in turn, the agent and you taking turns
function longChat() {
  const count = Number(process.env.DEMO_LONG_CHAT ?? 0), c = chats['p:mac-mini:blog']
  if (!count || !c) return
  const texts = ['Done. The page loads in 1.2 s now.', 'Can you look at the **RSS** feed too?', 'Here is what changed:\n\n- the feed has full posts\n- dates are ISO\n- `rss.xml` is cached for an hour', 'Lorem ipsum dolor sit amet, consectetur adipiscing elit. '.repeat(6)]
  const at = Date.now() - count * 60_000
  const old = Array.from({ length: count }, (_, i): Message => ({ id: `long${i}`, who: i % 2 ? 'you' : 'agent', at: at + i * 60_000, text: `${i} ${texts[i % 4]}` }))
  c.messages = [...old, ...c.messages]
}
function resetDemo() {
  Object.assign(state, days())
  for (const key of Object.keys(chats)) delete chats[key]
  Object.assign(chats, structuredClone(seed))
  longChat()
  n = 1000
  pinOwn = structuredClone(PIN_OWN_MSG)
  removedDevices.clear()
  for (const [cid, h] of held) if (h.answer) held.delete(cid)
  holdRace()
}
holdRace()
longChat()

const push = () => socks.forEach((s) => s.send(JSON.stringify({ type: 'snapshot', snapshot: served(state[s.data.mode]) })))
/** your reaction toggles, as the real service's: the agent's own stays (the same emoji from both: 'both') */
function toggled(list: NonNullable<Message['reactions']>, emoji: string): NonNullable<Message['reactions']> {
  const out = list.flatMap((r) => (r.emoji !== emoji ? [r] : r.by === 'both' ? [{ ...r, by: 'them' as const }] : r.by === 'me' ? [] : [r]))
  if (list.some((r) => r.emoji === emoji && (r.by === 'me' || r.by === 'both'))) return out
  return out.some((r) => r.emoji === emoji) ? out.map((r) => (r.emoji === emoji ? { ...r, by: 'both' as const } : r)) : [...out, { emoji, by: 'me' }]
}
const pushChat = (key: string) => socks.forEach((s) => s.data.watch.includes(key) && s.send(JSON.stringify({ type: 'chat', chat: chatFor(s, key) })))
const chatFor = (s: Sock, key: string): Chat => {
  if (s.data.mode === 'empty') return { key, messages: chats[key]?.messages.filter((m) => m.id.startsWith('n')) ?? [], cli: 'claude', top: true, agent: chats[key]?.agent ?? chats[EV]!.agent }
  let chat = chats[key] ?? { key, messages: [], cli: 'claude' as const, top: true, agent: chats[EV]!.agent }
  // a link to the app itself (APP/?artifact=…) gets this page's own address, as `shepherdr-artifact link` prints it (SHEP-339)
  if (s.data.app) chat = { ...chat, messages: chat.messages.map((m) => (m.text?.includes('APP/') ? { ...m, text: m.text.replaceAll('APP/', s.data.app!) } : m)) }
  // ?case=radar: #shop's payment question was answered (data.ts RADAR_PAID), so Radar's card is #shop's one question
  // ?case=asks: #notes' Shepherdr ended its turn on its plain-words ask, before anything you send there
  if (s.data.mode === 'asks' && key === NOTES_CHAT) {
    const ask = { id: 'm-notes-ask', who: 'agent' as const, at: Date.now() - 20 * 60_000, text: NOTES_ASK, suggests: ['Yes, fix the prices now', 'Leave it for today'] }
    chat = { ...chat, messages: [...chat.messages.filter((m) => !m.id.startsWith('n')), ask, ...chat.messages.filter((m) => m.id.startsWith('n'))] }
  }
  // ?case=stalls: SHOP-15's reviewer waits on its own menu (data.ts MENU_ASK): its card in the task's chat
  if (s.data.mode === 'stalls' && key === 'SHOP-15/worker') chat = { ...chat, messages: [...chat.messages, MENU_ASK] }
  // dmalis/shepherdr#592: ?case=pins: #shop's Shepherdr asked its own question, before anything said there since
  if ((s.data.mode === 'pins' || s.data.mode === 'pinstop') && key === PIN_PLACE)
    chat = { ...chat, messages: [...chat.messages.filter((m) => !m.id.startsWith('n')), pinOwn, ...chat.messages.filter((m) => m.id.startsWith('n'))] }
  // #965: ?case=unsent: your last words in #notes are still in its Assistant's box (Not sent, Send again, Discard), and an
  // earlier one you discarded
  if (s.data.mode === 'unsent' && key === NOTES_CHAT) {
    const at = Date.now()
    chat = { ...chat, messages: [...chat.messages.filter((m) => !m.id.startsWith('n')),
      { id: 'm-unsent-1', who: 'you' as const, at: at - 40 * 60_000, cid: 'demo-u1', text: 'Use the old prices for now', unsent: { since: at - 39 * 60_000, discarded: true } },
      { id: 'm-unsent-2', who: 'you' as const, at: at - 18 * 60_000, cid: 'demo-u2', text: "whats the status?", unsent: { since: at - 17 * 60_000 } }] }
  }
  // ?case=marks (layer 12): your two messages to #shop's Assistant, with Delivery's marks
  if (s.data.mode === 'marks' && key === 'p:mac-mini:shop') chat = { ...chat, messages: [...chat.messages, ...marksMessages()] }
  if (s.data.mode === 'radar') chat = { ...chat, messages: chat.messages.map((m) => (m.question?.id === 'q-pay' && m.question.sent === undefined ? { ...m, question: { ...m.question, sent: 0, said: m.question.choices[0]?.label } } : m)) }
  return s.data.mode === 'down' ? { ...chat, messages: chat.messages.map(({ suggest, suggests, ...m }) => m) } : chat
}
const each = (f: (snap: Snapshot) => void) => { for (const s of Object.values(state)) f(s); push() }
// fork #279: any day's task (`?case=cards` adds its own)
const taskOf = (id: string) => Object.values(state).flatMap((s) => s.tasks).find((t) => t.id === id || `${t.id}/worker` === id)
// a task Done or archived is no longer urgent (dmalis/shepherdr#119: web/shared/urgent.ts's rule, which the real service reads)
const unmarked = (t: Task): Task => (t.urgent && (t.status === 'done' || t.archived) ? { ...t, urgent: undefined } : t)
const patchTask = (id: string, p: Partial<Task>) => each((snap) => { snap.tasks = snap.tasks.map((t) => (t.id === id ? unmarked({ ...t, ...p }) : t)) })
const uploaded = new Map<string, File>()
const say = (key: string, m: Partial<Message>) => { (chats[key] ??= { key, messages: [], cli: 'claude', top: true }).messages.push({ id: `n${++n}`, who: 'agent', at: Date.now(), ...m } as Message); pushChat(key) }

const analytics = { on: true, noted: false }
let demoVoiceKey = ''

/** Settings › Tasks' Project vision row (#581), what shepherdr-task would say of each repo's file: shop has one in use
 *  (Read shows it), blog none, notes one too big, the VM can't be reached. Typed paths show the other states:
 *  docs/vision.docx can't be read, shared/VISION.md is a link out of the project. A task's: the copy it kept. */
export const DEMO_VISION = `# Shop's vision

A small shop that feels fast and honest. Customers find a thing, pay and get it, with nothing in the way.

## What we keep

- Checkout in three steps or fewer, under a second each.
- Prices with tax and shipping shown before the cart.
- No dark patterns: no fake timers, no pre-ticked extras.

## Before ready

1. Which promise does it serve?
2. Does it keep checkout fast?
3. Does it change what customers see?
`
function demoVision(a: any, c: NonNullable<Snapshot['config']>) {
  if (typeof a.task === 'string') return { ok: true, look: { state: 'used', path: 'VISION.md', bytes: DEMO_VISION.length, at: Date.now() - 50 * 60_000, text: DEMO_VISION } }
  const r = c.repos.find((x) => x.key === a.repo)
  if (!r) return { ok: false, error: 'That repo isn’t here any more.' }
  if (r.machine) return { ok: false, error: `${r.machine} can’t be reached.` }
  const v = r.vision ?? c.all.vision ?? 'VISION.md'
  const from = r.own.includes('vision') ? 'repo' : c.all.vision && c.all.vision !== 'VISION.md' ? 'Everywhere' : 'default'
  if (v === false) return { ok: true, look: { state: 'off', path: c.all.vision || 'VISION.md', here: true, from } }
  const look = (x: object) => ({ ok: true, look: { path: v, from, ...x } })
  if (v === 'docs/vision.docx') return look({ state: 'unreadable', why: 'not a text file' })
  if (v.startsWith('shared/')) return look({ state: 'outside', why: 'its real path is outside the project’s folder' })
  if (r.name === 'shop' && v === 'VISION.md') return look({ state: 'used', bytes: DEMO_VISION.length, changed: Date.now() - 2 * 86_400_000, assistant: 'instructions', questions: ['Which promise does it serve?', 'Does it keep checkout fast?', 'Does it change what customers see?'], ...(a.text ? { text: DEMO_VISION } : {}) })
  // a long one: used by tasks, too long for the Assistant's note (it reads it by command)
  if (v === 'docs/direction.md') return look({ state: 'used', bytes: 11 * 1024, changed: Date.now() - 3 * 86_400_000, assistant: 'command', ...(a.text ? { text: DEMO_VISION } : {}) })
  if (r.name === 'notes') return look({ state: 'too_big', bytes: 48 * 1024, changed: Date.now() - 9 * 86_400_000, cap: 16 * 1024 })
  return look({ state: 'missing' })
}

const H = 3600_000
function demoAnalytics(days: number) {
  const k = days === 1 ? 0.2 : days === 30 ? 4 : 1
  const r = (x: number) => Math.round(x * k)
  return {
    days, events: r(412), on: analytics.on, unreached: [],
    app: { opened: r(38), devices: { phone: r(24), desktop: r(14) } },
    messages: { sent: r(126), how: { typed: r(71), dictated: r(33), bubble: r(19), talk: r(3) }, failed: r(1) },
    questions: { answered: r(17) },
    tasks: { added: r(21), started: r(20), ready: r(19), sent_back: r(4), done: r(16), reopened: r(1), removed: 0 },
    waits: { ready_for_review: { n: 16, avg_ms: 3.1 * H, median_ms: 1.2 * H }, needs_you: { n: 9, avg_ms: 0.4 * H, median_ms: 0.2 * H }, blocked: { n: 3, avg_ms: 0.9 * H, median_ms: 0.5 * H }, before_start: null, working: null },
    agents: [{ agent: 'claude', model: 'opus', effort: 'medium', tasks: r(14) }],
    errors: { send_failed: r(1), link_lost: r(2) },
    text: '',
  }
}
function demoEvents() {
  const t = Date.now()
  return [
    { t: t - 5 * H, e: 'app.opened', device: 'phone' },
    { t: t - 4.9 * H, e: 'message.sent', chat: 'shop', how: 'dictated' },
    { t: t - 4 * H, e: 'task.ready', task: 'SHOP-14', space: 'shop', agent: 'claude', model: 'opus', effort: 'medium', worked_ms: 42 * 60_000 },
    { t: t - 1 * H, e: 'task.done', task: 'SHOP-14', space: 'shop', merged: true, wait_ms: 3 * H, machine: 'mini' },
    { t: t - 0.5 * H, e: 'message.sent', chat: 'SHOP-15/worker', how: 'bubble' },
  ]
}

/** ?case=fail (#94, slice 7): every action answers with an error, its words holding what a report must never carry.
 *  A send is refused as the service refuses one (dmalis/shepherdr#313): its words, plain, with a 400, so the outbox
 *  shows it not yet confirmed, with Remove (dmalis/shepherdr#598) */
const FAILED = "Couldn't merge task/faster-product-search: a conflict in ~/dev/shop/src/checkout.ts"
const FAILED_SEND = "That agent isn't running."

/** dmalis/shepherdr#383: POST /demo/change changes a named row on every day while pages are open, as if it changed
 *  elsewhere (another device, an agent), and pushes it to them; a reload starts the day over. One of:
 *    { "tasks" | "places" | "artifacts" | "cards" | "needs": "<its id>", "set": { …fields } }   (cards: Triage's yes cards)
 *    { "tasks" | …: "<its id>", "remove": true }
 *    { "say": "<chat key>", "text": "…", "who"?: "agent" | "you", "app"?: { id, server, tool } }   (a message in that
 *      chat; with app, an MCP app's card under it)
 *  -> { ok, days } (how many days had it), or the words why not (a 400: nothing by that id, a wrong shape) */
const ROWS = ['tasks', 'places', 'artifacts', 'cards', 'needs', 'machines'] as const
function change(b: Record<string, any> | null): { ok: true; days: number } | string {
  if (typeof b?.say === 'string') {
    if (typeof b.text !== 'string' || !b.text) return 'say needs its "text"'
    say(b.say, { who: b.who === 'you' ? 'you' : 'agent', text: b.text, ...(b.app && typeof b.app === 'object' ? { app: b.app } : {}) })
    return { ok: true, days: 1 }
  }
  const row = ROWS.find((k) => typeof b?.[k] === 'string')
  if (!b || !row) return `name a row: { "${ROWS.join('" | "')}": "<its id>", "set": { … } } or "remove": true, or { "say": "<chat key>", "text": "…" }`
  if (!b.remove && (!b.set || typeof b.set !== 'object' || Array.isArray(b.set))) return `${row} "${b[row]}": give "set": { …fields } or "remove": true`
  let had = 0
  each((snap) => {
    const list: { id: string }[] | undefined = row === 'cards' ? snap.triage?.cards : snap[row]
    if (!list?.some((x) => x.id === b[row])) return
    had++
    const next = list.flatMap((x) => (x.id !== b[row] ? [x] : b.remove ? [] : [{ ...x, ...b.set }]))
    if (row === 'cards') snap.triage = { ...snap.triage!, cards: next as never }
    else (snap as any)[row] = next
  })
  return had ? { ok: true, days: had } : `No ${row} row "${b[row]}" on any day.`
}

function action(a: Record<string, any>): unknown {
  // the Feedback box's report (#94): kept under Found at once, from the person or from the action Report named
  if (a.type === 'feedback' && a.do === 'report' && typeof a.text === 'string') {
    const space = String(a.space ?? '')
    each((snap) => {
      if (!snap.feedback) return
      const row = { id: `demo${Date.now().toString(36)}`, line: a.text.split('\n')[0].slice(0, 160), section: 'found' as const, state: 'found', space,
        from: typeof a.action === 'string' ? { action: a.action } : { person: true as const }, count: 1, at: Date.now() }
      snap.feedback = { ...snap.feedback, rows: [row, ...snap.feedback.rows], found: snap.feedback.found + 1 }
    })
    return { ok: true }
  }
  // Not now, Never and their Undo: the row with that id on that machine (slice 8: one id can be on two) moves
  if (a.type === 'feedback' && ['later', 'no', 'undo'].includes(a.do) && typeof a.key === 'string') {
    const section = a.do === 'later' ? 'later' as const : a.do === 'no' ? 'declined' as const : 'found' as const
    const until = a.do === 'later' && a.when !== 'again' ? Date.now() + (a.when === 'week' ? 7 : 1) * 24 * H : undefined
    each((snap) => {
      const f = snap.feedback
      if (!f) return
      const rows = f.rows.map((r) => (r.id === a.key && (r.machine ?? '') === (a.machine ?? '') ? { ...r, section, until } : r))
      snap.feedback = { ...f, rows, found: rows.filter((r) => r.section === 'found').length }
    })
    return { ok: true, key: a.key, changed: true }
  }
  if (a.type === 'screen') {
    if (a.op === 'handback' || a.op === 'skip') each((snap) => { const screen = snap.screens?.[a.key]; if (screen?.hands) screen.hands.settled = a.op === 'skip' ? 'skip' : 'done' })
    return { ok: true }
  }
  // Settings › Voice: the key kept by name only, and its test (a key with "bad" in it is refused)
  if (a.type === 'secret' && typeof a.name === 'string') {
    if (a.name === 'ELEVENLABS_API_KEY') demoVoiceKey = a.value === null ? '' : String(a.value)
    each((snap) => { if (!snap.config) return; snap.config.secrets = snap.config.secrets.filter((x) => !(x.name === a.name && x.scope === a.level)); if (a.value !== null) snap.config.secrets.push({ name: a.name, scope: a.level, at: Date.now() }) })
    return { ok: true }
  }
  if (a.type === 'voice-check') {
    if (!demoVoiceKey) return { ok: false, state: 'none', says: 'Voice calls need an ElevenLabs key: add it in Settings › Voice.' }
    return /bad/i.test(demoVoiceKey)
      ? { ok: false, state: 'refused', from: 'here', says: "ElevenLabs doesn't accept this key. Copy it again from elevenlabs.io › Developers › API Keys and replace it." }
      : { ok: true, state: 'works', from: 'here', says: 'Works: ElevenLabs accepts this key.' }
  }
  if (a.type === 'catalog') return { ok: true, catalog: catalog(a.machine) }
  if (a.type === 'restart' && (a.kind === 'claude' || a.kind === 'codex')) {
    const chat = (chats[a.chat] ??= { key: a.chat, messages: [], cli: a.kind, top: true })
    const previous = chat.agent
    const model = catalog(state.normal.host).agents.find((agent) => agent.id === a.kind)?.models.find((m) => m.id === a.model)
    chat.cli = a.kind
    chat.agent = { kind: a.kind, model: a.model, modelLabel: model?.name, effort: a.effort, speed: a.speed ?? 'normal', perm: a.perm }
    if (a.live && previous) {
      const speed = a.speed === 'ultrafast' ? 'Ultra-fast' : a.speed === 'fast' ? 'Fast' : 'Standard'
      const text = (previous.speed ?? 'normal') !== chat.agent.speed ? 'Switched to ' + speed :
        previous.model !== a.model ? 'Model: ' + (model?.name ?? a.model) : 'Updated chat settings'
      say(a.chat, { recap: 'heads', text })
    }
    pushChat(a.chat)
    return { ok: true }
  }
  // Settings › Personal analytics: a fictional week (web/plugins/analytics)
  if (a.type === 'analytics') {
    if (a.do === 'state') return { ok: true, on: analytics.on, noted: analytics.noted }
    if (a.do === 'noted') return (analytics.noted = true), { ok: true }
    if (a.do === 'set') return (analytics.on = !!a.on), { ok: true, on: analytics.on }
    if (a.do === 'show') return { ok: true, ...demoAnalytics(Number(a.days) || 7) }
    if (a.do === 'raw' || a.do === 'export') return { ok: true, days: a.days ?? 7, events: demoEvents(), meaning: {} }
    if (a.do === 'delete') return { ok: true, deleted: { 'this machine': true, mini: true } }
    return { ok: true }
  }
  // #1560: a message held for the agent's turn waits here until Send now (or goes with Remove)
  if (a.type === 'send' && a.hold) {
    held.set(a.cid, a)
    return { ok: true, waiting: true, waitsFor: 'turn' }
  }
  if (a.type === 'send' && (ownCard(a.chat) || raced.has(a.chat))) {
    const late = raced.get(a.chat)
    if (late && !coming.has(a.chat)) {
      // (marked until the card is in, so a second send meanwhile waits too)
      coming.add(a.chat)
      setTimeout(() => (raced.delete(a.chat), coming.delete(a.chat), chats[a.chat]!.messages.push(late), pushChat(a.chat)), 600)
    }
    if (BEFORE) return { status: 400, text: "It's asking you something. Answer that in its terminal first." }
    held.set(a.cid, { ...a, answer: true })
    return { ok: true, waiting: true, waitsFor: 'answer' }
  }
  if (a.type === 'held-now' || a.type === 'held-drop') {
    const h = held.get(a.cid)
    if (!h) return { ok: false, error: 'That message has gone in already.' }
    held.delete(a.cid)
    if (a.type === 'held-now') say(h.chat, { who: 'you', text: h.text, cid: h.cid })
    return { ok: true }
  }
  // ?case=asks: your reply answers #notes' ask, as the service reads it off the log
  if (a.type === 'send' && a.chat === NOTES_CHAT) { const p = state.asks.places.find((x) => x.id === NOTES_CHAT); if (p?.asks) { delete p.asks; push() } }
  if (a.type === 'send') {
    // as the service gives your message back from the log: its words, then each file under them, a moment later
    const paths: string[] = Array.isArray(a.attachments) ? a.attachments.filter(Boolean) : []
    // a reply to a task quotes it (its title; the page shows its state)
    const quoted = typeof a.replyTask === 'string' ? taskOf(a.replyTask) : undefined
    // a reply to a message quotes its first words, as the service's log gives it back (dmalis/shepherdr#51: a tapped
    // suggested reply is one)
    const to = typeof a.reply === 'string' ? chats[a.chat]?.messages.find((m) => m.id === a.reply) : undefined
    const msgQuote = to?.text ? { id: to.id, who: to.who, text: to.text.replace(/[`*_#>]/g, '').replace(/\s+/g, ' ').trim().slice(0, 80) } : undefined
    if (!paths.length) say(a.chat, { who: 'you', text: a.text, cid: a.cid, ...(quoted ? { reply: { text: quoted.name, task: quoted.id } } : msgQuote ? { reply: msgQuote } : {}) })
    else setTimeout(() => {
      const id = `n${++n}`
      const at = Date.now()
      const c = (chats[a.chat] ??= { key: a.chat, messages: [], cli: 'claude', top: true })
      if (a.text) c.messages.push({ id, who: 'you', at, text: a.text, cid: a.cid } as Message)
      for (const [i, path] of paths.entries()) c.messages.push({ id: `${id}:f${i}`, who: 'you', at, cid: a.cid, file: { name: path.split('/').pop() ?? 'image', path } } as Message)
      pushChat(a.chat)
    }, 700)
    const text = String(a.text ?? '').trim()
    const from = state.normal.places.find((p) => p.chat === a.chat)?.id ?? EV
    const place = from === EV ? state.normal.places.find((p) => p.name === 'shop')?.id ?? EV : from
    const sp = state.normal.places.find((p) => p.id === place)
    const clean = (v: string) => { const t = v.trim().replace(/[\s,.;]+$/, ''); return t ? t[0]!.toUpperCase() + t.slice(1) : '' }
    const repeating = /\bevery\s+(.+?)[.!]?$/i.exec(text)
    const day = /\b(tomorrow|tonight|next week|(?:on\s+)?(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b/i.exec(text)
    if (/^File this feedback as an issue on the Shepherdr GitHub repository:/i.test(text)) {
      setTimeout(() => say(a.chat, { text: "Filed as issue #1262 on Shepherdr's GitHub repository." }), 500)
    } else if (/\bremind me\b/i.test(text) || repeating || day) {
      const raw = text.replace(/^(please\s+)?remind me\s+(to\s+)?/i, '').replace(/[\s,]*\bevery\s+.+$/i, '').replace(/[\s,]*\b(?:tomorrow|tonight|next week|(?:on\s+)?(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b.*$/i, '')
      const title = clean(raw) || 'Reminder', id = `EV-S${++n}`
      const when = repeating ? `Every ${repeating[1]}` : `Once · ${clean((day?.[1] ?? 'tomorrow').replace(/^on\s+/i, ''))} 9:00`
      each((snap) => { (snap.automations[`demo:${id}`] ??= []).push({ id, name: title, place: from, when, what: text, on: true, next: [], once: !repeating }) })
      const spoken = when.replace('Once · ', 'once, ').replace(/^Every/, 'every')
      setTimeout(() => say(a.chat, { text: `Scheduled “${title}”: ${spoken}. It is in Tasks under Scheduled${repeating ? '.' : ' and leaves the list after it runs.'}` }), 500)
    } else if (/\b(add|make|build|fix|create|change|update|write|research|check)\b/i.test(text) && !a.chat.endsWith('/worker')) {
      const later = /\b(later|not yet|up next|don'?t start|do not start|without starting|not start)\b/i.test(text)
      const raw = text.replace(/^(please\s+)?(?:add|make|create)\s+(?:a\s+)?(?:new\s+)?task\s+(?:to\s+|for\s+|that\s+)?/i, '').replace(/[\s,.;]*(?:(?:but|and)\s+)?(?:don'?t|do not|without)\s+start(?:ing)?\b.*$/i, '').replace(/[\s,.;]*(?:for\s+|until\s+)?(?:later|up next)\b.*$/i, '')
      const title = clean(raw).slice(0, 60) || 'New task', id = `${(sp?.name ?? 'SHOP').toUpperCase().slice(0, 6)}-${++n}`
      each((snap) => { snap.tasks = [...snap.tasks, { id, name: title, place, status: later ? 'todo' : 'work', state: later ? 'todo' : 'work', on: sp?.machine ?? snap.host, created: '', age: '', ...(later ? {} : { started: Date.now() - 15 * 60_000, report: { msg: 'Just started', progress: 50 }, agent: { chat: `${id}/worker`, role: 'worker', cli: 'claude', status: 'work', running: true, age: '', note: '' } }) }] })
      say(`${id}/worker`, { text: later ? 'Added. Start it when you want.' : "Started. I'll tell you when it's ready for review." })
      const where = from === EV ? ` in #${sp?.name ?? 'shop'}` : ''
      setTimeout(() => say(a.chat, { text: later ? `Added ${id} to Up next${where}. It waits until you start it.` : `Added ${id}${from === EV ? ` to #${sp?.name ?? 'shop'}` : ''} and started it.` }), 500)
    } else setTimeout(() => say(a.chat, { text: a.chat.endsWith('/worker') ? "Thanks. I'll take that on board and carry on." : 'Got it. This demo only shows the screens: nothing is wired to a real agent.' }), 1200)
    return { ok: true, at: Date.now() }
  }
  if (a.type === 'answer') {
    const answered = (q: NonNullable<Message['question']>) => (a.talk ? { ...q, closed: 'Left to talk over in the chat' } : { ...q, sent: a.other ? -1 : a.choice ?? 0, said: a.other || q.choices[a.choice ?? 0]?.label, ...(a.byVoice ? { via: 'voice' as const } : {}) })
    for (const c of Object.values(chats)) for (const m of c.messages) if (m.question?.id === a.question) { m.question = answered(m.question); pushChat(c.key) }
    // dmalis/shepherdr#592: an answered card is no longer open, as the service drops its need
    each((snap) => { snap.needs = snap.needs.filter((x) => x.id !== a.question) })
    if (a.question === PIN_OWN) { pinOwn = { ...pinOwn, question: answered(pinOwn.question!) }; pushChat(PIN_PLACE); return { ok: true } }
    const t = a.question === 'q-pay' ? 'SHOP-14' : 'vm:GARDEN-4'
    patchTask(t, { status: 'work', blocked: undefined, report: { msg: 'Carrying on' } })
    // what waited for this answer goes now
    for (const [cid, h] of held) if (h.answer && !ownCard(h.chat)) held.delete(cid), setTimeout(() => say(h.chat, { who: 'you', text: h.text, cid }), 400)
    if (a.byVoice && a.question === 'q-pay') setTimeout(() => say('SHOP-14/worker', { text: "Going with Stripe. I'll tell you when it's ready." }), 500)
    return { ok: true }
  }
  // dmalis/shepherdr#756: an Assistant's own question answered: its card goes
  if (a.type === 'person-ask' || a.type === 'setting-ask') {  // #928: a setting request's Set too
    const ask = Object.values(state).flatMap((s) => s.personAsks ?? []).find((x) => x.id === a.ask)
    if (!ask) return { ok: false, error: "That question isn't open any more." }
    each((snap) => { snap.personAsks = snap.personAsks?.filter((x) => x.id !== a.ask) })
    return { ok: true }
  }
  if (a.type === 'accept') {
    const t = taskOf(a.task)
    if (!t) return { ok: false, error: 'No such task.' }
    if (t.repo === 'branch') { patchTask(t.id, { status: 'merging' }); setTimeout(() => patchTask(t.id, { status: 'done', merged: true, doneAt: Date.now() }), 1200) }
    else patchTask(t.id, { status: 'done', doneAt: Date.now() })
    return { ok: true }
  }
  if (a.type === 'evidence') {
    const files: Record<string, [string, number, number][]> = { 'SHOP-12': [['src/search/index.ts', 42, 17], ['src/search/cache.ts', 58, 0], ['test/search.test.ts', 31, 2]], 'BLOG-10': [['content/about.md', 3, 3]] }
    const list = (files[a.task] ?? []).map(([path, added, removed]) => ({ path, added, removed }))
    return { ok: true, evidence: { diff: list.length ? { files: list.length, added: 0, removed: 0, list } : undefined, checks: a.task === 'SHOP-12' ? { state: 'passed', text: 'checks passed' } : a.task === 'BLOG-10' ? { state: 'passed', text: 'site builds' } : { state: 'none', text: '' } } }
  }
  const t = a.chat ? taskOf(a.chat) : undefined
  if (a.type === 'close' && t) return patchTask(t.id, { status: 'done', doneAt: Date.now() }), { ok: true }
  // fork Needs you 6b: a hand-up taken back once its answer reached Shepherdr: the wait is Shepherdr's again, quiet
  if (a.type === 'task-handup-settled' && t) {
    each((snap) => { snap.tasks = snap.tasks.map((x) => (x.id === t.id && x.wait?.up?.lead === a.wait ? { ...x, wait: { ...x.wait, up: { ...x.wait.up, settled: true } } } : x)) })
    return { ok: true }
  }
  // dmalis/shepherdr#731: a hand-up's pick, claimed once for every task it holds, as the service does
  // (service/hand-up-answer.ts): the first pick wins, a different one says it lost; it goes at once here, and the
  // hand-up is taken back on each task. Don't send drops one that didn't go
  if (a.type === 'handup-answer' && typeof a.lead === 'string' && typeof a.choice === 'string') {
    let won: string | null = null
    each((snap) => {
      const tasks = snap.tasks.filter((x) => x.wait?.up?.lead === a.lead && !x.wait.up.settled)
      let got = snap.handUpAnswers?.find((x) => x.lead === a.lead)
      if (!got && tasks.length && HANDUP_RACE && a.choice !== 'Hide them')
        snap.handUpAnswers = [...(snap.handUpAnswers ?? []), (got = { lead: a.lead, what: tasks[0]!.wait!.up!.what, choice: 'Hide them', tasks: tasks.map((x) => x.id), state: 'waiting', at: Date.now() })]
      if (got && got.choice !== a.choice) return void (won ??= got.choice)
      if (!got && !tasks.length) return
      snap.handUpAnswers = [...(snap.handUpAnswers ?? []).filter((x) => x.lead !== a.lead),
        { lead: a.lead, what: got?.what ?? tasks[0]!.wait!.up!.what, choice: a.choice, tasks: got?.tasks ?? tasks.map((x) => x.id), state: 'went', at: got?.at ?? Date.now() }]
      snap.tasks = snap.tasks.map((x) => (x.wait?.up?.lead === a.lead ? { ...x, wait: { ...x.wait, up: { ...x.wait.up, settled: true } } } : x))
    })
    return won ? { ok: false, error: lostWords(a.choice, won), won } : { ok: true }
  }
  if (a.type === 'handup-drop' && typeof a.lead === 'string') return each((snap) => { snap.handUpAnswers = snap.handUpAnswers?.filter((x) => x.lead !== a.lead) }), { ok: true }
  // dmalis/shepherdr#48: a merged task's commits after its merge, carried by a new Working task
  if (a.type === 'follow-up' && t?.afterMerge && !t.afterMerge.onMain && !t.afterMerge.followUp) {
    const id = t.id.replace(/\d+$/, (d) => String(Number(d) + 100))
    const title = t.afterMerge.commits[0] ?? 'Follow-up'
    each((snap) => { snap.tasks = [{ ...t, id, name: title, status: 'work', state: 'work', doneAt: undefined, merged: undefined, afterMerge: undefined, needsAtWas: undefined, started: Date.now(), agent: { ...t.agent!, chat: `${id}/worker` }, report: { msg: 'Checking the carried commit' } }, ...snap.tasks] })
    patchTask(t.id, { afterMerge: { ...t.afterMerge, followUp: { id, title } } })
    return { ok: true }
  }
  if (a.type === 'delete' && t) return each((snap) => { snap.tasks = snap.tasks.filter((x) => x.id !== t.id) }), { ok: true }
  if (a.type === 'archive' && t) return patchTask(t.id, { archived: a.on ? Date.now() : undefined }), { ok: true }
  if (a.type === 'task-rename' && t) return patchTask(t.id, { name: a.name }), { ok: true }
  // dmalis/shepherdr#119: Mark as urgent / Mark as not urgent
  if (a.type === 'task-urgent' && t) return patchTask(t.id, { urgent: a.on === true ? true : undefined }), { ok: true }
  if (a.type === 'task-move' && t) return patchTask(t.id, { place: a.place }), { ok: true }
  // dmalis/shepherdr#775: the person's Try again on a held reviewer: its row goes while it runs again
  if (a.type === 'task-reviewer-retry' && t) {
    const left = (t.reviewerHeld || []).filter((r) => a.reviewer && r.agent !== a.reviewer)
    return patchTask(t.id, { reviewerHeld: left.length ? left : undefined }), { ok: true }
  }
  if (a.type === 'agent-update') return { ok: true, words: 'Codex is now 0.172.0. 1 other chat on this machine gets it when it restarts.' }
  if (a.type === 'task-start' && t) { patchTask(t.id, { status: 'work', started: Date.now() - 15 * 60_000, report: { msg: 'Just started', progress: 50 }, agent: { chat: `${t.id}/worker`, role: 'worker', cli: 'claude', status: 'work', running: true, age: '', note: '' } }); say(`${t.id}/worker`, { text: "Started. I'll tell you when it's ready for review." }); return { ok: true } }
  if (a.type === 'stop' && t) return patchTask(t.id, { status: 'need', stopped: { by: 'you' } }), { ok: true }
  // fork #279: a stopped agent's Restart, so a grouped sheet's stopped cards can leave it
  if (a.type === 'task-resume' && t) return patchTask(t.id, { status: 'work', state: 'work', stopped: undefined, needsAt: undefined, report: { msg: 'Carrying on' } }), { ok: true }
  if (a.type === 'rename') return each((snap) => { snap.places = snap.places.map((p) => (p.id === a.id ? { ...p, name: a.name } : p)); snap.sections = snap.sections?.map((s) => (s.id === a.id ? { ...s, name: a.name } : s)); snap.machines = snap.machines.map((m) => (m.id === a.id ? { ...m, name: a.name || (m.ownName ?? m.machine) } : m)) }), { ok: true }
  if (a.type === 'space-archive') return each((snap) => { snap.places = snap.places.map((p) => (p.id === a.place ? { ...p, archived: a.on } : p)) }), { ok: true }
  if (a.type === 'space-remove') return each((snap) => { snap.places = snap.places.filter((p) => p.id !== a.place) }), { ok: true }
  if (a.type === 'move') return each((snap) => { snap.sections = snap.sections?.map((s) => ({ ...s, spaces: [...s.spaces.filter((x) => x !== a.id), ...(s.id === a.to ? [a.id] : [])] })) }), { ok: true }
  // a machine's list dragged: its spaces in the order named, and its groups among them (as core/group-slots.js keeps it)
  if (a.type === 'order' && a.under.startsWith('m:')) return each((snap) => { const key = a.under.slice(2), rank = (id: string) => (a.ids.includes(id) ? a.ids.indexOf(id) : a.ids.length); const mine = snap.places.filter((p) => p.machine === key).sort((x, y) => rank(x.id) - rank(y.id)); let k = 0; snap.places = snap.places.map((p) => (p.machine === key ? mine[k++] : p)); if (!a.ids.some((id) => id.startsWith('s:'))) return; const above: string[] = []; const after = new Map<string, string[]>(); for (const id of a.ids) if (id.startsWith('s:')) after.set(id, [...above]); else above.push(id); const groups = (snap.sections ?? []).filter((s) => after.has(s.id)).sort((x, y) => rank(x.id) - rank(y.id)); let g = 0; snap.sections = snap.sections?.map((s) => (after.has(s.id) ? { ...groups[g++], after: after.get(groups[g - 1].id) } : s)) }), { ok: true }
  if (a.type === 'section' && a.op === 'new') { const id = `s:g${++n}`; each((snap) => { snap.sections = [...(snap.sections ?? []), { id, name: a.name, machine: a.machine, spaces: [] }] }); return { ok: true, id } }
  if (a.type === 'section' && a.op === 'delete') return each((snap) => { gone = snap.sections?.find((s) => s.id === a.id) ?? null; snap.sections = snap.sections?.filter((s) => s.id !== a.id) }), { ok: true }
  if (a.type === 'section' && a.op === 'restore') return gone ? (each((snap) => { snap.sections = [...(snap.sections ?? []), gone!] }), (gone = null), { ok: true }) : { ok: false, error: 'There is nothing to undo.' }
  // #1560: a chat on screen is read
  if (a.type === 'read') return each((snap) => { snap.read = { ...snap.read, ...a.chats } }), { ok: true }
  // #1547: a machine's start limit (null: back to all machines')
  if (a.type === 'setting' && /^machine\.start_/.test(a.key)) return each((snap) => { snap.settings = snap.settings.map((sec) => ({ ...sec, rows: sec.rows.map((r) => (r.key !== a.key ? r : a.value === null ? { ...r, value: r.stepFrom ?? r.value, inherits: undefined, from: 'all machines' } : { ...r, value: a.value, inherits: { value: r.stepFrom ?? '', from: 'all machines' }, from: undefined })) })) }), { ok: true }
  // Triage (fork #235): its keys as the service checks them, and a card's answer takes it out of Needs you
  if (a.type === 'config' && typeof a.key === 'string' && a.key.startsWith('triage.')) {
    const k = a.key.slice(7)
    if (k === 'level' && a.place === 'all') return { ok: false, error: 'Triage is switched on one repo at a time: pick it under Applies to.' }
    each((snap) => {
      const t = snap.config?.triage
      if (!t) return
      if (a.place === 'all') t.all = { ...t.all, [k]: a.value ?? ({ fix_from: 4, fixes_per_day: 3, ask_merge: true } as any)[k] }
      else {
        const key = String(a.place).slice(5)
        const r = t.repos[key] ?? { ...t.all, own: [] }
        t.repos[key] = { ...r, [k]: a.value ?? (k === 'level' ? 'off' : (t.all as any)[k]), own: a.value === null ? r.own.filter((x) => x !== k) : [...new Set([...r.own, k])] }
      }
    })
    return { ok: true }
  }
  // ?case=radar's Start over: its day as it came, the card in #shop and Needs you asking again
  if (a.type === 'radar' && a.do === 'reset') {
    state.radar = structuredClone(snapshot('radar'))
    push()
    return { ok: true }
  }
  if (a.type === 'triage') {
    // the backlog's batch (#235): its Yes keeps the ticked drafts (gone from the list, as posted), the unticked stay
    if (a.do === 'answer' && a.kind === 'batch') {
      const skip = new Set<string>(Array.isArray(a.skip) ? a.skip : [])
      let kept = 0
      each((snap) => {
        if (!snap.triage) return
        snap.triage = { ...snap.triage, cards: snap.triage.cards.flatMap((c) => {
          if (c.kind !== 'batch' || c.hash !== a.hash) return [c]
          const left = (c.items ?? []).filter((x) => skip.has(`${x.copy ? 'c' : 'f'}:${x.key}`))
          kept = (c.items?.length ?? 0) - left.length
          return left.length ? [{ ...c, items: left, hash: `${c.hash.slice(0, 60)}${left.length.toString(16).padStart(4, '0')}` }] : []
        }) }
      })
      return { ok: true, kept, changed: 0 }
    }
    if (a.do === 'answer') each((snap) => {
      if (!snap.triage) return
      // ?case=radar: the item whose card this was keeps the answer (approved, or not done)
      const r = (snap as { radar?: { answers?: Record<string, string> } }).radar, gone = snap.triage.cards.find((c) => c.hash === a.hash)
      if (r && gone) r.answers = { ...r.answers, [`triage:${gone.id}`]: a.answer === 'yes' ? 'yes' : 'no' }
      snap.triage = { ...snap.triage, cards: snap.triage.cards.filter((c) => c.hash !== a.hash) }
    })
    return { ok: true }
  }
  if (a.type === 'automation') each((snap) => { for (const r of Object.values(snap.triage?.repos ?? {})) if (r.schedule?.id === a.id && (a.op === 'pause' || a.op === 'resume')) r.schedule = { ...r.schedule, paused: a.op === 'pause' } })
  // Settings › Project vision (dmalis/shepherdr#581): each repo's file as shepherdr-task would say it, and its path kept per
  // repo as the service keeps it
  if (a.type === 'vision') return demoVision(a, state.normal.config!)
  if (a.type === 'config' && a.key === 'vision') {
    each((snap) => {
      const c = snap.config!
      if (a.place === 'all') return void (c.all = { ...c.all, vision: a.value ?? 'VISION.md' })
      c.repos = c.repos.map((r) => (`repo:${r.key}` === a.place ? { ...r, vision: a.value ?? c.all.vision ?? 'VISION.md', own: a.value === null ? r.own.filter((x) => x !== 'vision') : [...new Set([...r.own, 'vision'])] } : r))
    })
    return { ok: true }
  }
  if (a.type === 'config') {
    each((snap) => {
      const c = snap.config!
      if (a.key.startsWith('plugin.')) return void (c.plugins = c.plugins.map((p) => (p.id === a.key.slice(7) ? { ...p, on: !!a.value } : p)))
      // Settings › Shortcuts (SHEP-470), as the service keeps them
      if (a.key.startsWith('shortcut')) {
        const sc = (c.shortcuts ??= { keys: {}, letters: true })
        if (a.key === 'shortcuts.letters') sc.letters = a.value !== false
        else if (a.key === 'shortcuts.reset') sc.keys = {}
        else if (a.value === null) { const { [a.key.slice(9)]: _, ...rest } = sc.keys; sc.keys = rest }
        else sc.keys = { ...sc.keys, [a.key.slice(9)]: a.value }
        c.shortcuts = { ...sc }
        return
      }
      const lv: any = a.place === 'all' ? c.all : (c.spaces[a.place] ??= { ...structuredClone(c.all), own: [] })
      const own: string[] = a.place === 'all' ? [] : lv.own
      const [k, sub] = a.key.split('.')
      const from: any = c.all
      const v = a.value === null ? (sub ? from[k][sub] : from[k]) : a.value
      if (sub) lv[k] = { ...lv[k], [sub]: v }
      else lv[k] = v
      if (a.place !== 'all') lv.own = a.value === null ? own.filter((x) => x !== a.key) : [...new Set([...own, a.key])]
    })
    return { ok: true }
  }
  if (a.type === 'automation') {
    // dmalis/shepherdr#563: Resume answers in shepherdr-task's words, one schedule per outcome: the broken link check's
    // space can't be checked now (refused, nothing changes), the dependency check stays paused by hand, the rest resume
    if (a.op === 'resume' && a.id === 'BLOG-S1') return { ok: false, error: "Can't check the space: mac-mini, the machine that serves Shepherdr, can't be reached now. \"Broken link check\" stays stopped and nothing was changed; try again once that machine answers." }
    if (a.op === 'resume' && a.id === 'SHOP-S1') return { ok: true, still: true, said: '"Dependency check" is back in the space "shop", but it is still paused by hand: resume it again to run it.' }
    const said = a.op === 'resume' ? { said: `"${String(a.name ?? 'It')}" resumed in the space "${String(a.place ?? '').split(':').pop()}".` } : {}
    each((snap) => { for (const k of Object.keys(snap.automations)) snap.automations[k] = snap.automations[k]!.map((x) => (x.id === a.id ? { ...x, ...(a.op === 'pause' ? { on: false } : a.op === 'resume' ? { on: true } : a.op === 'edit' ? { when: a.when ?? x.when, what: a.what ?? x.what, place: a.place ?? x.place } : {}) } : x)) })
    if (a.op === 'run') {
      const x = Object.values(state.normal.automations).flat().find((y) => y.id === a.id)
      if (x) { const id = `RUN-${++n}`; each((snap) => { snap.tasks = [...snap.tasks, { id, name: x.name, place: x.place!, status: 'work', state: 'work', on: 'mac-mini', created: '', age: '', started: Date.now(), schedule: x.name, report: { msg: 'Started by its schedule' }, agent: { chat: `${id}/worker`, role: 'worker', cli: 'claude', status: 'work', running: true, age: '', note: '' } }] }); say(`${id}/worker`, { text: `Started by the schedule “${x.name}”. ${x.what}` }) }
    }
    return { ok: true, ...said }
  }
  if (a.type === 'artifact-delete') return each((snap) => { snap.artifacts = snap.artifacts.filter((x) => x.id !== a.artifact) }), { ok: true }
  if (a.type === 'artifact-pin') return each((snap) => { snap.artifacts = snap.artifacts.map((x) => (x.id === a.artifact ? { ...x, pinned: a.on } : x)) }), { ok: true }
  if (a.type === 'artifact-rename') return each((snap) => { snap.artifacts = snap.artifacts.map((x) => (x.id === a.artifact ? { ...x, title: a.name } : x)) }), { ok: true }
  // an answer from an artifact's page or a Mark up note (web/plugins/artifacts/answers.ts): one that names "later" is
  // held for its agent, and asked after once 2 s have passed it has gone; one that names "lunch" doesn't go through
  if (a.type === 'artifact-say' || a.type === 'artifact-note') {
    const t = String(a.text ?? a.note ?? '')
    if (/lunch/i.test(t)) return { ok: false, error: "Couldn't reach mac-mini." }
    if (/later/i.test(t)) { const mark = (Date.now().toString(16) + 'a0a0a0a0').slice(0, 16); heldAt.set(mark, Date.now()); return { ok: true, to: 't9', held: true, said: "its agent is waiting on a question, and this goes to it once that's answered.", mark } }
    return { ok: true, to: 't9' }
  }
  if (a.type === 'artifact-held') return { ok: true, marks: Object.fromEntries((a.marks ?? []).map((m: string) => [m, heldAt.has(m) ? (Date.now() - heldAt.get(m)! > 2000 ? 'sent' : 'held') : 'lost'])) }
  if (a.type === 'react') { for (const c of Object.values(chats)) for (const m of c.messages) if (m.id === a.message && c.key === a.chat) { m.reactions = toggled(m.reactions ?? [], a.emoji); pushChat(c.key) } return { ok: true } }
  return { ok: true }
}

const PAGES: Record<string, string> = {
  'a-mock': `<h2>Your basket</h2><div class="r"><span>Garden gloves</span><span class="qty"><button id="m" aria-label="Fewer">−</button><b id="q">1</b><button id="p" aria-label="More">+</button></span></div><div class="r"><span>Total</span><b id="t">€12</b></div><button class="pay" id="pay">Pay now</button><p>A real page the agent made. You can use it here.</p><script>let q=1,paid=false;const u=()=>{document.getElementById('q').textContent=q;document.getElementById('t').textContent='€'+12*q;document.getElementById('pay').textContent=paid?'Paid':'Pay now'};m.onclick=()=>{q=Math.max(1,q-1);paid=false;u()};p.onclick=()=>{q++;paid=false;u()};pay.onclick=()=>{paid=!paid;u()}</script>`,
  // a long page with pictures beside its index.html: the panel shows all of it and scrolls to its end (SHEP-340)
  'a-picks': `<h2>Garden chair picks</h2><p>Five chairs under €200 that fit a small balcony, best first.</p><h2>The best matches</h2>${['Oak folding chair', 'Rattan lounger', 'Steel bistro chair', 'Teak deck chair', 'Rope swing seat'].map((t, i) => `<section class="pick"><h3>${i + 1}. ${t}</h3><img src="pic${(i % 4) + 1}.jpg" alt="${t}" width="640" height="400"><p>Folds flat, weatherproof, about €${120 + i * 15}. Delivery in a week.</p></section>`).join('')}<p>More: <a href="https://www.youtube.com/watch?v=dQw4w9WgXcQ">a video review</a> · <a href="#end">to the end</a> · <a href="../../../../?artifact=a-mock">the basket</a></p><p id="end">That's the whole list.</p>`,
  // a proof as long as a real one, ending in a reply box an agent wrote with a plain form (it would reload the frame,
  // or meet the service's read-only answer, if the link catcher let it go)
  'a-shop12': `<h2>Faster product search · Proof</h2><p>Search answers from the new index: results show in about 80 ms, down from 400.</p><div class="bar" style="width:100%"></div><p>Before · 400 ms</p><div class="bar g" style="width:20%"></div><p>After · 80 ms</p>${['Searching “gloves” on a phone', 'Searching “chair” with 2,000 products', 'A typo: “glvoes”'].map((t, i) => `<h3>${t}</h3><img src="pic${i + 1}.jpg" alt="${t}" width="640" height="400" style="display:block;width:100%;height:auto;border-radius:8px">`).join('')}<h3>Tests</h3><p>214 tests pass. 3 files changed.</p><h3>Not proven</h3><p>Search on the vm's shop, which has no index yet.</p><form method="post" onsubmit="parent.postMessage({ shepherdr: 'answer', text: this.r.value }, '*')"><textarea name="r" aria-label="Your reply" style="display:block;width:100%;box-sizing:border-box;min-height:60px"></textarea><button class="pay">Reply</button></form>`,
}
// every page says it can be light or dark and paints no background of its own, as many an agent's page does: the
// frame's colour shows under it (web/demo/artifact-check.ts measures its words in each look); its grey is the app's
// --muted in each
const page = (id: string) => `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>:root{color-scheme:light dark}body{margin:0;padding:16px;font:14px/20px system-ui,sans-serif}h2{font-size:18px;margin:0 0 12px}.r{display:flex;justify-content:space-between;align-items:center;min-height:40px;border-top:1px solid #8883}.qty{display:flex;align-items:center;gap:8px}.qty button{display:grid;place-items:center;width:32px;height:32px;border:0;border-radius:6px;background:transparent;color:CanvasText;font:inherit}.pay{width:100%;margin-top:12px;height:32px;padding:0 12px;border:0;border-radius:8px;background:CanvasText;color:Canvas;font:inherit;font-weight:500}.l{height:8px;border-radius:4px;background:#8884;margin:12px 0}.bar{height:6px;border-radius:3px;background:#8886}.bar.g{background:#15803d}p{color:#666;font-size:13px;line-height:18px}@media(prefers-color-scheme:dark){p{color:#a3a3a3}}.pick img{display:block;width:100%;height:auto;border-radius:8px}h3{font-size:16px;margin:24px 0 8px}@media(max-width:443px){body{font-size:16px;line-height:24px}.pay{height:40px}p{font-size:14px;line-height:20px}}</style>${PAGES[id] ?? `<h2>${artifacts.find((x) => x.id === id)?.title ?? id}</h2>${[92, 78, 85, 40, 88, 64].map((w) => `<div class="l" style="width:${w}%"></div>`).join('')}`}`

/** a stand-in for the live picture of an agent's browser: one still frame */
const shotFile = (key: string) => join(fileURLToPath(new URL('./shots/', import.meta.url)), key.includes('SHOP-17') ? 'login.jpg' : 'checkout.jpg')

/** a stand-in for the picture taken of a page when it is published */
function thumb(id: string, dark: boolean) {
  const [bg, ink, soft] = dark ? ['#1e1e1e', '#a3a3a3', '#3a3a3a'] : ['#f5f5f5', '#737373', '#dcdcdc']
  const bar = (y: number, w: number, c = soft, h = 6) => `<rect x="16" y="${y}" width="${w}" height="${h}" rx="3" fill="${c}"/>`
  const body = id === 'a-mock' ? bar(16, 150, ink, 10) + bar(38, 170) + bar(52, 110) + `<rect x="16" y="70" width="120" height="20" rx="5" fill="${dark ? '#fafafa' : '#0a0a0a'}"/>` : id === 'a-shop12' ? bar(20, 260) + bar(36, 84, '#15803d') : id === 'a-deck' ? `<rect x="64" y="70" width="190" height="10" rx="5" fill="${ink}"/><rect x="100" y="94" width="110" height="6" rx="3" fill="${soft}"/>` : bar(16, 150, ink, 10) + bar(38, 260) + bar(52, 170) + bar(66, 260) + bar(80, 110)
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200"><rect width="320" height="200" fill="${bg}"/>${body}</svg>`
}

const listening = Bun.serve<Sock['data'], never>({
  hostname: '127.0.0.1',
  port,
  async fetch(req, server) {
    const url = new URL(req.url)
    const path = url.pathname.replace(/^\/[\w-]+(?=\/api\/)/, '')
    if (path === '/api/screen') return server.upgrade(req, { data: { mode: 'normal', watch: [], screen: url.searchParams.get('key') ?? '' } as any }) ? undefined : new Response('no', { status: 400 })
    // how many times each stand-in terminal was resized (a check for pages trading sizes)
    if (path === '/demo/resizes') return Response.json(Object.fromEntries(termResizes))
    if (path === '/api/terminal') return server.upgrade(req, { data: { mode: 'normal', watch: [], term: url.searchParams.get('chat') ?? '' } as any }) ? undefined : new Response('no', { status: 400 })
    // the page's case, from its own request (its tab's tag, else this demo's cookie: keep-case.ts), never the last
    // page opened's
    const kase = caseOf(req, CASE)
    if (path === '/api/ws') {
      // which day to show: the page was opened with ?case=empty or ?case=down (kept in a cookie: the app rewrites its address)
      const app = `${req.headers.get('origin') ?? url.origin}${url.pathname.slice(0, -'api/ws'.length)}`
      // ?build=release|ahead|older: the build Settings › About names (builds.ts)
      const build = cookieOf(req, BUILD)
      return server.upgrade(req, { data: { mode: modeOf(kase), watch: [], app, build } }) ? undefined : new Response('no', { status: 400 })
    }
    if (path === '/demo/change' && req.method === 'POST') {
      const out = change((await req.json().catch(() => null)) as Record<string, any> | null)
      return typeof out === 'string' ? new Response(out, { status: 400 }) : Response.json(out)
    }
    if (path === '/api/screen/shot') return new Response(Bun.file(shotFile(url.searchParams.get('key') ?? '')), { headers: { 'content-type': 'image/jpeg', 'cache-control': 'no-store' } })
    // a background shell's last lines (chat/jobs.tsx)
    if (path === '/api/activity' && url.searchParams.get('what') === 'job') return Response.json({ output: `  VITE v6.0.0  ready in 412 ms\n\n  ➜  Local:   http://127.0.0.1:5173/\n  page reload src/checkout.css (${new Date().toLocaleTimeString()})` })
    // an MCP Apps view in a task's chat (plugins/mcp-apps): a stand-in view (view.html) in the real sandbox, and its
    // "Open as page": a server on the agent's machine that answers opens a stand-in page, one that doesn't says so
    if (path.startsWith(`/api/mcp-apps/${VIEW_ID}`)) {
      const what = path.slice(`/api/mcp-apps/${VIEW_ID}`.length)
      // SHEPHERDR_DEMO_VIEW=<a view's HTML> (its call's result beside it, <file>.result.json): a real server's view
      const real = process.env.SHEPHERDR_DEMO_VIEW
      const result = real ? JSON.parse(await Bun.file(`${real}.result.json`).text()) : { content: [{ type: 'text', text: 'Start' }] }
      if (what === '') return Response.json({ id: VIEW_ID, server: process.env.SHEPHERDR_DEMO_VIEW_SERVER ?? 'workbench', tool: 'show', args: JSON.parse(process.env.SHEPHERDR_DEMO_VIEW_ARGS ?? '{"view":"start"}'), state: 'done', result, view: { uri: 'ui://workbench/show', sha: 'demo', meta: process.env.SHEPHERDR_DEMO_VIEW_META ? JSON.parse(process.env.SHEPHERDR_DEMO_VIEW_META) : { prefersBorder: false } }, live: true, always: [] })
      if (what === '/html') return new Response(Bun.file(real ?? fileURLToPath(new URL('./view.html', import.meta.url))), { headers: { 'content-type': 'text/plain; charset=utf-8' } })
      if (what === '/sandbox') return new Response(sandboxPage(cspOf(undefined), ''), { headers: { 'content-type': 'text/html; charset=utf-8', 'content-security-policy': `sandbox allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox; ${cspOf(undefined)}` } })
      // SHEPHERDR_DEMO_DOOR=<its MCP server's address>: the view's own calls go there
      if (what === '/call' && process.env.SHEPHERDR_DEMO_DOOR) {
        const b = (await req.json()) as any
        const r = await fetch(process.env.SHEPHERDR_DEMO_DOOR, { method: 'POST', headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream', 'mcp-protocol-version': '2025-11-25' }, body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: b.method, params: b.params }) })
        const t = await r.text()
        const j = JSON.parse(t.startsWith('{') ? t : (t.split('\n').find((l) => l.startsWith('data:')) ?? 'data:{}').slice(5))
        return Response.json({ result: j.result, error: j.error })
      }
      if (what === '/page') {
        const l = loopbackLink(String(((await req.json().catch(() => ({}))) as any).url ?? ''))
        if (!l) return Response.json({ error: "Only a page on the agent's own machine (http://127.0.0.1:…) opens here." }, { status: 422 })
        // up when something answers there on this machine (a real Workbench on 4100, say), as the service checks
        const up = await fetch(`http://127.0.0.1:${l.port}/`, { redirect: 'manual', signal: AbortSignal.timeout(2000) }).then(() => true, () => false)
        if (!up) return Response.json({ error: notRunning({ machine: null, port: l.port }) }, { status: 422 })
        return Response.json({ url: `${url.origin}/demo/local-page${l.rest}` })
      }
    }
    if (path.startsWith('/demo/local-page')) return new Response('<!doctype html><meta name="viewport" content="width=device-width"><title>Workbench</title><h1 style="font:600 20px system-ui;margin:24px">Workbench · Waiting for you</h1>', { headers: { 'content-type': 'text/html' } })
    if (path === '/api/me') return Response.json({ login: 'sam', off: DEMO_OFF })
    // fork Needs you 4/6: a late tap on an alert says what came of it (here: each closed one was answered)
    if (path === '/api/outcome') return Response.json({ id: url.searchParams.get('action') ?? '', outcome: 'answered', at: Date.now(), what: 'Run the search migration now?', task: 'SHOP-12' })
    // the bell's list (fork #37): read on one page, read on all; and the devices that get alerts
    if (path === '/api/inbox/read') {
      const b = (await req.json().catch(() => ({}))) as { all?: boolean; ids?: string[] }
      each((snap) => { for (const x of snap.inbox ?? []) if (b.all || b.ids?.includes(x.id)) x.read = true })
      push()
      return Response.json({ ok: true, changed: true })
    }
    // a page that holds a push subscription (a real browser's, or a stub's) is on: its state, a test, and itself first
    if (path === '/api/push/state') return Response.json({ on: true, topics: ['needs', 'ready'], muted: [], devices: 3 })
    if (path === '/api/push/test') return Response.json({ ok: true, said: 'Sent. It should show in a few seconds.' })
    if (path === '/api/push/remove') removedDevices.add(String(((await req.clone().json().catch(() => ({}))) as { id?: string }).id ?? ''))
    if (path === '/api/push/devices' || path === '/api/push/remove') return Response.json({ devices: [
      ...(((await req.clone().json().catch(() => ({}))) as { endpoint?: string }).endpoint ? [{ id: 'd0', device: req.headers.get('user-agent') ?? '', at: Date.now() - 3 * 86400_000, seen: Date.now(), last: { at: Date.now() - 20 * 60_000, status: 201 }, topics: ['needs', 'ready'], mine: true }] : []),
      { id: 'd1', device: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1', at: Date.now() - 20 * 86400_000, seen: Date.now() - 3600_000, last: { at: Date.now() - 5 * 60_000, status: 201 }, topics: ['needs', 'ready'] },
      { id: 'd2', device: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36', at: Date.now() - 9 * 86400_000, seen: Date.now() - 2 * 60_000, last: { at: Date.now() - 2 * 86400_000, status: 201 }, topics: ['needs', 'ready', 'done'] },
      // an old laptop, last seen weeks ago: the one to remove
      { id: 'd3', device: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0', at: Date.now() - 60 * 86400_000, seen: Date.now() - 23 * 86400_000, last: { at: Date.now() - 3 * 3600_000, status: 201 }, topics: ['needs', 'ready'] },
    ].filter((d) => !removedDevices.has(d.id)) })
    // the # list's spaces (service/main.ts reachOf): every space but Everything, this machine's and the others'
    // the / list's commands (service/main.ts, core/slash.js): Claude Code's, and one of the person's own
    if (path === '/api/commands') return Response.json({ commands: commandList('claude', [{ name: 'ship', about: 'Commit, push and open a pull request' }]) })
    if (path === '/api/reach') return Response.json({ from: state.normal.host, checked: Date.now(), spaces: reachable(demoReach(state.normal), demoKnown(state.normal)) })
    // the Diff viewer's Changes pane: a task's changes against main, or a space's folder's not committed yet
    if (path === '/api/worktree') {
      const task = url.searchParams.get('task'), what = url.searchParams.get('what'), file = url.searchParams.get('path') ?? ''
      const files: [string, number, number, string?][] = task === 'SHOP-12' ? [['src/search/index.ts', 42, 17], ['src/search/cache.ts', 58, 0, 'added'], ['test/search.test.ts', 31, 2], ['docs/old-search.md', 0, 24, 'deleted']]
        : task ? [['src/checkout/Button.tsx', 6, 2]] : [['notes/todo.md', 2, 1]]
      if (what === 'diff') return Response.json({ base: task ? 'main' : 'its last commit', against: task ? 'main' : null, files: files.map(([p, add, del, st]) => ({ path: p, status: st ?? 'modified', add, del })), add: 0, del: 0 })
      if (what === 'patch') return Response.json({ path: file, text: `diff --git a/${file} b/${file}\nindex 1a2b3c4..5d6e7f8 100644\n--- a/${file}\n+++ b/${file}\n@@ -12,9 +12,14 @@ export function search(query: string) {\n   const words = query.trim().toLowerCase().split(/\\s+/)\n-  const all = products.filter((p) => words.every((w) => p.name.toLowerCase().includes(w)))\n-  return all.slice(0, 20)\n+  const hit = cache.get(query)\n+  if (hit) return hit\n+  // one pass over the index instead of every product's name\n+  const ids = words.map((w) => index.get(w) ?? new Set<number>())\n+  const found = [...ids[0]].filter((id) => ids.every((s) => s.has(id))).slice(0, 20)\n+  cache.set(query, found)\n+  return found\n }\n \n export function clear() {\n@@ -40,3 +45,4 @@ export function clear() {\n   products.length = 0\n+  cache.clear()\n }\n` })
      return Response.json({ error: 'Ask for diff or patch.' })
    }
    // the Files pane (service/files.ts): shop's folder as a small tree, notes an empty folder, and blog's machine
    // refusing to list it, so the empty and try-again states can be seen; ?case=slowfiles answers after 4 s (loading)
    if (path === '/api/files') {
      const space = url.searchParams.get('space') ?? '', what = url.searchParams.get('what'), file = url.searchParams.get('path') ?? ''
      if (kase === 'slowfiles') await Bun.sleep(4000)
      if (space.endsWith(':blog')) return Response.json({ error: "The folder couldn't be read on mac-mini." })
      const tree: Record<string, [string, 'dir' | 'file', number?][]> = space.endsWith(':notes') ? { '': [] } : {
        '': [['src', 'dir'], ['test', 'dir'], ['docs', 'dir'], ['package.json', 'file', 812], ['README.md', 'file', 2310]],
        src: [['search', 'dir'], ['checkout.ts', 'file', 4120], ['logo.png', 'file', 18400]],
        'src/search': [['index.ts', 'file', 3010], ['cache.ts', 'file', 1460]],
        test: [['search.test.ts', 'file', 2200]],
        docs: [],
      }
      if (what === 'ls') return tree[file] ? Response.json({ entries: tree[file]!.map(([name, kind, size]) => ({ name, kind, ...(size != null ? { size } : {}) })) }) : Response.json({ error: 'That folder is gone.' })
      if (what === 'read') return Response.json({ size: 812, text: file.endsWith('.json') ? '{\n  "name": "shop",\n  "private": true,\n  "scripts": { "dev": "vite", "test": "vitest" }\n}\n' : `# ${file}\n\nA fictional file in the demo.\n` })
      return Response.json({ error: 'Ask for ls or read.' })
    }
    // New space's folder list, as the service answers (a machine that can't be reached: its error, 400)
    if (path === '/api/newspace') {
      const m = url.searchParams.get('machine') ?? 'mac-mini'
      const info = newSpaceInfo(m, kase === 'down')
      return info ? Response.json(info) : Response.json({ error: `Couldn't reach ${m}. Try New space again once it's connected.` }, { status: 400 })
    }
    if (path === '/api/folders') return Response.json(foldersOf(url.searchParams.get('machine') ?? 'mac-mini', url.searchParams.get('path') ?? '~'))
    if (path === '/api/action') {
      const body = (await req.json()) as Record<string, any>
      // ?case=fail (#94, slice 7): every action answers with an error (FAILED); the Feedback page's own calls still
      // work, so its Report can be followed to the page
      if (kase === 'fail' && body.type === 'send') return new Response(FAILED_SEND, { status: 400 })
      if (kase === 'fail' && body.type !== 'feedback') return Response.json({ ok: false, error: FAILED })
      // a machine that can't be reached answers a vision check only after shepherdr-task's wait, so "Checking…" shows first
      if (body.type === 'vision' && typeof body.repo === 'string' && body.repo.startsWith('vm:')) await Bun.sleep(2500)
      // ?case=dialog (task "Messages held while a dialog is open"): its agent's own dialog is open, so a send waits, not
      // delivered, since when (the service's answer: core/send.js sendTyped read its screen first)
      if (kase === 'dialog' && body.type === 'send' && !body.hold) {
        dialogs.set(body.cid, dialogs.get(body.cid) ?? Date.now())
        return Response.json({ ok: true, waiting: true, waitsFor: 'answer', dialogSince: dialogs.get(body.cid) })
      }
      if (kase === 'dialog' && body.type === 'send-state' && dialogs.has(body.cid)) return Response.json({ ok: true, state: 'waiting', waitsFor: 'answer', dialogSince: dialogs.get(body.cid) })
      const out = (action(body) ?? { ok: true }) as Record<string, unknown>
      // a refusal as the service gives it: its words, plain, with its status
      return typeof out.status === 'number' && typeof out.text === 'string' ? new Response(out.text, { status: out.status }) : Response.json(out)
    }
    if (path === '/api/upload') {
      const f = (await req.formData()).get('file') as File | null
      const name = (f?.name || 'file').replace(/[^\w.-]/g, '_')
      if (f) uploaded.set(`/tmp/demo/${++n}-${name}`, f)
      return Response.json({ path: `/tmp/demo/${n}-${name}`, name })
    }
    // a file you sent, at its own address (only what was sent to this demo)
    // a picture you sent in the fictional chat (#56)
    if (path === '/api/file' && url.searchParams.get('path') === '/demo/sent-checkout.jpg') return new Response(Bun.file(shotFile('')), { headers: { 'content-type': 'image/jpeg' } })
    if (path === '/api/file' && uploaded.has(url.searchParams.get('path') ?? '')) return new Response(uploaded.get(url.searchParams.get('path')!)!)
    const m = /^\/api\/artifacts\/([^/]+)\/(page|thumb)/.exec(path)
    // a picture beside a page's index.html
    const pic = /^\/api\/artifacts\/[^/]+\/page\/pic(\d)\.jpg$/.exec(path)
    if (pic) return new Response(Bun.file(shotFile(Number(pic[1]) % 2 ? 'SHOP-17' : '')), { headers: { 'content-type': 'image/jpeg' } })
    // ?case=nopics: no page has its picture (a machine with no browser): each tile shows its first lines instead
    if (m?.[2] === 'thumb' && kase === 'nopics') return new Response('no picture', { status: 404, headers: { 'cache-control': 'no-store' } })
    if (m?.[2] === 'thumb') return new Response(thumb(decodeURIComponent(m[1]!), url.searchParams.has('dark')), { headers: { 'content-type': 'image/svg+xml', 'cache-control': 'no-store' } })
    // the page is read only, as the service serves it
    if (m?.[2] === 'page' && req.method !== 'GET' && req.method !== 'HEAD') return new Response('read only', { status: 405, headers: { 'content-security-policy': 'sandbox allow-scripts allow-forms' } })
    if (m) return new Response(withLinks(page(decodeURIComponent(m[1]!))), { headers: { 'content-type': 'text/html; charset=utf-8', 'content-security-policy': "sandbox allow-scripts allow-forms" } })
    if (path.startsWith('/api/')) return new Response('{}', { status: 404, headers: { 'content-type': 'application/json' } })
    // ?case=design (#996): the design pass's prototypes, not the app (design/serve.ts)
    const proto = await design(url)
    if (proto) return proto
    // The fictional day starts over when the demo is reloaded.
    if (req.headers.get('sec-fetch-dest') === 'document' || (req.headers.get('accept') ?? '').includes('text/html')) { resetDemo(); push() }
    // under any path (tailscale serve --set-path /name): the file as asked, else without its first part
    for (const p of [url.pathname, url.pathname.replace(/^\/[\w-]+(?=\/)/, '')]) {
      const f = Bun.file(join(dist, p.endsWith('/') ? `${p}index.html` : p))
      if (!(await f.exists())) continue
      // the page itself says which day the demo shows
      if (!p.endsWith('/')) return new Response(f)
      const cookies = new Headers([['set-cookie', `${CASE}=${url.searchParams.get('case') ?? 'normal'}; Path=/; SameSite=Lax`], ['set-cookie', `${BUILD}=${demoBuild(url.searchParams.get('build') ?? '') ?? 'none'}; Path=/; SameSite=Lax`]])
      const build = demoBuild(url.searchParams.get('build') ?? '')
      cookies.set('content-type', 'text/html; charset=utf-8')
      // a plain reload keeps the day the tab was opened with (keep-case.ts)
      const html = keepCase(await f.text(), CASE)
      return new Response(build ? demoBuilds(build, html).page : html, { headers: cookies })
    }
    return new Response(keepCase(await Bun.file(join(dist, 'index.html')).text(), CASE), { headers: { 'content-type': 'text/html; charset=utf-8' } })
  },
  websocket: {
    async open(ws) {
      const key = (ws.data as any).screen as string | undefined
      if (key !== undefined) {
        const known = state.normal.screens?.[key]
        ws.send(JSON.stringify({ type: 'state', driver: 'agent', url: known?.b?.url ?? '', title: '', connected: true, viewport: { w: 1280, h: 800 } }))
        if (known?.b) ws.send(JSON.stringify({ type: 'frame', data: Buffer.from(await Bun.file(shotFile(key)).arrayBuffer()).toString('base64'), metadata: { deviceWidth: 1280, deviceHeight: 800 } }))
        return
      }
      socks.add(ws as unknown as Sock)
      ws.send(JSON.stringify({ type: 'snapshot', snapshot: served(state[ws.data.mode]) }))
      const build = demoBuild(ws.data.build)
      if (build) ws.send(demoBuilds(build, await Bun.file(join(dist, 'index.html')).text()).served)
    },
    message(ws, raw) {
      if ((ws.data as any).screen !== undefined) return
      if ((ws.data as any).term !== undefined) {
        // a stand-in terminal: it shows a prompt and echoes what is typed; nothing runs
        const m = JSON.parse(String(raw)) as { type: string; id: number; text?: string; keys?: string[] }
        const say = (t: string) => ws.send(new TextEncoder().encode(t))
        const term = (ws.data as any).term as string
        if (m.type === 'open') {
          termPages.set(term, (termPages.get(term) ?? new Set()).add(ws))
          const at = termSizes.get(term) ?? { cols: 100, rows: 12 }
          ws.send(JSON.stringify({ type: 'size', ...at })); say(TERM_LINKS + 'sam@mac-mini shop % ')
        }
        // a page asks for its pane's size: the terminal takes it, and every page showing it is told, as herdr-core does
        else if (m.type === 'resize' && m.cols && m.rows) {
          termSizes.set(term, { cols: m.cols, rows: m.rows })
          termResizes.set(term, (termResizes.get(term) ?? 0) + 1)
          for (const p of termPages.get(term) ?? []) p.send(JSON.stringify({ type: 'size', cols: m.cols, rows: m.rows }))
        }
        else if (m.type === 'text') say(m.text ?? '')
        else if (m.type === 'keys' && m.keys?.includes('enter')) say("\r\n(this demo doesn't run commands)\r\nsam@mac-mini shop % ")
        // Ctrl+D ends the shell: the page closes the terminal, as the service tells it for a real one
        else if (m.type === 'keys' && m.keys?.includes('ctrl+d')) { ws.send(JSON.stringify({ type: 'ended' })); return }
        ws.send(JSON.stringify({ type: 'ack', id: m.id }))
        return
      }
      const msg = JSON.parse(String(raw)) as { type: string; chats?: string[] }
      if (msg.type === 'ping') return void ws.send(JSON.stringify({ type: 'pong' }))
      if (msg.type !== 'watch') return
      ws.data.watch = msg.chats ?? []
      for (const key of ws.data.watch) ws.send(JSON.stringify({ type: 'chat', chat: chatFor(ws as unknown as Sock, key) }))
    },
    close(ws) {
      termPages.get((ws.data as any).term)?.delete(ws)
      socks.delete(ws as unknown as Sock)
    },
  },
})
// the stand-in terminals' sizes and the pages showing each
const termSizes = new Map<string, { cols: number; rows: number }>()
const termPages = new Map<string, Set<{ send(d: string): unknown }>>()
const termResizes = new Map<string, number>()
/** what the stand-in terminal shows first: links of each kind, a sign-in address broken over three lines at its 100
 *  columns as Claude Code does, one the program marks (OSC 8) and a file: one that is only copied */
const SIGN_IN = 'https://claude.ai/oauth/authorize?code=true&client_id=9d1c250a-e61b-44d9-88ed-5944d1962f5e&response_type=code&redirect_uri=https%3A%2F%2Fconsole.anthropic.com%2Foauth%2Fcode%2Fcallback&scope=org%3Acreate_api_key+user%3Aprofile&state=Zx9_-kq'
const osc8 = (url: string, text: string) => `\x1b]8;;${url}\x07${text}\x1b]8;;\x07`
const TERM_LINKS = [
  'Browser didn\'t open? Use the url below to sign in:',
  ...(SIGN_IN.match(/.{1,100}/g) ?? []),
  '',
  `Docs (see https://example.com/docs/getting-started).  ${osc8('https://example.com/changelog', 'What\'s new')}  ${osc8('file:///home/sam/shop/notes.md', 'notes.md')}`,
  '',
].join('\r\n')
// the port it really has: 0 asks for a free one (shots.ts reads this line). Its cookies are named by it
// (dmalis/shepherdr#466): a browser keeps cookies by host, so two demos on one host would share them
CASE = caseCookie(listening.port)
BUILD = `demo-build-${listening.port}`
console.log(`demo on http://127.0.0.1:${listening.port}/`)
void config
