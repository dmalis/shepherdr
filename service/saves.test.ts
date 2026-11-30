import { afterEach, expect, test } from "bun:test";
import { chmodSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CONFIRM_SH, failAt, forget, noted, onChange, save, savedBy, saveOrThrow, saveWarnings, useStore, write } from "./saves.ts";
import { vouched, writeSettingsFile } from "./settings-safe.ts";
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
  useStore(kept);
  failAt((s) => { if (s === "dir-sync") throw new Error("EIO"); });
  expect(save("held", "Held messages", a, "[1]", undefined, () => 1_000)).toBe("not confirmed");
  failAt((s, p) => { if (s === "replace" && p === b) throw new Error("ENOSPC"); });
  expect(save("sent", "Sent messages", b, "new", undefined, () => 2_000)).toBe("not saved");
  // a new process: still failing to sync, both come back as they were
  failAt((s) => { if (s === "dir-sync") throw new Error("EIO"); });
  forget(); useStore(kept);
  expect(saveWarnings().map((w) => w.id).sort()).toEqual(["save:held:1000", "save:sent:2000"]);
  // the disk syncs again: the save left in place is confirmed at start, the one not saved still waits for its next save
  failAt(null);
  forget(); useStore(kept);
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
  noted("answers", "Your answers", "vm:answers/1", { saved: "not confirmed", error: new Error("exit 5 on vm") }, () => 5_000);
  expect(saveWarnings()).toEqual([{ id: "save:answers:5000", kind: "save", text: "Your answers: save not confirmed · last save unknown" }]);
  noted("answers", "Your answers", "vm:answers/1", { saved: "saved" });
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

// ---- the seams the slice hangs on in upstream's service: a sync that moves one shows here at once --------------------
const src = (f: string) => readFileSync(join(import.meta.dir, f), "utf8");

test("every record of the person's words or choices is written through saves.ts", () => {
  const uses: [string, RegExp][] = [
    ["asks.ts", /saveOrThrow\("answers", "Your answers", writable\(join\(dir\(\), "ans", `\$\{id\}\.json`\)\), out\)/],
    ["asks.ts", /save\("asks", "Closed questions", ENDS,/],
    ["actions.ts", /save\("held", "Held messages", HELD_FILE\(\),/],
    ["send-once.ts", /keep\("sent", "Sent messages", FILE\(\),/],
    ["settings-safe.ts", /saveOrThrow\("settings", "Settings", `\$\{path\}\.sum`, sum\(text\) \+ "\\n", 0o600\);\n\s*saveOrThrow\("settings", "Settings", path, text, mode\)/],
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
    ["asks.ts", /\$\{CONFIRM_SH\}if \[ -z "\$2" \]/],
    ["asks.ts", /noted\("answers", "Your answers", `\$\{ask\.machine\}:answers\/\$\{ask\.local\}`/],
    ["sync.ts", /\$\{CONFIRM_SH\}confirm "\$f"/],
    ["sync.ts", /noted\(kind, what, `\$\{on\}:\$\{rel\}`/],
    ["settings.ts", /\$\{CONFIRM_SH\}confirm "\$f" "\$\(dirname "\$f"\)"`/],
    ["main.ts", /noted\("settings", "Settings", `\$\{m\}:settings`/],
  ];
  for (const [f, re] of uses) expect(`${f}: ${re.test(src(f))}`).toBe(`${f}: true`);
  expect(src("next.ts")).toContain("out.push(...saveWarnings());");
  expect(src("main.ts")).toContain("onSaveChange(() => model.rebuild());");
  expect(src("main.ts")).toContain('keepSaves(join(DATA, "saves.json"));');
});

test("the app: a save warning has its own mark in the list, and the line's words wrap to a second line before they're cut", () => {
  expect(src("../web/src/warnings.tsx")).toContain("w.kind === 'save' ? ('warn' as const)");
  // design.md, Banners: the warnings line's words are a button; they wrap as every banner's do, so "last saved" shows
  expect(src("../web/src/ds.css")).toContain("\n.banner>button.n{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;white-space:normal;overflow-wrap:anywhere}\n");
});
