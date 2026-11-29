// An older Shepherdr on a linked machine emptied the serving machine's repo settings again after #516's guards were
// live (dmalis/shepherdr#539): 3.2.20's settings sync writes the host's file over a raw `sh -c`, and named both
// machines part-way through its round, so a link that came back meanwhile mapped every repo to nothing. These pin, on
// throwaway files only: the fence its write fails on, the keeper that puts back what an unchecked write dropped, the
// node record's settingsGuard and the warnings line, and a sync whose names hold for the whole round.
import { afterEach, beforeEach, expect, test } from "bun:test";
import { existsSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DATA } from "./paths.ts";
import { Sync } from "./sync.ts";
import { fence, Keeper, oldPeers, putBack, settingsWarnings, SETTINGS_GUARD, useHost, useKeeper, whatWords } from "./settings-keeper.ts";
import { sum, vouched, writeSettingsFile } from "./settings-safe.ts";
import * as HC from "../core/host.js";

const { renamer, relocateSettings } = HC as any;
const BASE = join(DATA, "host-base.json");
// the serving machine's file: Everywhere and two repos, by their folders there
const HOST = { version: 1, everywhere: { tasks: { review_rounds: 1, merge: "auto" } }, repos: { "/home/p/shop": { tasks: { proof: true } }, "/home/p/blog": { triage: { on: true, level: 2 } } } };
// the laptop's copy of it: the same repos by "<the host's name>:<folder>"
const LAPTOP = { version: 1, everywhere: HOST.everywhere, repos: { "fleet-box:/home/p/shop": HOST.repos["/home/p/shop"], "fleet-box:/home/p/blog": HOST.repos["/home/p/blog"] } };
// 14:53:38's file: Everywhere intact, no repos
const WIPED = { version: 1, everywhere: HOST.everywhere };
const text = (o: unknown) => JSON.stringify(o, null, 2) + "\n";
let dir = "", file = "", was: string | undefined;

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "shep-keeper-"));
  file = join(dir, "settings.json");
  was = process.env.HERDR_TASK_SETTINGS;
  process.env.HERDR_TASK_SETTINGS = file;
});
afterEach(() => {
  process.env.HERDR_TASK_SETTINGS = was;
  rmSync(dir, { recursive: true, force: true });
  rmSync(BASE, { force: true });
  useHost(null); useKeeper(null);
});

// 3.2.20's own write of the host's file (service/sync.ts write(), its tail after SH sets f), as it runs there
const OLD_WRITE = 'mkdir -p "$(dirname "$f")" && umask 077 && cat > "$f.host-tmp" && mv "$f.host-tmp" "$f"';
const oldWrite = (to: string, body: string) => Bun.spawnSync(["sh", "-c", `f="$1"; ${OLD_WRITE}`, "sh", to], { stdin: Buffer.from(body), env: { PATH: process.env.PATH! } });
const keeper = (settle = 0) => new Keeper(() => file, join(dir, "settings-last.json"), () => ["macbook-pro"], settle);

test("the replay: 3.2.20's write of 14:53:38 fails on the fence, and the file stays as it was", () => {
  writeSettingsFile(file, HOST);
  fence(file);
  const before = readFileSync(file, "utf8");
  const r = oldWrite(file, text(WIPED));
  expect(r.exitCode).not.toBe(0);
  expect(readFileSync(file, "utf8")).toBe(before);
  // without the fence the same write goes through: what the serving machine had (no backup, no checksum)
  rmSync(`${file}.host-tmp`, { recursive: true });
  expect(oldWrite(file, text(WIPED)).exitCode).toBe(0);
  expect(JSON.parse(readFileSync(file, "utf8")).repos).toBeUndefined();
  expect(vouched(file)).toBe(false);
});

test("the fence takes the place of a temporary file a broken-off write left, and stands again after", () => {
  writeFileSync(`${file}.host-tmp`, "half");
  fence(file);
  expect(statSync(`${file}.host-tmp`).isDirectory()).toBe(true);
  fence(file);
  expect(statSync(`${file}.host-tmp`).isDirectory()).toBe(true);
});

test("the keeper puts back the repos an older peer's unchecked write dropped, its copy kept as .1", () => {
  writeSettingsFile(file, HOST);
  const k = keeper();
  k.check(true);
  expect(oldWrite(file, text(WIPED)).exitCode).toBe(0);
  expect(k.check()?.sort()).toEqual(["repos//home/p/blog", "repos//home/p/shop"]);
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(HOST);
  expect(JSON.parse(readFileSync(`${file}.1`, "utf8"))).toEqual(WIPED);
  expect(vouched(file)).toBe(true);
  useKeeper(k);
  expect(settingsWarnings().map((w) => w.text)[0]).toMatch(/^Settings: put back 2 repo settings that the older Shepherdr on macbook-pro removed at \d\d:\d\d$/);
});

test("the keeper keeps an unchecked write's own changes, and puts back only what it dropped", () => {
  writeSettingsFile(file, HOST);
  const k = keeper();
  k.check(true);
  const changed = { version: 1, everywhere: { tasks: { review_rounds: 2, merge: "auto" } }, repos: { "/home/p/shop": HOST.repos["/home/p/shop"] } };
  expect(oldWrite(file, text(changed)).exitCode).toBe(0);
  expect(k.check()).toEqual(["repos//home/p/blog"]);
  const now = JSON.parse(readFileSync(file, "utf8"));
  expect(now.everywhere.tasks.review_rounds).toBe(2);
  expect(Object.keys(now.repos).sort()).toEqual(["/home/p/blog", "/home/p/shop"]);
});

test("an unchecked change that drops nothing stands; a checked one may drop a repo", () => {
  writeSettingsFile(file, HOST);
  const k = keeper();
  k.check(true);
  const more = { ...HOST, repos: { ...HOST.repos, "/home/p/new": { tasks: { proof: false } } } };
  expect(oldWrite(file, text(more)).exitCode).toBe(0);
  expect(k.check()).toBeNull();
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(more);
  // the person's own removal in Settings (a checked write): it stays removed
  writeSettingsFile(file, { ...HOST, repos: { "/home/p/shop": HOST.repos["/home/p/shop"], "/home/p/new": more.repos["/home/p/new"] } }, { allow: ["repos//home/p/blog"] });
  expect(k.check()).toBeNull();
  expect(Object.keys(JSON.parse(readFileSync(file, "utf8")).repos).sort()).toEqual(["/home/p/new", "/home/p/shop"]);
});

test("the keeper remembers across a restart, and at start lets one dropped entry stand (an install's own change)", () => {
  writeSettingsFile(file, HOST);
  keeper().check(true);
  // one repo of one row gone while the service was off: an update's own change, not a wipe
  writeFileSync(file, text({ ...HOST, repos: { "/home/p/blog": HOST.repos["/home/p/blog"] } }));
  expect(keeper().check(true)).toBeNull();
  // both gone while it was off: a wipe, put back from the copy it kept
  writeSettingsFile(file, HOST);
  keeper().check(true);
  writeFileSync(file, text(WIPED));
  expect(keeper().check(true)?.length).toBe(2);
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(HOST);
});

test("a checked writer's checksum that lands just after its file is waited for, never undone", async () => {
  writeSettingsFile(file, HOST);
  const k = keeper(80);
  k.check(true);
  // herdr-task (another process) renames the file in, then its checksum
  const next = text({ ...HOST, repos: { "/home/p/shop": HOST.repos["/home/p/shop"] } });
  writeFileSync(file, next);
  expect(k.check()).toBeNull();
  writeFileSync(`${file}.sum`, sum(next) + "\n");
  await Bun.sleep(150);
  expect(k.check()).toBeNull();
  expect(readFileSync(file, "utf8")).toBe(next);
  // with no checksum it is put back once it has settled
  writeSettingsFile(file, HOST);
  k.check();
  writeFileSync(file, text(WIPED));
  expect(k.check()).toBeNull();
  // its own second look, once settled
  await Bun.sleep(200);
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(HOST);
  expect(JSON.parse(readFileSync(`${file}.1`, "utf8"))).toEqual(WIPED);
});

test("a copy another machine pushed here follows that machine, removals too", () => {
  const pushed = { version: 1, pushed_from: "herdr-app", here: "vm", everywhere: HOST.everywhere, repos: HOST.repos };
  writeFileSync(file, text(pushed));
  const k = keeper();
  k.check(true);
  writeFileSync(file, text({ ...pushed, repos: {} }));
  expect(k.check()).toBeNull();
  expect(JSON.parse(readFileSync(file, "utf8")).repos).toEqual({});
});

test("putBack and whatWords", () => {
  expect(putBack({ everywhere: { a: 1 } }, HOST, ["repos//home/p/shop"])).toEqual({ everywhere: { a: 1 }, repos: { "/home/p/shop": HOST.repos["/home/p/shop"] } });
  expect(whatWords(["repos/a", "repos/b", "everywhere/tasks", "spaces/sp1"])).toBe("2 repo settings and Everywhere settings and space settings");
});

// ---- who is too old: the node record and the warnings line -----------------------------------------------------------
const node = (id: string, extra: object = {}) => ({ id, name: id, os: "darwin", version: "3.2.20", link: null, serving: false, links: {}, remotes: [], at: Date.now(), ...extra });

test("the serving machine names each linked machine whose Shepherdr is too old to keep settings in step with", () => {
  const h: any = { serving: () => true, hubName: () => null, hostNode: null,
    machines: new Map([["macbook-pro", { id: "L", state: "connected" }], ["vm", { id: "V", state: "connected" }]]),
    nodes: new Map([["L", node("L")], ["V", node("V", { version: "3.2.25", settingsGuard: SETTINGS_GUARD })]]) };
  expect(oldPeers(h)).toEqual([{ name: "macbook-pro", version: "3.2.20" }]);
  useHost(h);
  expect(settingsWarnings()).toEqual([{ id: "settings:old:macbook-pro", kind: "machine", text: "macbook-pro: update its Shepherdr (3.2.20). Until then its settings changes stay there" }]);
});

test("a machine that doesn't serve names the host when it is too old, and its sync leaves it alone", async () => {
  const h: any = { serving: () => false, reachable: () => true, hubName: () => "fleet-box", hostNode: node("H", { version: "3.2.19", serving: true }),
    machines: new Map([["fleet-box", { id: "H", state: "connected" }]]), nodes: new Map(),
    fromHost: () => (m: any) => m, toHost: () => (m: any) => m };
  useHost(h);
  expect(settingsWarnings().map((w) => w.text)).toEqual(["fleet-box: update its Shepherdr (3.2.19). Until then settings aren't kept in step with it"]);
  let calls = 0;
  const s: any = new Sync({ call: async () => { calls++; return { code: 3 }; } } as any, h);
  await s.round();
  expect(calls).toBe(0);
  expect(s.last.error).toMatch(/fleet-box's Shepherdr is too old/);
});

// ---- the sync's names, both ways ------------------------------------------------------------------------------------
const b64 = (s: string) => Buffer.from(s).toString("base64");
/** A laptop ("L", which names the host "fleet-box") syncing with the host "H": the host's file `hostFile`, its
 *  checksum when checked. flap: the link comes back while the round reads (the host's node record gone a moment). */
function laptop(hostFile: any, base: any, { flap = false, hostLinks = { "macbook-pro": "L" } as Record<string, string>, checked = true } = {}) {
  writeFileSync(BASE, JSON.stringify({ settings: base, templates: { "assistant.md": null, "worker.md": null, "reviewer.md": null } }));
  const hostText = text(hostFile);
  const me = { id: "L", links: { "fleet-box": "H" } };
  const host: any = {
    hostNode: { id: "H", links: hostLinks, settingsGuard: SETTINGS_GUARD },
    serving: () => false, reachable: () => true, hubName: () => "fleet-box",
    fromHost(keep = false) { return renamer(this.hostNode, me, keep); },
    toHost(keep = false) { return renamer(me, this.hostNode, keep); },
  };
  const hub = {
    call: async (_m: string, a: any) => {
      const sh = String(a.argv?.[2] ?? "");
      if (sh.includes('cat "$SHEP_SETTINGS.sum"')) return checked ? { code: 0, stdout: b64(sum(hostText) + "\n") } : { code: 3 };
      if (sh.includes('cat "$SHEP_SETTINGS"')) { if (flap) host.hostNode = null; return { code: 0, stdout: b64(hostText) }; }
      return { code: 3 };
    },
  };
  const sent: any[] = [];
  const s: any = new Sync(hub as any, host);
  s.write = async (_on: string, rel: string, t: string) => { if (rel.endsWith("shepherdr.json")) sent.push(JSON.parse(t)); };
  return { s, sent };
}
const { version: _v, ...laptopBase } = LAPTOP;

test("the 14:53 round: the link comes back while it reads, and no repo is lost on either side", async () => {
  writeSettingsFile(file, LAPTOP);
  const { s, sent } = laptop(HOST, laptopBase, { flap: true });
  await s.round();
  expect(s.last.error).toBeNull();
  for (const f of sent) expect(Object.keys(f.repos).sort()).toEqual(["/home/p/blog", "/home/p/shop"]);
  expect(Object.keys(JSON.parse(readFileSync(file, "utf8")).repos).sort()).toEqual(["fleet-box:/home/p/blog", "fleet-box:/home/p/shop"]);
});

test("a host that doesn't link this machine back keeps this machine's repos, as @<id>, and they come back by folder", async () => {
  const mine = { ...LAPTOP, repos: { ...LAPTOP.repos, "/Users/p/app": { tasks: { proof: true } } } };
  writeSettingsFile(file, mine);
  // the last round: the host had none of this machine's own repos yet
  const b = laptopBase;
  const { s, sent } = laptop(HOST, b, { hostLinks: {} });
  await s.round();
  expect(s.last.error).toBeNull();
  expect(sent.length).toBe(1);
  expect(sent[0].repos["@L:/Users/p/app"]).toEqual({ tasks: { proof: true } });
  // the next round reads them back as this machine's own, by their folder
  const { version: _x, ...both } = mine;
  const again = laptop(sent[0], both, { hostLinks: {} });
  writeSettingsFile(file, mine);
  await again.s.round();
  expect(JSON.parse(readFileSync(file, "utf8")).repos["/Users/p/app"]).toEqual({ tasks: { proof: true } });
  expect(Object.keys(JSON.parse(readFileSync(file, "utf8")).repos)).not.toContain("@L:/Users/p/app");
});

test("what the host keeps for a machine it no longer links stays there through this machine's round", async () => {
  const host = { ...HOST, repos: { ...HOST.repos, "gone-vm:/srv/api": { tasks: { merge: "ask" } } } };
  writeSettingsFile(file, { ...LAPTOP, everywhere: { tasks: { review_rounds: 3, merge: "auto" } } });
  const { s, sent } = laptop(host, laptopBase);
  await s.round();
  expect(s.last.error).toBeNull();
  expect(sent.length).toBe(1);
  expect(sent[0].everywhere.tasks.review_rounds).toBe(3);
  expect(sent[0].repos["gone-vm:/srv/api"]).toEqual({ tasks: { merge: "ask" } });
});

test("the settings file is written through .sync-tmp, never the fence's .host-tmp, here and on the host", async () => {
  const src = readFileSync(join(import.meta.dir, "sync.ts"), "utf8") + readFileSync(join(import.meta.dir, "serve-from.ts"), "utf8");
  expect(src).not.toMatch(/cat > "\$f\.host-tmp" && mv "\$f\.host-tmp" "\$f"'\s*\n\s*\+ ' && printf/);
  expect(src).toContain('cat > "$f.sync-tmp" && mv "$f.sync-tmp" "$f"');
  // the sync's own write of the host's file, run against a fenced throwaway file
  const argv: string[][] = [];
  const s: any = new Sync({ call: async (_m: string, a: any) => { argv.push(a.argv); return { code: 0 }; } } as any, {} as any);
  const env = { ...process.env };
  try {
    delete process.env.SHEPHERDR_TEST; process.env.NODE_ENV = "production";
    delete process.env.SHEPHERDR_DATA; delete process.env.HERDR_TASK_STORE; delete process.env.HERDR_TASK_THROWAWAY;
    await s.write("fleet-box", ".herdr/shepherdr.json", text(HOST));
  } finally {
    for (const k of Object.keys(process.env)) if (!(k in env)) delete process.env[k];
    Object.assign(process.env, env);
  }
  const script = argv[0]![2]!.split("\n").pop()!.replace(/^.*?f="\$SHEP_SETTINGS"; /, "");
  writeSettingsFile(file, WIPED);
  fence(file);
  const r = Bun.spawnSync(["sh", "-c", `f="$3"; ${script}`, "sh", argv[0]![4]!, argv[0]![5]!, file], { stdin: Buffer.from(text(HOST)), env: { PATH: process.env.PATH! } });
  expect(r.exitCode).toBe(0);
  expect(JSON.parse(readFileSync(file, "utf8"))).toEqual(HOST);
  expect(vouched(file)).toBe(true);
  expect(existsSync(`${file}.1`)).toBe(true);
});

test("relocateSettings with keep: a machine either side can't name goes as @<id> and comes back", () => {
  const me = { id: "L", links: { "fleet-box": "H" } }, hostNode = { id: "H", links: { vm: "V" } };
  const there = renamer(me, hostNode, true), back = renamer(hostNode, me, true);
  const local = { repos: { "/Users/p/app": { a: 1 }, "fleet-box:/home/p/shop": { b: 2 } }, machines: { local: { c: 3 } }, spaces: { sp1: { d: 4 } } };
  const onHost = relocateSettings(local, there);
  expect(Object.keys(onHost.repos).sort()).toEqual(["/home/p/shop", "@L:/Users/p/app"]);
  expect(relocateSettings(onHost, back)).toEqual({ ...local });
  // and the host's machine this one doesn't link
  const hostFile = { repos: { "vm:/srv/api": { e: 5 } } };
  expect(relocateSettings(relocateSettings(hostFile, back), there).repos).toEqual(hostFile.repos);
});
