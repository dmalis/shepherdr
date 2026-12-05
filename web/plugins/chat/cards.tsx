// The cards a chat shows when an agent needs the person, each a decision card (web/src/decision-card.tsx, ui-rebuild.md
// slice 1): a permission (the command, Decline, Allow once), a question with its choices as rows, a plan, a prompt only
// its terminal takes; and a secret asked for by name. Their words come from the agent's own request or its terminal.
// One answer settles it wherever it shows.
import { useState } from 'react'
import { copyText } from '@client/copy.ts'
import { focusBox } from '@client/commands.ts'
import { attempt, has, notice, openTask, useSnap } from '@client/kernel.ts'
import { switchView } from '../terminal/menu.ts'
import { Term } from '../terminal/client.tsx'
import { press, waiting } from '@client/pending.ts'
import { ActBtn, ActError, Btn, I, IB, Seg, useCardActs } from '@client/ui.tsx'
import { DecisionCard, DecisionDone, type DecisionOption, type OwnWords } from '@client/decision-card.tsx'
import type { Question, SecretAsk, Snapshot } from '@shared/types.ts'
import { terminalQuestion } from '@shared/alerts.ts'
import { promptAdvice } from '@shared/prompt-advice.ts'
import { machineLabel, placeDown, placeOf, spaceLabel } from '@shared/view.ts'
import { SignInCard } from './sign-in.tsx'
import { TrustTip } from './trust-tip.tsx'
import { Markdown } from './markdown.tsx'
import { PromptBody } from './prompt-body.tsx'
import { PastQuestion, PastSecret } from './last-known.tsx'
import { isPast } from '@client/past.ts'

/** a quiet line where a card was, once it is settled */
export function DoneRow({ icon = 'check', children }: { icon?: 'check' | 'warn'; children: React.ReactNode }) {
  return (
    <div className="donerow">
      <I n={icon} c="s16" />
      {children}
    </div>
  )
}

/** the design system's code block: the code, and a copy button */
export function Code({ text }: { text: string }) {
  return (
    <div className="code">
      <code>{text}</code>
      <IB icon="copy" label="Copy" onClick={(e) => void copyText(text, e.currentTarget).then((ok) => ok && notice('Copied'))} />
    </div>
  )
}

const answer = (chat: string, q: Question, body: Record<string, unknown>) => attempt({ type: 'answer', chat, question: q.id, ...body })

/** #600 (layer 11c): a trust, permission or sign-in prompt's recommendation, a quiet line of words: never an answer */
export function Advice({ q }: { q: Question }) {
  const words = promptAdvice(q)
  return words ? <span className="s advice">{words}</span> : null
}

/** who asks, in the card's quiet line: its task's title, or Shepherdr in a space's own chat */
export function askerOf(snap: Snapshot | null, q: Question, chat: string): string {
  if (q.by) return q.by.title || q.by.ref
  const t = snap?.tasks.find((x) => (x.agent?.chat ?? `${x.id}/worker`) === chat)
  if (t) return t.name
  return snap?.places.some((p) => p.chat === chat) ? 'Shepherdr' : ''
}

/** the question's one line, whatever its shape: its title, its first part's, a plan's */
export const questionTitle = (q: Question) => q.title || q.parts?.[0]?.title || (q.kind === 'Plan' || q.plan ? 'A plan to approve' : '') || 'A question for you'

/** why it waits, and for whom (11b): its own words when the agent gave some, else who waits on your answer */
export function questionWhy(q: Question, who: string): string {
  if (q.why && q.command === undefined) return q.why
  const it = who || 'Its agent'
  if (q.kind === 'Plan' || q.plan) return `${it} waits for you to approve its plan, or say what to change.`
  return `${it} waits for your answer.`
}

/** a choice's row: its words, what it changes (its description), and its recommendation */
const optionOf = (c: Question['choices'][number], i: number, o: Partial<DecisionOption> = {}): DecisionOption =>
  ({ id: `c${i}`, label: c.label, ...(c.description ? { changes: c.description } : {}), ...(c.recommended ? { recommended: true } : {}), ...o })

/** A question only the agent's own screen can take: Codex's questions, a CLI's start or folder-trust screen. Shepherdr
 *  never presses keys in an agent's menus (Nothing that risks a ban, docs/agents-and-terms.md): the card says what it
 *  asks and opens the terminal for you to answer there. Hook asks (Claude Code's documented hooks) keep their buttons.
 *  A decision card of the prompt kind: its choices are said, to read, never pressed here (VISION promise 5). */
function TerminalCard({ q, chat, who, since, flat, readOnly }: { q: Question; chat: string; who: string; since?: number; flat?: { labelledBy: string }; readOnly?: string }) {
  const [showTerminal, setShowTerminal] = useState(false)
  const terminal = q.terminalChat ?? q.by?.chat ?? chat
  const context = q.screen?.startsWith(q.title + '\n') ? q.screen.slice(q.title.length).trimStart() : q.screen
  return (
    <DecisionCard
      id={q.id}
      kind="prompt"
      who={who}
      since={since}
      title={q.title || 'It asks you something'}
      why={q.onlyTerminal ?? 'Only you can answer it, in its own terminal: no agent answers it for you.'}
      flat={flat}
      readOnly={readOnly}
      options={q.choices.map((c, i) => optionOf(c, i))}
      readChoices
      actions={has('terminal') ? (
        <Btn kind="pri" onClick={() => {
          if (q.terminalChat) { setShowTerminal(!showTerminal); return }
          if (q.by) openTask(q.by.chat.slice(0, -7))
          switchView(terminal, true)
        }}>{showTerminal ? 'Close terminal' : 'Answer in the terminal'}</Btn>
      ) : undefined}
      data={{ 'data-ask': '', 'data-trust': q.trust ? '' : undefined }}
      className="dc-term"
    >
      {q.trust ? <><span>{q.trust.waits}</span><span>{q.trust.allows}</span></>
        : context ? <span style={{ whiteSpace: 'pre-line' }}>{context}</span>
        : q.parts?.map((p) => <span key={p.title}>{p.title}</span>)}
      <Advice q={q} />
      {!has('terminal') && !readOnly && <span className="s">Answer in the terminal.</span>}
      {showTerminal && <Term stream={terminal} />}
      <TrustTip q={q} />
    </DecisionCard>
  )
}

/** A question, a permission or a plan from an agent, as a decision card. `place`: the space its task is in (for "On vm,
 *  in garden-app"). `past`: its chat is last known (fork #596): an open one shows as history, to read, with no buttons.
 *  `since`: when it was asked (its message's time). `flat`: inside its folded row on the chat's pinned bar, which says the
 *  question and who asks. */
/** down: its machine can't be read now (the pinned bar's stale row says which): readable, nothing to press */
export function QuestionCard({ q, chat, place, past = false, since, flat, down }: { q: Question; chat: string; place?: string; past?: boolean; since?: number; flat?: { labelledBy: string }; down?: string }) {
  const snap = useSnap()
  // its buttons answer at once and wait together (pending.ts), until the answer shows on the card
  const acts = useCardActs(`q:${q.id}`, `${q.sent ?? ''}|${q.closed ?? ''}`)
  const busy = waiting(acts.now)
  const [part, setPart] = useState(0)
  const [picked, setPicked] = useState<number[]>([])
  const [answers, setAnswers] = useState<Step[]>([])
  // your own words opened: a box on the card for them
  const [other, setOther] = useState<string | null>(null)
  const m = snap && place ? placeDown(snap, place) : undefined
  const who = askerOf(snap, q, chat)
  if ((past || isPast(q)) && q.sent === undefined && !q.closed) return <PastQuestion q={q} why={isPast(q) ? 'kept' : 'lost'} who={who} since={since} />
  if (q.login) return m ? <DoneRow icon="warn">Can't reach {m.name}: this waits until the link is back</DoneRow> : <SignInCard key={q.id} question={q} login={q.login} />
  if (q.sent !== undefined && q.command !== undefined) return <DecisionDone id={q.id} title={q.title || 'Run a command'} said={q.sent === 0 ? 'You allowed this' : 'You declined this'} />
  // answered: the question and your answer, one quiet line (the agent's reply follows it in the chat)
  if (q.sent !== undefined) return <DecisionDone id={q.id} title={questionTitle(q)} said={`You answered: ${q.said || q.choices[q.sent]?.label || 'Answered'}`} />
  if (q.closed) return <DecisionDone id={q.id} icon="minus" title={questionTitle(q)} said={q.closed} />
  // its machine out of reach: the question to read, and that its answer waits for the link (a terminal's too)
  const unreachable = m?.name ?? down
  const readOnly = unreachable ? `Can’t reach ${unreachable}: this waits until the link is back` : undefined
  if (terminalQuestion(q)) return <TerminalCard q={q} chat={chat} who={who} since={since} flat={flat} readOnly={readOnly} />
  const base = { id: q.id, who, since, flat, acts, readOnly, data: { 'data-ask': '' } } as const

  /** a pick that sends its answer */
  const send = (body: Record<string, unknown>) => async () => answer(chat, q, body)
  // a question's own two ways out (#1560): your own words typed on the card, and "Chat about this", which answers
  // nothing (the agent hears you want to talk it over) and puts you in the chat's box
  const talk = () => {
    if (focusBox(chat)) return
    const t = q.by && snap?.tasks.find((x) => x.agent?.chat === chat)
    if (t) openTask(t.id)
    setTimeout(() => focusBox(chat), 300)
  }
  // body: what your own words answer (the card's last step); else a step of several, where they go on to the next
  const own = (body: ((o: string) => Record<string, unknown>) | null, onward?: (o: string) => void): OwnWords | null =>
    !q.other ? null : {
      ...(q.queued && !q.choices.length ? { label: 'Type an answer…' } : {}),
      open: other !== null,
      onOpen: () => setOther(''),
      box: other === null ? null : (
        <OtherBox
          value={other}
          set={setOther}
          busy={busy}
          last={!!body}
          own
          go={(o) => (body ? void press(acts.card, acts.at, 'other', () => answer(chat, q, body(o.trim()))) : onward?.(o.trim()))}
          button={body ? <ActBtn acts={acts} id="other" kind="pri" disabled={!other.trim()} busy="Sending…" run={send(body(other.trim()))}>Send</ActBtn> : <Btn kind="pri" disabled={!other.trim()} onClick={() => onward?.(other.trim())}>Next</Btn>}
        />
      ),
    }
  const talkBtn = q.other && !q.queued && other === null ? <ActBtn acts={acts} id="talk" busy="Sending…" run={async () => { const why = await answer(chat, q, { talk: true }); if (!why) talk(); return why }}>Chat about this</ActBtn> : undefined
  // a permission: the command, Decline, Allow once
  if (q.command !== undefined) {
    const p = snap && place ? placeOf(snap, place) ?? snap.places.find((x) => x.id === place) : undefined
    return (
      <DecisionCard {...base} kind="prompt" title={q.title || 'Run a command'}
        why={p && snap ? `On ${machineLabel(snap, p.machine)}, in ${spaceLabel(snap, p.id).replace(/^#/, '')}. ${who || 'Its agent'} waits until you allow it or decline.` : `${who || 'Its agent'} waits until you allow it or decline.`}
        actions={<>
          <ActBtn acts={acts} id="decline" busy="Declining…" run={send({ choice: 1 })}>Decline</ActBtn>
          <ActBtn acts={acts} id="allow" kind="pri" busy="Allowing…" run={send({ choice: 0 })}>Allow once</ActBtn>
        </>}>
        <PromptBody why={q.why} command={q.command}><Code text={q.command} /></PromptBody>
        <Advice q={q} />
      </DecisionCard>
    )
  }
  // a plan: what it will do, then its own choices (Keep planning, Approve)
  if (q.kind === 'Plan' || q.plan) {
    return (
      <DecisionCard {...base} kind="question" title={q.title || 'A plan to approve'} why={questionWhy(q, who)}
        actions={<>
          {q.choices.slice(1).map((c, i) => <ActBtn key={i} acts={acts} id={`c${i + 1}`} busy="Sending…" run={send({ choice: i + 1 })}>{c.label}</ActBtn>)}
          <ActBtn acts={acts} id="c0" kind="pri" busy="Sending…" run={send({ choice: 0 })}>{q.choices[0]?.label ?? 'Approve'}</ActBtn>
        </>}>
        {q.plan && <Markdown text={q.plan} />}
      </DecisionCard>
    )
  }
  // several questions in one: one at a time, each with its choices
  if (q.parts?.length) {
    const cur = q.parts[part]!
    const next = (a: Step) => {
      setPicked([])
      setOther(null)
      setAnswers([...answers, a])
      setPart(part + 1)
    }
    // the last part's answer sends them all: its row shows it going
    const last = part + 1 === q.parts.length
    const toggle = (i: number) => setPicked(picked.includes(i) ? picked.filter((x) => x !== i) : [...picked, i])
    return (
      // under the pinned bar's row (the first step's question) a later step shows its own; the step after an answer takes
      // the focus its pick had
      <DecisionCard {...base} flat={flat && { ...flat, showTitle: part > 0 }} focusFirst={part > 0} kind="question" step={`${part + 1} of ${q.parts.length}`} title={cur.title} why={part === 0 ? questionWhy(q, who) : undefined}
        several={cur.multi}
        options={other !== null ? [] : cur.choices.map((c, i) => optionOf(c, i, cur.multi ? { id: `p${i}`, on: picked.includes(i), pick: () => toggle(i) }
          : last ? { id: `p${i}`, run: send({ answers: [...answers, { choice: i }] }) } : { id: `p${i}`, pick: () => next({ choice: i }) }))}
        own={own(last ? (o) => ({ answers: [...answers, { other: o }] }) : null, (o) => next({ other: o }))}
        actions={cur.multi && other === null ? (last
          ? <ActBtn acts={acts} id="last" kind="pri" disabled={!picked.length} busy="Sending…" run={send({ answers: [...answers, { choices: picked }] })}>Send</ActBtn>
          : <Btn kind="pri" disabled={busy || !picked.length} onClick={() => next({ choices: picked })}>Next</Btn>) : undefined}
        key={part}
      />
    )
  }
  // several may be picked: each row ticks, Send sends them
  if (q.multi) {
    const toggle = (i: number) => setPicked(picked.includes(i) ? picked.filter((x) => x !== i) : [...picked, i])
    return (
      <DecisionCard {...base} kind="question" title={q.title} why={questionWhy(q, who)} several
        options={other !== null ? [] : q.choices.map((c, i) => optionOf(c, i, { on: picked.includes(i), pick: () => toggle(i) }))}
        own={own((o) => ({ other: o }))}
        actions={other === null ? <>{talkBtn}<ActBtn acts={acts} id="send" kind="pri" disabled={!picked.length} busy="Sending…" run={send({ choices: picked })}>Send</ActBtn></> : undefined}
      />
    )
  }
  // a question with its choices: a tap on one answers it; your own words, or the chat, answer it too
  return (
    <DecisionCard {...base} kind="question" title={q.title} why={questionWhy(q, who)}
      options={other !== null ? [] : q.choices.map((c, i) => optionOf(c, i, { run: send({ choice: i }) }))}
      own={own((o) => ({ other: o }))}
      actions={talkBtn}
    />
  )
}
/** one step's answer on a card of several: a pick, picks, or your own words */
type Step = { choice?: number; choices?: number[]; other?: string }

/** "Other…" opened: a one-line box for your own answer, Cancel, and Send (Next on a step that isn't the last); Enter
 *  does the same, Escape cancels */
/** label: what to type (Your answer); own: its Escape stops here (an Escape that reaches the pinned bar's panel closes it) */
export function OtherBox({ value, set, busy, last, go, button, label = 'Your answer', own }: { value: string; set: (v: string | null) => void; busy: boolean; last: boolean; go: (v: string) => void; button: React.ReactNode; label?: string; own?: true }) {
  return (
    <div className="oth">
      <input
        className="inp"
        name="other"
        aria-label={label}
        placeholder={label}
        autoComplete="off"
        // in a layer (the pinned bar's panel), its Escape goes back to the choices before the layer closes (overlay.tsx);
        // `own` stops it in the page too, where an Escape that bubbles up does something else
        data-own-escape=""
        enterKeyHint={last ? 'send' : 'next'}
        // eslint-disable-next-line jsx-a11y/no-autofocus
        autoFocus
        disabled={busy}
        value={value}
        onChange={(e) => set(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') return void (own && e.stopPropagation(), set(null))
          if (e.key !== 'Enter' || e.nativeEvent.isComposing || !value.trim() || busy) return
          e.preventDefault()
          go(value)
        }}
      />
      <div className="acts">
        <Btn disabled={busy} onClick={() => set(null)}>Cancel</Btn>
        {button}
      </div>
    </div>
  )
}

/** An agent asks for a secret by name: you type it into a masked box and it goes straight to the vault. The agent
 *  never sees it. */
export function SecretCard({ ask, chat, past = false }: { ask: SecretAsk; chat: string; past?: boolean }) {
  const [value, setValue] = useState('')
  const [level, setLevel] = useState(ask.levels[0]?.id ?? 'all')
  const acts = useCardActs(`secret:${ask.id}`, ask.saved ?? '')
  if (ask.saved) return <DoneRow>{ask.saved}</DoneRow>
  // fork #596: shown from before the link went, or kept from before: what it asked, nothing to save or decline
  if (past || isPast(ask)) return <PastSecret ask={ask} why={isPast(ask) ? 'kept' : 'lost'} />
  const put = (v: string | null) => attempt({ type: 'secret', level, name: ask.name, value: v, card: { chat, id: ask.id } })
  return (
    <div className="card" data-card={ask.id}>
      <span className="t">A secret: {ask.name}</span>
      {ask.askers ? ask.askers.map((x, i) => <span key={i} className="s">{x.who}{x.why ? `: ${x.why}` : ''}</span>) : ask.why && <span className="s">{ask.why}</span>}
      <input className="inp" type="password" name="secret" aria-label={ask.name} placeholder="Paste it here" autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && value && !waiting(acts.now) && void press(acts.card, acts.at, 'save', () => put(value))} />
      {ask.levels.length > 1 && <Seg label="Who may use it" values={ask.levels.map((l) => l.label)} value={ask.levels.find((l) => l.id === level)?.label ?? ''} onChange={(v) => setLevel(ask.levels.find((l) => l.label === v)?.id ?? level)} />}
      <div className="acts">
        <ActBtn acts={acts} id="decline" busy="Declining…" run={() => put(null)}>Decline</ActBtn>
        <ActBtn acts={acts} id="save" kind="pri" disabled={!value} busy="Saving…" run={() => put(value)}>Save</ActBtn>
      </div>
      <ActError acts={acts} />
    </div>
  )
}
