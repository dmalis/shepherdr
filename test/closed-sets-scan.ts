// test_repo.py's ClosedSets, the TypeScript and JavaScript half: finds each string literal compared as a raw value,
// by syntax (the TypeScript parser, already a dev dependency), so parentheses, comments and spacing change nothing.
// Reads {path: source} on stdin, writes {path: [[value, the compare's text], ...]}.
//   ===, !==, ==, != with a literal on either side; case "x"; .includes("x") / .has / .indexOf / .lastIndexOf on any
//   receiver; ["x", ...].includes(y). A literal is "x", 'x' or a template with no ${}.
import ts from "typescript";

type Found = [value: string, text: string][];

const EQ = new Set([ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken,
  ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken]);
const LOOKUPS = new Set(["includes", "has", "indexOf", "lastIndexOf"]);

function literal(n: ts.Node): string | null {
  while (ts.isParenthesizedExpression(n) || ts.isAsExpression(n) || ts.isSatisfiesExpression(n) ||
    ts.isTypeAssertionExpression(n) || ts.isNonNullExpression(n)) n = n.expression;
  return ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n) ? n.text : null;
}

export function scan(path: string, src: string): Found {
  const kind = path.endsWith(".tsx") ? ts.ScriptKind.TSX : path.endsWith(".jsx") ? ts.ScriptKind.JSX
    : /\.m?js$/.test(path) ? ts.ScriptKind.JS : ts.ScriptKind.TS;
  const file = ts.createSourceFile(path, src, ts.ScriptTarget.Latest, true, kind);
  const out: Found = [];
  const text = (n: ts.Node) => n.getText(file).replace(/\s+/g, " ");
  const visit = (n: ts.Node): void => {
    if (ts.isBinaryExpression(n) && EQ.has(n.operatorToken.kind)) {
      for (const side of [n.left, n.right]) {
        const v = literal(side);
        if (v !== null) out.push([v, text(n)]);
      }
    } else if (ts.isCaseClause(n)) {
      const v = literal(n.expression);
      if (v !== null) out.push([v, `case ${text(n.expression)}`]);
    } else if (ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression) &&
      LOOKUPS.has(n.expression.name.text)) {
      const v = n.arguments.length ? literal(n.arguments[0]) : null;
      if (v !== null) out.push([v, text(n)]);
      let recv: ts.Node = n.expression.expression;
      while (ts.isParenthesizedExpression(recv) || ts.isAsExpression(recv)) recv = recv.expression;
      if (ts.isArrayLiteralExpression(recv)) {
        for (const e of recv.elements) {
          const ev = literal(e);
          if (ev !== null) out.push([ev, text(n)]);
        }
      }
    }
    ts.forEachChild(n, visit);
  };
  visit(file);
  return out;
}

if (import.meta.main) {
  const files = JSON.parse(await Bun.stdin.text()) as Record<string, string>;
  const out: Record<string, Found> = {};
  for (const [path, src] of Object.entries(files)) out[path] = scan(path, src);
  process.stdout.write(JSON.stringify(out));
}
