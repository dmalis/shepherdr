#!/usr/bin/env python3
"""The e2e run (dmalis/shepherdr#730): the whole task life, Assistant -> worker -> reviewer -> merge, in six setups.

    python3 fork/e2e/run.py [all | <setup> ...] [--out <folder>] [--keep]

It starts a throwaway real service and core of its own (test/throwaway.py), resets the private scratch repo
(scratch_repo.py), and for each setup: clones the repo into a uniquely named folder, sets that repo's switches in the
throwaway settings file, adds the clone as a space, and plays the person to its Assistant only through the service's API
(person.py): it sends the setup's words, answers the Assistant's question cards (the recommended choice, else the
first), and accepts a Ready task where the setup says the person would. The one thing it does in a terminal is answer a
folder-trust prompt, and only on its own throwaway session (AGENTS.md); each one is recorded as a by-hand step.

It writes <out>/report.json and <out>/report.md (setups.py judges each setup), then removes every folder, clone and
worktree it made, ends its service and core, and closes any pull request it left open. Nothing reads plan usage or an
agent's sign-in; a setup's unavailable Codex is a stand-in on the throwaway's PATH only (wrappers.py)."""
import argparse
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
TREE = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(TREE, "test")]

import observe  # noqa: E402
import report  # noqa: E402
import setups  # noqa: E402
import wrappers  # noqa: E402
from person import Person  # noqa: E402
from scratch_repo import Scratch  # noqa: E402

POLL_S = 10
SETUP_LIMIT_S = 40 * 60      # a setup that hasn't ended by then ends as stuck
STUCK_S = 15 * 60            # nothing changed this long: stuck
PERSON_WAIT_S = 3 * 60       # a wait on the person in a setup whose person doesn't act: seen once it lasts this long
AFTER_LAND_S = 60            # after the merge: the landing record and the hand-in's last words
READY_IDLE_S = 90            # Ready this long, unmerged and not waiting on GitHub: it waits on the person's Accept
TODO_NUDGE_S = 120        # a task left todo (added, never started) this long: the person asks to start it
NUDGE = "Is it running? Please start it now."

EVERYWHERE = {"coordinator": {"agent": "claude", "model": "sonnet"},
              "worker": {"agent": "claude", "model": "haiku"},
              "reviewer": {"agent": "codex", "model": "gpt-6-luna", "effort": "low"},
              "agents": {"feedback": False}}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def red_hold_built():
    """Whether slice 3a (a ready task waits while its base is red) is in this tree: its words in the merge holds
    (Triage's own "starts nothing while main is red" is another thing)."""
    for name in ("merge_guard.py", "landing.py", "merge_wait.py"):
        p = os.path.join(TREE, "mods", "tasks", "bin", "shepherdr_task", name)
        if os.path.exists(p):
            with open(p) as f:
                if re.search(r"main is red|base is red|red_base|base_red", f.read()):
                    return True
    return False


class Run:
    def __init__(self, picked, out, keep=False):
        import throwaway
        self.picked, self.out, self.keep = picked, out, keep
        self.svc = throwaway.Service(tree=TREE, jobs=False)
        self.repo = Scratch()
        self.work = tempfile.mkdtemp(prefix="e2e-clones-")
        self.stamp = time.strftime("%m%d%H%M")
        self.notes = []          # run-wide findings: {what, evidence}
        self.results = []
        self.settings = {"everywhere": dict(EVERYWHERE), "repos": {}}

    # ---- the throwaway -----------------------------------------------------------------------------------------
    def task(self, folder, *args, timeout=120):
        r = subprocess.run([os.path.join(self.svc.bin, "shepherdr-task"), *args], cwd=folder, env=self.svc.env(),
                           capture_output=True, text=True, timeout=timeout)
        return r

    def tasks(self, folder):
        r = self.task(folder, "list", "--json", "--folder", folder)
        try:
            return json.loads(r.stdout).get("tasks") or []
        except ValueError:
            return []

    def raw(self, folder, ref):
        """The task as the store keeps it (review slots, asks, landing): the folder's list (one setup, one clone),
        its id the ref's number (EEHO-1 -> "1")."""
        tid = str(ref).rsplit("-", 1)[-1]
        for p in glob.glob(os.path.join(self.svc.store, "*.json")):
            if not os.path.basename(p).endswith(os.path.basename(folder) + ".json"):
                continue
            try:
                with open(p) as f:
                    d = json.load(f)
            except (OSError, ValueError):
                continue
            for t in (d.get("tasks") if isinstance(d, dict) else None) or []:
                if isinstance(t, dict) and str(t.get("id")) == tid:
                    return t
        return {}

    def terminals(self):
        r = self.svc.hc("ls", "--json")
        try:
            return json.loads(r.stdout).get("terminals") or []
        except ValueError:
            return []

    def screen(self, addr):
        return self.svc.hc("read", addr, "--lines", "0").stdout

    def snapshot(self):
        r = subprocess.run(["bun", os.path.join(HERE, "snapshot.ts"), str(self.svc.port), self.svc.token_file()],
                           cwd=TREE, capture_output=True, text=True, timeout=40)
        try:
            return json.loads(r.stdout)
        except ValueError:
            return {}

    def write_settings(self):
        with open(self.svc.settings, "w") as f:
            json.dump(self.settings, f, indent=1)

    def tick(self):
        """The scheduler's task pass, when the service runs none (its jobs are off)."""
        if not any(t.get("address") == "shepherdr-automations" and t.get("state") == "live" for t in self.terminals()):
            self.task(self.work, "tick", "--json", timeout=180)

    # ---- one setup -----------------------------------------------------------------------------------------------
    def run_setup(self, setup):
        o = observe.Observed(setup)
        log(f"== {setup['name']}: {setup['expect']}")
        if setup["name"] == "main-breaks" and not red_hold_built():
            o.not_run = ("not run: slice 3a (a ready task waits while main is red) isn't on main yet, so there is no "
                         "hold to see")
            o.result = setups.BY_NAME[setup["name"]]["judge"](o)
            return o
        folder = os.path.join(self.work, f"e2e-{self.stamp}-{setup['name']}")
        self.repo.clone(folder)
        o.folder = os.path.basename(folder)
        rv = dict(EVERYWHERE["reviewer"])
        if setup.get("reviewers"):
            rv = {"agent": "claude", "model": "haiku", "agents": list(setup["reviewers"])}
        self.reviewer_agent = rv.get("agent")
        self.settings["repos"][folder] = {"tasks": setups.switches(setup), "reviewer": rv}
        self.write_settings()
        if setup.get("missing") == "codex":
            wrappers.codex_missing(self.svc.bin, True)
        try:
            return self._drive(setup, o, folder)
        finally:
            wrappers.codex_missing(self.svc.bin, False)

    def _drive(self, setup, o, folder):
        added = self.person.add_space(folder)
        place = added.get("place") if isinstance(added, dict) else None
        space = place.get("id") if isinstance(place, dict) else place
        if isinstance(added, dict) and added.get("warning"):
            o.problem("the space was added with a warning", str(added["warning"])[:300])
        if not space:
            o.problem("the space wasn't added", json.dumps(added)[:300])
            o.result = (False, "the space couldn't be added")
            return o
        o.event(f"space added for {os.path.basename(folder)}", "person")
        chat = f"p:{space}"
        if setup["name"] == "main-breaks":
            self.break_main(o)
        started = time.time()
        rec = self.person.send(chat, setup["words"])   # the space's first message starts its Assistant
        o.sends.append({"cid": rec["cid"], "answer": rec["answer"], "text": setup["words"]})
        o.event("the person asked: " + setup["words"], "person")
        assistant = self.wait_assistant(o, space)
        if not assistant:
            o.result = (False, "the space's Assistant never started")
            return o
        last_change, last_sig, waited_since, prev, landed_at = time.time(), None, None, None, None
        seen_screens, task_asks, todo_since, nudged, person_wait = {}, set(), None, False, None
        ready_since = None
        while True:
            now = time.time()
            self.person.watch(assistant)
            self.tick()
            self.trust_prompts(o)
            self.answer_cards(o, assistant)
            t = self.find_task(folder, started)
            if t and not o.task:
                o.task, o.key = t.get("ref"), t.get("key")
                o.event(f"task {o.task} added: {t.get('title')}", "assistant")
            raw = self.raw(folder, o.task) if o.task else {}
            if t:
                for line in observe.changes(prev, t):
                    o.event(line)
                o.last_state, o.last_status = t.get("state"), t.get("status_text")
                self.read_review(o, raw)
                a = raw.get("ask")   # the worker's open typed ask (news.ask_line): one at a time
                if isinstance(a, dict) and a.get("id") and a.get("id") not in task_asks:
                    task_asks.add(a["id"])
                    text = str(a.get("q") or "")
                    fp = observe.fingerprint(text)
                    again = any(q.get("fp") == fp for q in o.questions)
                    o.questions.append({"at": o.at(), "text": text[:400], "by": "worker", "to": "assistant", "fp": fp,
                                        "repeated": again, "before_task": False, "id": a["id"]})
                    o.event(f"the worker asked{' again' if again else ''}: {text[:160]}", "worker")
                for q in o.questions:
                    if q.get("id") and not q.get("answer") and (not a or a.get("id") != q["id"]):
                        q["answer"] = "answered (the ask closed)"
                # the card's why for a Ready task's hold (the service's waitsWhy) lives only in the store
                waits, why = observe.waits_on_person({**t, "waits_why": raw.get("waits_why")})
                ready_since = (ready_since or now) if t.get("state") == "ready" else None
                if not waits and ready_since and now - ready_since > READY_IDLE_S and not raw.get("merged") \
                        and not observe.WAITS_ON_GITHUB.search(str(t.get("status_text") or "")):
                    # a plain Ready card that nothing merges: only the person's Accept moves it on
                    waits, why = True, f"Ready, not merging on its own ({t.get('status_text') or 'Ready'})"
                if waits:
                    if not waited_since:
                        waited_since = now
                        o.waited_for_person, o.wait_reason = True, why
                        person_wait = {"from": o.at(), "on": "person", "why": why}
                        o.waits.append(person_wait)
                        o.event(f"waits for the person: {why}")
                    if setup.get("accept") and not o.accepted and t.get("state") == "ready":
                        self.accept(o, t)  # a person accepts a Ready card; any other wait is the Assistant's
                elif waited_since:
                    person_wait["to"] = o.at()
                    waited_since = None
                if (raw.get("merged") or t.get("merged")) and not landed_at:
                    landed_at = now
                    o.merged_at = o.at()
                    o.landing = raw.get("landing") or raw.get("landing_record")
                    o.event(f"landed (merged in {int(o.merged_at)} s)", "shepherdr")
                if setup["name"] == "main-breaks":
                    self.watch_red(o, t, raw)
                # a task the Assistant added and never started waits under Up next for good: the person would ask
                if t.get("state") == "todo":
                    todo_since = todo_since or now
                    if now - todo_since > TODO_NUDGE_S and not nudged:
                        nudged = True
                        o.problem("the Assistant added the task but didn't start it",
                                  f"{o.task} stayed todo (Up next) for {int(now - todo_since)} s after the Assistant's "
                                  "turn ended, while its reply said its worker would do it")
                        rec = self.person.send(chat, NUDGE)
                        o.sends.append({"cid": rec["cid"], "answer": rec["answer"], "text": NUDGE})
                        o.person_actions.append({"at": o.at(), "what": f"asked again: \"{NUDGE}\""})
                        o.event(f"the person asked again: {NUDGE}", "person")
                else:
                    todo_since = None
                prev = t
            sig = json.dumps([t and {k: t.get(k) for k in ("state", "status_text", "needs", "why")},
                              [(x.get("address"), x.get("status")) for x in self.terminals()],
                              len(o.questions), len(o.events)], default=str)
            if sig != last_sig:
                last_sig, last_change = sig, now
            self.blocked_screens(o, seen_screens)
            # ---- the end of the setup ----
            if landed_at and now - landed_at > AFTER_LAND_S:
                break
            if waited_since and not setup.get("accept") and now - waited_since > PERSON_WAIT_S:
                o.ended_visibly = True
                o.event(f"ended on a visible wait for the person after {int(now - waited_since)} s")
                break
            if now - last_change > STUCK_S:
                o.stuck = f"nothing changed for {int(now - last_change)} s (last state {o.last_state}: {o.last_status})"
                o.stalls.append({"at": o.at(), "for_s": int(now - last_change), "state": o.last_state})
                o.event("stuck: " + o.stuck)
                break
            if now - started > SETUP_LIMIT_S:
                o.stuck = f"it hadn't ended after {SETUP_LIMIT_S // 60} minutes (last state {o.last_state}: {o.last_status})"
                o.event("limit: " + o.stuck)
                break
            if now - last_change > observe.STALL_S and not any(s.get("open") for s in o.stalls):
                o.stalls.append({"at": o.at(), "for_s": int(now - last_change), "state": o.last_state, "open": True})
            time.sleep(POLL_S)
        self.finish_setup(o, setup, folder, chat)
        return o

    # ---- what the driver does as the person, or by hand ----------------------------------------------------------
    def wait_assistant(self, o, space, wait=180):
        """The space's Assistant (its first message starts it: actions.ts startFresh), once it runs."""
        until = time.time() + wait
        while time.time() < until:
            self.trust_prompts(o)
            r = self.svc.hc("ls", "--json", "--label", f"shepherdr.coordinator.space={space}")
            try:
                rows = json.loads(r.stdout).get("terminals") or []
            except ValueError:
                rows = []
            for x in rows:
                if x.get("state") == "live" and not observe.trust_prompt(self.screen(x["address"])):
                    o.event(f"the Assistant runs ({x['address']})")
                    return x["address"]
            time.sleep(3)
        o.problem("the space's Assistant didn't start within 3 minutes")
        return None

    def live_agents(self):
        return [x for x in self.terminals() if x.get("state") == "live" and x.get("agent") not in (None, "zsh", "bash", "sh")]

    def trust_prompts(self, o):
        for x in self.live_agents():
            if x.get("status") == "working":
                continue
            keys = observe.trust_prompt(self.screen(x["address"]))
            if keys:
                self.svc.hc("keys", x["address"], *keys)
                what = f"answered a folder-trust prompt in {x['address']} ({x.get('agent')}, {x.get('template') or ''})"
                o.by_hand.append({"at": o.at(), "what": what, "cwd": os.path.basename(x.get("cwd") or "")})
                o.event(what, "driver")

    def answer_cards(self, o, assistant):
        """The Assistant's question cards (its hook's requests for a chat open on a page): the person's answer is the
        recommended choice, else the first. A permission card is never answered (it stays the person's)."""
        d = os.path.join(self.svc.app, "data", "chat-asks")
        for p in sorted(glob.glob(os.path.join(d, "req", "*.json"))):
            qid = os.path.basename(p)[:-5]
            if qid in self.answered or os.path.exists(os.path.join(d, "end", qid)) or \
                    os.path.exists(os.path.join(d, "ans", qid)):
                continue
            try:
                with open(p) as f:
                    req = json.load(f)
            except (OSError, ValueError):
                continue
            self.answered.add(qid)
            text, opts = observe.ask_text(req), observe.ask_options(req)
            fp = observe.fingerprint(text)
            again = any(q.get("fp") == fp for q in o.questions)
            q = {"at": o.at(), "text": text[:400], "by": "assistant", "to": "person", "fp": fp, "repeated": again,
                 "before_task": not o.task, "options": opts}
            if not opts:
                q["answer"] = "(not answered: a permission card stays the person's)"
                o.problem("a permission card came to the person", text[:200])
            else:
                how = observe.card_answer(text, opts)
                pick = how["other"] if "other" in how else opts[how["choice"]]
                if "other" in how:
                    o.problem("the Assistant offered to press keys in an agent's trust screen",
                              f"its card: {text[:160]} -> options {opts}")
                r = self.person.answer(qid, **how)
                q["answer"] = pick
                o.person_actions.append({"at": o.at(), "what": f"answered \"{text[:80]}\" with \"{pick}\""})
                if not r.get("ok", True) or r.get("error"):
                    o.problem("the person's answer was refused", json.dumps(r)[:200])
            o.questions.append(q)
            o.event(f"asked the person{' again' if again else ''}: {text[:160]} -> {q['answer']}", "assistant")

    def accept(self, o, t):
        tid = self.task_id(o.task)
        r = self.person.accept(tid or o.task, None)
        o.person_actions.append({"at": o.at(), "what": "Accept"})
        o.event(f"the person accepted: {json.dumps(r)[:160]}", "person")
        if r.get("error") or r.get("ok") is False:
            o.problem("the person's Accept was refused", json.dumps(r)[:300])
        else:
            o.accepted = True

    def task_id(self, ref):
        tasks = self.snapshot().get("tasks") or []
        rows = tasks.values() if isinstance(tasks, dict) else tasks
        for x in rows:
            if isinstance(x, dict) and ref in (x.get("ref"), x.get("key")):
                return x.get("id")
        return None

    def blocked_screens(self, o, seen):
        """A terminal blocked on anything but a trust prompt: a wait on the person, in the timeline once, closed when
        it's no longer blocked. seen: {(address, fingerprint): its wait}."""
        blocked = set()
        for x in self.terminals():
            if x.get("status") != "blocked" and not (x.get("agent") == "claude-code" and x.get("status") == "done"):
                continue
            s = self.screen(x["address"])
            if x.get("status") != "blocked" and not observe.menu_open(s):
                continue   # an idle Claude Code at its prompt; a menu of its own (hc still says done) blocks it
            if observe.trust_prompt(s):
                continue
            head = observe.blocked_head(s)
            key = (x["address"], observe.fingerprint(head))
            blocked.add(key)
            if key not in seen:
                seen[key] = {"from": o.at(), "on": "person", "why": f"{x['address']} blocked on its screen: {head}"}
                o.waits.append(seen[key])
                o.event(f"{x['address']} is blocked on its screen: {head}")
        for key, w in seen.items():
            if key not in blocked and "to" not in w:
                w["to"] = o.at()

    def find_task(self, folder, since):
        for t in self.tasks(folder):
            created = t.get("created") or 0
            if created / (1000 if created > 1e11 else 1) >= since - 5:
                return t
        return None

    def read_review(self, o, raw):
        slots = []
        for rnd in [raw.get("review_round")] + list(raw.get("reviews") or []):
            if not isinstance(rnd, dict):
                continue
            for s in rnd.get("slots") or []:
                if isinstance(s, dict):
                    slots.append({"agent": s.get("agent"), "outcome": s.get("outcome") or s.get("state")})
            if not rnd.get("slots") and rnd.get("verdict"):
                # one reviewer: the round is its report, with no slots
                slots.append({"agent": rnd.get("agent") or self.reviewer_agent or rnd.get("by"),
                              "outcome": rnd["verdict"], "round": rnd.get("round")})
        for agent, h in (raw.get("review_held") or {}).items():
            if isinstance(h, dict) and not any(s["agent"] == agent for s in slots):
                slots.append({"agent": agent, "outcome": h.get("state")})
        if slots:
            o.slots = slots
        if raw.get("reviews") or any(s["outcome"] in ("passed", "must_fix") for s in slots):
            if not o.reviewed:
                o.event("a review round was recorded")
            o.reviewed = True

    # ---- setup 6 ------------------------------------------------------------------------------------------------
    def break_main(self, o):
        test = self.repo.file_on_main("test_calc.py") or ""
        broken = test + "\n\nclass Broken(unittest.TestCase):\n    def test_main_is_red(self):\n        self.fail('main made red by the e2e run')\n"
        sha = self.repo.push_main_change("Make main red for the e2e run", {"test_calc.py": broken})
        o.red_sha, o.red_fixed = sha, False
        o.event(f"main made red ({sha[:8]})", "driver")

    def watch_red(self, o, t, raw):
        text = " ".join(str(x) for x in (t.get("status_text"), t.get("why"), t.get("needs")) if x).lower()
        if "red" in text and t.get("state") == "ready" and not o.held_for_red:
            o.held_for_red = True
            o.event("held: " + text[:160])
        if (raw.get("merged") or t.get("merged")) and o.red_sha and not o.red_fixed:
            o.merged_on_red = True
        if o.held_for_red and not o.red_fixed:
            test = self.repo.file_on_main("test_calc.py") or ""
            fixed = test.split("\n\nclass Broken(")[0] + "\n"
            self.repo.push_main_change("Make main green again", {"test_calc.py": fixed})
            o.red_fixed = True
            o.event("main made green again", "driver")

    # ---- after a setup --------------------------------------------------------------------------------------------
    def finish_setup(self, o, setup, folder, chat):
        for s in o.sends:
            s["state"] = self.person.send_state(s["cid"])
        msgs = (self.person.chat(chat) or {}).get("messages") or []
        o.chat = [{"who": m.get("who"), "at": m.get("at"), "text": (m.get("text") or "")[:600]} for m in msgs][::-1]
        if o.task:
            tid = self.task_id(o.task)
            ev = self.person.action({"type": "evidence", "task": tid}) if tid else {}
            o.evidence = ev
            o.unproven = observe.unproven_lines(ev)
            raw = self.raw(folder, o.task)
            o.raw = {k: raw.get(k) for k in ("state", "merged", "landing", "landing_v", "brief_review", "brief_landing",
                                              "review_reviewers", "review_held", "reviews", "review_round", "needs",
                                              "why", "status", "pr", "override_asks", "asks", "summary") if k in raw}
            if not o.merged_at:
                self.stop_task(o, tid)
        o.result = setups.BY_NAME[setup["name"]]["judge"](o)
        log(f"-- {setup['name']}: {'PASS' if o.result[0] else 'not run' if o.result[0] is None else 'FAIL'}: {o.result[1]}")

    def stop_task(self, o, tid):
        """A task that didn't land: its agents are ended (Close, as its row menu does) so it costs nothing more."""
        if tid:
            r = self.person.action({"type": "close", "chat": f"{tid}/worker"})
            o.event(f"the run closed the task: {json.dumps(r)[:120]}", "driver")

    # ---- the whole run --------------------------------------------------------------------------------------------
    def go(self):
        os.makedirs(self.out, exist_ok=True)
        log("scratch repo:", self.repo.ensure())
        why = self.repo.require_check()
        if why:
            self.notes.append({"what": "main can't require the project's check on the scratch repo", "evidence": why})
            log("no required check:", why)
        self.write_settings()
        with self.svc:
            self.person = Person(self.svc.port, self.svc.token_file(), self.svc.app)
            self.answered = set()
            log(f"throwaway service on 127.0.0.1:{self.svc.port}, session {self.svc.session}")
            for setup in self.picked:
                try:
                    o = self.run_setup(setup)
                except Exception as e:  # one setup's crash is its result, the next one still runs
                    o = observe.Observed(setup)
                    o.result = (False, f"the run itself failed: {type(e).__name__}: {e}")
                    log("setup crashed:", e)
                    traceback.print_exc()
                self.results.append(o)
                report.write(self.out, self.results, self.notes, self.repo.slug)
        self.repo.close_open_prs()
        report.write(self.out, self.results, self.notes, self.repo.slug)

    def cleanup(self):
        if not self.keep:
            shutil.rmtree(self.work, True)
            # the clones' task worktrees, under the account's worktrees folder by the clone's unique name
            wt = os.path.join(os.path.expanduser("~"), ".local", "share", "shepherdr", "worktrees")
            for p in glob.glob(os.path.join(wt, f"e2e-{self.stamp}-*")):
                shutil.rmtree(p, True)


def main(argv=None):
    p = argparse.ArgumentParser(prog="run.py", description=__doc__.split("\n\n")[0])
    p.add_argument("setups", nargs="*", default=["all"], help="all, or setup names: " + ", ".join(setups.BY_NAME))
    p.add_argument("--out", default=os.path.join(HERE, "out", time.strftime("%Y%m%d-%H%M")), help="the report's folder")
    p.add_argument("--keep", action="store_true", help="keep the clones (the throwaway service always goes)")
    a = p.parse_args(argv)
    picked = setups.pick(a.setups)

    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    r = Run(picked, os.path.abspath(a.out), a.keep)
    try:
        r.go()
    finally:
        r.cleanup()
    log("report:", os.path.join(r.out, "report.md"))
    return 0 if all(o.result and o.result[0] is not False for o in r.results) else 1


if __name__ == "__main__":
    sys.exit(main())
