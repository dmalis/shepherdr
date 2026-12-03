// Layer 10b, the authority keys' boundary from the service's side (docs/specs/layers/10-authority-fan-out-and-wakeups.md,
// "Part 10b"): with the switch `settlement` on, the page, the settings keeper and the settings sync save through
// `shepherdr-task _settings-save` (the real one from this checkout, on throwaway files), so only a writer's own edits
// move an authority key; the older peer's fence; the node record. The expected values are written here by hand.
import { afterEach, beforeEach, expect, test } from "bun:test";
import { existsSync, lstatSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DATA } from "./paths.ts";
import { draftOf, readSettings, writeSettings } from "./settings.ts";
import { boundaryOn, StaleSetting, writeSettingsFile } from "./settings-safe.ts";
import { fenceSync, oldPeers } from "./settings-keeper.ts";
import { Sync } from "./sync.ts";

const TASK = join(import.meta.dir, "..", "mods", "tasks", "bin", "shepherdr-task");
const ON = { plugins_on: ["settlement"] };
const BASE = join(DATA, "host-base.json");
let dir = "", file = "";
const was: Record<string, string | undefined> = {};
const VARS = ["SHEPHERDR_TASK_SETTINGS", "SHEPHERDR_HERDR_TASK", "SHEPHERDR_TASK_STORE"];

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "shep-authority-"));
  file = join(dir, "settings.json");
  for (const k of VARS) was[k] = process.env[k];
  process.env.SHEPHERDR_TASK_SETTINGS = file;
  process.env.SHEPHERDR_HERDR_TASK = TASK;
  process.env.SHEPHERDR_TASK_STORE = join(dir, "store");
});
afterEach(() => {
  for (const k of VARS) if (was[k] === undefined) delete process.env[k]; else process.env[k] = was[k];
  rmSync(dir, { recursive: true, force: true });
  rmSync(BASE, { force: true });
});
const read = () => JSON.parse(readFileSync(file, "utf8"));
const put = (d: unknown) => writeFileSync(file, JSON.stringify(d, null, 2) + "\n");

test("the page's change moves only its own row: a Who decides saved meanwhile stays", () => {
  put({ version: 1, everywhere: { ...ON, tasks: { decides: "person", review: "on" } } });
  expect(boundaryOn(file)).toBe(true);
  const draft = draftOf(readSettings());
  // another writer (an Accept of a proposed change, another tab) saves Who decides after the page read the file
  const now = read();
  writeSettingsFile(file, { ...now, everywhere: { ...now.everywhere, tasks: { decides: "assistant", review: "on" } } }, { base: now, writer: "page" });
  draft.everywhere.tasks.review = "off";
  writeSettings(draft);
  expect(read().everywhere.tasks).toEqual({ decides: "assistant", review: "off" });
  expect(read().revision).toBe(2);
});

test("the settings keeper saving a stale whole file while Who decides changes keeps the new value", () => {
  put({ version: 1, everywhere: { ...ON, tasks: { decides: "person" } }, repos: { "/r": { tasks: { proof: true } } } });
  const stale = read();
  const now = read();
  writeSettingsFile(file, { ...now, everywhere: { ...now.everywhere, tasks: { decides: "assistant" } } }, { base: now, writer: "page" });
  // what the keeper writes (settings-keeper.ts check): no base
  writeSettingsFile(file, { ...stale, version: 1 }, { trusted: true, tmp: "keep-tmp", mode: 0o600, writer: "keeper" });
  expect(read().everywhere.tasks.decides).toBe("assistant");
  expect(read().repos).toEqual({ "/r": { tasks: { proof: true } } });
  expect(lstatSync(file).mode & 0o777).toBe(0o600);
});

test("a refusal through the boundary is said and writes nothing", () => {
  put({ version: 1, everywhere: { ...ON }, repos: { "/a": { x: 1 }, "/b": { y: 1 } } });
  expect(() => writeSettingsFile(file, { version: 1, everywhere: { ...ON } }, { base: read() })).toThrow(/would drop/);
  expect(Object.keys(read().repos)).toEqual(["/a", "/b"]);
});

test("with the switch off, the page writes as before: no revision", () => {
  put({ version: 1, everywhere: { tasks: { decides: "person" } } });
  const draft = draftOf(readSettings());
  draft.everywhere.tasks.decides = "assistant";
  writeSettings(draft);
  expect(read()).toEqual({ version: 1, everywhere: { tasks: { decides: "assistant" } } });
});

test("the older peer's fence: with the boundary on, a raw write through .sync-tmp fails; off, the fence comes down", () => {
  put({ version: 1, everywhere: { ...ON } });
  fenceSync(file);
  expect(lstatSync(`${file}.sync-tmp`).isDirectory()).toBe(true);
  expect(() => writeFileSync(`${file}.sync-tmp`, "{}")).toThrow();
  put({ version: 1, everywhere: {} });
  fenceSync(file);
  expect(existsSync(`${file}.sync-tmp`)).toBe(false);
});

test("with the boundary on, a linked peer that can't save through it is named too old to sync settings with", () => {
  const h: any = { serving: () => true, machines: new Map([["lap", { id: "L" }], ["mini", { id: "M" }]]),
    nodes: new Map([["L", { id: "L", settingsGuard: 1, version: "3.2.31" }], ["M", { id: "M", settingsGuard: 1, settingsBoundary: 1 }]]) };
  put({ version: 1, everywhere: {} });
  expect(oldPeers(h)).toEqual([]);
  put({ version: 1, everywhere: { ...ON } });
  expect(oldPeers(h)).toEqual([{ name: "lap", version: "3.2.31" }]);
});

const b64 = (s: string) => Buffer.from(s).toString("base64");
/** A sync round to a host "box" holding `host`, from this machine's file, the last base `base`. */
function round(host: any, base: any, node: Record<string, unknown>) {
  writeFileSync(BASE, JSON.stringify({ settings: base, templates: { "assistant.md": null, "worker.md": null, "reviewer.md": null } }));
  const hub = { call: async (_m: string, a: any) => {
    const sh = a.argv?.[2] ?? "";
    if (sh.includes("cat \"$SHEP_SETTINGS\"")) return { code: 0, stdout: b64(JSON.stringify(host)) };
    return { code: 3 };
  } };
  const same = (m: string | null) => m;
  const s: any = new Sync(hub as any, { serving: () => false, reachable: () => true, hubName: () => "box",
    hostNode: { id: "h", settingsGuard: 1, ...node }, fromHost: () => same, toHost: () => same } as any);
  const raw: string[] = [], there: { next: any; base: any }[] = [];
  s.write = async (_on: string, rel: string, text: string) => { if (rel.endsWith("shepherdr.json")) raw.push(text); };
  s.saveThere = async (_on: string, next: any, b: any) => { there.push({ next, base: b }); };
  return { s, raw, there };
}

test("the sync saves on a fenced host through its boundary, the host's copy it read as base, never its revision", async () => {
  const base = { everywhere: { tasks: { decides: "person" } } };
  put({ version: 1, revision: 7, everywhere: { tasks: { decides: "person", review: "off" } } });
  const { s, raw, there } = round({ version: 1, revision: 3, everywhere: { tasks: { decides: "person" } } }, base, { settingsBoundary: 1, settingsFenced: true });
  await s.round();
  expect(s.last.error).toBeNull();
  expect(raw).toEqual([]);
  expect(there.length).toBe(1);
  expect(there[0].next.everywhere).toEqual({ tasks: { decides: "person", review: "off" } });
  expect(there[0].next.revision).toBeUndefined();
  expect(there[0].base).toEqual({ version: 1, everywhere: { tasks: { decides: "person" } } });
});

test("a host that takes settings only through its boundary, and can't, is too old: nothing is written there", async () => {
  put({ version: 1, everywhere: { ...ON, tasks: { decides: "assistant" } } });
  const { s, raw, there } = round({ version: 1, everywhere: { tasks: { decides: "person" } } }, {}, {});
  await s.round();
  expect(s.last.error).toBe("Not synced: box's Shepherdr is too old to keep settings in step with.");
  expect(raw).toEqual([]);
  expect(there).toEqual([]);
});

test("the sync's own save here goes through the boundary: the host's change comes in, a Who decides saved here stays", async () => {
  put({ version: 1, everywhere: { ...ON, tasks: { decides: "person" } } });
  const base = { everywhere: { ...ON, tasks: { decides: "person" } } };
  const host = { version: 1, everywhere: { ...ON, tasks: { decides: "person", merge: "checks" } } };
  const { s } = round(host, base, { settingsBoundary: 1 });
  // the page saves Who decides after the round read this machine's file: the round's write must keep it
  const realRead = (s as any).read.bind(s);
  (s as any).read = async (on: string, rel: string) => {
    const out = await realRead(on, rel);
    if (rel.endsWith("shepherdr.json")) { const now = read(); writeSettingsFile(file, { ...now, everywhere: { ...now.everywhere, tasks: { decides: "assistant" } } }, { base: now }); }
    return out;
  };
  await s.round();
  expect(s.last.error).toBeNull();
  expect(read().everywhere.tasks).toEqual({ decides: "assistant", merge: "checks" });
});

// ---- the review round's blockers ----------------------------------------------------------------------------------
test("the push to other machines gets the file as saved, never a draft that held an older Who decides", async () => {
  const { onWritten } = await import("./settings.ts");
  put({ version: 1, everywhere: { ...ON, tasks: { decides: "assistant", review: "on" } } });
  const draft = draftOf(readSettings());
  const now = read();
  writeSettingsFile(file, { ...now, everywhere: { ...now.everywhere, tasks: { decides: "person", review: "on" } } }, { base: now });
  const got: any[] = [];
  onWritten((f) => got.push(f));
  draft.everywhere.tasks.review = "off";
  writeSettings(draft);
  expect(got.at(-1).everywhere.tasks).toEqual({ decides: "person", review: "off" });
});

test("the push never writes a machine whose boundary is on: its .sync-tmp fence keeps its own file", async () => {
  const { PUSH } = await import("./settings.ts");
  const pushed = JSON.stringify({ version: 1, pushed_from: "herdr-app", everywhere: { tasks: { decides: "assistant" } } });
  writeFileSync(file, JSON.stringify({ version: 1, pushed_from: "herdr-app", everywhere: { tasks: { decides: "person" } } }));
  fenceSync(file, true);
  const r = Bun.spawnSync(["sh", "-c", `f="${file}"; ${PUSH.split('f="$SHEP_SETTINGS"; ')[1]}`, "sh", pushed]);
  expect(r.exitCode).toBe(6);
  expect(read().everywhere.tasks.decides).toBe("person");
});

test("a synced save through the real boundary goes through with the fence up", () => {
  put({ version: 1, everywhere: { ...ON, tasks: { decides: "assistant" } } });
  fenceSync(file);
  const now = read();
  writeSettingsFile(file, { ...now, everywhere: { ...now.everywhere, tasks: { decides: "person" } } }, { base: now, trusted: true, tmp: "sync-tmp", writer: "sync" });
  expect(read().everywhere.tasks.decides).toBe("person");
  expect(lstatSync(`${file}.sync-tmp`).isDirectory()).toBe(true);
});

// #928's follow-up: a setting request's Set writes through the same writer with the value its card was asked over,
// checked by the real _settings-save under the settings file's lock in the same step as the write, switch on or off
test("a Set whose setting changed since its card showed is refused in the developer's words and writes nothing", () => {
  for (const on of [true, false]) {
    put({ version: 1, everywhere: { ...(on ? ON : {}) }, repos: { "/r": { tasks: { merge: "checks" } } } });
    const before = read();
    const draft = draftOf(readSettings());
    draft.repos["/r"].tasks.merge = "decides";
    const expected = { key: "tasks.merge", was: "ask", repo: "/r", space: null };
    expect(() => writeSettings(draft, { expect: expected })).toThrow(new StaleSetting("This setting changed since the card showed: Merge is On its own when checks pass now. Nothing was set."));
    expect(read()).toEqual(before);
    // asked over the value it still has: written
    const again = draftOf(readSettings());
    again.repos["/r"].tasks.merge = "decides";
    writeSettings(again, { expect: { ...expected, was: "checks" } });
    expect(read().repos["/r"].tasks.merge).toBe("decides");
  }
});
