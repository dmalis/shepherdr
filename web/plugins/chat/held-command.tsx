// Layer 11c (#600): a command the guard held for the developer, as its pinned question opens it on the chat's pinned bar
// (bar-panel.tsx; web/shared/open-questions.ts, kind command), a decision card of the command kind (web/src/decision-card.tsx).
// Which agent asks is the bar row's; this card says why and recommends (its row's own words), shows the command
// whole, folded while long, and where it runs. Copy command copies it pinned to its folder and session
// (web/shared/held-command.ts heldCopy), so it never runs in whatever session the developer's own terminal names; a
// command kept cut, or one whose session wasn’t kept, is never offered, and the card says why. Once copied, I ran it
// closes its need as answered (the developer ran it themselves); a held restart or update Shepherdr sees happen closes
// by itself (need_rows.py settle_held). Leave it clears its need
// (the developer's alone: may_settle). Nothing here runs it.
import { useState } from 'react'
import { copyText } from '@client/copy.ts'
import { attempt, notice } from '@client/kernel.ts'
import { ActBtn, Btn, useCardActs } from '@client/ui.tsx'
import { DecisionCard } from '@client/decision-card.tsx'
import { alertWhat, type Alert } from '@shared/attention.ts'
import { heldCopy } from '@shared/held-command.ts'
import { PromptBody } from './prompt-body.tsx'

/** the held commands copied on this page: their cards offer I ran it, also when opened again */
export const copied = new Set<string>()

export function HeldCommandCard({ a, flat }: { a: Alert; flat?: { labelledBy: string } }) {
  const acts = useCardActs(`alert:${a.id}`, a.id)
  const copy = heldCopy(a)
  const command = a.command ?? ''
  const [ran, setRan] = useState(() => copied.has(a.id))
  const onCopy = (el: HTMLElement) => void copyText('text' in copy ? copy.text : '', el).then((ok) => {
    if (!ok) return
    notice('Copied')
    copied.add(a.id)
    setRan(true)
  })
  return (
    // the bar's row above it is its question (alertWhat): the card starts with why and the recommendation
    <DecisionCard id={`alert:${a.id}`} kind="command" title={alertWhat(a)} why={a.body} flat={flat} acts={acts} data={{ 'data-held': '' }}
      actions={<>
        <ActBtn acts={acts} id="leave" busy="Leaving it…" run={() => attempt({ type: 'need-clear', id: a.id })}>Leave it</ActBtn>
        {'text' in copy && <Btn kind={ran ? undefined : 'pri'} onClick={(e) => onCopy(e.currentTarget)}>Copy command</Btn>}
        {/* once copied, the developer runs it in their own terminal: one tap closes it as answered */}
        {ran && <ActBtn acts={acts} id="ran" kind="pri" busy="Closing…" run={() => attempt({ type: 'need-clear', id: a.id, ran: true })}>I ran it</ActBtn>}
      </>}>
      {command && (
        <PromptBody command={command}>
          {/* no copy button of its own: a bare copy would lose its session (Copy command below keeps it) */}
          <div className="code"><code>{command}</code></div>
        </PromptBody>
      )}
      <span className="s" style={{ overflowWrap: 'anywhere' }}>
        {'text' in copy ? `Runs ${a.folder ? `in ${a.folder}, ` : ''}on the session “${a.session}”. Copy command keeps ${a.folder ? 'both' : 'it'}.` : copy.why}
      </span>
    </DecisionCard>
  )
}
