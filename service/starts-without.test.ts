import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#1147: what a role's agent starts without, on Settings: Task agents start without (Tasks › Starting)
// and Command output in context (Tasks › Working), Everything's or a repo's, and Chats start without (Agents),
// Everything's or a space's: the values shepherdr-task's starts_without.py reads at each start.
const file = join(mkdtempSync(join(tmpdir(), "fork-1147-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });
const space = { id: "s1", name: "shop", machine: null, folder: "/r/shop" } as any;

test("#1147: the defaults come from the declaration, a task's list set and reset for Everything and a repo", () => {
  writeFileSync(file, JSON.stringify({}));
  expect(config().all.startsWithout).toContain("name-only:loop");
  expect(config().all.commandOutput).toBe(12000);
  setConfig("all", "starts_without", "mcp:sentry, skill: docx\nplugin:shop@market");
  expect(read().everywhere.tasks.starts_without).toEqual(["mcp:sentry", "skill:docx", "plugin:shop@market"]);
  expect(config().repos![0]).toMatchObject({ startsWithout: ["mcp:sentry", "skill:docx", "plugin:shop@market"], own: [] });
  setConfig("repo:/r/shop", "starts_without", []);
  expect(config().repos![0]).toMatchObject({ startsWithout: [], own: ["starts_without"] });
  setConfig("repo:/r/shop", "starts_without", null);
  setConfig("all", "starts_without", null);
  expect(config().all.startsWithout).toContain("name-only:loop");
});

test("#1147: a wrong entry names itself and saves nothing; a hand-edited one is left out of the page", () => {
  writeFileSync(file, JSON.stringify({}));
  expect(() => setConfig("all", "starts_without", "loop")).toThrow("“loop” isn’t name-only:<skill>");
  expect(() => setConfig("all", "starts_without", "plugin:shop")).toThrow("needs the plugin’s marketplace");
  expect(() => setConfig("all", "starts_without", 7)).toThrow("Not a list of entries.");
  expect(read().everywhere).toBeUndefined();
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { starts_without: ["mcp:sentry", "oops", 5] } } }));
  expect(config().all.startsWithout).toEqual(["mcp:sentry"]);
});

test("#1147: command output is one of its choices, 0 for Claude Code's own", () => {
  writeFileSync(file, JSON.stringify({}));
  setConfig("all", "command_output", 30000);
  expect(read().everywhere.tasks.command_output).toBe(30000);
  setConfig("repo:/r/shop", "command_output", 0);
  expect(config().repos![0]).toMatchObject({ commandOutput: 0, own: ["command_output"] });
  for (const bad of ["lots", 5, true]) expect(() => setConfig("all", "command_output", bad)).toThrow("Not one of its choices.");
});

test("#1147: Chats start without is Everywhere's or a space's own, a space equal to Everywhere's follows again", () => {
  writeFileSync(file, JSON.stringify({}));
  expect(config().chatsStartWithout!.all).toContain("name-only:ship");
  setConfig("all", "agents.chats_start_without", "mcp:asana");
  expect(read().everywhere.agents).toEqual({ chats_start_without: ["mcp:asana"] });
  setConfig("s1", "agents.chats_start_without", "mcp:sentry", space);
  expect(read().spaces.s1.agents).toEqual({ chats_start_without: ["mcp:sentry"] });
  expect(config().chatsStartWithout).toEqual({ all: ["mcp:asana"], spaces: { s1: ["mcp:sentry"] } });
  setConfig("s1", "agents.chats_start_without", ["mcp:asana"], space);
  expect(read().spaces.s1.agents).toBeUndefined();
  expect(() => setConfig("repo:/r/shop", "agents.chats_start_without", [])).toThrow("for one space");
});

test("#1147: the rows are in Settings, Starting's after the vision row, Working's output after Build to last", () => {
  const tsx = readFileSync(join(import.meta.dir, "../web/src/settings.tsx"), "utf8");
  const body = tsx.slice(tsx.indexOf("\nfunction TaskRows("));
  expect(body.indexOf("<StartsWithoutRow")).toBeGreaterThan(body.indexOf("<VisionRow"));
  expect(body.indexOf("<CommandOutputRow")).toBeGreaterThan(body.indexOf("<Tgl label={BUILD_TO_LAST_LABEL}"));
  expect(tsx).toContain("<ChatsStartWithoutRow");
});
