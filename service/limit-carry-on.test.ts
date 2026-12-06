import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#1148: After a plan limit: carry on by itself on Settings › Tasks, under Working, for Everything and each repo, kept as
// tasks.limit_carry_on (true, the default, or false): the value shepherdr-task's tick reads before it starts a task
// its agent's plan limit stopped again (provider_stop.py, start_gate.carry_on_pass). Enforced.
const file = join(mkdtempSync(join(tmpdir(), "fork-1148-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");
const { repoApplies } = await import("../web/shared/applies.ts");
const { layersFor } = await import("./applies.ts");
const { GROUP_ROWS, LIMIT_LABEL } = await import("../web/shared/task-groups.ts");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });
const row = () => repoApplies(layersFor(read(), null, read().repos?.["/r/shop"] ?? {})).find((r) => r.id === "limit_carry_on")!;

test("#1148: on by default, set and Reset for Everything and a repo, a repo's own wins and shows as its own", () => {
  writeFileSync(file, JSON.stringify({}));
  expect(config().all).toMatchObject({ limitCarryOn: true });
  expect(row()).toMatchObject({ label: "After a plan limit: carry on by itself", value: "On", from: "default", when: "limit" });
  setConfig("all", "limit_carry_on", false);
  expect(read().everywhere.tasks).toEqual({ limit_carry_on: false });
  expect(config().repos![0]).toMatchObject({ limitCarryOn: false, own: [] });
  expect(row()).toMatchObject({ value: "Off", from: "everywhere" });
  setConfig("repo:/r/shop", "limit_carry_on", true);
  expect(read().repos["/r/shop"].tasks).toEqual({ limit_carry_on: true });
  expect(config().repos![0]).toMatchObject({ limitCarryOn: true, own: ["limit_carry_on"] });
  expect(row()).toMatchObject({ value: "On", from: "project" });
  setConfig("repo:/r/shop", "limit_carry_on", null);
  setConfig("all", "limit_carry_on", null);
  expect(config().all).toMatchObject({ limitCarryOn: true });
  for (const bad of ["on", 1, "yes"]) expect(() => setConfig("all", "limit_carry_on", bad)).toThrow("Not one of its choices.");
});

test("#1148: Working's last row, in What applies here and Settings › Tasks, named as shepherdr-task names it", () => {
  expect(GROUP_ROWS.find(([g]) => g === "working")![1].at(-1)).toBe("limit_carry_on");
  const tsx = readFileSync(join(import.meta.dir, "../web/src/settings.tsx"), "utf8");
  const body = tsx.slice(tsx.indexOf("\nfunction TaskRows("));
  expect(body.indexOf("<Tgl label={LIMIT_LABEL}")).toBeGreaterThan(body.indexOf("<Tgl label={RECOVER_LABEL}"));
  expect(body.indexOf("<Tgl label={LIMIT_LABEL}")).toBeLessThan(body.indexOf("{part === 'Review' && <>"));
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/provider_stop.py"), "utf8");
  expect(py).toContain('SETTING = "tasks.limit_carry_on"');
  expect(py).toContain(`LABEL = "${LIMIT_LABEL}"`);
});
