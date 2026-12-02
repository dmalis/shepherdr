// The service's snapshot as a page gets it (its websocket's first "snapshot" message): tasks, attention and the cards
// asking the person, which no plain GET returns. Prints the snapshot JSON on stdout and leaves.
// bun test/e2e/snapshot.ts <port> <token file>
//
// With it, under "asked", what the runner asks the modules that own each answer, read over this snapshot as the app's own
// readers read it (dmalis/shepherdr#861): never worked out again in the runner from raw state.
//   accept: {<task id>: {holds, does}} for each task whose Ready card waits on the developer's Accept (Needs' acceptOf):
//           the holds that are theirs, and what the Accept does (merge, close or done: ready-words.ts)
import { readFileSync } from "node:fs";
import { acceptOf } from "../../web/shared/needs.ts";

export function asked(snapshot: any, now = Date.now()) {
  const accept: Record<string, { holds: string[]; does: string }> = {};
  for (const t of snapshot?.tasks ?? []) {
    const a = acceptOf(snapshot, t.id, now);
    if (a) accept[t.id] = { holds: a.needs.map((n) => n.hold ?? n.source), does: a.does };
  }
  return { accept };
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
