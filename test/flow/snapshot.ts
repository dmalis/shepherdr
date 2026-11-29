// The flow check's look at a throwaway service (test/test_flow.py): the snapshot its /api/ws sends a page first, as one
// line of JSON on stdout. Run as: bun test/flow/snapshot.ts <port> <token file> [seconds to wait, 10 unless given] [follow].
// Never the real service: the test starts its own on a free port with its own data folder.
//
// follow (#585, Flow.fresh): the page stays open after that first line. Each "go" line on stdin (the test saw the
// service's read of the task lists come back whole) lets the service turn its event loop until it has built from that
// read (two ping rounds, its 150 ms build timer, two more: service/model.ts soon), then asks for the snapshot whole
// again (resync) and prints it as the next line, and exits.
import { readFileSync } from "node:fs";

const [port, tokenFile, wait, mode] = process.argv.slice(2);
if (!port || !tokenFile) throw new Error("usage: bun test/flow/snapshot.ts <port> <token file> [seconds] [follow]");
const follow = mode === "follow";
const token = readFileSync(tokenFile, "utf8").trim();
const ws = new WebSocket(`ws://127.0.0.1:${port}/api/ws`, { headers: { authorization: `Bearer ${token}`, host: `127.0.0.1:${port}` } } as never);
const seconds = Number(wait) || 10;
const limit = (what: string) => setTimeout(() => { console.error(`no ${what} within ${seconds} s`); process.exit(2); }, seconds * 1000);
let cut = limit("snapshot");
let first = true;
let pong: (() => void) | null = null;
let pings = 0;

const round = () => new Promise<void>((done) => { pong = done; ws.send(JSON.stringify({ type: "ping", at: ++pings })); });
const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

async function settle() {
  cut = limit("snapshot after the read");
  // a ping sent after the read's answer was in the service's pipe is answered in a later turn than that answer
  await round(); await round();
  // a build the read asked for through its timer (soon: 150 ms) has run by then
  await pause(300);
  await round(); await round();
  ws.send(JSON.stringify({ type: "resync" }));
}

ws.onmessage = (e) => {
  const m = JSON.parse(String(e.data));
  if (m.type === "pong") { const p = pong; pong = null; p?.(); return; }
  if (m.type !== "snapshot") return;
  clearTimeout(cut);
  const line = JSON.stringify(m.snapshot) + "\n";
  // bdb2c39efe: exit only once the line is out. A pipe holds 64 KB: a bigger snapshot a busy test read late was cut
  // there by the exit, and the test read half a snapshot
  if (!follow || !first) { ws.close(); process.stdout.write(line, () => process.exit(0)); return; }
  process.stdout.write(line);
  first = false;
  let buf = "";
  process.stdin.on("data", (d) => {
    buf += String(d);
    if (buf.includes("go\n")) { buf = ""; void settle(); }
  });
  process.stdin.on("end", () => process.exit(0));
};
ws.onerror = () => { console.error("the service's socket failed"); process.exit(2); };
