import { afterAll, expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../../demo/data.ts'

// Layer 11c (#600): a command the guard held opens from the chat's pinned bar as its own card: why and the recommendation, the
// command, where it runs, Copy command and Leave it. A cut one, or one whose session wasn't kept, offers no copy.

;(globalThis as { location?: unknown }).location ??= new URL('http://127.0.0.1/')
const { getState, registry } = await import('@client/kernel.ts')
const { putBack } = await import('@client/mock-module.ts')
const { Answer } = await import('./bar-panel.tsx')
const { copied } = await import('./held-command.tsx')

putBack(registry)
const was = { snap: getState().snap, ui: getState().ui }
afterAll(() => void Object.assign(getState(), was))
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim()
const parts = { QuestionCard: () => null, HandUpCard: () => null, handUpOf: () => null } as never

const alert = (x: object = {}) => ({ id: 'prompt:t1:aa', at: 1, title: 'Fix · Run `hc server restart` yourself?', what: 'Run `hc server restart` yourself?',
  body: 'Shepherdr held it. Recommended: run it only if you asked for exactly this.', notify: true, prompt: true as const,
  command: 'hc server restart', session: 'shepherdr', folder: '/w/shop', ...x })
const draw = (a: object) => {
  const s = snapshot('normal') as Snapshot
  const q = { id: 'alert:prompt:t1:aa', kind: 'command' as const, what: 'Run it?', since: 1, place: s.places[0]!.id, tasks: [], alert: alert(a) }
  return renderToStaticMarkup(<Answer snap={s} q={q} thread={{ chat: s.places[0]!.chat, place: s.places[0]!.id, where: 'chat' } as never} parts={parts} />)
}

test('its card says why, recommends, shows the command and where it runs, with Copy command and Leave it', () => {
  const t = text(draw({}))
  expect(t).toContain('Recommended: run it only if you asked for exactly this')
  expect(t).toContain('hc server restart')
  expect(t).toContain('Runs in /w/shop, on the session “shepherdr”')
  expect(t).toContain('Copy command')
  expect(t).toContain('Leave it')
})

test('I ran it shows only once its command was copied, beside Leave it (dmalis/shepherdr#1070)', () => {
  expect(text(draw({}))).not.toContain('I ran it')
  copied.add('prompt:t1:aa')
  try {
    const t = text(draw({}))
    expect(t).toContain('Leave it')
    expect(t).toContain('I ran it')
  } finally {
    copied.delete('prompt:t1:aa')
  }
})

test('a cut command, or one with no session kept, offers no copy and says why', () => {
  const cut = text(draw({ cut: true }))
  expect(cut).not.toContain('Copy command')
  expect(cut).toContain('Cut at 16,000 characters')
  expect(cut).toContain('Leave it')
  const lost = text(draw({ session: undefined }))
  expect(lost).not.toContain('Copy command')
  expect(lost).toMatch(/session wasn’t kept/)
})
