// dmalis/shepherdr#799: a landing decision past its deadline is the person's (service/landing-ask.ts), with the same
// choices its Assistant had. Its wait takes only `shepherdr-task answer --land <how>`, which a message in the task's
// own chat never gives, so its choices go to the space's Assistant: a tap opens that chat with the answer drafted
// ("<task> landing: <choice>"), for the person to add words to (a follow-up's, a fix's) and send, as Slack's and
// Linear's quick replies fill the box without sending. The tray still sends nothing of its own.
import { go } from '@client/kernel.ts'
import { focusBox } from '@client/commands.ts'
import type { Snapshot, Task } from '@shared/types.ts'

/** the words a choice drafts in the Assistant's box */
export const landingWords = (t: Pick<Task, 'id' | 'name'>, choice: string) => `${t.id} ${t.name}, landing: ${choice}. `

/** the task's space, whose Assistant chat answers its landing, or undefined (the task's own chat answers then) */
export function landingPlace(snap: Snapshot, task: string | undefined) {
  const t = task ? snap.tasks.find((x) => x.id === task) : undefined
  const p = t ? snap.places.find((x) => x.id === t.place) : undefined
  return t && p?.chat ? { t, p } : undefined
}

/** the landing's choices as chips, each opening its space's Assistant chat with that answer drafted */
export function LandingAnswer({ snap, task, choices }: { snap: Snapshot; task: string | undefined; choices: string[] }) {
  const at = landingPlace(snap, task)
  if (!at || !choices.length) return null
  const { t, p } = at, chat = p.chat
  return (
    <>
      <p className="qtray-s">{`Pick one and send it to ${p.name}’s Assistant, which lands it.`}</p>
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
