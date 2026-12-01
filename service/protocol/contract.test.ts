// The contract in TypeScript through its interface: every fixture step gives the answer protocol/fixtures names.
// Python's twin and the step-by-step comparison of both: test/test_protocol.py.
import { describe, expect, test } from "bun:test";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { Contract } from "./contract.ts";
import { Schemas } from "./schema.ts";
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

test("a keyword outside the declared subset is refused, not skipped", () => {
  const s = new Schemas({ x: { $id: "x.json", type: "object", patternProperties: { "^a": { type: "string" } } } });
  expect(() => s.errors("x.json", { a: 1 })).toThrow("patternProperties");
});

test("a long body is taken whole", () => {
  const book = contract.conversations();
  const note = { v: 1, id: "note:shop:1", act: "inform", kind: "note", from: "assistant:shop", to: ["assistant:data"],
    made: "2026-12-01T09:00:00Z", body: "word ".repeat(40000) };
  expect(book.take(note).expect).toBe("accepted");
});
