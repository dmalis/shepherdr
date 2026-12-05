// Agent state's word for one agent (docs/specs/layers/6-agent-state.md): starting, working, asking, resting or gone,
// with since when, its cause, what it asks and its last sign of progress, from herdr-core's own record. The same table
// as shepherdr_task/agent_word.py; both read test/agent-state-cases.json. A screen, where given, is read the same way
// (shepherdr_task/harness.py's shown(), the twin below): only for a prompt its program doesn't report (layer 6c: the
// Hub's word reads its terminal's open screen card).
import { AgentState, Kind, PromptKind } from "../web/shared/protocol-gen.ts";
import { atRest, inFront, progName, SHELL } from "../core/send.js";
import { agentMenuOf } from "../core/screens.js";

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
/** herdr-core couldn't hand its first message in (a start screen was up then) and never tries it again: the cause of a
 *  start that only ends with a message from elsewhere (send-gate.ts lets one through; agent_word.py the same words) */
export const UNSENT = "its first message wasn't sent";
// shepherdr_task/harness.py's HARNESSES, what this side needs of it: which agents have start screens their program
// doesn't report (pi and opencode are held: no screen of theirs is read for one); Claude Code when it names none
const START_SCREENS: Record<string, boolean> = { claude: true, codex: true, pi: false, opencode: false };
// shepherdr_task/agents.py's startup_reason, the same words: a start screen, before a program's first report
const CLAUDE_TRUST = /Quick safety check|Do you trust the files in this folder|Yes, I trust this folder|Is this a directory you created or one you trust/i;
const CODEX_TRUST = /Do you trust the contents of this directory|allow Codex to work in this folder|Trust this folder\? Codex can/i;
const SIGN_IN = new Set(["Codex needs you to sign in", "Claude Code needs you to sign in"]);
export function startupReason(cli: string, screen: string): string | null {
  const words = screen.split(/\s+/).filter(Boolean).join(" ");
  if ((cli === "codex" ? CODEX_TRUST : CLAUDE_TRUST).test(words)) return "Asks to trust this folder";
  if (cli === "codex" && /^\s*Hooks need review\s*$/m.test(screen) && words.includes("Review hooks")) return "Hooks need review";
  if (cli === "codex" && words.includes("Choose how you want to use Codex") && words.includes("Sign in with ChatGPT")) return "Codex needs you to sign in";
  if (cli === "claude" && /select (?:a )?login method/i.test(words) && (words.includes("Claude account") || words.includes("Anthropic Console"))) return "Claude Code needs you to sign in";
  return null;
}
/** A screen to read: its text (hc read's), or a screen card (core/screens.js: a dialog card's `all` is the dialog alone). */
export type Screen = string | { all?: string; dialog?: boolean; choices?: unknown[] } | null | undefined;
const textOf = (s: Screen) => (typeof s === "string" ? s : s?.all ?? "");
// harness.shown(): what its screen shows it waits on that its program doesn't say, [asks, cause], else null. reported:
// herdr-core has a status from it, so a start screen (shown before any) can't be what holds it.
function shown(k: any, screen: Screen, reported: boolean): [Asks, string] | null {
  const menu = agentMenuOf(screen as any);
  if (menu) return [PromptKind.MENU, menu.what + (menu.reset ? `, resets ${menu.reset}` : "")];
  const cli = k?.labels?.["shepherdr.agent"] || "claude";
  const why = reported || !(START_SCREENS[cli] ?? START_SCREENS.claude) ? null : startupReason(cli in START_SCREENS ? cli : "claude", textOf(screen));
  return why ? [SIGN_IN.has(why) ? PromptKind.SIGN_IN : PromptKind.TRUST, why] : null;
}
const QUIET = "it reports no status";

const word = (state: AgentState, since: number | null = null, cause: string | null = null, asks: Asks | null = null, progress: number | null = null): Word =>
  ({ state, since, cause, asks, progress });

/** its turn isn't over (working, or asking): a message typed now would land mid-turn */
export const midTurn = (k: any) => MID_TURN.has(agentState(k).state);

/** The word for the agent in terminal k (herdr-core's record: terminal.get's, a snapshot's or an event's; null: none).
 *  screen: its screen, only for a prompt its program doesn't report (a start screen before its first report, its own
 *  menu): it can make the word asking, or say what an ask waits on, never take asking away. */
export function agentState(k: any, screen: Screen = null): Word {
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
  const seen = screen ? shown(k, screen, !!said) : null;
  if (seen) return word(AgentState.ASKING, since, seen[1], seen[0]);
  // no report yet: starting at turn 0; a record that doesn't give its turn can't say
  if (!said) return k.turn === 0 ? word(AgentState.STARTING, since, LAUNCHING) : word(AgentState.RESTING, since, QUIET);
  const state = FROM_STATUS[said] ?? AgentState.RESTING;
  if (state === AgentState.ASKING) return word(state, since, null, asksOf(st));
  const first = k.first_message;
  if (said !== "error" && state === AgentState.RESTING && !k.turn && first && typeof first === "object" && !first.started) {
    return word(AgentState.STARTING, since, first.sent ? LAUNCHING : `${UNSENT}: ${first.reason || "no reason given"}`);
  }
  if (state === AgentState.WORKING) return word(state, since, null, null, since);
  if (said === "error") return word(state, since, `it reported an error: ${(typeof st === "object" && st?.msg) || "no message"}`);
  return word(state, since);
}
