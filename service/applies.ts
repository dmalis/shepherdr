// dmalis/shepherdr#602, What applies here: the settings file's layers for one repo as herdr-task reads them, and the
// facts herdr-task keeps on a task that explain its settings, cut to what the view shows (web/shared/applies.ts works
// the rows out). Read only: no probe, nothing kept, never a launch command or a value the view doesn't show.
import type { TaskSettingFacts } from "../web/shared/types.ts";
import type { Layers } from "../web/shared/applies.ts";

const obj = (v: unknown): any => (v && typeof v === "object" && !Array.isArray(v) ? v : {});
const word = (v: unknown, n = 80) => (typeof v === "string" && v.trim() ? v.trim().slice(0, n) : undefined);
const by = (v: unknown) => (v === null ? null : word(v, 20));

/** A repo's layers (herdr_task/settings.py settings_layers): Everywhere's; the older machine layer of its machine (the
 *  serving machine's is "local", or the name a pushed file's "here" gives it); its own (`own`: next.ts repoOwn). */
export function layersFor(f: any, machine: string | null, own: any): Layers {
  const machines = obj(f?.machines);
  return { everywhere: obj(f?.everywhere), legacy: obj(machines[machine ?? (word(f?.here) ?? "local")]), project: obj(own) };
}

const SET_KEYS = ["review", "review_rounds", "must_fix", "merge", "proof", "final_check", "decides"] as const;

/** (agent, model, effort) a launch command asks for, as herdr-task's argv_for writes them (settings.py argv_model) */
export function launchedOf(argv: unknown): TaskSettingFacts["launched"] | undefined {
  if (!Array.isArray(argv) || !argv.length) return undefined;
  const a = argv.map(String);
  const agent = a[0]!.split("/").pop() ?? "";
  if (!/^[\w.-]{1,40}$/.test(agent)) return undefined;
  let model: string | null = null, effort: string | null = null;
  for (let i = 0; i < a.length - 1; i++) {
    const nxt = a[i + 1]!;
    if (a[i] === "--model" || a[i] === "-m") model = nxt;
    else if (a[i] === "--effort") effort = nxt;
    else if ((a[i] === "-c" || a[i] === "--config") && nxt.startsWith("model_reasoning_effort=")) effort = nxt.split("=", 2)[1]!.replace(/["']/g, "");
  }
  return { agent, model: word(model) ?? null, effort: word(effort, 20) ?? null };
}

/** What a task list's task keeps that explains its settings (its repo key is added by next.ts enrich). */
export function taskFacts(task: any): Omit<TaskSettingFacts, "repo"> {
  const t = obj(task);
  const out: Omit<TaskSettingFacts, "repo"> = {};
  const set: Record<string, unknown> = {};
  for (const k of SET_KEYS) {
    const v = obj(t.set)[k];
    if (k === "review_rounds" ? Number.isInteger(v) && v >= 0 && v <= 10 : typeof v === "string" && v.length <= 20) set[k] = v;
  }
  if (Object.keys(set).length) out.set = set as TaskSettingFacts["set"];
  const b = t.brief_review;
  if (b && typeof b === "object") {
    out.brief = { on: !!b.on, ...("by" in b ? { by: by(b.by) } : {}),
      ...(Number.isInteger(b.rounds) && b.rounds > 0 ? { rounds: b.rounds, ...("rounds_by" in b ? { roundsBy: by(b.rounds_by) } : {}) } : {}),
      ...(typeof b.final_check === "boolean" ? { finalCheck: b.final_check, ...("final_check_by" in b ? { finalCheckBy: by(b.final_check_by) } : {}) } : {}) };
  }
  const d = t.brief_decides;
  if (d && typeof d === "object" && word(d.value, 20)) out.decidesKept = { value: word(d.value, 20)!, ...("by" in d ? { by: by(d.by) } : {}) };
  if (Number.isInteger(t.review_rounds_added) && t.review_rounds_added > 0) out.roundsAdded = t.review_rounds_added;
  const rv = { agent: word(t.reviewer, 40), model: word(t.reviewer_model), effort: word(t.reviewer_effort, 20) };
  if (rv.agent || rv.model || rv.effort) out.reviewer = Object.fromEntries(Object.entries(rv).filter(([, v]) => v)) as any;
  const used = word(obj(t.review_reviewer).agent, 40);
  if (used) out.reviewerUsed = used;
  const own = { agent: word(t.agent, 40), model: word(t.model), effort: word(t.effort, 20) };
  if (own.agent || own.model || own.effort) out.ownAgent = Object.fromEntries(Object.entries(own).filter(([, v]) => v)) as any;
  const agents = Array.isArray(t.agents) ? t.agents : [];
  const launched = launchedOf(obj(agents[agents.length - 1]).argv);
  if (launched) out.launched = launched;
  if (t.mode === "worktree" || t.mode === "here") out.mode = t.mode;
  if (word(t.base)) out.base = word(t.base)!;
  if (t.base_set) out.baseSet = true;
  if (word(t.base_by, 20)) out.baseBy = word(t.base_by, 20)!;
  const holds = { ...(t.proof_held ? { proof: true } : {}), ...(t.risk_held ? { risk: true } : {}) };
  if (Object.keys(holds).length) out.holds = holds;
  return out;
}
