// The service's snapshot as a page gets it (its websocket's first "snapshot" message): tasks, attention and the cards
// asking the person, which no plain GET returns. Prints the snapshot JSON on stdout and leaves.
// bun test/e2e/snapshot.ts <port> <token file>
// bun test/e2e/snapshot.ts --asked <now ms> < snapshot.json   prints only "asked" over that snapshot (the runner's tests)
//
// With it, under "asked", what the runner asks the modules that own each answer, read over this snapshot as the app's own
// readers read it (dmalis/shepherdr#861): never worked out again in the runner from raw state.
//   person: {<task id>: [{id, source, hold, task, why}]} for each task with a need that is the person's (Needs' needsYou):
//           whose a wait is, and why, is the Needs module's answer. Its id names the need: a handed-up question is
//           wait:<its wait's id>, which for a worker's typed ask is the ask's own id (U2)
//           An Assistant's plain alert about no task is no need here: it stays in the bell (service/push.ts)
//   settings: [{id, key, value, was, project, why}] each request for a project setting Needs gives the developer (an
//           override need with no task: an Assistant's alert --ask --setting, #928): U6 reads the developer's step here.
//           Left out when there is none
//   accept: {<task id>: {holds, does}} for each task whose Ready card waits on the developer's Accept (Needs' acceptOf):
//           the holds that are theirs, and what the Accept does (merge, close or done: ready-words.ts)
import { readFileSync } from "node:fs";
import { acceptOf, needsYou } from "../../web/shared/needs.ts";

type Mine = { id: string; source: string; hold?: string; task?: string; why: string };
const mineOf = (needs: ReturnType<typeof needsYou>): Mine[] =>
  needs.map((n) => ({ id: n.id, source: n.source, ...(n.hold ? { hold: n.hold } : {}), ...(n.task ? { task: n.task } : {}), why: n.why }));

/** the setting requests Needs gives the developer: each an override need of theirs with no task, with its setting */
function settingsAsked(snapshot: any, now: number) {
  const asks = new Map<string, any>((snapshot?.personAsks ?? []).map((a: any) => [`ask:${a?.id}`, a]))
  return needsYou(snapshot, {}, now).filter((n) => n.source === 'override' && !n.task).flatMap((n) => {
    const s = asks.get(n.id)?.setting
    return s ? [{ id: n.id, key: s.key, value: s.value, was: s.was, project: s.project, why: n.why }] : []
  })
}

export function asked(snapshot: any, now = Date.now()) {
  const accept: Record<string, { holds: string[]; does: string }> = {};
  const person: Record<string, Mine[]> = {};
  for (const t of snapshot?.tasks ?? []) {
    const a = acceptOf(snapshot, t.id, now), mine = needsYou(snapshot, { task: t.id }, now);
    if (a) accept[t.id] = { holds: a.needs.map((n) => n.hold ?? n.source), does: a.does };
    if (mine.length) person[t.id] = mineOf(mine);
  }
  const settings = settingsAsked(snapshot, now)
  return { person, accept, ...(settings.length ? { settings } : {}) };
}

if (import.meta.main && process.argv[2] === "--asked") {
  process.stdout.write(JSON.stringify(asked(JSON.parse(readFileSync(0, "utf8")), Number(process.argv[3]))) + "\n");
} else if (import.meta.main) {
  const [port, tokenFile] = process.argv.slice(2);
  const token = readFileSync(tokenFile, "utf8").trim();
  const ws = new WebSocket(`ws://127.0.0.1:${port}/api/ws`, { headers: { Authorization: `Bearer ${token}`, "x-shepherdr": "1" } } as any);
  const quit = setTimeout(() => { console.error("no snapshot in 20 s"); process.exit(2); }, 20_000);
  ws.onmessage = (e) => {
    const m = JSON.parse(String(e.data));
    if (m.type !== "snapshot") return;
    clearTimeout(quit);
    process.stdout.write(JSON.stringify({ ...m.snapshot, asked: asked(m.snapshot) }) + "\n", () => { ws.close(); process.exit(0); });
  };
  ws.onerror = () => { console.error("the service's socket refused"); process.exit(2); };
}
