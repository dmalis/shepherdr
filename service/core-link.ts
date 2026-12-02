// herdr-core's link for a one-off command that moves something to another machine (`shepherdr web serve-from`,
// `shepherdr secrets move-to`): its shared documents (a write retried on a stale version) and a command run there
// (docs/specs/deep-modules.md, "Effective settings"). The one copy of what both scripts did each their own way.
import { SESSION } from "./session.ts";
import { CoreClient } from "./hc/client.ts";

type Call = <T = any>(method: string, params?: Record<string, unknown>, timeout?: number) => Promise<T>;

/** A machine's documents and commands over `call`: `on` is its name (null: this one). */
export function over(call: Call) {
  const at = (on: string | null) => (on ? { on } : {});
  const getDoc = (name: string, on: string | null) => call<{ value: any; version: number }>("doc.get", { name, ...at(on) });
  async function setDoc(name: string, value: unknown, on: string | null) {
    for (let i = 0; i < 5; i++) {
      const d = await getDoc(name, on);
      try { return await call("doc.set", { name, value, version: d.version, ...at(on) }); }
      catch (e) { if ((e as any).kind !== "conflict") throw e; }
    }
    throw new Error(`${name} kept changing`);
  }
  async function exec(argv: string[], on: string | null, input?: string, timeout = 60) {
    const r = await call<{ code: number; stdout: string; stderr: string }>("machine.exec", { argv, ...at(on), timeout, ...(input !== undefined ? { input: Buffer.from(input).toString("base64") } : {}) }, (timeout + 5) * 1000);
    const text = (b: string) => Buffer.from(b ?? "", "base64").toString("utf8");
    return { code: r.code, stdout: text(r.stdout), stderr: text(r.stderr) };
  }
  return { getDoc, setDoc, exec };
}

/** The link to Shepherdr's herdr-core session; `fail` ends the command when it doesn't answer. */
export async function openCore(fail: (s: string) => never) {
  const c = await CoreClient.endpoint({ binary: process.env.SHEPHERDR_HC || "hc", ...(SESSION ? { session: SESSION } : {}) }).catch((e) => fail(`herdr-core isn't answering here: ${(e as Error).message}`));
  const call: Call = (method, params = {}, timeout = 20_000) => c.call(method, params, timeout);
  return { c, call, ...over(call) };
}
