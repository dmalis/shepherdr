/* What changes on its own, said to screen readers through one polite live region (docs/design.md, Touch, gestures and
   keys): a toast, a failed send, the link to Shepherdr going and coming back, a filter's new count. Drawn by ui.tsx's
   LiveRegion, mounted once beside the app (main.tsx), so it stays the same element from the first load on. Each `say()` adds its own line, so it is spoken once, and the same words said
   again later are spoken again; a line leaves after a while, quietly, so nothing is read twice on a later visit. */

export type Said = { id: number; text: string }

/** how long a line stays in the region once said (long enough for a screen reader to reach it) */
export const KEEP_MS = 7000
/** the most lines kept at once, only a guard against a flood: lines said together (four sends failing in one pass)
 *  are all added in one go, so each is spoken; they leave by time, not by giving their place */
const MOST = 20

let lines: Said[] = []
let next = 1
const listeners = new Set<() => void>()
const changed = () => listeners.forEach((l) => l())
/** fork #596: the region is in the page. A line said before it was (the link lost while the page starts) is added to it
 *  once it is, so it is spoken: words already in a region as it appears are not. Its time starts then too. */
let up = false
let unheard: Said[] = []
const NONE: Said[] = []

const leaveLater = (line: Said) =>
  setTimeout(() => {
    if (!lines.includes(line)) return
    lines = lines.filter((x) => x !== line)
    changed()
  }, KEEP_MS)

/** say this once to screen readers, politely (after what they are reading now) */
export function say(text: string): void {
  const t = text.replace(/\s+/g, ' ').trim()
  if (!t) return
  const line = { id: next++, text: t }
  lines = [...lines, line].slice(-MOST)
  changed()
  if (up) leaveLater(line)
  else unheard.push(line)
}

export const saidLines = (): Said[] => lines
/** what the mounted region shows: nothing until it is in the page (LiveRegion) */
export const regionLines = (): Said[] => (up ? lines : NONE)
/** the region is in the page now (LiveRegion's effect): what was said before is added to it */
export function regionUp(): () => void {
  up = true
  for (const l of unheard.splice(0)) leaveLater(l)
  changed()
  return () => void (up = false)
}
export function onSaid(f: () => void): () => void {
  listeners.add(f)
  return () => void listeners.delete(f)
}

/** for tests: nothing said */
export function resetSaid(): void {
  lines = []
  unheard = []
  changed()
}
