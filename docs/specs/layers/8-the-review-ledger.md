# Layer 8: the Review ledger, then the Merge gate's foundations

Core rebuild, layer 8. Part of #832 and #850. Plan: [rebuild.md](../rebuild.md), "Layer 8"; the modules:
[deep-modules.md](../deep-modules.md), candidates 3 (Review ledger), 5 (Merge gate) and 9 (one "is it merged"). Built
on 3b's split (`review_ledger.py` and `merge_gate.py` exist as files) and 3c's `effective()`. Skills: **codebase-design**
(one interface per module), **tdd** (a table of records and heads first), **domain-modeling** (the words below). No
separate design round: the developer chose speed (2026-12-03).

## The parts, in order

| Part | What | State |
|---|---|---|
| **8, the ledger's read and its one writer** (this one) | `ledger(s, t, head)` beside today's code, compared with it in a test; the round's typed fields (`kind`, `outcome`, `must_fix`, a slot's `lens`, a finding's `answer`, `risk`, `timing`); `record(t, round)`, the only writer of `t["reviews"]`; Review timing and review by risk declared and read; the end refused while a reviewer launch is live; the guard | this pull request |
| 8, the callers | The 12 copies of "does a round cover this commit" become `covers_head` calls; `rounds_left`, `artifact_rounds`, `rounds_this_run` and the older `cmd_reviewed` go; rounds counted by facts in ready and reviewed; `show --json` publishes the ledger and the card renders it | next |
| **8b, the gate's foundations** | `merge_gate.decide` and the holds as one ordered list (`HOLDS`), asked by the one merge call; #923's three older approval paths; #934's red-main fix (the Accept passes, its record names the Accept, the repo's checks on the base's newest commit); #913's missing run | done (see "The gate's foundations") |
| 8, the gate | `land` with the record written first, `merged(t)`, the one budgeted observer; `decide` made pure | after |
| 8, the developer's holds | #750, #747 and the vision hold cleared only by the developer, through 5b's `caller()` | after 5b |

## The words

- **Round:** one review of one range of the task's work, by one or more reviewers (its **slots**). A round is one
  record from the moment it is recorded.
- **Kind** of a round: `code` (a commit's change), `artifact` (a research task's named artifact; no head of its own)
  or `final` (the Final check, one more look, never one of the rounds).
- **Outcome** of a round: `passed`, `must_fix`, `could_not_run` (the reviewer never judged it: refused by its
  provider, its sandbox, a failed start) or `no_verdict` (it ended without a verdict line). A worker's own
  `reviewed --report` with no reviewer log is `reported`, which counts as today: its word passes it.
- **Rounds used** counts only `passed` and `must_fix` code rounds (rounds by facts, #832). `could_not_run` and
  `no_verdict` use no round, and neither ever reads as passed or must fix.
- **Allowed:** the round budget now, with where it came from (the task's own value, its brief's, the project's) and
  each added round as its own grant.
- **Covers head:** what review says of a commit: `off`, `passed`, `must_fix` or `unreviewed`.
- **Risk:** the contract's `low`, `medium`, `high` (layer 2's review result), one word everywhere (the Assistant,
  2026-12-03: no second set of words). Omitted stays omitted, never `low`. Today's reviewers answer only "Risky
  change: yes / no": yes reads `high`, no reads `medium` (not `low`: a no is not a claim of low risk, and a project
  that reviews low-risk work after merge must never skip the review on it), none is omitted.
- **Review timing:** `before_merge` (today's), `after_merge` or `off`. The project's **review by risk** gives each
  risk level its own timing (`usual`: the project's Review timing).

## The interface (`review_ledger.py`)

```python
ledger(s, t, head, carried=None, settings=None) -> Ledger
#   on, allowed: Allowed(n, on_by, rounds_by, grants), used: Used(code, artifact, final, no_verdict, could_not_run),
#   left, covers_head, reviewers (#796's rows), record (the round that speaks for head, as round_of reads it),
#   launch_live, risk, timing: Timing(value, risk, source)
round_of(rec) -> Round      # one stored record, typed: kind, outcome, must_fix, head, slots (lens), findings (answer), risk, timing
record(t, rnd) -> dict       # the only writer of t["reviews"]: checks the typed fields, stamps kind, appends
launch_live(t) -> bool       # a reviewer launch is running now: one reviewer's, or a slot of an open round
speaks(s, t, wt, rec_head, head, carried=None) -> bool   # does a round on rec_head speak for head (moved from landing._speaks)
```

- **A pure read.** `ledger` writes nothing; `settings` is 3c's `read()` captured once (read now when omitted), and
  Review timing and review by risk are read through `effective()` for the task's repo.
- **Beside today's code.** `covers_head` agrees with `landing.result` for every recorded shape except the two the
  must-adds change on purpose: a reviewer's round with no verdict and a round that could not run are `unreviewed`
  here (today a no-verdict record passes `passed_for`). The comparison test lists both as the known differences;
  the callers move to the ledger in the next part, one caller per change.
- **Not in it:** whether a reviewer's terminal works or ended (Agent state's). `launch_live` reads only the launch
  rows the task keeps.

## Review timing and review by risk (the developer, 2026-12-03)

A must-have: a project can set when review happens (before merge, after merge, off), and review by risk, each of the
contract's three levels with its own timing. **This layer builds the records and the read; the settings' write side
comes with layer 17.** So:

- `web/shared/settings-schema.json` declares `tasks.review_timing` (`before_merge`, `after_merge`, `off`; default
  `before_merge`) and `tasks.review_timing_low`, `_medium`, `_high` (`usual`, then the three; default `usual`), each
  `reader: 17`: declared and read by the ledger now, shown nowhere and settable by no command until 17.
- `ledger().timing` resolves: Review off is `off`; else the risk level's own timing when the round that speaks for
  head gives a risk and that level isn't `usual`; else Review timing. Its `source` says which (`review`, `risk`,
  `timing`). With nothing set it is `before_merge`, today's, so no task changes.
- Every round written through `record()` keeps the `timing` it ran under and its `risk`, so a later after-merge round
  is told apart from a before-merge one on the record, not by guessing from when it ran.
- What the Merge gate does with each timing and risk, and with none, is the gate's part (its `decide`); an omitted
  risk is never read as `low` there either.

## The end refused while a reviewer launch is live (from layer 2)

The schema can't see a launch, so the contract asks the ledger. `Conversations` (both languages) takes a
`launch_live(conversation)` hook beside `may_settle`; a task's finished end (`merged`, `closed`, `abandoned`, `done`)
is refused `open-under` while it says yes, and accepted once the launch is gone. Without a hook nothing changes (every
fixture runs as before). Nothing sends through the contract yet, so this is no switch: Delivery wires the hook to
`review_ledger.launch_live` when it moves sends onto the contract (layer 9).

## The gate's foundations (8b)

`merge_gate.decide(s, t, head, v=None, accept=False, call=None) -> (Hold | None, v)`: may this merge now. `Hold` is
`(reason, owner, words, until)`. The holds are one ordered list, `merge_gate.HOLDS`, in the order the one merge call
(`merge_guard.pr_merge`) asked them: Triage, the landing policy, the vision file, then GitHub's view read once (`READ`),
its checks and the branch it merges into, its base (When main breaks), its issue lines, an earlier queue entry, the
repo's pre-ready checks. A new hold is one entry. A hold whose words aren't a wait (`merge_waits`) is its worker's. The
landing record, its save and the merge call stay `pr_merge`'s, after `decide`.

- **Not pure yet.** Each hold still keeps its own words on the task (`base_wait`, `waits_why`) as before: making them
  return values instead, and `land` writing them, is the next part. Turned down here: a pure copy beside today's holds,
  compared in a test, since every hold writes as it reads and a copy would be a second rule for the same decision.
- **#923, the three older paths:** an Accept here reads its branch once (`refs/heads`) and fast-forwards to exactly that
  commit, by its commit, never by a name a tag can take; a merge refusal's reread, and the scheduler's read while the
  task is Working, end an Accept once GitHub showed another head; `landing.expire` ends the merge queue entry
  (`merge_queued`) with the Accept, so no retry reaches the merge call without a fresh one.
- **#934, a fix for a red main:** the red-main hold passes on the developer's own Accept of the head (`landing_accepted`)
  alone, whatever Merge says and whoever merges in the end. While only a red base holds a task whose own checks at its
  head are done, the wait's record names the Accept: `base_wait.accept = {head, words}` (the commit an Accept lands,
  and "Merges while main is red, on your Accept: its own checks pass"). The card and its Needs you rule render it: their
  own task. The repo's pre-ready checks run at the merge too: each run is kept (`pre_ready = {head, base, failed?}`); a
  merge waits ("Waits: its pre-ready checks run again on its base's newest commit") until a run of its head on the base
  commit GitHub shows now, which the scheduler makes with the lock let go (`pre_ready.run_owed`, at most two a pass); a
  failure there goes to its worker as any failed check. A task handed in before this has no run kept and merges as before.
- **#913:** a check its base must report with no run at all is missing ("has no checks on GitHub yet"), never "still
  being checked" because another run is going; a run that exists keeps its link on the wait. Starting a missing run
  (once per workflow and commit) is a follow-up.

## The open must-keeps before Stable's checkpoint

#850's must-land list keeps #923's older approval paths open for this layer; each must-keep has a test, listed with
"was there" or "added" in its pull request. What this part adds, all through the Merge gate's one check:

- **Any later read, at the one merge call too.** `merge_gate.decide`'s checks hold binds the person's Accept to the
  view it reads (`landing.accept_hold`) before the checks' own wait, so a retry that reads GitHub itself (a red base
  let go) ends an Accept GitHub has shown once it reads another head. That commit is its own landing policy's to decide
  at the same merge (`merge_hold`), its card saying what the Accept was for and what it is now.
- **The guard reads each function on its own** (#923's item 4): `test_repo.accept_check_misses`, a nested function by
  its path. **A clean rebase replays on git 2.38 and 2.39** (item 5): `after_merge._put` falls back to throwaway
  commits whose one merge base holds the base's tree, since `merge-tree --merge-base` came in 2.40.
- **An Assistant's hold blocks Mark as done** (other spaces' Assistants; the Assistant's answer, 2026-12-03): the
  developer passes On hold only from the card that showed it at its commit (`accept --on-hold`, kept on the Accept as
  the hold's mark, `landing.hold_mark`); any other Accept is refused with the hold's words, an agent never passes it,
  and an Accept given before the hold never lands a later merge, nor a GitHub merge queue entry (`queued_out` takes it
  out). The card names the hold itself (`--on-hold-at`, when it was placed), checked under each lock `cmd_accept`
  holds, so an old card never passes a hold replaced since at the same commit. Turned down: the developer's Accept
  passing any hold (main before this), and refusing the developer until the Assistant lifts it (the developer is the
  owner).
- **A merge driver means no carry** (#832; review round 1): a file the task changes with a `merge` attribute (union,
  binary, a custom driver) makes `replayed` false, so neither a decision nor an answer carries over that rebase.
- **An answer after a rebase is taken** when the worker's commit replays exactly the asked commit's change
  (`landing.rebased_only`, the carry rule's `replayed`): ready then carries it. Before, the request stayed open and
  each answer was refused with "asked for another base" while its worker waited for it.
- **#908:** main's "a base move asks again" stays: Shepherdr rebases nothing itself. A move the worker rebased over
  with its own change the same carries by the range-diff rule (`ADecisionSurvivesARebase`), and any other asks again.
- **#1037, a targeted fix comes back:** after `--land fix` on a commit, the next commit is the fix, whatever it holds
  (code, docs only, `[skip ci]`, or no change at all, only the checks' results in its message), and ready asks its
  Assistant again on it, once. A fix decision speaks only for its own commit or its rebased copy (`landing.decision`),
  never by the review ledger's carry-over rule, which read an empty fix commit (the same own changes) as the commit the
  fix was asked on, so ready refused with the fix's words for good. Tests: `ATargetedFixComesBack`, through ready.

## The Feedback page's fixes, merges that never wait (2026-12-03)

The developer's night ask: every foundation fix that can land before Stable's switch, and merges that never wait on
them. Each through the module that owns it; a test of what the caller sees for each.

- **Ready's claim check** (`review_slots.false_claims`): main already read details bullets as their own sentences and
  quoted the one it refused; the two honest sentences it still refused now pass: "No review has approved this" (`no`
  negates) and "the review pass" (a bare "pass" right after a singular review word is a noun). "Codex pass" and
  "Review: pass" still claim.
- **CI turned off is no broken main** (`main_breaks.judge`'s `ci_off`, `github.ci_turned_off`): with nothing required
  and no check on the newest commit, GitHub saying Actions is off for the repo, no workflow listed, every one switched
  off, or none active running on pushes to the base, reads `none`. A required check, a failed or running one, and a
  read GitHub didn't answer still hold. A pull request expects no checks from workflow files while Actions is off
  (`github.expected_checks`). Turned down: reading only the git tree, which can't see Actions switched off.
- **Stop withdraws a merge** (`landing.withdraw`, from `cmd_stop`): a Ready task's Accept and every merge it asked for
  end (`expire`), it leaves GitHub's queue and auto-merge, and the reply says whether GitHub confirmed
  (`merge_withdrawn = {at, confirmed, why?}`). It works with no agent at work too.
- **A task with no commit has nothing to review:** `reviewed` (Herdr starts the reviewer) says so in one line and records
  nothing; `--proof` keeps #423's artifact round. Ready already takes it unreviewed; it closes as Merge says (Merge
  "when I mark it as done" still waits: the developer's switch).
- **An agent withdraws its own settings request** (`override --request <id> --withdraw`), and a `--set` that leaves a
  value the task holds as its Settings line shows it now asks nothing and withdraws its open request
  (`overrides.request`). Turned down: matching a folder's own value, which would take a pin away from the developer.
- **GitHub's passing errors** (`ghbudget.transient`: a 5xx, no server, a dropped link) at a merge are a wait the next
  pass retries, never a fix-it; ready's push GitHub refuses bare is tried twice more (`rebased_push.pauses`).
- **A no-verdict round passes nothing** (review round 1; `review_records.passed_for`): a round from a reviewer's own log
  with no verdict line no longer reads as passed, so When review isn't fully green holds it; `landing.result` now agrees
  with the ledger's `covers_head` there. A worker's own `--report` round still counts as before.
- **Rounds told as counted:** a worker's question about its review carries "Review rounds as Shepherdr counts them: n of
  m used" to its Assistant (`asks.rounds_words`).

## The task tools' frictions (2026-12-03, night)

Nine Feedback rows workers met in one night's run. Main was checked first; four were already fixed and are only tied
to the work that fixed them: ready's bare push refusal tried again (fdd9bea6f8, above), wait-for's first turn said as
working (d1cef44901, layer 6), ask's refusal naming the question's length (6e473d1569, layer 9) and ask waiting for a
busy list (5e44aba211, layer 5, #1005; asks.py's lock code is untouched here). The other five, each a test of what the caller
gets:

- **A merged pull request names its task** (`feedback_tie.target`, 70f62a5fba): `--fixed-by #n`, `owner/name#n` or a
  pull request's URL ties the row to the task here that opened it (its `pr`). GitHub numbers issues and pull requests
  from one count, so a `#n` some task opened is that pull request, never issue #n; a `#n` none opened stays an issue,
  as before. A pull request URL no task here opened is refused. Read from the task lists only, never GitHub.
- **A tie taken back** (88267144bd): `--fixed-by none` already unties; an agent's `--undo` on a tied row (the person's
  flag) now names it. Turned down: limiting the untie to the task that tied it, which the record can't tell for an
  issue tie and nothing asked for.
- **Status says the only round once the work is done** (`landing.next_words(done=)`, a73edcb2bc): a status below
  `WORK_DONE` (90%) ends with no review-round Next line, since a round then spends one on part of the work. A status
  with no percent, and ready, say it as before. Turned down: new words, which would change the line ready's pinned
  test reads for no gain.
- **reviewed names the step after a must-fix in the last round** (`review_records.NO_ROUNDS_LEFT`, e5066f7a42): fix,
  commit, ready with `--details` saying the last fix wasn't reviewed again; for a task on the landing policy, what When
  review isn't fully green does then (`landing.WORKER_LEFT`, the worker's own words beside the Assistant's
  `MODE_LEFT`). Not with Final check on, whose own words say the next step.
- **`--pr-body` refused for what is wrong** (`review_ledger.cmd_reviewed`, 2105acf62d): `reviewed --proof <id>
  --pr-body …` on a task whose reviewer Herdr starts left the reviewer path on `--proof` and was refused as if Herdr
  didn't start it. The refusal now asks `review_records.on`, the same rule that starts the reviewer, and says to leave
  out `--proof`.

## The summary check survives GitHub's 502s (2026-12-04)

The `check` job failed green pull requests when GitHub's jobs listing answered 502 for its whole two minutes (rows
c276d6b827 and d77035d3e7; #832). `.github/workflows/check.yml`'s `check` keeps the usual shape of a required summary
job, `needs` and `needs.*.result`, and those results are the verdict. The listing stays as a second look, since a
matrix's result is one word for all of its jobs: a job listed as completed without success fails at once, and one
still listed unfinished at the end of the wait fails as not finished (#917). Only when GitHub can't serve the listing
at the end of the wait (a 5xx, a rate limit, no answer) does the step pass, with a warning that names what the
listing last showed. A part that failed, was cancelled or skipped, or reported no result, fails before the listing is
read.

Without the listing, a matrix's one word isn't taken alone: GitHub has reportedly called a matrix successful whose
job no runner ever took (this part's review). So each matrix job's last step writes its matrix's size to an output
slot of its own, each supply-chain job writes its own mark, and the pass needs every one of them. API-free, as the
listing is what is down. Needed only then, since a re-run of some jobs might not carry the others' marks. Turned
down: artifacts as marks (the same service that is down), a job count written into `check` (the matrix says it).

Turned down: dropping the listing (it would lose the second look); passing on any error (a lost permission or a wrong
address would leave it unread on every run, unseen); re-running the check from Shepherdr (a second path to what the
step can decide itself); `always()` in place of `!cancelled()` (a replaced run would read as a failed one). No switch:
the runner's own step, nothing on screen. Tests: `test/tools/test_check_workflow.py` runs the step's real script.

## Merges author with the no-reply email (#889)

- The one merge path names the author (`merge_guard.author_email`, through `GhCli.merge`'s `--author-email`, which is
  GitHub's GraphQL `authorEmail`; the REST merge endpoint has no author field). Already on main since #895.
- **The history check** (`test_repo.py`'s `MergeAuthors`) has a fixed cutoff, 2026-12-05T12:00Z: a personal author on
  a commit of main dated after it fails. The installed Shepherdr gets the rule before then. Turned down: failing from
  a commit already on main, which would turn main red with every merge until that update; and arming at the first
  no-reply merge, which stays silent forever if every merge keeps leaking (the Assistant, after the Codex audit,
  2026-12-04).

## What lands is what was checked (2026-12-04)

Main went over its code budget: two pull requests that each passed alone merged one after the other. GitHub's merge
pins only the head, and the pre-ready hold (#934) compared its run with the view's `baseRefOid`, which GitHub
refreshes only when it next works out a pull request's mergeability: #1005 merged while it still named a main three
merges old. Codex audits 17 to 20 flagged the same.

- **No merge queue here.** GitHub offers one only on organisation-owned repos (docs.github.com, "Managing a merge
  queue"); dmalis/shepherdr is a person's. A repo that has one already lands through it (#742, #802); its workflows
  must also run on `merge_group`, the repo's own setting. So this builds the gate without a queue.
- **Land only up to date** (`tasks.land_up_to_date`, Merge and landing, Everywhere or a repo; default on, the
  Assistant's answer: how work goes is a switch). A task lands only while its head has its base's newest commit in its
  history, read from the branch itself (the GitHub port's `tip()`, the refs API; `contains()`, the compare API).
  Its checks at head then ran on exactly the tree that lands: up to date, the run's merge with any older base is head's
  own tree, and so is the squash. A base GitHub can't show holds it (`UNREAD`, a wait).
- **One task per repo at a time** (`land_line.py`, the hold `up-to-date` in `HOLDS`, after the queue entry and before
  the pre-ready checks): a task that every hold before it passes joins its list's line for that repo and base
  (`land_line = {since, turn?, at?, aside?}`). `land_line.line()` is the one order of a base, read from those records
  and never worked out by a task itself: the head (the one whose turn it is), then by when each joined, then its id.
  The head gets its turn and keeps its place until it lands, its checks running after the rebase too; the rest wait,
  each row saying its place and the task right before it, every row rewritten from the same order at once ("Waits its
  turn to land: 2nd in line, after Add search", `pr.wait`). A task a hold before this one holds leaves the line. Strict
  order: an up-to-date task waits behind the one whose turn it is, so that one is never made stale again.
- **The line never circles** (2026-12-05: three tasks of one repo, then five of another, each waited "after" the next
  for hours). The cause: a head cleared to land left the line, and the merge call's second ask (`at_the_call`) put it
  back at the end, so each head in turn went to the back and none landed. Now a head cleared to land keeps its place
  until GitHub merges it (`landed`, from `merge_guard.pr_merge`). Only a task that can land is in line (Ready, its
  merge on its way, not in GitHub's merge queue, no failure on it): one sent back to its worker (a conflict, a check
  failed after its rebase), withdrawn or stopped steps aside with its reason, a turn it held with it, and the next goes;
  handed in again, it joins at the end. A head that holds the line past `STALL` (90 minutes) without landing steps
  aside to the end, its row naming its cause (VISION promise 1). Two schedulers agree because both read the one record
  under the list's lock. Turned down: a claim file per base beside the list (a second record of the order could
  disagree with this one). Tests: `test_land_up_to_date.NeverCircles`; guard: `test_repo`'s
  `test_the_line_to_land_has_one_owner`.
- **Herdr brings it up to date itself** (#1062, `land_line.bring_up`): at its turn its branch is rebased onto the
  base's newest in its own worktree, no agent (`stack.rebase_branch`, the restack's own rebase), and pushed; its row
  says "Brought up to date with main (…): its checks run again on …, then it lands as its Merge setting says", a wait.
  The rebased commit is the same own changes on a new base: its review rounds carry over (`moved_heads`,
  `review_ledger.moved_reviewed`) and so does the person's Accept of the commit it rebased (`landing_accepted`).
  Only what a rebase there can't do goes to its worker, through the usual failed-merge path: a real conflict (its
  files named), or its folder at another commit than the one that lands (commits made after its hand-in are never
  pushed unseen). Its agent mid-turn in that folder waits for the turn to end (`AT_WORK`); a push that didn't go out
  is tried again (`PUSH_WAIT`). The same when GitHub's own rule asks for it (`mergeStateStatus` BEHIND, "Require
  branches to be up to date before merging"), with the setting off too: a branch behind is no longer a problem for
  its agent (`pr_problem`, its GitHub news).
- **Behind main never livelocks** (#1136, 2026-12-05: "Bell shows open work first" refused five times as behind
  main). Herdr's rebase ran with the list let go (`released()`), the list was read again, and the push's guard
  compared the task's pull request record by identity with the one read before: always a new object live, so the push
  was skipped without a word and each task only behind went back to its worker, joined the end of the line and ran
  its checks again while main moved on. Now `stack.rebase_branch` reads `t["pr"]` again after the rebase, so the head
  is pushed at once, keeps its place while its checks run, and is rebased and pushed again, still the head, when main
  moves under it. Tests: `RebaseHere` on the real list on disk, `MainMovesUnderEach` (five in a row, main moving under
  each, Herdr's real rebase with the list let go).
  - **Chosen: GitHub's own rule plus this line, no home-made loop added.** GitHub offers no merge queue on a person's
    repo, and main's ruleset already doesn't require branches up to date, with the Check workflow after each merge
    on main; the line stays for Land only up to date (the switch), now that its push goes out. Turned down: a second
    landing loop, and requiring up to date on GitHub (each merge would make every other pull request stale).
- **A clean rebase or a red main wakes no worker** (#1146; the week's wakes after hand-in: 136 "couldn't be merged",
  148 GitHub news, the Prove it line below). A push of Herdr's own rebase that went out nowhere (`PUSH_WAIT`) is pushed
  again at the next look, whatever commit its folder is at, as long as that commit is only Herdr's own rebases of the
  one that lands (`moved_heads`); after `PUSH_LIMIT` it is said to its worker. A base that couldn't be fetched into the
  folder is a wait too (`UNFETCHED`). GitHub refusing a merge for a state that passes by itself (a required check
  "queued" or "expected", a merge commit it can't create yet while it merges cleanly here) waits, bounded
  (`merge_wait.refused_for_now`). A failed check goes to its worker only when it is its own (`ghnews.own_failures`):
  not while the rest of the commit's checks run (`FINISH_WAIT`), not while its base fails the same check (the main-red
  hold), and not when its base failed it within its last six commits and passes it (or skips it) now while the
  branch lacks the base's newest commit: Herdr then brings the branch up to date (`bring_up`, with Land only up to
  date on; off, its worker hears as before) so it runs again. Which base a run tested is read from the branch, never
  from when the run started (a run queued across the fix tests either). One commit's failures are told once. It is
  sent only the failing lines of its own job's log (`gh run view --job`), never a log's end or another job's lines. Turned down:
  a GitHub rerun of the check (it reuses the old merge commit, so it fails again), and telling the worker "it's main's".
  **Prove it:** count "couldn't be merged" and GitHub-news wakes after hand-in the week after it is live, against 136 and
  148, and the merges that completed with no worker wake (the wake counts alone fall when fewer tasks land); quality
  held when main's red time and rate after merges, merges held by red checks and the person's send-backs stay the same.
- **The pre-ready checks, on or off,** count only on that same newest commit (`pre_ready.hold(t, head, tip)`).
- **Off** lands as before: on its own checks, whatever its base did since.
- **The cost:** each task behind main rebases and runs its checks once more before it lands, one at a time per repo:
  about one Check run (some ten minutes here) per task that lands after another.
- **Turned down:** asking every task behind to rebase at once (each merge would wake them all, and all but one go stale
  again); GitHub's update-branch (a merge commit Herdr never pushed: the merge is pinned to the commit Herdr pushed,
  and its worker's next push would be refused; #1062 rebases in the worktree instead); its worker rebasing (#832's
  first version: a worker that can't start, the safety wall or a stopped task, left the developer merging on GitHub
  by hand); a line across task lists (one list per folder today: two lists on one repo each keep their own line, and the refs read
  still catches the other's merge).
- **At the merge call** (review round 1): `merge_guard.pr_merge` asks the hold again (`land_line.at_the_call`) with the
  base read afresh right before GitHub's merge, so a task that landed while this one wrote its landing record holds
  it. GitHub's merge pins no base: a merge in the moment after that read is refused only by the repo's own "Require
  branches to be up to date before merging", which the developer turns on (off on main today).
- **Follow-ups:** `landing.view_hold`'s base-moved check still reads `baseRefOid`; a turn whose worker never resolves
  its conflict no longer holds its line (it steps aside); a turn lost while its pre-ready run is owed; a
  hand-in whose pre-ready checks never ran (`UNRUN`, no earlier run) merges without them (from before); `has_queue()`
  doesn't check the queue's own required checks.

## The guard

`test/test_repo.py`'s `LandLineGuard`: no hold of the gate reads `"baseRefOid"`, and only `land_line.py` writes the
line. `ReviewLedgerGuard`: no engine file but `review_ledger.py` appends to or assigns
`t["reviews"]`. Readers are the next part's (slice 5 of deep-modules.md's candidate 3); the guard grows then.

## Turned down

- **A switch for this part:** nothing a person sees changes (a read beside today's code, one writer that writes the
  same records plus typed fields), so the plan's "behind a switch" has nothing to hold. The callers' move, which
  changes what ready and the card say, is where the switch goes if one is needed.
- **The developer's draft words low / normal / risky** for risk: the contract's low / medium / high are the one set
  (the Assistant's answer, 2026-12-03).
- **A map-typed setting for review by risk:** the declaration has no map type, and three choice rows show and
  validate with what 3c built.
