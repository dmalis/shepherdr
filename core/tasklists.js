// Every folder's task list in a machine's ~/.herdr/tasks, as the Tasks and Jump panels read them.
// Shared core: the source is core/tasklists.js (the window's mods, the service and the web app all use it);
// bin/sync-shared copies it into each mod in lib/COPIES. Edit core/tasklists.js, never a copy, then run bin/sync-shared.
//
// The rule (shepherdr-task's is_task_list in mods/tasks/bin/shepherdr_task/store.py; keep them equal): a
// file there is a task list only when it's a JSON object with a string "folder" and a list
// "tasks". Everything else (shepherdr-task's own .news.json, .seen.json, .newslog.json, ...; some are
// lists) is skipped. A folder under a hidden one has a dot slug (~/.config/x: .config-x.json), so
// file names can't tell them apart.
import { SH } from "./paths.js";

export const isTaskList = (d) => !!d && typeof d === "object" && !Array.isArray(d) && typeof d.folder === "string" && Array.isArray(d.tasks);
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
// vanished. So one read's output stays under CHANGES_MAX: whole tasks only up to CHANGES_BUDGET, the rest as {">": hash}
// ("next read"); a list that doesn't fit at all comes as ">" alone; a task too big to come whole comes with its long
// texts cut ("#big", its list named). The next read, which sends back the hashes it has, carries on from there.
// readTaskLists() runs the reads to the end. What was read before goes on stdin, never in arguments (Linux refuses one
// over 128 KB: a list of ~10,000 tasks). Leaving the briefs out was turned down: the task page shows its brief
// (Model.prompts), and a list of many small tasks passes the cap too. A file it can't read (cut, not JSON, can't be
// opened) comes back named: listCut(). readTaskLists(run, files) -> { lists, files, cut } (null: couldn't be read).
export const CHANGES_DROP = ["agents_md", "pr_note"];
// Layer 7 (docs/specs/layers/7-alerts-then-the-outbox.md): the machine's alerts as durable rows (shepherdr_task/need_rows.py)
// come with its lists (they are few: at most 100 open and 200 closed), "=" when unchanged. needsOf(files): its rows.
// Part 2: they have a budget of their own, NEEDS_BUDGET, counted in the read's whole cap (CHANGES_MAX) before any list:
// past it, closed rows come without their words, then the longest open bodies are cut in the read (NEEDS_CUT, the row
// says `cut`), never in the file. So a machine's alerts can't push its lists out of a read, nor its lists its alerts.
export const NEEDS_FILE = ".need-rows.json";
export const NEEDS_BUDGET = 1024 * 1024;
const NEEDS_CUT = 4096;
export const isNeeds = (d) => !!d && typeof d === "object" && !Array.isArray(d) && Array.isArray(d.needs);
export function needsOf(files) {
  const d = files?.get(NEEDS_FILE)?.data;
  return isNeeds(d) ? { needs: d.needs.filter((r) => r && typeof r === "object" && typeof r.id === "string"), overflow: d.overflow && typeof d.overflow === "object" ? d.overflow : null } : { needs: [], overflow: null };
}
export const CHANGES_BUDGET = 4 * 1024 * 1024;   // bytes of whole tasks per read: half herdr-core's 8 MiB, base64 or not
export const CHANGES_MAX = 7 * 1024 * 1024;      // all of one read's output, whatever it holds
const TEXT_CUT = 64 * 1024;                      // a task too big to come whole keeps this much of each text
const CHANGES_PY = `import hashlib, json, os, stat, sys
known = {}
for a in sys.stdin.buffer.read().decode("utf-8", "replace").split("\\n"):
    p = a.split("\\t")
    if len(p) == 3:
        known[p[0]] = (p[1], set(p[2].split(",")) if p[2] else set())
drop = set(${JSON.stringify(CHANGES_DROP)})
NEEDS = ${JSON.stringify(NEEDS_FILE)}
nbudget, ncut = ${NEEDS_BUDGET}, ${NEEDS_CUT}
budget, most, cut = ${CHANGES_BUDGET}, ${CHANGES_MAX}, ${TEXT_CUT}
used, whole, written = 0, 0, 0
def dump(t):
    return json.dumps(t, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8", "replace")
def small(t):
    o = {k: (v[:cut] + "\\u2026" if isinstance(v, str) and len(v) > cut else v) for k, v in t.items()}
    if len(dump(o)) > budget:
        o = {k: v for k, v in o.items() if not isinstance(v, (dict, list))}
    return o
out = sys.stdout.buffer
def rows(d):
    # the alert rows within their own budget: closed rows' words go first, then the longest open bodies are cut
    size = lambda x: len(json.dumps(x, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace"))
    total = size(d)
    if total <= nbudget:
        return d
    def shrink(r, fn):
        nonlocal total
        total -= size(r)
        fn(r)
        total += size(r)
    for r in d["needs"]:
        if isinstance(r, dict) and r.get("outcome") and "body" in r:
            shrink(r, lambda r: r.pop("body"))
    live = sorted((r for r in d["needs"] if isinstance(r, dict) and isinstance(r.get("body"), str)), key=lambda r: -len(r["body"]))
    for r in live:
        if total <= nbudget or len(r["body"]) <= ncut:
            break
        shrink(r, lambda r: r.update(body=r["body"][:ncut] + "\\u2026", cut=1))
    return d
def aside(a, n, live):
    # a list's tasks set aside in its archive (shepherdr-task's store.py, "the archive"): its committed first n bytes
    # (the list's archive_len: what lies past them was never committed), each id's last line, but those the live list
    # holds again. Every change to an archive changes its list too (its archive_len), so the list's own stamp says when
    # to read both again.
    got = {}
    with open(a, "rb") as f:
        head = f.read(n)
    if len(head) < n:
        raise OSError("shorter than its list says")
    for line in head.splitlines():
        try:
            r = json.loads(line)
            t = r.get("task")
        except (ValueError, AttributeError):
            continue
        if isinstance(t, dict) and type(t.get("id")) is int:
            got[t["id"]] = t
    return [t for i, t in got.items() if i not in live]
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
            if n == NEEDS and isinstance(d, dict) and isinstance(d.get("needs"), list):
                rec = (n + "\\t" + stamp + "\\n" + json.dumps(rows(d), ensure_ascii=False, separators=(",", ":")) + "\\n@@shepherdr-task-list@@\\n").encode("utf-8", "replace")
                out.write(rec)
                written += len(rec)
                continue
            if not (isinstance(d, dict) and isinstance(d.get("folder"), str) and isinstance(d.get("tasks"), list)):
                continue
            a, alen = d.get("archive"), d.get("archive_len")
            if isinstance(a, str) and a.startswith(".archive-") and a.endswith(".jsonl") and "/" not in a and type(alen) is int and alen > 0:
                d["tasks"] = d["tasks"] + aside(a, alen, {t.get("id") for t in d["tasks"] if isinstance(t, dict)})
                d.pop("archive")   # put back: changedLists() puts back only what came as a file of its own
                d.pop("archive_len", None)
            have = was[1] if was else set()
            tasks = []
            for t in d["tasks"]:
                if isinstance(t, dict):
                    t = {k: v for k, v in t.items() if k not in drop}
                j = dump(t)
                h = hashlib.sha1(j).hexdigest()[:12]
                if h in have:
                    tasks.append({"=": h})
                elif whole and used + len(j) > budget:
                    tasks.append({">": h})
                elif isinstance(t, dict) and len(j) > budget:
                    s = small(t)
                    whole, used = whole + 1, used + len(dump(s))
                    tasks.append(dict(s, **{"#": h, "#big": 1}))
                else:
                    whole, used = whole + 1, used + len(j)
                    tasks.append(dict(t, **{"#": h}) if isinstance(t, dict) else t)
            body = json.dumps(dict(d, tasks=tasks), ensure_ascii=False, separators=(",", ":"))
    except (OSError, ValueError) as e:
        body = json.dumps({"!": "open" if isinstance(e, OSError) else "json", "head": raw[:4096].decode("utf-8", "replace")})
    rec = (n + "\\t" + stamp + "\\n" + body + "\\n@@shepherdr-task-list@@\\n").encode("utf-8", "replace")
    if written and written + len(rec) > most:
        rec = (n + "\\t\\n>\\n@@shepherdr-task-list@@\\n").encode("utf-8", "replace")
    out.write(rec)
    written += len(rec)
`;
// Without python3 there (shepherdr-task needs it, so rarely): each file whole, as READ_LISTS, but never past
// CHANGES_MAX in all: a file that doesn't fit comes as cut, named. Each list's archive (.archive-<12 hex>.jsonl) comes
// whole as a file of its own, after the lists, and changedLists() puts it back with its list (asideOf).
export const READ_CHANGES = SH + `cd "\${SHEPHERDR_TASK_STORE:-$SHEP_TASKS}" 2>/dev/null || exit 0; p=$1; shift; if command -v python3 >/dev/null 2>&1; then exec python3 -c "$p" "$@"; fi; n=0; for f in *.json .*.json .archive-*.jsonl; do [ -f "$f" ] || continue; s=$(wc -c < "$f"); if [ $((n + s)) -gt ${CHANGES_MAX} ]; then printf '%s\\n{"!":"cut"}\\n@@shepherdr-task-list@@\\n' "$f"; continue; fi; n=$((n + s)); printf "%s\\n" "$f" && cat "$f" && printf "\\n@@shepherdr-task-list@@\\n"; done; true`;

// READ_CHANGES's arguments: only its script; what was read before goes on its stdin (changesInput).
export const changesArgs = () => ["sh", CHANGES_PY];
// READ_CHANGES's stdin: each list read before, a line each: its name, its stamp and its tasks' hashes (a list read in
// part goes with no stamp, so it comes again, the tasks it has as their hashes).
export const changesInput = (files) => [...(files ?? new Map())].filter(([, f]) => f.stamp || f.part)
  .map(([n, f]) => `${n}\t${f.part ? "" : f.stamp}\t${f.hashes.join(",")}\n`).join("") || "\n";

const ARCHIVE_FILE = /^\.archive-[0-9a-f]{12}\.jsonl$/;

// The tasks a list has set aside in its archive (store.py, "the archive"), from the archive file's text: its committed
// first `n` bytes only, each id's last line, but those the live list holds again (`live`, ids). null: the file is shorter than its list says. The same rule as CHANGES_PY's aside().
export function asideOf(text, n, live) {
  const bytes = Buffer.from(text, "utf8");
  if (bytes.length < n) return null;
  const got = new Map();
  for (const line of bytes.subarray(0, n).toString("utf8").split("\n")) {
    let r;
    try { r = JSON.parse(line); } catch { continue; }
    if (!r || typeof r !== "object") continue;
    if (r.task && typeof r.task === "object" && Number.isInteger(r.task.id)) got.set(r.task.id, r.task);
  }
  return [...got].filter(([id]) => !live.has(id)).map(([, t]) => t);
}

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
  const next = new Map(), cut = [], archives = new Map();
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
    if (ARCHIVE_FILE.test(name)) {   // READ_CHANGES without python3: an archive, kept for its list (null: too big to come)
      archives.set(name, body.trim() === '{"!":"cut"}' ? null : body);
      return;
    }
    if (body === "=") {
      if (files.has(name)) next.set(name, files.get(name));
      else stale = true;
      return;
    }
    if (body === ">") {
      // it didn't fit in this read: it comes next read, and what was read of it before stays meanwhile
      if (files.has(name)) next.set(name, files.get(name));
      more = true;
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
    if (name === NEEDS_FILE && isNeeds(d)) {
      next.set(name, { stamp: stamp ?? "", data: d, hashes: [], byHash: new Map() });
      return;
    }
    if (!isTaskList(d)) return;
    const had = files.get(name)?.byHash ?? new Map(), hadBig = files.get(name)?.big ?? new Set();
    const byHash = new Map(), hashes = [], tasks = [], big = new Set();
    let part = false;
    for (const t of d.tasks) {
      const h = t && typeof t === "object" ? (t["="] ?? t["#"]) : undefined;
      if (t && typeof t === "object" && typeof t[">"] === "string") { part = true; continue; }
      if (t && typeof t === "object" && typeof t["="] === "string") {
        const old = had.get(t["="]);
        if (!old) { stale = true; continue; }
        if (hadBig.has(h)) big.add(h);
        byHash.set(h, old); hashes.push(h); tasks.push(old);
      } else if (typeof h === "string") {
        const { "#": _, "#big": cutDown, ...task } = t;
        if (cutDown) big.add(h);   // too big to come whole: its long texts were cut
        byHash.set(h, task); hashes.push(h); tasks.push(task);
      } else tasks.push(t);   // READ_LISTS (no python3 there): whole, nothing to build on next time
    }
    if (part) more = true;
    next.set(name, { stamp: stamp ?? "", data: { ...d, tasks }, hashes, byHash, ...(part ? { part } : {}), ...(big.size ? { big } : {}) });
  });
  // without python3 a list's archive came as a file of its own: its tasks put back, as CHANGES_PY does. A list whose
  // archive didn't come whole (missing, shorter than its list says, too big for the read) is a list that can't be read:
  // named in `cut`, and the last complete read of it kept, never the list without its archived tasks.
  for (const [name, f] of [...next]) {
    const a = f.data?.archive, n = f.data?.archive_len;
    if (!isTaskList(f.data) || typeof a !== "string" || !ARCHIVE_FILE.test(a) || !(Number.isInteger(n) && n > 0)) continue;
    const text = archives.get(a);
    const aside = typeof text === "string" ? asideOf(text, n, new Set(f.data.tasks.map((t) => t?.id))) : null;
    if (aside === null) {
      cut.push({ name, folder: f.data.folder, why: text === null ? "cut" : "open" });
      if (files.has(name)) next.set(name, files.get(name)); else next.delete(name);
      continue;
    }
    next.set(name, { ...f, data: { ...f.data, tasks: [...f.data.tasks, ...aside] } });
  }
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
// run(script, args, input) runs `sh -c script ...args` there with input on its stdin -> { code, stdout, truncated }.
// files: what the last call returned (none: read all). -> { lists, files, cut } (cut: as changedLists says; a list
// still in part after READS_MAX reads is "cut" too, one with a task cut down "task"), or null when the machine couldn't
// be read (keep what you had). needs, overflow: the machine's alert rows (needsOf).
export async function readTaskLists(run, files = new Map()) {
  let fresh = false;
  for (let reads = 1; ; reads++) {
    const r = await run(READ_CHANGES, changesArgs(), changesInput(files));
    if (!r || r.code !== 0) return null;
    const got = changedLists(r.stdout, files, { truncated: !!r.truncated });
    if (got.stale && !fresh) {
      // it named a task this side doesn't have: read it all again, once
      fresh = true; files = new Map(); continue;
    }
    files = got.files;
    if (got.more && reads < READS_MAX) continue;
    const named = new Set(got.cut.map((c) => c.name));
    const left = [...got.files].filter(([n, f]) => !named.has(n) && (f.part || f.big))
      .map(([name, f]) => ({ name, folder: f.data?.folder ?? null, why: f.part ? "cut" : "task" }));
    return { lists: got.lists, files: got.files, cut: [...got.cut, ...left], ...needsOf(got.files) };
  }
}

const WHY = { cut: "too big to read whole", json: "its file isn't valid JSON", open: "its file can't be opened" };
// A list readTaskLists() couldn't read, in the person's words: by its folder's name, else its file's, and why.
export function listCut(c) {
  const name = c.folder ? c.folder.replace(/\/+$/, "").split("/").pop() : c.name ? c.name.replace(/\.json$/, "") : null;
  const list = name ? `${name}'s task list` : "Some task lists";
  return c.why === "task" ? `${list}: a task in it is too big to show whole` : `${list} can't be read: ${WHY[c.why] ?? WHY.cut}`;
}
