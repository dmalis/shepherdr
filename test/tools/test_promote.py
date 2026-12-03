"""Stable moves up by promote, and goes back (tools/sync/promote.py; docs/specs/channels.md, "Phase 2, part 1"):
the developer's one-use yes, refused for an agent; promote's gates (Insiders' healthy hours, the end-to-end run) read
from the settings with their source; Stable's settle of main's tip once Insiders is installed; back to the install
before the last promote, its record kept."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import json  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "test", "tools"))
import syncworld  # noqa: E402
from sync import gate, install, merged, promote, proof, state, walk  # noqa: E402
from sync.state import Refused  # noqa: E402

git = syncworld.git
TAG = "insiders-3.2.31-1"
PERSON = [(4242, "bash", {}), (1, "systemd", {})]     # a terminal of the developer's own: no agent above it
AGENT = [(4242, "bash", {}), (4000, "claude", {}), (1, "systemd", {})]
SETUPS = ["hands-off", "careful", "mvp", "ask-first", "main-breaks", "questions", "settings-by-talk"]


def ago(hours):
    return state.stamp(time.time() - hours * 3600)


class Promote(syncworld.World):
    """The sync world's Stable on v3.2.21, Insiders installed on the same scratch home, and an Insiders tag on our
    patch (main0), which Insiders installed healthily."""

    def setUp(self):
        super().setUp()
        L = state.layout()
        self.iroot = L.channel_root("insiders", self.root)
        os.makedirs(self.iroot, exist_ok=True)
        with open(os.path.join(self.iroot, "channel.json"), "w") as f:
            json.dump({"channel": "insiders"}, f)
        git(self.ours, "tag", TAG, self.main0)
        git(self.ours, "push", "-q", "origin", TAG)
        self.pi = state.Paths(self.root, channel="insiders")
        self.insiders(installs=[{"sha": self.main0, "at": ago(50), "tag": TAG, "path": "install-merged"}])
        self.settings = os.path.join(self.tmp, "settings.json")
        self.set_settings({})
        self.out = os.path.join(self.tmp, "e2e")
        # the rollback's proof installs the tag for real (test_proof.py): here its answer, and the commits it was asked
        self.proofs = []
        self.proof_fails = None

        def down_proof(repo, sha, base):
            self.proofs.append((sha, base))
            if self.proof_fails:
                raise proof.Failed("Stable's reader", self.proof_fails)
            return {"lists": 2, "tasks": 34, "steps": 1}
        p = mock.patch.object(proof, "down_proof", down_proof)
        p.start()
        self.addCleanup(p.stop)

    # --- the world ---
    def insiders(self, **kw):
        with state.locked(self.pi) as st:
            st.update(kw)

    def set_settings(self, channels):
        with open(self.settings, "w") as f:
            json.dump({"everywhere": {"channels": channels}} if channels else {}, f)

    def e2e(self, sha=None, results=None, dirty=False):
        os.makedirs(self.out, exist_ok=True)
        src = (sha or self.main0)[:9] + ", on main's " + (sha or self.main0)[:9] + (", with changes not committed" if dirty else "")
        res = results or {n: {"pass": True, "why": "landed"} for n in SETUPS}
        with open(os.path.join(self.out, "report.json"), "w") as f:
            json.dump({"source": src, "setups": [{"setup": n, "result": r} for n, r in res.items()]}, f)
        return self.out

    def allow(self, what=TAG, procs=PERSON):
        return promote.allow(self.p, self.wt, what, env={}, procs=procs, live=False)

    def allow_main(self, sha, run=None):
        return promote.allow(self.p, self.wt, "main", env={}, procs=PERSON, live=False, run=run or self.RUN, sha=sha)

    def promote(self, run=None, e2e=None):
        return promote.promote(self.p, run or self.RUN, self.space, self.wt, TAG, e2e=e2e, settings_path=self.settings)

    def held(self, fn, *a, **kw):
        with self.assertRaises(Refused) as e:
            fn(*a, **kw)
        return e.exception

    # --- the developer's yes ---
    def test_an_agent_can_never_give_the_yes_and_nothing_is_written(self):
        e = self.held(self.allow, procs=AGENT)
        self.assertIn("only the developer can let Stable move", e.why)
        self.assertIn("claude", e.why)
        self.assertIsNone(self.st().get("stable_yes"))
        e = self.held(promote.allow, self.p, self.wt, TAG, env={"HC_TERMINAL_ID": "t1"}, procs=PERSON, live=False)
        self.assertIn("agent's", e.why)
        with mock.patch.object(promote.tasks_module("caller"), "chain", return_value=None):   # ancestry unreadable
            e = self.held(promote.allow, self.p, self.wt, TAG, env={}, procs=None, live=True)
        self.assertIn("can't be told", e.why, "fails closed")
        self.assertIsNone(self.st().get("stable_yes"))

    def test_the_yes_from_the_pipeline_command_refuses_an_agents_terminal(self):
        code, out = self.sync("allow-stable", TAG, env={"HC_TERMINAL_ID": "t-agent"})
        self.assertEqual(code, 1)
        self.assertIn("only the developer", out["why"])
        self.assertIsNone(self.st().get("stable_yes"))

    def test_the_yes_names_the_tags_exact_commit(self):
        out = self.allow()
        self.assertEqual((out["yes"]["what"], out["yes"]["tag"], out["yes"]["sha"]), ("promote", TAG, self.main0))
        self.assertIn(f"Stable may move up to {TAG}", out["says"])
        e = self.held(self.allow, "insiders-9.9.9-1")
        self.assertIn("isn't on the fork", e.why)
        e = self.held(self.allow, "ours-3.2.31-4")
        self.assertIn("isn't an Insiders install tag", e.why)

    # --- promote's gates ---
    def test_promote_without_the_developers_yes_is_held_with_their_command(self):
        e = self.held(self.promote, e2e=self.e2e())
        self.assertEqual((e.fields["outcome"], e.fields["kind"], e.fields["gate"]), ("held", "permission", "developer-yes"))
        self.assertIn(f"tools/pipeline allow-stable {TAG}", e.why)
        self.assertEqual(self.st()["phase"], None, "nothing written")

    def test_promote_pins_the_tags_commit_once_its_gates_hold(self):
        self.allow()
        out = self.promote(e2e=self.e2e())
        self.assertEqual((out["path"], out["candidate"]), ("promote", self.main0))
        self.assertEqual(out["gates"]["hours"]["need"], 48)
        self.assertEqual(out["gates"]["hours"]["source"], "default")
        st = self.st()
        self.assertEqual((st["phase"], st["candidate"], st["run"]["path"]), ("settled", self.main0, "promote"))
        self.assertEqual(install.policy(st, self.RUN), "ours", "installs as our merges do")
        self.assertEqual(st["stable_yes"]["used"]["run"], self.RUN)
        rec = st["promotions"][-1]
        self.assertEqual((rec["tag"], rec["sha"], rec["from"]["sha"]), (TAG, self.main0, self.v21))

    def test_a_rollback_that_isnt_proven_holds_the_promote_and_keeps_the_yes(self):
        """The audit: promote proves going back itself, from the exact tag to Stable's install, after writes."""
        self.allow()
        self.proof_fails = "Stable's install doesn't read every task the tag wrote (shop.json)"
        e = self.held(self.promote, e2e=self.e2e())
        self.assertEqual(e.fields["gate"], "promote-rollback")
        self.assertIn("shop.json", e.why)
        self.assertEqual(self.proofs, [(self.main0, self.v21)], "the tag's exact commit, back to Stable's install")
        self.assertEqual((self.st()["phase"], self.st()["stable_yes"]["used"]), (None, None))
        self.proof_fails = None
        out = self.promote(e2e=self.e2e())
        self.assertEqual(out["gates"]["rollback"], {"lists": 2, "tasks": 34, "steps": 1, "ok": True, "to": self.v21})
        self.assertEqual(self.st()["promotions"][-1]["gates"]["rollback"]["ok"], True, "kept in its record")

    def test_fewer_healthy_hours_than_the_setting_hold_and_say_its_source(self):
        self.allow()
        self.insiders(installs=[{"sha": self.main0, "at": ago(10), "tag": TAG}])
        e = self.held(self.promote, e2e=self.e2e())
        self.assertEqual((e.fields["outcome"], e.fields["gate"]), ("held", "promote-gates"))
        self.assertIn("of the 48 that Moving Stable up asks (channels.promote_hours, the default)", e.why)
        self.assertIsNone(self.st()["stable_yes"]["used"], "a held promote takes no yes")
        self.set_settings({"promote_hours": 8})            # the developer lowered it
        self.assertEqual(self.promote(e2e=self.e2e())["path"], "promote")

    def test_a_newer_insiders_install_starts_the_hours_again(self):
        other = git(self.space, "rev-parse", "HEAD~1")
        self.insiders(installs=[{"sha": self.main0, "at": ago(100), "tag": TAG}, {"sha": other, "at": ago(90)}])
        had, why = promote.healthy_hours(self.root, self.main0)
        self.assertAlmostEqual(had, 10, delta=0.1)
        self.insiders(quarantine=[{"sha": self.main0, "step": "health", "at": ago(1)}])
        had, why = promote.healthy_hours(self.root, self.main0)
        self.assertIsNone(had)
        self.assertIn("failed in Insiders", why)

    def test_the_end_to_end_run_must_be_on_that_commit_and_every_setup_passed(self):
        self.allow()
        e = self.held(self.promote)
        self.assertIn("no end-to-end run was named", e.why)
        e = self.held(self.promote, e2e=self.e2e(sha=self.v21))
        self.assertIn("tested another commit", e.why)
        e = self.held(self.promote, e2e=self.e2e(dirty=True))
        self.assertIn("not committed", e.why)
        res = {n: {"pass": True, "why": "landed"} for n in SETUPS}
        res["careful"] = {"pass": None, "why": "reached the developer's Accept: its card waits"}
        res["questions"] = {"pass": None, "why": "unproven: the answer never came"}
        del res["mvp"]
        e = self.held(self.promote, e2e=self.e2e(results=res))
        self.assertIn("didn't pass mvp, questions", e.why)
        self.assertNotIn("careful", e.why, "a setup that ends at the developer's step, by design, passes")
        self.set_settings({"promote_e2e": False})          # the developer turned the end-to-end gate off
        self.assertEqual(self.promote()["path"], "promote")

    def test_the_runners_setups_are_read_from_this_checkout(self):
        self.assertEqual(promote.setup_names(ROOT), SETUPS)
        self.assertEqual(promote.setup_names(self.wt, self.main0), SETUPS, "a commit without the runner: this checkout's")

    def test_the_yes_is_one_use(self):
        self.allow()
        self.promote(e2e=self.e2e())
        with state.locked(self.p) as st:
            st["phase"], st["lease"] = "healthy", None
            state.take_lease(st, "SYNC-2", self.space, owner=lambda *a: "done")
        e = self.held(self.promote, run="SYNC-2", e2e=self.e2e())
        self.assertEqual(e.fields["gate"], "developer-yes")

    def test_a_tag_stable_runs_already_is_nothing_and_a_quarantined_one_held(self):
        self.edit(baseline={"sha": self.main0})
        self.assertEqual(self.promote()["path"], "nothing")
        self.edit(baseline={"sha": self.v21}, quarantine=[{"sha": self.main0, "step": "health", "at": ago(1)}])
        e = self.held(self.promote)
        self.assertEqual(e.fields["gate"], "promote-quarantine")

    def test_promote_never_moves_stable_down_and_keeps_its_yes(self):
        """Review round 1: a tag behind what Stable runs would install the older code over the newer task store,
        skipping the steps that keep its records: it is held, the yes unused (going back is a back)."""
        newer = self.our_merge("a.txt", "one, ours, newer\n")
        self.edit(baseline={"sha": newer, "tag": "ours-3.2.31-9"})
        self.allow()
        e = self.held(self.promote, e2e=self.e2e())
        self.assertEqual(e.fields["gate"], "promote-forward")
        self.assertIn("--back", e.why)
        st = self.st()
        self.assertEqual((st["phase"], st["stable_yes"]["used"]), (None, None))

    def test_an_install_of_main_behind_stable_is_held(self):
        newer = self.our_merge("a.txt", "one, ours, newer\n")
        self.edit(baseline={"sha": newer})
        self.allow_main(self.main0)
        e = self.held(merged.settle, self.p, self.RUN, self.space, self.wt)
        self.assertEqual(e.fields["gate"], "promote-forward")

    def test_a_run_that_took_over_a_settled_promote_needs_a_yes_of_its_own_before_anything_installs(self):
        """Review round 1: preflight can hand a settled candidate to a new run when its owner ended. The install
        checks, right before it begins, that the developer's yes is this run's own: the old run's is never reused."""
        self.allow()
        self.promote(e2e=self.e2e())
        with state.locked(self.p) as st:            # SYNC-2 adopts SYNC-1's settled promote, as preflight does
            st["lease"] = None
            state.take_lease(st, "SYNC-2", self.space, owner=lambda *a: "done")
            st["run"]["key"] = "SYNC-2"
        e = self.held(install.install, self.p, "SYNC-2", self.space, self.wt, self.main0, live=False, hostname="box-under-test")
        self.assertEqual((e.fields["gate"], e.fields["allow"]), ("developer-yes", TAG))
        st = self.st()
        self.assertEqual((st["phase"], st["stable_yes"]["used"]["run"]), ("settled", self.RUN), "nothing moved")
        # the same, when the install had begun but died before its update was asked for
        with state.locked(self.p) as st:
            state.set_phase(st, "installing")
            st["install"] = {"sha": self.main0, "baseline": self.v21, "ask": None}
        e = self.held(install.install, self.p, "SYNC-2", self.space, self.wt, self.main0, live=False, hostname="box-under-test")
        self.assertEqual(e.fields["gate"], "developer-yes")

    def test_an_install_of_main_needs_the_yes_its_own_run_took(self):
        with state.locked(self.p) as st:            # settled before this change, never through main_yes
            st["run"] = {"key": self.RUN, "folder": self.space, "path": install.OURS, "start": self.start}
            state.set_phase(st, "settled")
            st["candidate"] = self.main0
        e = self.held(install.install, self.p, self.RUN, self.space, self.wt, self.main0, live=False, hostname="box-under-test")
        self.assertEqual((e.fields["gate"], e.fields["allow"]), ("developer-yes", "main"))

    def test_promote_is_stables_only(self):
        e = self.held(promote.promote, self.pi, self.RUN, self.space, self.wt, TAG)
        self.assertIn("without --channel", e.why)

    # --- Stable's settle of main once Insiders is here ---
    def test_stables_settle_of_main_waits_for_the_developers_yes(self):
        e = self.held(merged.settle, self.p, self.RUN, self.space, self.wt)
        self.assertEqual((e.fields["kind"], e.fields["allow"]), ("permission", "main"))
        self.assertIn("tools/pipeline allow-stable main", e.why)
        self.assertIsNone(self.st()["phase"])

    def test_mains_yes_is_one_run_and_one_exact_commit(self):
        """The audit: the early move of main is one run, not a route. Its yes names the held run and the exact
        commit, never main's tip at the time; another run can't take it."""
        for kw in ({}, {"run": self.RUN}):
            with self.assertRaises(Refused) as e:
                promote.allow(self.p, self.wt, "main", env={}, procs=PERSON, live=False, **kw)
            self.assertEqual(e.exception.fields["outcome"], "stop")
        self.assertIsNone(self.st().get("stable_yes"), "nothing written")
        e = self.held(merged.settle, self.p, self.RUN, self.space, self.wt)
        self.assertIn(f"allow-stable main --run {self.RUN} --sha", e.why, "the hold names this run")
        self.allow_main(self.main0[:12], run="SYNC-9")
        self.assertEqual(self.st()["stable_yes"]["sha"], self.main0, "the full commit")
        e = self.held(merged.settle, self.p, self.RUN, self.space, self.wt)
        self.assertEqual(e.fields["gate"], "developer-yes", "a yes for another run is not this run's")
        self.assertIsNone(self.st()["stable_yes"]["used"])

    def test_the_pending_move_stable_up_to_main_run_carries_on_with_the_yes(self):
        """A run of the one-time "Move Stable up to main" schedule, settled before this change and held at its
        permission, resumes (preflight says settled, the walk settles again): with the developer's yes for main it
        installs exactly the commit the yes named, even after main moved on."""
        self.edit(phase="settled", candidate=self.main0,
                  run={"key": self.RUN, "folder": self.space, "path": "install-merged", "start": self.start})
        named = self.main0
        self.allow_main(named)
        later = self.our_merge("a.txt", "one, ours, later\n")
        out = merged.settle(self.p, self.RUN, self.space, self.wt)
        self.assertEqual((out["path"], out["candidate"]), ("install-merged", named))
        self.assertNotEqual(named, later)
        st = self.st()
        self.assertEqual((st["phase"], st["candidate"]), ("settled", named))
        self.assertEqual(st["stable_yes"]["used"]["run"], self.RUN)
        out = merged.settle(self.p, self.RUN, self.space, self.wt)      # its own resume takes its yes again
        self.assertEqual(out["candidate"], named)

    def test_without_insiders_stables_settle_is_as_before(self):
        os.remove(os.path.join(self.iroot, "channel.json"))
        out = merged.settle(self.p, self.RUN, self.space, self.wt)
        self.assertEqual((out["path"], out["candidate"]), ("install-merged", self.main0))

    # --- back ---
    def promoted_record(self):
        self.edit(baseline={"sha": self.main0, "tag": "ours-3.2.31-5"},
                  promotions=[{"tag": TAG, "sha": self.main0, "run": "SYNC-0", "outcome": "installed",
                               "from": {"sha": self.v21, "version": "3.2.21", "tag": "ours-3.2.21-1"}}])

    def test_back_without_a_promote_or_the_yes_moves_nothing(self):
        e = self.held(promote.back, self.p, self.RUN, self.space, self.wt, live=False)
        self.assertIn("nothing to go back from", e.why)
        self.promoted_record()
        e = self.held(promote.back, self.p, self.RUN, self.space, self.wt, live=False)
        self.assertEqual((e.fields["gate"], e.fields["allow"]), ("developer-yes", "back"))

    def test_back_goes_to_the_install_before_the_promote_and_keeps_the_record(self):
        self.promoted_record()
        self.allow("back")

        def recover(p, run, folder, **kw):
            self.assertEqual(kw["point"], {"sha": self.v21, "version": "3.2.21", "tag": "ours-3.2.21-1"})
            self.assertEqual(kw["step"], promote.BACK_STEP)
            return {"outcome": "rolled-back", "baseline": self.v21, "quarantined": self.main0}
        with mock.patch.object(install, "recover", side_effect=recover):
            out = promote.back(self.p, self.RUN, self.space, self.wt, live=False)
        self.assertEqual(out["baseline"], self.v21)
        st = self.st()
        self.assertEqual(st["run"]["path"], "back")
        rec = st["promotions"][-1]
        self.assertEqual((rec["tag"], rec["outcome"], rec["back"]["to"]), (TAG, "installed", self.v21))
        snap = dict(st, phase="rolled-back")
        self.assertEqual(promote.back_words(snap),
                         f"Stable is back on ours-3.2.21-1, as the developer asked; {TAG} won't be moved up to again.")

    def test_the_last_promote_counts_only_while_stable_runs_it(self):
        self.promoted_record()
        self.assertEqual(promote.last_promote(self.st())["tag"], TAG)
        self.edit(baseline={"sha": self.v21})
        self.assertIsNone(promote.last_promote(self.st()))

    # --- the walk carries the move into every command it prints ---
    def test_the_walk_carries_promote_and_its_run_in_its_commands(self):
        w = walk.Walk(self.RUN, self.space, self.wt, root=self.root, promote=TAG, e2e="/x/e2e")
        self.assertIn(f"--promote {TAG} --e2e /x/e2e", w.call_again())
        self.assertIn(f"--promote {TAG}", w.again("install", "wait")["command"])
        self.assertIn("back", gate.WENT)
        self.assertIn("promote", gate.WENT)


if __name__ == "__main__":
    unittest.main()
