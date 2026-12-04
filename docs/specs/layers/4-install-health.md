# Layer 4a: install health

Core rebuild, layer 4, first pull request. Part of #846 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 4: Install
health, and the logs"; the idea and the channels' rules: [channels.md](../channels.md), [sync-pipeline.md](../sync-pipeline.md)
("Health", "Rollback"). Built with the repo's skills: **codebase-design** (one module, one interface),
**domain-modeling** (one word per thing), **tdd** (the pinned behaviour first), **ci-cd-and-automation** (the install
step).

Layer 4 is two pull requests. **4a (this note)** is the install health check: one ordered list of named checks, a
deadline instead of one try, the note that names the task. **4b** is the logs and the operations clean-up
(Pino and the Python JSON formatter, the screenshot retry, the PipeWire probes, `emojibase-data`, Python 3.11); it
gets its own note section when it starts.

## 1. What is already in main, and what 4a is left with

The plan was written on 1 December. Since then the install step changed under it (#848's Insiders install, #900,
#901, #916, #866, and the web line's retry for feedback 64d43ebc83 / #782). Read again on main:

| The plan's item | State on main | What 4a does |
|---|---|---|
| The check waits for the service, not one 5-second try | **Done for the web line** (`install.web_served`: asks again until `health_wait_s()`, each request cut to the time left; layer 1 measured it passing at 2 002 ms). **Not done** for the rest: `tasks` and `doctor` are one try each (a doctor that asks the service once with a 3 s timeout, `bin/shepherdr`, rolls a good install back on a slow moment), `assistants` and the web line each own a loop, the scheduler line a third, Insiders' activation (`channel_install.answers`) a fourth whose "30 s" is up to 75 s (2 s request + 0.5 s nap, 60 turns) | One runner owns "not yet, ask again until the deadline"; every check that can be slow answers through it. `doctor` stays one try (readiness is the web line's: a doctor that is retried would hide a real failure for 30 s and runs the hold's release step again) |
| One ordered list of named checks, each with its words when it fails | Two lists written as two functions with the same `line()` helper (`install.health_lines`, `channel.health_lines`), and the "first failed, its words" read written out four times (`health`, `rollback`, `stand_down`, `recover`) | One `Check` type, one `Result` (`ok`, `failed(check, words)`), the two lists as data, the four reads gone |
| The note names the task, not only the commit | Insiders' notes do (`channel.rolled_back_words`, titles recorded in the rollback). **Stable's do not**: `gate.rolled_back_words` and `install.report` print `<sha12>` | Stable's rollback records the same titles; both notes name the task |
| Deletes the single-try check | `tasks` and `doctor` (above), and Insiders' loop | Deleted by the runner |
| The owner's check, from 5b | Layer 5b | Left out: a new `Check` row then |

Where this note differs from the plan: the plan's "one 5-second try" is the symptom #782 reported and is fixed for
the web line already; 4a finishes it for the checks that still are one try and puts all waiting in one place, so the
next check (5b's owner) is one more row and cannot bring its own loop.

## 2. The interface

`tools/sync/health.py` owns it (the install step's own code: `tools/` is not shipped and not in the ratchet's trees).

```python
class Pending(str): ...          # a probe's answer "not yet": ask again; its text is what it says if the wait runs out

class Check(NamedTuple):
    name: str                    # the line's name in the record, the quarantine and the note: "web", "doctor"
    probe: Callable[[], str | None]   # None holds; a Pending is not yet; any other str is a failure, at once
    wait: Callable[[], float] | None  # how long Pending may last; None: asked once (it waits inside, see 5)
    takes_left: bool                  # the probe is given the seconds left, to cut a request to the deadline

class Result(NamedTuple):
    lines: list                  # [(name, ok, words)], ordered; stops at the first failure
    ok -> bool
    failed -> (name, words) | None
    record -> [{"line", "ok", "why"?}]   # what the install's state keeps

def health(checks, sleep=time.sleep, clock=...) -> Result
```

- **Order is the list's order** and the first failure ends the run (doctor never runs on an install another check
  failed, so it can't let go of the sync hold: unchanged).
- **A Pending is asked again** every step (2 s, the old `until` step) until its check's `wait` has passed on `clock`,
  each probe call given the time left to stay inside it. Then it fails with the probe's last words and how long and
  how many times it asked ("…, after 30 s (15 tries)"). A probe that raises fails in fixed words ("it couldn't be
  checked (OSError)"), never with its own text. A failure that isn't Pending (a wrong app on the port, a
  missing token, a hash that is not the candidate's) fails at once: a real failure still rolls back, and fast.
- **The deadlines keep the numbers in `sync-pipeline.md`**: `FORK_SYNC_HEALTH_WAIT_S` (30 s) for the web line, the
  Assistants and `tasks`; `doctor` is one try; the scheduler's own 30 s / 5 min stay with its state machine (section 5).
  The first ask of a check always gets at least 5 s (`health.FIRST_ASK_S`), however short the wait; later asks only
  what is left. A wait of 0, as the test world sets, once gave 0.1 s and failed on GitHub's slower machine.
- **Words are fixed words from the state**: no path, no output of a program, no pinned socket (#846's must-keep 4):
  a test asks every failing check's words for none of them.
- The two lists: `install.checks(s, repo, sha, ins, update, candidate)` (Stable, a root's own home: hooks on the
  candidate, record, files, web, tasks, assistants, scheduler on the real home, the rehearsal's forced failure,
  doctor) and `channel.checks(s, sha, update, candidate)` (update on the candidate, release, doctor). Callers:
  `install.health`, `rollback`, `stand_down` and `recover` each run one and read the `Result`. `health_lines` and
  `NotUp`, `until` are deleted.
- **The channel contract keeps its shape** (Insiders' rollback by tag, the runner-only stop), but the design round
  found #846's five must-keeps were not all pinned by a test, so 4a builds them (section 4).

## 3. The note that names the task

- `rollback` records `titles = {"from", "back"}` for both channels (today only a channel's), from
  `channel.title(s, sha)` (the merge's subject, which the install folder has once the candidate is fetched). A subject
  that the public check (`tools/sync/public.py`) finds anything in is dropped, and the words fall back to the commit
  (Stable) or to "the latest merged work" (a channel).
- `gate.rolled_back_words` for Stable: "Rolled back: the install of <title> failed at <step>; back on <title or
  version>." The sha stays only where there is no title (a commit the checkout can't say: "the latest merged work",
  the channel's own fallback); `install.report` (the pipeline issue's comment) names the title too and keeps its
  version and commits, which are not private.
- Nothing private enters: titles are merged pull requests' public subjects (`merged.subject` keeps what mustn't go
  public out already).

## 4. Each must-add mapped to a test

| Must add | Test (new = written first, in `test/tools/test_health.py`; kept = exists and must still pass) |
|---|---|
| A slow restart passes | new: through `health.health` and through the install on `installworld` (`Outcomes`): the service refuses for 6 s, then serves; the install passes, no rollback; the `tasks` line answering late passes too |
| A real failure still rolls back | new: a wrong app on the port fails at once (0 s waited); never up fails at the deadline, never past it, and the install rolls back; `doctor` failing is one try (no wait) and rolls back |
| One ordered list, each with words | new: the Stable list's names and order, the channel list's; the first failure ends the run; every failing check's words are fixed words with no path |
| The note names the task | new: Stable's rollback record has titles, `rolled_back_words` and `report` name the task (the hand-in prints no sha where a title exists); a title with a home path in it is dropped; kept: the channel's |
| #774 gap 3, #619, #782 | the slow-restart and the deadline tests above; #619 (a break after a passing health) is not this layer's: its `recover` command exists and its health reads the same `Result` |
| Layer 1's "service answers after restart" | `test/timing.py flows` restart flow, run again (section 6) |
| #846 must-keep 1: `current` moves only after a confirmed stop; a malformed `hc ls` is not stopped | new: `test_both_are_seen_stopped_only_on_a_positive_answer` gains `terminals` as `{}`, `""`, `null`, rows that aren't terminal rows (`stop_both` takes only a list of rows each named, or unnamed by a string `address` alone, as hc 0.1.23 lists an unnamed terminal; one malformed row makes the list inconclusive); `test_an_install_never_starts_while_the_channel_isnt_seen_stopped` (the child confirms the stop before it installs); `test_current_never_moves_off_a_failed_release_that_may_still_run` (a rollback asks the installing runner to stop the failed release before `current` moves); `test_current_moves_only_after_a_seen_stop_whoever_moves_it` (`channel_install.point`, the one mover of `current`, stops both and sees them stopped first on the real home: activation's way back, recovery's, and the install's own switch after a recovery that started a release); `test_a_failed_activation_goes_back_only_after_a_confirmed_stop` and `test_an_unconfirmed_stop_in_recovery_ends_the_install_before_current_moves` (an unseen stop is a Refused that ends the install); systemd's "no such unit" counts as stopped only on a first install, one with no `current` (`test_an_existing_channel_with_no_unit_file_is_still_seen_stopped_before_an_install`, `test_both_are_seen_stopped_only_on_a_positive_answer`) |
| 2: a failed release never starts, at boot or by a direct install | new: `test_a_release_the_record_lists_failed_is_never_started_again` (a direct install of that id is refused before anything is written; the unit's drop-in `ConditionPathExists=!<root>/current/.failed` survives an older installer's unit rewrite); `test_a_failed_release_is_marked_where_the_units_boot_condition_reads_it` (the pipeline's note leaves the `.failed` mark); `test_a_failed_id_stays_in_the_record_after_its_release_is_pruned` (failed ids are kept whatever is on disk, no count evicts one); `test_an_install_never_starts_while_the_channel_isnt_seen_stopped` (the installing runner writes the drop-in before any installer runs); `test_uninstall_keeps_the_persons_own_overrides_of_the_unit` |
| 3: a fallback that activates and fails doctor is stopped by the installing runner | new: `test_a_fallback_that_fails_doctor_is_stopped_by_the_installing_runner` |
| 4: a hold's words are public | new: `test_a_holds_words_reach_the_hand_in_public` (the runner's words, run through the public check, fixed words when they carry anything; through `finish`); kept: `test_a_pinned_socket_is_refused` |
| 5: a failed release is stopped by the installing runner, never its own | kept: `test_a_status_stops_a_release_the_record_lists_failed`, `test_a_child_whose_install_failed_leaves_a_failed_release_stopped`; new: the rollback test of row 1 and the one of row 3 assert the installing runner's `--status` was the one asked |
| The service's answer in Insiders' activation | new: `answers(wait=30)` is 30 s on the monotonic clock, each request cut to what is left, none started past it (before: up to 60 tries of 2.5 s); the web check's discovery of the service is cut to the time left too (`test_the_web_checks_discovery_is_given_only_the_time_left`) |

The tests that fake what moves (`web_served`, `scheduler_line`, `tasks_answer`, `health_lines`, `service_page` in
`test_install`, `test_merged`, `test_rehearse`, `installworld`, `timing_flows`) are changed with it, in the same pull
request.

## 5. What stays as it is, and why

- **The scheduler line** keeps its own wait: its ceiling is a state machine over many looks (a live scheduler on old
  code waits up to 5 minutes, a dead one 30 s from when it died), `BusyScheduler`'s 200 lines pin it. It is one
  `Check` with `wait=None` (asked once, it waits inside, on `install.clock`). Moving its state into probes is a pure
  refactor with no behaviour to gain, left as a follow-up (`tools/sync/install.py`, `scheduler_line`).
- **Insiders' activation** (`channel_install.answers`, shipped code): it is the runner's own check of its release,
  before the install step reads the mark. Its "30 s" becomes 30 s on a monotonic clock (today up to 75 s). A pure
  deadline change.
- **`doctor`** is not retried (the design round's finding: readiness is the web line's job, and a retried doctor would
  hold a failing install for 30 s and run the hold's release step again). It stays last and lets go of the hold only on
  a pass; `bin/shepherdr`'s own 3 s ask is not changed.

## 6. Proof and numbers

- The tests above and `test_install`, `test_merged`, `test_rehearse`, `test_channel_install`, `test_repo` and the
  ratchet (`python3 test/ratchet.py`, and `--not-above origin/main`).
- **Restart flow against layer 1's number**: `python3 test/timing.py flows` restart on a throwaway core: the install's
  check passing at 2 002 / 2 016 ms (communication.md, "Restart in detail"). The new runner keeps the 2 s step, so
  its first answer after the first ask is the same; the number is recorded under "Measured" below when taken.
- **Cheap end-to-end run** (smoke, after an install on a throwaway root): `./install.sh --root <scratch>` and the
  install's health on it, never the live install, Insiders, their sessions or units (AGENTS.md, Tests).
- The ratchet: `tools/` and tests are not counted; the must-keeps' fixes in `mods/tasks` (`channel_run.py`,
  `channel_install.py`) are kept inside the total's ceiling.

## 7. Migration, switch, rollback

- **No switch:** the change is the install step's own procedure, not what the developer sees or how agents are
  reached; its way back is the previous install tag (channels.md), which still installs and passes the old way.
- **Records:** `rollback.titles` is added for Stable (a channel's already has it); an older reader ignores it. The
  recorded `health` lines keep their shape (`{"line", "ok", "why"}`). No migration.
- The `sync-pipeline.md` "Health" section is updated in this pull request to say what waits and for how long.

## 8. Left out

The owner's check (5b); the logs and the operations clean-up (4b); the scheduler line's state moved into probes;
`shepherdr doctor`'s own retry; #619's automatic roll back after a healthy install (its own issue: a setting and a
decision).

## Measured

- **Restart flow** (`python3 test/timing.py flows restart --runs 3`, a throwaway core and service, the install's own
  check run through the new runner): the check passes at **2 020, 2 005 and 2 002 ms** after the restart. Layer 1's
  numbers were 2 002 / 2 016 ms: unchanged, since the first ask is the same, a refusal, and the step is the same 2 s.
  The page redraws at about 500 ms, `/api/state` answers at 86 to 218 ms.
- **A slow restart passes, a real failure rolls back**: on the install step's own world (`test_install.Outcomes`), a
  service refusing for 6 s on a fake clock passes with no rollback; one never up fails at 30 s (15 tries) and the
  install rolls back; another app on the port fails at 0 s and rolls back.
- **The cheap end-to-end run**: `./install.sh --root <scratch>` installed Shepherdr into a scratch root (540 files, the
  web app built, "the install is whole"), then the install step's own `doctor` check, run through `health.health`
  against that root, passed. That is installer-and-doctor coverage: the full health list (web, tasks, assistants,
  scheduler) runs only on the real home, which a throwaway run can't use, so it is covered by the fakes' tests. Throwaway
  root only, removed after; never the live install, Insiders or their units. The installer and pipeline paths are also
  covered by `test_channel_install` (a real `shepherdr install --channel
  insiders` into a scratch home) and `test_install.ChannelInstall` (the pipeline over that runner's calls).

# Layer 4b: the logs and the operations clean-up

Built with **tdd** (old behaviour pinned first) and **observability-and-instrumentation** (what a line says). No
switch: nothing a person sees in the app changes and no agent is reached differently. Its way back is the previous
install tag; no record changes, so there is no down step.

## 9. One log module per language

`mods/tasks/bin/shepherdr_task/logs.py` and `service/logs.ts`. Every long-running or detached process writes through
one of them.

```
logs.info | warn | error(msg, task=None, cause=None, **fields)      # Python
log.info | warn | error(msg, { task, cause, ...fields }); log.child(fields)      # the service
{"at": "...Z", "level": "info|warn|error", "proc": "scheduler|tick|…|service", "pid": 1, "task": null, "cause": null, "msg": "…", …}
```

- **One format**, held for both by `test/fixtures/log-line.json` (the keys, the levels, the redaction cases). `task`
  and `cause` are on every line, null when there is none.
- **Secrets are redacted** in both before a line is written: a field named like one (`token`, `client_secret`,
  `Authorization`, `apiKey`), and a text shaped like one (`--token VALUE`, `--password`, `--secret` and `--key` too,
  `NAME=VALUE` and a quoted `"password": …` for such names, an `Authorization` header, a known key prefix such as a
  GitHub token's, a password in a URL). A secret with none of these shapes can't be told from other words, so no
  caller logs one on purpose. A caller that cuts a text redacts it first (`logs.redact`).
- **Its owner's alone:** both files are 0600, one found wider included.
- **Bounded:** 2 MiB, then `.1` and `.2`. Python's processes share `<state>/logs/tasks.jsonl` and take its lock for
  each line; the service writes `<state>/service/logs/service.jsonl` and is its one writer (its two small commands that
  could write beside it print their answers and log rarely).
- **The supervisor's copy** is the same line: the scheduler's herdr-core terminal, journald, launchd.
- **Never in the way:** a log that can't be written changes nothing else.
- **Not the plan's Pino** (the Assistant's decision, 2026-12-03): the installed service ships no `node_modules`, so
  Pino would have meant vendoring a 140 KB bundle or a new install step, for one line format, child context and a size
  bound. Python keeps `logging` with a JSON formatter, as planned; its rotation is its own, because
  `RotatingFileHandler` loses lines when several processes rotate one file.

**Deleted:** the scheduler's `HH:MM:SS` prints, `rename.log`, `stopped.log`, `.stops.jsonl`, `.machines-sync.log`,
`.reach.log` (the last two grew without a bound), and every `console` call of the service. Files an older version
wrote stay where they are; nothing reads them. A detached run's crash is a line with its traceback (`logs.crashes`).

**Not a log, and kept:** records Shepherdr reads back (task lists, the stall history, analytics, chat settings events),
the captured output of another program (an after-merge command, a setup, an install, a detached action), what a
command prints to the person who ran it, and launchd's own `service.log`, which nothing bounds (follow-up).

Guards: `test_repo.OneLogPerLanguage`.

## 10. The operations clean-up

- **The tile picture keeps Chrome's sandbox.** `shepherdr-artifact` no longer tries again with `--no-sandbox`: what it
  draws is a page an agent wrote. Where Chrome refuses its sandbox there is no picture, and publish says why.
- **The PipeWire lookups go:** `pw-record` and `pw-play` were looked up for the service's `PATH` (Stable's and a
  channel's) after the code that ran them was gone.
- **`emojibase-data` is no dependency:** `bun tools/emoji/data.ts` fetches the pinned release, checks its checksum and
  writes the picker's data and its license, which the notices carry from there. At 17.0.0 it writes the same data as
  was committed.
- **The Python floor stays 3.8** until the fleet is checked.

## 11. 4a's stop follow-up

"Confirm the scheduler's stop whenever a core is recorded, the same rule on launchd." The first half already holds:
`channel_run.stop_both(confirm=True)` asks the channel's core for the scheduler whenever a core is recorded, whatever
systemd says of the service; 4b pins it (`test_a_recorded_core_always_has_its_scheduler_seen_stopped`). **No launchd
check** (the Assistant's decision): a channel's install is refused on macOS, so one would never run. It is needed the
day channels install there. 4a's other follow-ups stay as its pull request lists them.

# Layer 4c: the Feedback page's open problems

The triage of 2026-12-03 ([feedback-triage-2026-12-03.md](../feedback-triage-2026-12-03.md), problems 38 to 40) left
21 rows on this layer. Read again on main, most were already fixed by an earlier merge and are tied to it; 4c fixes
what is left that the developer reads, test first through the interface. No switch: the install step's own words
and one log line; its way back is the previous install tag, and no record changes shape.

## 12. The install names each merged task in plain words (problem 38)

- **A merge's name** is `merged.name(title)`: its title without the pull request's number and without a work label,
  a few words with a number before the first colon ("Layer 7:", "Layer 10d part 3:", "UI 15:", "Channels phase 2:"),
  which say where the work sits in a plan, not what it brings. "Main is red: …" and "Review: …" keep theirs. It is
  the one place: the walk's words, the titles a rollback records (`channel.title`) and CI's words
  (`merged.install_titles`) all use it.
- **Every merge is told in full** while the words fit ready's limit: its name, then its task's own ready summary
  ("“Install health”: The failing check was already fixed."). The name is the task's own title when the space's
  list has it, else the merge's name; it is left out when the summary already says it (most of its words are there),
  or carries code. A merge with no summary is told by its name as a sentence. What doesn't fit is told by name only
  from the end ("Also: …"), then counted. Before: three in full, the rest by bare title, summaries with no name.
- **A "#n" in a summary gets its issue's title** ("“Radar on a phone” (#663)"), read once a run from GitHub; one that
  can't be read, or whose title carries code, stays a number.
- Rollbacks already named the task (4a, #938); they now name it by `merged.name` too.

## 13. The rest, by row

| Rows | State | What |
|---|---|---|
| 87b2cf6065 (Assistants by terminal id) | fixed by #751 | health compares Assistants by space and role (`install.assistants`) |
| b199005732, 29fd506491 ('already running' for any bind failure) | fixed by #514 | `service/lock.ts` says why the socket couldn't be made; only an answering copy is "already running" |
| 06e31b523c, 6e920e140a, 04cad5499a (a hash in rollback words) | fixed by 4a (#938) | the words name the task and what still runs; 4c drops the work label too |
| 4300aa5b32 (Insiders' stop and start safety) | fixed by 4a (#938) | section 4's must-keep tests 1 to 5 |
| 5ac3294bc8 (the scheduler's stop on every platform) | 4b (#944), launchd open | section 11; launchd waits for the day channels install on macOS (#846's must-keep) |
| e62aab738c (the switch-over runbook's edges) | fixed by #865 | the candidate's own executable in the skill, the scheduler record's start identity on both platforms, finish's `first` |
| fb918bdd40, d6f7cad178 (the logs' leftovers) | redaction and 0600 in 4b; **4c** | a background reach check that fails logs why (`machines.cmd_reach`) |
| 9082dca92e (store snapshot tests) | **4c** | taking a channel's lease and the 24-hour question each have a test that Stable's store is untouched |
| 346d6dd01e (a first Insiders install with no core record), 6f64f09715 (a hold cleared in the same run) | open, on #846 | each needs a real throwaway-core repro of a race this layer couldn't reproduce from its record |
