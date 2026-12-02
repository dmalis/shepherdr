// Ajv, the engine behind schemaErrors, on the official JSON Schema test suite's draft-07 cases
// (test/json-schema-suite; Python's run is test_protocol.OfficialSuite). Set up as Ajv's own draft-07 runner is: no
// strict mode (a lone `if` is valid draft-07), $ref's siblings ignored as draft-07 says, formats as annotations, each
// case's external schemas added; own properties only, as at runtime. Runtime keeps strict mode for the protocol's own
// schemas (schema.ts).
import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import Ajv from "ajv";

const DIR = join(import.meta.dir, "..", "..", "test", "json-schema-suite");
type Case = { file: string; description: string; schema: object | boolean; externalSchemas?: Record<string, object>;
  tests: { description: string; data: unknown; valid: boolean }[] };

test("Ajv is right on every draft-07 case but the named exceptions, and each exception still fails", () => {
  const suite = JSON.parse(readFileSync(join(DIR, "draft7.json"), "utf8")) as { cases: Case[] };
  const exceptions = JSON.parse(readFileSync(join(DIR, "ajv-exceptions.json"), "utf8")).cases as Record<string, string>;
  const wrong: string[] = [];
  let right = 0;
  for (const c of suite.cases) {
    const ajv = new Ajv({ strict: false, ignoreKeywordsWithRef: true, validateFormats: false, allErrors: true,
      ownProperties: true, logger: false });
    for (const [uri, s] of Object.entries(c.externalSchemas ?? {})) ajv.addSchema(s, uri);
    let validate: ((d: unknown) => boolean) | null = null;
    try {
      validate = ajv.compile(c.schema as object);
    } catch {
      validate = null;
    }
    for (const t of c.tests) {
      const name = `${c.file}: ${c.description}: ${t.description}`;
      if (validate && validate(t.data) === t.valid) right++;
      else wrong.push(name);
    }
  }
  expect(wrong.sort()).toEqual(Object.keys(exceptions).sort());
  expect(right).toBeGreaterThan(900);
});
