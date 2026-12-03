import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Chat, Message } from '@shared/types.ts'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { imagesLine, lostLine } from './sent-images.ts'
import { mockModule } from '@client/mock-module.ts'

await mockModule(import.meta, './markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t }))
const { FileRow } = await import('./client.tsx')

// #56: a picture you sent is itself under your message, one tap opening it full size, even one the agent's CLI kept
// only in its log (service/sent-images.ts); the line that stays says why it can't be opened yet.

const chat = { key: 'p:local:shop', messages: [] } as unknown as Chat

test('a picture from the log shows as a picture of yours that opens', () => {
  const msg: Message = { id: 'u10:f0', who: 'you', file: { name: 'Image.png', path: 'image:abc:u10:0', alt: 'Image' } }
  const html = renderToStaticMarkup(<FileRow msg={msg} chat={chat} gap={false} />)
  expect(html).toContain('class="pic mine"')
  expect(html).toContain('aria-label="Image"')
  expect(html).toContain(`href="api/file?chat=p%3Alocal%3Ashop&amp;path=${encodeURIComponent('image:abc:u10:0')}"`)
  expect(html).toContain('<img src="api/file?chat=p%3Alocal%3Ashop&amp;path=image%3Aabc%3Au10%3A0&amp;thumb=1"')
})

test("a picture still in the CLI's queue says so; the line is never a link or button", () => {
  expect(imagesLine(1)).toBe('1 image')
  expect(imagesLine(3)).toBe('3 images')
  expect(imagesLine(1, true)).toBe('1 image · shows once read')
  expect(imagesLine(2, true)).toBe('2 images · shows once read')
})

test('a picture that fails to load turns into a plain line, never a broken picture to tap', () => {
  expect(lostLine).toBe('1 image · not available')
  const src = readFileSync(join(import.meta.dir, 'client.tsx'), 'utf8')
  expect(src).toContain('onError={onLost}')
  expect(src).toContain("if (lost && isImage(f.name)) return")
  expect(src).toContain("<span>{lostLine}</span>")
})

test("12d: a file you sent that is your message's last part carries its marks (the plugins' message edge)", async () => {
  const { registry } = await import('@client/kernel.ts')
  const View = ({ msg }: { msg: Message }) => <i data-edge={msg.delivery ? 'marks' : 'none'} />
  registry.messageEdge.push({ order: 90, View })
  try {
    const delivery = { to: ['assistant:shop'], marks: { 'assistant:shop': { state: 'typed', seen: 'not-yet-confirmed', since: 1 } } } as unknown as Message['delivery']
    const pic: Message = { id: 'out:c1:1', who: 'you', delivery, file: { name: 'a.png', path: '/a.png' } }
    expect(renderToStaticMarkup(<FileRow msg={pic} chat={chat} gap={false} />)).toContain('data-edge="marks"')
    const doc: Message = { id: 'out:c1:2', who: 'you', delivery, file: { name: 'notes.pdf', path: '/notes.pdf' } }
    expect(renderToStaticMarkup(<FileRow msg={doc} chat={chat} gap={false} />)).toContain('data-edge="marks"')
  } finally {
    registry.messageEdge.splice(registry.messageEdge.findIndex((x) => x.View === View), 1)
  }
})
