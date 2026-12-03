#!/usr/bin/env python3
"""The e2e run (dmalis/shepherdr#730): the whole task life, Assistant -> worker -> reviewer -> merge, setup by setup
(setups.py: the five of #730, then U2's questions and U6's settings changed by talking, #861).

    python3 test/e2e/run.py [all | <setup> ...] [--out <folder>] [--keep]

It takes a free slot under a lock (slots.py) and stops, before any agent starts, when Claude Code's own record doesn't
trust the slot's clone folders. It starts a throwaway real service and core of its own (test/throwaway.py), resets the
private scratch repo (scratch_repo.py), and for each setup: resets the setup's fixed clone folder in the slot to the
starting commit, sets that repo's switches in the throwaway settings file, adds the clone as a space, and plays the
person to its Assistant only through the service's API (person.py): it sends the setup's words. It accepts nothing and
answers nothing an agent asks, by key or by word: an open question card, a trust, permission, sign-in or model screen, or
an agent held on a screen with no progress, stops the run there as "stopped on a prompt", never a pass. A setup whose
story needs the developer's Accept ends at that Ready card as "reached the developer's Accept" (README.md).

It writes <out>/report.json and <out>/report.md (setups.py judges each setup), then resets its clones, empties its
worktrees folder, ends its service and core, lets the slot go and closes any pull request it left open. Nothing reads
plan usage or an agent's sign-in, and nothing writes any agent's trust."""
import argparse
import glob
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
TREE = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(TREE, "test")]

import observe  # noqa: E402
import report  # noqa: E402
import setups  # noqa: E402
import slots  # noqa: E402
from person import Person  # noqa: E402
from scratch_repo import Scratch  # noqa: E402

POLL_S = 10
SETUP_LIMIT_S = 40 * 60      # a setup that hasn't ended by then ends as stuck
STUCK_S = 15 * 60            # nothing changed this long: stuck
PERSON_WAIT_S = 3 * 60       # a wait on the person in a setup whose person doesn't act: seen once it lasts this long
HELD_S = 90                  # an agent blocked, or with no status, or on a menu this long is held on a prompt
PROMPT_CARD_S = 30           # after a stop on a prompt: how long the task card gets to show it under Needs you
AFTER_LAND_S = 60            # after the merge: the landing record and the hand-in's last words
EVIDENCE_EVERY_S = 30        # the hand-in is read while the task is live (after the merge the API has none)
TODO_NUDGE_S = 120        # a task left todo (added, never started) this long: the person asks to start it
TALK_QUIET_S = 3 * 60     # a setup answered by talk alone (U6), no task: nothing changed this long ends it
NUDGE = "Is it running? Please start it now."

# The one folder for test projects (the notes app's clones and this runner's slots, slots.py). The developer trusts the
# slots' clone folders once in Claude Code's own configuration (README, "The developer's step"); the runner never trusts
# anything.
TEST_FOLDER = os.environ.get("SHEPHERDR_TEST_FOLDER") or os.path.join(os.path.expanduser("~"), "development", "shepherdr-test")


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


def new_run_id():
    """A run's own mark, in its task branches' names. The scratch repo keeps every earlier run's pull requests for good (a
    pull request can't be deleted, and GitHub finds one by its branch name), so a branch name a run reuses finds the
    earlier run's merged pull request: a rerun's task then waited on the developer for a merge that was never its own.
    Forgetting the names in the reset can't undo that, so each run names its branches uniquely instead (#881)."""
    return time.strftime("%m%d%H%M%S") + "-" + secrets.token_hex(2)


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
    def __init__(self, picked, out, slot, keep=False, reviewer=None, repo=None):
        import throwaway
        self.picked, self.out, self.keep, self.slot = picked, out, keep, slot
        self.reviewer = reviewer or dict(EVERYWHERE["reviewer"])   # one-reviewer setups' reviewer (--reviewer)
        self.svc = throwaway.Service(tree=TREE, jobs=False)
        slots.record_throwaway(slot, self.svc.token)   # a retry after a hard kill finds what this throwaway started (slots.survivors)
        self.repo = repo or Scratch()
        self.work = slot.root
        self.worktrees_before = slots.folders_in(slot.root)   # what was there before: only what the run made is tidied away
        self.clones = {}         # {folder: its starting commit}, the slot's clones this run reset: cleanup resets only these
        self.assistant_ids = set()   # the current Assistant's terminal (address and id): its cards are this setup's
        self.chat_key = None     # the current setup's Assistant chat (p:<space>)
        self.space = None        # its space's id
        self.mine = []           # the current setup's folders (its clone, its tasks' worktrees): only its agents count
        self.held_since = {}     # {terminal address: when it was first seen held}, for HELD_S
        self.unread = {}         # {terminal address: why} a screen that couldn't be read at the last look: a prompt check left open
        self.terminals_unread = False   # hc's terminal list couldn't be read at the last prompt look (prompt_now)
        self.listed = True       # the last terminals() call read hc's list
        self.run_id = new_run_id()      # in this run's task branch names (new_run_id)
        self.notes = []          # run-wide findings: {what, evidence}
        self.source = tested_source()   # the Shepherdr this run tests, in its report
        self.results = []
        self.settings = {"everywhere": {**everywhere(self.reviewer),
                                        "tasks": {"worktree_root": slot.worktrees}},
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
            rows = json.loads(r.stdout).get("terminals") if r.returncode == 0 else None
        except (ValueError, AttributeError):
            rows = None
        if not isinstance(rows, list):
            self.listed = False   # no agent was looked at: prompt_now keeps what it holds and calls its checks open
            return []
        self.listed = True
        return rows

    def screen(self, addr):
        r = self.svc.hc("read", addr, "--lines", "0")
        if r.returncode != 0:
            self.unread[addr] = f"{addr}'s screen couldn't be read"
        else:
            self.unread.pop(addr, None)
        return r.stdout

    def snapshot(self):
        """The service's snapshot as a page gets it, or {} when it couldn't be read."""
        try:
            r = subprocess.run(["bun", os.path.join(HERE, "snapshot.ts"), str(self.svc.port), self.svc.token_file()],
                               cwd=TREE, capture_output=True, text=True, timeout=40)
            return json.loads(r.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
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
        folder = self.slot.clone(setup["name"])   # the setup's fixed folder: the one the developer trusted
        start = slots.ready_clone(folder, self.repo.url)   # reset to the starting commit, nothing of an earlier run left
        self.clones[folder] = start   # only a clone that passed that check: a refused folder is never reset again
        log(f"{setup['name']}: {folder} reset to {start[:9]}")
        o.folder = os.path.basename(folder)
        self.mine = observe.setup_folders(folder, [self.slot.worktrees,
                                                   os.path.join(self.svc.shep, "data", "worktrees"),
                                                   os.path.join(os.path.expanduser("~"), ".local", "share", "shepherdr", "worktrees")])
        rv = dict(self.reviewer)
        self.reviewer_agent = rv.get("agent")
        self.settings["repos"][folder] = {"tasks": {**setups.switches(setup), "branch": "task/{slug}-" + self.run_id},
                                          "reviewer": rv}
        self.write_settings()
        self.assistant_ids, self.held_since = set(), {}
        return self._drive(setup, o, folder)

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
        chat = self.chat_key = f"p:{space}"
        self.space = space
        if setup["name"] == "main-breaks":
            self.break_main(o)
        if setup.get("setting"):
            self.read_setting(o, setup, folder, None)   # its value, and the space's needs, before the ask
        if setup.get("reach"):
            o.reach = {"file": setup["reach"]["file"], "want": setup["reach"]["has"], "choice": setup["reach"].get("choice"),
                       "choices": setup["reach"].get("choices") or [], "other_has": setup["reach"].get("other_has"),
                       "name": setup["reach"]["name"], "other_name": setup["reach"].get("other_name"),
                       "branch": None, "head": None, "commit": None, "has": False,
                       "reads": [],     # the branch head as each look before the answer was saved found it: {at, head}
                       "saved": None,   # when the ask module saved the answer (ms), once the run has read it
                       "before": None}  # the latest look made before that time (read_reach): {at, head}, none if there was none
        started = time.time()
        rec = self.person.send(chat, setup["words"])   # the space's first message starts its Assistant
        o.sends.append({"cid": rec["cid"], "answer": rec["answer"], "text": setup["words"]})
        o.event("the person asked: " + setup["words"], "person")
        assistant = self.wait_assistant(o, space)
        if not assistant:
            o.result = setup["judge"](o) if o.stopped_on_prompt else (False, "the space's Assistant never started")
            return o
        last_change, last_sig, waited_since, prev, landed_at = time.time(), None, None, None, None
        todo_since, nudged, person_wait = None, False, None
        evidence_at = 0
        while True:
            now = time.time()
            self.person.watch(assistant)
            self.tick()
            where = self.prompt_now(o)
            if where:
                self.stop_on_prompt(o, where)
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
                self.note_asks(o, raw)
                # whether it waits on the person, and why, and the developer's Accept: Needs' answers over the service's
                # snapshot (snapshot.ts "asked"), what the person sees, never the task's own words
                snap = self.snapshot()
                tid = observe.task_row_id(snap.get("tasks"), o.task)
                self.read_asks(o, setup, folder, snap, tid)
                self.read_reach(o, folder, t, raw)
                # only Needs says a wait is the person's: a Ready card that sits is never guessed to be theirs (its
                # Assistant's landing decision can take minutes)
                waits, why = observe.person_wait(snap, tid)
                if waits:
                    if not waited_since:
                        waited_since = now
                        o.waited_for_person, o.wait_reason = True, why
                        person_wait = {"from": o.at(), "on": "person", "why": why, "kind": "card"}
                        o.waits.append(person_wait)
                        o.event(f"waits for the person: {why}")
                elif waited_since:
                    person_wait["to"] = o.at()
                    waited_since = None
                if setup.get("accept") and not o.reached_accept:
                    # the story needs the developer's Accept (its Ready card held by a need of the developer's, and an
                    # Accept that merges): the run ends there and never accepts for them
                    accept = observe.developers_accept(snap, tid)
                    if accept:
                        what = ", ".join(accept.get("holds") or []) or "its Accept"
                        o.reached_accept = {"at": o.at(), "why": why or what, "holds": accept.get("holds") or []}
                        o.event(f"reached the developer's Accept ({what}), which the run never gives", "shepherdr")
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
            if setup.get("setting"):
                self.read_setting(o, setup, folder, snap if t else self.snapshot())
            sig = json.dumps([t and {k: t.get(k) for k in ("state", "status_text", "needs", "why")},
                              [(x.get("address"), x.get("status")) for x in self.own_terminals()],
                              len(o.questions), len(o.events)], default=str)
            if sig != last_sig:
                last_sig, last_change = sig, now
            # ---- the end of the setup ----
            # a prompt is ruled out only once its hold has run: nothing ends the setup while an agent is on its way to
            # "held" (blocked, no status or a menu open, under HELD_S), however it got there (a dialog after the merge)
            quiet = not (self.held_since or self.unread or self.terminals_unread)
            if landed_at and now - landed_at > AFTER_LAND_S and quiet:
                break
            if (o.reached_accept or o.reached_answer) and quiet:
                break
            if o.setting and o.setting.get("shown_at") is not None and quiet:
                break
            # #928: the change is the developer's own step, and Needs shows it: the run never acts for them
            if o.setting and o.setting.get("asked") and quiet:
                break
            if o.setting and not o.task and now - last_change > TALK_QUIET_S and quiet:
                o.event(f"nothing more happened for {int(now - last_change)} s after the ask, and no task was started")
                break
            if waited_since and now - waited_since > PERSON_WAIT_S and quiet:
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

    # ---- what the modules answer, read for a setup ---------------------------------------------------------------
    def look_ask(self, folder, ask_id):
        """The ask module's answer for a worker's typed ask (ask_wait.look), as `shepherdr-task wait-for <id>` gives it to
        the worker: {state, answer?, ...}, else None. One second's wait: a final state comes at once."""
        try:
            r = self.task(folder, "wait-for", ask_id, "--timeout", "1", timeout=60)
        except (subprocess.SubprocessError, OSError):
            return None
        try:
            got = json.loads((r.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            return None
        return got if isinstance(got, dict) and got.get("state") not in (None, "unknown") else None

    def note_asks(self, o, raw):
        """The worker's typed asks on the task's record (news.ask_line, one open at a time) not seen yet."""
        for a in observe.typed_asks(raw):
            if any(q.get("id") == a["id"] for q in o.questions):
                continue
            text = str(a.get("q") or "(asked and replaced between two looks: its words were never read)")
            fp = observe.fingerprint(a.get("q"))
            again = bool(fp) and any(q.get("fp") == fp for q in o.questions)
            o.questions.append({"at": o.at(), "text": text[:400], "by": "worker", "to": "assistant", "fp": fp,
                                "repeated": again, "before_task": False, "id": a["id"],
                                **({} if a.get("q") else {"unread": True})})
            o.event(f"the worker asked{' again' if again else ''}: {text[:160]}", "worker")

    def read_asks(self, o, setup, folder, snap, tid):
        """What became of each of the worker's typed asks: its state and answer from the ask module (what reaches the
        worker), and whether Needs shows it as the developer's (handed up). A setup whose story goes on with the
        developer's answer (U2) ends at a handed-up one: the run never answers it."""
        for q in o.questions:
            if not q.get("id"):
                continue
            if q.get("state") not in observe.FINAL_ASK:
                look = self.look_ask(folder, q["id"])
                q["look_failed"] = not look   # the state kept is then stale: the judge says unproven, never grades it
                if look and look["state"] != q.get("state"):
                    q["state"] = look["state"]
                    if look["state"] == "answered":
                        q["answer"] = str(look.get("answer") or "answered, no words kept")   # whole: the judge reads all of it
                        q["answered_at"] = look.get("answered_at")   # when its answer was saved (ms), U2's reach
                        q["typed_at"] = look.get("answer_typed_at")  # when it went into the worker's terminal, by its mark (#861)
                    elif look["state"] == "closed":
                        q["answer"] = f"closed unanswered ({look.get('how')})"
                    elif look["state"] == "settled":
                        q["answer"] = "settled by its Assistant, no answer"
                    o.event(f"its question \"{q['text'][:60]}\": {look['state']}" + (f", {q['answer'][:200]}" if q.get("answer") else ""), "shepherdr")
            up = None if q.get("handed_up") else observe.handed_up(snap, tid, q["id"])
            if up:
                q["handed_up"] = {"at": o.at(), "why": up}
                o.event(f"its Assistant handed the question up to the developer: {up[:160]}", "assistant")
                if setup.get("answer") and not o.reached_answer:
                    o.reached_answer = {"at": o.at(), "why": up, "id": q["id"]}
                    o.event("reached the developer's answer, which the run never gives", "shepherdr")

    def branch_use(self, folder, branch, path, before=None):
        """The worker's own committed work on its task branch (the clone shares its worktrees' branches), None when git can't
        resolve the branch, no longer knows `before`, or can't read `path` where it has it (nothing was observed: never the
        same as a branch still at the start, which has no commits, or as a file that isn't there):
        {head, text: `path` at head, start: `path` at the start,
        before_text: `path` at `before` (a head the run read earlier; the start when there is none),
        commits: the commits that are neither the start's nor `before`'s ancestors, oldest first, each {sha, at: its author
        time in s (a rebase or an amend moves a commit's time, never its author's), text: `path` in it}}. Nothing
        uncommitted counts."""
        def git(*a):
            return subprocess.run(["git", "-C", folder, *a], capture_output=True, text=True, timeout=30)
        def show(sha):   # "": no such file there. None: git couldn't read it
            if not sha:
                return ""
            there = git("ls-tree", sha, "--", path)
            if there.returncode or not there.stdout:
                return None if there.returncode else ""
            r = git("show", f"{sha}:{path}")
            return r.stdout if r.returncode == 0 else None
        start = self.clones.get(folder)
        got = git("rev-parse", "--verify", "-q", f"refs/heads/{branch}^{{commit}}")
        head = got.stdout.strip() if got.returncode == 0 else ""
        if not head:
            return None   # git couldn't resolve the branch: nothing was observed (a branch at the start is a read with no commits)
        known = git("rev-parse", "--verify", "-q", f"{before}^{{commit}}") if before else None
        cut = known.stdout.strip() if known is not None and known.returncode == 0 else ""
        if before and not cut:
            return None
        log = git("log", "--reverse", "--topo-order", "--format=%H %at", head, *[f"^{x}" for x in (start, cut) if x])
        commits = []
        for line in log.stdout.splitlines() if log.returncode == 0 else []:
            sha, at = line.split()
            commits.append({"sha": sha, "at": int(at), "text": show(sha)})
        got = {"head": head, "text": show(head), "start": show(start), "before_text": show(cut or start), "commits": commits}
        return None if None in [got["text"], got["start"], got["before_text"], *(c["text"] for c in commits)] else got

    def read_reach(self, o, folder, t, raw):
        """U2's proof that the first answer reached the worker, by its effect (setups.py judges it): before the answer is
        saved, each look at the task branch only keeps where its head was and when. Once the ask module has saved the
        answer, the head read before that time is fixed, and the branch is read against it: the commit that brought the
        chosen name in must not be one of its ancestors (so it came after) and be authored after the answer. Layer 9d's
        mark (the ask's `answer_typed_at`, kept as the question's `typed_at`) says when the answer went into the worker's
        terminal, where the store keeps it (switches outbox and safe-delivery on); the effect stays the proof."""
        r = o.reach
        if not r:
            return
        branch = (raw or {}).get("branch") or (t or {}).get("branch")
        first = next((q for q in o.questions if q.get("by") == "worker" and q.get("id")), None)
        saved = first.get("answered_at") if first and first.get("state") == "answered" else None
        if not branch:
            if isinstance(saved, (int, float)):   # the task names no branch now: what an earlier look found doesn't stand
                r["unreadable"] = True
            return
        if not isinstance(saved, (int, float)):
            now, got = time.time(), self.branch_use(folder, branch, r["file"])
            if got:   # a look that couldn't read the branch is no look: it is never taken for the branch at the start
                r["reads"] = (r["reads"] + [{"at": now, "head": got["head"]}])[-3:]
            return
        if r.get("saved") is None:   # the latest look made before the answer was saved (a look after it may already see the reply's work)
            r["saved"] = saved
            r["before"] = next((x for x in reversed(r["reads"]) if x["at"] * 1000 < saved), None)
        got = self.branch_use(folder, branch, r["file"], (r["before"] or {}).get("head"))
        r["unreadable"] = not got   # the verdict says so rather than rest on what an earlier look found
        if not got or got["head"][:12] == r.get("looked"):
            return
        moved = got["head"] != self.clones.get(folder)
        r.update(branch=branch, looked=got["head"][:12], head=got["head"][:12] if moved else None,
                 **observe.reach_of(got, r["name"], r.get("other_name")))
        o.event(f"its branch is at {r['looked']}: " + (f"{r['want']} came in its commit {r['commit']}" if r["commit"] else
                                                      f"no commit brought {r['want']} into {r['file']}"), "worker")

    def read_setting(self, o, setup, folder, snap):
        """A setting changed by talking (U6): its value as the settings module gives it (shepherdr-task config), and as
        the service's page shows it (What applies here). `snap` None is the look before the ask: what was. A step of
        the developer's own is read only through Needs: the request for it the developer is given (#928)."""
        want = setup["setting"]
        try:
            r = self.task(folder, "config", "--json", "--folder", folder)
            value, src = observe.setting_value(json.loads(r.stdout), want["key"])
        except (ValueError, subprocess.SubprocessError, OSError):   # a read that found nothing is no value: never a stale one
            value, src = None, None
        if snap is None:
            before = self.snapshot()
            o.setting = {"key": want["key"], "label": want["label"], "start": want.get("start"), "want": want["want"],
                         "want_shows": want["shows"], "was": value, "now": value,
                         "from": src, "shows": observe.applies_value(before, folder, want["row"]), "shown_at": None,
                         "asked": None}
            return
        st, shows = o.setting, observe.applies_value(snap, folder, want["row"])
        if (value, shows) != (st["now"], st["shows"]):
            o.event(f"{want['label']}: {value} in the settings ({src}), the page shows {shows}", "shepherdr")
        asked = observe.setting_request(snap, want["key"])
        if asked and asked != st.get("asked"):
            o.event(f"Needs gives the developer a request: {want['label']} to {asked.get('value')} ({asked.get('why')})", "shepherdr")
        st.update(now=value, shows=shows, asked=asked, **({"from": src} if src else {}))
        # each look replaces the last (the judge reads only the latest); shown_at is when both matched, and goes again when
        # a later look doesn't match
        st["shown_at"] = (st["shown_at"] if st["shown_at"] is not None else o.at()) if value == want["want"] and shows == want["shows"] else None

    # ---- what the driver does as the person, or by hand ----------------------------------------------------------
    def assistant_of(self, space):
        """The space's Assistant's live terminal (hc's record), or None."""
        r = self.svc.hc("ls", "--json", "--label", f"shepherdr.coordinator.space={space}")
        try:
            rows = json.loads(r.stdout).get("terminals") or []
        except (ValueError, AttributeError):
            rows = []
        return next((x for x in rows if x.get("state") == "live"), None)

    def wait_assistant(self, o, space, wait=180):
        """The space's Assistant (its first message starts it: actions.ts startFresh), once it runs."""
        until = time.time() + wait
        while time.time() < until:
            where = self.prompt_now(o)
            if where:
                self.stop_on_prompt(o, where)
                return None
            x = self.assistant_of(space)
            if x:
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

    @staticmethod
    def live_agents(own):
        """`own` (this setup's terminals) but a plain shell. hc names the program in a terminal's `foreground` (a top-level
        `agent` is not always there), so only a terminal positively a plain shell is left out, never one hc says little of
        and never a shell still running the agent's launch command (observe.is_plain_shell)."""
        return [x for x in own if x.get("state") == "live" and not observe.is_plain_shell(x)]

    def prompt_now(self, o):
        """The prompt open now, else None: {where, address, cwd, text}. An agent of this setup on a trust, permission,
        sign-in or model screen, or held on a screen with no progress, or any open question card. The run answers none of
        them, however they look: no key, no typed word, no card answer. Checked first in every poll and as a setup ends."""
        # one look at the terminals, used for the whole check: a second list taken for the open cards could succeed where this
        # one failed, and clear a failure no screen was read under
        own = [x for x in self.terminals() if observe.ours(x, self.mine)]
        listed = self.listed
        live = self.live_agents(own)
        self.terminals_unread = not listed
        for x in live:
            screen = self.screen(x["address"])
            what = observe.prompt_on(screen) or self.held(x, screen)
            if what:
                cwd = x.get("cwd") or "an unknown folder"
                return {"where": f"{x['address']} ({x.get('template') or observe.agent_name(x)}) shows {what} in {cwd}",
                        "address": x["address"], "cwd": x.get("cwd"), "text": f"{what} {observe.blocked_head(screen)}"}
        here = {x["address"] for x in live}
        for gone in [a for a in list(self.held_since) + list(self.unread) if a not in here] if listed else []:
            # an agent that has ended holds nothing, and no screen of it is left to read; with no list, nothing is known
            # of any agent, so each hold and unread screen stays open
            self.held_since.pop(gone, None)
            self.unread.pop(gone, None)
        return self.open_card(o, own)

    def unresolved_checks(self):
        """The prompt checks still open at this moment, in words: the list of terminals or a screen that couldn't be read,
        an agent seen blocked, with no status or on a menu whose HELD_S hasn't run out. A setup that ends with any of
        them open never passes (setups.stops_on_a_prompt)."""
        now = time.time()
        return (["hc's terminal list couldn't be read"] if self.terminals_unread else []) + sorted(self.unread.values()) + \
            [f"{a} is blocked or on a menu, seen {int(now - since)} s of the {HELD_S} s hold"
             for a, since in sorted(self.held_since.items())]

    def held(self, x, screen):
        """What holds an agent that is blocked, has reported no status (null too) or has a menu open for longer than
        HELD_S, else None. A moment on one is normal (an agent starting up), so a first sighting is not yet a prompt."""
        if observe.status_of(x) not in ("blocked", None) and not observe.menu_open(screen):
            self.held_since.pop(x["address"], None)
            return None
        for_s = time.time() - self.held_since.setdefault(x["address"], time.time())
        return f"a screen it is held on for {int(for_s)} s" if for_s > HELD_S else None

    def stop_on_prompt(self, o, prompt):
        """The setup ends here: "stopped on a prompt", never a pass (setups.py). The prompt shows for the developer, so
        the service's snapshot is read for up to PROMPT_CARD_S: a Needs you card linked to this terminal should be there,
        and name this prompt."""
        o.stopped_on_prompt = {**prompt, "cards": []}
        o.problem("the run stopped on a prompt that only the developer may answer", prompt["where"])
        o.event("stopped on a prompt, nothing answered it: " + prompt["where"])
        until, shown = time.time() + PROMPT_CARD_S, False
        while time.time() < until and not shown:
            snap = self.snapshot()   # the cards a page gets: each Needs you card carries its terminal as data
            # a snapshot that couldn't be read says nothing of the card; a held command's arrives in its alerts (11c)
            if "needs" in snap or "alerts" in snap:
                c = observe.card_on_screen_wait(snap, prompt)
                if c not in o.stopped_on_prompt["cards"]:
                    o.stopped_on_prompt["cards"].append(c)
                shown = bool(c["needs_you"] and c["names_prompt"] and c["says_where"])
            if not shown:
                time.sleep(POLL_S)
        if o.stopped_on_prompt["cards"]:
            for line in observe.screen_prompt_findings({"cards": o.stopped_on_prompt["cards"]}):
                o.problem(*line)

    def open_card(self, o, own=None):
        """Any open question or permission card of an agent of this setup (the Assistant's, a worker's, a reviewer's: a
        request's id starts with its terminal), else None. The runner answers none: an open card is a prompt. `own` is
        the setup's terminals as the caller read them (prompt_now's one look). A card that is there but can't be read is
        an open prompt check, named by its file, until it ends or reads (never no card)."""
        own = self.own_terminals() if own is None else own
        for k in [k for k in self.unread if k.startswith("card ")]:
            self.unread.pop(k)   # each look reads the cards again
        d = os.path.join(self.svc.app, "data", "chat-asks")
        ours = {str(v) for x in own for v in (x.get("address"), x.get("id")) if v} | self.assistant_ids
        for p in sorted(glob.glob(os.path.join(d, "req", "*.json"))):
            qid = os.path.basename(p)[:-5]
            who = qid.split(".", 1)[0]
            if who not in ours or os.path.exists(os.path.join(d, "end", qid)) or os.path.exists(os.path.join(d, "ans", qid)):
                continue
            try:
                with open(p) as f:
                    req = json.load(f)
            except (OSError, ValueError):
                self.unread[f"card {qid}"] = f"the card {os.path.relpath(p, d)} couldn't be read"
                continue
            text = observe.ask_text(req)
            o.questions.append({"at": o.at(), "text": text[:400], "by": "an agent", "to": "person", "options": observe.ask_options(req),
                                "fp": observe.fingerprint(text), "repeated": False, "before_task": not o.task, "answer": None})
            term = next((x for x in own if who in (x.get("address"), x.get("id"))), {})
            return {"where": f"a card of {who}: {text[:160]}", "address": term.get("address") or who, "cwd": term.get("cwd"),
                    "text": text}
        # layer 11b: a command the guard held for the developer from one of this setup's agents is a prompt like any other
        held = observe.held_command(os.path.join(self.svc.store, ".need-rows.json"), ours) if getattr(self.svc, "store", None) else None
        if held:
            term = next((x for x in own if held["terminal"] in (x.get("address"), x.get("id"))), {})
            return {"where": f"{held['terminal']} was held running `{held['command'][:160]}`, for the developer to run or leave",
                    "address": term.get("address") or held["terminal"], "cwd": term.get("cwd"), "text": held["why"]}
        return None

    def task_id(self, ref):
        return observe.task_row_id(self.snapshot().get("tasks"), ref)

    def find_tasks(self, folder, since):
        """The folder's tasks made since `since`, oldest listed first."""
        return [t for t in self.tasks(folder)
                if (t.get("created") or 0) / (1000 if (t.get("created") or 0) > 1e11 else 1) >= since - 5]

    def find_task(self, folder, since):
        found = self.find_tasks(folder, since)
        return found[0] if found else None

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
    def settle(self, o, folder):
        """The look at a setup's end: a prompt check still open (an agent that turned blocked just now, a list or a screen
        that couldn't be read) goes through the same polling as the loop's, so a persistent dialog is waited out to
        "stopped on a prompt" instead of ending as unresolved at 0 of its 90 seconds. What is still open at the end of
        that wait stays open, and the run never passes."""
        until = time.time() + HELD_S + 4 * POLL_S
        while not o.stopped_on_prompt:
            where = self.prompt_now(o)
            if where:
                self.stop_on_prompt(o, where)
                return
            if not (self.held_since or self.unread or self.terminals_unread) or time.time() > until:
                return
            time.sleep(POLL_S)

    def finish_setup(self, o, setup, folder, chat):
        self.settle(o, folder)   # the last look at the prompts: nothing scans again after it
        o.unresolved = [] if o.stopped_on_prompt else self.unresolved_checks()   # open checks: no pass (setups.py)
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
            # the last look at its asks and its commit, before its agents are closed
            self.note_asks(o, raw)
            self.read_asks(o, setup, folder, self.snapshot(), tid)
            self.read_reach(o, folder, None, raw)
            if o.reach:
                o.reach["final"] = True   # a saved run without it was never read at its end (setups.judge_questions)
            if not o.merged_at:
                self.stop_task(o, tid)
        if setup.get("setting") and o.setting:
            self.read_setting(o, setup, folder, self.snapshot())   # the last look: the verdict is graded from it, not an earlier match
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
        left = slots.strays(self.slot.root)   # anything in the slot's worktrees folder that git doesn't list under a clone
        if left:
            raise slots.SlotError("not made by this runner, left for you to look at: " + ", ".join(left[:5]))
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
        """What this run left, by exact names: each clone it reset, back to its starting commit (not the remote main its
        landed tasks moved on), which removes its tasks' worktrees through git, and then the empty folders of the slot's
        worktrees folder. Nothing is deleted by pattern or outside the slot, and the clone folders stay: they are the
        trusted ones."""
        if not self.keep:
            for folder, start in self.clones.items():
                try:
                    slots.reset_clone(folder, self.repo.url, start)
                except (slots.SlotError, subprocess.SubprocessError) as e:
                    log("a clone wasn't reset (the next run resets it):", e)
            try:
                slots.tidy_worktrees(self.slot.root, self.worktrees_before)
            except slots.SlotError as e:
                log("the worktrees folder wasn't tidied:", e)


def reviewer_arg(text):
    """--reviewer claude:sonnet or codex:gpt-6-luna:low -> the reviewer setting."""
    parts = text.split(":")
    if len(parts) not in (2, 3) or parts[0] not in ("claude", "codex") or not parts[1]:
        raise argparse.ArgumentTypeError("AGENT:MODEL[:EFFORT], agent claude or codex")
    return {"agent": parts[0], "model": parts[1], **({"effort": parts[2]} if len(parts) == 3 and parts[2] else {})}


def make_clones(folders, repo):
    """The folders a trust stop names must exist, so the developer can run `claude` in each: clone the missing ones, and
    nothing at all when none is missing. The scratch repo is made only when GitHub says there is none; an existing one
    is never reset or touched here. Starts no agent and writes no trust. The caller holds the slot's locks meanwhile."""
    missing = [f for f in folders if not os.path.isdir(os.path.join(f, ".git"))]
    if not missing:
        return
    try:
        repo.create_if_missing()
        for f in missing:
            slots.ready_clone(f, repo.url)
    except Exception as e:  # the stop above already said what to trust: this only helps
        print(f"(the folders could not be cloned for you: {type(e).__name__}: {e})", file=sys.stderr)


def scratch_lock(slug):
    """The lock file of one scratch repository: every run on it, whatever its test folder, takes it (slots.py)."""
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, ".cache", "e2e-locks", slug.replace("/", "-") + ".lock")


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
    home = os.environ.get("HOME") or os.path.expanduser("~")   # the throwaway gives its agents this home (throwaway.py)
    repo = Scratch()
    try:
        slot = slots.prepare(TEST_FOLDER, [s["name"] for s in picked], log, slots.claude_record(home),
                             scratch_lock=scratch_lock(repo.slug))   # waits for a free slot, then reads the record
    except slots.TrustStop as e:
        try:
            print(e, file=sys.stderr)
            make_clones(e.folders, repo)   # under the slot's lock
        finally:
            e.slot.release()
        return 2
    except slots.SlotError as e:
        print(e, file=sys.stderr)
        return 2
    try:
        r = Run(picked, os.path.abspath(a.out), slot, a.keep, a.reviewer, repo)
        try:
            r.go()
        finally:
            r.cleanup()
            slots.retire_run(slot)   # the throwaway service and its agents are gone: nothing of this run is left to find
    finally:
        slot.release()
    log("report:", os.path.join(r.out, "report.md"))
    return exit_code(r.results)


def exit_code(results):
    """0 when no setup failed. A setup that is UNPROVEN, reached the developer's step or was not run is no failure and
    not a pass: its result is None, so it is not counted either way (README.md)."""
    return 0 if all(o.result and o.result[0] is not False for o in results) else 1


if __name__ == "__main__":
    sys.exit(main())
