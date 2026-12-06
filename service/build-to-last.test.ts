import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#794: Build to last on Settings › Tasks, under Working, for Everything and each repo, kept as
// tasks.build_to_last (true, the default, or false): the value shepherdr-task reads for the brief, each review round and
// the Assistant's note (mods/tasks/bin/shepherdr_task/build_to_last.py). Advice: its words only reach agents' prompts.
const file = join(mkdtempSync(join(tmpdir(), "fork-794-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");
const { repoApplies } = await import("../web/shared/applies.ts");
const { layersFor } = await import("./applies.ts");
const { GROUP_ROWS } = await import("../web/shared/task-groups.ts");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });
const row = () => repoApplies(layersFor(read(), null, read().repos?.["/r/shop"] ?? {})).find((r) => r.id === "build_to_last")!;

test("#794: on by default, set and Reset for Everything and a repo, a repo's own wins and shows as its own", () => {
  writeFileSync(file, JSON.stringify({}));
  expect(config().all).toMatchObject({ buildToLast: true });
  expect(config().repos![0]).toMatchObject({ buildToLast: true, own: [] });
  expect(row()).toMatchObject({ label: "Build to last", value: "On", from: "default", when: "brief" });
  setConfig("all", "build_to_last", false);
  expect(read().everywhere.tasks).toEqual({ build_to_last: false });
  expect(config().all).toMatchObject({ buildToLast: false });
  expect(config().repos![0]).toMatchObject({ buildToLast: false, own: [] });
  expect(row()).toMatchObject({ value: "Off", from: "everywhere" });
  // a repo of its own: on, whatever Everything says
  setConfig("repo:/r/shop", "build_to_last", true);
  expect(read().repos["/r/shop"].tasks).toEqual({ build_to_last: true });
  expect(config().repos![0]).toMatchObject({ buildToLast: true, own: ["build_to_last"] });
  expect(row()).toMatchObject({ value: "On", from: "project" });
  setConfig("repo:/r/shop", "build_to_last", null);
  setConfig("all", "build_to_last", null);
  expect(read().repos?.["/r/shop"]?.tasks).toBeUndefined();
  expect(config().all).toMatchObject({ buildToLast: true });
  for (const bad of ["on", 1, "yes"]) expect(() => setConfig("all", "build_to_last", bad)).toThrow("Not one of its choices.");
});

test("#794: a Working row after Proof, shown as advice, in What applies here and Settings › Tasks", () => {
  expect(GROUP_ROWS.find(([g]) => g === "working")![1].slice(0, 3)).toEqual(["decides", "proof", "build_to_last"]);
  const tsx = readFileSync(join(import.meta.dir, "../web/src/settings.tsx"), "utf8");
  const body = tsx.slice(tsx.indexOf("\nfunction TaskRows("));
  expect(body.indexOf("<Tgl label={BUILD_TO_LAST_LABEL}")).toBeGreaterThan(body.indexOf('<Tgl label="Proof"'));
  expect(body.indexOf("<Tgl label={BUILD_TO_LAST_LABEL}")).toBeLessThan(body.indexOf("{part === 'Review' && <>"));
  expect(body).toContain("<small>{BUILD_TO_LAST_HINT} {BUILD_TO_LAST_ADVICE}</small>");
});

test("#794: the hint says it is advice, and names no skill", async () => {
  const { BUILD_TO_LAST_ADVICE, BUILD_TO_LAST_HINT } = await import("../web/shared/task-groups.ts");
  expect(BUILD_TO_LAST_ADVICE).toBe("Advice: agents read it in their prompts; Shepherdr doesn’t check it was followed.");
  expect(`${BUILD_TO_LAST_HINT} ${BUILD_TO_LAST_ADVICE}`).not.toMatch(/skill/i);
  // shepherdr-task reads the same key and default
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/build_to_last.py"), "utf8");
  expect(py).toContain('KEY, LABEL = "build_to_last", "Build to last"');
  expect(py).toContain("DEFAULT = True");
});
