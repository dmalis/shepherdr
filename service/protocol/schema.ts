// The contract's schemas, checked by Ajv (draft-07), behind one call: schemaErrors. Ajv reads the schemas themselves,
// so a keyword the protocol starts using needs no code here (docs/specs/layers/2-the-contract.md). Python's twin is
// protocol.py's schema_errors; test/test_protocol.py proves both give the same verdict and the same over-limit fields on
// every fixture, and on the official JSON Schema test suite's draft-07 cases.
import Ajv, { type ErrorObject } from "ajv";
import type { Json } from "../../web/shared/protocol-gen.ts";

export type Obj = { [key: string]: Json };
/** One failure: the field's path, the keyword (with the property it names, as required:x), and for a length or size
 * rule its limit and what it got. */
export type SchemaError = [path: string, keyword: string, limit: number | null, got: number | null];

/** RFC 3339's date-time, as protocol.py's _DATE_TIME: Ajv's own format would need ajv-formats and differ from Python. */
const DATE_TIME = /^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[Tt]([01][0-9]|2[0-3]):[0-5][0-9]:([0-5][0-9]|60)(\.[0-9]+)?([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$/;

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

/** One Ajv per schema set, every schema compiled once. Strict: a keyword Ajv doesn't know throws when the schemas
 * load. Own properties only, so an inherited name (toString) never counts as a field, as in Python. Nothing is
 * coerced, defaulted or removed (Ajv's defaults); every error is kept (allErrors), so a message names every field
 * over its limit. */
const engines = new WeakMap<object, Ajv>();
function engine(schemas: { [file: string]: Json }): Ajv {
  let ajv = engines.get(schemas);
  if (!ajv) {
    ajv = new Ajv({ allErrors: true, strictTypes: false, ownProperties: true, formats: { "date-time": DATE_TIME },
      schemas: Object.values(schemas) as object[] });
    engines.set(schemas, ajv);
  }
  return ajv;
}

/** The one call into the schema checker: [] when value is valid. schemas is protocol-gen.ts's DATA.schemas, each
 * known by its $id. A path reads as the contract names a field: payload.options[0].label. */
export function schemaErrors(schemas: { [file: string]: Json }, schemaId: string, value: unknown): SchemaError[] {
  const validate = engine(schemas).getSchema(schemaId);
  if (!validate) throw new Error(`protocol schema not found: ${schemaId}`);
  if (validate(value)) return [];
  return (validate.errors ?? []).map((e) => one(e, value));
}

function one(e: ErrorObject, value: unknown): SchemaError {
  let path = "", at: unknown = value;
  for (const raw of e.instancePath.split("/").slice(1)) {
    const key = raw.replaceAll("~1", "/").replaceAll("~0", "~");
    path += Array.isArray(at) ? `[${key}]` : path ? `.${key}` : key;
    at = (at as Record<string, unknown>)[key];
  }
  const p = e.params as Record<string, unknown>;
  const named = p.missingProperty ?? p.additionalProperty ?? p.propertyName ?? p.property;
  const limit = typeof p.limit === "number" ? p.limit : null;
  const got = limit === null ? null : typeof at === "string" ? [...at].length : Array.isArray(at) ? at.length
    : typeof at === "number" ? at : Object.keys(at as object).length;
  return [path, named === undefined ? e.keyword : `${e.keyword}:${named}`, limit, got];
}
