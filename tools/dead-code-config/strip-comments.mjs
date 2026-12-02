// tools/dead-code's comment remover: reads a JSON list of file paths on stdin, writes {path: the file's text with its
// comments blanked} on stdout. TypeScript's own parser says what a comment is, so a `/*` inside a `//` comment, a `//`
// inside a string, template or regex, and JSX text that starts with `//` are all left as the code or text they are.
// Run by node from the repo's own node_modules (typescript is a devDependency); never shipped.
import fs from "node:fs";
import ts from "typescript";

function blank(text, ranges) {
  let out = "", at = 0;
  for (const [pos, end] of [...ranges].sort((a, b) => a[0] - b[0])) {
    if (pos < at) continue;
    // blank everything but the line breaks of every kind (\n, \r, U+2028, U+2029), so a line count stays true
    out += text.slice(at, pos) + text.slice(pos, end).replace(/[^\n\r\u2028\u2029]/g, " ");
    at = end;
  }
  return out + text.slice(at);
}

function commentRanges(path, text) {
  const kind = path.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const file = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, path.match(/\.[mc]?js$/) ? ts.ScriptKind.JS : kind);
  const seen = new Map();
  const note = (r) => { for (const c of r || []) seen.set(c.pos, [c.pos, c.end]); };
  const visit = (node) => {
    const kids = node.getChildren(file);
    if (!kids.length && node.kind !== ts.SyntaxKind.JsxText) {   // a token: the comments before it
      note(ts.getLeadingCommentRanges(text, node.pos));
      note(ts.getTrailingCommentRanges(text, node.pos));
    }
    kids.forEach(visit);
  };
  visit(file);
  return seen.values();
}

const paths = JSON.parse(fs.readFileSync(0, "utf8"));
const out = {};
for (const path of paths) {
  let text;
  try { text = fs.readFileSync(path, "utf8"); } catch { continue; }
  out[path] = blank(text, commentRanges(path, text));
}
process.stdout.write(JSON.stringify(out));
