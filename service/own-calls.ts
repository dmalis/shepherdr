// Assistant keeps its own calls: a space's Assistant that asked the developer in chat about a call its settings give it
// (web/shared/needs.ts whoseCall: a landing, a retry, a restart, an optional check) gets one line saying it is its own.
// Needs already made that ask the Assistant's quiet wait (web/shared/attention.ts, `ownCall`); this only hands the note
// to shepherdr-task (`own-call`), which holds it as a news line for the space's running Assistant: the one Delivery
// path, keyed per ask (its chat and turn), told once there across restarts. Here, each key is passed on once while the
// service runs.
import type { Action } from "../web/shared/attention.ts";
import type { Place } from "../web/shared/types.ts";

/** the key of one ask: its action (chat:<space>) and the chat's turn it was said in */
export const ownCallKey = (a: Pick<Action, "id">, p: Pick<Place, "asks">) => `${a.id}:${p.asks?.turn ?? 0}`;

/** the shepherdr-task arguments that tell it, for one action Needs made the Assistant's own call; none: no such ask */
export function ownCallArgs(a: Action, p: Pick<Place, "id" | "machine" | "asks"> | undefined): string[] | null {
  // only a chat ask Needs made the Assistant's own carries ownCall (web/shared/attention.ts)
  if (!a.ownCall || !p?.asks) return null;
  const space = String(p.id).split("/").pop()!;
  return [...(p.machine ? ["--on", p.machine] : []), "own-call", "--space", space, "--key", ownCallKey(a, p), "--about", a.ownCall, a.what];
}

export class OwnCalls {
  private told = new Set<string>();
  constructor(private run: (args: string[]) => void) {}

  /** passes on each new own-call ask of the snapshot, once per key */
  stamp(snap: { places?: Place[]; attention?: { actions: Action[] } }) {
    const places = new Map((snap.places ?? []).map((p) => [p.id, p]));
    for (const a of snap.attention?.actions ?? []) {
      const p = places.get(a.place);
      const args = ownCallArgs(a, p);
      if (!args) continue;
      const key = ownCallKey(a, p!);
      if (this.told.has(key)) continue;
      this.told.add(key);
      this.run(args);
    }
  }
}
