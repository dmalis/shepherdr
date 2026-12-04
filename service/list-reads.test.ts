// #1468: on a slow link a machine's task lists were read again before the last read came back, each whole; reads of
// one machine never overlap now: however many ask meanwhile, one more read follows the running one.
import { expect, test } from "bun:test";
import { mkdtempSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Model } from "./model.ts";
import { warningsOf } from "./next.ts";

test("reads of one machine's lists never overlap", async () => {
  const waiting: (() => void)[] = [];
  let calls = 0, open = 0, most = 0;
  const hub = {
    on() {}, terminals: new Map(),
    call: async (method: string) => {
      if (method !== "machine.exec") return {};
      calls++; open++; most = Math.max(most, open);
      await new Promise<void>((r) => waiting.push(r));
      open--;
      return { code: 0, stdout: "", stderr: "" };
    },
  };
  const model = new Model(hub as any, { anyone: () => true, onFirstPage() {} } as any);
  const read = (m: string | null) => (model as any).readLists(m);
  const all = [read("far"), read("far"), read("far"), read("far"), read(null)];
  await Bun.sleep(0);
  expect(calls).toBe(2);              // one for "far", one for this machine
  while (waiting.length) { waiting.shift()!(); await Bun.sleep(0); }
  await Promise.all(all);
  expect(calls).toBe(3);              // the three asks while "far" was read: one more read, after it
  expect(most).toBe(2);
});

// dmalis/shepherdr#820: a busy repo's list (634 tasks, each with its whole brief) passed 8 MiB, herdr-core cut the
// service's one read of it there, and the cut list was dropped without a word: the Tasks panel showed none of the
// repo's tasks, the one waiting on the developer among them. A must-keep for the core rebuild.
const CAP = 8 * 1024 * 1024;   // herdr-core's machine.exec: at most this much output, then `truncated`
function storeWith(files: Record<string, unknown>) {
  const dir = mkdtempSync(join(tmpdir(), "shep-store-"));
  for (const [name, body] of Object.entries(files)) writeFileSync(join(dir, name), typeof body === "string" ? body : JSON.stringify(body));
  return dir;
}
/** herdr-core as the service meets it: runs the command in the store, at most CAP bytes back (cut at once, as the
 *  real one does: `truncated`); execs: each one's output size; most: the most running at once (herdr-core has 16) */
function coreOver(store: string, path = process.env.PATH!) {
  const execs: number[] = [];
  let open = 0;
  const core = { hub: null as any, execs, most: 0 };
  core.hub = {
    on() {}, terminals: new Map(),
    call: async (method: string, p: any) => {
      if (method !== "machine.exec") return {};
      open++; core.most = Math.max(core.most, open);
      const child = Bun.spawn(p.argv, { env: { HOME: store, PATH: path, SHEPHERDR_TASK_STORE: store }, stdin: p.input ? Buffer.from(p.input, "base64") : "ignore", stdout: "pipe" });
      const out = Buffer.from(await new Response(child.stdout).arrayBuffer());
      const code = await child.exited;
      open--;
      execs.push(out.length);
      return { code, stdout: out.subarray(0, CAP).toString("base64"), stderr: "", ...(out.length > CAP ? { truncated: true } : {}) };
    },
  };
  return core;
}
/** what the app shows after this machine's lists are read: its task rows and the warnings line */
async function shown(hub: any, model = new Model(hub, { anyone: () => true, onFirstPage() {} } as any)) {
  let built: any = null;
  model.onBuild = (b) => { built = b; };
  await (model as any).readLists(null);
  (model as any).build();
  return { model, rows: built.rows as any[], warnings: warningsOf({ machines: [] } as any, [], built.listWarnings) };
}

const brief = "Fix the reader so a busy repo's tasks all show. ".repeat(300);   // ~14 KB, as a real brief with its notes
const busy = {
  folder: "/home/dev/busy-repo", prefix: "BUSY",
  tasks: Array.from({ length: 634 }, (_, i) => ({ id: i + 1, title: `Task ${i + 1}`, state: i === 633 ? "ready" : "done", prompt: brief, ...(i < 600 ? { archived: 1000 + i } : {}) })),
};

test("a busy repo's list over 8 MiB: every one of its tasks shows, the one waiting on the developer too", async () => {
  const store = storeWith({ "home-dev-busy-repo.json": busy, "home-dev-small.json": { folder: "/home/dev/small", tasks: [{ id: 1, title: "Small one", state: "running" }] } });
  expect(JSON.stringify(busy).length).toBeGreaterThan(CAP);
  const { hub, execs } = coreOver(store);
  const { model, rows, warnings } = await shown(hub);
  expect(rows.filter((r) => r.folder === "/home/dev/busy-repo").length).toBe(634);
  expect(rows.find((r) => r.title === "Task 634")?.section).toBe("ready");
  expect(model.prompts.get(rows.find((r) => r.title === "Task 1")?.key)).toBe(brief);   // its page's first message
  expect(rows.some((r) => r.title === "Small one")).toBe(true);
  expect(warnings).toEqual([]);
  expect(Math.max(...execs)).toBeLessThan(CAP);   // no read came near herdr-core's cap
});

// The live service, once the list passed the cap: chats refused with "16 execs are running already" and the sidebar
// stopped answering. The cut list never got into the reader's memory, so every read after it (each change in the
// store, every 10 s) sent the whole 8 MiB again, back to back while tasks kept writing. Now: once read, the busy list
// costs one short exec per read, one at a time, however many reads are asked for.
test("a busy repo's list over 8 MiB ties up no exec slots: later reads are one short exec each, never piled up", async () => {
  const store = storeWith({ "home-dev-busy-repo.json": busy });
  const core = coreOver(store);
  const first = await shown(core.hub);
  core.execs.length = 0; core.most = 0;
  // the store changes again and again (tasks writing their status): 20 reads asked for while one runs
  writeFileSync(join(store, "home-dev-busy-repo.json"), JSON.stringify({ ...busy, tasks: busy.tasks.map((t, i) => (i === 633 ? { ...t, progress: { text: "step 2" } } : t)) }));
  const read = (first.model as any).readLists(null);
  const asks = Array.from({ length: 20 }, () => (first.model as any).readLists(null));
  await Promise.all([read, ...asks]);
  const after = await shown(core.hub, first.model);
  expect(core.most).toBe(1);
  expect(core.execs.length).toBeLessThanOrEqual(3);
  expect(Math.max(...core.execs)).toBeLessThan(64 * 1024);   // the one changed task and the others' hashes, not 8 MiB
  expect(after.rows.filter((r) => r.folder === "/home/dev/busy-repo").length).toBe(634);
  expect(after.warnings).toEqual([]);
});

test("a list that can't be read whole shows on the warnings line by its name and why, never as nothing", async () => {
  // without python3 on that machine the read is the files whole: herdr-core cuts it
  const bin = mkdtempSync(join(tmpdir(), "shep-bin-"));
  for (const t of ["sh", "cat", "cut", "wc"]) symlinkSync(Bun.which(t)!, join(bin, t));
  // (it never reaches herdr-core's cap: the file that doesn't fit is named by its file, the ones after it still come)
  const store = storeWith({ "home-dev-busy-repo.json": busy, "home-dev-small.json": { folder: "/home/dev/small", tasks: [{ id: 1, title: "Small one", state: "running" }] } });
  const core = coreOver(store, bin);
  const cut = await shown(core.hub);
  expect(cut.warnings.map((w) => w.text)).toEqual(["home-dev-busy-repo's task list can't be read: too big to read whole"]);
  expect(cut.rows.map((r) => r.title)).toEqual(["Small one"]);
  // marked as a list's, so Tasks › Now names it too, whatever its filter (layer 5, #844)
  expect(cut.warnings.map((w) => w.list)).toEqual([true]);
  expect(Math.max(...core.execs)).toBeLessThan(CAP);
  // a damaged file: named, with why
  const damaged = await shown(coreOver(storeWith({ "home-dev-small.json": "{ \"folder\": \"/home/dev/small\", \"tasks\": [" })).hub);
  expect(damaged.warnings.map((w) => w.text)).toEqual(["small's task list can't be read: its file isn't valid JSON"]);
});

// The review of #820's first fix: two ways one list could still hide every project on the machine.
test("a list of 12,000 tasks read cold: every task shows, the other project's too (what was read before goes on stdin)", async () => {
  const many = { folder: "/home/dev/many", tasks: Array.from({ length: 12_000 }, (_, i) => ({ id: i + 1, title: `M${i + 1}`, state: "done", prompt: "b".repeat(750) })) };
  const core = coreOver(storeWith({ "home-dev-many.json": many, "home-dev-small.json": { folder: "/home/dev/small", tasks: [{ id: 1, title: "Small one", state: "running" }] } }));
  const { rows, warnings } = await shown(core.hub);
  expect(rows.filter((r) => r.folder === "/home/dev/many").length).toBe(12_000);
  expect(rows.some((r) => r.title === "Small one")).toBe(true);
  expect(warnings).toEqual([]);
  expect(Math.max(...core.execs)).toBeLessThan(CAP);
});

test("one task bigger than herdr-core's cap: it shows with its brief cut, its list is named, the lists after it still show", async () => {
  const huge = { folder: "/home/dev/huge", tasks: [{ id: 1, title: "Huge one", state: "done", prompt: "h".repeat(8.5 * 1024 * 1024) }, { id: 2, title: "Next to it", state: "done" }] };
  const core = coreOver(storeWith({ "a-huge.json": huge, "b-small.json": { folder: "/home/dev/small", tasks: [{ id: 1, title: "Small one", state: "running" }] } }));
  for (let i = 0; i < 2; i++) {
    const { model, rows, warnings } = await shown(core.hub);
    expect(rows.map((r) => r.title).sort()).toEqual(["Huge one", "Next to it", "Small one"]);
    expect(model.prompts.get(rows.find((r) => r.title === "Huge one")?.key)!.length).toBeLessThan(100 * 1024);
    expect(warnings.map((w) => w.text)).toEqual(["huge's task list: a task in it is too big to show whole"]);
  }
  expect(Math.max(...core.execs)).toBeLessThan(CAP);
});
