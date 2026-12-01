// dmalis/shepherdr#741: the person's message to a task's live worker from its chat (the hub's own send, not
// shepherdr-task reply) labels the worker's terminal shepherdr.said=<ms>, which carries on a review wake their Stop
// held (reviewers.said_since). A space's Assistant gets no label; nor does a send that failed. Fake data, fake hc.
import { afterAll, beforeEach, expect, test } from "bun:test";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { act, forgetHeld, SAID } from "./actions.ts";
import { forgetAll } from "./send-once.ts";

const dir = mkdtempSync(join(tmpdir(), "shep-said-")), ran = join(dir, "ran.txt"), hcFile = join(dir, "hc");
writeFileSync(hcFile, `#!/bin/sh\nprintf '%s\\n' "$*" >> "${ran}"\nexit 0\n`, { mode: 0o755 });
const hcWas = process.env.SHEPHERDR_HC;
afterAll(() => {
  if (hcWas === undefined) delete process.env.SHEPHERDR_HC; else process.env.SHEPHERDR_HC = hcWas;
  rmSync(dir, { recursive: true, force: true });
});
beforeEach(() => { forgetAll(); forgetHeld(true); writeFileSync(ran, ""); process.env.SHEPHERDR_HC = hcFile; });

/** a task SHOP-2 whose worker t2 is live and idle, and a space's Assistant t1 */
function world(refuse = false) {
  const sent: string[] = [];
  const term = (address: string, labels: any) => ({ address, state: "live", argv: ["claude"], foreground: { name: "claude" }, status: { state: "idle" }, labels });
  const hub: any = {
    terminals: new Map<string, any>([
      ["t1", term("t1", { "shepherdr.role": "coordinator", "shepherdr.space": "sp1", "shepherdr.agent": "claude" })],
      ["t2", term("t2", { "shepherdr.role": "worker", "shepherdr.task": "shop#2", "shepherdr.agent": "claude" })],
    ]),
    on: () => () => {},
    front: async () => "agent",
    call: async () => { throw new Error("no machine.exec here"); },
    keys: async () => ({ code: 0, stdout: "", stderr: "" }),
    send: async (_a: string, text: string) => {
      if (refuse) return { code: 1, stdout: "", stderr: JSON.stringify({ error: { kind: "gone", message: "terminal is gone" } }) };
      sent.push(text);
      return { code: 0, stdout: "{}", stderr: "" };
    },
  };
  const compat = new Compat() as any;
  compat.spaceList = [{ id: "sp1", machine: null, folder: "/srv/shop", assistant: "t1" }];
  compat.addrOf = (k: string) => (k === "p:sp1" ? "t1" : k === "shop#2/worker" ? "t2" : null);
  compat.taskOf = (id: string) => (id === "shop#2" ? { ref: "SHOP-2", folder: "/srv/shop", machine: null } : null);
  compat.tasksFor = () => [];
  compat.asks = { of: () => [], open: new Map() };
  return { hub, compat, sent };
}
const labels = () => readFileSync(ran, "utf8").split("\n").filter((l) => l.startsWith("label "));

test("a message to a task's live worker from its chat labels its terminal with when", async () => {
  const w = world();
  const before = Date.now();
  const r: any = await act(w.hub, { type: "send", chat: "shop#2/worker", text: "carry on", cid: "said-1" }, w.compat);
  expect(r.ok).toBe(true);
  expect(w.sent.length).toBe(1);
  const [line] = labels();
  const m = line.match(new RegExp(`^label t2 ${SAID.replace(".", "\\.")}=(\\d+)$`));
  expect(m).not.toBeNull();
  expect(Number(m![1])).toBeGreaterThanOrEqual(before);
});

test("the same send asked again (a reload, Retry) never labels it a second time", async () => {
  const w = world();
  await act(w.hub, { type: "send", chat: "shop#2/worker", text: "carry on", cid: "said-again" }, w.compat);
  await act(w.hub, { type: "send", chat: "shop#2/worker", text: "carry on", cid: "said-again" }, w.compat);
  expect(w.sent.length).toBe(1);
  expect(labels().length).toBe(1);
});

test("the same send asked again after its worker exited never calls reply", async () => {
  // a stand-in shepherdr-task first on PATH (the service gives its children process.env as it is now: spawn.ts)
  const bin = join(dir, "bin"), log = join(dir, "task.txt");
  mkdirSync(bin, { recursive: true });
  writeFileSync(join(bin, "shepherdr-task"), `#!/bin/sh\nprintf '%s\\n' "$1" >> "${log}"\necho '{"ok":true}'\n`, { mode: 0o755 });
  writeFileSync(log, "");
  const pathWas = process.env.PATH;
  process.env.PATH = `${bin}:${pathWas}`;
  try {
    const w = world();
    await act(w.hub, { type: "send", chat: "shop#2/worker", text: "carry on", cid: "said-gone" }, w.compat);
    expect(w.sent.length).toBe(1);
    w.hub.terminals.get("t2").state = "exited";   // its worker exited: the page asks again (a reload, Retry)
    const r: any = await act(w.hub, { type: "send", chat: "shop#2/worker", text: "carry on", cid: "said-gone" }, w.compat);
    expect(r.ok).toBe(true);
    expect(readFileSync(log, "utf8")).toBe("");
    // a reply that started its agent, asked again: once
    await act(w.hub, { type: "send", chat: "shop#2/worker", text: "go on", cid: "said-gone-2" }, w.compat);
    await act(w.hub, { type: "send", chat: "shop#2/worker", text: "go on", cid: "said-gone-2" }, w.compat);
    expect(readFileSync(log, "utf8").split("\n").filter((l) => l === "reply").length).toBe(1);
  } finally {
    process.env.PATH = pathWas;
  }
});

test("a send without an id is labelled too", async () => {
  const w = world();
  await act(w.hub, { type: "send", chat: "shop#2/worker", text: "go on" }, w.compat);
  expect(labels().length).toBe(1);
});

test("a space's Assistant, or a send that failed, is no message to a task", async () => {
  const w = world();
  await act(w.hub, { type: "send", chat: "p:sp1", text: "status?", cid: "said-2" }, w.compat);
  expect(labels()).toEqual([]);
  const f = world(true);
  await act(f.hub, { type: "send", chat: "shop#2/worker", text: "carry on", cid: "said-3" }, f.compat).catch(() => null);
  expect(labels()).toEqual([]);
});

test("the label is the one shepherdr-task reads", () => {
  const py = readFileSync(join(import.meta.dir, "..", "mods", "tasks", "bin", "shepherdr_task", "news.py"), "utf8");
  expect(py).toContain(`SAID = "${SAID}"`);
});
