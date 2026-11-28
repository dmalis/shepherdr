"""The mechanical path of an "Install each merge" run (dmalis/shepherdr#469; the upstream-sync skill's "Install
merged"), walked by a script: fork/bin/install-merged.

It calls the same `fork/bin/sync` steps the skill names, in its order, and reads each one's JSON line the way the skill
says to: preflight --pending, baseline, settle, install, health, rollback, issues, `fork/bin/found installed`,
`fork/bin/found`, finish, and settle again when finish says `again`. Every gate stays in those steps: the script
decides nothing they don't already say. It writes the told summary itself (`finish --says`), from the merged tasks'
own ready summaries (plain words written for the person) and, where a task has none, its title; and each fix only a
device can confirm as "not seen on a device yet: please check …".

It ends in one of three ways, each one JSON line:
- **done:** `before` and `command`, finish's own: the agent runs them exactly.
- **again:** a step said wait, or the run must go on in a new call (each call stays well inside a shell call's ten
  minutes): `command` is the exact call to make next. What the run has said so far is kept in the worktree's git dir
  (`install-merged.json`), never in the repo.
- **agent:** something needs judgement: a hold, a rehearsal, a rollback's pipeline issue, an unlinked pull request's
  issue, a resumed release sync, or a step that refused (`stop`). `at` names the skill's step, `line` is that step's
  own JSON line, `do` says what the skill says to do, and `then` how to hand back to the script.

It never moves the install folder or asks for the update itself: `fork/bin/sync install` does, from this run's
terminal, as it always has."""
import json
import os
import re
import shlex
import subprocess
import sys
import time

from . import merged, release, state

FORK = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SYNC = os.path.join(FORK, "bin", "sync")
FOUND = os.path.join(FORK, "bin", "found")
SELF = os.path.join(FORK, "bin", "install-merged")
PROGRESS = "install-merged.json"
BUDGET_S = 7 * 60          # a call ends after this, so a step's own wait (up to 9 min) still fits in a shell call
NAMED = 3                  # summaries said in full; the rest by title
SKILL = "the upstream-sync skill"


class Walk:
    def __init__(self, run, folder, repo, root=None, env=None, tasks=None, now=time.time):
        self.run, self.folder, self.repo, self.root = run, folder, os.path.abspath(repo), root
        self.env, self.now, self.began = env, now, now()
        self.tasks = tasks          # {pr number: the merged task's ready summary}, or None: read from herdr-task
        self.steps = []             # (step, ok, outcome) of this call, for the line
        self.progress = self.load()

    # --- the steps, as the skill calls them ---
    def call(self, argv, run_args=True):
        if run_args:
            argv = argv + ["--run", self.run, "--folder", self.folder]
        if self.root:
            argv = argv + ["--root", self.root]
        r = subprocess.run([sys.executable, *argv], capture_output=True, text=True, cwd=self.repo, env=self.env,
                           timeout=15 * 60)
        try:
            out = json.loads((r.stdout.strip().splitlines() or ["{}"])[-1])
        except ValueError:
            out = {"ok": False, "why": "its line couldn't be read", "outcome": "stop"}
        if not isinstance(out, dict):
            out = {"ok": False, "why": "its line couldn't be read", "outcome": "stop"}
        out.setdefault("ok", r.returncode == 0)
        return out

    def sync(self, step, *args):
        out = self.call([SYNC, step, *args])
        self.steps.append([step, bool(out.get("ok")), out.get("outcome") or out.get("path")])
        return out

    def found(self, *args):
        argv = [FOUND, *args]
        if self.root:
            argv += ["--root", self.root]
        out = self.call(argv, run_args=False)
        self.steps.append(["found " + (args[0] if args and not args[0].startswith("-") else "sweep"),
                           bool(out.get("ok")), None])
        return out

    # --- what the run has said so far: kept between calls, in the worktree's git dir ---
    def path(self):
        ok, out, _ = release.git(self.repo, "rev-parse", "--absolute-git-dir")
        return os.path.join(out.strip(), PROGRESS) if ok and out.strip() else None

    def load(self):
        p = self.path()
        try:
            with open(p, encoding="utf-8") as f:
                v = json.load(f)
            if isinstance(v, dict) and v.get("run") == self.run:
                return v
        except (OSError, TypeError, ValueError):
            pass
        return {"run": self.run, "says": [], "device": []}

    def save(self):
        p = self.path()
        if p:
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.progress, f)
            os.replace(p + ".tmp", p)

    # --- ends ---
    def line(self, **fields):
        return {"steps": self.steps, **fields}

    def again(self, step, why, candidate=None):
        self.progress["next"] = {"step": step, "candidate": candidate}
        self.save()
        cmd = [SELF_CMD, "--run", self.run, "--folder", self.folder]
        return self.line(outcome="again", why=why, command=shlex.join(cmd))

    def agent(self, at, line, do, then=None):
        self.save()
        then = then or (f"then call `{SELF_CMD} --run {self.run} --folder {shlex.quote(self.folder)}` again, which "
                        "carries on from what the state says")
        return self.line(outcome="agent", at=at, line=line, do=do, then=then)

    def over_budget(self):
        return self.now() - self.began > BUDGET_S

    # --- the walk ---
    def go(self, start=None):
        nxt = start or (self.progress.pop("next", None) or {})
        step, cand = nxt.get("step"), nxt.get("candidate")
        if step == "finish":
            return self.finish()
        if step == "settle":
            return self.settle()
        if step in ("install", "health", "rollback", "issues"):
            return self.from_step(step, cand)
        return self.begin()

    def begin(self):
        pre = self.sync("preflight", "--pending", self.pending_title())
        if not pre.get("ok"):
            if pre.get("outcome") in ("nothing", "broken"):
                return self.finish()        # the merge waits for the lease's owner (or the person): ends --nothing
            return self.agent("1. Preflight", pre, f"{SKILL}'s Calling fork/bin/sync table, for its outcome")
        resume, resuming = pre.get("resume"), pre.get("resuming") or {}
        if resume:
            if resuming.get("path") != merged.PATH:
                return self.agent("1. Preflight", pre, f"resume the {resuming.get('path') or 'earlier'} run as "
                                  f"{SKILL}'s step 1 table says (a release sync's own run)")
            cand = resuming.get("candidate")
            if resume == "settled":
                return self.settle()
            if resume in ("installing", "installed", "rolling-back"):
                return self.from_step({"installing": "install", "installed": "health",
                                       "rolling-back": "rollback"}[resume], cand)
            return self.agent("1. Preflight", pre, f"resume phase {resume} as {SKILL}'s step 1 table says")
        base = self.sync("baseline")
        if not base.get("ok"):
            if base.get("outcome") == "held":
                return self.agent("2. Decide (baseline)", base, f"{SKILL}'s Held, \"Before a release is selected\"",
                                  then=self.then_finish())
            return self.agent("2. Decide (baseline)", base, f"{SKILL}'s Calling fork/bin/sync table")
        return self.settle()

    def settle(self):
        out = self.sync("settle")
        if not out.get("ok"):
            return self.agent("Install merged, step 3 (settle)", out, f"{SKILL}'s Calling fork/bin/sync table",
                              then=self.then_finish() if out.get("outcome") == "held" else None)
        if out.get("path") != merged.PATH:
            return self.finish()            # nothing, or skip: step 7
        cand = out["candidate"]
        self.progress["base_before"] = out.get("baseline")
        if out.get("rehearse"):
            q = shlex.quote
            return self.agent("Install merged, step 4 (rehearse)", out,
                              f"the tip changed the pipeline's own code: in this worktree `git checkout --detach "
                              f"{cand}`, then `fork/bin/rehearse {cand} --own-code` in the background (it takes "
                              "minutes; read its last line), then `git checkout -`. FAIL: hold it as Install merged "
                              "says (--blocker main-rehearsal)",
                              then=f"PASS: call `{SELF_CMD} --run {self.run} --folder {q(self.folder)}` again; FAIL, "
                                   f"once held: `{SELF_CMD} --run {self.run} --folder {q(self.folder)} --from finish`")
        return self.from_step("install", cand)

    def from_step(self, step, cand):
        if not cand or not re.fullmatch(r"[0-9a-f]{40}", cand):
            return self.agent(f"6. Install ({step})", {"candidate": cand}, "the candidate is missing: preflight says "
                              "where to resume")
        if step == "install":
            out = self.sync("install", cand)
            if out.get("ok"):
                step = "health"
            elif out.get("outcome") == "wait":
                return self.again("install", out.get("why"), cand)
            elif out.get("outcome") == "failed":
                step = "rollback" if out.get("next") == "rollback" else "health"
            elif out.get("outcome") in ("unknown", "broken"):
                return self.finish()
            elif out.get("outcome") == "held":
                return self.agent("6. Install", out, f"{SKILL}'s step 6 and Held (a hold of this path: --blocker "
                                  "main-<the gate it names>, --head the candidate)", then=self.then_finish())
            else:
                return self.agent("6. Install", out, f"{SKILL}'s Calling fork/bin/sync table")
        if step == "health":
            if self.over_budget():
                return self.again("health", "the install went in; its health check comes in the next call", cand)
            out = self.sync("health", cand)
            if out.get("ok"):
                step = "issues"
            elif out.get("outcome") == "rollback":
                step = "rollback"
            elif out.get("outcome") == "wait":
                return self.again("health", out.get("why"), cand)
            elif out.get("outcome") in ("unknown", "broken"):
                return self.finish()
            else:
                return self.agent("6. Install (health)", out, f"{SKILL}'s Calling fork/bin/sync table")
        if step == "rollback":
            out = self.sync("rollback")
            if out.get("outcome") == "wait":
                return self.again("rollback", out.get("why"), cand)
            if out.get("ok"):
                return self.agent("6. Install (rolled back)", out,
                                  f"comment its `report` (after public-check) on the open `pipeline` issue, or open "
                                  f"one ({SKILL}'s step 6.3)",
                                  then=f"then call `{SELF_CMD} --run {self.run} --folder {shlex.quote(self.folder)} "
                                       "--from finish`")
            if out.get("outcome") in ("unknown", "broken"):
                return self.finish()
            return self.agent("6. Install (rollback)", out, f"{SKILL}'s Calling fork/bin/sync table")
        if step == "issues":
            return self.after_install(cand)
        return self.finish()

    def after_install(self, cand):
        out = self.sync("issues", cand)
        if out.get("outcome") == "wait":
            return self.again("issues", out.get("why"), cand)
        for d in (out.get("device_checks") if out.get("ok") else None) or []:
            words = f"not seen on a device yet: please check {d.get('check')}"
            if words not in self.progress["device"]:
                self.progress["device"].append(words)
        told = self.found("installed", cand)
        self.progress["says"].append(self.says_for(self.progress.get("base_before"), cand,
                                                   told_feedback=bool(told.get("ok"))))
        self.found("--folder", self.folder)
        self.progress["swept"] = True
        if not out.get("ok"):
            # the install is in and its words are kept: only the issues' pass is the agent's
            return self.agent("7. Finish (issues)", out, f"{SKILL}'s step 7.1 and its Calling fork/bin/sync table",
                              then=self.then_finish())
        if out.get("unlinked"):
            return self.agent("7. Finish (issues: unlinked)", out,
                              "give each `unlinked` pull request an issue as step 7.1's last point says (fork-patch "
                              "skill, step 1): labelled patch, its body \"What it does: … Try it: …\" from the pull "
                              "request, and the issue's link commented on the pull request", then=self.then_finish())
        return self.finish()

    def then_finish(self):
        self.progress["next"] = {"step": "finish"}
        return f"then call `{SELF_CMD} --run {self.run} --folder {shlex.quote(self.folder)} --from finish`"

    def finish(self):
        if not self.progress.get("swept"):
            self.found("--folder", self.folder)     # every run, whatever its outcome (step 7.2)
        self.progress["swept"] = True
        says = self.words()
        out = self.sync("finish", *(["--says", says] if says else []))
        if out.get("outcome") == "again":
            if self.over_budget():
                return self.again("settle", "merges came in during this install: the next call installs them")
            return self.settle()
        if not out.get("ok"):
            return self.agent("7. Finish", out, f"{SKILL}'s Calling fork/bin/sync table", then=self.then_finish())
        self.progress = {"run": self.run, "says": [], "device": [], "done": True}
        self.save()
        return self.line(outcome="done", before=out.get("before") or [], command=out.get("command"),
                         **({"told": out["told"]} if out.get("told") else {}))

    # --- the told summary ---
    def pending_title(self):
        try:
            return merged.subject(self.repo, release.fetch_main(self.repo)) or "a merged task"
        except Exception:  # noqa: BLE001  (a title is a nicety)
            return "a merged task"

    def summaries(self):
        """{pull request number: the merged task's ready summary}, from this space's task list (read only)."""
        if self.tasks is not None:
            return self.tasks
        try:
            r = subprocess.run(["herdr-task", "list", "--json", "--folder", self.folder], capture_output=True,
                               text=True, timeout=60, env=self.env)
            data = json.loads(r.stdout) if r.returncode == 0 else {}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            data = {}
        out = {}
        for t in (data.get("tasks") if isinstance(data, dict) else None) or []:
            n = (t.get("pr") or {}).get("number") if isinstance(t.get("pr"), dict) else None
            if isinstance(n, int) and t.get("merged") and t.get("summary"):
                out[n] = " ".join(str(t["summary"]).split())
        self.tasks = out
        return out

    def install_before(self, cand):
        """The install before this one (a resumed run never saw settle's baseline): from the state's history."""
        try:
            with state.locked(state.Paths(self.root)) as st:
                shas = [i.get("sha") for i in st.get("installs") or [] if i.get("sha") and i.get("sha") != cand]
            return shas[-1] if shas else None
        except Exception:  # noqa: BLE001  (the words then name the tip's merge only)
            return None

    def says_for(self, base, cand, told_feedback=True):
        """What this round brought, in the person's words: each merged task's own summary, else its title."""
        shas = []
        if not base:
            base = self.install_before(cand)
        if base and release.is_ancestor(self.repo, base, cand):
            ok, out, _ = release.git(self.repo, "log", "--first-parent", "--format=%H", f"{base}..{cand}")
            shas = list(reversed(out.split())) if ok else []
        shas = shas or [cand]
        sums, items = self.summaries(), []
        for sha in shas:
            ok, subj, _ = release.git(self.repo, "log", "-1", "--format=%s", sha)
            m = re.search(r"\(#(\d+)\)\s*$", subj.strip()) if ok else None
            title = merged.subject(self.repo, sha)
            said = sums.get(int(m.group(1))) if m else None
            if title or said:
                items.append((title, said))
        full = [said or title for title, said in items[:NAMED]]
        words = " ".join(s if s.endswith((".", "!", "?")) else s + "." for s in full)
        rest = [f"“{title}”" for title, _ in items[NAMED:] if title]
        if rest:
            words += f" Also: {', '.join(rest)}."
        if not told_feedback:
            words += " The Feedback page wasn't told."
        return words

    def words(self):
        says = [s for s in self.progress.get("says") or [] if s]
        if not says:
            return None
        lead = "New on your Shepherdr: " if len(says) == 1 else "New on your Shepherdr, in this run's installs: "
        out = lead + " ".join(says)
        for d in self.progress.get("device") or []:
            out += f" {d[0].upper()}{d[1:]}."
        return out


SELF_CMD = "fork/bin/install-merged"


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog=SELF_CMD, description=__doc__.split("\n\n")[0])
    ap.add_argument("--run", required=True, help="this run's task key")
    ap.add_argument("--folder", required=True, help="the space folder")
    ap.add_argument("--repo", default=".", help="the run's worktree (default: here)")
    ap.add_argument("--from", dest="start", choices=("finish",), help="carry on at finish (after the agent's part)")
    ap.add_argument("--root", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    w = Walk(a.run, a.folder, a.repo, root=a.root)
    try:
        out = w.go({"step": a.start} if a.start else None)
    except Exception as e:  # noqa: BLE001  (an error is the agent's to look at, never a silent end)
        out = w.agent("the script", {"error": f"{type(e).__name__}: {e}"},
                      f"walk {SKILL}'s Install merged by hand from where preflight says")
    print(json.dumps(out))
    return 0 if out.get("outcome") == "done" else 1
