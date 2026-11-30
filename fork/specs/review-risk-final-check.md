# The risk line, the final check, and the brief's round cap

> **Superseded in part by dmalis/shepherdr#730, slice 2** (fork/specs/last-mile.md, "Slice 2 as built"). For a task
> started since, sections 1 (the risk line), 2 and 4 (the final check and its fix) and Rounds the Assistant may add
> are retired: the reviewer's Ask me first line, with ban risk always on it, and When review isn't fully green take
> their place, and landing.py decides. A task started before keeps this path until it finishes. Section 3 (the
> brief's round cap) still holds.

Issues #266 (a required "risky change" line in each verdict, bound to the exact head, that an automatic merge reads),
#5 (an optional check of the last fix when the review rounds run out) and #527 (a running task's round cap follows its
brief, not the live setting). On top of the reviewer's own records (fork/specs/reviewer-owns-verdict.md, #4): every
piece here reads or extends those records, and does nothing for a task they don't cover.

## Why

- **#266.** A reviewer's record says "must fix" or "nothing to fix". Nothing says whether the change is the kind a
  person should see before it merges (it deletes people's data, touches sign-in or payments, can't be undone). With
  Merge "on its own" or "after checks", such a change merges with no one looking, on the strength of a verdict that
  only judged its bugs.
- **#5.** Since upstream issue 1557, once the rounds are used the last fix merges unreviewed. A repo where a bad fix
  costs money has no way to say "check the fix".
- **#527.** A task keeps the Review its brief gave (`brief_review`, #750), but only while the task has no `--set
  review` of its own: a task whose Assistant set `review=on` lost the brief's round count, so a settings change
  mid-run (here the repo's review settings briefly missing) cut its cap from 3 to 1, and `reviewed` refused the third
  round its brief promised.

## 1. The risk line (#266) (superseded by #730 for new tasks)

**The prompt.** `review_records.prompt_for()`'s closing contract asks for two lines of their own at the end of the
answer, in this order:

```
Risky change: yes — <why, a few words>      (or: Risky change: no)
Verdict: must fix                          (or: Verdict: nothing to fix)
```

with what "risky" means: merging it without a person looking could lose or corrupt people's data, money or
accounts, change security, sign-in, permissions or payments, migrate or delete stored data, or be hard to undo. The
verdict stays the last line, so `review_log.verdict()` is unchanged.

**The record.** `review_log.risk(words)` reads only the line right above the verdict line, from the whole answer
(never the kept cut), when it matches `Risky change: yes|no` (case, `*`, `` ` `` and a leading `-`/`>` ignored, the
reason after a dash, colon or comma): `{"risky": True, "why": "…"}`, `{"risky": False}`, or `None` (no such line
there, or no verdict line: a finding that quotes the format never counts as a no). The prompt asks the reviewer to
judge the task's whole change against its base, not only what that round reads. The launch row says the prompt asked for it
(`row["risk_line"] = True`); only then does the record get `rec["risk"]` (a launch from before keeps no key, so a
task already running is never held for a line its reviewer was never asked for). The line is required: asked and
missing is `rec["risk"] = None`, which holds like a yes.

**Which record speaks for a head.** `review_risk.for_head(s, t, wt, head)`, among this run's records: the newest whose
commit is the head, Herdr's own restack of it (`moved_reviewed`) or carries over to it (`carried_over`); else this
run's newest record. The line judges the whole change, so a known risk is sticky: a fix, a restack plus a fix, or a
rewrite no round read never drops a yes; only a later record saying no (for the whole change) clears it. A no
doesn't vouch for code no round read, but nothing holds an unreviewed last fix after it either (today's #1557
behaviour; the final check is the way to have it read).

**The hold.** `review_risk.policy(s, t, merge)` in `finalize`, evaluated against Merge's own setting, independently of
`proof_hold.policy()` (either one waiting makes it "ask"; the card says the risk first). When the record for the head
says risky or gave no line, `t["risk_held"] = {"head", "why"}` whatever Merge says, and Merge on its own (`auto`,
`checks`) waits for the person as Merge "ask me first" does. The card's line (`waits_why`): "Waits for you to merge
it: its reviewer marked it a risky change: <why>." The agent hears it in ready's answer. The person's own Accept
merges it. An Accept given to an earlier commit (`merge_asked` after a failed merge, `dequeued` after a push took it
out of GitHub's queue) never takes a risk on the new commit: with `risk_held` set, those shortcuts don't apply and
the task waits for a new Accept.

**Bound to the exact head.** Ready keeps the commit it judged (`t["risk_checked"]`). At the merge itself, in the one merge guard
(`merge_guard.pr_merge`, #411: every `gh pr merge` of a task, the tick's and the systemic re-queues too), a merge Herdr makes on
its own at any other GitHub head is parked: `auto_merge` cleared, the card's line says why, and the result is
`review_risk.HELD`, which `merge_waits()` counts as a wait (never its agent's merge failure). Herdr's own restack of
the judged commit (`moved_reviewed`) passes. The person's Accept records the commit they accepted as the judged one,
so a later re-queue of that same commit merges.

**Local and archived merges.** A task with nothing to push (`local`) already waits for the person's Accept whatever
Merge says. An archived repo's or a no-pull-request task's "merge right away" goes through the same `policy`, so a
risky one waits too.

**Not covered:** tasks without reviewer records (records off, a task in the folder, a brief from before #4), Review
off, and a task with no record at all: nothing new holds them.

## 2. The final check (#5) (superseded by #730 for new tasks)

**The setting.** `tasks.final_check` (true/false, default off) in the settings file, Everywhere or a repo, and per
task with `--set final_check=on|off` (`review.finalCheck`, `final-check`). The web app's Settings › Tasks has a
Final check switch under Must fix, for Everything and each repo (the same rows as #11's). It is kept like Review
(#750): stamped on the task when its brief or handoff is written (`brief_review["final_check"]`, false too), so a
running task keeps what its brief said; its own `--set` wins at once. It acts only where reviewer records cover the
task (it is recorded and checked like any round). When on and Review is on, the Settings block gets a line `Final
check: on (…)`, and the brief's reviewer words say that it replaces "once all rounds are used, say ready without
another round"; off, no line, so briefs are as today.

**One more round, once.** In `review_records.cmd_reviewed`, where today "All N rounds are used" refuses: with the
final check on, no final record yet, and the head not covered by a clear record (`passed_for`: on it, moved or
carried over), it starts one more reviewer instead: `row["final"] = True`, the prompt says "the final check: one
more round after all N, of the last fix only" and, as for any later round, reviews only what changed since the last
recorded commit, against that round's findings. Its record is an ordinary `result: "report"` record with `final:
True`, so `show`, the web snapshot and `last_round` read it as any round; only `rounds_used()` (and review_rebase's
count) leave it out, so a round the person adds later is still a whole round. A failed launch is no record:
`reviewed` starts it again, as any round. A final record exists: never another final check (changed by #558: at most
two, section 4).

**One answer for reviewed and ready.** `review_records.passed_for()` (a round of this run whose verdict isn't must
fix, on the head, moved to it or carried over to it) is what both `reviewed` (no round needed) and ready (passes)
ask, so ready never asks for a round `reviewed` refuses.

**Ready** (`review_records.refusal`), after the must-fix check that refuses any must-fix record on the head:

| Situation (final check on, rounds used) | Ready |
|---|---|
| A clear record (ordinary or final) on the head, moved or carried over | Passes. No final check runs. |
| No final record, none running | Refuses: "run reviewed: Herdr runs the final check of your last fix". |
| The final check's reviewer running | Refuses: wait for it, run reviewed to record it. |
| The final record says must fix | Refuses, and the task waits for the person (`review_out`: Needs you, "Out of review rounds"). Its worker is told to fix, commit, set its status line and end its turn. |
| A round the person added after the final check says must fix | Refuses, `review_out`: Needs you (no second final check). |
| The head changed after the final check (nothing carries over) | Refuses, `review_out`: Needs you; `reviewed` says the same, and sets it too. |

`review_out` is set explicitly in each of those (recording a final must-fix too, after recording clears it), and
kept: the refused ready saves the store. The person's ways out are today's: add a round (the Assistant's
`review-more`, which clears `review_out`; an ordinary round then reads the fix, and a must-fix the worker judges
wrong is reviewed again with `--report "<why>"`), or `--set final_check=off` on the task (ready then takes the head
as today, the must-fix check still refusing a must-fix commit).

**Off changes nothing**: no line in the brief, no start, the refusal as today. Records off: ignored.

| Setting | Situation | Outcome |
|---|---|---|
| off | any | Today's. |
| on | rounds left | Each round as today. |
| on | rounds used, the last round passed on the head | Ready. |
| on | rounds used, a fix after the last round | One final check. Passes: ready. |
| on | the final check finds must fix | Needs you, never ready. |
| on | the final check can't run | No record; reviewed starts it again; twice failed: the worker asks the person. |
| on | changed after the final check | Needs you. |

## 3. The brief's round cap (#527)

`settings.task_settings()` reads the kept Review per field instead of all or nothing: Review on/off from the task's
`--set` (review or rounds), else the brief's, else the settings; Review rounds from the task's `--set review.rounds`,
else the brief's, else the settings. So `review`/`reviewed`/`ready`/`show`, which all go through
`review_limits()`/`task_settings()`, agree with the brief whatever happens to the settings file while it runs.
`show`'s Settings block says where the number comes from: a kept value reads "(its brief's: <where it came from
then>)".

## 4. The final check's fix (#558) (superseded by #730 for new tasks)

**Why.** A final check's must-fix left its fix with no review: the rounds and the one final check were used, ready
refused, and the worker stopped to ask for a round. Three tasks stopped so within an hour, each freed by a hand-made
`--set review.rounds=N`; one stopped twice.

**At most two.** `review_decide.FINAL_MAX = 2` final checks per task, ever (`finals(t)`). Wherever section 2 said "no
final record yet", it is now "a final check left" (`final_left`): after the first one's must-fix (or a branch that
moved while it read, or a fix after a clear one), the worker's next `reviewed` starts the second, of only what changed
since the first (`last_round(final=True)`), against its findings. Ready's refusal says so ("Herdr runs a final check of
your fix (2 of 2, the last)") and is no longer "out of rounds": no `review_out`, no wait. Not a setting: no key, and
no `review.rounds` change.

**The bound reached.** When the review is used up and still holds ready (the second final check's must-fix, no
verdict, the branch moved while it read, a commit after it, or a round the person added after it saying must fix),
`review_out` is set as before and Herdr opens the task's wait itself (`review_decide.wait`): a typed ask
(fork/specs/typed-asks.md) by `herdr`, its question saying why, the three ways out and the findings (cut at 1500
characters; `show` has them all), its choices "Add a review round", "Move it to a follow-up issue", "Turn Final check
off for it", each named as one `answer --wait <id>` command (`--review-more`, `--follow-up <issue>`, `--final-check
off`) so the worker gets the answer's words first, with the change (#580: a `review-more` or an `edit --set
final_check|review.rounds` run while the wait is open is held, and goes inside its answer's message, right after it). Once per unanswered decision: ready's refusals and a fix after it keep the same wait while it is open
and unanswered; once it was answered or closed and the review still holds ready (a commit after a follow-up, say), a
new one, so the worker is never sent to a closed wait's id. Who decides (#551, `review_decide.route()`): the person,
the default, gets it at once, handed up (hand_up.py), a Needs you card whose line is "Review is used up: <why>", the
findings its next line (300 characters) and the three choices its chips; its Assistant still hears the typed wait's
news. With Who decides "Shepherdr" it stays the Assistant's typed wait, which its settings note says to answer itself
or hand up. The worker is told the wait's id and never to ask for a round.

**A must-fix moved to a follow-up.** The deciding side answers that wait (or any reply wait of the task) with
`shepherdr-task answer <task> --wait <id> --follow-up '<issue>' ["<words>"]`: only its Assistant or the person in their own
shell (answer's own check), only when this run has a must-fix record, and the issue as people write one (`#548`,
`owner/repo#548`, its link). It records `review_follow_up = {issue, head, on, launch, words, by, at}` bound to the
task's commit then, clears `review_out`, and the worker gets the words plus what Herdr recorded. `covers()` (that
commit, Herdr's restack of it, or a clean merge of the base onto it) passes `passed_for` and ready's refusal before any
must-fix check; `reviewed` says to say ready. The card's details and the pull request's description (Herdr's own, or
one a person or its agent wrote, once, its text kept, as #548's line) get one line, "Must-fix moved to a follow-up:
<issue>. Its reviewer's must-fix on <sha> was moved there by <who>.": never the answer's words, which stay the
worker's and the task list's. When the commit it hands in isn't the one the reviewer read (a fix after the last final
check), no reviewer judged its risk: Merge on its own waits for the person's Accept (`review_decide.unread`,
`review_risk.policy`). A newer commit is not what was decided: it needs a review or a new answer. Final check stays
on.

| Situation (final check on, rounds used) | Before | Now |
|---|---|---|
| First final check: must fix | Needs you; a round added by hand | The worker fixes and runs reviewed: the second final check |
| Second final check: clear | — | Ready |
| Second final check: must fix | — | Needs you at once, one wait with the findings and choices |
| Must fix moved to a follow-up | Final check turned off by hand | Ready takes that commit; card and PR name the issue; an unread fix waits for Accept |

Tests: `test/test_review_risk.py` (`FinalCheck`, `AMustFixMovedToAFollowUp`); `test/test_flow.py` cases "final-again"
(the second final check passes and merges on its own; main's stop as "old-final-again") and "final-bound" (the bound
reached: Needs you, one wait, the findings in its Assistant's news).

Safety: the second final check is one more start of the same Reviewer command by the same path, only when its worker
runs `reviewed`; the wait and the follow-up write only the task list. docs/agents-and-terms.md's row says so.

## Safety (nothing that risks a ban)

Nothing new is started, typed or answered: the final check is one more start of the brief's own Reviewer command by
the path #4 built (its start screens stay the person's, as #4 says), and the risk line is one more line read from the
reviewer's local log. No provider is contacted. docs/agents-and-terms.md's dated table says so.

## Tests

`test/test_flow.py` cases: "risk" (a reviewer's risky line holds Merge on its own: the pull request opens, nothing
merges, and the reason is in ready's answer), "final-check" (rounds used, the fix gets one final round; a must-fix
there refuses ready and the task shows under Needs you). Unit tests in `test/test_review_risk.py` for the line
reader, the record-for-head rule (a sticky yes, a no clearing it), the merge-time binding (parked as a wait, a
restack and an Accept pass), off changing nothing, the final check's start/once/refusal cases and the brief's
snapshot. #527: `test_shepherdr_task.py`'s TaskFlow (a setting changed mid-task: the brief's cap holds in
`review_limits`, `show` says so). `service/review-rows.test.ts`: the Final check row's key, set and Reset.

## What the design round changed

One read-only Codex round on the first draft (`codex exec --sandbox read-only`, run before the brief was corrected to
have the reviewer read the design started the visible way; its result is kept). It made twelve points; what each
changed:

1. **The head can change on its own** (a restack updates it): the merge-time check passes Herdr's own restack
   (`moved_reviewed`) and parks anything else; `head_waits()` still refuses a GitHub head that isn't the pushed one.
2. **An earlier Accept waived a risk the person never saw** (`merge_asked`, `dequeued`): they no longer apply while
   `risk_held` is set, which is now kept whatever Merge says; an Accept records the commit it took.
3. **A known risk could disappear** after a restack plus a fix, or a fix-only "no": the yes is sticky until a record
   of this run says no for the whole change; the prompt asks for the whole change.
4. **The merge callers took a hold for a failure** and sent the task back to its worker: the hold returns `HELD`,
   counted by `merge_waits()`, and parks the merge with the reason on its card. The tick's and systemic re-queues
   already show a refused re-queue to the person (Needs you), which is kept.
5. **Ready could ask for a round `reviewed` refuses**: one lookup, `passed_for()`, for both, with `moved_reviewed`.
6. **`review_out` was not set or kept reliably**: set explicitly on a final must-fix (after recording clears it), on
   a change after the final check, and in ready's refusals; ready's words no longer say "say ready unreviewed" when
   the final check is on; review-more's dispute path is `--report`.
7. **A refused second ready leaves the first one's Ready state**: not changed here. The pull request stays at the
   commit the first ready judged (`--match-head-commit` and `risk_checked`), so nothing unreviewed merges; settling a
   Ready task back to Working on a refusal is upstream's flow and out of scope.
8. **`result: "final"` hid the record** from show, the snapshot and `last_round`: kept as `result: "report"` with
   `final: True`, left out of round counting only.
9. **The parser was too loose**: only the line right above the verdict counts, read from the whole answer; none
   there holds as a missing line, with its own words on the card.
10. **Proof and risk were chained**: evaluated independently against Merge's setting. Local merges already wait for
    the Accept; archived and no-pull-request merges go through the same policy.
11. **The brief still said "hand in the last fix unreviewed"**: the reviewer words now say the final check replaces
    it; the brief snapshots the value, false included, with the same eligibility as reviewer records.
12. **Retries and the terms table**: a failed final launch is retried by the same path (its start screens stay the
    person's); docs/agents-and-terms.md's table has a row.

## What review round 1 changed

Its reviewer (started by Herdr the visible way, `hc run`) found nine majors on the first build; each is fixed and is a
case in test/test_review_risk.py (`TheReviewersFindings`) and, where a whole flow shows it, in test/test_flow.py.

1. **A held risk merged on a re-queue at its own commit**: `merge_hold` now holds every merge Herdr makes on its own
   while `risk_held` is set, whoever asks; the person's Accept is kept (`review_risk.accepted`) before anything else
   can wait, so a later pass merges exactly the commit they accepted.
2. **"Risky change: no idea whether…" read as a no**: only a plain no counts; anything after it is no decision, which
   holds as a missing line. The prompt says "just no, with nothing after it".
3. **A changed GitHub head went to the worker as a merge failure**: `_merge_now` asks the risk hold first, so the
   task parks for the person (`auto_merge` cleared, Merge waits) instead.
4. **Tasks with no risk record got `risk_checked`**: ready keeps it only when the record that speaks for its head
   was asked for the line; older records and none change nothing.
5. **A dispute spent the final check on the same must-fix commit**: once the rounds are used, `--report` on a
   reviewed commit is the person's (they add a round); the worker is told to ask them.
6. **An amended or rebased fix made the final check a whole-task review**: the final check now finds the last round
   on any commit still here (a diff of two commits needs no ancestry), keeps its findings, and the prompt says the
   history was rewritten and points at `git range-diff`.
7. **A final check with no verdict line passed ready**: it passes only on its own clear verdict; none sends the task
   to Needs you, in `reviewed` and in ready.
8. **A handoff promised a final check it never kept**: the words' value is stamped on the task
   (`brief_final_check`) the first time they are written, when its brief kept none.
9. **An error, which can be a provider's refusal, started the final check again**: `reviewed` now refuses to start
   a reviewer whose last start ended in an error until its worker passes on the person's go-ahead (`--report`; since #578 only `--go-ahead "<their own words>"`, never a dispute's `--report`).

Of its follow-ups: a clear final check recorded while the branch moved on now sends the task to Needs you, and the
Final check switch names its hint as its description (`aria-describedby`). Left as it was: `show` names a cap of 3
set explicitly as the default's (the cap itself is right).
