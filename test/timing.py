"""The core rebuild's timing harness (docs/specs/communication.md, Build order row 1): how fast Shepherdr reacts, so
every later row can show it made things faster. Test fixtures only, on throwaway cores and services.

    python3 test/timing.py bridge [--runs N]           the bridge measurement and the rule's verdict
    python3 test/timing.py flows [FLOW ...] [--runs N]  the flows: p50 and p95 from a change to what the developer
                                                        sees and to what the agent receives, idle reads, agent turns
    python3 test/timing.py fresh [--runs N]            a fresh install, then a task taken the whole way to done
    python3 test/timing.py store [--runs N]            the task store on a 1 MB list and the largest real one: cold
                                                        read, one-task save, a second writer
    python3 test/timing.py thin [--runs N]             a thin client's start beside shepherdr-task's today
    ... --json FILE                                     also every sample, for a before-and-after

The words: a *change* is what starts a flow (an answer saved, a prompt on an agent's screen, a task started); *seen* is
the frame the real web app drew it in (timing_screen.ts), *on the socket* when the message carrying it reached a
page's WebSocket; *received* is the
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

UNMEASURED = "unmeasured"   # a figure the browser could not give, or a pair that is not whole (timing_flows uses this one)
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


WAYS = ("bridge", "compiled", "lean", "direct")


def package_copy(d, compiled):
    """shepherdr-task's package copied without any bytecode (this checkout's tests may have left some), as installed:
    the installed one keeps none (sys.dont_write_bytecode). `compiled`: with its bytecode made first. -> its folder."""
    import compileall
    to = os.path.join(d, "tasks")
    shutil.copytree(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task"), os.path.join(to, "shepherdr_task"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    if compiled:
        compileall.compile_dir(to, quiet=1)
    return to


def bridge(way, runs=40, tasks=100):
    """One way of reading the conversation store, measured from the commit to the page's render (timing_bridge.ts
    says each way). -> a list of runs, each {n, way, committed, woken, read, sent, rendered} in ms since the epoch."""
    import timing_store
    d = tempfile.mkdtemp(prefix="timing-bridge-")
    try:
        db = os.path.join(d, "day.db")
        timing_store.make(db, tasks)
        env = dict(os.environ)
        if way in ("bridge", "compiled"):
            env["TIMING_TASK_BIN"] = package_copy(d, compiled=way == "compiled")
        out = subprocess.run(["bun", os.path.join(HERE, "timing_bridge.ts"), db, chrome(), d, "--runs", str(runs), "--way", way],
                             cwd=ROOT, env=env, capture_output=True, text=True, timeout=120 + runs * 10)
        if out.returncode != 0:
            raise RuntimeError(f"the bridge measurement failed: {(out.stderr or out.stdout)[-1500:]}")
        return [r for r in map(json.loads, out.stdout.splitlines()) if "n" in r]
    finally:
        shutil.rmtree(d, True)


def bridge_report(runs=40):
    """Each way's steps and its whole path, and the rule's verdict on the bridge's. -> a dict for the report."""
    out, loads = {}, [os.getloadavg()[0]]
    for way in WAYS:
        rs = bridge(way, runs)
        loads.append(os.getloadavg()[0])
        out[way] = {
            "commit to wake": summary([r["woken"] - r["committed"] for r in rs]),
            "wake to read": summary([r["read"] - r["woken"] for r in rs]),
            "read to patch sent": summary([r["sent"] - r["read"] for r in rs]),
            "patch sent to render": summary([r["rendered"] - r["sent"] for r in rs]),
            "commit to render": summary([r["rendered"] - r["committed"] for r in rs]),
            "samples": rs,
        }
    out["machine"] = os.uname().machine
    out["load"] = {"min": round(min(loads), 1), "max": round(max(loads), 1)}   # 1-minute, before and after each way
    out["on this machine"] = bridge_verdict(out["bridge"]["commit to render"]["p95"])
    return out


def print_bridge(rep):
    print("The bridge measurement: commit to render, ms (p50 / p95 / max)")
    for way in WAYS:
        print(f"  {way}:")
        for step, s in rep[way].items():
            if step != "samples":
                print(f"    {step:22} {s['p50']:>8} {s['p95']:>8} {s['max']:>8}   n={s['n']}")
    print(f"The rule on this machine's numbers (p95 within {BRIDGE_LIMIT_MS} ms or not): {rep['on this machine']}. "
          f"It decides only when run on the machine that serves the web app. Load {rep['load']['min']} to "
          f"{rep['load']['max']} on {os.cpu_count()} cores.")


# ---- the flows ------------------------------------------------------------------------------------------------------

def flows_report(names, runs=10, idle_s=60, big=True, say=print):
    """Each flow `runs` times on one rig, then the idle count; with `big`, the big-list fixture loaded, the idle
    count, and the task start, answer, reconnect and restart again. Every sample keeps the machine's 1-minute load
    average as it ended ("load"): a busy machine's spread is not Shepherdr's.
    `idle_s` 0: no idle count (a rerun of only the flows a correction touched).
    -> {"flows": {name: {figure: summary, "samples": [...]}}, "idle": ..., "big": ..., "cores": n}."""
    import time
    import timing_flows as tf
    out = {"flows": {}, "runs": runs, "cores": os.cpu_count()}
    raw = {}
    with tf.Rig() as rig:
        for name in names:
            if name in tf.NEEDS:
                rig.settings(tf.NEEDS[name])
                time.sleep(tf.SETTLE_S)   # the change's own news to the Assistant settles first
            raw[("flows", name)] = run_flow(tf.FLOWS[name], rig, runs, 0, lambda n, got: say(f"  {name} {n}/{runs}: {got}"))
            if name in tf.NEEDS:
                rig.settings({})
                time.sleep(tf.SETTLE_S)
        if big:
            size = tf.big_list(rig)
            say(f"  big list: {size} bytes")
            time.sleep(tf.SETTLE_S)
            out["big"] = {"list bytes": size, "tasks": tf.BIG_TASKS, "flows": {}}
            for name in ("task start", "answer", "reconnect", "restart"):
                raw[("big", name)] = run_flow(tf.FLOWS[name], rig, runs, 100,
                                              lambda n, got: say(f"  big list, {name} {n}/{runs}: {got}"))
        log = rig.log()
    if idle_s:      # on rigs of their own, so the tasks at work are the ones the count names, never the flows' leftovers
        say("  idle ...")
        with tf.Rig() as quiet:
            out["idle"] = tf.idle(quiet, idle_s)
        if big:
            with tf.Rig() as heavy:
                tf.big_list(heavy)
                time.sleep(tf.SETTLE_S)
                out["big"]["idle"] = tf.idle(heavy, idle_s)
    counted([samples for samples, _ in raw.values()], log)
    for (where, name), (samples, failed) in raw.items():
        got = figures(samples, failed, tf.LIMIT_S * 1000, tf.LIMITS.get(name), tf.FIGURES.get(name, ()))
        (out["flows"] if where == "flows" else out["big"]["flows"])[name] = got
    return out


def run_flow(flow, rig, runs, first, said):
    """One flow `runs` times -> (its samples, the failures named). A failed attempt stays a sample: what it measured
    before it failed (timing_flows.FlowFailed's), every other figure the flow's samples have as None, so the attempt
    counts as the slowest in each percentile (figures) and is never dropped. A setup that failed before the change
    (any other error) timed nothing: it is named in the failures and counted apart ("setup failed")."""
    import timing_flows as tf
    samples, failed = [], []
    for n in range(runs):
        try:
            got = flow(rig, first + n)
        except Exception as e:
            if not isinstance(e, tf.FlowFailed):    # before its change: nothing was timed, so nothing to count
                failed.append(f"setup failed: {str(e)[-400:]}")
                said(n + 1, failed[-1])
                continue
            failed.append(f"failed: {str(e)[-400:]}")
            got = dict(e.got or {}, failed=True)
        got["load"] = round(os.getloadavg()[0], 1)
        samples.append(got)
        said(n + 1, failed[-1] if got.get("failed") else got)
    keys = {k for x in samples for k in x if k not in ("failed", "load")}
    for x in samples:
        if x.pop("failed", None):
            for k in keys:    # what the attempt never reached never came; a gap needs both of its pair: unmeasured
                x.setdefault(k, UNMEASURED if k.endswith("screen after socket") else None)
    return samples, failed


def counted(runs, log):
    """Every sample's turns (timing_flows.Rig.settle's what-to-count), of every flow at once, counted from the whole
    run's agent log: a turn that came late still goes to the flow that caused it, and to one sample only."""
    import timing_flows as tf
    marked = [x for samples in runs for x in samples if isinstance(x.get("turns"), dict)]
    for x, k in zip(marked, tf.turns_each(log, [x["turns"] for x in marked])):
        x["turns"] = k
    return runs


def figures(samples, failed, limit_ms=None, limits=None, names=()):
    """A flow's samples summed up: p50/p95/max of each timed figure over every attempt, the rest counted, the load's
    range. An attempt whose figure never came (None: not within the limit) is the slowest; a percentile that lands on
    one is a lower bound, ">limit", never dropped so the ones that came look faster. An attempt whose figure the browser
    could not give ("unmeasured") is left out and counted apart, never taken for a slow one. `names`: the figures the
    flow gives (timing_flows.FIGURES): one no attempt reached (every attempt failed in setup, so there is no sample at
    all) says "no sample" like a figure no attempt measured."""
    out = {"samples": samples, "failed": failed}
    setup = sum(1 for f in failed if f.startswith("setup failed"))
    if setup:
        out["setup failed"] = setup
    keys = [k for s in samples for k in s]
    for k in dict.fromkeys(keys):
        vals = [s.get(k) for s in samples]
        unmeasured = sum(1 for v in vals if v == UNMEASURED)
        vals = [v for v in vals if v != UNMEASURED]
        if unmeasured and not vals:
            out[k] = {"n": 0, "no sample": True}
        elif k == "turns":
            nums = [v for v in vals if v is not None]
            out[k] = {"total": sum(nums), "per run": round(sum(nums) / len(nums), 2) if nums else None}
        elif k == "load":
            nums = [v for v in vals if v is not None]
            out[k] = {"min": min(nums), "max": max(nums)} if nums else None
        elif k.endswith(" chars"):      # a size, not a wait: the ones measured
            nums = [v for v in vals if v is not None]
            out[k] = ({"n": len(nums), "p50": percentile(nums, 50), "p95": percentile(nums, 95)} if nums
                      else {"n": 0, "no sample": True})
        elif any(isinstance(v, bool) for v in vals):
            out[k] = {"yes": sum(1 for v in vals if v), "of": len(vals)}
            if any(v is None for v in vals):
                out[k]["never"] = sum(1 for v in vals if v is None)
        elif any(isinstance(v, str) for v in vals):
            out[k] = sorted({v for v in vals if v is not None})
        else:
            out[k] = timed(vals, (limits or {}).get(k, limit_ms))
        if unmeasured and isinstance(out[k], dict):
            out[k]["unmeasured"] = unmeasured
    for k in names:
        out.setdefault(k, {"n": 0, "no sample": True})
    return out


def timed(vals, limit_ms):
    """{n, p50, p95, max, never} over every attempt, a None one counted as over the limit; {n: 0, "no sample"} when
    no attempt reached it (never a percentile of nothing)."""
    if not vals:
        return {"n": 0, "no sample": True}
    over = f">{int(limit_ms)}" if limit_ms else ">limit"
    ranked = [math.inf if v is None else v for v in vals]
    show = lambda v: None if v is None else over if v == math.inf else round(v, 1)  # noqa: E731
    return {"n": len(vals), "p50": show(percentile(ranked, 50)), "p95": show(percentile(ranked, 95)),
            "max": show(max(ranked) if ranked else None), "never": sum(1 for v in vals if v is None)}


def per_hour(idle):
    """An idle count per hour: programs started (in all, and the five most), page bytes, agent turns."""
    k = 3600 / idle["seconds"]
    progs = sorted(idle["programs"].items(), key=lambda x: -x[1])
    started_by = lambda p: max((idle.get("from") or {}).get(p, {"?": 0}).items(), key=lambda x: x[1])[0]  # noqa: E731
    out = {"programs": round(sum(idle["programs"].values()) * k), "bytes": round(idle["bytes"] * k),
           "turns": round(idle["turns"] * k), "most": [(p, round(c * k), f"mostly from {started_by(p)}") for p, c in progs[:5]]}
    if idle.get("store"):      # the task lists the service and the scheduler read and save, per hour (the kernel's count)
        out["store"] = {what: round(n * k) for what, n in idle["store"].items()}
    if idle.get("load"):
        out["load"] = idle["load"]
    if "service list reads" in idle:
        out["service list reads"] = round(idle["service list reads"] * k)
    if "tasks at work" in idle:
        out["tasks at work"] = idle["tasks at work"]
    w = idle.get("wire")      # the service's list-read polls over its link to herdr-core: the window's measured sums, scaled to an hour
    if w:
        out["wire"] = w if w.get("no sample") else {
            "window seconds": idle["seconds"], "polls": w["polls"], "request bytes": w["request bytes"],
            "response bytes": w["response bytes"],
            "per hour": {"polls": round(w["polls"] * k), "request bytes": round(w["request bytes"] * k),
                         "response bytes": round(w["response bytes"] * k)},
            "by machine, per hour": {m: {"polls": round(v["polls"] * k), "request bytes": round(v["request bytes"] * k),
                                         "response bytes": round(v["response bytes"] * k)}
                                     for m, v in w["by machine"].items()}}
    if idle.get("messages"):   # the page's: {type: [messages, bytes]} per hour
        out["messages"] = {t: [round(n * k), round(b * k)] for t, (n, b) in idle["messages"].items()}
    return out


def line(v):
    """A figure's p50 / p95 / max and its count (a size has no max)."""
    if v.get("no sample"):
        return f"{'no sample':>29}   n=0" + (f" unmeasured={v['unmeasured']}" if v.get("unmeasured") else "")
    return (f"{v['p50']!s:>9} {v['p95']!s:>9} {v.get('max', '')!s:>9}   n={v['n']}"
            + (f" never={v['never']}" if v.get("never") else "")
            + (f" unmeasured={v['unmeasured']}" if v.get("unmeasured") else ""))


def print_flows(rep):
    print(f"The flows, ms from the change (p50 / p95 / max; never: didn't come within the limit), {rep['runs']} runs each; "
          f"load: the 1-minute load average as each sample ended, on {rep.get('cores')} cores")
    for name, f in rep["flows"].items():
        timed_out = [x for x in f["failed"] if not x.startswith("setup failed")]
        print(f"  {name}:" + (f"   {len(timed_out)} failed after the change (the slowest): {timed_out[0]}" if timed_out else "")
              + (f"   {f['setup failed']} setup failed, not counted: {f['failed'][0]}" if f.get("setup failed") else ""))
        for k, v in f.items():
            if k in ("samples", "failed", "setup failed"):
                continue
            if "p50" in v or v.get("no sample"):
                print(f"    {k:18} {line(v)}")
            else:
                print(f"    {k:18} {v}")
    for label, idle in (("idle", rep.get("idle")), ("idle, big list", (rep.get("big") or {}).get("idle"))):
        if idle:
            for case, c in idle.items():
                print(f"  {label}, {case}: per hour {per_hour(c)}")
    if rep.get("big"):
        print(f"  big list ({rep['big']['tasks']} tasks, {rep['big']['list bytes']} bytes):")
        for name, f in rep["big"]["flows"].items():
            for k, v in f.items():
                if isinstance(v, dict) and ("p50" in v or v.get("no sample")):
                    print(f"    {name}, {k:14} {line(v)}")


def idle_report(seconds=600, say=print):
    """The idle count with the service's list-read polls counted in bytes over its link to herdr-core, both ways (timing_tap.py),
    on a rig for each size of timing_tasks.SIZES (the 1 MB list and the largest real one): `seconds` of each case (page open,
    no page, a task at work). Measured over the window, then scaled to an hour: the report says the window.
    -> {label: {"list bytes", "tasks", "idle": timing_flows.idle's}}."""
    import time
    import timing_flows as tf
    import timing_tasks
    out = {}
    for tasks, size, label in timing_tasks.SIZES:
        say(f"  idle on the {label} ({tasks} tasks, about {size} bytes): 3 cases of {seconds} s ...")
        with tf.Rig(tap=True) as rig:
            got = tf.big_list(rig, tasks, size)
            time.sleep(tf.SETTLE_S)
            out[label] = {"list bytes": got, "tasks": tasks, "idle": tf.idle(rig, seconds)}
    return out


def print_idle(rep):
    for label, r in rep.items():
        print(f"  {label}: {r['tasks']} tasks, {r['list bytes']} bytes")
        for case, c in r["idle"].items():
            ph = per_hour(c)
            print(f"    {case}: window {c['seconds']} s, load {c['load']}, tasks at work {c['tasks at work']}, "
                  f"list reads (programs) {c['service list reads']} in the window")
            print(f"      the service's polls over the window and per hour: {ph.get('wire')}")


def fresh_report(runs=5, say=print):
    """A fresh install, then a task the whole way (timing_flows.fresh_install), `runs` times, each on an install of its own.
    -> {"flows": {"fresh install": figures}, "runs", "cores"}, as flows_report's, so print_flows shows it."""
    import timing_flows as tf
    samples, failed = tf.fresh_install(runs, say)
    return {"flows": {"fresh install": figures(samples, failed, tf.LIMIT_S * 1000, None, tf.FRESH)}, "runs": runs,
            "cores": os.cpu_count()}


def store_report(runs=10, say=print):
    """The task store on each fixture list (timing_tasks.store_report), and beside each the real scheduler on a list of
    that size with tasks at work (timing_flows.scheduler_on_list: a throwaway service whose scheduler is the real one)."""
    import timing_flows as tf
    import timing_tasks
    rep = timing_tasks.store_report(runs, say)
    for tasks, size, label in timing_tasks.SIZES:
        say(f"  the scheduler on the {label}")
        rep[label]["with the scheduler"] = tf.scheduler_on_list(tasks, size, runs, say=say)
    return rep


def print_tasks(rep):
    """The `store` report: each list's figures (ms; p50 / p95 / max)."""
    print(f"The task store, ms of one command or one call (p50 / p95 / max), on {os.cpu_count()} cores")
    for label, r in rep.items():
        print(f"  {label}: {r['tasks']} tasks, {r['list bytes']} bytes, on {r['file system']}, load {r['load']}")
        for k, v in r.items():
            if k in ("tasks", "list bytes", "file system", "load"):
                continue
            if k == "with the scheduler":
                print(f"    with the real scheduler and {v['active']} tasks at work, on {v['list bytes']} bytes:")
            if k in ("contention", "with the scheduler"):
                for k2, v2 in v.items():
                    print(f"    {k2:50} {line(v2) if isinstance(v2, dict) and ('p50' in v2 or v2.get('no sample')) else v2}")
            elif isinstance(v, dict) and ("p50" in v or v.get("no sample")):
                print(f"    {k:50} {line(v)}")
            else:
                print(f"    {k:50} {v}")


def print_thin(rep):
    print(f"A command's start, ms (p50 / p95 / max), {rep.get('python')}, load {rep.get('load')}")
    for k, v in rep.items():
        if isinstance(v, dict) and ("p50" in v or v.get("no sample")):
            print(f"  {k:55} {line(v)}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="timing.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bridge", help="the bridge measurement")
    b.add_argument("--runs", type=int, default=40)
    b.add_argument("--json")
    f = sub.add_parser("flows", help="the flows on a throwaway service (with your real HOME, as test/throwaway.py)")
    f.add_argument("names", nargs="*", help="which flows (all by default)")
    f.add_argument("--runs", type=int, default=10)
    f.add_argument("--idle", type=int, default=60, help="seconds of each idle count (0: none)")
    f.add_argument("--no-big", action="store_true", help="without the big-list fixture's runs")
    f.add_argument("--json")
    i = sub.add_parser("idle", help="the idle count with the service's list-read polls counted in bytes, both ways")
    i.add_argument("--seconds", type=int, default=600, help="seconds of each case (default 600: 10 minutes)")
    i.add_argument("--json")
    for name, runs, what in (("fresh", 5, "a fresh install and a task the whole way"), ("store", 10, "the task store"),
                             ("thin", 30, "a thin client's start")):
        x = sub.add_parser(name, help=what)
        x.add_argument("--runs", type=int, default=runs)
        x.add_argument("--json")
    a = p.parse_args(argv)
    if a.cmd == "idle":
        rep = idle_report(a.seconds, say=lambda s: print(s, flush=True))
        if a.json:
            with open(a.json, "w") as out:
                json.dump(rep, out, indent=1)
        print_idle(rep)
        return 0
    if a.cmd in ("fresh", "store", "thin"):
        import timing_flows
        import timing_tasks
        say = lambda s: print(s, flush=True)  # noqa: E731
        rep = {"fresh": fresh_report, "store": store_report, "thin": timing_tasks.thin_report}[a.cmd](a.runs, say)
        if a.json:
            with open(a.json, "w") as out:
                json.dump(rep, out, indent=1)
        {"fresh": print_flows, "store": print_tasks, "thin": print_thin}[a.cmd](rep)
        return 0
    if a.cmd == "flows":
        import timing_flows
        names = [n.replace("-", " ") for n in a.names] or list(timing_flows.FLOWS)
        # the settings change first: the flows that set settings by file leave the Assistant's last-told state behind,
        # and their reset's notice can swallow the first sample's (the first of 10 never reached it, twice)
        names.sort(key=lambda n: n != "settings change")
        unknown = [n for n in names if n not in timing_flows.FLOWS]
        if unknown:
            print(f"No flow {unknown}: {list(timing_flows.FLOWS)}", file=sys.stderr)
            return 1
        rep = flows_report(names, a.runs, a.idle, not a.no_big, say=lambda s: print(s, flush=True))
        if a.json:     # first: a report that can't print is still kept
            with open(a.json, "w") as out:
                json.dump(rep, out, indent=1)
        print_flows(rep)
        return 0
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
