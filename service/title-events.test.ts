// dmalis/shepherdr#292: an agent's spinner moves its terminal's title many times a second, and every linked machine's
// service hears every machine's terminals. A title alone built the whole task list and web snapshot again (up to ~7
// times a second, on a machine nobody opens the app on too); now it is no news. Any other change of a terminal still is.
import { expect, test } from "bun:test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { newsOf } from "./hub.ts";
import { Model } from "./model.ts";
import { SecretsHome } from "./secrets.ts";

test("a title alone is no news; every other terminal change is", () => {
  expect(newsOf({ type: "title", terminal: "vm/t3" })).toBe(false);
  for (const type of ["status", "turn", "labels", "created", "finished", "foreground", "size"]) expect(newsOf({ type, terminal: "t1" })).toBe(true);
  expect(newsOf({ type: "doc" })).toBe(false);
});

test("the task list is built again on a status change, never on a title alone", async () => {
  let listener: ((e: any) => void) | null = null;
  const hub = { on(fn: any) { listener = fn; return () => {}; }, terminals: new Map(), call: async () => ({}) };
  const model = new Model(hub as any, { anyone: () => false, onFirstPage() {} } as any);
  (model as any).refresh = async () => {};
  let builds = 0;
  (model as any).build = () => { builds++; };
  // a task folder of the test's own, so no task list changing elsewhere builds meanwhile (the model watches it)
  const was = process.env.SHEPHERDR_HOME;
  process.env.SHEPHERDR_HOME = mkdtempSync(join(tmpdir(), "shep-titles-"));
  try { model.start(); } finally { if (was === undefined) delete process.env.SHEPHERDR_HOME; else process.env.SHEPHERDR_HOME = was; }
  for (let i = 0; i < 50; i++) listener!({ type: "title", terminal: "vm/t3", data: { title: `⠋ working ${i}` } });
  await Bun.sleep(250);
  expect(builds).toBe(0);
  listener!({ type: "status", terminal: "vm/t3", data: { status: { state: "done" } } });
  await Bun.sleep(250);
  expect(builds).toBe(1);
});

test("the first status change after the service starts still ticks soon, though no title came before it", async () => {
  const { Jobs } = await import("./jobs.ts");
  let listener: ((e: any) => void) | null = null;
  const agent = (status: string) => ({ address: "t1", state: "live", status, labels: { "shepherdr.task": "T-1" } });
  const hub: any = { terminals: new Map([["t1", agent("working")]]), on(fn: any) { listener = fn; return () => {}; } };
  const j: any = new Jobs(hub, null);
  j.tick = async () => {};
  const timers: any[] = [];
  const real = globalThis.setInterval;
  globalThis.setInterval = ((..._a: any[]) => { const t = real(() => {}, 1 << 30); timers.push(t); return t; }) as any;
  try { j.start(); } finally { globalThis.setInterval = real; }
  listener!({ type: "title", terminal: "t1", data: { title: "⠋ working" } });
  expect(j.soon).toBeNull();
  hub.terminals.set("t1", agent("done"));
  listener!({ type: "status", terminal: "t1", data: { status: { state: "done" } } });
  expect(j.soon).not.toBeNull();
  clearTimeout(j.soon);
  for (const t of timers) clearInterval(t);
});

test("the secrets scan looks again when labels change, not on a title", () => {
  let listener: ((e: any) => void) | null = null;
  const hub = { on(fn: any) { listener = fn; return () => {}; }, terminals: new Map(), call: async () => { throw new Error("offline"); } };
  const s = new SecretsHome(hub as any);
  let scans = 0;
  (s as any).serve = () => { scans++; };
  (s as any).poll = async () => {};
  s.start();
  scans = 0;
  listener!({ type: "title", terminal: "vm/t3", data: { title: "x" } });
  expect(scans).toBe(0);
  listener!({ type: "labels", terminal: "vm/t3", data: { labels: { "shepherdr.secret.want": "w1" } } });
  expect(scans).toBe(1);
});
