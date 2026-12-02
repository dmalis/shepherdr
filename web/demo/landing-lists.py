"""The landing check's real task lists (#883's follow-up; web/demo/landing-check.ts): SHOP-21's landing question
handed up over SHOP-21 and over SHOP-15's twin in a second list (its wait paused under its own prompt), on a scratch
store, so the check takes it back with the real `shepherdr-task alert --settled` and shows the page what that left.

    python3 web/demo/landing-lists.py setup <scratch>   the two lists; prints {"lead": <its folder>, "store": <dir>}
    python3 web/demo/landing-lists.py lock <scratch>    holds the second list's lock (says "locked") until stdin closes
    python3 web/demo/landing-lists.py read <scratch>    prints {"SHOP-21": <its wait>, "SHOP-15": <its twin's wait>}
"""
import fcntl
import json
import os
import sys

scratch = os.path.realpath(sys.argv[2])
os.environ["SHEPHERDR_TASK_STORE"] = os.path.join(scratch, "tasks")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "mods", "tasks", "bin"))
from shepherdr_task import store  # noqa: E402

LEAD, SIBLING = os.path.join(scratch, "shop"), os.path.join(scratch, "shop-worker")
WHAT = "Thumbnails on the product list: land it as is, with a follow-up, or after one fix?"


def path(folder):
    return store.store_path(store.locate(folder)["folder"])[1]


def wait(n, wid, at, **more):
    return {"id": n, "title": f"Task {n}", "state": "running",
            "wait": {"id": wid, "gen": 1, "kind": "reply", "first": at - 600_000, "deadline": at - 60_000, **more}}


if sys.argv[1] == "setup":
    at = store.now()
    up = {"at": at - 240_000, "what": WHAT, "lead": "w-shop21l", "alert": "a-shop21", "tasks": {"SHOP-21": LEAD, "SHOPW-15": SIBLING}}
    for folder, prefix, t in ((LEAD, "SHOP", wait(21, "w-shop21l", at, up=dict(up))),
                              (SIBLING, "SHOPW", wait(15, "w-shop15p", at, up=dict(up), outcome={"how": "person", "at": at - 60_000}))):
        os.makedirs(folder, exist_ok=True)
        with store.Store(store.locate(folder)) as s:
            s.data["prefix"] = prefix
            s.data["tasks"].append(t)
            s.dirty = True
    print(json.dumps({"lead": LEAD, "store": store.STORE}))
elif sys.argv[1] == "lock":
    with open(store.lock_path(path(SIBLING)), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        print("locked", flush=True)
        sys.stdin.read()
elif sys.argv[1] == "read":
    print(json.dumps({ref: store.read_list(path(folder))["tasks"][0]["wait"] for ref, folder in (("SHOP-21", LEAD), ("SHOP-15", SIBLING))}))
