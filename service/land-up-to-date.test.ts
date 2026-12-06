import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#1154: Land only up to date on Settings › Merge and landing, for Everything and each repo, kept as
// tasks.land_up_to_date (true, the default, or false): the value shepherdr-task's merge gate reads before a task lands
// (mods/tasks/bin/shepherdr_task/land_line.py, `on`). Enforced. Layer 8 built the switch; it was never on a page.
const file = join(mkdtempSync(join(tmpdir(), "fork-1154-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");
const { repoApplies } = await import("../web/shared/applies.ts");
const { layersFor } = await import("./applies.ts");
const { GROUP_ROWS, LAND_UP_TO_DATE_LABEL } = await import("../web/shared/task-groups.ts");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });
const row = () => repoApplies(layersFor(read(), null, read().repos?.["/r/shop"] ?? {})).find((r) => r.id === "land_up_to_date")!;

test("#1154: on by default, set and Reset for Everything and a repo, a repo's own wins and shows as its own", () => {
  writeFileSync(file, JSON.stringify({}));
  expect(config().all).toMatchObject({ landUpToDate: true });
  expect(row()).toMatchObject({ label: "Land only up to date", value: "On", from: "default", when: "merge" });
  setConfig("all", "land_up_to_date", false);
  expect(read().everywhere.tasks).toEqual({ land_up_to_date: false });
  expect(config().repos![0]).toMatchObject({ landUpToDate: false, own: [] });
  expect(row()).toMatchObject({ value: "Off", from: "everywhere" });
  setConfig("repo:/r/shop", "land_up_to_date", true);
  expect(read().repos["/r/shop"].tasks).toEqual({ land_up_to_date: true });
  expect(config().repos![0]).toMatchObject({ landUpToDate: true, own: ["land_up_to_date"] });
  expect(row()).toMatchObject({ value: "On", from: "project" });
  setConfig("repo:/r/shop", "land_up_to_date", null);
  setConfig("all", "land_up_to_date", null);
  expect(config().all).toMatchObject({ landUpToDate: true });
  for (const bad of ["on", 1, "yes"]) expect(() => setConfig("all", "land_up_to_date", bad)).toThrow("Not one of its choices.");
});

test("#1154: Merge and landing's row after When main breaks, in What applies here and Settings, named as the declaration names it", () => {
  const rows = GROUP_ROWS.find(([g]) => g === "landing")![1];
  expect(rows.indexOf("land_up_to_date")).toBe(rows.indexOf("main_breaks") + 1);
  const tsx = readFileSync(join(import.meta.dir, "../web/src/settings.tsx"), "utf8");
  const body = tsx.slice(tsx.indexOf("\nfunction TaskRows("));
  expect(body).toContain("<Tgl label={LAND_UP_TO_DATE_LABEL}");
  expect(body.indexOf("<Tgl label={LAND_UP_TO_DATE_LABEL}")).toBeGreaterThan(body.indexOf("<MainBreaksRow"));
  expect(body.indexOf("<Tgl label={LAND_UP_TO_DATE_LABEL}")).toBeLessThan(body.indexOf("<AskFirstRow"));
  const schema = JSON.parse(readFileSync(join(import.meta.dir, "../web/shared/settings-schema.json"), "utf8"));
  expect(schema.settings.find((s: any) => s.key === "tasks.land_up_to_date").label).toBe(LAND_UP_TO_DATE_LABEL);
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/land_line.py"), "utf8");
  expect(py).toContain('SETTING = "tasks.land_up_to_date"');
});
