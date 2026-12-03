// dmalis/shepherdr#602, What applies here: the settings file's layers for one repo as shepherdr-task reads them, and the
// facts shepherdr-task keeps on a task that explain its settings, cut to what the view shows (web/shared/applies.ts works
// the rows out). Read only: no probe, nothing kept, never a launch command or a value the view doesn't show.
import type { TaskSettingFacts } from "../web/shared/types.ts";
import { argvPick, repoApplies, type Layers } from "../web/shared/applies.ts";
import { ON_HOLD_NEXT, onHoldLine, readyWait } from "../core/tasks.js";
import { overrideFacts } from "../web/shared/overrides.ts";
import { banOf, itemsOf, notGreenOf } from "../web/shared/landing.ts";
import { VISION_HOLD_WORDS } from "../web/shared/vision-changes.ts";
import { CARD_MAX, shown } from "./whole-words.ts";
import { presetLayer, presetOf } from "../web/shared/settings-schema.ts";  // layer 17a

const obj = (v: unknown): any => (v && typeof v === "object" && !Array.isArray(v) ? v : {});
const word = (v: unknown, n = 80) => (typeof v === "string" && v.trim() ? v.trim().slice(0, n) : undefined);
// fork #616: a vision hold's own words (vision_hold.WHY or UNREAD), its full stop dropped; the confirmed words else
const visionWhy = (h: unknown) => word((h as { why?: unknown })?.why, 160)?.replace(/\.$/, "") ?? VISION_HOLD_WORDS;
const by = (v: unknown) => (v === null ? null : word(v, 20));
// vision.py STATES but off: a kept copy is never off (take keeps none then)
const VISION_STATES = ["used", "missing", "unreadable", "too_big", "outside"];
const num = (v: unknown) =>(typeof v === "number" && Number.isFinite(v) && v > 0 ? v : undefined);

/** A repo's layers (shepherdr_task/settings.py settings_layers): Everywhere's; the older machine layer of its machine (the
 *  serving machine's is "local", or the name a pushed file's "here" gives it); its own (`own`: next.ts repoOwn). */
export function layersFor(f: any, machine: string | null, own: any): Layers {
  const machines = obj(f?.machines);
  const everywhere = obj(f?.everywhere), project = obj(own);
  // layer 17a: each scope's preset as a layer of its values (What applies here reads it just below that scope's own)
  // each scope's without its approval gates; the gates of the most specific one below every explicit value
  const pre = (layer: any) => { const p = presetOf(layer); return p ? [p, presetLayer(p, false)] as [any, any] : undefined };
  const gate = presetOf(project) ?? presetOf(everywhere);
  const presets = { ...(pre(everywhere) ? { everywhere: pre(everywhere) } : {}), ...(pre(project) ? { project: pre(project) } : {}),
    ...(gate ? { gates: [gate, presetLayer(gate, true)] as [any, any] } : {}) };
  return { everywhere, legacy: obj(machines[machine ?? (word(f?.here) ?? "local")]), project, ...(Object.keys(presets).length ? { presets } : {}) };
}

/** A repo's own task settings as shepherdr-task's repo_own reads them on its machine: its "repos" entry, else (an older
 *  file) the task's space when it sits on that exact folder, else the first space there that does, in the file's order,
 *  settings or none. The serving file keys another machine's spaces "<machine>/<id>" (the file pushed there: bare ids),
 *  and a task's space comes the same way (model.ts). sections: the repo's task sections. */
export function repoOwnAt(f: any, key: string, folder: string, machine: string | null, space: unknown, sections: readonly string[]): any {
  const only = (v: unknown) => Object.fromEntries(Object.entries(obj(v)).filter(([k]) => sections.includes(k)));
  const r = obj(f?.repos)[key];
  if (r && typeof r === "object" && !Array.isArray(r)) return only(r);
  const id = repoOwnSpace(f, folder, machine, space);
  return only(id ? obj(f?.spaces)[id] : undefined);
}

/** the older file's space repoOwnAt reads (its id in the file), when the repo has no entry yet: a repo's own change
 *  moves that one's settings into its entry (next.ts setConfig), the same space the page showed */
export function repoOwnSpace(f: any, folder: string, machine: string | null, space: unknown): string | undefined {
  const there = spacesOn(f, folder, machine);
  return (typeof space === "string" && there.includes(space) ? space : there[0]);
}

/** an older file's spaces on that exact folder of that machine, in the file's order (the ones repo_own picks from) */
export function spacesOn(f: any, folder: string, machine: string | null): string[] {
  return Object.entries(obj(f?.spaces)).filter(([id, v]) => (machine ? id.startsWith(`${machine}/`) : !id.includes("/")) && obj(v).folder === folder).map(([id]) => id);
}

/** A repo's change on an older file whose spaces on its folder keep different task settings: written into each of
 *  them instead of a repo entry, which would replace what the others' tasks get. `before`/`after`: the first space's
 *  sections around the change; a task setting changes field by field, an agent pick whole. Returns the spaces written. */
export function spreadChange(f: any, ids: string[], before: any, after: any, sections: readonly string[], unshown: (pick: unknown) => object = () => ({})): string[] {
  const spaces = obj(f?.spaces);
  for (const id of ids) {
    const sp = spaces[id];
    if (!sp || typeof sp !== "object") continue;
    for (const sec of sections) {
      const b = obj(before)[sec], a = obj(after)[sec];
      if (JSON.stringify(b) === JSON.stringify(a)) continue;
      if (sec === "tasks") {
        const t = { ...obj(sp.tasks) };
        for (const k of new Set([...Object.keys(obj(b)), ...Object.keys(obj(a))])) {
          if (JSON.stringify(obj(b)[k]) === JSON.stringify(obj(a)[k])) continue;
          if (k in obj(a)) t[k] = obj(a)[k]; else delete t[k];
        }
        if (Object.keys(t).length) sp.tasks = t; else delete sp.tasks;
      } else if (a !== undefined && (typeof a !== "object" || obj(a).agent)) sp[sec] = structuredClone(a);
      else {
        // a Reset (no pick left): each space keeps its own fields the row never showed (an older launch command),
        // never the first space's
        const theirs = unshown(a);
        const v = { ...Object.fromEntries(Object.entries(obj(a)).filter(([k]) => !(k in theirs))), ...unshown(sp[sec]) };
        if (Object.keys(v).length) sp[sec] = structuredClone(v); else delete sp[sec];
      }
    }
  }
  return ids.filter((id) => spaces[id]);
}

/** A task's own project rows where an older settings file keeps them on its own space (repoOwnAt with its space) and
 *  they differ from the folder's (the same with none). Else none: the folder's rows are its. */
export function spaceApplies(f: any, key: string, folder: string, machine: string | null, space: unknown, sections: readonly string[]) {
  if (obj(f?.repos)[key] || typeof space !== "string") return undefined;
  const own = repoOwnAt(f, key, folder, machine, space, sections);
  return JSON.stringify(own) === JSON.stringify(repoOwnAt(f, key, folder, machine, null, sections)) ? undefined : repoApplies(layersFor(f, machine, own));
}

const SET_KEYS = ["review", "review_rounds", "must_fix", "merge", "proof", "final_check", "decides", "vision_changes"] as const;
/** a command line's words, quotes taken off (a Reviewer command is one string): only for argvPick's few words */
const words = (cmd: unknown) => (typeof cmd === "string" ? cmd.match(/"[^"]*"|'[^']*'|\S+/g)?.map((w) => w.replace(/^["']|["']$/g, "")) ?? [] : []);
const pickOf = (a: ReturnType<typeof argvPick>) => a && { agent: a.agent, ...(a.model ? { model: a.model } : {}), ...(a.effort ? { effort: a.effort } : {}), ...(a.fast !== undefined ? { fast: a.fast } : {}) };

/** What a task list's task keeps that explains its settings (its repo key is added by next.ts enrich). */
export function taskFacts(task: any, ref?: string): Omit<TaskSettingFacts, "repo"> {
  const t = obj(task);
  const out: Omit<TaskSettingFacts, "repo"> = {};
  const set: Record<string, unknown> = {};
  for (const k of SET_KEYS) {
    const v = obj(t.set)[k];
    if (k === "review_rounds" ? Number.isInteger(v) && v >= 0 && v <= 10 : typeof v === "string" && v.length <= 20) set[k] = v;
  }
  // dmalis/shepherdr#643: its own vision path, or false for off (vision.py set_value; "" is the settings' again)
  const ov = obj(t.set).vision;
  if (ov === false || (typeof ov === "string" && ov.trim() && ov.length <= 300)) set.vision = ov;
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
  // fork #730: its brief's landing switches (landing.keep), the person's phrases cut to the settings' own sizes
  const lk = obj(t.brief_landing);
  const ng = notGreenOf(lk.not_green);
  if (ng) out.landingKept = { notGreen: ng, ...("not_green_by" in lk ? { notGreenBy: by(lk.not_green_by) } : {}),
    askFirst: itemsOf(lk.ask_first), ...("ask_first_by" in lk ? { askFirstBy: by(lk.ask_first_by) } : {}),
    ...(banOf(lk.ban_risk) ? { banRisk: banOf(lk.ban_risk)!, ...("ban_risk_by" in lk ? { banRiskBy: by(lk.ban_risk_by) } : {}) } : {}) };
  // dmalis/shepherdr#643: the vision it started with (vision.py take): its path, who set it then and the file's state;
  // take writes no "by" for Herdr's default (path_of's None), so none is the default, never unknown
  const vk = obj(t.vision);
  if (typeof vk.path === "string" && vk.path.trim() && VISION_STATES.includes(vk.state)) out.visionKept = { path: vk.path.trim().slice(0, 300), by: by(vk.by) ?? null, state: vk.state };
  if (Number.isInteger(t.review_rounds_added) && t.review_rounds_added > 0) out.roundsAdded = t.review_rounds_added;
  Object.assign(out, overrideFacts(t));   // dmalis/shepherdr#617
  const rv = { agent: word(t.reviewer, 40), model: word(t.reviewer_model), effort: word(t.reviewer_effort, 20) };
  if (rv.agent || rv.model || rv.effort) out.reviewer = Object.fromEntries(Object.entries(rv).filter(([, v]) => v)) as any;
  // the reviewer its brief kept (review_reviewer): its CLI, model and effort, never its command
  const kr = obj(t.review_reviewer);
  const kp = argvPick(words(kr.command));
  const kAgent = word(kr.agent, 40) ?? kp?.agent;
  if (kAgent) out.reviewerKept = { agent: kAgent, ...(kp?.model ? { model: kp.model } : {}), ...(kp?.effort ? { effort: kp.effort } : {}) };
  const own = { agent: word(t.agent, 40), model: word(t.model), effort: word(t.effort, 20) };
  // its own speed or permission sets an older start command aside too (settings.py worker_argv); its speed (one of
  // SPEEDS' names) goes over the fields, its permission only counts
  const more = !!(word(t.speed, 20) || word(t.perm, 20));
  const speed = ["regular", "fast", "ultrafast"].includes(t.speed) ? t.speed : undefined;
  if (own.agent || own.model || own.effort || more) out.ownAgent = { ...Object.fromEntries(Object.entries(own).filter(([, v]) => v)), ...(speed ? { speed } : {}), ...(more ? { speedOrPerm: true } : {}) } as any;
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
  if (t.base_was && typeof t.base_was === "object") out.baseMoved = true;
  const holds = { ...(t.proof_held ? { proof: true } : {}), ...(t.risk_held ? { risk: true } : {}), ...(t.vision_held ? { vision: visionWhy(t.vision_held) } : {}) };
  if (Object.keys(holds).length) out.holds = holds;
  if (t.auto_merge === "auto" || t.auto_merge === "checks") out.autoMerge = t.auto_merge;
  // ready with no merge of its own: the person's (commands.py finalize pops auto_merge and keeps waits_why)
  else if (t.state === "ready" && !t.merged) out.handedIn = true;
  if (obj(t.pr).needs_approval && !t.merged) out.needsApproval = true;
  // taken back from Ready (commands.py back_to_work, link_failed): why, while it works again
  const back = t.state === "running" ? word(obj(t.back).why, 200) : undefined;
  if (back) out.backWhy = back;
  // what its merge waits on while ready, as its row says it (never Merging's live agents: none are passed)
  // dmalis/shepherdr#598: an On hold line carries its Assistant's words: shortened only with the marker, never silently
  const said = (v: unknown, n: number) => (typeof v === "string" && v.trim() ? shown(v.trim(), n, ref) : undefined);
  const wait = t.state === "ready" && !t.merged ? said(readyWait(t, []), 200) : undefined;
  if (wait) out.mergeWait = wait;
  // dmalis/shepherdr#730: On hold, out of Ready: its card stays, for the person's Accept or close
  // (#598: its one-line row shortened only with the marker)
  const held = t.state === "ready" && !t.merged ? said(onHoldLine(t), 200) : undefined;
  if (held) {
    out.onHold = held; out.onHoldNext = ON_HOLD_NEXT;
    // its card leads with the hold: its why whole, its lines kept (the heading is the first, the rest under it)
    const h = obj(t.on_hold);
    const why = typeof h.why === "string" && h.why.trim() ? shown(h.why.trim(), CARD_MAX, ref) : "";
    if (why) out.onHoldWhy = why;
    // the commit it went On hold at: its Merge anyway accepts only that one (a newer hand-in asks again)
    if (typeof h.head === "string" && /^[0-9a-f]{7,40}$/.test(h.head)) out.onHoldHead = h.head;
    // a review round the person added since it went On hold (review-more from its card): the card says so
    if (num(h.at) && (Array.isArray(t.round_grants) ? t.round_grants : []).some((g: any) => obj(g).by === "person" && (num(obj(g).at) ?? 0) >= h.at)) out.onHoldRound = true;
    // dmalis/shepherdr#756: since when, for its Needs you action (a new hold is a new one)
    const at = num(h.at);
    if (at) out.onHoldAt = at;
  }
  return out;
}
