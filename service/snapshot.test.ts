import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { buildSnapshot, type Stage } from "./snapshot.ts";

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

test("main.ts lists the stages in the order that keeps its rules: Triage and questions before the alerts, stalls after, Feedback last", () => {
  const main = readFileSync(join(import.meta.dir, "main.ts"), "utf8");
  // the one place the snapshot is made: through the list, from the model's snapshot, the build as its last argument
  expect(main).toContain("live.setSnapshot(buildSnapshot(compat.snapshot({");
  expect(main).toContain("}), STAGES, b));");
  expect(main.match(/live\.setSnapshot\(/g)?.length).toBe(1);
  const list = /const STAGES[^=]*= \[([^\]]*\)[^\]]*)\];/.exec(main)?.[1] ?? "";
  const names = ["withNext", "withTriage", "withAsks", "alertNewAnd", "stalls.apply", "withFeedback"].map((n) => list.indexOf(n));
  expect(names.every((i) => i >= 0)).toBe(true);
  expect([...names].sort((a, b) => a - b)).toEqual(names);
});
