// How the live link to the server comes back. A phone back from the background finds its socket dead, sometimes
// still looking open, and its network can take a moment to wake: the link is tried again at once and then more and
// more slowly, and a try that hangs is given up. fork #596: from the first failure seen, the top line says since when
// Shepherdr can't be reached and what shows is last known, until a link gives its own whole snapshot again.

/** wait before the next try after `tries` failed ones in a row: at once, then 0.5 s, 1 s, 2 s, then every 3 s */
export const retryIn = (tries: number) => (tries <= 0 ? 0 : Math.min(3000, 500 * 2 ** (tries - 1)))

/** a socket not open by then is given up and tried again (a waking network can hold a try for many seconds) */
export const OPEN_WITHIN = 4000

/** back on screen, an open socket must answer a ping this fast or it is replaced (one the phone killed asleep) */
export const PONG_WITHIN = 1500

/** fork #596: an open socket that gave no whole snapshot by then is given up and tried again, its waits going on (a
 *  service just restarted may have none yet; the next try's join sends it the one it has then) */
export const BASE_WITHIN = 8000

/** on screen, a link that heard nothing for this long is asked for a ping: a socket can die without closing (the
 *  service restarted behind a proxy, the phone changed networks) and the chat would quietly stop moving */
export const HEARTBEAT = 20_000

/** a heartbeat's ping not answered by then: the link is replaced and the chats come again in full */
export const PONG_LATE = 5000

/** whether an open link on screen is due its heartbeat ping (none on its way already) */
export const heartbeatDue = (now: number, heard: number, visible: boolean, pinging: boolean) => visible && !pinging && now - heard >= HEARTBEAT
