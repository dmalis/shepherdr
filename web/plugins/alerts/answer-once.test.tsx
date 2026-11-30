// dmalis/shepherdr#657: a hand-up's answer, from its card to the service and back, exactly once. The card's store
// (answer-once.ts) is linked here to the real service action (service/actions.ts act) over a fake hub, so two tabs,
// a reload and a lost reply run both sides as they do for real; then the card shows what became of it.
import { beforeEach, expect, mock, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'
import { saidKey } from '@shared/said.ts'
import { act as serviceAct, forgetHeld } from '../../../service/actions.ts'
import { forgetAll } from '../../../service/send-once.ts'
import { Compat } from '../../../service/compat.ts'

mock.module('@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const { answerKey, answerOf, checkAnswer, forgetAnswers, LOST, pickedOf, sendAnswer, useAsk } = await import('./answer-once.ts')
const { HandUpCard, answerText, handUpOf } = await import('./hand-up.tsx')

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

beforeEach(() => { forgetAll(); forgetHeld(true); forgetAnswers() })

test('one send id per question, whichever answer, the same in every tab and after a reload', () => {
  expect(answerKey('w-shop25', 1795900000000)).toBe('hu-w-shop25-1795900000000')
  // (main's card made one id per answer: a second tab's other pick went as a second answer)
  expect(answerKey('w-shop25', 1795900000000)).toBe(answerKey('w-shop25', 1795900000000))
})

test('two tabs: the second pick is refused and that tab shows the first one, sent once', async () => {
  const s = service()
  useAsk(s.link)
  const key = answerKey('w-q1', 1)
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
  const key = answerKey('w-q2', 1)
  await send(key, 1)
  forgetAnswers()
  expect(await checkAnswer(key)).toMatchObject({ state: 'went' })
  expect(pickedOf(answerOf(key), texts)).toBe(1)
})

test('a reply lost on the way back: Retry with the same id, never a second send', async () => {
  const s = service()
  useAsk(s.link)
  const key = answerKey('w-q3', 1)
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
  const key = answerKey(u.lead, u.at)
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
