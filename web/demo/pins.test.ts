// dmalis/shepherdr#592: the demo's ?case=pinstop day holds four questions in #shop at once, one of each source (#883: its
// Shepherdr stopped, so SHOP-21's late typed ask is the person's; on ?case=pins it stays Shepherdr's), and
// answers them as the service does: a card's answer drops its need, a typed ask goes once its task no longer keeps it
// (answered, by its Assistant or in its chat), a hand-up taken back on each task it holds. Read through the open-questions model the pinned bar reads.
// dmalis/shepherdr#898: SHOP-12's hand-in waits on the developer's own merge, so its decision is pinned beside them.
import { expect, test } from 'bun:test'
import { createServer } from 'node:net'
import { caseCookie } from './keep-case.ts'
import { openQuestions } from '../shared/open-questions.ts'

const SHOP = 'p:mac-mini:shop'

test('?case=pinstop: four open in #shop, each leaves every bar once its source says so', async () => {
  const listener = createServer()
  await new Promise<void>((resolve) => listener.listen(0, '127.0.0.1', resolve))
  const port = (listener.address() as { port: number }).port
  await new Promise<void>((resolve) => listener.close(() => resolve()))
  const child = Bun.spawn(['bun', 'web/demo/serve.ts', String(port)], { stdout: 'ignore', stderr: 'ignore' })
  const url = `http://127.0.0.1:${port}`
  try {
    for (let i = 0; i < 30; i++) {
      try { if ((await fetch(`${url}/api/me`)).ok) break } catch {}
      await Bun.sleep(50)
    }
    const snapshots: any[] = []
    const ws = new WebSocket(`${url.replace('http:', 'ws:')}/api/ws`, { headers: { cookie: `${caseCookie(port)}=pinstop` } } as never)
    ws.onmessage = (e) => { const m = JSON.parse(String(e.data)); if (m.type === 'snapshot') snapshots.push(m.snapshot) }
    await new Promise<void>((resolve, reject) => { ws.onopen = () => resolve(); ws.onerror = () => reject(new Error('demo socket failed')) })
    const act = async (body: object) => (await fetch(`${url}/api/action`, { method: 'POST', body: JSON.stringify(body) })).json()
    const all = (scope: any) => (snapshots.length ? openQuestions(snapshots.at(-1), scope) : [])
    // the four sources this day is about; a hand-in's decision (kind decision) is told apart below
    const rows = (scope: any) => all(scope).filter((q) => q.kind !== 'decision').map((q) => q.id)
    const until = async (ok: () => boolean) => { for (let i = 0; i < 50 && !ok(); i++) await Bun.sleep(20) }
    await until(() => rows({ place: SHOP }).length === 4)
    expect(rows({ place: SHOP })).toEqual(['need:SHOP-14/worker:q-pay', `need:${SHOP}:q-ship`, 'typed:w-shop21', 'wait:w-shop25'])
    expect(all({ place: SHOP }).filter((q) => q.kind === 'decision').map((q) => [q.tasks, q.what])).toEqual([[['SHOP-12'], 'Merge its changes into main?']])
    expect(rows({ task: 'SHOP-24' })).toEqual(['wait:w-shop25'])
    expect(rows({ task: 'SHOP-25' })).toEqual(['wait:w-shop25'])

    // answered in SHOP-14's own chat: gone from #shop's bar too
    expect(await act({ type: 'answer', chat: 'SHOP-14/worker', question: 'q-pay', choice: 0 })).toMatchObject({ ok: true })
    await until(() => !rows({ place: SHOP }).includes('need:SHOP-14/worker:q-pay'))
    expect(rows({ task: 'SHOP-14' })).toEqual([])

    // a typed ask answered elsewhere (shepherdr-task answer from the Assistant's chat): its task keeps it no more, so it goes
    expect((await fetch(`${url}/demo/change`, { method: 'POST', body: JSON.stringify({ tasks: 'SHOP-21', set: { typedAsk: null } }) })).ok).toBe(true)
    await until(() => !rows({ place: SHOP }).includes('typed:w-shop21'))
    expect(rows({ place: SHOP })).not.toContain('typed:w-shop21')

    // the hand-up taken back on both tasks it holds
    for (const t of ['SHOP-25', 'SHOP-24']) expect(await act({ type: 'task-handup-settled', chat: `${t}/worker`, wait: 'w-shop25' })).toMatchObject({ ok: true })
    await until(() => rows({ place: SHOP }).length === 1)
    expect(rows({ place: SHOP })).toEqual([`need:${SHOP}:q-ship`])
    expect([rows({ task: 'SHOP-24' }), rows({ task: 'SHOP-25' })]).toEqual([[], []])
    ws.close()
  } finally { child.kill(); await child.exited }
})
