import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#673: the service's side of Not now (the snoozes, one list for every device, and its length in
// Settings) and of Review again (herdr-task's review-again on #617's person-only path).
const dir = mkdtempSync(join(tmpdir(), "fork-673-"));
const settings = join(dir, "settings.json");
process.env.HERDR_TASK_SETTINGS = settings;
const { Snoozes } = await import("./snooze.ts");
const { configOf, enrich, setConfig } = await import("./next.ts");
const DAY = 24 * 3_600_000;

test("a snooze is kept, replaced, woken and let go, and survives a restart", () => {
  let now = Date.UTC(2026, 10, 30, 12);
  const file = join(dir, "snoozes.json");
  const s = new Snoozes(file, () => now);
  let changed = 0;
  s.onChange = () => changed++;
  expect(s.add({ key: "review:SHOP-1:5", until: now + DAY, task: "SHOP-1" })).toMatchObject({ key: "review:SHOP-1:5", at: now, until: now + DAY });
  expect(s.add({ key: "review:SHOP-1:5", until: now + 2 * DAY, task: "SHOP-1" })!.until).toBe(now + 2 * DAY);
  expect(s.list()).toHaveLength(1);
  expect(s.add({ key: "review:SHOP-1:5", until: now - 1 })).toBeNull();
  expect(changed).toBe(2);
  // kept on disk for the next start
  expect(new Snoozes(file, () => now).list()).toEqual(s.list());
  // its time came: the next snapshot lets it go
  now += 2 * DAY;
  s.settle({ attention: { at: now, actions: [{ id: "review:SHOP-1:5", owner: "you", kind: "review", what: "x", since: 1, task: "SHOP-1" } as any] }, tasks: [] } as any);
  expect(s.list()).toEqual([]);
  // Wake now and Undo
  s.add({ key: "review:SHOP-1:5", until: null });
  expect(s.wake("review:SHOP-1:5")).toBe(true);
  expect(s.wake("review:SHOP-1:5")).toBe(false);
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual([]);
});

test("Not now's length: Settings › General, one of its presets, a day unless set", () => {
  writeFileSync(settings, JSON.stringify({}));
  const config = () => configOf({ defaults: {} as any, spaces: [], secrets: [], plans: [], repos: [] });
  expect(config().snoozeFor).toBe(DAY);
  setConfig("all", "snooze.for", 3_600_000);
  expect(JSON.parse(readFileSync(settings, "utf8")).everywhere.snooze_for).toBe(3_600_000);
  expect(config().snoozeFor).toBe(3_600_000);
  expect(() => setConfig("all", "snooze.for", 5)).toThrow("Not one of its choices.");
  setConfig("all", "snooze.for", null);
  expect(JSON.parse(readFileSync(settings, "utf8")).everywhere?.snooze_for).toBeUndefined();
});

test("Review again reaches a Ready card only when its review didn't clear it", () => {
  const spaces = [{ id: "sp1", folder: "/srv/app", machine: null }];
  const row = (id: number, x: any) => ({ ref: `APP-${id}`, id, title: "", folder: "/srv/app", machine: null, section: "ready", worktree: "/wt", x });
  const t = (id: number, status: string) => ({ id: `APP-${id}`, name: "", place: "sp1", status, state: status, on: "mini", created: "", age: "" });
  const why = "Not reviewed: its reviewer stopped with an error on abc1234.";
  const rows = [row(1, { waits_why: why, review_again: "unreviewed" }), row(2, { waits_why: "Reviewed twice, 1 must-fix still open: x.", review_again: "must_fix" }), row(3, { waits_why: why, review_again: "unreviewed" }), row(4, { waits_why: why, review_again: "other" })];
  const snap: any = { places: [{ id: "sp1", chat: "p:sp1", name: "app", machine: "mini" }], tasks: [t(1, "ready"), t(2, "ready"), t(3, "work"), t(4, "ready")], machines: [] };
  const f: any = { spaces, rows, archived: [], asked: () => null, reportOf: () => null, config: { plans: [], all: { agents: { Tasks: { agent: "claude" } } } } };
  const by = (id: string) => (enrich(snap, f) as any).tasks.find((x: any) => x.id === id);
  expect(by("APP-1")).toMatchObject({ reviewAgain: "unreviewed", waitsWhy: why });
  expect(by("APP-2")).toMatchObject({ reviewAgain: "must_fix" });
  expect(by("APP-3").reviewAgain).toBeUndefined(); // back at work
  expect(by("APP-4").reviewAgain).toBeUndefined();
});

test("the seams: herdr-task's record, the person's own path, and the writes a voice call may make", () => {
  const src = (p: string) => readFileSync(join(import.meta.dir, p), "utf8");
  expect(src("model.ts")).toContain("review_again: task.risk_held && typeof task.risk_held === \"object\" ? task.risk_held.again ?? null : null");
  expect(src("../mods/tasks/bin/herdr_task/review_risk.py")).toContain('t["risk_held"] = {"head": head, **held}');
  // Review again runs herdr-task's review-again, as the person (no terminal labels: #617's rule)
  expect(src("actions.ts")).toContain('if (b.act === "review_again") {');
  expect(src("actions.ts")).toContain('await task(["review-again", ref], folder, machine)');
  expect(src("../mods/tasks/bin/herdr_task/cli.py")).toContain('cmd("review-again", ready_card.cmd_review_again');
  expect(src("../web/plugins/tasks/client.tsx")).toContain("attempt({ type: 'task-decide', chat: `${t.id}/worker`, act: 'review_again' })");
  expect(src("voice-data.ts")).toContain('"snooze", "wake",');
  // the snoozes reach Needs you before it is worked out, and are settled after
  expect(src("main.ts")).toContain("snap.snoozes = snoozes.list(); attend(snap); snoozes.settle(snap);");
});
