// Settings › Agents › Shepherdr may install and restart itself (layer 11f, docs/specs/layers/11-guards-and-prompts.md):
// kept as agents.may_install, a space's own switch only, off by default. On, that space's Assistant runs Shepherdr's
// install, its undo and its service's restart on this machine itself (the guard's one decision lets them through);
// each run is kept in guard-let.json in Shepherdr's state folder, and the space's last one shows under the row.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { HOME } from "./paths.ts";
import * as P from "../core/paths.js";

export const MAY_INSTALL_KEY = "agents.may_install";
const FIELD = "may_install";

/** The record of the runs the switch let through (the guard's record_let) */
export const letFile = () => join(P.roots(HOME, process.env, process.platform === "darwin").state, "guard-let.json");

/** Each space's last run, by its bare id: "`<command>`, 5 Dec 14:02" (the newest one of each) */
export function lastRuns(file = letFile()): Record<string, string> {
  let runs: unknown;
  try { runs = JSON.parse(readFileSync(file, "utf8"))?.runs; } catch { return {}; }
  const out: Record<string, string> = {};
  for (const r of Array.isArray(runs) ? runs : []) {
    if (!r || typeof r.space !== "string" || typeof r.command !== "string" || ["__proto__", "constructor", "prototype"].includes(r.space)) continue;
    const at = new Date(Number(r.at) || 0);
    const when = `${at.getDate()} ${at.toLocaleString("en-GB", { month: "short" })} ${String(at.getHours()).padStart(2, "0")}:${String(at.getMinutes()).padStart(2, "0")}`;
    out[r.space] = `\`${r.command.length > 120 ? `${r.command.slice(0, 119)}…` : r.command}\`, ${when}`;
  }
  return out;
}

/** The spaces that turned it on, and each space's last run */
export function mayInstallOf(f: any, file?: string): { spaces: Record<string, boolean>; last: Record<string, string> } {
  const spaces: Record<string, boolean> = {};
  for (const [id, layer] of Object.entries(f?.spaces && typeof f.spaces === "object" ? f.spaces : {})) {
    if ((layer as any)?.agents?.[FIELD] === true) spaces[id] = true;
  }
  return { spaces, last: lastRuns(file) };
}

/** Changes it in `next` for the space `place` (off unsets it: its default), and returns the settings entry it is in
 *  (writeSettings' allow). Never Everywhere's or a repo's: each space's Assistant is let through on its own space's yes. */
export function setMayInstall(next: any, place: string, value: unknown, scope?: { name: string; machine: string | null; folder?: string | null } | null): string[] {
  if (value !== null && typeof value !== "boolean") throw new Error("Not one of its choices.");
  if (place === "all" || place.startsWith("repo:")) throw new Error("This one is set for each space on its own.");
  if (["__proto__", "constructor", "prototype"].includes(place) || !scope) throw new Error("That space isn't here any more.");
  const layer = ((next.spaces ??= {})[place] ??= {});
  if (scope.folder) layer.folder = scope.folder;
  layer.name = scope.name;
  if (scope.machine) layer.machine = scope.machine;
  const a = { ...(layer.agents ?? {}) };
  if (value === true) a[FIELD] = true; else delete a[FIELD];
  if (Object.keys(a).length) layer.agents = a; else delete layer.agents;
  return [`spaces/${place}`];
}
