// protocol/asyncapi.yaml read by the official AsyncAPI parser (@asyncapi/parser, a dev dependency, CI only): an error
// fails, a warning is shown. The parser checks the document; nothing is generated from it (docs/specs/rebuild.md,
// "The contract's tooling"). Run: bun test/asyncapi-check.ts [file]
import { Parser, fromFile } from "@asyncapi/parser";
import { join } from "node:path";

const file = process.argv[2] ?? join(import.meta.dir, "..", "protocol", "asyncapi.yaml");
const { document, diagnostics } = await fromFile(new Parser(), file).parse();
const ERROR = 0; // the parser's DiagnosticSeverity.Error
for (const d of diagnostics) {
  const where = d.path.join("/") || "(root)";
  console.log(`${d.severity === ERROR ? "error" : "warning"} ${d.code}: ${d.message} at ${where}`);
}
if (!document || diagnostics.some((d) => d.severity === ERROR)) {
  console.error(`${file}: the AsyncAPI parser refuses it`);
  process.exit(1);
}
console.log(`${file}: a valid AsyncAPI document`);
