import { expect, test } from "bun:test";
import { mkdtempSync, writeFileSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// a throwaway settings file
const file = join(mkdtempSync(join(tmpdir(), "shep-plugins-")), "shepherdr.json");
writeFileSync(file, JSON.stringify({ everywhere: { plugins_off: ["voice"] } }));
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { offPlugins: all, setConfig } = await import("./next.ts");
// only the two this test switches (other plugins off by default, like the Diff viewer, stay out of it)
const offPlugins = () => all().filter((id) => id === "files" || id === "voice");

test("a plugin that is off by default stays off until switched on, and off again when switched off", () => {
  expect(offPlugins().sort()).toEqual(["files", "voice"]);
  setConfig("all", "plugin.files", true);
  expect(offPlugins()).toEqual(["voice"]);
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere).toEqual({ plugins_off: ["voice"], plugins_on: ["files"] });
  setConfig("all", "plugin.files", false);
  setConfig("all", "plugin.voice", true);
  expect(offPlugins()).toEqual(["files"]);
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere).toEqual({ plugins_off: ["files"] });
  // a plugin on by default never lands in plugins_on
  setConfig("all", "plugin.voice", true);
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere.plugins_on).toBeUndefined();
});

// layer 10c part 2 (the developer's ask, 2026-12-03): every switch read from plugins_on is declared in PLUGINS, so a
// toggle of another plugin no longer drops it, and the snapshot's `off` names it while it is off
test("a layer's switch switched on stays on when another plugin is toggled, and `off` names it only while off", () => {
  // settlement on: the toggle saves through its boundary, this tree's shepherdr-task (a store of its own)
  const was = { task: process.env.SHEPHERDR_HERDR_TASK, store: process.env.SHEPHERDR_TASK_STORE };
  process.env.SHEPHERDR_HERDR_TASK = join(import.meta.dir, "..", "mods", "tasks", "bin", "shepherdr-task");
  process.env.SHEPHERDR_TASK_STORE = mkdtempSync(join(tmpdir(), "shep-plugins-store-"));
  try {
  writeFileSync(file, JSON.stringify({ everywhere: { plugins_on: ["settlement", "task-owner"] } }));
  for (const id of ["settlement", "task-owner"]) expect([id, all().includes(id)]).toEqual([id, false]);
  setConfig("all", "plugin.voice", false);
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere.plugins_on.sort()).toEqual(["settlement", "task-owner"]);
  writeFileSync(file, JSON.stringify({ everywhere: {} }));
  for (const id of ["settlement", "task-owner"]) expect([id, all().includes(id)]).toEqual([id, true]);
  } finally {
    for (const [k, v] of [["SHEPHERDR_HERDR_TASK", was.task], ["SHEPHERDR_TASK_STORE", was.store]] as const) if (v === undefined) delete process.env[k]; else process.env[k] = v;
  }
});

test("a hidden layer switch is not listed in Settings › Plugins and isn't switched from there", () => {
  expect(() => setConfig("all", "plugin.task-owner", true)).toThrow("switch-on step");
});

// #1140: the task archive is opened: on by default, listed in Settings › Plugins, and off only when switched off there
test("the task archive is on by default, listed in Settings › Plugins, and switched off there", () => {
  writeFileSync(file, JSON.stringify({ everywhere: {} }));
  expect(all().includes("task-archive")).toBe(false);
  setConfig("all", "plugin.task-archive", false);
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere.plugins_off).toEqual(["task-archive"]);
  expect(all().includes("task-archive")).toBe(true);
  setConfig("all", "plugin.task-archive", true);
  expect(all().includes("task-archive")).toBe(false);
});
