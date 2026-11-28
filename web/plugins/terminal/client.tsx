// Terminals. Your own: one per space, a real shell in the space's folder on its machine, in a dark drawer at the very
// bottom, below the message box (the whole screen on a phone), opened from the Terminal row of the space's name menu
// or Ctrl+`; a task has one too, in its folder, from its ⋯ menu.
// It keeps running when the drawer is closed. An agent's own terminal is tucked in a menu: "View as terminal" swaps
// a chat for the same session's live terminal, with a bar on top to switch back. Every terminal is a real one you
// type straight into, sized to its pane; on a phone or any touch screen a row of keys sits under it: esc, tab, ctrl
// and the arrows.
import { useMemo } from 'react'
import { PaneFrame } from '@client/App.tsx'
import { definePlugin, getState, openTask, setUI, useSnap, useUI, type Thread } from '@client/kernel.ts'
import { Btn, Hd, I, IB } from '@client/ui.tsx'
import { openMenu } from '@client/overlay.tsx'
import { focusChat, focusTask } from '@client/commands.ts'
import type { Chat, Task } from '@shared/types.ts'
import { machineLabel, placeOf, taskChat, taskOf, tasksIn, tstate } from '@shared/view.ts'
import { followFold, spaceTermRow, switchView, taskTermRow, toggleSpaceTerm, toggleTaskTerm, viewRow } from './menu.ts'
import { promptLabels, stuckWords, type Prompt } from './stuck.ts'
import { laterView } from '@client/later.tsx'

/** a terminal's view (term.tsx): its code, xterm's own apart, comes when a terminal first opens, or a second after the
 *  first screen is up (later.tsx). A failed fetch ends it where it was opened, as its own end does (a sign-in card goes
 *  back to its button) */
export const Term = laterView(() => import('./term.tsx').then((m) => m.Term), (p) => p.onEnd?.(), 'terminal')

/** the terminal's key on the server: your own shell in a space or a task's folder, or an agent's own session */
export const shellKey = (thread: Thread) => (thread.task ? `sh:task:${thread.task.id}` : `sh:${thread.place}`)

/** where your own terminal is: the space's folder (a task's own, its worktree when it has one) on its machine */
function whereOf(thread: Thread) {
  const snap = getState().snap!
  const p = placeOf(snap, thread.place) ?? snap.places.find((x) => x.id === thread.place)
  const dir = thread.task?.taskFolder ?? p?.cwd ?? p?.where ?? '~'
  return `${dir} on ${machineLabel(snap, p?.machine ?? snap.host)}`
}

/** your own terminal, in the drawer under a chat or a task */
function Drawer({ thread }: { thread: Thread }) {
  const close = () => setUI(thread.task ? { tterm: false } : { term: false })
  return (
    <>
      <div className="tbar">
        <span>{whereOf(thread)}</span>
        <IB icon="x" label="Close the terminal" onClick={close} />
      </div>
      <Term stream={shellKey(thread)} onEnd={close} />
    </>
  )
}

/** a phone's terminal takes the whole screen */
function TerminalPane() {
  const snap = useSnap()
  const ui = useUI()
  if (!snap) return null
  const t = ui.termTask ? taskOf(snap, ui.task) : undefined
  const p = placeOf(snap, ui.at)
  if (!p) return null
  const thread: Thread = t ? { chat: taskChat(t), place: t.place, task: t, where: 'pane' } : { chat: p.chat, place: p.id, where: 'pane' }
  const close = () => setUI(t ? { pane: 'tasks' } : { pane: null })
  return (
    <PaneFrame flush head={() => (t ? <Hd back={{ label: 'Back to the task', run: () => setUI({ pane: 'tasks' }) }} title="Terminal" sub={t.name} /> : <Hd title="Terminal" pad={12} />)}>
      <div className="tdr" style={{ border: 0 }}>
        <div className="tbar">
          <span>{whereOf(thread)}</span>
          <IB icon="x" label="Close the terminal" onClick={close} />
        </div>
        <Term stream={shellKey(thread)} fill onEnd={close} />
      </div>
    </PaneFrame>
  )
}

/** the agent's own terminal in the chat's place, with a bar on top to switch back */
function AgentTerminal({ thread }: { thread: Thread }) {
  return (
    <>
      <div className="abar">
        <span>The terminal behind this {thread.task ? 'task' : 'chat'}</span>
        <Btn small onClick={() => switchView(thread.chat, false)}>View as chat</Btn>
      </div>
      <Term stream={thread.chat} fill />
    </>
  )
}

/** "Waiting at a prompt": an agent's session waits for input that is not one of the app's own cards. Never raised by
 *  reading the agent's screen: it is what a blocked report with no kind looks like. It opens the agent's terminal. */
function Stuck({ chat: own, thread }: { chat: Chat | undefined; thread: Thread }) {
  const snap = useSnap()
  if (!snap) return null
  const stuck = (t: Task) => t.blocked === 'prompt' && !t.archived && tstate(t) !== 'done'
  // each session that waits, with what opens its terminal; several fold into one banner (stuck.ts)
  const waits: (Prompt & { open: () => void })[] = []
  const view = (chat: string, t?: Task) => () => { if (t) openTask(t.id); switchView(chat, true) }
  if (thread.task) {
    if (stuck(thread.task)) waits.push({ key: 't', open: view(thread.chat) })
  } else {
    const p = placeOf(snap, thread.place)
    if (p?.needs && !!own?.blocked && !own.messages.some((m) => m.question && m.question.sent === undefined && !m.question.closed)) waits.push({ key: 'own', open: view(thread.chat) })
    for (const t of tasksIn(snap, thread.place).filter(stuck)) waits.push({ key: t.id, id: t.id, task: t.name, open: view(taskChat(t), t) })
  }
  if (!waits.length) return null
  return (
    <div className="banner">
      <I n="warn" c="c-ask" />
      <span className="n">{stuckWords(waits)}</span>
      {waits.length === 1 ? (
        <Btn small onClick={waits[0]!.open}>View as terminal</Btn>
      ) : (
        <Btn small aria-haspopup="menu" onClick={(e) => openMenu(e.currentTarget, promptLabels(waits).map((label, i) => ({ icon: 'prompt' as const, label, run: waits[i]!.open })), { label: 'Waiting at a prompt' })}>
          View as terminal<I n="down" c="s16" />
        </Btn>
      )}
    </div>
  )
}

export default definePlugin({
  name: 'terminal',
  setup(reg) {
    reg.panes.push({ id: 'terminal', View: TerminalPane })
    // folding or unfolding keeps the open terminal: drawer <-> the phone's Terminal screen
    followFold()
    reg.drawer.push({ when: (ui, thread) => !ui.phone && (thread.task ? ui.tterm : ui.term), View: Drawer })
    reg.chatBody.push({ when: (ui, thread) => !!ui.aterm[thread.chat], View: AgentTerminal })
    reg.chatTail.push({ order: 25, View: Stuck })
    // Terminal opens your own shell beside the chat; below a line, View as terminal swaps this chat for its agent's live
    // terminal (View as chat swaps back)
    reg.spaceMenu.push({ order: 5, rows: (_p, head) => (head ? [spaceTermRow(getState().ui)] : []) })
    reg.taskMenu.push({ order: 5, rows: (t, where) => (where === 'thread' ? [taskTermRow(getState().ui, t.id)] : []) })
    reg.spaceMenu.push({ order: 10, rows: (p, head) => [viewRow(getState().ui, p.chat, head)] })
    reg.taskMenu.push({ order: 10, rows: (t, where) => (where === 'thread' ? [viewRow(getState().ui, taskChat(t), true)] : []) })
    // Ctrl+` (VS Code's, Claude's) opens your own terminal, and works from inside one; Ctrl+Shift+` swaps the chat in
    // focus for its agent's terminal
    reg.commands.push(
      { id: 'terminal.mine', title: 'Open your terminal', area: 'Terminal', icon: 'prompt', keys: ['Ctrl+`'], terminal: true, words: 'shell console toggle close', run: () => { const t = focusTask(); if (t && !getState().ui.phone && getState().ui.pane === 'tasks') toggleTaskTerm(t.id); else toggleSpaceTerm() } },
      { id: 'terminal.view', title: 'View as terminal', area: 'Terminal', icon: 'viewswap', keys: ['Ctrl+Shift+`'], terminal: true, words: 'view as chat agent raw switch', run: () => { const c = focusChat(); if (c) switchView(c, !getState().ui.aterm[c]) } },
    )
  },
})

export { useMemo }
