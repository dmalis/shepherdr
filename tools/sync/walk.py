"""The mechanical path of an "Install each merge" run (dmalis/shepherdr#469; the upstream-sync skill's "Install
merged"), walked by a script: tools/install-merged.

It calls the same `tools/pipeline` steps the skill names, in its order, and reads each one's JSON line the way the skill
says to: preflight --pending, baseline, settle, install, health, rollback, issues, `tools/found installed`,
`tools/found`, finish, and settle again when finish says `again`. Every gate stays in those steps: the script
decides nothing they don't already say. It writes the told summary itself (`finish --says`), from the merged tasks'
own ready summaries (plain words written for the person), each after its task's name, and where a task has none, its
name: a title without its pull request number or work label ("Layer 7: …", merged.name), never a commit. A "#n" in a
summary gets its issue's title. A fix only a device can confirm is never told from its summary: "“<title>” is in, not
seen on a device yet: please check …". The words fit `shepherdr-task ready --told`'s limit, with room for finish's
own: what doesn't fit is told by name only, then as a count.

It ends in one of three ways, each one JSON line:
- **done:** `before` and `command`, finish's own: the agent runs them exactly. A call after it gives the same line,
  except after a held end, or a `nothing` end because another run held the install's lease (its `why` names that run
  and why): a call without `--from` begins that run again (#848 phase 2, feedback 469506a1a0).
- **again:** a step said wait, or the run must go on in a new call (each call stays well inside a shell call's ten
  minutes): `command` is the exact call to make next.
- **agent:** something needs judgement: a hold, a rehearsal, a rollback's pipeline issue, an unlinked pull request's
  issue, a resumed release sync, or a step that refused (`stop`). `at` names the skill's step, `line` is that step's
  own JSON line, `do` says what the skill says to do, and `then` how to hand back to the script.

Where the run is and what it has said so far is kept in the worktree's git dir (`install-merged.json`), never in the
repo, written before each step that follows a healthy install: a call cut off anywhere carries on where it stopped,
and an install found healthy for this run but not yet told goes through the issues and Feedback steps first.

It never moves the install folder or asks for the update itself: `tools/pipeline install` does, from this run's
terminal, as it always has."""
import json
import os
import re
import shlex
import subprocess
import sys
import time

from . import channel, merged, names, promote, public, release, state

TOOLS = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SYNC = os.path.join(TOOLS, "pipeline")
FOUND = os.path.join(TOOLS, "found")
SELF_CMD = "tools/install-merged"
PROGRESS = "install-merged.json"
BUDGET_S = 7 * 60          # a call ends after this, so a step's own wait (up to 9 min) still fits in a shell call
FULL_LEAST = 3              # merges told in full when the words can't name every merge
SAYS_MAX = 2400            # --says: shepherdr-task ready --told takes 4000, and finish adds holds, rollbacks and CI words
SKILL = "the upstream-sync skill"
SHA = re.compile(r"[0-9a-f]{40}")


def sentence(s):
    s = " ".join(str(s).split())
    return s if s.endswith((".", "!", "?", "”")) else s + "."


# Code in a summary or title (feedback 023607e147: a summary that named a command): only explicit code syntax, so a
# plain sentence that happens to say "ID" or "lease" is still told as it is
CODE = re.compile(r"`"                                          # backticks
                  r"|(?<![\w-])--[a-z]"                         # a --flag
                  r"|<[a-z][\w -]*>"                            # a <placeholder>
                  r"|\b[\w-]+\.(?:py|ts|tsx|js|json|sh|ya?ml|toml|css|html)\b"   # a file
                  r"|(?:^|[\s(])(?:~|\.{1,2})?/?[\w.-]+/[\w./-]*[\w-]/[\w.-]+"   # a path, two slashes or more
                  r"|\b[a-z]+_[a-z_]+\b"                        # snake_case
                  r"|\b(?:(?:shep)?herdr-[a-z]+|hc|gh|tools/[\w-]+)\s+[a-z-]+"        # a command and its subcommand
                  r"|\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b")       # a commit's hash


ISSUE = re.compile(r"(?<![\w/“(])#(\d+)\b")     # a bare issue number, not one already after its title


def restates(summary, title):
    """Whether a summary already says its name: most of the name's words are in it (no "“Radar”: Radar …")."""
    words = set(re.findall(r"\w+", title.lower()))
    return bool(words) and len(words & set(re.findall(r"\w+", summary.lower()))) >= 0.6 * len(words)


def said(text):
    """Whether a task's own title, or an issue's, may go into the words: plain, and nothing in it that mustn't go
    public (a host name, a home path), which finish's public check would refuse, holding the hand-in (review, round
    1). One that may not is left out: the merge's own name, or the issue's number, stands in."""
    return plain(text) and not public.problems(text)


def plain(text):
    """Whether words can go to the person as they are: no code in them (CODE)."""
    return bool(text) and not CODE.search(str(text))


class Walk:
    def __init__(self, run, folder, repo, root=None, env=None, tasks=None, now=time.time, title=None, channel=None,
                 promote=None, e2e=None, back=False, issue_titles=None, sha=None):
        self.run, self.folder, self.repo, self.root = run, folder, os.path.abspath(repo), root
        self.sha = sha              # the exact commit on main this run installs (its brief's pin), or None: main's tip
        self.channel = channel      # the channel it installs (insiders), or None: Stable (#848)
        # Stable's moves (#848 phase 2, tools/sync/promote.py): up to an Insiders tag, with its end-to-end run, or back
        self.promote, self.e2e, self.back = promote, e2e, back
        self.env, self.now, self.began, self.title = env, now, now(), title
        self.tasks = tasks          # {pr number: the merged task's ready summary, or {summary, title}}, or None: read
        self.issue_titles = issue_titles    # {issue number: its title} for a "#n" in a summary, or None: asked of gh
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
        lines = r.stdout.strip().splitlines()
        try:
            out = json.loads(lines[-1]) if lines else None
        except ValueError:
            out = None
        if not isinstance(out, dict):
            # a step that died without its line (a traceback): its error is what the agent reads, never a bare not-ok
            err = (r.stderr.strip().splitlines() or [""])[-1]
            out = {"ok": False, "why": "its line couldn't be read" + (f": {err}" if err else ""), "outcome": "stop"}
        out.setdefault("ok", r.returncode == 0)
        return out

    def sync(self, step, *args):
        out = self.call([SYNC, step, *args, *(["--channel", self.channel] if self.channel else [])])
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

    # --- where the run is: kept between calls, in the worktree's git dir ---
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
        return {"run": self.run, "items": [], "device": [], "told_for": []}

    def save(self):
        p = self.path()
        if p:
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.progress, f)
            os.replace(p + ".tmp", p)

    def mark(self, step, candidate=None):
        """The step a call cut off from here carries on at, written before it runs."""
        self.progress["next"] = {"step": step, "candidate": candidate}
        self.save()

    # --- ends ---
    def line(self, **fields):
        return {"steps": self.steps, **fields}

    def moves(self):
        """The flags of a Stable move, carried into every command the walk prints."""
        return ([*(["--promote", self.promote] if self.promote else []), *(["--e2e", self.e2e] if self.e2e else []),
                 *(["--back"] if self.back else []), *(["--sha", self.sha] if self.sha else [])])

    def again(self, step, why, candidate=None):
        self.mark(step, candidate)
        cmd = [SELF_CMD, "--run", self.run, "--folder", self.folder, *(["--channel", self.channel] if self.channel else []),
               *self.moves()]
        return self.line(outcome="again", why=why, command=shlex.join(cmd))

    def call_again(self, extra=""):
        ch = f" --channel {self.channel}" if self.channel else ""
        mv = (" " + shlex.join(self.moves())) if self.moves() else ""
        return f"`{SELF_CMD} --run {self.run} --folder {shlex.quote(self.folder)}{ch}{mv}{extra}`"

    def agent(self, at, line, do, then=None, step=None, candidate=None):
        """The agent's turn. `step`: where the next call carries on (else from what the state says)."""
        if step:
            self.progress["next"] = {"step": step, "candidate": candidate}
        self.save()
        then = then or f"then call {self.call_again()} again, which carries on from where it stopped"
        return self.line(outcome="agent", at=at, line=line, do=do, then=then)

    def to_finish(self):
        return dict(step="finish", then=f"then call {self.call_again(' --from finish')}")

    def over_budget(self):
        return self.now() - self.began > BUDGET_S

    # --- the walk ---
    def ended(self):
        """How the run's finish ended (held, installed, …): kept as `ended` since that field came; a record saved
        before it (the old code's) has it only as its done line's last finish step, [finish, ok, outcome]."""
        if self.progress.get("ended"):
            return self.progress["ended"]
        steps = (self.progress.get("done") or {}).get("steps") or []
        last = [s for s in steps if isinstance(s, list) and len(s) == 3 and s[0] == "finish"]
        return last[-1][2] if last else None

    def waited(self):
        """Whether the run ended `nothing` because another run held the lease: kept as `waited` (its holder and the
        preflight's words); a record the old code saved has only its done line's preflight step, [preflight, False,
        nothing], which only a lease held elsewhere gives."""
        if self.progress.get("waited"):
            return True
        return ["preflight", False, "nothing"] in ((self.progress.get("done") or {}).get("steps") or [])

    def go(self, start=None):
        if self.progress.get("done"):
            if start is None and (self.ended() == "held" or self.waited()):
                # a run that ended held, started again (the developer's yes given since): it begins again, so its
                # settle takes the yes; `--from finish` still gives the same line (review, round 1). So does one that
                # ended nothing while another run held the lease: its preflight asks again (feedback 469506a1a0)
                self.progress = {"run": self.run, "items": [], "device": [], "told_for": []}
            else:
                return self.progress["done"]    # the run ended: its completion line again, never a second finish
        nxt = start or (self.progress.pop("next", None) or {})
        step, cand = nxt.get("step"), nxt.get("candidate")
        if step == "finish":
            return self.finish()
        if step == "settle":
            return self.settle()
        if step == "back":
            return self.back_step()
        if step == "feedback":
            return self.feedback(cand)
        if step in ("install", "health", "rollback", "issues"):
            return self.from_step(step, cand)
        return self.begin()

    def begin(self):
        moving = self.promote or self.back      # a Stable move installs no merge: nothing waits in pending
        pre = self.sync("preflight", *([] if moving else ["--pending", self.pending_title()]))
        if not pre.get("ok"):
            if pre.get("outcome") in ("nothing", "broken"):
                if pre.get("outcome") == "nothing":
                    # another run holds the lease: which one and why, for the done line and a later call's restart
                    self.progress["waited"] = {"run": pre.get("holder"), "why": pre.get("why")}
                return self.finish()        # the merge waits for the lease's owner (or the person): ends --nothing
            return self.agent("1. Preflight", pre, f"{SKILL}'s Calling tools/pipeline table, for its outcome")
        resume, resuming = pre.get("resume"), pre.get("resuming") or {}
        if resume:
            if resuming.get("path") == promote.BACK and resume == "rolling-back" and self.back:
                return self.back_step()
            if resuming.get("path") == promote.PATH and resume == "settled" and self.promote:
                return self.from_step("install", resuming.get("candidate"))
            if resuming.get("path") not in (merged.PATH, promote.PATH):
                return self.agent("1. Preflight", pre, f"resume the {resuming.get('path') or 'earlier'} run as "
                                  f"{SKILL}'s step 1 table says (a release sync's own run)")
            cand = resuming.get("candidate")
            if resume == "settled":
                return self.settle()
            if resume in ("installing", "installed", "rolling-back"):
                return self.from_step({"installing": "install", "installed": "health",
                                       "rolling-back": "rollback"}[resume], cand)
            return self.agent("1. Preflight", pre, f"resume phase {resume} as {SKILL}'s step 1 table says")
        untold = self.healthy_untold()
        if untold:
            return self.from_step("issues", untold)     # this run's healthy install, cut off before step 7.1
        base = self.sync("baseline")
        if not base.get("ok"):
            if base.get("outcome") == "held":
                return self.agent("2. Decide (baseline)", base, f"{SKILL}'s Held, \"Before a release is selected\"",
                                  **self.to_finish())
            return self.agent("2. Decide (baseline)", base, f"{SKILL}'s Calling tools/pipeline table")
        if self.back:
            return self.back_step()
        return self.settle()

    def back_step(self):
        """Stable back to the install before its last promote (tools/pipeline back), then finish."""
        out = self.sync("back")
        if out.get("outcome") == "wait":
            return self.again("back", out.get("why"))
        if out.get("ok") or out.get("outcome") in ("unknown", "broken"):
            return self.finish()
        held = out.get("outcome") == "held"
        return self.agent("Moving Stable (back)", out, f"{SKILL}'s Moving Stable, and Calling tools/pipeline table",
                          **(self.to_finish() if held else {}))

    def healthy_untold(self):
        """This run's install that health passed but the walk never told (a call cut off after health), or None."""
        try:
            with state.locked(state.Paths(self.root, channel=self.channel)) as st:
                cand, phase, run = st.get("candidate"), st.get("phase"), (st.get("run") or {})
        except Exception:  # noqa: BLE001  (unreadable: preflight would have refused)
            return None
        if (phase == "healthy" and run.get("key") == self.run and run.get("path") in (merged.PATH, promote.PATH)
                and cand and cand not in self.progress.get("told_for", [])):
            return cand
        return None

    def settle(self):
        if self.promote:
            out = self.sync("promote", self.promote, *(["--e2e", self.e2e] if self.e2e else []))
        else:
            out = self.sync("settle", *(["--sha", self.sha] if self.sha else []))
        if not out.get("ok"):
            held = out.get("outcome") == "held"
            at = "Moving Stable (promote)" if self.promote else "Install merged, step 3 (settle)"
            return self.agent(at, out, f"{SKILL}'s Calling tools/pipeline table" +
                              (" and Moving Stable" if self.promote or out.get("gate") == "developer-yes" else ""),
                              **(self.to_finish() if held else {}))
        if out.get("path") not in (merged.PATH, promote.PATH):
            return self.finish()            # nothing, or skip: step 7
        cand = out["candidate"]
        self.progress["base_before"] = out.get("baseline")
        if out.get("rehearse"):
            return self.agent("Install merged, step 4 (rehearse)", out,
                              f"the tip changed the pipeline's own code: in this worktree `git checkout --detach "
                              f"{cand}`, then `tools/rehearse {cand} --own-code` in the background (it takes "
                              "minutes; read its last line), then `git checkout -`. FAIL: hold it as Install merged "
                              "says (--blocker main-rehearsal)",
                              then=f"PASS: call {self.call_again()} again; FAIL, once held: "
                                   f"{self.call_again(' --from finish')}")
        return self.from_step("install", cand)

    def from_step(self, step, cand):
        if not cand or not SHA.fullmatch(cand):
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
                                  "main-<the gate it names>, --head the candidate)", **self.to_finish())
            else:
                return self.agent("6. Install", out, f"{SKILL}'s Calling tools/pipeline table")
        if step == "health":
            if self.over_budget():
                return self.again("health", "the install went in; its health check comes in the next call", cand)
            out = self.sync("health", cand)
            if out.get("ok"):
                step = "issues"
                self.mark("issues", cand)   # before anything else: a cut-off call carries on at step 7.1
            elif out.get("outcome") == "rollback":
                step = "rollback"
            elif out.get("outcome") == "wait":
                return self.again("health", out.get("why"), cand)
            elif out.get("outcome") in ("unknown", "broken"):
                return self.finish()
            else:
                return self.agent("6. Install (health)", out, f"{SKILL}'s Calling tools/pipeline table")
        if step == "rollback":
            out = self.sync("rollback")
            if out.get("outcome") == "wait":
                return self.again("rollback", out.get("why"), cand)
            if out.get("ok"):
                return self.agent("6. Install (rolled back)", out,
                                  f"comment its `report` (after public-check) on the open `pipeline` issue, or open "
                                  f"one ({SKILL}'s step 6.3)", **self.to_finish())
            if out.get("outcome") in ("unknown", "broken", "held"):
                return self.finish()    # held: a first rollback that can't see the failed release stopped (its words)
            return self.agent("6. Install (rollback)", out, f"{SKILL}'s Calling tools/pipeline table")
        if step == "issues":
            return self.issues(cand)
        return self.finish()

    def issues(self, cand):
        """Step 7.1's issues pass, the agent's part of it included, before either Feedback step. A channel's install
        skips it (channel.reports_to_stable): "Live since", Triage's closes and the device checks say what Stable has,
        and Stable's issues wait until Stable receives the fix."""
        if self.channel and not channel.reports_to_stable(self.channel):
            return self.feedback(cand)
        if self.over_budget():
            return self.again("issues", "the install is healthy; the issues step comes in the next call", cand)
        out = self.sync("issues", cand)
        if out.get("outcome") == "wait":
            return self.again("issues", out.get("why"), cand)
        if not out.get("ok"):
            return self.agent("7. Finish (issues)", out, f"{SKILL}'s step 7.1 and its Calling tools/pipeline table: do "
                              "what `why` names", then=f"then call {self.call_again()} again: it runs the issues step "
                              "again, which writes only what is still missing", step="issues", candidate=cand)
        for d in out.get("device_checks") or []:
            if isinstance(d, dict) and d.get("check") and d not in self.progress["device"]:
                self.progress["device"].append(d)
        if out.get("unlinked"):
            return self.agent("7. Finish (issues: unlinked)", out,
                              "give each `unlinked` pull request an issue as step 7.1's last point says (fork-patch "
                              "skill, step 1): labelled patch, its body \"What it does: … Try it: …\" from the pull "
                              "request, and the issue's link commented on the pull request",
                              then=f"then call {self.call_again()} again: it carries on with the Feedback steps",
                              step="feedback", candidate=cand)
        return self.feedback(cand)

    def feedback(self, cand):
        """Step 7.1's `tools/found installed` and step 7.2's sweep, then finish. This install's words, once. A
        channel's install tells Stable's Feedback page nothing about what this machine carries and sends Stable's
        Assistant no handoff (channel.reports_to_stable): its words only."""
        self.mark("feedback", cand)
        stable = not self.channel or channel.reports_to_stable(self.channel)
        told = self.found("installed", cand) if stable else {"ok": True}
        if cand not in self.progress["told_for"]:
            self.progress["items"] += self.items_for(self.progress.get("base_before"), cand)
            self.progress["told_for"].append(cand)
        if not told.get("ok"):
            self.progress["feedback_untold"] = True
        if stable:
            self.found("--folder", self.folder)
        self.progress["swept"] = True
        self.mark("finish")
        return self.finish()

    def finish(self):
        if not self.progress.get("swept"):
            if not self.channel or channel.reports_to_stable(self.channel):
                self.found("--folder", self.folder)     # every run, whatever its outcome (step 7.2)
            self.progress["swept"] = True
        says = self.words()
        out = self.sync("finish", *(["--says", says] if says else []))
        if out.get("outcome") == "again":
            self.progress.pop("next", None)
            if self.over_budget():
                return self.again("settle", "merges came in during this install: the next call installs them")
            return self.settle()
        if not out.get("ok"):
            return self.agent("7. Finish", out, f"{SKILL}'s Calling tools/pipeline table", **self.to_finish())
        waited = self.progress.get("waited")
        line = self.line(outcome="done", before=out.get("before") or [], command=out.get("command"),
                         **({"told": out["told"]} if out.get("told") else {}),
                         **({"why": self.waited_words(waited)} if waited else {}))
        self.progress = {"run": self.run, "done": line, "ended": out.get("outcome"),
                         **({"waited": waited} if waited else {})}
        self.save()
        return line

    def waited_words(self, waited):
        """The done line's `why` for a run that found the lease another run's: which run, why it holds it, and that
        this run did nothing and begins again on its next call once that run lets go."""
        why = " ".join(str(waited.get("why") or f"run {waited.get('run') or 'another run'} owns the lease").split())
        return (f"{why[:1].upper()}{why[1:]}: this run did nothing. Once that run ends, call {self.call_again()} "
                "again and this run starts fresh; or run `command` to end it with nothing done.")

    # --- the told summary ---
    def pending_title(self):
        if self.title:
            return self.title
        try:
            return merged.subject(self.repo, release.fetch_main(self.repo)) or "a merged task"
        except Exception:  # noqa: BLE001  (a title is a nicety)
            return "a merged task"

    def space_tasks(self):
        """This space's stored tasks, from Stable's task list file opened read only (state.stable_list, the one
        reader): `shepherdr-task list` saves session notes into the list it reads, and an Insiders run must never write
        to Stable's store. No list, or one that can't be read: []."""
        try:
            _main, data, _slug = state.stable_list(self.folder, home=self.root, env=self.env)
        except Exception:  # noqa: BLE001  (shepherdr_task's Fail among them: the words then name the titles)
            return []
        return [t for t in data.get("tasks") or [] if isinstance(t, dict)]

    def summaries(self):
        """{pull request number: {summary, title}} of the merged tasks, from this space's task list (read only)."""
        if self.tasks is not None:
            return self.tasks
        out = {}
        for t in self.space_tasks():
            n = (t.get("pr") or {}).get("number") if isinstance(t.get("pr"), dict) else None
            if isinstance(n, int) and t.get("merged") and t.get("summary"):
                out[n] = {"summary": " ".join(str(t["summary"]).split()), "title": t.get("title")}
        self.tasks = out
        return out

    def install_before(self, cand):
        """The install before this one (a resumed run never saw settle's baseline): from the state's history."""
        try:
            with state.locked(state.Paths(self.root, channel=self.channel)) as st:
                shas = [i.get("sha") for i in st.get("installs") or [] if i.get("sha") and i.get("sha") != cand]
            return shas[-1] if shas else None
        except Exception:  # noqa: BLE001  (the words then name the tip's merge only)
            return None

    def items_for(self, base, cand):
        """What an install brought, oldest first: {pr, title, summary} for each merge on main's first-parent line."""
        shas = []
        base = base or self.install_before(cand)
        if base and release.is_ancestor(self.repo, base, cand):
            ok, out, _ = release.git(self.repo, "log", "--first-parent", "--format=%H", f"{base}..{cand}")
            shas = list(reversed(out.split())) if ok else []
        sums, items = self.summaries(), []
        for sha in shas or [cand]:
            ok, subj, _ = release.git(self.repo, "log", "-1", "--format=%s", sha)
            m = re.search(r"\(#(\d+)\)\s*$", subj.strip()) if ok else None
            pr = int(m.group(1)) if m else None
            title = merged.name(merged.subject(self.repo, sha))
            got = sums.get(pr)
            got = got if isinstance(got, dict) else {"summary": got}
            if title or got.get("summary"):
                items.append({"pr": pr, "title": merged.name(got.get("title")) if said(got.get("title")) else title,
                              "summary": got.get("summary")})
        return items

    def issue_title(self, n):
        """An issue's title, for a "#n" in a summary (rows 0b1d5e6107): from gh, asked once a run; None when it can't
        be read, and the number stays as it is."""
        known = self.progress.setdefault("issues", {})
        if str(n) not in known:
            if self.issue_titles is not None:
                known[str(n)] = self.issue_titles.get(n)
            else:
                try:
                    r = subprocess.run(["gh", "issue", "view", str(n), "-R", state.REPO, "--json", "title", "-q",
                                        ".title"], capture_output=True, text=True, timeout=20)
                    known[str(n)] = r.stdout.strip() or None if r.returncode == 0 else None
                except (OSError, subprocess.TimeoutExpired):
                    known[str(n)] = None
        return known[str(n)]

    def linked(self, text):
        """A summary with each bare "#n" given its issue's title ("“Install health” (#846)"): AGENTS.md names issues
        by what they are. A title that can't be read, or that carries code, leaves the number as it was."""
        if not text:
            return text

        def one(m):
            t = self.issue_title(int(m[1]))
            return f"“{t}” (#{m[1]})" if said(t) else m[0]
        return ISSUE.sub(one, text)

    def words(self):
        """--says: each merge by its name, then its task's own words, every device check, and SAYS_MAX at most: what
        doesn't fit goes from the end of the list, told by name only, then as a count."""
        items, device = self.progress.get("items") or [], self.progress.get("device") or []
        if not items and not device:
            return None
        checks = {}
        for d in device:
            for n in d.get("prs") or []:
                checks.setdefault(n, []).append(d["check"])

        def told(it):
            title = it.get("title")
            if it.get("pr") in checks:      # never called fixed before a device shows it
                what = f"“{title}” is" if plain(title) else "A fix is"
                return f"{what} in, not seen on a device yet: please check {'; '.join(checks[it['pr']])}."
            # its name, then its task's own summary; its name alone when the summary carries code, plain words when
            # both do
            said = self.linked(it.get("summary"))
            if plain(said):
                return sentence(f"“{title}”: {said}" if plain(title) and not restates(said, title) else said)
            return sentence(title if plain(title) else "One more fix is in")

        def compose(full, named):
            said = items[:full]
            covered = {it.get("pr") for it in said if it.get("pr") in checks}
            out = [f"New on Shepherdr {self.channel.capitalize()}:" if self.channel else "New on your Shepherdr:"] + [told(it) for it in said]
            rest = [it for it in items[full:]]
            titles = [f"“{it.get('title')}”" for it in rest[:named] if plain(it.get("title"))]
            more = len(rest) - len(titles)
            if titles:
                out.append(f"Also: {', '.join(titles)}" + (f", and {more} more." if more else "."))
            elif more:
                out.append(f"And {more} more merge{'s' if more > 1 else ''}.")
            for d in device:
                if not set(d.get("prs") or []) & covered:
                    out.append(f"Not seen on a device yet: please check {d['check']}.")
            if self.progress.get("feedback_untold"):
                out.append("The Feedback page wasn't told.")
            return " ".join(out)

        # every merge in full, then the last ones by name only, while all of them are named
        for full in range(len(items), -1, -1):
            text = compose(full, len(items) - full)
            if len(text) <= SAYS_MAX:
                return text
        # too many to name them all: the first few in full, the rest named while they fit, then counted
        full, named = min(FULL_LEAST, len(items)), len(items)
        text = compose(full, named)
        while len(text) > SAYS_MAX and (named or full):
            if named:
                named -= 1
            else:
                full -= 1
            text = compose(full, named)
        return text if len(text) <= SAYS_MAX else text[:SAYS_MAX - 1].rsplit(" ", 1)[0] + "…"


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog=SELF_CMD, description=__doc__.split("\n\n")[0])
    ap.add_argument("--run", required=True, help="this run's task key")
    ap.add_argument("--folder", required=True, help="the space folder")
    ap.add_argument("--title", help="the merged task's title, from Set off by (preflight --pending's)")
    ap.add_argument("--repo", default=".", help="the run's worktree (default: here)")
    ap.add_argument("--from", dest="start", choices=("finish",), help="carry on at finish (after the agent's part)")
    ap.add_argument("--channel", choices=state.CHANNELS, help="install that channel (insiders) instead of Stable")
    ap.add_argument("--promote", metavar="INSIDERS_TAG", help="Stable moves up to that Insiders install tag (#848)")
    ap.add_argument("--e2e", help="--promote's end-to-end run: its out folder (report.json) on the tag's commit")
    ap.add_argument("--back", action="store_true", help="Stable back to the install before its last promote")
    ap.add_argument("--sha", help="the exact commit on main this run installs, not main's tip (the one-time \"Move "
                                  "Stable up to main\", whose brief names it; the developer's yes names the same)")
    ap.add_argument("--root", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if (a.promote or a.back) and a.channel:
        ap.error("--promote and --back move Stable: no --channel")
    if a.promote and a.back:
        ap.error("--promote or --back, not both")
    if a.sha and (a.promote or a.back):
        ap.error("--sha pins an install of main: not with --promote or --back")
    w = Walk(a.run, a.folder, a.repo, root=a.root, title=a.title, channel=a.channel, promote=a.promote, e2e=a.e2e,
             back=a.back, sha=a.sha)
    try:
        out = w.go({"step": a.start} if a.start else None)
    except Exception as e:  # noqa: BLE001  (an error is the agent's to look at, never a silent end)
        out = w.agent("the script", {"error": f"{type(e).__name__}: {e}"},
                      f"walk {SKILL}'s Install merged by hand from where preflight says")
    print(json.dumps(out))
    return 0 if out.get("outcome") == "done" else 1
