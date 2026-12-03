// Agent state's word in TypeScript gives the table's answer for every case (test/agent-state-cases.json), the same file
// shepherdr_task/agent_word.py's test reads. Cases with a screen are the engine's only: the service reads a screen through
// its cards (core/screens.js) until the harness adapters (docs/specs/layers/6-agent-state.md, 6b).
import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { agentState, MID_TURN } from "./agent-state.ts";

const { cases } = JSON.parse(readFileSync(new URL("../test/agent-state-cases.json", import.meta.url), "utf8"));

for (const c of cases.filter((c: any) => !c.screen)) {
  test(c.why, () => {
    const w = agentState(c.record);
    expect(w.state).toBe(c.state);
    for (const field of ["cause", "since", "progress", "asks"] as const) if (field in c) expect(w[field] ?? null).toBe(c[field]);
  });
}

test("its turn isn't over: working or asking", () => {
  expect([...MID_TURN].sort()).toEqual(["asking", "working"]);
});
