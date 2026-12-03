// The design pass's prototypes (?case=design, dmalis/shepherdr#996): still scenes, one per direction, for the chat,
// tasks and cards. Drawn with the app's own tokens and classes (ds.css) and icon set, with the demo day's words; no
// plugin, kernel or record is used, so nothing here is product code. Which direction was picked, and why:
// docs/specs/ui-rebuild.md. Screenshots: `bun web/demo/shots.ts web/demo/design/shots.json --out <dir>`.
import { createRoot } from 'react-dom/client'
import type { ReactNode } from 'react'
import { IC, type IconName } from '../../src/icons.ts'

const phone = window.innerWidth < 768
const cx = (...c: (string | false | undefined)[]) => c.filter(Boolean).join(' ')
const I = ({ n, c }: { n: IconName; c?: string }) => <svg className={cx('i', c)} viewBox="0 0 20 20" aria-hidden="true" dangerouslySetInnerHTML={{ __html: IC[n] }} />

// ---------------------------------------------------------------- the frame

function Side() {
  const sp = (n: string, needs?: number, on?: boolean) => (
    <div className="row" aria-current={on || undefined}><I n="hash" /><span className="n">{n}</span>{needs ? <span className="cnt needs">{needs}</span> : null}</div>
  )
  return (
    <nav className="dz-side" aria-label="Spaces">
      <div className="dz-brand">Shepherdr</div>
      <div className="row"><I n="layers" /><span className="n">Everything</span><span className="cnt needs">5</span></div>
      <div className="lab">mac-mini</div>
      {sp('shop', 4, true)}{sp('blog')}{sp('docs', 1)}
      <div className="lab">vm</div>
      {sp('garden-app')}{sp('customer-portal')}
    </nav>
  )
}

function Tabs({ on }: { on: 'Chat' | 'Tasks' | 'Today' | 'Work' }) {
  const all = on === 'Today' || on === 'Work' ? (['Today', 'Projects', 'Search'] as const) : (['Chat', 'Tasks', 'Artifacts', 'Files', 'Changes'] as const)
  const icon: Record<string, IconName> = { Chat: 'chat', Tasks: 'tasks', Artifacts: 'doc', Files: 'folder', Changes: 'branch', Today: 'ask', Projects: 'layers', Search: 'search' }
  const lit = on === 'Work' ? 'Projects' : on
  return (
    <nav className="dz-tabs" aria-label="Views">
      {all.map((t) => <span key={t} className={cx(t === lit && 'on')}><I n={icon[t]!} />{t}{t === 'Tasks' || t === 'Today' ? <b className="cnt needs">{NEEDS.length}</b> : null}</span>)}
    </nav>
  )
}

/** a scene: on a desktop the space list, the main column and a pane; on a phone the one column that matters */
function Frame({ main, pane, phoneShows = 'main', tab = 'Chat', side = true, tall }: { tall?: boolean; main: ReactNode; pane?: ReactNode; phoneShows?: 'main' | 'pane'; tab?: 'Chat' | 'Tasks' | 'Today' | 'Work'; side?: boolean }) {
  if (phone) return <div className={cx('app tap phone dz', tall && 'tall')} style={{ gridTemplateRows: 'minmax(0,1fr) auto' }}>{phoneShows === 'pane' ? pane : main}<Tabs on={tab} /></div>
  return <div className={cx('app dz', pane && 'withpane', tall && 'tall')} style={side ? undefined : { gridTemplateColumns: pane ? 'minmax(0,1fr) var(--pane-w)' : '1fr' }}>{side && <Side />}{main}{pane}</div>
}

function SpaceHead({ extra }: { extra?: ReactNode }) {
  return (
    <header className="dz-hd">
      {phone && <span className="ib"><I n="burger" /></span>}
      <div className="grow"><div className="t"># shop</div><div className="s">2 working · 2 next</div></div>
      {extra}
      {!phone && <><span className="ib"><I n="doc" /></span><span className="ib"><I n="folder" /></span><span className="ib"><I n="tasks" /><span className="cnt needs">{NEEDS.length}</span></span></>}
    </header>
  )
}

function Box({ ph = 'Message #shop', answering }: { ph?: string; answering?: ReactNode }) {
  return (
    <div className="dz-box">
      {answering && <div className="dz-ans">{answering}</div>}
      <span className="ph">{ph}</span>
      <div className="bar"><span className="ib"><I n="plus" /></span><span className="grow" /><span className="ib"><I n="mic" /></span><span className="dz-send"><I n="send" /></span></div>
    </div>
  )
}

// ---------------------------------------------------------------- the day's words, shared by every scene

const Q = {
  task: 'Switch payment provider',
  q: 'Which provider should I switch to?',
  why: 'Waits for you: which provider to pay is yours to decide in this repo.',
  opts: [
    { n: 'Stripe', s: 'Already sends your invoices. Live this week.', rec: true },
    { n: 'Adyen', s: 'Cheaper above 50k a month, after about two weeks of paperwork.' },
  ],
}

const Tick = ({ two, clock }: { two?: boolean; clock?: boolean }) => (
  <span className="dz-tk" aria-label={clock ? 'Waiting' : two ? 'Delivered' : 'Not yet confirmed'}>{clock ? <I n="clock" /> : <I n={two ? 'checks' : 'check'} c={two ? 'ok' : undefined} />}</span>
)

/** the chat as it reads once every task is one line (#898) and every message carries its marks (#837) */
function Talk({ under = true }: { under?: boolean }) {
  return (
    <>
      <div className="dz-day">Today</div>
      <div className="dz-qls">
        <div className="dz-ql"><I n="merged" c="c-ready" /><span><b>Fix cart rounding</b> · merged into main</span></div>
        <div className="dz-ql"><I n="ready" c="c-ready" /><span><b>Faster product search</b> · waits for you to merge it · <span className="go">Open</span></span></div>
        <div className="dz-ql"><I n="chat" /><span><b>Product page copy</b> asked Shepherdr: “Keep the title under 60 characters?” · answered: Yes · <I n="checks" c="c-mute" /></span></div>
      </div>
      <div className="dz-run">
        <div className="b mine">Can you check the thumbnails on a slow phone too?<Tick two /></div>
        <div className="b mine">And keep the old ones as a fallback.<Tick /></div>
      </div>
      <div className="b">On it: the thumbnails go to Bigger checkout button on phones. Search is done and waits for your merge, and the payment switch needs your pick. I’d go with Stripe.</div>
      <div className="dz-qls">
        <div className="dz-ql"><I n="working" c="c-working" /><span><b>Bigger checkout button on phones</b> · started from your message</span></div>
        <div className="dz-ql"><I n="warn" c="c-working" /><span><b>Search suggestions as you type</b> · <span className="w">merge failed</span>: an earlier merge may still be running · <span className="go">Open</span></span></div>
      </div>
      <div className="dz-run">
        <div className="b mine">Then the checkout button.<Tick clock /></div>
        {under && <div className="dz-under"><I n="clock" />Waiting: it is working</div>}
      </div>
    </>
  )
}

function Sugs() {
  return <div className="dz-sugs"><span className="chip" style={{ display: 'inline-flex', alignItems: 'center' }}>Go with Stripe</span><span className="chip" style={{ display: 'inline-flex', alignItems: 'center' }}>status?</span></div>
}

/** a decision as a card (Cards A): the question, why it waits and for whom, the recommendation, what each choice changes,
 *  room for your own words */
function DecisionCard({ flat }: { flat?: boolean }) {
  return (
    <section className={cx('dz-card', flat && 'flat')} aria-label={Q.q}>
      <div className="kicker"><I n="ask" c="c-red" /><span className="needs">Needs you</span>· {Q.task} · 2h</div>
      <div className="q">{Q.q}</div>
      <div className="why">{Q.why}</div>
      <div className="dz-opts" role="radiogroup">
        {Q.opts.map((o) => (
          <button type="button" key={o.n} className="dz-opt" role="radio" aria-checked="false"><span className="rad" /><span className="n">{o.n}{o.rec && <span className="dz-rec">Recommended</span>}</span><span className="s">{o.s}</span></button>
        ))}
      </div>
      <div className="dz-own"><I n="pen" />Or answer in your own words…</div>
    </section>
  )
}

// ---------------------------------------------------------------- Chat A: the stack above the box

function ChatA({ open }: { open?: boolean }) {
  const stack = (
    <div className="dz-stack">
      <div className="in">
        <div className="top">
          <span className="cnt needs">{PINNED.length}</span>
          <div className="grow">
            <div className="q">{open ? 'For you' : Q.q}</div>
            {!open && <div className="who">{Q.task} · and 2 more</div>}
          </div>
          {open ? <span className="dz-pager"><span className="ib"><I n="back" /></span>1 of 3<span className="ib"><I n="right" /></span></span> : <span className="ib"><I n="up" /></span>}
        </div>
        {open && <DecisionCard flat />}
      </div>
    </div>
  )
  return (
    <Frame main={
      <main className="dz-main">
        <SpaceHead />
        <div className="dz-scroll"><div className="dz-col"><Talk /></div></div>
        <div className="dz-foot"><div className="dz-col" style={{ padding: 0, gap: 0 }}>{stack}{!open && <Sugs />}<Box answering={open ? <><I n="reply" />Answering <b>{Q.task}</b></> : undefined} /></div></div>
      </main>
    } />
  )
}

// ---------------------------------------------------------------- Chat B: the pinned bar under the header

const PINNED = [
  { i: 'ask' as IconName, c: 'c-red', n: Q.q, s: `${Q.task} · recommends Stripe`, v: '2h' },
  { i: 'term' as IconName, c: 'c-red', n: 'Allow a command in its terminal', s: 'Bigger checkout button on phones · only you can answer it', v: '5m' },
  { i: 'ask' as IconName, c: 'c-red', n: 'Enter the sign-in code', s: 'Download last month’s invoices · in its browser', v: '4m' },
  { i: 'ready' as IconName, c: 'c-ready', n: 'Merge Faster product search into main?', s: 'Checks passed · 2 review rounds · proof', v: '8h' },
]

function PinBar({ expanded }: { expanded?: boolean }) {
  return (
    <button type="button" className="dz-pin" aria-expanded={expanded} aria-label={`${PINNED.length} things for you. First: ${Q.q}`}><div className="in">
      <span className="ticks" aria-hidden="true">{PINNED.map((p, k) => <i key={p.n} className={cx(k === 0 && 'on')} />)}</span>
      <div className="grow">
        <div className="l1"><span className="kind">For you · {PINNED.length}</span> · {Q.q}</div>
        <div className="l2">{Q.task}</div>
      </div>
      <span className="ib"><I n={expanded ? 'x' : 'down'} /></span>
    </div></button>
  )
}

function ChatB({ open }: { open?: boolean }) {
  const list = (
    <>
      {PINNED.map((p, k) => (
        <button type="button" key={p.n} className={cx('dz-nrow', k === 0 && 'open')}>
          <I n={p.i} c={p.c} /><span className="n">{p.n}</span><span className="v">{p.v}</span><span className="s">{p.s}</span>
        </button>
      ))}
    </>
  )
  const sheet = phone ? (
    <><div className="dz-scrim" /><div className="dz-sheet" role="dialog" aria-label="For you"><span className="grab" /><DecisionCard flat /><div className="lab" style={{ padding: '4px 0 0' }}>{PINNED.length - 1} more for you</div><div style={{ display: 'grid', margin: '0 -8px' }}>{PINNED.slice(1).map((p) => (
      <button type="button" key={p.n} className="dz-nrow"><I n={p.i} c={p.c} /><span className="n">{p.n}</span><span className="v">{p.v}</span><span className="s">{p.s}</span></button>
    ))}</div></div></>
  ) : (
    <div className="dz-pop" role="dialog" aria-label="For you"><div style={{ display: 'grid', gridTemplateColumns: '260px minmax(0,1fr)', gap: 12 }}><div style={{ display: 'grid', alignContent: 'start' }}>{list}</div><DecisionCard /></div></div>
  )
  return (
    <Frame main={
      <main className="dz-main">
        <SpaceHead />
        <div className="dz-rel" style={{ position: 'relative' }}>
          <PinBar expanded={open} />
          <div className="dz-scroll"><div className="dz-col"><Talk /></div></div>
          {open && sheet}
        </div>
        <div className="dz-foot"><div className="dz-col" style={{ padding: 0, gap: 0 }}><Sugs /><Box /></div></div>
      </main>
    } />
  )
}

// ---------------------------------------------------------------- Chat C: in the flow

function ChatC() {
  return (
    <Frame main={
      <main className="dz-main">
        <SpaceHead extra={<span className="btn s" style={{ gap: 6 }}><span className="cnt needs">{PINNED.length}</span>For you</span>} />
        <div className="dz-rel" style={{ gridTemplateRows: 'minmax(0,1fr)' }}>
          <div className="dz-scroll"><div className="dz-col">
            <Talk under={false} />
            <DecisionCard />
          </div></div>
          <span className="dz-jump"><span className="dot" />2 more for you above<I n="up" /></span>
        </div>
        <div className="dz-foot"><div className="dz-col" style={{ padding: 0, gap: 0 }}><Box /></div></div>
      </main>
    } />
  )
}

// ---------------------------------------------------------------- the tasks

type T = { i: IconName; c?: string; n: string; s: string; v: string; where?: string; act?: string; pri?: boolean }
const NEEDS: T[] = [
  { i: 'ask', c: 'c-red', n: 'Switch payment provider', s: 'Which provider, Stripe or Adyen?', v: '2h', where: 'shop', act: 'Answer' },
  { i: 'term', c: 'c-red', n: 'Bigger checkout button on phones', s: 'Wants to run a command: only you can allow it', v: '5m', where: 'shop', act: 'Open terminal' },
  { i: 'ask', c: 'c-red', n: 'Download last month’s invoices', s: 'Needs your hands: enter the sign-in code', v: '4m', where: 'shop', act: 'Open browser' },
  { i: 'ready', c: 'c-ready', n: 'Faster product search', s: 'Merge into main? Checks passed, proof attached', v: '8h', where: 'shop', act: 'Merge into main', pri: true },
]
const WORKING: T[] = [
  { i: 'working', c: 'c-working', n: 'Product page copy', s: 'Review round 2 of 2', v: '12m', where: 'shop' },
  { i: 'working', c: 'c-working', n: 'Gift cards at checkout', s: 'Writing tests', v: '25m', where: 'shop' },
  { i: 'clock', c: 'c-mute', n: 'Search suggestions as you type', s: 'With Shepherdr · an earlier merge may still be running', v: '1h', where: 'shop' },
]
const NEXT: T[] = [
  { i: 'next', c: 'c-mute', n: 'Order history export', s: 'After Product page copy', v: '', where: 'shop' },
  { i: 'next', c: 'c-mute', n: 'Address autocomplete', s: 'Starts tomorrow at 09:00', v: '', where: 'shop' },
]
const DONE: T[] = [
  { i: 'merged', c: 'c-ready', n: 'Fix cart rounding', s: 'Merged into main', v: '9:02', where: 'shop' },
  { i: 'merged', c: 'c-ready', n: 'Reactions on reviews', s: 'Merged · 1 change after the merge', v: '8:15', where: 'shop' },
]

/** Tasks A (Linear): one line a task on a desktop, two on a phone; grouped by who acts */
function RowA({ t, on }: { t: T; on?: boolean }) {
  if (phone) return <button type="button" className="dz-trow two" aria-current={on || undefined}><I n={t.i} c={t.c} /><span className="n"><b>{t.n}</b><span className={cx(t.c === 'c-red' && 'needs')}>{t.s}</span></span><span className="v">{t.v}</span></button>
  return <button type="button" className="dz-trow" aria-current={on || undefined}><I n={t.i} c={t.c} /><span className="n"><b>{t.n}</b><span className={cx(t.c === 'c-red' && 'needs')}>{t.s}</span></span><span className="v">{t.v}</span></button>
}
const Group = ({ n, count, needs }: { n: string; count: number; needs?: boolean }) => <div className="dz-grp">{n}<span className={cx('cnt', needs && 'needs')}>{count}</span></div>

function TasksHead({ title = 'Tasks', right }: { title?: string; right?: ReactNode }) {
  return <header className="dz-hd"><div className="grow"><span className="t">{title}</span></div>{right ?? <><span className="ib"><I n="filter" /></span>{!phone && <span className="ib"><I n="x" /></span>}</>}</header>
}

function TasksA() {
  const list = (
    <aside className="dz-pane" style={phone ? { borderLeft: 0 } : undefined}>
      <TasksHead />
      <div className="dz-scroll"><div className="dz-tl">
        <Group n="Needs you" count={4} needs />{NEEDS.map((t, k) => <RowA key={t.n} t={t} on={k === 3 && !phone} />)}
        <Group n="Working" count={3} />{WORKING.map((t) => <RowA key={t.n} t={t} />)}
        <Group n="Up next" count={2} />{NEXT.map((t) => <RowA key={t.n} t={t} />)}
        <Group n="Done today" count={2} />{DONE.map((t) => <RowA key={t.n} t={t} />)}
      </div></div>
    </aside>
  )
  return <Frame main={<ChatMain />} pane={list} phoneShows="pane" tab="Tasks" />
}

function ChatMain() {
  return <main className="dz-main"><SpaceHead /><div className="dz-scroll"><div className="dz-col"><Talk /></div></div><div className="dz-foot"><div className="dz-col" style={{ padding: 0 }}><Box /></div></div></main>
}

/** Tasks B (GitHub's notifications and pull request list): two lines, the one next action on the row */
function TasksB() {
  const row = (t: T) => (
    <div key={t.n} className="dz-trow two" role="group" aria-label={t.n}>
      <I n={t.i} c={t.c} />
      <span className="n"><b>{t.n}</b><span className={cx(t.c === 'c-red' && 'needs')}>{t.s}</span></span>
      <span className="v">{t.v}</span>
      {t.act && <span className="act"><span className={cx('btn s', t.pri && 'pri')}>{t.act}</span>{t.pri && <span className="btn s">Not now</span>}</span>}
    </div>
  )
  const list = (
    <aside className="dz-pane" style={phone ? { borderLeft: 0 } : undefined}>
      <TasksHead right={<><span className="seg" style={{ marginRight: 4 }}><button type="button" aria-pressed="true">For you</button><button type="button">Everything</button></span><span className="ib"><I n="filter" /></span></>} />
      <div className="dz-scroll"><div className="dz-tl">
        <Group n="For you" count={4} needs />{NEEDS.map(row)}
        <Group n="Everything else" count={7} />{[...WORKING, ...NEXT].map((t) => <RowA key={t.n} t={t} />)}
      </div></div>
    </aside>
  )
  return <Frame main={<ChatMain />} pane={list} phoneShows="pane" tab="Tasks" />
}

/** Tasks C (from the developer's Codex sketch): Work inside the project, Now · Next · Done */
function TasksC() {
  const list = (
    <main className="dz-main">
      <header className="dz-hd">
        {phone && <span className="ib"><I n="back" /></span>}
        <div className="grow"><div className="t">shop · Work</div><div className="s">2 working · 1 waits on Shepherdr · 2 next</div></div>
        {!phone && <span className="seg"><button type="button">Chat</button><button type="button" aria-pressed="true">Work</button></span>}<span className="seg"><button type="button" aria-pressed="true">Now</button><button type="button">Next</button><button type="button">Done</button></span>
      </header>
      <div className="dz-scroll"><div className="dz-tl" style={{ maxWidth: 760, margin: '0 auto', width: '100%' }}>
        <Group n="Needs you" count={4} needs />{NEEDS.map((t) => <RowA key={t.n} t={t} />)}
        <Group n="Underway" count={3} />{WORKING.map((t) => <RowA key={t.n} t={t} />)}
        <div className="dz-grp">Since you last looked</div>{DONE.map((t) => <RowA key={t.n} t={t} />)}
      </div></div>
      <div />
    </main>
  )
  return <Frame main={list} tab="Work" />
}

// ---------------------------------------------------------------- the task page

function TaskHead({ tabs }: { tabs?: boolean }) {
  return (
    <>
      <div className="dz-th">
        <div className="row1">
          <span className="ib" style={{ marginLeft: -8 }}><I n="back" /></span>
          <div className="grow">
            <div className="where">shop · mac-mini</div>
            <div className="t">Faster product search</div>
            <div className="st"><I n="ready" c="c-ready" />Ready: waits for you to merge it · PR #212</div>
          </div>
          <span className="ib"><I n="dots" /></span>
        </div>
      </div>
      {tabs && <div className="dz-ptabs"><span className="on">Hand-in</span><span>Chat</span><span>Start card</span><span>Reviews 2</span><span>Changes 3</span></div>}
    </>
  )
}

const Proof = () => (
  <div className="dz-sec"><div className="h">Proven by this task</div>
    <div className="dz-thumbs"><span className="dz-thumb"><i /><i className="g" /><i /></span><span className="dz-thumb"><i /><i /><i className="g" /></span></div>
    <div>Search timed on the demo catalogue, before and after; a misspelled name still finds its product.</div>
  </div>
)
const NotProven = () => <div className="dz-sec"><div className="h">Not proven</div><ul><li>Search on a slow phone: no device run.</li><li>The end-to-end check didn’t run: no browser on vm.</li></ul></div>
const Chosen = () => <div className="dz-sec"><div className="h">Decided without you</div><ul><li>The old search stays behind a switch for a week. <span className="lk" style={{ color: 'var(--link)' }}>Turn back</span></li></ul></div>

function HandIn() {
  return (
    <section className="dz-merge" aria-label="Merge its changes into main?">
      <div><I n="checks" c="c-ready" /><span className="n">Checks passed</span><span className="v">14 of 15</span><span className="s">One didn’t run: end-to-end (no browser on vm)</span></div>
      <div><I n="ready" c="c-ready" /><span className="n">Review passed</span><span className="v">2 rounds</span><span className="s">Round 1 found 2 to fix; round 2 found none. Fits the vision: checked.</span></div>
      <div><I n="image" /><span className="n">Proof</span><span className="v">2 pictures</span><span className="s">Not proven: search on a slow phone</span></div>
      <div><I n="pen" /><span className="n">1 choice made for you</span><span className="v">Turn back</span><span className="s">The old search stays behind a switch for a week</span></div>
      <div className="last">
        <span className="q" style={{ fontWeight: 600 }}>Merge its changes into main?</span>
        <span className="why" style={{ color: 'var(--muted)', fontSize: 'var(--sec)', lineHeight: 'var(--secl)' }}>Waits for you: in this repo, tasks merge only when you say so.</span>
        <div className="acts"><span className="btn">Not now</span><span className="btn pri">Merge into main</span></div>
      </div>
    </section>
  )
}

const StartFold = ({ open }: { open?: boolean }) => (
  <div className="dz-desc">
    <div className="h"><I n="doc" />Start card · agreed 11:20 · what it was built and reviewed against</div>
    <div>Search results come back fast and still find misspelled names.</div>
    {open ? <><div className="dz-sec"><div className="h">You’ll notice</div><ul><li>Results while you type, under 100 ms</li><li>No change to what is found</li></ul></div><div className="dz-sec"><div className="h">Left out</div><ul><li>Search inside product descriptions</li></ul></div></> : <span className="dz-fold"><I n="right" />3 more lines</span>}
  </div>
)

/** Task page A (Linear's issue): tabs for each record, properties at the side */
function PageA() {
  const page = (
    <aside className="dz-pane" style={phone ? { borderLeft: 0 } : { width: 'auto' }}>
      <div><TaskHead tabs /></div>
      <div className={phone ? 'dz-scroll' : 'dz-split'}>
        <div className="dz-scroll"><div className="dz-col" style={{ gap: 16 }}><HandIn /></div></div>
        {!phone && <div className="dz-props">
          <div><div className="h">Status</div><div>Ready for review</div></div>
          <div><div className="h">Agent</div><div>Opus 5.5 · High</div></div>
          <div><div className="h">Branch</div><div>task/faster-product-search</div></div>
          <div><div className="h">Review</div><div>On, 2 rounds · this repo</div></div>
          <div><div className="h">Merge</div><div>When you say so · everywhere</div></div>
          <div><div className="h">Asked in</div><div>#shop</div></div>
        </div>}
      </div>
      <div className="dz-foot"><Box ph="Add a reply" /></div>
    </aside>
  )
  return <Frame main={page} side={!phone} tab="Tasks" />
}

/** Task page B (a GitHub pull request): the Start card as its description, the timeline, the merge box at the end */
function PageB() {
  const page = (
    <main className="dz-main">
      <div><TaskHead /></div>
      <div className="dz-scroll"><div className="dz-col" style={{ maxWidth: 760 }}>
        <StartFold />
        <div className="dz-tlx">
          <div className="dz-tev"><I n="play" /><span><b>Started</b> on Opus 5.5 · 11:20</span></div>
          <div className="b">Search is done. I added an index and cached the top queries.</div>
          <div className="dz-tev"><I n="warn" c="c-working" /><span><b>Review round 1</b> · 2 to fix: the cache never expires; a test reads the live index · fixed 12:40</span></div>
          <div className="dz-tev"><I n="ready" c="c-ready" /><span><b>Review round 2</b> · passed · 12:58</span></div>
          <div className="b mine">Does it still find misspelled names?<Tick two /></div>
          <div className="b">Yes: the fuzzy match runs before the cache. I added a test for it.</div>
          <HandIn />
        </div>
      </div></div>
      <div className="dz-foot"><div className="dz-col" style={{ padding: 0, maxWidth: 760 }}><Box ph="Add a reply" /></div></div>
    </main>
  )
  return <Frame main={page} tab="Tasks" />
}

/** Task page C (the Codex sketch, outcome first): what it did and what is proven, the one decision, then the rest */
function PageC() {
  const page = (
    <main className="dz-main">
      <div><TaskHead /></div>
      <div className="dz-scroll"><div className="dz-col" style={{ maxWidth: 760, gap: 16 }}>
        <section className="dz-card" aria-label="Outcome">
          <div className="kicker"><I n="ready" c="c-ready" />Outcome</div>
          <div className="q">Search results show in about 80 ms, down from 400.</div>
          <Proof />
          <NotProven />
          <Chosen />
          <div className="why">Waits for you: in this repo, tasks merge only when you say so.</div>
          <div className="acts"><span className="btn">Not now</span><span className="btn pri">Merge into main</span></div>
        </section>
        <div className="dz-mini"><span><I n="checks" c="c-ready" />Checks 14 of 15</span><span><I n="ready" c="c-ready" />Review passed in 2 rounds</span><span><I n="pr" />PR #212</span></div>
        <span className="dz-fold"><I n="right" />Start card, history and chat</span>
      </div></div>
      <div className="dz-foot"><div className="dz-col" style={{ padding: 0, maxWidth: 760 }}><Box ph="Add a reply" /></div></div>
    </main>
  )
  return <Frame main={page} tab="Work" />
}

// ---------------------------------------------------------------- the cards

function StartCard() {
  return (
    <section className="dz-card" aria-label="Start Gift cards at checkout?">
      <div className="kicker"><I n="doc" />Start card · Gift cards at checkout</div>
      <div className="q">Start Gift cards at checkout?</div>
      <div className="dz-sec"><div className="h">What will be built</div><ul><li>A gift card field at checkout that takes off its balance</li><li>The balance left shown on the receipt</li></ul></div>
      <div className="dz-sec"><div className="h">You’ll notice</div><ul><li>“Have a gift card?” under the total, on phones too</li></ul></div>
      <div className="dz-sec"><div className="h">Left out</div><ul><li>Selling gift cards: a task of its own</li></ul></div>
      <div className="dz-sec"><div className="h">Decided without you</div><ul><li>Balances are checked by the payment provider, not stored here. <span style={{ color: 'var(--link)' }}>Turn back</span></li></ul></div>
      <dl className="dz-kv"><dt>Review</dt><dd>On, 2 rounds <span className="src">· this repo</span></dd><dt>Proof</dt><dd>Pictures at phone and desktop <span className="src">· this repo</span></dd><dt>Merge</dt><dd>When you say so <span className="src">· your setting everywhere</span></dd></dl>
      <div className="acts"><span className="btn">Not yet</span><span className="btn pri">Start</span></div>
    </section>
  )
}

function PromptCard() {
  return (
    <section className="dz-card" aria-label="Allow a command?">
      <div className="kicker"><I n="term" c="c-red" /><span className="needs">Only you</span>· Bigger checkout button on phones · 5m</div>
      <div className="q">Allow <code style={{ fontFamily: 'var(--mono)', fontSize: 'var(--code)', padding: '1px 6px', borderRadius: 6, background: 'var(--control)' }}>npm install sharp</code>?</div>
      <div className="why">Its agent waits at a permission prompt. No agent may answer it for you: answer it in its own terminal.</div>
      <div className="acts"><span className="btn pri">Open its terminal</span></div>
    </section>
  )
}

function HandInCard() {
  return (
    <section className="dz-card" aria-label="Merge Faster product search into main?">
      <div className="kicker"><I n="ready" c="c-ready" />Hand-in · Faster product search · 8h</div>
      <div className="q">Merge its changes into main?</div>
      <div>Results show in about 80 ms, down from 400.</div>
      <div className="dz-mini"><span><I n="checks" c="c-ready" />Checks 14 of 15</span><span><I n="ready" c="c-ready" />Review passed</span><span><I n="image" />Proof</span></div>
      <div className="why">Waits for you: in this repo, tasks merge only when you say so.</div>
      <div className="acts"><span className="btn">Open the hand-in</span><span className="btn pri">Merge into main</span></div>
    </section>
  )
}

function Specimen({ children, title }: { children: ReactNode; title: string }) {
  return (
    <main className="dz-main">
      <header className="dz-hd"><div className="grow"><div className="t">{title}</div><div className="s">Each kind of card, as it shows in a chat</div></div></header>
      <div className="dz-scroll"><div className="dz-col" style={{ maxWidth: 640, gap: 16 }}>{children}</div></div>
      <div />
    </main>
  )
}

function CardsA() {
  return <Frame tall main={<Specimen title="Cards A · one decision card"><StartCard /><DecisionCard /><PromptCard /><HandInCard /></Specimen>} />
}

/** Cards B (iMessage's quick replies, today's chips): the question in a bubble, chips under it */
function CardsB() {
  return (
    <Frame tall main={
      <Specimen title="Cards B · a bubble and chips">
        <div className="dz-run">
          <div className="b">Ready to start <b>Gift cards at checkout</b>: a gift card field at checkout and the balance on the receipt. Selling gift cards is left out. Review on, 2 rounds; merge when you say so.</div>
          <div className="dz-chips"><span className="chip rec" style={{ display: 'inline-flex', alignItems: 'center' }}>Start</span><span className="chip" style={{ display: 'inline-flex', alignItems: 'center' }}>Not yet</span></div>
        </div>
        <div className="dz-run">
          <div className="b">{Q.q} I’d go with Stripe.</div>
          <div className="dz-chips"><span className="chip rec" style={{ display: 'inline-flex', alignItems: 'center' }}>Stripe · recommended</span><span className="chip" style={{ display: 'inline-flex', alignItems: 'center' }}>Adyen</span></div>
          <div className="dz-why">Why it waits for you <button type="button">Show</button></div>
        </div>
        <div className="dz-run">
          <div className="b"><b>Bigger checkout button on phones</b> wants to run <code style={{ fontFamily: 'var(--mono)', fontSize: 'var(--chatm)' }}>npm install sharp</code>. Only you can allow it, in its terminal.</div>
          <div className="dz-chips"><span className="chip" style={{ display: 'inline-flex', alignItems: 'center' }}>Open its terminal</span></div>
        </div>
        <div className="dz-run">
          <div className="b"><b>Faster product search</b> is ready: results in about 80 ms. Checks passed, review passed, proof attached.</div>
          <div className="dz-chips"><span className="chip rec" style={{ display: 'inline-flex', alignItems: 'center' }}>Merge into main</span><span className="chip" style={{ display: 'inline-flex', alignItems: 'center' }}>Not now</span></div>
        </div>
      </Specimen>
    } />
  )
}

/** Cards C (the developer's Codex sketch): Today, one queue across projects; Needs you, Off track, Since you last looked */
function CardsC() {
  const row = (i: IconName, c: string, n: string, s: string, v: string, act?: string, pri?: boolean) => (
    <div className="dz-nrow" role="group" aria-label={n} key={n}><I n={i} c={c} /><span className="n">{n}</span><span className="v">{v}</span><span className="s">{s}</span>{act && <span className="acts" style={{ display: 'flex', gap: 8 }}><span className={cx('btn s', pri && 'pri')}>{act}</span></span>}</div>
  )
  const today = (
    <main className="dz-main">
      <header className="dz-hd"><div className="grow"><div className="t">Today</div><div className="s">Since you last looked at 14:10, on this phone</div></div>{!phone && <span className="btn s">Activity</span>}</header>
      <div className="dz-scroll"><div className="dz-tl" style={{ maxWidth: 720, margin: '0 auto', width: '100%' }}>
        <Group n="Needs you" count={4} needs />
        {row('ask', 'c-red', `shop / ${Q.q}`, 'Recommends Stripe: already sends your invoices', '2h', 'Answer', true)}
        {row('term', 'c-red', 'shop / Allow a command in its terminal', 'Bigger checkout button on phones · only you can answer it', '5m', 'Open terminal')}
        {row('ask', 'c-red', 'shop / Enter the sign-in code', 'Download last month’s invoices · in its browser', '4m', 'Open browser')}
        {row('ready', 'c-ready', 'shop / Merge Faster product search?', 'Checks passed, review passed, proof', '8h', 'Review')}
        <div className="dz-grp">Off track</div>
        {row('warn', 'c-working', 'pi / Can’t reach since 14:02', 'Shown as last known · 1 task there', '')}
        {row('clock', 'c-mute', 'shop / Search suggestions as you type', 'With Shepherdr since 13:05 · an earlier merge may still be running', '1h')}
        <div className="dz-grp">Since you last looked</div>
        {row('merged', 'c-ready', 'shop / Fix cart rounding merged', 'Into main · proof', '9:02')}
        {row('merged', 'c-ready', 'blog / RSS feed with full posts merged', 'Into main', '8:40')}
      </div></div>
      <div />
    </main>
  )
  return <Frame main={today} tab="Today" side={!phone} />
}

// ---------------------------------------------------------------- the gallery and the scenes

const SCENES: Record<string, { area: string; name: string; from: string; draw: () => ReactNode; pick?: boolean }> = {
  'chat-a': { area: 'Chat', name: 'A · The stack above the box', from: 'iOS’s notification stack; today’s tray, as one', draw: () => <ChatA /> },
  'chat-a-open': { area: 'Chat', name: 'A, opened: one decision at a time, answered in place', from: 'iOS’s notification stack', draw: () => <ChatA open /> },
  'chat-b': { area: 'Chat', name: 'B · The pinned bar under the header', from: 'Telegram’s and WhatsApp’s pinned message, Slack’s pinned bar', draw: () => <ChatB />, pick: true },
  'chat-b-open': { area: 'Chat', name: 'B, opened: a sheet on a phone, a panel on a desktop', from: 'iOS sheets, Linear’s inbox beside its list', draw: () => <ChatB open />, pick: true },
  'chat-c': { area: 'Chat', name: 'C · In the flow, with a jump pill', from: 'GitHub’s and Linear’s timelines, Slack’s “new messages” pill', draw: () => <ChatC /> },
  'tasks-a': { area: 'Tasks', name: 'A · One line a task, grouped by who acts', from: 'Linear’s list, Things’ Today', draw: () => <TasksA />, pick: true },
  'tasks-b': { area: 'Tasks', name: 'B · For you, with the next action on the row', from: 'GitHub’s notifications, Superhuman’s split inbox', draw: () => <TasksB /> },
  'tasks-c': { area: 'Tasks', name: 'C · Work inside the project: Now, Next, Done', from: 'The developer’s Codex sketch; Things’ Today and Upcoming', draw: () => <TasksC /> },
  'page-a': { area: 'Tasks', name: 'Task page A · tabs and properties', from: 'Linear’s issue page', draw: () => <PageA /> },
  'page-b': { area: 'Tasks', name: 'Task page B · Start card, timeline, merge box', from: 'A GitHub pull request', draw: () => <PageB /> },
  'page-c': { area: 'Tasks', name: 'Task page C · outcome first', from: 'The developer’s Codex sketch; Vercel’s deployment page', draw: () => <PageC />, pick: true },
  'cards-a': { area: 'Cards', name: 'A · One decision card: the question, why, each choice with what it changes, your own words', from: 'iOS action sheets, Slack’s Block Kit, GitHub’s merge box', draw: () => <CardsA />, pick: true },
  'cards-b': { area: 'Cards', name: 'B · A bubble and chips', from: 'iMessage’s and WhatsApp’s quick replies (today’s app)', draw: () => <CardsB /> },
  'cards-c': { area: 'Cards', name: 'C · Today: one queue across projects', from: 'The developer’s Codex sketch; Linear’s inbox, Superhuman', draw: () => <CardsC /> },
}

function Gallery() {
  const areas = ['Chat', 'Tasks', 'Cards']
  return (
    <div className="app dz-gal" style={{ height: 'auto' }}>
      <h1>The design pass: chat, tasks and cards</h1>
      <p>Still prototypes of each direction, drawn with the app’s own tokens and words from the demo’s day. The one picked in each area is marked; docs/specs/ui-rebuild.md says why.</p>
      {areas.map((a) => (
        <section key={a} style={{ display: 'grid', gap: 8 }}>
          <h2>{a}</h2>
          <ul>{Object.entries(SCENES).filter(([, s]) => s.area === a).map(([k, s]) => (
            <li key={k}><a href={`?case=design&d=${k}`}>{s.name}</a> {s.pick && <span className="pick">Picked</span>}<div className="s">From {s.from}</div></li>
          ))}</ul>
        </section>
      ))}
    </div>
  )
}

const d = new URLSearchParams(location.search).get('d') ?? ''
const scene = SCENES[d]
document.title = scene ? `${scene.area} ${scene.name} · design pass` : 'Design pass'
createRoot(document.getElementById('root')!).render(scene ? scene.draw() : <Gallery />)
