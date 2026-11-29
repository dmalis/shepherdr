// The settings wipe of 2026-11-29 (dmalis/shepherdr, "Settings wipe: find, prevent"), on throwaway files only: a
// machine that serves from another one had its own settings file come back as {"version": 1} (19 bytes), and its
// settings sync (service/sync.ts) took that for the person removing every setting, so it wrote the host's file as
// {"version": 1, "machines": {}, "spaces": {}} (53 bytes). These pin the guards that make it impossible.
import { afterEach, beforeEach, expect, test } from "bun:test";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DATA, writableSettings } from "./paths.ts";
import { Sync } from "./sync.ts";
import { writeSettings, PUSH } from "./settings.ts";
import { BACKUPS, emptied, SettingsEmptied } from "./settings-safe.ts";

const FULL = {
  version: 1,
  everywhere: { tasks: { review_rounds: 1, merge: "auto", proof: true }, agents: { feedback_repo: "fork/shop" } },
  machines: { local: { start_memory: 90 } },
  spaces: { sp1: { tasks: { setup: "bun install" } } },
  repos: { "local:/srv/shop": { triage: { on: true } } },
};
const BASE = join(DATA, "host-base.json");
let dir = "", file = "", was: string | undefined;

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "shep-wipe-"));
  file = join(dir, "settings.json");
  was = process.env.HERDR_TASK_SETTINGS;
  process.env.HERDR_TASK_SETTINGS = file;
});
afterEach(() => {
  process.env.HERDR_TASK_SETTINGS = was;
  rmSync(dir, { recursive: true, force: true });
  rmSync(BASE, { force: true });
});

const b64 = (s: string) => Buffer.from(s).toString("base64");
/** A sync to a host "box" whose settings file holds `hostText` (null: none), with the last round's base `base`. What
 *  it would write there is kept in `sent` (a test never writes another machine, so the write itself is caught). */
function sync(hostText: string | null, base: any) {
  writeFileSync(BASE, JSON.stringify({ settings: base, templates: { "assistant.md": null, "worker.md": null, "reviewer.md": null } }));
  const sent: string[] = [];
  const hub = {
    call: async (_m: string, a: any) => {
      const sh = a.argv?.[2] ?? "";
      if (sh.includes("SHEP_SETTINGS") && sh.includes("cat \"$SHEP_SETTINGS\"")) return hostText === null ? { code: 3 } : { code: 0, stdout: b64(hostText) };
      return { code: 3 };
    },
  };
  const same = (m: string | null) => m;
  const host = { serving: () => false, reachable: () => true, hubName: () => "box", hostNode: { id: "h" }, fromHost: () => same, toHost: () => same };
  const s: any = new Sync(hub as any, host as any);
  s.write = async (_on: string, rel: string, text: string) => { if (rel.endsWith("shepherdr.json")) sent.push(text); };
  return { s, sent };
}
const { version: _v, ...settled } = FULL;

test("the wipe: an emptied file here is never sent to the host as the person's removals", async () => {
  writeFileSync(file, JSON.stringify({ version: 1 }, null, 2) + "\n");   // the 19 bytes the other machine had
  const { s, sent } = sync(JSON.stringify(FULL), FULL);
  await s.round();
  expect(s.last.error).toBeNull();
  expect(sent).toEqual([]);
  // the host's copy comes back here instead, and the emptied one is kept as .1
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(FULL);
  expect(JSON.parse(readFileSync(`${file}.1`, "utf8"))).toEqual({ version: 1 });
});

test("a removal of some settings still syncs: only an emptied file is held back", async () => {
  const { spaces: _s, ...fewer } = FULL;
  writeFileSync(file, JSON.stringify(fewer, null, 2) + "\n");
  const { s, sent } = sync(JSON.stringify(FULL), FULL);
  await s.round();
  expect(sent.length).toBe(1);
  expect(JSON.parse(sent[0]).spaces).toEqual({});
  expect(JSON.parse(sent[0]).everywhere).toEqual(FULL.everywhere);
});

test("with nothing set on either side, nothing is sent and the round is no error", async () => {
  const { s, sent } = sync(JSON.stringify({ version: 1, pushed_from: "herdr-app", here: "me", everywhere: {} }), undefined);
  await s.round();
  expect(s.last.error).toBeNull();
  expect(sent).toEqual([]);
});

test("a settings file missing here is no removal either: the host's copy comes back", async () => {
  const { s, sent } = sync(JSON.stringify(FULL), FULL);
  await s.round();
  expect(sent).toEqual([]);
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(FULL);
});

test("the 'F1: idle CPU' task's service b: its first round, its own file {} and no base, never takes that for removals", async () => {
  writeFileSync(file, "{}");
  const { s, sent } = sync(JSON.stringify(FULL), undefined);
  await s.round();
  expect(s.last.error).toBeNull();
  expect(sent).toEqual([]);
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere).toEqual(FULL.everywhere);
});

test("a throwaway service's sync never writes another machine's file, nor the real templates", async () => {
  const env = { ...process.env };
  try {
    delete process.env.SHEPHERDR_TEST;
    process.env.NODE_ENV = "production";
    delete process.env.XDG_CONFIG_HOME;
    Object.assign(process.env, { SHEPHERDR_SESSION: "f1b", HERDR_TASK_THROWAWAY: "1" });
    let called = 0;
    const s: any = new Sync({ call: async () => { called++; return { code: 0 }; } } as any, {} as any);
    await expect(s.write("a", ".herdr/shepherdr.json", JSON.stringify(FULL))).rejects.toThrow("may not write another machine");
    expect(called).toBe(0);
    // a round asks for no template, here or there
    writeFileSync(file, JSON.stringify(FULL));
    const asked: string[] = [];
    const hub = { call: async (_m: string, a: any) => { asked.push(String(a.argv?.[2] ?? a.path)); return String(a.argv?.[2]).includes('cat "$SHEP_SETTINGS"') ? { code: 0, stdout: b64(JSON.stringify(FULL)) } : { code: 3 }; } };
    const id = (m: string | null) => m;
    writeFileSync(BASE, JSON.stringify({ settings: settled }));
    const r: any = new Sync(hub as any, { serving: () => false, reachable: () => true, hubName: () => "a", hostNode: { id: "h" }, fromHost: () => id, toHost: () => id } as any);
    await r.round();
    expect(asked.some((x) => x.includes("TEMPLATES") || x.includes("templates"))).toBe(false);
  } finally {
    for (const k of Object.keys(process.env)) if (!(k in env)) delete process.env[k];
    Object.assign(process.env, env);
  }
});

test("SH names a throwaway's own settings file (HERDR_TASK_SETTINGS), never the one its HOME has", async () => {
  const { SH } = await import("../core/paths.js");
  const say = (env: Record<string, string>) => Bun.spawnSync(["sh", "-c", SH + 'printf %s "$SHEP_SETTINGS"'], { env: { PATH: process.env.PATH!, HOME: dir, ...env } }).stdout.toString();
  expect(say({ HERDR_TASK_SETTINGS: file })).toBe(file);
  expect(say({})).toBe(join(dir, ".herdr", "shepherdr.json"));   // no LAYOUT there: the old path, as before
});

test("an emptied or missing file on the host never empties this one", async () => {
  for (const host of [JSON.stringify({ version: 1, machines: {}, spaces: {} }), null]) {
    writeFileSync(file, JSON.stringify(FULL, null, 2) + "\n");
    const { s, sent } = sync(host, FULL);
    await s.round();
    expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(FULL);
    // and its own copy goes back to the host: the truth is still whole here
    expect(sent.length).toBe(1);
    expect(JSON.parse(sent[0]).everywhere).toEqual(FULL.everywhere);
  }
});

test("an ordinary change still syncs both ways", async () => {
  const mine = { ...FULL, everywhere: { ...FULL.everywhere, tasks: { ...FULL.everywhere.tasks, merge: "ask" } } };
  writeFileSync(file, JSON.stringify(mine, null, 2) + "\n");
  const { s, sent } = sync(JSON.stringify(FULL), settled);
  await s.round();
  expect(sent.length).toBe(1);
  expect(JSON.parse(sent[0]).everywhere.tasks.merge).toBe("ask");
});

test("emptied(): every Everywhere key lost, or everything lost, counts; a real change doesn't", () => {
  expect(emptied(FULL, { version: 1 })).toBe(true);
  expect(emptied(FULL, { version: 1, machines: {}, spaces: {} })).toBe(true);
  expect(emptied(FULL, { ...FULL, everywhere: {} })).toBe(true);
  expect(emptied(FULL, { spaces: FULL.spaces })).toBe(true);
  expect(emptied({ spaces: { a: { x: 1, y: 2 } } }, { version: 1 })).toBe(true);
  // one row back to its default, the last one set: a change, not a wipe
  expect(emptied({ everywhere: { tasks: { merge: "ask" } } }, { everywhere: {} })).toBe(false);
  expect(emptied({ everywhere: { tasks: { merge: "ask" }, agents: { x: 1 } } }, { everywhere: { agents: { x: 1 } } })).toBe(false);
  expect(emptied(FULL, { ...FULL, everywhere: { tasks: { merge: "ask" } } })).toBe(false);
  expect(emptied({}, { version: 1 })).toBe(false);          // nothing to lose
  expect(emptied({ version: 1 }, { version: 1 })).toBe(false);
  expect(emptied(null, {})).toBe(false);
});

test("writeSettings refuses to empty the file, and keeps the last five as .1 to .5", () => {
  writeFileSync(file, JSON.stringify(FULL, null, 2) + "\n");
  expect(() => writeSettings({})).toThrow(SettingsEmptied);
  expect(() => writeSettings({ spaces: FULL.spaces })).toThrow(SettingsEmptied);
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(FULL);
  for (let i = 1; i <= 7; i++) writeSettings({ ...settled, everywhere: { ...FULL.everywhere, n: i } });
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere.n).toBe(7);
  for (let i = 1; i <= BACKUPS; i++) expect(JSON.parse(readFileSync(`${file}.${i}`, "utf8")).everywhere.n ?? 0).toBe(7 - i);
  expect(existsSync(`${file}.${BACKUPS + 1}`)).toBe(false);
  // the person's own reset is the one way to empty it, and its file before is kept too
  writeSettings({}, { reset: true });
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual({ version: 1 });
  expect(JSON.parse(readFileSync(`${file}.1`, "utf8")).everywhere.n).toBe(7);
});

test("a throwaway service (its own data folder or session) is refused the real settings file", () => {
  const real = join(process.env.HOME!, ".config", "shepherdr", "settings.json");
  const env = { ...process.env };
  try {
    // not under bun test: what a Python test's `bun service/main.ts` is
    delete process.env.SHEPHERDR_TEST;
    process.env.NODE_ENV = "production";
    for (const set of [{ SHEPHERDR_DATA: dir }, { SHEPHERDR_SESSION: "throwaway1" }, { HERDR_TASK_THROWAWAY: "1" }, { HERDR_TASK_STORE: dir }]) {
      for (const k of ["SHEPHERDR_DATA", "SHEPHERDR_SESSION", "HERDR_TASK_THROWAWAY", "HERDR_TASK_STORE"]) delete process.env[k];
      Object.assign(process.env, set);
      expect(() => writableSettings(real)).toThrow("may not write the real settings file");
    }
    // the live service itself (none of those): its own file
    for (const k of ["SHEPHERDR_DATA", "SHEPHERDR_SESSION", "HERDR_TASK_THROWAWAY", "HERDR_TASK_STORE"]) delete process.env[k];
    expect(writableSettings(real)).toBe(real);
  } finally {
    for (const k of Object.keys(process.env)) if (!(k in env)) delete process.env[k];
    Object.assign(process.env, env);
  }
});

test("the push to other machines never sends an emptied file, and keeps their copy's backups", async () => {
  const { pushRefused } = await import("./settings-safe.ts");
  expect(pushRefused({ version: 1 })).toBe(true);
  expect(pushRefused({ version: 1, machines: {}, spaces: {} })).toBe(true);
  expect(pushRefused(FULL)).toBe(false);
  expect(PUSH).toContain(".1");
});

test("the trigger: a throwaway service (the 'F1: idle CPU' task's env) never pushes, even a whole file", async () => {
  const { mayPush } = await import("./settings.ts");
  const env = { ...process.env };
  try {
    // none of the throwaway variables (bun test's own preload sets SHEPHERDR_DATA): the person's own service
    for (const k of ["SHEPHERDR_SESSION", "SHEPHERDR_DATA", "HERDR_TASK_STORE", "HERDR_TASK_THROWAWAY"]) delete process.env[k];
    expect(mayPush(FULL)).toBe(true);
    Object.assign(process.env, { SHEPHERDR_SESSION: "f1a", SHEPHERDR_DATA: dir, HERDR_TASK_STORE: dir, HERDR_TASK_THROWAWAY: "1", SHEPHERDR_NO_MIGRATE: "1" });
    expect(mayPush(FULL)).toBe(false);
    expect(mayPush({ version: 1 })).toBe(false);
  } finally {
    for (const k of Object.keys(process.env)) if (!(k in env)) delete process.env[k];
    Object.assign(process.env, env);
  }
  expect(mayPush({ version: 1, everywhere: {} })).toBe(false);   // and never an emptied one
});

test("the push's shell keeps the copy there as .1 to .5", () => {
  const f = join(dir, "pushed.json");
  const run = (body: string) => Bun.spawnSync(["sh", "-c", `f="${f}"; ${PUSH.split('f="$SHEP_SETTINGS"; ')[1]}`, "sh", body], { env: { ...process.env, PATH: process.env.PATH } });
  for (let i = 1; i <= 7; i++) expect(run(JSON.stringify({ pushed_from: "herdr-app", n: i })).exitCode).toBe(0);
  expect(JSON.parse(readFileSync(f, "utf8")).n).toBe(7);
  for (let i = 1; i <= BACKUPS; i++) expect(JSON.parse(readFileSync(`${f}.${i}`, "utf8")).n).toBe(7 - i);
  expect(existsSync(`${f}.${BACKUPS + 1}`)).toBe(false);
});

test("a change from the settings window never writes over a file it can't read, or one that went missing", async () => {
  const { setConfig } = await import("./next.ts");
  const broken = '{"version": 1, "everywhere": {"tasks": {"merge": "auto"';
  writeFileSync(file, broken);
  expect(() => setConfig("all", "shortcuts.reset", null)).toThrow("can't be read");
  expect(readFileSync(file, "utf8")).toBe(broken);
  // gone while its backup is there: refused too, never started again from nothing
  writeFileSync(`${file}.1`, JSON.stringify(FULL));
  rmSync(file);
  expect(() => setConfig("all", "shortcuts.reset", null)).toThrow("missing");
  expect(existsSync(file)).toBe(false);
});
