"""The proven rollback a promote reads (docs/specs/channels.md, "Phase 2"): before Stable moves up to an Insiders tag,
the tag's exact commit is installed into a scratch root (`install.sh --root`, as the rehearsal does), its own
shepherdr-task writes task lists there (archived Done tasks among them, the archive's switch on as far as that code
lets it), then the fenced down steps (down.py) take that store to the layout Stable's install reads, and Stable's own
reader (its commit's code, from git) must count every task the tag wrote. Records kept, or no promote.

- down_proof(repo, sha, base): {"lists", "tasks", "steps"} once it held, else Failed with the step and why.
- The child (`python3 -I proof.py child ...`) is the part that runs under the tag's code: its store, its owner's
  fence. It never touches the real store: its store, state and settings are all in the scratch folder.
Everything it makes is in one scratch folder, removed at the end. Insiders' own record of a rollback counts only as
extra evidence (the Assistant, 2026-12-03)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

if __package__:                  # run as `proof.py child`, it is a script under the tag's code: no package around it
    from . import names

HERE = os.path.dirname(os.path.realpath(__file__))
TOOLS = os.path.dirname(HERE)
INSTALL_TIMEOUT_S = 600
CHILD_TIMEOUT_S = 600
SESSION = "promote-proof"          # the herdr-core session every child names: never the live one


class Failed(Exception):
    def __init__(self, step, why):
        super().__init__(f"{step}: {why}")
        self.step, self.why = step, why


def _tail(text, n=300):
    return " ".join((text or "").split())[-n:]


def _env(scratch, extra=None):
    """The real HOME (every command takes --root or a scratch store), the caller's tools, and only these."""
    env = {"HOME": os.environ.get("HOME") or os.path.expanduser("~"), "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
           "LANG": os.environ.get("LANG") or "C.UTF-8", "TERM": "dumb", "TMPDIR": os.path.join(scratch, "tmp"),
           "HC_SESSION": SESSION, "SHEPHERDR_SESSION": SESSION, "GIT_TERMINAL_PROMPT": "0"}
    env.update(extra or {})
    return env


def installed_bin(root):
    """The scratch install's mods/tasks/bin and its package's name."""
    for dirpath, dirs, files in os.walk(root):
        if os.path.basename(dirpath).endswith("_task") and "store.py" in files and \
                dirpath.replace(os.sep, "/").endswith("mods/tasks/bin/" + os.path.basename(dirpath)):
            return os.path.dirname(dirpath), os.path.basename(dirpath)
    raise Failed("install", "the scratch install has no shepherdr-task")


def down_proof(repo, sha, base, scratch=None):
    """The tag at sha installed into a scratch root, its writes, the down steps to base's layout, base's reader."""
    own = scratch is None
    scratch = scratch or tempfile.mkdtemp(prefix="promote-proof-")
    try:
        os.makedirs(os.path.join(scratch, "tmp"), exist_ok=True)
        src, root = os.path.join(scratch, "src"), os.path.join(scratch, "root")
        for argv in (["git", "clone", "--quiet", "--shared", "--no-checkout", repo, src],
                     ["git", "-C", src, "checkout", "--quiet", "--detach", sha]):
            r = subprocess.run(argv, capture_output=True, text=True, env=_env(scratch), timeout=300)
            if r.returncode:
                raise Failed("checkout", f"the tag's commit can't be checked out: {_tail(r.stderr)}")
        r = subprocess.run(["sh", os.path.join(src, "install.sh"), "--root", root, "--yes", "--no-build", "--no-hooks"],
                           capture_output=True, text=True, cwd=src, env=_env(scratch), timeout=INSTALL_TIMEOUT_S)
        if r.returncode:
            raise Failed("install", f"./install.sh --root failed (exit {r.returncode}): {_tail(r.stdout + r.stderr)}")
        bin_dir, pkg = installed_bin(root)
        store = os.path.join(scratch, "state", "tasks")
        os.makedirs(store)
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w") as f:
            json.dump({"everywhere": {"plugins_on": ["task-archive", "task-owner"]}}, f)
        prefixes = names.task_prefixes()          # both names the task CLI reads
        env = _env(scratch, {**{f"{p}STORE": store for p in prefixes}, **{f"{p}SETTINGS": settings for p in prefixes},
                             **{f"{p}SYNC_TOP": scratch for p in prefixes}})
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "proof.py"), "child", TOOLS, bin_dir, pkg, repo,
                            base, os.path.join(scratch, "projects")],
                           capture_output=True, text=True, env=env, timeout=CHILD_TIMEOUT_S)
        lines = (r.stdout or "").strip().splitlines()
        try:
            out = json.loads(lines[-1])
        except (IndexError, ValueError):
            raise Failed("down steps", _tail(r.stderr or r.stdout) or f"the proof's child exited {r.returncode}")
        if not out.get("ok"):
            raise Failed(out.get("step") or "down steps", out.get("why") or "failed")
        return {k: out[k] for k in ("lists", "tasks", "steps")}
    except subprocess.TimeoutExpired as e:
        raise Failed("timeout", f"{' '.join(map(str, e.cmd[:2]))} ran past {e.timeout} s")
    finally:
        if own:
            shutil.rmtree(scratch, ignore_errors=True)


# --- the child: under the tag's own code ---
def _done(n):
    return {"id": n, "title": f"Run {n}", "state": "done", "done_at": 1, "archived": 1, "merged": True,
            "prompt": "x" * 200}


def child(tools, bin_dir, pkg, repo, base, projects):
    import importlib
    sys.path[:0] = [tools, bin_dir]
    from sync import down
    mod = lambda name: importlib.import_module(f"{pkg}.{name}")   # noqa: E731
    store, owner = mod("store"), mod("owner")
    owner.SERVING = None                 # no owner process here: this process writes the store itself
    wrote = {}
    for name, tasks in (("shop", [_done(n) for n in range(1, 31)] + [{"id": 31, "title": "Open", "state": "todo"}]),
                        ("blog", [_done(1), _done(2), {"id": 3, "title": "Draft", "state": "todo"}])):
        folder = os.path.join(projects, name)
        os.makedirs(folder)
        with store.Store(store.locate(folder)) as s:
            s.data["tasks"] = json.loads(json.dumps(tasks))
            s.data["next"] = max(t["id"] for t in tasks) + 1
        with store.Store(store.locate(folder)) as s:
            s.data["touched"] = 1        # a second save: the archived Done tasks leave for the archive, if it is on
        wrote[name] = sorted(t["id"] for t in tasks)
    read = {}
    for p in store.list_paths():
        d = store.read_list(p)
        if store.is_task_list(d):
            read[os.path.basename(p)] = down.census(d["tasks"] + store.set_aside_tasks(p, d))
    if sorted(c[0] for c in read.values()) != sorted(len(v) for v in wrote.values()):
        return {"ok": False, "step": "writes", "why": "the tag's own code doesn't read back what it wrote"}
    steps = down.plan(mod, repo, base)
    down.run(mod, repo, base, lambda: None, why="the promote's proof")
    down.finish(mod)
    tmp = tempfile.mkdtemp(prefix="proof-reader-")
    try:
        b, p = down.target_bin(repo, base, tmp)
        got = down.read_with(b, p, store.STORE)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if got != read:
        bad = sorted(n for n in set(got) | set(read) if got.get(n) != read.get(n))
        return {"ok": False, "step": "Stable's reader",
                "why": f"Stable's install doesn't read every task the tag wrote ({', '.join(bad)})"}
    return {"ok": True, "lists": len(read), "tasks": sum(c[0] for c in read.values()), "steps": len(steps)}


if __name__ == "__main__" and sys.argv[1:2] == ["child"]:
    try:
        print(json.dumps(child(*sys.argv[2:8])))
    except Exception as e:  # noqa: BLE001  (every failure is the proof's: said, never a traceback alone)
        print(json.dumps({"ok": False, "step": "down steps", "why": f"{type(e).__name__}: {_tail(str(e))}"}))
        sys.exit(1)
