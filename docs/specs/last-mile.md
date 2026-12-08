# The last mile: from hand-in to merged

Status: slices 0 and 1 built; the rest is agreed, not built. Agreed with the person on 2026-11-30, then reviewed by Codex against VISION.md, AGENTS.md's ban rules and the
code. Builds on VISION.md ("Settings are king", "Nothing hidden", promises 4, 7 and 8). Research: AI agent products
(Copilot coding agent, Codex, Bugbot, Devin, CodeRabbit, Graphite) and merge practice (Renovate/Dependabot automerge,
merge queues, Google's rollback-first, Meta's risk gating, Vercel's risk labels).

## The rule

**A handed-in task ends merged, or waits visibly for what only the developer can decide.** Review decides how it
lands, never whether it falls back into limbo. The developer is never the gate for routine work unless their
switches say so. What can stop a merge is a short, fixed list ("Always the developer's"), each shown with its reason
and the work kept. What is left open is recorded honestly and handled after the merge. More review rounds don't make
a task green (each round finds new small things, and false findings grow); a second reviewer from a different model
catches more than another round.

## Switches (per repo, with an Everywhere default; grouped by the task's life)

| Group | Switch | Values (default first) |
|---|---|---|
| Review | Reviewers | One · Two (different agents side by side) · Off |
| Review | Review rounds | 1 · 2 · 3 |
| Review | Must fix | as today |
| Review | When review isn't fully green | Shepherdr decides · Ask me · Merge anyway |
| Landing | Merge | On its own (when checks pass) · Ask me |
| Landing | Ask me first for | a short list in the developer's words (empty) |
| Landing | When main breaks | Revert when proven safe · Fix forward only |
| Telling you | Daily note | On · Off |

Removed: Final check, Rounds the Assistant may add, Merge "right away" (On its own always waits for checks), and the
built-in hold on a reviewer's generic "risky change" line. Unchanged: Proof, Who decides (questions while a task
works), Changes to the vision file, agents and models, notes, worktrees.

Old keys map to the new switches where they mean the same (rounds, must fix, merge ask / on its own; "right away"
becomes On its own); the removed ones are read once and dropped. Tasks already handed in finish under the settings
they started with. The developer agreed to reset their repos to these defaults: that happens in their own settings
file, never in this public repo, and each repo's Assistant chat says what changed. This repo's tuning (two
reviewers, one round, Shepherdr decides, On its own, Revert when proven safe) is likewise the developer's own
settings.

## After a hand-in

1. **Review.** The repo's reviewers, chosen before the round, run side by side on the hand-in's commit, for its
   rounds. Each reviewer's slot is recorded on its own: agent, commit, what it covered, findings, or
   refused/failed/missing. A round passes only if every slot passes. A missing CLI, a missing verdict or a crash
   never counts as a pass and never uses up a round: only the missing slots run again, under one visible wait. A
   slot a provider refused is the developer's (only they retry or waive it, by their own recorded action); the other
   slot's result is kept. The worker fixes must-fixes between rounds.
2. **When review isn't fully green** (rounds used with a must-fix left, or a fix nobody reviewed):
   - **Shepherdr decides** (the Assistant, with the brief, diff, findings, fixes and checks):
     - every finding fixed → merge, recorded as "last fix not re-reviewed, checked by Shepherdr";
     - a finding left that isn't a blocker → merge, plus a follow-up. The finding and the intent to file are saved
       first; the issue and its task are claimed ("#n", "started") only once confirmed, else shown as "filing
       pending" and retried;
     - a blocker (data loss, security, breaks main) → one targeted fix by the worker, fresh checks, and the
       Assistant decides again on that commit. If the blocker remains, or the Assistant can't decide, it waits
       visibly with its next step.
   - **Ask me:** the developer decides on the task's card (today's behaviour, Review again included).
   - **Merge anyway:** waives only the review result; every other hold still applies.
   A decision is bound to the pull request's head and base: a new push or base means a new decision.
3. **Ask me first for.** The reviewer checks each change against the developer's list and says which items it
   touches. A change that touches one waits for the developer's yes, whatever the other switches say. With a
   non-empty list and no reviewer verdict (Review off, a missing slot), the change waits too: nothing checked it.
4. **Merge.** On its own waits for the pull request's required checks and for the base branch not being red. Every
   merge carries one landing record, on the pull request and the task, written before it lands: what review
   covered (passed; last fix not re-reviewed; merged anyway), what was deferred (#n or filing pending), and who
   merged (Shepherdr or the developer).
5. **Daily note.** One message per repo, once a day, in its Assistant's chat, built from the landing records: what
   merged and how, what was deferred, reverted or redone. A note is read, not tapped. Cards remain only for what is
   the developer's. Built last, once the records are reliable.

## Always the developer's, in every repo, whatever the switches

Ban risks; a provider refusing an agent (only they retry or waive, by their own recorded action); the vision file
under its Changes to the vision file switch; required proof the task lacks; an Ask me first for match; releases;
changes to Shepherdr's own settings; trust, permission or sign-in prompts (answered in the agent's own terminal, never
by an agent).

## When main breaks

0. **Hold.** While main is red, pending or unreadable, ordinary merges wait, checked at the final merge, not only
   after it. A recovery pull request (a revert or a fix) is the one exemption, and still has its review and checks.
1. **Confirm.** Rerun the failed run once on the same commit and follow its latest attempt; green means flaky (noted,
   nothing else).
2. **Attribute.** Last green vs first red run of the same check. One merge between them is the suspect; more than one
   and no quick isolation → "culprit unknown".
3. **Revert or fix.** Revert only when the suspect is confirmed, its squash commit reverts cleanly on current main,
   later work doesn't depend on it, and it doesn't change schemas or data. The revert goes through the normal
   pipeline. Otherwise one fix-forward task (today's path).
4. **After.** One incident and one recovery task per red main, kept across restarts. The task shows "Reverted: it
   broke main" only once the revert lands; it keeps its pull request and history, and a redo task starts from that
   green main with its brief, the failure and a test that catches it.

## Built in this order

0. **Built.** **Upstream v3.2.26** (several reviewers per task) through the Upstream sync.
1. **Built (below, "Slice 1 as built").** **An honest hand-in:** per-reviewer slot records on top of upstream's `reviewer.agents`, two reviewers side by
   side, a round passes only if all slots pass, partial rounds resume only missing slots. Today's switches stay
   until slice 2 replaces what they enforce. Seams: `review_records.py`, `commands.py` rounds, `reviewers.py`,
   `review_without.py`, `settings.py` review keys. Absorbs #725 (a finished reviewer wakes its worker) and the
   records part of #673.
2. **Built (below, "Slice 2 as built").** **The decision at the merge:** one policy module called where ready, accept, the scheduler's queue and the merge
   guard decide today (`commands.py`, `merge_guard.py`, `tick.py`, `review_risk.py`, `review_decide.py`,
   `github.py`); the three "isn't fully green" paths; Ask me first for; the landing record; follow-ups through the
   existing issue gate and Triage's start; Final check and Rounds the Assistant may add removed; the generic
   "risky" hold removed. Absorbs #274's receipt and caller guard, #617, the rest of #673.
3. **When main breaks:** first the red-base hold at the final merge and the recovery exemption; then confirm,
   attribute, revert-or-fix, Reverted and redo (`merge_guard.py`, `triage_fix.py`, `ghnews.py`, `github.py`).
4. **Built (below, "Slice 4 as built").** **Settings and the note:** the switches above grouped (Starting, Working, Review, Landing, Telling you), their
   sources shown, old keys mapped, the daily note. Docs (settings.md, worker, reviewer and assistant templates) say
   only what the code does.
5. **The vision:** a pull request updating VISION.md's Review and Merge switches, for the developer's Accept.
6. **The sweep:** every open issue and Feedback row this wave fixes is tied to its pull request and closed or
   followed under the fork's rules, so nothing stays as a duplicate.


## Slice 1 as built

`shepherdr_task/review_slots.py`, called from `review_records.py` only when a task has two or more Reviewer lines; one
reviewer takes exactly the path it took before (its own tests unchanged).

- **Fixed before the round.** Writing the brief keeps the task's reviewers on the task (`review_reviewers`), one slot
  per pick of upstream's `reviewer_picks`, and the brief's live Settings check moves them with it (as it does one
  reviewer's): each its Reviewer line's command and model, or, for a CLI Settings says can't review here (not
  installed, not signed in, too old), the notice saying why. A pick whose CLI is missing stays as a slot (missing),
  never dropped, and never started.
- **Side by side.** `reviewed` starts every slot on the same commit, named as upstream's worker.md names them
  (`<task>-review`, `<task>-review-2`), each as its own launch row with its slot and round id. The open round
  (`review_round`) is saved in the task list with every slot waiting before any reviewer starts, and each slot's
  launch id before its own start: a restart keeps every slot's state, and a `reviewed` that died between two starts
  gives the waiting one its first start next time. One that died mid-start finds its reviewer again by that id's label,
  live or ended, or by its own log once herdr-core forgot it, and reads how it ended (one that ended in an error is
  refused). Anything else, and a start `hc run` never confirmed (a timeout, no address), is the person's at once:
  "didn't confirm its start". A failed `hc get` is unknown, never "ended": gone only when herdr-core answers its label
  lookup without it.
- **Each slot on its own.** Agent and model ("default" when Settings names none: its CLI's own), commit, what it
  covered (the whole change, or what changed since the last commit that reviewer itself judged: one skipped earlier
  reads all it missed), its own findings kept whole (up to 40,000 characters, marked when cut), verdict, risk line,
  and its outcome: passed, must fix, failed (stopped before its findings, or no Verdict line), refused (ended in an
  error: maybe its provider), missing (its CLI can't run here), or skipped on the person's word.
- **A round passes only if every slot passes.** The round is recorded once, when every slot is judged or skipped: one
  record in `reviews`, as with one reviewer, so rounds are counted as before (`rounds_used`), and the Final check,
  Rounds the Assistant may add and the risky hold read it unchanged. Its verdict is must fix when any slot's is; its
  risk is risky when any slot says so, and unknown when any judged slot gave no risk line. A round with a skipped
  slot is marked `waived` (who): its verdict reads "nothing to fix from the reviewers that judged it; one was
  skipped", never a plain pass, and the app doesn't show it as passed. It is no pass at any gate (`passed_for`, the
  Final check's too): ready takes it only by the person's word (`review_slots.waived_on`, as a hand-in without review
  is taken), and only when the reviewers that judged it found nothing to fix. Its merge waits for the person
  (`review_risk.WAIVED`) until every skipped reviewer has judged the change again, so a later round the others pass
  never vouches for what the skipped one missed.
- **Missing never passes, never uses a round.** Shepherdr never starts a reviewer again on its own once any start of
  that slot was attempted (the Assistant's check of the hand-in: no retry path at all, so none can retry a refused
  reviewer). A slot that stopped before its findings, gave no Verdict line, ended in an error, didn't confirm its
  start or whose CLI is missing is ended if at rest and is the person's at once, for the rest of the task's run
  (`review_held`); the others' results are kept. Only a slot with no start at all gets its first start.
  No other agent stands in. `reviewed --go-ahead "<their words>" --reviewer <cli>`, run by the person in their own
  terminal (from an agent's terminal it is refused and starts nothing, #750), starts only the reviewer named
  with `--reviewer`: one reviewer a command, required with several, refused when it isn't waiting for the person or
  when their words name another reviewer at all. It starts after Settings' live check says its CLI can run here now,
  and the slot records that line's model. `reviewed --without "<their words>" --reviewer <cli>` skips that one, in
  this round and the later ones; a skip while another reviewer still runs waits for it. "Try both again" is two
  commands with the same words, each kept on its own reviewer. With no slot judged, that is the old hand-in
  without review, which names the commit, each reviewer's own outcome and a risk an earlier round found; a round
  recorded after it replaces that line.
- **One visible wait.** `reviewed` names every running slot with its `wait-for` line in one message, and what each
  slot did so far ("Codex passed; Claude Code still reviewing").
- **Plain words on the hand-in.** The card's details and the pull request's description get one line: "Reviewers
  (round 2, commit abc1234): Codex passed; Claude Code stopped with an error (maybe refused by its provider), then
  skipped on your word." plus the person's words and that its merge waits for them. While a newer round is open, the
  line is that round's ("round 3, commit def5678, not finished"), so a refusal in it is never hidden behind the last
  pass. The card's details stay current, a first review's included: each `reviewed` writes or rewrites that line
  (`review_without.refresh`; the app shows the details as kept), and the app's review badge is never "passed" for a
  waived round, under a newer open round or after a newer hand-in without review. `show` lists the same, and which
  reviewers wait for the person.
- **A finished reviewer wakes its idle worker** (#725). Each tick, for a task at work with reviewers Herdr started:
  once every one of them is settled as `reviewed` would judge it (ended, in an error, or at rest after its first turn
  with its answer in its own log, or with none past `reviewed`'s own moment to write one, the same timer) and its worker sits
  idle (a message cut its wait short), the worker is told once, marked as Herdr's own notice, through the news path,
  to run `reviewed`. Once per round's set of launches: collecting one keeps it; a slot started again is a new wait.
  A failed `hc get` is unknown, never settled, and leaves that key unused. A round whose only start was left
  "starting" by a `reviewed` that died mid-start is visited too: its worker hears once that start can no longer be in
  progress (a minute). A worker at work, a task the person
  stopped (held, and never delivered while it stays stopped) or a round `reviewed` is still starting hears nothing;
  nothing is typed into either agent.

Not built here: everything from slice 2 on. Today's switches (Final check, Rounds the Assistant may add, the risky
hold) stay as they are.


## Slice 2 as built

`shepherdr_task/landing.py`: the one policy. `commands.py` (ready and Accept), `merge_guard.py` (every merge, the
queue's too) and `tick.py` (a queue entry put in from outside) ask it; it answers land, one targeted fix, or a visible
wait. `who_decides.py` stays: it says who gets a question, landing.py says what the question is.

- **New tasks only.** A task's first brief stamps it (`landing_v`, `settings.keep_review`); a task briefed before keeps
  Final check, Rounds the Assistant may add and the risky hold until it finishes (`landing.covers`). Its brief keeps
  the two switches (`brief_landing`), as it keeps Review.
- **When review isn't fully green** (`tasks.review_not_green`: `decides`, the default; `ask`; `merge`). "Not green":
  the rounds are used and the last round still says must fix, or the final commit has no verdict of its own (the last
  fix after the rounds). Passed, or review off, lands by Merge.
  - `decides`: at ready, one decision request to the task's Assistant through the task's wait (`wait_record`), bound to
    the commit and the pull request's base, with the brief, the diff since the last reviewed commit, its findings and
    its checks. Its answers (`answer --land`): merge; merge and a follow-up; one targeted fix (once per task: the
    fixed commit gets a new decision, with no review round, and "Put it on hold" in place of another fix); hold. A
    new push that changes product code, or a new base, asks again ("Asked once"). An Assistant that can't decide holds it: On hold.
  - `ask`: the person's card, as before, with Review again and Merge anyway (`land_merge`).
  - `merge`: waives the review result only.
- **Ask me first for** (`tasks.ask_first_for`: up to 12 phrases of up to 120 characters, none by default; ban risk is
  always on it, `landing.BUILT_IN`). Each reviewer's prompt lists them and asks for an `Ask me first:` line before its
  verdict (`landing.prompt_words`, `parse`). A match from any reviewer (a union), a verdict with no such line, or no
  verdict for the commit at all waits for the person's Accept. The line replaces the risk line for new tasks.
- **The person's, whatever the switches** (`landing.person_hold`): ban risk and Ask me first; a reviewer refused by
  its provider (`review_slots.held`; never retried on its own, only on the person's own `--go-ahead` command, once);
  the vision file (`vision_hold`, its own seam, unchanged); missing proof (`proof_hold`); Merge = When I mark it as
  done. An agent's Accept is refused on each of them (`landing.refused`, before any merge path); the person's own
  Accept merges.
- **At every merge point** (#750). Each merge path reads the holds as they are now, never a saved flag: GitHub's
  merge call (`landing.merge_hold`, which now also holds required proof that is missing, before ready too), the
  folder merge (`merge_guard.local` asks `landing.persons`, not only Triage) and the queue check
  (`landing.queued_out`, for a running task too). A decision also binds to the base commit it was taken on
  (`base_at`): when the base moved in files the change touches, or was rewritten, it no longer speaks for what lands
  and is asked again; a move elsewhere keeps it, and so does one git merges with the change with no conflict and no
  merge driver (`landing.applies`, #1173: the same edit lands, as a clean rebase would carry it). The person's own
  answer keeps the strict rule: any move in what it touches asks them again. The queue's `queue_refused` marker is the commit and its reason, so a
  newer failing check on the same commit still takes it out. A folder merge after a rebase records the rebased commit
  that landed (`landing.rebased`), or none when it can't be matched, never the old one.
- **On hold** (`t["on_hold"]`: why, commit, next step): it leaves Ready and Needs you, its row says "On hold: <why>"
  (`core/tasks.js` `onHoldLine`, the same words as `landing.on_hold_line`), and it keeps its branch and pull request.
  The person's Accept still merges it, or they close it. A queue entry put in from outside comes out again with the
  same words.
- **The landing record.** One per merge, written before it: on the task (`landings`, one per commit) and in the pull request's
  description, between `<!-- shepherdr:landing -->` markers, the rest of the description untouched. It says the
  review state (passed; off; its last fix wasn't re-reviewed and Shepherdr checked it; merged
  anyway), what was deferred ("#n", "#n, started", or "filing pending") and who merged. A record that can't be written
  is a wait, never a merge without one. A merge in the folder records on the task only.
- **Follow-ups.** The intent is saved on the task first (`follow_ups`, state `intent`), then filed through Feedback's
  Found rows, the existing issue gate (`found`), then `filed` with its "#n" only once its post is confirmed, then
  `started` once Triage's task for it exists (`triage_fix.linked`). Each tick advances them (`follow_ups_pass`); a
  failure stays "filing pending" and is tried again.
- **Removed for new tasks.** Final check (`tasks.final_check`) and Rounds the Assistant may add
  (`tasks.assistant_rounds`): never read for a new task, gone from the settings UI and What applies here, and a tasks
  write at a level drops both keys there. An old task's What applies here keeps its Final check row.

## Asked once

Each landing decision is asked once (`landing.py`, section "asked once").

- **Only an explicit `--land` answer decides.** A typed reply to a worker's question ("hand it in as is", "fix X,
  then hand it in as is") is passed on as it is and authorizes nothing: ready still asks for the landing decision.
- **An answer binds to what it answered.** A decision keeps its product files' exact blob hashes at its commit
  (`landing.product_blobs`: one sha256 over every mode, blob and path that isn't tests or docs; `side_file`: test
  folders and names, docs folders, root documents and specs documents). A merge, follow-up or hold answer carries to a
  later commit only when those hashes are the same there (`same_product`), so a tests-only or docs-only commit asks
  nothing again; an open request carries the same way. Any product blob that changed asks again: the same edit moved
  elsewhere, or a newer base with product code. A carried merge still waits for the new commit's checks
  (`view_hold`). A commit that changes product code always gets its decision, and its request shows only what changed
  since the last one (`since_words`), never the findings already answered.
- **A commit ordered comes back once.** One targeted fix, by `--land fix`, is made by the next commit, a test or docs
  too; that commit gets one request, with hold in place of a second fix.
- **The next step up front.** `ready` refuses an unreviewed commit before its fetch and GitHub reads (`ready_first`),
  and says a landing decision ahead before them too (the checks still come first); `status` adds a `Next:` line
  (`next_words`): a review round due, the fix asked for, a decision ahead or open.
- **What review is left** rides on each of a worker's questions (`review_left`): rounds left, the final check, and what
  happens after the last round.

Not built here: main-red work (slice 3) and the settings regrouping (slice 4).

## One approval record (#882)

What a Ready card says, what its Accept accepts and what the merge call lands are one record (`landing.card(t)`:
the commit, and the branch it merges into, the #730 hold's `landing_shown` when GitHub retargeted it, else its base).

- **The card reads it.** The list's save writes it to each task whose pull request can still merge
  (`landing_card`, `landing.keep_cards`); the app shows it on a Ready card only ("Merge into staging"), never works
  it out again.
- **Every Accept sends it back** (`acceptCard`: the card, the E shortcut, voice, the phone's alert) as `accept
  --commit --into`. One that isn't the record now (a newer hand-in, a retarget since the card was drawn) accepts
  nothing and says what the card showed and what it is now (`landing.card_moved`), checked again under the lock the
  Accept is saved under. The app always adds `--card`, so one that names no whole record (an old tab or alert)
  accepts nothing either; an Accept from the person's own shell names no card and binds to the record now. The
  Accept's own record (`landing_accepted`) is that one.
- **An Accept binds only its own head.** An Accept kept from another commit (its merge failed, the task went back to
  its worker) is dropped at the next merge pass (`view_hold`): no yes for the new commit, and no hold on it either;
  the new commit's own Merge decides it. Ready's hand-in drops the earlier Accept's ask too (`merge_asked`,
  `dequeued`, hand_in.finalize) when its commit or its branch is another: under Ask me it waits for its own Accept,
  its card saying "your Accept was for commit A into main, and it is commit B into main now", never "already asked
  to merge it". Changed on purpose: SHEP-320's fix of a
  collision and #1215's push out of the merge queue used to merge on the earlier Accept; they keep the task's place
  (Ready again, pushed, no collision), never the Accept. The Merge button's ask keeps no record and still carries.
  Every task, older ones too, compares both the commit and the branch of its Accept with GitHub's.
- **An Accept and the merge it asked for end together** (`landing.expire`: `landing_accepted`, `merge_asked`,
  `dequeued`, the scheduled retry `auto_merge` and the agent's merge here `merge_requested`, #923), wherever the
  Accept stops counting: another commit at the merge or at ready, a retarget, the merge call's own destination
  check. Nothing an earlier Accept asked for merges a later commit.
- **One check, on every merge path, right before it acts (#923).** `landing.unbound(t, head, into)` compares the
  Accept's commit and branch with what this merge would land and where; any difference ends the Accept (above). Its
  callers: GitHub's merge and its scheduled retry (`merge_gate._merge_now`, before any wait for checks, so an Accept
  never schedules a retry for a retarget it already knows: its branch always, its commit once GitHub shows the one
  Herdr pushed), `view_hold` at the one merge call, ready's hand-in, Accept's merge here and `merge --rebased`
  (`unbound_here`: the branch's tip now), every #730 hold (`base_held`: the tick's retarget too), and the scheduler's
  own read of its pull request (`tick.facts`, before any wait, so a retarget it saw, even one back to its base later,
  never merges on that Accept). While GitHub catches up with Herdr's push its commit is compared only once GitHub
  has shown the accepted one (`landing_accepted.seen`): a read before that may be the commit before the push, one
  after it is a change. At GitHub's merge another branch, or the person's Accept just given, holds (#730's
  hold, the card naming the branch and, for another commit, both commits); another commit alone is that commit's own
  Merge to decide at the same merge (a Merge on its own keeps its own retry), and an older task's, which has none,
  holds. `merge --rebased` lands only the accepted commits, rebased (`landing.same_change`: as many, in order, each
  one's change replayed onto the one before it, `git merge-tree`, is its rebased copy's tree, every byte), and moves
  the base to the very commit it checked, never the branch by name, against its base branch's commit read once
  (`refs/heads/<base>`: a tag of the same name never stands in); a git before 2.40 (`merge-tree --merge-base`)
  can't replay, and asks again; a commit its agent added (an edit and its revert
  too), or a conflict it resolved, asks again. Turned down: comparing the final trees only (an edit and its revert
  pass), the two diffs (a binary file's diff summary reads the same whatever its bytes) and `git patch-id` (it hashes
  the context lines too). test_repo's guard holds each entry point to its check by name, and finds every function
  whose own git call moves a branch here (`merge --ff-only`, `fetch .`, `ff_merge`).
- **The Accept's commit is its card's** (#923). `--head` (a vision pair's head) is that same commit or nothing is
  accepted; the card's commit is the vision hold's head while one holds. An older task's Accept here checks its
  branch's tip too (`local_record(exact=True)`), as a newer one's does.
- **Every task whose Accept merges a commit has a card** (`landing.carded`: a pull request, or a branch of its own,
  recorded or not), so an Accept from the app that names no whole record is refused before any merge path, here
  or on GitHub.
- **Accept finds a pull request before it checks the card.** One its agent opened that ready never knew
  (`own_open_pr(anywhere=True)`, into any branch) is recorded first; one into another branch than its base sets
  the card's branch (`landing_shown`). A refused Accept keeps it for its card (`overrides.Stale` saves the list).
  An archived repo looks into any branch too (`archived_pr`, #923), so an Accept never merges here behind one.
- **The app sends every branch name git allows** (`web/shared/landing.ts`, #923): only ASCII's space and controls
  are refused, never a non-breaking space, and no length cap of its own (git has none for the whole name); a
  commit may be a SHA-256 one (64 hex).
- **The merge call pins the head and checks the base.** GitHub's merge (`PUT /pulls/{n}/merge`, `gh pr merge
  --match-head-commit`) pins only the head (`sha`). There is no parameter for the destination. So
  `github_port.GhCli.merge(base=)` reads the destination again right before the call, as JSON so its name is exact
  (gh's plain output is stripped, a name's own spaces with it: #923), and one that changed is not merged: #730's hold, Ready for the developer's Accept, its card naming the new branch. What can't be pinned: a
  retarget in the moment between that read and GitHub's merge. Turned down: merging and reverting when the merge
  commit's base turns out wrong (it would land first, then undo, on a shared branch).


## Slice 4 as built

Settings › Tasks, for Everything and on a repo's page, is one list in five titled groups (`web/shared/task-groups.ts`
names them and their rows; `web/src/settings.tsx` TaskRows, `web/src/start-rows.tsx`). Every row keeps its source tag
(Everywhere, the repo, or a task's own: `Own`).

- **Starting:** Task agent (model, effort), Worktrees, Base branch (a repo's page only, while worktrees are on; a name
  git doesn't have there is refused), Before the agent starts, When a task starts and When it finishes, Project vision.
  The text rows save on blur or Enter (a note on Cmd/Ctrl+Enter), Esc puts the saved text back, emptied falls back to
  the level above. Understand first isn't built (left out on the Assistant's answer).
- **Working:** Who decides, Proof.
- **Review:** Reviewers (One · Two side by side · Off). It writes the keys it always did: `tasks.review_rounds` (0 for
  Off) and `reviewer.agents` (two different agents for Two); no new key. Then the reviewer agent, Review rounds, Must
  fix and When review isn't fully green, shown while review is on.
- **Landing:** Merge (On its own when checks pass · Ask me), then When main breaks. Merge writes `tasks.merge` `checks` and `ask`, as before. An
  older `auto` (Right away) is never rewritten: it still merges as it did, and the row shows On its own with one line
  saying so. Voice's "right away" now sets `checks`. Then Ask me first for, with a plain example, and Changes to the
  vision file, with When main breaks (slice 3a, #760) under Merge.
- **Telling you:** Daily note (`tasks.daily_note`, on by default: the one new key), and on a repo's page Ask me after.
- **Gone as switches:** Final check, Rounds the Assistant may add, Merge's Right away. A task started before slice 2
  keeps its own Final check row in What applies here (slice 2).
- **The daily note** (`shepherdr_task/daily_note.py`, from the scheduler's tick). The first pass after 08:00 local
  sends the day before's note once per repo with the switch on: one `<shepherdr-news event="daily-note">` to the
  Assistant of the space on that repo, which passes it on. It is built only from the tasks' landing records
  (`landings`: what merged, the review state, who merged, what was deferred with its follow-up's issue) and holds
  (`on_hold`, set that day). A merge's red-main wait (`red_wait_ms` on its landing record: systemic's hold and When
  main breaks', a stretch counted once) has its line; a revert (`reverted`) has one, but nothing writes it yet. Nothing to tap. A day with nothing to say sends
  nothing. `<store>/.daily-note.json` keeps the last day sent per repo. It is written before the send and put back
  when the send fails, so a restart never sends twice. An Assistant that isn't live gets the note at a later pass;
  only the newest finished day is ever sent.
- **The switch offer** (`shepherdr_task/switch_offer.py`, from the tick). Once per repo it goes to each live Assistant
  whose space sits on a git repo, after that Assistant's first turn: after this update, and when a new repo is first
  set up. It is one `<shepherdr-news event="switch-offer">` with the repo's switches by group. The Assistant shows
  them on one question card (Confirm, Change in Settings › Tasks, Decline) and never changes a switch itself; its
  settings note says so too (`assistant_settings.OFFER_ROW`). `<store>/.switch-offer.json` keeps each repo offered.
- **The Assistant's settings note** adds When review isn't fully green, Ask me first for, Changes to the vision file,
  Daily note and the offer rule (`assistant_settings.landing_rows`). `templates/assistant.md` says what to do with
  the two notices.
- **The migration.** No key is renamed or rewritten, and upstream's settings files load as before. Old keys
  (`tasks.final_check`, `tasks.assistant_rounds`, `tasks.merge` `auto`) are still read where slice 2 reads them. At
  its first start the service copies the settings file once, as it was, to `settings.json.before-grouping`
  (`service/settings-before.ts`). The Herdr window keeps upstream's words, and offers Right away only while it is the
  value.
