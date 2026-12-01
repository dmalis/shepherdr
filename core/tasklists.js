// Every folder's task list in a machine's ~/.herdr/tasks, as the Tasks and Jump panels read them.
// Shared core: the source is core/tasklists.js (the window's mods, the service and the web app all use it);
// bin/sync-shared copies it into each mod in lib/COPIES. Edit core/tasklists.js, never a copy, then run bin/sync-shared.
//
// The rule (shepherdr-task's is_task_list in mods/tasks/bin/shepherdr_task/store.py; keep them equal): a
// file there is a task list only when it's a JSON object with a string "folder" and a list
// "tasks". Everything else (shepherdr-task's own .news.json, .seen.json, .newslog.json, ...; some are
// lists) is skipped. A folder under a hidden one has a dot slug (~/.config/x: .config-x.json), so
// file names can't tell them apart.

// Prints each file's name on a line, then the file, then a line of its own between files (output
// stops at a NUL, so not that). Run with exec("sh", ["-c", READ_LISTS], { on }).
import { SH } from "./paths.js";
export const READ_LISTS = SH + 'cd "${SHEPHERDR_TASK_STORE:-$SHEP_TASKS}" 2>/dev/null || exit 0; for f in *.json .*.json; do [ -f "$f" ] && printf "%s\\n" "$f" && cat "$f" && printf "\\n@@shepherdr-task-list@@\\n"; done; true';

export const isTaskList = (d) => !!d && typeof d === "object" && !Array.isArray(d) && typeof d.folder === "string" && Array.isArray(d.tasks);

// One of READ_LISTS's files by its name (".autopilot.json": that machine's Autopilot), parsed; null when it isn't there.
export function fileIn(stdout, name) {
  for (const x of (stdout ?? "").split("\n@@shepherdr-task-list@@\n")) {
    const nl = x.indexOf("\n");
    if (x.slice(0, nl) !== name) continue;
    try { return JSON.parse(x.slice(nl + 1)); } catch { return null; }
  }
  return null;
}

// READ_LISTS's output -> [{ slug, ...list }], task lists only.
export function taskLists(stdout) {
  const out = [];
  for (const x of (stdout ?? "").split("\n@@shepherdr-task-list@@\n")) {
    if (!x.trim()) continue;
    const nl = x.indexOf("\n");
    let d = null;
    try { d = JSON.parse(x.slice(nl + 1)); } catch {}
    const slug = x.slice(0, nl).replace(/\.json$/, "");
    if (slug && isTaskList(d)) out.push({ slug, ...d });
  }
  return out;
}

// ---- the window's panels (#1175) ----------------------------------------------------------------------------------
// Herdr caps an exec's output at 8 MiB and the window's script runtime stops ("interrupted") on a big string: a busy
// machine's lists (hundreds of archived tasks, each with its whole prompt) left the Tasks panel empty with no word.
// The panels read with READ_PANEL instead: each list on its own, written compact, without what they never show (a
// task's prompt, details, reviews, AGENTS.md notes; any other text cut at SLIM_CUT), and only the lists that changed
// since the last read (the others come back as "=", kept from before). Without python3 there it is READ_LISTS.
// exec("sh", ["-c", READ_PANEL, ...panelArgs(files)], { on }); panelLists(stdout, files) -> { lists, files, warn }.
const SLIM_DROP = ["prompt", "details", "agents_md", "brief_review", "pr_note", "reviews"];
export const SLIM_CUT = 1000;
export const PANEL_WARN = 4 * 1024 * 1024;   // well under Herdr's 8 MiB, where the window's runtime may give up
const PANEL_PY = `import json, os, stat, sys
known = dict(a.split("\\t", 1) for a in sys.argv[1:] if "\\t" in a)
drop, cut = set(${JSON.stringify(SLIM_DROP)}), ${SLIM_CUT}
def slim(t):
    if not isinstance(t, dict):
        return t
    o = {k: v for k, v in t.items() if k not in drop}
    for k, v in o.items():
        if isinstance(v, str) and len(v) > cut:
            o[k] = v[:cut] + "\\u2026"
    return o
out = sys.stdout.buffer
for n in sorted(os.listdir(".")):
    if not n.endswith(".json"):
        continue
    try:
        st = os.stat(n)
        if not stat.S_ISREG(st.st_mode):
            continue
        stamp = "%d:%d" % (st.st_size, st.st_mtime_ns)
        if known.get(n) == stamp:
            body = "="
        else:
            with open(n, "rb") as f:
                d = json.loads(f.read().decode("utf-8"))
            if isinstance(d, dict) and isinstance(d.get("folder"), str) and isinstance(d.get("tasks"), list):
                d = dict(d, tasks=[slim(t) for t in d["tasks"]])
            body = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    except (OSError, ValueError):
        continue
    out.write((n + "\\t" + stamp + "\\n" + body + "\\n@@shepherdr-task-list@@\\n").encode("utf-8", "replace"))
`;
export const READ_PANEL = SH + 'cd "$SHEP_TASKS" 2>/dev/null || exit 0; p=$1; shift; if command -v python3 >/dev/null 2>&1; then exec python3 -c "$p" "$@"; fi; for f in *.json .*.json; do [ -f "$f" ] && printf "%s\\n" "$f" && cat "$f" && printf "\\n@@shepherdr-task-list@@\\n"; done; true';

// READ_PANEL's arguments: its script, then each file read before with its stamp (sent again only once it changed).
export const panelArgs = (files) => ["sh", PANEL_PY, ...[...(files ?? new Map())].filter(([, f]) => f.stamp).map(([n, f]) => `${n}\t${f.stamp}`)];

// READ_PANEL's output -> { lists: [{ slug, ...list }] (task lists only), files: Map name -> { stamp, data } (keep it
// for the next read), warn: words when the read came near what Herdr passes back, else null }.
export function panelLists(stdout, files = new Map()) {
  const next = new Map();
  for (const x of (stdout ?? "").split("\n@@shepherdr-task-list@@\n")) {
    if (!x.trim()) continue;
    const nl = x.indexOf("\n");
    if (nl < 0) continue;
    const [name, stamp] = x.slice(0, nl).split("\t");
    const body = x.slice(nl + 1);
    let data = null;
    if (body === "=") {
      if (!files.has(name)) continue;
      data = files.get(name).data;
    } else {
      try { data = JSON.parse(body); } catch {}
    }
    next.set(name, { stamp: stamp ?? "", data });
  }
  const lists = [];
  for (const [name, f] of next) {
    const slug = name.replace(/\.json$/, "");
    if (slug && isTaskList(f.data)) lists.push({ slug, ...f.data });
  }
  const size = (stdout ?? "").length;
  const warn = size > PANEL_WARN
    ? `The task lists here are very big (${(size / 1048576).toFixed(1)} MB read): some may not show. Remove tasks you no longer need.`
    : null;
  return { lists, files: next, warn };
}

// ---- the service's reads (#1468) ----------------------------------------------------------------------------------
// The service read every machine's lists whole every 10 s: a busy folder's list (hundreds of tasks with their prompts)
// is megabytes, and over herdr-core's link to a machine on a home connection that filled its upload. READ_CHANGES
// sends only what changed since the last read: a list whose file is the same comes back as "=", and in one that
// changed, each task the service already has (by a hash of it) comes back as {"=": hash}, the others whole with
// their "#" hash. What the service never uses (AGENTS.md notes, a PR note) is left out; a brief's review comes along
// (dmalis/shepherdr#602: What applies here shows the rounds its brief kept, a few words). Without python3 there it is
// READ_LISTS, whole.
// dmalis/shepherdr#820: herdr-core cuts an exec's output at 8 MiB, and a busy repo's list (634 tasks, each with its whole
// brief) passed that on a whole read (after a restart): the cut list was dropped without a word and the repo's tasks
// vanished. So one read sends whole tasks only up to CHANGES_BUDGET; the rest come as {">": hash} ("next read"), and
// the next read, which sends back the hashes it got, carries on from there. readTaskLists() runs the reads to the end.
// Leaving the briefs out was turned down: the task page shows its brief (Model.prompts), and a list of many small
// tasks passes the cap too. A file it can't read (cut, not JSON, can't be opened) comes back named: listCut().
// readTaskLists(run, files) -> { lists, files, cut } (null: the machine couldn't be read; keep what you had).
export const CHANGES_DROP = ["agents_md", "pr_note"];
export const CHANGES_BUDGET = 4 * 1024 * 1024;   // bytes of whole tasks per read: half herdr-core's 8 MiB, base64 or not
const CHANGES_PY = `import hashlib, json, os, stat, sys
known = {}
for a in sys.argv[1:]:
    p = a.split("\\t")
    if len(p) == 3:
        known[p[0]] = (p[1], set(p[2].split(",")) if p[2] else set())
drop = set(${JSON.stringify(CHANGES_DROP)})
budget, used, whole = ${CHANGES_BUDGET}, 0, 0
out = sys.stdout.buffer
for n in sorted(os.listdir(".")):
    if not n.endswith(".json"):
        continue
    raw, stamp = b"", ""
    try:
        st = os.stat(n)
        if not stat.S_ISREG(st.st_mode):
            continue
        stamp = "%d:%d" % (st.st_size, st.st_mtime_ns)
        was = known.get(n)
        if was and was[0] == stamp:
            body = "="
        else:
            with open(n, "rb") as f:
                raw = f.read()
            d = json.loads(raw.decode("utf-8"))
            if not (isinstance(d, dict) and isinstance(d.get("folder"), str) and isinstance(d.get("tasks"), list)):
                continue
            have = was[1] if was else set()
            tasks = []
            for t in d["tasks"]:
                if isinstance(t, dict):
                    t = {k: v for k, v in t.items() if k not in drop}
                j = json.dumps(t, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8", "replace")
                h = hashlib.sha1(j).hexdigest()[:12]
                if h in have:
                    tasks.append({"=": h})
                elif whole and used + len(j) > budget:
                    tasks.append({">": h})
                else:
                    whole, used = whole + 1, used + len(j)
                    tasks.append(dict(t, **{"#": h}) if isinstance(t, dict) else t)
            body = json.dumps(dict(d, tasks=tasks), ensure_ascii=False, separators=(",", ":"))
    except (OSError, ValueError) as e:
        body = json.dumps({"!": "open" if isinstance(e, OSError) else "json", "head": raw[:4096].decode("utf-8", "replace")})
    out.write((n + "\\t" + stamp + "\\n" + body + "\\n@@shepherdr-task-list@@\\n").encode("utf-8", "replace"))
`;
export const READ_CHANGES = SH + 'cd "${SHEPHERDR_TASK_STORE:-$SHEP_TASKS}" 2>/dev/null || exit 0; p=$1; shift; if command -v python3 >/dev/null 2>&1; then exec python3 -c "$p" "$@"; fi; for f in *.json .*.json; do [ -f "$f" ] && printf "%s\\n" "$f" && cat "$f" && printf "\\n@@shepherdr-task-list@@\\n"; done; true';

// READ_CHANGES's arguments: its script, then each list read before: its name, its stamp and its tasks' hashes (a list
// read in part goes with no stamp, so it comes again, the tasks it has as their hashes).
export const changesArgs = (files) => ["sh", CHANGES_PY, ...[...(files ?? new Map())].filter(([, f]) => f.stamp || f.part)
  .map(([n, f]) => `${n}\t${f.part ? "" : f.stamp}\t${f.hashes.join(",")}`)];

// The folder a list's file starts with, from the part of it that could be read (null: none there).
function folderIn(head) {
  const m = /"folder"\s*:\s*("(?:[^"\\]|\\.)*")/.exec(String(head ?? "").slice(0, 4096));
  try { return m ? JSON.parse(m[1]) : null; } catch { return null; }
}

// READ_CHANGES's output -> { lists: [{ slug, ...list }], files: Map name -> { stamp, data, hashes, byHash, part }
// (keep it for the next read), stale: a task came back as a hash this side doesn't have (read again with no files),
// more: a list came in part (read again with these files for the rest), cut: [{ name, folder, why }] the files that
// couldn't be read (why: "cut" too big to come whole, "json" not valid JSON, "open" can't be opened; listCut() says
// it); `truncated`: herdr-core cut the output. A list that can't be read now keeps what was read of it before.
export function changedLists(stdout, files = new Map(), { truncated = false } = {}) {
  const next = new Map(), cut = [];
  let stale = false, more = false;
  const parts = (stdout ?? "").split("\n@@shepherdr-task-list@@\n");
  // the last part has no end mark only when the output was cut in it
  const tail = parts.length - 1;
  parts.forEach((x, at) => {
    if (!x.trim()) return;
    const nl = x.indexOf("\n");
    if (nl < 0) return;
    const [name, stamp] = x.slice(0, nl).split("\t");
    const body = x.slice(nl + 1);
    if (body === "=") {
      if (files.has(name)) next.set(name, files.get(name));
      else stale = true;
      return;
    }
    let d = null;
    try { d = JSON.parse(body); } catch {}
    const broken = d && typeof d === "object" && typeof d["!"] === "string" ? d : !d && (at === tail || body.trim()) ? { "!": at === tail ? "cut" : "json", head: body } : null;
    if (broken) {
      const folder = folderIn(broken.head) ?? files.get(name)?.data?.folder ?? null;
      // a dot file that names no folder is one of shepherdr-task's own (.news.json), not a list
      if (folder || !name.startsWith(".")) cut.push({ name, folder, why: broken["!"] });
      if (files.has(name)) next.set(name, files.get(name));
      return;
    }
    if (!isTaskList(d)) return;
    const had = files.get(name)?.byHash ?? new Map();
    const byHash = new Map(), hashes = [], tasks = [];
    let part = false;
    for (const t of d.tasks) {
      const h = t && typeof t === "object" ? (t["="] ?? t["#"]) : undefined;
      if (t && typeof t === "object" && typeof t[">"] === "string") { part = true; continue; }
      if (t && typeof t === "object" && typeof t["="] === "string") {
        const old = had.get(t["="]);
        if (!old) { stale = true; continue; }
        byHash.set(h, old); hashes.push(h); tasks.push(old);
      } else if (typeof h === "string") {
        const { "#": _, ...task } = t;
        byHash.set(h, task); hashes.push(h); tasks.push(task);
      } else tasks.push(t);   // READ_LISTS (no python3 there): whole, nothing to build on next time
    }
    if (part) more = true;
    next.set(name, { stamp: stamp ?? "", data: { ...d, tasks }, hashes, byHash, ...(part ? { part } : {}) });
  });
  if (truncated) {
    // what came after the cut never came: the lists read before stay as they were
    for (const [name, f] of files) if (!next.has(name)) next.set(name, f);
    if (!cut.length) cut.push({ name: null, folder: null, why: "cut" });
  }
  const lists = [];
  for (const [name, f] of next) {
    const slug = name.replace(/\.json$/, "");
    if (slug && isTaskList(f.data)) lists.push({ slug, ...f.data });
  }
  return { lists, files: next, stale, more, cut };
}

// How many reads one readTaskLists() makes at most: CHANGES_BUDGET each, 256 MB of tasks in all.
export const READS_MAX = 64;

// Every list on a machine, read to the end: READ_CHANGES as many times as its lists need, each under herdr-core's cap.
// run(script, args) runs `sh -c script ...args` there -> { code, stdout, truncated }. files: what the last call
// returned (none: read all). -> { lists, files, cut } (cut: as changedLists says; a list still in part after
// READS_MAX reads is "cut" too), or null when the machine couldn't be read (keep what you had).
export async function readTaskLists(run, files = new Map()) {
  let fresh = false;
  for (let reads = 1; ; reads++) {
    const r = await run(READ_CHANGES, changesArgs(files));
    if (!r || r.code !== 0) return null;
    const got = changedLists(r.stdout, files, { truncated: !!r.truncated });
    if (got.stale && !fresh) {
      // it named a task this side doesn't have: read it all again, once
      fresh = true; files = new Map(); continue;
    }
    files = got.files;
    if (got.more && reads < READS_MAX) continue;
    const parts = [...got.files].filter(([n, f]) => f.part && !got.cut.some((c) => c.name === n));
    return { lists: got.lists, files: got.files, cut: [...got.cut, ...parts.map(([name, f]) => ({ name, folder: f.data?.folder ?? null, why: "cut" }))] };
  }
}

const WHY = { cut: "too big to read whole", json: "its file isn't valid JSON", open: "its file can't be opened" };
// A list readTaskLists() couldn't read, in the person's words: by its folder's name, else its file's, and why.
export function listCut(c) {
  const name = c.folder ? c.folder.replace(/\/+$/, "").split("/").pop() : c.name ? c.name.replace(/\.json$/, "") : null;
  return `${name ? `${name}'s task list` : "Some task lists"} can't be read: ${WHY[c.why] ?? WHY.cut}`;
}
