"""shepherdr-task's one log (logs.py, layer 4b): JSON Lines in the format test/fixtures/log-line.json names, with the task
and the cause on each line, kept under a size bound by rotation, written by several processes at once, never failing
the work it records."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
sys.path.insert(0, BIN)
from shepherdr_task import logs  # noqa: E402

with open(os.path.join(ROOT, "test", "fixtures", "log-line.json"), encoding="utf-8") as _f:
    FORMAT = json.load(_f)


def read(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(x) for x in f.read().splitlines()]


class OneLog(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "tasks.jsonl")
        self.addCleanup(logs.setup, "shepherdr-task")

    def test_a_line_is_the_one_format_with_the_task_and_the_cause(self):
        logs.setup("scheduler")
        logs.info("task started", task="SHOP-2", cause="its schedule", folder=self.dir, automation="nightly")
        logs.warn("slow", folder=self.dir)
        logs.error("couldn't read it", cause=ValueError("not a list"), folder=self.dir)
        a, b, c = read(self.path)
        self.assertEqual(list(a)[:len(FORMAT["keys"])], FORMAT["keys"])
        self.assertEqual((a["proc"], a["pid"], a["task"], a["cause"], a["msg"], a["automation"]),
                         ("scheduler", os.getpid(), "SHOP-2", "its schedule", "task started", "nightly"))
        self.assertRegex(a["at"], FORMAT["at"])
        self.assertEqual([a["level"], b["level"], c["level"]], FORMAT["levels"])
        self.assertEqual((b["task"], b["cause"]), (None, None), "a line about no task still says so")
        self.assertEqual(c["cause"], "ValueError: not a list")

    def test_a_field_never_overwrites_the_format_and_a_long_text_is_cut(self):
        logs.info("x" * 50000, folder=self.dir, level_="kept", proc="not me", at=1)
        line, = read(self.path)
        self.assertEqual((line["proc"], line["level_"]), ("shepherdr-task", "kept"))
        self.assertRegex(line["at"], FORMAT["at"])
        self.assertLess(len(line["msg"]), 10000)

    def test_secrets_are_redacted_in_a_field_by_its_name_and_in_any_text_by_its_shape(self):
        for said, _ in FORMAT["redacted_text"]:
            logs.error(said, cause=ValueError(said), folder=self.dir, detail=said)
        logs.info("fields", folder=self.dir, **FORMAT["redacted_fields"]["in"])
        *lines, fields = read(self.path)
        for (_, kept), line in zip(FORMAT["redacted_text"], lines):
            self.assertEqual((line["msg"], line["cause"], line["detail"]), (kept, "ValueError: " + kept, kept))
        self.assertEqual({k: v for k, v in fields.items() if k not in FORMAT["keys"]}, FORMAT["redacted_fields"]["out"])

    def test_the_log_file_is_its_owners_alone(self):
        self.addCleanup(os.umask, os.umask(0))
        logs.info("new", folder=self.dir)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        os.chmod(self.path, 0o644)
        logs.info("an older file", folder=self.dir)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_the_log_is_bounded_and_the_newest_lines_are_kept(self):
        with mock.patch.object(logs, "MAX_BYTES", 1000), mock.patch.object(logs, "KEEP", 2):
            for n in range(200):
                logs.info(f"line {n}", folder=self.dir)
        files = sorted(f for f in os.listdir(self.dir) if not f.endswith(".lock"))
        self.assertEqual(files, ["tasks.jsonl", "tasks.jsonl.1", "tasks.jsonl.2"])
        for f in files:
            self.assertLessEqual(os.path.getsize(os.path.join(self.dir, f)), 1000, f)
        newest = read(self.path)
        self.assertEqual(newest[-1]["msg"], "line 199")
        older = read(self.path + ".1")
        self.assertEqual(int(older[-1]["msg"].split()[1]) + 1, int(newest[0]["msg"].split()[1]), "no line lost at a rotation")

    def test_processes_writing_at_once_lose_no_line_to_each_others_rotation(self):
        code = os.path.join(self.dir, "writer.py")
        with open(code, "w") as f:
            f.write("import sys\nsys.path.insert(0, sys.argv[1])\nfrom shepherdr_task import logs\n"
                    "logs.MAX_BYTES, logs.KEEP = 20000, 50\nfor n in range(200):\n"
                    "    logs.info(f'{sys.argv[3]}-{n}', folder=sys.argv[2])\n")
        ps = [subprocess.Popen([sys.executable, code, BIN, self.dir, str(i)]) for i in range(4)]
        self.assertEqual([p.wait(timeout=60) for p in ps], [0] * 4)
        got = [x["msg"] for f in os.listdir(self.dir) if f.startswith("tasks.jsonl") and not f.endswith(".lock")
               for x in read(os.path.join(self.dir, f))]
        self.assertEqual(sorted(got), sorted(f"{i}-{n}" for i in range(4) for n in range(200)))

    def test_logging_never_stops_the_work_it_records(self):
        blocked = os.path.join(self.dir, "a-file")
        open(blocked, "w").close()
        out = io.StringIO()
        with redirect_stdout(out):
            logs.info("nowhere to go", folder=os.path.join(blocked, "logs"), odd=object())
        self.assertEqual(out.getvalue(), "")

    def test_a_long_running_process_also_says_each_line_on_its_own_output(self):
        """herdr-core's terminal, journald or launchd keep their own copy: the same line."""
        logs.setup("scheduler", echo=True)
        out = io.StringIO()
        with redirect_stdout(out):
            logs.info("scheduler watching", folder=self.dir)
        self.assertEqual([json.loads(x) for x in out.getvalue().splitlines()], read(self.path))

    def test_a_test_store_keeps_its_log_beside_it_and_the_install_keeps_it_in_the_state_folder(self):
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_STORE": self.dir}):
            self.assertEqual(logs.path(), os.path.join(self.dir, ".logs", "tasks.jsonl"))
        with mock.patch.dict(os.environ):
            os.environ.pop("SHEPHERDR_TASK_STORE", None)
            self.assertEqual(logs.path(), os.path.join(os.path.expanduser("~"), ".local", "state", "shepherdr", "logs",
                                                       "tasks.jsonl"))

    def test_a_command_that_crashes_leaves_a_line_with_its_cause(self):
        """Every process writes through the one log: a detached run's traceback is no longer a file of its own."""
        from shepherdr_task import cli, urgent
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_STORE": self.dir}), \
                mock.patch.object(urgent, "refusal", side_effect=RuntimeError("boom")), \
                mock.patch.object(sys, "argv", ["shepherdr-task", "tick"]):
            with self.assertRaises(RuntimeError):
                cli.main()
        line, = read(os.path.join(self.dir, ".logs", "tasks.jsonl"))
        self.assertEqual((line["proc"], line["level"], line["cause"]), ("tick", "error", "RuntimeError: boom"))
        self.assertTrue(re.search(r"Traceback", line["trace"]))


if __name__ == "__main__":
    unittest.main()
