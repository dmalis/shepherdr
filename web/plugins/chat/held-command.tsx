// Layer 11c (#600): a command the guard held for the developer, as its pinned question opens it in the chat's tray
// (tray.tsx; web/shared/open-questions.ts, kind command). Which agent asks is the tray row's; this card says why and
// recommends (its row's own words), shows the command whole, folded while long, and where it runs. Copy command copies
// it pinned to its folder and session (web/shared/held-command.ts heldCopy), so it never runs in whatever session the
// developer's own terminal names; a command kept cut, or one whose session wasn't kept, is never offered, and the
// card says why. Leave it clears its need (the developer's alone: may_settle). Nothing here runs it.
import { copyText } from '@client/copy.ts'
import { attempt, notice } from '@client/kernel.ts'
import { ActBtn, ActError, Btn, useCardActs } from '@client/ui.tsx'
import { alertWhat, type Alert } from '@shared/attention.ts'
import { heldCopy } from '@shared/held-command.ts'
import { PromptBody } from './prompt-body.tsx'

export function HeldCommandCard({ a }: { a: Alert }) {
  const acts = useCardActs(`alert:${a.id}`, a.id)
  const copy = heldCopy(a)
  const command = a.command ?? ''
  return (
    // the tray's row above it is its question (alertWhat): the card starts with why and the recommendation
    <div className="card" data-card={`alert:${a.id}`} data-held="" role="group" aria-label={alertWhat(a)}>
      {a.body && <span>{a.body}</span>}
      {command && (
        <PromptBody command={command}>
          {/* no copy button of its own: a bare copy would lose its session (Copy command below keeps it) */}
          <div className="code"><code>{command}</code></div>
        </PromptBody>
      )}
      <span className="s" style={{ overflowWrap: 'anywhere' }}>
        {'text' in copy ? `Runs ${a.folder ? `in ${a.folder}, ` : ''}on the session “${a.session}”. Copy command keeps ${a.folder ? 'both' : 'it'}.` : copy.why}
      </span>
      <div className="acts">
        <ActBtn acts={acts} id="leave" busy="Leaving it…" run={() => attempt({ type: 'need-clear', id: a.id })}>Leave it</ActBtn>
        {'text' in copy && <Btn kind="pri" onClick={(e) => void copyText(copy.text, e.currentTarget).then((ok) => ok && notice('Copied'))}>Copy command</Btn>}
      </div>
      <ActError acts={acts} />
    </div>
  )
}
