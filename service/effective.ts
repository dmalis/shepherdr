// Effective settings' read side, the service's adapter (layer 3c, docs/specs/layers/3c-effective-settings.md, section
// 5). With Everywhere's rebuild.effective_settings on, the settings page's sources and Reset come from one Python read
// (shepherdr-task config --table: effective_settings.answer), asked once per settings file revision; this file merges
// nothing. Off (the default): nothing here runs and next.ts's levelOf is the page's, as before. 3c's second pull request
// deletes levelOf's merge and the switch.
import { statSync } from "node:fs";
import { ownCommand } from "./paths.ts";
import { settingsFile } from "./paths.ts";
import { spawn } from "./spawn.ts";

/** One key's value and source as the page may see it (effective_settings.page_table). */
export type Eff = { value: unknown; source: string; kept_from: string | null; shown?: "set"; fields?: Record<string, string> };
export type Table = Record<string, Eff>;
/** The reader's answer: file is "ok" or "fresh" with the tables, else "lost" or "unreadable" alone. */
export type Answer = { file: string; all?: Table; spaces?: Record<string, Table>; repos?: Record<string, Table> };
export type Request = { repos: { key: string; spaces: string[] }[]; spaces: string[] };
/** What the page gets: the tables, and how fresh they are. loading: none yet; stale: the last good one, and why. */
export type Read = { answer?: Answer; loading?: true; stale?: { since: number; why: string } };

export const SWITCH = "effective_settings";
/** Everywhere's rebuild.effective_settings, read from the file as next.ts reads it (off unless exactly true). */
export const switchOn = (f: any): boolean => f?.everywhere?.rebuild?.[SWITCH] === true;

export const TIMEOUT_MS = 2000;
export const RETRY_MS = 30_000;

export type Run = (req: Request) => Promise<Answer>;

/** The real reader: shepherdr-task config --table, the request on stdin. */
export const runTable: Run = async (req) => {
  const p = spawn([ownCommand("shepherdr-task"), "config", "--table"], { stdin: "pipe", stdout: "pipe", stderr: "pipe" });
  p.stdin.write(JSON.stringify(req));
  p.stdin.end();
  const [out, err] = await Promise.all([new Response(p.stdout).text(), new Response(p.stderr).text()]);
  await p.exited;
  try { return JSON.parse(out.trim().split("\n").pop() || ""); }
  catch { throw new Error(err.trim().split("\n").pop()?.replace(/^shepherdr-task: /, "") || "shepherdr-task config gave no answer"); }
};

const revision = (path: string) => { try { const st = statSync(path); return `${st.mtimeMs}:${st.size}`; } catch { return "none"; } };

/** A reader kept for the service's life: now() gives what the page shows for this request and the file as it is,
 *  starting a read when either changed; rebuild() runs when a read brings something new. */
export function reader(run: Run = runTable, path: () => string = settingsFile, clock: () => number = Date.now) {
  let good: { answer: Answer; at: number } | undefined;
  let stale: Read["stale"];
  let asked = "";       // the key the last read was started for
  let reading = false;
  let failedAt = 0;
  const now = (req: Request, rebuild: () => void): Read => {
    const key = `${revision(path())}|${JSON.stringify(req)}`;
    const due = key !== asked || (stale && clock() - failedAt > RETRY_MS);
    if (due && !reading) {
      asked = key;
      reading = true;
      const fail = (why: string) => {
        failedAt = clock();
        stale = { since: good?.at ?? 0, why };
      };
      const timer = new Promise<never>((_, no) => setTimeout(() => no(new Error("settings took too long to read")), TIMEOUT_MS));
      void Promise.race([run(req), timer]).then((a) => {
        if (key !== asked) return;   // a late answer for an older revision: dropped
        if (a?.file === "ok" || a?.file === "fresh") { good = { answer: a, at: clock() }; stale = undefined; }
        else fail(a?.file === "lost" ? "the settings file is missing or emptied" : "the settings file can't be read");
      }, (e) => { if (key === asked) fail(String(e?.message ?? e)); })
        .finally(() => { reading = false; rebuild(); });
    }
    if (!good) return stale ? { stale } : { loading: true };
    return { answer: good.answer, ...(stale ? { stale } : {}) };
  };
  return { now };
}

/** A schema key's row id on the settings page (the k each row's Own gets; next.ts levelOf's own ids beside it). */
export function rowId(key: string): string {
  if (key === "worker") return "agents.Tasks";
  if (key === "reviewer") return "agents.Reviews";
  if (key === "coordinator") return "agents.Chats";
  if (key === "reviewer.agents") return "reviewers";
  return key.startsWith("tasks.") ? key.slice(6) : key;
}
/** levelOf's own ids, which Reset and the old path use, where they differ from the row's */
const OWN_ID: Record<string, string> = { review_rounds: "review", reviewers: "reviewBoth" };

// layer 17a: a preset sits just above the defaults when two rows' sources are weighed (Reviewers' row)
const RANK = ["default", "prototype", "live_product", "everywhere", "legacy", "space", "project"];
/** the fields an agent row shows and its Reset clears (next.ts PICK_FIELDS): an older launch command (argv) alone is
 *  neither, so Reset never offers to delete a saved launcher the row doesn't show */
const PICK_FIELDS = ["agent", "model", "effort", "fast", "perm", "compact"];
const sourceOf = (e: Eff) => {
  if (!e.fields) return e.source;
  const shown = Object.entries(e.fields).filter(([f]) => PICK_FIELDS.includes(f)).map(([, s]) => s);
  return shown.reduce((a, s) => (RANK.indexOf(s) > RANK.indexOf(a) ? s : a), "default");
};

/** A level's sources by row id, and what it sets itself (own: Reset) and keeps from the older machine layer. */
export function sourcesOf(t: Table | undefined, mine: string): { from: Record<string, string>; own: string[]; older: string[] } {
  const from: Record<string, string> = {};
  const own = new Set<string>(), older = new Set<string>();
  for (const [key, e0] of Object.entries(t ?? {})) {
    const id = rowId(key);
    const e = { ...e0, source: sourceOf(e0) };
    from[id] = e.source;
    if (e.source === mine) own.add(OWN_ID[id] ?? id);
    if (e.source === "legacy") older.add(OWN_ID[id] ?? id);
  }
  // Reviewers' row is Review rounds' and Reviewers' together: the most specific of the two
  const a = from.review_rounds, b = from.reviewers;
  if (a || b) from.reviewers = RANK.indexOf(a ?? "default") > RANK.indexOf(b ?? "default") ? a! : b!;
  return { from, own: [...own], older: [...older] };
}
