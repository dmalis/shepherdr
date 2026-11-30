// dmalis/shepherdr#657: a message's words as a short fingerprint, the same in the service and the page. The service
// keeps it with a send's id (service/send-once.ts), so the same id sent again with other words is refused; a
// question's card tells by it which of its answers went (web/plugins/alerts/answer-once.ts). Not a secret: FNV-1a.
export function saidKey(text: string): string {
  const s = text.replace(/\s+/g, ' ').trim()
  let h = 0x811c9dc5
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 0x01000193) >>> 0
  }
  return `${s.length.toString(36)}.${h.toString(36)}`
}

/** a handed-up question's one send id: its lead wait (one wait's id, kept by every copy of the question and by a
 *  hand-up again that rewords it), the same for every task it holds, in every tab and after a reload; never its words,
 *  a time or which answer (a second is refused) */
export const answerKey = (lead: string) => `hu-${lead}`.slice(0, 80)
