// JSON Schema draft-07, the keywords protocol/schemas use and no more: the twin of the checker in
// mods/tasks/bin/shepherdr_task/protocol.py, so both languages answer the same. An unknown keyword throws, so a schema
// change that needs one fails loudly in both at once. Why no library: shepherdr-task travels as a stdlib-only zipapp,
// so Python needs its own; one small checker written twice gives one behaviour, where ajv on one side would not.
import type { Json } from "../../web/shared/protocol-gen.ts";

export type Obj = { [key: string]: Json };
/** One failure: the field's path, the keyword, and for a length or size rule its limit and what it got. */
export type SchemaError = [path: string, keyword: string, limit: number | null, got: number | null];

const IGNORED = new Set(["$schema", "$id", "title", "description", "definitions", "$comment", "examples", "default"]);
const KEYWORDS = new Set(["$ref", "type", "enum", "const", "minLength", "maxLength", "pattern", "format", "minimum",
  "maximum", "minItems", "maxItems", "uniqueItems", "items", "contains", "required", "minProperties", "maxProperties",
  "properties", "additionalProperties", "propertyNames", "dependencies", "allOf", "anyOf", "oneOf", "not", "if"]);
const DATE_TIME = /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])[Tt]([01]\d|2[0-3]):[0-5]\d:([0-5]\d|60)(\.\d+)?([Zz]|[+-]([01]\d|2[0-3]):[0-5]\d)$/;

/** One JSON text per value: sorted keys, no spaces, numbers as JavaScript writes them (the rule Python's
 * canonical() follows, so 3800.0 is 3800 and 1e21 is 1e+21 in both). Also how two values are compared. */
export function canonical(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  const o = value as { [key: string]: unknown };
  return "{" + Object.keys(o).sort(byCodePoint).filter((k) => o[k] !== undefined)
    .map((k) => JSON.stringify(k) + ":" + canonical(o[k])).join(",") + "}";
}

/** Python sorts keys by code point; JavaScript's default sort is by UTF-16 unit. */
function byCodePoint(a: string, b: string): number {
  const x = [...a], y = [...b];
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    const d = x[i].codePointAt(0)! - y[i].codePointAt(0)!;
    if (d) return d;
  }
  return x.length - y.length;
}

/** The contract's one numeric domain is the double, which JavaScript already holds; a number no double holds
 * (1e400 parses to Infinity, NaN) makes the message invalid, as Python's as_doubles() does. */
export function allFinite(v: unknown): boolean {
  if (typeof v === "number") return Number.isFinite(v);
  if (Array.isArray(v)) return v.every(allFinite);
  if (v !== null && typeof v === "object") return Object.values(v).every(allFinite);
  return true;
}

export function typeOf(v: unknown): string {
  if (v === null) return "null";
  if (typeof v === "boolean") return "boolean";
  if (typeof v === "number") return "number";
  if (typeof v === "string") return "string";
  if (Array.isArray(v)) return "array";
  return "object";
}

function isType(v: unknown, t: string): boolean {
  if (t === "integer") return typeof v === "number" && Number.isInteger(v);
  return typeOf(v) === t;
}

const patterns = new Map<string, RegExp>();
function pattern(p: string): RegExp {
  let r = patterns.get(p);
  if (!r) patterns.set(p, (r = new RegExp(p, "u")));
  return r;
}

function pathOf(path: (string | number)[]): string {
  let out = "";
  for (const p of path) out += typeof p === "number" ? `[${p}]` : out ? `.${p}` : p;
  return out;
}

function dirname(p: string): string {
  const i = p.lastIndexOf("/");
  return i < 0 ? "" : p.slice(0, i);
}

function normalize(p: string): string {
  const out: string[] = [];
  for (const part of p.split("/")) {
    if (part === "" || part === ".") continue;
    if (part === "..") out.pop();
    else out.push(part);
  }
  return out.join("/");
}

/** Every schema by its $id, and one call: errors(schemaId, value). */
/** The one call into the schema checker: [] when value is valid. schemas is protocol-gen.ts's DATA.schemas. Everything
 * else reads the schemas as data (follow), so a library can replace the checker here alone (the library research may;
 * Python's twin is protocol.py's schema_errors). */
export function schemaErrors(schemas: { [file: string]: Json }, schemaId: string, value: unknown): SchemaError[] {
  return new Schemas(schemas).errors(schemaId, value);
}

/** A $ref read as data: [the schema id it lands in, the node]. docs is every schema by its $id. */
export function follow(docs: Map<string, Obj>, base: string, ref: string): [string, Json] {
  const hash = ref.indexOf("#");
  const file = hash < 0 ? ref : ref.slice(0, hash);
  const frag = hash < 0 ? "" : ref.slice(hash + 1);
  const sid = file ? normalize((dirname(base) ? dirname(base) + "/" : "") + file) : base;
  let node: Json = docs.get(sid)!;
  for (const part of frag.split("/").filter(Boolean)) node = (node as Obj)[part];
  return [sid, node];
}

/** The checker behind schemaErrors. */
export class Schemas {
  byId = new Map<string, Obj>();

  constructor(schemas: { [file: string]: Json }) {
    for (const s of Object.values(schemas)) this.byId.set((s as Obj)["$id"] as string, s as Obj);
  }

  resolve(base: string, ref: string): [string, Json] {
    return follow(this.byId, base, ref);
  }

  errors(schemaId: string, value: unknown): SchemaError[] {
    const out: SchemaError[] = [];
    this.check(schemaId, this.byId.get(schemaId)!, value, [], out);
    return out;
  }

  valid(schemaId: string, value: unknown): boolean {
    return this.errors(schemaId, value).length === 0;
  }

  private check(base: string, s: Json, v: unknown, path: (string | number)[], out: SchemaError[]): void {
    if (s === true) return;
    if (s === false) {
      out.push([pathOf(path), "false", null, null]);
      return;
    }
    const o = s as Obj;
    if ("$ref" in o) { // draft-07: $ref ignores its siblings
      const [sid, node] = this.resolve(base, o["$ref"] as string);
      this.check(sid, node, v, path, out);
      return;
    }
    for (const key of Object.keys(o)) {
      if (!IGNORED.has(key) && !KEYWORDS.has(key) && key !== "then" && key !== "else") {
        throw new Error(`protocol schema keyword not supported: ${key}`);
      }
    }
    const bad = (keyword: string, limit: number | null = null, got: number | null = null) =>
      out.push([pathOf(path), keyword, limit, got]);
    const sub = (schema: Json, value: unknown, p = path): SchemaError[] => {
      const e: SchemaError[] = [];
      this.check(base, schema, value, p, e);
      return e;
    };
    const num = (k: string) => o[k] as number;

    if ("type" in o) {
      const ts = Array.isArray(o.type) ? (o.type as string[]) : [o.type as string];
      if (!ts.some((t) => isType(v, t))) {
        bad("type");
        return;
      }
    }
    if ("enum" in o && !(o.enum as Json[]).map(canonical).includes(canonical(v))) bad("enum");
    if ("const" in o && canonical(v) !== canonical(o.const)) bad("const");
    if (typeof v === "string") {
      const n = [...v].length; // code points, as Python's len
      if ("minLength" in o && n < num("minLength")) bad("minLength", num("minLength"), n);
      if ("maxLength" in o && n > num("maxLength")) bad("maxLength", num("maxLength"), n);
      if ("pattern" in o && !pattern(o.pattern as string).test(v)) bad("pattern");
      if (o.format === "date-time" && !DATE_TIME.test(v)) bad("format");
    }
    if (typeof v === "number") {
      if ("minimum" in o && v < num("minimum")) bad("minimum", num("minimum"), v);
      if ("maximum" in o && v > num("maximum")) bad("maximum", num("maximum"), v);
    }
    if (Array.isArray(v)) {
      if ("minItems" in o && v.length < num("minItems")) bad("minItems", num("minItems"), v.length);
      if ("maxItems" in o && v.length > num("maxItems")) bad("maxItems", num("maxItems"), v.length);
      if (o.uniqueItems && new Set(v.map(canonical)).size !== v.length) bad("uniqueItems");
      if ("items" in o) v.forEach((x, i) => out.push(...sub(o.items, x, [...path, i])));
      if ("contains" in o && !v.some((x, i) => sub(o.contains, x, [...path, i]).length === 0)) bad("contains");
    }
    if (typeOf(v) === "object") {
      const ov = v as { [key: string]: unknown };
      const keys = Object.keys(ov);
      for (const k of (o.required as string[] | undefined) ?? []) if (!(k in ov)) bad("required:" + k);
      if ("minProperties" in o && keys.length < num("minProperties")) bad("minProperties", num("minProperties"), keys.length);
      if ("maxProperties" in o && keys.length > num("maxProperties")) bad("maxProperties", num("maxProperties"), keys.length);
      const props = (o.properties as Obj | undefined) ?? {};
      for (const k of keys) {
        if (k in props) out.push(...sub(props[k], ov[k], [...path, k]));
        else if ("additionalProperties" in o) {
          if (o.additionalProperties === false) bad("additionalProperties:" + k);
          else out.push(...sub(o.additionalProperties, ov[k], [...path, k]));
        }
        if ("propertyNames" in o && sub(o.propertyNames, k, [...path, k]).length) bad("propertyNames:" + k);
      }
      for (const [k, dep] of Object.entries((o.dependencies as Obj | undefined) ?? {})) {
        if (!(k in ov)) continue;
        if (Array.isArray(dep)) {
          for (const d of dep as string[]) if (!(d in ov)) bad("dependencies:" + k);
        } else out.push(...sub(dep, v));
      }
    }
    for (const x of (o.allOf as Json[] | undefined) ?? []) out.push(...sub(x, v));
    if ("anyOf" in o) {
      const tries = (o.anyOf as Json[]).map((x) => sub(x, v));
      if (tries.every((t) => t.length)) {
        for (const t of tries) out.push(...t.filter((e) => e[1] === "maxLength"));
        bad("anyOf");
      }
    }
    if ("oneOf" in o) {
      const tries = (o.oneOf as Json[]).map((x) => sub(x, v));
      if (tries.filter((t) => !t.length).length !== 1) {
        for (const t of tries) out.push(...t.filter((e) => e[1] === "maxLength"));
        bad("oneOf");
      }
    }
    if ("not" in o && !sub(o.not, v).length) bad("not");
    if ("if" in o) {
      const branch = !sub(o.if, v).length ? o.then : o.else;
      if (branch !== undefined) out.push(...sub(branch, v));
    }
  }
}
