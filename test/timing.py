"""The core rebuild's timing harness (fork/specs/communication.md, Build order row 1): how fast Shepherdr reacts, so
every later row can show it made things faster. Test fixtures only, on throwaway cores and services.

    python3 test/timing.py bridge [--runs N]           the bridge measurement and the rule's verdict
    python3 test/timing.py flows [FLOW ...] [--runs N]  the flows: p50 and p95 from a change to what the developer
                                                        sees and to what the agent receives, idle reads, agent turns
    ... --json FILE                                     also every sample, for a before-and-after

The words: a *change* is what starts a flow (an answer saved, a prompt on an agent's screen, a task started); *seen* is
the moment the page's WebSocket carries it (what the developer sees, before the browser draws it); *received* is the
moment the agent has it (a waiting command returned, or text typed into its terminal); an *idle read* is a program
the service or the scheduler starts while nothing changes (each is a fresh process, on a linked machine a remote
one); an *agent turn* is a message typed into an agent's terminal."""
import argparse
import glob
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "test")
sys.path.insert(0, HERE)

BRIDGE_LIMIT_MS = 250   # the rule: the bridge stays when its p95 from commit to render is within this


# ---- figures --------------------------------------------------------------------------------------------------------

def percentile(values, p):
    """The nearest-rank percentile (the smallest value with at least p% of the values at or below it), or None."""
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(p / 100 * len(s)) - 1)]


def summary(values):
    """{n, p50, p95, max} of a list of milliseconds, rounded."""
    r = lambda v: None if v is None else round(v, 1)  # noqa: E731
    return {"n": len(values), "p50": r(percentile(values, 50)), "p95": r(percentile(values, 95)),
            "max": r(max(values) if values else None)}


def bridge_verdict(p95):
    return "the bridge stays" if p95 <= BRIDGE_LIMIT_MS else "the service reads directly with bun:sqlite"


# ---- the bridge measurement -----------------------------------------------------------------------------------------

def chrome():
    """A Chrome to draw the page: $SHEPHERDR_TEST_CHROME, agent-browser's, or one on PATH."""
    if os.environ.get("SHEPHERDR_TEST_CHROME"):
        return os.environ["SHEPHERDR_TEST_CHROME"]
    import throwaway
    found = sorted(glob.glob(os.path.join(throwaway.real_home(), ".agent-browser", "browsers", "chrome-*", "chrome")))
    if found:
        return found[-1]
    for name in ("google-chrome", "chromium", "chromium-browser"):
        if shutil.which(name):
            return shutil.which(name)
    return None


def bridge(way, runs=40, tasks=100):
    """One way of reading the conversation store, measured from the commit to the page's render: `bridge` (a fresh
    shepherdr-task process), `lean` (a fresh Python that imports only sqlite3) or `direct` (bun:sqlite in the service's
    process). -> a list of runs, each {n, way, committed, woken, read, sent, rendered} in ms since the epoch."""
    import timing_store
    d = tempfile.mkdtemp(prefix="timing-bridge-")
    try:
        db = os.path.join(d, "day.db")
        timing_store.make(db, tasks)
        out = subprocess.run(["bun", os.path.join(HERE, "timing_bridge.ts"), db, chrome(), d, "--runs", str(runs), "--way", way],
                             cwd=ROOT, capture_output=True, text=True, timeout=120 + runs * 10)
        if out.returncode != 0:
            raise RuntimeError(f"the bridge measurement failed: {(out.stderr or out.stdout)[-1500:]}")
        return [r for r in map(json.loads, out.stdout.splitlines()) if "n" in r]
    finally:
        shutil.rmtree(d, True)


def bridge_report(runs=40):
    """Each way's steps and its whole path, and the rule's verdict on the bridge's. -> a dict for the report."""
    out = {}
    for way in ("bridge", "lean", "direct"):
        rs = bridge(way, runs)
        out[way] = {
            "commit to wake": summary([r["woken"] - r["committed"] for r in rs]),
            "wake to read": summary([r["read"] - r["woken"] for r in rs]),
            "read to patch sent": summary([r["sent"] - r["read"] for r in rs]),
            "patch sent to render": summary([r["rendered"] - r["sent"] for r in rs]),
            "commit to render": summary([r["rendered"] - r["committed"] for r in rs]),
            "samples": rs,
        }
    out["verdict"] = bridge_verdict(out["bridge"]["commit to render"]["p95"])
    return out


def print_bridge(rep):
    print("The bridge measurement: commit to render, ms (p50 / p95 / max)")
    for way in ("bridge", "lean", "direct"):
        print(f"  {way}:")
        for step, s in rep[way].items():
            if step != "samples":
                print(f"    {step:22} {s['p50']:>8} {s['p95']:>8} {s['max']:>8}   n={s['n']}")
    print(f"Verdict (p95 within {BRIDGE_LIMIT_MS} ms or not): {rep['verdict']}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="timing.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bridge", help="the bridge measurement")
    b.add_argument("--runs", type=int, default=40)
    b.add_argument("--json")
    a = p.parse_args(argv)
    if a.cmd == "bridge":
        if not chrome():
            print("No headless Chrome: set SHEPHERDR_TEST_CHROME", file=sys.stderr)
            return 1
        rep = bridge_report(a.runs)
        print_bridge(rep)
        if a.json:
            with open(a.json, "w") as f:
                json.dump(rep, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
