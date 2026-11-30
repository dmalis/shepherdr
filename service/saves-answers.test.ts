import { afterAll, afterEach, expect, test } from "bun:test";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// Answers keep main's hand-off (dmalis/shepherdr#670: one at a time, delivered on the hook's receipt), and their files
// are kept as every other record of the person's choices is (dmalis/shepherdr#599): the answer synced before it is
// linked in and its folder after, how it ended likewise, here and on other machines; one that can't be shows in the
// warnings line. A throwaway app home: never the real data/chat-asks.
const home = mkdtempSync(join(tmpdir(), "shep-saves-answers-"));
process.env.HERDR_APP_HOME = home;
const dir = join(home, "data", "chat-asks");
for (const d of ["req", "ans", "end", "open"]) mkdirSync(join(dir, d), { recursive: true });
const { Asks, ANSWER } = await import("./asks.ts");
const { failAt, forget, saveWarnings } = await import("./saves.ts");

// the hook's side (ask-hook.sh), as asks.test.ts has it: takes the answer, leaves its receipt, its request goes
const took = join(dir, "took");
mkdirSync(took, { recursive: true });
const hook = setInterval(() => {
  for (const f of readdirSync(join(dir, "ans"))) {
    if (!f.endsWith(".json")) continue;
    try {
      renameSync(join(dir, "ans", f), join(took, f));
      writeFileSync(join(dir, "ans", `${f}.sent`), readFileSync(join(took, f)));
      rmSync(join(dir, "req", f), { force: true });
    } catch {}
  }
}, 10);
afterAll(() => clearInterval(hook));
const shut: string[] = [];
afterEach(() => { failAt(null); forget(); for (const d of shut.splice(0)) chmodSync(d, 0o755); });
const put = (id: string) => writeFileSync(join(dir, "req", `${id}.json`), JSON.stringify({ tool_name: "Bash", tool_input: { command: "npm test" } }));

test("an answer here: synced before it is linked in, its folder after; how it ended, likewise", async () => {
  const steps: string[] = [];
  failAt((s, p) => { steps.push(`${s} ${p.slice(dir.length + 1).replace(/\.json\.\d+\.\d+$/, ".json.tmp")}`); });
  put("s1.100.1");
  const asks = new Asks();
  asks.start();
  await asks.answer("s1.100.1", { choice: 0 });
  expect(steps.filter((s) => /^(file-sync|dir-sync) (ans|end)/.test(s))).toEqual([
    "file-sync ans/s1.100.1.json.tmp", "dir-sync ans", "file-sync end/s1.100.1", "dir-sync end",
  ]);
  expect(saveWarnings()).toEqual([]);
});

test("an answer whose bytes can't be synced isn't sent, and shows in the warnings line until one is", async () => {
  put("s2.100.1");
  const asks = new Asks();
  asks.start();
  failAt((s) => { if (s === "file-sync") throw new Error("EIO"); });
  await expect(asks.answer("s2.100.1", { choice: 0 })).rejects.toThrow(/not saved/);
  expect(readdirSync(join(dir, "ans")).filter((f) => f.startsWith("s2."))).toEqual([]);
  expect(saveWarnings().map((w) => w.text)).toEqual([expect.stringMatching(/^Your answers: not saved/)]);
  failAt(null);
  asks.start();
  await asks.answer("s2.100.1", { choice: 0 });
  expect(saveWarnings()).toEqual([]);
});

test("how an answer ended, in a folder it can't be written to: the answer goes, and the line says it wasn't kept", async () => {
  put("s3.100.1");
  const asks = new Asks();
  asks.start();
  chmodSync(join(dir, "end"), 0o555); shut.push(join(dir, "end"));
  await asks.answer("s3.100.1", { choice: 0 });
  expect(existsSync(join(took, "s3.100.1.json"))).toBe(true);   // delivered: the receipt confirmed it
  expect(saveWarnings().map((w) => w.text)).toEqual([expect.stringMatching(/^Your answers: not saved/)]);
  chmodSync(join(dir, "end"), 0o755);
  put("s4.100.1");
  asks.start();
  await asks.answer("s4.100.1", { choice: 0 });
  expect(saveWarnings()).toEqual([]);
});

test("an answer on another machine: its files synced there, and one not kept there is noted here", async () => {
  const there = mkdtempSync(join(tmpdir(), "shep-saves-answers-m-"));
  const td = join(there, "data", "chat-asks");
  for (const d of ["req", "ans", "end"]) mkdirSync(join(td, d), { recursive: true });
  const loop = Bun.spawn(["sh", "-c", 'while :; do for f in "$0"/ans/*.json; do [ -f "$f" ] && mv "$f" "$f.got" && cp "$f.got" "$f.sent" && rm -f "$0/req/${f##*/}"; done; sleep 0.05; done', td], { stdout: "ignore", stderr: "ignore" });
  try {
    const run = (id: string) => {
      writeFileSync(join(td, "req", `${id}.json`), "{}");
      const r = Bun.spawnSync(["sh", "-c", ANSWER, "sh", id, "Allowed on the web"], { env: { ...process.env, HERDR_APP_HOME: there }, stdin: Buffer.from('{"a":1}') });
      return { code: r.exitCode, out: r.stdout.toString().trim() };
    };
    // every step kept: nothing said
    expect(run("r1.1.1")).toEqual({ code: 0, out: "" });
    expect(readFileSync(join(td, "end", "r1.1.1"), "utf8")).toBe("Allowed on the web\n");
    // how it ended can't be written there: delivered, and said
    chmodSync(join(td, "end"), 0o555); shut.push(join(td, "end"));
    expect(run("r2.1.1")).toEqual({ code: 0, out: "unsaved" });
  } finally { loop.kill(); }
  // here: what the script said becomes the warning (the hub's call, as asks.test.ts fakes it)
  const src = readFileSync(join(import.meta.dir, "asks.ts"), "utf8");
  expect(src).toContain('ranThere("answers", "Your answers", ask.machine, "answers", /unsaved/.test(said) ? 1 : /unconfirmed/.test(said) ? 5 : 0);');
  expect(src).toContain('if (r?.code === 1) ranThere("answers", "Your answers", ask.machine, "answers", 1);');
});
