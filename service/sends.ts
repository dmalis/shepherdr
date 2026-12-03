// Layer 12c (docs/specs/layers/12-the-page.md, "12c"), behind the Conversations and marks switch: the developer's own
// chat messages from the page go through Delivery's record. Each is recorded in this machine's conversation store
// before its first try (communication.md G1), as `chat:<cid>` (the id the page made, so a reload, a second tab or Send
// again finds the same message), and its one recipient's mark moves as the service's send goes: held with its cause,
// typed, taken on box-watch's receipt, failed with why. The page draws the marks from the store's read
// (service/conversations.ts); the typing stays the held line's (actions.ts, layers 9c and 9d). Through the task-command
// bridge, `shepherdr-task chat-mark` (shepherdr_task/page_send.py), never the store's file.
//
// Interface:
//   recipientOf(chat)          the store's address of a chat's agent (web/shared/marks.ts, the page's rule too); null for
//                              another machine's chat (its store is that machine's: not yet)
//   sends.record(chat, cid, body)   recorded before it is typed -> its recipient's mark as the store has it now
//                              ({state, since}; null: not recorded: off, no id, another machine). The same id again
//                              is the same message, so its mark says whether a replay may type it (12d: taken never
//                              is). A refusal or a store that couldn't keep it throws its words (marked notSent), and
//                              nothing is typed: act answers {ok: false, notSent, error}, which the page shows as Not
//                              delivered with Send again
//   sends.move(cid, how, o)    its mark moved, in order per message; never stops or slows the send
//   replayOf(kept)             12d: what a send asked again under its id answers from its record alone: taken, the
//                              first's answer (never typed again); unknown, it may have gone in (thrown); else null: go
//   sends.starting(chat, cid, body, go, went?)   12d: a send that starts its agent first (a new Assistant, an ended
//                              one, a stopped task's reply): recorded before it starts, held (starting) meanwhile,
//                              typed once go() said it went in (went(answer), else it stays held: a first message
//                              that waits for its Assistant moves on its own), failed with go()'s words
//   sends.idle()               once the moves asked for so far are in the store
//   causeOf(hold)              the held cause for the send gate's hold
import { AgentState, HeldCause } from "../web/shared/protocol-gen.ts";
import type { Hold } from "./send-gate.ts";
import { recipientOf } from "../web/shared/marks.ts";
import { LAYER_12, pluginOn } from "./next.ts";
import { taskCommand } from "./paths.ts";
import { spawn } from "./spawn.ts";

export type Move = "held" | "typed" | "taken" | "failed" | "unknown";
/** a recipient's mark as the store gave it back */
export type Kept = { state: string; since?: number };
type Out = { code: number; stdout: string };
type Run = (args: string[], stdin?: string) => Promise<Out>;

export { recipientOf, HeldCause };

/** the store's held cause for the send gate's hold (layer 9c): starting, its own prompt, or its word not known now */
export const causeOf = (g: Hold | null): HeldCause =>
  g?.state === AgentState.STARTING ? HeldCause.STARTING : g?.state === AgentState.ASKING ? HeldCause.PROMPT_OPEN : HeldCause.NOT_SAFE;

async function shepherdrTask(args: string[], stdin?: string): Promise<Out> {
  try {
    const p = spawn([taskCommand(), "chat-mark", ...args], { stdin: stdin === undefined ? "ignore" : Buffer.from(stdin), stdout: "pipe", stderr: "ignore" });
    const stdout = await new Response(p.stdout).text();
    return { code: await p.exited, stdout };
  } catch (e) {
    return { code: 127, stdout: JSON.stringify({ error: String(e) }) };
  }
}

const NOT_KEPT = "Not sent: Shepherdr couldn't record it. Send it again in a moment.";
/** layer 9d: what send-state and a Send again say of one the service stopped while typing (#921) */
export const MAY_HAVE_GONE = "It may have gone in: Shepherdr stopped while typing it. Look in the chat before you send it again as a new message.";

/** 12d: the store is the lasting record of what went (sent.json keeps a send's answer an hour): one its agent took is
 *  never typed again under its id, and one the service stopped while typing may have gone in (#921), so neither is */
export function replayOf(kept: Kept | null): { ok: true; at: number; already: true } | null {
  if (kept?.state === "taken") return { ok: true, at: kept.since ?? Date.now(), already: true };
  if (kept?.state === "unknown") throw new Error(MAY_HAVE_GONE);
  return null;
}

export class Sends {
  /** each message's moves, one after another, so the store sees them in the order the send made them */
  private queue = new Map<string, Promise<void>>();
  /** what a move changed: the page's read is asked to look now */
  moved: () => void = () => {};
  constructor(private run: Run = shepherdrTask, private on: () => boolean = () => pluginOn(LAYER_12)) {}

  async record(chat: unknown, cid: string | undefined, body: string): Promise<Kept | null> {
    const to = recipientOf(chat);
    if (!cid || !to || !this.on()) return null;
    const r = await this.run(["record", cid, "--to", to], body);
    let out: { ok?: boolean; error?: string; marks?: Record<string, Kept> } = {};
    try { out = JSON.parse(r.stdout || "{}"); } catch {}
    // nothing was typed: the page says Not delivered, with Send again (notSent), never Not yet confirmed
    if (r.code !== 0 || !out.ok) throw Object.assign(new Error(out.error || NOT_KEPT), { notSent: true });
    this.moved();
    return out.marks?.[to] ?? { state: "pending" };
  }

  move(cid: string | undefined, how: Move, o: { cause?: HeldCause; why?: string; started?: boolean } = {}): Promise<void> {
    if (!cid || !this.on()) return Promise.resolve();
    const args = [how, cid, ...(o.cause ? ["--cause", o.cause] : []), ...(o.why ? ["--why", o.why.slice(0, 500)] : []), ...(o.started ? ["--started"] : [])];
    const next = (this.queue.get(cid) ?? Promise.resolve()).then(async () => {
      const r = await this.run(args).catch(() => null);
      if (r?.code === 0) this.moved();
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
    void this.move(cid, "held", { cause: HeldCause.STARTING });
    let answer: T;
    try { answer = await go(); }
    catch (e) { void this.move(cid, "failed", { why: (e as Error)?.message || "Its agent didn't start." }); throw e; }
    if (went(answer)) void this.move(cid, "typed");
    return answer;
  }

  /** once every move asked for so far has reached the store (tests, and the page's read after a send) */
  async idle(): Promise<void> {
    while (this.queue.size) await Promise.all(this.queue.values());
  }
}

/** the service's one */
export const sends = new Sends();
