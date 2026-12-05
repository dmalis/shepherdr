// The send gate (layer 9, part 9c: docs/specs/layers/9-safe-delivery-and-settlement.md; communication.md G9): the check
// made right before text is typed into an agent's terminal, on the one subscription's word (hub.word, agent-state.ts).
// A send to an agent that is starting or asking is held, never typed: herdr-core's send ends with Enter, and Enter on a
// start screen or a prompt would answer it for the developer. While the stream is lost the word isn't known, and an
// unknown word never clears the way. Working and resting agents are left to the sender's own rules; a gone one to the
// send's refusal. shepherdr_task/send_gate.py is the engine's twin; both play test/send-gate-cases.json.
// Behind the switch safe-delivery (Settings › Plugins, off by default): off, every send decides as before.
import { AgentState } from "../web/shared/protocol-gen.ts";
import type { Hub, HubWord } from "./hub.ts";
import { pluginOn } from "./next.ts";
import { agentState, UNSENT } from "./agent-state.ts";

export const SWITCH = "safe-delivery";
/** why a send waits: the agent's word, or its word not known now */
export const NOT_KNOWN = "not-known";
export type Hold = { state: typeof AgentState.STARTING | typeof AgentState.ASKING | typeof NOT_KNOWN; why: string };

/** Why a message to an agent with this word can't be typed now, or null when it may be. Pure: the switch is gate()'s. */
export function holdOf(w: HubWord): Hold | null {
  if (!w.known) return { state: NOT_KNOWN, why: `its state isn't known now (${w.cause ?? "the link is down"}); it goes once it is` };
  // Task "Held first message after a dialog": its program reports idle at turn 0, its first message unsent (a start
  // screen was up then, and herdr-core never tries it again): it is past its start, at its prompt, and only a message
  // from elsewhere ends that "start", so a send may be typed (its screen is still read right before: Hub.send).
  // Turned down: holding it as starting, which held every message to a new space's Assistant for good.
  if (w.state === AgentState.STARTING && w.cause?.startsWith(UNSENT)) return null;
  if (w.state === AgentState.STARTING) return { state: AgentState.STARTING, why: `it is still starting (${w.cause ?? "launching"}); it goes once it has begun` };
  if (w.state === AgentState.ASKING) return { state: AgentState.ASKING, why: `it waits on its own ${w.asks ?? "prompt"}, which only the developer answers; it goes once that's answered` };
  return null;
}

/** The gate as a send asks it: holdOf the agent's word while the switch is on, else null (today's behaviour). */
export const gate = (hub: Hub, address: string): Hold | null => (pluginOn(SWITCH) ? holdOf(hub.word(address)) : null);

/** Layer 9d: the switch itself, for what the held line does differently while it is on (any age restored, a send
 *  marked going in before it is typed). */
export const safeDelivery = () => pluginOn(SWITCH);

/** Layer 9d, the last look: the gate on herdr-core's own record, read right before the send (fresh: null when it
 *  couldn't be read, which never clears the way), while the switch is on; else null. */
export function lastLook(record: any | null): Hold | null {
  if (!pluginOn(SWITCH)) return null;
  return holdOf({ ...agentState(record ?? {}), known: !!record, ...(record ? {} : { cause: "herdr-core didn't answer" }) } as HubWord);
}
