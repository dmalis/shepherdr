import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#1118: Recover stopped tasks on Settings › Tasks, under Working, for Everything and each repo, kept as
// tasks.recover_stopped (true, the default, or false): the value shepherdr-task's tick reads before it starts a task
// its infrastructure stopped again (mods/tasks/bin/shepherdr_task/agent_state.py, start_gate.recover_pass). Enforced.
const file = join(mkdtempSync(join(tmpdir(), "fork-1118-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");
const { repoApplies } = await import("../web/shared/applies.ts");
const { layersFor } = await import("./applies.ts");
const { GROUP_ROWS, RECOVER_LABEL } = await import("../web/shared/task-groups.ts");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });
const row = () => repoApplies(layersFor(read(), null, read().repos?.["/r/shop"] ?? {})).find((r) => r.id === "recover_stopped")!;

test("#1118: on by default, set and Reset for Everything and a repo, a repo's own wins and shows as its own", () => {
  writeFileSync(file, JSON.stringify({}));
  expect(config().all).toMatchObject({ recoverStopped: true });
  expect(row()).toMatchObject({ label: "Recover stopped tasks", value: "On", from: "default", when: "stopped" });
  setConfig("all", "recover_stopped", false);
  expect(read().everywhere.tasks).toEqual({ recover_stopped: false });
  expect(config().repos![0]).toMatchObject({ recoverStopped: false, own: [] });
  expect(row()).toMatchObject({ value: "Off", from: "everywhere" });
  setConfig("repo:/r/shop", "recover_stopped", true);
  expect(read().repos["/r/shop"].tasks).toEqual({ recover_stopped: true });
  expect(config().repos![0]).toMatchObject({ recoverStopped: true, own: ["recover_stopped"] });
  expect(row()).toMatchObject({ value: "On", from: "project" });
  setConfig("repo:/r/shop", "recover_stopped", null);
  setConfig("all", "recover_stopped", null);
  expect(config().all).toMatchObject({ recoverStopped: true });
  for (const bad of ["on", 1, "yes"]) expect(() => setConfig("all", "recover_stopped", bad)).toThrow("Not one of its choices.");
});

test("#1118: Working's last row, in What applies here and Settings › Tasks, named as shepherdr-task names it", () => {
  expect(GROUP_ROWS.find(([g]) => g === "working")![1].slice(-2)).toEqual(["recover_stopped", "limit_carry_on"]);
  const tsx = readFileSync(join(import.meta.dir, "../web/src/settings.tsx"), "utf8");
  const body = tsx.slice(tsx.indexOf("\nfunction TaskRows("));
  expect(body.indexOf("<Tgl label={RECOVER_LABEL}")).toBeGreaterThan(body.indexOf("<Tgl label={BUILD_TO_LAST_LABEL}"));
  expect(body.indexOf("<Tgl label={RECOVER_LABEL}")).toBeLessThan(body.indexOf("{part === 'Review' && <>"));
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/agent_state.py"), "utf8");
  expect(py).toContain('SETTING = "tasks.recover_stopped"');
  expect(py).toContain(`LABEL = "${RECOVER_LABEL}"`);
});
