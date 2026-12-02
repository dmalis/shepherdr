// A schedule's own menu runs `shepherdr-task [--on <machine>] auto <op> <id> --folder <its folder> --json` (main.ts's
// automation action). dmalis/shepherdr#563: Resume's answer carries the CLI's own words back, for the Scheduled
// notice and for voice: resumed; its space back while a pause by hand or the provider's still holds; or, as the
// action's error, why it stays stopped (its space archived, removed, or not checkable now).
import { taskCommand } from "./paths.ts";
import { spawn } from "./spawn.ts";

type At = { id: string | number; folder: string; machine?: string | null };

// dmalis/shepherdr#563: Archive and Remove each tell shepherdr-task their own close (`<core id>/<run>:<n>`), stopped before
// the space's new state is saved and saved after (space_close.py). Unarchive passes the closes still under way (`--busy`),
// so one that stopped part way (its save didn't reach the machine) no longer holds a Resume back. `run` is this process:
// the node record carries it (host.ts), so a close of a process its machine's service has since replaced is over too.
export const closeRun = crypto.randomUUID().replace(/-/g, "").slice(0, 12);
const busy = new Set<string>();
let closes = 0;
export function openClose(core?: string | null): string { const id = `${core ? `${core}/` : ""}${closeRun}:${++closes}`; busy.add(id); return id; }
export function closeDone(id: string) { busy.delete(id); }
// what Unarchive hands shepherdr-task: the closes under way, and the newest it had opened then (one opened after is kept)
export const busyCloses = () => [`--busy=${[...busy].join(",")}`, `--issued=${closeRun}:${closes}`];

/** The CLI's JSON answer, or its refusal as an Error in its own words. */
export async function scheduleTool(at: At, args: string[]): Promise<any> {
  const bin = taskCommand();
  const p = spawn([bin, ...(at.machine ? ["--on", at.machine] : []), "auto", ...args, "--folder", at.folder, "--json"], { stdout: "pipe", stderr: "pipe", stdin: "ignore" });
  const [out, err] = await Promise.all([new Response(p.stdout).text(), new Response(p.stderr).text()]);
  let j: any = null;
  try { j = JSON.parse(out); } catch {}
  if ((await p.exited) !== 0 || j?.error) throw new Error(forPeople(j?.error ?? (err.trim().split("\n").pop()?.replace(/^shepherdr-task: /, "") || "The schedule didn't change.")));
  return j;
}

/** The automation action's answer to Run now, Pause or Resume: {ok: true}, with Resume's own words; or {ok: false,
 *  error}, why not in the CLI's words. */
export async function scheduleOp(at: At, op: "run" | "pause" | "resume"): Promise<{ ok: boolean; error?: string; said?: string; still?: boolean }> {
  try {
    const j = await scheduleTool(at, [op === "run" ? "run-now" : op, String(at.id)]);
    return { ok: true, ...(op === "resume" ? resumeWords(j) : {}) };
  } catch (err) {
    return { ok: false, error: (err as Error).message };
  }
}

/** The CLI's words without the command it names in brackets ("(shepherdr-task auto edit … --folder …)"): the app and
 *  voice can't run it, and its Edit (the space field) or Resume does the same. */
export function forPeople(text: string): string {
  return text.replace(/\s*\((?:[^()\s]*\/)?shepherdr-task [^()]*\)/g, "");
}

/** What `auto resume --json` answered: its words, and whether it is still paused (an older shepherdr-task: nothing). */
export function resumeWords(j: unknown): { said?: string; still?: boolean } {
  const v = j && typeof j === "object" ? (j as Record<string, unknown>) : {};
  const said = typeof v.said === "string" ? v.said.replace(/\s+/g, " ").trim().slice(0, 400) : "";
  return said ? { said, ...(v.still_paused ? { still: true } : {}) } : {};
}
