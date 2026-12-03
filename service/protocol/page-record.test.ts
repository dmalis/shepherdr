// Layer 12: the page gets each recipient's mark with what its sender sees of it, from the contract's seen(mark), so it
// never works a delivery state out (web/shared/marks.ts reads `seen` only).
import { expect, test } from "bun:test";
import { pageMessage } from "./page-record.ts";

test("each mark reaches the page with its sender's view: delivered only from taken, not delivered only from failed", () => {
  const states = ["pending", "held", "typed", "taken", "failed", "unknown", "withdrawn"] as const;
  const r = { id: "m1", at: 5, envelope: { kind: "question" as const, to: states.map((s) => `worker:T-${s}`), re: "task:T", body: "Which?", payload: { title: "Which?" } },
    marks: Object.fromEntries(states.map((s) => [`worker:T-${s}`, { state: s, since: 7, ...(s === "held" ? { cause: "working" } : {}) }])) };
  const p = pageMessage(r, "worker:T");
  expect(Object.fromEntries(Object.entries(p.marks).map(([k, m]) => [k.slice(9), m.seen]))).toEqual({
    pending: "not-yet-confirmed", held: "not-yet-confirmed", typed: "not-yet-confirmed", taken: "delivered",
    failed: "not-delivered", unknown: "not-yet-confirmed", withdrawn: "withdrawn",
  });
  expect(p.marks["worker:T-held"]).toEqual({ state: "held", seen: "not-yet-confirmed", since: 7, cause: "working" });
  expect(p).toMatchObject({ id: "m1", at: 5, kind: "question", from: "worker:T", re: "task:T", body: "Which?", payload: { title: "Which?" } });
});

test("a mark outside the contract is refused, never shown as something", () => {
  expect(() => pageMessage({ id: "m", at: 1, envelope: { kind: "chat", to: ["x:y"] }, marks: { "x:y": { state: "read" as never, since: 1 } } }, "developer")).toThrow();
});
