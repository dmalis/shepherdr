// The Project vision plugin (dmalis/shepherdr#581): what Settings › Project vision shows of one repo's file, its path,
// where that comes from and its state, as herdr-task reads it on the repo's own machine (`herdr-task vision --json`,
// mods/tasks/bin/herdr_task/vision.py). Read only, on demand when the page shows that repo: its text never comes here.
import { spawn } from "./spawn.ts";
import type { VisionLook } from "../web/shared/vision.ts";

const STATES = new Set(["used", "missing", "unreadable", "too_big", "outside", "off"]);

/** herdr-task's answer, checked: only the fields the page shows */
export function lookOf(j: any): VisionLook | null {
  if (!j || typeof j !== "object" || !STATES.has(j.state) || typeof j.path !== "string") return null;
  return {
    state: j.state, path: j.path.slice(0, 300),
    ...(typeof j.from === "string" ? { from: j.from.slice(0, 80) } : {}),
    ...(typeof j.bytes === "number" ? { bytes: j.bytes } : {}),
    ...(typeof j.cap === "number" ? { cap: j.cap } : {}),
    ...(typeof j.why === "string" ? { why: j.why.slice(0, 200) } : {}),
    ...(Array.isArray(j.questions) ? { questions: j.questions.filter((q: unknown) => typeof q === "string").slice(0, 20).map((q: string) => q.slice(0, 300)) } : {}),
  };
}

/** one repo's file now: its folder, on its machine (null: here) */
export async function visionLook(folder: string, machine: string | null, run = spawn): Promise<VisionLook> {
  const p = run(["herdr-task", ...(machine ? ["--on", machine] : []), "vision", "--folder", folder, "--json"], { stdout: "pipe", stderr: "pipe", stdin: "ignore" });
  const [out, err] = await Promise.all([new Response(p.stdout as ReadableStream).text(), new Response(p.stderr as ReadableStream).text()]);
  await p.exited;
  let j: unknown = null;
  try { j = JSON.parse(out.trim().split("\n").pop() || ""); } catch {}
  const look = lookOf(j);
  if (!look) throw new Error(err.trim().split("\n").pop()?.replace(/^herdr-task: /, "") || "Its vision file couldn't be checked.");
  return look;
}
