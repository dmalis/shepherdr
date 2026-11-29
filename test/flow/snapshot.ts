// The flow check's look at a throwaway service (test/test_flow.py): the snapshot its /api/ws sends a page first, as one
// line of JSON on stdout. Run as: bun test/flow/snapshot.ts <port> <token file> [seconds to wait, 10 unless given].
// Never the real service: the test starts its own on a free port with its own data folder.
import { readFileSync } from "node:fs";

const [port, tokenFile, wait] = process.argv.slice(2);
if (!port || !tokenFile) throw new Error("usage: bun test/flow/snapshot.ts <port> <token file> [seconds]");
const token = readFileSync(tokenFile, "utf8").trim();
const ws = new WebSocket(`ws://127.0.0.1:${port}/api/ws`, { headers: { authorization: `Bearer ${token}`, host: `127.0.0.1:${port}` } } as never);
const seconds = Number(wait) || 10;
const cut = setTimeout(() => { console.error(`no snapshot within ${seconds} s`); process.exit(2); }, seconds * 1000);
ws.onmessage = (e) => {
  const m = JSON.parse(String(e.data));
  if (m.type !== "snapshot") return;
  clearTimeout(cut);
  ws.close();
  // bdb2c39efe: exit only once the line is out. A pipe holds 64 KB: a bigger snapshot a busy test read late was cut
  // there by the exit, and the test read half a snapshot
  process.stdout.write(JSON.stringify(m.snapshot) + "\n", () => process.exit(0));
};
ws.onerror = () => { console.error("the service's socket failed"); process.exit(2); };
