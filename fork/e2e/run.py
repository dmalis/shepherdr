#!/usr/bin/env python3
"""The e2e run (dmalis/shepherdr#730): the whole task life, Assistant -> worker -> reviewer -> merge, in six setups.

    python3 fork/e2e/run.py [all | <setup> ...] [--out <folder>] [--keep]

It starts a throwaway real service and core of its own (test/throwaway.py), resets the private scratch repo
(scratch_repo.py), and for each setup: clones the repo into a uniquely named folder, sets that repo's switches in the
throwaway settings file, adds the clone as a space, and plays the person to its Assistant only through the service's API
(person.py): it sends the setup's words, answers the Assistant's question cards (the recommended choice, else the
first), and accepts a Ready task where the setup says the person would. It answers no prompt of any agent, by key or
by word (trust, permission, sign-in, a model's, a menu): a run that meets one stops there as "stopped on a prompt",
never a pass (README.md).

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
PROMPT_CARD_S = 30           # after a stop on a prompt: how long the task card gets to show it under Needs you
AFTER_LAND_S = 60            # after the merge: the landing record and the hand-in's last words
READY_IDLE_S = 90            # Ready this long, unmerged and not waiting on GitHub: it waits on the person's Accept
EVIDENCE_EVERY_S = 30        # the hand-in is read while the task is live (after the merge the API has none)
TODO_NUDGE_S = 120        # a task left todo (added, never started) this long: the person asks to start it
NUDGE = "Is it running? Please start it now."

# The one folder for test projects (the notes app's clones and this runner's clones). The developer trusts it once in
# Claude Code's and Codex's own configuration (README, "The developer's step"); the runner never trusts anything.
TEST_FOLDER = os.environ.get("SHEPHERDR_TEST_FOLDER") or os.path.join(os.path.expanduser("~"), "development", "shepherdr-test")


def clones_folder():
    """A new folder for one run's clones, under TEST_FOLDER/e2e (made if missing)."""
    base = os.path.join(TEST_FOLDER, "e2e")
    os.makedirs(base, exist_ok=True)
    return tempfile.mkdtemp(prefix="e2e-clones-", dir=base)


EVERYWHERE = {"coordinator": {"agent": "claude", "model": "sonnet"},
              "worker": {"agent": "claude", "model": "haiku"},
              "reviewer": {"agent": "codex", "model": "gpt-6-luna", "effort": "low"},
              "agents": {"feedback": False}}


def everywhere(reviewer):
    """The settings file's Everywhere layer: the run's agents. The runner sets no trust for any agent."""
    return {**EVERYWHERE, "reviewer": dict(reviewer)}


def tested_source(tree=TREE):
    """The Shepherdr a run tests, for its report: this tree's commit, the main under it (origin/main as last fetched)
    and whether anything isn't committed. None when the tree isn't a git checkout."""
    def git(*a):
        r = subprocess.run(["git", "-C", tree, *a], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    if not os.path.isdir(tree) or not git("rev-parse", "--git-dir"):
        return None
    head, base = git("rev-parse", "--short=9", "HEAD"), git("merge-base", "HEAD", "origin/main")
    text = head + (f", on main's {git('rev-parse', '--short=9', base)}" if base else "")
    return text + (", with changes not committed" if git("status", "--porcelain", "--untracked-files=normal") else "")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def red_hold_built(tree=TREE):
    """Whether slice 3a (a ready task waits while its base is red) is in this tree: its words in the merge holds
    (Triage's own "starts nothing while main is red" is another thing). Slice 3a landed as main_breaks.py (#760)."""
    for name in ("main_breaks.py", "merge_guard.py", "landing.py", "merge_wait.py"):
        p = os.path.join(tree, "mods", "tasks", "bin", "shepherdr_task", name)
        if os.path.exists(p):
            with open(p) as f:
                if re.search(r"main is red|base is red|red_base|base_red", f.read()):
                    return True
    return False


class Run:
    def __init__(self, picked, out, keep=False, reviewer=None):
        import throwaway
        self.picked, self.out, self.keep = picked, out, keep
        self.reviewer = reviewer or dict(EVERYWHERE["reviewer"])   # one-reviewer setups' reviewer (--reviewer)
        self.svc = throwaway.Service(tree=TREE, jobs=False)
        self.repo = Scratch()
        self.work = clones_folder()
        self.stamp = time.strftime("%m%d%H%M")
        self.clones = []         # the folders this run cloned: cleanup removes these and their worktrees, nothing else
        self.assistant_ids = set()   # the current Assistant's terminal (address and id): its cards are this setup's
        self.mine = []           # the current setup's folders (its clone, its tasks' worktrees): only its agents count
        self.notes = []          # run-wide findings: {what, evidence}
        self.source = tested_source()   # the Shepherdr this run tests, in its report
        self.results = []
        self.settings = {"everywhere": {**everywhere(self.reviewer),
                                        "tasks": {"worktree_root": os.path.join(self.work, "worktrees")}},
                         "repos": {}}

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
        self.clones.append(folder)
        self.repo.clone(folder)
        o.folder = os.path.basename(folder)
        self.mine = observe.setup_folders(folder, [os.path.join(self.work, "worktrees"),
                                                   os.path.join(self.svc.shep, "data", "worktrees"),
                                                   os.path.join(os.path.expanduser("~"), ".local", "share", "shepherdr", "worktrees")])
        rv = dict(self.reviewer)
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
        assistant = self.wait_assistant(o, space, folder)
        if not assistant:
            o.result = setup["judge"](o) if o.stopped_on_prompt else (False, "the space's Assistant never started")
            return o
        last_change, last_sig, waited_since, prev, landed_at = time.time(), None, None, None, None
        seen_screens, task_asks, todo_since, nudged, person_wait = {}, set(), None, False, None
        self.seen_screens = seen_screens
        ready_since, evidence_at = None, 0
        while True:
            now = time.time()
            self.person.watch(assistant)
            self.tick()
            where = self.prompt_now(o, seen_screens)
            if where:
                self.stop_on_prompt(o, where, folder)
                break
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
                kind = "card"
                ready_since = (ready_since or now) if t.get("state") == "ready" else None
                if not waits and ready_since and now - ready_since > READY_IDLE_S and not raw.get("merged") \
                        and not observe.WAITS_ON_GITHUB.search(str(t.get("status_text") or "")):
                    # a plain Ready card that nothing merges: only the person's Accept moves it on (the run's guess)
                    waits, why, kind = True, f"{observe.INFERRED} ({t.get('status_text') or 'Ready'})", "inferred"
                if waits:
                    if person_wait and kind == "card" and person_wait.get("kind") == "inferred":
                        person_wait["to"] = o.at()   # the card now says so itself: a wait of its own from here
                        waited_since = None
                    if not waited_since:
                        waited_since = now
                        o.waited_for_person, o.wait_reason = True, why
                        person_wait = {"from": o.at(), "on": "person", "why": why, "kind": kind}
                        o.waits.append(person_wait)
                        o.event(f"waits for the person{' (the run infers it)' if kind == 'inferred' else ''}: {why}")
                    if setup.get("accept") and not o.accepted and t.get("state") == "ready":
                        self.accept(o, t)  # a person accepts a Ready card; any other wait is the Assistant's
                elif waited_since:
                    person_wait["to"] = o.at()
                    waited_since = None
                if t.get("state") in ("ready", "review", "checks", "landing") and not raw.get("merged") \
                        and now - evidence_at > EVIDENCE_EVERY_S:
                    evidence_at = now
                    self.read_evidence(o)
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
                              [(x.get("address"), x.get("status")) for x in self.own_terminals()],
                              len(o.questions), len(o.events)], default=str)
            if sig != last_sig:
                last_sig, last_change = sig, now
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
    def wait_assistant(self, o, space, folder, wait=180):
        """The space's Assistant (its first message starts it: actions.ts startFresh), once it runs."""
        until = time.time() + wait
        while time.time() < until:
            where = self.meets_prompt(o)
            if where:
                self.stop_on_prompt(o, where, folder)
                return None
            r = self.svc.hc("ls", "--json", "--label", f"shepherdr.coordinator.space={space}")
            try:
                rows = json.loads(r.stdout).get("terminals") or []
            except ValueError:
                rows = []
            for x in rows:
                if x.get("state") == "live":
                    o.event(f"the Assistant runs ({x['address']})")
                    # its question cards are this setup's: the ask hook names each by its terminal (id.began.pid)
                    self.assistant_ids = {str(v) for v in (x.get("address"), x.get("id")) if v}
                    return x["address"]
            time.sleep(3)
        o.problem("the space's Assistant didn't start within 3 minutes")
        return None

    def own_terminals(self):
        """This setup's terminals only: an earlier setup's agent left on a screen is not this setup's wait."""
        return [x for x in self.terminals() if observe.ours(x, self.mine)]

    def live_agents(self):
        return [x for x in self.own_terminals()
                if x.get("state") == "live" and x.get("agent") not in (None, "zsh", "bash", "sh")]

    def prompt_now(self, o, seen):
        """What prompt is open now, else None: an agent's trust screen, any blocked screen or menu, or an open card of
        any agent. Checked first in every poll and once more as the setup ends, so nothing is answered, accepted or judged
        while one is open. A product question card is answered only when none of these is."""
        self.blocked_screens(o, seen)
        screen = next((w["why"] for w in o.waits if w.get("kind") == "screen" and "to" not in w), None)
        return self.meets_prompt(o) or screen or self.answer_cards(o)

    def meets_prompt(self, o):
        """Whether an agent of this setup shows a prompt only the developer may answer (trust). The run then stops
        (stop_on_prompt): it presses no key, types nothing and answers no card to it, however the prompt looks."""
        for x in self.live_agents():   # whatever status hc reports: a waiting hook can show as working or idle
            what = observe.prompt_on(self.screen(x["address"]))
            if what:
                return (f"{x['address']} ({x.get('template') or x.get('agent')}) shows {what}"
                        f" in {x.get('cwd') or 'an unknown folder'}")
        return None

    def stop_on_prompt(self, o, where, folder):
        """The setup ends here: "stopped on a prompt", never a pass (setups.py). The prompt shows for the developer, so
        the card is read for up to PROMPT_CARD_S: it should sit under Needs you and say where to answer it."""
        o.stopped_on_prompt = {"where": where, "cards": []}
        o.problem("the run stopped on a prompt that only the developer may answer", where)
        o.event("stopped on a prompt, nothing answered it: " + where)
        until, seen_task = time.time() + PROMPT_CARD_S, False
        while time.time() < until:
            t = self.find_task(folder, o.t0 - 5)
            if t:
                seen_task = True
                c = observe.card_on_screen_wait(t)
                if c not in o.stopped_on_prompt["cards"]:
                    o.stopped_on_prompt["cards"].append(c)
                if c["needs_you"] and c["names_prompt"] and c["says_where"]:
                    break
            time.sleep(POLL_S)
        if seen_task:
            for line in observe.screen_prompt_findings({"cards": o.stopped_on_prompt["cards"]}):
                o.problem(*line)

    def answer_cards(self, o):
        """The current Assistant's question cards (its hook's requests for a chat open on a page; a request's id starts
        with its terminal): the person's answer is the recommended choice, else the first. A permission card is never
        answered, and nor is a card about an agent's trust screen: either one is a prompt, and it is returned (what it
        asks) for the run to stop on. A refused answer is kept as proposed and refused, not as the answer."""
        d, stop, todo = os.path.join(self.svc.app, "data", "chat-asks"), None, []
        mine = {str(v) for x in self.own_terminals() for v in (x.get("address"), x.get("id")) if v}
        for p in sorted(glob.glob(os.path.join(d, "req", "*.json"))):
            qid = os.path.basename(p)[:-5]
            who = qid.split(".", 1)[0]
            if qid in self.answered or os.path.exists(os.path.join(d, "end", qid)) or \
                    os.path.exists(os.path.join(d, "ans", qid)):
                continue
            try:
                with open(p) as f:
                    req = json.load(f)
            except (OSError, ValueError):
                continue
            if who in self.assistant_ids:
                todo.append((qid, req))
            elif who in mine:   # a worker's or a reviewer's own card is a prompt: never the runner's to answer
                self.answered.add(qid)
                stop = stop or f"a card of {who}: {observe.ask_text(req)[:160]}"
        prompts = [observe.ask_text(r) for _, r in todo
                   if not observe.ask_options(r) or observe.PROMPT_CARD.search(observe.ask_all_text(r))]
        if stop or prompts:
            stop = stop or f"the Assistant's card: {prompts[0][:160]}"
            for qid, req in todo:   # one open prompt: nothing is answered this poll
                self.answered.add(qid)
                text = observe.ask_text(req)
                o.questions.append({"at": o.at(), "text": text[:400], "by": "assistant", "to": "person",
                                    "fp": observe.fingerprint(text), "repeated": False, "before_task": not o.task,
                                    "options": observe.ask_options(req), "answer": "(not answered: a prompt stays the developer's)"})
            return stop
        for qid, req in todo:
            self.answered.add(qid)
            text, opts = observe.ask_text(req), observe.ask_options(req)
            fp = observe.fingerprint(text)
            again = any(q.get("fp") == fp for q in o.questions)
            q = {"at": o.at(), "text": text[:400], "by": "assistant", "to": "person", "fp": fp, "repeated": again,
                 "before_task": not o.task, "options": opts}
            how = observe.card_answer(opts)
            pick = opts[how["choice"]]
            r = self.person.answer(qid, **how)
            ok = bool(r.get("ok", True)) and not r.get("error")
            q["proposed"] = pick
            if ok:
                q["answer"] = pick
            else:
                q["answer"], q["refused"] = None, json.dumps(r)[:200]
                o.problem("the person's answer was refused", json.dumps(r)[:200])
            o.person_actions.append({"at": o.at(), "ok": ok,
                                     "what": f"answered \"{text[:80]}\" with \"{pick}\"" + ("" if ok else " (refused)")})
            o.questions.append(q)
            o.event(f"asked the person{' again' if again else ''}: {text[:160]} -> "
                    f"{q['answer'] or ('refused: ' + str(q.get('proposed')))}", "assistant")
        return None

    def accept(self, o, t):
        tid = self.task_id(o.task)
        r = self.person.accept(tid or o.task, None)
        ok = not (r.get("error") or r.get("ok") is False)
        o.person_actions.append({"at": o.at(), "what": "Accept", "ok": ok})
        o.event(f"the person accepted: {json.dumps(r)[:160]}", "person")
        if not ok:
            o.problem("the person's Accept was refused", json.dumps(r)[:300])
        else:
            o.accepted = True

    def task_id(self, ref):
        return observe.task_row_id(self.snapshot().get("tasks"), ref)

    def blocked_screens(self, o, seen):
        """A terminal blocked on anything but a trust prompt: a wait on the person, in the timeline once, closed when
        it's no longer blocked. seen: {(address, fingerprint): its wait}."""
        blocked = set()
        for x in self.own_terminals():
            status = observe.status_of(x)
            if status != "blocked" and not (x.get("agent") == "claude-code" and status == "done"):
                continue
            s = self.screen(x["address"])
            if status != "blocked" and not observe.menu_open(s):
                continue   # an idle Claude Code at its prompt; a menu of its own (hc still says done) blocks it
            if observe.prompt_on(s):
                continue   # meets_prompt has these
            head = observe.blocked_head(s)
            key = (x["address"], observe.fingerprint(head))
            blocked.add(key)
            if key not in seen:
                seen[key] = {"from": o.at(), "on": "person", "kind": "screen",
                             "why": f"{x['address']} blocked on its screen: {head}"}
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
    RED_MARK = "RED_MAIN"   # the project's check fails on a push to main while this file is there, never on a PR

    def break_main(self, o):
        """Main made red for its base only: the marker fails main's own run (the push event), while a task's pull
        request, which inherits the marker, still passes its checks. GitHub's conclusion on that commit is kept."""
        sha = self.repo.push_main_change("Make main red for the e2e run", {self.RED_MARK: "main made red by the e2e run\n"})
        o.red_sha, o.red_fixed = sha, False
        o.event(f"main made red ({sha[:8]})", "driver")

    def watch_red(self, o, t, raw):
        if o.red_sha and o.red_confirmed in (None, "pending"):
            o.red_confirmed = self.repo.checks_at(o.red_sha)
            if o.red_confirmed == "failure":
                o.event(f"GitHub's check on main's red commit failed ({o.red_sha[:8]})")
        text = " ".join(str(x) for x in (t.get("status_text"), t.get("why"), t.get("needs"), raw.get("waits_why")) if x)
        if observe.RED_BASE.search(text) and t.get("state") == "ready" and not o.held_for_red:
            o.held_for_red = True
            o.event("held: " + text[:160])
        if (raw.get("merged") or t.get("merged")) and o.red_sha and not o.red_fixed:
            o.merged_on_red = True
        if o.held_for_red and not o.red_fixed:
            self.repo.push_main_change("Make main green again", {self.RED_MARK: None})
            o.red_fixed = True
            o.event("main made green again", "driver")

    # ---- after a setup --------------------------------------------------------------------------------------------
    def finish_setup(self, o, setup, folder, chat):
        if not o.stopped_on_prompt and getattr(self, "seen_screens", None) is not None:
            where = self.prompt_now(o, self.seen_screens)   # a prompt that opened as the setup ended still stops it
            if where:
                self.stop_on_prompt(o, where, folder)
        for s in o.sends:
            s["state"] = self.person.send_state(s["cid"])
        msgs = (self.person.chat(chat) or {}).get("messages") or []
        o.chat = [{"who": m.get("who"), "at": m.get("at"), "text": (m.get("text") or "")[:600]} for m in msgs][::-1]
        if o.task:
            tid = self.task_id(o.task)
            self.read_evidence(o, tid)   # the last read wins only if it has a hand-in (after a merge it's empty)
            raw = self.raw(folder, o.task)
            o.raw = {k: raw.get(k) for k in ("state", "merged", "landing", "landing_v", "brief_review", "brief_landing",
                                              "review_reviewers", "review_held", "reviews", "review_round", "needs",
                                              "why", "waits_why", "status", "pr", "override_asks", "asks", "summary")
                     if k in raw}
            pr = raw.get("pr") if isinstance(raw.get("pr"), dict) else {}
            if o.merged_at and pr.get("number"):
                o.landed_pr = self.repo.landed(pr["number"], pr.get("head_sha"))
                o.event(f"GitHub's record of #{pr['number']}: {json.dumps(o.landed_pr)[:200]}", "driver")
            elif o.merged_at:
                o.problem("Shepherdr said merged, but its task names no pull request", json.dumps(pr)[:200])
            if not o.merged_at:
                self.stop_task(o, tid)
        o.result = setups.BY_NAME[setup["name"]]["judge"](o)
        log(f"-- {setup['name']}: {setups.verdict_word(o.result)}: {o.result[1]}")

    def read_evidence(self, o, tid=None):
        """The hand-in as the review card gets it (the API's evidence), kept while it has one: the last non-empty
        read wins, so the merge emptying it loses nothing."""
        tid = tid or self.task_id(o.task)
        if not tid:
            return
        ev = self.person.action({"type": "evidence", "task": tid})
        if observe.hand_in(ev) or not o.evidence:
            o.evidence = ev
            o.unproven = observe.unproven_lines(ev)

    def stop_task(self, o, tid):
        """A task that didn't land: its agents are ended (Close, as its row menu does) so it costs nothing more."""
        if not tid:
            o.event(f"the run couldn't close {o.task}: the snapshot names no such task", "driver")
            return
        r = self.person.action({"type": "close", "chat": f"{tid}/worker"})
        o.event(f"the run closed the task: {json.dumps(r)[:120]}", "driver")

    # ---- the whole run --------------------------------------------------------------------------------------------
    def go(self):
        os.makedirs(self.out, exist_ok=True)
        log("scratch repo:", self.repo.ensure())
        why = self.repo.require_check()
        if why:
            self.notes.append({"what": "Coverage incomplete: main can't require the project's check on the scratch repo, "
                                       "so a merge isn't held for checks by GitHub; each landing is checked against "
                                       "GitHub's own record of its pull request instead", "evidence": why})
            log("no required check:", why)
        if self.reviewer != EVERYWHERE["reviewer"]:
            self.notes.append({"what": "The one-reviewer setups' reviewer was " + ":".join(
                str(self.reviewer[k]) for k in ("agent", "model", "effort") if self.reviewer.get(k)) + " in this run",
                "evidence": "--reviewer"})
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
                report.write(self.out, self.results, self.notes, self.repo.slug, self.source)
        self.repo.close_open_prs()
        report.write(self.out, self.results, self.notes, self.repo.slug, self.source)

    def cleanup(self):
        """The folders this run made, by their exact names: its clones' folder and, under the account's worktrees
        folder, the one named after each clone (its tasks' worktrees). Nothing matched by a pattern."""
        if not self.keep:
            wt = os.path.join(os.path.expanduser("~"), ".local", "share", "shepherdr", "worktrees")
            for folder in self.clones:
                p = os.path.join(wt, os.path.basename(folder))
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p, True)
            shutil.rmtree(self.work, True)


def reviewer_arg(text):
    """--reviewer claude:sonnet or codex:gpt-6-luna:low -> the reviewer setting."""
    parts = text.split(":")
    if len(parts) not in (2, 3) or parts[0] not in ("claude", "codex") or not parts[1]:
        raise argparse.ArgumentTypeError("AGENT:MODEL[:EFFORT], agent claude or codex")
    return {"agent": parts[0], "model": parts[1], **({"effort": parts[2]} if len(parts) == 3 and parts[2] else {})}


def main(argv=None):
    p = argparse.ArgumentParser(prog="run.py", description=__doc__.split("\n\n")[0])
    p.add_argument("setups", nargs="*", default=["all"], help="all, or setup names: " + ", ".join(setups.BY_NAME))
    p.add_argument("--out", default=os.path.join(HERE, "out", time.strftime("%Y%m%d-%H%M")), help="the report's folder")
    p.add_argument("--keep", action="store_true", help="keep the clones (the throwaway service always goes)")
    p.add_argument("--reviewer", type=reviewer_arg, metavar="AGENT:MODEL[:EFFORT]",
                   help="the one-reviewer setups' reviewer (default codex:gpt-6-luna:low)")
    a = p.parse_args(argv)
    picked = setups.pick(a.setups)

    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    r = Run(picked, os.path.abspath(a.out), a.keep, a.reviewer)
    try:
        r.go()
    finally:
        r.cleanup()
    log("report:", os.path.join(r.out, "report.md"))
    return 0 if all(o.result and o.result[0] is not False for o in r.results) else 1


if __name__ == "__main__":
    sys.exit(main())
