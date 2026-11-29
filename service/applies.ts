// dmalis/shepherdr#602, What applies here: the settings file's layers for one repo as herdr-task reads them, and the
// facts herdr-task keeps on a task that explain its settings, cut to what the view shows (web/shared/applies.ts works
// the rows out). Read only: no probe, nothing kept, never a launch command or a value the view doesn't show.
import type { TaskSettingFacts } from "../web/shared/types.ts";
import { argvPick, repoApplies, type Layers } from "../web/shared/applies.ts";
import { readyWait } from "../core/tasks.js";

const obj = (v: unknown): any => (v && typeof v === "object" && !Array.isArray(v) ? v : {});
const word = (v: unknown, n = 80) => (typeof v === "string" && v.trim() ? v.trim().slice(0, n) : undefined);
const by = (v: unknown) => (v === null ? null : word(v, 20));
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) && v > 0 ? v : undefined);

/** A repo's layers (herdr_task/settings.py settings_layers): Everywhere's; the older machine layer of its machine (the
 *  serving machine's is "local", or the name a pushed file's "here" gives it); its own (`own`: next.ts repoOwn). */
export function layersFor(f: any, machine: string | null, own: any): Layers {
  const machines = obj(f?.machines);
  return { everywhere: obj(f?.everywhere), legacy: obj(machines[machine ?? (word(f?.here) ?? "local")]), project: obj(own) };
}

/** A task's own project rows where an older settings file (no "repos" entry for its folder) keeps them on its own
 *  space, as herdr-task's repo_own reads them (the task's space when it sits on that folder), and that space isn't the
 *  one the folder's rows came from. Else none: the folder's rows are its. sections: the repo's task sections. */
export function spaceApplies(f: any, key: string, folder: string, machine: string | null, space: unknown, firstOwn: any, sections: readonly string[]) {
  if (obj(f?.repos)[key] || typeof space !== "string") return undefined;
  const sp = obj(obj(f?.spaces)[space.split("/").pop()!]);
  if (sp.folder !== folder) return undefined;
  const own = Object.fromEntries(Object.entries(sp).filter(([k]) => sections.includes(k)));
  return JSON.stringify(own) === JSON.stringify(obj(firstOwn)) ? undefined : repoApplies(layersFor(f, machine, own));
}

const SET_KEYS = ["review", "review_rounds", "must_fix", "merge", "proof", "final_check", "decides"] as const;
/** a command line's words, quotes taken off (a Reviewer command is one string): only for argvPick's few words */
const words = (cmd: unknown) => (typeof cmd === "string" ? cmd.match(/"[^"]*"|'[^']*'|\S+/g)?.map((w) => w.replace(/^["']|["']$/g, "")) ?? [] : []);
const pickOf = (a: ReturnType<typeof argvPick>) => a && { agent: a.agent, ...(a.model ? { model: a.model } : {}), ...(a.effort ? { effort: a.effort } : {}) };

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
  if (Number.isInteger(t.brief_rounds) && t.brief_rounds > 0 && t.brief_rounds <= 10) out.briefRounds = t.brief_rounds;
  const b = t.brief_review;
  if (b && typeof b === "object") {
    out.brief = { on: !!b.on, ...("by" in b ? { by: by(b.by) } : {}),
      ...(Number.isInteger(b.rounds) && b.rounds > 0 ? { rounds: b.rounds, ...("rounds_by" in b ? { roundsBy: by(b.rounds_by) } : {}) } : {}),
      ...(typeof b.final_check === "boolean" ? { finalCheck: b.final_check, ...("final_check_by" in b ? { finalCheckBy: by(b.final_check_by) } : {}) } : {}) };
  }
  if (typeof t.review_records === "boolean") out.records = t.review_records;
  const fk = t.brief_final_check;
  if (fk && typeof fk === "object" && typeof fk.on === "boolean") out.finalKept = { on: fk.on, ...("by" in fk ? { by: by(fk.by) } : {}) };
  const d = t.brief_decides;
  if (d && typeof d === "object" && word(d.value, 20)) out.decidesKept = { value: word(d.value, 20)!, ...("by" in d ? { by: by(d.by) } : {}) };
  if (Number.isInteger(t.review_rounds_added) && t.review_rounds_added > 0) out.roundsAdded = t.review_rounds_added;
  const rv = { agent: word(t.reviewer, 40), model: word(t.reviewer_model), effort: word(t.reviewer_effort, 20) };
  if (rv.agent || rv.model || rv.effort) out.reviewer = Object.fromEntries(Object.entries(rv).filter(([, v]) => v)) as any;
  // the reviewer its brief kept (review_reviewer): its CLI, model and effort, never its command
  const kr = obj(t.review_reviewer);
  const kp = argvPick(words(kr.command));
  const kAgent = word(kr.agent, 40) ?? kp?.agent;
  if (kAgent) out.reviewerKept = { agent: kAgent, ...(kp?.model ? { model: kp.model } : {}), ...(kp?.effort ? { effort: kp.effort } : {}) };
  const own = { agent: word(t.agent, 40), model: word(t.model), effort: word(t.effort, 20) };
  if (own.agent || own.model || own.effort) out.ownAgent = Object.fromEntries(Object.entries(own).filter(([, v]) => v)) as any;
  if (num(t.pick_at)) out.pickAt = num(t.pick_at);
  const agents = Array.isArray(t.agents) ? t.agents : [];
  const last = obj(agents[agents.length - 1]);
  const launched = pickOf(argvPick(last.argv));
  if (launched) {
    out.launched = launched;
    if (num(last.at)) out.launchedAt = num(last.at);
  } else {
    const queued = pickOf(argvPick(obj(t.queue).argv));
    if (queued) out.queued = queued;
  }
  if (t.mode === "worktree" || t.mode === "here") out.mode = t.mode;
  if (word(t.base)) out.base = word(t.base)!;
  if (t.base_set) out.baseSet = true;
  if (word(t.base_by, 20)) out.baseBy = word(t.base_by, 20)!;
  const holds = { ...(t.proof_held ? { proof: true } : {}), ...(t.risk_held ? { risk: true } : {}) };
  if (Object.keys(holds).length) out.holds = holds;
  if (t.auto_merge === "auto" || t.auto_merge === "checks") out.autoMerge = t.auto_merge;
  // what its merge waits on while ready, as its row says it (never Merging's live agents: none are passed)
  const wait = t.state === "ready" && !t.merged ? word(readyWait(t, []), 200) : undefined;
  if (wait) out.mergeWait = wait;
  return out;
}
