// What the service's list read puts on the wire to a machine, in both directions, for every call it makes: the service's
// own reader (core/tasklists.js's readTaskLists, run as the service runs it, `sh -c script args` with the known lists on
// stdin) against a store folder, with each call's request and response bytes counted.
//
//   bun test/timing_transfer.ts <store folder> <command to change one task, as a JSON array> <its folder>
//
// -> JSON on stdout: {"first read": step, "nothing changed": step, "one task changed": step}, a step being
//    {"calls": [{"request": bytes, "response": bytes, "ms"}...], "request": bytes in all, "response": bytes in all}.
// The request is what `hc exec` carries to the machine: the script and its arguments, and the stdin. The response is the
// program's stdout. herdr-core's own framing is not counted.
import { execFileSync, spawnSync } from "node:child_process";
import { readTaskLists } from "../core/tasklists.js";

const [store, change, folder] = process.argv.slice(2);
let calls: { request: number; response: number; ms: number }[] = [];

const run = async (script: string, args: string[], input: string) => {
  const t0 = performance.now();
  const r = spawnSync("sh", ["-c", script, ...args], { input, env: { ...process.env, SHEPHERDR_TASK_STORE: store },
    maxBuffer: 1 << 30 });
  const stdout = r.stdout.toString("utf8");
  calls.push({ request: Buffer.byteLength(script) + args.reduce((n, a) => n + Buffer.byteLength(a), 0) + Buffer.byteLength(input),
    response: r.stdout.length, ms: Math.round((performance.now() - t0) * 10) / 10 });
  return { code: r.status ?? 1, stdout, truncated: false };
};

const step = () => {
  const done = calls;
  calls = [];
  return { calls: done, request: done.reduce((n, c) => n + c.request, 0), response: done.reduce((n, c) => n + c.response, 0) };
};

const out: Record<string, unknown> = {};
const first = await readTaskLists(run);
out["first read"] = step();
const again = await readTaskLists(run, first?.files);
out["nothing changed"] = step();
execFileSync(JSON.parse(change)[0], JSON.parse(change).slice(1), { cwd: folder, env: process.env });
await readTaskLists(run, again?.files);
out["one task changed"] = step();
process.stdout.write(JSON.stringify(out));
