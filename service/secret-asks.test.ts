// A secret ask nobody needs any more closes by itself (Secrets.sweep): its agent withdrew it (shepherdr-secret cancel), its
// terminal is gone, or its task finished. It then shows as "No longer needed" where it was asked, never as a box that
// still waits. One the person kept or declined closes without that line. A fake hub; hc is a stand-in that logs.
import { afterAll, beforeAll, describe, expect, test } from "bun:test";
import { mkdtempSync, readFileSync, rmSync, writeFileSync, chmodSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { NO_LONGER, Secrets } from "./secrets.ts";

const dir = mkdtempSync(join(tmpdir(), "secret-asks-"));
const log = join(dir, "hc.log");
let was: string | undefined;
beforeAll(() => {
  const fake = join(dir, "hc");
  writeFileSync(fake, `#!/bin/sh\necho "$@" >> ${JSON.stringify(log)}\n`);
  chmodSync(fake, 0o755);
  was = process.env.SHEPHERDR_HC;
  process.env.SHEPHERDR_HC = fake;
});
afterAll(() => {
  if (was === undefined) delete process.env.SHEPHERDR_HC; else process.env.SHEPHERDR_HC = was;
  rmSync(dir, { recursive: true, force: true });
});

const term = (address: string, labels: Record<string, string>, state = "live") => ({ address, state, labels });
function world(file = join(dir, `${Math.random()}.json`)) {
  const hub: any = { terminals: new Map<string, any>(), sent: [] as string[], async send(a: string, t: string) { hub.sent.push(`${a}: ${t}`); } };
  hub.terminals.set("t1", term("t1", { "shepherdr.secret.ask.SLACK_CLIENT_SECRET": "for the Slack app" }));
  hub.terminals.set("t2", term("t2", { "shepherdr.secret.ask.API_KEY": "-" }));
  return { hub, file, s: new Secrets(hub, () => ({ count: 0, remote: false }), file) };
}
const hcCalls = () => { try { return readFileSync(log, "utf8"); } catch { return ""; } };

test("an ask the agent withdrew ends as No longer needed, at the moment it was asked", async () => {
  const { hub, s } = world();
  const [a] = s.asks().filter((x) => x.name === "SLACK_CLIENT_SECRET");
  await s.sweep();
  expect(s.endsOf("t1")).toEqual([]);
  // shepherdr-secret cancel clears the label
  hub.terminals.set("t1", term("t1", { "shepherdr.secret.ask.SLACK_CLIENT_SECRET": "" }));
  expect(await s.sweep()).toBe(true);
  expect(s.asks().map((x) => x.name)).toEqual(["API_KEY"]);
  expect(s.endsOf("t1")).toEqual([{ id: "secret:t1:SLACK_CLIENT_SECRET", address: "t1", name: "SLACK_CLIENT_SECRET", why: "for the Slack app", at: a!.at, how: NO_LONGER }]);
  // nothing changes after
  expect(await s.sweep()).toBe(false);
});

test("its agent's terminal ended or went away: No longer needed", async () => {
  const { hub, s } = world();
  await s.sweep();
  hub.terminals.set("t1", term("t1", { "shepherdr.secret.ask.SLACK_CLIENT_SECRET": "x" }, "finished"));
  hub.terminals.delete("t2");
  await s.sweep();
  expect(s.endsOf("t1").map((e) => e.how)).toEqual([NO_LONGER]);
  expect(s.endsOf("t2").map((e) => e.how)).toEqual([NO_LONGER]);
  expect(s.asks()).toEqual([]);
});

test("its task finished: the label is cleared and the ask ends", async () => {
  const { s } = world();
  await s.sweep();
  const before = hcCalls();
  await s.sweep((addr) => addr === "t2");
  expect(hcCalls().slice(before.length)).toContain("label t2 shepherdr.secret.ask.API_KEY=");
  expect(s.endsOf("t2").map((e) => e.how)).toEqual([NO_LONGER]);
  expect(s.endsOf("t1")).toEqual([]);
});

test("kept or declined by the person: it closes without a No longer needed line", async () => {
  const { hub, s } = world();
  await s.sweep();
  await s.keep("all", "SLACK_CLIENT_SECRET", null, { address: "t1" });
  expect(hub.sent[0]).toContain("Declined: SLACK_CLIENT_SECRET");
  hub.terminals.set("t1", term("t1", {}));
  await s.sweep();
  expect(s.endsOf("t1")).toEqual([]);
});

test("an ask that comes back (a link that dropped) opens again; nothing closes while no terminal is known", async () => {
  const { hub, s } = world();
  await s.sweep();
  const all = new Map(hub.terminals);
  hub.terminals.clear();
  expect(await s.sweep()).toBeUndefined();
  expect(s.endsOf("t1")).toEqual([]);
  hub.terminals.set("t2", all.get("t2"));
  await s.sweep();
  expect(s.endsOf("t1").length).toBe(1);
  hub.terminals.set("t1", all.get("t1"));
  await s.sweep();
  expect(s.endsOf("t1")).toEqual([]);
  expect(s.asks().map((x) => x.name).sort()).toEqual(["API_KEY", "SLACK_CLIENT_SECRET"]);
});

test("the moments and the ended asks outlive a restart of the service", async () => {
  const { hub, s, file } = world();
  const at = s.asks().find((x) => x.name === "API_KEY")!.at;
  await s.sweep();
  expect(new Secrets(hub, () => ({ count: 0, remote: false }), file).asks().find((x) => x.name === "API_KEY")!.at).toBe(at);
  hub.terminals.set("t1", term("t1", {}));
  await s.sweep();
  const again = new Secrets(hub, () => ({ count: 0, remote: false }), file);
  expect(again.asks().find((x) => x.name === "API_KEY")!.at).toBe(at);
  expect(again.endsOf("t1").map((e) => e.name)).toEqual(["SLACK_CLIENT_SECRET"]);
});

// One secret ask per name per machine (#1114): agents of other spaces and tasks asking for the same name share one box.
// The value goes to a throwaway vault through the real shepherdr-secret set (its folders all under this test's dir).
describe("one box per name", () => {
  const env: Record<string, string | undefined> = {};
  const vars = { SHEPHERDR_ROOT: join(dir, "root"), SHEPHERDR_SECRET_VAULT: join(dir, "root", "vault.json"), SHEPHERDR_SECRET_CORE: join(dir, "core") };
  beforeAll(() => { for (const [k, v] of Object.entries(vars)) { env[k] = process.env[k]; process.env[k] = v; } });
  afterAll(() => { for (const k of Object.keys(vars)) if (env[k] === undefined) delete process.env[k]; else process.env[k] = env[k]; });

  function three() {
    const hub: any = { terminals: new Map<string, any>(), sent: [] as string[], async send(a: string, t: string) { hub.sent.push(`${a}: ${t}`); } };
    hub.terminals.set("t3", term("t3", { "shepherdr.space": "spA", "shepherdr.secret.ask.CLOUDFLARE_API_TOKEN": "deploy the worker" }));
    hub.terminals.set("t4", term("t4", { "shepherdr.space": "spB", "shepherdr.secret.ask.CLOUDFLARE_API_TOKEN": "DNS records" }));
    // another machine's agent asking for the same name has a box of its own there
    hub.terminals.set("vm/t5", term("vm/t5", { "shepherdr.space": "spC", "shepherdr.secret.ask.CLOUDFLARE_API_TOKEN": "-" }));
    return { hub, s: new Secrets(hub, () => ({ count: 0, remote: false }), null) };
  }

  test("two askers on one machine: one box listing both reasons, offering only places that reach both", () => {
    const { s } = three();
    const box = s.box({ address: "t4", name: "CLOUDFLARE_API_TOKEN" });
    expect(box.askers.map((a) => [a.address, a.why])).toEqual([["t3", "deploy the worker"], ["t4", "DNS records"]]);
    expect(box.levels).toEqual([{ id: "m:", label: "This computer" }, { id: "all", label: "Everywhere" }]);
    expect(s.box({ address: "vm/t5", name: "CLOUDFLARE_API_TOKEN" }).askers.map((a) => a.address)).toEqual(["vm/t5"]);
  });

  test("one answer reaches every asker it is kept for", async () => {
    const { hub, s } = three();
    await s.keep("m:", "CLOUDFLARE_API_TOKEN", "a-token-value");
    expect(hub.sent.filter((x: string) => x.includes("Kept: CLOUDFLARE_API_TOKEN")).map((x: string) => x.split(":")[0]).sort()).toEqual(["t3", "t4"]);
    expect(hub.sent.join("\n")).not.toContain("a-token-value");
    expect(hcCalls()).toContain("label t3 shepherdr.secret.ask.CLOUDFLARE_API_TOKEN=");
    expect(hcCalls()).toContain("label t4 shepherdr.secret.ask.CLOUDFLARE_API_TOKEN=");
    expect(JSON.parse(readFileSync(vars.SHEPHERDR_SECRET_VAULT, "utf8")).secrets.map((e: any) => [e.name, e.scope])).toContainEqual(["CLOUDFLARE_API_TOKEN", "machine"]);
  });

  test("kept for one space: only that space's asker hears it, the other's ask stays open", async () => {
    const { hub, s } = three();
    await s.keep("p::spA", "CLOUDFLARE_API_TOKEN", "a-token-value");
    expect(hub.sent.map((x: string) => x.split(":")[0])).toEqual(["t3"]);
  });

  test("a declined box is declined for every asker on it", async () => {
    const { hub, s } = three();
    await s.keep("all", "CLOUDFLARE_API_TOKEN", null, { address: "t3" });
    expect(hub.sent.filter((x: string) => x.includes("Declined")).map((x: string) => x.split(":")[0]).sort()).toEqual(["t3", "t4"]);
  });

  test("one asker cancels: the others' ask stays open, the box with it", async () => {
    const { hub, s } = three();
    await s.sweep();
    hub.terminals.set("t3", term("t3", { "shepherdr.space": "spA", "shepherdr.secret.ask.CLOUDFLARE_API_TOKEN": "" }));
    await s.sweep();
    expect(s.endsOf("t3").map((e) => e.how)).toEqual([NO_LONGER]);
    const box = s.box({ address: "t4", name: "CLOUDFLARE_API_TOKEN" });
    expect(box.askers.map((a) => a.address)).toEqual(["t4"]);
    expect(box.levels[0]).toEqual({ id: "p::spB", label: "This space" });
  });
});

test("two spaces' Assistants asking for one name: one row under Needs you, its box naming both and why", async () => {
  const { Compat } = await import("./compat.ts");
  const hub: any = { terminals: new Map<string, any>(), async send() {} };
  hub.terminals.set("a1", term("a1", { "shepherdr.space": "sp1", "shepherdr.secret.ask.CLOUDFLARE_API_TOKEN": "deploy the worker" }));
  hub.terminals.set("a2", term("a2", { "shepherdr.space": "sp2", "shepherdr.secret.ask.CLOUDFLARE_API_TOKEN": "DNS records" }));
  const s = new Secrets(hub, () => ({ count: 0, remote: false }), null);
  const c = new Compat() as any;
  c.terminalsOf = (a: string) => hub.terminals.get(a) ?? null;
  c.terminalsAll = () => [...hub.terminals.values()];
  c.assistantPick = () => null;
  c.secrets = s;
  const spaces = [{ id: "sp1", name: "cmd", folder: "/srv/cmd", assistant: "a1" }, { id: "sp2", name: "mcp", folder: "/srv/mcp", assistant: "a2" }];
  const snap = c.snapshot({ host: "mini", user: "me", machines: [], spaces, sections: [], rows: [] });
  const rows = snap.needs.filter((n: any) => n.secret);
  expect(rows.length).toBe(1);
  expect(rows[0].secret.askers).toEqual([{ who: "cmd Assistant", why: "deploy the worker" }, { who: "mcp Assistant", why: "DNS records" }]);
  expect(rows[0].secret.levels.map((l: any) => l.label)).toEqual(["This computer", "Everywhere"]);
});
