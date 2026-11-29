// SHEP-141 review: the service's socket stays under the 104/108-byte limit however long the home is, and never in a
// folder another user could have made.
import { afterAll, expect, test } from "bun:test";
import { mkdtempSync, mkdirSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { sharedSocks, sockPath } from "./paths.ts";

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

test("a short data folder keeps its own socket and has no old shared names to check", () => {
  expect(sockPath("/h/u/s", uid, { XDG_RUNTIME_DIR: `/run/user/${uid}` })).toBe("/h/u/s/service.sock");
  expect(sharedSocks("/h/u/s", uid, { XDG_RUNTIME_DIR: `/run/user/${uid}` })).toEqual([]);
});

test("a long one checks the old fixed names it used before (runtime folder, then this user's own /tmp folder)", () => {
  sockPath(long, uid, {}, "/nonexistent");   // makes /tmp/shepherdr-<uid> as a start does
  expect(sharedSocks(long, uid, { XDG_RUNTIME_DIR: `/run/user/${uid}` }))
    .toEqual([`/run/user/${uid}/shepherdr-service.sock`, `/tmp/shepherdr-${uid}/service.sock`]);
  expect(sharedSocks(long, 999_999, {})).toEqual([]);   // someone else's /tmp folder can't block a start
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
