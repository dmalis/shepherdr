// Agent state's word in TypeScript gives the table's answer for every case (test/agent-state-cases.json), the same file
// shepherdr_task/agent_word.py's test reads. Cases with a screen too (layer 6c): the Hub's word reads a screen its
// program doesn't report through the same harness rules (docs/specs/layers/6-agent-state.md, "Part 6c, as built").
import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { agentState, MID_TURN } from "./agent-state.ts";

const { cases } = JSON.parse(readFileSync(new URL("../test/agent-state-cases.json", import.meta.url), "utf8"));

for (const c of cases) {
  test(c.why, () => {
    const w = agentState(c.record, c.screen ?? null);
    expect(w.state).toBe(c.state);
    for (const field of ["cause", "since", "progress", "asks"] as const) if (field in c) expect(w[field] ?? null).toBe(c[field]);
  });
}

test("its turn isn't over: working or asking", () => {
  expect([...MID_TURN].sort()).toEqual(["asking", "working"]);
});
