// SHEP-141 review: the service's socket stays under the 104/108-byte limit however long the home is, and never in a
// folder another user could have made.
import { afterAll, expect, test } from "bun:test";
import { existsSync, mkdtempSync, mkdirSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { otherSocks, sockPath } from "./paths.ts";

const base = mkdtempSync(join(tmpdir(), "s-"));
afterAll(() => { rmSync(base, { recursive: true, force: true }); rmSync("/tmp/shepherdr-999999", { recursive: true, force: true }); });
const uid = process.getuid!();
const long = `/h/${"x".repeat(64)}/.local/state/shepherdr/service`;

test("a short state folder keeps the socket there", () => {
  expect(sockPath("/h/u/.local/state/shepherdr/service", uid, {})).toBe("/h/u/.local/state/shepherdr/service/service.sock");
});

test("a long one uses the user's runtime folder first, under a name of its own", () => {
  expect(sockPath(long, uid, { XDG_RUNTIME_DIR: `/run/user/${uid}` })).toMatch(new RegExp(`^/run/user/${uid}/shepherdr-service-[0-9a-f]{12}\\.sock$`));
});

test("two long data folders get two locks, in the runtime folder and in /tmp (fork #519)", () => {
  const other = long.replace("/service", "/other");
  const run = { XDG_RUNTIME_DIR: `/run/user/${uid}` };
  expect(sockPath(long, uid, run)).not.toBe(sockPath(other, uid, run));
  expect(sockPath(long, uid, run)).toBe(sockPath(long, uid, run));
  const a = sockPath(long, uid, {}, "/nonexistent"), b = sockPath(other, uid, {}, "/nonexistent");
  expect(a).toMatch(new RegExp(`^/tmp/shepherdr-${uid}/service-[0-9a-f]{12}\\.sock$`));
  expect(a).not.toBe(b);
  expect(Buffer.byteLength(a)).toBeLessThan(100);
  // a runtime folder so long the hashed name won't fit: /tmp's, still under the limit
  expect(sockPath(long, uid, { XDG_RUNTIME_DIR: "/" + "r".repeat(80) }, "/nonexistent")).toBe(a);
});

test("the same folder by a link gets the same lock (its real path is hashed)", () => {
  const data = join(base, "real", "y".repeat(90), "service"), link = join(base, "ln");
  mkdirSync(data, { recursive: true });
  symlinkSync(join(base, "real"), link);
  const via = join(link, "y".repeat(90), "service");
  expect(sockPath(via, uid, {}, "/nonexistent")).toBe(sockPath(data, uid, {}, "/nonexistent"));
});

test("a short data folder keeps its own socket and has no other names to check", () => {
  expect(sockPath("/h/u/s", uid, { XDG_RUNTIME_DIR: `/run/user/${uid}` })).toBe("/h/u/s/service.sock");
  expect(otherSocks("/h/u/s", uid, { XDG_RUNTIME_DIR: `/run/user/${uid}` }, "/nonexistent")).toEqual([]);
});

test("a long one checks the old fixed names it used before, and every name another launch of it may pick", () => {
  sockPath(long, uid, {}, "/nonexistent");   // makes /tmp/shepherdr-<uid> as a start does
  const run = { XDG_RUNTIME_DIR: "/xdg" };
  const mine = sockPath(long, uid, run, "/nonexistent"), others = otherSocks(long, uid, run, "/nonexistent");
  expect(others).toContain("/xdg/shepherdr-service.sock");                 // the shared name from before #519
  expect(others).toContain(`/tmp/shepherdr-${uid}/service.sock`);
  expect(others).toContain(sockPath(long, uid, {}, "/nonexistent"));       // a launch without XDG_RUNTIME_DIR
  expect(others).not.toContain(mine);
  expect(others.every((p) => p.startsWith("/xdg/") || p.startsWith(`/tmp/shepherdr-${uid}/`) || p.startsWith(`/run/user/${uid}/`))).toBe(true);
  expect(otherSocks(long, 999_999, {}, "/nonexistent")).toEqual([]);      // someone else's /tmp folder can't block a start
});

test("a launch without XDG_RUNTIME_DIR still sees one started with it, in the system's runtime folder (review)", () => {
  const sys = `/run/user/${uid}`, bare = otherSocks(long, uid, {}, "/nonexistent");
  if (!existsSync(sys)) return;              // no systemd user folder on this machine (macOS): nothing to miss
  expect(bare).toContain(join(sys, "shepherdr-service.sock"));
  expect(bare).toContain(sockPath(long, uid, { XDG_RUNTIME_DIR: sys }, "/nonexistent"));
});

test("through a short link to a long folder, every name a launch by the long path picks is checked (review)", () => {
  const data = join(base, "far", "z".repeat(90), "service"), link = join(base, "near");
  mkdirSync(data, { recursive: true });
  symlinkSync(data, link);
  const run = { XDG_RUNTIME_DIR: "/xdg" };
  expect(sockPath(link, uid, run, "/nonexistent")).toBe(join(link, "service.sock"));
  const others = otherSocks(link, uid, run, "/nonexistent");
  expect(others).toContain("/xdg/shepherdr-service.sock");                 // an old copy by the long path
  expect(others).toContain(sockPath(data, uid, run, "/nonexistent"));      // a new one by the long path
});

test("never its own socket under another name: the ~/.herdr link to the same folder is not 'another copy'", () => {
  const home = join(base, "h2"), data = join(base, "d2", "w".repeat(90), "service");
  mkdirSync(data, { recursive: true });
  mkdirSync(join(home, ".herdr"), { recursive: true });
  symlinkSync(data, join(home, ".herdr", "shepherdr"));
  const mine = sockPath(data, uid, {}, home);                 // the link's short name
  expect(mine).toBe(join(home, ".herdr", "shepherdr", "service.sock"));
  expect(otherSocks(data, uid, {}, home)).not.toContain(mine);
  expect(otherSocks(join(home, ".herdr", "shepherdr"), uid, {}, home)).not.toContain(mine);   // nor reached by the link
});

test("then the old short path, when it still leads to the same folder", () => {
  const home = join(base, "h"), data = join(base, "d", "x".repeat(70), "service");
  mkdirSync(data, { recursive: true });
  mkdirSync(join(home, ".herdr"), { recursive: true });
  symlinkSync(data, join(home, ".herdr", "shepherdr"));
  expect(sockPath(data, uid, {}, home)).toBe(join(home, ".herdr", "shepherdr", "service.sock"));
});

test("/tmp only when the folder is this user's own, never a link or someone else's", () => {
  const p = sockPath(long, 999_999, {}, "/nonexistent");   // a uid this test can't own: its /tmp folder is refused
  expect(p).toBe(join(long, "service.sock"));
  const mineP = sockPath(long, uid, {}, "/nonexistent");
  expect(Buffer.byteLength(mineP)).toBeLessThan(104);
});
