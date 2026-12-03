// The service's one log (layer 4b, docs/specs/layers/4-install-health.md): every part of the service writes through
// `log`. One JSON line each, the same format as shepherdr-task's (mods/tasks/bin/shepherdr_task/logs.py;
// test/fixtures/log-line.json holds both to it): at, level, proc, pid, task, cause, msg, then the caller's own fields.
// - task: the task the line is about, or null. cause: why it happened (an error, a refusal's reason).
// - Secrets are redacted: a field named like one, and a text shaped like one.
// - The file is service.jsonl in the service data folder's logs/, bounded: at MAX_BYTES it moves to .1 (and .1 to .2,
//   KEEP older files in all). The service is its one writer. Each line also goes to stderr: journald's or launchd's copy.
// - Logging never throws.
// Own module, not the plan's Pino: the installed service ships no node_modules, and one line format with a size bound is
// these few lines.
import { appendFileSync, chmodSync, mkdirSync, renameSync, statSync } from "node:fs";
import { join } from "node:path";
import { DATA } from "./paths.ts";

const MAX_BYTES = 2 * 1024 * 1024;
const KEEP = 2;
const TEXT = 8000; // a longer text is cut, so one line can't be the whole bound
const DEPTH = 6; // a field nested deeper is left out (a value that holds itself ends here)

// the same rules as logs.py's; the fixture's cases hold both to them
const SECRET_NAME = /(token|secret|password|passwd|authorization|cookie|api[-_]?key|private[-_]?key)$/i;
const SECRET_FLAG = /^--[\w-]{0,64}(?:token|password|passwd|secret|key)$/i; // in an argv list, the next item is it
const SECRET_TEXT: [RegExp, string][] = [
  [/\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}/gi, "$1 [redacted]"],
  // an Authorization header, its scheme kept
  [/(authorization["']?\s*[:=]\s*["']?(?:(?:bearer|basic|token|digest|bot|apikey|oauth)\s+)?)(?!(?:bearer|basic|token|digest|bot|apikey|oauth)\s|\[redacted\])[^\s"',\[]+/gi, "$1[redacted]"],
  // a URL's query parameter ends at the next &
  [/([?&][\w.-]{0,64}(?:token|secret|password|passwd|key)=)(?!\[redacted\])[^&\s"']+/gi, "$1[redacted]"],
  // --token VALUE, --token=VALUE, and '--token', 'VALUE' in a printed argv
  [/(--[\w-]{0,64}(?:token|password|passwd|secret|key)(?:=|["']?\s*,\s*|\s+))(?!\[redacted\])(?:"[^"]*"|'[^']*'|[^\s"']+)/gi, "$1[redacted]"],
  // TOKEN=VALUE, AWS_SECRET_ACCESS_KEY=VALUE
  [/((?:token|secret|password|passwd|key)=)(?!\[redacted\])(?:"[^"]*"|'[^']*'|[^\s"']+)/gi, "$1[redacted]"],
  // "password": "VALUE" in a printed body
  [/(["'][\w.-]{0,64}(?:token|secret|password|passwd|api[-_]?key|private[-_]?key)["']\s*:\s*)(["'])(?!\[redacted\])[^"']*["']/gi, "$1$2[redacted]$2"],
  [/\b(?:sk-[A-Za-z0-9_-]{16,}|sk_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abprs]-[A-Za-z0-9-]{10,})/gi, "[redacted]"],
  [/(:\/\/)[^/\s:@]+:[^/\s@]+@/g, "$1[redacted]@"],
];

function clean(v: unknown, depth = 0): unknown {
  if (typeof v === "string") {
    const out = SECRET_TEXT.reduce((s, [shape, to]) => s.replace(shape, to), v);
    return out.length > TEXT ? `${out.slice(0, TEXT)}…` : out;
  }
  if (typeof v === "bigint") return String(v);
  if (v instanceof Error) return clean(`${v.name}: ${v.message}`);
  if (!v || typeof v !== "object") return v;
  if (depth >= DEPTH) return "…";
  if (Array.isArray(v)) return v.map((x, i) => (typeof v[i - 1] === "string" && SECRET_FLAG.test(v[i - 1]) ? "[redacted]" : clean(x, depth + 1)));
  return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, SECRET_NAME.test(k) ? "[redacted]" : clean(x, depth + 1)]));
}

export type Fields = { task?: string | null; cause?: unknown; [name: string]: unknown };
export interface Log {
  info(msg: string, fields?: Fields): void;
  warn(msg: string, fields?: Fields): void;
  error(msg: string, fields?: Fields): void;
  /** a logger whose every line carries these fields too */
  child(bound: Fields): Log;
}

export interface Options { proc: string; folder: string; echo?: (text: string) => void; maxBytes?: number; keep?: number }

export function openLog(o: Options, bound: Fields = {}): Log {
  const file = join(o.folder, `${o.proc}.jsonl`);
  const max = o.maxBytes ?? MAX_BYTES, keep = o.keep ?? KEEP;
  const write = (level: string, msg: string, fields: Fields) => {
    let text: string;
    try {
      const { task = null, cause = null, ...rest } = { ...bound, ...fields };
      const line: Record<string, unknown> = { at: new Date().toISOString(), level, proc: o.proc, pid: process.pid, task: clean(task), cause: clean(cause), msg: clean(msg) };
      for (const [k, v] of Object.entries(clean(rest) as Record<string, unknown>)) if (!(k in line)) line[k] = v;
      text = JSON.stringify(line) + "\n";
    } catch { return; }
    try { o.echo?.(text); } catch {}
    try {
      mkdirSync(o.folder, { recursive: true, mode: 0o700 });
      let size = 0;
      try { size = statSync(file).size; } catch {}
      if (size && size + Buffer.byteLength(text) > max) {
        for (let n = keep; n > 0; n--) try { renameSync(n > 1 ? `${file}.${n - 1}` : file, `${file}.${n}`); } catch {}
      }
      try { if (statSync(file).mode & 0o077) chmodSync(file, 0o600); } catch {} // its owner's alone, an older one included
      appendFileSync(file, text, { mode: 0o600 });
    } catch {}
  };
  return {
    info: (msg, fields = {}) => write("info", msg, fields),
    warn: (msg, fields = {}) => write("warn", msg, fields),
    error: (msg, fields = {}) => write("error", msg, fields),
    child: (more) => openLog(o, { ...bound, ...more }),
  };
}

export const log = openLog({ proc: "service", folder: join(DATA, "logs"), echo: (text) => void process.stderr.write(text) });
