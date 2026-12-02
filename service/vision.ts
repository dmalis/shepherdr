// The Project vision plugin (dmalis/shepherdr#581): what Settings shows of one repo's vision file (its path, where
// that comes from and its state) and, on Read, its text; and the copy a task kept from its start. shepherdr-task reads them
// on the repo's own machine (`shepherdr-task vision --json`, mods/tasks/bin/shepherdr_task/vision.py). Read only, on demand.
import { taskCommand } from "./paths.ts";
import { spawn } from "./spawn.ts";
import { answer, type Exec, missing, older, THERE } from "./feedback-machines.ts";
import type { VisionLook } from "../web/shared/vision.ts";
import { choiceOf } from "../core/agents.js";

const STATES = new Set(["used", "missing", "unreadable", "too_big", "outside", "off"]);
/** the most text a Read carries (shepherdr-task never uses more than 16 KB) */
const TEXT_MAX = 20_000;
/** how a space's Assistant gets a used vision (dmalis/shepherdr#620) */
const WAYS = new Set<unknown>(["instructions", "note", "command"]);
/** ... and by agent, when its pick isn't known for sure where the look ran */
const ASSISTANT = new Set<unknown>([...WAYS, "instructions_or_note", "instructions_or_command"]);

/** the project's spaces grouped by how their Assistants get it, when they differ: at least two ways, names kept short */
function bySpace(x: unknown): VisionLook["assistantBySpace"] | null {
  if (!Array.isArray(x)) return null;
  const out = x.filter((g) => g && WAYS.has(g.way) && Array.isArray(g.spaces)).slice(0, 3)
    .map((g) => ({ way: g.way, spaces: g.spaces.filter((n: unknown) => typeof n === "string" && n).slice(0, 8).map((n: string) => n.slice(0, 60)) }))
    .filter((g) => g.spaces.length);
  return out.length > 1 ? out : null;
}

/** the agent picked in each space's chat before its first message ({space: "claude" | "codex"}), from the service's
 *  own document's CHOICE_KEY (core/agents.js choiceOf), which service/main.ts assistantPick starts before Settings' */
export function chatPicks(all: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  for (const space of all && typeof all === "object" ? Object.keys(all) : []) {
    const c = choiceOf(all, space);
    if (c) out[space] = c.agent;
  }
  return out;
}

/** shepherdr-task's answer, checked: only the fields the page shows */
export function lookOf(j: any): VisionLook | null {
  if (!j || typeof j !== "object" || !STATES.has(j.state) || typeof j.path !== "string") return null;
  return {
    state: j.state, path: j.path.slice(0, 300),
    ...(typeof j.from === "string" ? { from: j.from.slice(0, 80) } : {}),
    ...(typeof j.bytes === "number" ? { bytes: j.bytes } : {}),
    ...(typeof j.cap === "number" ? { cap: j.cap } : {}),
    ...(typeof j.changed === "number" ? { changed: j.changed * 1000 } : {}),
    ...(typeof j.at === "number" ? { at: j.at } : {}),  // shepherdr-task keeps it in ms
    ...(j.here === true ? { here: true } : {}),
    ...(typeof j.why === "string" ? { why: j.why.slice(0, 200) } : {}),
    ...(typeof j.text === "string" && j.state === "used" ? { text: j.text.slice(0, TEXT_MAX) } : {}),
    ...(ASSISTANT.has(j.assistant) ? { assistant: j.assistant } : {}),
    ...(bySpace(j.assistant_by_space) ? { assistantBySpace: bySpace(j.assistant_by_space)! } : {}),
    ...(Array.isArray(j.questions) ? { questions: j.questions.filter((q: unknown) => typeof q === "string").slice(0, 20).map((q: string) => q.slice(0, 300)) } : {}),
  };
}

/** one repo's file now (its folder on its machine, null: here), with its text when asked; or, with task, the copy
 *  that task kept from its start. Here: shepherdr-task itself. Another machine: herdr-core's own exec of shepherdr-task there by
 *  its path, its start-up data move off (feedback-machines.ts THERE): a Settings look never runs `shepherdr-task --on`,
 *  which copies its bundle over, and never installs; a machine without it, or with one too old, says so. */
export async function visionLook(folder: string, machine: string | null, opts: { text?: boolean; task?: string; picks?: Record<string, string> } = {},
  there: Exec | null = null, run = spawn): Promise<VisionLook> {
  const args = ["vision", ...(opts.task ? [opts.task] : []), "--folder", folder, "--json", ...(opts.text && !opts.task ? ["--text"] : [])];
  let r: { code: number; stdout: string; stderr: string };
  if (machine) {
    if (!there) throw new Error(`${machine} can't be checked from here.`);
    r = await there(machine, ["sh", "-c", THERE, "shepherdr-task", ...args], 20);
    if (missing(r)) throw new Error(`Shepherdr isn't on ${machine}.`);
    if (older(r)) throw new Error(`${machine}'s Shepherdr is older: update it there to see its vision file.`);
  } else {
    // a look moves no data here either: shepherdr-task's own runs do that (layout.py ensure); the agent picked in each
    // space's chat goes with it (dmalis/shepherdr#620: the Assistant it starts decides how it gets the vision)
    const p = run([taskCommand(), ...args], { stdout: "pipe", stderr: "pipe", stdin: "ignore",
      env: { ...process.env, SHEPHERDR_NO_MIGRATE: "1", ...(opts.picks ? { SHEPHERDR_CHAT_PICKS: JSON.stringify(opts.picks) } : {}) } });
    const [stdout, stderr] = await Promise.all([new Response(p.stdout as ReadableStream).text(), new Response(p.stderr as ReadableStream).text()]);
    r = { code: await p.exited, stdout, stderr };
  }
  const look = lookOf(answer(r.stdout));
  if (!look) throw new Error(r.stderr.trim().split("\n").pop()?.replace(/^shepherdr-task: /, "") || "Its vision file couldn't be checked.");
  return look;
}
