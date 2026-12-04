// dmalis/shepherdr#848 (docs/specs/channels.md, "The app says which one you're in"): Insiders names itself in a
// neutral chip, its tab, About, and says when a space's project runs on the other channel. Stable shows nothing new.
import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { appName } from '@shared/channel.ts'
import { ChannelRow, Chip, Elsewhere, elsewhereOf, Moving, movingOf, MovesRows } from './client.tsx'

const snap = (x: Partial<Snapshot>) => ({ places: [{ id: 'p1', name: 'shop', machine: 'm', elsewhere: 'Stable' }, { id: 'p2', name: 'notes', machine: 'm' }], ...x }) as unknown as Snapshot

test('the chip names the channel as a plain label: no button, no status colour; none on Stable', () => {
  const html = renderToStaticMarkup(<Chip label="Insiders" />)
  expect(html).toBe('<span class="chn" translate="no">Insiders</span>')
  expect(renderToStaticMarkup(<Chip label={undefined} />)).toBe('')
  const css = readFileSync(new URL('./channel.css', import.meta.url), 'utf8')
  const chip = css.match(/\.chn\{([^}]*)\}/)?.[1] ?? ''
  expect(chip).toContain('color:var(--sub)')
  expect(chip).toContain('border-radius:999px')
  for (const status of ['--red', '--green', '--blue', '--amber', '--orange']) expect(css).not.toContain(status)
})

test('the tab and the installed app say Shepherdr Insiders; Stable stays Shepherdr', () => {
  expect(appName(snap({ channel: { name: 'insiders', label: 'Insiders' } }))).toBe('Shepherdr Insiders')
  expect(appName(snap({}))).toBe('Shepherdr')
  expect(appName(null)).toBe('Shepherdr')
})

test('Settings › About says Channel: Insiders, and nothing on Stable', () => {
  const html = renderToStaticMarkup(<ChannelRow label="Insiders" />)
  expect(html).toContain('<span class="n">Channel</span>')
  expect(html).toContain('Insiders')
  expect(renderToStaticMarkup(<ChannelRow label={undefined} />)).toBe('')
})

test("another channel's project: its words take the message box's place; this channel's own keeps its box", () => {
  const s = snap({ channel: { name: 'insiders', label: 'Insiders' } })
  expect(elsewhereOf(s, { place: 'p1', chat: 'c1' } as any)).toBe('Stable')
  expect(elsewhereOf(s, { place: 'p2', chat: 'c2' } as any)).toBeUndefined()
  expect(renderToStaticMarkup(<Elsewhere label="Stable" />)).toBe('<p class="chn-else" role="status">This project runs on Stable</p>')
  expect(renderToStaticMarkup(<Elsewhere label={undefined} />)).toBe('')
  // the shell draws a plugin's line in the box's place, and no box then
  const app = readFileSync(new URL('../../src/App.tsx', import.meta.url), 'utf8')
  expect(app).toContain('const Box = Instead ? undefined : registry.views.box')
  expect(app).toContain('{!down && !Body && Instead && <Instead thread={thread} />}')
})

test('phase 2 part 3: while its project moves, the hold\'s words take the message box\'s place, ahead of the channel\'s', () => {
  const words = 'This project is moving to Shepherdr Insiders: it takes work again once the move is done.'
  const s = snap({ places: [{ id: 'p1', name: 'shop', machine: 'm', moving: words }, { id: 'p2', name: 'notes', machine: 'm' }] } as any)
  expect(movingOf(s, { place: 'p1', chat: 'c1' } as any)).toBe(words)
  expect(movingOf(s, { place: 'p2', chat: 'c2' } as any)).toBeUndefined()
  expect(renderToStaticMarkup(<Moving words={words} />)).toBe(`<p class="chn-else" role="status">${words}</p>`)
  expect(renderToStaticMarkup(<Moving words={undefined} />)).toBe('')
  const client = readFileSync(new URL('./client.tsx', import.meta.url), 'utf8')
  expect(client.indexOf('{ when: movingOf')).toBeLessThan(client.indexOf('{ when: elsewhereOf'))
})

test("phase 2: Settings › Channels on Stable says what Stable waits for before it moves up, with each value's source", () => {
  const html = renderToStaticMarkup(<MovesRows moves={{ hours: 48, hoursFrom: 'Default', e2e: true, e2eFrom: 'From Everywhere' }} />)
  expect(html).toContain('Stable moves up after<small>Default</small>')
  expect(html).toContain('48 healthy hours on Insiders')
  expect(html).toContain('End-to-end run first<small>From Everywhere</small>')
  expect(html).toContain('<span class="val">On</span>')
  expect(renderToStaticMarkup(<MovesRows moves={{ hours: 1, hoursFrom: 'From Everywhere', e2e: false, e2eFrom: 'Default' }} />)).toContain('1 healthy hour on Insiders')
  expect(renderToStaticMarkup(<MovesRows moves={undefined} />)).toBe('')
})
