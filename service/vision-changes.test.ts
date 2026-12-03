import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#616: Changes to the vision file on Settings › Tasks, for Everything and each repo, kept as
// tasks.vision_changes ("accept" or "merge"), the values shepherdr-task enforces (mods/tasks/bin/shepherdr_task/vision_hold.py).
const file = join(mkdtempSync(join(tmpdir(), "fork-616-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");
const { repoApplies } = await import("../web/shared/applies.ts");
const { layersFor } = await import("./applies.ts");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });
const row = () => repoApplies(layersFor(read(), null, read().repos?.["/r/shop"] ?? {})).find((r) => r.id === "vision_changes")!;

test("#616: set and Reset for Everything and a repo, its source in What applies here", () => {
  writeFileSync(file, JSON.stringify({}));
  // #603: Like any other change (Prototype's) is Shepherdr's default
  expect(config().all).toMatchObject({ visionChanges: "merge" });
  expect(row()).toMatchObject({ label: "Changes to the vision file", value: "Like any other change", from: "default", when: "ready" });
  setConfig("all", "vision_changes", "accept");
  expect(read().everywhere.tasks).toEqual({ vision_changes: "accept" });
  expect(config().all).toMatchObject({ visionChanges: "accept" });
  expect(config().repos![0]).toMatchObject({ visionChanges: "accept", own: [] });
  expect(row()).toMatchObject({ value: "Wait for my Accept", from: "everywhere" });
  // a repo of its own: its changes follow Merge, whatever Everything says
  setConfig("repo:/r/shop", "vision_changes", "merge");
  expect(read().repos["/r/shop"].tasks).toEqual({ vision_changes: "merge" });
  expect(config().repos![0]).toMatchObject({ visionChanges: "merge", own: ["vision_changes"] });
  expect(row()).toMatchObject({ value: "Like any other change", from: "project" });
  setConfig("repo:/r/shop", "vision_changes", null);
  expect(read().repos?.["/r/shop"]?.tasks).toBeUndefined();
  expect(row()).toMatchObject({ value: "Wait for my Accept", from: "everywhere" });
  setConfig("all", "vision_changes", null);
  // review round 1: Everything set by hand to the default's value keeps its source, and its row its Reset
  setConfig("all", "vision_changes", "merge");
  expect(config().all).toMatchObject({ visionChanges: "merge", visionChangesSet: true });
  expect(config().repos![0].visionChangesSet).toBeUndefined();
  expect(row()).toMatchObject({ value: "Like any other change", from: "everywhere" });
  setConfig("all", "vision_changes", null);
  expect(config().all.visionChangesSet).toBeUndefined();
  expect(() => setConfig("all", "vision_changes", "sometimes")).toThrow("Not one of its choices.");
});

test("#616: with the vision off, What applies here says nothing is held, and the switch can't be set", () => {
  writeFileSync(file, JSON.stringify({ repos: { "/r/shop": { tasks: { vision: false } } } }));
  expect(row().note).toBe("Project vision is off here, so nothing is held");
  writeFileSync(file, JSON.stringify({ everywhere: { plugins_off: ["vision"] } }));
  expect(row().note).toBe("Project vision is off here, so nothing is held");
  expect(() => setConfig("all", "vision_changes", "merge")).toThrow("switched off");
});

test("#616: a held task's own words reach What applies here, an unreadable change's too", async () => {
  const { taskFacts } = await import("./applies.ts");
  const facts = (why: unknown) => taskFacts({ id: "x", vision_held: { head: "a", why } }).holds;
  expect(facts("Waits for your Accept: Herdr couldn't read whether it changes the project's vision file."))
    .toEqual({ vision: "Waits for your Accept: Herdr couldn't read whether it changes the project's vision file" });
  expect(facts(undefined)).toEqual({ vision: "Waits for your Accept: it changes the project’s vision file" });
});

test("#616 seam: the key, values and words shepherdr-task uses", () => {
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/vision_hold.py"), "utf8");
  expect(py).toContain(`KEY, LABEL = "vision_changes", "Vision changes"`);
  expect(py).toContain(`DEFAULT = "merge"`);   // #603: Prototype's
  expect(py).toContain(`WHY = "Waits for your Accept: it changes the project's vision file"`);
  const settings = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/settings.py"), "utf8");
  expect(settings).toMatch(/"vision_changes": "merge",/);   // #603
});

// Codex's check: the Accept is for one exact pair. The card shows the pair shepherdr-task holds (vision_held), and its click
// sends it to `shepherdr-task accept --head --base`, which merges only while GitHub still shows that pair
test("#616: the held pair reaches the card, and its Accept sends it", async () => {
  const { enrich } = await import("./next.ts");
  const { visionPairArgs, visionPairWords } = await import("../web/shared/vision-changes.ts");
  const head = "b".repeat(40), base = "c".repeat(40), why = "Waits for your Accept: it changes the project's vision file."
  const row = (id: number, x: any) => ({ ref: `APP-${id}`, id, title: "", folder: "/srv/app", machine: null, section: "ready", worktree: "/wt", x })
  const t = (id: number, status: string) => ({ id: `APP-${id}`, name: "", place: "sp1", status, state: status, on: "mini", created: "", age: "" })
  const rows = [row(1, { waits_why: why, vision_held: { head, base } }), row(2, { waits_why: why, vision_held: { head: "b1", base } }), row(3, { vision_held: { head, base } })]
  const snap: any = { places: [{ id: "sp1", chat: "p:sp1", name: "app", machine: "mini" }], tasks: [t(1, "ready"), t(2, "ready"), t(3, "work")], machines: [] }
  const out: any = enrich(snap, { spaces: [{ id: "sp1", folder: "/srv/app", machine: null }], rows, archived: [], asked: () => null, reportOf: () => null, config: { plans: [], all: { agents: { Tasks: { agent: "claude" } } } } } as any)
  const by = (id: string) => out.tasks.find((x: any) => x.id === id)
  expect(by("APP-1").visionHeld).toEqual({ head, base })
  expect(by("APP-2").visionHeld).toBeUndefined() // not a whole commit: no pair, no flags
  expect(by("APP-3").visionHeld).toBeUndefined() // back at work
  expect(visionPairWords({ head, base })).toBe("Accept merges commit bbbbbbb against base ccccccc, only while GitHub still shows both.")
  expect(visionPairArgs({ head, base })).toEqual(["--head", head, "--base", base])
  expect(visionPairArgs({ head })).toEqual([])
  expect(visionPairArgs({ head: "--folder", base })).toEqual([])
  expect(visionPairArgs(null)).toEqual([])
});

// dmalis/shepherdr#882: the one approval record reaches a Ready card (its words, its Accept), and the Accept sends it
// to `shepherdr-task accept --commit --into`, which accepts nothing when it isn't the task's record now
test("#882: the record reaches a Ready card only, and its Accept sends it", async () => {
  const { enrich } = await import("./next.ts");
  const { act } = await import("./actions.ts");
  const { Compat } = await import("./compat.ts");
  const { spyOn } = await import("bun:test");
  const head = "d".repeat(40);
  const row = (id: number, x: any) => ({ ref: `APP-${id}`, id, title: "", folder: "/srv/app", machine: null, section: "ready", worktree: "/wt", x });
  const t = (id: number, status: string) => ({ id: `APP-${id}`, name: "", place: "sp1", status, state: status, on: "mini", created: "", age: "" });
  const rows = [row(1, { landing_card: { head, into: "staging" } }), row(2, { landing_card: { head: "d1", into: "main" } }), row(3, { landing_card: { head, into: "main" } })];
  const snap: any = { places: [{ id: "sp1", chat: "p:sp1", name: "app", machine: "mini" }], tasks: [t(1, "ready"), t(2, "ready"), t(3, "work")], machines: [] };
  const out: any = enrich(snap, { spaces: [{ id: "sp1", folder: "/srv/app", machine: null }], rows, archived: [], asked: () => null, reportOf: () => null, config: { plans: [], all: { agents: { Tasks: { agent: "claude" } } } } } as any);
  const by = (id: string) => out.tasks.find((x: any) => x.id === id);
  expect(by("APP-1").card).toEqual({ head, into: "staging" });
  expect(by("APP-2").card).toBeUndefined(); // not a whole commit: no record, no flags
  expect(by("APP-3").card).toEqual({ head, into: "main" }); // kept while it can merge (an On hold card sends it too)
  const c = new Compat() as any;
  c.taskOf = (id: string) => (id === "APP-1" ? { ref: "APP-1", folder: "/srv/app", machine: null } : null);
  const ran: string[][] = [];
  const spy = spyOn(Bun, "spawn").mockImplementation(((argv: string[]) => {
    ran.push(argv);
    return { stdout: new Blob(["{}"]).stream(), stderr: new Blob([]).stream(), exited: Promise.resolve(0) } as any;
  }) as any);
  try {
    await act({ terminals: new Map() } as any, { type: "accept", task: "APP-1", commit: head, into: "staging" }, c);
  } finally { spy.mockRestore(); }
  const r = ran.find((a) => a[0] === "shepherdr-task")!;
  expect(r.slice(1, 3)).toEqual(["accept", "APP-1"]);
  expect(r.join(" ")).toContain(`--card --commit ${head} --into staging`);
});
