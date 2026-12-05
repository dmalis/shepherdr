import { afterAll, expect, test } from 'bun:test'

// SHEP-331: the Tasks filter is kept on this device across visits, with the list's other kept choices. "Tasks follows
// the open space": it is kept for the space it was picked in; a visit that opens elsewhere starts it over.
// a stand-in for the browser's storage, taken away after: other files' tests (the outbox) read it when it is there
const was = (globalThis as { localStorage?: unknown }).localStorage
afterAll(() => {
  if (was === undefined) delete (globalThis as { localStorage?: unknown }).localStorage
  else (globalThis as { localStorage?: unknown }).localStorage = was
})
const kept = new Map<string, string>()
;(globalThis as { localStorage?: unknown }).localStorage = {
  getItem: (k: string) => kept.get(k) ?? null,
  setItem: (k: string, v: string) => void kept.set(k, v),
  removeItem: (k: string) => void kept.delete(k),
}
const NONE = { state: [], machine: [], space: [], repo: [], allSpaces: false, hideDone: false }

test('the filter comes back on the next visit to its space, cleaned, and a change is kept', async () => {
  kept.set('shepherdr.at', JSON.stringify('shop'))
  kept.set('shepherdr.ui', JSON.stringify({ tf: { state: ['done'], machine: 'vm', allSpaces: true }, tfAt: 'shop' }))
  const { getState, setUI } = await import(`./kernel.ts?kept=${Date.now()}`)
  expect(getState().ui.tf).toEqual({ ...NONE, state: ['done'], allSpaces: true })
  setUI({ tf: { ...NONE, machine: ['vm'], space: ['shop'], repo: ['vm:/srv/shop'], hideDone: true } })
  const saved = JSON.parse(kept.get('shepherdr.ui')!)
  expect(saved.tf).toEqual({ ...NONE, machine: ['vm'], space: ['shop'], repo: ['vm:/srv/shop'], hideDone: true })
  expect(saved.tfAt).toBe('shop')
})

test('a visit that opens in another space, or a filter from an older build, keeps only how the list is shown', async () => {
  kept.set('shepherdr.at', JSON.stringify('blog'))
  kept.set('shepherdr.ui', JSON.stringify({ tf: { state: ['done'], machine: ['vm'], needs: ['shop'], hideDone: true, view: 'working' }, tfAt: 'shop' }))
  const a = await import(`./kernel.ts?moved=${Date.now()}`)
  expect(a.getState().ui.tf).toEqual({ ...NONE, hideDone: true, view: 'working' })
  kept.set('shepherdr.ui', JSON.stringify({ tf: { state: ['done'], here: true } }))
  const b = await import(`./kernel.ts?older=${Date.now()}`)
  expect(b.getState().ui.tf).toEqual(NONE)
})
