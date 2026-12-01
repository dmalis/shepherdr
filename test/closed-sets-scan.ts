// test_repo.py's ClosedSets, the TypeScript and JavaScript half: finds each string literal compared as a raw value,
// by syntax (the TypeScript parser, already a dev dependency), so parentheses, comments and spacing change nothing.
// Reads {path: source} on stdin, writes {path: [[value, "scope: the compare's text"], ...]}; the scope is the
// enclosing named functions, methods and classes, and a case carries its switch's selector.
//   ===, !==, ==, != with a literal on either side; case "x"; .includes("x") / .has / .indexOf / .lastIndexOf on any
//   receiver; ["x", ...].includes(y) and new Set(["x", ...]).has(y). A literal is "x", 'x' or a template with no ${}.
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
  const nameOf = (n: ts.Node): string | null => {
    if ((ts.isFunctionDeclaration(n) || ts.isMethodDeclaration(n) || ts.isClassDeclaration(n) ||
      ts.isGetAccessorDeclaration(n) || ts.isSetAccessorDeclaration(n) || ts.isFunctionExpression(n)) && n.name) {
      return n.name.getText(file);
    }
    if ((ts.isArrowFunction(n) || ts.isFunctionExpression(n)) &&
      (ts.isVariableDeclaration(n.parent) || ts.isPropertyAssignment(n.parent) || ts.isPropertyDeclaration(n.parent))) {
      return n.parent.name.getText(file);
    }
    return null;
  };
  const scope = (n: ts.Node): string => {
    const names: string[] = [];
    for (let p = n.parent; p; p = p.parent) {
      const name = nameOf(p);
      if (name) names.unshift(name);
    }
    return names.join(".") || "<module>";
  };
  const push = (v: string, n: ts.Node, t: string) => out.push([v, `${scope(n)}: ${t}`]);
  const visit = (n: ts.Node): void => {
    if (ts.isBinaryExpression(n) && EQ.has(n.operatorToken.kind)) {
      for (const side of [n.left, n.right]) {
        const v = literal(side);
        if (v !== null) push(v, n, text(n));
      }
    } else if (ts.isCaseClause(n)) {
      const v = literal(n.expression);
      const selector = (n.parent.parent as ts.SwitchStatement).expression;
      if (v !== null) push(v, n, `switch (${text(selector)}) case ${text(n.expression)}`);
    } else if (ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression) &&
      LOOKUPS.has(n.expression.name.text)) {
      const v = n.arguments.length ? literal(n.arguments[0]) : null;
      if (v !== null) push(v, n, text(n));
      let recv: ts.Node = n.expression.expression;
      while (ts.isParenthesizedExpression(recv) || ts.isAsExpression(recv)) recv = recv.expression;
      if (ts.isNewExpression(recv) && ts.isIdentifier(recv.expression) && /^(Set|Map)$/.test(recv.expression.text) &&
        recv.arguments?.length) recv = recv.arguments[0];
      if (ts.isArrayLiteralExpression(recv)) {
        for (const e of recv.elements) {
          const ev = literal(e);
          if (ev !== null) push(ev, n, text(n));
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
