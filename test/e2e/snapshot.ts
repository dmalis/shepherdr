// The service's snapshot as a page gets it (its websocket's first "snapshot" message): tasks, attention and the cards
// asking the person, which no plain GET returns. Prints the snapshot JSON on stdout and leaves.
// bun test/e2e/snapshot.ts <port> <token file>
//
// With it, under "asked", what the runner asks the modules that own each answer, read over this snapshot as the app's own
// readers read it (dmalis/shepherdr#861): never worked out again in the runner from raw state.
//   person: {<task id>: [{id, source, hold, task, why}]} for each task with a need that is the person's (Needs' needsYou):
//           whose a wait is, and why, is the Needs module's answer. Its id names the need: a handed-up question is
//           wait:<its wait's id>, which for a worker's typed ask is the ask's own id (U2)
//   bell:   {<space id>: [{id, source: "alert", why}]} the space's own alerts as the service shows them in the bell
//           (service/push.ts: an Assistant's alert about no task stays there, never under Needs you), still standing:
//           U6's step the Assistant brings to the developer for a project setting
//   accept: {<task id>: {holds, does}} for each task whose Ready card waits on the developer's Accept (Needs' acceptOf):
//           the holds that are theirs, and what the Accept does (merge, close or done: ready-words.ts)
import { readFileSync } from "node:fs";
import { acceptOf, needsYou } from "../../web/shared/needs.ts";

type Mine = { id: string; source: string; hold?: string; task?: string; why: string };
const mineOf = (needs: ReturnType<typeof needsYou>): Mine[] =>
  needs.map((n) => ({ id: n.id, source: n.source, ...(n.hold ? { hold: n.hold } : {}), ...(n.task ? { task: n.task } : {}), why: n.why }));

export function asked(snapshot: any, now = Date.now()) {
  const accept: Record<string, { holds: string[]; does: string }> = {};
  const person: Record<string, Mine[]> = {};
  const bell: Record<string, { id: string; source: "alert"; why: string }[]> = {};
  for (const t of snapshot?.tasks ?? []) {
    const a = acceptOf(snapshot, t.id, now), mine = needsYou(snapshot, { task: t.id }, now);
    if (a) accept[t.id] = { holds: a.needs.map((n) => n.hold ?? n.source), does: a.does };
    if (mine.length) person[t.id] = mineOf(mine);
  }
  for (const a of snapshot?.alerts ?? []) {
    if (!a?.place || a.task || a.ended || a.waits?.length) continue;
    (bell[a.place] ??= []).push({ id: `alert:${a.id}`, source: "alert", why: [a.what ?? a.title, a.body].filter(Boolean).join(" · ") });
  }
  return { person, accept, bell };
}

if (import.meta.main) {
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
