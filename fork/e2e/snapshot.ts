// The service's snapshot as a page gets it (its websocket's first "snapshot" message): tasks, attention and the cards
// asking the person, which no plain GET returns. Prints the snapshot JSON on stdout and leaves.
// bun fork/e2e/snapshot.ts <port> <token file>
import { readFileSync } from "node:fs";

const [port, tokenFile] = process.argv.slice(2);
const token = readFileSync(tokenFile, "utf8").trim();
const ws = new WebSocket(`ws://127.0.0.1:${port}/api/ws`, { headers: { Authorization: `Bearer ${token}`, "x-shepherdr": "1" } } as any);
const quit = setTimeout(() => { console.error("no snapshot in 20 s"); process.exit(2); }, 20_000);
ws.onmessage = (e) => {
  const m = JSON.parse(String(e.data));
  if (m.type !== "snapshot") return;
  clearTimeout(quit);
  process.stdout.write(JSON.stringify(m.snapshot) + "\n", () => { ws.close(); process.exit(0); });
};
ws.onerror = () => { console.error("the service's socket refused"); process.exit(2); };
