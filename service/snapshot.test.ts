import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { buildSnapshot, stagesOf, type Stage } from "./snapshot.ts";
import { Stalls } from "./stalls.ts";

const snap = (x: Record<string, unknown> = {}) => ({ ...x }) as any;

test("each stage is given what the one before it made, and the build, in the order listed", () => {
  const seen: string[] = [];
  const stage = (name: string): Stage<{ rows: number }> => (s, b) => { seen.push(`${name}:${b.rows}`); return { ...s, [name]: Object.keys(s).length };  };
  const got = buildSnapshot(snap({ base: 1 }), [stage("a"), stage("b"), stage("c")], { rows: 7 }) as any;
  expect(seen).toEqual(["a:7", "b:7", "c:7"]);
  expect([got.a, got.b, got.c]).toEqual([1, 2, 3]);
});

test("no stages is the model's snapshot as it is", () => {
  const base = snap({ host: "h" });
  expect(buildSnapshot(base, [], {})).toBe(base);
});

test("Triage's cards and the open questions reach the alert count; the stall view is put on after it and never counts", () => {
  const stalls = new Stalls(() => true);
  (stalls as any).here = { stalls: new Map([["s#7", { words: "silent for 3 h", since: 1 }]]), waits: [], at: Date.now() };
  let counted: any = null;
  const tri = { cards: [{ id: "c1" }] } as any;
  const stages = stagesOf<{ rows: any[]; personAsks?: any[] }>({
    next: (s) => s,
    triage: (s) => ({ ...s, triage: tri }),
    alerts: (s) => { counted = JSON.parse(JSON.stringify(s)); return s; },   // what alert counting is given
    stalls,
    feedback: (s) => ({ ...s, feedback: { rows: [] } as any }),
  });
  const base = snap({ tasks: [{ id: "t1", status: "work" }] });
  const got = buildSnapshot(base, stages, { rows: [{ ref: "t1", slug: "s", id: 7 }], personAsks: [{ id: "q1" }] }) as any;
  expect(counted.triage).toEqual(tri);
  expect(counted.personAsks).toEqual([{ id: "q1" }]);
  expect(counted.tasks[0].stall).toBeUndefined();          // not yet: it never counts, cards or pushes
  expect(got.tasks[0].stall).toEqual({ words: "silent for 3 h", since: 1 });
  expect(got.feedback).toEqual({ rows: [] });
});

test("main.ts makes the snapshot once, through buildSnapshot and the stages it hands to stagesOf in this order", () => {
  const main = readFileSync(join(import.meta.dir, "main.ts"), "utf8");
  expect(main).toContain("live.setSnapshot(buildSnapshot(compat.snapshot({");
  expect(main).toContain("}), STAGES, b));");
  expect(main.match(/live\.setSnapshot\(/g)?.length).toBe(1);
  expect(main).toContain("stagesOf<Parameters<NonNullable<typeof model.onBuild>>[0]>({ next: withNext, triage: withTriage, alerts: alertNewAnd, stalls, feedback: withFeedback })");
});
