// The Browser panel's arithmetic: where the page sits in the panel, where a tap lands on the page, where a pin goes as
// the page scrolls, and a key press as the browser wants it.
import type { BrowserPick, BrowserUp, FrameMeta } from '@shared/browser.ts'

export type Rect = { x: number; y: number; w: number; h: number }
export type Size = { w: number; h: number }

/** the page's picture fitted whole into the panel, centred */
export function fit(box: Size, page: Size): Rect {
  if (!page.w || !page.h || !box.w || !box.h) return { x: 0, y: 0, w: 0, h: 0 }
  const s = Math.min(box.w / page.w, box.h / page.h)
  const w = page.w * s
  const h = page.h * s
  return { x: (box.w - w) / 2, y: (box.h - h) / 2, w, h }
}

/** a point in the panel as a point in the page's viewport (CSS px); none outside the picture */
export function toPage(p: { x: number; y: number }, r: Rect, page: Size): { x: number; y: number } | null {
  if (!r.w || p.x < r.x || p.y < r.y || p.x > r.x + r.w || p.y > r.y + r.h) return null
  return { x: Math.round(((p.x - r.x) / r.w) * page.w), y: Math.round(((p.y - r.y) / r.h) * page.h) }
}

/** Chrome's key codes for the keys that type nothing */
const VK: Record<string, number> = {
  Backspace: 8,
  Tab: 9,
  Enter: 13,
  Escape: 27,
  PageUp: 33,
  PageDown: 34,
  End: 35,
  Home: 36,
  ArrowLeft: 37,
  ArrowUp: 38,
  ArrowRight: 39,
  ArrowDown: 40,
  Insert: 45,
  Delete: 46,
}

type Key = { key: string; code: string; altKey: boolean; ctrlKey: boolean; metaKey: boolean; shiftKey: boolean }

export const modifiers = (e: { altKey: boolean; ctrlKey: boolean; metaKey: boolean; shiftKey: boolean }) => (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0)

/**
 * A key as the browser wants it. A character types itself as text, with no key code (a code there would make "." act
 * as Delete); a shortcut (Ctrl or Cmd with a letter) carries the letter's code so the page sees the shortcut. Modifier
 * keys alone, and keys it doesn't know, go nowhere.
 */
export function keyEvent(e: Key, type: 'keyDown' | 'keyUp'): Extract<BrowserUp, { type: 'input_keyboard' }> | null {
  const mods = modifiers(e)
  const shortcut = e.ctrlKey || e.metaKey
  if (VK[e.key] !== undefined)
    return { type: 'input_keyboard', eventType: type, key: e.key, code: e.code, windowsVirtualKeyCode: VK[e.key], modifiers: mods, ...(type === 'keyDown' && e.key === 'Enter' ? { text: '\r' } : {}) }
  if (e.key.length !== 1) return null
  if (shortcut) return { type: 'input_keyboard', eventType: type, key: e.key, code: e.code, windowsVirtualKeyCode: /^[a-z0-9]$/i.test(e.key) ? e.key.toUpperCase().charCodeAt(0) : 0, modifiers: mods }
  return { type: 'input_keyboard', eventType: type, key: e.key, code: e.code, modifiers: mods, ...(type === 'keyDown' ? { text: e.key } : {}) }
}
