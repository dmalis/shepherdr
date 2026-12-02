// dmalis/shepherdr#799: a landing decision the person answers (service/landing-ask.ts), with the same choices its
// Assistant had. Its wait takes only `shepherdr-task answer --land <how>`, which a message in the task's own chat never
// gives. Two ways, by whether its space's Shepherdr runs:
// - running: a tap opens that chat with the answer drafted ("<task> landing: <choice>"), for the person to add words
//   to (a follow-up's, a fix's) and send, as Slack's and Linear's quick replies fill the box without sending;
// - not running (#883, VISION promise 6: the answer goes straight to the agent that asked): the card answers the
//   task's wait itself (the service's task-land, `answer --land`), never a draft to the stopped Shepherdr. Merge goes
//   at once; a choice that takes words (the finding, the fix, why) opens a one-line box first, as a question card's
//   "Other…" does (cards.tsx OtherBox: Enter sends, Escape cancels).
import { useRef, useState } from 'react'
import { attempt, go } from '@client/kernel.ts'
import { focusBox } from '@client/commands.ts'
import { press, waiting } from '@client/pending.ts'
import { ActBtn, ActError, Btn, useCardActs } from '@client/ui.tsx'
import { assistantDown } from '@shared/open-questions.ts'
import type { Snapshot, Task } from '@shared/types.ts'

/** the words a choice drafts in Shepherdr's box */
export const landingWords = (t: Pick<Task, 'id' | 'name'>, choice: string) => `${t.id} ${t.name}, landing: ${choice}. `

/** a landing choice's answer (shepherdr-task's landing.ANSWERS, the choices its request offers), and what its words
 *  are; unknown words: none (drafted as before) */
export const LANDING_HOW: Record<string, { how: string; words?: string }> = {
  'Merge': { how: 'merge' },
  'Merge and file a follow-up': { how: 'follow-up', words: 'The finding to file' },
  'One targeted fix': { how: 'fix', words: 'The one fix' },
  'Put it on hold': { how: 'hold', words: 'Why it waits for you' },
}

/** the task's space, whose Shepherdr chat answers its landing, or undefined (the task's own chat answers then) */
export function landingPlace(snap: Snapshot, task: string | undefined) {
  const t = task ? snap.tasks.find((x) => x.id === task) : undefined
  const p = t ? snap.places.find((x) => x.id === t.place) : undefined
  return t && p?.chat ? { t, p } : undefined
}

/** the landing's choices as chips: answered straight on the task's wait while its Shepherdr isn't running, else each
 *  opens its space's Shepherdr chat with that answer drafted */
export function LandingAnswer({ snap, task, wait, choices, up }: { snap: Snapshot; task: string | undefined; wait: string; choices: string[]; up?: string[] }) {
  const at = landingPlace(snap, task)
  if (!at || !choices.length) return null
  if (assistantDown(snap, at.p.id)) return <LandDirect t={at.t} wait={wait} choices={choices} up={up} />
  const { t, p } = at, chat = p.chat
  return (
    <>
      <p className="qtray-s">{`Pick one and send it to Shepherdr in ${p.name}, which lands it.`}</p>
      <div className="chips">
        {choices.map((c) => (
          <button
            key={c}
            type="button"
            className="chip"
            onClick={() => {
              go(p.id)
              requestAnimationFrame(() => requestAnimationFrame(() => focusBox(chat, landingWords(t, c))))
            }}
          >
            {c}
          </button>
        ))}
      </div>
    </>
  )
}

/** the person's own landing answer, straight to the task's wait (the service's task-land); up: that wait was handed
 *  up, holding these tasks, so the service takes the hand-up back on each once it is answered (and again on a retry) */
export const landRun = (t: Pick<Task, 'id'>, wait: string, how: string, words?: string, up?: string[]) => () =>
  attempt({ type: 'task-land', chat: `${t.id}/worker`, wait, how, ...(words ? { words } : {}), ...(up ? { up } : {}) })

function LandDirect({ t, wait, choices, up }: { t: Task; wait: string; choices: string[]; up?: string[] }) {
  const acts = useCardActs(`landing:${wait}`, wait)
  const [open, setOpen] = useState<string | null>(null)
  const [words, setWords] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const busy = waiting(acts.now)
  const which = open ? LANDING_HOW[open] : undefined
  const send = () => landRun(t, wait, which!.how, words.trim(), up)
  // Cancel and Escape: back to the choices, focus on the one opened (as a menu's Escape returns to its button), looked
  // up only in this answer's own place (its tray row or its card), never the same choice elsewhere on the page
  const cancel = () => {
    const c = open, here = input.current?.closest('.qtray-p, .card')
    setOpen(null)
    requestAnimationFrame(() => here?.querySelector<HTMLElement>(`[data-land="${CSS.escape(`${wait} ${c ?? ''}`)}"]`)?.focus())
  }
  return (
    <>
      <p className="qtray-s">{`Your pick goes straight to ${t.name}.`}</p>
      {!which ? (
        <div className="chips">
          {choices.filter((c) => LANDING_HOW[c]).map((c, i) =>
            LANDING_HOW[c].words ? (
              <button key={c} type="button" className="chip" data-land={`${wait} ${c}`} disabled={busy} onClick={() => (setOpen(c), setWords(''))}>{c}</button>
            ) : (
              <ActBtn key={c} acts={acts} id={`c${i}`} chip busy="Sending…" data-land={`${wait} ${c}`} run={landRun(t, wait, LANDING_HOW[c].how, undefined, up)}>{c}</ActBtn>
            ),
          )}
        </div>
      ) : (
        <div className="oth">
          <input
            ref={input}
            className="inp"
            name="landing"
            aria-label={`${open}: ${which.words}`}
            placeholder={which.words}
            autoComplete="off"
            enterKeyHint="send"
            // eslint-disable-next-line jsx-a11y/no-autofocus
            autoFocus
            disabled={busy}
            value={words}
            onChange={(e) => setWords(e.target.value)}
            onKeyDown={(e) => {
              // its own: the tray's row (tray.tsx) folds on an Escape that reaches it
              if (e.key === 'Escape') return void (e.stopPropagation(), cancel())
              if (e.key !== 'Enter' || e.nativeEvent.isComposing || !words.trim() || busy) return
              e.preventDefault()
              void press(acts.card, acts.at, 'send', send())
            }}
          />
          <div className="acts">
            <Btn disabled={busy} onClick={cancel}>Cancel</Btn>
            <ActBtn acts={acts} id="send" kind="pri" busy="Sending…" disabled={!words.trim()} run={send()}>{open}</ActBtn>
          </div>
        </div>
      )}
      <ActError acts={acts} />
    </>
  )
}
