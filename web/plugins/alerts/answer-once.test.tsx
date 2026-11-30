// dmalis/shepherdr#657: a hand-up's answer, from its card to the service and back, exactly once. The card's store
// (answer-once.ts) is linked here to the real service action (service/actions.ts act) over a fake hub, so two tabs,
// a reload and a lost reply run both sides as they do for real; then the card shows what became of it.
import { afterAll, beforeEach, expect, test } from 'bun:test'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'
import { saidKey } from '@shared/said.ts'
import { act as serviceAct, forgetHeld } from '../../../service/actions.ts'
import { forgetAll } from '../../../service/send-once.ts'
import { Compat } from '../../../service/compat.ts'
import { mockModule } from '@client/mock-module.ts'

// the service's sends and held line on disk, this file's own: another bun process running this file at the same time
// (web/src/mock-module.test.ts runs each demo-data file again) never shares them. Put back when the file ends
const dataWas = process.env.SHEPHERDR_DATA
process.env.SHEPHERDR_DATA = mkdtempSync(join(tmpdir(), 'shep-card-answer-'))
afterAll(() => {
  if (dataWas === undefined) delete process.env.SHEPHERDR_DATA
  else process.env.SHEPHERDR_DATA = dataWas
})

await mockModule(import.meta, '@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const { answerKey, answerOf, answerTasks, checkAnswer, forgetAnswers, LOST, pickedOf, questionKey, sendAnswer, UNSURE, useAsk } = await import('./answer-once.ts')
const { HandUpCard, answerText, handUpCards, handUpOf } = await import('./hand-up.tsx')

const SPACE = { 'herdr.role': 'coordinator', 'herdr.coordinator.space': 'sp1', 'herdr.space': 'sp1', 'herdr.agent': 'codex' }
const Q = 'Ship it now or wait for the release?'
const CHOICES = ['Ship it now', 'Wait for the release']
const texts = CHOICES.map((c) => answerText(Q, c))

/** the service with an idle Assistant t1; what reached it is kept */
function service() {
  const sent: string[] = []
  const hub: any = {
    terminals: new Map([['t1', { address: 't1', state: 'live', argv: ['codex'], foreground: { name: 'codex' }, status: { state: 'idle' }, labels: { ...SPACE } }]]),
    on: () => () => {},
    front: async () => 'agent',
    call: async () => { throw new Error('no machine.exec here') },
    send: async (_a: string, text: string) => { sent.push(text); return { code: 0, stdout: '{}', stderr: '' } },
  }
  const compat = new Compat() as any
  compat.spaceList = [{ id: 'sp1', machine: null, folder: '/srv/shop', assistant: 't1' }]
  compat.addrOf = (k: string) => (k === 'p:sp1' ? 't1' : null)
  compat.tasksFor = () => []
  compat.replyTaskOf = () => null
  compat.asks = { of: () => [], open: new Map() }
  compat.noteSend = () => {}
  /** the page's link: `lose` drops the reply of the next send after the service did it */
  let lose = false
  const link = (async (a: any) => {
    const r = await serviceAct(hub, a, compat)
    if (lose && a.type === 'send') { lose = false; throw new Error('Failed to fetch') }
    return r
  }) as any
  return { sent, link, loseNext: () => { lose = true } }
}
const send = (key: string, i: number) => sendAnswer(key, { chat: 'p:sp1', text: texts[i], replyTask: 'SHOP-25' })

/** this device's storage, as a browser has it (bun has none): what a reload keeps */
const disk = new Map<string, string>()
;(globalThis as any).localStorage = { getItem: (k: string) => disk.get(k) ?? null, setItem: (k: string, v: string) => void disk.set(k, v), removeItem: (k: string) => void disk.delete(k) }

beforeEach(() => { forgetAll(); forgetHeld(true); forgetAnswers(true) })

test('one send id per question, whichever answer, the same in every tab and after a reload', () => {
  expect(answerKey('w-shop25')).toBe("hu-w-shop25")
  // (main's card made one id per answer: a second tab's other pick went as a second answer)
  expect(answerKey('w-shop25')).toBe(answerKey('w-shop25'))
})

test('a question over several tasks has one id, from any of them, also once one is gone or one copy is reworded', () => {
  // each task was handed up at its own moment: the id never takes a time
  const snap = snapshot('pins') as Snapshot
  const ids = ['SHOP-25', 'SHOP-24']
  // (herdr-task alert again on one of them keeps its lead, time and alert, and may reword its copy)
  snap.tasks = snap.tasks.map((x) => (x.id === 'SHOP-24' && x.wait?.up ? { ...x, wait: { ...x.wait, up: { ...x.wait.up, at: x.wait.up.at + 1234, what: 'Which search index, reworded?' } } } : x))
  const keyOf = (s: Snapshot, id: string) => questionKey(handUpOf(s, s.tasks.find((x) => x.id === id)!)!.handUp)
  const both = ids.map((id) => keyOf(snap, id))
  expect(both[0]).toBe(both[1])
  const without = { ...snap, tasks: snap.tasks.filter((x) => x.id !== 'SHOP-25') } as Snapshot
  expect(keyOf(without, 'SHOP-24')).toBe(both[0])
})

test('an answer that waited then failed keeps its choice, says why, and offers Retry', async () => {
  const snap = snapshot('pins') as Snapshot
  const t = snap.tasks.find((x) => handUpOf(snap, x)?.handUp.choices?.length)!
  const u = handUpOf(snap, t)!.handUp
  const key = answerKey(u.lead)
  useAsk((async () => ({ ok: true, waiting: true, waitsFor: 'answer' })) as any)
  await sendAnswer(key, { chat: 'x', text: answerText(u.what, u.choices![1]), replyTask: t.id })
  // the Assistant ended before it went in: the service says failed (its words may be gone there)
  useAsk((async () => ({ ok: true, state: 'failed', error: 'The Assistant ended before your message reached it.' })) as any)
  await checkAnswer(key)
  const html = renderToStaticMarkup(<HandUpCard snap={snap} t={t} />)
  expect(html).toContain(`“${u.choices![1]}” wasn’t sent: The Assistant ended before your message reached it.`)
  expect(html).toContain('>Retry<')
})

test('an answer that waited and is then unknown (a restart): Not confirmed, with Retry, also after a reload', async () => {
  const snap = snapshot('pins') as Snapshot
  const t = snap.tasks.find((x) => handUpOf(snap, x)?.handUp.choices?.length)!
  const u = handUpOf(snap, t)!.handUp
  const key = answerKey(u.lead)
  useAsk((async () => ({ ok: true, waiting: true, waitsFor: 'answer' })) as any)
  await sendAnswer(key, { chat: 'x', text: answerText(u.what, u.choices![0]), replyTask: t.id })
  useAsk((async () => ({ ok: true, state: 'unknown' })) as any)
  expect(await checkAnswer(key)).toMatchObject({ state: 'lost', error: LOST })
  // a reload: this device still knows which answer it tried
  forgetAnswers()
  expect(await checkAnswer(key)).toMatchObject({ state: 'lost', said: saidKey(answerText(u.what, u.choices![0])) })
  const html = renderToStaticMarkup(<HandUpCard snap={snap} t={t} />)
  expect(html).toContain('Not confirmed')
  expect(html).toContain('>Retry<')
})

test('one Shepherdr was typing when it restarted (unsure): Not confirmed, never "wasn’t sent", and no Retry (it would send nothing)', async () => {
  const snap = snapshot('pins') as Snapshot
  const t = snap.tasks.find((x) => handUpOf(snap, x)?.handUp.choices?.length)!
  const u = handUpOf(snap, t)!.handUp
  const key = answerKey(u.lead)
  useAsk((async () => ({ ok: true, state: 'unsure', said: saidKey(answerText(u.what, u.choices![1])) })) as any)
  expect(await checkAnswer(key)).toMatchObject({ state: 'lost', error: UNSURE })
  const html = renderToStaticMarkup(<HandUpCard snap={snap} t={t} />)
  expect(html).toContain(`Not confirmed that “${u.choices![1]}” reached Shepherdr.`)
  expect(html).not.toContain('wasn’t sent')
  // (round 2 offered Retry, which guessed from the chat log and the box)
  expect(html).not.toContain('>Retry<')
  expect(html).toContain('Answer in chat')
  // a Retry from before (another tab) is told the same, and sends nothing
  forgetAnswers()
  useAsk((async (b: { type: string }) => (b.type === 'send' ? { ok: false, unsure: true, error: 'Shepherdr restarted while this went in.' } : { ok: true, state: 'unsure' })) as any)
  expect(await sendAnswer(key, { chat: 'x', text: answerText(u.what, u.choices![1]), replyTask: t.id })).toMatchObject({ state: 'lost', unsure: true, error: UNSURE })
  expect(renderToStaticMarkup(<HandUpCard snap={snap} t={t} />)).not.toContain('>Retry<')
})

test('one that went in stays so after a reload, when the service no longer knows it (its record gone)', async () => {
  const key = answerKey('w-q9')
  useAsk((async () => ({ ok: true })) as any)
  await sendAnswer(key, { chat: 'x', text: texts[0], replyTask: 'T-1' })
  forgetAnswers()
  useAsk((async () => ({ ok: true, state: 'unknown' })) as any)
  expect(await checkAnswer(key)).toMatchObject({ state: 'went', said: saidKey(texts[0]) })
})

test('the card never takes the question back itself on a chat answer: Shepherdr does, as it passes it on', async () => {
  // (a Shepherdr that stops between getting the answer and answering the task leaves the question up, never gone)
  const src = await Bun.file(new URL('./hand-up.tsx', import.meta.url)).text()
  expect(src.match(/task-handup-settled/g)?.length).toBe(1) // only #617's choices Herdr does itself
  const snap = snapshot('pins') as Snapshot
  const t = snap.tasks.find((x) => handUpOf(snap, x)?.handUp.choices?.length)!
  const u = handUpOf(snap, t)!.handUp
  useAsk((async () => ({ ok: true })) as any)
  await sendAnswer(answerKey(u.lead), { chat: 'x', text: answerText(u.what, u.choices![0]), replyTask: t.id })
  const html = renderToStaticMarkup(<HandUpCard snap={snap} t={t} />)
  expect(html).toContain(`“${u.choices![0]}” reached Shepherdr, which passes it to the task.`)
})

/** the pins demo's hand-up task, its question taken back by Shepherdr (alert --settled), with no answer on its wait yet */
function settledOne(shepherdr: 'running' | 'stopped' = 'running') {
  const snap = snapshot('pins') as Snapshot
  const t = snap.tasks.find((x) => handUpOf(snap, x)?.handUp.choices?.length)!
  const u = handUpOf(snap, t)!.handUp
  snap.tasks = snap.tasks.map((x) => (x.wait?.up?.lead === u.lead ? { ...x, wait: { ...x.wait, up: { ...x.wait.up, settled: Date.now() } } } : x))
  snap.places = snap.places.map((p) => (p.id === t.place ? { ...p, shepherdr } : p))
  return { snap, t: snap.tasks.find((x) => x.id === t.id)!, u }
}
const cardsOf = (snap: Snapshot, t: Snapshot['tasks'][number]) => handUpCards(snap, t).map((c) => renderToStaticMarkup(<>{c.node}</>)).join('')

test('Shepherdr took the question back but its task has no answer yet: the card stays until the task has it', async () => {
  const { snap, t, u } = settledOne()
  useAsk((async () => ({ ok: true })) as any)
  await sendAnswer(answerKey(u.lead), { chat: 'x', text: answerText(u.what, u.choices![0]), replyTask: t.id })
  // (its template settles the card first, then answers the wait: the card went before the task had the answer)
  expect(handUpOf(snap, t)).toBeNull()
  expect(cardsOf(snap, t)).toContain(`“${u.choices![0]}” reached Shepherdr, which passes it to the task.`)
  expect(cardsOf(snap, t)).toContain('With Shepherdr')
  // its wait's answer recorded (herdr-task answer, kept for its worker): the card goes
  const answered = { ...t, wait: { ...t.wait!, answered: Date.now() } }
  expect(cardsOf(snap, answered)).toBe('')
  // one this device never answered: Shepherdr settled it on its own, no card
  forgetAnswers(true)
  expect(cardsOf(snap, t)).toBe('')
})

test('Shepherdr stopped between taking the question back and answering the task: the answer goes straight to it', async () => {
  const { snap, t, u } = settledOne('stopped')
  const asked: any[] = []
  useAsk((async () => ({ ok: true })) as any)
  await sendAnswer(answerKey(u.lead), { chat: 'x', text: answerText(u.what, u.choices![1]), replyTask: t.id })
  const html = cardsOf(snap, t)
  expect(html).toContain('Needs you')
  expect(html).toContain(`Shepherdr stopped before it passed “${u.choices![1]}” on to the task.`)
  expect(html).toContain('>Send it to the task<')
  // what its button does: that answer to this task's wait, once per wait (one answered already is so); nothing to take back
  useAsk((async (a: any) => { asked.push(a); return a.type === 'task-answer' ? { ok: false, error: 'That wait on x is answered already: nothing sent again.' } : { ok: true } }) as any)
  expect(await answerTasks([{ task: t.id, wait: t.wait!.id }], u.lead, u.choices![1], false)).toBeNull()
  expect(asked).toEqual([{ type: 'task-answer', chat: `${t.id}/worker`, wait: t.wait!.id, text: u.choices![1] }])
})

test('no Shepherdr runs in its space: a choice answers every task the question holds, then takes it back, in that order', async () => {
  const { snap, t, u } = settledOne('stopped')
  const open = { ...snap, tasks: snap.tasks.map((x) => (x.wait?.up?.lead === u.lead ? { ...x, wait: { ...x.wait!, up: { ...x.wait!.up!, settled: undefined } } } : x)) } as Snapshot
  const html = renderToStaticMarkup(<HandUpCard snap={open} t={t} />)
  expect(html).toContain('Shepherdr isn’t running: your answer goes straight to the task.')
  const asked: any[] = []
  useAsk((async (a: any) => { asked.push(a.type); return a.type === 'task-answer' && asked.length === 1 ? { ok: false, error: 'busy, try again' } : { ok: true } }) as any)
  // an answer that didn't reach the task: nothing is taken back (the question stays up)
  expect(await answerTasks([{ task: t.id, wait: 'a1b2c3d4' }, { task: 'T-2', wait: 'e5f6a7b8' }], u.lead, 'Ship it')).toBe('busy, try again')
  expect(asked).toEqual(['task-answer'])
  asked.length = 0
  useAsk((async (a: any) => { asked.push(a.type); return { ok: true } }) as any)
  expect(await answerTasks([{ task: t.id, wait: 'a1b2c3d4' }, { task: 'T-2', wait: 'e5f6a7b8' }], u.lead, 'Ship it')).toBeNull()
  expect(asked).toEqual(['task-answer', 'task-answer', 'task-handup-settled', 'task-handup-settled'])
})

test('two tabs: the second pick is refused and that tab shows the first one, sent once', async () => {
  const s = service()
  useAsk(s.link)
  const key = answerKey('w-q1')
  expect(await send(key, 0)).toMatchObject({ state: 'went', said: saidKey(texts[0]) })
  // tab B: a page of its own, whose card still offers both
  forgetAnswers()
  expect(await send(key, 1)).toMatchObject({ state: 'went', said: saidKey(texts[0]) })
  expect(pickedOf(answerOf(key), texts)).toBe(0)
  expect(s.sent).toEqual([texts[0]])
})

test('a reload while it was unconfirmed: the card asks, and shows which answer went', async () => {
  const s = service()
  useAsk(s.link)
  const key = answerKey('w-q2')
  await send(key, 1)
  forgetAnswers()
  expect(await checkAnswer(key)).toMatchObject({ state: 'went' })
  expect(pickedOf(answerOf(key), texts)).toBe(1)
})

test('a reply lost on the way back: Retry with the same id, never a second send', async () => {
  const s = service()
  useAsk(s.link)
  const key = answerKey('w-q3')
  s.loseNext()
  expect(await send(key, 0)).toMatchObject({ state: 'lost', error: LOST })
  // asking about it never turns a lost one into nothing
  expect((await checkAnswer(key)).state).toBe('went')
  expect(await send(key, 0)).toMatchObject({ state: 'went' })
  expect(s.sent).toEqual([texts[0]])
})

test('the card: the answer on its way marked, the others wait, its line says so; failed says why with Retry', async () => {
  const snap = snapshot('pins') as Snapshot
  const t = snap.tasks.find((x) => handUpOf(snap, x)?.handUp.choices?.length)!
  const u = handUpOf(snap, t)!.handUp
  const key = answerKey(u.lead)
  const words = u.choices!.map((c) => answerText(u.what, c))
  useAsk((async () => ({ ok: true, waiting: true, waitsFor: 'answer' })) as any)
  await sendAnswer(key, { chat: 'x', text: words[0], replyTask: t.id })
  const waiting = renderToStaticMarkup(<HandUpCard snap={snap} t={t} />)
  expect(waiting).toContain('aria-pressed="true"')
  expect(waiting.match(/disabled=""/g)?.length).toBe(u.choices!.length)
  expect(waiting).toContain(`“${u.choices![0]}” waits until Shepherdr can take it.`)
  useAsk((async () => ({ ok: false, error: "That agent isn't running." })) as any)
  forgetAnswers()
  await sendAnswer(key, { chat: 'x', text: words[0], replyTask: t.id })
  const failed = renderToStaticMarkup(<HandUpCard snap={snap} t={t} />)
  expect(failed).toContain(`“${u.choices![0]}” wasn’t sent: That agent isn&#x27;t running.`)
  expect(failed).toContain('>Retry<')
  expect(failed).not.toContain('disabled=""')
})
