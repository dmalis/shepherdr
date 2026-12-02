"""The landing check's real task lists (#883's follow-up; web/demo/landing-check.ts): SHOP-21's landing question
handed up over SHOP-21 and over SHOP-15's twin in a second list (its wait paused under its own prompt), so the check
takes it back with the real `shepherdr-task alert --settled` and shows the page what that left.

    python3 web/demo/landing-lists.py

One process for the whole step, on a throwaway Shepherdr of the test harness's own (test/harness.py Throwaway, after
home_guard: its own home, task store, settings, temp and runtime folders; nothing the caller's environment points at).
It sets the two lists up and prints one line, {"lead": <SHOP-21's folder>, "env": <the environment to run shepherdr-task
in there>}, then answers one command a line:

    read     {"SHOP-21": <its wait>, "SHOP-15": <its twin's wait>}
    lock     holds the second list's lock, as another writer would; says "locked"
    unlock   lets it go; says "unlocked"

When its stdin ends (the step done, failed or killed: the pipe closes) a lock it holds goes with it and the throwaway
is closed, every folder removed.
"""
import fcntl
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway home, the caller's own terminal and folders dropped)
import harness  # noqa: E402

th = harness.Throwaway(name="landing")
try:
    os.environ.update(th.env())
    sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
    from shepherdr_task import store  # noqa: E402  (after the env: its store is the throwaway's)

    LEAD, SIBLING = (os.path.join(os.path.realpath(th.root), f) for f in ("shop", "shop-worker"))
    WHAT = "Thumbnails on the product list: land it as is, with a follow-up, or after one fix?"

    def path(folder):
        return store.store_path(store.locate(folder)["folder"])[1]

    def wait(n, wid, at, **more):
        return {"id": n, "title": f"Task {n}", "state": "running",
                "wait": {"id": wid, "gen": 1, "kind": "reply", "first": at - 600_000, "deadline": at - 60_000, **more}}

    at = store.now()
    up = {"at": at - 240_000, "what": WHAT, "lead": "w-shop21l", "alert": "a-shop21", "tasks": {"SHOP-21": LEAD, "SHOPW-15": SIBLING}}
    for folder, prefix, t in ((LEAD, "SHOP", wait(21, "w-shop21l", at, up=dict(up))),
                              (SIBLING, "SHOPW", wait(15, "w-shop15p", at, up=dict(up), outcome={"how": "person", "at": at - 60_000}))):
        os.makedirs(folder)
        with store.Store(store.locate(folder)) as s:
            s.data["prefix"] = prefix
            s.data["tasks"].append(t)
            s.dirty = True
    print(json.dumps({"lead": LEAD, "env": th.env()}), flush=True)
    lock = None
    for line in sys.stdin:
        cmd = line.strip()
        if cmd == "read":
            print(json.dumps({ref: store.read_list(path(f))["tasks"][0]["wait"] for ref, f in (("SHOP-21", LEAD), ("SHOP-15", SIBLING))}), flush=True)
        elif cmd == "lock" and not lock:
            lock = open(store.lock_path(path(SIBLING)), "a")
            fcntl.flock(lock, fcntl.LOCK_EX)
            print("locked", flush=True)
        elif cmd == "unlock" and lock:
            lock.close()
            lock = None
            print("unlocked", flush=True)
        else:
            print(json.dumps({"error": f"not a command here: {cmd}"}), flush=True)
finally:
    th.close()
