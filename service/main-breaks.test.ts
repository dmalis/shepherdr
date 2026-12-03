import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#730: When main breaks on Settings › Tasks, for Everything and each repo, kept as tasks.main_breaks
// ("hold", the default, or "off"), the values shepherdr-task reads at each merge (mods/tasks/bin/shepherdr_task/main_breaks.py).
const file = join(mkdtempSync(join(tmpdir(), "fork-730-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");
const { repoApplies } = await import("../web/shared/applies.ts");
const { layersFor } = await import("./applies.ts");
const { baseWaitOf, redMergeOf } = await import("../web/shared/main-breaks.ts");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });
const row = () => repoApplies(layersFor(read(), null, read().repos?.["/r/shop"] ?? {})).find((r) => r.id === "main_breaks")!;

test("#730: Hold merges by default, set and Reset for Everything and a repo, its source in What applies here", () => {
  writeFileSync(file, JSON.stringify({}));
  expect(config().all).toMatchObject({ mainBreaks: "hold" });
  expect(config().all.mainBreaksSet).toBeUndefined();
  expect(row()).toMatchObject({ label: "When main breaks", value: "Hold merges", from: "default", when: "merge" });
  setConfig("all", "main_breaks", "off");
  expect(read().everywhere.tasks).toEqual({ main_breaks: "off" });
  expect(config().all).toMatchObject({ mainBreaks: "off", mainBreaksSet: true });
  expect(config().repos![0]).toMatchObject({ mainBreaks: "off", own: [] });
  expect(row()).toMatchObject({ value: "Off", from: "everywhere" });
  // a repo of its own holds, whatever Everything says
  setConfig("repo:/r/shop", "main_breaks", "hold");
  expect(read().repos["/r/shop"].tasks).toEqual({ main_breaks: "hold" });
  expect(config().repos![0]).toMatchObject({ mainBreaks: "hold", own: ["main_breaks"] });
  expect(row()).toMatchObject({ value: "Hold merges", from: "project" });
  setConfig("repo:/r/shop", "main_breaks", null);
  setConfig("all", "main_breaks", null);
  expect(read().repos?.["/r/shop"]?.tasks).toBeUndefined();
  expect(config().all).toMatchObject({ mainBreaks: "hold" });
  expect(() => setConfig("all", "main_breaks", "revert")).toThrow("Not one of its choices.");
});

test("#730: a task's base wait reaches the app only as shepherdr-task keeps it, its link only to GitHub", () => {
  const b = { line: "Waits: main is red since 14:05 (check)", base: "main", state: "red" as const, check: "check", url: "https://github.com/o/r/actions/runs/1", since: 5 };
  expect(baseWaitOf(b)).toEqual(b);
  expect(baseWaitOf({ ...b, url: "javascript:alert(1)" })).toEqual({ line: b.line, base: "main", state: "red", check: "check", since: 5 });
  expect(baseWaitOf({ ...b, state: "fine" })).toBeNull();
  expect(baseWaitOf({ ...b, line: "" })).toBeNull();
  expect(baseWaitOf(null)).toBeNull();
  // #934: the person's Accept it names: a commit and its words, else none
  const accept = { head: "abc1234def", words: "Merges while main is red, on your Accept: its own checks pass" };
  expect(baseWaitOf({ ...b, accept })).toEqual({ ...b, accept });
  expect(baseWaitOf({ ...b, accept: { ...accept, head: "main" } })).toEqual(b);
  expect(baseWaitOf({ ...b, accept: { head: accept.head, words: " " } })).toEqual(b);
  expect(redMergeOf({ ...b, by: "person", accept })).toEqual({ by: "person", base: "main", state: "red", check: "check", url: b.url, since: 5 } as any);
});

test("#730: a merge the hold let through reaches the app as kept, only by the person's Accept, its link only to GitHub", () => {
  const r = { by: "person", base: "main", state: "red", check: "check", url: "https://github.com/o/r/actions/runs/1", since: 5 };
  expect(redMergeOf(r)).toEqual(r as any);
  expect(redMergeOf({ ...r, by: "fix" })).toBeNull();   // only the person's own Accept passes the hold
  expect(redMergeOf({ ...r, url: "javascript:alert(1)" })).toEqual({ by: "person", base: "main", state: "red", check: "check", since: 5 });
  expect(redMergeOf({ ...r, by: "agent" })).toBeNull();
  expect(redMergeOf({ ...r, state: "fine" })).toBeNull();
  expect(redMergeOf(null)).toBeNull();
});
