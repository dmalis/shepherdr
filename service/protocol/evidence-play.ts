// Plays protocol/cases/evidence.json through the TypeScript evidence rule and prints its verdicts as one JSON array.
// test/test_evidence.py runs it and compares each verdict with Python's.
//   bun service/protocol/evidence-play.ts protocol/cases/evidence.json
import { readFileSync } from "node:fs";
import { judge, type MarkTries, type Now } from "./evidence.ts";
import { canonical } from "./schema.ts";

if (import.meta.main) {
  const cases = JSON.parse(readFileSync(process.argv[2], "utf8")).cases as { mark: MarkTries; now: Now }[];
  process.stdout.write(canonical(cases.map((c) => judge(c.mark, c.now))) + "\n");
}
