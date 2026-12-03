// The contract in TypeScript through its interface: every fixture step gives the answer protocol/fixtures names.
// Python's twin and the step-by-step comparison of both: test/test_protocol.py.
import { describe, expect, test } from "bun:test";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { Contract } from "./contract.ts";
import { DATA, type AgentState, type HeldCause, type Mark } from "../../web/shared/protocol-gen.ts";
import { schemaErrors } from "./schema.ts";
import { play } from "./play.ts";

const DIR = join(import.meta.dir, "..", "..", "protocol", "fixtures");
const contract = Contract.load();

describe("the contract plays every fixture", () => {
  for (const f of readdirSync(DIR).filter((f) => f.endsWith(".json")).sort()) {
    test(f, () => {
      const fx = JSON.parse(readFileSync(join(DIR, f), "utf8"));
      const got = play(contract, fx);
      expect(got.roles).toEqual((fx.roles ?? []).map((r: { expect: string }) => r.expect));
      fx.steps.forEach((step: Record<string, any>, i: number) => {
        const ans = got.steps[i];
        const where = `${f} step ${i + 1} (${step.message.id})`;
        expect([where, ans.expect]).toEqual([where, step.expect]);
        expect([where, ans.after]).toEqual([where, step.state ?? {}]);
        if (step.reaches) expect([where, ans.reaches]).toEqual([where, step.reaches]);
        expect([where, ans.limit ?? null]).toEqual([where, step.limit ?? null]);
      });
    });
  }
});

test("the set stays small", () => {
  expect(contract.lint()).toEqual([]);
});

test("a keyword JSON Schema doesn't know is refused, not skipped", () => {
  expect(() => schemaErrors({ x: { $id: "x.json", type: "string", maxLenght: 3 } }, "x.json", "abcd")).toThrow("maxLenght");
});

test("every field over its limit is named wherever it sits (G8; test/protocol-length-cases.json, as Python)", () => {
  const file = join(import.meta.dir, "..", "..", "test", "protocol-length-cases.json");
  for (const c of JSON.parse(readFileSync(file, "utf8")).cases) {
    const errs = schemaErrors({ x: c.schema }, "x.json", c.value);
    const over = errs.filter(([, k]) => k === "maxLength").map(([p, , l, g]) => [p, l, g]).sort();
    expect([c.about, errs.length > 0, over]).toEqual([c.about, true, [...c.over].sort()]); // each named once
  }
});

test("a long body is taken whole", () => {
  const book = contract.conversations();
  const note = { v: 1, id: "note:shop:1", act: "inform", kind: "note", from: "assistant:shop", to: ["assistant:data"],
    made: "2026-12-01T09:00:00Z", body: "word ".repeat(40000) };
  expect(book.take(note, note.from).expect).toBe("accepted");
});

test("every state, mark and held cause has G7's stall limit", () => {
  // G7's table, written out by hand: minutes, null an explicit none
  const g7: { agent_state: Record<AgentState, number | null>; mark: Record<Mark, number | null>;
    held_cause: Record<HeldCause, number | null> } = {
    agent_state: { starting: 3, working: 20, asking: null, resting: null, gone: null },
    mark: { pending: null, held: null, typed: 2, unknown: 2, taken: null, failed: null, withdrawn: null },
    held_cause: { working: 30, "prompt-open": null, "developer-typing": 10, starting: 10, unreachable: 10,
      "not-fetched": 10, "no-agent": 10, "not-safe": null, "too-old": 10 },
  };
  for (const [v, n] of Object.entries(g7.agent_state)) expect([v, contract.stallLimit("agent_state", v as AgentState)]).toEqual([v, n]);
  for (const [v, n] of Object.entries(g7.mark)) expect([v, contract.stallLimit("mark", v as Mark)]).toEqual([v, n]);
  for (const [v, n] of Object.entries(g7.held_cause)) expect([v, contract.stallLimit("held_cause", v as HeldCause)]).toEqual([v, n]);
  // @ts-expect-error a mark table takes only a mark
  contract.stallLimit("mark", "working");
  const table = "mark" as "agent_state" | "mark";
  // @ts-expect-error a union of tables doesn't widen the value: "working" isn't a mark
  contract.stallLimit(table, "working");
});

test("AsyncAPI: every fixture envelope matches exactly one act's message", async () => {
  const doc = Bun.YAML.parse(await Bun.file(join(import.meta.dir, "..", "..", "protocol", "asyncapi.yaml")).text()) as Record<string, any>;
  const named = (ref: string) => doc.components.messages[ref.split("/").pop()!];
  for (const channel of ["door", "inbox"]) {
    // each message is named by its channel key and its own name; the expected act comes from those, not the payload
    const entries = Object.entries(doc.channels[channel].messages as Record<string, { $ref: string }>);
    expect(entries.length).toBe(8);
    const acts = entries.map(([key, ref]) => {
      expect([channel, key, named(ref.$ref).name]).toEqual([channel, key, key]);
      return key;
    });
    const payloads = entries.map(([, ref]) => {
      const s = doc.components.schemas[named(ref.$ref).payload.$ref.split("/").pop()!].schema;
      // the document's $refs are relative to protocol/; the checker knows the schemas by their own ids
      return JSON.parse(JSON.stringify(s).replaceAll("./schemas/", ""));
    });
    const all = { ...DATA.schemas, ...Object.fromEntries(payloads.map((s, i) => [`p${i}`, { $id: `p${i}.json`, ...s }])) };
    let seen = 0;
    for (const f of readdirSync(DIR).filter((f) => f.endsWith(".json"))) {
      for (const step of JSON.parse(readFileSync(join(DIR, f), "utf8")).steps) {
        if (schemaErrors(DATA.schemas, "envelope.schema.json", step.message).length) continue;
        const matches = acts.filter((_, i) => !schemaErrors(all, `p${i}.json`, step.message).length);
        expect([f, step.message.id, matches]).toEqual([f, step.message.id, [step.message.act]]);
        seen++;
      }
    }
    expect(seen).toBeGreaterThan(80);
  }
});

test("a task's end waits while the Review ledger holds a live reviewer launch (layer 8)", () => {
  // the schema can't see a launch: the contract asks (protocol.py's twin: test_task_review_ledger.AnEndWaitsForALiveReviewer)
  const steps = JSON.parse(readFileSync(join(DIR, "review.json"), "utf8")).steps as Record<string, any>[];
  const end = steps.findIndex((x) => x.message.id === "result:task:SHOP-8");
  const live: Record<string, boolean> = { "task:SHOP-8": true };
  const book = contract.conversations([], undefined, (cid) => live[cid] ?? false);
  for (const x of steps.slice(0, end)) book.take(structuredClone(x.message), x.caller ?? x.message.from);
  const msg = steps[end].message;
  expect(book.take(structuredClone(msg), msg.from).expect).toEqual({ refused: "open-under" });
  expect(book.state("task:SHOP-8")).toBe("open");
  live["task:SHOP-8"] = false;
  expect(book.take(structuredClone(msg), msg.from).expect).toBe("accepted");
  expect(book.state("task:SHOP-8")).toBe("closed");
});
