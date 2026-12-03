import { afterEach, expect, test } from "bun:test";
import { chmodSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CONFIRM_SH, failAt, forget, keepRetry, listsSh, noted, onChange, putSh, ranThere, SAVES_THERE, save, savedBy, saveOrThrow, saveWarnings, storesFor, useStore, useThere, write } from "./saves.ts";
import { Keeper } from "./settings-keeper.ts";
import { PUSH } from "./settings.ts";
import { ANSWER } from "./asks.ts";
import { sum, sumHolds, vouched, writeSettingsFile } from "./settings-safe.ts";
import { Sync, writeThere } from "./sync.ts";
import { DATA } from "./paths.ts";
import { Inbox } from "./inbox.ts";
import { warningsOf } from "./next.ts";
import { when } from "../core/machines.js";

// The service's saves are confirmed, a failed one flagged (dmalis/shepherdr#599, the slice after the task list's): each
// record of the person's words or choices is written through saves.ts (a synced temp file, a rename, the folders
// synced), and one not saved or not confirmed shows in the warnings line until its next confirmed save.

const dir = () => mkdtempSync(join(tmpdir(), "saves-"));
const shut: string[] = [];
const readOnly = (d: string) => { chmodSync(d, 0o555); shut.push(d); };
afterEach(() => { failAt(null); forget(); for (const d of shut.splice(0)) chmodSync(d, 0o755); });

test("a save puts the whole record in place, leaves no temp file and keeps the mode asked for", () => {
  const d = dir(), f = join(d, "held.json");
  writeFileSync(f, "old");
  expect(write(f, '{"a":1}', 0o600)).toEqual({ saved: "saved" });
  expect(readFileSync(f, "utf8")).toBe('{"a":1}');
  expect(statSync(f).mode & 0o777).toBe(0o600);
  expect(readdirSync(d)).toEqual(["held.json"]);
});

test("each step runs in order: temp file written and synced, renamed, then its folder and those above it synced", () => {
  const d = dir(), f = join(d, "sent.json"), steps: string[] = [];
  failAt((s, p) => { steps.push(`${s}:${p === d ? "dir" : p === f ? "file" : p.startsWith(f) ? "tmp" : "up"}`); });
  write(f, "x");
  expect(steps.slice(0, 5)).toEqual(["temp-write:tmp", "file-sync:tmp", "replace:file", "dir-open:dir", "dir-sync:dir"]);
  expect(steps.some((s) => s.startsWith("dir-open:up"))).toBe(true);
});

test("a write that fails before the rename is not saved: the record on disk is as it was", () => {
  const d = dir(), f = join(d, "ask-ends.json");
  writeFileSync(f, "before");
  readOnly(d);
  const r = write(f, "after");
  expect(r.saved).toBe("not saved");
  expect(readFileSync(f, "utf8")).toBe("before");
  expect(readdirSync(d)).toEqual(["ask-ends.json"]);
});

test("a failed sync of the file is not saved either, and its temp file goes", () => {
  const d = dir(), f = join(d, "inbox.json");
  writeFileSync(f, "before");
  failAt((s) => { if (s === "file-sync") throw new Error("EIO"); });
  expect(write(f, "after").saved).toBe("not saved");
  expect(readFileSync(f, "utf8")).toBe("before");
  expect(readdirSync(d)).toEqual(["inbox.json"]);
});

test("a folder that can't be synced after the rename: the new record is in place, but not confirmed", () => {
  const d = dir(), f = join(d, "push.json");
  failAt((s) => { if (s === "dir-sync") throw new Error("EIO"); });
  const r = write(f, "after");
  expect(r.saved).toBe("not confirmed");
  expect(r.error?.message).toBe("EIO");
  expect(readFileSync(f, "utf8")).toBe("after");
});

test("a failed save shows once in the warnings line, naming the record and when it was last saved, until the next confirmed one", () => {
  const d = dir(), f = join(d, "held.json");
  let told = 0;
  const off = onChange(() => { told++; });
  const t = (h: number, m: number) => new Date(2026, 10, 30, h, m).getTime();
  try {
    expect(save("held", "Held messages", f, "1", 0o600, () => t(9, 5))).toBe("saved");
    expect(saveWarnings(t(9, 6))).toEqual([]);
    readOnly(d);
    expect(save("held", "Held messages", f, "2", 0o600, () => t(9, 12))).toBe("not saved");
    expect(save("held", "Held messages", f, "3", 0o600, () => t(9, 14))).toBe("not saved");
    const w = saveWarnings(t(9, 15));
    // one warning for the run of failures, from the first, with the last confirmed save
    expect(w).toEqual([{ id: `save:held:${t(9, 12)}`, kind: "save", text: "Held messages: not saved · last saved Mon 9:05am" }]);
    expect(readFileSync(f, "utf8")).toBe("1");
    chmodSync(d, 0o755);
    expect(save("held", "Held messages", f, "4", 0o600, () => t(9, 20))).toBe("saved");
    expect(saveWarnings(t(9, 21))).toEqual([]);
    expect(told).toBe(2); // it came, it went: the snapshot is built again each time
  } finally { off(); }
});

test("one not confirmed says so; a record never saved before says that", () => {
  const d = dir(), f = join(d, "sent.json");
  failAt((s) => { if (s === "dir-sync") throw new Error("EIO"); });
  const t = new Date(2026, 10, 30, 14, 2).getTime();
  expect(save("sent", "Sent messages", f, "{}", 0o600, () => t)).toBe("not confirmed");
  expect(saveWarnings(t)[0]!.text).toBe("Sent messages: save not confirmed · never saved before");
});

test("saveOrThrow: a record not saved tells the caller; one not confirmed is in place and goes on", () => {
  const d = dir(), f = join(d, "ans.json");
  readOnly(d);
  expect(() => saveOrThrow("answers", "Your answers", f, "allow")).toThrow(/Your answers: not saved/);
  chmodSync(d, 0o755);
  failAt((s) => { if (s === "dir-sync") throw new Error("EIO"); });
  expect(saveOrThrow("answers", "Your answers", f, "allow")).toBe("not confirmed");
  expect(readFileSync(f, "utf8")).toBe("allow");
});

test("the settings file: a write it can't make throws as before and is flagged as Settings", () => {
  const d = dir(), f = join(d, "settings.json");
  writeSettingsFile(f, { version: 1, tasks: { review: "on" } }, { mode: 0o600 });
  expect(JSON.parse(readFileSync(f, "utf8")).tasks.review).toBe("on");
  expect(existsSync(`${f}.sum`)).toBe(true);
  failAt((s, p) => { if (s === "temp-write" && !p.includes(".sum.")) throw new Error("ENOSPC"); });
  expect(() => writeSettingsFile(f, { version: 1, tasks: { review: "off" } }, { mode: 0o600 })).toThrow(/Settings: not saved/);
  expect(JSON.parse(readFileSync(f, "utf8")).tasks.review).toBe("on");
  expect(saveWarnings().map((w) => w.id)).toEqual([expect.stringMatching(/^save:settings:/)]);
  failAt(null);
  writeSettingsFile(f, { version: 1, tasks: { review: "off" } }, { mode: 0o600 });
  expect(saveWarnings()).toEqual([]);
});

test("the settings file in a folder it can't write: the copy it keeps first fails, and that is flagged too", () => {
  const d = dir(), f = join(d, "settings.json");
  writeSettingsFile(f, { version: 1, tasks: { review: "on" } }, { mode: 0o600 });
  forget();
  readOnly(d);
  expect(() => writeSettingsFile(f, { version: 1, tasks: { review: "off" } }, { mode: 0o600 })).toThrow();
  expect(saveWarnings().map((w) => w.text)).toEqual([expect.stringMatching(/^Settings: not saved · last saved /)]);
});

test("the settings file: a checksum it can't write stops the write with the file as it was, still vouched", () => {
  const d = dir(), f = join(d, "settings.json");
  writeSettingsFile(f, { version: 1, tasks: { review: "on" } }, { mode: 0o600 });
  const before = readFileSync(f, "utf8");
  failAt((s, p) => { if (s === "replace" && p === `${f}.sum`) throw new Error("ENOSPC"); });
  expect(() => writeSettingsFile(f, { version: 1, tasks: { review: "off" } }, { reset: true, mode: 0o600 })).toThrow(/Settings: not saved/);
  expect(readFileSync(f, "utf8")).toBe(before);
  expect(vouched(f)).toBe(true);   // the keeper has nothing to put back over it
  failAt(null);
  writeSettingsFile(f, { version: 1, tasks: { review: "off" } }, { reset: true, mode: 0o600 });
  expect(vouched(f)).toBe(true);
  expect(saveWarnings()).toEqual([]);
});

test("the settings file: one it can't write after its checksum is as it was, so the keeper's last copy matches it", () => {
  const d = dir(), f = join(d, "settings.json");
  writeSettingsFile(f, { version: 1, tasks: { review: "on" } }, { mode: 0o600 });
  const before = readFileSync(f, "utf8");
  failAt((s, p) => { if (s === "replace" && p === f) throw new Error("ENOSPC"); });
  expect(() => writeSettingsFile(f, { version: 1, tasks: { review: "off" } }, { reset: true, mode: 0o600 })).toThrow(/Settings: not saved/);
  expect(readFileSync(f, "utf8")).toBe(before);
  // its checksum saved: one warning for Settings still, from the file's own failure
  expect(saveWarnings().map((w) => w.text)).toEqual([expect.stringMatching(/^Settings: not saved · /)]);
});

test("two files of one kind: one saved doesn't clear the other's warning", () => {
  const d = dir(), level = join(d, "push-levels.json"), subs = join(d, "push.json");
  failAt((s, p) => { if (s === "replace" && p === level) throw new Error("EIO"); });
  expect(save("notifications", "Notification settings", level, "off")).toBe("not saved");
  failAt(null);
  expect(save("notifications", "Notification settings", subs, "[]")).toBe("saved");
  expect(saveWarnings().map((w) => w.text)).toEqual([expect.stringMatching(/^Notification settings: not saved/)]);
  expect(save("notifications", "Notification settings", level, "on")).toBe("saved");
  expect(saveWarnings()).toEqual([]);
});

test("a record that is a link (the layout's link for older copies) is written through: the link stays a link", () => {
  const d = dir(), real = join(d, "config"), old = join(d, "old");
  mkdirSync(real); mkdirSync(old);
  writeFileSync(join(real, "model-picks.json"), "{}");
  symlinkSync(join(real, "model-picks.json"), join(old, "model-picks.json"));
  const synced: string[] = [];
  failAt((s, p) => { if (s === "dir-sync") synced.push(p); });
  expect(save("model-picks", "Pinned models", join(old, "model-picks.json"), '{"pinned":["x"]}')).toBe("saved");
  expect(lstatSync(join(old, "model-picks.json")).isSymbolicLink()).toBe(true);
  expect(readFileSync(join(real, "model-picks.json"), "utf8")).toBe('{"pinned":["x"]}');
  expect(synced).toContain(real);
  expect(synced).toContain(old);
});

test("a record in a linked folder: the folders above the real one are synced too", () => {
  const d = dir(), store = join(d, "disk", "store"), link = join(d, "home", "link");
  mkdirSync(join(store, "nested"), { recursive: true }); mkdirSync(join(d, "home"));
  symlinkSync(store, link);
  const synced: string[] = [];
  failAt((s, p) => { if (s === "dir-sync" || s === "dir-open") synced.push(`${s}:${p}`); });
  expect(write(join(link, "nested", "held.json"), "[]")).toEqual({ saved: "saved" });
  expect(synced).toContain(`dir-sync:${join(link, "nested")}`);
  expect(synced).toContain(`dir-open:${join(d, "disk")}`);   // the real store's parent, not on the written path
  expect(synced).toContain(`dir-open:${join(d, "home")}`);   // the link's own folder
});

test("a restart keeps what still waits: one not confirmed is confirmed first (cleared when it can be), one not saved stays", () => {
  const d = dir(), kept = join(d, "saves.json"), a = join(d, "held.json"), b = join(d, "sent.json");
  writeFileSync(b, "old");
  useStore([kept]);
  failAt((s) => { if (s === "dir-sync") throw new Error("EIO"); });
  expect(save("held", "Held messages", a, "[1]", undefined, () => 1_000)).toBe("not confirmed");
  failAt((s, p) => { if (s === "replace" && p === b) throw new Error("ENOSPC"); });
  expect(save("sent", "Sent messages", b, "new", undefined, () => 2_000)).toBe("not saved");
  // a new process: still failing to sync, both come back as they were
  failAt((s) => { if (s === "dir-sync") throw new Error("EIO"); });
  forget(); useStore([kept]);
  expect(saveWarnings().map((w) => w.id).sort()).toEqual(["save:held:1000", "save:sent:2000"]);
  // the disk syncs again: the save left in place is confirmed at start, the one not saved still waits for its next save
  failAt(null);
  forget(); useStore([kept]);
  expect(saveWarnings().map((w) => w.id)).toEqual(["save:sent:2000"]);
  expect(saveWarnings()[0]!.text).toMatch(/^Sent messages: not saved · last saved /);
});

test("on another machine: the script syncs the record there, exit 5 when it can't; how it went is noted here", () => {
  const d = dir(), f = join(d, "settings.json");
  writeFileSync(f, "{}");
  const run = (args: string[]) => Bun.spawnSync(["sh", "-c", `${CONFIRM_SH}confirm "$@"; exit 0`, "sh", ...args]).exitCode;
  expect(run([f, d])).toBe(0);
  expect(run([join(d, "gone")])).toBe(5);
  expect(savedBy(0)).toBe("saved");
  expect(savedBy(5)).toBe("not confirmed");
  expect(savedBy(1)).toBe("not saved");
  expect(savedBy(6)).toBeNull();
  noted("answers", "Your answers", "answers:vm:answers/1", { saved: "not confirmed", error: new Error("exit 5 on vm") }, () => 5_000);
  expect(saveWarnings()).toEqual([{ id: "save:answers:5000", kind: "save", text: "Your answers: save not confirmed · last save unknown" }]);
  noted("answers", "Your answers", "answers:vm:answers/1", { saved: "saved" });
  expect(saveWarnings()).toEqual([]);
});

test("the first save this run that isn't confirmed names when the record was saved before it, not its own moment", () => {
  const d = dir(), f = join(d, "ask-ends.json");
  writeFileSync(f, "[]");
  const before = statSync(f).mtimeMs;
  failAt((s) => { if (s === "dir-sync") throw new Error("EIO"); });
  const now = before + 3 * 86_400_000;
  expect(save("asks", "Closed questions", f, "[1]", undefined, () => now)).toBe("not confirmed");
  expect(saveWarnings(now)[0]!.text).toBe(`Closed questions: save not confirmed · last saved ${when(before)}`);
});

test("the alerts list: a read mark it can't keep shows in the warnings line the snapshot carries", () => {
  const d = dir(), f = join(d, "inbox.json");
  mkdirSync(d, { recursive: true });
  const box = new Inbox(f);
  box.record(null, new Map([["a", { title: "Ready", body: "x", tag: "t", topic: "ready" }]])); // the start: nothing new
  readOnly(d);
  box.record(new Map(), new Map([["b", { title: "Ready", body: "y", tag: "u", topic: "ready" }]]));
  const w = warningsOf({ machines: [] } as any, []);
  expect(w.filter((x) => x.kind === "save").map((x) => x.text)).toEqual([expect.stringMatching(/^Alerts list: not saved · /)]);
});

test("the settings file: a reset the keeper hasn't seen yet stands when the next write fails, its checksum holding both sums", () => {
  const d = dir(), f = join(d, "settings.json");
  writeSettingsFile(f, { version: 1, tasks: { review: "on" }, shortcuts: { a: "x" } }, { mode: 0o600 });
  const k = new Keeper(() => f, join(d, "settings-last.json"), () => [], 0);
  k.check(true);   // its last copy holds the shortcuts
  writeSettingsFile(f, { version: 1, tasks: { review: "on" } }, { reset: true, mode: 0o600 });   // a reset, confirmed
  const reset = readFileSync(f, "utf8");
  failAt((s, p) => { if (s === "replace" && p === f) throw new Error("ENOSPC"); });
  expect(() => writeSettingsFile(f, { version: 1, tasks: { review: "off" } }, { mode: 0o600 })).toThrow(/Settings: not saved/);
  failAt(null);
  expect(readFileSync(`${f}.sum`, "utf8").trim().split("\n")).toHaveLength(2);
  expect(vouched(f)).toBe(true);
  expect(k.check()).toBeNull();   // nothing put back over the reset
  expect(readFileSync(f, "utf8")).toBe(reset);
  // one that goes through: its checksum holds its own sum alone
  writeSettingsFile(f, { version: 1, tasks: { review: "off" } }, { mode: 0o600 });
  expect(readFileSync(`${f}.sum`, "utf8").trim().split("\n")).toHaveLength(1);
  expect(vouched(f)).toBe(true);
});

test("a restart that finds the record without the save it wasn't sure of: not saved, never cleared", () => {
  const d = dir(), kept = join(d, "saves.json"), a = join(d, "held.json");
  writeFileSync(a, "[0]");
  useStore([kept]);
  failAt((s) => { if (s === "dir-sync") throw new Error("EIO"); });
  expect(save("held", "Held messages", a, "[1]", undefined, () => 1_000)).toBe("not confirmed");
  failAt(null);
  writeFileSync(a, "[0]");   // a power cut took the rename back
  forget(); useStore([kept]);
  expect(saveWarnings().map((w) => [w.id, w.text.split(" · ")[0]])).toEqual([["save:held:1000", "Held messages: not saved"]]);
  // and so it stays across the next restart, until a save of its own
  forget(); useStore([kept]);
  expect(saveWarnings().map((w) => w.id)).toEqual(["save:held:1000"]);
  expect(save("held", "Held messages", a, "[1]")).toBe("saved");
  expect(saveWarnings()).toEqual([]);
});

test("the list of saves still waiting is kept twice, one copy off the data disk: either brings it back", () => {
  const d = dir(), data = join(d, "data"), run = join(d, "run");
  mkdirSync(data); mkdirSync(run);
  const files = storesFor(data, { XDG_RUNTIME_DIR: run });
  expect(files[0]).toBe(join(data, "saves.json"));
  expect(files[1]!.startsWith(join(run, "shepherdr-saves-"))).toBe(true);
  expect(storesFor(data, {})[1]!.startsWith(tmpdir())).toBe(true);
  expect(storesFor(join(d, "other"), { XDG_RUNTIME_DIR: run })[1]).not.toBe(files[1]);   // one per service
  useStore(files);
  failAt((s, p) => { if (s === "replace" && p.endsWith("sent.json")) throw new Error("ENOSPC"); });
  expect(save("sent", "Sent messages", join(data, "sent.json"), "[1]", undefined, () => 2_000)).toBe("not saved");
  failAt(null);
  rmSync(files[0]!);   // the data disk lost its copy
  forget(); useStore(files);
  expect(saveWarnings().map((w) => w.id)).toEqual(["save:sent:2000"]);
});

test("a record the layout moved is the same record: its save at the new place clears the old place's warning", () => {
  const d = dir(), old = join(d, "old", "model-picks.json"), moved = join(d, "new", "model-picks.json");
  mkdirSync(join(d, "old")); mkdirSync(join(d, "new"));
  failAt((s, p) => { if (s === "replace" && p === old) throw new Error("EIO"); });
  expect(save("model-picks", "Pinned models", old, "{}")).toBe("not saved");
  failAt(null);
  expect(save("model-picks", "Pinned models", moved, "{}")).toBe("saved");
  expect(saveWarnings()).toEqual([]);
});

test("on another machine: each temp file is synced before its rename; one that can't be is not saved, the record as it was", () => {
  const d = dir(), f = join(d, "settings.json");
  writeFileSync(f, "old");
  const run = (pre: string) => Bun.spawnSync(["sh", "-c", `${CONFIRM_SH}${pre}${putSh("$1")}; confirm "$(dirname "$1")"`, "sh", f], { stdin: Buffer.from("new") }).exitCode;
  expect(run("synced() { return 1; }; ")).toBe(1);
  expect(readFileSync(f, "utf8")).toBe("old");
  expect(readdirSync(d)).toEqual(["settings.json"]);
  expect(run("")).toBe(0);
  expect(readFileSync(f, "utf8")).toBe("new");
});

/** Runs a script for another machine, recording what it syncs. PATH's `sync` may flush the whole disk (uutils' does
 *  for a named file, macOS's always): any run of it is logged. python3 is the real one, each fsync it makes logged as
 *  the file it was on (EIO when FSYNC_FAILS). */
function traced() {
  const d = dir(), bin = join(d, "bin"), log = join(d, "calls");
  mkdirSync(bin);
  writeFileSync(join(bin, "sync"), `#!/bin/sh\necho "sync $*" >> '${log}'\n`, { mode: 0o755 });
  writeFileSync(join(bin, "python3"), [`#!${Bun.which("python3")}`, "import os, sys", "real = os.fsync", "def fsync(fd):",
    "    st = os.fstat(fd)", `    open(${JSON.stringify(log)}, 'a').write('fsync %d:%d\\n' % (st.st_dev, st.st_ino))`,
    "    if os.environ.get('FSYNC_FAILS'): raise OSError(5, 'EIO')", "    real(fd)", "os.fsync = fsync",
    "at = sys.argv.index('-c')", "code, sys.argv = sys.argv[at + 1], ['-c', *sys.argv[at + 2:]]", "exec(code, {})", ""].join("\n"), { mode: 0o755 });
  return (script: string, args: string[], env: Record<string, string> = {}, stdin = "") => {
    rmSync(log, { force: true });
    const code = Bun.spawnSync(["sh", "-c", script, "sh", ...args], { env: { ...process.env, PATH: `${bin}:${process.env.PATH}`, ...env }, stdin: Buffer.from(stdin) }).exitCode;
    return { code, calls: existsSync(log) ? readFileSync(log, "utf8").trim().split("\n") : [] };
  };
}
const fsynced = (p: string) => `fsync ${statSync(p).dev}:${statSync(p).ino}`;

test("on another machine: confirm fsyncs the record and its folder and nothing else, never the whole disk", () => {
  const d = dir(), f = join(d, "settings.json"), run = traced();
  writeFileSync(f, "{}");
  const confirm = (paths: string[], env?: Record<string, string>) => run(`${CONFIRM_SH}confirm "$@"; exit 0`, paths, env);
  expect(confirm([f, d])).toEqual({ code: 0, calls: [fsynced(f), fsynced(d)] });
  expect(confirm([f, d], { FSYNC_FAILS: "1" }).code).toBe(5);
  expect(confirm([join(d, "gone"), d]).code).toBe(5);
  if (process.getuid?.() !== 0) {   // root opens anything
    chmodSync(f, 0o000);
    expect(confirm([f, d]).code).toBe(5);
  }
});

test("on another machine: a first save syncs each folder it had to make too, so a crash can't drop the new record", () => {
  const run = traced();
  const push = `f="$F"; ${PUSH.split('f="$SHEP_SETTINGS"; ')[1]}`;
  // each of the two writers of a record there, into two folders neither of which is there yet
  const writers: [string, (f: string, body: string, env?: Record<string, string>) => ReturnType<typeof run>][] = [
    ["settings push", (f, body, env) => run(push, [body], { F: f, ...env })],
    ["host write", (f, body, env) => run(writeThere("notes"), [f, ""], env, body)],
  ];
  for (const [name, write] of writers) {
    const d = dir(), a = join(d, "a"), b = join(a, "b"), f = join(b, "record");
    // a new folder that can't be synced: not saved, and none left for the next try to take as already on disk
    expect([name, write(f, "one", { FSYNC_FAILS: "1" }).code, existsSync(a)]).toEqual([name, 1, false]);
    const first = write(f, "one");
    expect([name, first]).toEqual([name, { code: 0, calls: [fsynced(d), fsynced(a), fsynced(f), fsynced(b)] }]);
    // folders already there: the record and its folder alone
    writeFileSync(f, JSON.stringify({ pushed_from: "herdr-app" }));   // the push writes only over a copy of its own
    const next = write(f, "two");
    expect([name, next]).toEqual([name, { code: 0, calls: [fsynced(f), fsynced(b)] }]);
  }
  // an answer there makes the folders it is linked into: their parent is synced for each
  const home = dir(), asks = join(home, "data", "chat-asks");
  mkdirSync(asks, { recursive: true });
  const answer = run(ANSWER, ["s1", ""], { HERDR_APP_HOME: home });
  expect(answer).toEqual({ code: 3, calls: [fsynced(asks), fsynced(asks)] });   // 3: no request waits
});

test("the push there: a machine that keeps its own file had nothing written; one already holding the copy is confirmed again", () => {
  const d = dir(), f = join(d, "settings.json"), body = JSON.stringify({ pushed_from: "herdr-app", n: 1 });
  const run = () => Bun.spawnSync(["sh", "-c", `f="${f}"; ${PUSH.split('f="$SHEP_SETTINGS"; ')[1]}`, "sh", body]).exitCode;
  writeFileSync(f, "{}");
  expect(run()).toBe(6);
  expect(savedBy(6)).toBeNull();
  expect(ranThere("settings", "Settings", "vm", "settings", 6)).toBeNull();
  expect(saveWarnings()).toEqual([]);
  writeFileSync(f, body + "\n");
  expect(run()).toBe(0);
  chmodSync(d, 0o311); shut.push(d);   // its folder can't be opened to sync: not confirmed, though the bytes match
  expect(run()).toBe(5);
});

test("another machine's saves still waiting show in the serving app, until that machine's list clears", () => {
  expect(SAVES_THERE).toContain(listsSh('"$SHEP_SERVICE"'));
  const list = (recs: object, at = 1) => JSON.stringify({ at, recs }) + "\n--saves-copy--\n";
  useThere("laptop", list({ "settings:laptop:settings": { kind: "settings", what: "Settings", failed: { how: "not saved", since: 7_000, why: "exit 1" } } }));
  expect(saveWarnings()).toEqual([{ id: "save:settings:7000", kind: "save", text: "Settings: not saved · last save unknown" }]);
  useThere("laptop", list({ junk: { nope: 1 } }, 2));
  expect(saveWarnings()).toEqual([]);
  // a write there noted here by its exit code, by kind, machine and record
  expect(ranThere("settings", "Settings", "vm", "settings", 1, () => 8_000)).toBe("not saved");
  expect(saveWarnings().map((w) => w.id)).toEqual(["save:settings:8000"]);
  expect(ranThere("settings", "Settings", "vm", "settings", 0)).toBe("saved");
  expect(saveWarnings()).toEqual([]);
});

test("the linked sync trusts a host checksum that holds both sums: a confirmed reset there isn't written back", async () => {
  const d = dir(), f = join(d, "settings.json"), was = process.env.SHEPHERDR_TASK_SETTINGS, base = join(DATA, "host-base.json");
  const two = { version: 1, everywhere: { tasks: { merge: "auto" } }, repos: { "/srv/shop": { tasks: { proof: true } }, "/srv/blog": { triage: { on: true } } } };
  const reset = JSON.stringify({ version: 1, everywhere: { tasks: { merge: "auto" } } }, null, 2) + "\n";
  process.env.SHEPHERDR_TASK_SETTINGS = f;
  try {
    writeSettingsFile(f, two, { mode: 0o600 });
    const { version: _v, ...settled } = two;
    writeFileSync(base, JSON.stringify({ settings: settled, templates: { "assistant.md": null, "worker.md": null, "reviewer.md": null } }));
    // the host: the reset in place, its next write failed after its checksum (the reset's sum and the one never written)
    const hostSum = `${sum(reset)}\n${sum("{}")}\n`;
    const b64 = (s: string) => Buffer.from(s).toString("base64");
    const hub = { call: async (_m: string, a: any) => {
      const sh = a.argv?.[2] ?? "";
      if (sh.includes('cat "$SHEP_SETTINGS.sum"')) return { code: 0, stdout: b64(hostSum) };
      if (sh.includes('cat "$SHEP_SETTINGS"')) return { code: 0, stdout: b64(reset) };
      return { code: 3 };
    } };
    const same = (m: string | null) => m;
    const s: any = new Sync(hub as any, { serving: () => false, reachable: () => true, hubName: () => "box", hostNode: { id: "h", settingsGuard: 1 }, fromHost: () => same, toHost: () => same } as any);
    const sent: string[] = [];
    s.write = async (_on: string, rel: string, text: string) => { if (rel.endsWith("shepherdr.json")) sent.push(text); };
    await s.round();
    expect(s.last.error).toBeNull();
    expect(sent.map((t) => JSON.parse(t).repos ?? {})).not.toContainEqual(expect.objectContaining({ "/srv/shop": expect.anything() }));   // not sent back
    expect(JSON.parse(readFileSync(f, "utf8")).repos ?? {}).toEqual({});
    expect(sumHolds(hostSum, reset)).toBe(true);
    expect(sumHolds(`${sum("{}")}\n`, reset)).toBe(false);
  } finally { process.env.SHEPHERDR_TASK_SETTINGS = was; rmSync(base, { force: true }); }
});

test("the linked writer keeps the host's settings file vouched for throughout: a step that fails never leaves it unchecked", () => {
  const d = dir(), f = join(d, "settings.json"), cnt = join(d, "n");
  const old = JSON.stringify({ version: 1, repos: { a: {}, b: {} } }) + "\n", next = JSON.stringify({ version: 1, repos: {} }) + "\n";
  // `mv` fails on the nth rename onto a name ending in $FAIL (a fault there, as ENOSPC would be)
  const fake = `mv() { case "$3" in *"$FAIL") c=$(( $(cat "$CNT") + 1 )); echo $c > "$CNT"; [ "$c" = "$NTH" ] && return 1;; esac; command mv "$@"; }; `;
  const run = (fail: string, nth: number) => {
    writeFileSync(f, old); writeFileSync(`${f}.sum`, sum(old) + "\n"); writeFileSync(cnt, "0");
    return Bun.spawnSync(["sh", "-c", fake + writeThere(".herdr/shepherdr.json"), "sh", ".herdr/shepherdr.json", sum(next)],
      { env: { ...process.env, SHEPHERDR_TASK_SETTINGS: f, FAIL: fail, NTH: String(nth), CNT: cnt }, stdin: Buffer.from(next) }).exitCode;
  };
  const left = () => readdirSync(d).filter((n) => n.includes("tmp"));
  // its checksum can't be written first: nothing changed
  expect(run(".sum", 1)).toBe(1);
  expect(readFileSync(f, "utf8")).toBe(old); expect(vouched(f)).toBe(true); expect(left()).toEqual([]);
  // the file can't be: the old one, vouched for by the checksum holding both
  expect(run("settings.json", 1)).toBe(1);
  expect(readFileSync(f, "utf8")).toBe(old); expect(vouched(f)).toBe(true); expect(left()).toEqual([]);
  // the checksum's last step can't be: the new file, still vouched for
  expect(run(".sum", 2)).toBe(0);
  expect(readFileSync(f, "utf8")).toBe(next); expect(vouched(f)).toBe(true); expect(left()).toEqual([]);
  // every step: the new file, its own sum alone
  expect(run("none", 1)).toBe(0);
  expect(readFileSync(f, "utf8")).toBe(next);
  expect(readFileSync(`${f}.sum`, "utf8")).toBe(sum(next) + "\n");
});

test("copies of the list that disagree after a crash: the newer wins, so a cleared warning stays cleared", () => {
  const d = dir(), data = join(d, "data"), run = join(d, "run"), rec = join(data, "sent.json");
  mkdirSync(data); mkdirSync(run);
  const files = storesFor(data, { XDG_RUNTIME_DIR: run });
  useStore(files);
  failAt((s, p) => { if (s === "replace" && p === rec) throw new Error("ENOSPC"); });
  expect(save("sent", "Sent messages", rec, "[1]", undefined, () => 2_000)).toBe("not saved");
  // the retry is saved, but the spare copy of the list can't be written: it still holds the warning
  failAt((s, p) => { if (s === "replace" && p === files[1]) throw new Error("EIO"); });
  expect(save("sent", "Sent messages", rec, "[1]")).toBe("saved");
  failAt(null);
  expect(JSON.parse(readFileSync(files[1]!, "utf8")).recs).not.toEqual({});
  forget(); useStore(files);
  expect(saveWarnings()).toEqual([]);
  expect(JSON.parse(readFileSync(files[1]!, "utf8")).recs).toEqual({});   // brought up to date at start
});

test("a copy of the list a restart can't read: it says earlier warnings may be lost, instead of nothing", () => {
  const d = dir(), files = [join(d, "saves.json"), join(d, "spare.json")];
  writeFileSync(files[0]!, '{"at": 5, "recs": {"sent:sent.json": ');   // cut short
  useStore(files, () => 9_000);
  expect(saveWarnings()).toEqual([{ id: "save:list:9000", kind: "save", text: "Earlier save warnings: unreadable after a restart" }]);
  // rewritten whole at start: the next restart reads it
  forget(); useStore(files);
  expect(saveWarnings()).toEqual([]);
});

test("another machine's list is read from either copy there: one its data disk couldn't keep still reaches the serving app", () => {
  const d = dir(), data = join(d, "data"), run = join(d, "run"), rec = join(data, "settings.json");
  mkdirSync(data); mkdirSync(run);
  const files = storesFor(data, { XDG_RUNTIME_DIR: run });
  // that machine: its record and the list in its data folder can't be written; the spare can
  useStore(files);
  failAt((s, p) => { if (s === "replace" && (p === rec || p === files[0])) throw new Error("ENOSPC"); });
  expect(save("settings", "Settings", rec, "{}", undefined, () => 4_000)).toBe("not saved");
  failAt(null);
  expect(JSON.parse(readFileSync(files[0]!, "utf8")).recs).toEqual({});   // as it was at start
  const out = Bun.spawnSync(["sh", "-c", listsSh('"$1"'), "sh", data], { env: { ...process.env, XDG_RUNTIME_DIR: run } }).stdout.toString();
  forget();
  // the serving one
  useThere("laptop", out);
  expect(saveWarnings().map((w) => w.id)).toEqual(["save:settings:4000"]);
  // a read it can't make sense of keeps what was known; one with no list there clears it
  useThere("laptop", "garbage");
  expect(saveWarnings().map((w) => w.id)).toEqual(["save:settings:4000"]);
  useThere("laptop", "");
  expect(saveWarnings()).toEqual([]);
});

test("a repair over a wipe the keeper hasn't put back, failing, never vouches for the wipe: here or on the serving machine", () => {
  const d = dir(), f = join(d, "settings.json");
  const full = JSON.stringify({ version: 1, repos: { a: {}, b: {} } }) + "\n", wiped = JSON.stringify({ version: 1 }) + "\n";
  // the file lost its repos; its checksum is still the full one's (unchecked)
  const start = () => { writeFileSync(f, wiped); writeFileSync(`${f}.sum`, sum(full) + "\n"); expect(vouched(f)).toBe(false); };
  // on the serving machine, the linked service's repair: the file's rename fails
  start();
  const fake = `mv() { case "$3" in *settings.json) return 1;; esac; command mv "$@"; }; `;
  const code = Bun.spawnSync(["sh", "-c", fake + writeThere(".herdr/shepherdr.json"), "sh", ".herdr/shepherdr.json", sum(full)],
    { env: { ...process.env, SHEPHERDR_TASK_SETTINGS: f }, stdin: Buffer.from(full) }).exitCode;
  expect(code).toBe(1);
  expect(readFileSync(f, "utf8")).toBe(wiped);
  expect(vouched(f)).toBe(false);   // a linked sync still doesn't trust it
  expect(sumHolds(readFileSync(`${f}.sum`, "utf8"), wiped)).toBe(false);
  // here, the same
  start();
  failAt((s, p) => { if (s === "replace" && p === f) throw new Error("ENOSPC"); });
  expect(() => writeSettingsFile(f, JSON.parse(full), { mode: 0o600 })).toThrow(/Settings: not saved/);
  failAt(null);
  expect(readFileSync(f, "utf8")).toBe(wiped);
  expect(vouched(f)).toBe(false);
});

test("a newer copy of the list a restart can't read is kept aside, never written over by an older one", () => {
  const d = dir(), files = [join(d, "saves.json"), join(d, "spare.json")];
  const held = JSON.stringify({ at: 9, recs: { "sent:sent.json": { kind: "sent", what: "Sent messages", failed: { since: 1, how: "not saved" } } } });
  writeFileSync(files[0]!, JSON.stringify({ at: 1, recs: {} }));
  writeFileSync(files[1]!, held);
  chmodSync(files[1]!, 0o000);
  useStore(files, () => 7_000);
  expect(saveWarnings().map((w) => w.text)).toEqual(["Earlier save warnings: unreadable after a restart"]);
  const aside = readdirSync(d).filter((n) => n.startsWith("spare.json.unreadable-"));
  expect(aside).toHaveLength(1);
  chmodSync(join(d, aside[0]!), 0o600);
  expect(readFileSync(join(d, aside[0]!), "utf8")).toBe(held);   // what it held, for recovery
  expect(JSON.parse(readFileSync(files[1]!, "utf8")).at).toBeGreaterThan(9);   // a fresh copy in its place
});

test("a list no copy of which could be written is tried again, so a restart still finds it", async () => {
  const d = dir(), files = [join(d, "saves.json"), join(d, "spare.json")], rec = join(d, "sent.json");
  useStore(files);
  keepRetry.ms = 20;
  try {
    failAt((s, p) => { if (s === "replace") throw new Error("ENOSPC"); });
    expect(save("sent", "Sent messages", rec, "[1]", undefined, () => 3_000)).toBe("not saved");
    expect(JSON.parse(readFileSync(files[0]!, "utf8")).recs).toEqual({});
    failAt(null);
    await Bun.sleep(80);
    forget(); useStore(files);
    expect(saveWarnings().map((w) => w.id)).toEqual(["save:sent:3000"]);
  } finally { keepRetry.ms = 30_000; }
});

test("another machine's copy that can't be read there keeps what the serving app knew, not an older copy's nothing", () => {
  const d = dir(), data = join(d, "data"), run = join(d, "run");
  mkdirSync(data); mkdirSync(run);
  const files = storesFor(data, { XDG_RUNTIME_DIR: run });
  writeFileSync(files[0]!, JSON.stringify({ at: 1, recs: {} }));
  writeFileSync(files[1]!, JSON.stringify({ at: 5, recs: { "settings:settings.json": { kind: "settings", what: "Settings", failed: { since: 4_000, how: "not saved" } } } }));
  const read = () => Bun.spawnSync(["sh", "-c", listsSh('"$1"'), "sh", data], { env: { ...process.env, XDG_RUNTIME_DIR: run } });
  useThere("laptop", read().stdout.toString());
  expect(saveWarnings().map((w) => w.id)).toEqual(["save:settings:4000"]);
  chmodSync(files[1]!, 0o000); shut.push(files[1]!);
  const r = read();
  expect(r.exitCode).toBe(0);
  useThere("laptop", r.stdout.toString());
  expect(saveWarnings().map((w) => w.id)).toEqual(["save:settings:4000"]);
});

// ---- the seams the slice hangs on in upstream's service: a sync that moves one shows here at once --------------------
const src = (f: string) => readFileSync(join(import.meta.dir, f), "utf8");

test("every record of the person's words or choices is written through saves.ts", () => {
  const uses: [string, RegExp][] = [
    ["asks.ts", /save\("asks", "Closed questions", ENDS,/],
    ["actions.ts", /save\("held", "Held messages", HELD_FILE\(\),/],
    ["send-once.ts", /keep\("sent", "Sent messages", FILE\(\),/],
    ["settings-safe.ts", /saveOrThrow\("settings", "Settings", `\$\{path\}\.sum`, \[was, sum\(text\)\]\.filter\(Boolean\)\.join\("\\n"\) \+ "\\n", 0o600\);\n\s*saveOrThrow\("settings", "Settings", path, text, mode\);\n\s*const r = write\(`\$\{path\}\.sum`, sum\(text\) \+ "\\n", 0o600\)/],
    ["settings-safe.ts", /return sumHolds\(readFileSync\(`\$\{path\}\.sum`, "utf8"\), readFileSync\(path, "utf8"\)\)/],
    ["settings.ts", /saveOrThrow\("templates", "Instructions", file, text\)/],
    ["sync.ts", /writeAtomic\(path, next, true\)/],
    ["inbox.ts", /keep\("alerts", "Alerts list", this\.file,/],
    ["agents.ts", /private get picksPath\(\) \{ return where\(\)\["model-picks"\]; \}/],
    ["agents.ts", /saveOrThrow\("model-picks", "Pinned models", path,/],
    ["triage.ts", /saveOrThrow\("triage-yes", "Triage yeses", path,/],
    ["push.ts", /saveOrThrow\("notifications", "Notification settings", this\.file,/],
    ["mcp/records.ts", /saveOrThrow\("app-allow", "Apps allowed", allowPath\(data\),/],
    ["screens.ts", /save\("hands", "Hand-over answers", file\(name, "\.hands"\),/],
    // on another machine: synced there, how it went noted here
    ["sync.ts", /argv: \["sh", "-c", writeThere\(rel\), "sh", rel, sum\(text\)\]/],
    ["sync.ts", /const trustThere = text !== null && sumHolds\(await this\.readSum\(on\), text\);/],
    ["sync.ts", /ranThere\(kind, what, on, rel, r\.code\)/],
    ["settings.ts", /\$\{putSh\("\$f", "printf '%s\\\\n' \\"\$1\\"", "tmp"\)\}\nconfirm "\$\(dirname "\$f"\)"`/],
    ["main.ts", /ranThere\("settings", "Settings", m, "settings", r\.code\)/],
    ["main.ts", /if \(r\.code === 0\) useThere\(m, r\.stdout\)/],
  ];
  for (const [f, re] of uses) expect(`${f}: ${re.test(src(f))}`).toBe(`${f}: true`);
  expect(src("next.ts")).toContain("out.push(...saveWarnings());");
  expect(src("main.ts")).toContain("onSaveChange(() => model.rebuild());");
  expect(src("main.ts")).toContain("keepSaves(storesFor(DATA));");
});

test("the app: a save warning has its own mark in the list, and the line's words wrap to a second line before they're cut", () => {
  expect(src("../web/src/warnings.tsx")).toContain("w.kind === 'save' ? ('warn' as const)");
  // design.md, Banners: the warnings line's words are a button; they wrap as every banner's do, so "last saved" shows
  expect(src("../web/src/ds.css")).toContain("\n.banner>button.n{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;white-space:normal;overflow-wrap:anywhere}\n");
});
