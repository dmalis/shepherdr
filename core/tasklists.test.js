import { expect, test } from "bun:test";
import { mkdtempSync, mkdirSync, renameSync, writeFileSync, utimesSync, symlinkSync } from "node:fs";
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
});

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

// dmalis/shepherdr#821: a done task keeps a light row in its list, its long texts in the archive beside it, and an
// archived Done task leaves the list into its file there. The service still sees each task whole, and a file is read
// again only once it changed.
test("the service's read puts done and archived tasks back together from the archive", async () => {
  const { h, dir } = home();
  const arch = join(dir, ".archive", "busy");
  mkdirSync(arch, { recursive: true });
  writeFileSync(join(dir, "busy.json"), JSON.stringify({ folder: "/x/busy", archive: [3], tasks: [
    { id: 1, title: "Working", state: "running", prompt: "go" },
    { id: 2, title: "Done", state: "done", summary: "did it", in_archive: true },
  ] }));
  // each file holds its task's whole record as last saved; the list wins over it
  writeFileSync(join(arch, "2.json"), JSON.stringify({ id: 2, title: "Done", state: "done", summary: "older", prompt, reviews: [{ round: 1 }], agents_md: "note" }));
  writeFileSync(join(arch, "3.json"), JSON.stringify({ id: 3, title: "Old", state: "done", archived: 5, prompt: "old brief" }));
  // a leftover the list doesn't name (a removed task whose file couldn't be let go): never read
  writeFileSync(join(arch, "4.json"), JSON.stringify({ id: 4, title: "Removed", state: "done", archived: 5 }));
  const first = await readTaskLists(run(h));
  const [list] = first.lists;
  expect(list.tasks.map((t) => t.id)).toEqual([1, 2, 3]);
  expect(list.tasks[1]).toEqual({ id: 2, title: "Done", state: "done", summary: "did it", prompt, reviews: [{ round: 1 }] });
  expect(list.tasks[2]).toEqual({ id: 3, title: "Old", state: "done", archived: 5, prompt: "old brief" });
  expect(list.archive).toBeUndefined();
  expect(first.cut).toEqual([]);
  // nothing changed: one line
  const same = readChanges(h, first.files);
  expect(same.length).toBeLessThan(100);
  // the archived one changed (its file replaced): only it comes whole
  writeFileSync(join(arch, "3.tmp"), JSON.stringify({ id: 3, title: "Old", state: "done", archived: 5, prompt: "old brief", summary: "later" }));
  renameSync(join(arch, "3.tmp"), join(arch, "3.json"));
  utimesSync(join(arch, "3.json"), new Date(), new Date(Date.now() + 5000));
  utimesSync(arch, new Date(), new Date(Date.now() + 5000));
  const out = readChanges(h, first.files);
  expect(out).not.toContain("Сделай");
  const next = changedLists(out, first.files);
  expect(next.stale).toBe(false);
  expect(next.lists[0].tasks[2].summary).toBe("later");
  expect(next.lists[0].tasks[1]).toBe(list.tasks[1]);
});

test("a done task whose archive file can't be read is shown light and its list named, until the file is back", async () => {
  const { h, dir } = home();
  const arch = join(dir, ".archive", "busy");
  mkdirSync(arch, { recursive: true });
  writeFileSync(join(dir, "busy.json"), JSON.stringify({ folder: "/x/busy", archive: [3], tasks: [
    { id: 2, title: "Done", state: "done", summary: "did it", in_archive: true },
  ] }));
  writeFileSync(join(arch, "3.json"), "{ not json");
  const first = await readTaskLists(run(h));
  expect(first.lists[0].tasks).toEqual([{ id: 2, title: "Done", state: "done", summary: "did it", in_archive: true }]);
  expect(first.cut).toEqual([{ name: "busy.json", folder: "/x/busy", why: "archive" }]);
  expect(listCut(first.cut[0])).toBe("busy's task list: some done tasks can't be read from its archive");
  // the same again (nothing changed on disk): still named
  expect((await readTaskLists(run(h), first.files)).cut.map((c) => c.why)).toEqual(["archive"]);
  writeFileSync(join(arch, "2.json"), JSON.stringify({ id: 2, title: "Done", state: "done", prompt: "back" }));
  writeFileSync(join(arch, "3.json"), JSON.stringify({ id: 3, title: "Old", state: "done", prompt: "old brief" }));
  utimesSync(arch, new Date(), new Date(Date.now() + 5000));
  const back = await readTaskLists(run(h), first.files);
  expect(back.cut).toEqual([]);
  expect(back.lists[0].tasks).toEqual([{ id: 2, title: "Done", state: "done", summary: "did it", prompt: "back" },
    { id: 3, title: "Old", state: "done", prompt: "old brief", archived: 1 }]);
});
