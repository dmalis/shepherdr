import { expect, test } from "bun:test";
import { mkdtempSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { holdLock, whyNoSocket } from "./lock.ts";

test("a socket that can't be made says so and why, never 'another copy holds it'", async () => {
  const dir = mkdtempSync(join(tmpdir(), "shep-lock-"));
  await expect(holdLock(join(dir, "missing", "service.sock"))).rejects.toThrow(/can't make its lock socket .*: its folder doesn't exist/);
  await expect(holdLock(join(dir, "a".repeat(200) + ".sock"))).rejects.toThrow(/too long for a unix socket/);
});

test("a sandbox's refusal (Bun's error has no code there) reads as unix sockets refused", () => {
  expect(whyNoSocket(new Error("Failed to listen at /x.sock"))).toMatch(/unix sockets are refused here \(a sandbox/);
  expect(whyNoSocket(Object.assign(new Error("x"), { code: "EACCES" }))).toMatch(/may not make a file in its folder \(EACCES\)/);
  expect(whyNoSocket(Object.assign(new Error("x"), { code: "EMFILE" }))).toBe("EMFILE");
});

test("one holder at a time; a left-over socket file is taken over; release frees it", async () => {
  const dir = mkdtempSync(join(tmpdir(), "shep-lock-"));
  const p = join(dir, "service.sock");
  const first = await holdLock(p);
  expect(first).not.toBeNull();
  expect(await holdLock(p)).toBeNull();
  first!();
  expect(existsSync(p)).toBe(false);
  writeFileSync(p, "");                     // a crashed service's file, nobody answering
  const again = await holdLock(p);
  expect(again).not.toBeNull();
  again!();
});
