import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'

// dmalis/shepherdr#1096: one owner item reads the same in For you (the chat's pinned bar) and Needs you (Tasks' row of a
// chat that asks): what it needs first, then project · why, then since when. The audit found an Assistant's secret ask
// as "Asks for CLOUDFLARE_API_TOKEN" from "Shepherdr" in one and "#byrokko-mcp asks you", "In its chat" in the other.

;(globalThis as { location?: unknown }).location ??= new URL('http://127.0.0.1/')
const { whoOf } = await import('./bar.tsx')
const { AskRow } = await import('@client/needs-count.tsx')
const { barItems } = await import('@shared/open-questions.ts')
const { needsChats } = await import('@shared/needs-open.ts')
const { withAttention } = await import('@shared/attention.ts')
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim()

const NOW = Date.now()
const base = snapshot('normal') as Snapshot
const shop = base.places.find((p) => p.name === 'shop' && !p.home)!

function both(s: Snapshot) {
  const snap = withAttention(s, NOW)
  const bar = barItems(snap, { place: snap.everything! }, NOW).find((i) => i.action.place === shop.id && !i.action.task)!
  const row = needsChats(snap, [snap.everything!]).find((i) => i.place === shop.id)!
  return { bar: { what: bar.action.what, who: whoOf(snap, bar), since: bar.action.since }, row, said: text(renderToStaticMarkup(<AskRow snap={snap} i={row} />)) }
}

test('a secret its Assistant asks for: the same words, project and why in For you and Needs you', () => {
  const ask = { id: 'sec1', chat: shop.chat, place: shop.id, at: NOW - 7 * 3_600_000, secret: { name: 'CLOUDFLARE_API_TOKEN' } } as never
  const { bar, row, said } = both({ ...base, needs: [...base.needs, ask] })
  expect(bar).toEqual({ what: 'Asks for CLOUDFLARE_API_TOKEN', who: '#shop · In its chat', since: NOW - 7 * 3_600_000 })
  expect([row.title, row.sub]).toEqual([bar.what, bar.who])
  expect(said).toContain('Asks for CLOUDFLARE_API_TOKEN #shop · In its chat · 7h')
})

test('its Assistant asking in chat words: the same row in both, with since when', () => {
  const at = NOW - 20 * 60_000
  const places = base.places.map((p) => (p.id === shop.id ? { ...p, status: 'idle' as const, needs: false, asks: { what: 'You need to run the deploy.', turn: 9, at } } : p))
  const { bar, row, said } = both({ ...base, places, last: { ...base.last, [shop.chat]: 9 }, needs: base.needs.filter((n) => n.chat !== shop.chat) })
  expect(bar).toEqual({ what: 'You need to run the deploy.', who: '#shop · Asks you in chat', since: at })
  expect([row.title, row.sub, row.since]).toEqual([bar.what, bar.who, at])
  expect(said).toContain('You need to run the deploy. #shop · Asks you in chat · 20m')
})
