"""dmalis/shepherdr#563: the Scheduled menu's Resume, Run now and Pause through the real service's action (POST
/api/action, type "automation"), as the web app sends them: the answer the app gets back is the CLI's own, a refusal
as {ok: false, error} without the command the app can't run. The service runs for real on a throwaway Shepherdr
(harness.Throwaway: stand-ins for hc and gh); shepherdr-task for the action is a stand-in (SHEPHERDR_HERDR_TASK) that
answers as the real one does and keeps what it was asked."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import harness

import json
import os
import shutil
import subprocess
import time
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@unittest.skipUnless(shutil.which("bun"), "the service needs bun")
class ScheduledMenu(unittest.TestCase):

    def setUp(self):
        self.t = harness.Throwaway(name="sched")
        self.addCleanup(self.t.close)
        self.answer, self.asked = os.path.join(self.t.root, "answer.json"), os.path.join(self.t.root, "asked")
        self.fake = self.t._script("shepherdr-task-for-actions",
                                   f'printf \'%s\\n\' "$*" >> "{self.asked}"\ncat "{self.answer}"\n'
                                   f'[ -e "{self.answer}.fail" ] && exit 1\nexit 0')
        log = open(os.path.join(self.t.root, "service.log"), "w")
        self.addCleanup(log.close)
        for tries in range(3):
            self.service = subprocess.Popen(["bun", "service/main.ts"], cwd=ROOT, env=self.t.env(SHEPHERDR_HERDR_TASK=self.fake),
                                            stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            if self.ready():
                break
            self.service.kill()
            self.service.wait()
            self.t.port = harness.free_port()  # taken before the service bound it: again on a new one
        else:
            self.fail(f"the service never answered: {self.log()}")
        self.addCleanup(self.stop)

    def stop(self):
        self.service.terminate()
        try:
            self.service.wait(10)
        except subprocess.TimeoutExpired:
            self.service.kill()
            self.service.wait()

    def log(self):
        with open(os.path.join(self.t.root, "service.log")) as f:
            return f.read()[-3000:]

    def token(self):
        with open(os.path.join(self.t.data, "token")) as f:
            return f.read().strip()

    def ready(self):
        until = time.time() + 30
        while time.time() < until and self.service.poll() is None:
            try:
                if os.path.exists(os.path.join(self.t.data, "token")):
                    self.post({"type": "nothing-here"})
                    return True
            except OSError:
                pass
            time.sleep(0.2)
        return False

    def post(self, body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.t.port}/api/action", data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self.token()}", "x-shepherdr": "1", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode() or "null")
        except urllib.error.HTTPError as e:
            with e:
                return {"status": e.code, "body": e.read().decode()}

    def says(self, answer, fail=False):
        with open(self.answer, "w") as f:
            json.dump(answer, f)
        if fail:
            open(self.answer + ".fail", "w").close()
        elif os.path.exists(self.answer + ".fail"):
            os.remove(self.answer + ".fail")

    def autos(self):
        """What the action asked of shepherdr-task (the service asks it other things too: feedback, triage)."""
        with open(self.asked) as f:
            return [x for x in f.read().split("\n") if x.startswith("auto ") or x.startswith("--on ")]

    def menu(self, op, machine=""):
        folder = os.path.join(self.t.root, "app")
        return self.post({"type": "automation", "op": op, "id": f"{machine}|{folder}|1", "place": "p:sp1", "name": "Sweep"})

    def test_a_refused_resume_comes_back_as_the_actions_error_in_the_clis_words(self):
        self.says({"error": "“Sweep” can't resume: the space sp1 was removed. Nothing was changed: move it to a live space "
                            "(/opt/x/shepherdr-task auto edit APP-A1 --space <space id> --folder /w/app), then resume it."}, fail=True)
        self.assertEqual(self.menu("resume"), {"ok": False, "error": "“Sweep” can't resume: the space sp1 was removed. "
                                                                    "Nothing was changed: move it to a live space, then resume it."}, self.log())
        self.assertEqual(self.autos(), [f"auto resume 1 --folder {os.path.join(self.t.root, 'app')} --json"])

    def test_a_resume_says_what_it_did_and_run_now_and_pause_say_yes(self):
        self.says({"id": 1, "active": False, "still_paused": "still paused by hand",
                   "said": "“Sweep” is back in the space “Shop”, but it is still paused by hand: resume it again to run it."})
        self.assertEqual(self.menu("resume"), {"ok": True, "still": True,
                                               "said": "“Sweep” is back in the space “Shop”, but it is still paused by hand: resume it again to run it."})
        self.says({"id": 1, "active": True})
        self.assertEqual(self.menu("run", machine="vm"), {"ok": True}, self.log())  # it ran: no "A schedule can't do that."
        self.assertEqual(self.menu("pause"), {"ok": True})
        self.assertEqual([a.split(" --folder")[0] for a in self.autos()], ["auto resume 1", "--on vm auto run-now 1", "auto pause 1"])


if __name__ == "__main__":
    unittest.main()
