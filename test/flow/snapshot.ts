// The flow check's look at a throwaway service (test/test_flow.py): the snapshot its /api/ws sends a page first, as one
// line of JSON on stdout. Run as: bun test/flow/snapshot.ts <port> <token file> [seconds to wait, 10 unless given] [follow].
// Never the real service: the test starts its own on a free port with its own data folder.
//
// follow (#585, Flow.fresh): the page stays open after that first line, and takes lines on stdin:
// - "probe": the service lists a folder twice (GET /api/folders: a machine.exec on its link to the core, answered in
//   order), then "probed" is printed. Its link reads the core's answers in order, so once a probe is answered every
//   answer before it (the read of the task lists the test saw come back) was taken, and the reads that answer started
//   were sent before the second probe's: the fake core has logged them.
// - "take": once the service's 150 ms build timer (service/model.ts soon) has run (a pause, then one more probe), the
//   snapshot whole again (resync), printed as the next line; then it exits. Its reply is matched to the request
//   (#665): a ping with its own id goes just before the resync, and the service answers a page's messages in order
//   (service/live.ts message), so a whole snapshot it sent before its pong was in flight before the resync, and only
//   the first after it is taken. That one is the resync's, or (when the resync sent none: a page with 1 MB unread)
//   the next whole one, sent later still: either was built after the pause and probe above, from the lists as the
//   test confirmed them.
import { readFileSync } from "node:fs";
import { dirname } from "node:path";

const [port, tokenFile, wait, mode] = process.argv.slice(2);
if (!port || !tokenFile) throw new Error("usage: bun test/flow/snapshot.ts <port> <token file> [seconds] [follow]");
const follow = mode === "follow";
const token = readFileSync(tokenFile, "utf8").trim();
const ws = new WebSocket(`ws://127.0.0.1:${port}/api/ws`, { headers: { authorization: `Bearer ${token}`, host: `127.0.0.1:${port}` } } as never);
const seconds = Number(wait) || 10;
const limit = (what: string) => setTimeout(() => { console.error(`no ${what} within ${seconds} s`); process.exit(2); }, seconds * 1000);
let cut = limit("snapshot");
// follow: the first snapshot, then only the one "take" asked for. A change the service can't send as a patch comes
// whole too (service/live.ts sendSnap), and taken for the answer it ended the page before the test's probe
let first = true, taking = false, done = false;
// the id of the ping sent with "take"'s resync: its pong is the fence
let fence: string | null = null;

async function probe() {
  const at = `http://127.0.0.1:${port}/api/folders?path=${encodeURIComponent(dirname(tokenFile))}`;
  const r = await fetch(at, { headers: { authorization: `Bearer ${token}`, "x-shepherdr": "1" } });
  if (!r.ok) { console.error(`the service's folder list answered ${r.status}`); process.exit(2); }
  await r.arrayBuffer();
}

async function command(line: string) {
  cut = limit(line);
  if (line === "probe") {
    await probe(); await probe();
    clearTimeout(cut);
    process.stdout.write("probed\n");
  } else if (line === "take") {
    await new Promise((done) => setTimeout(done, 300));
    await probe();
    fence = `take-${process.pid}-${Date.now()}`;
    ws.send(JSON.stringify({ type: "ping", at: fence }));
    ws.send(JSON.stringify({ type: "resync" }));
  }
}

ws.onmessage = (e) => {
  const m = JSON.parse(String(e.data));
  if (m.type === "pong" && fence !== null && m.at === fence) taking = true;
  if (m.type !== "snapshot" || (follow && !first && !taking)) return;
  clearTimeout(cut);
  const line = JSON.stringify(m.snapshot) + "\n";
  // bdb2c39efe: exit only once the line is out. A pipe holds 64 KB: a bigger snapshot a busy test read late was cut
  // there by the exit, and the test read half a snapshot
  if (!follow || !first) { done = true; ws.close(); process.stdout.write(line, () => process.exit(0)); return; }
  process.stdout.write(line);
  first = false;
  let buf = "", queue = Promise.resolve();
  process.stdin.on("data", (d) => {
    buf += String(d);
    let nl;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (line) queue = queue.then(() => command(line));
    }
  });
  process.stdin.on("end", () => process.exit(0));
};
ws.onerror = () => { console.error("the service's socket failed"); process.exit(2); };
ws.onclose = () => { if (done) return; console.error("the service closed the socket"); process.exit(2); };
