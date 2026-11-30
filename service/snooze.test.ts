import { expect, test } from "bun:test";
import { chmodSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#673: the service's side of Not now (the snoozes, one list for every device, and its length in
// Settings) and of Review again (herdr-task's review-again on #617's person-only path).
const dir = mkdtempSync(join(tmpdir(), "fork-673-"));
const settings = join(dir, "settings.json");
process.env.HERDR_TASK_SETTINGS = settings;
const { GONE_MS, NOT_A_TIME, Snoozes, UNSAVED } = await import("./snooze.ts");
const { AlertLedger } = await import("./alert-ledger.ts");
const { alertsOf, pushChanges } = await import("./push.ts");
const { withAttention } = await import("../web/shared/attention.ts");
const T0 = 1_800_000_000_000;
const src = (p: string) => readFileSync(join(import.meta.dir, p), "utf8");
const { configOf, enrich, setConfig } = await import("./next.ts");
const DAY = 24 * 3_600_000;

test("a snooze is kept, replaced, woken and let go, and survives a restart", () => {
  let now = Date.UTC(2026, 10, 30, 12);
  const file = join(dir, "snoozes.json");
  const s = new Snoozes(file, () => now);
  let changed = 0;
  s.onChange = () => changed++;
  expect(s.add({ key: "review:SHOP-1:5", until: now + DAY, task: "SHOP-1" })).toMatchObject({ snooze: { key: "review:SHOP-1:5", at: now, until: now + DAY } });
  expect((s.add({ key: "review:SHOP-1:5", until: now + 2 * DAY, task: "SHOP-1" }) as any).snooze.until).toBe(now + 2 * DAY);
  expect(s.list()).toHaveLength(1);
  expect(s.add({ key: "review:SHOP-1:5", until: now - 1 })).toEqual({ error: NOT_A_TIME });
  expect(s.list()).toHaveLength(1);
  expect(changed).toBe(2);
  // kept on disk for the next start
  expect(new Snoozes(file, () => now).list()).toEqual(s.list());
  // its time came: the next snapshot lets it go, and says it woke (main.ts: a new alert)
  now += 2 * DAY;
  expect(s.settle({ attention: { at: now, actions: [{ id: "review:SHOP-1:5", owner: "you", kind: "review", what: "x", since: 1, task: "SHOP-1" } as any] }, tasks: [] } as any)).toEqual(["review:SHOP-1:5"]);
  expect(s.list()).toEqual([]);
  // Wake now and Undo
  s.add({ key: "review:SHOP-1:5", until: null });
  expect(s.wake("review:SHOP-1:5")).toEqual({ woke: true });
  expect(s.wake("review:SHOP-1:5")).toEqual({ woke: false });
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual([]);
});

test("#673 round 2: a machine out of reach, or its tasks not read yet, never drops a snooze; its time still wakes it", () => {
  let now = Date.UTC(2026, 10, 30, 12);
  const file = join(dir, "offline.json");
  const s = new Snoozes(file, () => now);
  s.add({ key: "review:SHOP-1:5", until: now + DAY, task: "SHOP-1" });
  const off = { attention: { at: now, actions: [] }, tasks: [{ id: "SHOP-1", on: "mini", state: "ready" }], machines: [{ machine: "mini", name: "Mac mini", status: "off" }] } as any;
  const unread = { attention: { at: now, actions: [] }, tasks: [] } as any;
  for (const snap of [off, unread, off, unread]) {
    s.settle(snap);
    now += GONE_MS;
    s.settle(snap);
    expect(s.list()).toHaveLength(1);
  }
  expect(JSON.parse(readFileSync(file, "utf8"))).toHaveLength(1);
  // its time came: it wakes (and goes), even while its machine is out of reach
  now += DAY;
  expect(s.settle(off)).toEqual(["review:SHOP-1:5"]);
  expect(s.list()).toEqual([]);
});

test("a restart's first snapshots, read before the tasks are, drop no snooze; one gone 10 minutes goes", () => {
  let now = Date.UTC(2026, 10, 30, 12);
  const file = join(dir, "restart.json");
  new Snoozes(file, () => now).add({ key: "review:SHOP-1:5", until: now + DAY, task: "SHOP-1" });
  now += 5 * 60_000;
  const s = new Snoozes(file, () => now);
  // its task read fresh from its machine, its hand-in gone (merged)
  const none = { attention: { at: now, actions: [] }, tasks: [{ id: "SHOP-1", on: "mini", state: "done" }], machines: [{ machine: "mini", name: "Mac mini", status: "on" }] } as any;
  expect(s.settle(none)).toEqual([]);
  now += GONE_MS - 1;
  s.settle(none);
  expect(s.list()).toHaveLength(1);
  // back in the snapshot: its count starts again
  s.settle({ attention: { at: now, actions: [], snoozed: [{ id: "review:SHOP-1:5", owner: "you", kind: "review", what: "x", since: 1 }] }, tasks: [] } as any);
  now += GONE_MS;
  s.settle(none);
  expect(s.list()).toHaveLength(1);
  now += GONE_MS;
  s.settle(none);
  expect(s.list()).toEqual([]);
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual([]);
});

test("a snooze that can't be kept on disk says so, and changes nothing", () => {
  const ro = mkdtempSync(join(tmpdir(), "fork-673-ro-"));
  const s = new Snoozes(join(ro, "snoozes.json"));
  chmodSync(ro, 0o555);
  try {
    if (process.getuid?.() === 0) return; // root writes anyway
    expect(s.add({ key: "review:SHOP-1:5", until: null })).toEqual({ error: UNSAVED });
    expect(s.list()).toEqual([]);
  } finally { chmodSync(ro, 0o755); }
});

test("a card back from a snooze alerts anew, and stays open (not moved on) while it is put off", () => {
  let at = T0;
  const l = new AlertLedger(join(mkdtempSync(join(tmpdir(), "fork-673-l-")), "alerted.json"), () => at);
  const s = new Snoozes(join(dir, "alerts.json"), () => at);
  // main.ts alertNewAnd's order: Needs you with the snoozes, settle (renewing what woke), then the alerts
  const tick = (ready: boolean) => {
    const snap: any = withAttention({ places: [{ id: "sp1", name: "shop", chat: "sp1", shepherdr: "running" }],
      tasks: [{ id: "SHOP-1", name: "Fix login", status: ready ? "ready" : "work", place: "sp1", at: T0, ...(ready ? { needsAt: T0 + 1000 } : {}) }],
      needs: [], settings: [], machines: [], last: {}, read: {}, snoozes: s.list() } as any, at);
    l.renew(s.settle(snap));
    const now = alertsOf(snap);
    const before = l.prior(now);
    const out = before ? pushChanges(before as any, now, 1) : [];
    l.track(snap.attention);
    l.keep(now);
    l.save();
    return out.map((a: any) => a.key);
  };
  expect(tick(false)).toEqual([]);
  at += 1000;
  expect(tick(true)).toEqual(["ready:SHOP-1"]);
  const key = "review:SHOP-1:" + (T0 + 1000);
  expect("snooze" in s.add({ key, until: at + 5 * 60_000, task: "SHOP-1", chat: "SHOP-1/worker" })).toBe(true);
  at += 1000;
  expect(tick(true)).toEqual([]);
  at += 60_000;
  expect(tick(true)).toEqual([]);
  expect(l.outcome(key)).toBeNull(); // still open: no late tap says it moved on
  at += 5 * 60_000;
  expect(tick(true)).toEqual(["ready:SHOP-1"]);
  expect(tick(true)).toEqual([]);
  expect(src("main.ts")).toContain("attend(snap); ledger.renew(snoozes.settle(snap));");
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
  expect(src("model.ts")).toContain("review_again: task.risk_held && typeof task.risk_held === \"object\" ? task.risk_held.again ?? null : null");
  expect(src("../mods/tasks/bin/herdr_task/review_risk.py")).toContain('t["risk_held"] = {"head": head, **held}');
  // Review again runs herdr-task's review-again, as the person (no terminal labels: #617's rule)
  expect(src("actions.ts")).toContain('if (b.act === "review_again") {');
  expect(src("actions.ts")).toContain('await task(["review-again", ref], folder, machine)');
  expect(src("../mods/tasks/bin/herdr_task/cli.py")).toContain('cmd("review-again", ready_card.cmd_review_again');
  expect(src("../web/plugins/tasks/client.tsx")).toContain("attempt({ type: 'task-decide', chat: `${t.id}/worker`, act: 'review_again' })");
  expect(src("voice-data.ts")).toContain('"snooze", "wake",');
  // the snoozes reach Needs you before it is worked out, and are settled after
  expect(src("main.ts")).toContain("snap.snoozes = snoozes.list(); attend(snap); ledger.renew(snoozes.settle(snap));");
});
