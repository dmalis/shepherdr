"""The timing harness's store and thin-client measurements (test/timing.py `store` and `thin`; docs/specs/rebuild.md, "Storage"
and "The stack": the Storage choice waits on these, and layer 1 measures a thin client's start beside today's). No
service, no core: a throwaway home's task lists (throwaway.Service, never started) and shepherdr-task as the person's
shell runs it. Test fixtures only.

- `store_report`: for the 200+ task, 1 MB list (dmalis/shepherdr#820's shape) and for the largest real list (634 tasks,
  8.7 MB): the cold and warm read in the store's own code and through `show`, the one-task save (a whole-file rewrite
  today) in the store's own code and through `edit`, and a save and a read while another writer saves back to back (a
  scheduler's round), with how much of the time the list's lock was held.
- `thin_report`: a command's start through a thin client (a Unix socket, the standard library only, Python and Bun)
  beside shepherdr-task's `where`, `show` and `list` today, and the interpreters' own floors.

Every figure is the ms of one command from its start to its end, p50 and p95 by nearest rank over `runs`; a command that
failed is counted apart, never timed as a fast one. A cold read needs a file system whose page cache the harness can drop
for one file (posix_fadvise): on tmpfs it says "no sample"."""
import fcntl
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

import throwaway
import timing

ROOT = timing.ROOT
SIZES = ((220, 1_000_000, "1 MB list"), (634, 8_700_000, "largest real list"))   # #820: 634 tasks, 8.7 MB
UNIX_PATH_MAX = 100


def summary(vals, loads=None):
    """{"n", "p50", "p95", "max", "samples": [[ms, the machine's 1-minute load as it ended], ...]} of the ms measured
    (nearest rank), or "no sample". Every run's figure stays, with its load, so a later comparison can tell a busy
    machine's spread from the store's."""
    pairs = [(v, (loads or [None] * len(vals))[i]) for i, v in enumerate(vals) if v is not None]
    vals = [v for v, _ in pairs]
    if not vals:
        return {"n": 0, "no sample": True}
    return {"n": len(vals), "p50": round(timing.percentile(vals, 50), 1), "p95": round(timing.percentile(vals, 95), 1),
            "max": round(max(vals), 1), "samples": [[round(v, 1), l] for v, l in pairs]}


def inflate(path, tasks, size):
    """A task list made as big as a busy project's: `tasks` done tasks added to the ones it has, holding about `size`
    bytes in all (their prompts and notes), written as the store writes a list (its lock, its atomic replace), so the
    tasks it already has keep running. -> the file's size in bytes."""
    store = store_code()
    with open(store.lock_path(path), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        with open(path) as f:
            d = json.load(f)
        first = d.get("next") or len(d["tasks"]) + 1
        # settled Done rows with a history of their own (nothing copied from a running task): finished long ago, their
        # agents ended and noted as ended, no worktree, so the scheduler has nothing to end or tidy in them
        long_ago = 1_700_000_000_000
        bare_tasks = [{"id": first + i, "title": f"Done task {first + i}", "prompt": "", "state": "done",
                       "mode": "worktree", "created": long_ago + i, "done_at": long_ago + 1000 + i,
                       "ended_at": long_ago + 2000 + i, "merged": True} for i in range(tasks)]
        bare = len(json.dumps({**d, "tasks": d["tasks"] + bare_tasks}, separators=(",", ":")))
        words = "A paragraph of a brief, as a busy project's tasks carry them. "
        each = max(0, (size - bare) // tasks)
        prompt = (words * (each // len(words) + 1))[:each // 2]
        # the rest is what a task keeps as it runs: many small records (a long string parses in a blink; a real list
        # is mostly small objects), the parse cost a real list has
        note = {"at": 1796198400000, "kind": "status", "text": "Working on the change, tests run, nothing yet to report."}
        records = [dict(note, at=note["at"] + i) for i in range(max(0, (each - len(prompt)) // len(json.dumps(note))))]
        for t in bare_tasks:
            t["prompt"], t["notes"] = prompt, records
        d["tasks"] = d["tasks"] + bare_tasks
        d["next"] = first + tasks
        store.write_list(path, d)
    return os.path.getsize(path)


class Home:
    """A throwaway home with a scratch repo and shepherdr-task as the person's shell runs it (the service's wrapper of
    this checkout's), its task list made `tasks` big. Never started: no core, no service."""

    def __init__(self):
        self.svc = throwaway.Service()
        self.folder = os.path.join(self.svc.root, "proj")
        os.makedirs(self.folder)
        subprocess.run(["git", "init", "-q", self.folder], check=True)
        self.env = self.svc.env()
        self.ht = os.path.join(self.svc.bin, "shepherdr-task")
        self.path = None

    def close(self):
        self.svc.close()

    def run(self, *args, timeout=300):
        """One shepherdr-task command -> (its ms, its process)."""
        t0 = time.perf_counter()
        r = subprocess.run([self.ht, *args], cwd=self.folder, env=self.env, capture_output=True, text=True, timeout=timeout)
        return (time.perf_counter() - t0) * 1000, r

    def make(self, tasks=None, size=None):
        """The list: one task added (`add`), then `tasks` and `size` if given. -> the list file's size."""
        ms, r = self.run("add", "The first of many", "--space", "sp1", "--folder", self.folder, "--json")
        if r.returncode != 0:
            raise RuntimeError(f"add: {r.stderr or r.stdout}")
        self.path = list_files(self.svc.store)[0]
        return inflate(self.path, tasks, size) if tasks else os.path.getsize(self.path)

    def evict(self):
        """The list file out of the page cache (its dirty pages written first) -> whether the file system lets it."""
        fd = os.open(self.path, os.O_RDONLY)
        try:
            os.fsync(fd)
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)

    def fstype(self):
        r = subprocess.run(["stat", "-f", "-c", "%T", self.path], capture_output=True, text=True)
        return r.stdout.strip() or "unknown"


def store_code():
    """The store's own functions (shepherdr_task.store of this checkout): read_list, write_list, lock_path."""
    bin_dir = os.path.join(ROOT, "mods", "tasks", "bin")
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    from shepherdr_task import store
    return store


def timed_each(n, fn):
    """fn() n times -> (the ms of each that ran, how many raised, the load as each ended, every attempt's outcome:
    [[its ms or None, "ok" or why it failed, the load as it ended], ...] in order)."""
    out, failed, loads, attempts = [], 0, [], []
    for _ in range(n):
        try:
            ms = fn()
            out.append(ms)
            loads.append(round(os.getloadavg()[0], 1))
            attempts.append([round(ms, 1), "ok", loads[-1]])
        except Exception as e:
            failed += 1
            attempts.append([None, f"{type(e).__name__}: {e}"[:200], round(os.getloadavg()[0], 1)])
    return out, failed, loads, attempts


def measure(runs, tasks, size, say=print):
    """One list size: -> {"tasks", "list bytes", "file system", figures: summary, ...}. See the module's words."""
    store = store_code()
    home = Home()
    try:
        say(f"  store, {tasks} tasks, about {size} bytes ...")
        out = {"tasks": tasks, "list bytes": home.make(tasks, size)}
        path = home.path
        out["file system"] = home.fstype()
        cold = out["file system"] != "tmpfs"
        load = [os.getloadavg()[0]]

        def in_process(read):
            def one():
                if read == "cold":
                    home.evict()
                t0 = time.perf_counter()
                d = store.read_list(path)
                ms = (time.perf_counter() - t0) * 1000
                if not d:
                    raise RuntimeError("unreadable")
                return ms
            return one

        def through(read, *args):
            def one():
                if read == "cold":
                    home.evict()
                ms, r = home.run(*args)
                if r.returncode != 0:
                    raise RuntimeError(r.stderr)
                return ms
            return one

        def save():
            d = store.read_list(path)
            d["tasks"][0]["title"] = f"Saved {time.time()}"
            t0 = time.perf_counter()
            store.write_list(path, d)
            return (time.perf_counter() - t0) * 1000

        count = [0]

        def edit():
            count[0] += 1
            ms, r = home.run("edit", "1", "--title", f"Edited {count[0]}")
            if r.returncode != 0:
                raise RuntimeError(r.stderr)
            return ms

        steps = [("read, cold, in the store's code", cold, in_process("cold")),
                 ("read, warm, in the store's code", True, in_process("warm")),
                 ("show, cold", cold, through("cold", "show", "1", "--json")),
                 ("show, warm", True, through("warm", "show", "1", "--json")),
                 ("list, warm", True, through("warm", "list", "--json")),
                 ("save one task, in the store's code (whole file)", True, save),
                 ("save one task, edit", True, edit)]
        for name, can, fn in steps:
            if not can:
                out[name] = {"n": 0, "no sample": True, "why": f"the page cache can't be dropped on {out['file system']}"}
                continue
            vals, failed, loads, tries = timed_each(runs, fn)
            out[name] = {**summary(vals, loads), "attempts": tries, **({"failed": failed} if failed else {})}
            say(f"    {name}: { {k: v for k, v in out[name].items() if k not in ('samples', 'attempts')} }")
        out["list output bytes"] = len(home.run("list", "--json")[1].stdout)
        out["the service's list read, bytes on the wire"] = transfer(home)
        out["contention"] = contention(home, runs, say)
        load.append(os.getloadavg()[0])
        out["load"] = [round(min(load), 1), round(max(load), 1)]
        return out
    finally:
        home.close()


def list_files(folder):
    """The task lists in a store folder, by the store's own rule (is_task_list), as paths."""
    store = store_code()
    return [p for p in (os.path.join(folder, n) for n in sorted(os.listdir(folder)))
            if p.endswith(".json") and store.is_task_list(store.read_list(p))]


def changes_script():
    """The program the service runs on a machine to read its task lists (core/tasklists.js's CHANGES_PY, taken from the
    module itself, never copied here) -> its text, or None without bun."""
    r = subprocess.run(["bun", "-e", "import {changesArgs} from './core/tasklists.js'; process.stdout.write(changesArgs()[1])"],
                       cwd=ROOT, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 and r.stdout else None


def known_by_service(store_dir):
    """What the service sends that program on its stdin after a read (core/tasklists.js's changesInput): each list's name,
    its stamp, and the hash of each of its tasks as the program makes them, from the files now."""
    import hashlib
    drop = {"agents_md", "pr_note"}
    lines = []
    for n in sorted(os.listdir(store_dir)):
        if not n.endswith(".json"):
            continue
        path = os.path.join(store_dir, n)
        st = os.stat(path)
        with open(path) as f:
            d = json.load(f)
        if not (isinstance(d, dict) and isinstance(d.get("folder"), str) and isinstance(d.get("tasks"), list)):
            continue
        hashes = []
        for t in d["tasks"]:
            if isinstance(t, dict):
                t = {k: v for k, v in t.items() if k not in drop}
            j = json.dumps(t, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8", "replace")
            hashes.append(hashlib.sha1(j).hexdigest()[:12])
        lines.append(f"{n}\t{st.st_size}:{st.st_mtime_ns}\t{','.join(hashes)}\n")
    return "".join(lines) or "\n"


def transfer(home):
    """What the service's list read puts on the wire for a machine, in bytes (the program's own output, which is what
    `hc exec` carries): the first read (nothing known, as after a restart), a read when nothing changed, and one when a
    task changed. -> {"first read": bytes, "nothing changed": bytes, "one task changed": bytes} and each one's ms in the
    program, or {"no sample": True, "why": ...}."""
    script = changes_script()
    if not script:
        return {"no sample": True, "why": "bun is not here to take the service's own reader from core/tasklists.js"}
    store_dir = home.svc.store

    def read(known):
        t0 = time.perf_counter()
        r = subprocess.run(["python3", "-c", script], cwd=store_dir, input=known.encode(), capture_output=True, timeout=120)
        return len(r.stdout), round((time.perf_counter() - t0) * 1000, 1)

    out = {}
    out["first read"], out["first read ms"] = read("\n")
    known = known_by_service(store_dir)
    out["nothing changed"], out["nothing changed ms"] = read(known)
    ms, r = home.run("edit", "1", "--title", "Changed for the transfer")
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    out["one task changed"], out["one task changed ms"] = read(known)
    return out


class LockWatch:
    """How much of the time a list's lock is held by someone: a poll every ms for a shared lock without waiting (LOCK_SH
    | LOCK_NB), a refusal is "held". It sees every holder, the harness's own commands too, so it is read only over a
    window where nothing but the writer under study runs."""

    def __init__(self, lock):
        self.lock, self.held, self.all, self.stop = lock, 0, 0, threading.Event()
        self.thread = threading.Thread(target=self._poll, daemon=True)

    def _poll(self):
        with open(self.lock, "a") as lk:
            while not self.stop.is_set():
                try:
                    fcntl.flock(lk, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    fcntl.flock(lk, fcntl.LOCK_UN)
                except BlockingIOError:
                    self.held += 1
                self.all += 1
                time.sleep(0.001)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(10)

    def share(self):
        """The share of polls that found it held, in per cent (None: no poll)."""
        return round(100 * self.held / self.all, 1) if self.all else None


def contention(home, runs, say=print):
    """Another writer saves a task back to back (as often as it can: the worst case, which no scheduler is) while `edit`
    saves a task and `show` reads one, `runs` of each. The lock's held share is read over 3 s with only that writer
    running, before any command of the harness's own. -> their figures, the writer's saves, and the held share. The
    real scheduler against active tasks is scheduler_on_list's (timing_flows)."""
    store = store_code()
    stop = threading.Event()
    bg = {"saves": 0, "failed": 0}

    def writer():
        i = 0
        while not stop.is_set():
            i += 1
            r = home.run("edit", "2", "--title", f"Busy {i}")[1]
            bg["saves"] += 1
            bg["failed"] += r.returncode != 0

    thread = threading.Thread(target=writer, daemon=True)
    thread.start()
    time.sleep(1)
    out = {}
    try:
        with LockWatch(store.lock_path(home.path)) as watch:
            time.sleep(3)
        out["lock held by that writer alone"] = watch.share()
        for name, kind in (("edit, while another saves", "edit"), ("show, while another saves", "show")):
            count = [0]

            def one(kind=kind, count=count):
                count[0] += 1
                args = ("edit", "1", "--title", f"Contended {count[0]}") if kind == "edit" else ("show", "1", "--json")
                ms, r = home.run(*args)
                if r.returncode != 0:
                    raise RuntimeError(r.stderr.strip()[-200:] or r.stdout.strip()[-200:])
                return ms
            vals, failed, loads, tries = timed_each(runs, one)
            out[name] = {**summary(vals, loads), "attempts": tries, **({"failed": failed} if failed else {})}
            say(f"    {name}: { {k: v for k, v in out[name].items() if k not in ('samples', 'attempts')} }")
    finally:
        stop.set()
        thread.join(30)
    out["the other writer"] = {"saves": bg["saves"], "failed": bg["failed"]}
    return out


def store_report(runs=10, say=print):
    """-> {list label: measure(...)}, for each of SIZES."""
    return {label: measure(runs, tasks, size, say) for tasks, size, label in SIZES}


THIN_PY = ("import socket, sys\n"
           "s = socket.socket(socket.AF_UNIX)\n"
           "s.connect(sys.argv[1])\n"
           "s.sendall(b'{\"cmd\":\"show\",\"id\":1}\\n')\n"
           "sys.stdout.write(s.makefile().readline())\n")
THIN_TS = ("Bun.connect({ unix: process.argv[2], socket: {\n"
           "  open(s) { s.write('{\"cmd\":\"show\",\"id\":1}\\n'); },\n"
           "  data(s, d) { process.stdout.write(d); process.exit(0); },\n"
           "} });\n")
ANSWER = (json.dumps({"id": 1, "title": "The first of many", "state": "todo", "space": "sp1"}) + "\n").encode()


class Owner:
    """A stand-in owner on a Unix socket: one line in, a task's summary out (the rebuild's local API, no more)."""

    def __init__(self, folder):
        self.path = os.path.join(folder, "owner.sock")
        if len(self.path) > UNIX_PATH_MAX:
            raise RuntimeError(f"{self.path} is too long for a Unix socket")
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.bind(self.path)
        self.sock.listen(64)
        self.sock.settimeout(0.2)
        self.stop = False
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while not self.stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                continue
            try:
                c.makefile().readline()
                c.sendall(ANSWER)
            finally:
                c.close()

    def close(self):
        self.stop = True
        self.sock.close()


def thin_report(runs=30, say=print):
    """-> {command: summary, ...}: ms of each command, start to end. See the module's words."""
    home = Home()
    scratch = tempfile.mkdtemp(prefix="thin-")
    owner = None
    try:
        owner = Owner(home.svc.root)
        for name, text in (("thin.py", THIN_PY), ("thin.ts", THIN_TS)):
            with open(os.path.join(scratch, name), "w") as f:
                f.write(text)
        py = sys.executable
        bun = shutil.which("bun")
        home.make()
        out = {"python": subprocess.run([py, "-V"], capture_output=True, text=True).stdout.strip()}

        def cmd(argv, expect="", cwd=scratch):
            def one():
                t0 = time.perf_counter()
                r = subprocess.run(argv, cwd=cwd, env=home.env, capture_output=True, text=True, timeout=120)
                if r.returncode != 0 or expect not in r.stdout:
                    raise RuntimeError(r.stderr or f"it did not answer: {r.stdout[:100]}")
                return (time.perf_counter() - t0) * 1000
            return one

        def today(*args):
            def one():
                ms, r = home.run(*args)
                if r.returncode != 0:
                    raise RuntimeError(r.stderr)
                return ms
            return one

        def run(label, fn):
            vals, failed, loads, tries = timed_each(runs, fn)
            out[label] = {**summary(vals, loads), "attempts": tries, **({"failed": failed} if failed else {})}
            say(f"    {label}: { {k: v for k, v in out[label].items() if k not in ('samples', 'attempts')} }")

        load = [os.getloadavg()[0]]
        say("  thin client ...")
        run("python3 -I -S (an empty program: the floor)", cmd([py, "-I", "-S", "-c", "pass"]))
        run("python3 -I (an empty program)", cmd([py, "-I", "-c", "pass"]))
        run("thin client, Python (socket only, -I -S)", cmd([py, "-I", "-S", os.path.join(scratch, "thin.py"), owner.path], "The first of many"))
        if bun:
            run("bun (an empty program: the floor)", cmd([bun, "-e", "0"]))
            run("thin client, Bun (a script)", cmd([bun, os.path.join(scratch, "thin.ts"), owner.path], "The first of many"))
        else:
            out["bun"] = {"n": 0, "no sample": True, "why": "no bun here"}
        run("shepherdr-task where (today)", today("where"))
        run("shepherdr-task show (today, a list of 1 task)", today("show", "1", "--json"))
        run("shepherdr-task list (today, a list of 1 task)", today("list", "--json"))
        tasks, size, label = SIZES[0]
        inflate(home.path, tasks, size)
        run(f"shepherdr-task show (today, {label})", today("show", "1", "--json"))
        run(f"shepherdr-task list (today, {label})", today("list", "--json"))
        load.append(os.getloadavg()[0])
        out["load"] = [round(min(load), 1), round(max(load), 1)]
        return out
    finally:
        if owner:
            owner.close()
        shutil.rmtree(scratch, True)
        home.close()
