// The settings wipes of 2026-11-29 (dmalis/shepherdr#516), on throwaway files only: a throwaway service's settings
// sync (service/sync.ts) read its own empty copy as the person removing every setting and wrote the real file as
// {"version": 1, "machines": {}, "spaces": {}} (53 bytes), and the laptop's sync emptied its copy from that
// ({"version": 1}, 19 bytes); later a change written from a refused read dropped the file's whole `repos`. These pin
// the guards that make each impossible.
import { afterEach, beforeEach, expect, test } from "bun:test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DATA, writableSettings } from "./paths.ts";
import { Sync } from "./sync.ts";
import { writeSettings, PUSH } from "./settings.ts";
import { BACKUPS, wiped, SettingsEmptied, BACKUP_SH, writeSettingsFile, sum, vouched } from "./settings-safe.ts";

const FULL = {
  version: 1,
  everywhere: { tasks: { review_rounds: 1, merge: "auto", proof: true }, agents: { feedback_repo: "fork/shop" } },
  machines: { local: { start_memory: 90 } },
  spaces: { sp1: { tasks: { setup: "bun install" } } },
  repos: { "local:/srv/shop": { triage: { on: true } } },
};
// the file of 13:30: two repos, Everywhere set
const TWO = { version: 1, everywhere: { tasks: { merge: "auto" } }, repos: { "/srv/shop": { tasks: { proof: true } }, "/srv/blog": { triage: { on: true, level: 2 } } } };
const BASE = join(DATA, "host-base.json");
let dir = "", file = "", was: string | undefined;

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "shep-wipe-"));
  file = join(dir, "settings.json");
  was = process.env.SHEPHERDR_TASK_SETTINGS;
  process.env.SHEPHERDR_TASK_SETTINGS = file;
});
afterEach(() => {
  process.env.SHEPHERDR_TASK_SETTINGS = was;
  rmSync(dir, { recursive: true, force: true });
  rmSync(BASE, { force: true });
});

const b64 = (s: string) => Buffer.from(s).toString("base64");
/** A sync to a host "box" whose settings file holds `hostText` (null: none), with the last round's base `base`. What
 *  it would write there is kept in `sent` (a test never writes another machine, so the write itself is caught). */
function sync(hostText: string | null, base: any, hostSum: string | null = null) {
  writeFileSync(BASE, JSON.stringify({ settings: base, templates: { "assistant.md": null, "worker.md": null, "reviewer.md": null } }));
  const sent: string[] = [];
  const hub = {
    call: async (_m: string, a: any) => {
      const sh = a.argv?.[2] ?? "";
      if (sh.includes("SHEP_SETTINGS") && sh.includes("cat \"$SHEP_SETTINGS\"")) return hostText === null ? { code: 3 } : { code: 0, stdout: b64(hostText) };
      if (sh.includes("cat \"$SHEP_SETTINGS.sum\"")) return hostSum === null ? { code: 3 } : { code: 0, stdout: b64(hostSum + "\n") };
      return { code: 3 };
    },
  };
  const same = (m: string | null) => m;
  const host = { serving: () => false, reachable: () => true, hubName: () => "box", hostNode: { id: "h", settingsGuard: 1 }, fromHost: () => same, toHost: () => same };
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
    Object.assign(process.env, { SHEPHERDR_SESSION: "f1b", SHEPHERDR_TASK_THROWAWAY: "1" });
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
    const r: any = new Sync(hub as any, { serving: () => false, reachable: () => true, hubName: () => "a", hostNode: { id: "h", settingsGuard: 1 }, fromHost: () => id, toHost: () => id } as any);
    await r.round();
    expect(asked.some((x) => x.includes("TEMPLATES") || x.includes("templates"))).toBe(false);
  } finally {
    for (const k of Object.keys(process.env)) if (!(k in env)) delete process.env[k];
    Object.assign(process.env, env);
  }
});

test("SH names a throwaway's own settings file (SHEPHERDR_TASK_SETTINGS), never the one its HOME has", async () => {
  const { SH } = await import("../core/paths.js");
  const say = (env: Record<string, string>) => Bun.spawnSync(["sh", "-c", SH + 'printf %s "$SHEP_SETTINGS"'], { env: { PATH: process.env.PATH!, HOME: dir, ...env } }).stdout.toString();
  expect(say({ SHEPHERDR_TASK_SETTINGS: file })).toBe(file);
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

test("wiped(): more than one entry lost whole, or emptied with more than one row; one row back to its default isn't", () => {
  expect(wiped(FULL, { version: 1 })).toBe(true);
  expect(wiped(FULL, { version: 1, machines: {}, spaces: {} })).toBe(true);
  expect(wiped(FULL, { ...FULL, everywhere: {} })).toBe(true);           // Everywhere's two sections
  expect(wiped(FULL, { spaces: FULL.spaces })).toBe(true);
  expect(wiped({ spaces: { a: { x: 1, y: 2 } } }, { version: 1 })).toBe(true);
  // 13:30: only `repos` gone (both its repos), Everywhere kept
  const { repos: _r, ...noRepos } = TWO;
  expect(wiped(TWO, noRepos)).toBe(true);
  expect(wiped(TWO, { ...TWO, repos: { "/srv/blog": TWO.repos["/srv/blog"] } })).toBe(false);   // one repo's last row
  expect(wiped(TWO, { ...TWO, repos: { "/srv/shop": TWO.repos["/srv/shop"] } })).toBe(true);    // a repo of two rows, whole
  // one row back to its default, the last one set: a change, not a wipe; an agent pick is one row
  expect(wiped({ everywhere: { tasks: { merge: "ask" } } }, { everywhere: {} })).toBe(false);
  expect(wiped({ everywhere: { worker: { agent: "codex", model: "x", effort: "high", compact: 0 } } }, { version: 1 })).toBe(false);
  expect(wiped({ everywhere: { tasks: { merge: "ask" }, agents: { x: 1 } } }, { everywhere: { agents: { x: 1 } } })).toBe(false);
  expect(wiped(FULL, { ...FULL, everywhere: { tasks: { merge: "ask" } } })).toBe(false);
  expect(wiped({}, { version: 1 })).toBe(false);          // nothing to lose
  expect(wiped({ version: 1 }, { version: 1 })).toBe(false);
  expect(wiped(null, {})).toBe(false);
});

test("wiped(): a whole entry of several rows lost at once counts, unless it is the change's own (allow)", () => {
  const before = { everywhere: { tasks: { merge: "auto", proof: true } }, repos: { "/srv/shop": { triage: { on: true } } } };
  const after = { repos: before.repos };
  expect(wiped(before, after)).toBe(true);                          // the whole Everywhere layer, two rows
  expect(wiped(before, after, ["everywhere/tasks"])).toBe(false);
  expect(wiped(before, { ...before, everywhere: { tasks: { merge: "auto" } } })).toBe(false);   // one row
  const keys = { everywhere: { shortcuts: { "app.search": ["Mod+k"], "app.new": ["Mod+n"] } } };
  expect(wiped(keys, { version: 1 })).toBe(true);
  expect(wiped(keys, { version: 1 }, ["everywhere/shortcuts"])).toBe(false);
});

test("Reset shortcuts writes when shortcuts are the only ones set", async () => {
  const { setConfig } = await import("./next.ts");
  writeFileSync(file, JSON.stringify({ version: 1, everywhere: { shortcuts: { "app.search": ["Mod+k"], "app.new": ["Mod+n"] } } }));
  setConfig("all", "shortcuts.reset", null);
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere?.shortcuts).toBeUndefined();
});

test("each write here leaves its checksum, so the sync knows the person's own copy from another writer's", () => {
  writeSettingsFile(file, { ...FULL });
  expect(readFileSync(`${file}.sum`, "utf8").trim()).toBe(sum(readFileSync(file, "utf8")));
  expect(vouched(file)).toBe(true);
  writeFileSync(file, JSON.stringify({ version: 1 }));          // something else wrote it (an older Shepherdr, a hand edit)
  expect(vouched(file)).toBe(false);
});

test("two resets in Settings between rounds both reach the host: a checked copy's removals count", async () => {
  const { setConfig } = await import("./next.ts");
  const start = { version: 1, everywhere: { tasks: { merge: "auto" }, worker: { agent: "codex", model: "gpt-x" } }, repos: FULL.repos };
  writeFileSync(file, JSON.stringify(start));
  setConfig("all", "merge", null);
  setConfig("all", "agents.Tasks", null);
  const { version: _v, ...base } = start;
  const { s, sent } = sync(JSON.stringify(start), base);
  await s.round();
  expect(s.last.error).toBeNull();
  expect(sent.length).toBe(1);
  expect(JSON.parse(sent[0]).everywhere ?? {}).toEqual({});
  expect(JSON.parse(sent[0]).repos).toEqual(FULL.repos);
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere ?? {}).toEqual({});
});

test("a copy something else wrote that lost a whole Everywhere section of several rows gets it back", async () => {
  const start = { version: 1, everywhere: { tasks: { merge: "auto", proof: true } }, repos: FULL.repos };
  writeFileSync(file, JSON.stringify({ version: 1, repos: FULL.repos }));   // no checksum: not a write here
  const { s, sent } = sync(JSON.stringify(start), start);
  await s.round();
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere).toEqual(start.everywhere);
  // the host keeps it too (at most the same settings sent back)
  for (const t of sent) expect(JSON.parse(t).everywhere).toEqual(start.everywhere);
});

test("the host's checked copy: its removals come here, however many", async () => {
  writeFileSync(file, JSON.stringify(FULL));
  const host = JSON.stringify({ version: 1, everywhere: FULL.everywhere }, null, 2) + "\n";   // machines, spaces, repos reset there
  const { s } = sync(host, settled, sum(host));
  await s.round();
  expect(s.last.error).toBeNull();
  const now = JSON.parse(readFileSync(file, "utf8"));
  expect(now.everywhere).toEqual(FULL.everywhere);
  expect(now.spaces ?? {}).toEqual({});
  expect(now.repos ?? {}).toEqual({});
  // the same copy unchecked (no checksum): a wipe, so this machine's stays
  writeFileSync(file, JSON.stringify(FULL));
  const again = sync(host, settled);
  await again.s.round();
  expect(JSON.parse(readFileSync(file, "utf8")).repos).toEqual(FULL.repos);
});

test("13:30's partial wipe: a write that drops `repos` (two repos) is refused, the file kept as it was", () => {
  writeFileSync(file, JSON.stringify(TWO, null, 2) + "\n");
  const { repos: _r, ...noRepos } = TWO;
  expect(() => writeSettings(structuredClone({ ...noRepos, everywhere: { tasks: { merge: "ask" } } }))).toThrow("/srv/shop, repos//srv/blog");
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(TWO);
  // one repo's last row back to its default still writes, the repo going with it
  writeSettings(structuredClone({ ...TWO, repos: { "/srv/blog": TWO.repos["/srv/blog"] } }));
  expect(Object.keys(JSON.parse(readFileSync(file, "utf8")).repos)).toEqual(["/srv/blog"]);
});

test("a write over a file that can't be read now is refused, whatever it holds", () => {
  const broken = '{"version": 1, "repos": {"/srv/shop": {';
  writeFileSync(file, broken);
  expect(() => writeSettingsFile(file, { ...FULL })).toThrow("can't be read now");
  expect(readFileSync(file, "utf8")).toBe(broken);
  writeSettingsFile(file, { ...FULL }, { reset: true });   // the person's own reset may
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(FULL);
});

test("the window's one change: the last setting, an agent pick, back to its default still writes", async () => {
  const { setConfig } = await import("./next.ts");
  writeFileSync(file, JSON.stringify({ version: 1, everywhere: { worker: { agent: "codex", model: "gpt-x", effort: "high" } } }));
  setConfig("all", "agents.Tasks", null);
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere?.worker).toBeUndefined();
});

test("the first round with no base takes no removals: the host's Everywhere stays beside this machine's space", async () => {
  const host = { version: 1, everywhere: { tasks: { merge: "auto", proof: true } } };
  writeFileSync(file, JSON.stringify({ version: 1, spaces: { sp1: { coordinator: { agent: "claude" } } } }));
  const { s, sent } = sync(JSON.stringify(host), undefined);
  await s.round();
  expect(s.last.error).toBeNull();
  const here = JSON.parse(readFileSync(file, "utf8"));
  expect(here.everywhere).toEqual(host.everywhere);
  expect(here.spaces.sp1).toBeDefined();
  expect(JSON.parse(sent[0]).everywhere).toEqual(host.everywhere);
});

test("the person's removal of the last setting reaches the host, and the next round keeps it removed", async () => {
  const one = { everywhere: { tasks: { merge: "auto" } } };
  writeFileSync(file, JSON.stringify({ version: 1 }));
  const { s, sent } = sync(JSON.stringify({ version: 1, ...one }), one);
  await s.round();
  expect(s.last.error).toBeNull();
  expect(sent.length).toBe(1);
  expect(JSON.parse(sent[0]).everywhere ?? {}).toEqual({});
  // the next round, the host now as it was sent: nothing comes back
  const next = sync(sent[0], JSON.parse(readFileSync(BASE, "utf8")).settings);
  await next.s.round();
  expect(next.s.last.error).toBeNull();
  expect(JSON.parse(readFileSync(file, "utf8")).everywhere).toBeUndefined();
  expect(next.sent).toEqual([]);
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

test("a throwaway service (its own data folder or task store) is refused the real settings file", () => {
  const real = join(process.env.HOME!, ".config", "shepherdr", "settings.json");
  const env = { ...process.env };
  try {
    // not under bun test: what a Python test's `bun service/main.ts` is
    delete process.env.SHEPHERDR_TEST;
    process.env.NODE_ENV = "production";
    for (const set of [{ SHEPHERDR_DATA: dir }, { SHEPHERDR_TASK_THROWAWAY: "1" }, { SHEPHERDR_TASK_STORE: dir }]) {
      for (const k of ["SHEPHERDR_DATA", "SHEPHERDR_SESSION", "SHEPHERDR_TASK_THROWAWAY", "SHEPHERDR_TASK_STORE"]) delete process.env[k];
      Object.assign(process.env, set);
      expect(() => writableSettings(real)).toThrow("may not write the real settings file");
    }
    // the live service itself (none of those): its own file, a session of its own name too (the installer keeps one)
    for (const k of ["SHEPHERDR_DATA", "SHEPHERDR_SESSION", "SHEPHERDR_TASK_THROWAWAY", "SHEPHERDR_TASK_STORE"]) delete process.env[k];
    expect(writableSettings(real)).toBe(real);
    process.env.SHEPHERDR_SESSION = "work";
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
    for (const k of ["SHEPHERDR_SESSION", "SHEPHERDR_DATA", "SHEPHERDR_TASK_STORE", "SHEPHERDR_TASK_THROWAWAY"]) delete process.env[k];
    expect(mayPush(FULL)).toBe(true);
    Object.assign(process.env, { SHEPHERDR_SESSION: "f1a", SHEPHERDR_DATA: dir, SHEPHERDR_TASK_STORE: dir, SHEPHERDR_TASK_THROWAWAY: "1", SHEPHERDR_NO_MIGRATE: "1" });
    expect(mayPush(FULL)).toBe(false);
    expect(mayPush({ version: 1 })).toBe(false);
  } finally {
    for (const k of Object.keys(process.env)) if (!(k in env)) delete process.env[k];
    Object.assign(process.env, env);
  }
  expect(mayPush({ version: 1, everywhere: {} })).toBe(false);   // and never an emptied one
});

test("each machine's copy is checked: one that holds nothing there is never sent", async () => {
  const { mayPush, pushBody } = await import("./settings.ts");
  const only = { version: 1, repos: { "local:/srv/shop": { triage: { on: true } } } };
  const env = { ...process.env };
  try {
    for (const k of ["SHEPHERDR_SESSION", "SHEPHERDR_DATA", "SHEPHERDR_TASK_STORE", "SHEPHERDR_TASK_THROWAWAY"]) delete process.env[k];
    expect(mayPush(only)).toBe(true);
    expect(mayPush(JSON.parse(pushBody(only, "laptop")))).toBe(false);
    expect(mayPush(JSON.parse(pushBody(only, "local")))).toBe(true);
  } finally {
    for (const k of Object.keys(process.env)) if (!(k in env)) delete process.env[k];
    Object.assign(process.env, env);
  }
});

test("a backup that fails there writes nothing (busybox and bash alike)", () => {
  const f = join(dir, "there.json");
  writeFileSync(f, JSON.stringify(FULL));
  mkdirSync(`${f}.${BACKUPS}`);                       // .5 a folder with a file in it: rm -f can't remove it
  writeFileSync(join(`${f}.${BACKUPS}`, "x"), "x");
  for (const shell of [["sh"], ["bash", "--posix"], ...(Bun.which("busybox") ? [["busybox", "sh"]] : [])]) {
    const r = Bun.spawnSync([...shell, "-c", `f="${f}"; ${BACKUP_SH}printf '%s' "$1" > "$f.tmp" && mv "$f.tmp" "$f"`, "sh", "{}"]);
    expect(r.exitCode).toBe(4);
    expect(JSON.parse(readFileSync(f, "utf8"))).toEqual(FULL);
  }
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
