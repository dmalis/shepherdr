// Settings › Agents › Trust task folders (dmalis/shepherdr#784): kept as agents.codex_trust_tasks, Everywhere's or a
// space's own, as shepherdr-task reads it (codex_trust.py: the task's own worktree trusted for that Codex run only). Off
// by default; a space set to what it would follow anyway follows again, as Reactions does.

export const CODEX_TRUST_KEY = "agents.codex_trust_tasks";
const FIELD = "codex_trust_tasks";

const own = (layer: any): boolean | null => (typeof layer?.agents?.[FIELD] === "boolean" ? layer.agents[FIELD] : null);

/** Everywhere's value, and each space's own one (the rest follow Everywhere's) */
export function codexTrustOf(f: any): { all: boolean; spaces: Record<string, boolean> } {
  const spaces: Record<string, boolean> = {};
  for (const [id, layer] of Object.entries(f?.spaces && typeof f.spaces === "object" ? f.spaces : {})) {
    const v = own(layer);
    if (v !== null) spaces[id] = v;
  }
  return { all: own(f?.everywhere) ?? false, spaces };
}

/** Changes it in `next` at `place` ("all" or a space's id; null: follow again), and returns the settings entry it is in
 *  (writeSettings' allow). A repo's tasks follow the space that starts them. */
export function setCodexTrust(next: any, place: string, value: unknown, scope?: { name: string; machine: string | null; folder?: string | null } | null): string[] {
  if (value !== null && typeof value !== "boolean") throw new Error("Not one of its choices.");
  if (place.startsWith("repo:")) throw new Error("Trust task folders is set for everything or for one space.");
  if (["__proto__", "constructor", "prototype"].includes(place)) throw new Error("That space isn't here any more.");
  const all = place === "all";
  if (!all && !scope) throw new Error("That space isn't here any more.");
  const parent = all ? false : own(next.everywhere) ?? false;
  const layer = all ? (next.everywhere ??= {}) : ((next.spaces ??= {})[place] ??= {});
  if (!all) {
    if (scope!.folder) layer.folder = scope!.folder;
    layer.name = scope!.name;
    if (scope!.machine) layer.machine = scope!.machine;
  }
  const a = { ...(layer.agents ?? {}) };
  if (value === null || value === parent) delete a[FIELD]; else a[FIELD] = value;
  if (Object.keys(a).length) layer.agents = a; else delete layer.agents;
  return [all ? "everywhere/agents" : `spaces/${place}`];
}
