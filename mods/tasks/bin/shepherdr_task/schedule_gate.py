"""What stands between a due schedule and its run (dmalis/shepherdr#229): a check first, and one run at a time.

- **A check** (`auto add|edit --check "<command>"`): when the schedule is due, the scheduler runs the command before it
  adds a task, as systemd's ExecCondition does: exit 0, there is work (the run starts, the command's output in its
  brief); 1 to 125, nothing to do (no task, no agent, no news: the run is recorded as checked); anything else (126 or
  127, can't run or not found; a signal; the time limit; it can't start) is a failed check. A failed check is said,
  never silent: the first one after a check that worked starts the run anyway, with the failure in its brief, so its
  agent does the run and says it; the ones after it in a row start nothing and are the schedule's error until a check
  works again. It runs in a thread of the scheduler, outside every lock, with what set it off in its environment;
  meanwhile the schedule is `checking`, and what sets it off joins that check (one task at most).
- **A failed check's reasons wait** (feedback b0a66147cb): one in a row keeps what it was asked about (`retry`), never
  drops it, and checks it again after a wait that doubles with each failure in a row (RETRY_FIRST_S to RETRY_MAX_S).
  A new reason waits with it (an outage checks once a wait, however often merges come); a new check asks at once, and
  the check taken away starts them all. The outage is one record in its runs, its tries counted. An answer from a
  check that was changed meanwhile is the old one's: it is asked again, nothing taken as checked. So a merge whose
  check failed twice is still run once a check works, without a run for every failure of an outage.
- **One run at a time** (`--fold`): while the schedule's last run is open (its task queued, scheduled or running),
  what sets it off is kept (`folded`); one run starts when that run ends, naming every reason (GitHub Actions'
  concurrency, Jenkins' queue). The first one starts at once. A run whose worker is gone (run_gone: no agent of its own
  for the stall limit, not the person's stop or its plan's limit, no provider's pause) no longer holds it
  (dmalis/shepherdr#739): the next run starts, its brief naming the run it takes over from.

- **A gap between runs** (`--gap <minutes>`, dmalis/shepherdr#469): at most one run that starts a task in that many
  minutes, as a throttle's trailing edge. What sets it off sooner is kept (`spaced`) and goes as one run once the gap
  since the last run's start has passed; the first one after a quiet spell starts at once. A check that found nothing
  started no run, so it starts no gap.

All three are kept in the list, so a scheduler that re-execs keeps them: a `checking` schedule no thread here runs is
checked again with the same reasons. Run now goes around them: the person asked for a run.

- **Its last check** (`last_check`, dmalis/shepherdr#350): when the latest check the scheduler settled ended and how
  (nothing, started, queued, not-started, refused or failed, with a line of what it said), kept on the schedule apart
  from its runs, so a Run now or a history that rolls over never hides it. An answer settle() throws away (paused,
  removed, its check changed) leaves it as it was.
"""

import datetime
import os
import signal
import subprocess
import threading

from .base import Fail, now
from .durable import SaveError

CHECK_TIMEOUT_S = 120
OUTPUT_KEPT = 4000
GAP_MAX_MIN = 24 * 60           # a gap of a day at most: a longer one is a schedule's time, not a gap
RETRY_FIRST_S = 60              # a failed check's reasons are checked again this long after a failure in a row...
RETRY_MAX_S = 30 * 60           # ...twice as long after each one after it, up to this
PASSED = 200                    # the newest reasons a check and a run are given (a long outage keeps them all)
OPEN = ("working", "queued")    # run_ended() of a run whose task is still open
_running = set()                # (folder, schedule id) whose check a thread of this scheduler runs now
_lock = threading.Lock()


def set_fields(a, args):
    """--check, --fold and --gap, at add or edit (automations.set_auto_fields)."""
    gap = getattr(args, "gap", None)
    if gap is not None:
        try:
            minutes = int(str(gap).strip().rstrip("m") or "0")
        except ValueError:
            raise Fail("--gap takes whole minutes, like --gap 15 (0 takes it away).")
        if not 0 <= minutes <= GAP_MAX_MIN:
            raise Fail(f"--gap takes 0 to {GAP_MAX_MIN} minutes.")
        if minutes:
            a["gap"] = minutes
        else:
            a.pop("gap", None)  # what waits on the gap stays: the next round starts it (gate)
    check = getattr(args, "check", None)
    if check is not None:
        if check.strip():
            if a.get("retry") and a.get("check") != check.strip():
                a["retry"]["at"] = 0  # a new check: what waits on a failed one is checked with it now (gate)
            a["check"] = check.strip()
        else:
            # what waits on a check (`checking`) stays: the next round starts it without one (gate)
            # its last_check stays, unshown without a check: the same check put back shows it again
            for k in ("check", "check_failing"):
                a.pop(k, None)
            if (a.get("last_error") or {}).get("kind") == "check":
                a.pop("last_error")
    fold = getattr(args, "fold", None)
    if fold is not None:
        if fold:
            a["fold"] = True
        else:
            a.pop("fold", None)  # what was folded stays: the next round starts it (gate)
    if (a.get("check") or a.get("fold") or a.get("gap")) and (a.get("every") or {}).get("kind") == "once" and not a.get("on"):
        raise Fail("A one-off runs once: --check, --fold and --gap are for schedules that repeat or hear events.")


def words(a):
    """Its line's extra words in auto show / list."""
    out = []
    if a.get("check"):
        out.append("checks first")
    if a.get("fold"):
        out.append("one run at a time")
    if a.get("gap"):
        out.append(f"at most one run every {a['gap']} min")
    n = len((a.get("spaced") or {}).get("whys") or [])
    if n:
        until = gap_until(a)
        out.append(f"{n} waiting for the gap" + (f" until {datetime.datetime.fromtimestamp(until / 1000):%H:%M}" if until else ""))
    if a.get("checking"):
        out.append("checking now")
    n = len((a.get("retry") or {}).get("whys") or [])
    if n:
        out.append(f"{n} waiting to check again at {datetime.datetime.fromtimestamp(a['retry']['at'] / 1000):%H:%M}")
    n = len((a.get("folded") or {}).get("whys") or [])
    if n:
        out.append(f"{n} waiting for its run to end")
    last = next((r for r in reversed(a.get("runs") or []) if r.get("nothing") == "check"), None)
    if last and last is (a.get("runs") or [None])[-1]:
        out.append(f"last checked {datetime.datetime.fromtimestamp(last['at'] / 1000):%H:%M}: nothing to do")
    return out


def checked(a, result, said=None):
    """The schedule's latest settled check (dmalis/shepherdr#350): when, how it ended, and a line of what it said."""
    said = " ".join(str(said or "").split())[:200]
    a["last_check"] = {"at": now(), "result": result, **({"said": said} if said else {})}


CHECKED_WORDS = {"nothing": "nothing to do", "started": "found work, run started", "queued": "found work, run queued",
                 "not-started": "found work, run couldn't start", "refused": "found work, no run", "failed": "check failed"}


def last_check_words(v):
    """auto show's Last check line: "Sun Nov 29 09:00: nothing to do (all quiet)", or None."""
    c = v.get("last_check") if v.get("check") else None
    if not isinstance(c, dict) or not c.get("at"):
        return None
    said = f" ({c['said']})" if c.get("said") else ""
    return f"{datetime.datetime.fromtimestamp(c['at'] / 1000):%a %b %d %H:%M}: {CHECKED_WORDS.get(c.get('result'), c.get('result'))}{said}"


def earliest(*at):
    """The earliest of these times, None for none (dmalis/shepherdr#597)."""
    at = [x for x in at if isinstance(x, (int, float)) and x > 0]
    return min(at) if at else None


def last_run(a):
    """This schedule's last run that added a task, or None."""
    return next((r for r in reversed(a.get("runs") or []) if r.get("task") and not r.get("error")), None)


def run_open(s, a):
    """Whether this schedule's last run that added a task is still open: a run whose worker is gone (run_gone) is not."""
    from .automations import run_ended
    r = last_run(a)
    return bool(r) and run_ended(s, r) in OPEN and not run_gone(s, a, r)


def run_gone(s, a, r):
    """dmalis/shepherdr#739: the run's task when its worker is gone, so --fold stops waiting behind it; else None.
    Working, no agent of its own running (`alive`) and stopped for STALL_MS (automations' stall limit) by something
    other than the person or its plan's limit, its schedule not paused (pause_restricted_schedule, or the person's).
    Never while its agent runs or waits on someone. Its task stays as it is, shown stalled with its cause; the next
    run's brief names it (took_over)."""
    from . import automations
    try:
        n = int(str(r.get("task") or "").rsplit("-", 1)[-1])
    except ValueError:
        return None
    t = next((t for t in s.data.get("tasks") or [] if t.get("id") == n), None)
    if not t or t.get("state") != "running" or t.get("alive") is True:
        return None
    if not t.get("stopped_by") or t["stopped_by"] in ("you", "limit"):
        return None
    if a.get("paused"):
        return None     # any pause: the tick leaves the provider's mark off a schedule paused already
    at = t.get("stopped_at")
    if not isinstance(at, (int, float)) or automations.now() - at < automations.STALL_MS:
        return None
    return t


def took_over(s, t):
    """The brief line of a run that starts while the last one's worker is gone (run_gone)."""
    at = datetime.datetime.fromtimestamp(t["stopped_at"] / 1000)
    why = " ".join(str(t.get("stopped_why") or "").split())[:200]
    return (f"This run takes over from the run {s.name(t)} (its key, for commands only: {s.ref(t)}), whose agent "
            f"stopped at {at:%H:%M}"
            + (f" ({why.rstrip('.')})" if why else "") + " and never came back. Its task is left as it is. Look at what "
            "it already did (its branch, pull request and notes) before doing anything again, so nothing is done twice.")


def gate(s, a, whys, report):
    """This round's reasons to run [(why, brief)] for schedule `a`, through its fold and its check. Fires what may run
    now; keeps the rest on the schedule. Without --check or --fold it fires each, as before."""
    from .automations import auto_ref, fire
    whys = [tuple(w) for w in whys]
    first = None  # dmalis/shepherdr#597: when its reasons first waited (a retry's, a fold's), carried to its next check
    if a.get("retry"):
        # a failed check's reasons (b0a66147cb): a new reason waits with them for their time (an outage checks once a
        # wait, however often merges come), then all go through the check; with the check taken away, at once
        if a.get("check") and not retry_due(a):
            if whys:
                kept(a["retry"], whys)
                s.dirty = True
            return
        r = a.pop("retry")
        first = r.get("first")
        whys = [tuple(w) for w in r["whys"]] + whys
        s.dirty = True
    if a.get("checking") and not a.get("check"):
        # its check was taken away while reasons waited on it: they go on as if it never had one
        whys = [tuple(w) for w in a.pop("checking")["whys"]] + whys
        s.dirty = True
    if a.get("checking"):
        if whys:
            a["checking"]["whys"] = a["checking"]["whys"] + [list(w) for w in whys]
            s.dirty = True
        job(s, a, report)  # a check this scheduler doesn't run (it re-exec'd), or reasons it didn't see: asked again
        return
    if a.get("folded") and not a.get("fold"):
        f = a.pop("folded")
        first = earliest(first, f.get("since"))
        whys = [tuple(w) for w in f["whys"]] + whys  # --no-fold: what was folded goes on now
        s.dirty = True
    if a.get("fold"):
        if run_open(s, a):
            if whys:
                f = a.setdefault("folded", {"since": first or now(), "whys": []})
                f["whys"] = f["whys"] + [list(w) for w in whys]
                s.dirty = True
            return
        if a.get("folded"):
            f = a.pop("folded")
            first = earliest(first, f.get("since"))
            whys = [tuple(w) for w in f["whys"]] + whys
            s.dirty = True
        r = last_run(a)
        left = run_gone(s, a, r) if whys and r else None
        if left:
            whys = whys + [(whys[-1][0], took_over(s, left))]  # its why once (joined), the takeover in the brief
    if a.get("spaced") and not a.get("gap"):
        f = a.pop("spaced")
        first = earliest(first, f.get("since"))
        whys = [tuple(w) for w in f["whys"]] + whys  # --gap 0: what waited goes on now
        s.dirty = True
    if a.get("gap") and (whys or a.get("spaced")):
        if in_gap(a):
            if whys:
                f = a.setdefault("spaced", {"since": first or now(), "whys": []})
                f["whys"] = f["whys"] + [list(w) for w in whys]
                s.dirty = True
            return
        if a.get("spaced"):
            f = a.pop("spaced")
            first = earliest(first, f.get("since"))
            whys = [tuple(w) for w in f["whys"]] + whys
            s.dirty = True
    if not whys:
        return
    if a.get("check"):
        a["checking"] = {"since": now(), "whys": [list(w) for w in whys], **({"first": first} if first else {})}
        s.dirty = True
        job(s, a, report)
        return
    for why, brief in ([joined(whys)] if a.get("fold") or a.get("gap") else whys):
        t = fire(s, a, why, brief)
        report["fired"].append({"folder": s.loc["folder"], "automation": auto_ref(s, a), "task": s.ref(t), "why": why})


def gap_until(a):
    """When the gap after the last run that started a task ends (ms), or None: no gap, or no run yet."""
    if not a.get("gap") or not isinstance(a.get("last_run"), (int, float)):
        return None
    return int(a["last_run"] + a["gap"] * 60000)


def in_gap(a):
    from . import automations  # its clock, as fire() stamps last_run with it
    until = gap_until(a)
    return bool(until) and automations.now() < until


def retry_due(a):
    from . import automations  # its clock, as in_gap's
    return automations.now() >= int((a.get("retry") or {}).get("at") or 0)


def kept(r, whys):
    """Adds reasons to a retry's, each why once (the newest brief). All are kept: each event is seen once."""
    by = {}
    for w in list(r.get("whys") or []) + [list(w) for w in whys]:
        by.pop(w[0], None)
        by[w[0]] = list(w)
    r["whys"] = list(by.values())


def keep_for_retry(a, whys, first=None):
    """A failed check in a row: what it was asked about waits on the schedule, checked again after a wait that doubles
    with each failure in a row (check_failing's tries), never dropped. first: when these reasons began to wait (kept
    on the retry while it is retried, for the overdue list, dmalis/shepherdr#597)."""
    from . import automations
    f = a["check_failing"]
    f["tries"] = int(f.get("tries") or 0) + 1
    r = a.get("retry") or {"whys": [], **({"first": first} if first else {})}
    kept(r, whys)
    r["at"] = automations.now() + int(min(RETRY_FIRST_S * 2 ** (f["tries"] - 1), RETRY_MAX_S) * 1000)
    a["retry"] = r


def joined(whys):
    """One run's (why, brief) for several reasons: each why, and each brief on its own line."""
    seen, ws, bs = set(), [], []
    for why, brief in whys:
        if why not in seen:
            seen.add(why)
            ws.append(why)
        if brief and brief not in bs:
            bs.append(brief)
    return "; ".join(newest(ws)), "\n".join(newest(bs)) or None


def newest(lines):
    """At most PASSED lines, the newest, after one that counts the rest (a retry that waited out a long outage)."""
    lines = list(lines)
    if len(lines) <= PASSED:
        return lines
    return [f"... and {len(lines) - PASSED} earlier"] + lines[-PASSED:]


def job(s, a, report):
    """Asks for this schedule's check to run after the round (cmd_scheduler starts the threads), unless one runs."""
    key = (s.loc["folder"], a["id"])
    with _lock:
        if key in _running:
            return
    from .automations import auto_ref
    report.setdefault("checks", []).append({"folder": s.loc["folder"], "id": a["id"], "ref": auto_ref(s, a), "command": a["check"],
                                            "why": [w[0] for w in a["checking"]["whys"]], "last_run": a.get("last_run"),
                                            "back": a.get("space_back")})  # dmalis/shepherdr#563: see settle


def start_checks(report, wait=False):
    """The round's checks, each in a thread of its own (outside every lock). wait: until they are done (--once)."""
    threads = []
    for j in report.get("checks") or []:
        key = (j["folder"], j["id"])
        with _lock:
            if key in _running:
                continue
            _running.add(key)
        t = threading.Thread(target=check_then_run, args=(j, report), daemon=True)
        t.start()
        threads.append(t)
    if wait:
        for t in threads:
            t.join()
    return threads


def busy():
    """Whether a check of this scheduler runs or settles now (it re-execs only once none does)."""
    with _lock:
        return bool(_running)


def stop_group(p):
    """A check past its time: its whole process group (the shell and what it started) stopped, then reaped."""
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            return p.communicate(timeout=wait)
        except subprocess.TimeoutExpired:
            continue
    return None, None


def run_check(j):
    """(kind, words): ("work", its output), ("nothing", its first line) or ("failed", why)."""
    env = {**os.environ, "SHEPHERDR_TASK_SCHEDULE": str(j.get("ref") or j["id"]), "SHEPHERDR_TASK_WHY": "\n".join(newest(j["why"])),
           "SHEPHERDR_TASK_LAST_RUN": str(j.get("last_run") or "")}
    try:
        p = subprocess.Popen(["sh", "-c", j["command"]], cwd=j["folder"], env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                             errors="replace", start_new_session=True)
    except OSError as e:
        return "failed", f"it couldn't start ({e.strerror or e})"
    try:
        stdout, stderr = p.communicate(timeout=CHECK_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        stop_group(p)
        return "failed", f"it took longer than {CHECK_TIMEOUT_S} s"
    out, code = (stdout or "").strip(), p.returncode
    if code == 0:
        return "work", out[-OUTPUT_KEPT:]
    if 1 <= code <= 125:
        return "nothing", (out.splitlines() or [""])[0][:200]
    last = ((stderr or "").strip().splitlines() or [""])[-1][:200]
    why = ("it couldn't run (126)" if code == 126 else "its command wasn't found (127)" if code == 127
           else f"it was stopped by signal {-code}" if code < 0 else f"it exited {code}")
    return "failed", why + (f": {last}" if last else "")


def check_then_run(j, report):
    key = (j["folder"], j["id"])
    try:
        kind, said = run_check(j)
        settle(j, kind, said, report)
    except (Exception, SaveError) as e:  # one schedule's check never stops the scheduler
        print(f"check {j['folder']} {j['id']}: {e}", flush=True)
    finally:
        with _lock:
            _running.discard(key)


def settle(j, kind, said, report):
    """The check's answer, written to the schedule in its list (a run started, or recorded as checked)."""
    from .automations import RUNS_KEPT, auto_ref, fire, starts_runs
    from .store import Store, locate
    with Store(locate(j["folder"])) as s:
        a = next((x for x in s.data.get("automations") or [] if x.get("id") == j["id"]), None)
        if not a or not a.get("checking") or not a.get("check"):
            return  # gone, or its check was taken away meanwhile: the next round starts what waits without one
        if j.get("command") is not None and a["check"] != j["command"]:
            return  # its check was changed meanwhile: this answer is the old one's, and the next round asks the new one
        if j.get("back") != a.get("space_back"):
            return  # dmalis/shepherdr#563: asked before it came back from a stopped space: an answer for reasons from then
        if a.get("paused") or a.get("space_paused") or not starts_runs(s, a):
            a.pop("checking")  # paused, or Schedules off (Settings, Plugins): no run, as for a reason heard while off
            s.dirty = True
            return
        # only the reasons this check saw: one that came while it ran is checked again in the next round (gate, job)
        held = a["checking"]["whys"]
        first = a["checking"].get("first") or a["checking"].get("since")  # dmalis/shepherdr#597: when they began to wait
        seen, rest = held[:len(j["why"])], held[len(j["why"]):]
        if kind != "nothing":
            # a run starts, and covers every reason that waits; or the check failed: they all wait for its retry
            seen, rest = held, []
        if rest:
            a["checking"] = {"since": now(), "whys": rest}
        else:
            a.pop("checking")
        s.dirty = True
        whys = [tuple(w) for w in seen]
        why, brief = joined(whys)
        # Triage's schedule (#235): a failed check alerts once and starts no run, its first failure too; a pause, the
        # plugin or the level switched off meanwhile starts none either
        from .triage import check_failed_alert, fire_refusal
        triage_said = fire_refusal(s, a) if isinstance(a.get("triage"), dict) else None
        if triage_said:
            checked(a, *(("refused", triage_said) if kind == "work" else (kind, said)))  # found work, but no run
            a["runs"] = (a.get("runs") or [])[-(RUNS_KEPT - 1):] + [{"at": now(), "why": why, "nothing": "triage", "said": triage_said}]
            return
        if kind == "failed" and isinstance(a.get("triage"), dict) and not a.get("check_failing"):
            a["check_failing"] = {"since": now(), "message": said}
            check_failed_alert(a, said)
        if kind == "nothing" or (kind == "failed" and a.get("check_failing")):
            checked(a, kind, said)
            rec = {"at": now(), "why": why}
            if kind == "nothing":
                rec.update(nothing="check", **({"said": said} if said else {}))
                a.pop("check_failing", None)
                if (a.get("last_error") or {}).get("kind") == "check":
                    a.pop("last_error")
            else:
                rec["check_failed"] = said
                since = a["check_failing"]["since"]
                a["last_error"] = {"at": now(), "kind": "check", "message":
                                   f"Its check failed since {datetime.datetime.fromtimestamp(since / 1000):%H:%M}: {said}"}
                keep_for_retry(a, whys, first)
                # this outage's record, even with a Run now after it
                last = next((x for x in reversed(a.get("runs") or []) if int(x.get("at") or 0) < since or x.get("check_failed")), None)
                if last and last.get("check_failed") and int(last.get("at") or 0) >= since:
                    # one record per outage: its retries update it, so the schedule's real runs stay in its history
                    last.update(rec, tries=int(last.get("tries") or 1) + 1)
                    report.setdefault("checked", []).append({"folder": s.loc["folder"], "automation": auto_ref(s, a), "said": kind})
                    return
            a["runs"] = (a.get("runs") or [])[-(RUNS_KEPT - 1):] + [rec]
            report.setdefault("checked", []).append({"folder": s.loc["folder"], "automation": auto_ref(s, a), "said": kind})
            return
        if kind == "work":
            a.pop("check_failing", None)
            note = "The schedule's check found:\n" + said if said else "The schedule's check found work."
        else:
            a["check_failing"] = {"since": now(), "message": said}
            note = (f"The schedule's check failed: {said}. So this run started anyway: do it as you would without the check, "
                    "and say in your finish that the check failed and why.")
        t = fire(s, a, why, f"{brief}\n\n{note}" if brief else note)
        run = (a.get("runs") or [{}])[-1]
        # its first failure starts the run anyway: the check still failed; found work says how its run's start went
        checked(a, *(("failed", said) if kind == "failed" else ("not-started", run["error"]) if run.get("error")
                     else ("queued", run["queued"]) if run.get("queued") else ("started", None)))
        if kind == "failed":
            a["last_error"] = {"at": now(), "kind": "check", "message": f"Its check failed: {said}"}
        elif (a.get("last_error") or {}).get("kind") == "check":
            a.pop("last_error")
        report["fired"].append({"folder": s.loc["folder"], "automation": auto_ref(s, a), "task": s.ref(t), "why": why})


