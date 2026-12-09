// The view model every source (live herdr, demo) fills and the screen draws.
// Plain JSON both ways: the server sends a Snapshot and chat contents; the client sends Actions.
import type { BrowserNote } from './browser.ts'
import type { ChatPatch, SnapPatch, FeedStep } from './patch.ts'
import type { Stamp } from './build-stamp.ts'
import type { PageConversation, PageMark } from './marks.ts'
import type { Attention, TaskAction } from './attention.ts'
import type { PlainAsk } from './plain-ask.ts'
import type { HandUpAnswer } from './hand-up-answer.ts'

/** fork Needs you 4/6: an alert sent (service/alert-ledger.ts): its key, the action it is about, its words and link */
export type AlertEvent = { key: string; action?: string; at: number; title: string; body: string; topic: string; url?: string; place?: string; task?: string; sticky?: true }

/** Status marks: red needs you, green ready, green turning ring merging, amber working, grey ring idle or to do, grey
 * clock queued, grey check done, dashed ring unreachable. */
export type Status = 'need' | 'ready' | 'merging' | 'work' | 'idle' | 'queued' | 'scheduled' | 'todo' | 'done' | 'off'
/** A chat's final segment is its role; the task ID may itself contain a machine qualifier. */
export function taskChatId(chat: string) { const at = chat.lastIndexOf('/'); return at < 0 ? undefined : chat.slice(0, at) }


/** A space: a folder on a machine with a name and its own coordinator, as herdr's spaces. A machine's home space (its
 *  home folder, ~) is a space like any other: renamed, grouped, archived or removed (New space at ~ brings it back);
 *  while it is there its coordinator also keeps an eye on the machine. On the main machine Everything works there and
 *  stays; with other machines it has a ~ space of its own beside Everything too (3.2.8).
 *  Spaces are the only places with a chat. */
export interface Place {
  /** #965: since when (ms) its Assistant's messages wait behind words typed into its message box and not sent
   *  (shepherdr-task's news held_marks): its chat says so until they're sent or cleared */
  held?: number
  /** 3.2: archived: out of the list (the filter shows it again), its schedules stopped, nothing deleted */
  archived?: boolean
  /** 3.2: its chat's own agent needs the person (it asks, waits at a prompt, or stopped): counts for the space */
  needs?: boolean
  /** fork Needs you 5/6: its own Shepherdr chat, as its machine says now: running, stopped (its agent ended or back at
   *  a shell) or none started. A wait it would handle is the person's when it isn't running (web/shared/attention.ts) */
  shepherdr?: 'running' | 'stopped' | 'none'
  /** layer 10d part 6 (Feedback 0cae0bc0ae): the space whose Assistant hears this space's news and owns its waits,
   *  when it isn't this one (this machine's own ~ space: Everything's; shepherdr-task's launch.told_in) */
  answeredBy?: string
  /** fork "Shepherdr's asks in Needs you": its Shepherdr's newest words and what they offer, read once a turn
   *  (service/plain-ask.ts); web/shared/plain-ask.ts asksYou says when they wait on the person */
  asks?: PlainAsk
  id: string
  /** nobody named it: Herdr names it after its folder (its Rename field starts empty, this name its placeholder) */
  unnamed?: boolean
  /** Shepherdr 3: the space's icon, an emoji the person picked (none: #) */
  emoji?: string
  /** Shepherdr 3: the space is a git worktree of another (Remove worktree) */
  worktree?: boolean
  /** dmalis/shepherdr#848: its project runs on another channel, by that channel's label ("Stable"): the notice
   *  "This project runs on Stable" takes its message box's place (web/plugins/channel) */
  elsewhere?: string
  /** its name, Slack-channel style ("my-project"), unique on its machine: the slug its links and commands use */
  name: string
  /** the machine it is on (its key: herdr's label for it) */
  machine: string
  /** the machine's home space */
  home?: boolean
  /** what its Tasks and Artifacts list: 2 its own; 1 its machine's (a home space); 0 every machine's (the main
   *  machine's home space, where there are more machines) */
  level: 0 | 1 | 2
  status: Status
  /** chat key of this space's coordinator */
  chat: string
  /** what its chat's agent runs on (its Assistant's own, else what its first message starts it on), known before its
   *  chat arrives (SHEP-298) */
  agent?: ChatAgent
  /** its machine can't be reached: when it went quiet, as shown ("14:02") */
  unreachableSince?: string
  /** its machine hasn't been reached yet since Shepherdr started (an update): what it showed last, while it connects */
  connecting?: boolean
  /** does its repo have a GitHub remote */
  githubRemote?: boolean
  /** herdr on its machine isn't answering, since then ("14:02"): its agents can't hear anything */
  herdrDown?: string
  /** its folder's git, as the window's sidebar reads it: a repo's own folder (main) or one of its worktrees (linked) */
  git?: 'main' | 'linked'
  /** its repo (the common .git folder): worktree spaces nest under their repo's main space */
  repo?: string
  /** its chat's header under its name, as 3.0's pane header: "Assistant · Claude Code", and the folder it works in */
  header?: string
  /** its folder as it shows: its own machine's home as ~ ("~/dev/shop") */
  where?: string
  /** its folder, the whole path on its machine (SHEP-302) */
  folder?: string
  /** dmalis/shepherdr#131: its folder's real path (symlinks resolved), when that differs; this machine's spaces only */
  real?: string
  /** the folder its Assistant works in now, as the window's pane header shows it (`where` until it has one) */
  cwd?: string
  /** where its artifacts are kept (its repo's main folder, else its own) and that folder's name, as the window's
   *  Artifacts header ("~" at home) */
  store?: { folder: string; name: string; key?: string }
  /** when its Assistant last changed state (ms) */
  changedAt?: number
  /** its repo's name and branch (null: detached), as the window's row */
  gitName?: string
  branch?: string | null
}

/** A machine, as a heading over its spaces in the sidebar: no chat, nothing to open. How it is doing shows on it and in
 *  its home space. */
/** a section of the sidebar that only organizes spaces: Pinned (id 'pinned') or one the human made (s:<id>), at the top
 *  (any machine's spaces) or inside a machine (its key: only its spaces) */
export interface Section {
  id: string
  name: string
  emoji?: string
  machine?: string
  /** the spaces in it, in order */
  spaces: string[]
  /** the spaces in no group above it, as the person last dragged it (web/shared/group-slots.ts); none kept: right
   *  after the group before it */
  after?: string[]
}

export interface Machine {
  /** Core native display name, before a Shepherdr-only rename. */
  ownName?: string
  /** m:<its key>: what its spaces' order and its fold are kept under */
  id: string
  /** its key: herdr's label for it */
  machine: string
  /** the name the human reads */
  name: string
  /** the emoji the human gave it, before its name as a Slack section's (none: a server icon) */
  emoji?: string
  /** off: Shepherdr can't reach it */
  status: 'idle' | 'off'
  unreachableSince?: string
  connecting?: boolean
  /** why it can't be reached when that isn't just the network, in plain words with what to do (SHEP-310: its link
   *  holds another herdr-core's id) */
  linkWhy?: string
  /** how it is doing, sampled every 30 seconds */
  health?: MachineHealth
  /** what is left of the plans its CLIs are signed in to: each machine has its own sign-ins */
  limits?: MachineLimits
  herdrDown?: string
  /** the machine Shepherdr runs on ("This computer"): a monitor in the sidebar, the others a server */
  here?: boolean
  /** its reads as the window keeps them (shared "machines.stats"): its header's meter and red dot and its popup read
   *  them with core/machines.js, as the window's do */
  stats?: MachineStats
  /** dmalis/shepherdr#107: its OS, uptime, restart and versions (service/machine-system.ts) */
  system?: MachineSystem
}

/** A machine's system facts, read with its plan limits (machine_system.py). null: it can't say. */
export interface MachineSystem {
  /** when they were read (ms) */
  at: number
  /** "Ubuntu 24.04.1 LTS", "macOS 15.1" */
  os: string | null
  /** "x86_64", "arm64" */
  arch: string | null
  /** when it started (ms, the service's clock) */
  bootAt: number | null
  /** an update waits for a restart (Debian and Ubuntu say; elsewhere null) */
  restart: boolean | null
  /** the herdr-core it runs */
  hc: string | null
  /** the Shepherdr installed there (none: null) */
  shepherdr: string | null
}

/** one machine's reads, the window's shape (lib/machines.js): health and limits as machine.py gives them */
export interface MachineStats {
  /** when it was last read (ms) */
  at?: number
  /** why the last read failed: the header's red dot */
  error?: string
  limitsAt?: number
  hold?: Record<string, number | null>
  health?: Record<string, unknown>
  limits?: Record<string, { state: string; at: number; windows?: { name: string; used: number; resets_at?: number; resets?: string }[]; plan?: string; account?: string; why?: string; failed?: string }>
  /** the agent CLIs installed there (one without a usage source says "No usage info.") */
  agents?: { key: string; name: string }[]
  /** layer 11b: whether its guard took the switch guard-intent at its last agent start (shepherdr_task/guard.py intent_state) */
  guard?: { want?: boolean; on?: boolean; at?: number; failed?: string }
}

/** one window of a plan, as its CLI reports it: `used` is a share of it, 0-100 */
export interface LimitWindow {
  /** 5-hour, Weekly, Weekly (all models) */
  name: string
  used: number
  /** when it refills (ms) */
  resetsAt?: number
  /** the CLI's own words, where they name no moment Shepherdr can read */
  resets?: string
}

/** ok: read. no-plan: an API key or the like, with no plan to run out of. unknown: never a guess; why says what happened */
export type CliLimits = { state: 'ok'; windows: LimitWindow[]; plan?: string } | { state: 'signed-out' | 'no-plan' } | { state: 'unknown' | 'no-access'; why: string }

/** at: when this was read (ms). failed: a later read didn't work, so what is here is that old */
export type CliLimitsRead = CliLimits & { at: number; failed?: string }

/** a CLI this machine doesn't have is left out; so are those with no such data (Pi) */
export interface MachineLimits {
  claude?: CliLimitsRead
  codex?: CliLimitsRead
}

/** what Shepherdr measures on a machine, as one level each: a share of what it has (CPU: its 1-minute load over its
 *  cores, so over 100 means more work than cores) */
export type HealthLevel = 'ok' | 'busy' | 'over'

export interface HealthMeter {
  /** CPU, Memory, Disk, GPU */
  name: string
  /** 0-100, or above for a CPU loaded past its cores */
  pct: number
  /** the numbers behind it, in a few words ("load 13.2 on 16 cores", "10 of 31 GB", "home 22% · /tmp 22%") */
  detail: string
  /** ok; busy: new tasks wait (start limit); over: past the alert limit, and the coordinator was told */
  level: HealthLevel
}

export interface MachineHealth {
  /** Underlying process service; legacy omits this. */
  engine?: 'core'
  /** CPU, Memory, Disk, and GPU where the machine has one */
  meters: HealthMeter[]
  /** herdr answers */
  herdr: boolean
  /** tasks at work now, and how many may be (none: no limit by number) */
  working: number
  max?: number
  /** tasks Shepherdr holds until there is room, and why the first one waits */
  held: number
  heldWhy?: string
  /** when it was sampled ("08:41") */
  at: string
}

/** What a task's agent last reported of its job (shepherdr status): a status line, how far through it is, the minutes left. */
export interface Report {
  /** at most 40 characters (one line of a task row on a 375 px phone): what it is doing right now */
  msg: string
  /** 0-100: how far through the whole task it is; none when its agent gave no % */
  progress?: number
  /** minutes left, counted down while it works; 0 for under a minute; none when it gave none */
  eta?: number
  /** the agent waits on you or is blocked: the report stays as it was */
  paused?: boolean
}

/** need: its agent asks or waits for you; ready: finished, waits for you to merge it; merging: finished and on its way
 * into main, nothing for you to do (GitHub's checks run, it is rebased or merged); work: its agent is at it; queued:
 * it waits for other tasks to be done, then Shepherdr tells its agent to go; todo: its agent waits for a go, or is
 * starting and not yet at work on its brief; done: merged */
export type TaskStatus = 'need' | 'ready' | 'merging' | 'work' | 'queued' | 'scheduled' | 'todo' | 'done'

/** the Tasks panel's Status groups, in its order (who has to act first; Done last): the web app's groups and the glance
 *  feed's (service/glance.ts) both come from here, so phone, watch and app list them alike */
export const GROUPS: [TaskStatus, string][] = [
  ['need', 'Needs you'],
  ['ready', 'Ready'],
  ['merging', 'Merging'],
  ['work', 'Working'],
  ['queued', 'Queued'],
  ['scheduled', 'Scheduled'],
  ['todo', 'To do'],
  ['done', 'Done'],
]

/** A task's one agent: tapping the task opens its chat. */
export interface TaskAgent {
  /** chat key */
  chat: string
  /** What the worker runs on, available before its chat is opened. */
  settings?: ChatAgent
  role: string
  cli: string
  /** Task status, or off when core cannot confirm the agent's machine; workflow remains separate. */
  status: Status
  /** its process is up: a To do task may still have an agent to stop */
  running?: boolean
  age: string
  note: string
}

/** A merged task's commits after its merge (shepherdr_task/after_merge.py): how many, their subjects (newest last, at
 *  most 20), whether main already holds them, and the follow-up task that carries them once started */
export interface AfterMerge {
  count: number
  commits: string[]
  onMain: boolean
  /** byHand: its commits didn't cherry-pick cleanly onto main: its agent carries them over */
  followUp?: { id: string; title: string; byHand?: boolean }
}

/** fork "Needs you 6a: wait lifecycle": an inferred wait (a task waiting on its space's Shepherdr first) as shepherdr-task
 *  keeps it where it happens (shepherdr_task/wait_record.py). A new question in the same status is a new one, with a new
 *  id, generation, first and deadline; a restart keeps all of them. */
export interface WaitRecord {
  /** minted where the wait happens, never from a task ref or a machine's alias: its action is wait:<id> */
  id: string
  /** the task's waits counted: a new question is a new generation */
  gen: number
  kind: 'reply' | 'attention' | 'stopped'
  /** when Herdr first confirmed it (ms) */
  first: number
  /** "One wait, one since": when the task's run of waits began (ms, at most first), kept across retries, a reply from
   *  Shepherdr and restarts (shepherdr_task/wait_record.py began_of): what its header, row and Needs say "since" */
  began?: number
  /** when it is late if it is still open: first + Late after (ms; never the person's by the clock, #883) */
  deadline: number
  /** Stalls 4b: a reply wait read from its worker's words that ask nothing (shepherdr_task/wait_record.py statement()):
   *  its deadline never makes it the person's; only a hand-up does, or no Shepherdr running in its space */
  statement?: true
  /** fork "Needs you 6b": Shepherdr handed it up to the person (shepherdr-task alert --task; shepherdr_task/hand_up.py) */
  up?: HandUp
  /** #965: past its Late after, what became of its typed question (shepherdr_task/delivery_check.py) */
  check?: DeliveryCheck
  /** Tasks grouped by who's up: whose step it waits on now, as its Assistant answered it (shepherdr-task answer
   *  --waits-on; shepherdr_task/wait_record.py waits_on) */
  on?: WaitsOn
}

/** whose step an answered wait waits on: the developer's (Needs you), another task's or project's change, a
 *  Shepherdr fix being installed, or parked by the developer on purpose (`what`: what resumes it); `what` says it in a
 *  few words */
export interface WaitsOn {
  whose: 'developer' | 'task' | 'project' | 'shepherdr' | 'parked'
  what: string
  at: number
  /** dmalis/shepherdr#1121: what it waits for, typed, which Shepherdr re-checks and wakes its worker on once it holds
   *  (shepherdr_task/wait_record.py, wait_until.py) */
  until?: WaitUntil
}

/** dmalis/shepherdr#1121: a wait's condition: Shepherdr at or after a commit installed, another task done, another
 *  project's answer to a request. Its owner is its wait's `whose`, its age from `at`; late from `deadline` while it
 *  doesn't hold; `seen` is what Shepherdr's last check found (at `checked`), `cleared` when it held and woke its worker */
export interface WaitUntil {
  id: string
  kind: 'install' | 'task' | 'request'
  ref: string
  by?: 'assistant' | 'worker'
  at: number
  deadline: number
  checked?: number
  seen?: string
  cleared?: { at: number; what: string }
}

/** #965: a late typed ask's delivery, as shepherdr-task checked it: no live Shepherdr to type it into; held behind
 *  someone's unsent words in its message box; typed in with no answer; never typed in. `since` is when it first found
 *  that, `retry` when its question was queued once more, under its own id, `resent` when that retry was typed in */
export interface DeliveryCheck {
  found: 'no-assistant' | 'developer-typing' | 'typed' | 'not-typed'
  since: number
  retry?: number
  resent?: number
}

/** dmalis/shepherdr#592: a worker's typed ask (shepherdr-task ask) still waiting on its answer, as shepherdr-task keeps it on
 *  its task (`ask`): `shepherdr-task answer <task> --wait <id>` answers it */
export interface TypedAsk {
  /** the ask's id, which is also its reply wait's */
  id: string
  /** the question, one line */
  q: string
  choices?: string[]
  /** when its wait opened, and when it is late if still open (first + Late after), ms */
  first: number
  deadline: number
  /** a later wait (a conflict, failing checks, a stop) holds the task's wait record meanwhile */
  hidden?: true
  /** dmalis/shepherdr#799: a landing decision (service/landing-ask.ts): answered through the Assistant, which runs --land */
  landing?: true
  /** dmalis/shepherdr#592: the person's at its machine's last read (service/typed-kept.ts), kept while it can't be read */
  yours?: true
}

/** fork "Needs you 6b": a hand-up, as shepherdr-task keeps it on the wait it is about */
export interface HandUp {
  /** when it was handed up (ms) */
  at: number
  /** the one-line ask */
  what: string
  /** a line more, if any */
  why?: string
  /** answers its card offers as buttons */
  choices?: string[]
  /** the first wait of the question: one question over several tasks is one action, wait:<lead> */
  lead: string
  /** taken back (ms): Shepherdr has the answer, or the person picked a choice. Its deadline no longer hands it up */
  settled?: number
  /** dmalis/shepherdr#617: choices Herdr does itself on this wait, run as the person (review_more: one more review
   *  round; final_check_off: Final check off for it; #730 land_merge: Merge anyway), not sent as chat words */
  acts?: Partial<Record<string, 'review_more' | 'final_check_off' | 'land_merge'>>
}

/** dmalis/shepherdr#617: a change of a task's own Review, Review rounds, Final check, Merge or Who decides an agent
 *  asked for: it applies only once the person says yes on the task's card (shepherdr-task override) */
export interface OverrideAsk {
  id: string
  field: 'review' | 'review_rounds' | 'final_check' | 'merge' | 'decides' | 'proof'
  /** the value it would set (as shepherdr-task keeps it); null: back to its settings' */
  value: string | number | null
  /** who asked: the Assistant, its worker, an agent */
  by: string
  at: number
}

/** dmalis/shepherdr#488 (plugin stalls): a Working task that went quiet or is far past its time, as shepherdr-task's news
 *  found it (stall_of()): its words, and since when. Quiet: never counted, never pushed */
export interface TaskStall {
  words: string
  since: number | null
}

/** dmalis/shepherdr#488 (plugin stalls): an install the sync recorded as held: its reason, since when, and the run
 *  that held it (its task id), when that task is still listed */
export interface StallHeld {
  id: string
  what: string
  since: number
  task?: string
}

/** dmalis/shepherdr#1185: a held Stable run waiting for the developer's yes, as one card under Needs you
 *  (docs/specs/channels.md, "The yes from a card"): the build, what it brings, the gates it passed. `rev` is the
 *  request's revision, which Approve and Not now send back */
export interface StableCard {
  /** its key in Needs you and as its data-card: one per request */
  id: string
  /** the one line Needs you shows for it */
  what: string
  /** the yes is saved and the held run didn't start yet: the card says so and offers Start the run */
  approved?: boolean
  rev: string
  tag: string
  since: number
  brings: { n: number | null; title: string }[]
  gates: string[]
  /** the held run's task key and folder */
  run: string
  folder: string
}

/** dmalis/shepherdr#597 (plugin stalls): what waits. A task stopped, on an inferred wait, waiting on a task in another
 *  project (after), gone quiet or far past its time (quiet, late); a reviewer on its start screen; a message held for
 *  an agent, or a request from another space held for delivery (ask); a schedule's due run held at its gate */
export type WaitKind = 'stopped' | 'waiting' | 'after' | 'quiet' | 'late' | 'reviewer' | 'held' | 'ask' | 'schedule'

/** dmalis/shepherdr#597 (plugin stalls): one wait past its kind's limit (service/stalls.ts LIMITS), as Herdr recorded
 *  it: what waits, since when, and its recorded cause (null: "cause unknown"). Quiet: never counted, never pushed */
export interface StallWait {
  /** its source and instance, unique across machines */
  id: string
  kind: WaitKind
  /** what waits: a task's title, a reviewer, a message and who it is for, a schedule */
  what: string
  since: number
  /** no start time on record: `since` is when Shepherdr first saw it */
  observed?: true
  cause: string | null
  /** the task it opens, when this snapshot lists it */
  task?: string
  /** the space it belongs to (a task's, or the Assistant a message is for): its chat opens when no task does */
  place?: string
  /** on its space's newest row listed: how many newer waits there were left out (a bound per space) */
  more?: number
  /** task "Handoff rows say what": a request from another space (ask), its `what` its subject (the first line of its
   *  words): the space that asked, its task that asked when known, and the space whose Assistant it goes to. Its step
   *  is sent, not delivered yet, since `since`: once delivered it is no wait. Never the person's: its receiving
   *  Assistant's, so it is no Needs you */
  request?: { from: string; by?: string; to?: string }
}

export interface Task {
  /** dmalis/shepherdr#488 (plugin stalls): went quiet or far past its time; none while the plugin is off */
  stall?: TaskStall
  /** fork Needs you 5/6: its lead open action, whose it is and what about (web/shared/attention.ts withAttention):
   *  what its row, header and status say. None: nothing waits (working, paused, up next, done) */
  action?: TaskAction
  /** fork "Needs you 6a": its open inferred wait as shepherdr-task keeps it (service/wait-record.ts) */
  wait?: WaitRecord
  /** dmalis/shepherdr#592: its worker's typed ask (shepherdr-task ask) while it waits on its answer, also while a later
   *  wait holds the task's wait record (hidden); service/typed-ask.ts */
  typedAsk?: TypedAsk
  /** #883's follow-up: its landing decision as saved on its wait (shepherdr-task's landing_decision; service/landing-ask.ts
   *  landedOf): a landing card whose question is still up shows this pick and its Retry (landing-answer.tsx) */
  landed?: { wait: string; how: 'merge' | 'follow-up' | 'fix' | 'hold' }
  /** its source keeps wait records and this wait's hasn't landed yet: it stays Shepherdr's, quiet, until it does */
  waitPending?: true | number
  /** 3.2, facts the status is worked out from (web/shared/view.ts), never guessed from a screen: */
  /** the agent stopped: by the person (Stop), by an error or a crash, or at its plan's limit; why, in its own words;
   *  at: since when (ms); kept: what a paused one keeps for its resume, in words (dmalis/shepherdr#756) */
  stopped?: { by: 'you' | 'error' | 'limit'; why?: string; at?: number; kept?: string[] }
  /** what kind of block the agent reports (OSC 7501): none when it gives no kind */
  blocked?: 'permission' | 'question' | 'auth' | 'prompt'
  /** it waits for a Mac's one desktop, which another agent is using */
  waitsDesktop?: boolean
  /** Questions the person can answer while the agent keeps working. */
  queuedQuestions?: number
  /** dmalis/shepherdr#45: its agent's prompt or question was just answered: what was chosen (Yes, No, or none for a
   *  question's answer) and when (ms). Its row and its header say so a little while: "Answered: Yes · back to work" */
  answered?: { choice?: 'Yes' | 'No'; at: number }
  /** done: its work was merged into the base branch */
  merged?: boolean
  /** its branch had no commits beyond its base: closing it merges nothing */
  nothingToMerge?: boolean
  /** nothing to merge, but new files left uncommitted in its worktree: closing it deletes them */
  leftFiles?: string[]
  /** done: nothing to merge, and its Merge setting closed it at ready, no card */
  closedAlone?: boolean
  /** Ready and waiting for the person: why, in one line, naming where that setting comes from */
  waitsWhy?: string
  /** Ready and held for a change to the vision file: the pair its Accept is for (dmalis/shepherdr#616) */
  visionHeld?: { head: string; base: string }
  /** dmalis/shepherdr#882: while Ready, the one approval record (web/shared/landing.ts): the commit and branch its card's
   *  words name, sent back with its Accept */
  card?: { head: string; into: string }
  /** done and merged, its branch has commits after what merged (dmalis/shepherdr#48): offered as a follow-up task */
  afterMerge?: AfterMerge
  /** Working, and none of its agents busy (their live state): a still mark, never the turning ring (dmalis/shepherdr#48) */
  agentIdle?: boolean
  /** with agentIdle: no agent of its own runs at all (it ended; waiting on checks, say) */
  agentGone?: boolean
  /** said ready, and its merge waits on its pull request's checks: their state (core/checks-wait.js, dmalis/shepherdr#42) */
  checksWait?: ChecksWait
  /** Tasks grouped by who's up: said ready, and its merge waits behind another task in its base's landing line
   *  (core/tasks.js landsAfterAnother): its row says its place */
  landsAfter?: true
  /** done: a schedule's run that had nothing to do, or that only had something to say (posted in its space's chat) */
  quiet?: 'nothing' | 'told'
  /** done: a few words after "Done and merged" ("1 link fixed") */
  doneNote?: string
  /** the schedule whose run it is */
  schedule?: string
  /** since when it has needed the person (ms) */
  needsAt?: number
  /** done: when it was handed in for review (its card's place in a chat, now one quiet line) */
  needsAtWas?: number
  /** the last merge failed: why, in one line */
  mergeFailed?: string
  /** dmalis/shepherdr#581: the project vision it started with (its path, kept then), only when one was used; by: who set
   *  its path then (shepherdr-task's word, null: Herdr's default; dmalis/shepherdr#643) */
  vision?: { path: string; at?: number; by?: string | null }
  /** dmalis/shepherdr#576: an older record's earlier merge queue entry may still be active, until someone checked GitHub */
  queueUnsure?: boolean
  /** dmalis/shepherdr#730: its merge waits for its base branch on GitHub (red, still checked, no checks, unread) */
  baseWait?: import('./main-breaks.ts').BaseWait
  /** dmalis/shepherdr#730: with baseWait: GitHub refused to take it out of its merge queue, until it's out */
  unqueueFailed?: boolean
  /** dmalis/shepherdr#730: merged while its base branch held, only on the person's own Accept */
  redMerge?: import('./main-breaks.ts').RedMerge
  /** it is in a git repository, on its own branch or worktree ("branch"), or changed the folder itself ("folder") */
  repo?: 'branch' | 'folder'
  /** the task it waits for, by title */
  afterTitle?: string
  /** layer 3d: added for later and not started, by whom (null: unknown); only while its switch is on */
  addedBy?: 'person' | 'assistant' | 'agent' | 'schedule' | 'triage' | null
  /** how many more tasks it waits for besides afterTitle's */
  afterMore?: number
  /** "One wait, one since": everything it was added to wait for is done (no afterTitle then): its Start dialog says it
   *  can start now, never naming a prerequisite already done */
  afterDone?: true
  /** dmalis/shepherdr#706: queued, why it can't start by itself (archived, held up, its machine too busy): its row */
  queueHeld?: string
  /** short name, as people say it: GTM-15 */
  id: string
  name: string
  /** the folder whose tasks it is (shepherdr-task's --folder), on its machine: an @-mention names it (core/mentions.js) */
  taskFolder?: string
  status: TaskStatus
  /** project place id */
  place: string
  /** second line in lists */
  sub?: string
  /** Working: the minutes left under its row's dot, in the window's words ("6m", "<1m", "2h"), once its agent gave them;
   *  Scheduled: the time until it starts ("6h", "2d") */
  left?: string
  /** Scheduled (SHEP-38, shepherdr-task --at/--in): when it starts by itself (ms) */
  startsAt?: number
  /** Ready, its accept under way from the window's Accept card: its row and header say "Accepting…" */
  accepting?: boolean
  /** still Working, its turn over: what Shepherdr itself knows it waits for */
  waitsFor?: 'review'
  age: string
  /** when its first agent started (ms): a task that ran never says it hasn't started */
  started?: number
  /** what its agent said when it was ready (shepherdr-task ready --summary, --details) */
  summary?: string
  details?: string
  /** what its hand-in left unproven, as Shepherdr worked it out (shepherdr_task/unproven.py) */
  unproven?: string[]
  /** when a Done task finished (ms): the Done group shows newest first */
  doneAt?: number
  /** its latest news (ms): started, ready or done, as Jump orders tasks */
  at?: number
  branch?: string
  /** destination captured when this task was added */
  base?: string
  /** the agent's plan, when it posted one */
  plan?: string[]
  /** none until the task's agent starts */
  agent?: TaskAgent
  /** Its saved launch choices, including any overrides on the task. */
  plannedAgent?: AgentPick
  /** dmalis/shepherdr#602: what explains its settings (What applies here) */
  settings?: TaskSettingFacts
  /** the ids of the artifacts its agent and its helpers made or updated (SHEP-60): its proof first, then newest first */
  artifacts?: string[]
  /** its proof artifact's id (shepherdr-task ready --proof) */
  proof?: string
  /** its last recorded review round: passed (or the agent's own round on its final commit), or changes asked; none: no
   *  round (Review off) */
  review?: 'passed' | 'changes'
  /** dmalis/shepherdr#601: its Reviewer switch didn't take effect when its brief was written (signed out, too old, not
   *  installed): the switch, what was asked, what runs instead and why, in one line (shepherdr-task's brief_reviewer_fallback) */
  reviewerNotice?: string
  /** dmalis/shepherdr#1149: which review rounds continued their reviewer’s session, or started fresh and why (review_continue.words) */
  reviewContinued?: string
  /** dmalis/shepherdr#741: its reviewers that wait for the person while it works or waits (refused, maybe by their
   *  provider; ended without findings; start never confirmed; can't run here): who and why, never started again on
   *  their own (service/reviewer-held.ts); agent: for its Try again, exit: how an empty end ended (#775) */
  reviewerHeld?: { who: string; why: string; agent?: string; exit?: string }[]
  /** its worker's own helper agents (SHEP-54: a reviewer it started), newest last */
  subagents?: { chat: string; title: string; status: 'working' | 'needs' | 'done'; at: number; ended?: number }[]
  desc?: string
  said?: string
  /** its facts line when done: PR, commit, checks, review, what is not proven */
  facts?: string
  state: string
  on: string
  created: string
  /** its agent's job, while it works or pauses; none once it is done */
  report?: Report
  /** its pull request on GitHub, once one is open; its checks in one word (SHEP-348: the mark on its row), closed on
   *  GitHub without merging */
  pr?: { number: number; url: string; checks?: 'running' | 'failed' | 'passed'; closed?: boolean }
  /** SHEP-348: it works in its own git worktree (a folder of its own), not in its list's folder */
  worktree?: boolean
  /** queued: the tasks it still waits for ("SHE-12", "vm-str:SHE-12" on another machine) */
  after?: string[]
  /** how it ended, for a task queued after it: done (merged, or closed with nothing to merge), stopped, failed */
  outcome?: 'done' | 'stopped' | 'failed'
  /** when it was archived (ms): out of every list and count, only search and its place's Archived view show it */
  archived?: number
  /** when it was pinned (ms): it shows in the Pinned group at the top of its lists */
  pinned?: number
  /** dmalis/shepherdr#119: the person marked it urgent, "this one first" (web/shared/urgent.ts isUrgent): first in
   *  Working and Up next, with its mark. None: not urgent (an older service, too) */
  urgent?: true
  /** the shared browser (the browser plugin), for a task not merged: whether it works on its machine, and if not why */
  browser?: { ready: boolean; hint?: string }
  /** what its row says it is in (3.0's Tasks): the space working in its list's folder, else the list's name */
  listName?: string
  /** SHEP-325: where it works, on its machine (`on`): its list's name (the repo's or folder's, ~ for the home folder),
   *  its folder (`short`: as it shows, its machine's home as ~), and whether that folder is a git repo */
  work?: { name: string; folder: string; short?: string; repo: boolean }
  /** SHEP-325: the space whose Assistant asked for it (still there); its news and cards go to that chat */
  asked?: string
  /** SHEP-325: the other spaces whose Tasks hold it besides `place`: those working in its folder on its machine */
  also?: string[]
}

/** An automation as a project's Tasks lists it: its name, when it runs, the task it adds */
/** a schedule's latest settled check (dmalis/shepherdr#350): nothing to do; found work and its run started, queued,
 *  couldn't start or was held back (Triage); or the check failed */
export interface LastCheck {
  at: number
  result: 'nothing' | 'started' | 'queued' | 'not-started' | 'refused' | 'failed'
  said?: string
}

export interface SchedulePause {
  by: 'limit' | 'provider' | 'recovery' | 'triage' | 'you' | 'agent' | 'space' | 'unknown'
  at?: number
  reset?: number
  still?: { title?: string; at?: number }
  triage?: 'level' | 'quota'
  spaceOpen?: boolean
  /** dmalis/shepherdr#1119: stopped for its space by hand (no Archive or Remove): it never lifts by itself */
  hand?: boolean
}

export interface Automation {
  /** 3.2: its id within its space's list, and the space it runs in */
  id?: string
  place?: string
  /** when it last ran, and how that run ended, in a few words ("today 9:00 · nothing to do") */
  last?: string
  /** when it runs next, in a few words ("in 12 min") */
  nextWords?: string
  /** it runs once and then leaves the list */
  once?: boolean
  /** the agent its tasks run on, when not the space's own */
  agent?: AgentPick
  name: string
  /** its trigger in words: "Monday to Friday at 9:00 (Stockholm)", "When a task is merged" */
  when: string
  /** the title of the task it adds */
  what: string
  /** the brief of the task it adds */
  brief?: string
  /** off: paused */
  on: boolean
  /** its trigger as kept, for agents: its time rule (an RRULE, or "once …") and its event rules ("ready, merged") */
  time?: string
  events?: string
  /** its next runs by its time rule, in words ("Tomorrow 9:00"); none while paused or without one */
  next: string[]
  /** its latest runs, newest first: when (ms), and the task it added or why it couldn't */
  runs?: { at: number; task?: string; error?: string; checked?: boolean; checkFailed?: string; lifted?: string }[]
  /** dmalis/shepherdr#350: it checks first (--check); and its latest settled check, when one is recorded: when (ms), how
   *  it ended and a line of what it said (why it failed, couldn't start or waits) */
  checks?: boolean
  lastCheck?: LastCheck
  /** why it didn't run as planned (its last error's message), and which way: it didn't run, didn't start its task, or
   *  the folder it watches on another machine (--from) hasn't answered for a while ("Can't reach vm-b since 23:03") */
  error?: string
  failed?: 'fire' | 'start' | 'from'
  /** dmalis/shepherdr#754: its provider stopped a run (its plan's limit, or a rate limit, sign-out or refusal): since
   *  when (ms), whose (the agent's name), and why. It starts nothing, new or queued, until the person resumes it. */
  stop?: { at: number; agent?: string; limit: boolean; why?: string }
  /** dmalis/shepherdr#1098: why it doesn't fire on its own (shepherdr_task/schedule_pause.py, the one rule): its
   *  provider's plan limit or another provider stop, the recovery hold, Triage, you or an agent, or its space; since
   *  when (ms), a plan limit's reset time and the newer limit stop that still blocks it, and whether the space it was
   *  stopped with is open now (its Assistant's to reconcile with Resume). "unknown": a pause from before causes were kept. */
  pause?: SchedulePause
  /** when it runs next (ms): none while paused or failed */
  nextAt?: number
  /** the task it added last (its id): a tap on its row opens it */
  task?: string
  /** where it is, as its row says it: the space in its folder, else its list's name; and its machine (none: this computer) */
  listName?: string
  machine?: string | null
  /** set off by another folder's task events (--from): that folder's machine (none: this computer), its space's name
   *  there (else the folder's last part), and the events ("merged", "ready"…) */
  from?: { machine: string | null; place: string; events: string[] }
}

/** A question card: built-in choice cards, a CLI's own menus, plans. */
export interface Choice {
  label: string
  /** its words on a notification's or a watch's button, when label is too long for one ("Trust and start") */
  short?: string
  description?: string
  /** the agent marked it (Recommended) */
  recommended?: boolean
  /** what the agent drew to compare the options (a mockup, code), shown as its prompt shows it (SHEP-139) */
  preview?: string
}

/** An agent needs signing in: the person runs `how` in its own terminal (Shepherdr never signs in for them). */
/** The trust card's per-repo tip (service/trust-tip.ts): a command the person runs in their own terminal, once, so
 *  the repo's next tasks don't ask. key: machine and folder, marked seen when it's copied (the "trust-tip" action). */
export interface TrustTip {
  key: string
  /** the task's machine, as Machine.machine */
  machine: string
  folder: string
  lead: string
  command: string
  /** what to answer once it runs: "answer Yes, …, then type /exit." */
  then: string
  /** why the main checkout covers the task folders, when it does */
  covers?: string
}

export interface SignIn {
  cli: string
  connector?: string
  how: string
  /** the chat that opens it: its own chat's key while the service routes that chat to the terminal signing in, else
   *  t:<that terminal> */
  terminal?: string
  /** dmalis/shepherdr#861: the terminal that needs signing in (its address), whichever chat shows the card */
  address?: string
}

export interface Question {
  /** Answer from its card while the rest of the chat carries on. */
  queued?: boolean
  /** 3.2: a permission request: the command (or what it wants to do) in the agent's own words; choice 0 allows once */
  command?: string
  /** why a hook held the permission (a guard's reason, its first sentence), shown above the command (dmalis/shepherdr#45) */
  why?: string
  id: string
  title: string
  kind: 'Form' | 'Question' | 'Plan'
  steps?: string[]
  /** several questions on one card (3.0's): a step for each, then one to check the answers and Submit */
  parts?: { title: string; header?: string; multi?: boolean; choices: Choice[] }[]
  /** a plan in the CLI's own words, in Markdown */
  plan?: string
  /** CLI prompt context, read from its visible screen. */
  screen?: string
  login?: SignIn
  terminal?: boolean
  /** The helper's terminal when its menu is shown in another agent's chat. */
  terminalChat?: string
  /** A CLI's own menu, answered in the terminal. */
  press?: boolean
  /** dmalis/shepherdr#670: a card only its terminal can answer: why, in one plain line (core/only-terminal.js) */
  onlyTerminal?: string
  /** #1441: a CLI's folder-trust screen, as its own card: choice 0 trusts the folder and starts, 1 says no. cli: who
   *  asks; folder: the folder it names; waits and allows: its two plain lines; matched (dmalis/shepherdr#861): which of its
   *  asker's own folders that is, in full (service/trust-tip.ts trustFolder, the one matcher), none when it names another */
  trust?: { cli: string; folder?: string; matched?: string; waits: string; allows: string; tip?: TrustTip }
  /** dmalis/shepherdr never-stalls 4a: an agent's own in-session menu (id "rate-limit": Codex's model switch), read off
   *  its screen: the person's to answer in its terminal (core/screens.js agentMenuOf). terminal: its terminal's name */
  menu?: { id: string; cli: string; terminal?: string; folder?: string }
  /** a task worker's ask in its Assistant's chat (3.0's): headed by its task, "Open chat" goes to its own chat */
  by?: { ref: string; title?: string; chat: string }
  /** A terminal checkbox prompt can be declined without enabling any of its choices. */
  reject?: string
  choices: Choice[]
  multi?: boolean
  /** an "Other" answer with free text */
  other?: boolean
  /** which choice needs a note to be sent (a plan sent back) */
  noteRequiredFor?: number
  /** which choice allows this for good, as the CLI offered it: never on an alert's button, where its words don't fit */
  always?: number
  /** no note box at all */
  noNote?: boolean
  to: string
  /** index of the choice sent, once answered; -1 answered without a pick */
  sent?: number
  /** Closed without a human answer (expired/interrupted/replaced); never present this as a sent answer. */
  closed?: string
  /** answered without a pick: the words it was answered with (an Other answer, or the message that answered it) */
  said?: string
  /** answered without a pick, and not on the card: by a message in the chat, or in the CLI's own terminal */
  via?: 'chat' | 'terminal' | 'voice'
  /** who asks, when it is not the agent's own message ("Claude Code asks") */
  asks?: string
  /** answered on its other copy (a task's question and its copy in its space's chat): where, and a link to that chat */
  elsewhere?: { label: string; chat: string; name: string }
  /** a merge card: what the human approves, from Git, GitHub and the task's artifacts, never the agent's own words */
  evidence?: MergeEvidence
}

/** what a merge card shows of the exact commit it approves */
export interface MergeEvidence {
  /** the commit, shortened */
  commit: string
  /** what the agent said changed */
  summary?: string
  /** none when Git could not say */
  diff?: { files: number; added: number; removed: number; list: { path: string; added: number; removed: number }[] }
  /** GitHub's checks on this commit, in words; failed and running say so, so a green one is never assumed */
  checks: { state: 'passed' | 'failed' | 'running' | 'none' | 'unknown'; text: string }
  /** the task's proof artifact */
  proof?: { id: string; title: string }
}

/** an artifact: what an agent shows beyond words, kept in its place and updated as new versions */
export interface Artifact {
  /** 3.2: made as a task's proof: it stays on its task's card and thread until kept (not in Artifacts) */
  proof?: boolean
  /** 3.2: pinned to the top of Artifacts */
  pinned?: boolean
  id: string
  title: string
  /** Shepherdr 3.1: recipe (recipe.json, drawn here as HTML) or gpui (a custom panel only the Herdr window runs: the
   *  web shows its picture); none: 2.1's HTML page. Its latest version's; each version says its own. */
  kind?: 'recipe' | 'gpui'
  /** the place it lives in */
  place: string
  /** its latest version, and when that came (ms) */
  v: number
  at: number
  /** when that came, short ("2m"), and who made it ("SHE-56 agent") */
  when: string
  by: string
  /** who its Send, notes and messages go to: the agent that made the latest version, or the place's coordinator once
   *  that agent's task is over */
  keeper: string
  /** the folder it is kept for, and that folder's name ("~" at home): the list's All shows it */
  folder?: string
  folderName?: string
  /** "<machine>|<folder>": the store it is in, as a space's store.key names it */
  store?: string
  /** the machine it is kept on, when another (its files come from there) */
  machine?: string
  /** the task whose agent made it (SHEP-7) */
  task?: string
  /** the check's picture of it, for the list */
  thumb?: boolean
  /** the chats its kept versions came from (a chat's ⋯ → Artifacts) */
  chats?: string[]
  /** newest first */
  versions: ArtifactVersion[]
}

export interface ArtifactVersion {
  n: number
  /** when it came (ms) */
  at?: number
  when: string
  by: string
  note?: string
  /** the version whose HTML it shows: one that only brought new data shows the HTML before it */
  html: number
  /** what it brought, when not a new page: only data, or only a title */
  what?: 'data' | 'title'
  /** this version's kind, when it differs over its versions (a converted one: gpui before, recipe after) */
  kind?: 'recipe' | 'gpui'
  /** a gpui version: when the window last took its picture (ms; the web shows it in its place) */
  picture?: number
}

/** an artifact as posted in a chat: the version it came with. A message of its own (words posted with it come just
 *  before it), so it takes reactions and replies like any message */
export interface ArtifactPost {
  id: string
  v: number
}

export interface Reaction {
  emoji: string
  by: 'me' | 'them' | 'both'
  /** sent while the agent shows a menu or is starting: waits like a typed message */
  pending?: boolean
}

export interface Message {
  id: string
  who: 'you' | 'agent'
  /** layer 12, behind its switch: Delivery's record of this message, each recipient's mark (web/shared/marks.ts); the
   *  page draws its marks from it and works none out */
  delivery?: { to: string[]; marks: Record<string, PageMark> }
  /** a `!` command you ran in the agent's own shell (its text is the command, with its `!`): running until what it
   *  printed comes back, then done or failed; out: what it printed (its end, when long) */
  command?: { state: 'running' | 'done' | 'failed'; out?: string }
  /** This answer was given through the voice call. */
  byVoice?: boolean
  /** the agent's first suggested reply (an older page's single suggestion; suggests holds them all) */
  suggest?: string
  /** the agent's suggested replies (its reply's last lines, best first, at most 5): bubbles above the box (SHEP-186) */
  suggests?: string[]
  /** a live row: when it last changed; at keeps its place in the chat */
  updated?: number
  /** plain text (yours) or markdown (the agent's) */
  text?: string
  /** "Answered “Rerun CI on main?”" */
  answered?: string
  /** answered on the question's copy in a space's chat: a link there */
  elsewhere?: Question['elsewhere']
  artifact?: ArtifactPost
  /** a call to an MCP tool that has a view (MCP Apps): the view, drawn in the chat (the mcp-apps plugin) */
  app?: { id: string; server: string; tool: string; machine?: string }
  question?: Question
  reactions?: Reaction[]
  /** really held: the agent shows a menu or permission prompt, is still starting, or is out of reach (a busy one takes
   *  it at once, so an ordinary message never has this) */
  waiting?: boolean
  /** why it waits: a menu is up (typed text could pick an option), the agent is starting, a CLI command waits for the
   *  turn to end, it is in the CLI's own queue until its next step, its agent's question (a card) waits for your answer
   *  and it goes by itself after it (dmalis/shepherdr#59), or nothing here: its machine is out of reach */
  waitsFor?: 'menu' | 'start' | 'turn' | 'queue' | 'answer'
  /** an attached file: each one is a message of its own, right after the text it came with; an agent's picture or
   *  video named in its words (core/chat-view.js mediaIn) comes the same way, with its Markdown words as alt */
  file?: { name: string; path: string; alt?: string }
  /** the id the screen gave what you sent: it showed it at once, and this message takes its place */
  cid?: string
  /** #965 (layer 9): your words are still in the agent's message box, not sent, since then (service/box-watch.ts):
   *  edited there, or its agent busy; discarded: you took it back (its actions gone) */
  unsent?: { since: number; edited?: boolean; busy?: boolean; discarded?: boolean }
  /** what it answers: a short quote of that message, and its id while the chat still has it (a tap jumps to it) */
  reply?: ReplyQuote
  /** a thin "New session" divider before this message */
  newSession?: boolean
  /** Shepherdr's update card about a task, drawn as the card; its text ("SHE-4 is done: …") is what a reaction or a
   *  reply quotes */
  card?: UpdateCard
  /** a turn's tool steps, as a few rows in plain words, just before its last reply */
  activity?: TurnActivity
  /** a secret the agent asked for (shepherdr secret ask): a masked box to give it in */
  secret?: SecretAsk
  /** 3.0's quiet row for a message the person didn't type: a launch brief ("New session", "Task brief") or one
   *  another agent sent ("Message from Reviewer"); its words (text) open under it. bare: no preview (a fresh start);
   *  from: who sent it ("Reviewer", "Assistant on m3"), only on a message from another agent, drawn as a message;
   *  to: whom, on a message this chat's own agent sent another (from is then itself: "Assistant" → "SHEP-4") */
  brief?: { label: string; bare?: boolean; from?: string; to?: string }
  /** a message between agents (SHEP-368), as one quiet row that opens to its words (text): to whom this chat's agent
   *  sent it (dir "to": "Message to #root on vm-demo", "Message to Fix login") or who sent it here (dir "from").
   *  how: what sent it (hc, assistant, reply, fix); state: whether it got there, once its sender's command said
   *  (delivered; waiting: held for later, as the person is writing to it or its agent stopped; failed: not delivered,
   *  why in words); files: the names of the files it came with */
  relay?: Relay
  /** a task's brief, the first message of its chat (SHEP-330): what its agent was given, from the moment the task exists */
  taskBrief?: TaskBrief
  /** 3.0's task news line in an Assistant's chat (core/chat-view.js newsWords): its mark, what happened, the rest;
   *  live: the task's newest wait line while it still waits; accept: the newest ready line of a task still Ready */
  news?: { task: string; ref: string; event?: string; mark: 'started' | 'needs' | 'ready' | 'done' | 'other'; what: string; text: string; live?: boolean; accept?: boolean;
    /** the wait's kind on a waiting, needs-you or failed line (shepherdr-task's needs: reply, attention, stopped, asks; #114) */
    needs?: string }
  /** the agent's own question as the log has it (3.0's "Asked you" box): open, answered, or closed without one */
  asked?: 'open' | 'answered' | 'dismissed'
  /** a short recap of what happened while you were away (the CLI's own, or its answer to the Recap ask), or a
   *  heads-up note its CLI wrote: a quiet block of its own, never a bubble */
  recap?: 'recap' | 'heads'
  /** an error the CLI wrote: red words, no bubble */
  error?: boolean
  /** images sent with it that the chat can't show, as 3.0's paperclip line ("1 image") */
  images?: number
  /** a publish the artifacts' registry doesn't list yet ("Publishing an artifact…") */
  publishing?: boolean
  /** 3.0's quiet line for an ask or start screen that closed: what it asked and how it went ("Run: npm test · Allowed
   *  in the chat") */
  ended?: string
  /** dmalis/shepherdr#45: when the permission it asked was answered (ms), shown after its line in the reader's clock */
  endedAt?: number
  /** dmalis/shepherdr#45: nobody answered it here, so it may still wait in its agent's terminal */
  endedWaits?: true
  /** the tasks your message mentions (#HAT-1), as 3.0's chips under it: a press opens the task */
  mentions?: { task: string; ref: string; title: string }[]
  at?: number
}

/** a message between agents, drawn as one quiet row (Message.relay) */
export interface Relay {
  dir: 'to' | 'from'
  name: string
  how?: 'hc' | 'assistant' | 'reply' | 'fix'
  state?: 'delivered' | 'waiting' | 'failed'
  why?: string
  files?: string[]
}

/** a secret an agent asked for by name: the human types or pastes it in a masked box, for one of the levels offered;
 *  only its name ever shows, never its value */
export interface SecretAsk {
  id: string
  name: string
  /** a task worker's, in its Assistant's chat: its task */
  by?: { ref: string; title?: string; chat: string }
  /** why the agent needs it, in its words */
  why?: string
  /** several agents on one machine ask for the same name: one box answers them all; who each is and why it needs it,
   *  oldest first */
  askers?: { who: string; why?: string }[]
  /** where it may be kept, the agent's space first: a level's id (p:<machine>:<space>, m:<machine>, all) and its name */
  levels: { id: string; label: string }[]
  /** saved: where, by its level's name */
  saved?: string
}

/** what kind of step a tool call is, for its icon and its row */
export type StepKind = 'run' | 'read' | 'edit' | 'search' | 'web' | 'agent' | 'other'

/** What a tool call did, in plain words, from its tool and input (the agent's own short description where it gave one) */
export interface StepWords {
  /** once over: "Checked the task list", "Read app.ts", "Searched the code for “review”" */
  title: string
  /** while it runs: "Checking the task list" */
  doing: string
  /** until it runs: "Wants to check the task list". A step logged before this came has none, and says what it is doing */
  wants?: string
  /** what it is on, to group by: a file's name (read, edit), a search's words; may be empty */
  target: string
  /** the raw thing, one tap deeper: the command, a file's path, the pattern, the address */
  detail?: string
  /** an edit's lines added and removed */
  added?: number
  removed?: number
  /** a test run: its outcome ("41 passed") reads from its output once over */
  test?: boolean
}

/** One tool call of an agent's turn: what it did, on what */
export interface Step extends StepWords {
  id: string
  kind: StepKind
  /** the tool's own name: Bash, Read, exec_command */
  tool: string
  at: number
  /** when it ended; none while it runs */
  end?: number
  failed?: boolean
  /** it has not run: it waits for your yes, or was refused. Its words already say so */
  unrun?: boolean
  /** a test run's outcome: "41 passed", "2 failed, 39 passed" */
  result?: string
  /** it started this background job (Job.id) */
  job?: string
  /** its raw output can be read (activityOf, what: 'output') */
  output?: boolean
  /** 3.0's open tools row: the first lines it printed (core/chat-reader.js results) */
  out?: string
}

/** A turn's steps grouped into rows that read at a glance: "Edited 2 files: app.ts, panel.tsx", "Ran tests: 41 passed" */
export interface StepRow {
  /** the same row whether it came with the turn or from its steps */
  key: string
  kind: StepKind
  text: string
  added?: number
  removed?: number
  /** how many of its steps failed */
  failed?: number
  /** its steps (Step.id), in order */
  steps: string[]
}

/** A turn's steps as the chat shows them: a few rows at a glance; all its steps come when it opens (activityOf, what:
 *  'turn') */
export interface TurnActivity {
  /** the turn's id, to ask for its steps */
  id: string
  at: number
  /** when it ended; none while it runs */
  end?: number
  /** the rows that say most, at most three, in the order they happened */
  rows: StepRow[]
  /** how many rows more it has */
  more?: number
  /** how many steps */
  steps: number
  /** the step it is on now (a live turn only) */
  now?: Step
  /** how many failed */
  failed?: number
  /** 3.0's tools row, closed: "Read 3 files, ran 2 commands" (core/chat-log.js summary) */
  summary?: string
}

/** Work an agent started in the background that still runs */
/** one of a pull request's checks while a Ready task waits on them (core/checks-wait.js) */
export interface CheckRun {
  name: string
  state: 'passed' | 'failed' | 'running' | 'queued' | 'skipped'
  /** started and ended (ms; 0 when not yet) */
  at: number
  end: number
  /** how long the same check took on this repo's earlier pull requests (ms; 0 when not known) */
  typical: number
  url?: string
}

/** what a Ready task waits on while its pull request's checks run: running (the time left where known), failed (one
 *  went back to its agent) or slow (one runs far past its usual time); its line, and what happens once they're done */
export interface ChecksWait {
  state: 'running' | 'failed' | 'slow'
  line: string
  next: string
  passed: number
  total: number
  /** more checks will come (a workflow not started yet) */
  more: boolean
  /** it merges by itself once they pass */
  auto: boolean
  runs: CheckRun[]
  /** the facts the words come from, carried so the page tells them again the same (core/checks-wait.js waitWords) */
  back?: boolean
  failed?: boolean
  cut?: { p?: number; o?: number; f?: number }
  approval?: boolean
  held?: boolean
  base?: string
}

export interface Job {
  id: string
  /** child: its own helper agent in herdr (SHEP-54: a reviewer it started), a chat of its own */
  kind: 'agent' | 'shell' | 'monitor' | 'headless' | 'child'
  /** what it is: a subagent's description, a shell's command, a headless CLI's words */
  title: string
  at: number
  /** what it does now: its latest step, or its output's last line */
  now?: string
  /** its own steps (a subagent, a headless agent) or its output (a shell) can be read (activityOf, what: 'job') */
  more?: 'steps' | 'output'
  /** a shell's or watcher's command line */
  command?: string
  /** it can be stopped from here (action stop-job) */
  stop?: boolean
  /** a child: its chat's key (t:<address>), working / needs / done, its role and CLI, when it ended */
  chat?: string
  status?: 'working' | 'needs' | 'done'
  role?: string
  cli?: string
  ended?: number
}

export type ActivityAnswer = { steps: Step[]; more?: number; catchingUp?: boolean; warning?: string } | { output: string; cut?: boolean } | { error: string }

/** A reply's quote of the message it answers */
export interface ReplyQuote {
  /** none when that message is no longer in the chat (only the quote is known) */
  id?: string
  who?: 'you' | 'agent'
  /** the start of its words, a file's name, or an artifact's title and version */
  text: string
  file?: boolean
  artifact?: boolean
  /** a reply to a task (its row's Reply in chat, or a slide on it): the task's id; text is its title */
  task?: string
}

/** One small update card Shepherdr posts in a project's coordinator chat. */
export interface UpdateCard {
  id: string
  /** the task it is about */
  task?: string
  /** the task's state when last updated */
  status?: TaskStatus
  /** a few words on one line ("Started"), or a task's state and its summary ("Ready: Dark mode works"); a task has one
      such row in a chat, updated where it stands */
  text: string
  /** the task's pull request, linked from the card */
  pr?: { number: number; url: string }
  /** a machine health card: what crossed its limit (or came back under it); text says it in words */
  health?: { level: HealthLevel; machine: string }
  /** the project's base branch went red on GitHub ("main"); text says which checks failed */
  red?: string
  /** its agent started again (text: "Restarted on Codex (GPT-6-Sol, high)") */
  restart?: boolean
  /** a task that needs you: a record of what it asks. It is answered in Needs you or its own chat, never here */
  ask?: CardAsk
}

/** what a needs-you card asks, from its task's chat: its question cards, or the agent's plain question */
export interface CardAsk {
  /** the task's chat, where the answer goes */
  chat: string
  /** its question cards, as asked; on screen each as it stands in the task's chat */
  questions?: Question[]
  /** a plain question with no choices: the agent's words, answered with a reply */
  reply?: { id: string; text: string }
  /** once answered: where (older cards: 'space', answered on the card) and the words, if known */
  answered?: { where: 'space' | 'task' | 'terminal'; text?: string }
  /** on screen: it still waits, so the card leads to Needs you */
  open?: boolean
}

/** One thing waiting on the human, from any agent on any machine: its own card, never a forwarded copy. */
export interface Need {
  /** the request's id in its chat; 'attention' when the agent waits with no card */
  id: string
  /** the agent's chat, where the answer goes */
  chat: string
  place: string
  /** the task it belongs to; none for a coordinator */
  task?: string
  /** when it began to wait (ms) */
  at: number
  question?: Question
  secret?: SecretAsk
  /** An inferred task wait the space's Assistant handles first. It stays visible in the app. */
  assistantFirst?: true
  /** A step the person needs to take in the agent's browser or desktop. */
  hands?: true
  /** no card: what the agent last said, or why it waits, answered with a reply */
  text?: string
  /** no card: the message that text is, for the reply to quote */
  reply?: string
}

/** a machine's name as the human reads it ("Mac mini"), from its key, a place's machine ("Mac") */
export const machineName = (machines: Machine[] | undefined, machine?: string) => machines?.find((m) => m.machine === machine)?.name ?? machine ?? ''

/** The brief a task's agent was given, drawn as the first message of its chat (core/chat-view.js taskBrief) */
export interface TaskBrief {
  title: string
  /** the prompt as the space's Assistant wrote it */
  text: string
  /** its Settings block's lines ("Review: off"), folded away */
  settings?: string[]
  /** who wrote it: "Assistant" */
  from: string
  /** waiting: no agent yet; sent: its agent started and hasn't taken it in yet; read: its agent took it in */
  state: 'waiting' | 'sent' | 'read'
}

export interface Chat {
  key: string
  /** A change to a running chat's settings, while the agent applies it. */
  settingsUpdate?: string
  /** the agent's and yours, and Shepherdr's update cards among them */
  messages: Message[]
  /** herdr says the agent works: the CLI takes what you send at its next step */
  working?: boolean
  /** it works, but no message you will see is on its way: its turn is over and only background work runs (a subagent,
   *  a shell), or in a turn it started itself (news, background work waking it) no reply has shown yet; no dots then */
  background?: boolean
  /** what a screen sent (by its Message.cid) that waited for the agent and then couldn't go in, and why */
  failed?: { cid: string; error: string }[]
  /** finished agent: writing resumes it */
  finished?: boolean
  /** 3.0's first row: the log is read from its start ("Start of conversation"), or earlier pages are left to load
   *  as the chat scrolls up ("Loading earlier…") */
  top?: boolean
  earlier?: boolean
  /** 3.0's working line over the box: what it does now (empty: "Working"); waits: only waiting (a clock, no spinner) */
  doing?: string
  waits?: boolean
  /** 3.0's Needs you card over the box: it asks in its terminal and no card here asks for it; what it says it waits
   *  for, or empty */
  blocked?: string
  /** a note at the conversation's end (a lost session being started again) */
  note?: string
  /** its turn is over but work of its own still runs in the background ("1 background command running"): a quiet
   *  line under its last message, no dots and no Stop */
  bgNote?: string
  /** a space's Assistant that hasn't started (SHEP-263): nothing said yet, and `agent` is what its first message
   *  starts it on (its model menu changes that choice, nothing runs yet) */
  fresh?: boolean
  /** 3.0's notice instead of the conversation: opening it, not a chat agent, its log not found, its agent ended */
  notice?: 'opening' | 'unsupported' | 'none' | 'ended' | 'gone'
  /** the turn that runs now: how far it got and its step on now, drawn as one quiet line at the end of the chat */
  live?: TurnActivity
  /** what it started in the background that still runs: subagents, shells, headless agents */
  jobs?: Job[]
  cli: string
  /** what this CLI lets the + menu change; only what it supports is listed */
  controls?: ChatControls
  /** Recorded launch values, never inferred from Settings. Missing values are CLI defaults, not observed telemetry. */
  agent?: ChatAgent
  /** Settings for its role now say something else than what its agent runs on: a calm hint offers a restart */
  restart?: RestartHint
}

/** What a chat's agent runs on (SHEP-298: its terminal's arguments and log, never Settings), or, with planned, what its
 *  first message starts it on */
export interface ChatAgent { kind: string; model?: string; modelLabel?: string; effort?: string; speed?: string; perm?: string; /** fork #219: the size it compacts at, from its start flags */ compact?: number; runtime?: AgentRuntime; planned?: PlannedAgent; /** the window's model button: "Opus 5.5 · High" */ words?: string
    /** #1222: the extra flags it was started with, one word each ("--advisor=opus") */ flags?: string[]
    /** a newer version of its CLI it can update to (Update <agent>: service/agent-update.ts) */ update?: string }

/** no agent yet: what Settings will start it on, said as that and never as what runs (docs/runtime-state.md) */
export interface PlannedAgent {
  model?: string
  modelLabel?: string
  effort?: string
}

/** "Runs on {on} · Settings now say {want}", by the first that differs: the CLI, the model or the effort */
export interface RestartHint {
  on: string
  want: string
}

/** CLI-reported state, kept separate from the selected next-launch policy. */
export interface AgentRuntime {
  model?: string
  modelLabel?: string
  effort?: string
  effortUnsupported?: boolean
  /** its record says it set no effort: the model's own default runs */
  effortDefault?: boolean
  /** normal, fast or ultrafast; another word as the CLI logged it */
  speed?: string
  source: 'session' | 'hook'
  at: number
}

export interface ChatControls {
  /** the models its CLI offers, by name (Opus 5.5) */
  models: string[]
  model: number
  /** the effort levels the model it is on takes, as the CLI names them (low, xhigh) */
  efforts: string[]
  effort: number
}

export interface SettingRow {
  label: string
  key: string
  value: string
  /** free text instead of a pick list */
  text?: boolean
  /** private instruction text, saved explicitly without a repository file */
  multiline?: boolean
  /** a trigger's time rule or event rules (Autopilot's heartbeat): shown in words, never as written */
  trigger?: TriggerRow
  /** a whole file's words (a coordinator's HEARTBEAT.md), in a box as wide as the page */
  doc?: boolean
  /** a command (Tasks › Before the agent starts, When a task is accepted): its box in monospace */
  mono?: boolean
  /** Complete generated launch settings, plain text after the editable Heartbeat. */
  instructions?: string
  /** read-only row (plugins, machines) */
  fixed?: boolean
  /** a line under the row's label (a plugin of yours replaces the built-in one) */
  hint?: string
  /** a refusal or a fault shown under the row */
  warn?: string
  /** pick list values */
  options?: string[]
  /** a role's agent (Settings › Agents): its button opens the agent picker; pick: what is set, null for the default */
  agent?: RoleAgent
  /** on Everywhere: the spaces that set their own (3.0's "2 spaces use their own", each opening its settings) */
  others?: { id: string; name: string }[]
  /** on all machines: how many machines set their own ("1 machine uses its own") */
  machinesOwn?: number
  /** shown only once the row that reveals this opens it (a machine's own limits, behind Set its own) */
  hidden?: string
  /** a row that is one button (its words): pressing it sets the row's key back (null), as the window's Reset rows */
  button?: string
  /** its control can't be used now */
  disabled?: boolean
  /** a "Set its own" row: it opens the rows hidden under this name */
  reveals?: string
  /** a file edited in a sheet (an instructions template): its name */
  file?: string
  /** several picks at once, saved comma-joined (Autopilot's events) */
  multi?: { value: string; label: string }[]
  /** a number from min to max (step: what it goes up by, 1 when none), with its unit (plural, and one: singular);
   *  off: it may be left empty for off, zero: 0 is off */
  num?: { min: number; max: number; step?: number; unit?: string; one?: string; off?: boolean; zero?: boolean }
  /** the small heading it sits under (Tasks, Coordinators) */
  group?: string
  /** not set at this level: where its value comes from (All machines, a machine's name) */
  from?: string
  /** set at this level: the value a reset goes back to, and where that comes from (Default at All machines) */
  inherits?: { value: string; from: string }
  /** the exact line it adds to every new brief's Settings block, as it is set now (What agents are told) */
  line?: string
  /** the window's stepper: − and + step through these words, low to high (stepFrom: where a value off the list
   *  starts from) */
  steps?: string[]
  stepFrom?: string
  /** what an empty box says, dim (a note's example, Base branch's "Its branch now: main") */
  placeholder?: string
  /** a button beside its control (Home Assistant's Make home space): pressing it sets key to "on" */
  extra?: { label: string; key: string }
  /** words a Copy button beside it copies (Web's link) */
  copy?: string
  /** a machine's block starts here (Settings › Machines): its health and plans first ("local": this computer) */
  details?: string
}

/** Settings › Agents: a role's model button. sel: what it shows and the menu starts from; unset: no choice of its own
 *  (it runs the CLI's defaults, or the Reviewer the other CLI); other: "Use other CLI" shows beside it */
export interface RoleAgent {
  role: string
  pick: AgentPick | null
  sel?: AgentPick | null
  unset?: boolean
  other?: boolean
}
/** fast: true (Fast), false (standard) or 'ultrafast' (Codex's Ultrafast tier) */
/** compact (fork #219): the token count its CLI compacts at (Claude Code --autocompact, Codex model_auto_compact_token_limit); none: the CLI's own */
export interface AgentPick { agent: string; model?: string | null; effort?: string | null; fast?: boolean | 'ultrafast'; perm?: string | null; compact?: number | null }

/** a trigger setting as Settings shows it: in plain words, its next runs (a time rule's), and a few ready-made values
 *  to pick; anything else the coordinator writes from the human's words */
export interface TriggerRow {
  words: string
  next: string[]
  presets: { label: string; value: string }[]
}

export interface SettingSection {
  name: string
  rows: SettingRow[]
  /** one line on what the section is for, above its rows */
  about?: string
  /** text shown under the rows as it is (the lines every new brief ends with) */
  note?: string
  /** the note's heading ("Every new brief ends with" when none) */
  noteTitle?: string
  /** the machine whose level it is (a machine's or one of its projects'); none: All machines */
  machine?: string
  /** the level its defaults are set at, as a place id: all (All machines), m:<machine> or p:<machine>:<project> */
  level?: string
  /** one for all machines and projects (alerts, voice): shown once, whatever level is picked */
  global?: boolean
  /** only words in agents' prompts (What agents are told), not how Shepherdr runs */
  told?: boolean
  /** the secrets kept at its level, by name (Secrets): added, replaced and removed in masked boxes */
  secrets?: { name: string; at: number }[]
  /** Settings › Secrets, as the window's: every kept secret with where it is kept, and the agents waiting on one */
  vault?: { name: string; at: number; scope: 'everywhere' | 'machine' | 'space'; machine: string | null; space: string | null; where: string }[]
  asks?: { address: string; name: string; why: string; who: string; scope: string }[]
  /** Secrets: the machine that keeps them (name null: this one; "" not linked), and the machines they can move to */
  kept?: { here: boolean; set: boolean; auto?: boolean; serve?: string | null; name: string | null; reachable: boolean; choices: { name: string; here: boolean; state: string }[]; moving: string | null; error: string | null }
  /** Web: its QR code (an SVG picture's data URL) and the words over it */
  qr?: string
  qrTitle?: string
}

export interface Alert {
  id: string
  from: string
  title: string
  body: string
  /** where tapping it goes; focus: the message or card (by its id, or its question's) brought into view and lit up */
  go: { place: string; task?: string; focus?: string }
  /** one alert per task (its id) or coordinator question: a newer one with the same tag takes the old one's place */
  tag?: string
  /** the card it is about: where a device shows buttons on alerts, they answer it */
  card?: { chat: string; question: string; choices: { label: string; choice: number }[] }
  /** a new message in a coordinator's chat, nothing more: it buzzes only where Notify is All */
  message?: true
  /** about a task (from its agent, or what it needs): it buzzes whatever its place's Notify, which is its coordinator's */
  task?: true
  /** nothing new: what this chat waited on is over, and its alert goes without a sound */
  clear?: true
}

/* ---------- a task's worktree, read only, for its side panel ---------- */

/** the files in a task's worktree: tracked ones and new ones git doesn't ignore */
export interface TreeFiles {
  files: string[]
  /** more files than listed */
  more?: boolean
}

/** one file of a task's worktree */
export interface FileText {
  path: string
  size: number
  text?: string
  binary?: boolean
  /** only its start is shown */
  tooBig?: boolean
}

/** one file a task changed against its base */
export interface DiffFile {
  path: string
  /** a renamed file's old path */
  from?: string
  status: 'added' | 'modified' | 'deleted' | 'renamed'
  /** lines added and taken out */
  add: number
  del: number
  binary?: boolean
}

/** what a task changed against its base (main): committed or not */
export interface Diff {
  base: string
  /** what it is compared with, as the window's Changes says it ("Against main"); none: only what isn't committed */
  against?: string | null
  files: DiffFile[]
  add: number
  del: number
}

/** one changed file's unified diff */
export interface Patch {
  path: string
  text: string
  binary?: boolean
  tooBig?: boolean
}

export interface PrCheck {
  name: string
  state: 'pass' | 'fail' | 'pending' | 'skip'
  url?: string
  /** its workflow's name, on hover after its word */
  workflow?: string
}

/** a task's pull request on GitHub */
export interface PullRequest {
  number: number
  title: string
  state: 'open' | 'draft' | 'merged' | 'closed'
  url: string
  /** its branch and where it merges ("task/7 → main"), and the size of the change */
  head?: string
  base?: string
  add?: number
  del?: number
  files?: number
  checks: PrCheck[]
  /** Missing access or unreadable checks is different from no checks reported. */
  checksError?: string
}

/** one alert in the alerts list (service/inbox.ts, fork #37): what it said, its space and task, and where it opens;
 *  waits: it waited on you (Needs you, Ready), closed: when it stopped; read on any device, read on all */
export interface InboxItem {
  /** the push alert it records (service/push.ts alertsOf's key): what resolves it */
  key?: string
  /** fork Needs you 4/6: the open action it was about (its link names it too): a new round under the same key is a new row */
  action?: string
  id: string
  at: number
  title: string
  body: string
  topic: string
  tag: string
  place?: string
  task?: string
  url?: string
  waits?: true
  closed?: number
  read?: true
}

export interface Snapshot {
  /** layer 12, behind its switch: Delivery's conversations (messagesOf), each drawn as its quiet line or its pinned
   *  answered card (web/shared/marks.ts lineOf); the demo fills it until layer 12b reads the conversation store */
  conversations?: PageConversation[]
  /** layer 12c (#634): how many conversations the read left out (past its limit, or with a mark outside the contract),
   *  by the space chat each belongs to (12d: a chat says only its own) */
  conversationsLeftOut?: Record<string, number>
  /** 3.2: each chat's and task's screen where its agent has one open or needs the person's hands, by "chat:<space>",
   *  "task:<id>" or "machine:<key>" (none: idle, and yours to use) */
  screens?: Record<string, ScreenInfo>
  /** 3.2: what Settings shows, for everything and for each space that set its own */
  config?: Config
  /** 3.2: the root space's id: one agent in a home folder on the serving machine */
  everything?: string
  /** 3.2: warnings for the line above Everything's message box: a plan over 75%, a machine running low or out of reach;
   *  save (dmalis/shepherdr#599): a record of the person's the service couldn't save or confirm on disk */
  /** list: a task list that couldn't be read whole (dmalis/shepherdr#820), named in Tasks › Now too, whatever its filter */
  warnings?: { id: string; kind: 'usage' | 'machine' | 'save'; text: string; list?: true }[]
  terminalTransport?: 'core'
  name: string
  /** Main machine's stable key; its human-facing name is in machines. */
  host: string
  /** every space, in the sidebar's order: each machine's home space first */
  places: Place[]
  /** the machines, as headings over their spaces, in the sidebar's order */
  machines: Machine[]
  tasks: Task[]
  automations: Record<string, Automation[]>
  /** every artifact, of every machine */
  artifacts: Artifact[]
  /** open coordinator questions, by place id (a choice card's id, or "blocked" on the CLI's own menu): counted as waiting on you */
  asks: Record<string, string>
  /** everything waiting on the human, oldest first, each once: what the Needs you view lists and every count counts */
  needs: Need[]
  /** fork Needs you 5/6: every open action, whose it is and where it leads (web/shared/attention.ts): every count,
   *  Needs you list, the badge, the glance feed and which alerts may reach a device read it */
  attention?: Attention
  settings: SettingSection[]
  /** the web app's plugins left out (switched off in Settings › Plugins): a page started with others reloads */
  off?: string[]
  /** a source like demo marks its data as fictional */
  demo?: boolean
  /** dmalis/shepherdr#848: the channel this Shepherdr is, when it isn't Stable ("Insiders"): its chip and About row */
  channel?: { name: string; label: string }
  /** dmalis/shepherdr#848 phase 2: Moving Stable up's two gates and their sources, on Stable with Insiders beside it:
   *  Settings › About's rows */
  stableMoves?: { hours: number; hoursFrom: string; e2e: boolean; e2eFrom: string; card: boolean; cardFrom: string }
  /** where the human's name in chat lines comes from */
  user: string
  /** when each chat (by its key) last had something new from its agent or Shepherdr (ms): it shows bold until read */
  last?: Record<string, number>
  /** how far you have read each chat (ms), the same on every device; '*': since when read marks are kept, so anything
   *  older counts as read */
  read?: Record<string, number>
  /** the agents' own alerts (shepherdr-task alert), one per agent, as the window's toasts say them (service/push.ts
   *  agentAlerts): "HERD-4 · <title>" over its body, its chat, and whether it reaches the person (its space's Notify) */
  alerts?: { id: string; at: number; title: string; /** its own words, without who sent it (#1561) */ what?: string; body: string; chat?: string; /** the task it is about (SHEP-255): its row shows it; none: no task's, not in Tasks */ task?: string; place?: string; notify: boolean; ended?: true; machine?: string | null; memory?: true; /** #1545: Restart all (the restart-all action) */ restart?: true; /** fork Needs you 3/6: a machine's warning (memory, a restart, a provider cutting off): opt-in on a device */ ops?: true; /** fork Needs you 6b: a hand-up of these waits (shepherdr-task alert --task): the waits' own action says it, so the alert itself stays out of the lists and the bell */ waits?: string[]; /** layer 11b: a command the guard held for the developer (Needs' source prompt): Copy command, Leave it */ prompt?: true; command?: string; /** layer 11c: the session and folder it was run in, and whether it was kept cut (web/shared/held-command.ts) */ session?: string; folder?: string; cut?: true }[]
  /** the alerts list (the bell, web/plugins/inbox, fork #37): every push alert of the last 7 days, newest first */
  inbox?: InboxItem[]
  /** dmalis/shepherdr#731: each hand-up's one answer, as the service claimed it (service/hand-up-answer.ts): its card shows
   *  it, and keeps its Retry until it is confirmed */
  handUpAnswers?: HandUpAnswer[]
  /** the sidebar's sections, as Slack's, each with its spaces in the human's order: the top ones first (Pinned, id
   *  'pinned', among them), then each machine's, its machine in order (shared/order.ts) */
  sections?: Section[]
  /** the Feedback page (plugin feedback, friction loop #94): every problem in Shepherdr this machine kept */
  feedback?: FeedbackList
  /** Triage (plugin triage, fork #235): what Settings › Triage shows beside its keys, and the cards waiting for your
   *  answer (Needs you). None while the plugin is off. */
  triage?: TriageView
  /** the quiet stall view (plugin stalls, dmalis/shepherdr#488): installs recorded as held. None while it is off */
  stalls?: { held: StallHeld[]; waits?: StallWait[] }
  /** dmalis/shepherdr#1185: the held Stable run's one card for the developer's yes (service/stable-card.ts) */
  stableCard?: StableCard & { task?: string }
  /** dmalis/shepherdr#756: the Assistants' own open questions to the person (shepherdr-task alert --ask), each a card
   *  under Needs you that never holds its Assistant's turn (web/shared/person-asks.ts) */
  personAsks?: PersonAsk[]
}

/** dmalis/shepherdr#756: one open question of a space's Assistant's (shepherdr_task/person_ask.py), as the service
 *  reads it from its task list. Its answer goes back to that Assistant as one news line. */
export interface PersonAsk {
  /** its id, with its machine before it (machine:id) for another machine's: a re-ask keeps it */
  id: string
  /** the question, one line */
  q: string
  /** why, a line or two */
  why?: string
  /** up to four answers, the Assistant's recommendation first */
  choices?: string[]
  /** the space it was asked in (a place id) */
  place: string
  /** asked at (ms) */
  at: number
  /** asked again with new words at (ms) */
  again?: number
  /** answered, its delivery not confirmed yet: on its way to a busy Assistant (`waiting`), its hand-over failing and
   *  retried (`retrying`, never said as the Assistant stopped), or kept until one runs
   *  there again. Not counted: nothing is the person's to do */
  sent?: { at: number; text: string; waiting?: true; retrying?: true }
  /** #928: a setting request: it asks the developer to change one project setting (alert --ask --setting). Only the
   *  developer settles it (Needs' row 1, source override); it closes when they answer or the setting moves */
  setting?: SettingAsk
  /** layer 10d part 6 (Feedback ba8f231713): it offers a Ready task's Accept in one tap, by that task's title; the
   *  tap sends only the card and its revision (shepherdr-task binds it to the task's record as the card showed it) */
  accepts?: { title: string }
}

/** #928: the project setting a request names, as its Settings row says it */
export interface SettingAsk {
  /** its declared key, "tasks.review_rounds" */
  key: string
  /** its Settings row's label, "Review rounds" */
  label: string
  /** the value its Assistant recommends, and the project's value when asked (its value now while the request is open), as the settings file keeps them */
  value: string | number | boolean
  was: string | number | boolean
  /** each as its Settings row says it, "2" and "1" */
  valueWords: string
  wasWords: string
  /** the project: its folder's last part */
  project: string
  /** its key in Config.repos (the settings file's repos): its folder here, "<machine>:<folder>" on another machine */
  repo: string
}

/** One of Triage's yes cards: a draft it holds until you say (another machine's or space's words, or a privacy
 *  check that wasn't sure), or an outside issue you marked ready (Start a fix for this?). Its hash binds your answer
 *  to this exact text: a changed text asks again. */
export interface TriageCard {
  /** draft:<f|c>:<key>, start:<issue>, or batch (the backlog's one batch yes) */
  id: string
  kind: 'draft' | 'start' | 'batch'
  /** the batch's drafts, each a new issue whose words passed the privacy check: its yes is bound to `hash`, the hash
   *  of every item's finding, revision and text hash; the drafts it holds back are their own cards */
  items?: TriageBatchItem[]
  /** a draft's finding (c: a copy of another machine's, keyed machine:id) and its revision */
  key?: string
  copy?: boolean
  rev?: number
  /** an outside issue's number; a draft's: the issue its comment goes on */
  issue?: number
  /** a draft's: a new issue (create) or a comment on `issue` */
  action?: 'create' | 'comment'
  /** owner/name on GitHub */
  repo: string
  title: string
  body: string
  hash: string
  /** the text was too long to carry here whole (its hash isn't what the card shows): No only */
  cut?: boolean
  at: number
  /** why a draft waits: machine, written (by an agent, by hand), unknown (where its words came from), space (another
   *  space's words), private (the check found something), retry (it was posted once, GitHub's answer was lost, and a
   *  look proved it isn't there: it goes again only on this card's Yes, #409) */
  why?: string
  /** what the privacy check found: its kind and line, never the text */
  found?: string[]
  /** a retry's: what gh answered when it was posted, one line */
  err?: string
}

/** One draft in Triage's batch card: exactly what Yes posts for it, as a new issue */
export interface TriageBatchItem {
  /** the finding (copy: another machine's, keyed machine:id) and its draft's revision */
  key: string
  copy: boolean
  rev: number
  /** the hash of its target, title and body (the single card's) */
  hash: string
  title: string
  body: string
  /** the finding's kind (bug, confusing, workaround, miss, manual), or none */
  kind: string | null
  at: number
}

export interface TriageView {
  /** agents.feedback_repo when it is a valid repo that isn't upstream's */
  destination: string | null
  /** the repo Triage files this machine's findings in now (on, not paused, fenced); none: nothing posts */
  files: string | null
  /** each of this machine's repos the page can show, by folder: its GitHub repo, its schedule, why Triage does
   *  nothing there now */
  repos: Record<string, { repo: string | null; stopped: string | null; schedule: { id: string; paused: boolean; space: string | null; by: string | null } | null }>
  cards: TriageCard[]
}

/** Triage's keys at one level (service/triage-keys.ts) */
export interface TriageKeys {
  level: 'off' | 'score' | 'fix'
  fix_from: number
  fixes_per_day: number
  ask_merge: boolean
}

/** One problem in Shepherdr itself, as the Feedback page shows it (service/feedback.ts, from shepherdr-task's record) */
export interface FeedbackRow {
  /** its id, stable for its life (shepherdr-task feedback --key) */
  id: string
  line: string
  /** the fix proposed for every user, one line */
  fix?: string
  kind?: 'bug' | 'confusing' | 'workaround' | 'manual' | 'miss'
  /** where the page shows it: found (waits for the person), filed, later (Not now), declined (Said no), fixed (the
      person said it works, a day ago or more: folded history) */
  section: 'found' | 'filed' | 'later' | 'declined' | 'fixed'
  /** shepherdr-task's own state (filing: being filed now) */
  state: string
  /** its origin: the bare space id of its first report (another machine's: "vm/sp1", as its places are named) */
  space?: string
  /** the linked machine that kept it (slice 8), its name in herdr-core; none: this machine. Rows are told apart by
      machine and id: one id on two machines is two problems */
  machine?: string
  /** its machine's list can't be acted on now (slice 8): stale (out of reach: its rows as of the last read), old (its
      Shepherdr is older than this page: its record read as it is). Shown, with no buttons */
  readOnly?: 'stale' | 'old'
  /** who noticed it first, never a key */
  from?: { task?: string; chat?: true; person?: true; action?: string; agent?: true }
  count: number
  /** its newest report (ms) */
  at: number
  /** Not now's end (ms); null: when it happens again */
  until?: number | null
  /** the issue, once filed */
  url?: string
  /** Feedback offers is off in its origin: kept and shown, nothing more but Never */
  off?: boolean
  /** no chat runs in its origin now: Write it up goes to Everything's (the spec's "no Assistant running") */
  noChat?: boolean
  /** what its last check on GitHub found (shepherdr-task feedback --check, slice 3): possible matches, the newest release;
      failed: GitHub couldn't be reached since, so this is the last check (or none yet) */
  check?: { matches: FeedbackMatch[]; newest?: string; installed?: string; failed?: true }
  /** the issue it follows (the person's Follow this one): nothing was posted */
  following?: { title: string; url: string }
  /** the text an Assistant wrote up for GitHub (slice 4): File it… shows it whole, Post it is the yes for this revision */
  draft?: FeedbackDraft
  /** the person said yes to this revision of the draft (Post it, or in chat) */
  approved?: number
  /** its post, once there was a yes: waiting (for the Assistant), posting, posted, refused (a clear no from GitHub before
      anything was written: why), unsure (it may have gone out: never posted again, looked for by its hidden line;
      absent once a look proved it isn't on GitHub, with gh's own answer in err, #409) */
  post?: { state: 'waiting' | 'posting' | 'posted' | 'refused' | 'unsure'; rev: number; why?: string; absent?: true; err?: string }
  /** what GitHub said of its issue last (shepherdr-task feedback --track, slice 5): open, or closed and why; a duplicate's
      canonical issue, followed on; at: when it was read (ms); failed: GitHub couldn't be reached since */
  outcome?: { state: 'open' | 'closed'; reason?: 'completed' | 'not_planned' | 'duplicate'; at?: number; failed?: true
    canonical?: { title: string; url: string; state: 'open' | 'closed'; reason?: 'completed' | 'not_planned' | 'duplicate' } }
  /** its fix (slice 6), once its issue closed as fixed: release, the first release whose tag has its closing commit;
      here: this machine's build has it (or its install said so), with tryIt, what to do to see it; update: not here,
      and this machine's version is older than release; unknown: this machine's build isn't known, so only the person
      can say it works */
  ship?: { release?: string; here?: true; tryIt?: string; update?: true; unknown?: true }
  /** the person's Works or Still broken, for the build installed now (at: when, ms) */
  tried?: { result: 'works' | 'broken'; at: number }
  /** it came back (slice 6): Still broken with its fix here, or reported again after Works or once its fix was here;
      issue: the issue it came back to, its comment's draft goes there */
  back?: { why: 'broken' | 'reported'; issue?: string }
  /** the filing gate's last verdict (#235, shepherdr_task/filing_gate.py), while it waits under Found: being fixed by a
      task (attach), already open (comment), may be fixed already (held), maybe the same as one of a few (maybe), or new
      (post); why, in plain words. File it… is the person's own Yes, which posts it as a new issue whatever it says */
  gate?: FeedbackGate
  /** dmalis/shepherdr#370: the issue or task that fixes it (shepherdr-task feedback --fixed-by, or its task's ready): it
      shows under Filed, being fixed while its task isn't done or its issue is open, fixed once one of them is */
  tie?: FeedbackTie
}

export interface FeedbackTie {
  state: 'fixing' | 'open' | 'done'
  /** its issue's last read on GitHub failed */
  failed?: true
  /** done: the task itself is done (its issue may close first, or after) */
  task?: { title: string; done?: true }
  /** read: GitHub's state as last read (open, or closed for a reason); absent: not read from GitHub yet */
  issue?: { number: number; url: string; title?: string; open?: true; closed?: 'completed' | 'not_planned' | 'other' }
}

export interface FeedbackGate {
  go: 'post' | 'attach' | 'comment' | 'held' | 'maybe'
  why: string
  issue?: { number: number; title: string; url: string; pr?: true }
  task?: { title: string }
  commit?: { short: string; subject: string }
}

/** a draft for GitHub: where it goes, its title and its body as posted (without the hidden line that finds it again) */
export interface FeedbackDraft {
  rev: number
  target: { repo: string; action: 'create' | 'comment'; issue?: number; title?: string }
  title: string
  body: string
}

/** an issue on GitHub a check found that may be the same problem (a duplicate's canonical issue, when GitHub names one) */
export interface FeedbackMatch {
  repo: string
  number: number
  title: string
  url: string
  state: 'open' | 'closed'
  reason?: 'completed' | 'not_planned' | 'duplicate'
  /** in Shepherdr's own repo, when problems are filed to another one (a fork): Follow only */
  makers?: true
}

export interface FeedbackList {
  rows: FeedbackRow[]
  /** how many wait for the person: under Found, and fixes on this machine not tried yet (the sidebar row's quiet count) */
  found: number
  /** Feedback offers is off for every space (Everywhere's): the page links the setting */
  off: boolean
  /** the record couldn't be read just now: the rows are the last ones read */
  error?: string
  /** Everywhere's agents.feedback_note: the line File it… shows above Post it (what a post also starts, say) */
  note?: string
  /** each linked machine whose list isn't read as it is now (slice 8): out of reach (stale, at: its last read), older
      (old), or without Shepherdr (none: nothing is installed there from here) */
  machines?: { name: string; state: 'stale' | 'old' | 'none'; at: number }[]
}

export type Action =
  | { type: 'plugin'; plugin: string; method: string; input?: unknown; cid: string }
  /** dmalis/shepherdr#756: the answer to an Assistant's own question card: its words, bound to the card's revision */
  | { type: 'person-ask'; ask: string; rev?: number; text: string }
  /** layer 11b: Leave it, on a command the guard held for the developer: its need cleared (shepherdr-task alert --clear) */
  | { type: 'need-clear'; id: string; ran?: boolean }
  /** read every machine's plan limits again, unless they were read a moment ago */
  | { type: 'limits-check' }
  | { type: 'voice-check' }
  /** cid: the screen's own id for what it sent, which comes back on the message (Message.cid); reply: the id of the
      message it answers; human: said in the app itself, the only kind of message that can take back a merge yes. Scripts
      leave it off */
  | { type: 'send'; chat: string; text: string; attachments?: string[]; cid?: string; reply?: string; replyTask?: string; human?: boolean; feedback?: { id: string; rev: number } }
  | { type: 'react'; chat: string; message: string; emoji: string }
  /** a secret kept at a level (all, m:<machine>, p:<machine>:<space>), or removed (null); kept on the main machine, so
      it names no chat or place to be passed on by. card: the agent's ask it answers, told once it is kept */
  | { type: 'secret'; level: string; name: string; value: string | null; card?: { chat: string; id: string } }
  /** the main machine kept a secret an agent asked for: its card says so, and its agent is told (no value) */
  | { type: 'secret-saved'; chat: string; card: string; name: string; level: string }
  /** fromAlert: a notification's button, which answers only the card the chat still waits on (an old alert's can't
      answer what came after, or a card already settled in words) */
  | { type: 'answer'; chat: string; question: string; choice: number; choices?: number[]; note?: string; other?: string; fromAlert?: boolean }
  | { type: 'page-send'; chat: string; page: string; text: string }
  | { type: 'page-note'; chat: string; page: string; note: string; target?: string }
  /** an artifact's page sent something, you noted on it, or wrote about it in its viewer: to its keeper. By its place,
      so another machine's goes there */
  | { type: 'artifact-send'; place: string; artifact: string; v: number; text: string }
  | { type: 'artifact-note'; place: string; artifact: string; v: number; note: string; target?: string; cid?: string }
  | { type: 'artifact-say'; place: string; artifact: string; v: number; text: string; cid?: string }
  /** where your held answers and notes on an artifact are now, by the marks their send gave (dmalis/shepherdr#535) */
  | { type: 'artifact-held'; place: string; artifact: string; marks: string[]; machine?: string }
  | { type: 'artifact-delete'; place: string; artifact: string }
  /** Mark up's notes from the shared browser, sent together into the task's chat */
  | { type: 'browser-notes'; cid?: string; chat: string; url: string; title?: string; viewport?: { w: number; h: number }; notes: BrowserNote[] }
  /** a project's automation: pause or go on, run now, remove. Only agents add or change one, through the command. By
      its place, so another machine's goes there */
  | { type: 'automation'; cid?: string; place: string; op: 'pause' | 'resume' | 'run' | 'remove'; name: string }
  | { type: 'model'; chat: string; model: string }
  | { type: 'effort'; chat: string; effort: string }
  | { type: 'keys'; chat: string; keys: string[] }
  /** ask the chat's agent for a recap (auto: the page's own, when you come back to it; never an error) */
  | { type: 'recap'; chat: string }
  | { type: 'text'; chat: string; text: string }
  | { type: 'call'; chat: string; on: boolean }
  /** the trust card's per-repo tip copied: not shown again for that repo (service/trust-tip.ts) */
  | { type: 'trust-tip'; key: string; card: string }
  /** place: the level it is set at, as a place id (all when none); a machine's or project's goes to that machine */
  | { type: 'setting'; key: string; value: string | null; place?: string }
  /** archive a task (on: true; its agent stops first) or bring it back; chat is its agent's key (ID/Agent) */
  | { type: 'archive'; chat: string; on: boolean }
  /** pin a task to the top of its lists (on: true) or unpin it */
  | { type: 'pin'; chat: string; on: boolean }
  /** pause a working task: its agent is interrupted (it stays alive) and the task is To do until written to */
  | { type: 'pause'; chat: string }
  /** its agent goes and the task is To do; its work stays */
  | { type: 'stop'; chat: string }
  /** Stop on a background shell or watcher over the box (Job.id) */
  | { type: 'stop-job'; chat: string; job: string }
  /** what the restart sheet shows for a coordinator (chat: its place id) or a task's agent (ID/Agent) */
  | { type: 'restart-info'; chat: string }
  /** Update <agent>: its CLI's own update, then the chat reopens on the same conversation */
  | { type: 'agent-update'; chat: string }
  /** start a coordinator or a task's agent again on this CLI, model and effort (none: the CLI's own; no kind: all as
      Settings say for its role); save: as its space's Settings for its role too */
  /** speed: normal, fast or ultrafast, '' for the CLI's own; left out keeps what it was started on. It lasts as long as this chat, and save leaves it out of Settings. */
  | { type: 'restart'; chat: string; kind?: string; model?: string; effort?: string; speed?: string; save?: boolean }
  /** mark a task done with nothing merged (shepherdr task close); refused (held) while it holds unmerged work, unless force */
  | { type: 'close'; chat: string; force?: boolean }
  /** undo done or ready (shepherdr-task reopen): a voice call's act reopen */
  | { type: 'reopen'; chat: string }
  /** a merged task's commits after its merge: add and start a follow-up task from its base carrying them (dmalis/shepherdr#48) */
  | { type: 'follow-up'; chat: string }
  /** dmalis/shepherdr#576: the person checked GitHub for an older record's earlier merge queue entry (shepherdr-task queue-checked) */
  | { type: 'task-queue-checked'; chat: string }
  /** dmalis/shepherdr#775: the person's Try again on a reviewer that waits for them (shepherdr-task review-retry); reviewer: its CLI */
  | { type: 'task-reviewer-retry'; chat: string; reviewer?: string }
  /** SHEP-38: start a task that hasn't started by itself later (shepherdr-task edit --at / --in, the words as typed), take that
   *  back (off: back to To do) or start a scheduled one now */
  | { type: 'schedule'; chat: string; at?: string; in?: string; off?: boolean; now?: boolean }
  /** delete a task: its agent, herdr space, worktree, branch, chat and record; refused while it holds work, unless force */
  | { type: 'delete'; chat: string; force?: boolean }
  /** forget a space (shepherdr space remove): its folder and code stay on disk, its coordinator closes, and its open
      tasks and chat come back if it is added again; refused while one of its tasks is working */
  | { type: 'space-remove'; place: string }
  /** the sidebar's order, dragged by the human: the machines (under 'all'), or one machine's spaces
      (under its id), or a section's (under its id), or the sections at the top ('sections') or in a
      machine ('sections:<machine id>'). Kept by the machine the screen talks to, never sent on to another */
  | { type: 'order'; under: string; ids: string[] }
  /** a space into a section, or back under its machine (to: the machine's id), before another there or last */
  | { type: 'move'; id: string; to: string; before?: string }
  /** a section of the sidebar made (at the top, or inside a machine: its key) or deleted (its spaces go back under their
      machines); renamed with 'rename'. Kept as the order is */
  | { type: 'section'; op: 'new'; name: string; emoji?: string; machine?: string }
  | { type: 'section'; op: 'delete'; id: string }
  /** the last section deleted, back in its place (its toast's Undo) */
  | { type: 'section'; op: 'restore' }
  /** a machine's or space's name as it shows everywhere ('' gives it back its own); kept by the main machine (id,
      not place: never sent on to another), and nothing else changes: its folder, repo, herdr space and task ids stay */
  /** a machine's or section's emoji too: '' takes it away, none leaves it */
  | { type: 'rename'; id: string; name: string; emoji?: string }
  /** chats you have read, each up to its Snapshot.last as the screen saw it. Kept by the machine the screen talks to,
      never sent on to another */
  | { type: 'read'; chats: Record<string, number> }

/** an agent's terminal as herdr draws it: its recent lines (ANSI), and the pane's size in cells (none from an older
 *  machine) */
export interface TermScreen {
  ansi: string
  cols?: number
  rows?: number
}

export type ServerEvent =
  /** rev: layer 12 (behind its switch), the snapshot's revision; the page comes back with it (?rev=) */
  | { type: 'snapshot'; snapshot: Snapshot; rev?: string }
  /** layer 12: the steps since the page's revision, each naming the one it builds on (none: it is current) */
  | { type: 'patches'; rev: string; steps: FeedStep[] }
  | { type: 'chat'; chat: Chat }
  /** what changed since the snapshot and the chat the page has (web/shared/patch.ts, #1468) */
  | { type: 'patch'; patch: SnapPatch }
  | ({ type: 'chatp'; key: string } & ChatPatch)
  /** a page off screen hears only this: how many things need the person (its title and app icon) */
  | { type: 'needs'; n: number }
  | ({ type: 'terminal'; chat: string } & TermScreen)
  | { type: 'offline'; since: number }
  /** the build of the web app the server serves, and its version: a screen on another build updates (SHEP-337) */
  | { type: 'build'; id: string; version?: string; stamp?: Stamp | null }
  | { type: 'update'; update: UpdateStatus | null }
  /** the answer to a screen's ping: its link still works */
  | { type: 'pong' }
  /** an agent shows the person an artifact (shepherdr-artifact open): this screen, the one they used last, opens it */
  | { type: 'show'; artifact: string }
  /** a wake word was heard on this screen's device (SHEP-240): it starts a voice call, or shows the one on */
  | { type: 'voice' }
  /** a tap on the phone app's alert (POST /api/open, SHEP-246): this screen goes where it points, in place */
  | { type: 'go'; url: string }
  /** fork Needs you 4/6: an alert sent while this screen is on screen: it says it as a notice of the app's own, unless
   *  its card is already on screen (its device gets no push) */
  | { type: 'alert'; alert: AlertEvent }

/** how Shepherdr's last update of itself went (update.json in its folder, written by the supervisor) */
export interface UpdateStatus {
  /** ok: running the newest commit; failed: kept the running version; restarting: about to come back on a new one */
  state: 'ok' | 'failed' | 'restarting'
  /** the commit tried last, and its subject line */
  commit: string
  subject: string
  /** the commit the running build was made from */
  built: string | null
  /** the release folder (in .releases) the server runs from */
  release?: string
  error?: string
  at: number
}

/* ---------- 3.2: the picker's lists, read from each agent's own catalog on a machine, never written into Shepherdr ---------- */

/** a model an agent offers: its speeds (service tiers) where it has more than one, its provider where an agent has several */
export interface CatalogModel {
  id: string
  name: string
  aliases?: string[]
  group?: string
  /** 'regular' first; also 'fast', 'ultrafast' */
  speeds?: string[]
  efforts?: string[]
  defaultEffort?: string | null
  /** fork #219: its context window in tokens, where Shepherdr knows it (Compact at offers sizes below it) */
  window?: number
}

/** an agent (a harness) herdr-core can run, on one machine */
export interface CatalogAgent {
  id: string
  name: string
  installed: boolean
  /** why it can't be picked there, when it is missing */
  why?: string
  models: CatalogModel[]
  /** the effort levels it has (none: no Effort switch) */
  efforts: string[]
  /** its permission modes, each with one line saying what it lets the agent do without asking (none: no row) */
  perms: { id: string; label: string; about: string }[]
  permDefault?: string
  defaultModel?: string
  defaultEffort?: string
}

export interface Catalog {
  machine: string
  agents: CatalogAgent[]
}

/* ---------- 3.2: settings, as the settings window shows them ---------- */

/** what one level sets: everything's, or a space's own on top of it */
export interface LevelConfig {
  /** layer 3c (rebuild.effective_settings on): where each row's value comes from, by its row id ("merge",
   *  "agents.Tasks", "review_rounds"…): task, brief, project, space, legacy, machine, everywhere or default */
  from?: Record<string, string>
  /** what chats, tasks and reviews run on */
  agents: { Chats: AgentPick; Tasks: AgentPick; Reviews: AgentPick }
  /** a second agent reviews each task before it is handed in */
  review: boolean
  /** both Claude Code and Codex review each task, in parallel; it passes only when both pass it */
  reviewBoth: boolean
  /** when a finished task merges: when I mark it as done, when its checks pass, or right away */
  /** dmalis/shepherdr#882: decides (Your Assistant decides at ready, the default), done (Ask the developer first),
   *  checks (On its own when checks pass), now (the older Right away) */
  merge: 'decides' | 'done' | 'checks' | 'now'
  /** Merge set by hand at this level (Everything shows Reset for it, its default value too) */
  mergeSet?: boolean
  /** the agent attaches proof whenever there is something to show */
  proof: boolean
  /** fork #11: how many rounds a review has (tasks.review_rounds; 0: no review), and what it must get fixed (tasks.must_fix) */
  rounds?: number
  mustFix?: 'blocker' | 'major' | 'minor'
  /** fork Needs you 3/6: Space alerts (a space's own "alerts" in the settings file): Muted lets only what needs you
   *  reach a device from it */
  alerts?: 'On' | 'Muted'
  /** fork Needs you 6b: Late after (tasks.ask_after), minutes: how long a wait stays on time before it is late (#883:
   *  still Shepherdr's); 0: right away */
  askAfter?: number
  /** layer 17a: the preset this level reads (tasks.preset: its own, else the level below's, else Prototype), and the
   *  rows its preset (or a level below's) fills, by their own id, with that preset's id: their source line */
  preset?: string
  byPreset?: Record<string, string>
  /** layer 17: the approval gates (PRESET_GATES' keys) this level or one below sets by hand: no preset's Apply here
   *  changes them (withGates), so its preview leaves them out */
  gatesSet?: string[]
  /** fork #551, #603: Approvals, once Who decides (tasks.decides): Auto (assistant, the default) or Ask me (person) */
  decides?: 'person' | 'assistant'
  /** fork #581: the project's vision file (tasks.vision), a path inside the project; VISION.md unless set; false: off for this project */
  vision?: string | false
  /** fork #730: When review isn't fully green (tasks.review_not_green): Shepherdr decides (the default), Ask me or Merge anyway */
  reviewNotGreen?: 'decides' | 'ask' | 'merge'
  /** fork #730: Ask me first for (tasks.ask_first_for): the person's phrases; a change a reviewer says touches one waits for them */
  askFirstFor?: string[]
  /** fork #730: Ban risk (tasks.ban_risk): a reviewer's ban-risk flag waits for the person's Accept (the default), or the Assistant decides its landing */
  banRisk?: 'ask' | 'decides' | 'off'
  /** fork #730: set by hand at this level, its default value too */
  banRiskSet?: boolean
  /** fork #616: Changes to the vision file (tasks.vision_changes): wait for your Accept (the default) or merge as Merge says */
  visionChanges?: 'accept' | 'merge'
  /** fork #616: set by hand at this level, its default value too */
  visionChangesSet?: boolean
  /** fork #730: When main breaks (tasks.main_breaks): hold merges while the base is red (the default), or off */
  mainBreaks?: 'hold' | 'off'
  /** fork #730: set by hand at this level, its default value too */
  mainBreaksSet?: boolean
  /** fork #730 slice 4, Starting: the command run in each new worktree first (tasks.setup), what a task's agent does
   *  first and last (tasks.start_notes, finish_notes), its own worktree in a git repo (tasks.worktrees) and, a repo's
   *  only, the branch new tasks branch from (tasks.base; empty: the folder's) */
  setup?: string
  startNotes?: string
  finishNotes?: string
  worktrees?: boolean
  base?: string
  /** fork #730 slice 4, Telling you: Daily note (tasks.daily_note), on unless set off */
  dailyNote?: boolean
  /** dmalis/shepherdr#794, Working: Build to last (tasks.build_to_last), on unless set off; advice */
  buildToLast?: boolean
  /** dmalis/shepherdr#1118, Working: Recover stopped tasks (tasks.recover_stopped), on unless set off */
  recoverStopped?: boolean
  /** dmalis/shepherdr#1147, Starting: Task agents start without (tasks.starts_without) and Working: Command output in
   *  context (tasks.command_output, characters; 0: Claude Code's own) */
  startsWithout?: string[]
  commandOutput?: number
  /** dmalis/shepherdr#1149, Review: Later review rounds (tasks.review_continue), on unless set off: round 2 and later continue the reviewer */
  reviewContinue?: boolean
  /** dmalis/shepherdr#1154, Merge and landing: Land only up to date (tasks.land_up_to_date), on unless set off */
  landUpToDate?: boolean
  /** dmalis/shepherdr#1148, Working: After a plan limit: carry on by itself (tasks.limit_carry_on), on unless set off */
  limitCarryOn?: boolean
}

/** dmalis/shepherdr#602 (web/shared/applies.ts): where a value that shapes tasks comes from. legacy: a machine's own
 *  value set before machine scope went (shepherdr-task still reads it); unknown: the task's record doesn't say */
export type AppliesFrom = 'everywhere' | 'project' | 'task' | 'default' | 'legacy' | 'unknown' | 'prototype' | 'live_product'
/** when a value reaches a task: when added (its checkout, its base), from its brief, at each review round, when it
 *  says ready, from its brief and again at ready, when a wait opens, at its agent's next start, when it was queued
 *  (its agent's start command), when its worktree is made (a base no one set: the folder's branch then) */
export type AppliesWhen = 'added' | 'brief' | 'round' | 'ready' | 'brief-ready' | 'wait' | 'launch' | 'queued' | 'worktree' | 'moved' | 'unrecorded' | 'merge' | 'daily' | 'stopped' | 'limit'
/** one row of What applies here */
export interface AppliesRow {
  id: 'review' | 'rounds' | 'must_fix' | 'final_check' | 'extra_rounds' | 'not_green' | 'ask_first' | 'ban_risk' | 'reviewer' | 'merge' | 'main_breaks' | 'proof' | 'decides' | 'vision' | 'vision_changes' | 'ask_after' | 'agent' | 'checkout' | 'base' | 'daily_note' | 'build_to_last' | 'recover_stopped' | 'review_continue' | 'land_up_to_date' | 'limit_carry_on'
  label: string
  value: string
  from: AppliesFrom
  when: AppliesWhen
  /** a word more: part of an agent pick from another level, rounds Shepherdr added */
  note?: string
  /** a task's: kept from its brief or from when it was added, though the setting may say otherwise now */
  kept?: boolean
  /** a task's own or kept value: what its project gives new tasks now */
  usual?: string
  /** a task's: a choice that takes effect later ("Next start: Codex") */
  pending?: string
  /** a task's: what holds it now, beside the chosen value ("Waiting for proof") */
  hold?: string
  /** dmalis/shepherdr#601, a task's: the switch didn't take effect, in one line: what was asked, what runs instead, why */
  notApplied?: string
  /** the task agent's pick, for a task's next start: CLI, model, effort and speed only, never a launch command */
  pick?: Partial<AgentPick>
  /** the task agent's: an older setting's start command as its CLI, model and effort, which a task's own model or effort
   *  sets aside (settings.py worker_argv) */
  cmd?: Partial<AgentPick>
  /** Final check: whether reviewer records cover it here (tasks.review_records; without them it never runs) */
  covered?: boolean
  /** dmalis/shepherdr#643: the value is a file path, never translated */
  path?: boolean
}

/** dmalis/shepherdr#602: what shepherdr-task keeps on a task that explains its settings, only what What applies here shows
 *  (service/applies.ts taskFacts): never a launch command or a settings value it doesn't show */
export interface TaskSettingFacts {
  /** its project's key in Config.repos: the folder it works in, on its machine */
  repo: string
  /** its own --set */
  set?: { review?: 'on' | 'off'; review_rounds?: number; must_fix?: string; merge?: string; proof?: 'on' | 'off'; final_check?: 'on' | 'off'; decides?: string; vision?: string | false; vision_changes?: string }
  /** what its brief said of review (shepherdr-task keep_review), with who set each part then */
  brief?: { on: boolean; by?: string | null; rounds?: number; roundsBy?: string | null; finalCheck?: boolean; finalCheckBy?: string | null }
  /** what its brief said of Who decides */
  decidesKept?: { value: string; by?: string | null }
  /** fork #730: its brief's landing switches (shepherdr-task landing.keep): When review isn't fully green and Ask me first for */
  landingKept?: { notGreen: 'decides' | 'ask' | 'merge'; notGreenBy?: string | null; askFirst: string[]; askFirstBy?: string | null; banRisk?: 'ask' | 'decides' | 'off'; banRiskBy?: string | null }
  /** dmalis/shepherdr#643: the vision file it started with (shepherdr-task vision.take): its path, who set that path then
   *  (null: Herdr's default) and the file's state then. None: started before the setting, or with it off */
  visionKept?: { path: string; by: string | null; state: string }
  /** rounds Shepherdr added (review-more) */
  roundsAdded?: number
  /** dmalis/shepherdr#617: who added each round (shepherdr-task's round_grants): Shepherdr's own as "k of N" */
  roundGrants?: { by: 'assistant' | 'person'; n?: number; of?: number }[]
  /** dmalis/shepherdr#617: who set each of its own Review, Review rounds, Final check, Merge and Who decides
   *  (shepherdr-task's overrides; never an agent's words) */
  overrides?: Partial<Record<'review' | 'review_rounds' | 'final_check' | 'merge' | 'decides' | 'proof', { by: 'person' | 'triage' | 'schedule' | 'assistant' | 'agent'; how?: 'direct' | 'confirmed' | 'stricter' | 'own'; asked?: 'shepherdr' | 'agent'; said?: string; rule?: string; title?: string }>>
  /** dmalis/shepherdr#617: changes an agent asked for, waiting for the person's yes on its card */
  overrideAsks?: OverrideAsk[]
  /** the Review rounds its brief's own words set (shepherdr-task brief_rounds): set.review_rounds equal to it is that cap */
  briefRounds?: number
  /** whether reviewer records cover it, as kept on it (none: the setting decides) */
  records?: boolean
  /** an older task's Final check, as its handoff kept it (brief_final_check) */
  finalKept?: { on: boolean; by?: string | null }
  /** its own reviewer fields */
  reviewer?: { agent?: string; model?: string; effort?: string }
  /** the reviewer its brief kept, which every round starts (CLI, model, effort read from its command, never the command) */
  reviewerKept?: { agent: string; model?: string | null; effort?: string | null }
  /** its own agent fields (start or edit), and when they were last edited (ms) */
  ownAgent?: { agent?: string; model?: string; effort?: string; speed?: 'regular' | 'fast' | 'ultrafast'; speedOrPerm?: boolean }
  pickAt?: number
  /** its last agent as it was started: CLI, model, effort, read from its command (never the command itself), and when */
  launched?: { agent: string; model?: string | null; effort?: string | null; fast?: AgentPick['fast'] }
  launchedAt?: number
  /** not started yet: the agent its queue entry starts, chosen when it was queued */
  queued?: { agent: string; model?: string | null; effort?: string | null; fast?: AgentPick['fast'] }
  /** its merge as set when it said ready (or was accepted): on its own */
  autoMerge?: 'auto' | 'checks'
  /** what its merge waits on while it is ready, as its row says (core/tasks.js readyWait) */
  mergeWait?: string
  /** fork #730: On hold (its Assistant held its landing): out of Ready, its card kept for Accept or close */
  onHold?: string
  /** fork #730: its next step, said under onHold on its card */
  onHoldNext?: string
  /** dmalis/shepherdr#730: the hold's why, whole, as its Assistant wrote it: its card's heading is the first line */
  onHoldWhy?: string
  /** dmalis/shepherdr#730: the person added a review round since it went On hold (its card's One more review round) */
  onHoldRound?: boolean
  /** dmalis/shepherdr#730: the commit it went On hold at: Merge anyway on its card accepts only that one */
  onHoldHead?: string
  /** dmalis/shepherdr#756: when it was put On hold (ms): its Needs you action's since */
  onHoldAt?: number
  /** its project's rows where its own space's older settings differ from the folder's first (settings.py repo_own) */
  applies?: AppliesRow[]
  /** its checkout when added; its base, set for it or its project's then */
  mode?: 'worktree' | 'here' | null
  base?: string | null
  baseSet?: boolean
  baseBy?: string | null
  /** its base was moved after it was added (stack.py move: base_was) */
  baseMoved?: boolean
  /** what shepherdr-task holds its merge on now */
  holds?: { proof?: boolean; risk?: boolean; /** fork #616: the hold's own words (an unreadable change says so) */ vision?: string }
  /** said ready and waits for the person's merge or close (no auto_merge): its waits_why says why */
  handedIn?: boolean
  /** GitHub requires an approval its pull request doesn't have yet */
  needsApproval?: boolean
  /** taken back to work from Ready, and why (back.why) */
  backWhy?: string
}

/** a task's open wait as Needs you counts it (web/shared/attention.ts): whose it is, why it is the person's, its deadline */
export interface WaitOwner { owner: 'you' | 'shepherdr'; up?: string; deadline?: number; late?: true }

export interface RepoConfig extends LevelConfig {
  /** dmalis/shepherdr#602: What applies here, the values its tasks get, with their sources and timings */
  applies?: AppliesRow[]
  /** dmalis/shepherdr#640: the rows (`own`'s ids) the older machine layer sets: their value when not set here */
  older?: string[]
  /** its key in the settings file's repos: its folder here, "<machine>:<folder>" on another machine */
  key: string
  folder: string
  /** its machine; none: the one serving the app */
  machine: string | null
  /** its folder's last part */
  name: string
  /** the spaces sitting on it */
  spaces: string[]
  /** how many tasks work in it */
  tasks: number
  /** the rows it sets itself ("agents.Tasks", "merge", …): the rest are Everywhere's */
  own: string[]
}

export interface Config {
  all: LevelConfig
  /** layer 3c (rebuild.effective_settings on): how fresh the sources are: none yet, or the last good read and why */
  settingsRead?: { loading?: true; stale?: { since: number; why: string } }
  /** a space's own values, and which of them it set itself ("agents.Chats", "merge", …): the rest are Everything's */
  spaces: Record<string, LevelConfig & { own: string[] }>
  /** SHEP-335: the repos and folders tasks work in (or a space sits on), per machine, with their task settings (what
   *  shapes a task: Tasks and Reviews run on, Review, Merge, Proof), and which of them each set itself */
  repos?: RepoConfig[]
  /** secrets by name (never their values): for every space, or one space */
  secrets: { name: string; scope: string; at?: number }[]
  /** every feature is a plugin: the optional ones and whether each is on */
  /** about: a plugin's line under its name (fork #581) */
  /** taken (layer 11b, guard-intent): where the switch hasn't reached each machine's guard yet, or failed to */
  plugins: { id: string; name: string; on: boolean; always?: boolean; about?: string; taken?: string }[]
  /** each agent subscription's use for its current windows */
  plans: { name: string; windows: { name: string; used: number; resets?: string }[] }[]
  /** the one command to run on a new machine to link it */
  addMachine?: string
  /** machines with a real screen whose desktop can be opened (Settings › Machines) */
  desktops?: string[]
  /** Settings › Shortcuts: the shortcuts the person changed (a command's id to its keys; empty: none), and whether
   *  single-letter keys work; the same on every device */
  shortcuts?: { keys: Record<string, string[]>; letters: boolean }
  /** Settings › Triage (fork #235): Everywhere's keys, and each of this machine's repos' with the ones it sets itself;
   *  none while the plugin is off */
  triage?: { all: TriageKeys; repos: Record<string, TriageKeys & { own: string[] }> }
  /** SHEP-565: Settings › Agents › Codex permission (Everywhere's only): what a Codex with no mode picked starts in
   *  ("auto": Shepherdr's default) */
  codexPerm?: string
  /** fork #784: Settings › Agents › Trust task folders (agents.codex_trust_tasks): Everywhere's, and the spaces that set
   *  their own */
  codexTrust?: { all: boolean; spaces: Record<string, boolean> }
  /** dmalis/shepherdr#1147: Settings › Agents › Chats start without (agents.chats_start_without): Everywhere's, and the
   *  spaces that set their own */
  chatsStartWithout?: { all: string[]; spaces: Record<string, string[]> }
  /** layer 11f: Settings › Agents › Shepherdr may install and restart itself (agents.may_install): the spaces that
   *  turned it on, and each space's last run it let through ("`<command>`, 5 Dec 14:02"), by the space's id */
  mayInstall?: { spaces: Record<string, boolean>; last: Record<string, string> }
}

/* ---------- 3.2: screens, an agent's browser and desktop ---------- */

export interface ScreenInfo {
  /** its tab in the space's browser: the address it shows */
  b?: { url: string; title?: string }
  /** its desktop: on which machine, its own virtual display or the Mac's one real screen (shared) */
  d?: { of: string; own: boolean; busy?: string }
  /** the agent is using it now (else it is idle: yours to use, with no bar at the bottom) */
  active?: boolean
  /** who drives: the agent, or the person after Take over */
  driver?: 'agent' | 'you'
  /** the agent is stuck on a step only a person can do: what, in a few words; settled: how it ended */
  hands?: { what: string; settled?: 'done' | 'skip' }
}
