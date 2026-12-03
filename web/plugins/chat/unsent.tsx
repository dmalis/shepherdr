// #965 (core rebuild layer 9; VISION promise 2): your words still in the agent's message box, not sent. Claude Code hands
// a message back to its box when its turn is cut right after it took it (Esc, Stop), and Codex can keep one in its
// composer; the service finds it at any later look (service/box-watch.ts) and types it in once itself when it can. Else
// the message says so under it, as iMessage's red "Not Delivered" and Slack's "Not sent" do where the message is, with
// the two ways out: Send again (its Enter, or typed afresh when the box no longer holds it; never over other words) and
// Discard (it clears exactly these words from the box). A discarded one keeps a quiet Not sent, without actions.
import { useState } from 'react'
import { tryAct } from '@client/kernel.ts'
import type { Message } from '@shared/types.ts'
import { day } from '../../../core/tasks.js'

/** the line's words: whose box it is in, since when, and whether it was changed there */
export function unsentWords(u: NonNullable<Message['unsent']>, who: string, now = Date.now()): string {
  if (u.discarded) return 'Not sent · Discarded'
  return `Not sent: your words are still in ${who}'s box since ${day(u.since, now)}${u.edited ? ', changed there' : ''}`
}

export function UnsentState({ msg, chat, task }: { msg: Message; chat: string; task: boolean }) {
  const [busy, setBusy] = useState(false)
  const u = msg.unsent
  const cid = msg.cid
  if (!u || !cid) return null
  const id = `uns-${cid}`
  const go = async (what: 'again' | 'discard') => {
    setBusy(true)
    await tryAct({ type: 'unsent', do: what, chat, cid })
    setBusy(false)
  }
  return (
    <div className="ref sst" data-send="unsent" data-cid={cid} style={{ justifySelf: 'end', marginTop: 0 }}>
      <span id={id} role="status" className={u.discarded ? 'c-mute' : 'c-red'}>{unsentWords(u, task ? 'its worker' : 'the Assistant')}</span>
      {!u.discarded && (
        <>
          <button type="button" className="lk" aria-describedby={id} disabled={busy} onClick={() => void go('again')}>Send again</button>
          <button type="button" className="lk" aria-describedby={id} disabled={busy} onClick={() => void go('discard')}>Discard</button>
        </>
      )}
    </div>
  )
}
