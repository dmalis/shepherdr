// Agent state's word for one agent (docs/specs/layers/6-agent-state.md): starting, working, asking, resting or gone,
// with since when, its cause, what it asks and its last sign of progress, from herdr-core's own record. The same table
// as shepherdr_task/agent_word.py; both read test/agent-state-cases.json. The service reads a screen through its cards
// (core/screens.js) until the harness adapters (6b), so this one takes no screen.
import { AgentState, Kind, PromptKind } from "../web/shared/protocol-gen.ts";
import { atRest, inFront, progName, SHELL } from "../core/send.js";

export type Asks = typeof Kind.QUESTION | PromptKind;
export type Word = { state: AgentState; since: number | null; cause: string | null; asks: Asks | null; progress: number | null };

/** its turn isn't over: what "working or blocked" meant */
export const MID_TURN: ReadonlySet<AgentState> = new Set([AgentState.WORKING, AgentState.ASKING]);

// herdr-core's status word -> the word; an unknown word reads as resting, as idle did
const FROM_STATUS: Record<string, AgentState> = { working: AgentState.WORKING, blocked: AgentState.ASKING, idle: AgentState.RESTING, done: AgentState.RESTING, error: AgentState.RESTING };
// what a blocked program waits on (herdr-core's kind) -> what it asks
const ASKS: Record<string, Asks> = { permission: PromptKind.PERMISSION, question: Kind.QUESTION, auth: PromptKind.SIGN_IN };
// what a harness's program reports, recorded live (shepherdr_task/harness.py's reports, the same): its status's app,
// kind and msg -> what it asks. Claude Code 2.1.335 on herdr-core 0.1.23: its trust screen, its own dialogs.
const REPORTED: Record<string, Asks> = { "claude-code|permission|trust this folder": PromptKind.TRUST, "claude-code||dialog open": PromptKind.MENU };
const asksOf = (st: any): Asks | null =>
  typeof st === "object" && st ? REPORTED[`${st.app ?? ""}|${st.kind ?? ""}|${st.msg ?? ""}`] ?? ASKS[st.kind] ?? null : null;
const LAUNCHING = "launching";
const QUIET = "it reports no status";

const word = (state: AgentState, since: number | null = null, cause: string | null = null, asks: Asks | null = null, progress: number | null = null): Word =>
  ({ state, since, cause, asks, progress });

/** its turn isn't over (working, or asking): a message typed now would land mid-turn */
export const midTurn = (k: any) => MID_TURN.has(agentState(k).state);

/** The word for the agent in terminal k (herdr-core's record: terminal.get's, a snapshot's or an event's; null: none). */
export function agentState(k: any): Word {
  if (!k || typeof k !== "object") return word(AgentState.GONE, null, "no terminal");
  // a record that doesn't say is a live one (hc ls's rows)
  if ((k.state ?? "live") !== "live") return word(AgentState.GONE, k.finished_ms ?? null, k.reason || "finished");
  // hc ls's record has no foreground (inFront() says null): its program's own name tells a shell
  if ((inFront({ ...k, state: "live" }) ?? (SHELL.test(progName(k.agent)) ? "shell" : "agent")) === "shell") {
    return word(AgentState.GONE, k.status_ms ?? null, "its agent exited: a plain shell");
  }
  const st = typeof k.status === "object" && k.status ? atRest(k.status) : k.status;
  const said: string | null = (typeof st === "object" && st ? st.state : st) ?? null;
  const since: number | null = k.status_ms ?? null;
  // no report yet: starting at turn 0; a record that doesn't give its turn can't say
  if (!said) return k.turn === 0 ? word(AgentState.STARTING, since, LAUNCHING) : word(AgentState.RESTING, since, QUIET);
  const state = FROM_STATUS[said] ?? AgentState.RESTING;
  if (state === AgentState.ASKING) return word(state, since, null, asksOf(st));
  const first = k.first_message;
  if (said !== "error" && state === AgentState.RESTING && !k.turn && first && typeof first === "object" && !first.started) {
    return word(AgentState.STARTING, since, first.sent ? LAUNCHING : `its first message wasn't sent: ${first.reason || "no reason given"}`);
  }
  if (state === AgentState.WORKING) return word(state, since, null, null, since);
  if (said === "error") return word(state, since, `it reported an error: ${(typeof st === "object" && st?.msg) || "no message"}`);
  return word(state, since);
}
