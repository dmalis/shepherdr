import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#1149: Later review rounds on Settings › Tasks › Review, for Everything and each repo, kept as
// tasks.review_continue (true, the default, or false): the value shepherdr-task's review_continue.py reads at each review
// round after the first. The person: "let this switch be on default on global", "all projects, just make sure we enable
// it everywhere". Enforced.
const file = join(mkdtempSync(join(tmpdir(), "fork-1149-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");
const { repoApplies } = await import("../web/shared/applies.ts");
const { layersFor } = await import("./applies.ts");
const { GROUP_ROWS, REVIEW_CONTINUE_LABEL, REVIEW_CONTINUE_COST, REVIEW_CONTINUE_RISK } = await import("../web/shared/task-groups.ts");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });
const row = () => repoApplies(layersFor(read(), null, read().repos?.["/r/shop"] ?? {})).find((r) => r.id === "review_continue")!;

test("#1149: on by default everywhere, a repo with its own Review rounds still has it on", () => {
  writeFileSync(file, JSON.stringify({}));
  expect(config().all).toMatchObject({ reviewContinue: true });
  expect(row()).toMatchObject({ label: "Later review rounds", value: "Continue the reviewer", from: "default", when: "round" });
  setConfig("repo:/r/shop", "review_rounds", 2);
  expect(config().repos![0]).toMatchObject({ reviewContinue: true, own: ["review"] });
  expect(row()).toMatchObject({ value: "Continue the reviewer", from: "default" });
});

test("#1149: set and Reset for Everything and a repo, a repo's own wins and shows as its own", () => {
  writeFileSync(file, JSON.stringify({}));
  setConfig("all", "review_continue", false);
  expect(read().everywhere.tasks).toEqual({ review_continue: false });
  expect(config().repos![0]).toMatchObject({ reviewContinue: false, own: [] });
  expect(row()).toMatchObject({ value: "Fresh reviewer", from: "everywhere" });
  setConfig("repo:/r/shop", "review_continue", true);
  expect(read().repos["/r/shop"].tasks).toEqual({ review_continue: true });
  expect(config().repos![0]).toMatchObject({ reviewContinue: true, own: ["review_continue"] });
  expect(row()).toMatchObject({ value: "Continue the reviewer", from: "project" });
  setConfig("repo:/r/shop", "review_continue", null);
  setConfig("all", "review_continue", null);
  expect(config().all).toMatchObject({ reviewContinue: true });
  for (const bad of ["on", 1, "yes"]) expect(() => setConfig("all", "review_continue", bad)).toThrow("Not one of its choices.");
});

test("#1149: the row sits in Review with a line on cost and one on risk, named as shepherdr-task names it", () => {
  expect(GROUP_ROWS.find(([g]) => g === "review")![1].at(-1)).toBe("review_continue");
  expect(REVIEW_CONTINUE_COST).toMatch(/^Costs less/);
  expect(REVIEW_CONTINUE_RISK).toMatch(/^Risks/);
  const rows = readFileSync(join(import.meta.dir, "../web/src/review-rows.tsx"), "utf8");
  expect(rows).toContain("{REVIEW_CONTINUE_COST}");
  expect(rows).toContain("{REVIEW_CONTINUE_RISK}");
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/review_continue.py"), "utf8");
  expect(py).toContain('SETTING = "tasks.review_continue"');
  expect(py).toContain(`LABEL = "${REVIEW_CONTINUE_LABEL}"`);
});

test("#1149: the card shows each round's words as shepherdr-task recorded them (never worked out again here)", () => {
  const model = readFileSync(join(import.meta.dir, "model.ts"), "utf8");
  expect(model).toContain("x.continued_words");
  expect(readFileSync(join(import.meta.dir, "compat.ts"), "utf8")).toContain("reviewContinued");
  expect(readFileSync(join(import.meta.dir, "../web/plugins/tasks/client.tsx"), "utf8")).toContain("{t.reviewContinued}");
});
