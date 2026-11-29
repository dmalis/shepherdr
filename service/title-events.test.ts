// dmalis/shepherdr#292: an agent's spinner moves its terminal's title many times a second, and every linked machine's
// service hears every machine's terminals. A title alone built the whole task list and web snapshot again (up to ~7
// times a second, on a machine nobody opens the app on too); now it is no news. Any other change of a terminal still is.
import { expect, test } from "bun:test";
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
  model.start();
  for (let i = 0; i < 50; i++) listener!({ type: "title", terminal: "vm/t3", data: { title: `⠋ working ${i}` } });
  await Bun.sleep(250);
  expect(builds).toBe(0);
  listener!({ type: "status", terminal: "vm/t3", data: { status: { state: "done" } } });
  await Bun.sleep(250);
  expect(builds).toBe(1);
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
  listener!({ type: "labels", terminal: "vm/t3", data: { labels: { "herdr.secret.want": "w1" } } });
  expect(scans).toBe(1);
});
