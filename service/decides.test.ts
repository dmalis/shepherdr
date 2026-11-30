import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#551: Who decides on Settings › Tasks, for Everything and each repo, kept as tasks.decides
// ("person" or "assistant"), the values shepherdr-task reads (mods/tasks/bin/shepherdr_task/who_decides.py).
const file = join(mkdtempSync(join(tmpdir(), "fork-551-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });

test("#551: Who decides, set and Reset for Everything and a repo, as shepherdr-task reads it", () => {
  writeFileSync(file, JSON.stringify({}));
  expect(config().all).toMatchObject({ decides: "person" });
  setConfig("all", "decides", "assistant");
  expect(read().everywhere.tasks).toEqual({ decides: "assistant" });
  expect(config().all).toMatchObject({ decides: "assistant" });
  expect(config().repos![0]).toMatchObject({ decides: "assistant", own: [] });
  // a repo of its own: the person decides there, whatever Everything says
  setConfig("repo:/r/shop", "decides", "person");
  expect(read().repos["/r/shop"].tasks).toEqual({ decides: "person" });
  expect(config().repos![0]).toMatchObject({ decides: "person", own: ["decides"] });
  setConfig("repo:/r/shop", "decides", null);
  expect(read().repos?.["/r/shop"]?.tasks).toBeUndefined();
  expect(() => setConfig("all", "decides", "nobody")).toThrow("Not one of its choices.");
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/who_decides.py"), "utf8");
  expect(py).toContain(`KEY, LABEL = "decides", "Who decides"`);
});
