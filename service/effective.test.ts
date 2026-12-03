import { expect, test } from "bun:test";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// Layer 3c (docs/specs/layers/3c-effective-settings.md, section 5): with Everywhere's rebuild.effective_settings on,
// the settings page's sources and Reset come from one Python read (shepherdr-task config --table); the reader asks once
// per settings revision, drops a late answer, and keeps its last good answer marked stale, never a guess.
const dir = mkdtempSync(join(tmpdir(), "layer-3c-"));
const file = join(dir, "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf } = await import("./next.ts");
const { reader, sourcesOf, switchOn } = await import("./effective.ts");
const { spawnSync } = await import("./spawn.ts");

const BIN = join(import.meta.dir, "../mods/tasks/bin/shepherdr-task");
const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const shop = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const req = { repos: [{ key: "/r/shop", spaces: [] }], spaces: [] };

/** The real Python read, as the service asks it. */
const python = (body = req) => {
  const p = spawnSync(["python3", BIN, "config", "--table"], { stdin: Buffer.from(JSON.stringify(body)), env: { ...process.env, SHEPHERDR_TASK_SETTINGS: file, SHEPHERDR_TASK_STORE: join(dir, "store") } });
  return JSON.parse(p.stdout.toString().trim().split("\n").pop()!);
};
const save = (d: unknown) => writeFileSync(file, typeof d === "string" ? d : JSON.stringify(d));
const config = (effective?: any) => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [shop], effective });
const tick = () => new Promise((r) => setTimeout(r, 5));

test("the switch is off unless Everywhere turns it on", () => {
  expect(switchOn({})).toBe(false);
  expect(switchOn({ everywhere: { rebuild: { effective_settings: "yes" } } })).toBe(false);
  expect(switchOn({ everywhere: { rebuild: { effective_settings: true } } })).toBe(true);
});

test("each row names its source, from the Python read: Everything's and a repo's", () => {
  save({ everywhere: { tasks: { merge: "checks" } }, machines: { local: { tasks: { must_fix: "blocker" } } }, repos: { "/r/shop": { tasks: { proof: false } } } });
  const c = config({ answer: python() });
  expect(c.all.from).toMatchObject({ merge: "everywhere", must_fix: "default", proof: "default" });
  const r = c.repos![0]!;
  expect(r.from).toMatchObject({ merge: "everywhere", must_fix: "legacy", proof: "project", decides: "default" });
  expect(r.own).toEqual(["proof"]);
  expect(r.older).toEqual(["must_fix"]);
  // the switch off: no sources, the page as before
  expect(config().all.from).toBeUndefined();
});

test("both paths give the same Reset and older rows, except the named fix", () => {
  const files: unknown[] = [
    {},
    { everywhere: { tasks: { merge: "ask", review_rounds: 2 } } },
    { repos: { "/r/shop": { tasks: { merge: "checks", must_fix: "minor", review_rounds: 0 }, worker: { model: "opus" } } } },
    { machines: { local: { tasks: { decides: "assistant" } } }, repos: { "/r/shop": { tasks: { daily_note: false } } } },
  ];
  for (const f of files) {
    save(f);
    const old = config().repos![0]!;
    const now = config({ answer: python() }).repos![0]!;
    expect([...now.own].sort()).toEqual([...old.own].sort());
    expect(now.older ?? []).toEqual(old.older ?? []);
  }
  // the named fix: a repo's "" start note is its own, as its tasks get it (the old path showed Everywhere's)
  save({ everywhere: { tasks: { start_notes: "Read the spec." } }, repos: { "/r/shop": { tasks: { start_notes: "" } } } });
  expect(config().repos![0]!.own).not.toContain("start_notes");
  expect(config({ answer: python() }).repos![0]!.own).toContain("start_notes");
});

test("Reset never offers to delete an older launch command the row doesn't show", () => {
  save({ repos: { "/r/shop": { worker: { argv: ["claude", "--model", "opus"] } } } });
  const now = config({ answer: python() }).repos![0]!;
  expect(now.own).not.toContain("agents.Tasks");
  expect(config().repos![0]!.own).not.toContain("agents.Tasks");   // as the old path
  save({ repos: { "/r/shop": { worker: { argv: ["claude"], model: "opus" } } } });
  expect(config({ answer: python() }).repos![0]!.own).toContain("agents.Tasks");
});

test("Reset on an agent row keeps an older launch command it never showed", async () => {
  const { setConfig } = await import("./next.ts");
  const { readFileSync } = await import("node:fs");
  save({ repos: { "/r/shop": { worker: { argv: ["claude", "--x"], model: "opus" } } } });
  setConfig("repo:/r/shop", "agents.Tasks", null);
  expect(JSON.parse(readFileSync(file, "utf8")).repos["/r/shop"].worker).toEqual({ argv: ["claude", "--x"] });
  // the safe write kept the file before as settings.json.1: gone again, so the next case's file isn't a wipe of it
  const { rmSync } = await import("node:fs");
  for (const f of [`${file}.1`, `${file}.sum`]) rmSync(f, { force: true });
});

test("Reset on an older file's spaces keeps each space's own launch command", async () => {
  const { setConfig } = await import("./next.ts");
  const { readFileSync, rmSync } = await import("node:fs");
  save({ spaces: {
    a: { folder: "/r/shop", name: "a", worker: { argv: ["launcher-a"], model: "opus" }, tasks: { merge: "ask" } },
    b: { folder: "/r/shop", name: "b", worker: { argv: ["launcher-b"], model: "opus" } },
    c: { folder: "/r/shop", name: "c", worker: { model: "opus" } },
  } });
  setConfig("repo:/r/shop", "agents.Tasks", null);
  const s = JSON.parse(readFileSync(file, "utf8")).spaces;
  expect(s.a.worker).toEqual({ argv: ["launcher-a"] });
  expect(s.b.worker).toEqual({ argv: ["launcher-b"] });
  expect(s.c.worker).toBeUndefined();
  expect(s.a.tasks).toEqual({ merge: "ask" });
  for (const f of [`${file}.1`, `${file}.sum`]) rmSync(f, { force: true });
});

test("nothing secret reaches the page: commands, paths and flags only as set", () => {
  save({ everywhere: { tasks: { setup: "TOKEN=hunter2 make", accept_command: "deploy --key hunter2", worktree_root: "/srv/secret-place", claude_flags: ["--key", "hunter2"] },
    worker: { agent: "claude", argv: ["/opt/bin/claude", "--key", "hunter2"] } } });
  const a = python();
  // the new read and the sources it adds; the editor's own setup text (today's LevelConfig.setup) is the old path's
  const c = config({ answer: a });
  const text = JSON.stringify(a) + JSON.stringify([c.all.from, c.repos![0]!.from]);
  expect(text).not.toContain("hunter2");
  expect(text).not.toContain("secret-place");
  expect(text).not.toContain("/opt/bin");
  expect(a.all["tasks.setup"]).toEqual({ value: true, source: "everywhere", kept_from: null, shown: "set" });
});

test("a file that can't be trusted never reaches the page as defaults", () => {
  save({ everywhere: { tasks: { merge: "checks" } }, repos: { "/r/a": { tasks: { proof: false } }, "/r/b": { tasks: { must_fix: "minor" } } } });
  writeFileSync(`${file}.1`, JSON.stringify({ everywhere: { tasks: { merge: "checks" } }, repos: { "/r/a": { tasks: { proof: false } }, "/r/b": { tasks: { must_fix: "minor" } } } }));
  for (const bad of ["{\"everywhere\": {", "{}"]) {
    save(bad);
    const a = python();
    expect(["lost", "unreadable"]).toContain(a.file);
    expect(a.all).toBeUndefined();
  }
});

test("the reader: loading, an answer, a late answer dropped, a failure kept stale, then a retry", async () => {
  save({});
  const answers: ((a: any) => void)[] = [];
  const fails: ((e: Error) => void)[] = [];
  const run = () => new Promise<any>((ok, no) => { answers.push(ok); fails.push(no); });
  let now = 1000;
  let rebuilt = 0;
  const r = reader(run, () => file, () => now);
  const ask = (q = req) => r.now(q, () => rebuilt++);

  expect(ask()).toEqual({ loading: true });   // none yet: no value invented
  answers[0]!({ file: "ok", all: { "tasks.merge": { value: "checks", source: "everywhere", kept_from: null } } });
  await tick();
  expect(rebuilt).toBe(1);
  expect(ask().answer?.all?.["tasks.merge"]?.source).toBe("everywhere");

  // a new revision asks again; one saved while a read runs is read right after it, one read at a time
  save({ everywhere: { tasks: { merge: "decides" } } });
  ask();                                        // read 2 starts
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { merge: "ask" } } }) + " ");
  ask();                                        // no second read while one runs
  expect(answers.length).toBe(2);
  answers[1]!({ file: "ok", all: { "tasks.merge": { value: "decides", source: "everywhere", kept_from: null } } });
  await tick();
  ask();                                        // read 3: the newer revision
  expect(answers.length).toBe(3);
  answers[2]!({ file: "ok", all: { "tasks.merge": { value: "ask", source: "everywhere", kept_from: null } } });
  await tick();
  expect(ask().answer?.all?.["tasks.merge"]?.value).toBe("ask");

  // a failure keeps the last good answer, marked stale with when it was read and why
  save({ everywhere: { tasks: { merge: "checks" } } });
  ask();
  fails[3]!(new Error("shepherdr-task config gave no answer"));
  await tick();
  const s = ask();
  expect(s.answer?.all?.["tasks.merge"]?.value).toBe("ask");
  expect(s.stale).toEqual({ since: 1000, why: "shepherdr-task config gave no answer" });

  // a file that can't be trusted: the same, never defaults
  now += 31_000;                                 // the retry
  ask();
  answers[4]!({ file: "unreadable" });
  await tick();
  expect(ask().answer?.all?.["tasks.merge"]?.value).toBe("ask");
  expect(ask().stale?.why).toBe("the settings file can't be read");
});

test("a first failure with no answer yet says so, with no values", async () => {
  save({ x: 1 });
  let no: (e: Error) => void = () => {};
  const r = reader(() => new Promise((_, n) => { no = n; }), () => file, () => 5);
  r.now(req, () => {});
  no(new Error("settings took too long to read"));
  await tick();
  expect(r.now(req, () => {})).toEqual({ stale: { since: 0, why: "settings took too long to read" } });
});

test("Reviewers' row takes the more specific of review rounds and the reviewers list", () => {
  const t = { "tasks.review_rounds": { value: 2, source: "project", kept_from: null }, "reviewer.agents": { value: [], source: "default", kept_from: null } };
  expect(sourcesOf(t, "project").from.reviewers).toBe("project");
  expect(sourcesOf(t, "project").own.sort()).toEqual(["review"]);
});
