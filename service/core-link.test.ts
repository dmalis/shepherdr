import { expect, test } from "bun:test";
import { over } from "./core-link.ts";

const b64 = (s: string) => Buffer.from(s).toString("base64");

test("a document write tries again on a stale version, with the version just read, and says when it keeps changing", async () => {
  const sent: any[] = [];
  let version = 3;
  const { setDoc } = over((async (method: string, p: any) => {
    sent.push([method, p]);
    if (method === "doc.get") return { value: {}, version: version++ };
    throw Object.assign(new Error("stale"), { kind: "conflict" });
  }) as any);
  await expect(setDoc("shepherdr.host", { id: "a" }, "mini")).rejects.toThrow("shepherdr.host kept changing");
  expect(sent.filter((s) => s[0] === "doc.set").map((s) => s[1].version)).toEqual([3, 4, 5, 6, 7]);
  expect(sent[1][1]).toEqual({ name: "shepherdr.host", value: { id: "a" }, version: 3, on: "mini" });
  let tries = 0;
  const ok = over((async (method: string) => {
    if (method === "doc.get") return { value: null, version: 1 };
    if (++tries < 3) throw Object.assign(new Error("stale"), { kind: "conflict" });
    return "written";
  }) as any);
  expect(await ok.setDoc("x", 1, null)).toBe("written");
  const other = over((async (method: string) => { if (method === "doc.get") return { value: null, version: 1 }; throw new Error("down"); }) as any);
  await expect(other.setDoc("x", 1, null)).rejects.toThrow("down");
});

test("a command runs on the named machine (here when null), its input sent as base64 and its output read back", async () => {
  const sent: any[] = [];
  const { exec } = over((async (method: string, p: any, timeout: number) => {
    sent.push([method, p, timeout]);
    return { code: 3, stdout: b64("out é"), stderr: b64("err") };
  }) as any);
  expect(await exec(["cat"], "mini", "secret", 10)).toEqual({ code: 3, stdout: "out é", stderr: "err" });
  expect(sent[0]).toEqual(["machine.exec", { argv: ["cat"], on: "mini", timeout: 10, input: b64("secret") }, 15_000]);
  await exec(["true"], null);
  expect(sent[1][1]).toEqual({ argv: ["true"], timeout: 60 });
});
