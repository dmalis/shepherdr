// Layer 12c (docs/specs/layers/12-the-page.md, "12c"), behind the Conversations and marks switch: the developer's own
// chat messages from the page go through Delivery's record. Each is recorded in this machine's conversation store
// before its first try (communication.md G1), as `chat:<cid>` (the id the page made, so a reload, a second tab or Send
// again finds the same message), and its one recipient's mark moves as the service's send goes: held with its cause,
// typed, taken on box-watch's receipt, failed with why. The page draws the marks from the store's read
// (service/conversations.ts); the typing stays the held line's (actions.ts, layers 9c and 9d). Through the task-command
// bridge, `shepherdr-task chat-mark` (shepherdr_task/page_send.py), never the store's file.
//
// Interface:
//   recipientOf(chat)          the store's address of a chat's agent (web/shared/marks.ts, the page's rule too); 12d:
//                              another machine's chat is kept in that machine's store (machineOf), reached through
//                              `there` (main.ts: herdr-core's exec, as the read reaches it); with no way there, none
//   sends.record(chat, cid, body)   recorded before it is typed -> its recipient's mark as the store has it now
//                              ({state, since}; null: not recorded: off, no id, another machine). The same id again
//                              is the same message, so its mark says whether a replay may type it (12d: taken never
//                              is). A refusal or a store that couldn't keep it throws its words (marked notSent), and
//                              nothing is typed: act answers {ok: false, notSent, error}, which the page shows as Not
//                              delivered with Send again
//   sends.move(cid, how, o)    its mark moved, in order per message, in the store it was recorded in (o.at: its agent's
//                              address, for one this run didn't record: taken up after a restart); never stops or slows
//                              the send
//   replayOf(kept, again?)     12d: what a send asked again under its id answers from its record alone: taken or typed
//                              (it went in), the first's answer, never typed again (again: a Retry of one that stayed
//                              in its box, whose Enter only goes); unknown, it may have gone in (thrown); else null: go
//   sends.recording()          whether the store keeps the developer's sends now (the switch)
//   sends.starting(chat, cid, body, go, went?)   12d: a send that starts its agent first (a new Assistant, an ended
//                              one, a stopped task's reply): recorded before it starts, held (starting) meanwhile,
//                              typed once go() said it went in (went(answer), else it stays held: a first message
//                              that waits for its Assistant moves on its own), failed with go()'s words
//                              (12e: go() says how sure its failure is: notSentOf, nothing started: failed, and act
//                              answers Not delivered with Send again; maybeGoneOf, it may have started (a link lost
//                              mid-call): unknown, never started again under its id; else failed, its error as it was)
//                              (12e's final check: held (starting) is in the store before go() runs, else nothing
//                              starts and act answers Not delivered; a record still held (starting) when its id comes
//                              again is a start whose end never reached the store: MAY_HAVE_STARTED, moved to unknown)
//   notSentOf(e)               12e: a failure known to be before anything was typed or started, marked so act answers
//                              it as a refusal
//   maybeGoneOf(e)             12e: a failure that may have started its agent with the message: never a refusal
//   sends.idle()               once the moves asked for so far are in the store
//   causeOf(hold)              the held cause for the send gate's hold
import { AgentState, HeldCause, Mark } from "../web/shared/protocol-gen.ts";
import type { Hold } from "./send-gate.ts";
import { machineOf, recipientOf } from "../web/shared/marks.ts";
import { LAYER_12, pluginOn } from "./next.ts";
import { taskCommand } from "./paths.ts";
import { spawn } from "./spawn.ts";

export type Move = "held" | "typed" | "taken" | "failed" | "unknown";
/** a recipient's mark as the store gave it back */
export type Kept = { state: string; since?: number; cause?: string };
type Out = { code: number; stdout: string };
type Run = (args: string[], stdin?: string) => Promise<Out>;

export { recipientOf, HeldCause };

/** the store's held cause for the send gate's hold (layer 9c): starting, its own prompt, or its word not known now */
export const causeOf = (g: Hold | null): HeldCause =>
  g?.state === AgentState.STARTING ? HeldCause.STARTING : g?.state === AgentState.ASKING ? HeldCause.PROMPT_OPEN : HeldCause.NOT_SAFE;

async function shepherdrTask(args: string[], stdin?: string): Promise<Out> {
  try {
    // never with an agent's terminal id: chat-mark is refused there, so no agent records a message as the developer's
    // (a chat yes is their Accept: shepherdr_task/chat_yes.py)
    const env = { ...process.env };
    delete env.HC_TERMINAL_ID;
    delete env.HC_TERMINAL_SOCKET;
    const p = spawn([taskCommand(), "chat-mark", ...args], { env, stdin: stdin === undefined ? "ignore" : Buffer.from(stdin), stdout: "pipe", stderr: "ignore" });
    const stdout = await new Response(p.stdout).text();
    return { code: await p.exited, stdout };
  } catch (e) {
    return { code: 127, stdout: JSON.stringify({ error: String(e) }) };
  }
}

const NOT_KEPT = "Not sent: Shepherdr couldn't record it. Send it again in a moment.";
/** layer 9d: what send-state and a Send again say of one the service stopped while typing (#921) */
export const MAY_HAVE_GONE = "It may have gone in: Shepherdr stopped while typing it. Look in the chat before you send it again as a new message.";
/** 12e's final check: what a Send again says of a start whose end never reached its record (a link lost, a restart) */
export const MAY_HAVE_STARTED = "It may have gone in: its agent may have started with it. Look in the chat before you send it again as a new message.";

/** 12d: the store is the lasting record of what went (sent.json keeps a send's answer an hour): one its agent took is
 *  never typed again under its id, and one the service stopped while typing may have gone in (#921), so neither is */
export function replayOf(kept: Kept | null, again = false): { ok: true; at: number; already: true } | null {
  if (kept?.state === Mark.TAKEN || (kept?.state === Mark.TYPED && !again)) return { ok: true, at: kept.since ?? Date.now(), already: true };
  if (kept?.state === Mark.UNKNOWN) throw new Error(MAY_HAVE_GONE);
  return null;
}

/** 12e: a send that failed before anything was typed (its record refused it, or its agent didn't start): act answers
 *  {ok: false, notSent, error}, which the page shows as Not delivered, with Send again under the same id */
export function notSentOf(e: unknown): Error {
  const err = e instanceof Error ? e : new Error(String((e as Error)?.message ?? e ?? "It didn't go."));
  return Object.assign(err, { notSent: true });
}

/** 12e: a failure that may have started its agent with the message (a link lost as it started): its record is
 *  unknown, and never a refusal the page offers Send again on */
export function maybeGoneOf(e: unknown): Error {
  const err = e instanceof Error ? e : new Error(String((e as Error)?.message ?? e ?? "It may have gone."));
  return Object.assign(err, { maybe: true });
}

/** the machine of an agent's address (`<machine>/<terminal>`): null, this one */
const machineAt = (addr: string | undefined) => (addr?.includes("/") ? addr.split("/")[0]! : null);

export class Sends {
  /** each message's moves, one after another, so the store sees them in the order the send made them */
  private queue = new Map<string, Promise<boolean>>();
  /** 12d: the machine whose store keeps each message this run recorded (null: this one) */
  private where = new Map<string, string | null>();
  /** 12e's final check: the starts this run has under way, by id (starting, an ended Assistant's restart): their own
   *  Waiting (starting) is no lost start */
  readonly startingNow = new Set<string>();
  /** 12d: shepherdr-task on another machine (main.ts); null: another machine's chat isn't recorded */
  there: ((machine: string, argv: string[], stdin?: string) => Promise<Out>) | null = null;
  /** what a move changed: the page's read is asked to look now */
  moved: () => void = () => {};
  constructor(private run: Run = shepherdrTask, private on: () => boolean = () => pluginOn(LAYER_12)) {}

  recording(): boolean {
    return this.on();
  }

  /** one call of `chat-mark` in the store of `machine` */
  private call(machine: string | null, args: string[], stdin?: string): Promise<Out> {
    return machine ? this.there!(machine, ["chat-mark", ...args], stdin) : this.run(args, stdin);
  }

  async record(chat: unknown, cid: string | undefined, body: string): Promise<Kept | null> {
    const to = recipientOf(chat), machine = machineOf(chat);
    if (!cid || !to || !this.on() || (machine && !this.there)) return null;
    this.where.set(cid, machine);
    // (bounded: past it, a move finds its store by its agent's address, as after a restart)
    if (this.where.size > 5000) this.where.delete(this.where.keys().next().value!);
    const r = await this.call(machine, ["record", cid, "--to", to], body).catch(() => ({ code: 1, stdout: "" }));
    let out: { ok?: boolean; error?: string; marks?: Record<string, Kept> } = {};
    try { out = JSON.parse(r.stdout || "{}"); } catch {}
    // nothing was typed: the page says Not delivered, with Send again (notSent), never Not yet confirmed
    if (r.code !== 0 || !out.ok) throw notSentOf(new Error(out.error || NOT_KEPT));
    this.moved();
    const kept = out.marks?.[to] ?? { state: "pending" };
    // (12e's final check: still Waiting (starting) with no start of this run's under way: a start whose end never
    // reached the store (its link lost, a restart) may have run, so it is never started nor typed again, by any route)
    if (kept.state === Mark.HELD && kept.cause === HeldCause.STARTING && !this.startingNow.has(cid)) {
      void this.move(cid, "unknown", { why: MAY_HAVE_STARTED });
      throw new Error(MAY_HAVE_STARTED);
    }
    return kept;
  }

  move(cid: string | undefined, how: Move, o: { cause?: HeldCause; why?: string; started?: boolean; at?: string } = {}): Promise<boolean> {
    if (!cid || !this.on()) return Promise.resolve(false);
    const machine = this.where.has(cid) ? this.where.get(cid)! : machineAt(o.at);
    if (machine && !this.there) return Promise.resolve(false);
    const args = [how, cid, ...(o.cause ? ["--cause", o.cause] : []), ...(o.why ? ["--why", o.why.slice(0, 500)] : []), ...(o.started ? ["--started"] : [])];
    const next = (this.queue.get(cid) ?? Promise.resolve(true)).then(async () => {
      const r = await this.call(machine, args).catch(() => null);
      if (r?.code === 0) this.moved();
      return r?.code === 0;
    });
    this.queue.set(cid, next);
    void next.finally(() => { if (this.queue.get(cid) === next) this.queue.delete(cid); });
    return next;
  }

  async starting<T>(chat: unknown, cid: string | undefined, body: string, go: () => Promise<T>, went: (answer: T) => boolean = () => true): Promise<T | { ok: true; at: number; already: true }> {
    const kept = await this.record(chat, cid, body);
    const replay = replayOf(kept);
    if (replay) return replay;
    if (!kept) return go();
    // (12e's final check: Waiting (starting) is in the store before anything starts, or nothing does, so a later ask
    // finds every start that may have run: record())
    if (!(await this.move(cid, "held", { cause: HeldCause.STARTING }))) throw notSentOf(new Error(NOT_KEPT));
    let answer: T;
    this.startingNow.add(cid!);
    try { answer = await go(); }
    catch (e) {
      const why = (e as Error)?.message || "Its agent didn't start.";
      // (12e: one that may have started is unknown: a Send again under its id is refused, never a second start)
      void this.move(cid, (e as { maybe?: boolean })?.maybe ? "unknown" : "failed", { why });
      throw e;
    } finally { this.startingNow.delete(cid!); }
    if (went(answer)) void this.move(cid, "typed");
    return answer;
  }

  /** once every move asked for so far has reached the store (tests, and the page's read after a send) */
  async idle(): Promise<void> {
    while (this.queue.size) await Promise.all(this.queue.values());
  }

  /** how many messages' mark moves are still on their way to the store (an exit for an update waits: restart-when-free.ts) */
  moving(): number { return this.queue.size; }
}

/** the service's one */
export const sends = new Sends();
