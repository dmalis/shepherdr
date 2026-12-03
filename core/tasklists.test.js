import { expect, test } from "bun:test";
import { mkdtempSync, mkdirSync, writeFileSync, utimesSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CHANGES_BUDGET, PANEL_WARN, READS_MAX, READ_CHANGES, READ_LISTS, READ_PANEL, SLIM_CUT, changedLists, changesArgs, changesInput, listCut, panelArgs, panelLists, readTaskLists } from "./tasklists.js";

// #1175: the panels read every list through one exec, which Herdr cuts at 8 MiB (and the window's runtime gave up on
// a 6 MiB string): a busy list of archived tasks with their whole prompts left the Tasks panel empty, saying nothing.
function home() {
  const h = mkdtempSync(join(tmpdir(), "shep-lists-"));
  const dir = join(h, ".herdr", "tasks");
  mkdirSync(dir, { recursive: true });
  return { h, dir };
}
const read = (h, files, path = process.env.PATH) =>
  Bun.spawnSync(["sh", "-c", READ_PANEL, ...panelArgs(files)], { env: { HOME: h, PATH: path } }).stdout.toString();

const prompt = "Сделай это хорошо. ".repeat(400);   // Cyrillic, escaped six bytes a letter by an ASCII writer
const busy = {
  folder: "/x/busy", prefix: "BUSY",
  tasks: Array.from({ length: 300 }, (_, i) => ({
    id: i + 1, title: `Task ${i + 1}`, state: i < 280 ? "done" : "running", prompt, details: "d".repeat(5000),
    reviews: [{ round: 1, text: "r".repeat(2000) }], agents_md: "note", summary: i === 0 ? "s".repeat(3000) : "short",
    agents: [{ address: "t1", at: 1 }], ready_turns: 2, ...(i < 280 ? { archived: 1000 + i } : {}),
  })),
};

test("what the panels never show stays out, compact, every list whole", () => {
  const { h, dir } = home();
  writeFileSync(join(dir, "busy.json"), JSON.stringify(busy, null, 2));
  writeFileSync(join(dir, "small.json"), JSON.stringify({ folder: "/x/small", tasks: [{ id: 1, title: "Здравствуй" }] }));
  writeFileSync(join(dir, ".autopilot.json"), JSON.stringify({ version: 2, spaces: {} }));
  writeFileSync(join(dir, ".news.json"), "[]");
  writeFileSync(join(dir, "broken.json"), "{ not json");
  const full = Bun.spawnSync(["sh", "-c", READ_LISTS], { env: { HOME: h, PATH: process.env.PATH } }).stdout.toString();
  const out = read(h);
  expect(out.length).toBeLessThan(full.length / 20);
  const { lists, files, warn } = panelLists(out);
  expect(lists.map((l) => l.slug).sort()).toEqual(["busy", "small"]);
  const b = lists.find((l) => l.slug === "busy");
  expect(b.tasks.length).toBe(300);                                        // archived tasks still listed (Archived view)
  expect(b.prefix).toBe("BUSY");
  for (const k of ["prompt", "details", "reviews", "agents_md"]) expect(b.tasks[5][k]).toBeUndefined();
  expect(b.tasks[5]).toMatchObject({ id: 6, title: "Task 6", state: "done", archived: 1005, agents: [{ address: "t1", at: 1 }], ready_turns: 2 });
  expect(b.tasks[0].summary.length).toBe(SLIM_CUT + 1);                    // other long text cut, marked
  expect(lists.find((l) => l.slug === "small").tasks[0].title).toBe("Здравствуй");
  expect(out).toContain("Здравствуй");                                     // not \u-escaped
  expect(files.get(".autopilot.json").data).toEqual({ version: 2, spaces: {} });
  expect(warn).toBe(null);
});

test("only the lists that changed come again", () => {
  const { h, dir } = home();
  writeFileSync(join(dir, "a.json"), JSON.stringify({ folder: "/a", tasks: [{ id: 1, title: "one" }] }));
  writeFileSync(join(dir, "b.json"), JSON.stringify({ folder: "/b", tasks: [{ id: 1, title: "two" }] }));
  const first = panelLists(read(h));
  const again = read(h, first.files);
  expect(again).not.toContain("one");
  expect(again).not.toContain("two");
  const second = panelLists(again, first.files);
  expect(second.lists.map((l) => [l.slug, l.tasks[0].title])).toEqual([["a", "one"], ["b", "two"]]);
  writeFileSync(join(dir, "b.json"), JSON.stringify({ folder: "/b", tasks: [{ id: 1, title: "changed" }] }));
  utimesSync(join(dir, "b.json"), new Date(), new Date(Date.now() + 5000));
  const third = read(h, second.files);
  expect(third).toContain("changed");
  expect(third).not.toContain("one");
  expect(panelLists(third, second.files).lists.map((l) => l.tasks[0].title)).toEqual(["one", "changed"]);
});

test("without python3 there, every file whole as before", () => {
  const { h, dir } = home();
  writeFileSync(join(dir, "a.json"), JSON.stringify({ folder: "/a", tasks: [{ id: 1, title: "one", prompt: "p" }] }));
  const bin = mkdtempSync(join(tmpdir(), "shep-bin-"));
  for (const t of ["sh", "cat", "cut"]) symlinkSync(Bun.which(t), join(bin, t));
  const { lists } = panelLists(read(h, null, bin));
  expect(lists.map((l) => [l.slug, l.tasks[0].prompt])).toEqual([["a", "p"]]);
});

test("a read near what Herdr passes back says so", () => {
  expect(panelLists("x".repeat(PANEL_WARN + 1)).warn).toContain("very big");
  expect(panelLists("").warn).toBe(null);
});

// #1468: the service read every list whole every 10 s, megabytes over a home connection. It reads only what changed.
const readChanges = (h, files, path = process.env.PATH) =>
  Bun.spawnSync(["sh", "-c", READ_CHANGES, ...changesArgs()], { env: { HOME: h, PATH: path }, stdin: Buffer.from(changesInput(files)) }).stdout.toString();

// readTaskLists() as the service runs it: each read through herdr-core, which cuts its output at 8 MiB
const CAP = 8 * 1024 * 1024;
const sizes = [];
const run = (h, path = process.env.PATH) => async (script, args, input) => {
  const out = Buffer.from(Bun.spawnSync(["sh", "-c", script, ...args], { env: { HOME: h, PATH: path }, stdin: Buffer.from(input ?? "") }).stdout);
  sizes.push(out.length);
  return { code: 0, stdout: out.subarray(0, CAP).toString("utf8"), ...(out.length > CAP ? { truncated: true } : {}) };
};

test("the service's read: an unchanged list is one line, a changed one sends only its changed tasks", async () => {
  const { h, dir } = home();
  writeFileSync(join(dir, "busy.json"), JSON.stringify(busy));
  writeFileSync(join(dir, ".news.json"), JSON.stringify([1, 2]));
  const first = await readTaskLists(run(h));
  expect(first.cut).toEqual([]);
  expect(first.lists.map((l) => [l.slug, l.tasks.length])).toEqual([["busy", 300]]);
  // what the service never uses stays out; what it shows stays whole (the brief's first message)
  expect(first.lists[0].tasks[0].agents_md).toBeUndefined();
  expect(first.lists[0].tasks[0].prompt).toBe(prompt);
  expect(first.lists[0].tasks[0]["#"]).toBeUndefined();
  const same = readChanges(h, first.files);
  expect(same.length).toBeLessThan(100);
  expect(changedLists(same, first.files).lists).toEqual(first.lists);
  // one task's status changes: that task comes, the other 299 as their hashes
  const next = { ...busy, tasks: busy.tasks.map((t, i) => (i === 290 ? { ...t, progress: { text: "step 2" } } : t)) };
  writeFileSync(join(dir, "busy.json"), JSON.stringify(next));
  utimesSync(join(dir, "busy.json"), new Date(), new Date(Date.now() + 5000));
  const out3 = readChanges(h, first.files);
  expect(out3.length).toBeLessThan(JSON.stringify(busy).length / 20);
  const third = changedLists(out3, first.files);
  const { agents_md: _, ...want } = next.tasks[290];
  expect(third.lists[0].tasks[290]).toEqual(want);
  expect(third.lists[0].tasks[0]).toBe(first.lists[0].tasks[0]);
  expect(third.lists[0].tasks.length).toBe(300);
});

// layer 5's archive (shepherdr-task's store.py, "the archive"): archived Done tasks set aside in a JSON Lines file beside
// the list, which names it; the service reads each list back whole, so the Archived row shows them as before
test("the service's read puts a list's archive back with it: the live list wins, past its committed end is left out", async () => {
  const { h, dir } = home();
  const name = ".archive-0123456789ab.jsonl";
  const committed = [{ task: { id: 1, title: "Old", state: "done", archived: 1 } },
    { task: { id: 2, title: "Stale copy", state: "done", archived: 1 } },
    { task: { id: 1, title: "Old, renamed", state: "done", archived: 1 } }].map((r) => JSON.stringify(r) + "\n").join("");
  const live = { folder: "/x/shop", prefix: "SHOP", archive: name, archive_len: Buffer.byteLength(committed),
    tasks: [{ id: 3, title: "Open", state: "todo" }, { id: 2, title: "Brought back", state: "done", archived: 5 }] };
  writeFileSync(join(dir, "shop.json"), JSON.stringify(live));
  // past the committed end: a save that was never committed, and a torn line
  writeFileSync(join(dir, name), committed + JSON.stringify({ task: { id: 1, title: "Refused", state: "done" } }) + '\n{"task":{"id":9,"tit');
  const got = await readTaskLists(run(h));
  expect(got.cut).toEqual([]);
  expect(got.lists[0].tasks.map((t) => [t.id, t.title])).toEqual([[3, "Open"], [2, "Brought back"], [1, "Old, renamed"]]);
  const same = readChanges(h, got.files);
  expect(changedLists(same, got.files).lists).toEqual(got.lists);
});

test("the service's read: a hash it doesn't have says read again; without python3, every list whole", () => {
  const { h, dir } = home();
  writeFileSync(join(dir, "a.json"), JSON.stringify({ folder: "/a", tasks: [{ id: 1, title: "one" }, { id: 2, title: "two" }] }));
  const first = changedLists(readChanges(h));
  writeFileSync(join(dir, "a.json"), JSON.stringify({ folder: "/a", tasks: [{ id: 1, title: "one" }, { id: 2, title: "2" }] }));
  utimesSync(join(dir, "a.json"), new Date(), new Date(Date.now() + 5000));
  const lost = new Map([...first.files].map(([n, f]) => [n, { ...f, byHash: new Map() }]));
  expect(changedLists(readChanges(h, first.files), lost).stale).toBe(true);
  const bin = mkdtempSync(join(tmpdir(), "shep-bin-"));
  for (const t of ["sh", "cat"]) symlinkSync(Bun.which(t), join(bin, t));
  const plain = changedLists(readChanges(h, first.files, bin), first.files);
  expect(plain.stale).toBe(false);
  expect(plain.lists.map((l) => l.tasks.map((t) => t.title))).toEqual([["one", "2"]]);
});

// dmalis/shepherdr#602: What applies here shows the rounds a task's brief kept and who set them then. The service's read
// carries the brief's review (a few words), on the first read and on a read that sends only what changed.
test("the service's read keeps a brief's review, first and after a change", () => {
  const { h, dir } = home();
  const kept = { on: true, by: "task", rounds: 7, rounds_by: "task", final_check: true, final_check_by: "repo" };
  const list = { folder: "/a", tasks: [{ id: 1, title: "one", brief_review: kept, agents_md: "note" }, { id: 2, title: "two" }] };
  writeFileSync(join(dir, "a.json"), JSON.stringify(list));
  const first = changedLists(readChanges(h));
  expect(first.lists[0].tasks[0].brief_review).toEqual(kept);
  expect(first.lists[0].tasks[0].agents_md).toBeUndefined();
  // a later brief keeps 2 rounds from its repo: that task comes again, with them
  const now = { ...kept, rounds: 2, rounds_by: "repo" };
  writeFileSync(join(dir, "a.json"), JSON.stringify({ ...list, tasks: [{ ...list.tasks[0], brief_review: now }, list.tasks[1]] }));
  utimesSync(join(dir, "a.json"), new Date(), new Date(Date.now() + 5000));
  const next = changedLists(readChanges(h, first.files), first.files);
  expect(next.stale).toBe(false);
  expect(next.lists[0].tasks[0].brief_review).toEqual(now);
  expect(next.lists[0].tasks[1]).toBe(first.lists[0].tasks[1]);
});

// dmalis/shepherdr#820: a busy repo's list passed herdr-core's 8 MiB on a whole read, was cut there and dropped
// without a word. A list of any size comes whole over several reads, or is named with why.
test("the service's read: a list of any size comes whole over several reads, each well under herdr-core's cap", async () => {
  const { h, dir } = home();
  const big = { folder: "/x/big", tasks: Array.from({ length: 1500 }, (_, i) => ({ id: i + 1, title: `T${i + 1}`, prompt: "Сделай. ".repeat(1500) })) };
  writeFileSync(join(dir, "big.json"), JSON.stringify(big));
  expect(Buffer.byteLength(JSON.stringify(big))).toBeGreaterThan(2 * CAP);
  sizes.length = 0;
  const first = await readTaskLists(run(h));
  expect(first.cut).toEqual([]);
  expect(first.lists[0].tasks.map((t) => t.id)).toEqual(big.tasks.map((t) => t.id));
  expect(first.lists[0].tasks[1499].prompt).toBe(big.tasks[1499].prompt);
  expect(sizes.length).toBeGreaterThan(2);
  expect(Math.max(...sizes)).toBeLessThan(CHANGES_BUDGET + 64 * 1024);
  // read again, nothing changed: one short read
  sizes.length = 0;
  const again = await readTaskLists(run(h), first.files);
  expect(again.lists).toEqual(first.lists);
  expect(sizes).toHaveLength(1);
  expect(sizes[0]).toBeLessThan(100);
}, 30_000);   // slow by design (over 16 MB, read in parts): about 1.5 s on its own, past bun's 5 s on a busy runner

test("a list that can't be read whole is named with why; one read before keeps its tasks; shepherdr-task's own files stay quiet", async () => {
  const { h, dir } = home();
  writeFileSync(join(dir, "x-good.json"), JSON.stringify({ folder: "/x/good", tasks: [{ id: 1, title: "one" }] }));
  writeFileSync(join(dir, "x-later.json"), JSON.stringify({ folder: "/x/later", tasks: [{ id: 1, title: "kept" }] }));
  writeFileSync(join(dir, "x-damaged.json"), '{"folder": "/x/damaged", "tasks": [{"id": 1');
  writeFileSync(join(dir, ".news.json"), "[1, 2");
  const first = await readTaskLists(run(h));
  expect(first.lists.map((l) => l.slug).sort()).toEqual(["x-good", "x-later"]);
  expect(first.cut).toEqual([{ name: "x-damaged.json", folder: "/x/damaged", why: "json" }]);
  expect(first.cut.map(listCut)).toEqual(["damaged's task list can't be read: its file isn't valid JSON"]);
  // a list read before that gets damaged: its tasks stay, and it is named
  writeFileSync(join(dir, "x-later.json"), "{");
  utimesSync(join(dir, "x-later.json"), new Date(), new Date(Date.now() + 5000));
  const next = await readTaskLists(run(h), first.files);
  expect(next.lists.find((l) => l.slug === "x-later")?.tasks.map((t) => t.title)).toEqual(["kept"]);
  expect(next.cut.map((c) => [c.name, c.folder, c.why])).toEqual([["x-damaged.json", "/x/damaged", "json"], ["x-later.json", "/x/later", "json"]]);
});

test("without python3 there, a read herdr-core cuts names the list it cut, and keeps the lists after it as they were", async () => {
  const { h, dir } = home();
  const bin = mkdtempSync(join(tmpdir(), "shep-bin-"));
  for (const t of ["sh", "cat"]) symlinkSync(Bun.which(t), join(bin, t));
  writeFileSync(join(dir, "a-busy.json"), JSON.stringify({ folder: "/x/busy-repo", tasks: Array.from({ length: 700 }, (_, i) => ({ id: i + 1, prompt: "p".repeat(14000) })) }));
  writeFileSync(join(dir, "b-small.json"), JSON.stringify({ folder: "/x/small", tasks: [{ id: 1, title: "small" }] }));
  const known = (await readTaskLists(run(h))).files;   // with python3: both whole
  const cut = await readTaskLists(run(h, bin), known);
  expect(cut.cut.map(listCut)).toEqual(["busy-repo's task list can't be read: too big to read whole"]);
  expect(cut.lists.map((l) => [l.slug, l.tasks.length]).sort()).toEqual([["a-busy", 700], ["b-small", 1]]);
  // nothing read before, nothing to name it by: still said
  expect(changedLists("a.json\n{\"fol", new Map(), { truncated: true }).cut.map(listCut)).toEqual(["a's task list can't be read: too big to read whole"]);
  expect(changedLists("", new Map(), { truncated: true }).cut.map(listCut)).toEqual(["Some task lists can't be read: too big to read whole"]);
});

test("a list still coming in parts after the most reads one call makes is named, with what came of it", async () => {
  let calls = 0;
  const endless = async () => {
    calls++;
    return { code: 0, stdout: `a.json\t1:1\n${JSON.stringify({ folder: "/x/endless", tasks: [{ id: calls, "#": `h${calls}` }, { ">": "later" }] })}\n@@shepherdr-task-list@@\n` };
  };
  const got = await readTaskLists(endless);
  expect(calls).toBe(READS_MAX);
  expect(got.cut).toEqual([{ name: "a.json", folder: "/x/endless", why: "cut" }]);
  expect(got.lists[0].tasks.length).toBeGreaterThan(0);
  expect(await readTaskLists(async () => ({ code: 1, stdout: "" }))).toBe(null);
});

// Layer 7, part 2 (docs/specs/layers/7-alerts-then-the-outbox.md): the alert rows have a read budget of their own,
// counted in the read's whole cap: 300 rows at the largest body never push the lists out, and the file keeps every word.
test("the alert rows come within their own budget, beside every list, the file left whole", async () => {
  const { h, dir } = home();
  writeFileSync(join(dir, "busy.json"), JSON.stringify(busy));
  const body = "Слово ".repeat(20_000);   // 120,000 characters, more in bytes
  const needs = Array.from({ length: 300 }, (_, i) => ({ id: `n${i}`, source: "alert", why: `Alert ${i}`, body, at: i,
    ...(i < 200 ? { outcome: { how: "cleared", at: i } } : {}) }));
  const file = JSON.stringify({ v: 1, needs });
  writeFileSync(join(dir, ".need-rows.json"), file);
  sizes.length = 0;
  const got = await readTaskLists(run(h));
  expect(sizes.every((n) => n < CAP)).toBe(true);
  expect(got.lists.map((l) => l.slug)).toEqual(["busy"]);
  expect(got.lists[0].tasks.length).toBe(busy.tasks.length);
  expect(got.needs.length).toBe(300);
  const open = got.needs.filter((r) => !r.outcome);
  expect(open.length).toBe(100);
  // each open row whole, or cut to its first words, marked; the cut ones are the longest; all within the budget
  expect(open.every((r) => r.body === body || (r.cut === 1 && r.body.length <= 4097 && body.startsWith(r.body.slice(0, -1))))).toBe(true);
  expect(open.filter((r) => r.cut).length).toBeGreaterThan(90);
  expect(Buffer.byteLength(JSON.stringify({ v: 1, needs: got.needs }))).toBeLessThanOrEqual(1024 * 1024);
  expect(got.needs.filter((r) => r.outcome).every((r) => r.body === undefined)).toBe(true);
  expect(require("node:fs").readFileSync(join(dir, ".need-rows.json"), "utf8")).toBe(file);
  // a few rows of usual size come whole
  writeFileSync(join(dir, ".need-rows.json"), JSON.stringify({ v: 1, needs: [{ id: "a", source: "alert", why: "Deploy is down", body: "x".repeat(3000) }] }));
  const small = await readTaskLists(run(h));
  expect(small.needs[0].body).toBe("x".repeat(3000));
  expect(small.needs[0].cut).toBeUndefined();
});
