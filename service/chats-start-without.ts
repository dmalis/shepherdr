// Settings › Agents › Chats start without (dmalis/shepherdr#1147): kept as agents.chats_start_without, Everywhere's or a
// space's own, as shepherdr-task reads it (starts_without.py: the skills, servers and plugins a space's chat starts
// without, passed at its start). A space set to what it would follow anyway follows again, as Trust task folders does
// (service/codex-trust.ts).
import { CHATS_DEFAULT, CHATS_KEY, entriesIn, entriesOf } from "../web/shared/starts-without.ts";

const FIELD = CHATS_KEY.slice("agents.".length);

const own = (layer: any): string[] | null => (Array.isArray(layer?.agents?.[FIELD]) ? entriesIn(layer.agents[FIELD]) : null);

/** Everywhere's list, and each space's own one (the rest follow Everywhere's) */
export function chatsStartWithoutOf(f: any): { all: string[]; spaces: Record<string, string[]> } {
  const spaces: Record<string, string[]> = {};
  for (const [id, layer] of Object.entries(f?.spaces && typeof f.spaces === "object" ? f.spaces : {})) {
    const v = own(layer);
    if (v !== null) spaces[id] = v;
  }
  return { all: own(f?.everywhere) ?? CHATS_DEFAULT, spaces };
}

const same = (a: string[], b: string[]) => a.length === b.length && a.every((x, i) => x === b[i]);

/** Changes it in `next` at `place` ("all" or a space's id; null: follow again), and returns the settings entry it is in
 *  (writeSettings' allow). A repo has no chats of its own: its space's follow. */
export function setChatsStartWithout(next: any, place: string, value: unknown, scope?: { name: string; machine: string | null; folder?: string | null } | null): string[] {
  if (value !== null && typeof value !== "string" && !Array.isArray(value)) throw new Error("Not a list of entries.");
  if (place.startsWith("repo:")) throw new Error("Chats start without is set for everything or for one space.");
  if (["__proto__", "constructor", "prototype"].includes(place)) throw new Error("That space isn't here any more.");
  const all = place === "all";
  if (!all && !scope) throw new Error("That space isn't here any more.");
  const list = value === null ? null : entriesOf(value);
  const parent = all ? CHATS_DEFAULT : own(next.everywhere) ?? CHATS_DEFAULT;
  const layer = all ? (next.everywhere ??= {}) : ((next.spaces ??= {})[place] ??= {});
  if (!all) {
    if (scope!.folder) layer.folder = scope!.folder;
    layer.name = scope!.name;
    if (scope!.machine) layer.machine = scope!.machine;
  }
  const a = { ...(layer.agents ?? {}) };
  if (list === null || same(list, parent)) delete a[FIELD]; else a[FIELD] = list;
  if (Object.keys(a).length) layer.agents = a; else delete layer.agents;
  return [all ? "everywhere/agents" : `spaces/${place}`];
}
