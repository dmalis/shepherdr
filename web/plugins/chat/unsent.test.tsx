// #965 (layer 9): your words still in the agent's box show Not sent under the message, with Send again and Discard;
// one you discarded stays a quiet Not sent; and the chat never calls it Read.
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import { UnsentState, unsentWords } from './unsent.tsx'
import { readNow } from '@client/outbox.ts'
import type { Message } from '@shared/types.ts'

const now = new Date(2026, 11, 3, 15, 0).getTime()
const since = new Date(2026, 11, 3, 13, 42).getTime()
const msg: Message = { id: 'u1', who: 'you', text: "Switch now, I'll reconnect later", cid: 'k1', unsent: { since } }

test('its words: whose box, since when, and changed there', () => {
  expect(unsentWords({ since }, 'the Assistant', now)).toBe("Not sent: your words are still in the Assistant's box since 13:42")
  expect(unsentWords({ since, edited: true }, 'its worker', now)).toBe("Not sent: your words are still in its worker's box since 13:42, changed there")
  expect(unsentWords({ since, discarded: true }, 'the Assistant', now)).toBe('Not sent · Discarded')
})

test('Send again and Discard, each described by the line; a discarded one has neither', () => {
  const html = renderToStaticMarkup(<UnsentState msg={msg} chat="p:sp1" task={false} />)
  expect(html).toContain('role="status"')
  expect(html).toContain('>Send again</button>')
  expect(html).toContain('>Discard</button>')
  expect(html.match(/aria-describedby="uns-k1"/g)?.length).toBe(2)
  const gone = renderToStaticMarkup(<UnsentState msg={{ ...msg, unsent: { since, discarded: true } }} chat="p:sp1" task={false} />)
  expect(gone).not.toContain('<button')
})

test('a message still in its box is never Read', () => {
  expect(readNow({ ...msg, unsent: undefined })).toBe(true)
  expect(readNow(msg)).toBe(false)
})
