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

test("a holder in another process is seen every time, never taken over (its reset still counts as an answer)", async () => {
  const dir = mkdtempSync(join(tmpdir(), "shep-lock-"));
  const p = join(dir, "service.sock");
  const holder = Bun.spawn(["bun", "-e", `const { holdLock } = await import(${JSON.stringify(join(import.meta.dir, "lock.ts"))});
    await holdLock(${JSON.stringify(p)}); console.log("held"); setInterval(() => {}, 1000);`], { stdout: "pipe" });
  try {
    const r = holder.stdout.getReader();
    expect(new TextDecoder().decode((await r.read()).value)).toContain("held");
    for (let i = 0; i < 10; i++) expect(await holdLock(p)).toBeNull();
  } finally { holder.kill(); await holder.exited; }
});

test("an old copy still answering on the shared fixed name blocks a start; a left-over file there doesn't (fork #519)", async () => {
  const dir = mkdtempSync(join(tmpdir(), "shep-lock-"));
  const mine = join(dir, "service-abc.sock"), old = join(dir, "service.sock");
  const oldCopy = await holdLock(old);          // what a service from before #519 holds
  expect(await holdLock(mine, [old])).toBeNull();
  expect(existsSync(mine)).toBe(false);         // let go of its own name again
  oldCopy!();
  writeFileSync(old, "");                       // a crashed old copy's file, nobody answering
  const now = await holdLock(mine, [old]);
  expect(now).not.toBeNull();
  expect(existsSync(old)).toBe(true);           // never removes a name it doesn't hold
  now!();
});
