"""Fork #175: GitHub's Check runs its parts side by side and still runs every check it ran as one job. Pins what
the split relies on: every part is in the last job's needs (or a failed part could leave `check` green), that job runs
when a part failed, every browser check and both shell loops are still there, and the Python tests' three parts
leave no test file out."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)   # `tools.sync`, whichever folder the run starts in (tools/pipeline patch-tests runs it from test/)
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import glob  # noqa: E402
import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402

CHECK_YML = os.path.join(ROOT, ".github", "workflows", "check.yml")


def text():
    with open(CHECK_YML, encoding="utf-8") as f:
        return f.read()


def jobs(t):
    """{job id: its block}, read from the two-space keys under `jobs:` (no YAML library on the runner)."""
    body = t.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([\w-]+):\n", body)
    return dict(zip(parts[1::2], parts[2::2]))


def push_runs_for(path):
    """Whether a push to main that changes only `path` runs Check: its `on.push.paths-ignore`, read as the install gate
    reads it (tools/sync/gate.py)."""
    from tools.sync import gate
    return gate.ignored(path, gate.push_paths_ignore(text())) is not True


class PushFilter(unittest.TestCase):
    def test_every_file_the_install_step_ships_runs_check_on_a_push(self):
        """tools/sync/merged.py treats a path outside its skip list as shipped, and the install gate reads Check's result for
        that commit: a push Check skips would let the gate reuse the commit before's green. Every tracked file that rule
        calls shipped is asked (bun.lock and the SBOM with the rest), and what the installer lists."""
        from tools.sync import merged
        loader = importlib.machinery.SourceFileLoader("shepherdr_installer", os.path.join(ROOT, "bin", "shepherdr"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        scratch = tempfile.mkdtemp(prefix="check-filter-")
        self.addCleanup(shutil.rmtree, scratch, True)
        shipped = sorted({os.path.relpath(src, ROOT) for _, _, src in mod.source_items(ROOT, scratch)})
        self.assertGreater(len(shipped), 50)
        tracked = subprocess.run(["git", "-C", ROOT, "ls-files", "-z"], capture_output=True, text=True, check=True).stdout
        shipped = set(shipped) | {f for f in tracked.split("\0") if f}
        self.assertTrue({"bun.lock", "sbom.spdx.json", "THIRD_PARTY_NOTICES.txt"} <= shipped)
        self.assertEqual(sorted(f for f in shipped if not merged.installs_nothing(f) and not push_runs_for(f)), [])

    def test_a_push_of_only_docs_is_still_not_checked_again(self):
        for f in ("README.md", "docs/develop.md", "CHANGELOG.md"):
            self.assertFalse(push_runs_for(f), f)
        for f in ("bin/shepherdr", "THIRD_PARTY_NOTICES.txt", "templates/worker.md", "mods/artifacts/ARTIFACTS.md", "tools/supply-chain"):
            self.assertTrue(push_runs_for(f), f)


FAKE_GH = r'''#!/bin/bash
# the jobs API, as the step sees it: each call answers with the next listing file (the last one again after that),
# filtered by the --jq the step passes, as gh does
dir=$(dirname "$0")
n=$(( $(cat "$dir/calls" 2>/dev/null || echo 0) + 1 ))
echo "$n" > "$dir/calls"
[ -n "$FAKE_GH_DELAY" ] && /bin/sleep "$FAKE_GH_DELAY"
filter=""
while [ $# -gt 0 ]; do
  [ "$1" = --jq ] && { filter=$2; shift; }
  shift
done
f="$dir/listing-$n.json"
[ -f "$f" ] || f="$dir/listing-last.json"
case "$(cat "$f")" in
  FAIL) echo "gh: HTTP 502" >&2; exit 1 ;;
  "ERR "*) sed 's/^ERR //' "$f" >&2; exit 1 ;;   # gh's own words for an error
  HANG) /bin/sleep 30; exit 1 ;;
esac
jq -r "$filter" "$f"
'''

FAKE_SLEEP = '#!/bin/bash\necho "$1" >> "$(dirname "$0")/slept"\n'


PARTS_NAMED = ("build", "web", "gate", "python", "installer", "flow", "browser", "supply-chain")


def named(**given):
    """The step's RESULTS: each part named, "success" unless given."""
    return " ".join(f"{p}={given.get(p.replace('-', '_'), 'success')}" for p in PARTS_NAMED)


PASSED = named()


def job(name, status, conclusion):
    return {"name": name, "status": status, "conclusion": conclusion}


class FinalJob(unittest.TestCase):
    """The `check` job's step, its real script run against a jobs listing we feed it (a fake gh and sleep first on PATH):
    #917, a job GitHub still lists as running while every `needs` result is success."""

    def run_step(self, *listings, results=PASSED, **env):
        """Every job left its mark unless `env` says otherwise (a matrix job: its matrix's size; PYTHON_MARKS,
        BROWSER_MARKS, SUPPLY_MARKS). The listings in the order GitHub gives them (a list of jobs, "FAIL" for a 502, "ERR <gh's words>" for another
        error, "HANG" for no answer): the step's
        (exit code, its output, how many seconds it slept in all, how many times it read the listing); `env` adds to the
        step's environment (FAKE_GH_DELAY: seconds each read takes, WAIT_LIMIT: the step's wait, READ_LIMIT: one read's, in seconds)."""
        import json
        script = re.search(r"(?ms)- name: every part passed\n.*?        run: \|\n(.*)\Z", jobs(text())["check"]).group(1)
        script = re.sub(r"(?m)^          ", "", script)
        d = tempfile.mkdtemp(prefix="check-step-")
        self.addCleanup(shutil.rmtree, d, True)
        for name, body in (("gh", FAKE_GH), ("sleep", FAKE_SLEEP)):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(body)
            os.chmod(os.path.join(d, name), 0o755)
        for i, listing in enumerate(listings, 1):
            name = "listing-last.json" if i == len(listings) else f"listing-{i}.json"
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(listing if isinstance(listing, str) else json.dumps({"jobs": listing}))
        p = tempfile.NamedTemporaryFile("w", suffix=".sh", dir=d, delete=False)
        p.write(script)
        p.close()
        self.assertEqual(subprocess.run(["bash", "-n", p.name]).returncode, 0)
        marks = dict(PARTS="8", CODE="true", PYTHON_MARKS="3 3 3", BROWSER_MARKS="2 2", SUPPLY_MARKS="ok ok ok")
        env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"], RESULTS=results, GH_TOKEN="x", TMPDIR=d,
                   JOBS="repos/o/r/actions/runs/1/attempts/1/jobs?per_page=100", **{**marks, **env})
        began = time.monotonic()
        r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", p.name], env=env, capture_output=True, text=True, timeout=60)
        self.elapsed = time.monotonic() - began
        def read(name):
            try:
                with open(os.path.join(d, name), encoding="utf-8") as f:
                    return f.read().split()
            except FileNotFoundError:
                return []
        return r.returncode, r.stdout + r.stderr, sum(int(s) for s in read("slept")), len(read("calls")) and int(read("calls")[0])

    def test_every_job_passed(self):
        code, out, slept, _ = self.run_step([job("build", "completed", "success"), job("check", "in_progress", None)])
        self.assertEqual(code, 0, out)
        self.assertEqual(slept, 0)

    def test_a_job_still_listed_as_running_that_then_completes_with_success_passes(self):
        # the run of #915 and #916: every `needs` result was success, the listing still read the flow check as in_progress
        running = [job("build", "completed", "success"), job("flow", "in_progress", None), job("check", "in_progress", None)]
        done = [job("build", "completed", "success"), job("flow", "completed", "success"), job("check", "in_progress", None)]
        code, out, slept, calls = self.run_step(running, running, done)
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, 3)
        self.assertGreater(slept, 0)

    def test_a_job_that_completes_with_failure_fails_and_is_named(self):
        running = [job("flow", "in_progress", None), job("check", "in_progress", None)]
        failed = [job("flow", "completed", "failure"), job("check", "in_progress", None)]
        code, out, _, _ = self.run_step(running, failed)
        self.assertEqual(code, 1, out)
        self.assertIn("a part of the check didn't pass", out)
        self.assertIn("flow: failure", out)
        self.assertNotIn("not finished", out)

    def test_a_failed_job_fails_at_once_without_waiting_for_another_still_running(self):
        listing = [job("flow", "completed", "failure"), job("web", "in_progress", None), job("check", "in_progress", None)]
        code, out, slept, calls = self.run_step(listing)
        self.assertEqual(code, 1, out)
        self.assertEqual((slept, calls), (0, 1))

    def test_a_skipped_or_cancelled_job_is_not_a_pass(self):
        for conclusion in ("skipped", "cancelled", "timed_out"):
            code, out, _, _ = self.run_step([job("flow", "completed", conclusion), job("check", "in_progress", None)])
            self.assertEqual(code, 1, conclusion)
            self.assertIn(f"flow: {conclusion}", out)

    def test_a_job_that_never_completes_fails_as_not_finished_after_about_two_minutes(self):
        running = [job("build", "completed", "success"), job("flow", "in_progress", None), job("check", "in_progress", None)]
        code, out, slept, calls = self.run_step(running)
        self.assertEqual(code, 1, out)
        self.assertIn("is not finished", out)
        self.assertIn("flow: in_progress", out)
        self.assertNotIn("didn't pass", out)
        self.assertGreaterEqual(slept, 100)
        self.assertLessEqual(slept, 150)
        self.assertGreater(calls, 3)

    def test_a_slow_listing_does_not_stretch_the_wait(self):
        # the wait is the clock's, not a count of reads: reads of 2 s each with a 3 s wait end by the 3 s, the second read
        # cut short at what is left, not run its whole 2 s after the wait
        running = [job("flow", "in_progress", None), job("check", "in_progress", None)]
        code, out, _, calls = self.run_step(running, FAKE_GH_DELAY="2", WAIT_LIMIT="3")
        self.assertEqual(code, 1, out)
        self.assertIn("is not finished", out)
        self.assertLessEqual(calls, 3)
        self.assertLess(self.elapsed, 4.5)
        self.assertIn("flow: in_progress", out)

    def test_a_queued_job_counts_as_not_finished_too(self):
        code, out, _, _ = self.run_step([job("flow", "queued", None), job("check", "in_progress", None)])
        self.assertEqual(code, 1, out)
        self.assertIn("flow: queued", out)

    def test_a_listing_that_fails_once_is_read_again(self):
        code, out, _, calls = self.run_step("FAIL", [job("build", "completed", "success"), job("check", "in_progress", None)])
        self.assertEqual((code, calls), (0, 2), out)

    def test_a_listing_github_cannot_serve_never_fails_a_run_whose_parts_all_passed(self):
        # #832: three green pull requests failed on two minutes of HTTP 502; it is still read again for those two minutes
        code, out, slept, calls = self.run_step("FAIL")
        self.assertEqual(code, 0, out)
        self.assertIn("::warning::", out)
        self.assertIn("couldn't serve", out)
        self.assertGreaterEqual(slept, 100)
        self.assertGreater(calls, 3)

    def test_each_way_github_fails_to_answer_counts_the_same(self):
        for words in ("gh: Server Error (HTTP 500)", "gh: HTTP 503", "gh: HTTP 504", "gh: HTTP 429",
                      "gh: API rate limit exceeded for installation ID 1. (HTTP 403)",
                      "error connecting to api.github.com",
                      'Get "https://api.github.com/repos/o/r": dial tcp: i/o timeout', "unexpected EOF",
                      # gh's whole words when a gateway's page, a plain line or nothing comes instead of JSON: no status
                      "invalid character '<' looking for beginning of value",
                      "invalid character 'u' looking for beginning of value", "unexpected end of JSON input"):
            code, out, _, _ = self.run_step("ERR " + words)
            self.assertEqual(code, 0, f"{words}: {out}")
            self.assertIn(words, out)   # gh's own words stay in the log

    def test_a_listing_refused_for_the_checks_own_fault_still_fails(self):
        # a wrong address or a lost permission would otherwise leave the listing unread on every run, unseen
        for words in ("gh: Not Found (HTTP 404)", "gh: Resource not accessible by integration (HTTP 403)",
                      "gh: Bad credentials (HTTP 401)", "failed to parse jq expression"):
            code, out, _, _ = self.run_step("ERR " + words)
            self.assertEqual(code, 1, f"{words}: {out}")
            self.assertIn("GitHub didn't list this run's jobs", out)

    def test_a_listing_that_stops_being_served_passes_and_says_what_it_last_showed(self):
        running = [job("flow", "in_progress", None), job("check", "in_progress", None)]
        code, out, _, _ = self.run_step(running, running, "FAIL")
        self.assertEqual(code, 0, out)
        self.assertIn("::warning::", out)
        self.assertIn("flow: in_progress", out)

    def test_a_listing_that_stops_answering_passes_too(self):
        running = [job("flow", "in_progress", None), job("check", "in_progress", None)]
        code, out, _, _ = self.run_step(running, "HANG", WAIT_LIMIT="4", READ_LIMIT="1")
        self.assertEqual(code, 0, out)
        self.assertIn("::warning::", out)
        self.assertLess(self.elapsed, 6)

    def test_a_listing_that_never_answers_passes(self):
        code, out, _, _ = self.run_step("HANG", WAIT_LIMIT="2")
        self.assertEqual(code, 0, out)
        self.assertIn("::warning::", out)

    def test_a_failed_job_shown_after_502s_still_fails(self):
        failed = [job("flow", "completed", "failure"), job("check", "in_progress", None)]
        code, out, _, _ = self.run_step("FAIL", "FAIL", failed)
        self.assertEqual(code, 1, out)
        self.assertIn("flow: failure", out)

    def test_a_part_that_did_not_succeed_fails_even_with_the_listing_down(self):
        for res in (named(web="failure"), named(gate="cancelled"), named(build="skipped"), "", "  ",
                    " ".join(f"{p}=success" for p in PARTS_NAMED[:5])):
            code, out, _, calls = self.run_step("FAIL", results=res)
            self.assertEqual((code, calls), (1, 0), f"{res!r}: {out}")

    def test_the_browser_checks_and_the_installer_s_tests_skipped_for_a_docs_only_change_are_no_failure(self):
        # build's tools/ci-scope said "false": both jobs were skipped on purpose, in the results and in the listing (a skipped
        # matrix job may be listed under its name's template or its shard's name)
        for browser in ("browser checks of the built demo (${{ matrix.shard }})", "browser checks of the built demo (1 of 2)"):
            listing = [job("build", "completed", "success"), job(browser, "completed", "skipped"),
                       job("tests (installer)", "completed", "skipped"), job("check", "in_progress", None)]
            code, out, _, _ = self.run_step(listing, results=named(browser="skipped", installer="skipped"), CODE="false", BROWSER_MARKS="")
            self.assertEqual(code, 0, out)
        code, out, _, _ = self.run_step([job("build", "completed", "success")], results=named(installer="skipped"), CODE="false")
        self.assertEqual(code, 0, out)

    def test_no_other_skipped_job_passes_a_docs_only_run_s_listing(self):
        # the second look reads each job; GitHub has called a matrix successful whose job never ran, so a required job that the
        # listing shows as skipped fails even when the results (and the docs-only answer) said all was well
        for name in ("tests (repo rules and the rest)", "tests (shepherdr-task)", "one task's path, the same as on main (the flow check)",
                     "the test gate", "browser", "tests", "supply-chain / the inventory is current"):
            code, out, _, _ = self.run_step([job(name, "completed", "skipped"), job("check", "in_progress", None)],
                                            results=named(browser="skipped", installer="skipped"), CODE="false", BROWSER_MARKS="")
            self.assertEqual(code, 1, f"{name}: {out}")
            self.assertIn(f"{name}: skipped", out)

    def test_that_skip_passes_with_the_listing_down_when_the_other_jobs_left_their_marks(self):
        code, out, _, _ = self.run_step("FAIL", results=named(browser="skipped"), CODE="false", BROWSER_MARKS="")
        self.assertEqual(code, 0, out)
        self.assertIn("::warning::", out)
        code, out, _, _ = self.run_step("FAIL", results=named(browser="skipped"), CODE="false", BROWSER_MARKS="", PYTHON_MARKS="3 3")
        self.assertEqual(code, 1, out)
        self.assertIn("not every job left its mark", out)

    def test_a_skipped_part_is_a_failure_in_every_other_case(self):
        for res, env in ((named(browser="skipped"), dict(CODE="true")), (named(browser="skipped"), dict(CODE="")),
                         (named(browser="skipped"), dict(CODE="unknown")),
                         (named(installer="skipped"), dict(CODE="true")), (named(installer="skipped"), dict(CODE="")),
                         (named(python="skipped"), dict(CODE="false")), (named(build="skipped"), dict(CODE="false")),
                         (named(flow="skipped"), dict(CODE="false")), (named(supply_chain="skipped"), dict(CODE="false"))):
            code, out, slept, calls = self.run_step([job("build", "completed", "success")], results=res, **env)
            self.assertEqual((code, slept, calls), (1, 0, 0), f"{res} {env}: {out}")
            self.assertIn("didn't pass", out)

    def test_a_skipped_job_in_the_listing_is_a_failure_unless_the_change_is_docs_only(self):
        # a job skipped for another reason (a need that failed) shows as skipped in the listing too
        for env in (dict(CODE="true"), dict(CODE="")):
            code, out, _, _ = self.run_step([job("flow", "completed", "skipped"), job("check", "in_progress", None)], **env)
            self.assertEqual(code, 1, out)
            self.assertIn("flow: skipped", out)

    def test_a_failed_browser_check_still_fails_a_docs_only_run_s_listing(self):
        code, out, _, _ = self.run_step([job("browser", "completed", "failure"), job("check", "in_progress", None)],
                                        CODE="false")
        self.assertEqual(code, 1, out)
        self.assertIn("browser: failure", out)

    def test_a_job_that_never_ran_fails_when_there_is_no_listing_to_show_it(self):
        # GitHub has called a matrix successful whose job was cancelled before a runner took it: that job left no mark
        for marks in (dict(BROWSER_MARKS="2"), dict(BROWSER_MARKS=""), dict(PYTHON_MARKS="3 3"),
                      dict(PYTHON_MARKS=""), dict(SUPPLY_MARKS="ok  ok"), dict(SUPPLY_MARKS="  ")):
            code, out, _, _ = self.run_step("FAIL", **marks)
            self.assertEqual(code, 1, f"{marks}: {out}")
            self.assertIn("not every job left its mark", out)
            self.assertNotIn("::warning::", out)

    def test_a_listing_that_is_served_needs_no_marks(self):
        # a re-run of some jobs may not carry the others' marks: the listing reads each job itself
        code, out, _, _ = self.run_step([job("build", "completed", "success")], BROWSER_MARKS="", PYTHON_MARKS="",
                                        SUPPLY_MARKS="")
        self.assertEqual(code, 0, out)

    def test_a_needs_result_that_is_not_success_fails_before_the_listing_is_read(self):
        code, out, slept, calls = self.run_step([job("build", "completed", "success")], results=named(web="failure"))
        self.assertEqual(code, 1, out)
        self.assertIn("a part of the check didn't pass (web: failure)", out)
        self.assertEqual((slept, calls), (0, 0))


class CheckWorkflow(unittest.TestCase):
    def test_every_part_is_in_checks_needs(self):
        j = jobs(text())
        self.assertIn("check", j)
        needs = re.search(r"(?m)^    needs: \[([^\]]*)\]$", j["check"]).group(1)
        self.assertEqual(sorted(n.strip() for n in needs.split(",")), sorted(k for k in j if k != "check"))
        # and each is named in the results the step reads (a part left out of RESULTS would never be looked at)
        named_results = re.findall(r"(\S+)=\$\{\{ needs\.(\S+)\.result \}\}", re.search(r"(?m)^          RESULTS: (.*)$", j["check"]).group(1))
        self.assertEqual([(a, b) for a, b in named_results if a != b], [])
        self.assertEqual(sorted(a for a, _ in named_results), sorted(n.strip() for n in needs.split(",")))

    def test_check_runs_when_a_part_failed_and_reads_every_result(self):
        c = jobs(text())["check"]
        # a job skipped because a need failed would report as passed: `check` must not be skipped that way
        self.assertIn("if: ${{ !cancelled() }}", c)
        self.assertIn("RESULTS: build=${{ needs.build.result }} ", c)
        self.assertIn('[ "$r" = success ] ||', c)
        # a matrix folds its jobs into one result: each job of the run is read from GitHub too
        self.assertIn("actions/runs/${{ github.run_id }}/attempts/${{ github.run_attempt }}/jobs", c)
        self.assertIn("actions: read", c)

    def test_every_matrix_job_leaves_a_mark_check_reads(self):
        """What the check step counts when GitHub can't serve the listing: a matrix job's last step writes its matrix's
        size to a slot of its own (it runs only after every step before it passed)."""
        j = jobs(text())
        sizes = {"python": len(re.search(r"part: \[([^\]]*)\]", j["python"]).group(1).split(", ")),
                 "browser": len(re.findall(r"(?m)^          - shard: ", j["browser"]))}
        self.assertEqual(sorted(k for k, b in j.items() if "      matrix:\n" in b), sorted(sizes))
        for name, size in sizes.items():
            slots = re.findall(r"(?m)^      mark_(\d+): \$\{\{ steps\.mark\.outputs\.mark_(\d+) \}\}$", j[name])
            self.assertEqual(slots, [(str(i), str(i)) for i in range(len(slots))], name)
            self.assertGreaterEqual(len(slots), size, f"{name}: add a mark_<n> output for each new matrix entry")
            self.assertRegex(j[name], r'\n      - name: [^\n]+\n        id: mark\n        run: echo "mark_\$\{\{ strategy\.job-index \}\}='
                                      r'\$\{\{ strategy\.job-total \}\}" >> "\$GITHUB_OUTPUT"\n\s*(  #[^\n]*\n\s*)*\Z', name)
            self.assertIn(f"{name.upper()}_MARKS: ${{{{ join(needs.{name}.outputs.*, ' ') }}}}\n", j["check"])

    def test_every_supply_chain_job_leaves_a_mark_check_reads(self):
        with open(os.path.join(ROOT, ".github", "workflows", "supply-chain.yml"), encoding="utf-8") as f:
            called = f.read()
        names = list(jobs(called))
        read = re.search(r"(?m)^          SUPPLY_MARKS: (.*)$", jobs(text())["check"]).group(1)
        self.assertEqual(re.findall(r"needs\.supply-chain\.outputs\.([\w-]+)", read), names)
        self.assertIn(f'[ "$#" = {len(names)} ]', jobs(text())["check"])
        for name, block in jobs(called).items():
            self.assertIn(f"      {name}:\n        value: ${{{{ jobs.{name}.outputs.ok }}}}\n", called.split("\njobs:\n")[0])
            self.assertIn("    outputs:\n      ok: ${{ steps.mark.outputs.ok }}\n", block, name)
            self.assertRegex(block, r'\n        id: mark\n        run: echo "ok=ok" >> "\$GITHUB_OUTPUT"\n\s*(  #[^\n]*\n\s*)*\Z', name)

    def test_check_counts_as_many_results_as_it_needs(self):
        c = jobs(text())["check"]
        needs = re.search(r"(?m)^    needs: \[([^\]]*)\]$", c).group(1).split(",")
        self.assertIn(f"          PARTS: {len(needs)}\n", c)

    BROWSER_CHECKS = ["tap-check", "scroll-check", "reply-check", "dict-check", "landing-check", "box-check",
                      "phone-box-check", "draft-check.ts --phone", "edit-check", "still-check", "artifact-check",
                      "reading-check", "motion-check", "swipe-check", "fit-check", "shots.ts --self-check"]

    def browser_checks(self):
        """[(shard, name, command)] of the browser job's matrix, read from the two-space keys (no YAML library here)."""
        shards = []
        for block in re.split(r"(?m)^          - shard: ", jobs(text())["browser"].split("    steps:\n")[0])[1:]:
            shard = block.split("\n", 1)[0]
            for item in re.split(r"(?m)^              - name: ", block)[1:]:
                name = item.split("\n", 1)[0]
                run = re.search(r"(?m)^                run: (.*)$", item).group(1)
                shards.append((shard, name, run))
        return shards

    def test_every_check_still_runs(self):
        j = jobs(text())
        browser = j["browser"]
        # every browser check is an entry of a shard, each run by tools/ci-each: none dropped, none twice, none a step of another job
        got = [run for _, _, run in self.browser_checks()]
        self.assertEqual(sorted(got), sorted(self.expected_browser_commands()))
        names = [n for _, n, _ in self.browser_checks()]
        self.assertEqual(len(set(names)), len(names), "each check has its own name: it is the group a failure is read from")
        for name, block in j.items():
            if name != "browser":
                self.assertNotIn("bun web/demo/", block, name)
        # the shards are the browser job's only way to run them: tools/ci-each with the shard's own list
        self.assertIn("          CHECKS: ${{ toJSON(matrix.checks) }}\n        run: tools/ci-each\n", browser)
        self.assertEqual(browser.count("run: tools/ci-each"), 1)
        # the first screen's commands are the pre-ready list's (tools/pre-ready, which shepherdr-task ready runs too)
        self.assertIn("        run: tools/pre-ready --only first-screen --prepare-only\n", j["build"])
        self.assertIn("        run: tools/pre-ready --only first-screen --no-prepare\n", j["build"])
        for job, lines in (("web", ("python3 bin/sync-shared --check", 'node --input-type=module --check < "$f"',
                                    'python3 -m json.tool "$f"', 'bash -n "$f"', 'sh -n "$f"', "bunx tsc --noEmit -p .",
                                    "bun test --parallel=4 service core web")),
                           ("build", ("tools/pre-ready --only first-screen --prepare-only", './install.sh --root "$root" --dry-run --yes',
                                      './install.sh --root "$root" --yes', 'python3 bin/shepherdr doctor --root "$root"',
                                      'python3 bin/shepherdr uninstall --root "$root"')),
                           ("python", ('          python3 -m unittest -v "$@"\n',))):
            for line in lines:
                self.assertIn(line, j[job], f"{job}: {line}")

    def expected_browser_commands(self):
        return [f"bun web/demo/{c}" if "." in c else f"bun web/demo/{c}.ts" for c in self.BROWSER_CHECKS]

    def test_two_shards_of_about_the_same_work_and_no_more_jobs_than_that(self):
        shards = {}
        for shard, _, run in self.browser_checks():
            shards.setdefault(shard, []).append(run)
        self.assertEqual(sorted(shards), ["1 of 2", "2 of 2"], "the job count is the cost: a new check goes in a shard")
        self.assertLessEqual(abs(len(shards["1 of 2"]) - len(shards["2 of 2"])), 3)

    def test_only_a_docs_only_pull_request_skips_the_browser_checks_and_the_installer_s_tests(self):
        j = jobs(text())
        # skipped only on build's answer of "false" (no answer, a failed build or a push run them)
        self.assertIn("    if: ${{ needs.build.outputs.code != 'false' }}\n", j["browser"])
        self.assertRegex(j["installer"], r"(?m)^    needs: build\n    if: \$\{\{ needs\.build\.outputs\.code != 'false' \}\}\n")
        self.assertIn("    name: tests (installer)\n", j["installer"])   # the name `check`'s listing read tolerates when skipped
        self.assertIn("    name: browser checks of the built demo (${{ matrix.shard }})\n", j["browser"])
        # the build's own installer smoke check is skipped the same way, on the same answer
        self.assertRegex(j["build"], r"- name: installer into a brand-new throwaway home[^\n]*\n(        #[^\n]*\n)*        if: steps\.scope\.outputs\.code != 'false'\n")
        for other in ("web", "gate", "flow", "python"):
            self.assertNotRegex(j[other], r"(?m)^    if:", f"{other} runs for every change")
        # the build job asks tools/ci-scope with the history it reads (a pull request's merge commit and its parents)
        self.assertIn("      code: ${{ steps.scope.outputs.code }}\n", j["build"])
        self.assertIn("        id: scope\n        run: tools/ci-scope\n", j["build"])
        self.assertIn("          fetch-depth: 2\n", j["build"])
        # check reads the answer, and accepts the two skips by name and nothing else's
        self.assertIn("          CODE: ${{ needs.build.outputs.code }}\n", j["check"])
        self.assertIn("case \"$part=$r=$CODE\" in browser=skipped=false|installer=skipped=false) continue ;; esac", j["check"])


    def test_githubs_calls_of_the_pre_ready_list_are_the_ones_ready_makes(self):
        # dmalis/shepherdr#897: ready makes the list's own calls (`tools/pre-ready --steps`), so check.yml's are those
        import json
        import shlex
        calls = [shlex.split(line)[1:] for line in re.findall(r"(?m)^\s+run: (tools/pre-ready .*)$", text())]
        steps = json.loads(subprocess.run([os.path.join(ROOT, "tools", "pre-ready"), "--steps"], capture_output=True,
                                          text=True, check=True).stdout)
        self.assertEqual(sorted(calls), sorted(steps["calls"]))
        self.assertEqual(len(calls), 2)
        # and the pull requests it runs for are those into the list's bases: one into another base starts no run
        bases = re.search(r"(?m)^  pull_request:\n    branches: \[(.*)\]\n", text()).group(1)
        self.assertEqual([b.strip() for b in bases.split(",")], steps["bases"])

    def test_only_a_pull_requests_older_run_is_cancelled(self):
        # main's runs finish, so merges every few minutes still get a verdict (the sync gate reads it)
        self.assertIn("  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n", text())

    def test_each_job_keeps_a_time_limit(self):
        for name, block in jobs(text()).items():
            if re.search(r"(?m)^    uses: \./\.github/workflows/[\w.-]+\.yml$", block):
                continue   # a job that calls a workflow of ours: that workflow's own jobs hold the limits (next test)
            self.assertRegex(block, r"(?m)^    timeout-minutes: \d+$", name)

    def test_the_supply_chain_workflow_is_called_and_its_jobs_keep_a_time_limit(self):
        j = jobs(text())
        self.assertIn("    uses: ./.github/workflows/supply-chain.yml\n", j["supply-chain"])
        with open(os.path.join(ROOT, ".github", "workflows", "supply-chain.yml"), encoding="utf-8") as f:
            called = f.read()
        self.assertRegex(called, r"(?m)^  workflow_call:$")
        self.assertRegex(called, r"(?m)^    - cron: '[^']+'$")   # and by itself, weekly: an advisory needs no pull request
        for name, block in jobs(called).items():
            self.assertRegex(block, r"(?m)^    timeout-minutes: \d+$", name)

    def test_the_python_parts_leave_no_test_file_out(self):
        """The shell of the Python job's test step, run here for each part: the three lists and the flow job's file
        are every test/test_*.py, each once."""
        python = jobs(text())["python"]
        parts = re.search(r"part: \[([^\]]*)\]", python).group(1).split(", ")
        script = re.search(r'(?ms)^          (case "\$\{\{ matrix\.part \}\}" in\n.*?)^          python3 -m unittest -v',
                           python).group(1)
        script = re.sub(r"(?m)^          ", "", script) + 'printf "%s\\n" "$@"\n'
        seen = []
        for part in parts:
            out = subprocess.run(["bash", "-c", script.replace("${{ matrix.part }}", part)], cwd=os.path.join(ROOT, "test"),
                                 capture_output=True, text=True, check=True).stdout.split()
            self.assertTrue(out, part)
            seen += out
        # the flow check (test_flow) has a job of its own, which needs main's history: what it runs counts too
        seen += re.findall(r"(?m)^          python3 -m unittest -v (test_\w+)$", jobs(text())["flow"])
        # and so does the installer's tests job (test_install, a job of its own so a docs-only pull request needs no runner for it)
        seen += re.findall(r"(?m)^        run: python3 -m unittest -v (test_\w+)$", jobs(text())["installer"])
        every = sorted(os.path.basename(f)[:-3] for f in glob.glob(os.path.join(ROOT, "test", "test_*.py")))
        self.assertEqual(sorted(seen), every)

    def test_the_browser_and_python_jobs_get_the_built_web_app(self):
        j = jobs(text())
        upload = re.search(r"      - uses: actions/upload-artifact@[0-9a-f]{40} # v4[.\d]*\n", j["build"]).group(0)
        self.assertIn(upload, j["build"])
        self.assertRegex(j["build"].split(upload, 1)[1], r"^(        #[^\n]*\n)?        with:\n          name: web-dist\n"
                                                         r"          path: web/dist\n")
        # the build comes before the upload, the installer (which installs that build) after it
        self.assertLess(j["build"].index("tools/pre-ready --only first-screen --prepare-only"), j["build"].index(upload))
        for name in ("python", "installer", "browser"):
            self.assertIn("    needs: build\n", j[name], name)
            self.assertRegex(j[name], r"      - uses: actions/download-artifact@[0-9a-f]{40} # v4[.\d]*\n(        if: [^\n]*\n)?        with:\n"
                                      r"          name: web-dist\n          path: web/dist\n", name)
        # the Python tests start after the download: the installer tests install that build
        for name in ("python", "installer"):
            self.assertLess(j[name].index("download-artifact"), j[name].index("python3 -m unittest"), name)


if __name__ == "__main__":
    unittest.main()
