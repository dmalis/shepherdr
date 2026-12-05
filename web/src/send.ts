// Sending a message: it shows in the chat the moment you send it (the outbox), waits while Shepherdr is out of reach,
// and keeps its words when it did not go through. Files go up as they are attached; a message waits for its files, and
// for the ones sent before it in its chat. dmalis/shepherdr#598: it is asked of Shepherdr once, by its one id. One
// never asked is not delivered, with Send again (the same id); one that may have gone in without an answer is not yet
// confirmed and is never sent again by this screen.
import type { ReplyQuote } from '@shared/types.ts'
import { act, getState, holdReload, notice, setOutbox, setUI, type Outgoing } from './kernel.ts'
import { anchorOf, priorOf, reasonOf, SEND_TIMEOUT, unsure, WAITS } from './outbox.ts'
import { backoff, GIVE_UP, HttpError, nap, postFile, retrying } from './uploads.ts'
import { dropFile, fileOf, keepFile, sweepFiles, uploadedFile } from './draft.ts'
import { sentFelt } from './feel.ts'

/** an id of the screen's own (randomUUID needs https, and a tailnet link may be plain http) */
const newCid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`

/** up to 25 MB each */
export const MAX_FILE = 25 * 1024 * 1024

const uploads = new Map<string, Promise<string>>()
const gates = new Map<string, Promise<void>>()

/** what this screen still has of a file it put in a box: the file itself, a link to it for its picture and, once
 *  read, the picture's size (so a sent copy keeps its box before the picture has drawn) */
const local = new Map<string, { file: File; url: string; w?: number; h?: number }>()
/** the box file an uploaded path came from: the delivered message names only the path, and finds the same copy */
const fromPath = new Map<string, string>()
export const localOf = (id: string | undefined, path?: string) => (id ? local.get(id) : undefined) ?? (path ? local.get(fromPath.get(path) ?? '') : undefined)

const setBox = (key: string, fn: (fs: UIFile[]) => UIFile[]) => setUI((ui) => ({ files: { ...ui.files, [key]: fn(ui.files[key] ?? []) } }))
type UIFile = ReturnType<typeof getState>['ui']['files'][string][number]

function upload(key: string, chat: string, id: string, f: File) {
  const up = retrying(() => postFile(chat, f), Date.now())
  uploads.set(id, up)
  up.then(
    (path) => {
      fromPath.set(path, id)
      const boxed = (getState().ui.files[key] ?? []).some((x) => x.id === id)
      setBox(key, (fs) => fs.map((x) => (x.id === id ? { ...x, path, failed: undefined } : x)))
      // its draft keeps the upload from now on: the bytes kept for a reload go once that is written (draft.ts). One
      // already sent keeps them until its send has the path (deliver)
      if (boxed) uploadedFile(id)
    },
    (e) => {
      // it stays in the box and says so on its tile: a tap tries again, its x takes it out
      uploads.delete(id)
      setBox(key, (fs) => fs.map((x) => (x.id === id ? { ...x, failed: reasonOf(e) || 'It did not go up' } : x)))
    },
  )
}

/** put files in a message box: each shows as a thumbnail at once and goes up meanwhile */
export function attach(key: string, chat: string, files: File[]) {
  for (const f of files) {
    if (f.size > MAX_FILE) {
      notice(`${f.name} is over 25 MB.`, { tone: 'error' })
      continue
    }
    const id = newCid()
    let url = ''
    try {
      url = URL.createObjectURL(f)
    } catch {
      /* no object links here: its tile waits for the upload */
    }
    hold(id, f, url)
    // its bytes wait for a reload until its upload is done (draft.ts)
    void keepFile(id, f)
    // added again: the one a reload lost by this name goes (fork #149)
    setBox(key, (fs) => [...fs.filter((x) => !(x.lost && x.name === f.name)), { name: f.name, id }])
    upload(key, chat, id, f)
  }
}

/** this screen's own copy of a file: its picture's link and, once read, its size */
function hold(id: string, f: File, url: string) {
  const l: { file: File; url: string; w?: number; h?: number } = { file: f, url }
  local.set(id, l)
  if (url && f.type.startsWith('image/') && typeof Image === 'function') {
    const img = new Image()
    img.onload = () => {
      l.w = img.naturalWidth
      l.h = img.naturalHeight
    }
    img.src = url
  }
}
const linkOf = (f: File) => {
  try {
    return URL.createObjectURL(f)
  } catch {
    return ''
  }
}

/** after a reload, each box's files whose upload wasn't done come back from their kept bytes: one on its way goes up
 *  again, a failed one waits for Try again, and one whose bytes are gone says so on its tile (fork #149) */
export async function restoreFiles() {
  const boxes = getState().ui.files
  const mark = (key: string, id: string, p: Partial<UIFile>) => setBox(key, (fs) => fs.map((x) => (x.id === id ? { ...x, ...p } : x)))
  await Promise.all(
    Object.entries(boxes).flatMap(([key, fs]) =>
      fs.map(async (f) => {
        if (f.path || f.lost || !f.id || local.has(f.id)) return
        const file = await fileOf(f.id)
        if (!file) return mark(key, f.id, { lost: true, failed: undefined })
        hold(f.id, file, linkOf(file))
        if (!f.failed) upload(key, key, f.id, file)
      }),
    ),
  )
}

/** try a failed upload again */
export function reupload(key: string, chat: string, id: string) {
  const l = local.get(id)
  if (!l) return
  setBox(key, (fs) => fs.map((x) => (x.id === id ? { ...x, failed: undefined } : x)))
  upload(key, chat, id, l.file)
}

export function detach(key: string, index: number) {
  const gone = getState().ui.files[key]?.[index]
  if (gone?.id) {
    const l = local.get(gone.id)
    if (l?.url) URL.revokeObjectURL(l.url)
    local.delete(gone.id)
    uploads.delete(gone.id)
    dropFile(gone.id)
  }
  setBox(key, (fs) => fs.filter((_, i) => i !== index))
}

/** what the server is asked: the message, by its id (asked again, the same id gets the same answer) */
const sendOf = (o: Outgoing) => ({ type: 'send', chat: o.chat, text: o.text, attachments: o.files.map((f) => f.path), cid: o.cid, ...(o.reply?.task ? { replyTask: o.reply.task } : { reply: o.reply?.id }), human: true, ...(o.hold ? { hold: true } : {}), ...(o.how ? { how: o.how } : {}) })

/** a send's answer: it went in (or waits its turn, or for an answer) */
type Answer = { ok?: boolean; error?: string; waiting?: boolean; waitsFor?: Outgoing['waitsFor']; at?: number; dialogSince?: number; notSent?: boolean }
/** dmalis/shepherdr#598: only an answer that plainly says yes (`ok: true`) is sent. A no in its body, an answer that
 *  can't be read and any HTTP error leave it not yet confirmed: the service may have sent it before it said so */
function unsureWhy(r: Answer | undefined): string | null {
  const unread = "Shepherdr's answer couldn't be read."
  if (!r || typeof r !== 'object' || Array.isArray(r)) return unread
  if (r.ok === false) return wordsOf(r.error) || "Shepherdr said it didn't go in."
  if (r.ok !== true) return unread
  // a yes whose fields are not what a send answers is not a yes
  if (r.waiting !== undefined && typeof r.waiting !== 'boolean') return unread
  if (r.waiting && r.waitsFor !== undefined && !WAITS.has(r.waitsFor)) return unread
  if (r.at !== undefined && typeof r.at !== 'number') return unread
  return null
}
/** the server's words, when they are words */
const wordsOf = (v: unknown) => (typeof v === 'string' ? v.trim() : '')

/** the live link to Shepherdr is up: a send waits for it before it goes (never one that may have gone, asked again).
 *  -> false once GIVE_UP has passed since `since` */
async function linked(since: number, onWait: (waiting: boolean) => void): Promise<boolean> {
  for (let n = 0; getState().ui.offline; n++) {
    if (Date.now() - since > GIVE_UP) return false
    onWait(true)
    await nap(backoff(n))
  }
  onWait(false)
  return true
}

async function deliver(cid: string, pending: Promise<string>[]) {
  const first = getState().outbox.find((x) => x.cid === cid)
  // only one Shepherdr was never asked to send: one that may have gone is never sent again (dmalis/shepherdr#598)
  if (!first || first.state !== 'sending' || first.dispatch !== 'none' || gates.has(cid)) return
  let opened!: () => void
  const mine = new Promise<void>((r) => (opened = r))
  const before = getState()
    .outbox.filter((x) => x.chat === first.chat && x.cid !== cid && x.state === 'sending' && x.at <= first.at)
    .map((x) => gates.get(x.cid))
    .filter(Boolean)
  gates.set(cid, mine)
  const patch = (p: (x: Outgoing) => Partial<Outgoing>) => setOutbox((all) => all.map((x) => (x.cid === cid && x.state === 'sending' ? { ...x, ...p(x) } : x)))
  // not delivered: Shepherdr was never asked, so Send again sends it, by the same id
  const notDelivered = (why: string) => {
    setOutbox((all) => all.map((x) => (x.cid === cid && x.state === 'sending' && x.dispatch === 'none' ? { ...x, state: 'failed', error: why, offline: undefined } : x)))
    void act({ type: 'analytics', do: 'event', event: 'message.failed', fields: { chat: first.chat } }).catch(() => undefined)
  }
  let files: Outgoing['files']
  try {
    // fork #149: each upload's path is kept in the outbox as it lands, and only then are its kept bytes let go, so a
    // reload while another file is still going up loses neither
    const paths = await Promise.all(
      pending.map((p, i) =>
        p.then((path) => {
          const id = first.files[i]?.id
          if (path && !first.files[i]?.path) {
            const kept = patch((x) => ({ files: x.files.map((f, j) => (j === i ? { ...f, path } : f)) }))
            if (kept && id) dropFile(id)
          }
          return path
        }),
      ),
    )
    files = first.files.map((f, i) => ({ ...f, path: paths[i] ?? f.path }))
    await Promise.all(before)
    if (!(await linked(first.at, (offline) => patch((x) => (!!x.offline === offline ? {} : { offline: offline || undefined }))))) throw new Error("Couldn't reach Shepherdr.")
  } catch (e) {
    // its files didn't go up, or Shepherdr stayed out of reach: it was never asked to send it
    notDelivered(reasonOf(e))
    gates.delete(cid)
    opened()
    return
  }
  // dmalis/shepherdr#598: from here it may go in, so the outbox keeps that first: a reload, another try or a lost answer
  // then shows it not yet confirmed and never sends it again. Storage that can't keep it: it is not sent
  const now = getState().outbox.find((x) => x.cid === cid)
  const asked = now?.state === 'sending' && now.dispatch === 'none' && setOutbox((all) => all.map((x) => (x.cid === cid ? { ...x, dispatch: 'maybe', files } : x)))
  if (!asked) {
    if (now?.state === 'sending' && now.dispatch === 'none') {
      setOutbox((all) => all.map((x) => (x.cid === cid ? { ...x, dispatch: 'none' } : x)))
      notDelivered("The browser couldn't save it, so it wasn't sent.")
    }
    gates.delete(cid)
    opened()
    return
  }
  // one try: an answer lost on the way leaves it not yet confirmed (a reload now would cut it off on its way)
  const release = holdReload()
  let why: string | null
  let r: Answer | undefined
  try {
    r = await act<Answer>(sendOf({ ...now, files }), AbortSignal.timeout(SEND_TIMEOUT))
    why = unsureWhy(r)
  } catch (e) {
    why = reasonOf(e)
  } finally {
    release()
    gates.delete(cid)
    opened()
  }
  // its own answer settles it, even after the clock called it not yet confirmed (outbox.ts expire)
  const mineNow = (x: Outgoing) => x.cid === cid && (x.state === 'sending' || x.state === 'unsure') && x.dispatch === 'maybe'
  // layer 12c: Shepherdr refused it before anything was typed (its record was refused): not delivered, with Send again
  // under the same id. Only this plain no: any other no, or an answer lost, stays not yet confirmed (#598)
  if (r?.ok === false && r.notSent === true) {
    setOutbox((all) => all.map((x) => (mineNow(x) ? { ...x, state: 'failed', dispatch: 'none', error: wordsOf(r!.error) || "Shepherdr didn't send it.", offline: undefined } : x)))
    void act({ type: 'analytics', do: 'event', event: 'message.failed', fields: { chat: first.chat } }).catch(() => undefined)
    return
  }
  if (why !== null) {
    setOutbox((all) => all.map((x) => (mineNow(x) && x.state === 'sending' ? unsure(x, why!) : x)))
    void act({ type: 'analytics', do: 'event', event: 'message.failed', fields: { chat: first.chat } }).catch(() => undefined)
    return
  }
  const serverAt = typeof r?.at === 'number' ? r.at : undefined
  setOutbox((all) => all.map((x) => (mineNow(x) ? { ...x, state: 'sent', error: undefined, offline: undefined, serverAt, ...(x.queued || x.wentAt ? {} : { waiting: r?.waiting || undefined, waitsFor: (r?.waiting && r.waitsFor) || undefined, dialogSince: (r?.waiting && typeof r.dialogSince === 'number' && r.dialogSince) || undefined }) } : x)))
}

/** Send what a box holds: its words, its files and the message it replies to. `hold`: the agent is working, so it
 *  waits its turn and is delivered when the agent is free. `quote`: what a message sent alone replies to (a tapped
 *  suggested reply: the message it came with, dmalis/shepherdr#51). */
export function send(key: string, chat: string, text: string, hold = false, alone = false, how?: 'typed' | 'dictated' | 'bubble', quote?: ReplyQuote & { id: string }): Posted | undefined {
  const s = getState()
  // one that failed to go up stays out of it (its tile said so). Alone (a suggested reply tapped): only the text, the
  // box's files and quoted reply stay where they are for the draft
  const boxed = alone ? [] : (s.ui.files[key] ?? []).filter((f) => !f.failed && !f.lost)
  const reply = alone ? quote : (s.ui.reply[key] as (ReplyQuote & { id: string }) | undefined)
  if (!text.trim() && !boxed.length) return
  const cid = newCid()
  const pending = boxed.map((f) => (f.path ? Promise.resolve(f.path) : (uploads.get(f.id ?? '') ?? Promise.reject(new Error('The file is gone.')))))
  const out: Outgoing = {
    cid,
    chat,
    text: text.trim(),
    files: boxed.map((f) => ({ name: f.name, path: f.path ?? '', ...(f.id ? { id: f.id } : {}) })),
    reply,
    at: Date.now(),
    prior: priorOf(s.chats[chat]),
    after: anchorOf(s.chats[chat]),
    before: s.outbox.filter((x) => x.chat === chat).map((x) => x.cid),
    state: 'sending',
    // not asked yet: until it is, a reload goes on with it and a failure is plainly not delivered (dmalis/shepherdr#598)
    dispatch: 'none',
    ...(hold ? { hold: true } : {}),
    // personal analytics: how it was written (typed, dictated or a suggested reply's bubble), never what
    how: how ?? (alone ? 'bubble' : 'typed'),
  }
  // dmalis/shepherdr#598: a message the outbox can't keep is never sent: after a reload nothing could show what became
  // of it. It stays in the box (a suggested reply stays a bubble), and that is said
  if (!setOutbox((all) => [...all, out])) {
    setOutbox((all) => all.filter((x) => x.cid !== cid))
    notice(alone ? "The browser couldn't save that reply, so it wasn't sent." : "The browser couldn't save your message, so it wasn't sent. It's still in the box.", { tone: 'error' })
    return
  }
  // your send went into the outbox: a tap and, with sounds on, a quiet tick (fork #196). A Retry or one going on
  // after a reload is silent
  sentFelt(cid)
  // fork #149: the box lets go of what was sent once the outbox keeps it. A file that failed to go up or that a reload
  // lost stays, with its Try again or its words
  if (!alone) {
    const sent = new Set(boxed.map((f) => f.id))
    setUI((ui) => {
      const left = (ui.files[key] ?? []).filter((f) => !sent.has(f.id))
      const { [key]: _f, ...files } = ui.files
      const { [key]: _r, ...replies } = ui.reply
      return { files: left.length ? { ...files, [key]: left } : files, reply: ui.reply[key]?.id === reply?.id ? replies : ui.reply }
    })
  }
  void deliver(cid, pending)
  return { cid, kept: true }
}

/** a send made: its id, and that the outbox kept it (one it can't keep is not sent: send gives nothing back) */
export type Posted = { cid: string; kept: boolean }

/** Send again on one not delivered (Shepherdr was never asked to send it): the same message, by the same id, moved
 *  down to the end like a new one. One that may have gone in (not yet confirmed) is never sent again (dmalis/shepherdr#598) */
export function retry(cid: string) {
  const s = getState()
  const o = s.outbox.find((x) => x.cid === cid)
  if (!o || o.state !== 'failed' || o.dispatch !== 'none' || gates.has(cid)) return
  const again: Outgoing = { ...o, state: 'sending', error: undefined, offline: undefined, at: Date.now(), prior: priorOf(s.chats[o.chat]), after: anchorOf(s.chats[o.chat]), before: s.outbox.filter((x) => x.chat === o.chat && x.cid !== cid).map((x) => x.cid) }
  setOutbox((all) => all.map((x) => (x.cid === cid ? again : x)))
  // fork #149: one whose files never went up (a reload cut them off) takes them from their kept bytes
  resume(again)
}

export const dropOut = (cid: string) => setOutbox((all) => all.filter((x) => x.cid !== cid))

/** a reload (or the phone dropping the page) cut these off before Shepherdr was asked to send them: they go on, with
 *  the same id. One it may have been asked already is not yet confirmed (outbox.ts fromSaved), never sent again. */
export function resumeSending() {
  for (const o of getState().outbox) {
    if (o.state !== 'sending' || o.dispatch !== 'none' || gates.has(o.cid)) continue
    resume(o)
  }
}
/** fork #149: one whose files were still going up goes on from their kept bytes (draft.ts), or this screen's own copy
 *  (a Retry); its place in line is taken at once, before they are read */
function resume(o: Outgoing) {
  const pending = o.files.map(async (f) => {
    if (f.path) return f.path
    const file = (f.id && local.get(f.id)?.file) || (f.id ? await fileOf(f.id) : null)
    if (!file) throw new Error(`${f.name} wasn't kept when the page reloaded.`)
    hold(f.id!, file, linkOf(file))
    const path = await retrying(() => postFile(o.chat, file), Date.now())
    fromPath.set(path, f.id!)
    return path
  })
  void deliver(o.cid, pending)
}
/** the kept bytes no box and no send names any more go */
export function sweepKept() {
  const s = getState()
  const live = new Set<string>()
  for (const fs of Object.values(s.ui.files)) for (const f of fs) if (f.id && !f.path) live.add(f.id)
  for (const o of s.outbox) for (const f of o.files) if (f.id && !f.path) live.add(f.id)
  return sweepFiles(live)
}
if (typeof window !== 'undefined')
  setTimeout(() => {
    resumeSending()
    void restoreFiles().then(sweepKept)
  }, 0)

/** dmalis/shepherdr#59: ones waiting for their agent's answer are asked about now and then, by their id: still waiting,
 *  or went in (it then shows in the chat like any sent message, timed from now). Failed, unknown to the server (a
 *  restart lost it) or the server's own no: not yet confirmed, and never sent again (dmalis/shepherdr#598). Going in
 *  right now (sending) is still waiting. One not yet confirmed only because the server didn't know it is asked about
 *  again for an hour (what went in is kept there that long), and is sent once the server says it went in
 *  (dmalis/shepherdr#671). Asking never sends anything itself. A failed ask changes nothing; the next one tries again. */
export async function recheckWaiting() {
  const now = Date.now()
  // one an older page doubted for the same reason, kept without its time: asked about again from now on
  if (getState().outbox.some((o) => o.state === 'unsure' && !o.askAgain && o.error === LOST)) setOutbox((all) => all.map((x) => (x.state === 'unsure' && !x.askAgain && x.error === LOST ? { ...x, askAgain: now } : x)))
  for (const o of getState().outbox) {
    // (a new Assistant's first message held until it is ready, layer 7: asked about the same way)
    const waits = o.state === 'sent' && o.waiting && (o.waitsFor === 'answer' || o.waitsFor === 'start')
    const doubted = o.state === 'unsure' && !!o.askAgain && now - o.askAgain < ASK_AGAIN
    if (!(waits || doubted) || gates.has(o.cid)) continue
    const mine = (x: Outgoing) => x.cid === o.cid && (waits ? x.state === 'sent' && x.waitsFor === o.waitsFor : x.state === 'unsure' && !!x.askAgain)
    const set = (p: Partial<Outgoing>) => setOutbox((all) => all.map((x) => (mine(x) ? { ...x, ...p } : x)))
    const doubt = (why: string) => setOutbox((all) => all.map((x) => (mine(x) ? unsure(x, why) : x)))
    try {
      const s = await act<{ state?: string; at?: number; error?: string; dialogSince?: number; stalledSince?: number; why?: string }>({ type: 'send-state', cid: o.cid }, AbortSignal.timeout(SEND_TIMEOUT))
      const num = (v: unknown) => (typeof v === 'number' ? v : undefined)
      if (s?.state === 'went') set({ state: 'sent', error: undefined, askAgain: undefined, waiting: undefined, waitsFor: undefined, dialogSince: undefined, stalledSince: undefined, heldWhy: undefined, wentAt: Date.now(), serverAt: typeof s.at === 'number' ? s.at : o.serverAt })
      // still waiting: on its agent's own dialog (since when), or no longer; a first message stalled past its limit
      else if (s?.state === 'waiting' && waits && (num(s.dialogSince) !== o.dialogSince || num(s.stalledSince) !== o.stalledSince || (s.why || undefined) !== o.heldWhy)) set({ dialogSince: num(s.dialogSince), stalledSince: num(s.stalledSince), heldWhy: s.why || undefined })
      else if (s?.state === 'failed') doubt(wordsOf(s.error) || "Shepherdr said it didn't go in.")
      else if (s?.state === 'unknown' && waits) setOutbox((all) => all.map((x) => (mine(x) ? { ...unsure(x, LOST), askAgain: Date.now() } : x)))
    } catch (e) {
      // the server's own no (its agent is gone): not yet confirmed; out of reach: asked again next time
      if (e instanceof HttpError && e.status >= 400 && e.status < 500) doubt(reasonOf(e))
    }
  }
}
export const RECHECK = 30_000
/** how long one Shepherdr didn't know is asked about again: the service keeps what went in an hour */
const ASK_AGAIN = 60 * 60_000
/** why one Shepherdr didn't know is not yet confirmed (an older page kept it with these words only) */
const LOST = 'Shepherdr lost track of it while it waited.'
if (typeof window !== 'undefined') setInterval(() => void recheckWaiting(), RECHECK)
