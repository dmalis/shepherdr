/* The words for a place's states, one set for every pane (docs/design.md, Components: empty, loading, offline).
   Loading, saved-from-before, offline and try-again are each said in their own words, and the same way everywhere. */

/** still on its way */
export const LOADING = 'Loading…'
/** the button that asks again */
export const TRY_AGAIN = 'Try again'
/** the page can't reach the service at all (a fetch that never got an answer) */
export const UNREACHABLE = "Can't reach Shepherdr."

/** when something was had: "14:02" today, else "Mon 14:02", else the date (this device's own way of writing them) */
export function timeWords(at: number, now = Date.now()): string {
  const d = new Date(at), today = new Date(now)
  const hm = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  if (d.toDateString() === today.toDateString()) return hm
  if (now - at < 6 * 86400_000) return `${d.toLocaleDateString([], { weekday: 'short' })} ${hm}`
  return d.toLocaleDateString([], { day: 'numeric', month: 'short' })
}

/** a refresh that failed over what was shown: what is on screen is from then */
export function staleWords(at: number, why?: string, now = Date.now()): string {
  const said = (why ?? '').trim().replace(/\.$/, '')
  return `${said ? `${said}. ` : ''}Last updated ${timeWords(at, now)}.`
}

/** the line at the top while the link to Shepherdr is gone, since its first failure (fork #596): what shows is last
 *  known until it is back. It tries again by itself, so it has no button. */
export function offlineWords(since: number | null, restarting = false, now = Date.now()): string {
  const words = since ? `Can't reach Shepherdr since ${timeWords(since, now)}` : "Can't reach Shepherdr"
  return restarting ? `${words} · it's updating` : words
}
/** the same, short enough for the narrowest phone (320 px) to keep "· Last known" on its one line */
export function offlineShortWords(since: number | null, restarting = false, now = Date.now()): string {
  const words = since ? `Disconnected since ${timeWords(since, now)}` : 'Disconnected'
  return restarting ? `${words} · it's updating` : words
}

/** fork #596: a status shown from before the link went, not live (a task's, an agent's, a check's, a question's) */
export const LAST_KNOWN = 'Last known'
/** the offline line's last words: everything under it is last known (shortened to LAST_KNOWN on a narrow screen) */
export const SHOWING_LAST_KNOWN = 'Showing last known'
/** the same, as a screen reader hears a status mark's name: "Last known: Working" */
export const lastKnownSaid = (label: string) => `${LAST_KNOWN}: ${withoutLeft(label)}`
/** an estimate of the time left (view.ts leftWords, core/checks-wait.js leftOf) */
const LEFT = /^(about \d+ min|almost done|under a minute left|\d+ (min|h) left)$/
/** a status's words with no time left in them: last known, an estimate would count on from what may be old */
export const withoutLeft = (words: string) => words.split(' · ').filter((p) => !LEFT.test(p)).join(' · ')

/** said to a screen reader as the link goes and comes back (live.ts) */
export const LINK_LOST = "Can't reach Shepherdr. What shows is last known, and it tries again by itself."
export const LINK_BACK = 'Shepherdr is back.'
export const LINK_UPDATING = 'Shepherdr is updating. It is back in a moment.'

/** what a failed send says to a screen reader, once (its bubble shows Not delivered with Send again and Remove) */
export function failedSendWords(error?: string): string {
  const why = (error ?? '').trim().replace(/\.$/, '')
  return `Your message wasn't delivered${why ? `: ${why}` : ''}. Send it again or remove it in the chat.`
}
/** dmalis/shepherdr#598: what a send not yet confirmed says to a screen reader, once (its bubble shows Not yet confirmed
 *  with Remove: it may have gone in, so it is never sent again by itself) */
export function unsureSendWords(error?: string): string {
  const why = (error ?? '').trim().replace(/\.$/, '')
  return `Your message is not yet confirmed${why ? `: ${why}` : ''}. It may have reached the agent, so it won't be sent again. Remove takes it off this screen.`
}

/** a filter's new count, said once as it changes */
export const filterCountWords = (n: number) => (n ? `${n} ${n === 1 ? 'task' : 'tasks'} shown` : 'No tasks match')
