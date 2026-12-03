// Plays every fixture in a folder through the TypeScript contract and prints one JSON object:
// {"lint": [...], "fixtures": {"<file>": {"roles": [...], "steps": [answer + "after", ...]}}, "stalls": {...}, "seen": {...}}.
// A step without a caller is vouched for by the fixture: its from is the caller check's answer.
// test/test_protocol.py runs it and compares every step with Python's answer.
//   bun service/protocol/play.ts protocol/fixtures
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { canonical } from "./schema.ts";
import { Contract } from "./contract.ts";
import { AGENT_STATE, HELD_CAUSE, MARK } from "../../web/shared/protocol-gen.ts";

type Rec = Record<string, any>;

export function play(contract: Contract, fixture: Rec): Rec {
  const valid = (r: Rec) => contract.roleProblems(r.profile).length === 0;
  const roles = (fixture.roles ?? []) as Rec[];
  const book = contract.conversations(roles.filter(valid).map((r) => r.profile));
  const steps = (fixture.steps as Rec[]).map((step) => {
    const answer = book.take(structuredClone(step.message), "caller" in step ? step.caller : (step.message.from ?? null)).asDict();
    answer.after = Object.fromEntries(Object.keys(step.state ?? {}).map((k) => [k, book.state(k)]));
    return answer;
  });
  return { roles: roles.map((r) => (valid(r) ? "valid" : "invalid")), steps: JSON.parse(canonical(steps)) };
}

if (import.meta.main) {
  const dir = process.argv[2];
  const contract = Contract.load();
  const fixtures: Rec = {};
  for (const f of readdirSync(dir).filter((f) => f.endsWith(".json")).sort()) {
    fixtures[f] = play(contract, JSON.parse(readFileSync(join(dir, f), "utf8")));
  }
  const stalls: Rec = {};
  for (const [table, values] of [["agent_state", AGENT_STATE], ["mark", MARK], ["held_cause", HELD_CAUSE]] as const) {
    stalls[table] = Object.fromEntries(values.map((v) => [v, contract.stallLimit(...([table, v] as Parameters<Contract["stallLimit"]>))]));
  }
  const seen = Object.fromEntries(MARK.map((m) => [m, contract.seen(m)]));
  process.stdout.write(canonical({ lint: contract.lint(), fixtures, stalls, seen }) + "\n");
}
